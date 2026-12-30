import threading
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone

from analytics import compute_direction
from config import (
    BASE_DIR,
    COLLECTOR_MODE,
    INGEST_PAUSE_SECONDS,
    REFRESH_SECONDS,
    floor_to_bucket,
    make_candle_uid,
    utc_now_naive,
)
from market_data import (
    fetch_deutsche_boerse_quote,
    fetch_tradingview_batch,
    fetch_yahoo_candles,
)
from models import Candle, Instrument, Log, SessionLocal, apply_retention_policy
from time_reference import cached_google_utc, get_google_reference

refresh_requested = threading.Event()
collector_status = {
    "state": "starting",
    "mode": COLLECTOR_MODE,
    "message": "Uruchamianie kolektora",
    "last_cycle_at": None,
    "next_cycle_at": None,
    "last_ingest_at": None,
    "ingest_count": 0,
    "ingest_pause_seconds": INGEST_PAUSE_SECONDS,
    "phone_active": False,
    "phone_active_symbols": [],
    "energy_mode": "server_pull",
    "refresh_seconds": REFRESH_SECONDS,
    "cycle_count": 0,
}
collector_logs = deque(maxlen=60)
_status_lock = threading.Lock()
_backfilled_ids = set()
_last_retention_day = None
HOURLY_REFRESH_COOLDOWN_SEC = 300  # Minimum 5 minutes between manual hourly refreshes
_inst_refresh_mono = {}  # instrument_id -> utc datetime of last manual refresh
_all_refresh_at = None   # utc datetime of last manual global refresh

session_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
_log_dir = BASE_DIR / "logs" / datetime.now(timezone.utc).strftime("%Y-%m-%d")
_log_dir.mkdir(parents=True, exist_ok=True)
_log_file = _log_dir / f"{session_id}.txt"


def add_log(source, message, status="OK", tone=None, info=None):
    now_utc = utc_now_naive()
    resolved_tone = tone or ("error" if status == "ERROR" else "ok")
    db = SessionLocal()
    try:
        day_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        log_no = db.query(Log).filter(Log.occurred_at >= day_start).count() + 1
        entry = Log(
            log_no_day=log_no,
            occurred_at=now_utc,
            session_id=session_id,
            source=source,
            description=message,
            info=info,
            status=status,
            tone=resolved_tone,
        )
        db.add(entry)
        db.commit()
        log_id = entry.id
    except Exception:
        db.rollback()
        log_id = None
        log_no = 0
    finally:
        db.close()

    collector_logs.appendleft({
        "id": log_id,
        "log_no": log_no,
        "occurred_at": now_utc.isoformat(timespec="seconds") + "Z",
        "source": source,
        "info": info,
        "description": message,
        "status": status,
        "tone": resolved_tone,
    })
    try:
        with _log_file.open("a", encoding="utf-8") as fh:
            fh.write(f"{now_utc.isoformat(timespec='seconds')}Z | #{log_no} | {source} | {message} | {status}\n")
    except Exception:
        pass


