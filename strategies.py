"""
Strategy & quantitative analytics inspired by Revelio-Trading/ai-trading-contest:
  A) Claude-style hourly paper-trading tester with after-cost rolling Safety Switch (ACTIVE / PAUSED)
  B) Gemini-style daily IBS (Internal Bar Strength) + ATR(20) stop reference (with gap-down caveat)
     + Grok-style SMA 50 / 150 / 200 trend regime filter
  C) ChatGPT-style Opening Range Breakout (ORB 30 min) detector with 20-day median activity filter
  D) Claude-style data-completeness quality gate & calendar filters (weekday, settlement, month-end, opex)

Educational / observational analytics only — not automated execution or financial advice.
"""

import calendar
import math
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from config import TIMEFRAME_SECONDS, WARSAW_TZ, to_warsaw


# ---------------------------------------------------------------------------
# D1) Calendar helpers (Gotobi settlement, Month-End, Options Expiration Friday)
# ---------------------------------------------------------------------------

def _is_settlement_day(d: date) -> bool:
    """
    Settlement days: 5, 10, 15, 20, 25, 30 of the month.
    If one falls on a weekend (Sat/Sun), the preceding Friday takes the flag
    (matches Claude's Tokyo Gotobi settlement calendar rule).
    """
    if d.weekday() >= 5:
        return False
    if d.day in (5, 10, 15, 20, 25, 30):
        return True
    if d.weekday() == 4:  # Friday -> check Saturday (+1) and Sunday (+2)
        for delta in (1, 2):
            nxt = d + timedelta(days=delta)
            if nxt.day in (5, 10, 15, 20, 25, 30):
                return True
    return False


def _is_month_end(d: date) -> bool:
    """Last 2 business days of the calendar month."""
    if d.weekday() >= 5:
        return False
    last_day = calendar.monthrange(d.year, d.month)[1]
    biz = []
    for day in range(last_day, 0, -1):
        cand = date(d.year, d.month, day)
        if cand.weekday() < 5:
            biz.append(cand)
            if len(biz) == 2:
                break
    return d in biz


def _is_opex_friday(d: date) -> bool:
    """Third Friday of the month (standard options expiration / triple witching in Mar/Jun/Sep/Dec)."""
    return d.weekday() == 4 and 15 <= d.day <= 21


def classify_calendar_tags(d: date):
    tags = []
    if _is_settlement_day(d):
        tags.append("settlement")
    if _is_month_end(d):
        tags.append("month_end")
    if _is_opex_friday(d):
        tags.append("opex")
    return tags


def matches_day_filter(d: date, day_filter: str = "all") -> bool:
    df = (day_filter or "all").lower()
    if df == "all":
        return True
    if df == "settlement":
        return _is_settlement_day(d)
    if df == "month_end":
        return _is_month_end(d)
    if df == "opex":
        return _is_opex_friday(d)
    if df == "normal":
        return not (_is_settlement_day(d) or _is_month_end(d) or _is_opex_friday(d))
    return True


# ---------------------------------------------------------------------------
# D2) Data-completeness Quality Gate (Claude ready() check)
# ---------------------------------------------------------------------------

