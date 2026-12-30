import json
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

from config import USER_AGENT

_index_cache_lock = threading.Lock()
_index_cache = {}  # symbol -> (epoch_sec, dict)
_INDEX_CACHE_TTL_SEC = 60


def _http_json(url, method="GET", payload=None, timeout=10):
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _http_text(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(300_000).decode("utf-8", errors="replace")


def _safe_float(val):
    if val is None:
        return None
    try:
        f = float(val)
        if f != f or f in (float("inf"), float("-inf")):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _parse_iso_to_utc_naive(ts_str):
    if not ts_str:
        return None
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Benchmark index quote cache (^IXIC, ^GSPC, ^GDAXI, WIG20.WA)
# ---------------------------------------------------------------------------

def fetch_benchmark_index(symbol, display_name=None):
    """Fetch benchmark index quote with 60s cache so multiple stocks share ONE request."""
    sym = (symbol or "").strip()
    if not sym:
        return None
    now = time.time()
    with _index_cache_lock:
        cached = _index_cache.get(sym)
        if cached and (now - cached[0]) < _INDEX_CACHE_TTL_SEC:
            return cached[1]

    try:
        enc = urllib.parse.quote(sym, safe="")
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?interval=5m&range=1d"
        root = _http_json(url, timeout=8)
        res = ((root.get("chart") or {}).get("result") or [None])[0]
        if not res:
            return None
        meta = res.get("meta") or {}
        price = _safe_float(meta.get("regularMarketPrice"))
        prev = _safe_float(meta.get("chartPreviousClose")) or _safe_float(meta.get("previousClose"))
        chg_abs = round(price - prev, 2) if (price is not None and prev is not None) else None
        chg_pct = round(((price - prev) / prev) * 100.0, 2) if (price is not None and prev and prev > 0) else None
        reg_time = meta.get("regularMarketTime")
        snap = {
            "symbol": sym,
            "name": display_name or meta.get("shortName") or sym,
            "price": price,
            "prev_close": prev,
            "change_abs": chg_abs,
            "change_pct": chg_pct,
            "currency": meta.get("currency"),
            "market_time": (
                datetime.fromtimestamp(int(reg_time), tz=timezone.utc).isoformat().replace("+00:00", "Z")
                if reg_time else None
            ),
        }
        with _index_cache_lock:
            _index_cache[sym] = (now, snap)
        return snap
    except Exception:
        with _index_cache_lock:
            cached = _index_cache.get(sym)
            return cached[1] if cached else None


_daily_cache_lock = threading.Lock()
_daily_cache = {}  # symbol -> (epoch_sec, list[dict])
_DAILY_CACHE_TTL_SEC = 1800  # 30 minutes


def fetch_daily_history(symbol, range_str="1y"):
    """
    Fetch daily OHLCV bars from Yahoo Finance with 30-minute in-memory cache.
    Used for IBS, ATR(20), and SMA 50/150/200 trend regime indicators.
    """
    sym = (symbol or "").strip()
    if not sym:
        return []
    key = (sym.upper(), range_str)
    now = time.time()
    with _daily_cache_lock:
        cached = _daily_cache.get(key)
        if cached and (now - cached[0]) < _DAILY_CACHE_TTL_SEC:
            return cached[1]

    try:
        enc = urllib.parse.quote(sym, safe="")
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?interval=1d&range={range_str}"
        root = _http_json(url, timeout=10)
        res = ((root.get("chart") or {}).get("result") or [None])[0]
        if not res:
            return []
        ts_list = res.get("timestamp") or []
        quote = ((res.get("indicators") or {}).get("quote") or [{}])[0] or {}
        opens = quote.get("open") or []
        highs = quote.get("high") or []
        lows = quote.get("low") or []
        closes = quote.get("close") or []
        vols = quote.get("volume") or []

        bars = []
        for i, ts in enumerate(ts_list):
            if ts is None:
                continue
            o = _safe_float(opens[i]) if i < len(opens) else None
            h = _safe_float(highs[i]) if i < len(highs) else None
            l = _safe_float(lows[i]) if i < len(lows) else None
            c = _safe_float(closes[i]) if i < len(closes) else None
            v = _safe_float(vols[i]) if i < len(vols) else None
            if c is None or h is None or l is None:
                continue
            dt_str = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
            bars.append({
                "date": dt_str,
                "open": round(o, 4) if o is not None else round(c, 4),
                "high": round(h, 4),
                "low": round(l, 4),
                "close": round(c, 4),
                "volume": v,
            })
        # Deduplicate by date keeping last bar
        dedup = {}
        for b in bars:
            dedup[b["date"]] = b
        out = [dedup[k] for k in sorted(dedup.keys())]
        with _daily_cache_lock:
            _daily_cache[key] = (now, out)
        return out
    except Exception:
        with _daily_cache_lock:
            cached = _daily_cache.get(key)
            return cached[1] if cached else []


# ---------------------------------------------------------------------------
# URL parsing & ISIN discovery
# ---------------------------------------------------------------------------

def resolve_deutsche_boerse_isin(url):
    try:
        html_text = _http_text(url, timeout=10)
        matches = re.findall(r"\b([A-Z]{2}[A-Z0-9]{9}[0-9])\b", html_text)
        for cand in matches:
            if cand.startswith(("DE", "US", "NL", "FR", "GB", "CH", "AT", "IE", "LU", "PL")):
                return cand
    except Exception:
        pass
    return None


def parse_instrument_url(raw_url, name=None):
    url = (raw_url or "").strip()
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path
    query = parse_qs(parsed.query)

    if "live.deutsche-boerse.com" in host and "/equity/" in path:
        mic = (query.get("mic") or [""])[0].upper()
        if mic not in ("XETR", "XFRA"):
            raise ValueError("Link Deutsche Börse musi zawierać mic=XETR lub mic=XFRA.")
        isin = (query.get("isin") or [""])[0].upper() or None
        if not isin:
            isin = resolve_deutsche_boerse_isin(url)
        slug = path.rstrip("/").split("/")[-1]
        symbol = (query.get("symbol") or [""])[0].upper() or slug.upper()
        return {
            "name": name or f"{slug.replace('-', ' ').title()} ({'Xetra' if mic == 'XETR' else 'Frankfurt'})",
            "symbol": symbol,
            "isin": isin,
            "mic": mic,
            "exchange": mic,
            "source": "deutsche_boerse",
            "currency": "EUR",
            "url": url,
        }

    if "finance.yahoo.com" in host and "/quote/" in path:
        symbol = urllib.parse.unquote(path.rstrip("/").split("/")[-1]).upper()
        if not symbol:
            raise ValueError("Nie znaleziono symbolu w linku Yahoo Finance.")
        return {
            "name": name or symbol,
            "symbol": symbol,
            "isin": None,
            "mic": None,
            "exchange": None,
            "source": "yahoo",
            "currency": None,
            "url": url,
        }

    if "tradingview.com" in host and "/symbols/" in path:
        raw_symbol = urllib.parse.unquote(path.rstrip("/").split("/")[-1]).upper()
        if ":" in raw_symbol:
            symbol = raw_symbol
        elif "-" in raw_symbol:
            exchange, ticker = raw_symbol.split("-", 1)
            symbol = f"{exchange}:{ticker}"
        else:
            raise ValueError("Link TradingView musi zawierać symbol typu XETR-RHM lub NASDAQ-HELP.")
        exchange, ticker = symbol.split(":", 1)
        mic = "XETR" if exchange in ("XETR", "XETRA") else ("XFRA" if exchange == "XFRA" else exchange)
        return {
            "name": name or f"{ticker} (TradingView)",
            "symbol": symbol,
            "isin": None,
            "mic": mic,
            "exchange": exchange,
            "source": "tradingview",
            "currency": None,
            "url": url,
        }

    raise ValueError("Nieobsługiwane źródło. Wklej link Deutsche Börse (XETR/XFRA), Yahoo Finance lub TradingView.")


# ---------------------------------------------------------------------------
# Yahoo Finance v8 Chart JSON API (keyless, full OHLCV + volume)
# ---------------------------------------------------------------------------

_YAHOO_TF_PARAMS = {
    "1m": ("1m", "5d"),   # up to 5 days of real 1m candles!
    "5m": ("5m", "1mo"),
    "15m": ("15m", "1mo"),
    "1h": ("60m", "1mo"),
}


def fetch_yahoo_candles(symbol, timeframe="1m", range_override=None, include_pre_post=True):
    interval, default_range = _YAHOO_TF_PARAMS[timeframe]
    rng = range_override or default_range
    enc = urllib.parse.quote(symbol, safe="")
    pp = "true" if include_pre_post else "false"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?interval={interval}&range={rng}&includePrePost={pp}"
    root = _http_json(url, timeout=12)
    results = (root.get("chart") or {}).get("result") or []
    if not results:
        err = (root.get("chart") or {}).get("error")
        raise RuntimeError(f"Yahoo brak danych dla {symbol}: {err}")

    res = results[0]
    meta = res.get("meta") or {}
    timestamps = res.get("timestamp") or []
    quotes = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    opens = quotes.get("open") or []
    highs = quotes.get("high") or []
    lows = quotes.get("low") or []
    closes = quotes.get("close") or []
    volumes = quotes.get("volume") or []

    currency = (meta.get("currency") or "").strip() or None
    prev_close = _safe_float(meta.get("chartPreviousClose")) or _safe_float(meta.get("previousClose"))
    day_low = _safe_float(meta.get("regularMarketDayLow"))
    day_high = _safe_float(meta.get("regularMarketDayHigh"))
    exchange = (meta.get("exchangeName") or "").strip() or None
    display_name = (meta.get("longName") or meta.get("shortName") or symbol).strip()
    reg_price = _safe_float(meta.get("regularMarketPrice"))
    reg_time = meta.get("regularMarketTime")
    cum_vol = _safe_float(meta.get("regularMarketVolume"))

    periods = meta.get("currentTradingPeriod") or {}
    reg_period = periods.get("regular") or {}
    reg_start = reg_period.get("start") or 0
    reg_end = reg_period.get("end") or 0

    candles = []
    for i, ts in enumerate(timestamps):
        if ts is None:
            continue
        c = _safe_float(closes[i] if i < len(closes) else None)
        if c is None or c <= 0:
            continue
        o = _safe_float(opens[i] if i < len(opens) else None)
        h = _safe_float(highs[i] if i < len(highs) else None)
        l = _safe_float(lows[i] if i < len(lows) else None)
        v = _safe_float(volumes[i] if i < len(volumes) else None)
        if o is None or o <= 0:
            o = c
        if h is None or h <= 0:
            h = max(o, c)
        if l is None or l <= 0:
            l = min(o, c)
        if v is not None and v < 0:
            v = None

        tag = "REGULAR"
        if reg_start and reg_end:
            # Classify using time-of-day matching regular session UTC window for multi-day ranges!
            reg_start_tod = reg_start % 86400
            reg_end_tod = reg_end % 86400
            bar_tod = int(ts) % 86400
            if reg_start_tod < reg_end_tod:
                if bar_tod < reg_start_tod:
                    tag = "PRE-MARKET"
                elif bar_tod >= reg_end_tod:
                    tag = "AFTER-HOURS"
            else:
                if bar_tod >= reg_end_tod and bar_tod < reg_start_tod:
                    tag = "AFTER-HOURS" if (bar_tod - reg_end_tod) < (reg_start_tod - bar_tod) else "PRE-MARKET"

        bucket_dt = datetime.fromtimestamp(int(ts), tz=timezone.utc).replace(tzinfo=None)
        candles.append({
            "bucket_start": bucket_dt,
            "open": round(o, 6),
            "high": round(h, 6),
            "low": round(l, 6),
            "close": round(c, 6),
            "volume": round(v, 2) if v is not None else None,
            "cum_volume": cum_vol,
            "prev_close": prev_close,
            "day_low": day_low,
            "day_high": day_high,
            "session_tag": tag,
            "currency": currency,
        })

    info = {
        "name": display_name,
        "symbol": (meta.get("symbol") or symbol).upper(),
        "currency": currency,
        "exchange": exchange,
        "last_price": reg_price,
        "prev_close": prev_close,
        "day_low": day_low,
        "day_high": day_high,
        "cum_volume": cum_vol,
        "regular_time": (
            datetime.fromtimestamp(int(reg_time), tz=timezone.utc).replace(tzinfo=None)
            if reg_time else None
        ),
    }
    return info, candles


def search_yahoo(query, limit=8):
    enc = urllib.parse.quote(query.strip(), safe="")
    url = f"https://query2.finance.yahoo.com/v1/finance/search?q={enc}&quotesCount={limit}&newsCount=0"
    data = _http_json(url, timeout=8)
    out = []
    for q in data.get("quotes") or []:
        sym = q.get("symbol")
        if not sym:
            continue
        out.append({
            "symbol": sym,
            "name": q.get("longname") or q.get("shortname") or sym,
            "exchange": q.get("exchDisp") or q.get("exchange"),
            "type": q.get("quoteType"),
            "url": f"https://finance.yahoo.com/quote/{sym}/",
        })
    return out


def resolve_yahoo_instrument(raw_symbol, currency="USD"):
    """
    Resolve a scanner/manual ticker to a verified Yahoo Finance symbol with live candles.
    Respects expected currency so PLN tickers prefer Warsaw (.WA) instead of colliding with US symbols.
    """
    sym = (raw_symbol or "").strip().upper()
    if not sym:
        return None
    cur = (currency or "USD").strip().upper()
    candidates = []
    if "." in sym:
        candidates.append(sym)
    else:
        suffix_map = {
            "PLN": [".WA", ""],
            "EUR": [".DE", ".F", ".PA", ".AS", ".MI", ""],
            "GBP": [".L", ""],
            "CHF": [".SW", ""],
            "DKK": [".CO", ""],
            "SEK": [".ST", ""],
            "NOK": [".OL", ""],
            "JPY": [".T", ""],
        }
        for suf in suffix_map.get(cur, [""]):
            candidates.append(f"{sym}{suf}")
    seen = set()
    for cand in candidates:
        if cand in seen:
            continue
        seen.add(cand)
        try:
            info, candles = fetch_yahoo_candles(cand, timeframe="1m", range_override="1d")
        except Exception:
            continue
        if not candles and info.get("last_price") is None:
            continue
        ret_cur = (info.get("currency") or "").upper()
        # Require currency match when Yahoo reports one (avoid PLN vs USD ticker collisions)
        if cur and ret_cur and ret_cur != cur and not (cur == "GBP" and ret_cur == "GBX"):
            continue
        resolved_sym = (info.get("symbol") or cand).upper()
        return {
            "symbol": resolved_sym,
            "name": (info.get("name") or resolved_sym).strip()[:200],
            "exchange": (info.get("exchange") or "").strip()[:40] or None,
            "currency": ret_cur or cur,
            "url": f"https://finance.yahoo.com/quote/{resolved_sym}/",
        }
    return None


# ---------------------------------------------------------------------------
# Deutsche Boerse native JSON API (keyless, XETR / XFRA by ISIN)
# ---------------------------------------------------------------------------

def fetch_deutsche_boerse_quote(isin, mic="XETR"):
    if not isin:
        raise RuntimeError("Brak ISIN dla instrumentu Deutsche Börse.")
    url = (
        f"https://api.live.deutsche-boerse.com/v1/data/price_information/single"
        f"?isin={urllib.parse.quote(isin.upper())}&mic={urllib.parse.quote(mic.upper())}"
    )
    j = _http_json(url, timeout=10)
    last_price = _safe_float(j.get("lastPrice"))
    if last_price is None or last_price <= 0:
        raise RuntimeError(f"Deutsche Börse zwróciła pusty kurs dla {isin}/{mic}.")

    change_abs = _safe_float(j.get("changeToPrevDayAbsolute")) or 0.0
    closing_prev = _safe_float(j.get("closingPricePrevTradingDay"))
    if abs(change_abs) > 1e-6 and (last_price - change_abs) > 0:
        derived_prev = round(last_price - change_abs, 6)
    else:
        derived_prev = closing_prev

    indicator = (j.get("lastPriceIndicator") or "").strip().upper()
    if indicator == "R":
        session_tag = "RETAIL EXT"
    elif mic.upper() == "XFRA":
        session_tag = "FRANKFURT"
    else:
        session_tag = "XETRA"

    currency = ((j.get("currency") or {}).get("originalValue") or "EUR").strip()
    ts_utc = _parse_iso_to_utc_naive(j.get("timestampLastPrice")) or datetime.now(timezone.utc).replace(tzinfo=None)

    return {
        "last_price": last_price,
        "prev_close": derived_prev,
        "day_low": _safe_float(j.get("dayLow")),
        "day_high": _safe_float(j.get("dayHigh")),
        "cum_volume": _safe_float(j.get("turnoverInPieces")),
        "currency": currency,
        "session_tag": session_tag,
        "timestamp_utc": ts_utc,
        "isin": (j.get("isin") or isin).upper(),
        "mic": (j.get("mic") or mic).upper(),
    }


_db_cache_lock = threading.Lock()
_db_venue_cache = {}     # (isin, mic) -> (epoch_sec, dict)
_db_keydata_cache = {}   # isin -> (epoch_sec, dict)
_DB_VENUE_TTL_SEC = 60
_DB_KEYDATA_TTL_SEC = 900


def _fetch_db_venue(isin, mic, force=False):
    key = (isin.upper(), mic.upper())
    now = time.time()
    if not force:
        with _db_cache_lock:
            cached = _db_venue_cache.get(key)
            if cached and (now - cached[0]) < _DB_VENUE_TTL_SEC:
                return cached[1]

    q_isin = urllib.parse.quote(isin.upper())
    q_mic = urllib.parse.quote(mic.upper())
    pi_url = f"https://api.live.deutsche-boerse.com/v1/data/price_information/single?isin={q_isin}&mic={q_mic}"
    qb_url = f"https://api.live.deutsche-boerse.com/v1/data/quote_box/single?isin={q_isin}&mic={q_mic}"

    try:
        pi = _http_json(pi_url, timeout=10)
    except Exception:
        return None
    if not isinstance(pi, dict):
        return None
    last_price = _safe_float(pi.get("lastPrice"))
    if last_price is None or last_price <= 0:
        return None

    qb = {}
    try:
        raw_qb = _http_json(qb_url, timeout=8)
        if isinstance(raw_qb, dict):
            qb = raw_qb
    except Exception:
        qb = {}

    change_abs = _safe_float(pi.get("changeToPrevDayAbsolute"))
    change_pct = _safe_float(pi.get("changeToPrevDayInPercent"))
    closing_prev = _safe_float(pi.get("closingPricePrevTradingDay"))
    if change_abs is not None and (last_price - change_abs) > 0:
        derived_prev = round(last_price - change_abs, 4)
    else:
        derived_prev = closing_prev

    indicator = (pi.get("lastPriceIndicator") or "").strip().upper()
    if indicator == "R":
        session_tag = "RETAIL EXT"
    elif mic.upper() == "XFRA":
        session_tag = "FRANKFURT"
    else:
        session_tag = "XETRA"

    t_start = (pi.get("tradingTimeStart") or "").strip()
    t_end = (pi.get("tradingTimeEnd") or "").strip()
    trading_hours = f"{t_start[:5]}–{t_end[:5]}" if (t_start and t_end) else None

    bid = _safe_float(qb.get("bidLimit"))
    ask = _safe_float(qb.get("askLimit"))
    bid_size = _safe_float(qb.get("bidSize"))
    ask_size = _safe_float(qb.get("askSize"))
    spread_abs = _safe_float(qb.get("spreadAbsolute"))
    spread_rel = _safe_float(qb.get("spreadRelative"))
    if (bid is None or bid <= 0) and (ask is None or ask <= 0):
        bid = None
        ask = None
        bid_size = None
        ask_size = None
        spread_abs = None
        spread_rel = None

    ts_raw = pi.get("timestampLastPrice") or qb.get("timestamp")
    ts_utc = _parse_iso_to_utc_naive(ts_raw)
    currency = ((pi.get("currency") or {}).get("originalValue") or "EUR").strip()

    out = {
        "mic": (pi.get("mic") or mic).upper(),
        "isin": (pi.get("isin") or isin).upper(),
        "currency": currency,
        "last_price": last_price,
        "prev_close": derived_prev,
        "closing_prev_raw": closing_prev,
        "change_abs": change_abs,
        "change_pct": change_pct,
        "open": _safe_float(qb.get("open")) or _safe_float(pi.get("openingPrice")),
        "day_low": _safe_float(pi.get("dayLow")),
        "day_high": _safe_float(pi.get("dayHigh")),
        "weeks52_low": _safe_float(pi.get("weeks52Low")),
        "weeks52_high": _safe_float(pi.get("weeks52High")),
        "turnover_pieces": _safe_float(pi.get("turnoverInPieces")),
        "turnover_eur": _safe_float(pi.get("turnoverInEur")),
        "fixings": int(pi.get("priceFixings")) if pi.get("priceFixings") is not None else None,
        "bid": bid,
        "ask": ask,
        "bid_size": bid_size,
        "ask_size": ask_size,
        "spread_abs": spread_abs,
        "spread_rel": spread_rel,
        "trading_status": (qb.get("tradingStatus") or pi.get("tradingStatus") or "").strip() or None,
        "trading_hours": trading_hours,
        "last_price_indicator": indicator or None,
        "session_tag": session_tag,
        "timestamp_iso": ts_raw,
        "timestamp_utc": ts_utc.isoformat(timespec="seconds") + "Z" if ts_utc else None,
    }
    with _db_cache_lock:
        _db_venue_cache[key] = (now, out)
    return out


def _fetch_db_key_data(isin, force=False):
    key = isin.upper()
    now = time.time()
    if not force:
        with _db_cache_lock:
            cached = _db_keydata_cache.get(key)
            if cached and (now - cached[0]) < _DB_KEYDATA_TTL_SEC:
                return cached[1]

    url = f"https://api.live.deutsche-boerse.com/v1/data/equity_key_data?isin={urllib.parse.quote(key)}"
    try:
        j = _http_json(url, timeout=10)
    except Exception:
        return None
    if not isinstance(j, dict) or not j:
        return None

    out = {
        "market_cap": _safe_float(j.get("marketCapitalization")),
        "pe_ratio": _safe_float(j.get("priceEarningsRatio")),
        "eps": _safe_float(j.get("winPerShare")),
        "dividend_per_share": _safe_float(j.get("dividendPerShare")),
        "dividend_year": j.get("dividendYear"),
        "dividend_yield": _safe_float(j.get("dividendYield")),
        "beta_250": _safe_float(j.get("beta250")),
        "beta_30": _safe_float(j.get("beta30")),
        "volatility_250": _safe_float(j.get("volatility250")),
        "volatility_30": _safe_float(j.get("volatility30")),
        "sharpe_250": _safe_float(j.get("sharpeRatio250")),
        "sharpe_30": _safe_float(j.get("sharpeRatio30")),
        "alpha_30": _safe_float(j.get("alpha30")),
        "correlation_250": _safe_float(j.get("correlation250")),
        "shares_outstanding": _safe_float(j.get("numberOfShares")),
        "ref_time": j.get("referenceTime") or j.get("timestamp"),
    }
    with _db_cache_lock:
        _db_keydata_cache[key] = (now, out)
    return out


def fetch_deutsche_boerse_snapshot(isin, force=False):
    """Fetch live Deutsche Börse quotes for XETR & XFRA plus equity_key_data (cached)."""
    if not isin:
        return None
    clean_isin = isin.strip().upper()
    xetr = _fetch_db_venue(clean_isin, "XETR", force=force)
    xfra = _fetch_db_venue(clean_isin, "XFRA", force=force)
    key_data = _fetch_db_key_data(clean_isin, force=force)
    if not xetr and not xfra:
        return None
    return {
        "isin": clean_isin,
        "xetr": xetr,
        "xfra": xfra,
        "key_data": key_data,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


# ---------------------------------------------------------------------------
# TradingView global scanner JSON API (keyless, batch multi-timeframe OHLCV)
# ---------------------------------------------------------------------------

_TV_COLUMNS = [
    "name", "description", "currency", "exchange",
    "close", "open", "high", "low", "volume", "change_abs",
    "open|1", "high|1", "low|1", "close|1", "volume|1",
    "open|5", "high|5", "low|5", "close|5", "volume|5",
    "open|15", "high|15", "low|15", "close|15", "volume|15",
    "open|60", "high|60", "low|60", "close|60", "volume|60",
]


def fetch_tradingview_batch(symbols):
    cleaned = [s.strip().upper() for s in symbols if s and s.strip()]
    if not cleaned:
        return {}
    payload = {
        "symbols": {"tickers": cleaned, "query": {"types": []}},
        "columns": _TV_COLUMNS,
    }
    root = _http_json(
        "https://scanner.tradingview.com/global/scan",
        method="POST",
        payload=payload,
        timeout=12,
    )
    out = {}
    for row in root.get("data") or []:
        sym = (row.get("s") or "").upper()
        vals = dict(zip(_TV_COLUMNS, row.get("d") or []))
        close_day = _safe_float(vals.get("close"))
        change_abs = _safe_float(vals.get("change_abs"))
        prev_close = round(close_day - change_abs, 6) if (close_day is not None and change_abs is not None) else None

        bars = {}
        for tf, col_suffix in (("1m", "1"), ("5m", "5"), ("15m", "15"), ("1h", "60")):
            o = _safe_float(vals.get(f"open|{col_suffix}"))
            h = _safe_float(vals.get(f"high|{col_suffix}"))
            l = _safe_float(vals.get(f"low|{col_suffix}"))
            c = _safe_float(vals.get(f"close|{col_suffix}"))
            v = _safe_float(vals.get(f"volume|{col_suffix}"))
            if c is not None and c > 0:
                bars[tf] = {
                    "open": o if (o is not None and o > 0) else c,
                    "high": h if (h is not None and h > 0) else max(o or c, c),
                    "low": l if (l is not None and l > 0) else min(o or c, c),
                    "close": c,
                    "volume": round(v, 2) if (v is not None and v >= 0) else None,
                }

        out[sym] = {
            "symbol": sym,
            "name": vals.get("description") or vals.get("name") or sym,
            "currency": (vals.get("currency") or "").strip() or None,
            "exchange": (vals.get("exchange") or "").strip() or None,
            "last_price": close_day,
            "prev_close": prev_close,
            "day_open": _safe_float(vals.get("open")),
            "day_high": _safe_float(vals.get("high")),
            "day_low": _safe_float(vals.get("low")),
            "cum_volume": _safe_float(vals.get("volume")),
            "bars": bars,
        }
    return out


def preview_instrument(raw_url):
    parsed = parse_instrument_url(raw_url)
    preview = dict(parsed)
    preview["last_price"] = None

    if parsed["source"] == "yahoo":
        info, _ = fetch_yahoo_candles(parsed["symbol"], timeframe="5m", range_override="1d")
        preview["name"] = f"{info['name']} (Yahoo)"
        preview["symbol"] = info["symbol"]
        preview["currency"] = info["currency"]
        preview["exchange"] = info["exchange"]
        preview["last_price"] = info["last_price"]
    elif parsed["source"] == "deutsche_boerse":
        if parsed.get("isin"):
            q = fetch_deutsche_boerse_quote(parsed["isin"], parsed["mic"])
            preview["currency"] = q["currency"]
            preview["last_price"] = q["last_price"]
    elif parsed["source"] == "tradingview":
        batch = fetch_tradingview_batch([parsed["symbol"]])
        tv = batch.get(parsed["symbol"])
        if tv:
            preview["name"] = f"{tv['name']} (TradingView)"
            preview["currency"] = tv["currency"]
            preview["exchange"] = tv["exchange"]
            preview["last_price"] = tv["last_price"]
    return preview


# ---------------------------------------------------------------------------
# Options / Warrants (HEBEL) sentiment — ported from Stock Clock One
# ---------------------------------------------------------------------------

_options_cache_lock = threading.Lock()
_options_cache = {}          # key -> (epoch_sec, dict|None)
_onvista_entity_cache = {}   # isin_or_sym -> entityValue
_yahoo_opt_session = {"cookie": None, "crumb": None, "at": 0.0}
_OPTIONS_CACHE_TTL_SEC = 900.0
_CRUMB_CACHE_TTL_SEC = 3600.0


def _http_get_text(url, timeout=8, cookie=None, accept="application/json"):
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _resolve_onvista_entity(symbol, isin=None):
    key = (isin or (symbol or "").split(".", 1)[0]).upper().strip()
    if not key:
        return None
    with _options_cache_lock:
        if key in _onvista_entity_cache:
            return _onvista_entity_cache[key]
    try:
        enc = urllib.parse.quote(key)
        raw = _http_get_text(f"https://api.onvista.de/api/v1/main/search?searchValue={enc}", timeout=7)
        data = json.loads(raw)
        items = (data.get("instrumentList") or {}).get("list") or []
        for entry in items:
            if (entry.get("entityType") or "").upper() == "STOCK" and entry.get("entityValue"):
                ev = str(entry["entityValue"])
                with _options_cache_lock:
                    _onvista_entity_cache[key] = ev
                return ev
    except Exception:
        return None
    return None


def _pick_nearest_warrant(items):
    fallback = None
    for o in (items or []):
        mat = str(o.get("dateMaturity") or "")[:10]
        strike = _safe_float(o.get("strikeAbs"))
        if strike is not None and strike <= 0:
            strike = None
        lev = _safe_float(o.get("leverage"))
        if lev is not None and lev <= 0:
            lev = None
        if fallback is None and mat:
            fallback = (mat, strike, lev)
        if mat and lev is not None:
            return (mat, strike, round(lev, 2))
    return fallback


def _fetch_onvista_warrants(symbol, isin=None):
    ev = _resolve_onvista_entity(symbol, isin=isin)
    if not ev:
        return None
    base = (
        "https://api.onvista.de/api/v1/derivatives/finder/configuration_query"
        f"?application=WEBSITE&device=DESKTOP&entityTypeUnderlying=STOCK"
        f"&entityValueUnderlying={urllib.parse.quote(ev)}&page=0&perPage=10&sort=dateMaturity&order=ASC"
    )
    try:
        c_data = json.loads(_http_get_text(base + "&queryParameters=entitySubType%3DWARRANT%26idExerciseRight%3D2%26", timeout=8))
        p_data = json.loads(_http_get_text(base + "&queryParameters=entitySubType%3DWARRANT%26idExerciseRight%3D1%26", timeout=8))
    except Exception:
        return None

    call_total = int(c_data.get("total") or 0)
    put_total = int(p_data.get("total") or 0)
    if call_total + put_total <= 0:
        return None

    c_pick = _pick_nearest_warrant(c_data.get("list"))
    p_pick = _pick_nearest_warrant(p_data.get("list"))
    expiries = [x[0] for x in (c_pick, p_pick) if x and x[0]]
    dominant = "CALL" if call_total > put_total else ("PUT" if put_total > call_total else "EVEN")
    total = call_total + put_total
    return {
        "available": True,
        "source_label": "DB/ONV",
        "kind": "HEBEL",
        "metric_unit": "CNT",
        "nearest_expiry": min(expiries) if expiries else "",
        "call_value": call_total,
        "put_value": put_total,
        "call_share_pct": round((call_total / total) * 100.0, 1) if total else 50.0,
        "put_call_ratio": round(put_total / call_total, 2) if call_total > 0 else None,
        "dominant_side": dominant,
        "top_call_strike": c_pick[1] if c_pick else None,
        "top_put_strike": p_pick[1] if p_pick else None,
        "top_call_leverage": c_pick[2] if c_pick else None,
        "top_put_leverage": p_pick[2] if p_pick else None,
    }


def _ensure_yahoo_options_session():
    now = time.time()
    with _options_cache_lock:
        if (
            _yahoo_opt_session["cookie"]
            and _yahoo_opt_session["crumb"]
            and (now - _yahoo_opt_session["at"]) < _CRUMB_CACHE_TTL_SEC
        ):
            return _yahoo_opt_session["cookie"], _yahoo_opt_session["crumb"]
    try:
        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        req = urllib.request.Request("https://fc.yahoo.com", headers={"User-Agent": USER_AGENT})
        try:
            resp = opener.open(req, timeout=6)
            hdrs = resp.headers
        except urllib.error.HTTPError as e:
            hdrs = e.headers
        set_cookies = hdrs.get_all("Set-Cookie") or []
        parts = [c.split(";", 1)[0].strip() for c in set_cookies if "=" in c.split(";", 1)[0]]
        cookie = "; ".join(parts)
        if not cookie:
            return None
        crumb = _http_get_text(
            "https://query1.finance.yahoo.com/v1/test/getcrumb",
            timeout=6,
            cookie=cookie,
            accept="*/*",
        ).strip()
        if not crumb or crumb.startswith("{"):
            return None
        with _options_cache_lock:
            _yahoo_opt_session.update({"cookie": cookie, "crumb": crumb, "at": now})
        return cookie, crumb
    except Exception:
        return None


def _fetch_yahoo_options_chain(symbol):
    sess = _ensure_yahoo_options_session()
    if not sess:
        return None
    cookie, crumb = sess
    url = f"https://query1.finance.yahoo.com/v7/finance/options/{urllib.parse.quote(symbol)}?crumb={urllib.parse.quote(crumb)}"
    try:
        data = json.loads(_http_get_text(url, timeout=8, cookie=cookie))
        res = (((data.get("optionChain") or {}).get("result")) or [None])[0]
        if not res:
            return None
        exp_dates = res.get("expirationDates") or []
        opt_zero = ((res.get("options") or [None])[0]) or {}
        if not exp_dates or not opt_zero:
            return None
        expiry = datetime.fromtimestamp(int(exp_dates[0]), tz=timezone.utc).strftime("%Y-%m-%d")

        def _sum_side(arr):
            oi_sum = vol_sum = 0
            best_score = -1
            best_strike = None
            for item in (arr or []):
                oi = int(item.get("openInterest") or 0)
                vol = int(item.get("volume") or 0)
                oi_sum += oi
                vol_sum += vol
                score = oi if oi > 0 else vol
                if score > best_score:
                    best_score = score
                    best_strike = _safe_float(item.get("strike"))
            return oi_sum, vol_sum, best_strike

        c_oi, c_vol, c_strike = _sum_side(opt_zero.get("calls"))
        p_oi, p_vol, p_strike = _sum_side(opt_zero.get("puts"))
        use_oi = (c_oi + p_oi) > 0
        c_val = c_oi if use_oi else c_vol
        p_val = p_oi if use_oi else p_vol
        if c_val + p_val <= 0:
            return None
        dominant = "CALL" if c_val > p_val else ("PUT" if p_val > c_val else "EVEN")
        total = c_val + p_val
        return {
            "available": True,
            "source_label": "YAHOO",
            "kind": "OI" if use_oi else "VOL",
            "metric_unit": "OI" if use_oi else "VOL",
            "nearest_expiry": expiry,
            "call_value": c_val,
            "put_value": p_val,
            "call_share_pct": round((c_val / total) * 100.0, 1),
            "put_call_ratio": round(p_val / c_val, 2) if c_val > 0 else None,
            "dominant_side": dominant,
            "top_call_strike": c_strike,
            "top_put_strike": p_strike,
            "top_call_leverage": None,
            "top_put_leverage": None,
        }
    except Exception:
        return None


def fetch_options_snapshot(symbol, isin=None, mic=None, exchange=None):
    cache_key = f"{isin or ''}|{mic or ''}|{symbol}"
    now = time.time()
    with _options_cache_lock:
        hit = _options_cache.get(cache_key)
        if hit and (now - hit[0]) < _OPTIONS_CACHE_TTL_SEC:
            return hit[1]

    is_german = bool(
        isin
        or (mic or "").upper() in ("XETR", "XFRA")
        or (exchange or "").upper() in ("XETRA", "XETR", "XFRA", "FRANKFURT")
        or (symbol or "").upper().endswith((".DE", ".F"))
    )
    snap = None
    if is_german:
        snap = _fetch_onvista_warrants(symbol, isin=isin) or _fetch_yahoo_options_chain(symbol)
    else:
        snap = _fetch_yahoo_options_chain(symbol)

    result = snap or {"available": False}
    with _options_cache_lock:
        _options_cache[cache_key] = (now, result)
    return result