def upsert_candle(
    db,
    instrument,
    timeframe,
    bucket_start,
    open_p,
    high_p,
    low_p,
    close_p,
    volume=None,
    cum_volume=None,
    prev_close=None,
    day_low=None,
    day_high=None,
    session_tag=None,
    currency=None,
    merge_ohlc=False,
    ingest_origin="pull",
):
    if close_p is None or close_p <= 0:
        return None
    bucket = floor_to_bucket(bucket_start, timeframe)
    venue = instrument.mic or instrument.exchange or instrument.source
    uid = make_candle_uid(bucket, venue, instrument.symbol, timeframe)

    existing = db.query(Candle).filter(
        Candle.instrument_id == instrument.id,
        Candle.timeframe == timeframe,
        Candle.bucket_start == bucket,
    ).first()

    now_utc = utc_now_naive()
    google_ref = cached_google_utc()

    if existing:
        existing.candle_uid = existing.candle_uid or uid
        if merge_ohlc:
            if existing.open is None:
                existing.open = open_p if open_p is not None else close_p
            existing.high = max(x for x in (existing.high, high_p, close_p) if x is not None)
            existing.low = min(x for x in (existing.low, low_p, close_p) if x is not None)
            existing.close = close_p
            if volume is not None:
                existing.volume = round((existing.volume or 0.0) + max(0.0, volume), 2)
        else:
            existing.open = open_p if open_p is not None else close_p
            existing.high = high_p if high_p is not None else close_p
            existing.low = low_p if low_p is not None else close_p
            existing.close = close_p
            if volume is not None:
                existing.volume = round(volume, 2)

        if cum_volume is not None:
            existing.cum_volume = cum_volume
        if prev_close is not None:
            existing.prev_close = prev_close
        if day_low is not None:
            existing.day_low = day_low
        if day_high is not None:
            existing.day_high = day_high
        if session_tag:
            existing.session_tag = session_tag
        if currency:
            existing.currency = currency

        existing.ingest_origin = ingest_origin or existing.ingest_origin
        existing.direction = compute_direction(existing.open, existing.close, existing.prev_close)
        if existing.open and existing.close is not None:
            existing.change_abs = round(existing.close - existing.open, 6)
            existing.change_pct = round(((existing.close - existing.open) / existing.open) * 100.0, 4) if existing.open > 0 else None
        existing.status = "ok"
        existing.google_ref_at = google_ref
        existing.updated_at = now_utc
        return existing

    o = open_p if open_p is not None else close_p
    h = max(x for x in (o, high_p, close_p) if x is not None)
    l = min(x for x in (o, low_p, close_p) if x is not None)
    direction = compute_direction(o, close_p, prev_close)
    change_abs = round(close_p - o, 6)
    change_pct = round(((close_p - o) / o) * 100.0, 4) if o > 0 else None

    row = Candle(
        candle_uid=uid,
        instrument_id=instrument.id,
        source=instrument.source,
        symbol=instrument.symbol,
        timeframe=timeframe,
        bucket_start=bucket,
        open=o,
        high=h,
        low=l,
        close=close_p,
        volume=round(volume, 2) if volume is not None else None,
        cum_volume=cum_volume,
        prev_close=prev_close,
        day_low=day_low,
        day_high=day_high,
        direction=direction,
        change_abs=change_abs,
        change_pct=change_pct,
        session_tag=session_tag,
        currency=currency or instrument.currency,
        ingest_origin=ingest_origin,
        status="ok",
        google_ref_at=google_ref,
        updated_at=now_utc,
    )
    db.add(row)
    return row


def rollup_higher_timeframes(db, instrument, base_bucket_utc, ingest_origin="pull"):
    for tf, minutes in (("5m", 5), ("15m", 15), ("1h", 60)):
        start = floor_to_bucket(base_bucket_utc, tf)
        end = start + timedelta(minutes=minutes)
        rows = (
            db.query(Candle)
            .filter(
                Candle.instrument_id == instrument.id,
                Candle.timeframe == "1m",
                Candle.status == "ok",
                Candle.bucket_start >= start,
                Candle.bucket_start < end,
            )
            .order_by(Candle.bucket_start.asc())
            .all()
        )
        if not rows:
            continue
        o = rows[0].open if rows[0].open is not None else rows[0].close
        c = rows[-1].close
        h = max(r.high if r.high is not None else r.close for r in rows)
        l = min(r.low if r.low is not None else r.close for r in rows)
        vols = [r.volume for r in rows if r.volume is not None]
        total_vol = round(sum(vols), 2) if vols else None
        last = rows[-1]
        upsert_candle(
            db,
            instrument,
            tf,
            start,
            open_p=o,
            high_p=h,
            low_p=l,
            close_p=c,
            volume=total_vol,
            cum_volume=last.cum_volume,
            prev_close=last.prev_close,
            day_low=last.day_low,
            day_high=last.day_high,
            session_tag=last.session_tag,
            currency=last.currency,
            merge_ohlc=False,
            ingest_origin=ingest_origin,
        )


