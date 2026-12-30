"""
Isolated, non-spammy live candlestick pattern alert monitor & EOD digest builder (v6.10).

Design guarantees:
- Strictly read-only on `candles` & `instruments`.
- Monitors only closed candles on 5m / 15m / 1h (excludes noisy 1m).
- Emits deduplicated `PATTERNS` ticker log entries ONLY when `trend_matched == True`
  and `direction != 0` and `score >= min_score`.
- Deduplication keyed strictly by `candle_uid` in a bounded OrderedDict (max 4096 keys):
  at most one alert per closed candle (picks the highest-scoring pattern if several hit).
- Silent startup seeding: first background pass seeds historical `candle_uid` keys
  without dumping old alerts into the live ticker drawer.
- Opt-in EOD digest builder for Gmail summaries (called only for profiles with
  `prefs_json["optional_modules"]["candlestick_ohlc_bak"] == True`).
"""

import threading
from collections import OrderedDict
from datetime import datetime, timedelta, timezone

from models import Candle, Instrument
from pattern_monitor import scan_market_patterns_batch

TF_SECONDS = {
    "5m": 300,
    "15m": 900,
    "1h": 3600,
}
DEFAULT_TIMEFRAMES = ("5m", "15m", "1h")
DEFAULT_MIN_SCORE = 60
_MAX_SEEN_KEYS = 4096

_lock = threading.Lock()
_seen_uids: "OrderedDict[str, str]" = OrderedDict()
_state = {
    "armed": False,
    "emitted_total": 0,
    "skipped_dup_total": 0,
    "last_check_at": None,
    "last_emitted": [],
    "timeframes": list(DEFAULT_TIMEFRAMES),
    "min_score": DEFAULT_MIN_SCORE,
    "last_engine": None,
    "last_elapsed_us": 0,
}


def _remember_uid(uid: str, code: str) -> bool:
    """
    Record `uid` in bounded LRU OrderedDict.
    Returns True if newly added, False if already seen (duplicate).
    """
    with _lock:
        if uid in _seen_uids:
            _seen_uids.move_to_end(uid)
            return False
        _seen_uids[uid] = code
        while len(_seen_uids) > _MAX_SEEN_KEYS:
            _seen_uids.popitem(last=False)
        return True


def _parse_iso_utc(ts_str):
    if not ts_str or not isinstance(ts_str, str):
        return None
    s = ts_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _is_closed_and_fresh(bucket_start_str, tf_sec, now_utc, max_age_sec=None):
    dt = _parse_iso_utc(bucket_start_str)
    if dt is None:
        return False
    close_dt = dt + timedelta(seconds=tf_sec)
    if close_dt > now_utc:
        return False
    if max_age_sec is not None and (now_utc - close_dt).total_seconds() > max_age_sec:
        return False
    return True


def _load_pairs_for_tf(db, tf, limit_bars=220):
    instruments = (
        db.query(Instrument)
        .filter(Instrument.deleted_at.is_(None), Instrument.main_view == 1)
        .order_by(Instrument.symbol.asc())
        .all()
    )
    pairs = []
    for inst in instruments:
        rows = (
            db.query(Candle)
            .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf, Candle.status == "ok")
            .order_by(Candle.bucket_start.desc())
            .limit(limit_bars)
            .all()
        )
        if len(rows) >= 5:
            rows.reverse()
            pairs.append((inst, rows))
    return pairs


def _pick_best_per_uid(hits, min_score=DEFAULT_MIN_SCORE, require_trend=True):
    """
    Deduplicate multiple patterns hitting the same `candle_uid` by keeping
    only the highest-scoring qualifying hit.
    """
    best = {}
    for h in hits or []:
        uid = h.get("candle_uid")
        if not uid:
            continue
        direction = int(h.get("direction", 0) or 0)
        if direction == 0:
            continue
        if require_trend and not h.get("trend_matched"):
            continue
        score = int(h.get("score", 0) or 0)
        if score < min_score:
            continue
        prev = best.get(uid)
        if prev is None or score > int(prev.get("score", 0) or 0):
            best[uid] = h
    return best


