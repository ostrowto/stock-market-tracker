from collections import defaultdict
from datetime import datetime, timedelta, timezone

from config import (
    TIMEFRAMES,
    WARSAW_TZ,
    WINDOW_SIZE,
    resolve_market_profile,
    to_iso_utc,
    to_warsaw,
)


def compute_direction(open_price, close_price, prev_close=None):
    """Return 2=up, 1=down, 0=flat. Compares close vs open (standard candle color)."""
    if close_price is None:
        return None
    ref = open_price if open_price is not None else prev_close
    if ref is None:
        return 0
    eps = max(1e-9, abs(ref) * 1e-7)
    if close_price > ref + eps:
        return 2
    if close_price < ref - eps:
        return 1
    return 0


def _body_change_pct(row):
    if row.open is not None and row.open > 0 and row.close is not None:
        return ((row.close - row.open) / row.open) * 100.0
    return None


def _serialize_candle(row, seq_no, in_window, prev_close_price=None):
    step_change_pct = None
    if prev_close_price and row.close is not None and prev_close_price > 0:
        step_change_pct = round(((row.close - prev_close_price) / prev_close_price) * 100.0, 4)

    body_change_abs = None
    body_change_pct = None
    if row.open is not None and row.close is not None:
        body_change_abs = round(row.close - row.open, 6)
        if row.open > 0:
            body_change_pct = round(((row.close - row.open) / row.open) * 100.0, 4)

    direction = row.direction if row.direction is not None else compute_direction(row.open, row.close, prev_close_price)
    w_dt = to_warsaw(row.bucket_start)

    return {
        "id": row.id,
        "candle_uid": getattr(row, "candle_uid", None),
        "seq": seq_no,
        "in_window": in_window,
        "bucket_start": to_iso_utc(row.bucket_start),
        "warsaw_hour": w_dt.hour if w_dt else None,
        "warsaw_date": w_dt.strftime("%Y-%m-%d") if w_dt else None,
        "open": row.open,
        "high": row.high,
        "low": row.low,
        "close": row.close,
        "volume": row.volume,
        "cum_volume": row.cum_volume,
        "direction": direction,
        "body_change_abs": body_change_abs,
        "body_change_pct": body_change_pct,
        "step_change_pct": step_change_pct,
        "prev_close": row.prev_close,
        "day_low": row.day_low,
        "day_high": row.day_high,
        "session_tag": row.session_tag,
        "currency": row.currency,
        "ingest_origin": getattr(row, "ingest_origin", "pull"),
        "status": row.status,
        "updated_at": to_iso_utc(row.updated_at),
    }


def _aggregate_phase_stats(rows, market_tz=None):
    tz = market_tz or WARSAW_TZ
    buckets = defaultdict(lambda: {
        "up": 0, "down": 0, "flat": 0,
        "up_pcts": [], "down_pcts": [],
        "vol": 0.0, "has_vol": False,
        "times_local": [], "dates_local": set(),
        "times_warsaw": [],
    })
    for c in rows:
        tag = (c.session_tag or "REGULAR").upper()
        b = buckets[tag]
        d = c.direction if c.direction is not None else compute_direction(c.open, c.close)
        pct = _body_change_pct(c)
        if d == 2:
            b["up"] += 1
            if pct is not None:
                b["up_pcts"].append(pct)
        elif d == 1:
            b["down"] += 1
            if pct is not None:
                b["down_pcts"].append(pct)
        else:
            b["flat"] += 1
        if c.volume is not None and c.volume >= 0:
            b["vol"] += c.volume
            b["has_vol"] = True
        if c.bucket_start is not None:
            loc = c.bucket_start.replace(tzinfo=timezone.utc).astimezone(tz)
            w = to_warsaw(c.bucket_start)
            b["times_local"].append(loc)
            b["dates_local"].add(loc.strftime("%Y-%m-%d"))
            if w is not None:
                b["times_warsaw"].append(w)

    order = ("PRE-MARKET", "REGULAR", "XETRA", "FRANKFURT", "RETAIL EXT", "TV LIVE", "TV LAST", "AFTER-HOURS")
    keys = sorted(buckets.keys(), key=lambda k: (order.index(k) if k in order else 99, k))
    out = []
    for k in keys:
        b = buckets[k]
        n = b["up"] + b["down"] + b["flat"]
        dates_sorted = sorted(b["dates_local"])
        t_loc = sorted(b["times_local"])
        t_war = sorted(b["times_warsaw"])
        out.append({
            "phase": k,
            "count": n,
            "up": b["up"],
            "down": b["down"],
            "flat": b["flat"],
            "up_pct": round(b["up"] / n * 100.0, 1) if n else 0.0,
            "down_pct": round(b["down"] / n * 100.0, 1) if n else 0.0,
            "avg_up_pct": round(sum(b["up_pcts"]) / len(b["up_pcts"]), 3) if b["up_pcts"] else None,
            "avg_down_pct": round(sum(b["down_pcts"]) / len(b["down_pcts"]), 3) if b["down_pcts"] else None,
            "volume": round(b["vol"], 2) if b["has_vol"] else None,
            "date_from": dates_sorted[0] if dates_sorted else None,
            "date_to": dates_sorted[-1] if dates_sorted else None,
            "start_local": t_loc[0].strftime("%H:%M") if t_loc else None,
            "end_local": t_loc[-1].strftime("%H:%M") if t_loc else None,
            "tz_abbr": t_loc[-1].strftime("%Z") if t_loc else None,
            "start_warsaw": t_war[0].strftime("%H:%M") if t_war else None,
            "end_warsaw": t_war[-1].strftime("%H:%M") if t_war else None,
        })
    return out