def _compute_delta_volume(db, instrument, bucket_utc, new_cum_volume):
    if new_cum_volume is None:
        return None
    prev = (
        db.query(Candle)
        .filter(
            Candle.instrument_id == instrument.id,
            Candle.timeframe == "1m",
            Candle.cum_volume.isnot(None),
        )
        .order_by(Candle.bucket_start.desc())
        .first()
    )
    if prev is None or prev.cum_volume is None:
        return None
    if prev.bucket_start.date() != bucket_utc.date():
        return new_cum_volume if new_cum_volume >= 0 else None
    delta = new_cum_volume - prev.cum_volume
    return round(delta, 2) if delta >= 0 else None


def _is_fed_by_phone(instrument):
    """In auto mode, skip direct API calls if Stock Clock One pushed this instrument recently."""
    if COLLECTOR_MODE == "pull":
        return False
    if not instrument.last_ingest_at:
        return False
    age = (utc_now_naive() - instrument.last_ingest_at).total_seconds()
    return age < INGEST_PAUSE_SECONDS


# ---------------------------------------------------------------------------
# Ingest API handler (called by Stock Clock One on always-on Android phone)
# ---------------------------------------------------------------------------

def ingest_quotes_from_phone(items):
    """
    Accept a list of quotes pushed by Stock Clock One.
    ZERO extra external API calls — strictly stores what the phone already fetched!
    """
    if not isinstance(items, list):
        items = [items]

    now_utc = utc_now_naive()
    accepted = 0
    errors = []

    db = SessionLocal()
    try:
        for item in items:
            try:
                symbol = (item.get("symbol") or "").strip().upper()
                price = item.get("price") or item.get("last_price")
                if not symbol or price is None:
                    continue
                price = float(price)
                if price <= 0:
                    continue

                raw_src = (item.get("source") or "stockclockone").strip().lower()
                if "deutsche" in raw_src or raw_src in ("xetr", "xfra"):
                    source = "deutsche_boerse"
                elif "yahoo" in raw_src:
                    source = "yahoo"
                elif "trading" in raw_src:
                    source = "tradingview"
                else:
                    source = raw_src

                mic = (item.get("mic") or item.get("exchange") or "").strip().upper() or None
                isin = (item.get("isin") or "").strip().upper() or None
                currency = (item.get("currency") or "").strip().upper() or None
                name = (item.get("name") or symbol).strip()

                # Match existing instrument by (source, mic, symbol/isin) first so XETR and XFRA never collide
                inst = None
                if mic:
                    inst = db.query(Instrument).filter(
                        Instrument.source == source,
                        Instrument.symbol == symbol,
                        Instrument.mic == mic,
                        Instrument.active == 1,
                    ).first()
                    if not inst and isin:
                        inst = db.query(Instrument).filter(
                            Instrument.source == source,
                            Instrument.isin == isin,
                            Instrument.mic == mic,
                            Instrument.active == 1,
                        ).first()
                if not inst:
                    inst = db.query(Instrument).filter(
                        Instrument.source == source,
                        Instrument.symbol == symbol,
                        Instrument.active == 1,
                    ).first()
                if not inst and isin:
                    inst = db.query(Instrument).filter(
                        Instrument.source == source,
                        Instrument.isin == isin,
                        Instrument.active == 1,
                    ).first()
                if not inst:
                    inst = Instrument(
                        name=f"{name} (Phone)",
                        symbol=symbol,
                        isin=isin,
                        mic=mic,
                        exchange=item.get("exchange") or mic,
                        source=source,
                        currency=currency,
                        active=1,
                        main_view=1,
                        created_at=now_utc,
                        updated_at=now_utc,
                    )
                    db.add(inst)
                    db.flush()

                inst.last_ingest_at = now_utc
                if currency and not inst.currency:
                    inst.currency = currency
                if isin and not inst.isin:
                    inst.isin = isin

                ts_ms = item.get("timestamp_ms")
                if ts_ms:
                    ts_utc = datetime.fromtimestamp(float(ts_ms) / 1000.0, tz=timezone.utc).replace(tzinfo=None)
                else:
                    ts_utc = now_utc
                bucket = floor_to_bucket(ts_utc, "1m")

                cum_vol = item.get("volume")
                cum_vol = float(cum_vol) if cum_vol is not None else None
                delta_vol = _compute_delta_volume(db, inst, bucket, cum_vol)

                prev_close = float(item["prev_close"]) if item.get("prev_close") not in (None, 0, "") else None
                day_low = float(item["day_low"]) if item.get("day_low") not in (None, 0, "") else None
                day_high = float(item["day_high"]) if item.get("day_high") not in (None, 0, "") else None
                session_tag = (item.get("session_tag") or "LIVE").strip()[:40]

                upsert_candle(
                    db,
                    inst,
                    "1m",
                    bucket,
                    open_p=price,
                    high_p=price,
                    low_p=price,
                    close_p=price,
                    volume=delta_vol,
                    cum_volume=cum_vol,
                    prev_close=prev_close,
                    day_low=day_low,
                    day_high=day_high,
                    session_tag=session_tag,
                    currency=currency,
                    merge_ohlc=True,
                    ingest_origin="stockclockone",
                )
                db.flush()

                # Optional intraday OHLC points pushed by phone
                for pt in (item.get("points") or [])[-30:]:
                    pt_ts = pt.get("epoch_sec")
                    pt_price = pt.get("price")
                    if pt_ts and pt_price and float(pt_price) > 0:
                        pt_dt = floor_to_bucket(
                            datetime.fromtimestamp(float(pt_ts), tz=timezone.utc).replace(tzinfo=None),
                            "1m",
                        )
                        pt_v = float(pt["volume"]) if pt.get("volume") is not None else None
                        upsert_candle(
                            db,
                            inst,
                            "1m",
                            pt_dt,
                            open_p=float(pt_price),
                            high_p=float(pt_price),
                            low_p=float(pt_price),
                            close_p=float(pt_price),
                            volume=pt_v,
                            prev_close=prev_close,
                            session_tag=session_tag,
                            currency=currency,
                            merge_ohlc=True,
                            ingest_origin="stockclockone",
                        )

                rollup_higher_timeframes(db, inst, bucket, ingest_origin="stockclockone")
                accepted += 1
            except Exception as exc:
                errors.append(str(exc))

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    with _status_lock:
        collector_status["last_ingest_at"] = now_utc.isoformat(timespec="seconds") + "Z"
        collector_status["ingest_count"] += accepted

    add_log("StockClockOne", f"Przyjęto {accepted} notowań z telefonu (bez dodatkowych zapytań do API)", "OK", "ok", info="INGEST")
    return {"accepted": accepted, "errors": errors}


