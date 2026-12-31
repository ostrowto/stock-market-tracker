import json
import os
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, OperationalError

from analytics import compute_direction
from config import (
    BASE_DIR,
    COLLECTOR_MODE,
    COLLECTOR_NODE,
    INGEST_PAUSE_SECONDS,
    ORANGE_PI_URL,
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
from models import AppSetting, Candle, Instrument, Log, PowerSwapRun, SessionLocal, apply_retention_policy
from time_reference import cached_google_utc, get_google_reference

PROTOCOL_VERSION = "1.0"
APP_VERSION_LABEL = "6.12"
_CONTROL_SETTING_KEY = "collector_control"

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
VALID_SOURCES = ("orange_pi", "pc", "phone")
_DEFAULT_PRIORITY = "orange_pi" if (COLLECTOR_NODE == "orange_pi" or bool(ORANGE_PI_URL)) else "pc"
_SOURCE_LABELS = {
    "orange_pi": "Orange Pi",
    "pc": "Komputer",
    "phone": "Telefon",
}
_SYNOLOGY_STATUS_FILE = BASE_DIR / "logs" / "synology_backup_status.json"
_CONTROL_SYNC_TTL_SEC = 3

_control_state = {
    "active_source": COLLECTOR_NODE,      # "orange_pi" | "pc" | "phone"
    "auto_switch": True,                  # True = honor priority automatically when node is online
    "source_priority": _DEFAULT_PRIORITY, # "orange_pi" | "pc" | "phone"
    "active_device_id": None,
    "last_sync_info": None,
    "updated_at": None,
}
_connected_phones = {}   # device_id -> dict
_dismissed_devices = set()  # device_ids user chose to keep current source for in session
_pending_switch = None   # dict describing phone requesting handover
_connected_pc = None     # dict describing active laptop compute node (on orange_pi)
_pc_dismissed = False    # user clicked "Zostań na Orange Pi" for current PC session
_PC_TIMEOUT_SECONDS = 120
_pc_shutdown_flag = threading.Event()  # set during graceful laptop Power-Off handover
_remote_synology_backup = None         # cached DS213j status mirrored from Orange Pi
_remote_orange_pi_status = None        # cached Orange Pi /api/status snapshot (on pc)
_shutdown_baseline = None              # {"started_at": iso, "opi_cycle_count": int, "opi_last_cycle_at": iso}
_control_loaded = False
_control_loaded_at = None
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


def get_synology_backup_status():
    """Read latest hourly Orange Pi -> Synology DS213j backup status JSON (or mirrored status from Orange Pi on PC)."""
    if not _SYNOLOGY_STATUS_FILE.exists():
        if _remote_synology_backup and isinstance(_remote_synology_backup, dict):
            return dict(_remote_synology_backup)
        return {
            "configured": False,
            "ok": False,
            "state": "unconfigured" if COLLECTOR_NODE == "orange_pi" else "none",
            "last_ok_at": None,
            "age_seconds": None,
            "size_mb": None,
            "file": None,
            "target": "//10.124.50.188/d2t/.../hourly",
            "schedule": "co 1 h (:05)",
            "error": None,
            "message": "Synology DS213j: brak pliku statusu (nie uruchomiono jeszcze synchronizacji)" if COLLECTOR_NODE == "orange_pi" else "Kopia DS213j raportowana przez Orange Pi",
        }
    try:
        data = json.loads(_SYNOLOGY_STATUS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Invalid JSON object")
    except Exception as exc:
        return {
            "configured": True,
            "ok": False,
            "state": "error",
            "last_ok_at": None,
            "age_seconds": None,
            "size_mb": None,
            "file": None,
            "target": "//10.124.50.188/d2t/.../hourly",
            "schedule": "co 1 h (:05)",
            "error": str(exc),
            "message": f"Błąd odczytu statusu kopii DS213j: {exc}",
        }

    configured = bool(data.get("configured", False))
    ok = bool(data.get("ok", False))
    last_ok_at = data.get("last_ok_at")
    age_seconds = None
    if last_ok_at:
        try:
            dt = datetime.fromisoformat(str(last_ok_at).replace("Z", "")).replace(tzinfo=None)
            age_seconds = max(0, int((utc_now_naive() - dt).total_seconds()))
        except Exception:
            age_seconds = None

    state = str(data.get("state") or ("ok" if ok else ("unconfigured" if not configured else "error"))).lower()
    if configured and ok and age_seconds is not None and age_seconds > 5400:
        state = "warn"
    msg = data.get("message")
    if not msg:
        if not configured:
            msg = "Synology DS213j: czeka na konfigurację SMB (/etc/synology-smb.cred)"
        elif state == "ok":
            msg = f"Synology DS213j OK · {data.get('size_mb') or '?'} MB"
        elif state == "warn":
            msg = f"Synology DS213j: kopia sprzed {int((age_seconds or 0) // 60)} min"
        else:
            msg = f"Synology DS213j: błąd ({data.get('error') or 'nieznany'})"

    return {
        "configured": configured,
        "ok": ok,
        "state": state,
        "last_ok_at": last_ok_at,
        "age_seconds": age_seconds,
        "size_mb": data.get("size_mb"),
        "file": data.get("file"),
        "local_backup_ok": bool(data.get("local_backup_ok", False)),
        "local_size_mb": data.get("local_size_mb"),
        "target": data.get("target") or "//10.124.50.188/d2t/.../hourly",
        "schedule": data.get("schedule") or "co 1 h (:05)",
        "error": data.get("error"),
        "updated_at": data.get("updated_at"),
        "message": msg,
    }


def _load_control_state_locked(force=False):
    """Load persisted handover configuration from DB app_settings (with short TTL so shared-DB nodes stay in sync)."""
    global _control_loaded, _control_loaded_at
    now = utc_now_naive()
    if not force and _control_loaded and _control_loaded_at and (now - _control_loaded_at).total_seconds() < _CONTROL_SYNC_TTL_SEC:
        return
    _control_loaded = True
    _control_loaded_at = now
    db = SessionLocal()
    try:
        row = db.get(AppSetting, _CONTROL_SETTING_KEY)
        if row and row.value_json:
            data = json.loads(row.value_json)
            if isinstance(data, dict):
                if data.get("active_source") in VALID_SOURCES:
                    _control_state["active_source"] = data["active_source"]
                if "auto_switch" in data:
                    _control_state["auto_switch"] = bool(data["auto_switch"])
                if data.get("source_priority") in VALID_SOURCES:
                    _control_state["source_priority"] = data["source_priority"]
                _control_state["active_device_id"] = data.get("active_device_id")
                _control_state["last_sync_info"] = data.get("last_sync_info")
                _control_state["updated_at"] = data.get("updated_at")
    except Exception:
        pass
    finally:
        db.close()


def _persist_control_state():
    with _status_lock:
        payload = dict(_control_state)
    now = utc_now_naive()
    payload["updated_at"] = now.isoformat(timespec="seconds") + "Z"
    db = SessionLocal()
    try:
        row = db.get(AppSetting, _CONTROL_SETTING_KEY)
        if not row:
            row = AppSetting(key=_CONTROL_SETTING_KEY, value_json=json.dumps(payload), updated_at=now)
            db.add(row)
        else:
            row.value_json = json.dumps(payload)
            row.updated_at = now
        db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def _prune_stale_phones_locked(now_utc):
    """Mark/remove phones whose heartbeat expired and clear pending switch if gone."""
    global _pending_switch
    stale = []
    for dev_id, info in list(_connected_phones.items()):
        last_seen = info.get("_last_seen_dt")
        if last_seen and (now_utc - last_seen).total_seconds() > INGEST_PAUSE_SECONDS:
            stale.append(dev_id)
    for dev_id in stale:
        _connected_phones.pop(dev_id, None)
        _dismissed_devices.discard(dev_id)
    if _pending_switch and _pending_switch.get("device_id") not in _connected_phones:
        _pending_switch = None


def _phone_is_collecting(info):
    if not info or not info.get("enabled"):
        return False
    if info.get("collecting"):
        return True
    last_q = int(info.get("last_quote_at_ms") or 0)
    if last_q > 0:
        age = (datetime.now(timezone.utc).timestamp() * 1000.0 - last_q) / 1000.0
        return age < INGEST_PAUSE_SECONDS
    return False


def _is_fed_by_phone(instrument):
    """
    Skip direct node API polling only when:
    - collector is NOT forced to 'pull'
    - active_source is 'phone' (confirmed handover or auto-switch)
    - AND this instrument received a recent push from Stock Clock One.
    If active_source == COLLECTOR_NODE, this node always collects directly so no duplication or stale gap occurs.
    """
    if COLLECTOR_MODE == "pull":
        return False
    with _status_lock:
        _load_control_state_locked()
        active_src = _control_state.get("active_source", COLLECTOR_NODE)
    if active_src != "phone":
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
                    # Do NOT resurrect intentionally soft-deleted or paused instruments pushed from a stale phone list
                    blocked = db.query(Instrument).filter(
                        func.upper(Instrument.symbol) == symbol,
                        Instrument.deleted_at.isnot(None),
                    ).first()
                    if blocked:
                        continue
                    paused = db.query(Instrument).filter(
                        func.upper(Instrument.symbol) == symbol,
                        Instrument.active == 0,
                    ).first()
                    if paused:
                        continue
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
                db.commit()
                accepted += 1
            except Exception as exc:
                db.rollback()
                errors.append(str(exc))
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

def _is_transient_db_race(exc):
    if not isinstance(exc, (IntegrityError, OperationalError)):
        return False
    orig = getattr(exc, "orig", None)
    code = None
    if orig is not None and getattr(orig, "args", None):
        code = orig.args[0]
    if code in (1062, 1205, 1213):
        return True
    msg = str(exc).lower()
    return ("duplicate entry" in msg) or ("deadlock" in msg) or ("lock wait timeout" in msg)


def _collect_yahoo(instrument, force_backfill=False):
    # 1. Decide backfill vs live without holding DB locks across HTTP calls
    if force_backfill:
        need_backfill = True
    elif instrument.id in _backfilled_ids:
        need_backfill = False
    else:
        chk_db = SessionLocal()
        try:
            cnt = chk_db.query(Candle).filter(
                Candle.instrument_id == instrument.id,
                Candle.timeframe == "1m",
            ).count()
            need_backfill = cnt < 20
            if not need_backfill:
                _backfilled_ids.add(instrument.id)
        except Exception as exc:
            add_log("Yahoo", f"{instrument.symbol}: {exc}", "ERROR")
            return
        finally:
            chk_db.close()

    # 2. Fetch Yahoo candles outside any DB write transaction
    tfs_to_fetch = ("1m", "5m", "15m", "1h") if need_backfill else ("1m",)
    fetched = []
    latest_price = None
    currency = instrument.currency
    exchange_from_api = None
    try:
        for tf in tfs_to_fetch:
            rng = None if need_backfill else "1d"
            info, bars = fetch_yahoo_candles(instrument.symbol, timeframe=tf, range_override=rng)
            currency = info.get("currency") or currency
            latest_price = info.get("last_price") or latest_price
            exchange_from_api = info.get("exchange") or exchange_from_api
            cap = 1000 if (need_backfill and tf == "1m") else (300 if need_backfill else 20)
            fetched.append((tf, bars[-cap:]))
    except Exception as exc:
        add_log("Yahoo", f"{instrument.symbol}: {exc}", "ERROR")
        return

    # 3. Persist with retry on transient phone-vs-pull races (1062 duplicate / 1213 deadlock / 1205 timeout)
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        db = SessionLocal()
        try:
            total_upserted = 0
            latest_1m_bucket = None

            if currency and instrument.currency != currency:
                tracked = db.query(Instrument).filter(Instrument.id == instrument.id).first()
                if tracked:
                    tracked.currency = currency
                    tracked.exchange = exchange_from_api or tracked.exchange
                    tracked.updated_at = utc_now_naive()

            for tf, slice_bars in fetched:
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
            if currency and instrument.currency != currency:
                instrument.currency = currency
            _backfilled_ids.add(instrument.id)
            mode = "backfill" if need_backfill else "live"
            add_log("Yahoo", f"{instrument.symbol}: {latest_price} {currency or ''} ({mode}, {total_upserted} świec)", "OK", "ok", info=mode)
            return
        except Exception as exc:
            db.rollback()
            if attempt < max_attempts and _is_transient_db_race(exc):
                time.sleep(0.2 * attempt)
                continue
            add_log("Yahoo", f"{instrument.symbol}: {exc}", "ERROR")
            return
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

    if _pc_shutdown_flag.is_set():
        now_utc = utc_now_naive()
        with _status_lock:
            collector_status["state"] = "ready"
            collector_status["message"] = "Procedura zamknięcia aktywna — przekazano zbieranie na Orange Pi"
            collector_status["last_cycle_at"] = now_utc.isoformat(timespec="seconds") + "Z"
            collector_status["next_cycle_at"] = (now_utc + timedelta(seconds=REFRESH_SECONDS)).isoformat(timespec="seconds") + "Z"
        return

    # Check phone / PC timeouts even when no browser is polling /api/status
    _check_auto_fallback_to_pc()
    _check_auto_fallback_from_pc()

    with _status_lock:
        _load_control_state_locked(force=True)
        active_src = _control_state.get("active_source", COLLECTOR_NODE)

    # Stand down cleanly when another node (e.g. Komputer vs Orange Pi) owns polling
    if COLLECTOR_MODE != "pull" and active_src not in (COLLECTOR_NODE, "phone"):
        owner_lbl = _SOURCE_LABELS.get(active_src, active_src)
        self_lbl = _SOURCE_LABELS.get(COLLECTOR_NODE, COLLECTOR_NODE)
        now_utc = utc_now_naive()
        with _status_lock:
            collector_status["state"] = "ready"
            collector_status["message"] = f"Wstrzymano (dane zbiera {owner_lbl} — {self_lbl} odpoczywa)"
            collector_status["last_cycle_at"] = now_utc.isoformat(timespec="seconds") + "Z"
            collector_status["next_cycle_at"] = (now_utc + timedelta(seconds=REFRESH_SECONDS)).isoformat(timespec="seconds") + "Z"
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

    from market_calendar import should_poll_instrument

    tv_list = []
    skipped_phone = 0
    skipped_closed = 0
    for inst in instruments:
        if _is_fed_by_phone(inst):
            skipped_phone += 1
            continue
        poll_ok, _ex_st = should_poll_instrument(inst)
        if not poll_ok:
            skipped_closed += 1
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
    extras = []
    if skipped_phone:
        extras.append(f"{skipped_phone} z telefonu")
    if skipped_closed:
        extras.append(f"{skipped_closed} zamknięte/święto")
    msg = f"Aktywne ({len(instruments)} źródeł" + (", " + ", ".join(extras) if extras else "") + ")"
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


def _sanitize_phone_public(info):
    return {
        k: v for k, v in info.items() if not k.startswith("_")
    }


def _check_auto_fallback_to_pc():
    """If active_source is 'phone' but no enabled/alive phone remains, resume preferred node (Orange Pi or PC)."""
    # When running as a laptop compute node sharing Orange Pi's MariaDB, Orange Pi receives
    # the phone's heartbeats & ingests — so only Orange Pi may decide when a phone timed out.
    if COLLECTOR_NODE == "pc" and ORANGE_PI_URL:
        return
    global _pending_switch
    now_utc = utc_now_naive()
    reverted_to = None
    with _status_lock:
        _load_control_state_locked()
        _prune_stale_phones_locked(now_utc)
        last_ing = collector_status.get("last_ingest_at")
        ing_alive = False
        if last_ing:
            try:
                dt = datetime.fromisoformat(last_ing.replace("Z", "")).replace(tzinfo=None)
                ing_alive = (now_utc - dt).total_seconds() <= INGEST_PAUSE_SECONDS
            except Exception:
                ing_alive = False
        enabled_phones = [p for p in _connected_phones.values() if p.get("enabled")]
        if _control_state.get("active_source") == "phone" and not enabled_phones and not ing_alive:
            prio = _control_state.get("source_priority", COLLECTOR_NODE)
            fallback = prio if prio in ("orange_pi", "pc") else COLLECTOR_NODE
            _control_state["active_source"] = fallback
            _control_state["active_device_id"] = None
            _pending_switch = None
            reverted_to = fallback
    if reverted_to:
        _persist_control_state()
        if reverted_to == COLLECTOR_NODE:
            trigger_immediate_refresh()
        add_log("HANDOVER", f"Telefon przestał wysyłać dane (>180 s) — automatyczny powrót pobierania na {_SOURCE_LABELS.get(reverted_to, reverted_to)}", "OK", "ok")


def handle_phone_handshake(payload, client_ip=""):
    """
    Process phone connect / heartbeat / disconnect notice from Stock Clock One.
    Implements safe version negotiation, data-collection confirmation, auto-switch,
    and user prompt generation without ever dropping quotes.
    """
    global _pending_switch
    now_utc = utc_now_naive()
    dev_id = str(payload.get("device_id") or "").strip()[:80] or (client_ip or "unknown-phone")
    dev_name = str(payload.get("device_name") or payload.get("device_model") or "Stock Clock One").strip()[:80]
    dev_model = str(payload.get("device_model") or dev_name).strip()[:60]
    manufacturer = str(payload.get("manufacturer") or "").strip()[:40]
    app_version = str(payload.get("app_version") or "unknown").strip()[:30]
    proto = str(payload.get("protocol_version") or PROTOCOL_VERSION).strip()[:20]
    enabled = bool(payload.get("enabled", True))
    collecting = bool(payload.get("collecting", False))
    last_quote_at_ms = int(payload.get("last_quote_at_ms") or 0)
    monitored_count = int(payload.get("monitored_count") or 0)
    watchlist_count = int(payload.get("watchlist_count") or 0)
    profile_slot = payload.get("profile_slot")
    profile_name = str(payload.get("profile_name") or "").strip()[:60]
    ip = str(payload.get("ip") or client_ip or "").strip()[:50]
    bat_pct = payload.get("battery_pct")
    if bat_pct is not None:
        try:
            bat_pct = max(0, min(100, int(bat_pct)))
        except Exception:
            bat_pct = None
    is_charging = payload.get("is_charging")
    if is_charging is not None:
        is_charging = bool(is_charging)
    power_source = str(payload.get("power_source") or "").strip()[:16] or None
    bat_temp_c = payload.get("battery_temp_c")
    if bat_temp_c is not None:
        try:
            bat_temp_c = round(float(bat_temp_c), 1)
        except Exception:
            bat_temp_c = None

    version_ok = proto.split(".")[0] == PROTOCOL_VERSION.split(".")[0]
    log_msg = None
    should_persist = False
    should_refresh_pc = False

    with _status_lock:
        _load_control_state_locked()
        _prune_stale_phones_locked(now_utc)

        if not enabled:
            was_active = (_control_state.get("active_source") == "phone")
            _connected_phones.pop(dev_id, None)
            _dismissed_devices.discard(dev_id)
            if _pending_switch and _pending_switch.get("device_id") == dev_id:
                _pending_switch = None
            remaining = [p for p in _connected_phones.values() if p.get("enabled")]
            if was_active and not remaining:
                prio = _control_state.get("source_priority", COLLECTOR_NODE)
                fallback = prio if prio in ("orange_pi", "pc") else COLLECTOR_NODE
                _control_state["active_source"] = fallback
                _control_state["active_device_id"] = None
                should_persist = True
                should_refresh_pc = (fallback == COLLECTOR_NODE)
                log_msg = f"Telefon {dev_name} ({ip or 'LAN'}) wyłączył PC/NAS — automatyczny powrót zbierania na {_SOURCE_LABELS.get(fallback, fallback)}"
            else:
                log_msg = f"Telefon {dev_name} ({ip or 'LAN'}) rozłączył PC/NAS"
        else:
            was_known = dev_id in _connected_phones
            prev_info = _connected_phones.get(dev_id) or {}
            info = {
                "device_id": dev_id,
                "device_name": dev_name,
                "device_model": dev_model,
                "manufacturer": manufacturer,
                "ip": ip,
                "app_version": app_version,
                "protocol_version": proto,
                "version_compatible": version_ok,
                "enabled": True,
                "collecting": collecting,
                "last_quote_at_ms": last_quote_at_ms,
                "monitored_count": monitored_count,
                "watchlist_count": watchlist_count,
                "profile_slot": profile_slot,
                "profile_name": profile_name,
                "battery_pct": bat_pct if bat_pct is not None else prev_info.get("battery_pct"),
                "is_charging": is_charging if is_charging is not None else prev_info.get("is_charging"),
                "power_source": power_source or prev_info.get("power_source"),
                "battery_temp_c": bat_temp_c if bat_temp_c is not None else prev_info.get("battery_temp_c"),
                "last_seen_at": now_utc.isoformat(timespec="seconds") + "Z",
                "_last_seen_dt": now_utc,
            }
            if prev_info.get("sync_summary"):
                info["sync_summary"] = prev_info["sync_summary"]
            _connected_phones[dev_id] = info
            phone_ready = _phone_is_collecting(info)

            if not was_known:
                log_msg = (
                    f"Połączono telefon {dev_name} ({ip or 'LAN'}, v{app_version}, "
                    f"obserwowane: {monitored_count}/{watchlist_count}, zbiera={'TAK' if phone_ready else 'CZEKA'})"
                )

            if _control_state.get("auto_switch") and version_ok and phone_ready:
                prio = _control_state.get("source_priority", _DEFAULT_PRIORITY)
                if prio == "phone" and _control_state.get("active_source") != "phone":
                    _control_state["active_source"] = "phone"
                    _control_state["active_device_id"] = dev_id
                    _pending_switch = None
                    should_persist = True
                    log_msg = f"Auto-przełączenie na telefon {dev_name} ({ip or 'LAN'}) — wersja zgodna i dane płyną"
                elif prio in ("orange_pi", "pc") and _control_state.get("active_source") == "phone":
                    _control_state["active_source"] = prio
                    _control_state["active_device_id"] = None
                    _pending_switch = None
                    should_persist = True
                    should_refresh_pc = (prio == COLLECTOR_NODE)
                    log_msg = f"Auto-tryb: priorytet {_SOURCE_LABELS.get(prio, prio)} — telefon {dev_name} działa jako podgląd"
            elif _control_state.get("active_source") == "pc" and dev_id not in _dismissed_devices and not _control_state.get("auto_switch"):
                _pending_switch = {
                    "device_id": dev_id,
                    "device_name": dev_name,
                    "device_model": dev_model,
                    "manufacturer": manufacturer,
                    "ip": ip,
                    "app_version": app_version,
                    "version_compatible": version_ok,
                    "collecting": phone_ready,
                    "monitored_count": monitored_count,
                    "watchlist_count": watchlist_count,
                    "last_quote_at_ms": last_quote_at_ms,
                    "profile_name": profile_name,
                    "requested_at": now_utc.isoformat(timespec="seconds") + "Z",
                }
            elif _control_state.get("active_source") == "phone" and _control_state.get("active_device_id") in (None, dev_id):
                _control_state["active_device_id"] = dev_id
                _pending_switch = None

        active_src = _control_state.get("active_source", COLLECTOR_NODE)
        auto_sw = bool(_control_state.get("auto_switch", True))
        prio = _control_state.get("source_priority", _DEFAULT_PRIORITY)
        pc_last_cycle = collector_status.get("last_cycle_at")
        pc_state = collector_status.get("state")
        pc_collecting = active_src == COLLECTOR_NODE and pc_state in ("ready", "collecting")
        has_pending = _pending_switch is not None and _pending_switch.get("device_id") == dev_id

    if should_persist:
        _persist_control_state()
    if should_refresh_pc:
        trigger_immediate_refresh()
    if log_msg:
        add_log("HANDOVER", log_msg, "OK", "ok")

    return {
        "status": "ok",
        "protocol_version": PROTOCOL_VERSION,
        "server_version": APP_VERSION_LABEL,
        "version_compatible": version_ok,
        "collector_node": COLLECTOR_NODE,
        "active_source": active_src,
        "auto_switch": auto_sw,
        "source_priority": prio,
        "pc_collecting": pc_collecting,
        "pc_last_cycle_at": pc_last_cycle,
        "pending_switch": has_pending,
        "sync_recommended": enabled,
        "synology_backup": get_synology_backup_status(),
        "message": (
            "Telefon zasila bazę (serwer w gotowości)" if active_src == "phone"
            else (
                "Orange Pi zbiera dane 24/7 — telefon i komputer w trybie podglądu" if active_src == "orange_pi"
                else ("PC zbiera dane — czeka na potwierdzenie" if has_pending else "Komputer zbiera dane bezpośrednio")
            )
        ),
    }


def switch_active_source(target, device_id=None, force=False, triggered_by="web"):
    """Safely switch collection ownership between 'orange_pi', 'pc', and 'phone' with data-loss guard."""
    global _pending_switch
    target = str(target or "").strip().lower()
    if target == "orangepi":
        target = "orange_pi"
    if target not in VALID_SOURCES:
        return {"ok": False, "error": "Invalid target (use 'orange_pi', 'pc', or 'phone').", "status_code": 400}

    now_utc = utc_now_naive()
    with _status_lock:
        _load_control_state_locked(force=True)
        _prune_stale_phones_locked(now_utc)
        enabled_phones = [p for p in _connected_phones.values() if p.get("enabled")]

        if target == "phone":
            chosen = None
            if device_id:
                chosen = _connected_phones.get(device_id)
            if not chosen and enabled_phones:
                chosen = sorted(enabled_phones, key=lambda x: x.get("last_seen_at") or "", reverse=True)[0]
            if not chosen:
                return {
                    "ok": False,
                    "error": "Brak połączonego telefonu z włączonym trybem PC/NAS.",
                    "status_code": 409,
                }
            if not _phone_is_collecting(chosen) and not force:
                return {
                    "ok": False,
                    "needs_confirmation": True,
                    "error": (
                        f"Telefon {chosen.get('device_name')} nie potwierdził jeszcze zbierania świeżych notowań. "
                        "Poczekaj na pierwszy cykl albo potwierdź wymuszenie."
                    ),
                    "status_code": 409,
                }
            _control_state["active_source"] = "phone"
            _control_state["active_device_id"] = chosen["device_id"]
            _dismissed_devices.discard(chosen["device_id"])
            _pending_switch = None
            dev_label = f"{chosen.get('device_name')} ({chosen.get('ip') or 'LAN'})"
        else:
            _control_state["active_source"] = target
            _control_state["active_device_id"] = None
            for dev in _connected_phones:
                _dismissed_devices.add(dev)
            _pending_switch = None
            if target == COLLECTOR_NODE:
                _pc_shutdown_flag.clear()
                _shutdown_baseline = None
            dev_label = _SOURCE_LABELS.get(target, target)

    _persist_control_state()
    if target == COLLECTOR_NODE:
        trigger_immediate_refresh()
        add_log("HANDOVER", f"[{triggered_by}] Przełączono zbieranie danych na {dev_label} (ten węzeł aktywny)", "OK", "ok")
    elif target == "phone":
        add_log("HANDOVER", f"[{triggered_by}] Przełączono zbieranie danych na telefon {dev_label}" + (" (wymuszone)" if force else ""), "OK", "ok")
    else:
        add_log("HANDOVER", f"[{triggered_by}] Przełączono zbieranie danych na {dev_label} — {_SOURCE_LABELS.get(COLLECTOR_NODE, COLLECTOR_NODE)} wstrzymuje pobieranie (odpoczywa)", "OK", "ok")
        if COLLECTOR_NODE != target:
            trigger_immediate_refresh()
    return {"ok": True, "collector": get_collector_status()}


def dismiss_switch_prompt(device_id=None):
    """User declined switching to phone for this connection session — stay safely on current source."""
    global _pending_switch
    with _status_lock:
        if device_id:
            _dismissed_devices.add(device_id)
        elif _pending_switch and _pending_switch.get("device_id"):
            _dismissed_devices.add(_pending_switch["device_id"])
        _pending_switch = None
    add_log("HANDOVER", "Odrzucono przełączenie na telefon — pobieranie pozostaje bez zmian", "OK", "ok")
    return {"ok": True, "collector": get_collector_status()}


def handle_pc_heartbeat(payload, client_ip=""):
    """Receive presence / graceful shutdown notice from the laptop compute node on Orange Pi."""
    global _connected_pc, _pc_dismissed
    now_utc = utc_now_naive()
    enabled = bool(payload.get("enabled", True))
    hostname = str(payload.get("hostname") or "Komputer").strip()[:60]
    app_role = str(payload.get("app_role") or "compute").strip()[:20]
    ip = str(payload.get("ip") or client_ip or "").strip()[:50]
    should_persist = False
    should_refresh = False
    log_msg = None

    with _status_lock:
        _load_control_state_locked(force=True)
        if not enabled:
            _connected_pc = None
            _pc_dismissed = False
            if COLLECTOR_NODE == "orange_pi" and _control_state.get("active_source") == "pc":
                _control_state["active_source"] = "orange_pi"
                _control_state["active_device_id"] = None
                should_persist = True
                should_refresh = True
                log_msg = f"Laptop {hostname} ({ip or 'LAN'}) zakończył pracę — Orange Pi przejmuje zbieranie danych"
        else:
            was_online = _connected_pc is not None
            _connected_pc = {
                "hostname": hostname,
                "ip": ip,
                "app_role": app_role,
                "last_seen_at": now_utc.isoformat(timespec="seconds") + "Z",
                "_last_seen_dt": now_utc,
            }
            if not was_online:
                _pc_dismissed = False
                log_msg = f"Wykryto laptop {hostname} ({ip or 'LAN'}, rola={app_role})"
            if (
                COLLECTOR_NODE == "orange_pi"
                and _control_state.get("auto_switch")
                and _control_state.get("source_priority") == "pc"
                and _control_state.get("active_source") == "orange_pi"
            ):
                _control_state["active_source"] = "pc"
                _control_state["active_device_id"] = None
                should_persist = True
                log_msg = f"Auto-priorytet Komputer: przekazano zbieranie na laptop {hostname} ({ip or 'LAN'}) — Orange Pi odpoczywa"

        active_src = _control_state.get("active_source", COLLECTOR_NODE)
        prio = _control_state.get("source_priority", _DEFAULT_PRIORITY)
        auto_sw = bool(_control_state.get("auto_switch", True))
        opi_cycle_count = int(collector_status.get("cycle_count") or 0)
        opi_last_cycle_at = collector_status.get("last_cycle_at")
        opi_state = collector_status.get("state")

    if should_persist:
        _persist_control_state()
    if should_refresh:
        trigger_immediate_refresh()
    if log_msg:
        add_log("HANDOVER", log_msg, "OK", "ok")

    return {
        "status": "ok",
        "collector_node": COLLECTOR_NODE,
        "active_source": active_src,
        "source_priority": prio,
        "auto_switch": auto_sw,
        "orange_pi_state": opi_state,
        "orange_pi_cycle_count": opi_cycle_count,
        "orange_pi_last_cycle_at": opi_last_cycle_at,
        "synology_backup": get_synology_backup_status(),
    }


def dismiss_pc_switch_prompt():
    global _pc_dismissed
    with _status_lock:
        _pc_dismissed = True
    if COLLECTOR_NODE == "pc" and ORANGE_PI_URL:
        try:
            _fetch_orange_pi_json("/api/ingest/dismiss-pc-prompt", method="POST", body={}, timeout=4)
        except Exception:
            pass
    add_log("HANDOVER", "Odrzucono przełączenie na laptop — zbieranie pozostaje na Orange Pi", "OK", "ok")
    return {"ok": True, "collector": get_collector_status()}


def _check_auto_fallback_from_pc():
    """On Orange Pi: if active_source is 'pc' and laptop heartbeat expired (>120s), resume automatically."""
    global _connected_pc, _pc_dismissed
    if COLLECTOR_NODE != "orange_pi":
        return
    now_utc = utc_now_naive()
    reverted = False
    with _status_lock:
        if _connected_pc is not None:
            last_dt = _connected_pc.get("_last_seen_dt")
            if last_dt and (now_utc - last_dt).total_seconds() > _PC_TIMEOUT_SECONDS:
                _connected_pc = None
                _pc_dismissed = False
        _load_control_state_locked()
        if _control_state.get("active_source") == "pc" and _connected_pc is None:
            _control_state["active_source"] = "orange_pi"
            _control_state["active_device_id"] = None
            reverted = True
    if reverted:
        _persist_control_state()
        trigger_immediate_refresh()
        add_log("HANDOVER", f"Brak sygnału z laptopa (>{_PC_TIMEOUT_SECONDS} s) — Orange Pi automatycznie przejmuje zbieranie danych", "OK", "ok")


def _fetch_orange_pi_json(path, method="GET", body=None, timeout=5):
    import urllib.request
    if not ORANGE_PI_URL:
        return None
    url = ORANGE_PI_URL + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def initiate_pc_shutdown_handover(target="auto"):
    """
    Graceful Power-Off procedure executed from the laptop UI before turning the laptop off.
    If an enabled phone is actively collecting (and target != 'orange_pi'), keeps the phone
    as active source and verifies Orange Pi is ready as 24/7 companion/fallback.
    Otherwise stops local polling and hands ownership back to Orange Pi.
    """
    global _shutdown_baseline
    _pc_shutdown_flag.set()
    now_utc = utc_now_naive()
    now_iso = now_utc.isoformat(timespec="seconds") + "Z"
    opi_before = None
    if ORANGE_PI_URL:
        try:
            opi_before = _fetch_orange_pi_json("/api/status", method="GET", timeout=4)
        except Exception:
            opi_before = None

    with _status_lock:
        _load_control_state_locked(force=True)
        _prune_stale_phones_locked(now_utc)
        local_phones = [p for p in _connected_phones.values() if p.get("enabled") and p.get("collecting")]
        opi_phones = [p for p in ((opi_before or {}).get("connected_phones") or []) if p.get("enabled", True) and p.get("collecting")]
        active_phones = local_phones or opi_phones
        cur_src = _control_state.get("active_source", COLLECTOR_NODE)
        if target == "auto":
            chosen_target = "phone" if (cur_src == "phone" and active_phones) else "orange_pi"
        elif target in ("phone", "orange_pi"):
            chosen_target = target
        else:
            chosen_target = "orange_pi"

        target_phone_name = (active_phones[0].get("device_name") if active_phones else None) or "Telefon"
        if chosen_target == "phone":
            # Keep active_source = 'phone' so the working phone continues feeding without interruption!
            _control_state["active_source"] = "phone"
        else:
            _control_state["active_source"] = "orange_pi"
            _control_state["active_device_id"] = None

        _shutdown_baseline = {
            "started_at": now_iso,
            "target": chosen_target,
            "target_phone_name": target_phone_name,
            "opi_cycle_count": int((opi_before or {}).get("cycle_count") or 0),
            "opi_last_cycle_at": (opi_before or {}).get("last_cycle_at"),
            "last_ingest_at": (opi_before or {}).get("last_ingest_at") or collector_status.get("last_ingest_at"),
        }
    _persist_control_state()

    opi_notify_ok = False
    if ORANGE_PI_URL:
        try:
            import socket
            _fetch_orange_pi_json(
                "/api/ingest/pc-heartbeat",
                method="POST",
                body={"enabled": False, "hostname": socket.gethostname()},
                timeout=5,
            )
            if chosen_target == "orange_pi":
                _fetch_orange_pi_json("/api/refresh", method="POST", body={}, timeout=4)
            opi_notify_ok = True
        except Exception as exc:
            add_log("HANDOVER", f"Błąd powiadomienia Orange Pi podczas zamykania: {exc}", "ERROR")

    tgt_txt = f"telefon {target_phone_name}" if chosen_target == "phone" else "Orange Pi"
    add_log("HANDOVER", f"Uruchomiono procedurę zamknięcia laptopa — zbieranie utrzymuje {tgt_txt}", "OK", "ok")
    return {
        "ok": True,
        "shutting_down": True,
        "target": chosen_target,
        "target_label": f"Telefon ({target_phone_name})" if chosen_target == "phone" else "Orange Pi",
        "orange_pi_url": ORANGE_PI_URL,
        "orange_pi_notified": opi_notify_ok,
        "baseline": _shutdown_baseline,
    }


def get_pc_shutdown_confirmation():
    """Poll Orange Pi directly (server-side, no CORS issues) to confirm live collection after handover."""
    global _remote_orange_pi_status, _remote_synology_backup
    base = _shutdown_baseline or {}
    target = base.get("target") or "orange_pi"
    if not ORANGE_PI_URL:
        if target == "phone":
            st = get_collector_status()
            phones = st.get("connected_phones") or []
            p_alive = bool(st.get("phone_active") or any(p.get("collecting") for p in phones))
            return {
                "ok": True,
                "confirmed": p_alive,
                "target": "phone",
                "target_label": base.get("target_phone_name") or "Telefon",
                "orange_pi_state": st.get("state"),
                "orange_pi_active_source": st.get("active_source"),
                "orange_pi_energy_mode": st.get("energy_mode"),
                "active_instruments": st.get("active_instruments") or 0,
                "shutting_down": _pc_shutdown_flag.is_set(),
            }
        return {"ok": False, "confirmed": False, "error": "Brak skonfigurowanego ORANGE_PI_URL w .env"}
    try:
        st = _fetch_orange_pi_json("/api/status", method="GET", timeout=5)
    except Exception as exc:
        return {"ok": False, "confirmed": False, "target": target, "error": f"Brak odpowiedzi z Orange Pi: {exc}"}

    _remote_orange_pi_status = st
    if st.get("synology_backup"):
        _remote_synology_backup = st["synology_backup"]

    act = st.get("active_source")
    e_mode = st.get("energy_mode")
    c_state = st.get("state")
    c_count = int(st.get("cycle_count") or 0)
    last_c = st.get("last_cycle_at")
    started_at = base.get("started_at") or ""

    if target == "phone":
        local_st = get_collector_status()
        opi_phones = [p for p in (st.get("connected_phones") or []) if p.get("collecting")]
        loc_phones = [p for p in (local_st.get("connected_phones") or []) if p.get("collecting")]
        phone_alive = bool(st.get("phone_active") or local_st.get("phone_active") or opi_phones or loc_phones)
        opi_ready = c_state in ("ready", "collecting")
        confirmed = bool(phone_alive and opi_ready)
        phone_name = (
            (opi_phones[0].get("device_name") if opi_phones else None)
            or (loc_phones[0].get("device_name") if loc_phones else None)
            or base.get("target_phone_name")
            or "Telefon"
        )
        return {
            "ok": True,
            "confirmed": confirmed,
            "target": "phone",
            "target_label": f"Telefon ({phone_name})",
            "cycle_completed": confirmed,
            "orange_pi_state": c_state,
            "orange_pi_active_source": act,
            "orange_pi_energy_mode": e_mode,
            "orange_pi_cycle_count": c_count,
            "orange_pi_last_cycle_at": last_c,
            "orange_pi_message": st.get("message") or "",
            "active_instruments": st.get("active_instruments") or 0,
            "synology_backup": st.get("synology_backup"),
            "shutting_down": _pc_shutdown_flag.is_set(),
        }

    # Confirm genuinely: Orange Pi owns source, is NOT standby, AND either ran a fresh cycle or is actively collecting
    owns_source = act == "orange_pi" and e_mode != "standby"
    cycle_progressed = (
        c_count > int(base.get("opi_cycle_count") or 0)
        or (last_c and base.get("opi_last_cycle_at") and last_c != base.get("opi_last_cycle_at"))
        or (last_c and started_at and last_c >= started_at)
    )
    confirmed = bool(owns_source and (cycle_progressed or c_state == "collecting"))
    return {
        "ok": True,
        "confirmed": confirmed,
        "target": "orange_pi",
        "target_label": "Orange Pi",
        "cycle_completed": bool(owns_source and cycle_progressed),
        "orange_pi_state": c_state,
        "orange_pi_active_source": act,
        "orange_pi_energy_mode": e_mode,
        "orange_pi_cycle_count": c_count,
        "orange_pi_last_cycle_at": last_c,
        "orange_pi_message": st.get("message") or "",
        "active_instruments": st.get("active_instruments") or 0,
        "synology_backup": st.get("synology_backup"),
        "shutting_down": _pc_shutdown_flag.is_set(),
    }


def pc_heartbeat_loop():
    """Background daemon on laptop (COLLECTOR_NODE=pc + ORANGE_PI_URL) announcing presence every 20s."""
    import socket
    import time as py_time
    global _remote_synology_backup
    if COLLECTOR_NODE != "pc" or not ORANGE_PI_URL:
        return
    hostname = socket.gethostname()
    while True:
        try:
            resp = _fetch_orange_pi_json(
                "/api/ingest/pc-heartbeat",
                method="POST",
                body={
                    "hostname": hostname,
                    "app_role": "compute",
                    "enabled": not _pc_shutdown_flag.is_set(),
                },
                timeout=4,
            )
            if isinstance(resp, dict) and resp.get("synology_backup"):
                _remote_synology_backup = resp["synology_backup"]
        except Exception:
            pass
        py_time.sleep(20)


def set_collector_control_config(auto_switch=None, source_priority=None, triggered_by="web"):
    changed = []
    if source_priority == "orangepi":
        source_priority = "orange_pi"
    with _status_lock:
        _load_control_state_locked(force=True)
        if auto_switch is not None:
            _control_state["auto_switch"] = bool(auto_switch)
            changed.append(f"auto_switch={'ON' if _control_state['auto_switch'] else 'OFF'}")
        if source_priority in VALID_SOURCES:
            _control_state["source_priority"] = source_priority
            changed.append(f"priority={source_priority}")
    _persist_control_state()
    if changed:
        add_log("HANDOVER", f"[{triggered_by}] Zapisano konfigurację przepływu: {', '.join(changed)}", "OK", "ok")
    return get_collector_status()


def _normalize_sync_source(raw_src):
    s = str(raw_src or "yahoo").strip().lower()
    if "deutsche" in s or s in ("xetr", "xfra"):
        return "deutsche_boerse"
    if "trading" in s:
        return "tradingview"
    return "yahoo"


def _infer_phone_exchange(inst):
    mic = (inst.mic or "").upper()
    ex = (inst.exchange or "").upper()
    sym = (inst.symbol or "").upper()
    if mic == "XWAR" or sym.endswith(".WA"):
        return "GPW"
    if mic == "XETR" or (sym.endswith(".DE") and inst.source == "deutsche_boerse"):
        return "XETR"
    if mic == "XFRA" or sym.endswith(".F"):
        return "XFRA"
    if mic in ("XNAS", "NASDAQ") or ex == "NASDAQ":
        return "NASDAQ"
    if mic in ("XNYS", "NYSE") or ex == "NYSE":
        return "NYSE"
    if ex == "CRYPTO" or sym.endswith("-USD"):
        return "CRYPTO"
    if mic == "XTKS" or sym.endswith(".T"):
        return "TSE"
    if mic == "XKRX" or sym.endswith(".KS"):
        return "KRX"
    if mic == "XSAU" or sym.endswith(".SR"):
        return "TADAWUL"
    if mic == "XHKG" or sym.endswith(".HK"):
        return "HKEX"
    return ex or mic or "US"


def sync_sources_with_phone(
    items,
    device_id=None,
    device_name="Stock Clock One",
    profile_name=None,
    deleted_symbols=None,
    display_changes=None,
    silent_if_unchanged=False,
):
    """
    Bi-directional incremental merge of tracked sources/instruments between Stock Clock One and MariaDB.
    - Applies intentional deletions from phone (`deleted_symbols`) via soft-delete (`active=0, deleted_at=now`).
    - Applies explicit visibility toggles from phone (`display_changes`: {symbol: bool}) to `main_view`.
    - Propagates intentional PC soft-deletions (`deleted_at IS NOT NULL`) via `remove_from_phone` so deleted stocks stay gone.
    - Adds missing phone instruments to DB (without duplicates, skipping soft-deleted tombstones).
    - Fills missing ISIN/MIC/exchange on matched DB instruments.
    - Returns PC instruments missing on phone (`add_to_phone`) with `is_displayed = bool(inst.main_view)`.
    - Returns authoritative `display_states` ({symbol: bool(inst.main_view)}) so the phone mirrors the web UI 1:1.
    - Logs the sync outcome (skipped when `silent_if_unchanged=True` and nothing changed).
    """
    now_utc = utc_now_naive()
    added_to_pc = []
    updated_on_pc = []
    removed_on_pc = []
    display_updated_on_pc = []
    remove_from_phone = []
    phone_keys = set()
    phone_syms = set()
    phone_deleted = {
        str(s).strip().upper()
        for s in (deleted_symbols or [])
        if str(s).strip()
    }
    phone_display_changes = {}
    if isinstance(display_changes, dict):
        for k, v in display_changes.items():
            sym_k = str(k or "").strip().upper()
            if sym_k and len(sym_k) <= 30:
                phone_display_changes[sym_k] = bool(v)

    db = SessionLocal()
    try:
        all_db = db.query(Instrument).all()
        active_db = [r for r in all_db if r.active == 1 and r.deleted_at is None]
        deleted_db = [r for r in all_db if r.deleted_at is not None]
        deleted_pc_syms = {(r.symbol or "").upper() for r in deleted_db if r.symbol}
        max_order = max((int(r.sort_order or 0) for r in active_db), default=0)

        # 1) Apply intentional deletions reported by the phone (soft-delete only — never drop candle history)
        if phone_deleted:
            still_active = []
            for inst in active_db:
                sym_u = (inst.symbol or "").upper()
                if sym_u in phone_deleted:
                    inst.active = 0
                    inst.deleted_at = now_utc
                    inst.updated_at = now_utc
                    removed_on_pc.append(sym_u)
                    deleted_pc_syms.add(sym_u)
                else:
                    still_active.append(inst)
            active_db = still_active

        active_syms = {(r.symbol or "").upper() for r in active_db if r.symbol}
        # Tombstones that are truly deleted (not re-added as active)
        tombstone_syms = deleted_pc_syms - active_syms

        # 2) Merge phone items incrementally
        for raw in (items or []):
            if not isinstance(raw, dict):
                continue
            symbol = str(raw.get("symbol") or "").strip().upper()
            if not symbol or len(symbol) > 30:
                continue
            if symbol in phone_deleted:
                continue
            source = _normalize_sync_source(raw.get("source"))
            mic = str(raw.get("mic") or "").strip().upper()[:20] or None
            exchange = str(raw.get("exchange") or raw.get("exchangeLabel") or mic or "").strip().upper()[:40] or None
            isin = str(raw.get("isin") or "").strip().upper()[:20] or None
            name = str(raw.get("name") or raw.get("displayName") or symbol).strip()[:180]
            phone_keys.add((source, symbol))
            phone_syms.add(symbol)

            # Respect intentional deletion on PC: tell phone to drop it instead of resurrecting
            if symbol in tombstone_syms:
                if symbol not in remove_from_phone:
                    remove_from_phone.append(symbol)
                continue

            match = None
            if mic:
                match = next((r for r in active_db if r.source == source and r.symbol.upper() == symbol and (r.mic or "").upper() == mic), None)
            if not match:
                match = next((r for r in active_db if r.source == source and r.symbol.upper() == symbol), None)
            if not match and isin:
                match = next((r for r in active_db if r.source == source and (r.isin or "").upper() == isin), None)
            if not match:
                # Avoid duplicating same symbol across minor source differences when exchange matches
                match = next((r for r in active_db if r.symbol.upper() == symbol), None)

            if match:
                changed = False
                if isin and not match.isin:
                    match.isin = isin
                    changed = True
                if mic and not match.mic:
                    match.mic = mic
                    changed = True
                if exchange and not match.exchange:
                    match.exchange = exchange
                    changed = True
                if changed:
                    match.updated_at = now_utc
                    updated_on_pc.append(match.symbol)
            else:
                max_order += 1
                new_inst = Instrument(
                    name=name,
                    symbol=symbol,
                    isin=isin,
                    mic=mic or exchange,
                    exchange=exchange or mic,
                    source=source,
                    active=1,
                    main_view=1,
                    is_default=0,
                    pinned=0,
                    sort_order=max_order,
                    created_at=now_utc,
                    updated_at=now_utc,
                )
                db.add(new_inst)
                db.flush()
                active_db.append(new_inst)
                active_syms.add(symbol)
                added_to_pc.append(symbol)

        # 2b) Apply explicit display toggles sent from the phone (main_view <-> isDisplayed)
        if phone_display_changes:
            for inst in active_db:
                sym_u = (inst.symbol or "").upper()
                if sym_u in phone_display_changes:
                    want_vis = 1 if phone_display_changes[sym_u] else 0
                    if int(inst.main_view or 0) != want_vis:
                        inst.main_view = want_vis
                        inst.updated_at = now_utc
                        display_updated_on_pc.append(sym_u)

        db.commit()

        # 3) Prepare PC -> Phone additions (skip symbols already present on phone)
        add_to_phone = []
        # Prefer pinned first, then main_view, then custom sort order
        ordered = sorted(
            active_db,
            key=lambda r: (0 if r.pinned else 1, 0 if r.main_view else 1, int(r.sort_order or 0), r.symbol),
        )
        for inst in ordered:
            if inst.source not in ("yahoo", "deutsche_boerse"):
                continue
            sym_u = (inst.symbol or "").upper()
            if (inst.source, sym_u) in phone_keys or sym_u in phone_syms:
                continue
            add_to_phone.append({
                "id": f"{inst.mic}:{sym_u}" if inst.source == "deutsche_boerse" and inst.mic else sym_u,
                "symbol": sym_u,
                "name": inst.name or sym_u,
                "exchange": _infer_phone_exchange(inst),
                "mic": inst.mic or "",
                "isin": inst.isin or "",
                "source": "DEUTSCHE_BOERSE" if inst.source == "deutsche_boerse" else "YAHOO",
                "is_monitored": bool(inst.pinned),
                "is_displayed": bool(inst.main_view),
            })
        display_states = {
            (r.symbol or "").upper(): bool(r.main_view)
            for r in active_db
            if r.symbol
        }
        pc_total = len(active_db)
        phone_after = len(phone_syms - set(remove_from_phone)) + len(add_to_phone)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    who = f"{device_name}" + (f" [{profile_name}]" if profile_name else "")
    has_changes = bool(
        added_to_pc or add_to_phone or updated_on_pc or removed_on_pc or remove_from_phone or display_updated_on_pc
    )
    if not has_changes:
        summary = (
            f"Zsynchronizowano z {who}: wszystkie {pc_total} źródeł są już zgodne "
            f"(PC: {pc_total} · Telefon: {len(phone_syms)})"
        )
    else:
        parts = [f"+{len(added_to_pc)} na PC", f"+{len(add_to_phone)} na telefon"]
        if updated_on_pc:
            parts.append(f"~{len(updated_on_pc)} zaktualizowano")
        if display_updated_on_pc:
            parts.append(f"👁{len(display_updated_on_pc)} widoczność na PC")
        if removed_on_pc:
            parts.append(f"-{len(removed_on_pc)} usunięto na PC")
        if remove_from_phone:
            parts.append(f"-{len(remove_from_phone)} usunięto na telefonie")
        summary = f"Sync źródeł z {who}: {', '.join(parts)} (PC: {pc_total} · Telefon: {phone_after})"
        if added_to_pc:
            summary += f" • nowe na PC: {', '.join(added_to_pc[:6])}"
        if display_updated_on_pc:
            summary += f" • widok na PC: {', '.join(display_updated_on_pc[:6])}"
        if removed_on_pc:
            summary += f" • usunięte na PC: {', '.join(removed_on_pc[:6])}"
        if remove_from_phone:
            summary += f" • do usunięcia z tel.: {', '.join(remove_from_phone[:6])}"

    synced_at_iso = now_utc.isoformat(timespec="seconds") + "Z"
    if has_changes or not silent_if_unchanged:
        sync_info = {
            "synced_at": synced_at_iso,
            "device_id": device_id,
            "device_name": device_name,
            "profile_name": profile_name,
            "added_to_pc": added_to_pc,
            "added_to_phone_count": len(add_to_phone),
            "updated_on_pc": updated_on_pc,
            "display_updated_on_pc": display_updated_on_pc,
            "removed_on_pc": removed_on_pc,
            "remove_from_phone": remove_from_phone,
            "pc_total": pc_total,
            "phone_total": phone_after,
            "summary": summary,
        }
        with _status_lock:
            _load_control_state_locked()
            _control_state["last_sync_info"] = sync_info
            if device_id and device_id in _connected_phones:
                _connected_phones[device_id]["sync_summary"] = summary
        _persist_control_state()
        add_log("SYNC", summary, "OK", "ok")

    return {
        "status": "ok",
        "added_to_pc": added_to_pc,
        "updated_on_pc": updated_on_pc,
        "display_updated_on_pc": display_updated_on_pc,
        "removed_on_pc": removed_on_pc,
        "remove_from_phone": remove_from_phone,
        "add_to_phone": add_to_phone,
        "display_states": display_states,
        "ack_deleted_symbols": sorted(phone_deleted),
        "ack_display_symbols": sorted(phone_display_changes.keys()),
        "pc_total": pc_total,
        "phone_total": phone_after,
        "synced_at": synced_at_iso,
        "summary": summary,
    }


def get_collector_status():
    _check_auto_fallback_to_pc()
    _check_auto_fallback_from_pc()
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
        _load_control_state_locked()
        _prune_stale_phones_locked(now_utc)
        snap = dict(collector_status)
        active_source = _control_state.get("active_source", COLLECTOR_NODE)
        auto_switch = bool(_control_state.get("auto_switch", True))
        source_priority = _control_state.get("source_priority", _DEFAULT_PRIORITY)
        active_device_id = _control_state.get("active_device_id")
        last_sync_info = _control_state.get("last_sync_info")
        phones = [_sanitize_phone_public(p) for p in _connected_phones.values() if p.get("enabled")]
        pending = dict(_pending_switch) if _pending_switch else None
        pc_pub = (
            {k: v for k, v in _connected_pc.items() if not k.startswith("_")}
            if _connected_pc else None
        )
        shutting_down = _pc_shutdown_flag.is_set()
        if COLLECTOR_NODE == "pc" and ORANGE_PI_URL and pc_pub is None:
            import socket as _sock
            pc_pub = {"hostname": _sock.gethostname(), "ip": "LAN", "app_role": "compute", "last_seen_at": now_utc.isoformat(timespec="seconds") + "Z"}
        # Show PC consent banner when laptop is detected, Orange Pi is active, and user hasn't dismissed/auto-switched
        pending_pc = (
            pc_pub
            if (
                pc_pub is not None
                and not shutting_down
                and active_source == "orange_pi"
                and not _pc_dismissed
                and not (auto_switch and source_priority == "pc")
            )
            else None
        )

    last_ing = snap.get("last_ingest_at")
    sec_since = None
    if last_ing:
        try:
            dt = datetime.fromisoformat(last_ing.replace("Z", "")).replace(tzinfo=None)
            sec_since = max(0, int((now_utc - dt).total_seconds()))
        except Exception:
            sec_since = None

    has_recent_push = bool(active_phone_syms) or (sec_since is not None and sec_since <= INGEST_PAUSE_SECONDS)
    phone_active = active_source == "phone" and (has_recent_push or bool(phones))
    if phone_active and snap.get("mode") == "auto":
        energy_mode = "phone_feeding" if has_recent_push else "hybrid"
    elif phone_active:
        energy_mode = "hybrid"
    elif active_source != COLLECTOR_NODE and snap.get("mode") != "pull":
        energy_mode = "standby"
    elif shutting_down:
        energy_mode = "standby"
    else:
        energy_mode = "server_pull"

    cpu_temp_c = None
    _thermal_candidates = []
    try:
        _tdir = "/sys/class/thermal"
        if os.path.isdir(_tdir):
            for _name in sorted(os.listdir(_tdir)):
                if not _name.startswith("thermal_zone"):
                    continue
                _ztype = ""
                _tp = os.path.join(_tdir, _name, "type")
                if os.path.exists(_tp):
                    _ztype = open(_tp, encoding="utf-8").read().strip().lower()
                _temp_path = os.path.join(_tdir, _name, "temp")
                if os.path.exists(_temp_path):
                    _prio = 0 if "cpu" in _ztype else (1 if "soc" in _ztype else 2)
                    _thermal_candidates.append((_prio, _temp_path))
    except Exception:
        pass
    _thermal_candidates.sort(key=lambda x: x[0])
    for _, tp in (_thermal_candidates or [(0, "/sys/class/thermal/thermal_zone0/temp"), (1, "/sys/class/thermal/thermal_zone1/temp")]):
        try:
            if os.path.exists(tp):
                val = float(open(tp, encoding="utf-8").read().strip())
                if val > 1000:
                    val /= 1000.0
                if 5.0 <= val <= 120.0:
                    cpu_temp_c = round(val, 1)
                    break
        except Exception:
            pass

    # Prefer this node's live connected phone over stale foreign device_id/sync_info from shared DB
    active_phone_obj = None
    if phones:
        matched = [p for p in phones if p.get("device_id") == active_device_id]
        collecting_phones = [p for p in phones if p.get("collecting")]
        active_phone_obj = (
            matched[0] if matched
            else (collecting_phones[0] if collecting_phones else phones[0])
        )
        if active_source == "phone" and active_phone_obj.get("device_id"):
            active_device_id = active_phone_obj["device_id"]
        if isinstance(last_sync_info, dict) and last_sync_info.get("device_id") not in {p.get("device_id") for p in phones}:
            local_summary = active_phone_obj.get("sync_summary")
            if local_summary:
                last_sync_info = {
                    "device_id": active_phone_obj.get("device_id"),
                    "device_name": active_phone_obj.get("device_name"),
                    "summary": local_summary,
                    "synced_at": active_phone_obj.get("last_seen_at"),
                }
            else:
                last_sync_info = None

    # Compute logical handover target for "Zakończ pracę → ..." button
    if active_source == "phone" and active_phone_obj and active_phone_obj.get("collecting"):
        handover_target = "phone"
        handover_target_label = f"Telefon ({active_phone_obj.get('device_name') or 'Stock Clock One'})"
    elif ORANGE_PI_URL:
        handover_target = "orange_pi"
        handover_target_label = "Orange Pi"
    else:
        handover_target = "local"
        handover_target_label = "Zamknij serwer"

    snap["seconds_since_phone_push"] = sec_since
    snap["phone_active"] = phone_active
    snap["phone_connected"] = bool(phones)
    snap["connected_phones"] = phones
    snap["connected_pc"] = pc_pub
    snap["pc_online"] = pc_pub is not None
    snap["cpu_temp_c"] = cpu_temp_c
    snap["pending_pc_switch"] = pending_pc
    snap["pc_shutting_down"] = shutting_down
    snap["collector_node"] = COLLECTOR_NODE
    snap["orange_pi_url"] = ORANGE_PI_URL
    snap["active_source"] = active_source
    snap["active_device_id"] = active_device_id
    snap["active_phone_name"] = active_phone_obj.get("device_name") if active_phone_obj else None
    snap["handover_target"] = handover_target
    snap["handover_target_label"] = handover_target_label
    snap["auto_switch"] = auto_switch
    snap["source_priority"] = source_priority
    snap["pending_switch"] = pending
    snap["last_sync_info"] = last_sync_info
    snap["protocol_version"] = PROTOCOL_VERSION
    snap["phone_active_symbols"] = active_phone_syms
    snap["phone_active_count"] = len(active_phone_syms)
    snap["energy_mode"] = energy_mode
    snap["ingest_pause_seconds"] = INGEST_PAUSE_SECONDS
    snap["synology_backup"] = get_synology_backup_status()
    if COLLECTOR_NODE == "orange_pi":
        snap["opi_online"] = True
        if active_source == "orange_pi":
            snap["opi_role"] = "collector_hub"
            snap["opi_role_label"] = "Online · zbiera API + węzeł"
        elif active_source == "phone":
            snap["opi_role"] = "relay_hub"
            snap["opi_role_label"] = "Online · węzeł (pośredniczy)"
        else:
            snap["opi_role"] = "relay_hub"
            snap["opi_role_label"] = "Online · węzeł DB/backup"
    return snap


_POWER_STATE_PATH = BASE_DIR / "logs" / ".power_state.json"
_POWER_HB_LOCK = threading.Lock()
_last_power_hb_ts = 0.0


def _read_boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id", "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except Exception:
        return ""


def _read_host_cpu_temp_c():
    for z_idx in (2, 0, 1, 3):
        p = f"/sys/class/thermal/thermal_zone{z_idx}/temp"
        try:
            with open(p, "r", encoding="utf-8") as fh:
                v = float(fh.read().strip())
                if v > 1000:
                    v /= 1000.0
                if 5.0 <= v <= 125.0:
                    return round(v, 1)
        except Exception:
            continue
    return None


def _load_power_state():
    try:
        if _POWER_STATE_PATH.exists():
            data = json.loads(_POWER_STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _write_power_state(state):
    try:
        _POWER_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _POWER_STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_POWER_STATE_PATH)
    except Exception:
        pass


def touch_power_heartbeat(force=False):
    global _last_power_hb_ts
    boot_id = _read_boot_id()
    if not boot_id:
        return
    now_mono = datetime.now(timezone.utc).timestamp()
    with _POWER_HB_LOCK:
        if not force and (now_mono - _last_power_hb_ts) < 60.0:
            return
        _last_power_hb_ts = now_mono
        st = _load_power_state()
        st["boot_id"] = boot_id
        st["last_alive_utc"] = utc_now_naive().isoformat(timespec="seconds") + "Z"
        _write_power_state(st)


def mark_clean_power_shutdown(reason="signal"):
    boot_id = _read_boot_id()
    if not boot_id:
        return
    with _POWER_HB_LOCK:
        st = _load_power_state()
        st["boot_id"] = boot_id
        st["clean_shutdown_boot_id"] = boot_id
        st["clean_shutdown_reason"] = reason
        st["last_alive_utc"] = utc_now_naive().isoformat(timespec="seconds") + "Z"
        _write_power_state(st)


def detect_power_loss_on_startup():
    """Detect unexpected host reboot / power cut by comparing Linux boot_id with persisted heartbeat."""
    cur_boot_id = _read_boot_id()
    if not cur_boot_id:
        return None
    now_utc = utc_now_naive()
    prev = _load_power_state()
    prev_boot_id = str(prev.get("boot_id") or "").strip()
    outage_row_id = None

    if prev_boot_id and prev_boot_id != cur_boot_id:
        is_clean = str(prev.get("clean_shutdown_boot_id") or "").strip() == prev_boot_id
        prev_alive = None
        raw_alive = str(prev.get("last_alive_utc") or "").strip().rstrip("Z")
        if raw_alive:
            try:
                prev_alive = datetime.fromisoformat(raw_alive)
            except Exception:
                prev_alive = None

        planned_swap = False
        db = SessionLocal()
        try:
            if prev_alive:
                win_start = prev_alive - timedelta(minutes=15)
                win_end = now_utc + timedelta(minutes=2)
                planned = (
                    db.query(PowerSwapRun)
                    .filter(
                        PowerSwapRun.status.in_(("started", "success")),
                        PowerSwapRun.started_at >= win_start,
                        PowerSwapRun.started_at <= win_end,
                    )
                    .first()
                )
                planned_swap = bool(planned)

            if not is_clean and not planned_swap:
                nonce = f"outage-{prev_boot_id.replace('-', '')[:12]}"
                existing = db.query(PowerSwapRun).filter(PowerSwapRun.nonce == nonce).first()
                if not existing:
                    downtime_sec = None
                    if prev_alive:
                        downtime_sec = max(0, int((now_utc - prev_alive).total_seconds()))
                    cpu_temp = _read_host_cpu_temp_c()
                    last_txt = prev_alive.isoformat(timespec="seconds") + "Z" if prev_alive else "nieznany"
                    dur_txt = f"{downtime_sec} s" if downtime_sec is not None else "nieznana"
                    note = (
                        f"AWARIA ZASILANIA: wykryto nagłe odcięcie prądu (zmiana boot_id bez czystego zamknięcia). "
                        f"Ostatni ślad pracy: {last_txt}, szacowana przerwa: {dur_txt}."
                    )
                    row = PowerSwapRun(
                        nonce=nonce,
                        actor="AUTO-WATCHDOG",
                        started_at=prev_alive or now_utc,
                        recovered_at=now_utc,
                        status="outage",
                        cpu_temp_after_c=cpu_temp,
                        boot_seconds=downtime_sec,
                        notes=note,
                    )
                    db.add(row)
                    db.commit()
                    outage_row_id = row.id
                    add_log(
                        "POWER_LOSS",
                        f"⚡ AWARIA ZASILANIA! Wykryto nagły zanik prądu (przerwa ~{dur_txt}, ostatni ślad: {last_txt}). "
                        f"Zapisano w power_swap_runs #{row.id}.",
                        "ERROR",
                        "err",
                    )
        except Exception as exc:
            db.rollback()
            add_log("POWER_LOSS", f"Błąd detektora awarii zasilania: {exc}", "ERROR", "err")
        finally:
            db.close()

    with _POWER_HB_LOCK:
        _write_power_state({
            "boot_id": cur_boot_id,
            "last_alive_utc": now_utc.isoformat(timespec="seconds") + "Z",
            "clean_shutdown_boot_id": None,
            "clean_shutdown_reason": None,
        })
    return outage_row_id


def collector_loop():
    add_log("System", f"Start kolektora (tryb={COLLECTOR_MODE}, cykl={REFRESH_SECONDS}s)", "OK")
    while True:
        try:
            touch_power_heartbeat()
            run_collection_cycle()
        except Exception as exc:
            with _status_lock:
                collector_status["state"] = "error"
                collector_status["message"] = f"Błąd cyklu: {exc}"
            add_log("System", f"Błąd cyklu kolektora: {exc}", "ERROR")

        triggered = refresh_requested.wait(timeout=REFRESH_SECONDS)
        if triggered:
            refresh_requested.clear()