def compute_window_stats(
    candles_asc,
    window_size=WINDOW_SIZE,
    mode="rolling",
    market_tz=None,
    session_date_str=None,
):
    """
    mode='rolling' -> active window = latest `window_size` valid candles; older = archived.
    mode='session' -> active window = ALL valid candles of the latest (or requested) trading day
                      in the exchange's local timezone (including PRE-MARKET & AFTER-HOURS!).
                      Previous trading days = archived.
    """
    valid = [c for c in candles_asc if c.status == "ok" and c.close is not None]
    total_count = len(valid)
    active_session_date = None
    tz = market_tz or WARSAW_TZ

    if mode == "session" and total_count > 0:
        if session_date_str:
            active_session_date = session_date_str
        else:
            last_local = valid[-1].bucket_start.replace(tzinfo=timezone.utc).astimezone(tz)
            active_session_date = last_local.strftime("%Y-%m-%d")

        archived_rows = []
        window_rows = []
        for c in valid:
            local_d = c.bucket_start.replace(tzinfo=timezone.utc).astimezone(tz).strftime("%Y-%m-%d")
            if local_d == active_session_date:
                window_rows.append(c)
            elif local_d < active_session_date:
                archived_rows.append(c)
    else:
        if total_count > window_size:
            archived_rows = valid[:-window_size]
            window_rows = valid[-window_size:]
        else:
            archived_rows = []
            window_rows = valid

    up_count = 0
    down_count = 0
    flat_count = 0
    up_pcts = []
    down_pcts = []
    closes = []
    highs = []
    lows = []
    volumes = []

    for c in window_rows:
        d = c.direction if c.direction is not None else compute_direction(c.open, c.close)
        pct = _body_change_pct(c)
        if d == 2:
            up_count += 1
            if pct is not None:
                up_pcts.append(pct)
        elif d == 1:
            down_count += 1
            if pct is not None:
                down_pcts.append(pct)
        else:
            flat_count += 1

        if c.close is not None:
            closes.append(c.close)
        highs.append(c.high if c.high is not None else c.close)
        lows.append(c.low if c.low is not None else c.close)
        if c.volume is not None and c.volume >= 0:
            volumes.append(c.volume)

    w_count = len(window_rows)
    w_open = (window_rows[0].open if window_rows[0].open is not None else window_rows[0].close) if w_count else None
    w_close = window_rows[-1].close if w_count else None
    w_change_abs = round(w_close - w_open, 6) if w_open is not None and w_close is not None else None
    w_change_pct = round(((w_close - w_open) / w_open) * 100.0, 4) if w_open and w_close is not None else None

    streak_dir = None
    streak_len = 0
    for c in reversed(window_rows):
        d = c.direction if c.direction is not None else compute_direction(c.open, c.close)
        if streak_dir is None:
            streak_dir = d
            streak_len = 1
        elif d == streak_dir:
            streak_len += 1
        else:
            break

    # Serialize with accurate chronological seq numbers and step % (newer vs older)
    window_ids = {id(c) for c in window_rows}
    serialized_window = []
    serialized_archived = []
    prev_c = None
    for idx, row in enumerate(valid, start=1):
        in_win = id(row) in window_ids
        if mode == "session" and not in_win and row.bucket_start.replace(tzinfo=timezone.utc).astimezone(tz).strftime("%Y-%m-%d") > (active_session_date or "9999"):
            prev_c = row
            continue
        item = _serialize_candle(
            row,
            seq_no=idx,
            in_window=in_win,
            prev_close_price=prev_c.close if prev_c else None,
        )
        if in_win:
            serialized_window.append(item)
        else:
            serialized_archived.append(item)
        prev_c = row

    return {
        "mode": mode,
        "session_date": active_session_date,
        "window_size": window_size if mode == "rolling" else w_count,
        "total_count": total_count,
        "window_count": w_count,
        "archived_count": len(archived_rows),
        "window_full": (w_count >= window_size) if mode == "rolling" else True,
        "up_count": up_count,
        "down_count": down_count,
        "flat_count": flat_count,
        "up_pct": round((up_count / w_count) * 100.0, 1) if w_count else 0.0,
        "down_pct": round((down_count / w_count) * 100.0, 1) if w_count else 0.0,
        "flat_pct": round((flat_count / w_count) * 100.0, 1) if w_count else 0.0,
        "avg_up_pct": round(sum(up_pcts) / len(up_pcts), 3) if up_pcts else None,
        "avg_down_pct": round(sum(down_pcts) / len(down_pcts), 3) if down_pcts else None,
        "window_open": w_open,
        "window_close": w_close,
        "window_change_abs": w_change_abs,
        "window_change_pct": w_change_pct,
        "window_high": max(highs) if highs else None,
        "window_low": min(lows) if lows else None,
        "avg_close": round(sum(closes) / len(closes), 4) if closes else None,
        "total_volume": round(sum(volumes), 2) if volumes else None,
        "avg_volume": round(sum(volumes) / len(volumes), 2) if volumes else None,
        "volume_bars": len(volumes),
        "streak_direction": streak_dir,
        "streak_length": streak_len,
        "phases": _aggregate_phase_stats(window_rows, market_tz=tz),
        "window_start": serialized_window[0]["bucket_start"] if serialized_window else None,
        "window_end": serialized_window[-1]["bucket_start"] if serialized_window else None,
        "window_candles": serialized_window,
        "archived_candles": list(reversed(serialized_archived)),
    }