# ---------------------------------------------------------------------------
# Direct pull collectors (used when phone is NOT feeding that instrument)
# ---------------------------------------------------------------------------

def _collect_yahoo(instrument, force_backfill=False):
    db = SessionLocal()
    try:
        need_backfill = force_backfill or (instrument.id not in _backfilled_ids)
        if not need_backfill:
            cnt = db.query(Candle).filter(
                Candle.instrument_id == instrument.id,
                Candle.timeframe == "1m",
            ).count()
            need_backfill = cnt < 5

        tfs_to_fetch = ("1m", "5m", "15m", "1h") if need_backfill else ("1m",)
        latest_price = None
        currency = instrument.currency
        total_upserted = 0
        latest_1m_bucket = None

        for tf in tfs_to_fetch:
            rng = None if need_backfill else "1d"
            info, bars = fetch_yahoo_candles(instrument.symbol, timeframe=tf, range_override=rng)
            currency = info.get("currency") or currency
            latest_price = info.get("last_price") or latest_price

            if currency and instrument.currency != currency:
                tracked = db.query(Instrument).filter(Instrument.id == instrument.id).first()
                if tracked:
                    tracked.currency = currency
                    tracked.exchange = info.get("exchange") or tracked.exchange
                    tracked.updated_at = utc_now_naive()
                    instrument.currency = currency

            # Keep up to 1000 1m bars on backfill (~2 full days) or 250 on higher TFs
            cap = 1000 if (need_backfill and tf == "1m") else (300 if need_backfill else 20)
            slice_bars = bars[-cap:]
            for b in slice_bars:
                upsert_candle(
                    db,
                    instrument,
                    tf,
                    b["bucket_start"],
                    open_p=b["open"],
                    high_p=b["high"],
                    low_p=b["low"],
                    close_p=b["close"],
                    volume=b["volume"],
                    cum_volume=b["cum_volume"],
                    prev_close=b["prev_close"],
                    day_low=b["day_low"],
                    day_high=b["day_high"],
                    session_tag=b["session_tag"],
                    currency=b["currency"],
                    merge_ohlc=False,
                )
                total_upserted += 1
                if tf == "1m":
                    latest_1m_bucket = b["bucket_start"]

        if not need_backfill and latest_1m_bucket is not None:
            rollup_higher_timeframes(db, instrument, latest_1m_bucket)

        db.commit()
        _backfilled_ids.add(instrument.id)
        mode = "backfill" if need_backfill else "live"
        add_log("Yahoo", f"{instrument.symbol}: {latest_price} {currency or ''} ({mode}, {total_upserted} świec)", "OK", "ok", info=mode)
    except Exception as exc:
        db.rollback()
        add_log("Yahoo", f"{instrument.symbol}: {exc}", "ERROR")
    finally:
        db.close()