def compute_data_quality(candles_asc, timeframe="5m", expected_recent=12, min_history=60):
    """
    Verify there are no missing bars among the last `expected_recent` intervals
    and that minimum history depth is met before trusting intraday signals.
    """
    step = TIMEFRAME_SECONDS.get(timeframe, 300)
    valid = [c for c in candles_asc if c.status == "ok" and c.close is not None and c.bucket_start is not None]
    total = len(valid)
    if total == 0:
        return {
            "ready": False,
            "status": "NO_DATA",
            "total_bars": 0,
            "min_history": min_history,
            "recent_ok": 0,
            "recent_expected": expected_recent,
            "recent_pct": 0.0,
            "gaps_in_recent": expected_recent,
            "has_min_history": False,
        }

    # Check continuity of the last `expected_recent` bar steps (ignore session/weekend breaks > 6 * step)
    tail = valid[-(expected_recent + 1):]
    recent_steps = max(1, len(tail) - 1)
    gaps = 0
    for i in range(1, len(tail)):
        diff = int((tail[i].bucket_start - tail[i - 1].bucket_start).total_seconds())
        if diff > step and diff <= step * 12:
            # Within same active session window -> count missing bars
            gaps += max(1, (diff // step) - 1)

    recent_ok = max(0, expected_recent - gaps) if total >= expected_recent else total
    recent_pct = round(min(100.0, (recent_ok / max(1, expected_recent)) * 100.0), 1)
    has_min = total >= min_history
    is_ready = has_min and gaps == 0 and total >= expected_recent

    status = "OK" if is_ready else ("GAPS" if gaps > 0 else "WARMUP")
    return {
        "ready": is_ready,
        "status": status,
        "total_bars": total,
        "min_history": min_history,
        "recent_ok": min(recent_ok, expected_recent),
        "recent_expected": expected_recent,
        "recent_pct": recent_pct,
        "gaps_in_recent": gaps,
        "has_min_history": has_min,
    }


# ---------------------------------------------------------------------------
# B) Gemini Daily IBS + ATR(20) + Grok SMA 50/150/200 Trend Regime
# ---------------------------------------------------------------------------

def _sma(values, period):
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def compute_daily_indicators(daily_bars):
    """
    Compute:
      - IBS = (close - low) / (high - low) on latest daily bar + 5-day average
      - ATR(20) + % of price + educational 2.5 * ATR stop reference (with gap-down caveat)
      - Grok SMA 50 / 150 / 200 trend regime (0/3 .. 3/3 bullish)
      - 20d annualized realized volatility & 52w position
    """
    if not daily_bars:
        return {"available": False}

    bars = [b for b in daily_bars if b.get("close") is not None and b.get("high") is not None and b.get("low") is not None]
    if not bars:
        return {"available": False}

    closes = [b["close"] for b in bars]
    last = bars[-1]
    last_close = last["close"]
    last_date = last["date"]

    # IBS (Internal Bar Strength)
    ibs_series = []
    for b in bars:
        rng = b["high"] - b["low"]
        if rng > 0:
            val = (b["close"] - b["low"]) / rng
            ibs_series.append(max(0.0, min(1.0, val)))
        else:
            ibs_series.append(0.5)
    ibs_latest = round(ibs_series[-1], 3) if ibs_series else None
    ibs_5d = round(sum(ibs_series[-5:]) / min(5, len(ibs_series)), 3) if ibs_series else None

    if ibs_latest is None:
        ibs_signal = "neutral"
    elif ibs_latest < 0.20:
        ibs_signal = "dip_reversion"  # Gemini equity mean-reversion zone
    elif ibs_latest > 0.80:
        ibs_signal = "strong_momentum"  # Gemini momentum / breakout zone
    elif ibs_latest > 0.50:
        ibs_signal = "upper_half"
    else:
        ibs_signal = "lower_half"

    # ATR(20)
    trs = []
    for i in range(len(bars)):
        h, l = bars[i]["high"], bars[i]["low"]
        if i == 0:
            trs.append(h - l)
        else:
            pc = bars[i - 1]["close"]
            trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    atr_n = 20
    atr20 = (sum(trs[-atr_n:]) / atr_n) if len(trs) >= atr_n else (sum(trs) / len(trs) if trs else None)
    atr20_pct = round((atr20 / last_close) * 100.0, 2) if (atr20 is not None and last_close > 0) else None
    stop_dist = round(2.5 * atr20, 4) if atr20 is not None else None
    stop_ref_price = round(last_close - stop_dist, 4) if stop_dist is not None else None
    stop_ref_pct = round((stop_dist / last_close) * 100.0, 2) if (stop_dist is not None and last_close > 0) else None

    # Grok SMA 50 / 150 / 200 trend regime
    sma50 = _sma(closes, 50)
    sma150 = _sma(closes, 150)
    sma200 = _sma(closes, 200)
    checks = []
    if sma50 is not None:
        checks.append(last_close > sma50)
    if sma150 is not None:
        checks.append(last_close > sma150)
    if sma200 is not None:
        checks.append(last_close > sma200)
    regime_score = sum(1 for x in checks if x)
    regime_max = len(checks)
    regime_alloc_pct = round((regime_score / regime_max) * 100) if regime_max else None

    # 20d realized volatility & 52w range
    rets = []
    for i in range(max(1, len(closes) - 20), len(closes)):
        if closes[i - 1] > 0:
            rets.append((closes[i] - closes[i - 1]) / closes[i - 1])
    vol_ann_pct = round(statistics.pstdev(rets) * math.sqrt(252) * 100.0, 1) if len(rets) >= 5 else None

    high_52w = max(b["high"] for b in bars[-252:])
    low_52w = min(b["low"] for b in bars[-252:])
    pos_52w_pct = round(((last_close - low_52w) / (high_52w - low_52w)) * 100.0, 1) if high_52w > low_52w else 50.0

    # Daily change
    prev_close = bars[-2]["close"] if len(bars) >= 2 else None
    daily_chg_pct = round(((last_close - prev_close) / prev_close) * 100.0, 2) if (prev_close and prev_close > 0) else None

    return {
        "available": True,
        "as_of_date": last_date,
        "bars_count": len(bars),
        "last_close": round(last_close, 4),
        "daily_change_pct": daily_chg_pct,
        "ibs": ibs_latest,
        "ibs_5d_avg": ibs_5d,
        "ibs_signal": ibs_signal,
        "ibs_recent": [round(x, 3) for x in ibs_series[-10:]],
        "atr20": round(atr20, 4) if atr20 is not None else None,
        "atr20_pct": atr20_pct,
        "stop_2_5_atr_price": stop_ref_price,
        "stop_2_5_atr_pct": stop_ref_pct,
        "gap_caveat": True,
        "sma50": round(sma50, 4) if sma50 is not None else None,
        "sma150": round(sma150, 4) if sma150 is not None else None,
        "sma200": round(sma200, 4) if sma200 is not None else None,
        "above_sma50": (last_close > sma50) if sma50 is not None else None,
        "above_sma150": (last_close > sma150) if sma150 is not None else None,
        "above_sma200": (last_close > sma200) if sma200 is not None else None,
        "regime_score": regime_score,
        "regime_max": regime_max,
        "regime_alloc_pct": regime_alloc_pct,
        "vol_annualized_pct": vol_ann_pct,
        "high_52w": round(high_52w, 4),
        "low_52w": round(low_52w, 4),
        "pos_52w_pct": pos_52w_pct,
    }


# ---------------------------------------------------------------------------
# C) ChatGPT Opening Range Breakout (ORB 30 min) detector
# ---------------------------------------------------------------------------

def _regular_bars_for_day(rows, market_tz):
    reg = [r for r in rows if (r.session_tag or "REGULAR").upper() in ("REGULAR", "XETRA", "FRANKFURT", "TV LIVE", "TV LAST")]
    return reg if reg else rows


def compute_orb_30m(window_candles_serialized, all_candles_asc, market_tz, timeframe="5m"):
    """
    First 30 minutes of the REGULAR session defines the Opening Range:
      - 1m -> 30 bars, 5m -> 6 bars, 15m -> 2 bars.
    Detects:
      - orb_high, orb_low, width & width %
      - median width % across up to 20 prior sessions in DB
      - first breakout close outside range with body >= 50% of candle range
    """
    bars_needed_map = {"1m": 30, "5m": 6, "15m": 2, "1h": 1}
    need = bars_needed_map.get(timeframe, 6)
    if timeframe == "1h" or not window_candles_serialized:
        return {"available": False, "reason": "timeframe_unsupported" if timeframe == "1h" else "no_data"}

    # Build index map of regular bars in the active window
    reg_indices = [
        idx for idx, c in enumerate(window_candles_serialized)
        if (c.get("session_tag") or "REGULAR").upper() in ("REGULAR", "XETRA", "FRANKFURT", "TV LIVE", "TV LAST")
    ]
    if len(reg_indices) < need:
        return {"available": False, "reason": "forming", "bars_have": len(reg_indices), "bars_needed": need}

    orb_idxs = reg_indices[:need]
    orb_bars = [window_candles_serialized[i] for i in orb_idxs]
    orb_high = max((b.get("high") if b.get("high") is not None else b.get("close")) for b in orb_bars)
    orb_low = min((b.get("low") if b.get("low") is not None else b.get("close")) for b in orb_bars)
    mid = (orb_high + orb_low) / 2.0
    width = orb_high - orb_low
    width_pct = (width / mid * 100.0) if mid > 0 else 0.0

    # Prior sessions' 30m opening range widths for 20-day median comparison
    by_day = defaultdict(list)
    for c in all_candles_asc:
        if c.status != "ok" or c.close is None:
            continue
        loc = c.bucket_start.replace(tzinfo=timezone.utc).astimezone(market_tz)
        by_day[loc.strftime("%Y-%m-%d")].append(c)

    sorted_days = sorted(by_day.keys())
    active_day = None
    if orb_bars[0].get("bucket_start"):
        try:
            dt0 = datetime.fromisoformat(orb_bars[0]["bucket_start"].replace("Z", "+00:00")).astimezone(market_tz)
            active_day = dt0.strftime("%Y-%m-%d")
        except ValueError:
            pass

    prior_widths = []
    for d_str in sorted_days:
        if active_day and d_str >= active_day:
            continue
        r_rows = _regular_bars_for_day(by_day[d_str], market_tz)
        if len(r_rows) >= need:
            slice_r = r_rows[:need]
            hi = max((x.high if x.high is not None else x.close) for x in slice_r)
            lo = min((x.low if x.low is not None else x.close) for x in slice_r)
            m = (hi + lo) / 2.0
            if m > 0:
                prior_widths.append((hi - lo) / m * 100.0)

    prior_widths = prior_widths[-20:]
    median_width_pct = statistics.median(prior_widths) if prior_widths else None
    is_active = (width_pct >= median_width_pct) if median_width_pct is not None else None
    ratio_vs_median = round(width_pct / median_width_pct, 2) if (median_width_pct and median_width_pct > 0) else None

    # Find first breakout close outside [orb_low, orb_high] with body >= 50% of candle range
    breakout = None
    for idx in reg_indices[need:]:
        b = window_candles_serialized[idx]
        o, h, l, c = b.get("open"), b.get("high"), b.get("low"), b.get("close")
        if None in (o, h, l, c):
            continue
        rng = h - l
        body = abs(c - o)
        body_ratio = (body / rng) if rng > 0 else 0.0
        if c > orb_high and c > o and body_ratio >= 0.5:
            breakout = {
                "direction": "UP",
                "index": idx,
                "seq": b.get("seq"),
                "price": c,
                "bucket_start": b.get("bucket_start"),
                "body_ratio_pct": round(body_ratio * 100.0, 1),
            }
            break
        if c < orb_low and c < o and body_ratio >= 0.5:
            breakout = {
                "direction": "DOWN",
                "index": idx,
                "seq": b.get("seq"),
                "price": c,
                "bucket_start": b.get("bucket_start"),
                "body_ratio_pct": round(body_ratio * 100.0, 1),
            }
            break

    return {
        "available": True,
        "timeframe": timeframe,
        "session_date": active_day,
        "start_index": orb_idxs[0],
        "end_index": orb_idxs[-1],
        "bars_count": len(orb_idxs),
        "orb_high": round(orb_high, 4),
        "orb_low": round(orb_low, 4),
        "width": round(width, 4),
        "width_pct": round(width_pct, 3),
        "median_20d_width_pct": round(median_width_pct, 3) if median_width_pct is not None else None,
        "prior_days_sample": len(prior_widths),
        "ratio_vs_median": ratio_vs_median,
        "is_active_range": is_active,
        "breakout": breakout,
    }


# ---------------------------------------------------------------------------
# A) Claude-style Hourly Paper-Trading Tester + Safety Switch + Risk Metrics
# ---------------------------------------------------------------------------

def _parse_hm(hm_str, default_h, default_m):
    try:
        parts = (hm_str or "").strip().split(":")
        h = max(0, min(23, int(parts[0])))
        m = max(0, min(59, int(parts[1]))) if len(parts) > 1 else 0
        return h * 60 + m
    except Exception:
        return default_h * 60 + default_m


def _compute_risk_metrics(returns_frac, start_equity=10000.0):
    """
    Compute contest-grade risk metrics from a sequence of per-trade fractional returns.
    """
    n = len(returns_frac)
    if n == 0:
        return {
            "trades": 0,
            "ending_equity": start_equity,
            "total_return_pct": 0.0,
            "win_rate_pct": 0.0,
            "avg_trade_bp": 0.0,
            "max_drawdown_pct": 0.0,
            "calmar": None,
            "sharpe": None,
            "sortino": None,
            "profit_factor": None,
            "max_win_streak": 0,
            "max_loss_streak": 0,
        }

    equity = start_equity
    peak = equity
    max_dd = 0.0
    wins = 0
    gross_gain = 0.0
    gross_loss = 0.0
    w_streak = l_streak = max_w = max_l = 0

    for r in returns_frac:
        equity *= (1.0 + r)
        if equity > peak:
            peak = equity
        if peak > 0:
            dd = (peak - equity) / peak
            if dd > max_dd:
                max_dd = dd
        if r > 0:
            wins += 1
            gross_gain += r
            w_streak += 1
            l_streak = 0
            max_w = max(max_w, w_streak)
        elif r < 0:
            gross_loss += abs(r)
            l_streak += 1
            w_streak = 0
            max_l = max(max_l, l_streak)
        else:
            w_streak = l_streak = 0

    total_ret = (equity / start_equity - 1.0) * 100.0
    mean_r = sum(returns_frac) / n
    std_r = statistics.pstdev(returns_frac) if n >= 2 else 0.0
    downside = [r for r in returns_frac if r < 0]
    down_std = math.sqrt(sum(r * r for r in downside) / n) if downside else 0.0

    # Annualize assuming ~252 trading sessions/year
    ann_factor = math.sqrt(252)
    sharpe = round((mean_r / std_r) * ann_factor, 2) if std_r > 1e-12 else None
    sortino = round((mean_r / down_std) * ann_factor, 2) if down_std > 1e-12 else None
    max_dd_pct = round(max_dd * 100.0, 2)
    calmar = round((total_ret / max_dd_pct), 2) if max_dd_pct > 0.01 else None
    pf = round(gross_gain / gross_loss, 2) if gross_loss > 1e-12 else None

    return {
        "trades": n,
        "ending_equity": round(equity, 2),
        "total_return_pct": round(total_ret, 2),
        "win_rate_pct": round((wins / n) * 100.0, 1),
        "avg_trade_bp": round(mean_r * 10000.0, 1),
        "max_drawdown_pct": max_dd_pct,
        "calmar": calmar,
        "sharpe": sharpe,
        "sortino": sortino,
        "profit_factor": pf,
        "max_win_streak": max_w,
        "max_loss_streak": max_l,
    }


def run_hourly_paper_backtest(
    candles_asc,
    start_hm="10:00",
    end_hm="11:30",
    direction="long",
    weekdays=(0, 1, 2, 3, 4),
    day_filter="all",
    cost_bp=10.0,
    stop_loss_pct=1.0,
    switch_window=20,
    start_equity=10000.0,
):
    """
    Replays a time-window rule in Europe/Warsaw time with strict bar ordering (zero look-ahead):
      - Entry at open of the first candle at/after `start_hm`.
      - Stop-loss checked intrabar against candle low (long) or high (short).
      - Exit at close of the last candle strictly inside [start_hm, end_hm].
      - Deducts round-trip cost `cost_bp` basis points (1 bp = 0.01%).
      - Claude-style Safety Switch: before taking trade k, checks rolling sum of the
        previous `switch_window` paper trade returns (after costs!). If sum <= 0 -> PAUSED.
    """
    s_min = _parse_hm(start_hm, 10, 0)
    e_min = _parse_hm(end_hm, 11, 30)
    if e_min <= s_min:
        e_min = min(23 * 60 + 59, s_min + 60)

    is_short = (direction or "long").lower() == "short"
    cost_frac = max(0.0, float(cost_bp)) / 10000.0
    sl_frac = max(0.0, float(stop_loss_pct)) / 100.0
    sw_n = max(3, int(switch_window))
    wd_set = set(int(w) for w in weekdays) if weekdays else {0, 1, 2, 3, 4}

    by_day = defaultdict(list)
    for c in candles_asc:
        if c.status != "ok" or c.close is None or c.bucket_start is None:
            continue
        w = to_warsaw(c.bucket_start)
        if w is None:
            continue
        by_day[w.date()].append((w, c))

    paper_history = []  # fractional after-cost returns of ALL signals
    raw_rets = []
    guarded_rets = []
    trades = []
    equity_raw = start_equity
    equity_guarded = start_equity
    curve = []
    paused_skipped = 0

    for d_obj in sorted(by_day.keys()):
        if d_obj.weekday() not in wd_set:
            continue
        if not matches_day_filter(d_obj, day_filter):
            continue

        day_bars = [
            (w, c) for (w, c) in by_day[d_obj]
            if s_min <= (w.hour * 60 + w.minute) < e_min
        ]
        if not day_bars:
            continue

        entry_w, entry_c = day_bars[0]
        entry_price = entry_c.open if (entry_c.open is not None and entry_c.open > 0) else entry_c.close
        if not entry_price or entry_price <= 0:
            continue

        exit_w, exit_c = day_bars[-1]
        exit_price = exit_c.close
        exit_reason = "TIME"

        # Intrabar stop-loss check (conservative)
        if sl_frac > 0:
            for bw, bc in day_bars:
                if not is_short:
                    sl_lvl = entry_price * (1.0 - sl_frac)
                    lo = bc.low if bc.low is not None else bc.close
                    if lo is not None and lo <= sl_lvl:
                        exit_price = sl_lvl
                        exit_w = bw
                        exit_reason = "STOP"
                        break
                else:
                    sl_lvl = entry_price * (1.0 + sl_frac)
                    hi = bc.high if bc.high is not None else bc.close
                    if hi is not None and hi >= sl_lvl:
                        exit_price = sl_lvl
                        exit_w = bw
                        exit_reason = "STOP"
                        break

        raw_move = ((exit_price - entry_price) / entry_price) * (-1.0 if is_short else 1.0)
        net_ret = raw_move - cost_frac

        # Claude safety switch evaluated BEFORE taking this trade (no look-ahead!)
        if len(paper_history) < 3:
            sw_state = "WARMUP"
            take_trade = True
        else:
            recent_sum = sum(paper_history[-sw_n:])
            if recent_sum > 0:
                sw_state = "ACTIVE"
                take_trade = True
            else:
                sw_state = "PAUSED"
                take_trade = False

        paper_history.append(net_ret)
        raw_rets.append(net_ret)
        equity_raw *= (1.0 + net_ret)

        if take_trade:
            guarded_rets.append(net_ret)
            equity_guarded *= (1.0 + net_ret)
        else:
            paused_skipped += 1

        curve.append({
            "date": d_obj.strftime("%Y-%m-%d"),
            "raw_equity": round(equity_raw, 2),
            "guarded_equity": round(equity_guarded, 2),
            "switch_state": sw_state,
        })
        trades.append({
            "date": d_obj.strftime("%Y-%m-%d"),
            "weekday": d_obj.strftime("%a"),
            "tags": classify_calendar_tags(d_obj),
            "entry_time": entry_w.strftime("%H:%M"),
            "exit_time": exit_w.strftime("%H:%M"),
            "entry_price": round(entry_price, 4),
            "exit_price": round(exit_price, 4),
            "exit_reason": exit_reason,
            "bars": len(day_bars),
            "gross_bp": round(raw_move * 10000.0, 1),
            "net_bp": round(net_ret * 10000.0, 1),
            "net_pct": round(net_ret * 100.0, 3),
            "switch_state": sw_state,
            "taken": take_trade,
        })

    # Current live switch state (after the most recent historical signal)
    if len(paper_history) < 3:
        current_switch = "WARMUP"
        rolling_sum_bp = round(sum(paper_history) * 10000.0, 1)
    else:
        rolling_sum = sum(paper_history[-sw_n:])
        current_switch = "ACTIVE" if rolling_sum > 0 else "PAUSED"
        rolling_sum_bp = round(rolling_sum * 10000.0, 1)

    return {
        "params": {
            "start_hm": start_hm,
            "end_hm": end_hm,
            "direction": "short" if is_short else "long",
            "weekdays": sorted(wd_set),
            "day_filter": day_filter,
            "cost_bp": cost_bp,
            "stop_loss_pct": stop_loss_pct,
            "switch_window": sw_n,
            "start_equity": start_equity,
        },
        "safety_switch": {
            "status": current_switch,
            "rolling_window": sw_n,
            "samples_in_window": min(len(paper_history), sw_n),
            "rolling_sum_bp": rolling_sum_bp,
            "paused_skipped": paused_skipped,
        },
        "raw_metrics": _compute_risk_metrics(raw_rets, start_equity),
        "guarded_metrics": _compute_risk_metrics(guarded_rets, start_equity),
        "equity_curve": curve,
        "trades": list(reversed(trades)),  # newest first for UI table
    }
