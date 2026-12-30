"""
Cross-market hourly distribution & recurring intraday pattern discovery engine.
Runs on-demand or automatically at end of day (saved to logs/eod_hourly_latest.json).
"""

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from analytics import compute_direction
from config import BASE_DIR, resolve_market_profile, to_warsaw
from models import Candle, Instrument, SessionLocal

SNAPSHOT_PATH = BASE_DIR / "logs" / "eod_hourly_latest.json"


def _empty_hour_bucket():
    return {
        "up": 0,
        "down": 0,
        "flat": 0,
        "up_pct_sum": 0.0,
        "up_pct_n": 0,
        "down_pct_sum": 0.0,
        "down_pct_n": 0,
        "net_pct_sum": 0.0,
        "net_pct_n": 0,
        "vol": 0.0,
        "has_vol": False,
        "days": set(),
    }


def _finalize_hours(bucket_map):
    rows = []
    for h in range(24):
        b = bucket_map.get(h)
        if not b:
            continue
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
            "avg_up_pct": round(b["up_pct_sum"] / b["up_pct_n"], 3) if b["up_pct_n"] else None,
            "avg_down_pct": round(b["down_pct_sum"] / b["down_pct_n"], 3) if b["down_pct_n"] else None,
            "avg_net_pct": round(b["net_pct_sum"] / b["net_pct_n"], 4) if b["net_pct_n"] else None,
            "total_volume": round(b["vol"], 2) if b["has_vol"] else None,
        })
    return rows


def _hour_insights(rows, min_bars=10):
    eligible = [r for r in rows if r["candles"] >= min_bars] or rows
    best_up = max(eligible, key=lambda r: (r["up_pct"], r["candles"])) if eligible else None
    best_down = max(eligible, key=lambda r: (r["down_pct"], r["candles"])) if eligible else None
    vol_rows = [r for r in eligible if r["total_volume"] is not None]
    peak_vol = max(vol_rows, key=lambda r: r["total_volume"]) if vol_rows else None
    net_rows = [r for r in eligible if r["avg_net_pct"] is not None]
    best_net = max(net_rows, key=lambda r: (r["avg_net_pct"], r["candles"])) if net_rows else None
    worst_net = min(net_rows, key=lambda r: (r["avg_net_pct"], -r["candles"])) if net_rows else None
    return {
        "strongest_up_hour": best_up["label"] if best_up else None,
        "strongest_up_pct": best_up["up_pct"] if best_up else None,
        "strongest_up_bars": best_up["candles"] if best_up else 0,
        "strongest_down_hour": best_down["label"] if best_down else None,
        "strongest_down_pct": best_down["down_pct"] if best_down else None,
        "strongest_down_bars": best_down["candles"] if best_down else 0,
        "peak_volume_hour": peak_vol["label"] if peak_vol else None,
        "peak_volume": peak_vol["total_volume"] if peak_vol else None,
        "best_net_hour": best_net["label"] if best_net else None,
        "best_net_pct": best_net["avg_net_pct"] if best_net else None,
        "worst_net_hour": worst_net["label"] if worst_net else None,
        "worst_net_pct": worst_net["avg_net_pct"] if worst_net else None,
    }