def _collect_deutsche_boerse(instrument):
    db = SessionLocal()
    try:
        q = fetch_deutsche_boerse_quote(instrument.isin, instrument.mic or "XETR")
        bucket = floor_to_bucket(q["timestamp_utc"], "1m")
        delta_vol = _compute_delta_volume(db, instrument, bucket, q["cum_volume"])

        row = upsert_candle(
            db,
            instrument,
            "1m",
            bucket,
            open_p=q["last_price"],
            high_p=q["last_price"],
            low_p=q["last_price"],
            close_p=q["last_price"],
            volume=delta_vol,
            cum_volume=q["cum_volume"],
            prev_close=q["prev_close"],
            day_low=q["day_low"],
            day_high=q["day_high"],
            session_tag=q["session_tag"],
            currency=q["currency"],
            merge_ohlc=True,
        )
        db.flush()
        rollup_higher_timeframes(db, instrument, bucket)
        db.commit()
        tone = "up" if (row and row.direction == 2) else ("down" if (row and row.direction == 1) else "ok")
        add_log(
            instrument.mic or "DB",
            f"{instrument.symbol}: {q['last_price']} {q['currency']} (Δvol={delta_vol if delta_vol is not None else '-'})",
            "OK",
            tone,
            info=q["session_tag"],
        )
    except Exception as exc:
        db.rollback()
        add_log(instrument.mic or "DB", f"{instrument.symbol}: {exc}", "ERROR")
    finally:
        db.close()