def compute_hourly_pattern(candles_asc, days=7, weekday=None, day_filter="all", scope=None):
    """
    Group candles by hour of day in Europe/Warsaw time (00..23).
    Scopes:
      - 'today': strictly current calendar date in Europe/Warsaw (never mixes yesterday!)
      - 'prev_session': strictly the most recent calendar date < today with valid candles
      - 'rolling': rolling last `days` * 24h ending now
      - 'all': all available valid candles
    When `scope` is None: days == 1 -> 'today', days == 0 -> 'all', else -> 'rolling'.
    Supports optional calendar filtering:
      - weekday: None (all) or 0..6 (Mon..Sun)
      - day_filter: 'all' | 'settlement' (5/10/15/20/25/30) | 'month_end' | 'opex' | 'normal'
    """
    from strategies import matches_day_filter

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    now_pl = to_warsaw(now_utc)
    today_pl = now_pl.date()

    scope_clean = (scope or "").strip().lower()
    if scope_clean in ("today", "prev_session", "rolling", "all"):
        effective_scope = scope_clean
    elif days == 1:
        effective_scope = "today"
    elif not days or days <= 0:
        effective_scope = "all"
    else:
        effective_scope = "rolling"

    cutoff = (now_utc - timedelta(days=days)) if (effective_scope == "rolling" and days and days > 0) else None

    # First pass for prev_session: find most recent Warsaw date strictly before today with valid candles.
    prev_session_date = None
    for c in candles_asc:
        if c.status != "ok" or c.close is None:
            continue
        w = to_warsaw(c.bucket_start)
        if w is None or w > now_pl:
            continue
        if w.date() < today_pl:
            if prev_session_date is None or w.date() > prev_session_date:
                prev_session_date = w.date()

    hours = {
        h: {
            "hour": h,
            "days": set(),
            "up": 0,
            "down": 0,
            "flat": 0,
            "up_pcts": [],
            "down_pcts": [],
            "net_pcts": [],
            "vol": 0.0,
            "has_vol": False,
        }
        for h in range(24)
    }

    matched_dates = set()
    first_dt_pl = None
    last_dt_pl = None

    for c in candles_asc:
        if c.status != "ok" or c.close is None:
            continue
        w = to_warsaw(c.bucket_start)
        if w is None or w > now_pl:
            continue
        if effective_scope == "today":
            if w.date() != today_pl:
                continue
        elif effective_scope == "prev_session":
            if prev_session_date is None or w.date() != prev_session_date:
                continue
        elif cutoff and c.bucket_start < cutoff:
            continue
        if weekday is not None and w.weekday() != weekday:
            continue
        if day_filter and day_filter != "all" and not matches_day_filter(w.date(), day_filter):
            continue
        d_str = w.strftime("%Y-%m-%d")
        matched_dates.add(d_str)
        if first_dt_pl is None or w < first_dt_pl:
            first_dt_pl = w
        if last_dt_pl is None or w > last_dt_pl:
            last_dt_pl = w

        b = hours[w.hour]
        b["days"].add(d_str)
        d = c.direction if c.direction is not None else compute_direction(c.open, c.close)
        pct = _body_change_pct(c)
        if d == 2:
            b["up"] += 1
            if pct is not None:
                b["up_pcts"].append(pct)
                b["net_pcts"].append(pct)
        elif d == 1:
            b["down"] += 1
            if pct is not None:
                b["down_pcts"].append(pct)
                b["net_pcts"].append(pct)
        else:
            b["flat"] += 1
            if pct is not None:
                b["net_pcts"].append(0.0)
        if c.volume is not None and c.volume >= 0:
            b["vol"] += c.volume
            b["has_vol"] = True

    rows = []
    for h in range(24):
        b = hours[h]
        n = b["up"] + b["down"] + b["flat"]
        if n == 0:
            continue
        rows.append({
            "hour": h,
            "label": f"{h:02d}:00",
            "candles": n,
            "days": len(b["days"]),
            "up": b["up"],
            "down": b["down"],
            "flat": b["flat"],
            "up_pct": round(b["up"] / n * 100.0, 1),
            "down_pct": round(b["down"] / n * 100.0, 1),
            "flat_pct": round(b["flat"] / n * 100.0, 1),
            "avg_up_pct": round(sum(b["up_pcts"]) / len(b["up_pcts"]), 3) if b["up_pcts"] else None,
            "avg_down_pct": round(sum(b["down_pcts"]) / len(b["down_pcts"]), 3) if b["down_pcts"] else None,
            "avg_net_pct": round(sum(b["net_pcts"]) / len(b["net_pcts"]), 3) if b["net_pcts"] else None,
            "total_volume": round(b["vol"], 2) if b["has_vol"] else None,
        })

    best_up = max(rows, key=lambda r: (r["up_pct"], r["candles"])) if rows else None
    best_down = max(rows, key=lambda r: (r["down_pct"], r["candles"])) if rows else None
    vol_rows = [r for r in rows if r["total_volume"] is not None]
    peak_vol = max(vol_rows, key=lambda r: r["total_volume"]) if vol_rows else None

    return {
        "days": days,
        "scope": effective_scope,
        "today_date": today_pl.isoformat(),
        "prev_session_date": prev_session_date.isoformat() if prev_session_date else None,
        "date_from": min(matched_dates) if matched_dates else None,
        "date_to": max(matched_dates) if matched_dates else None,
        "session_days": len(matched_dates),
        "first_time_pl": first_dt_pl.strftime("%H:%M") if first_dt_pl else None,
        "last_time_pl": last_dt_pl.strftime("%H:%M") if last_dt_pl else None,
        "current_time_pl": now_pl.strftime("%H:%M"),
        "weekday": weekday,
        "day_filter": day_filter,
        "timezone": "Europe/Warsaw",
        "hours": rows,
        "insights": {
            "strongest_up_hour": best_up["label"] if best_up else None,
            "strongest_up_pct": best_up["up_pct"] if best_up else None,
            "strongest_down_hour": best_down["label"] if best_down else None,
            "strongest_down_pct": best_down["down_pct"] if best_down else None,
            "peak_volume_hour": peak_vol["label"] if peak_vol else None,
            "peak_volume": peak_vol["total_volume"] if peak_vol else None,
        },
    }