def compute_hourly_discovery(tf="1m", days=7, market="ALL", weekday=None, day_filter="all", min_bars=15, scope=None):
    from strategies import matches_day_filter

    if tf not in ("1m", "5m", "15m"):
        tf = "1m"
    market = (market or "ALL").upper()
    day_filter = (day_filter or "all").lower()
    min_bars = max(1, min(int(min_bars or 15), 500))

    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    now_pl = to_warsaw(now_utc)
    today_pl = now_pl.date()
    today_start_utc = (
        now_pl.replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )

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
    matched_dates = set()
    first_dt_pl = None
    last_dt_pl = None

    db = SessionLocal()
    try:
        insts = (
            db.query(Instrument)
            .filter(Instrument.active == 1)
            .order_by(Instrument.sort_order.asc(), Instrument.symbol.asc())
            .all()
        )
        inst_profiles = {}
        selected_ids = []
        for inst in insts:
            prof = resolve_market_profile(inst.symbol, inst.mic, inst.exchange, inst.currency)
            mcode = prof["market"]
            if market != "ALL" and mcode != market:
                continue
            inst_profiles[inst.id] = (inst, prof)
            selected_ids.append(inst.id)

        per_inst = {iid: defaultdict(_empty_hour_bucket) for iid in selected_ids}
        per_market = defaultdict(lambda: defaultdict(_empty_hour_bucket))
        market_labels = {}
        market_counts = defaultdict(int)
        for iid, (inst, prof) in inst_profiles.items():
            mc = prof["market"]
            market_labels[mc] = prof["label"]
            market_counts[mc] += 1

        if selected_ids:
            q = (
                db.query(
                    Candle.instrument_id,
                    Candle.bucket_start,
                    Candle.open,
                    Candle.close,
                    Candle.volume,
                    Candle.direction,
                )
                .filter(
                    Candle.instrument_id.in_(selected_ids),
                    Candle.timeframe == tf,
                    Candle.status == "ok",
                    Candle.close.isnot(None),
                )
            )
            if effective_scope == "today":
                q = q.filter(Candle.bucket_start >= today_start_utc, Candle.bucket_start <= now_utc)
            elif effective_scope == "prev_session":
                q = q.filter(
                    Candle.bucket_start >= (now_utc - timedelta(days=10)),
                    Candle.bucket_start < today_start_utc,
                )
            elif cutoff is not None:
                q = q.filter(Candle.bucket_start >= cutoff)

            if effective_scope == "prev_session":
                rows_buf = []
                prev_date_by_inst = {}
                for row in q.yield_per(2000):
                    iid, bts = row[0], row[1]
                    w = to_warsaw(bts)
                    if w is None or w.date() >= today_pl:
                        continue
                    cur = prev_date_by_inst.get(iid)
                    if cur is None or w.date() > cur:
                        prev_date_by_inst[iid] = w.date()
                    rows_buf.append((row, w))
                row_iter = (
                    (row, w) for row, w in rows_buf
                    if prev_date_by_inst.get(row[0]) == w.date()
                )
            else:
                row_iter = ((row, to_warsaw(row[1])) for row in q.yield_per(2000))

            # Stream rows cleanly to minimize memory footprint
            for (iid, bts, op, cl, vol, dire), w in row_iter:
                if w is None or w > now_pl:
                    continue
                if effective_scope == "today" and w.date() != today_pl:
                    continue
                if weekday is not None and w.weekday() != weekday:
                    continue
                if day_filter != "all" and not matches_day_filter(w.date(), day_filter):
                    continue
                d_str = w.strftime("%Y-%m-%d")
                matched_dates.add(d_str)
                if first_dt_pl is None or w < first_dt_pl:
                    first_dt_pl = w
                if last_dt_pl is None or w > last_dt_pl:
                    last_dt_pl = w
                h = w.hour
                inst_b = per_inst[iid][h]
                mcode = inst_profiles[iid][1]["market"]
                mkt_b = per_market[mcode][h]

                dd = dire if dire is not None else compute_direction(op, cl)
                pct = ((cl - op) / op * 100.0) if (op is not None and op > 0 and cl is not None) else None

                for b in (inst_b, mkt_b):
                    b["days"].add(d_str)
                    if dd == 2:
                        b["up"] += 1
                        if pct is not None:
                            b["up_pct_sum"] += pct
                            b["up_pct_n"] += 1
                            b["net_pct_sum"] += pct
                            b["net_pct_n"] += 1
                    elif dd == 1:
                        b["down"] += 1
                        if pct is not None:
                            b["down_pct_sum"] += pct
                            b["down_pct_n"] += 1
                            b["net_pct_sum"] += pct
                            b["net_pct_n"] += 1
                    else:
                        b["flat"] += 1
                        if pct is not None:
                            b["net_pct_n"] += 1
                    if vol is not None and vol >= 0:
                        b["vol"] += vol
                        b["has_vol"] = True

        # Assemble per-market aggregates
        market_order = ["US", "DE", "GPW", "CRYPTO", "ASIA", "ME"]
        markets_out = []
        ordered_mkts = sorted(
            per_market.keys(),
            key=lambda m: (market_order.index(m) if m in market_order else 99, m),
        )
        for mc in ordered_mkts:
            mrows = _finalize_hours(per_market[mc])
            total_bars = sum(r["candles"] for r in mrows)
            markets_out.append({
                "code": mc,
                "label": market_labels.get(mc, mc),
                "symbols": market_counts.get(mc, 0),
                "total_bars": total_bars,
                "hours": mrows,
                "insights": _hour_insights(mrows, min_bars=max(10, min_bars)),
            })

        # Assemble per-instrument breakdowns + global recurring pattern candidates
        instruments_out = []
        bull_cands = []
        bear_cands = []
        vol_cands = []
        net_cands = []

        for iid in selected_ids:
            inst, prof = inst_profiles[iid]
            hrows = _finalize_hours(per_inst[iid])
            total_bars = sum(r["candles"] for r in hrows)
            ins = _hour_insights(hrows, min_bars=min_bars)
            instruments_out.append({
                "id": inst.id,
                "symbol": inst.symbol,
                "name": inst.name,
                "market": prof["market"],
                "market_label": prof["label"],
                "currency": inst.currency,
                "total_bars": total_bars,
                "insights": ins,
                "hours": hrows,
            })
            for r in hrows:
                if r["candles"] < min_bars:
                    continue
                entry = {
                    "instrument_id": inst.id,
                    "symbol": inst.symbol,
                    "name": inst.name,
                    "market": prof["market"],
                    "hour": r["label"],
                    "candles": r["candles"],
                    "days": r["days"],
                    "up_pct": r["up_pct"],
                    "down_pct": r["down_pct"],
                    "avg_up_pct": r["avg_up_pct"],
                    "avg_down_pct": r["avg_down_pct"],
                    "avg_net_pct": r["avg_net_pct"],
                    "total_volume": r["total_volume"],
                }
                bull_cands.append(entry)
                bear_cands.append(entry)
                if r["total_volume"] is not None:
                    vol_cands.append(entry)
                if r["avg_net_pct"] is not None:
                    net_cands.append(entry)

        bull_cands.sort(key=lambda x: (x["up_pct"], x["candles"]), reverse=True)
        bear_cands.sort(key=lambda x: (x["down_pct"], x["candles"]), reverse=True)
        vol_cands.sort(key=lambda x: x["total_volume"] or 0.0, reverse=True)
        net_cands.sort(key=lambda x: (x["avg_net_pct"] or -999.0, x["candles"]), reverse=True)

        return {
            "generated_at": now_utc.isoformat(timespec="seconds") + "Z",
            "timezone": "Europe/Warsaw",
            "timeframe": tf,
            "days": days,
            "scope": effective_scope,
            "today_date": today_pl.isoformat(),
            "date_from": min(matched_dates) if matched_dates else None,
            "date_to": max(matched_dates) if matched_dates else None,
            "first_time_pl": first_dt_pl.strftime("%H:%M") if first_dt_pl else None,
            "last_time_pl": last_dt_pl.strftime("%H:%M") if last_dt_pl else None,
            "current_time_pl": now_pl.strftime("%H:%M"),
            "market": market,
            "weekday": weekday,
            "day_filter": day_filter,
            "min_bars": min_bars,
            "instruments_analyzed": len(instruments_out),
            "markets": markets_out,
            "top_patterns": {
                "bullish": bull_cands[:12],
                "bearish": bear_cands[:12],
                "volume": vol_cands[:12],
                "net_gain": net_cands[:12],
            },
            "instruments": instruments_out,
        }
    finally:
        db.close()


def run_eod_hourly_snapshot(tf="1m", days=7, min_bars=15):
    data = compute_hourly_discovery(tf=tf, days=days, market="ALL", min_bars=min_bars)
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return {
        "generated_at": data["generated_at"],
        "instruments_analyzed": data["instruments_analyzed"],
        "markets": len(data["markets"]),
        "top_bullish": data["top_patterns"]["bullish"][:3],
        "top_bearish": data["top_patterns"]["bearish"][:3],
        "snapshot_file": str(SNAPSHOT_PATH.name),
    }


def load_eod_snapshot_meta():
    if not SNAPSHOT_PATH.exists():
        return {"exists": False}
    try:
        data = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
        return {
            "exists": True,
            "generated_at": data.get("generated_at"),
            "timeframe": data.get("timeframe"),
            "days": data.get("days"),
            "instruments_analyzed": data.get("instruments_analyzed"),
            "markets": len(data.get("markets") or []),
            "snapshot_file": SNAPSHOT_PATH.name,
        }
    except Exception:
        return {"exists": False}