def _collect_tradingview_batch(instruments):
    if not instruments:
        return
    try:
        batch = fetch_tradingview_batch([i.symbol for i in instruments])
    except Exception as exc:
        add_log("TradingView", f"Błąd batch scanner: {exc}", "ERROR")
        return

    now_utc = utc_now_naive()
    for instrument in instruments:
        db = SessionLocal()
        try:
            tv = batch.get(instrument.symbol.upper())
            if not tv:
                add_log("TradingView", f"{instrument.symbol}: brak odpowiedzi w scannerze", "ERROR")
                continue

            if tv.get("currency") and instrument.currency != tv["currency"]:
                tracked = db.query(Instrument).filter(Instrument.id == instrument.id).first()
                if tracked:
                    tracked.currency = tv["currency"]
                    tracked.exchange = tv.get("exchange") or tracked.exchange
                    tracked.updated_at = now_utc

            prev_1m = (
                db.query(Candle)
                .filter(Candle.instrument_id == instrument.id, Candle.timeframe == "1m")
                .order_by(Candle.bucket_start.desc())
                .first()
            )
            market_moved = (
                prev_1m is None
                or prev_1m.cum_volume != tv.get("cum_volume")
                or prev_1m.close != tv.get("last_price")
            )
            target_bucket_1m = floor_to_bucket(now_utc, "1m") if market_moved else prev_1m.bucket_start

            bars = tv.get("bars") or {}
            b1 = bars.get("1m")
            if b1:
                row = upsert_candle(
                    db,
                    instrument,
                    "1m",
                    target_bucket_1m,
                    open_p=b1["open"],
                    high_p=b1["high"],
                    low_p=b1["low"],
                    close_p=b1["close"],
                    volume=b1["volume"],
                    cum_volume=tv.get("cum_volume"),
                    prev_close=tv.get("prev_close"),
                    day_low=tv.get("day_low"),
                    day_high=tv.get("day_high"),
                    session_tag="TV LIVE" if market_moved else "TV LAST",
                    currency=tv.get("currency"),
                    merge_ohlc=False,
                )
            elif tv.get("last_price"):
                row = upsert_candle(
                    db,
                    instrument,
                    "1m",
                    target_bucket_1m,
                    open_p=tv["last_price"],
                    high_p=tv["last_price"],
                    low_p=tv["last_price"],
                    close_p=tv["last_price"],
                    volume=None,
                    cum_volume=tv.get("cum_volume"),
                    prev_close=tv.get("prev_close"),
                    day_low=tv.get("day_low"),
                    day_high=tv.get("day_high"),
                    session_tag="TV LIVE" if market_moved else "TV LAST",
                    currency=tv.get("currency"),
                    merge_ohlc=True,
                )
            else:
                raise RuntimeError("Brak kursu w odpowiedzi TradingView.")

            for tf in ("5m", "15m", "1h"):
                bt = bars.get(tf)
                if bt:
                    tb = floor_to_bucket(target_bucket_1m, tf)
                    upsert_candle(
                        db,
                        instrument,
                        tf,
                        tb,
                        open_p=bt["open"],
                        high_p=bt["high"],
                        low_p=bt["low"],
                        close_p=bt["close"],
                        volume=bt["volume"],
                        cum_volume=tv.get("cum_volume"),
                        prev_close=tv.get("prev_close"),
                        day_low=tv.get("day_low"),
                        day_high=tv.get("day_high"),
                        session_tag="TV LIVE" if market_moved else "TV LAST",
                        currency=tv.get("currency"),
                        merge_ohlc=False,
                    )

            db.commit()
            tone = "up" if (row and row.direction == 2) else ("down" if (row and row.direction == 1) else "ok")
            add_log(
                "TradingView",
                f"{instrument.symbol}: {tv['last_price']} {tv.get('currency') or ''} (vol1m={b1['volume'] if b1 else '-'})",
                "OK",
                tone,
                info="LIVE" if market_moved else "LAST",
            )
        except Exception as exc:
            db.rollback()
            add_log("TradingView", f"{instrument.symbol}: {exc}", "ERROR")
        finally:
            db.close()