def check_new_pattern_alerts(
    session_factory,
    emit_log_fn=None,
    timeframes=DEFAULT_TIMEFRAMES,
    trend_mode="ema",
    min_score=DEFAULT_MIN_SCORE,
    seed_only=False,
    ignore_freshness=False,
    scan_bars=12,
):
    """
    Scan 5m/15m/1h across all active instruments for newly closed, trend-matched
    candlestick patterns and emit deduplicated `PATTERNS` log entries keyed by `candle_uid`.
    """
    now_utc = datetime.now(timezone.utc)
    tfs = [tf for tf in (timeframes or DEFAULT_TIMEFRAMES) if tf in TF_SECONDS]
    if not tfs:
        tfs = list(DEFAULT_TIMEFRAMES)

    checked_syms = 0
    candidates = 0
    seeded = 0
    skipped_dup = 0
    skipped_open_or_stale = 0
    emitted_items = []
    total_us = 0
    engine_name = "cpp-20"

    db = session_factory()
    try:
        for tf in tfs:
            tf_sec = TF_SECONDS[tf]
            max_age = None if (seed_only or ignore_freshness) else (4 * tf_sec)
            pairs = _load_pairs_for_tf(db, tf, limit_bars=220)
            if not pairs:
                continue
            checked_syms = max(checked_syms, len(pairs))
            payload = scan_market_patterns_batch(
                pairs,
                timeframe=tf,
                trend_mode=trend_mode,
                max_hits_per_sym=3,
                scan_bars=scan_bars,
            )
            engine_name = payload.get("engine") or engine_name
            total_us += int(payload.get("total_elapsed_us") or 0)

            best_map = _pick_best_per_uid(
                payload.get("hits") or [],
                min_score=min_score,
                require_trend=True,
            )
            candidates += len(best_map)

            for uid, h in sorted(
                best_map.items(),
                key=lambda kv: (kv[1].get("bucket_start") or "", -int(kv[1].get("score") or 0)),
            ):
                if not _is_closed_and_fresh(h.get("bucket_start"), tf_sec, now_utc, max_age_sec=max_age):
                    skipped_open_or_stale += 1
                    continue

                is_new = _remember_uid(uid, h.get("code", ""))
                if not is_new:
                    skipped_dup += 1
                    continue

                if seed_only:
                    seeded += 1
                    continue

                d_ico = "▲" if int(h.get("direction", 0)) > 0 else "▼"
                sym = h.get("symbol", "")
                pname = h.get("label_en") or h.get("code") or "Pattern"
                score = int(h.get("score") or 0)
                trend = h.get("trend") or "NEUTRAL"
                vol_note = f" · Vol {float(h.get('vol_ratio') or 0):.1f}×" if h.get("vol_confirmed") else ""
                msg = f"[{tf}] {sym} {d_ico} {pname} (score {score}, {trend}{vol_note}) [{uid}]"
                if emit_log_fn:
                    emit_log_fn("PATTERNS", msg, "OK", "ok")
                emitted_items.append({
                    "candle_uid": uid,
                    "timeframe": tf,
                    "symbol": sym,
                    "instrument_id": h.get("instrument_id"),
                    "code": h.get("code"),
                    "label_en": pname,
                    "direction": h.get("direction"),
                    "score": score,
                    "trend": trend,
                    "vol_confirmed": bool(h.get("vol_confirmed")),
                    "bucket_start": h.get("bucket_start"),
                    "message": msg,
                })
    finally:
        db.close()

    if seed_only and emit_log_fn:
        emit_log_fn(
            "PATTERNS",
            f"Monitor armed (seeded {seeded} historical candle_uid keys across {'/'.join(tfs)}; dedup active)",
            "OK",
            "ok",
        )

    now_iso = now_utc.isoformat(timespec="seconds").replace("+00:00", "Z")
    with _lock:
        if seed_only:
            _state["armed"] = True
        _state["last_check_at"] = now_iso
        _state["last_engine"] = engine_name
        _state["last_elapsed_us"] = total_us
        _state["skipped_dup_total"] += skipped_dup
        _state["emitted_total"] += len(emitted_items)
        _state["min_score"] = min_score
        _state["timeframes"] = list(tfs)
        if emitted_items:
            _state["last_emitted"] = (emitted_items + _state["last_emitted"])[:20]

    return {
        "mode": "seed" if seed_only else "live",
        "engine": engine_name,
        "elapsed_us": total_us,
        "timeframes": list(tfs),
        "min_score": min_score,
        "checked_symbols": checked_syms,
        "candidates": candidates,
        "seeded": seeded,
        "emitted": len(emitted_items),
        "skipped_dup": skipped_dup,
        "skipped_open_or_stale": skipped_open_or_stale,
        "seen_keys": len(_seen_uids),
        "alerts": emitted_items,
        "checked_at": now_iso,
    }


def get_pattern_monitor_status():
    with _lock:
        return {
            **_state,
            "seen_keys": len(_seen_uids),
            "last_emitted": list(_state["last_emitted"]),
        }


def build_pattern_eod_digest(
    session_factory,
    tf="15m",
    trend_mode="ema",
    include_trend=True,
    min_score=55,
    max_items=10,
):
    """
    Build a concise End-of-Day digest of high-conviction candlestick patterns
    for Gmail summaries sent to profiles that opted into `candlestick_ohlc_bak`.
    """
    if tf not in TF_SECONDS:
        tf = "15m"
    db = session_factory()
    try:
        pairs = _load_pairs_for_tf(db, tf, limit_bars=260)
        if not pairs:
            return None
        payload = scan_market_patterns_batch(
            pairs,
            timeframe=tf,
            trend_mode=trend_mode,
            max_hits_per_sym=2,
            scan_bars=16,
        )
        best_map = _pick_best_per_uid(
            payload.get("hits") or [],
            min_score=min_score,
            require_trend=bool(include_trend),
        )
        items = sorted(
            best_map.values(),
            key=lambda h: (-int(h.get("score") or 0), int(h.get("offset_from_end") or 0)),
        )[:max_items]
        return {
            "timeframe": tf,
            "trend_mode": trend_mode,
            "include_trend": bool(include_trend),
            "engine": payload.get("engine", "cpp-20"),
            "instruments_scanned": payload.get("instruments_scanned", len(pairs)),
            "hits": items,
        }
    finally:
        db.close()
