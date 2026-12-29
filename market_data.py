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