def run_collection_cycle():
    global _last_retention_day

    today = utc_now_naive().strftime("%Y-%m-%d")
    if _last_retention_day != today:
        try:
            removed = apply_retention_policy()
            if removed > 0:
                add_log("Retention", f"Usunięto {removed} przeterminowanych świec zgodnie z polityką retencji.", "OK")
            _last_retention_day = today
        except Exception as exc:
            add_log("Retention", f"Błąd retencji: {exc}", "ERROR")

    if COLLECTOR_MODE == "ingest":
        with _status_lock:
            collector_status["state"] = "ready"
            collector_status["message"] = "Tryb odbiornika (czeka na dane z Stock Clock One)"
            collector_status["last_cycle_at"] = utc_now_naive().isoformat(timespec="seconds") + "Z"
            collector_status["next_cycle_at"] = (utc_now_naive() + timedelta(seconds=REFRESH_SECONDS)).isoformat(timespec="seconds") + "Z"
        return

    with _status_lock:
        collector_status["state"] = "collecting"
        collector_status["message"] = "Pobieranie świec z API…"

    get_google_reference(force=False, log_fn=add_log)

    db = SessionLocal()
    try:
        instruments = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.id.asc()).all()
    finally:
        db.close()

    tv_list = []
    skipped_phone = 0
    for inst in instruments:
        if _is_fed_by_phone(inst):
            skipped_phone += 1
            continue
        if inst.source == "yahoo":
            _collect_yahoo(inst)
        elif inst.source == "deutsche_boerse":
            _collect_deutsche_boerse(inst)
        elif inst.source == "tradingview":
            tv_list.append(inst)

    if tv_list:
        _collect_tradingview_batch(tv_list)

    now_utc = utc_now_naive()
    next_utc = now_utc + timedelta(seconds=REFRESH_SECONDS)
    msg = f"Aktywne ({len(instruments)} źródeł" + (f", {skipped_phone} z telefonu" if skipped_phone else "") + ")"
    with _status_lock:
        collector_status["state"] = "ready"
        collector_status["message"] = msg
        collector_status["last_cycle_at"] = now_utc.isoformat(timespec="seconds") + "Z"
        collector_status["next_cycle_at"] = next_utc.isoformat(timespec="seconds") + "Z"
        collector_status["cycle_count"] += 1


def trigger_immediate_refresh():
    refresh_requested.set()


def get_hourly_refresh_status(instrument_id=None):
    """Return cooldown state (seconds left until next allowed manual refresh)."""
    now = utc_now_naive()
    with _status_lock:
        last_dt = _inst_refresh_mono.get(int(instrument_id)) if instrument_id is not None else _all_refresh_at
    if not last_dt:
        return {
            "cooldown_total_sec": HOURLY_REFRESH_COOLDOWN_SEC,
            "cooldown_remaining_sec": 0,
            "can_refresh": True,
            "last_refresh_at": None,
            "next_allowed_at": None,
        }
    elapsed = (now - last_dt).total_seconds()
    rem = max(0, int(HOURLY_REFRESH_COOLDOWN_SEC - elapsed + 0.999))
    next_dt = last_dt + timedelta(seconds=HOURLY_REFRESH_COOLDOWN_SEC)
    return {
        "cooldown_total_sec": HOURLY_REFRESH_COOLDOWN_SEC,
        "cooldown_remaining_sec": rem,
        "can_refresh": rem == 0,
        "last_refresh_at": last_dt.isoformat(timespec="seconds") + "Z",
        "next_allowed_at": next_dt.isoformat(timespec="seconds") + "Z" if rem > 0 else None,
    }


def refresh_single_instrument_now(instrument_id):
    """Rate-limited (5 min) on-demand refresh for a single instrument following collector rules."""
    global _inst_refresh_mono
    st = get_hourly_refresh_status(instrument_id)
    if not st["can_refresh"]:
        return {"ok": False, "status": "cooldown", **st}

    db = SessionLocal()
    try:
        inst = db.get(Instrument, int(instrument_id))
        if not inst or inst.deleted_at is not None:
            return {"ok": False, "status": "not_found"}
    finally:
        db.close()

    now = utc_now_naive()
    with _status_lock:
        _inst_refresh_mono[int(instrument_id)] = now

    if inst.source == "yahoo":
        _collect_yahoo(inst, force_backfill=False)
    elif inst.source == "deutsche_boerse":
        _collect_deutsche_boerse(inst)
    elif inst.source == "tradingview":
        _collect_tradingview_batch([inst])

    add_log("Refresh", f"Ręczne odświeżenie {inst.symbol} ({inst.source}) — limit 5 min aktywny", "OK", "ok")
    return {
        "ok": True,
        "status": "refreshed",
        "instrument_id": inst.id,
        "symbol": inst.symbol,
        "source": inst.source,
        "cooldown_total_sec": HOURLY_REFRESH_COOLDOWN_SEC,
        "cooldown_remaining_sec": HOURLY_REFRESH_COOLDOWN_SEC,
        "can_refresh": False,
        "last_refresh_at": now.isoformat(timespec="seconds") + "Z",
        "next_allowed_at": (now + timedelta(seconds=HOURLY_REFRESH_COOLDOWN_SEC)).isoformat(timespec="seconds") + "Z",
    }