def build_instrument_summary(instrument, candles_by_tf, window_size=WINDOW_SIZE, mode="session"):
    profile = resolve_market_profile(instrument.symbol, instrument.mic, instrument.exchange, instrument.currency)
    tf_summaries = {}
    latest_candle = None
    for tf in TIMEFRAMES:
        rows = candles_by_tf.get(tf, [])
        stats = compute_window_stats(rows, window_size=window_size, mode=mode, market_tz=profile["tz"])
        last = stats["window_candles"][-1] if stats["window_candles"] else None
        if tf == "1m" and last:
            latest_candle = last
        elif latest_candle is None and last:
            latest_candle = last
        tf_summaries[tf] = {
            "timeframe": tf,
            "mode": mode,
            "total_count": stats["total_count"],
            "window_count": stats["window_count"],
            "archived_count": stats["archived_count"],
            "up_count": stats["up_count"],
            "down_count": stats["down_count"],
            "flat_count": stats["flat_count"],
            "up_pct": stats["up_pct"],
            "down_pct": stats["down_pct"],
            "flat_pct": stats["flat_pct"],
            "avg_up_pct": stats["avg_up_pct"],
            "avg_down_pct": stats["avg_down_pct"],
            "window_change_pct": stats["window_change_pct"],
            "last_candle_pct": last.get("body_change_pct") if last else None,
            "last_step_pct": last.get("step_change_pct") if last else None,
            "total_volume": stats["total_volume"],
        }

    spark_rows = [c for c in (candles_by_tf.get("1m") or candles_by_tf.get("5m") or []) if c.status == "ok" and c.close is not None][-40:]
    sparkline = [c.close for c in spark_rows]
    sparkline_timestamps = [to_iso_utc(c.bucket_start) for c in spark_rows]
    sparkline_min = min(sparkline) if sparkline else None
    sparkline_max = max(sparkline) if sparkline else None
    sparkline_min_idx = sparkline.index(sparkline_min) if sparkline else None
    sparkline_max_idx = sparkline.index(sparkline_max) if sparkline else None

    def _tf_latest_move(tf_key):
        s = tf_summaries.get(tf_key) or {}
        val = s.get("last_step_pct")
        if val is None:
            val = s.get("last_candle_pct")
        return round(float(val), 4) if val is not None else None

    session_change_pct = None
    if latest_candle and latest_candle.get("close") is not None:
        ref = latest_candle.get("prev_close")
        if ref and ref > 0:
            session_change_pct = round(((latest_candle["close"] - ref) / ref) * 100.0, 2)

    return {
        "instrument": instrument.to_dict(),
        "sort_order": int(getattr(instrument, "sort_order", 0) or 0),
        "market": {
            "code": profile["market"],
            "label": profile["label"],
            "index_symbol": profile["index_symbol"],
            "index_name": profile["index_name"],
        },
        "latest": latest_candle,
        "session_change_pct": session_change_pct,
        "change_1m_pct": _tf_latest_move("1m"),
        "change_5m_pct": _tf_latest_move("5m"),
        "change_15m_pct": _tf_latest_move("15m"),
        "change_1h_pct": _tf_latest_move("1h"),
        "timeframes": tf_summaries,
        "sparkline": sparkline,
        "sparkline_timestamps": sparkline_timestamps,
        "sparkline_min": sparkline_min,
        "sparkline_max": sparkline_max,
        "sparkline_min_idx": sparkline_min_idx,
        "sparkline_max_idx": sparkline_max_idx,
    }


def _aggregate_days_period(daily_rows, label):
    if not daily_rows:
        return {
            "label": label,
            "days": 0,
            "candles": 0,
            "up": 0,
            "down": 0,
            "flat": 0,
            "up_pct": 0.0,
            "down_pct": 0.0,
            "flat_pct": 0.0,
            "return_pct": None,
            "avg_daily_pct": None,
            "open": None,
            "close": None,
            "high": None,
            "low": None,
            "volume": None,
            "best_day": None,
            "worst_day": None,
            "start_date": None,
            "end_date": None,
        }
    up = sum(d["up"] for d in daily_rows)
    down = sum(d["down"] for d in daily_rows)
    flat = sum(d["flat"] for d in daily_rows)
    candles = up + down + flat
    o = daily_rows[0]["open"]
    c = daily_rows[-1]["close"]
    ret = round(((c - o) / o) * 100.0, 2) if (o and o > 0 and c is not None) else None
    chg_vals = [d["change_pct"] for d in daily_rows if d["change_pct"] is not None]
    vols = [d["volume"] for d in daily_rows if d["volume"] is not None]
    valid_days = [d for d in daily_rows if d["change_pct"] is not None]
    best = max(valid_days, key=lambda d: d["change_pct"]) if valid_days else None
    worst = min(valid_days, key=lambda d: d["change_pct"]) if valid_days else None
    return {
        "label": label,
        "days": len(daily_rows),
        "candles": candles,
        "up": up,
        "down": down,
        "flat": flat,
        "up_pct": round((up / candles) * 100.0, 1) if candles else 0.0,
        "down_pct": round((down / candles) * 100.0, 1) if candles else 0.0,
        "flat_pct": round((flat / candles) * 100.0, 1) if candles else 0.0,
        "return_pct": ret,
        "avg_daily_pct": round(sum(chg_vals) / len(chg_vals), 2) if chg_vals else None,
        "open": o,
        "close": c,
        "high": max(d["high"] for d in daily_rows if d["high"] is not None),
        "low": min(d["low"] for d in daily_rows if d["low"] is not None),
        "volume": round(sum(vols), 2) if vols else None,
        "best_day": {"date": best["date"], "change_pct": best["change_pct"]} if best else None,
        "worst_day": {"date": worst["date"], "change_pct": worst["change_pct"]} if worst else None,
        "start_date": daily_rows[0]["date"],
        "end_date": daily_rows[-1]["date"],
    }