def refresh_all_instruments_now():
    """Rate-limited (5 min) on-demand full cycle trigger (non-blocking background refresh)."""
    global _all_refresh_at
    st = get_hourly_refresh_status(None)
    if not st["can_refresh"]:
        return {"ok": False, "status": "cooldown", **st}

    now = utc_now_naive()
    with _status_lock:
        _all_refresh_at = now
    trigger_immediate_refresh()
    add_log("Refresh", "Ręczne odświeżenie wszystkich spółek — uruchomiono cykl (limit 5 min)", "OK", "ok")
    return {
        "ok": True,
        "status": "scheduled",
        "cooldown_total_sec": HOURLY_REFRESH_COOLDOWN_SEC,
        "cooldown_remaining_sec": HOURLY_REFRESH_COOLDOWN_SEC,
        "can_refresh": False,
        "last_refresh_at": now.isoformat(timespec="seconds") + "Z",
        "next_allowed_at": (now + timedelta(seconds=HOURLY_REFRESH_COOLDOWN_SEC)).isoformat(timespec="seconds") + "Z",
    }


def invalidate_backfill(instrument_id):
    _backfilled_ids.discard(instrument_id)


def get_collector_status():
    now_utc = utc_now_naive()
    active_phone_syms = []
    db = SessionLocal()
    try:
        cutoff = now_utc - timedelta(seconds=INGEST_PAUSE_SECONDS)
        rows = (
            db.query(Instrument.symbol)
            .filter(Instrument.active == 1, Instrument.last_ingest_at >= cutoff)
            .all()
        )
        active_phone_syms = sorted({r[0] for r in rows if r[0]})
    except Exception:
        active_phone_syms = []
    finally:
        db.close()

    with _status_lock:
        snap = dict(collector_status)

    last_ing = snap.get("last_ingest_at")
    sec_since = None
    if last_ing:
        try:
            dt = datetime.fromisoformat(last_ing.replace("Z", "")).replace(tzinfo=None)
            sec_since = max(0, int((now_utc - dt).total_seconds()))
        except Exception:
            sec_since = None

    phone_active = bool(active_phone_syms) or (sec_since is not None and sec_since <= INGEST_PAUSE_SECONDS)
    if phone_active and snap.get("mode") == "auto":
        energy_mode = "phone_feeding"
    elif phone_active:
        energy_mode = "hybrid"
    else:
        energy_mode = "server_pull"

    snap["seconds_since_phone_push"] = sec_since
    snap["phone_active"] = phone_active
    snap["phone_active_symbols"] = active_phone_syms
    snap["phone_active_count"] = len(active_phone_syms)
    snap["energy_mode"] = energy_mode
    snap["ingest_pause_seconds"] = INGEST_PAUSE_SECONDS
    return snap


def collector_loop():
    add_log("System", f"Start kolektora (tryb={COLLECTOR_MODE}, cykl={REFRESH_SECONDS}s)", "OK")
    while True:
        try:
            run_collection_cycle()
        except Exception as exc:
            with _status_lock:
                collector_status["state"] = "error"
                collector_status["message"] = f"Błąd cyklu: {exc}"
            add_log("System", f"Błąd cyklu kolektora: {exc}", "ERROR")

        triggered = refresh_requested.wait(timeout=REFRESH_SECONDS)
        if triggered:
            refresh_requested.clear()