def compute_knowledge_base_stats(candles_asc, market_tz=None):
    """
    Build progressive knowledge base summaries for an instrument:
    - prev_day: most recent completed trading day (or only available day)
    - week: last 7 calendar days (or available trading days within last 7d)
    - month: last 30 calendar days
    - daily: per-day breakdown (up to last 30 trading days, oldest -> newest)
    - hourly: Europe/Warsaw behavioral pattern over last 30 days
    """
    tz = market_tz or WARSAW_TZ
    valid = [c for c in candles_asc if c.status == "ok" and c.close is not None]
    by_day = defaultdict(list)
    for c in valid:
        local_dt = c.bucket_start.replace(tzinfo=timezone.utc).astimezone(tz)
        by_day[local_dt.strftime("%Y-%m-%d")].append(c)

    daily = []
    for day_str in sorted(by_day.keys())[-30:]:
        rows = by_day[day_str]
        o = rows[0].open if rows[0].open is not None else rows[0].close
        c = rows[-1].close
        h = max(r.high if r.high is not None else r.close for r in rows)
        l = min(r.low if r.low is not None else r.close for r in rows)
        up = down = flat = 0
        vols = []
        for r in rows:
            d = r.direction if r.direction is not None else compute_direction(r.open, r.close)
            if d == 2:
                up += 1
            elif d == 1:
                down += 1
            else:
                flat += 1
            if r.volume is not None and r.volume >= 0:
                vols.append(r.volume)
        n = up + down + flat
        chg = round(((c - o) / o) * 100.0, 2) if (o and o > 0) else None
        daily.append({
            "date": day_str,
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "change_pct": chg,
            "candles": n,
            "up": up,
            "down": down,
            "flat": flat,
            "up_pct": round((up / n) * 100.0, 1) if n else 0.0,
            "down_pct": round((down / n) * 100.0, 1) if n else 0.0,
            "volume": round(sum(vols), 2) if vols else None,
        })

    prev_day_slice = daily[-2:-1] if len(daily) >= 2 else daily[-1:]
    now_local = datetime.now(timezone.utc).astimezone(tz).date()
    week_cutoff = (now_local - timedelta(days=7)).strftime("%Y-%m-%d")
    month_cutoff = (now_local - timedelta(days=30)).strftime("%Y-%m-%d")

    week_slice = [d for d in daily if d["date"] >= week_cutoff] or daily[-5:]
    month_slice = [d for d in daily if d["date"] >= month_cutoff] or daily

    return {
        "prev_day": _aggregate_days_period(prev_day_slice, "prev_day"),
        "week": _aggregate_days_period(week_slice, "week"),
        "month": _aggregate_days_period(month_slice, "month"),
        "daily": daily,
        "hourly": compute_hourly_pattern(valid, days=30),
    }
