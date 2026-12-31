import csv
import io
import json
import os
import secrets
import sys
import threading
import time as py_time
import zipfile
import calendar as py_calendar
from collections import defaultdict
from datetime import date as py_date, datetime, timedelta, timezone
from pathlib import Path

from flask import Flask, Response, jsonify, redirect, render_template, request, send_file, session
from sqlalchemy import bindparam, func, text

from analytics import (
    build_instrument_summary,
    compute_direction,
    compute_hourly_pattern,
    compute_knowledge_base_stats,
    compute_window_stats,
)
from collector import (
    add_log,
    collector_loop,
    detect_power_loss_on_startup,
    dismiss_pc_switch_prompt,
    dismiss_switch_prompt,
    get_collector_status,
    get_hourly_refresh_status,
    get_pc_shutdown_confirmation,
    handle_pc_heartbeat,
    handle_phone_handshake,
    ingest_quotes_from_phone,
    initiate_pc_shutdown_handover,
    invalidate_backfill,
    mark_clean_power_shutdown,
    pc_heartbeat_loop,
    refresh_all_instruments_now,
    refresh_single_instrument_now,
    set_collector_control_config,
    switch_active_source,
    sync_sources_with_phone,
    trigger_immediate_refresh,
)
from config import (
    APP_ROLE,
    BASE_DIR,
    COLLECTOR_NODE,
    COMPUTE_ENABLED,
    DEFAULT_ROLLING_WINDOWS,
    FLASK_HOST,
    FLASK_PORT,
    INGEST_TOKEN,
    ORANGE_PI_URL,
    STORAGE_REPORT_PATH,
    TIMEFRAMES,
    WINDOW_SIZE,
    resolve_market_profile,
    to_iso_utc,
    to_warsaw,
    utc_now_naive,
)
from market_data import (
    fetch_benchmark_index,
    fetch_daily_history,
    fetch_deutsche_boerse_snapshot,
    fetch_options_snapshot,
    parse_instrument_url,
    preview_instrument,
    resolve_yahoo_instrument,
    search_yahoo,
)
from cpp_forecast import run_cpp_forecast
from pattern_monitor import scan_market_patterns_batch, scan_patterns_backtest, scan_patterns_preview
from pattern_alerts import build_pattern_eod_digest, check_new_pattern_alerts, get_pattern_monitor_status
from zigzag_scanner import scan_zigzag_formations
from emailer import send_portfolio_summary_email, smtp_status
from diagnostics import (
    get_diagnostic_history,
    get_latest_diagnostic,
    run_health_check,
    should_run_auto_daily,
)
from models import (
    DAX_ISINS,
    DEFAULT_INSTRUMENTS,
    GLOBAL_BROKERS,
    AppSetting,
    Candle,
    DiagnosticRun,
    Instrument,
    InvestorPosition,
    InvestorProfile,
    Log,
    PatternScanRun,
    PatternScanSignal,
    PowerSwapRun,
    SessionLocal,
    SimOrder,
    hash_pin,
    init_database,
    restore_default_instruments,
    verify_pin,
)
from strategies import (
    classify_calendar_tags,
    compute_daily_indicators,
    compute_data_quality,
    compute_orb_30m,
    run_hourly_paper_backtest,
)
from time_reference import get_google_reference

if getattr(sys, "frozen", False):
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )
else:
    app = Flask(__name__)


def _resolve_secret_key():
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key and env_key != "change-me-random-session-key":
        return env_key
    key_file = BASE_DIR / ".session_secret"
    if key_file.exists():
        val = key_file.read_text(encoding="utf-8").strip()
        if val:
            return val
    generated = secrets.token_hex(32)
    try:
        key_file.write_text(generated, encoding="utf-8")
    except OSError:
        pass
    return generated


app.secret_key = _resolve_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)

_FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="14" fill="#3f3528"/>'
    '<line x1="19" y1="12" x2="19" y2="52" stroke="#53c46c" stroke-width="3.5" stroke-linecap="round"/>'
    '<rect x="13" y="21" width="12" height="20" rx="2" fill="#53c46c"/>'
    '<line x1="33" y1="18" x2="33" y2="50" stroke="#e06b60" stroke-width="3.5" stroke-linecap="round"/>'
    '<rect x="27" y="24" width="12" height="16" rx="2" fill="#e06b60"/>'
    '<line x1="47" y1="10" x2="47" y2="46" stroke="#53c46c" stroke-width="3.5" stroke-linecap="round"/>'
    '<rect x="41" y="16" width="12" height="22" rx="2" fill="#53c46c"/>'
    '</svg>'
)


def _load_candles_by_tf(db, instrument_id, date_filter=None, max_rows=1000):
    data = {}
    for tf in TIMEFRAMES:
        q = db.query(Candle).filter(
            Candle.instrument_id == instrument_id,
            Candle.timeframe == tf,
        )
        if date_filter:
            q = q.filter(func.date(Candle.bucket_start) == date_filter)
        rows = q.order_by(Candle.bucket_start.desc()).limit(max_rows).all()
        rows.reverse()  # oldest -> newest
        data[tf] = rows
    return data


def _build_benchmark_payload(profile, stock_change_pct):
    primary = fetch_benchmark_index(profile["index_symbol"], profile["index_name"])
    secondary = fetch_benchmark_index(profile.get("secondary_index"), profile.get("secondary_index_name"))
    rel_strength_pp = None
    if primary and primary.get("change_pct") is not None and stock_change_pct is not None:
        rel_strength_pp = round(stock_change_pct - primary["change_pct"], 2)
    return {
        "primary": primary,
        "secondary": secondary,
        "relative_strength_pp": rel_strength_pp,
    }


# ---------------------------------------------------------------------------
# PWA & favicon
# ---------------------------------------------------------------------------

@app.route("/favicon.ico")
@app.route("/icon.svg")
def favicon():
    return Response(_FAVICON_SVG, mimetype="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})


@app.route("/manifest.json")
def manifest():
    return jsonify({
        "name": "Stock Market Tracker",
        "short_name": "StockTracker",
        "description": "Analiza sesji, świece OHLCV 1m/5m/15m/1h i rozkład godzinowy",
        "start_url": "/home",
        "display": "standalone",
        "background_color": "#f3ead7",
        "theme_color": "#9b6b43",
        "icons": [
            {"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}
        ],
    })


@app.route("/sw.js")
def service_worker():
    js = "self.addEventListener('fetch', () => {});"
    return Response(js, mimetype="application/javascript")


# ---------------------------------------------------------------------------
# HTML pages
# ---------------------------------------------------------------------------

@app.route("/")
def root():
    return redirect("/home")


@app.route("/home")
def home_page():
    return render_template("home.html", window_size=WINDOW_SIZE, active_page="home")


@app.route("/details")
@app.route("/instrument/<int:instrument_id>")
def details_page(instrument_id=None):
    tf = request.args.get("tf", "1m").lower()
    if tf not in TIMEFRAMES:
        tf = "1m"
    mode = request.args.get("mode", "session").lower()
    if mode not in ("session", "rolling"):
        mode = "session"
    return render_template(
        "index.html",
        initial_instrument_id=instrument_id,
        initial_timeframe=tf,
        initial_mode=mode,
        window_size=WINDOW_SIZE,
        active_page="details",
    )


@app.route("/stats")
def stats_page():
    inst_id = request.args.get("id", type=int)
    return render_template("stats.html", initial_instrument_id=inst_id, active_page="stats")


@app.route("/calendar")
def calendar_page():
    return render_template("calendar.html", active_page="calendar")


@app.route("/strategies")
def strategies_page():
    inst_id = request.args.get("id", type=int)
    return render_template("strategies.html", initial_instrument_id=inst_id, active_page="strategies")


@app.route("/guide")
def guide_page():
    return render_template("guide.html", active_page="guide")


@app.route("/docs")
def docs_page():
    return render_template("docs.html", active_page="docs")


@app.route("/patterns")
def patterns_page():
    return render_template("patterns.html", active_page="patterns")


OPTIONAL_MODULES_CATALOG = [
    {
        "id": "revelio_signals",
        "title_en": "Quantitative Daily Signals",
        "title_pl": "Dzienne sygnały ilościowe",
        "title_de": "Tägliche Quant-Signale",
        "desc_en": "Adds the Data Gate, ORB 30m breakout box, IBS Daily, ATR(20)/Stop, SMA 50/150/200 Regime, and Options/HEBEL cards on instrument charts.",
        "desc_pl": "Dodaje karty: Bramka Danych, ORB 30m (ramka wybicia), IBS dzienny, ATR(20)/Stop, Reżim SMA 50/150/200 oraz Opcje/HEBEL.",
        "desc_de": "Aktiviert Data Gate, ORB 30m, IBS Täglich, ATR(20)/Stop, SMA 50/150/200-Regime und Optionen/HEBEL auf den Chartseiten.",
        "source_name": "Revelio-Trading / ai-trading-contest",
        "source_url": "https://github.com/Revelio-Trading/ai-trading-contest",
        "license": "MIT",
        "default_enabled": False,
    },
    {
        "id": "candlestick_ohlc_bak",
        "title_en": "C++20 Candlestick Patterns & Backtest",
        "title_pl": "Formacje świecowe C++20 i backtest",
        "title_de": "C++20-Kerzenmuster & Backtest",
        "desc_en": "Enables the 35-pattern C++20 detector, AccuracyTrials effectiveness stats (+1/+5/+15, MFE/MAE, t-stat), ▲/▼ chart markers, the /patterns scanner, PATTERNS live log alerts (dedup by candle_uid), and optional EOD email pattern summary.",
        "desc_pl": "Włącza wykrywacz 35 formacji w C++20, statystyki AccuracyTrials (+1/+5/+15, MFE/MAE, t-stat), znaczniki ▲/▼ na wykresie, skaner /patterns, logi PATTERNS (deduplikacja po candle_uid) oraz opcjonalną sekcję formacji w e-mailu EOD.",
        "desc_de": "Aktiviert den 35-Muster-C++20-Detektor, AccuracyTrials-Trefferquoten (+1/+5/+15, MFE/MAE, t-Stat), ▲/▼-Markierungen, den /patterns-Scanner, deduplizierte PATTERNS-Logs (candle_uid) und den optionalen EOD-E-Mail-Abschnitt.",
        "source_name": "przemyslawbak / OHLC_Candlestick_Patterns",
        "source_url": "https://github.com/przemyslawbak/OHLC_Candlestick_Patterns",
        "license": "MIT",
        "default_enabled": False,
    },
    {
        "id": "motivewave_trend",
        "title_en": "Dual-MA Trend-Context Filtering",
        "title_pl": "Filtrowanie trendu (EMA 20/50 · SMA 50/200)",
        "title_de": "Dual-MA-Trendkontext-Filter",
        "desc_en": "Adds EMA 20/50 and SMA 50/200 trend-context badges, trend-matched scoring bonuses, and the Trend cohort inside the pattern backtest.",
        "desc_pl": "Dodaje odznaki kontekstu trendu EMA 20/50 i SMA 50/200, premie punktowe za zgodność z trendem oraz kohortę „Trend” w backteście.",
        "desc_de": "Fügt EMA 20/50- & SMA 50/200-Trend-Badges, Trend-Scoring-Boni und die Trend-Kohorte im Muster-Backtest hinzu.",
        "source_name": "RauchenwaldC / motivewave-candlestick-pattern-study",
        "source_url": "https://github.com/RauchenwaldC/motivewave-candlestick-pattern-study",
        "license": "MIT",
        "default_enabled": False,
    },
    {
        "id": "zigzag_fibonacci",
        "title_en": "C++20 ZigZag & Fibonacci Formations",
        "title_pl": "ZigZag C++20 i formacje Fibonacciego",
        "title_de": "C++20-ZigZag & Fibonacci-Formationen",
        "desc_en": "Adds multi-swing ZigZag pivot detection for Classic formations (Double Top/Bottom, H&S, Triangles) and Harmonic Fibonacci patterns (AB=CD, Gartley, Bat) with tolerance controls and a toggleable chart polyline overlay.",
        "desc_pl": "Dodaje wykrywanie pivotów ZigZag dla formacji klasycznych (podwójny szczyt/dno, RGR, trójkąty) oraz harmonicznych Fibonacciego (AB=CD, Gartley, Bat) z regulacją tolerancji i przełączaną linią na wykresie.",
        "desc_de": "Aktiviert ZigZag-Swing-Pivots für klassische Formationen (Doppeltop/-boden, SKS, Dreiecke) und harmonische Fibonacci-Muster (AB=CD, Gartley, Bat) inkl. Toleranzregler und Chart-Overlay.",
        "source_name": "przemyslawbak / OHLC_Candlestick_Patterns",
        "source_url": "https://github.com/przemyslawbak/OHLC_Candlestick_Patterns",
        "license": "MIT",
        "default_enabled": False,
    },
]
_OPTIONAL_MODULE_IDS = {m["id"] for m in OPTIONAL_MODULES_CATALOG}


@app.route("/api/modules", methods=["GET", "POST"])
def api_optional_modules():
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        default_state = {m["id"]: bool(m["default_enabled"]) for m in OPTIONAL_MODULES_CATALOG}
        if request.method == "GET":
            state = dict(default_state)
            if act_prof:
                saved = (act_prof.get_prefs() or {}).get("optional_modules")
                if isinstance(saved, dict):
                    for mid in _OPTIONAL_MODULE_IDS:
                        if mid in saved:
                            state[mid] = bool(saved[mid])
            return jsonify(
                authenticated=bool(auth_prof and act_prof),
                profile_name=(act_prof.display_name if act_prof else None),
                catalog=OPTIONAL_MODULES_CATALOG,
                enabled=state,
            )

        body = request.get_json(silent=True) or {}
        if "all" in body:
            target = bool(body["all"])
            clean_state = {mid: target for mid in _OPTIONAL_MODULE_IDS}
        else:
            incoming = body.get("enabled") if isinstance(body.get("enabled"), dict) else body
            clean_state = {}
            for mid in _OPTIONAL_MODULE_IDS:
                if mid in incoming:
                    clean_state[mid] = bool(incoming[mid])
        if act_prof:
            prefs = act_prof.get_prefs()
            cur = prefs.get("optional_modules") if isinstance(prefs.get("optional_modules"), dict) else dict(default_state)
            cur.update(clean_state)
            prefs["optional_modules"] = cur
            act_prof.prefs_json = json.dumps(prefs, ensure_ascii=False)
            act_prof.updated_at = utc_now_naive()
            db.commit()
            on_list = [k for k, v in cur.items() if v]
            add_log("MODULES", f"[{act_prof.display_name}] Optional MIT modules: {', '.join(on_list) or 'none'}", "OK", "ok")
            return jsonify(status="ok", persisted="profile", all_enabled=all(cur.values()), enabled=cur, catalog=OPTIONAL_MODULES_CATALOG)
        merged = {**default_state, **clean_state}
        return jsonify(status="ok", persisted="local", all_enabled=all(merged.values()), enabled=merged, catalog=OPTIONAL_MODULES_CATALOG)
    finally:
        db.close()


@app.route("/compare")
def compare_page():
    return render_template("compare.html", active_page="compare")


@app.route("/sources")
def sources_page():
    db = SessionLocal()
    try:
        instruments = (
            db.query(Instrument)
            .filter(Instrument.deleted_at.is_(None))
            .order_by(Instrument.sort_order.asc(), Instrument.name.asc())
            .all()
        )
        counts = dict(
            db.query(Candle.instrument_id, func.count(Candle.id))
            .group_by(Candle.instrument_id)
            .all()
        )
        rows = []
        for inst in instruments:
            d = inst.to_dict()
            d["candle_count"] = counts.get(inst.id, 0)
            rows.append(d)
        auth_prof, act_prof = _get_auth_profiles(db)
        starter_status = _build_starter_status(db)
        return render_template(
            "sources.html",
            instruments=rows,
            active_page="sources",
            is_authenticated=bool(auth_prof),
            is_master=bool(auth_prof and auth_prof.is_master),
            auth_name=(auth_prof.display_name if auth_prof else ""),
            auth_slot=(auth_prof.slot_no if auth_prof else None),
            active_name=(act_prof.display_name if act_prof else ""),
            starter_status=starter_status,
        )
    finally:
        db.close()


@app.route("/synology")
def synology_page():
    return render_template("synology.html", active_page="synology")


# ---------------------------------------------------------------------------
# JSON APIs
# ---------------------------------------------------------------------------

_today_stats_cache = {"ts": 0.0, "data": None}
_today_stats_lock = threading.Lock()


def get_today_db_stats(force=False):
    """Return fast cached daily database ingestion stats (UTC day)."""
    now_epoch = datetime.now(timezone.utc).timestamp()
    with _today_stats_lock:
        if not force and _today_stats_cache["data"] is not None and (now_epoch - _today_stats_cache["ts"]) < 15.0:
            return _today_stats_cache["data"]

    day_start = utc_now_naive().replace(hour=0, minute=0, second=0, microsecond=0)
    db = SessionLocal()
    try:
        tf_rows = db.execute(
            text("SELECT timeframe, COUNT(*) FROM candles WHERE updated_at >= :d GROUP BY timeframe"),
            {"d": day_start},
        ).fetchall()
        tf_today = {tf: 0 for tf in TIMEFRAMES}
        total_today = 0
        for tf, cnt in tf_rows:
            c = int(cnt or 0)
            if tf in tf_today:
                tf_today[tf] = c
            total_today += c

        orig_rows = db.execute(
            text("SELECT ingest_origin, COUNT(*) FROM candles WHERE updated_at >= :d GROUP BY ingest_origin"),
            {"d": day_start},
        ).fetchall()
        from_phone = 0
        from_pull = 0
        for orig, cnt in orig_rows:
            if (orig or "").lower() == "stockclockone":
                from_phone += int(cnt or 0)
            else:
                from_pull += int(cnt or 0)

        syms_today = int(
            db.execute(
                text("SELECT COUNT(DISTINCT instrument_id) FROM candles WHERE updated_at >= :d"),
                {"d": day_start},
            ).scalar() or 0
        )
        logs_today = int(
            db.execute(
                text("SELECT COUNT(*) FROM logs WHERE occurred_at >= :d"),
                {"d": day_start},
            ).scalar() or 0
        )
        candles_total = int(db.execute(text("SELECT COUNT(*) FROM candles")).scalar() or 0)

        payload = {
            "date_utc": day_start.strftime("%Y-%m-%d"),
            "candles_today": total_today,
            "timeframes_today": tf_today,
            "from_phone_today": from_phone,
            "from_pull_today": from_pull,
            "symbols_updated_today": syms_today,
            "logs_today": logs_today,
            "candles_total": candles_total,
        }
    except Exception:
        payload = {
            "date_utc": day_start.strftime("%Y-%m-%d"),
            "candles_today": 0,
            "timeframes_today": {tf: 0 for tf in TIMEFRAMES},
            "from_phone_today": 0,
            "from_pull_today": 0,
            "symbols_updated_today": 0,
            "logs_today": 0,
            "candles_total": 0,
        }
    finally:
        db.close()

    with _today_stats_lock:
        _today_stats_cache["ts"] = now_epoch
        _today_stats_cache["data"] = payload
    return payload


COMPUTE_DISABLED_MSG = (
    "Te opcje obliczeniowe działają na komputerze "
    "(tryb NAS — Synology tylko gromadzi i udostępnia dane)."
)


def _compute_guard():
    if not COMPUTE_ENABLED:
        return jsonify(error=COMPUTE_DISABLED_MSG, compute_disabled=True, app_role=APP_ROLE), 503
    return None


@app.context_processor
def _inject_role_context():
    auth_slot = session.get("auth_slot")
    auth_is_auth = False
    auth_is_master = False
    auth_name = ""
    if auth_slot:
        db = SessionLocal()
        try:
            prof = db.query(InvestorProfile).filter(InvestorProfile.slot_no == int(auth_slot)).first()
            if prof:
                auth_is_auth = True
                auth_is_master = bool(prof.is_master)
                auth_name = prof.display_name or f"Slot #{prof.slot_no}"
        except Exception:
            pass
        finally:
            db.close()
    return {
        "app_role": APP_ROLE,
        "compute_enabled": COMPUTE_ENABLED,
        "compute_disabled_msg": COMPUTE_DISABLED_MSG,
        "auth_is_authenticated": auth_is_auth,
        "auth_is_master": auth_is_master,
        "auth_display_name": auth_name,
        "auth_slot_no": int(auth_slot) if auth_is_auth and auth_slot else None,
    }


_storage_cache = {"ts": 0.0, "data": None}
_storage_lock = threading.Lock()


def _format_duration_pl(days):
    if days is None:
        return "brak danych"
    if days >= 730:
        return f"~{days / 365.25:.1f} lat"
    if days >= 365:
        return f"~{days / 365.25:.1f} roku"
    if days >= 60:
        return f"~{round(days / 30.4)} mies."
    return f"~{int(days)} dni"


def get_storage_forecast(force=False):
    """Report disk free/used/total, MariaDB size, daily growth rate, and rough runway forecast."""
    import shutil
    from datetime import timedelta

    now_epoch = py_time.time()
    if not force:
        with _storage_lock:
            if _storage_cache["data"] is not None and (now_epoch - _storage_cache["ts"]) < 60.0:
                return _storage_cache["data"]

    report_path = Path(STORAGE_REPORT_PATH) if STORAGE_REPORT_PATH else BASE_DIR
    if not report_path.exists():
        report_path = BASE_DIR

    disk_total = disk_used = disk_free = 0
    disk_error = None
    try:
        du = shutil.disk_usage(str(report_path))
        disk_total, disk_used, disk_free = int(du.total), int(du.used), int(du.free)
    except Exception as exc:
        disk_error = str(exc)

    db_size_bytes = 0
    candles_bytes = 0
    candles_total = 0
    recent_candles = 0
    active_days = 0
    active_syms = 0
    db_host = os.getenv("MYSQL_HOST", "127.0.0.1")

    db = SessionLocal()
    try:
        size_rows = db.execute(
            text(
                "SELECT table_name, COALESCE(data_length + index_length, 0) AS bytes_used "
                "FROM information_schema.tables "
                "WHERE table_schema = DATABASE()"
            )
        ).fetchall()
        for tname, bused in size_rows:
            b = int(bused or 0)
            db_size_bytes += b
            if str(tname).lower() == "candles":
                candles_bytes = b

        candles_total = int(db.query(func.count(Candle.id)).scalar() or 0)
        active_syms = int(db.query(func.count(Instrument.id)).filter(Instrument.active == 1).scalar() or 0)
        since_7d = utc_now_naive() - timedelta(days=7)
        recent_row = db.execute(
            text(
                "SELECT COUNT(*), COUNT(DISTINCT DATE(bucket_start)) "
                "FROM candles WHERE bucket_start >= :since"
            ),
            {"since": since_7d},
        ).fetchone()
        if recent_row:
            recent_candles = int(recent_row[0] or 0)
            active_days = int(recent_row[1] or 0)
    except Exception:
        pass
    finally:
        db.close()

    # Estimate daily growth (candles/day * conservative bytes/candle including indexes & logs)
    if recent_candles > 0 and active_days > 0:
        candles_per_day = recent_candles / 7.0
        rate_basis = f"średnia z ostatnich 7 dni ({active_days} dni z zapisami)"
    elif candles_total > 0:
        candles_per_day = float(max(active_syms, 1) * 500)
        rate_basis = "szacunek startowy (za mało dni historii)"
    else:
        candles_per_day = float(max(active_syms, 1) * 500)
        rate_basis = "szacunek dla pustej bazy"

    # Use total DB bytes / candles_total so logs & indexes are baked into the conservative estimate
    if candles_total > 0 and db_size_bytes > 0:
        bytes_per_candle = max(180.0, float(db_size_bytes) / float(candles_total))
    elif candles_total > 0 and candles_bytes > 0:
        bytes_per_candle = max(180.0, float(candles_bytes) / float(candles_total))
    else:
        bytes_per_candle = 512.0

    daily_growth_bytes = max(1.0, candles_per_day * bytes_per_candle)
    monthly_growth_mb = (daily_growth_bytes * 30.44) / (1024 * 1024)
    yearly_growth_gb = (daily_growth_bytes * 365.25) / (1024 ** 3)

    reserve_bytes = 5 * (1024 ** 3)  # keep at least 5 GB breathing room
    usable_free = max(0, disk_free - reserve_bytes) if disk_total > 0 else 0
    days_remaining = int(usable_free / daily_growth_bytes) if (disk_total > 0 and daily_growth_bytes > 0) else None
    days_remaining_raw = int(disk_free / daily_growth_bytes) if (disk_total > 0 and daily_growth_bytes > 0) else None

    # Latest backup info
    backup_dir = BASE_DIR / "logs" / "backups"
    latest_backup = None
    if backup_dir.exists():
        bfiles = sorted(
            [p for p in backup_dir.iterdir() if p.is_file() and p.suffix.lower() in (".sql", ".gz", ".zip")],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if bfiles:
            bp = bfiles[0]
            st_b = bp.stat()
            latest_backup = {
                "name": bp.name,
                "size_mb": round(st_b.st_size / (1024 * 1024), 2),
                "modified_at": datetime.fromtimestamp(st_b.st_mtime, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            }

    payload = {
        "app_role": APP_ROLE,
        "compute_enabled": COMPUTE_ENABLED,
        "storage_path": str(report_path),
        "db_host": db_host,
        "db_is_local": db_host in ("127.0.0.1", "localhost"),
        "disk_total_gb": round(disk_total / (1024 ** 3), 2),
        "disk_used_gb": round(disk_used / (1024 ** 3), 2),
        "disk_free_gb": round(disk_free / (1024 ** 3), 2),
        "disk_used_pct": round((disk_used / disk_total) * 100.0, 1) if disk_total > 0 else 0.0,
        "disk_error": disk_error,
        "db_size_mb": round(db_size_bytes / (1024 * 1024), 2),
        "db_size_gb": round(db_size_bytes / (1024 ** 3), 4),
        "candles_total": candles_total,
        "candles_per_day": round(candles_per_day),
        "avg_bytes_per_candle": round(bytes_per_candle),
        "daily_growth_mb": round(daily_growth_bytes / (1024 * 1024), 2),
        "monthly_growth_mb": round(monthly_growth_mb, 1),
        "yearly_growth_gb": round(yearly_growth_gb, 2),
        "days_remaining": days_remaining,
        "days_remaining_raw": days_remaining_raw,
        "runway_label": _format_duration_pl(days_remaining),
        "rate_basis": rate_basis,
        "warning_low_space": bool(disk_total > 0 and (disk_free < 10 * (1024 ** 3) or (days_remaining is not None and days_remaining < 30))),
        "latest_backup": latest_backup,
        "usb_migration_paths": ["./mysql-data", "./logs", "./logs/backups"],
        "updated_at": to_iso_utc(utc_now_naive()),
    }
    with _storage_lock:
        _storage_cache["ts"] = now_epoch
        _storage_cache["data"] = payload
    return payload


@app.route("/api/storage/status")
def api_storage_status():
    return jsonify(get_storage_forecast(force=request.args.get("force") == "1"))


@app.route("/api/db/today")
def api_db_today():
    return jsonify(get_today_db_stats(force=request.args.get("force") == "1"))


@app.route("/api/status")
def api_status():
    status = get_collector_status()
    db = SessionLocal()
    try:
        status["active_instruments"] = db.query(Instrument).filter(Instrument.active == 1).count()
    except Exception:
        status["active_instruments"] = 0
    finally:
        db.close()
    status["today_stats"] = get_today_db_stats()
    status["app_role"] = APP_ROLE
    status["compute_enabled"] = COMPUTE_ENABLED
    status["storage"] = get_storage_forecast()
    return jsonify(status)


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    trigger_immediate_refresh()
    return jsonify(status="queued")


@app.route("/api/ingest", methods=["POST"])
def api_ingest():
    if INGEST_TOKEN:
        provided = request.headers.get("X-Ingest-Token") or request.args.get("token") or ""
        if provided != INGEST_TOKEN:
            return jsonify(error="Invalid ingest token"), 401

    payload = request.get_json(silent=True) or {}
    items = payload.get("quotes") or payload.get("items") or ([payload] if payload.get("symbol") else [])
    if not items:
        return jsonify(error="No quotes provided"), 400
    result = ingest_quotes_from_phone(items)
    return jsonify(status="ok", **result)


def _check_ingest_token():
    if not INGEST_TOKEN:
        return True
    provided = request.headers.get("X-Ingest-Token") or request.args.get("token") or ""
    return provided == INGEST_TOKEN


def _has_valid_ingest_token():
    provided = (request.headers.get("X-Ingest-Token") or request.args.get("token") or "").strip()
    return bool(INGEST_TOKEN) and bool(provided) and secrets.compare_digest(provided, INGEST_TOKEN)


def _require_master(db):
    auth_prof, act_prof = _get_auth_profiles(db)
    if not auth_prof:
        return None, None, (
            jsonify(
                error="Wymagane logowanie Master (#1). Zaloguj się PIN-em (sesja jest pamiętana 30 dni).",
                login_required=True,
            ),
            401,
        )
    if not auth_prof.is_master:
        return None, None, (
            jsonify(
                error="Brak uprawnień: ta operacja wymaga konta Master (Slot #1).",
                master_required=True,
            ),
            403,
        )
    return auth_prof, act_prof, None


@app.route("/api/ingest/handshake", methods=["POST"])
def api_ingest_handshake():
    if not _check_ingest_token():
        return jsonify(error="Invalid ingest token"), 401
    payload = request.get_json(silent=True) or {}
    client_ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
    result = handle_phone_handshake(payload, client_ip=client_ip)
    return jsonify(result)


@app.route("/api/ingest/switch", methods=["POST"])
def api_ingest_switch():
    who = "phone-token"
    if not _has_valid_ingest_token():
        db = SessionLocal()
        try:
            auth_prof, _, err = _require_master(db)
            if err is not None:
                return err
            who = f"slot#{auth_prof.slot_no}"
        finally:
            db.close()
    payload = request.get_json(silent=True) or {}
    target = payload.get("target")
    device_id = payload.get("device_id")
    force = bool(payload.get("force", False))
    res = switch_active_source(target, device_id=device_id, force=force, triggered_by=who)
    if not res.get("ok"):
        return jsonify(res), int(res.get("status_code") or 409)
    with _overview_cache_lock:
        _overview_cache.clear()
    return jsonify(res)


@app.route("/api/ingest/dismiss-prompt", methods=["POST"])
def api_ingest_dismiss_prompt():
    payload = request.get_json(silent=True) or {}
    return jsonify(dismiss_switch_prompt(payload.get("device_id")))


@app.route("/api/ingest/pc-heartbeat", methods=["POST"])
def api_ingest_pc_heartbeat():
    payload = request.get_json(silent=True) or {}
    client_ip = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()
    return jsonify(handle_pc_heartbeat(payload, client_ip=client_ip))


@app.route("/api/ingest/dismiss-pc-prompt", methods=["POST"])
def api_ingest_dismiss_pc_prompt():
    return jsonify(dismiss_pc_switch_prompt())


@app.route("/api/ingest/pc-shutdown", methods=["POST"])
def api_ingest_pc_shutdown():
    body = request.get_json(silent=True) or {}
    target = str(body.get("target") or "auto").strip().lower()
    res = initiate_pc_shutdown_handover(target=target)
    with _overview_cache_lock:
        _overview_cache.clear()
    return jsonify(res)


@app.route("/api/ingest/pc-shutdown/status")
def api_ingest_pc_shutdown_status():
    return jsonify(get_pc_shutdown_confirmation())


@app.route("/api/ingest/pc-shutdown/exit", methods=["POST"])
def api_ingest_pc_shutdown_exit():
    if COLLECTOR_NODE != "pc":
        return jsonify(ok=False, error="Wyłączanie serwera dostępne tylko na laptopie (compute)."), 403
    def _delayed_exit():
        import time as _t
        _t.sleep(0.8)
        os._exit(0)
    threading.Thread(target=_delayed_exit, daemon=True).start()
    return jsonify(ok=True, message="Zamykanie lokalnego serwera laptopa…")


@app.route("/api/ingest/config", methods=["GET", "POST"])
def api_ingest_config():
    if request.method == "GET":
        st = get_collector_status()
        return jsonify(
            auto_switch=st.get("auto_switch", True),
            source_priority=st.get("source_priority", "orange_pi"),
            active_source=st.get("active_source", "orange_pi"),
            collector_node=st.get("collector_node", "pc"),
            protocol_version=st.get("protocol_version", "1.0"),
            connected_phones=st.get("connected_phones", []),
            pending_switch=st.get("pending_switch"),
            last_sync_info=st.get("last_sync_info"),
            synology_backup=st.get("synology_backup"),
        )
    payload = request.get_json(silent=True) or {}
    auto_sw = payload["auto_switch"] if "auto_switch" in payload else None
    prio = payload.get("source_priority")
    who = f"slot#{session.get('auth_slot')}" if session.get("auth_slot") else "web"
    st = set_collector_control_config(auto_switch=auto_sw, source_priority=prio, triggered_by=who)
    # Mirror to logged-in profile preferences when authenticated
    if session.get("auth_slot"):
        db = SessionLocal()
        try:
            _auth, act_prof = _get_auth_profiles(db)
            if act_prof:
                prefs = act_prof.get_prefs()
                if auto_sw is not None:
                    prefs["ingest_auto_switch"] = bool(auto_sw)
                if prio in ("orange_pi", "pc", "phone"):
                    prefs["ingest_priority"] = prio
                act_prof.prefs_json = json.dumps(prefs)
                act_prof.updated_at = utc_now_naive()
                db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()
    return jsonify(
        status="ok",
        auto_switch=st.get("auto_switch", True),
        source_priority=st.get("source_priority", "orange_pi"),
        active_source=st.get("active_source", "orange_pi"),
        collector_node=st.get("collector_node", "pc"),
        synology_backup=st.get("synology_backup"),
        collector=st,
    )


@app.route("/api/ingest/sync-sources", methods=["POST"])
def api_ingest_sync_sources():
    if not _check_ingest_token():
        return jsonify(error="Invalid ingest token"), 401
    payload = request.get_json(silent=True) or {}
    items = payload.get("items") or []
    res = sync_sources_with_phone(
        items,
        device_id=payload.get("device_id"),
        device_name=payload.get("device_name") or "Stock Clock One",
        profile_name=payload.get("profile_name"),
        deleted_symbols=payload.get("deleted_symbols") or [],
        display_changes=payload.get("display_changes") or {},
        silent_if_unchanged=bool(payload.get("auto", False)),
    )
    if (
        res.get("added_to_pc")
        or res.get("removed_on_pc")
        or res.get("updated_on_pc")
        or res.get("display_updated_on_pc")
    ):
        with _overview_cache_lock:
            _overview_cache.clear()
    return jsonify(res)


def _detect_lan_ipv4():
    """Return this host's primary LAN IPv4 address without sending network traffic."""
    import socket
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.2)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def _build_pairing_payload(override_url=None):
    from urllib.parse import urlencode
    lan_ip = _detect_lan_ipv4()
    default_base = f"http://{lan_ip}:{FLASK_PORT}"
    base_url = (override_url or "").strip().rstrip("/") or default_base
    if not base_url.startswith(("http://", "https://")):
        base_url = "http://" + base_url
    params = {"url": base_url, "proto": "1.0"}
    if INGEST_TOKEN:
        params["token"] = INGEST_TOKEN
    deep_link = "stockclockone://pair?" + urlencode(params)
    return {
        "lan_ip": lan_ip,
        "port": FLASK_PORT,
        "base_url": base_url,
        "deep_link": deep_link,
        "protocol_version": "1.0",
        "has_token": bool(INGEST_TOKEN),
    }


@app.route("/api/ingest/pairing-info")
def api_ingest_pairing_info():
    return jsonify(_build_pairing_payload(request.args.get("url")))


@app.route("/api/ingest/pairing-qr")
def api_ingest_pairing_qr():
    info = _build_pairing_payload(request.args.get("url"))
    try:
        import qrcode
        import qrcode.image.svg
    except ImportError:
        return jsonify(error="Biblioteka 'qrcode' nie jest zainstalowana (pip install qrcode).", **info), 503
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=2)
    qr.add_data(info["deep_link"])
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), mimetype="image/svg+xml", headers={"Cache-Control": "no-store"})


_overview_cache = {}
_overview_cache_lock = threading.Lock()
_overview_refreshing = set()


@app.route("/api/overview")
def api_overview():
    mode = request.args.get("mode", "session").lower()
    if mode not in ("session", "rolling"):
        mode = "session"
    view = request.args.get("view", "mine").lower()
    if view not in ("mine", "watched", "all"):
        view = "mine"
    window_size = min(max(request.args.get("window", WINDOW_SIZE, type=int), 5), 240)
    cache_key = (mode, window_size, view)
    now_ts = datetime.now(timezone.utc).timestamp()

    with _overview_cache_lock:
        hit = _overview_cache.get(cache_key)
        if hit:
            age = now_ts - hit[0]
            if age < 60.0:
                if age >= 20.0 and cache_key not in _overview_refreshing:
                    _overview_refreshing.add(cache_key)
                    threading.Thread(
                        target=_refresh_overview_cache,
                        args=(mode, window_size, view),
                        daemon=True,
                    ).start()
                payload = dict(hit[1])
                payload["collector"] = get_collector_status()
                return jsonify(_overlay_profile_prefs_on_overview(payload))

    payload = _build_overview_payload(mode, window_size, view=view)
    with _overview_cache_lock:
        _overview_cache[cache_key] = (datetime.now(timezone.utc).timestamp(), payload)
    return jsonify(_overlay_profile_prefs_on_overview(dict(payload)))


def _overlay_profile_prefs_on_overview(payload):
    """Attach active PIN profile metadata and per-user starred symbols without mutating shared cache."""
    if not session.get("auth_slot"):
        payload["active_profile"] = None
        return payload
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if not auth_prof or not act_prof:
            payload["active_profile"] = None
            return payload
        prefs = act_prof.get_prefs()
        payload["active_profile"] = act_prof.to_public_dict()
        if "pinned_symbols" in prefs and isinstance(prefs["pinned_symbols"], list):
            pin_set = {str(s).upper() for s in prefs["pinned_symbols"]}
            items = []
            for it in payload.get("items", []):
                it_copy = dict(it)
                inst_copy = dict(it["instrument"])
                inst_copy["pinned"] = str(inst_copy.get("symbol") or "").upper() in pin_set
                it_copy["instrument"] = inst_copy
                items.append(it_copy)
            payload["items"] = items
        return payload
    finally:
        db.close()


def _refresh_overview_cache(mode, window_size, view="mine"):
    cache_key = (mode, window_size, view)
    try:
        payload = _build_overview_payload(mode, window_size, view=view)
        with _overview_cache_lock:
            _overview_cache[cache_key] = (datetime.now(timezone.utc).timestamp(), payload)
    finally:
        with _overview_cache_lock:
            _overview_refreshing.discard(cache_key)


def _build_overview_payload(mode, window_size, view="mine"):
    db = SessionLocal()
    try:
        all_active = (
            db.query(Instrument)
            .filter(Instrument.deleted_at.is_(None))
            .order_by(Instrument.sort_order.asc(), Instrument.name.asc())
            .all()
        )
        view_counts = {
            "mine": sum(1 for i in all_active if int(i.main_view or 0) == 1),
            "watched": sum(1 for i in all_active if int(i.main_view or 0) == 0),
            "all": len(all_active),
        }
        if view == "watched":
            instruments = [i for i in all_active if int(i.main_view or 0) == 0]
        elif view == "all":
            instruments = all_active
        else:
            instruments = [i for i in all_active if int(i.main_view or 0) == 1]
        inst_ids = [i.id for i in instruments]
        # Fast bulk load recent candles using raw SQL tuples (10x faster than full ORM objects)
        from types import SimpleNamespace
        from datetime import timedelta
        candles_map = {i.id: {tf: [] for tf in TIMEFRAMES} for i in instruments}
        if inst_ids:
            now_utc = utc_now_naive()
            id_csv = ",".join(str(int(x)) for x in inst_ids)
            is_large_view = len(inst_ids) > 25
            for tf in TIMEFRAMES:
                if is_large_view:
                    days_back = 5 if tf == "1h" else (3 if tf == "15m" else (2 if tf == "5m" else 1))
                else:
                    days_back = 20 if tf == "1h" else (10 if tf == "15m" else (5 if tf == "5m" else 2))
                cutoff = now_utc - timedelta(days=days_back)
                bulk_rows = db.execute(
                    text(
                        f"SELECT id, candle_uid, instrument_id, source, symbol, timeframe, "
                        f"bucket_start, open, high, low, close, volume, cum_volume, "
                        f"prev_close, day_low, day_high, direction, change_abs, change_pct, "
                        f"session_tag, currency, ingest_origin, status, updated_at "
                        f"FROM candles WHERE timeframe = :tf AND bucket_start >= :cutoff "
                        f"AND instrument_id IN ({id_csv}) "
                        f"ORDER BY instrument_id ASC, bucket_start ASC"
                    ),
                    {"tf": tf, "cutoff": cutoff},
                ).fetchall()
                for r in bulk_rows:
                    candles_map[r[2]][tf].append(
                        SimpleNamespace(
                            id=r[0], candle_uid=r[1], instrument_id=r[2], source=r[3],
                            symbol=r[4], timeframe=r[5], bucket_start=r[6],
                            open=r[7], high=r[8], low=r[9], close=r[10],
                            volume=r[11], cum_volume=r[12], prev_close=r[13],
                            day_low=r[14], day_high=r[15], direction=r[16],
                            change_abs=r[17], change_pct=r[18], session_tag=r[19],
                            currency=r[20], ingest_origin=r[21], status=r[22],
                            updated_at=r[23],
                        )
                    )

        rows = []
        for inst in instruments:
            rows.append(
                build_instrument_summary(
                    inst,
                    candles_map[inst.id],
                    window_size=window_size,
                    mode=mode,
                )
            )

        # Shared benchmark strip (1 cached request per index!)
        benchmarks = {
            "^IXIC": fetch_benchmark_index("^IXIC", "NASDAQ"),
            "^GSPC": fetch_benchmark_index("^GSPC", "S&P 500"),
            "^GDAXI": fetch_benchmark_index("^GDAXI", "DAX"),
        }
        payload = {
            "collector": get_collector_status(),
            "mode": mode,
            "view": view,
            "view_counts": view_counts,
            "window_size": window_size,
            "benchmarks": benchmarks,
            "items": rows,
        }
        return payload
    finally:
        db.close()


@app.route("/api/compare")
def api_compare():
    db = SessionLocal()
    try:
        instruments = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.name.asc()).all()
        groups = defaultdict(list)
        for inst in instruments:
            latest = (
                db.query(Candle)
                .filter(Candle.instrument_id == inst.id, Candle.timeframe == "1m", Candle.status == "ok")
                .order_by(Candle.bucket_start.desc())
                .first()
            )
            groups[inst.canonical_group_key()].append({
                "instrument": inst.to_dict(),
                "last_price": latest.close if latest else None,
                "prev_close": latest.prev_close if latest else None,
                "currency": (latest.currency if latest else None) or inst.currency,
                "volume": latest.volume if latest else None,
                "cum_volume": latest.cum_volume if latest else None,
                "session_tag": latest.session_tag if latest else None,
                "candle_uid": latest.candle_uid if latest else None,
                "ingest_origin": latest.ingest_origin if latest else None,
                "bucket_start": to_iso_utc(latest.bucket_start) if latest else None,
                "updated_at": to_iso_utc(latest.updated_at) if latest else None,
            })

        result = []
        for gkey, members in sorted(groups.items()):
            # Compute spread per currency (only compare prices in the same currency!)
            by_cur = defaultdict(list)
            for m in members:
                if m["last_price"] is not None and m["currency"]:
                    by_cur[m["currency"]].append(m["last_price"])
            spreads = {}
            for cur, prices in by_cur.items():
                if len(prices) >= 2:
                    lo, hi = min(prices), max(prices)
                    spreads[cur] = {
                        "min": lo,
                        "max": hi,
                        "diff": round(hi - lo, 4),
                        "diff_pct": round(((hi - lo) / lo) * 100.0, 3) if lo > 0 else None,
                    }
            result.append({
                "group_key": gkey,
                "title": members[0]["instrument"]["name"].split(" (", 1)[0],
                "spreads": spreads,
                "sources": members,
            })
        return jsonify({"groups": result, "collector": get_collector_status()})
    finally:
        db.close()


@app.route("/api/instruments")
def api_list_instruments():
    db = SessionLocal()
    try:
        rows = (
            db.query(Instrument)
            .filter(Instrument.deleted_at.is_(None))
            .order_by(Instrument.sort_order.asc(), Instrument.name.asc())
            .all()
        )
        return jsonify([r.to_dict() for r in rows])
    finally:
        db.close()


@app.route("/api/instruments/reorder", methods=["POST"])
def api_reorder_instruments():
    payload = request.get_json(silent=True) or {}
    ids = payload.get("ids") or []
    if not isinstance(ids, list) or not ids:
        return jsonify(error="Podaj listę 'ids'."), 400
    db = SessionLocal()
    try:
        clean_ids = []
        for raw_id in ids:
            try:
                clean_ids.append(int(raw_id))
            except (TypeError, ValueError):
                continue
        if not clean_ids:
            return jsonify(error="Brak poprawnych identyfikatorów."), 400

        inst_map = {
            r.id: r
            for r in db.query(Instrument).filter(Instrument.deleted_at.is_(None)).all()
        }
        now = utc_now_naive()
        order = 1
        seen = set()
        for iid in clean_ids:
            inst = inst_map.get(iid)
            if inst and iid not in seen:
                inst.sort_order = order
                inst.updated_at = now
                order += 1
                seen.add(iid)
        # Append any remaining active instruments preserving relative order
        remaining = sorted(
            (r for r in inst_map.values() if r.id not in seen),
            key=lambda x: (x.sort_order or 0, x.name or ""),
        )
        for inst in remaining:
            inst.sort_order = order
            order += 1
        db.commit()
        with _overview_cache_lock:
            _overview_cache.clear()
        add_log("UI", f"Zapisano nową kolejność {len(seen)} spółek", "OK", "ok")
        return jsonify(status="ok", reordered=len(seen))
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/pin", methods=["POST"])
def api_toggle_pin(instrument_id):
    body = request.get_json(silent=True) or {}
    db = SessionLocal()
    try:
        inst = db.get(Instrument, instrument_id)
        if not inst:
            return jsonify(error="Instrument not found"), 404
        auth_prof, act_prof = _get_auth_profiles(db)
        if auth_prof and act_prof:
            prefs = act_prof.get_prefs()
            pinned_list = [str(s).upper() for s in prefs.get("pinned_symbols", []) if s]
            sym = inst.symbol.upper()
            want_pin = (bool(body["pinned"]) if "pinned" in body else (sym not in pinned_list))
            if want_pin and sym not in pinned_list:
                pinned_list.append(sym)
            elif not want_pin and sym in pinned_list:
                pinned_list = [s for s in pinned_list if s != sym]
            prefs["pinned_symbols"] = pinned_list
            act_prof.prefs_json = json.dumps(prefs, ensure_ascii=False)
            act_prof.updated_at = utc_now_naive()
            db.commit()
            add_log(
                "PROFILE",
                f"[{act_prof.display_name}] {'Pinned ★' if want_pin else 'Unpinned'} {inst.symbol} (total starred: {len(pinned_list)})",
                "OK",
                "ok",
            )
            return jsonify(status="ok", id=inst.id, symbol=inst.symbol, pinned=want_pin, scope="profile")

        if "pinned" in body:
            inst.pinned = 1 if body["pinned"] else 0
        else:
            inst.pinned = 0 if inst.pinned else 1
        inst.updated_at = utc_now_naive()
        db.commit()
        with _overview_cache_lock:
            _overview_cache.clear()
        add_log("UI", f"{'Pinned ★' if inst.pinned else 'Unpinned'} {inst.symbol} (guest view)", "OK", "ok")
        return jsonify(status="ok", id=inst.id, symbol=inst.symbol, pinned=bool(inst.pinned), scope="global")
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/report")
def api_instrument_report(instrument_id):
    tf = request.args.get("tf", "1m").lower()
    if tf not in TIMEFRAMES:
        return jsonify(error="Nieprawidłowy interwał. Użyj: 1m, 5m, 15m, 1h."), 400
    mode = request.args.get("mode", "session").lower()
    if mode not in ("session", "rolling"):
        mode = "session"
    default_win = DEFAULT_ROLLING_WINDOWS.get(tf, WINDOW_SIZE)
    window_size = min(max(request.args.get("window", default_win, type=int), 5), 240)
    date_filter = request.args.get("date", "").strip() or None

    db = SessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.id == instrument_id, Instrument.deleted_at.is_(None)).first()
        if not inst:
            return jsonify(error="Instrument nie istnieje."), 404

        profile = resolve_market_profile(inst.symbol, inst.mic, inst.exchange, inst.currency)
        candles_by_tf = _load_candles_by_tf(db, inst.id, date_filter=None, max_rows=1500)

        stats_by_tf = {
            t: compute_window_stats(
                candles_by_tf[t],
                window_size=(window_size if t == tf else DEFAULT_ROLLING_WINDOWS.get(t, WINDOW_SIZE)),
                mode=mode,
                market_tz=profile["tz"],
                session_date_str=date_filter if mode == "session" else None,
            )
            for t in TIMEFRAMES
        }

        active_rep = stats_by_tf[tf]
        latest = active_rep["window_candles"][-1] if active_rep["window_candles"] else None
        stock_change_pct = None
        if latest and latest.get("prev_close") and latest["prev_close"] > 0:
            stock_change_pct = round(((latest["close"] - latest["prev_close"]) / latest["prev_close"]) * 100.0, 2)
        elif active_rep.get("window_change_pct") is not None:
            stock_change_pct = round(active_rep["window_change_pct"], 2)

        tf_overview = {
            t: {
                "total_count": s["total_count"],
                "window_count": s["window_count"],
                "archived_count": s["archived_count"],
                "up_count": s["up_count"],
                "down_count": s["down_count"],
                "flat_count": s["flat_count"],
                "up_pct": s["up_pct"],
                "down_pct": s["down_pct"],
                "flat_pct": s["flat_pct"],
                "avg_up_pct": s["avg_up_pct"],
                "avg_down_pct": s["avg_down_pct"],
                "window_change_pct": s["window_change_pct"],
                "total_volume": s["total_volume"],
                "window_full": s["window_full"],
            }
            for t, s in stats_by_tf.items()
        }

        # Fast local (DB-only) signals: Data Quality Gate + ORB 30m
        data_quality = compute_data_quality(candles_by_tf[tf], timeframe=tf, expected_recent=12, min_history=60 if tf in ("1m", "5m") else 20)
        orb = compute_orb_30m(active_rep["window_candles"], candles_by_tf[tf], profile["tz"], timeframe=tf)

        return jsonify({
            "instrument": inst.to_dict(),
            "market": {
                "code": profile["market"],
                "label": profile["label"],
                "tz_name": profile["tz_name"],
                "pre_range": profile["pre_range"],
                "reg_range": profile["reg_range"],
                "post_range": profile["post_range"],
                "expected_hours": profile["expected_hours"],
                "index_symbol": profile["index_symbol"],
                "index_name": profile["index_name"],
            },
            "benchmark": _build_benchmark_payload(profile, stock_change_pct),
            "timeframe": tf,
            "mode": mode,
            "date": date_filter,
            "collector": get_collector_status(),
            "overview": tf_overview,
            "data_quality": data_quality,
            "orb": orb,
            "report": active_rep,
        })
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/options")
def api_instrument_options(instrument_id):
    db = SessionLocal()
    try:
        inst = db.get(Instrument, instrument_id)
        if not inst:
            return jsonify(error="Instrument not found"), 404
        snap = fetch_options_snapshot(
            inst.symbol,
            isin=inst.isin,
            mic=inst.mic,
            exchange=inst.exchange,
        )
        return jsonify(snap)
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/patterns")
def api_instrument_patterns(instrument_id):
    tf = (request.args.get("tf") or "15m").lower()
    if tf not in TIMEFRAMES:
        tf = "15m"
    trend_mode = (request.args.get("trend") or "ema").lower()
    if trend_mode not in ("ema", "sma"):
        trend_mode = "ema"
    try:
        min_score = max(0, min(100, int(request.args.get("min_score") or 0)))
    except ValueError:
        min_score = 0
    db = SessionLocal()
    try:
        inst = db.get(Instrument, instrument_id)
        if not inst or inst.deleted_at is not None:
            return jsonify(error="Instrument not found"), 404
        rows = (
            db.query(Candle)
            .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf, Candle.status == "ok")
            .order_by(Candle.bucket_start.desc())
            .limit(1200)
            .all()
        )
        rows.reverse()
        payload = scan_patterns_preview(inst.id, tf, rows, trend_mode=trend_mode, min_score=min_score)
        payload["symbol"] = inst.symbol
        payload["name"] = inst.name
        return jsonify(payload)
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/patterns/backtest")
def api_instrument_patterns_backtest(instrument_id):
    tf = (request.args.get("tf") or "15m").lower()
    if tf not in TIMEFRAMES:
        tf = "15m"
    trend_mode = (request.args.get("trend") or "ema").lower()
    if trend_mode not in ("ema", "sma"):
        trend_mode = "ema"
    try:
        min_n = max(1, min(100, int(request.args.get("min_n") or 1)))
    except ValueError:
        min_n = 1
    db = SessionLocal()
    try:
        inst = db.get(Instrument, instrument_id)
        if not inst or inst.deleted_at is not None:
            return jsonify(error="Instrument not found"), 404
        rows = (
            db.query(Candle)
            .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf, Candle.status == "ok")
            .order_by(Candle.bucket_start.desc())
            .limit(5000)
            .all()
        )
        rows.reverse()
        payload = scan_patterns_backtest(inst.id, tf, rows, trend_mode=trend_mode, min_n=min_n)
        payload["symbol"] = inst.symbol
        payload["name"] = inst.name
        return jsonify(payload)
    finally:
        db.close()


@app.route("/api/patterns/scan")
def api_patterns_scan():
    guard = _compute_guard()
    if guard is not None:
        return guard
    tf = (request.args.get("tf") or "15m").lower()
    if tf not in ("5m", "15m", "1h", "1m"):
        tf = "15m"
    trend_mode = (request.args.get("trend") or "ema").lower()
    if trend_mode not in ("ema", "sma"):
        trend_mode = "ema"
    direction = (request.args.get("dir") or "all").lower()
    market_f = (request.args.get("market") or "all").upper()
    symbol_f = (request.args.get("symbol") or "").strip().upper()
    matched_only = request.args.get("matched") in ("1", "true", "yes")
    save_to_db = request.args.get("save", "1") not in ("0", "false", "no")
    try:
        min_score = max(0, min(100, int(request.args.get("min_score") or 0)))
    except ValueError:
        min_score = 0
    try:
        scan_bars = max(1, min(80, int(request.args.get("scan") or 20)))
    except ValueError:
        scan_bars = 20

    db = SessionLocal()
    try:
        _auth_p, act_prof = _get_auth_profiles(db)
        enabled_mods = {m["id"]: bool(m["default_enabled"]) for m in OPTIONAL_MODULES_CATALOG}
        if act_prof:
            saved_mods = (act_prof.get_prefs() or {}).get("optional_modules")
            if isinstance(saved_mods, dict):
                for mid in _OPTIONAL_MODULE_IDS:
                    if mid in saved_mods:
                        enabled_mods[mid] = bool(saved_mods[mid])
        mods_param = request.args.get("modules", "").strip()
        if mods_param:
            for pair in mods_param.split(","):
                if ":" in pair:
                    mk, mv = pair.split(":", 1)
                    if mk in _OPTIONAL_MODULE_IDS:
                        enabled_mods[mk] = mv in ("1", "true", "on")

        q = db.query(Instrument).filter(Instrument.deleted_at.is_(None), Instrument.main_view == 1)
        instruments = q.order_by(Instrument.symbol.asc()).all()
        if market_f != "ALL":
            norm_f = "GPW" if market_f == "PL" else market_f
            instruments = [
                i for i in instruments
                if resolve_market_profile(i.symbol, i.mic, i.exchange, i.currency).get("market", "").upper() == norm_f
            ]
        if symbol_f and symbol_f != "ALL":
            instruments = [
                i for i in instruments
                if symbol_f in (i.symbol or "").upper() or symbol_f in (i.name or "").upper()
            ]
        pairs = []
        for inst in instruments:
            rows = (
                db.query(Candle)
                .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf, Candle.status == "ok")
                .order_by(Candle.bucket_start.desc())
                .limit(300)
                .all()
            )
            if len(rows) >= 5:
                rows.reverse()
                pairs.append((inst, rows))
        payload = scan_market_patterns_batch(pairs, timeframe=tf, trend_mode=trend_mode, max_hits_per_sym=3, scan_bars=scan_bars)
        hits = payload.get("hits") or []
        if direction == "bull":
            hits = [h for h in hits if h["direction"] > 0]
        elif direction == "bear":
            hits = [h for h in hits if h["direction"] < 0]
        elif direction == "neutral":
            hits = [h for h in hits if h["direction"] == 0]
        if matched_only:
            hits = [h for h in hits if h["trend_matched"] and h["direction"] != 0]
        if min_score > 0:
            hits = [h for h in hits if int(h["score"]) >= min_score]

        run_id = None
        saved_at_iso = None
        if save_to_db:
            now_utc = utc_now_naive()
            bull_n = sum(1 for h in hits if h.get("direction", 0) > 0)
            bear_n = sum(1 for h in hits if h.get("direction", 0) < 0)
            run_row = PatternScanRun(
                ran_at=now_utc,
                timeframe=tf,
                trend_mode=trend_mode,
                market_filter=market_f,
                symbol_filter=(symbol_f if symbol_f and symbol_f != "ALL" else None),
                direction_filter=direction,
                min_score=min_score,
                instruments_scanned=int(payload.get("instruments_scanned") or 0),
                total_hits=len(hits),
                bull_hits=bull_n,
                bear_hits=bear_n,
                engine=str(payload.get("engine") or "cpp-20"),
                elapsed_us=int(payload.get("total_elapsed_us") or 0),
                enabled_modules_json=json.dumps(enabled_mods, ensure_ascii=False),
                triggered_by=(act_prof.display_name if act_prof else "guest"),
            )
            db.add(run_row)
            db.flush()
            run_id = run_row.id
            saved_at_iso = to_iso_utc(now_utc)
            for h in hits[:300]:
                bs_raw = h.get("bucket_start")
                bs_dt = None
                if bs_raw:
                    try:
                        bs_dt = datetime.fromisoformat(str(bs_raw).replace("Z", "")).replace(tzinfo=None)
                    except Exception:
                        bs_dt = None
                db.add(PatternScanSignal(
                    run_id=run_id,
                    instrument_id=int(h["instrument_id"]),
                    symbol=str(h["symbol"])[:50],
                    market=str(h.get("market") or "")[:20],
                    pattern_code=str(h.get("code") or "")[:50],
                    label_pl=str(h.get("label_pl") or "")[:100],
                    label_en=str(h.get("label_en") or "")[:100],
                    direction=int(h.get("direction") or 0),
                    bars=int(h.get("bars") or 1),
                    score=int(h.get("score") or 0),
                    trend=str(h.get("trend") or "")[:20],
                    trend_matched=1 if h.get("trend_matched") else 0,
                    vol_ratio=float(h["vol_ratio"]) if h.get("vol_ratio") is not None else None,
                    body_ratio=float(h["body_ratio"]) if h.get("body_ratio") is not None else None,
                    atr_ratio=float(h["atr_ratio"]) if h.get("atr_ratio") is not None else None,
                    close_price=float(h["close"]) if h.get("close") is not None else None,
                    candle_uid=str(h.get("candle_uid") or "")[:100] or None,
                    bucket_start=bs_dt,
                    offset_from_end=int(h.get("offset_from_end") or 0),
                    investor_meaning_pl=str(h.get("investor_meaning_pl") or "")[:260],
                    investor_meaning_en=str(h.get("investor_meaning_en") or "")[:260],
                ))
            db.commit()

        return jsonify({
            **payload,
            "hits": hits,
            "filtered_hits": len(hits),
            "noise_warning": tf == "1m",
            "saved_to_db": save_to_db,
            "run_id": run_id,
            "saved_at": saved_at_iso,
            "enabled_modules": enabled_mods,
        })
    finally:
        db.close()


@app.route("/api/patterns/history")
def api_patterns_history():
    limit = max(1, min(50, int(request.args.get("limit") or 15)))
    db = SessionLocal()
    try:
        rows = db.query(PatternScanRun).order_by(PatternScanRun.id.desc()).limit(limit).all()
        return jsonify(runs=[{
            "id": r.id,
            "ran_at": to_iso_utc(r.ran_at),
            "timeframe": r.timeframe,
            "trend_mode": r.trend_mode,
            "market_filter": r.market_filter,
            "symbol_filter": r.symbol_filter,
            "direction_filter": r.direction_filter,
            "min_score": r.min_score,
            "instruments_scanned": r.instruments_scanned,
            "total_hits": r.total_hits,
            "bull_hits": r.bull_hits,
            "bear_hits": r.bear_hits,
            "engine": r.engine,
            "elapsed_us": r.elapsed_us,
            "enabled_modules": json.loads(r.enabled_modules_json) if r.enabled_modules_json else {},
            "triggered_by": r.triggered_by,
        } for r in rows])
    finally:
        db.close()


@app.route("/api/patterns/monitor/status")
def api_patterns_monitor_status():
    return jsonify(get_pattern_monitor_status())


@app.route("/api/patterns/monitor/check", methods=["POST"])
def api_patterns_monitor_check():
    guard = _compute_guard()
    if guard is not None:
        return guard
    body = request.get_json(silent=True) or {}
    try:
        min_score = max(0, min(99, int(body.get("min_score") or 60)))
    except (ValueError, TypeError):
        min_score = 60
    seed_only = bool(body.get("seed_only", False))
    ignore_freshness = bool(body.get("ignore_freshness", False))
    tfs = body.get("timeframes")
    if not isinstance(tfs, list):
        tfs = ("5m", "15m", "1h")
    res = check_new_pattern_alerts(
        SessionLocal,
        emit_log_fn=add_log,
        timeframes=tuple(tfs),
        min_score=min_score,
        seed_only=seed_only,
        ignore_freshness=ignore_freshness,
    )
    return jsonify(res)


@app.route("/api/instruments/<int:instrument_id>/zigzag")
def api_instrument_zigzag(instrument_id):
    tf = (request.args.get("tf") or "15m").lower()
    if tf not in TIMEFRAMES:
        tf = "15m"
    try:
        dev_pct = max(0.1, min(25.0, float(request.args.get("dev") or 1.5)))
    except ValueError:
        dev_pct = 1.5
    try:
        fib_tol = max(0.01, min(0.25, float(request.args.get("tol") or 0.08)))
    except ValueError:
        fib_tol = 0.08
    db = SessionLocal()
    try:
        inst = db.get(Instrument, instrument_id)
        if not inst or inst.deleted_at is not None:
            return jsonify(error="Instrument not found"), 404
        rows = (
            db.query(Candle)
            .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf, Candle.status == "ok")
            .order_by(Candle.bucket_start.desc())
            .limit(1200)
            .all()
        )
        rows.reverse()
        payload = scan_zigzag_formations(inst.id, tf, rows, dev_pct=dev_pct, fib_tol=fib_tol)
        payload["symbol"] = inst.symbol
        payload["name"] = inst.name
        return jsonify(payload)
    finally:
        db.close()


def _slugify_equity_name(name):
    import re
    slug = (name or "").lower().strip()
    repl = {"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "é": "e", "è": "e", "ó": "o", "ą": "a", "ć": "c", "ę": "e", "ł": "l", "ń": "n", "ś": "s", "ź": "z", "ż": "z"}
    for k, v in repl.items():
        slug = slug.replace(k, v)
    slug = re.sub(r"[^a-z0-9]+", "-", slug).strip("-")
    return slug or "equity"


@app.route("/api/instruments/<int:instrument_id>/deutsche-boerse")
def api_instrument_deutsche_boerse(instrument_id):
    force = request.args.get("refresh") in ("1", "true", "yes")
    db = SessionLocal()
    try:
        inst = db.get(Instrument, instrument_id)
        if not inst or inst.deleted_at is not None:
            return jsonify(error="Instrument not found"), 404
        sym_u = (inst.symbol or "").strip().upper()
        isin = (inst.isin or "").strip().upper() or DAX_ISINS.get(sym_u)
        if not isin:
            return jsonify(available=False, symbol=inst.symbol, reason="no_isin"), 200
        # Only expose Deutsche Börse live feed for German / European ISINs tracked on XETR/XFRA or DAX_ISINS
        is_de_venue = (
            sym_u in DAX_ISINS
            or sym_u.endswith(".DE")
            or sym_u.endswith(".F")
            or (inst.mic or "").upper() in ("XETR", "XFRA")
            or (inst.source or "").lower() == "deutsche_boerse"
        )
        if not is_de_venue:
            return jsonify(available=False, symbol=inst.symbol, isin=isin, reason="not_de_venue"), 200

        snap = fetch_deutsche_boerse_snapshot(isin, force=force)
        if not snap:
            return jsonify(available=False, symbol=inst.symbol, isin=isin, reason="upstream_empty"), 200

        tracked_rows = (
            db.query(Instrument)
            .filter(
                Instrument.source == "deutsche_boerse",
                Instrument.isin == isin,
                Instrument.deleted_at.is_(None),
            )
            .all()
        )
        tracked_mics = {((r.mic or "XETR").upper()): r.id for r in tracked_rows}
        return jsonify(
            available=True,
            symbol=inst.symbol,
            name=inst.name,
            source=inst.source,
            tracked_mics=tracked_mics,
            **snap,
        )
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/add-deutsche-boerse", methods=["POST"])
def api_add_deutsche_boerse_source(instrument_id):
    payload = request.get_json(silent=True) or {}
    mic = (payload.get("mic") or "XETR").strip().upper()
    if mic not in ("XETR", "XFRA"):
        return jsonify(error="Unsupported MIC (allowed: XETR, XFRA)."), 400

    db = SessionLocal()
    try:
        inst = db.get(Instrument, instrument_id)
        if not inst or inst.deleted_at is not None:
            return jsonify(error="Instrument not found"), 404
        sym_u = (inst.symbol or "").strip().upper()
        isin = (inst.isin or "").strip().upper() or DAX_ISINS.get(sym_u)
        if not isin:
            return jsonify(error="Missing ISIN for this instrument."), 400

        dup = (
            db.query(Instrument)
            .filter(
                Instrument.source == "deutsche_boerse",
                Instrument.isin == isin,
                Instrument.mic == mic,
                Instrument.deleted_at.is_(None),
            )
            .first()
        )
        if dup:
            return jsonify(
                error=f"Deutsche Börse ({mic}) feed is already tracked.",
                instrument_id=dup.id,
            ), 409

        base_sym = sym_u.split(".")[0] if "." in sym_u else sym_u
        slug = _slugify_equity_name(inst.name)
        exchange_label = "XETRA" if mic == "XETR" else "FRANKFURT"
        url = f"https://live.deutsche-boerse.com/equity/{slug}?mic={mic}&isin={isin}&symbol={base_sym}"
        now = utc_now_naive()
        max_ord = db.query(func.max(Instrument.sort_order)).scalar() or 0
        new_inst = Instrument(
            name=inst.name,
            symbol=base_sym,
            isin=isin,
            url=url,
            mic=mic,
            exchange=exchange_label,
            source="deutsche_boerse",
            currency="EUR",
            active=1,
            main_view=1,
            is_default=0,
            sort_order=int(max_ord) + 1,
            created_at=now,
            updated_at=now,
        )
        db.add(new_inst)
        db.commit()
        with _overview_cache_lock:
            _overview_cache.clear()
        add_log("SOURCES", f"Added Deutsche Börse ({mic}) live feed: {new_inst.name} ({isin})", "OK", "ok")
        invalidate_backfill(new_inst.id)
        trigger_immediate_refresh()
        return jsonify(status="added", instrument=new_inst.to_dict()), 201
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/signals")
def api_instrument_signals(instrument_id):
    tf = request.args.get("tf", "5m").lower()
    if tf not in TIMEFRAMES:
        tf = "5m"
    db = SessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.id == instrument_id, Instrument.deleted_at.is_(None)).first()
        if not inst:
            return jsonify(error="Instrument nie istnieje."), 404
        profile = resolve_market_profile(inst.symbol, inst.mic, inst.exchange, inst.currency)
        rows = (
            db.query(Candle)
            .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf, Candle.status == "ok")
            .order_by(Candle.bucket_start.desc())
            .limit(1200)
            .all()
        )
        rows.reverse()
        dq = compute_data_quality(rows, timeframe=tf, expected_recent=12, min_history=60 if tf in ("1m", "5m") else 20)

        # Daily Yahoo bars (30-min cache) for IBS, ATR(20), SMA 50/150/200
        yahoo_sym = inst.symbol if inst.source == "yahoo" else (f"{inst.symbol}.DE" if profile["market"] == "DE" and ":" not in inst.symbol else None)
        daily_bars = fetch_daily_history(yahoo_sym, range_str="1y") if yahoo_sym else []
        daily_ind = compute_daily_indicators(daily_bars)

        return jsonify({
            "instrument": inst.to_dict(),
            "market": profile["market"],
            "timeframe": tf,
            "data_quality": dq,
            "daily": daily_ind,
        })
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/hourly-pattern")
def api_hourly_pattern(instrument_id):
    tf = request.args.get("tf", "1m").lower()
    if tf not in TIMEFRAMES:
        tf = "1m"
    days = request.args.get("days", 7, type=int)
    if days < 0:
        days = 0
    wd_raw = request.args.get("weekday", "").strip()
    weekday = int(wd_raw) if wd_raw.isdigit() and 0 <= int(wd_raw) <= 6 else None
    day_filter = request.args.get("day_filter", "all").strip().lower() or "all"
    scope = request.args.get("scope", "").strip().lower() or None
    if scope not in (None, "today", "prev_session", "rolling", "all"):
        scope = None
    db = SessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.id == instrument_id, Instrument.deleted_at.is_(None)).first()
        if not inst:
            return jsonify(error="Instrument nie istnieje."), 404
        rows = (
            db.query(Candle)
            .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf, Candle.status == "ok")
            .order_by(Candle.bucket_start.asc())
            .all()
        )
        return jsonify({
            "instrument_id": inst.id,
            "symbol": inst.symbol,
            "timeframe": tf,
            **compute_hourly_pattern(rows, days=days, weekday=weekday, day_filter=day_filter, scope=scope),
        })
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/export.csv")
def api_export_csv(instrument_id):
    tf = request.args.get("tf", "1m").lower()
    if tf not in TIMEFRAMES:
        tf = "1m"
    db = SessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.id == instrument_id).first()
        if not inst:
            return jsonify(error="Instrument nie istnieje."), 404
        rows = (
            db.query(Candle)
            .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf)
            .order_by(Candle.bucket_start.desc())
            .all()
        )
        buf = io.StringIO()
        writer = csv.writer(buf, delimiter=";")
        writer.writerow([
            "candle_uid", "symbol", "source", "timeframe",
            "time_utc", "time_warsaw", "open", "high", "low", "close",
            "volume", "change_pct", "direction", "session_tag", "currency", "origin",
        ])
        for r in rows:
            w = to_warsaw(r.bucket_start)
            dir_lbl = "UP" if r.direction == 2 else ("DOWN" if r.direction == 1 else "FLAT")
            writer.writerow([
                r.candle_uid or "",
                r.symbol,
                r.source,
                r.timeframe,
                to_iso_utc(r.bucket_start),
                w.strftime("%Y-%m-%d %H:%M:%S") if w else "",
                r.open, r.high, r.low, r.close,
                r.volume if r.volume is not None else "",
                r.change_pct if r.change_pct is not None else "",
                dir_lbl,
                r.session_tag or "",
                r.currency or "",
                r.ingest_origin or "pull",
            ])
        filename = f"{inst.symbol.replace(':', '-')}_{tf}.csv"
        return Response(
            buf.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    finally:
        db.close()


@app.route("/api/instruments/search")
def api_search_yahoo():
    q = request.args.get("q", "").strip()
    if len(q) < 1:
        return jsonify([])
    try:
        return jsonify(search_yahoo(q, limit=10))
    except Exception as exc:
        return jsonify(error=str(exc)), 502


@app.route("/api/instruments/preview", methods=["POST"])
def api_preview_instrument():
    payload = request.get_json(silent=True) or {}
    url = (payload.get("url") or "").strip()
    if not url:
        return jsonify(error="Wklej link źródła."), 400
    try:
        return jsonify(preview_instrument(url))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception as exc:
        return jsonify(error=str(exc)), 502


@app.route("/api/instruments", methods=["POST"])
def api_add_instrument():
    payload = request.get_json(silent=True) or {}
    url = (payload.get("url") or "").strip()
    custom_name = (payload.get("name") or "").strip()
    if not url:
        return jsonify(error="Wklej link źródła."), 400
    try:
        parsed = preview_instrument(url)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception:
        try:
            parsed = parse_instrument_url(url, custom_name or None)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    db = SessionLocal()
    try:
        dup = db.query(Instrument).filter(
            Instrument.source == parsed["source"],
            Instrument.symbol == parsed["symbol"],
            Instrument.mic == parsed.get("mic"),
            Instrument.deleted_at.is_(None),
        ).first()
        if dup:
            return jsonify(error="Ten instrument z tego źródła jest już na liście."), 409

        now = utc_now_naive()
        max_ord = db.query(func.max(Instrument.sort_order)).scalar() or 0
        inst = Instrument(
            name=custom_name or parsed["name"],
            symbol=parsed["symbol"],
            isin=parsed.get("isin"),
            url=parsed.get("url") or url,
            mic=parsed.get("mic"),
            exchange=parsed.get("exchange"),
            source=parsed["source"],
            currency=parsed.get("currency"),
            active=1,
            main_view=1,
            is_default=0,
            sort_order=int(max_ord) + 1,
            created_at=now,
            updated_at=now,
        )
        db.add(inst)
        db.commit()
        with _overview_cache_lock:
            _overview_cache.clear()
        add_log("SOURCES", f"Added custom instrument: {inst.name} ({inst.symbol})", "OK", "ok")
        invalidate_backfill(inst.id)
        trigger_immediate_refresh()
        return jsonify(status="added", instrument=inst.to_dict()), 201
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>", methods=["PUT"])
def api_update_instrument(instrument_id):
    payload = request.get_json(silent=True) or {}
    url = (payload.get("url") or "").strip()
    name = (payload.get("name") or "").strip()
    if not url:
        return jsonify(error="Link jest wymagany."), 400
    try:
        parsed = parse_instrument_url(url, name or None)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400

    db = SessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.id == instrument_id, Instrument.deleted_at.is_(None)).first()
        if not inst:
            return jsonify(error="Instrument nie istnieje."), 404
        inst.name = name or parsed["name"]
        inst.url = url
        inst.symbol = parsed["symbol"]
        inst.isin = parsed.get("isin") or inst.isin
        inst.mic = parsed.get("mic")
        inst.exchange = parsed.get("exchange") or inst.exchange
        inst.source = parsed["source"]
        if parsed.get("currency"):
            inst.currency = parsed["currency"]
        inst.updated_at = utc_now_naive()
        db.commit()
        with _overview_cache_lock:
            _overview_cache.clear()
        invalidate_backfill(inst.id)
        trigger_immediate_refresh()
        add_log("SOURCES", f"Updated {inst.name} ({inst.symbol})", "OK", "ok")
        return jsonify(status="updated", instrument=inst.to_dict())
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>", methods=["DELETE"])
def api_delete_instrument(instrument_id):
    purge = request.args.get("purge", "").lower() in ("1", "true", "yes")
    db = SessionLocal()
    try:
        auth_prof, _, err = _require_master(db)
        if err is not None:
            return err
        inst = db.query(Instrument).filter(Instrument.id == instrument_id).first()
        if not inst:
            return jsonify(error="Instrument nie istnieje."), 404
        inst.active = 0
        inst.main_view = 0
        inst.deleted_at = utc_now_naive()
        inst.updated_at = utc_now_naive()
        purged = 0
        if purge:
            purged = db.query(Candle).filter(Candle.instrument_id == instrument_id).delete(synchronize_session=False)
        db.commit()
        with _overview_cache_lock:
            _overview_cache.clear()
        add_log("SOURCES", f"Removed {inst.name} ({inst.symbol}), purged candles: {purged}", "OK", "ok")
        return jsonify(status="deleted", candles_purged=purged)
    finally:
        db.close()


@app.route("/api/logs")
def api_logs():
    date = request.args.get("date", "").strip()
    limit = min(max(request.args.get("limit", 120, type=int), 1), 500)
    db = SessionLocal()
    try:
        q = db.query(Log)
        if date:
            q = q.filter(func.date(Log.occurred_at) == date)
        rows = q.order_by(Log.id.desc()).limit(limit).all()
        return jsonify([
            {
                "id": r.id,
                "log_no": r.log_no_day,
                "occurred_at": to_iso_utc(r.occurred_at),
                "session_id": r.session_id,
                "source": r.source,
                "info": r.info,
                "description": r.description,
                "status": r.status,
                "tone": r.tone,
            }
            for r in rows
        ])
    finally:
        db.close()


@app.route("/api/log-dates")
def api_log_dates():
    db = SessionLocal()
    try:
        rows = (
            db.query(func.date(Log.occurred_at), func.count(Log.id))
            .group_by(func.date(Log.occurred_at))
            .order_by(func.date(Log.occurred_at).desc())
            .all()
        )
        return jsonify([{"date": str(r[0]), "count": r[1]} for r in rows])
    finally:
        db.close()


@app.route("/api/time/google")
def api_google_time():
    force = request.args.get("force", "").lower() in ("1", "true")
    snap = get_google_reference(force=force, log_fn=add_log)
    if not snap or not snap.get("google_utc"):
        return jsonify(error="Brak referencyjnego czasu Google."), 502
    g_aware = snap["google_utc"].replace(tzinfo=timezone.utc)
    fetched = snap.get("fetched_at_utc")
    now = datetime.now(timezone.utc)
    return jsonify({
        "google": g_aware.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "local": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "offset_seconds": snap.get("offset_seconds"),
        "fetched_at": fetched.isoformat(timespec="seconds").replace("+00:00", "Z") if fetched else None,
        "cached_age_seconds": max(0, int((now - fetched).total_seconds())) if fetched else 0,
    })


@app.route("/api/stats")
def api_stats():
    selected_id = request.args.get("instrument_id", type=int)
    tf = request.args.get("tf", "1m").lower()
    if tf not in TIMEFRAMES:
        tf = "1m"
    db = SessionLocal()
    try:
        instruments = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.name.asc()).all()
        if not instruments:
            return jsonify({"instruments": [], "selected": None, "summary": []})

        summary_rows = []
        selected_inst = None
        selected_kb = None

        for inst in instruments:
            if selected_id and inst.id == selected_id:
                selected_inst = inst
            profile = resolve_market_profile(inst.symbol, inst.mic, inst.exchange, inst.currency)
            rows = (
                db.query(Candle)
                .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf)
                .order_by(Candle.bucket_start.desc())
                .limit(3000)
                .all()
            )
            if not rows and tf != "1h":
                rows = (
                    db.query(Candle)
                    .filter(Candle.instrument_id == inst.id, Candle.timeframe == "1h")
                    .order_by(Candle.bucket_start.desc())
                    .limit(1000)
                    .all()
                )
            rows.reverse()
            kb = compute_knowledge_base_stats(rows, market_tz=profile["tz"])
            summary_rows.append({
                "instrument": inst.to_dict(),
                "market": profile["market"],
                "prev_day": kb["prev_day"],
                "week": kb["week"],
                "month": kb["month"],
                "total_candles": len(rows),
            })
            if (selected_id and inst.id == selected_id) or (selected_inst is None and selected_id is None):
                selected_inst = inst
                selected_kb = kb

        return jsonify({
            "timeframe": tf,
            "instruments": [i.to_dict() for i in instruments],
            "selected": {
                "instrument": selected_inst.to_dict() if selected_inst else None,
                "stats": selected_kb,
            } if selected_inst else None,
            "summary": summary_rows,
        })
    finally:
        db.close()


@app.route("/api/strategies/backtest")
def api_strategies_backtest():
    guard = _compute_guard()
    if guard is not None:
        return guard
    inst_id = request.args.get("instrument_id", type=int)
    tf = request.args.get("tf", "5m").lower()
    if tf not in ("1m", "5m", "15m"):
        tf = "5m"
    start_hm = request.args.get("start", "10:00").strip()
    end_hm = request.args.get("end", "11:30").strip()
    direction = request.args.get("direction", "long").strip().lower()
    if direction not in ("long", "short"):
        direction = "long"
    wd_str = request.args.get("weekdays", "0,1,2,3,4").strip()
    weekdays = [int(x) for x in wd_str.split(",") if x.strip().isdigit() and 0 <= int(x) <= 6] or [0, 1, 2, 3, 4]
    day_filter = request.args.get("day_filter", "all").strip().lower() or "all"
    cost_bp = request.args.get("cost_bp", 10.0, type=float)
    stop_loss = request.args.get("stop_loss", 1.0, type=float)
    switch_window = request.args.get("switch_window", 20, type=int)

    db = SessionLocal()
    try:
        if inst_id:
            inst = db.query(Instrument).filter(Instrument.id == inst_id, Instrument.active == 1).first()
        else:
            inst = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.symbol.asc()).first()
        if not inst:
            return jsonify(error="Brak aktywnego instrumentu."), 404

        rows = (
            db.query(Candle)
            .filter(Candle.instrument_id == inst.id, Candle.timeframe == tf, Candle.status == "ok")
            .order_by(Candle.bucket_start.asc())
            .all()
        )
        dq = compute_data_quality(rows, timeframe=tf, expected_recent=12, min_history=60)
        bt = run_hourly_paper_backtest(
            rows,
            start_hm=start_hm,
            end_hm=end_hm,
            direction=direction,
            weekdays=weekdays,
            day_filter=day_filter,
            cost_bp=cost_bp,
            stop_loss_pct=stop_loss,
            switch_window=switch_window,
        )
        return jsonify({
            "instrument": inst.to_dict(),
            "timeframe": tf,
            "data_quality": dq,
            **bt,
        })
    finally:
        db.close()


@app.route("/api/strategies/scanner")
def api_strategies_scanner():
    guard = _compute_guard()
    if guard is not None:
        return guard
    """
    Overview scanner across all active instruments:
      - Data Quality Gate (from local DB 5m candles)
      - IBS, ATR(20), 2.5xATR stop ref, Grok SMA 50/150/200 trend regime (Yahoo daily, 30-min cache)
    Pass ?fetch=1 to eagerly populate daily history for all tickers (cached 30 min afterwards).
    """
    market_filter = request.args.get("market", "ALL").upper()
    do_fetch = request.args.get("fetch", "0").lower() in ("1", "true", "yes")
    db = SessionLocal()
    try:
        instruments = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.symbol.asc()).all()
        out = []
        for inst in instruments:
            profile = resolve_market_profile(inst.symbol, inst.mic, inst.exchange, inst.currency)
            if market_filter != "ALL" and profile["market"] != market_filter:
                continue
            rows = (
                db.query(Candle)
                .filter(Candle.instrument_id == inst.id, Candle.timeframe == "5m", Candle.status == "ok")
                .order_by(Candle.bucket_start.desc())
                .limit(120)
                .all()
            )
            rows.reverse()
            dq = compute_data_quality(rows, timeframe="5m", expected_recent=12, min_history=30)

            daily_ind = {"available": False}
            if do_fetch:
                yahoo_sym = inst.symbol if inst.source == "yahoo" else None
                if yahoo_sym:
                    daily_ind = compute_daily_indicators(fetch_daily_history(yahoo_sym, range_str="1y"))
            else:
                # Check cache only so initial page load is instant
                from market_data import _daily_cache, _daily_cache_lock
                with _daily_cache_lock:
                    cached = _daily_cache.get((inst.symbol.upper(), "1y"))
                if cached:
                    daily_ind = compute_daily_indicators(cached[1])

            out.append({
                "instrument": inst.to_dict(),
                "market": profile["market"],
                "data_quality": dq,
                "daily": daily_ind,
            })
        return jsonify({"market": market_filter, "fetched": do_fetch, "items": out})
    finally:
        db.close()


def _market_instruments(db, market_code):
    all_inst = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.symbol.asc()).all()
    selected = []
    for inst in all_inst:
        profile = resolve_market_profile(inst.symbol, inst.mic, inst.exchange, inst.currency)
        if market_code == "ALL" or profile["market"] == market_code:
            selected.append((inst, profile))
    return selected


@app.route("/api/calendar")
def api_calendar():
    market = request.args.get("market", "US").upper()
    if market not in ("US", "GPW", "DE", "ALL"):
        market = "US"
    tf = request.args.get("tf", "1m").lower()
    if tf not in TIMEFRAMES:
        tf = "1m"
    now_w = datetime.now(timezone.utc).astimezone()
    year = request.args.get("year", now_w.year, type=int)
    month = request.args.get("month", now_w.month, type=int)
    if month < 1 or month > 12:
        month = now_w.month

    first_d = py_date(year, month, 1)
    last_day_num = py_calendar.monthrange(year, month)[1]
    last_d = py_date(year, month, last_day_num)

    db = SessionLocal()
    try:
        pairs = _market_instruments(db, market)
        inst_ids = [i.id for (i, _) in pairs]
        prof_map = {i.id: p for (i, p) in pairs}
        total_inst = len(inst_ids)

        # Pad query window by ±1 day in UTC to cover exchange TZ shifts
        utc_start = datetime(year, month, 1) - (datetime(2000, 1, 2) - datetime(2000, 1, 1))
        utc_end = datetime(year, month, last_day_num, 23, 59, 59) + (datetime(2000, 1, 2) - datetime(2000, 1, 1))

        days_agg = defaultdict(lambda: {
            "instruments": set(),
            "candles": 0,
            "up": 0,
            "down": 0,
            "flat": 0,
            "volume": 0.0,
            "has_vol": False,
            "phases": defaultdict(int),
        })

        if inst_ids:
            rows = (
                db.query(
                    Candle.instrument_id,
                    Candle.bucket_start,
                    Candle.open,
                    Candle.close,
                    Candle.volume,
                    Candle.direction,
                    Candle.session_tag,
                )
                .filter(
                    Candle.instrument_id.in_(inst_ids),
                    Candle.timeframe == tf,
                    Candle.status == "ok",
                    Candle.bucket_start >= utc_start,
                    Candle.bucket_start <= utc_end,
                )
                .all()
            )
            for inst_id, b_start, o_p, c_p, vol, direction, s_tag in rows:
                tz = prof_map[inst_id]["tz"]
                loc = b_start.replace(tzinfo=timezone.utc).astimezone(tz)
                if loc.year != year or loc.month != month:
                    continue
                d_str = loc.strftime("%Y-%m-%d")
                b = days_agg[d_str]
                b["instruments"].add(inst_id)
                b["candles"] += 1
                d_val = direction if direction is not None else compute_direction(o_p, c_p)
                if d_val == 2:
                    b["up"] += 1
                elif d_val == 1:
                    b["down"] += 1
                else:
                    b["flat"] += 1
                if vol is not None and vol >= 0:
                    b["volume"] += vol
                    b["has_vol"] = True
                if s_tag:
                    b["phases"][s_tag.upper()] += 1

        # Build full month grid metadata (including non-data days with calendar tags)
        days_list = []
        for day_num in range(1, last_day_num + 1):
            d_obj = py_date(year, month, day_num)
            d_str = d_obj.strftime("%Y-%m-%d")
            b = days_agg.get(d_str)
            n = b["candles"] if b else 0
            days_list.append({
                "date": d_str,
                "day": day_num,
                "weekday": d_obj.weekday(),
                "is_weekend": d_obj.weekday() >= 5,
                "tags": classify_calendar_tags(d_obj),
                "instruments_count": len(b["instruments"]) if b else 0,
                "total_instruments": total_inst,
                "candles": n,
                "up": b["up"] if b else 0,
                "down": b["down"] if b else 0,
                "flat": b["flat"] if b else 0,
                "up_pct": round((b["up"] / n) * 100.0, 1) if (b and n) else 0.0,
                "volume": round(b["volume"], 2) if (b and b["has_vol"]) else None,
                "phases": dict(b["phases"]) if b else {},
            })

        return jsonify({
            "market": market,
            "timeframe": tf,
            "year": year,
            "month": month,
            "total_instruments": total_inst,
            "first_weekday": first_d.weekday(),  # 0=Mon..6=Sun
            "days": days_list,
        })
    finally:
        db.close()


@app.route("/api/calendar/day")
def api_calendar_day():
    market = request.args.get("market", "US").upper()
    if market not in ("US", "GPW", "DE", "ALL"):
        market = "US"
    date_str = request.args.get("date", "").strip()
    tf = request.args.get("tf", "1m").lower()
    if tf not in TIMEFRAMES:
        tf = "1m"
    try:
        d_obj = py_date.fromisoformat(date_str)
    except Exception:
        return jsonify(error="Nieprawidłowa data (oczekiwano YYYY-MM-DD)."), 400

    db = SessionLocal()
    try:
        pairs = _market_instruments(db, market)
        utc_start = datetime(d_obj.year, d_obj.month, d_obj.day) - (datetime(2000, 1, 2) - datetime(2000, 1, 1))
        utc_end = datetime(d_obj.year, d_obj.month, d_obj.day, 23, 59, 59) + (datetime(2000, 1, 2) - datetime(2000, 1, 1))

        items = []
        for inst, profile in pairs:
            rows = (
                db.query(Candle)
                .filter(
                    Candle.instrument_id == inst.id,
                    Candle.timeframe == tf,
                    Candle.status == "ok",
                    Candle.bucket_start >= utc_start,
                    Candle.bucket_start <= utc_end,
                )
                .order_by(Candle.bucket_start.asc())
                .all()
            )
            day_rows = [
                r for r in rows
                if r.bucket_start.replace(tzinfo=timezone.utc).astimezone(profile["tz"]).strftime("%Y-%m-%d") == date_str
            ]
            if not day_rows:
                continue
            o = day_rows[0].open if day_rows[0].open is not None else day_rows[0].close
            c = day_rows[-1].close
            h = max(r.high if r.high is not None else r.close for r in day_rows)
            l = min(r.low if r.low is not None else r.close for r in day_rows)
            up = down = flat = 0
            vols = []
            phases = defaultdict(int)
            for r in day_rows:
                d_val = r.direction if r.direction is not None else compute_direction(r.open, r.close)
                if d_val == 2:
                    up += 1
                elif d_val == 1:
                    down += 1
                else:
                    flat += 1
                if r.volume is not None and r.volume >= 0:
                    vols.append(r.volume)
                phases[(r.session_tag or "REGULAR").upper()] += 1
            n = len(day_rows)
            chg = round(((c - o) / o) * 100.0, 2) if (o and o > 0) else None
            ibs = round((c - l) / (h - l), 3) if (h is not None and l is not None and h > l) else 0.5
            t0_w = to_warsaw(day_rows[0].bucket_start).strftime("%H:%M")
            t1_w = to_warsaw(day_rows[-1].bucket_start).strftime("%H:%M")
            t0_l = day_rows[0].bucket_start.replace(tzinfo=timezone.utc).astimezone(profile["tz"]).strftime("%H:%M")
            t1_l = day_rows[-1].bucket_start.replace(tzinfo=timezone.utc).astimezone(profile["tz"]).strftime("%H:%M")

            items.append({
                "instrument": inst.to_dict(),
                "market": profile["market"],
                "tz_name": profile["tz_name"],
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "change_pct": chg,
                "ibs": ibs,
                "candles": n,
                "up": up,
                "down": down,
                "flat": flat,
                "up_pct": round((up / n) * 100.0, 1) if n else 0.0,
                "volume": round(sum(vols), 2) if vols else None,
                "phases": dict(phases),
                "range_local": f"{t0_l}–{t1_l}",
                "range_warsaw": f"{t0_w}–{t1_w}",
            })

        return jsonify({
            "market": market,
            "date": date_str,
            "timeframe": tf,
            "tags": classify_calendar_tags(d_obj),
            "items": items,
        })
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Synology NAS / MariaDB Hub & One-Click Export APIs
# ---------------------------------------------------------------------------

def _safe_export_files():
    """Return safe downloadable files inside logs/ and backups/ only (never .env or secrets)."""
    out = []
    for folder_name in ("logs", "backups"):
        root = (BASE_DIR / folder_name).resolve()
        if not root.exists():
            continue
        for fp in sorted(root.rglob("*"), reverse=True):
            if not fp.is_file():
                continue
            try:
                rel = fp.relative_to(BASE_DIR.resolve()).as_posix()
                st = fp.stat()
            except Exception:
                continue
            out.append({
                "path": rel,
                "name": fp.name,
                "folder": folder_name,
                "size_bytes": st.st_size,
                "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            })
            if len(out) >= 120:
                return out
    return out


def _sql_literal(val):
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, datetime):
        return "'" + val.strftime("%Y-%m-%d %H:%M:%S") + "'"
    s = str(val).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "\\r")
    return f"'{s}'"


@app.route("/api/synology/status")
def api_synology_status():
    db = SessionLocal()
    try:
        db_name = db.execute(text("SELECT DATABASE()")).scalar() or "unknown"
        db_ver = db.execute(text("SELECT VERSION()")).scalar() or "unknown"

        size_rows = db.execute(
            text(
                "SELECT table_name, table_rows, "
                "ROUND((data_length + index_length) / 1024 / 1024, 3) AS size_mb "
                "FROM information_schema.tables "
                "WHERE table_schema = DATABASE() "
                "ORDER BY table_name"
            )
        ).fetchall()

        tables = []
        total_mb = 0.0
        for row in size_rows:
            mb = float(row[2] or 0.0)
            total_mb += mb
            tables.append({
                "name": row[0],
                "approx_rows": int(row[1] or 0),
                "size_mb": round(mb, 3),
            })

        inst_count = db.query(Instrument).filter(Instrument.active == 1).count()
        candle_count = db.query(Candle).count()
        log_count = db.query(Log).count()
        phone_candles = db.query(Candle).filter(Candle.ingest_origin == "stockclockone").count()
        date_span = db.query(func.min(Candle.bucket_start), func.max(Candle.bucket_start)).first()
        tf_counts = dict(
            db.query(Candle.timeframe, func.count(Candle.id)).group_by(Candle.timeframe).all()
        )

        # Keep table counts accurate with exact counts
        exact_map = {"instruments": inst_count, "candles": candle_count, "logs": log_count}
        for t in tables:
            if t["name"] in exact_map:
                t["exact_rows"] = exact_map[t["name"]]

        return jsonify({
            "database": {
                "name": db_name,
                "version": db_ver,
                "total_size_mb": round(total_mb, 3),
                "instruments_active": inst_count,
                "candles_total": candle_count,
                "candles_from_phone": phone_candles,
                "logs_total": log_count,
                "first_candle_utc": to_iso_utc(date_span[0]) if date_span and date_span[0] else None,
                "last_candle_utc": to_iso_utc(date_span[1]) if date_span and date_span[1] else None,
                "timeframes": {tf: int(tf_counts.get(tf, 0)) for tf in TIMEFRAMES},
                "tables": tables,
            },
            "collector": get_collector_status(),
            "today_stats": get_today_db_stats(),
            "storage": get_storage_forecast(),
            "files": _safe_export_files(),
            "storage_note": "Synology NAS / MariaDB ready — zero credentials exposed in UI.",
        })
    finally:
        db.close()


@app.route("/api/synology/download")
def api_synology_download():
    rel = (request.args.get("path") or "").replace("\\", "/").lstrip("/")
    if not rel or ".." in rel.split("/"):
        return jsonify(error="Invalid path"), 400
    top = rel.split("/", 1)[0]
    if top not in ("logs", "backups"):
        return jsonify(error="Access restricted to logs/ and backups/"), 403
    target = (BASE_DIR / rel).resolve()
    allowed_root = (BASE_DIR / top).resolve()
    if not str(target).startswith(str(allowed_root)) or not target.is_file():
        return jsonify(error="File not found"), 404
    return send_file(target, as_attachment=True, download_name=target.name)


@app.route("/api/synology/export/csv-zip")
def api_synology_export_csv_zip():
    db = SessionLocal()
    try:
        buf = io.BytesIO()
        ts_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            # Instruments CSV
            inst_rows = db.query(Instrument).order_by(Instrument.sort_order.asc(), Instrument.name.asc()).all()
            sio = io.StringIO()
            w = csv.writer(sio)
            w.writerow(["id", "sort_order", "name", "symbol", "isin", "mic", "exchange", "source", "currency", "active", "last_ingest_at"])
            for r in inst_rows:
                w.writerow([
                    r.id, r.sort_order, r.name, r.symbol, r.isin or "", r.mic or "",
                    r.exchange or "", r.source, r.currency or "", r.active,
                    to_iso_utc(r.last_ingest_at) or "",
                ])
            zf.writestr("instruments.csv", sio.getvalue().encode("utf-8-sig"))

            counts = {}
            for tf in TIMEFRAMES:
                rows = db.execute(
                    text(
                        "SELECT candle_uid, instrument_id, symbol, source, timeframe, "
                        "bucket_start, open, high, low, close, volume, cum_volume, "
                        "prev_close, direction, change_pct, session_tag, currency, ingest_origin "
                        "FROM candles WHERE timeframe = :tf "
                        "ORDER BY instrument_id ASC, bucket_start ASC"
                    ),
                    {"tf": tf},
                ).fetchall()
                counts[tf] = len(rows)
                csio = io.StringIO()
                cw = csv.writer(csio)
                cw.writerow([
                    "candle_uid", "instrument_id", "symbol", "source", "timeframe",
                    "bucket_start_utc", "open", "high", "low", "close",
                    "volume", "cum_volume", "prev_close", "direction",
                    "change_pct", "session_tag", "currency", "ingest_origin",
                ])
                for c in rows:
                    cw.writerow([
                        c[0] or "", c[1], c[2], c[3], c[4],
                        to_iso_utc(c[5]) or "", c[6], c[7], c[8], c[9],
                        c[10], c[11], c[12], c[13],
                        c[14], c[15] or "", c[16] or "", c[17] or "pull",
                    ])
                zf.writestr(f"candles_{tf}.csv", csio.getvalue().encode("utf-8-sig"))

            manifest = {
                "exported_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                "instruments": len(inst_rows),
                "candles_by_timeframe": counts,
                "format": "stock-market-tracker-csv-bundle-v5",
            }
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))

        buf.seek(0)
        return send_file(
            buf,
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"stock_tracker_csv_export_{ts_tag}.zip",
        )
    finally:
        db.close()


@app.route("/api/synology/export/sql")
def api_synology_export_sql():
    db = SessionLocal()
    try:
        ts_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        lines = [
            "-- Stock Market Tracker MariaDB Export (v5)",
            f"-- Generated UTC: {datetime.now(timezone.utc).isoformat(timespec='seconds')}Z",
            "SET NAMES utf8mb4;",
            "SET FOREIGN_KEY_CHECKS = 0;",
            "",
        ]
        inst_rows = db.execute(
            text(
                "SELECT id, name, symbol, isin, url, mic, exchange, source, currency, "
                "active, main_view, sort_order, last_ingest_at, created_at, updated_at, deleted_at "
                "FROM instruments ORDER BY id ASC"
            )
        ).fetchall()
        if inst_rows:
            lines.append("-- instruments")
            cols = "id, name, symbol, isin, url, mic, exchange, source, currency, active, main_view, sort_order, last_ingest_at, created_at, updated_at, deleted_at"
            for r in inst_rows:
                vstr = ", ".join(_sql_literal(v) for v in r)
                lines.append(f"REPLACE INTO `instruments` ({cols}) VALUES ({vstr});")
            lines.append("")

        c_rows = db.execute(
            text(
                "SELECT id, candle_uid, instrument_id, source, symbol, timeframe, bucket_start, "
                "open, high, low, close, volume, cum_volume, prev_close, day_low, day_high, "
                "direction, change_abs, change_pct, session_tag, currency, ingest_origin, "
                "status, google_ref_at, updated_at FROM candles ORDER BY id ASC"
            )
        ).fetchall()
        if c_rows:
            lines.append(f"-- candles ({len(c_rows)} rows, batched)")
            cols = "id, candle_uid, instrument_id, source, symbol, timeframe, bucket_start, open, high, low, close, volume, cum_volume, prev_close, day_low, day_high, direction, change_abs, change_pct, session_tag, currency, ingest_origin, status, google_ref_at, updated_at"
            batch_size = 200
            for i in range(0, len(c_rows), batch_size):
                chunk = c_rows[i:i + batch_size]
                tuples = ",\n  ".join(
                    "(" + ", ".join(_sql_literal(v) for v in c) + ")" for c in chunk
                )
                lines.append(f"REPLACE INTO `candles` ({cols}) VALUES\n  {tuples};")
            lines.append("")

        lines.append("SET FOREIGN_KEY_CHECKS = 1;")
        sql_bytes = ("\n".join(lines) + "\n").encode("utf-8")
        return Response(
            sql_bytes,
            mimetype="application/sql",
            headers={"Content-Disposition": f'attachment; filename="stock_tracker_mariadb_{ts_tag}.sql"'},
        )
    finally:
        db.close()


@app.route("/api/synology/export/docker-zip")
def api_synology_export_docker_zip():
    """Bundle clean Synology Container Manager deployment package (NEVER includes .env or logs/)."""
    include_files = (
        "app.py", "config.py", "models.py", "analytics.py", "collector.py",
        "market_data.py", "strategies.py", "time_reference.py",
        "emailer.py", "cpp_forecast.py", "hourly_discovery.py",
        "requirements.txt", "Dockerfile", "docker-compose.yml",
        ".env.example", "SYNology.md",
    )
    buf = io.BytesIO()
    ts_tag = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in include_files:
            fp = BASE_DIR / fname
            if fp.is_file():
                zf.write(fp, arcname=f"stock-market-tracker/{fname}")
        for folder in ("templates", "static", "cpp"):
            froot = BASE_DIR / folder
            if froot.is_dir():
                for fp in sorted(froot.rglob("*")):
                    if fp.is_file():
                        rel = fp.relative_to(BASE_DIR).as_posix()
                        zf.write(fp, arcname=f"stock-market-tracker/{rel}")
    buf.seek(0)
    return send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"stock_tracker_synology_docker_{ts_tag}.zip",
    )


def _friend_pack_paths():
    pack_dir = Path(
        os.getenv(
            "FRIEND_PACK_DIR",
            r"Z:\Antigravity_Projekty_Dla_Kolegi\StockMarketTracker_Paczka_Dla_Kolegi",
        )
    )
    zip_path = Path(os.getenv("FRIEND_PACK_ZIP", str(pack_dir.parent / "StockMarketTracker_Paczka_Dla_Kolegi.zip")))
    guide_html = pack_dir / "INSTRUKCJA_INSTALACJI.html"
    return pack_dir, zip_path, guide_html


@app.route("/api/synology/package-status")
def api_synology_package_status():
    pack_dir, zip_path, guide_html = _friend_pack_paths()
    meta_file = pack_dir / "VERSION.json"
    meta = {}
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    zip_exists = zip_path.is_file()
    guide_exists = guide_html.is_file()
    zip_stat = zip_path.stat() if zip_exists else None
    return jsonify(
        available=zip_exists,
        guide_available=guide_exists,
        pack_dir=str(pack_dir),
        zip_name=zip_path.name,
        zip_size_bytes=(zip_stat.st_size if zip_stat else 0),
        zip_modified_at=(
            datetime.fromtimestamp(zip_stat.st_mtime, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
            if zip_stat else None
        ),
        version=meta.get("version") or "latest",
        built_at=meta.get("built_at"),
        includes=meta.get("includes") or [],
    )


@app.route("/api/synology/download-friend-guide")
def api_synology_download_friend_guide():
    _pack_dir, _zip_path, guide_html = _friend_pack_paths()
    if not guide_html.is_file():
        return jsonify(error="Instrukcja paczki nie została jeszcze wygenerowana."), 404
    return send_file(guide_html, mimetype="text/html; charset=utf-8", as_attachment=False)


@app.route("/api/synology/download-friend-pack")
def api_synology_download_friend_pack():
    _pack_dir, zip_path, _guide_html = _friend_pack_paths()
    if not zip_path.is_file():
        return jsonify(error="Paczka instalacyjna nie została jeszcze wygenerowana na Synology."), 404
    return send_file(
        zip_path,
        mimetype="application/zip",
        as_attachment=True,
        download_name=zip_path.name,
    )


def _ensure_safe_stdio():
    """When launched silently via pythonw.exe, stdout/stderr are None; redirect to logs/server.log."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log_dir = BASE_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = open(log_dir / "server.log", "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file


# ---------------------------------------------------------------------------
# Investor Zone (PIN Auth, 10 Profiles, Global Brokers, Portfolio, Gmail EOD)
# & C++20 Candle Projection Engine
# ---------------------------------------------------------------------------

def _get_auth_profiles(db):
    auth_slot = session.get("auth_slot")
    active_slot = session.get("active_slot")
    if not auth_slot:
        return None, None
    auth_prof = db.query(InvestorProfile).filter(InvestorProfile.slot_no == int(auth_slot)).first()
    if not auth_prof:
        return None, None
    if auth_prof.is_master and active_slot:
        act_prof = db.query(InvestorProfile).filter(InvestorProfile.slot_no == int(active_slot)).first() or auth_prof
    else:
        act_prof = auth_prof
    return auth_prof, act_prof


def _build_portfolio_payload(db, profile):
    positions = (
        db.query(InvestorPosition)
        .filter(InvestorPosition.profile_id == profile.id)
        .order_by(InvestorPosition.updated_at.desc())
        .all()
    )
    inst_ids = list({p.instrument_id for p in positions})
    inst_map = {}
    last_price_map = {}
    if inst_ids:
        inst_map = {
            i.id: i
            for i in db.query(Instrument).filter(Instrument.id.in_(inst_ids)).all()
        }
        rows = db.execute(
            text(
                "SELECT c.instrument_id, c.close, c.prev_close "
                "FROM candles c "
                "INNER JOIN ("
                "  SELECT instrument_id, MAX(bucket_start) AS max_ts "
                "  FROM candles WHERE timeframe = '1m' AND instrument_id IN :ids "
                "  GROUP BY instrument_id"
                ") m ON c.instrument_id = m.instrument_id AND c.bucket_start = m.max_ts AND c.timeframe = '1m'"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": list(inst_ids)},
        ).fetchall()
        for iid, close_val, prev_val in rows:
            last_price_map[int(iid)] = (close_val, prev_val)

    enriched = []
    totals_by_cur = {}
    by_instrument_id = {}
    for p in positions:
        inst = inst_map.get(p.instrument_id)
        if not inst:
            continue
        last_close, prev_close = last_price_map.get(inst.id, (None, None))
        cur = p.currency or inst.currency or "USD"
        cost_basis = round(float(p.shares) * float(p.avg_cost or 0.0), 2)
        market_val = round(float(p.shares) * float(last_close), 2) if last_close is not None else None
        pnl_abs = round(market_val - cost_basis, 2) if (market_val is not None and cost_basis > 0) else None
        pnl_pct = round((pnl_abs / cost_basis) * 100.0, 2) if (pnl_abs is not None and cost_basis > 0) else None
        day_chg_abs = round(float(p.shares) * (float(last_close) - float(prev_close)), 2) if (last_close is not None and prev_close) else None

        row = {
            "id": p.id,
            "instrument_id": inst.id,
            "symbol": inst.symbol,
            "name": inst.name,
            "broker": p.broker,
            "shares": round(float(p.shares), 6),
            "avg_cost": round(float(p.avg_cost or 0.0), 4),
            "currency": cur,
            "notes": p.notes or "",
            "last_price": round(float(last_close), 4) if last_close is not None else None,
            "cost_basis": cost_basis,
            "market_value": market_val,
            "pnl_abs": pnl_abs,
            "pnl_pct": pnl_pct,
            "day_change_abs": day_chg_abs,
            "source": inst.source,
            "auto_tracked": bool(inst.active == 1 and inst.source in ("yahoo", "deutsche_boerse", "tradingview")),
            "updated_at": p.updated_at.isoformat(timespec="seconds") + "Z" if p.updated_at else None,
        }
        enriched.append(row)

        if market_val is not None:
            t = totals_by_cur.setdefault(cur, {"cost_basis": 0.0, "market_value": 0.0, "pnl_abs": 0.0, "day_change_abs": 0.0})
            t["cost_basis"] = round(t["cost_basis"] + cost_basis, 2)
            t["market_value"] = round(t["market_value"] + market_val, 2)
            t["pnl_abs"] = round(t["pnl_abs"] + (pnl_abs or 0.0), 2)
            t["day_change_abs"] = round(t["day_change_abs"] + (day_chg_abs or 0.0), 2)

        agg = by_instrument_id.setdefault(str(inst.id), {"shares": 0.0, "market_value": 0.0, "pnl_abs": 0.0, "currency": cur, "brokers": []})
        agg["shares"] = round(agg["shares"] + float(p.shares), 6)
        agg["market_value"] = round(agg["market_value"] + (market_val or 0.0), 2)
        agg["pnl_abs"] = round(agg["pnl_abs"] + (pnl_abs or 0.0), 2)
        if p.broker not in agg["brokers"]:
            agg["brokers"].append(p.broker)

    return {
        "profile": profile.to_public_dict(),
        "positions": enriched,
        "totals_by_currency": totals_by_cur,
        "by_instrument_id": by_instrument_id,
    }


@app.route("/investor")
def page_investor():
    return render_template("investor.html", active_page="investor")


@app.route("/investor/scanner")
def page_investor_scanner():
    return render_template("investor_scanner.html", active_page="investor")


@app.route("/api/brokers")
def api_brokers():
    return jsonify(GLOBAL_BROKERS)


@app.route("/api/v1/hub/info")
def api_v1_hub_info():
    """
    Public-ready discovery endpoint for companion apps (Android stockscanner,
    Stock Clock One, future news/data clients). Lets every client configure a
    single base URL and auto-discover capabilities and versioned routes.
    """
    host_url = request.host_url.rstrip("/")
    db = SessionLocal()
    try:
        active_instruments = db.query(Instrument).filter(Instrument.deleted_at.is_(None)).count()
    finally:
        db.close()
    return jsonify({
        "service": "stock-market-tracker",
        "api_version": "v1",
        "app_version": "v6.12",
        "hub_mode": "multi-client-ready",
        "base_url": host_url,
        "auth": {
            "type": "session_pin",
            "profiles_range": [1, 10],
            "me": "/api/auth/me",
            "login": "/api/auth/login",
            "logout": "/api/auth/logout",
            "ack_edu": "/api/auth/ack-edu",
        },
        "capabilities": {
            "camera_scanner_batch": True,
            "portfolio": True,
            "quotes": True,
            "candlestick_patterns_cpp": True,
            "zigzag_fibonacci_cpp": True,
            "news_feed": "planned",
        },
        "endpoints": {
            "brokers": "/api/v1/hub/brokers",
            "instruments": "/api/instruments",
            "portfolio": "/api/investor/portfolio",
            "positions_upsert": "/api/investor/positions",
            "positions_batch": "/api/investor/positions/batch",
            "patterns": "/api/instruments/{id}/patterns",
            "zigzag": "/api/instruments/{id}/zigzag",
            "news": None,
        },
        "scanner_parsers": ["REVOLUT", "T212", "XTB", "SAXO", "UNIVERSAL"],
        "stats": {
            "active_instruments": active_instruments,
            "brokers_count": len(GLOBAL_BROKERS),
        },
    })


@app.route("/api/v1/hub/brokers")
def api_v1_hub_brokers():
    return jsonify({"api_version": "v1", "brokers": GLOBAL_BROKERS})


@app.route("/api/auth/me")
def api_auth_me():
    minimal = request.args.get("minimal", "").strip() in ("1", "true", "yes")
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if minimal and (not auth_prof or not auth_prof.is_master):
            all_profiles = [act_prof.to_public_dict()] if act_prof else []
        else:
            all_profiles = [
                p.to_public_dict()
                for p in db.query(InvestorProfile).order_by(InvestorProfile.slot_no.asc()).all()
            ]
        return jsonify({
            "authenticated": bool(auth_prof),
            "is_master": bool(auth_prof and auth_prof.is_master),
            "auth_profile": auth_prof.to_public_dict() if auth_prof else None,
            "active_profile": act_prof.to_public_dict() if act_prof else None,
            "profiles": all_profiles,
            "smtp": smtp_status(),
        })
    finally:
        db.close()


@app.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    body = request.get_json(silent=True) or {}
    raw_ident = str(body.get("identifier") or body.get("name") or body.get("email") or "").strip()
    slot_raw = body.get("slot_no")
    pin = str(body.get("pin") or "").strip()
    if not pin:
        return jsonify(error="Podaj nazwę profilu lub e-mail oraz PIN."), 400
    db = SessionLocal()
    try:
        prof = None
        if raw_ident:
            ident_low = raw_ident.lower()
            ident_num = ident_low.lstrip("#").strip()
            all_profs = db.query(InvestorProfile).order_by(InvestorProfile.slot_no.asc()).all()
            matches = [p for p in all_profs if (p.email or "").strip().lower() == ident_low]
            if not matches:
                matches = [p for p in all_profs if (p.display_name or "").strip().lower() == ident_low]
            if not matches and ident_num.isdigit():
                sn = int(ident_num)
                if 1 <= sn <= 10:
                    matches = [p for p in all_profs if p.slot_no == sn]
            if len(matches) > 1:
                return jsonify(error="Znaleziono więcej niż jeden profil o tej nazwie — podaj adres e-mail."), 409
            if not matches:
                return jsonify(error="Nieprawidłowa nazwa profilu / e-mail lub PIN."), 401
            prof = matches[0]
        else:
            try:
                slot_no = int(slot_raw or 1)
            except (TypeError, ValueError):
                return jsonify(error="Podaj nazwę profilu lub e-mail oraz PIN."), 400
            if slot_no < 1 or slot_no > 10:
                return jsonify(error="Select a profile slot (1–10) and enter PIN."), 400
            prof = db.query(InvestorProfile).filter(InvestorProfile.slot_no == slot_no).first()
        if not prof or not prof.pin_hash:
            return jsonify(error="PIN is not configured for this profile yet. Ask Master (Slot #1) to set it."), 403
        if not verify_pin(pin, prof.pin_hash):
            return jsonify(error="Nieprawidłowy PIN." if raw_ident else "Invalid PIN."), 401
        remember = bool(body.get("remember", True))
        session.permanent = remember
        session["auth_slot"] = prof.slot_no
        session["active_slot"] = prof.slot_no
        add_log("PROFILE", f"PIN login: #{prof.slot_no} {prof.display_name}{' (Master)' if prof.is_master else ''}{' · 30d' if remember else ' · session'}", "OK", "ok")
        return jsonify(
            status="ok",
            remember=remember,
            remember_days=30 if remember else 0,
            is_master=bool(prof.is_master),
            auth_profile=prof.to_public_dict(),
            active_profile=prof.to_public_dict(),
        )
    finally:
        db.close()


@app.route("/api/auth/logout", methods=["POST"])
def api_auth_logout():
    prev_slot = session.get("auth_slot")
    session.clear()
    if prev_slot:
        add_log("PROFILE", f"Logged out from profile slot #{prev_slot}", "OK", "ok")
    return jsonify(status="ok")


@app.route("/api/auth/ack-edu", methods=["POST"])
def api_auth_ack_edu():
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required"), 401
        act_prof.edu_ack = 1
        act_prof.updated_at = utc_now_naive()
        db.commit()
        add_log("PROFILE", f"[{act_prof.display_name}] Accepted educational disclaimer", "OK", "ok")
        return jsonify(status="ok", active_profile=act_prof.to_public_dict())
    finally:
        db.close()


@app.route("/api/auth/switch", methods=["POST"])
def api_auth_switch():
    body = request.get_json(silent=True) or {}
    target_slot = int(body.get("slot_no") or 1)
    db = SessionLocal()
    try:
        auth_prof, _ = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required"), 401
        if not auth_prof.is_master:
            return jsonify(error="Only Master (Slot #1) can switch into other profiles."), 403
        target = db.query(InvestorProfile).filter(InvestorProfile.slot_no == target_slot).first()
        if not target:
            return jsonify(error="Profile not found"), 404
        session["active_slot"] = target.slot_no
        add_log("PROFILE", f"[Master] Switched active view to #{target.slot_no} {target.display_name}", "OK", "ok")
        return jsonify(status="ok", active_profile=target.to_public_dict())
    finally:
        db.close()


@app.route("/api/auth/update-profile", methods=["POST"])
def api_auth_update_profile():
    body = request.get_json(silent=True) or {}
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required"), 401
        target_slot = int(body.get("slot_no") or act_prof.slot_no)
        if target_slot != auth_prof.slot_no and not auth_prof.is_master:
            return jsonify(error="Only Master (Slot #1) can edit other profiles or reset their PINs."), 403
        target = db.query(InvestorProfile).filter(InvestorProfile.slot_no == target_slot).first()
        if not target:
            return jsonify(error="Profile not found"), 404

        changes = []
        if body.get("display_name") is not None:
            nm = str(body["display_name"]).strip()[:80]
            if nm and nm != target.display_name:
                target.display_name = nm
                changes.append(f"name={nm}")
        if body.get("email") is not None:
            em = str(body["email"]).strip()[:160] or None
            if em != target.email:
                target.email = em
                changes.append("email updated")
        new_pin = str(body.get("new_pin") or "").strip()
        if new_pin:
            if len(new_pin) < 4 or len(new_pin) > 12 or not new_pin.isdigit():
                return jsonify(error="PIN must be 4–12 digits."), 400
            target.pin_hash = hash_pin(new_pin)
            changes.append("PIN reset")
        target.updated_at = utc_now_naive()
        db.commit()
        if changes:
            add_log("PROFILE", f"[{auth_prof.display_name}] Updated slot #{target.slot_no}: {', '.join(changes)}", "OK", "ok")
        return jsonify(status="ok", profile=target.to_public_dict())
    finally:
        db.close()


_ALLOWED_PREF_KEYS = {
    "pinned_symbols",
    "smt_mode",
    "smt_cols",
    "smt_chart_style",
    "smt_sort",
    "smt_spotlight",
    "smt_deck_collapsed",
    "smt_deck_sticky",
    "smt_flow_open",
    "smt_pf_mode",
    "smt_market",
}


@app.route("/api/investor/preferences", methods=["GET", "POST"])
def api_investor_preferences():
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if not auth_prof or not act_prof:
            return jsonify(authenticated=False, prefs={}), 200 if request.method == "GET" else 401
        if request.method == "GET":
            return jsonify(
                authenticated=True,
                profile=act_prof.to_public_dict(),
                prefs=act_prof.get_prefs(),
            )
        body = request.get_json(silent=True) or {}
        prefs = act_prof.get_prefs()
        summary = []
        for k, v in body.items():
            if k not in _ALLOWED_PREF_KEYS:
                continue
            if k == "pinned_symbols":
                clean = [str(s).strip().upper()[:24] for s in (v if isinstance(v, list) else []) if str(s).strip()]
                # Deduplicate preserving order
                seen = []
                for s in clean:
                    if s not in seen:
                        seen.append(s)
                prefs[k] = seen[:100]
                summary.append(f"starred={len(seen)}")
            elif k == "smt_cols":
                try:
                    c = int(v)
                    if c in (1, 2, 3):
                        prefs[k] = c
                        summary.append(f"cols={c}")
                except (TypeError, ValueError):
                    pass
            elif k == "smt_chart_style":
                if v in ("bars", "donuts", "columns"):
                    prefs[k] = v
                    summary.append(f"chart={v}")
            elif k == "smt_mode":
                if v in ("session", "rolling"):
                    prefs[k] = v
                    summary.append(f"mode={v}")
            elif k in ("smt_spotlight", "smt_deck_collapsed", "smt_deck_sticky", "smt_flow_open", "smt_pf_mode"):
                sv = "1" if str(v) in ("1", "true", "True") else "0"
                prefs[k] = sv
                summary.append(f"{k.replace('smt_', '')}={sv}")
            else:
                sv = str(v).strip()[:40]
                prefs[k] = sv
                summary.append(f"{k.replace('smt_', '')}={sv}")
        if summary:
            act_prof.prefs_json = json.dumps(prefs, ensure_ascii=False)
            act_prof.updated_at = utc_now_naive()
            db.commit()
            add_log("PROFILE", f"[{act_prof.display_name}] Saved UI prefs: {', '.join(summary)}", "OK", "ok")
        return jsonify(status="ok", prefs=prefs, profile=act_prof.to_public_dict())
    finally:
        db.close()


@app.route("/api/investor/portfolio")
def api_investor_portfolio():
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(authenticated=False, error="Login required"), 401
        payload = _build_portfolio_payload(db, act_prof)
        payload["authenticated"] = True
        payload["is_master_session"] = bool(auth_prof.is_master)
        return jsonify(payload)
    finally:
        db.close()


@app.route("/api/investor/positions", methods=["POST"])
def api_investor_save_position():
    body = request.get_json(silent=True) or {}
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required"), 401
        if not act_prof.edu_ack:
            return jsonify(error="Please accept the educational disclaimer first."), 403
        inst_id = int(body.get("instrument_id") or 0)
        broker = str(body.get("broker") or "OTHER").strip().upper()[:60] or "OTHER"
        shares = float(body.get("shares") or 0.0)
        avg_cost = float(body.get("avg_cost") or 0.0)
        notes = str(body.get("notes") or "").strip()[:240]
        inst = db.get(Instrument, inst_id)
        if not inst:
            return jsonify(error="Instrument not found"), 404
        if shares <= 0:
            return jsonify(error="Shares must be > 0"), 400

        existing = (
            db.query(InvestorPosition)
            .filter(
                InvestorPosition.profile_id == act_prof.id,
                InvestorPosition.instrument_id == inst.id,
                InvestorPosition.broker == broker,
            )
            .first()
        )
        now = utc_now_naive()
        if existing:
            existing.shares = shares
            existing.avg_cost = max(0.0, avg_cost)
            existing.currency = inst.currency or "USD"
            existing.notes = notes
            existing.updated_at = now
        else:
            db.add(
                InvestorPosition(
                    profile_id=act_prof.id,
                    instrument_id=inst.id,
                    broker=broker,
                    shares=shares,
                    avg_cost=max(0.0, avg_cost),
                    currency=inst.currency or "USD",
                    notes=notes,
                    updated_at=now,
                )
            )
        db.commit()
        add_log("PROFILE", f"[{act_prof.display_name}] Saved holding: {shares:g} × {inst.symbol} @ {broker}", "OK", "ok")
        return jsonify(status="ok", portfolio=_build_portfolio_payload(db, act_prof))
    finally:
        db.close()


_BROKER_SYMBOL_SUFFIXES = (".US", ".PL", ".DE", ".F", ".WA", ".L", ".PA", ".AS", ".MI", ".MC", ".SW", ".T", ".UK", ".FR")


def _match_instrument_for_symbol(instruments, raw_symbol: str):
    """Resolve broker OCR ticker (e.g. 'AAPL.US', 'CDR.PL', 'US0378331005') to an Instrument."""
    sym = str(raw_symbol or "").strip().upper()
    if not sym:
        return None
    base = sym
    if ":" in base:
        base = base.split(":", 1)[1]
    for suf in _BROKER_SYMBOL_SUFFIXES:
        if base.endswith(suf) and len(base) > len(suf):
            base = base[: -len(suf)]
            break

    # 1. Exact symbol or ISIN match
    for inst in instruments:
        if (inst.symbol or "").upper() == sym:
            return inst
        if inst.isin and inst.isin.upper() == sym:
            return inst
    # 2. Exact base ticker match or canonical_group_key match
    for inst in instruments:
        isym = (inst.symbol or "").upper()
        if isym == base or (":" in isym and isym.split(":", 1)[1] == base):
            return inst
    for inst in instruments:
        if inst.canonical_group_key() == base:
            return inst
    # 3. Prefix match against stripped exchange suffixes (e.g. 'CDR' -> 'CDR.WA')
    for inst in instruments:
        isym = (inst.symbol or "").upper()
        for suf in _BROKER_SYMBOL_SUFFIXES:
            if isym == base + suf:
                return inst
    # 4. Company name fallback for ticker-only scans (len >= 4 avoids ambiguous matches)
    if len(sym) >= 4:
        for inst in instruments:
            iname = (inst.name or "").split(" (")[0].strip().upper()
            if iname == sym:
                return inst
        for inst in instruments:
            iname = (inst.name or "").split(" (")[0].strip().upper()
            if len(iname) >= 4 and (iname.startswith(sym + " ") or sym in iname.split()):
                return inst
    return None


@app.route("/api/investor/positions/batch", methods=["POST"])
def api_investor_save_positions_batch():
    """
    Batch upsert holdings from the Android camera scanner (stockscanner) or
    any future API Hub v1 client. Matches ticker/ISIN to tracked instruments
    and returns saved, unmatched, and validation error lists.
    """
    body = request.get_json(silent=True) or {}
    items = body.get("positions")
    default_broker = str(body.get("default_broker") or "OTHER").strip().upper()[:60]
    allow_zero_shares = bool(body.get("allow_zero_shares", False))
    auto_create = bool(body.get("auto_create", True))
    if not isinstance(items, list) or not items:
        return jsonify(error="Provide a non-empty 'positions' array."), 400
    if len(items) > 200:
        return jsonify(error="Maximum 200 positions per batch."), 400

    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required"), 401
        if not act_prof.edu_ack:
            return jsonify(error="Please accept the educational disclaimer first."), 403

        instruments = (
            db.query(Instrument)
            .filter(Instrument.deleted_at.is_(None))
            .order_by(Instrument.active.desc(), Instrument.is_default.desc(), Instrument.id.asc())
            .all()
        )
        now = utc_now_naive()
        saved = []
        unmatched = []
        errors = []
        auto_tracked_triggered = False

        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append({"index": idx, "error": "Item must be an object"})
                continue
            raw_sym = str(item.get("symbol") or "").strip().upper()[:32]
            broker = str(item.get("broker") or default_broker).strip().upper()[:60] or "OTHER"
            try:
                shares = float(item.get("shares") or 0.0)
            except (TypeError, ValueError):
                errors.append({"index": idx, "symbol": raw_sym, "error": "Invalid shares value"})
                continue
            try:
                avg_cost = float(item.get("avg_cost") or 0.0)
            except (TypeError, ValueError):
                avg_cost = 0.0
            notes = str(item.get("notes") or "Camera scan").strip()[:240]

            if not raw_sym:
                errors.append({"index": idx, "error": "Missing symbol"})
                continue
            item_allow_zero = allow_zero_shares or bool(item.get("allow_zero_shares", False))
            if shares < 0 or (shares == 0 and not item_allow_zero):
                errors.append({"index": idx, "symbol": raw_sym, "error": "Shares must be > 0"})
                continue

            inst = _match_instrument_for_symbol(instruments, raw_sym)
            auto_created_inst = False
            needs_refresh = False
            if not inst:
                if auto_create:
                    cur = str(item.get("currency") or "USD").strip().upper()[:10] or "USD"
                    resolved = resolve_yahoo_instrument(raw_sym, cur)
                    if resolved:
                        existing_res = next(
                            (i for i in instruments if (i.symbol or "").upper() == resolved["symbol"].upper()),
                            None,
                        )
                        if existing_res:
                            inst = existing_res
                        else:
                            max_ord = (db.query(func.max(Instrument.sort_order)).scalar() or 0) + 1
                            inst = Instrument(
                                name=resolved["name"],
                                symbol=resolved["symbol"],
                                url=resolved["url"],
                                exchange=resolved["exchange"],
                                source="yahoo",
                                currency=resolved["currency"] or cur,
                                active=1,
                                main_view=0,
                                is_default=0,
                                pinned=0,
                                sort_order=max_ord,
                                created_at=now,
                                updated_at=now,
                            )
                            db.add(inst)
                            db.flush()
                            instruments.append(inst)
                            auto_created_inst = True
                            needs_refresh = True
                    else:
                        max_ord = (db.query(func.max(Instrument.sort_order)).scalar() or 0) + 1
                        inst = Instrument(
                            name=raw_sym,
                            symbol=raw_sym,
                            source="manual_scanner",
                            currency=cur,
                            active=0,
                            main_view=0,
                            is_default=0,
                            pinned=0,
                            sort_order=max_ord,
                            created_at=now,
                            updated_at=now,
                        )
                        db.add(inst)
                        db.flush()
                        instruments.append(inst)
                        auto_created_inst = True
                else:
                    unmatched.append({"symbol": raw_sym, "broker": broker, "shares": shares, "avg_cost": max(0.0, avg_cost)})
                    continue
            elif inst.source == "manual_scanner" and not inst.active:
                cur = inst.currency or str(item.get("currency") or "USD").strip().upper()[:10] or "USD"
                resolved = resolve_yahoo_instrument(inst.symbol, cur)
                if resolved:
                    inst.symbol = resolved["symbol"]
                    inst.name = resolved["name"]
                    inst.url = resolved["url"]
                    inst.exchange = resolved["exchange"]
                    inst.source = "yahoo"
                    inst.currency = resolved["currency"] or cur
                    inst.active = 1
                    inst.updated_at = now
                    needs_refresh = True

            existing = (
                db.query(InvestorPosition)
                .filter(
                    InvestorPosition.profile_id == act_prof.id,
                    InvestorPosition.instrument_id == inst.id,
                    InvestorPosition.broker == broker,
                )
                .first()
            )
            if existing:
                if shares == 0:
                    # Tickers-only scan: never wipe existing share counts!
                    action = "kept"
                else:
                    existing.shares = shares
                    if avg_cost > 0:
                        existing.avg_cost = avg_cost
                    existing.currency = inst.currency or str(item.get("currency") or "USD")[:10]
                    existing.notes = notes
                    existing.updated_at = now
                    action = "updated"
            else:
                pos_notes = notes if shares > 0 else (notes or "Skan (do uzupełnienia)")
                if shares == 0 and pos_notes == "Camera scan":
                    pos_notes = "Skan (do uzupełnienia)"
                db.add(
                    InvestorPosition(
                        profile_id=act_prof.id,
                        instrument_id=inst.id,
                        broker=broker,
                        shares=shares,
                        avg_cost=max(0.0, avg_cost),
                        currency=inst.currency or str(item.get("currency") or "USD")[:10],
                        notes=pos_notes,
                        updated_at=now,
                    )
                )
                if auto_created_inst:
                    action = "created_empty_new" if shares == 0 else "created_new"
                else:
                    action = "created_empty" if shares == 0 else "created"
            saved_shares = float(existing.shares) if (existing and action == "kept") else shares
            saved_avg = float(existing.avg_cost) if (existing and (action == "kept" or avg_cost <= 0)) else max(0.0, avg_cost)
            saved_cur = (existing.currency if existing else None) or inst.currency or str(item.get("currency") or "USD")[:10]
            auto_tracked = bool(inst.active == 1 and inst.source in ("yahoo", "deutsche_boerse", "tradingview"))
            if needs_refresh:
                auto_tracked_triggered = True
            saved.append({
                "input_symbol": raw_sym,
                "matched_symbol": inst.symbol,
                "instrument_id": inst.id,
                "broker": broker,
                "shares": saved_shares,
                "avg_cost": saved_avg,
                "currency": saved_cur,
                "auto_tracked": auto_tracked,
                "action": action,
            })

        db.commit()
        if auto_tracked_triggered:
            trigger_immediate_refresh()
        if saved:
            add_log(
                "PROFILE",
                f"[{act_prof.display_name}] Camera/batch import: saved {len(saved)}, unmatched {len(unmatched)}",
                "OK",
                "ok",
            )
        return jsonify(
            status="ok",
            saved=saved,
            unmatched=unmatched,
            errors=errors,
            portfolio=_build_portfolio_payload(db, act_prof),
        )
    finally:
        db.close()


@app.route("/api/investor/positions/<int:pos_id>", methods=["DELETE"])
def api_investor_delete_position(pos_id):
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required"), 401
        pos = db.get(InvestorPosition, pos_id)
        if not pos or pos.profile_id != act_prof.id:
            return jsonify(error="Position not found"), 404
        inst = db.get(Instrument, pos.instrument_id)
        sym = inst.symbol if inst else f"#{pos.instrument_id}"
        db.delete(pos)
        db.commit()
        add_log("PROFILE", f"[{act_prof.display_name}] Deleted holding: {sym} ({pos.broker})", "OK", "ok")
        return jsonify(status="ok", portfolio=_build_portfolio_payload(db, act_prof))
    finally:
        db.close()


@app.route("/api/investor/email-summary", methods=["POST"])
def api_investor_email_summary():
    body = request.get_json(silent=True) or {}
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required"), 401
        to_email = str(body.get("email") or act_prof.email or "").strip()
        pf = _build_portfolio_payload(db, act_prof)
        mods = (act_prof.get_prefs() or {}).get("optional_modules") or {}
        pat_digest = None
        if mods.get("candlestick_ohlc_bak"):
            pat_digest = build_pattern_eod_digest(
                SessionLocal,
                tf="15m",
                trend_mode="ema",
                include_trend=bool(mods.get("motivewave_trend")),
            )
        ok, msg = send_portfolio_summary_email(
            to_email,
            act_prof.display_name,
            pf["positions"],
            pf["totals_by_currency"],
            get_today_db_stats(),
            pattern_digest=pat_digest,
        )
        return jsonify(status="ok" if ok else "error", message=msg, included_patterns=bool(pat_digest and pat_digest.get("hits"))), (200 if ok else 400)
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/cpp-forecast")
def api_cpp_forecast(instrument_id):
    guard = _compute_guard()
    if guard is not None:
        return guard
    tf = request.args.get("tf", "5m").lower()
    if tf not in TIMEFRAMES:
        tf = "5m"
    db = SessionLocal()
    try:
        inst = db.get(Instrument, instrument_id)
        if not inst:
            return jsonify(error="Instrument not found"), 404
        rows = (
            db.query(Candle)
            .filter(Candle.instrument_id == instrument_id, Candle.timeframe == tf, Candle.status == "ok")
            .order_by(Candle.bucket_start.desc())
            .limit(240)
            .all()
        )
        rows.reverse()
        res = run_cpp_forecast(rows)
        res["symbol"] = inst.symbol
        res["name"] = inst.name
        res["timeframe"] = tf
        res["currency"] = inst.currency
        return jsonify(res)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Master-Only Starter Data Management, Dated Backups & Collect/Show Flags (v6.4)
# ---------------------------------------------------------------------------

def _backup_dir() -> Path:
    d = BASE_DIR / "logs" / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _list_backup_files():
    bdir = _backup_dir()
    items = []
    for p in sorted(bdir.glob("instruments_backup_*.json"), reverse=True)[:25]:
        try:
            st = p.stat()
            meta_count = None
            meta_custom = None
            meta_reason = None
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                meta_count = len(raw.get("instruments") or [])
                meta_custom = sum(1 for r in (raw.get("instruments") or []) if not r.get("is_default"))
                meta_reason = raw.get("reason")
            except Exception:
                pass
            items.append({
                "filename": p.name,
                "size_bytes": st.st_size,
                "created_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                "instrument_count": meta_count,
                "custom_count": meta_custom,
                "reason": meta_reason,
            })
        except Exception:
            continue
    return items


def _build_starter_status(db):
    rows = db.query(Instrument).filter(Instrument.deleted_at.is_(None)).all()
    starter_rows = [r for r in rows if r.is_default]
    custom_rows = [r for r in rows if not r.is_default]
    return {
        "catalog_size": len(DEFAULT_INSTRUMENTS),
        "starter_total": len(starter_rows),
        "starter_visible": sum(1 for r in starter_rows if r.main_view),
        "starter_collecting": sum(1 for r in starter_rows if r.active),
        "custom_total": len(custom_rows),
        "custom_visible": sum(1 for r in custom_rows if r.main_view),
        "custom_collecting": sum(1 for r in custom_rows if r.active),
        "backups": _list_backup_files(),
    }


def _write_instruments_backup(db, reason="snapshot_and_replace", actor="Master"):
    now_pl = to_warsaw(utc_now_naive())
    stamp = now_pl.strftime("%Y-%m-%d_%H%M%S")
    filename = f"instruments_backup_{stamp}.json"
    out_path = _backup_dir() / filename
    rows = db.query(Instrument).filter(Instrument.deleted_at.is_(None)).order_by(Instrument.sort_order.asc(), Instrument.id.asc()).all()
    counts = dict(
        db.query(Candle.instrument_id, func.count(Candle.id))
        .group_by(Candle.instrument_id)
        .all()
    )
    payload = {
        "schema_version": "6.4",
        "saved_at_warsaw": now_pl.isoformat(timespec="seconds"),
        "saved_date": now_pl.strftime("%Y-%m-%d"),
        "actor": actor,
        "reason": reason,
        "instruments": [
            {
                **r.to_dict(),
                "candle_count": int(counts.get(r.id, 0)),
            }
            for r in rows
        ],
    }
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "filename": filename,
        "saved_date": payload["saved_date"],
        "instrument_count": len(rows),
        "custom_count": sum(1 for r in rows if not r.is_default),
    }


@app.route("/api/sources/starter-status")
def api_sources_starter_status():
    db = SessionLocal()
    try:
        auth_prof, act_prof = _get_auth_profiles(db)
        st = _build_starter_status(db)
        return jsonify({
            "authenticated": bool(auth_prof),
            "is_master": bool(auth_prof and auth_prof.is_master),
            "auth_slot": auth_prof.slot_no if auth_prof else None,
            "auth_name": auth_prof.display_name if auth_prof else None,
            "active_name": act_prof.display_name if act_prof else None,
            **st,
        })
    finally:
        db.close()


@app.route("/api/sources/starter-remove", methods=["POST"])
def api_sources_starter_remove():
    body = request.get_json(silent=True) or {}
    collect_in_bg = bool(body.get("collect_in_bg", True))
    db = SessionLocal()
    try:
        auth_prof, _ = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required (Master Slot #1)."), 401
        if not auth_prof.is_master:
            return jsonify(error="Forbidden: Only Master (Slot #1) can remove or pause starter data."), 403

        now = utc_now_naive()
        starter_rows = db.query(Instrument).filter(Instrument.is_default == 1, Instrument.deleted_at.is_(None)).all()
        for r in starter_rows:
            r.main_view = 0
            r.active = 1 if collect_in_bg else 0
            r.updated_at = now
        db.commit()
        with _overview_cache_lock:
            _overview_cache.clear()
        mode_desc = "hidden from dashboard, still collecting in background" if collect_in_bg else "hidden from dashboard, background collection stopped"
        add_log(
            "MASTER",
            f"[{auth_prof.display_name}] Starter data removed ({len(starter_rows)} assets): {mode_desc}",
            "OK",
            "ok",
        )
        return jsonify(
            status="ok",
            affected=len(starter_rows),
            collect_in_bg=collect_in_bg,
            starter_status=_build_starter_status(db),
        )
    finally:
        db.close()


@app.route("/api/sources/starter-restore", methods=["POST"])
def api_sources_starter_restore():
    body = request.get_json(silent=True) or {}
    mode = str(body.get("mode") or "merge").strip().lower()
    if mode not in ("merge", "snapshot_and_replace"):
        return jsonify(error="Invalid mode. Use 'merge' or 'snapshot_and_replace'."), 400
    db = SessionLocal()
    try:
        auth_prof, _ = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required (Master Slot #1)."), 401
        if not auth_prof.is_master:
            return jsonify(error="Forbidden: Only Master (Slot #1) can restore starter data."), 403

        now = utc_now_naive()
        backup_info = None
        archived_custom = 0
        if mode == "snapshot_and_replace":
            backup_info = _write_instruments_backup(db, reason="pre_starter_restore", actor=auth_prof.display_name)
            custom_rows = db.query(Instrument).filter(Instrument.is_default == 0, Instrument.deleted_at.is_(None)).all()
            for r in custom_rows:
                if r.main_view != 0 or r.active != 0:
                    r.main_view = 0
                    r.active = 0
                    r.updated_at = now
                    archived_custom += 1

        res = restore_default_instruments(db, reactivate=True)
        with _overview_cache_lock:
            _overview_cache.clear()
        trigger_immediate_refresh()

        if mode == "snapshot_and_replace":
            add_log(
                "MASTER",
                f"[{auth_prof.display_name}] Saved backup {backup_info['filename']} ({backup_info['saved_date']}), archived {archived_custom} custom assets (candles kept), restored starter set (+{res['created']} new, {res['reactivated']} reactivated)",
                "OK",
                "ok",
            )
        else:
            add_log(
                "MASTER",
                f"[{auth_prof.display_name}] Restored starter set merged with custom assets (+{res['created']} new, {res['reactivated']} reactivated)",
                "OK",
                "ok",
            )
        return jsonify(
            status="ok",
            mode=mode,
            backup=backup_info,
            archived_custom=archived_custom,
            restored=res,
            starter_status=_build_starter_status(db),
        )
    finally:
        db.close()


@app.route("/api/sources/backups/<path:filename>")
def api_sources_backup_download(filename):
    db = SessionLocal()
    try:
        auth_prof, _ = _get_auth_profiles(db)
        if not auth_prof:
            return jsonify(error="Login required (Master Slot #1)."), 401
        if not auth_prof.is_master:
            return jsonify(error="Forbidden: Only Master (Slot #1) can download backups."), 403
        safe_name = Path(filename).name
        if not safe_name.startswith("instruments_backup_") or not safe_name.endswith(".json"):
            return jsonify(error="Invalid backup filename."), 400
        target = (_backup_dir() / safe_name).resolve()
        if target.parent != _backup_dir().resolve() or not target.exists():
            return jsonify(error="Backup file not found."), 404
        return send_file(str(target), as_attachment=True, download_name=safe_name, mimetype="application/json")
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>/flags", methods=["POST"])
def api_instrument_flags(instrument_id):
    body = request.get_json(silent=True) or {}
    db = SessionLocal()
    try:
        auth_prof, act_prof, err = _require_master(db)
        if err is not None:
            return err
        inst = db.query(Instrument).filter(Instrument.id == instrument_id, Instrument.deleted_at.is_(None)).first()
        if not inst:
            return jsonify(error="Instrument not found."), 404

        changes = []
        if "active" in body:
            val = 1 if bool(body["active"]) else 0
            if inst.active != val:
                inst.active = val
                changes.append(f"collect={'ON' if val else 'OFF'}")
        if "main_view" in body:
            val = 1 if bool(body["main_view"]) else 0
            if inst.main_view != val:
                inst.main_view = val
                changes.append(f"show={'ON' if val else 'OFF'}")

        if changes:
            inst.updated_at = utc_now_naive()
            db.commit()
            with _overview_cache_lock:
                _overview_cache.clear()
            actor = act_prof.display_name if act_prof else (auth_prof.display_name if auth_prof else "LAN")
            add_log("SOURCES", f"[{actor}] {inst.symbol} flags updated: {', '.join(changes)}", "OK", "ok")
        return jsonify(status="ok", instrument=inst.to_dict(), starter_status=_build_starter_status(db))
    finally:
        db.close()


@app.route("/hourly")
def page_hourly():
    return render_template("hourly.html", active_page="hourly")


@app.route("/legal")
def page_legal():
    return render_template("legal.html", active_page="legal")


@app.route("/api/hourly/discovery")
def api_hourly_discovery():
    guard = _compute_guard()
    if guard is not None:
        return guard
    from hourly_discovery import compute_hourly_discovery, load_eod_snapshot_meta
    tf = request.args.get("tf", "1m").lower()
    days = int(request.args.get("days", 7) or 7)
    market = request.args.get("market", "ALL").upper()
    day_filter = request.args.get("day_filter", "all").lower()
    min_bars = int(request.args.get("min_bars", 15) or 15)
    wd_raw = request.args.get("weekday", "").strip()
    weekday = int(wd_raw) if wd_raw.isdigit() and 0 <= int(wd_raw) <= 6 else None
    scope = request.args.get("scope", "").strip().lower() or None
    if scope not in (None, "today", "prev_session", "rolling", "all"):
        scope = None
    data = compute_hourly_discovery(
        tf=tf, days=days, market=market, weekday=weekday, day_filter=day_filter, min_bars=min_bars, scope=scope
    )
    data["eod_snapshot"] = load_eod_snapshot_meta()
    return jsonify(data)


@app.route("/api/hourly/eod-snapshot")
def api_hourly_eod_snapshot():
    from hourly_discovery import load_eod_snapshot_meta
    return jsonify(load_eod_snapshot_meta())


@app.route("/api/hourly/run-eod", methods=["POST"])
def api_hourly_run_eod():
    guard = _compute_guard()
    if guard is not None:
        return guard
    from hourly_discovery import run_eod_hourly_snapshot
    body = request.get_json(silent=True) or {}
    tf = str(body.get("tf") or "1m").lower()
    days = int(body.get("days") or 7)
    min_bars = int(body.get("min_bars") or 15)
    meta = run_eod_hourly_snapshot(tf=tf, days=days, min_bars=min_bars)
    add_log("HOURLY", f"EOD Hourly Analysis saved ({meta['instruments_analyzed']} symbols, {meta['markets']} markets)", "OK", "ok")
    return jsonify(status="ok", snapshot=meta)


@app.route("/api/instruments/<int:instrument_id>/hourly-refresh", methods=["GET", "POST"])
def api_instrument_hourly_refresh(instrument_id):
    if request.method == "GET":
        return jsonify(get_hourly_refresh_status(instrument_id))
    res = refresh_single_instrument_now(instrument_id)
    if res.get("status") == "not_found":
        return jsonify(res), 404
    if res.get("status") == "cooldown":
        rem = int(res.get("cooldown_remaining_sec") or 0)
        res["message"] = f"Odświeżanie ograniczone do 1× na 5 minut. Spróbuj ponownie za {rem} s."
        return jsonify(res), 429
    res["message"] = f"Odświeżono {res.get('symbol')} ({res.get('source')}). Kolejne odświeżenie możliwe za 5 min."
    return jsonify(res)


@app.route("/api/hourly/refresh", methods=["GET", "POST"])
def api_hourly_refresh_all():
    if request.method == "GET":
        return jsonify(get_hourly_refresh_status(None))
    res = refresh_all_instruments_now()
    if res.get("status") == "cooldown":
        rem = int(res.get("cooldown_remaining_sec") or 0)
        res["message"] = f"Odświeżanie wszystkich spółek ograniczone do 1× na 5 minut. Spróbuj ponownie za {rem} s."
        return jsonify(res), 429
    res["message"] = "Uruchomiono odświeżanie wszystkich spółek w tle. Kolejne możliwe za 5 min."
    return jsonify(res)


def _eod_email_loop():
    """Run daily EOD hourly analysis snapshot + optional Gmail summary at EMAIL_SCHEDULE_TIME (Europe/Warsaw)."""
    last_sent_date = None
    last_hourly_date = None
    while True:
        try:
            cfg = smtp_status()
            now_pl = to_warsaw(utc_now_naive())
            today_s = now_pl.strftime("%Y-%m-%d")
            hhmm = now_pl.strftime("%H:%M")

            # Daily cross-market hourly distribution analysis (runs on PC even without SMTP!)
            if hhmm >= cfg["schedule_warsaw"] and last_hourly_date != today_s:
                last_hourly_date = today_s
                try:
                    from hourly_discovery import run_eod_hourly_snapshot
                    meta = run_eod_hourly_snapshot(tf="1m", days=7, min_bars=15)
                    add_log("HOURLY", f"Scheduled EOD analysis done ({meta['instruments_analyzed']} symbols)", "OK", "ok")
                except Exception as exc:
                    add_log("HOURLY", f"Scheduled EOD error: {exc}", "ERROR", "error")

            if cfg["configured"] and hhmm >= cfg["schedule_warsaw"] and last_sent_date != today_s:
                last_sent_date = today_s
                db = SessionLocal()
                try:
                    profs = db.query(InvestorProfile).filter(InvestorProfile.email.isnot(None)).all()
                    today_db = get_today_db_stats()
                    for prof in profs:
                        if prof.email and "@" in prof.email:
                            pf = _build_portfolio_payload(db, prof)
                            if pf["positions"]:
                                mods = (prof.get_prefs() or {}).get("optional_modules") or {}
                                pat_digest = None
                                if mods.get("candlestick_ohlc_bak"):
                                    pat_digest = build_pattern_eod_digest(
                                        SessionLocal,
                                        tf="15m",
                                        trend_mode="ema",
                                        include_trend=bool(mods.get("motivewave_trend")),
                                    )
                                ok, msg = send_portfolio_summary_email(
                                    prof.email,
                                    prof.display_name,
                                    pf["positions"],
                                    pf["totals_by_currency"],
                                    today_db,
                                    pattern_digest=pat_digest,
                                )
                                add_log("EMAIL", f"EOD {prof.display_name}: {msg}", "OK" if ok else "ERROR", "ok" if ok else "error")
                finally:
                    db.close()
        except Exception:
            pass
        py_time.sleep(60)


def _pattern_monitor_loop():
    """
    Isolated non-spammy background monitor (v6.10):
    Seeds historical candle_uid keys silently after warm-up, then checks every 180s
    for newly closed, trend-matched 5m/15m/1h patterns (zero duplicate alerts).
    """
    py_time.sleep(45)
    try:
        if not get_pattern_monitor_status().get("armed"):
            check_new_pattern_alerts(SessionLocal, emit_log_fn=add_log, seed_only=True)
    except Exception:
        pass
    while True:
        py_time.sleep(180)
        try:
            check_new_pattern_alerts(SessionLocal, emit_log_fn=add_log, seed_only=False)
        except Exception:
            pass


def _daily_diag_loop():
    """Run health diagnostics automatically once per day within 10 minutes of startup."""
    py_time.sleep(180)
    while True:
        try:
            if should_run_auto_daily():
                res = run_health_check(trigger_type="auto_daily", collector_status_fn=get_collector_status)
                st = (res or {}).get("overall_status") or "OK"
                summary = (res or {}).get("summary_text") or "Auto-diagnostyka wykonana"
                add_log("DIAGNOSTICS", f"Auto-diagnostyka dzienna: {summary}", st if st in ("OK", "ERROR") else "OK", "ok" if st == "OK" else ("err" if st == "ERROR" else "warn"))
        except Exception as exc:
            try:
                add_log("DIAGNOSTICS", f"Błąd auto-diagnostyki: {exc}", "ERROR", "err")
            except Exception:
                pass
        py_time.sleep(3600)


def start_background_collector():
    t = threading.Thread(target=collector_loop, name="stock-collector", daemon=True)
    t.start()
    eod = threading.Thread(target=_eod_email_loop, name="eod-emailer", daemon=True)
    eod.start()
    pm = threading.Thread(target=_pattern_monitor_loop, name="pattern-monitor", daemon=True)
    pm.start()
    dg = threading.Thread(target=_daily_diag_loop, name="daily-diagnostics", daemon=True)
    dg.start()
    if COLLECTOR_NODE == "pc" and ORANGE_PI_URL:
        hb = threading.Thread(target=pc_heartbeat_loop, name="pc-heartbeat", daemon=True)
        hb.start()
    return t


# ---------------------------------------------------------------------------
# Simulation / Paper-Trading Mode (Buy/Sell with scheduled time & triggers)
# ---------------------------------------------------------------------------
SIM_CONFIG_KEY = "sim_mode_config"


def _sim_active_profile_id():
    return int(session.get("active_profile_id") or session.get("investor_profile_id") or 1)


def _sim_is_enabled(db):
    row = db.query(AppSetting).filter(AppSetting.key == SIM_CONFIG_KEY).first()
    if not row:
        return False
    try:
        return bool(json.loads(row.value_json or "{}").get("enabled", False))
    except Exception:
        return False


def _sim_set_enabled(db, enabled):
    now = utc_now_naive()
    row = db.query(AppSetting).filter(AppSetting.key == SIM_CONFIG_KEY).first()
    val = json.dumps({"enabled": bool(enabled), "updated_at": to_iso_utc(now)})
    if row:
        row.value_json = val
        row.updated_at = now
    else:
        db.add(AppSetting(key=SIM_CONFIG_KEY, value_json=val, updated_at=now))
    db.commit()


def _parse_sim_dt_to_utc_naive(raw):
    """Parse HTML datetime-local (assumed Europe/Warsaw) or ISO UTC string into UTC naive datetime."""
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            return datetime.fromisoformat(s[:-1]).replace(tzinfo=None)
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        # Interpret naive HTML datetime-local as Europe/Warsaw local time
        try:
            from zoneinfo import ZoneInfo
            return dt.replace(tzinfo=ZoneInfo("Europe/Warsaw")).astimezone(timezone.utc).replace(tzinfo=None)
        except Exception:
            # Fallback CET/CEST approximation
            return dt - timedelta(hours=1)
    except Exception:
        return None


def _sim_latest_price(db, instrument_id):
    c = (
        db.query(Candle)
        .filter(Candle.instrument_id == instrument_id, Candle.timeframe == "1m", Candle.close.isnot(None))
        .order_by(Candle.bucket_start.desc())
        .first()
    )
    if not c:
        c = (
            db.query(Candle)
            .filter(Candle.instrument_id == instrument_id, Candle.close.isnot(None))
            .order_by(Candle.bucket_start.desc())
            .first()
        )
    if not c:
        return None, None, None
    return float(c.close), c.bucket_start, c.currency


def _sim_nearest_candle(db, instrument_id, target_utc):
    """Find the closest candle at or after target_utc (or nearest prior within available history)."""
    for tf in ("1m", "5m", "15m", "1h"):
        c_after = (
            db.query(Candle)
            .filter(
                Candle.instrument_id == instrument_id,
                Candle.timeframe == tf,
                Candle.bucket_start >= target_utc,
                Candle.close.isnot(None),
            )
            .order_by(Candle.bucket_start.asc())
            .first()
        )
        c_before = (
            db.query(Candle)
            .filter(
                Candle.instrument_id == instrument_id,
                Candle.timeframe == tf,
                Candle.bucket_start <= target_utc,
                Candle.close.isnot(None),
            )
            .order_by(Candle.bucket_start.desc())
            .first()
        )
        if c_after and c_before:
            d_after = abs((c_after.bucket_start - target_utc).total_seconds())
            d_before = abs((target_utc - c_before.bucket_start).total_seconds())
            return c_after if d_after <= d_before else c_before
        if c_after:
            return c_after
        if c_before:
            return c_before
    return None


def _sim_compute_pnl(order, mark_price):
    if not order.entry_price or not mark_price or not order.units:
        return 0.0, 0.0
    if order.side == "BUY":
        pnl = (float(mark_price) - float(order.entry_price)) * float(order.units)
    else:
        # Simulated short / sell-side reference
        pnl = (float(order.entry_price) - float(mark_price)) * float(order.units)
    basis = float(order.entry_price) * float(order.units)
    pct = (pnl / basis * 100.0) if basis > 0 else 0.0
    return round(pnl, 4), round(pct, 3)


def _sim_eval_single_order(db, order, now_utc, price_cache):
    changed = False
    inst_id = int(order.instrument_id)
    if inst_id not in price_cache:
        price_cache[inst_id] = _sim_latest_price(db, inst_id)
    cur_price, cur_ts, _ = price_cache[inst_id]

    if order.status == "pending":
        fill_price = None
        fill_at = None
        if order.entry_mode == "market" and cur_price:
            fill_price, fill_at = cur_price, cur_ts or now_utc
        elif order.entry_mode == "scheduled" and order.scheduled_at and order.scheduled_at <= now_utc:
            c = _sim_nearest_candle(db, inst_id, order.scheduled_at)
            if c and c.close:
                fill_price, fill_at = float(c.close), c.bucket_start
            elif cur_price:
                fill_price, fill_at = cur_price, cur_ts or now_utc
        elif order.entry_mode == "price_drop" and order.target_price and cur_price and cur_price <= float(order.target_price):
            fill_price, fill_at = cur_price, cur_ts or now_utc
        elif order.entry_mode == "price_rise" and order.target_price and cur_price and cur_price >= float(order.target_price):
            fill_price, fill_at = cur_price, cur_ts or now_utc

        if fill_price and fill_price > 0:
            order.entry_price = fill_price
            order.entry_at = fill_at
            if order.size_mode == "amount":
                order.units = round(float(order.amount_input) / fill_price, 8)
            else:
                order.units = float(order.amount_input)
            order.status = "open"
            order.updated_at = now_utc
            changed = True

    if order.status == "open" and order.entry_price:
        exit_price = None
        exit_at = None
        exit_reason = None

        if order.exit_scheduled_at and order.exit_scheduled_at <= now_utc:
            c = _sim_nearest_candle(db, inst_id, order.exit_scheduled_at)
            if c and c.close:
                exit_price, exit_at, exit_reason = float(c.close), c.bucket_start, "scheduled"
            elif cur_price:
                exit_price, exit_at, exit_reason = cur_price, cur_ts or now_utc, "scheduled"
        elif cur_price:
            if order.side == "BUY":
                if order.take_profit_price and cur_price >= float(order.take_profit_price):
                    exit_price, exit_at, exit_reason = cur_price, cur_ts or now_utc, "take_profit"
                elif order.stop_loss_price and cur_price <= float(order.stop_loss_price):
                    exit_price, exit_at, exit_reason = cur_price, cur_ts or now_utc, "stop_loss"
            else:
                if order.take_profit_price and cur_price <= float(order.take_profit_price):
                    exit_price, exit_at, exit_reason = cur_price, cur_ts or now_utc, "take_profit"
                elif order.stop_loss_price and cur_price >= float(order.stop_loss_price):
                    exit_price, exit_at, exit_reason = cur_price, cur_ts or now_utc, "stop_loss"

        if exit_price and exit_price > 0:
            pnl_abs, pnl_pct = _sim_compute_pnl(order, exit_price)
            order.exit_price = exit_price
            order.exit_at = exit_at
            order.exit_reason = exit_reason
            order.pnl_abs = pnl_abs
            order.pnl_pct = pnl_pct
            order.status = "closed"
            order.updated_at = now_utc
            changed = True

    return changed, cur_price


def _sim_serialize_order(o, cur_price=None):
    mark = o.exit_price if o.status == "closed" else cur_price
    if o.status == "open" and mark:
        pnl_abs, pnl_pct = _sim_compute_pnl(o, mark)
    else:
        pnl_abs, pnl_pct = o.pnl_abs, o.pnl_pct
    cost_basis = round(float(o.entry_price or 0) * float(o.units or 0), 2) if (o.entry_price and o.units) else (round(float(o.amount_input), 2) if o.size_mode == "amount" else None)
    cur_val = round(float(mark) * float(o.units), 2) if (mark and o.units and o.status in ("open", "closed")) else None
    return {
        "id": o.id,
        "profile_id": o.profile_id,
        "instrument_id": o.instrument_id,
        "symbol": o.symbol,
        "currency": o.currency or "USD",
        "side": o.side,
        "size_mode": o.size_mode,
        "amount_input": o.amount_input,
        "units": o.units,
        "entry_mode": o.entry_mode,
        "target_price": o.target_price,
        "scheduled_at": to_iso_utc(o.scheduled_at) if o.scheduled_at else None,
        "exit_scheduled_at": to_iso_utc(o.exit_scheduled_at) if o.exit_scheduled_at else None,
        "stop_loss_price": o.stop_loss_price,
        "take_profit_price": o.take_profit_price,
        "status": o.status,
        "entry_price": o.entry_price,
        "entry_at": to_iso_utc(o.entry_at) if o.entry_at else None,
        "exit_price": o.exit_price,
        "exit_at": to_iso_utc(o.exit_at) if o.exit_at else None,
        "exit_reason": o.exit_reason,
        "current_price": cur_price,
        "cost_basis": cost_basis,
        "current_value": cur_val,
        "pnl_abs": pnl_abs,
        "pnl_pct": pnl_pct,
        "notes": o.notes or "",
        "created_at": to_iso_utc(o.created_at) if o.created_at else None,
    }


def _sim_build_status(db, profile_id):
    enabled = _sim_is_enabled(db)
    orders = (
        db.query(SimOrder)
        .filter(SimOrder.profile_id == profile_id, SimOrder.status != "cancelled")
        .order_by(SimOrder.created_at.desc())
        .all()
    )
    now_utc = utc_now_naive()
    price_cache = {}
    any_changed = False
    serialized = []
    by_inst = defaultdict(list)
    totals = defaultdict(lambda: {"open_count": 0, "pending_count": 0, "closed_count": 0, "realized_pnl": 0.0, "unrealized_pnl": 0.0, "invested": 0.0})

    for o in orders:
        ch, cur_p = _sim_eval_single_order(db, o, now_utc, price_cache)
        if ch:
            any_changed = True
        d = _sim_serialize_order(o, cur_p)
        serialized.append(d)
        by_inst[str(o.instrument_id)].append(d)
        t = totals[d["currency"]]
        if d["status"] == "open":
            t["open_count"] += 1
            t["unrealized_pnl"] = round(t["unrealized_pnl"] + float(d["pnl_abs"] or 0.0), 2)
            t["invested"] = round(t["invested"] + float(d["cost_basis"] or 0.0), 2)
        elif d["status"] == "pending":
            t["pending_count"] += 1
        elif d["status"] == "closed":
            t["closed_count"] += 1
            t["realized_pnl"] = round(t["realized_pnl"] + float(d["pnl_abs"] or 0.0), 2)

    if any_changed:
        db.commit()

    return {
        "enabled": enabled,
        "profile_id": profile_id,
        "orders": serialized,
        "by_instrument_id": dict(by_inst),
        "totals_by_currency": dict(totals),
        "counts": {
            "open": sum(1 for x in serialized if x["status"] == "open"),
            "pending": sum(1 for x in serialized if x["status"] == "pending"),
            "closed": sum(1 for x in serialized if x["status"] == "closed"),
        },
    }


@app.route("/api/sim/status")
def api_sim_status():
    db = SessionLocal()
    try:
        return jsonify(_sim_build_status(db, _sim_active_profile_id()))
    finally:
        db.close()


@app.route("/api/sim/config", methods=["POST"])
def api_sim_config():
    body = request.get_json(silent=True) or {}
    enabled = bool(body.get("enabled", False))
    db = SessionLocal()
    try:
        _sim_set_enabled(db, enabled)
        return jsonify({"ok": True, **_sim_build_status(db, _sim_active_profile_id())})
    finally:
        db.close()


@app.route("/api/sim/orders", methods=["POST"])
def api_sim_create_order():
    body = request.get_json(silent=True) or {}
    inst_id = int(body.get("instrument_id") or 0)
    side = str(body.get("side") or "BUY").upper()
    if side not in ("BUY", "SELL"):
        return jsonify(ok=False, error="Nieprawidłowy kierunek (BUY/SELL)."), 400
    size_mode = str(body.get("size_mode") or "amount").lower()
    if size_mode not in ("amount", "units"):
        size_mode = "amount"
    try:
        amount_input = float(body.get("amount") or 0)
    except Exception:
        amount_input = 0.0
    if amount_input <= 0:
        return jsonify(ok=False, error="Podaj dodatnią kwotę lub ilość jednostek."), 400
    entry_mode = str(body.get("entry_mode") or "market").lower()
    if entry_mode not in ("market", "scheduled", "price_drop", "price_rise"):
        entry_mode = "market"

    def _opt_float(k):
        v = body.get(k)
        if v is None or str(v).strip() == "":
            return None
        try:
            f = float(v)
            return f if f > 0 else None
        except Exception:
            return None

    target_price = _opt_float("target_price")
    stop_loss = _opt_float("stop_loss_price")
    take_profit = _opt_float("take_profit_price")
    scheduled_at = _parse_sim_dt_to_utc_naive(body.get("scheduled_at"))
    exit_scheduled_at = _parse_sim_dt_to_utc_naive(body.get("exit_scheduled_at"))

    if entry_mode == "scheduled" and not scheduled_at:
        return jsonify(ok=False, error="Wybierz datę i godzinę realizacji zlecenia."), 400
    if entry_mode in ("price_drop", "price_rise") and not target_price:
        return jsonify(ok=False, error="Podaj cenę warunku (limit/stop)."), 400

    db = SessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.id == inst_id).first()
        if not inst:
            return jsonify(ok=False, error="Nie znaleziono instrumentu."), 404
        cur_price, cur_ts, c_curr = _sim_latest_price(db, inst_id)
        now_utc = utc_now_naive()
        order = SimOrder(
            profile_id=_sim_active_profile_id(),
            instrument_id=inst_id,
            symbol=inst.symbol,
            currency=c_curr or inst.currency or "USD",
            side=side,
            size_mode=size_mode,
            amount_input=amount_input,
            units=amount_input if size_mode == "units" else 0.0,
            entry_mode=entry_mode,
            target_price=target_price,
            scheduled_at=scheduled_at,
            exit_scheduled_at=exit_scheduled_at,
            stop_loss_price=stop_loss,
            take_profit_price=take_profit,
            status="pending",
            notes=str(body.get("notes") or "")[:240],
            created_at=now_utc,
            updated_at=now_utc,
        )
        db.add(order)
        db.flush()
        _sim_eval_single_order(db, order, now_utc, {inst_id: (cur_price, cur_ts, c_curr)})
        db.commit()
        return jsonify({"ok": True, "order": _sim_serialize_order(order, cur_price)})
    finally:
        db.close()


@app.route("/api/sim/orders/<int:order_id>/close", methods=["POST"])
def api_sim_close_order(order_id):
    body = request.get_json(silent=True) or {}
    db = SessionLocal()
    try:
        order = db.query(SimOrder).filter(SimOrder.id == order_id).first()
        if not order:
            return jsonify(ok=False, error="Nie znaleziono zlecenia."), 404
        if order.status != "open":
            return jsonify(ok=False, error="Tylko otwartą pozycję można zamknąć."), 400
        now_utc = utc_now_naive()
        custom_price = body.get("exit_price")
        if custom_price is not None and str(custom_price).strip() != "":
            exit_price, exit_at = float(custom_price), now_utc
        else:
            exit_price, exit_at, _ = _sim_latest_price(db, int(order.instrument_id))
        if not exit_price or exit_price <= 0:
            return jsonify(ok=False, error="Brak aktualnej ceny do zamknięcia."), 400
        pnl_abs, pnl_pct = _sim_compute_pnl(order, exit_price)
        order.exit_price = exit_price
        order.exit_at = exit_at or now_utc
        order.exit_reason = "manual"
        order.pnl_abs = pnl_abs
        order.pnl_pct = pnl_pct
        order.status = "closed"
        order.updated_at = now_utc
        db.commit()
        return jsonify({"ok": True, "order": _sim_serialize_order(order, exit_price)})
    finally:
        db.close()


@app.route("/api/sim/orders/<int:order_id>", methods=["DELETE"])
def api_sim_delete_order(order_id):
    db = SessionLocal()
    try:
        order = db.query(SimOrder).filter(SimOrder.id == order_id).first()
        if not order:
            return jsonify(ok=False, error="Nie znaleziono zlecenia."), 404
        db.delete(order)
        db.commit()
        return jsonify(ok=True)
    finally:
        db.close()


@app.route("/api/sim/backtest", methods=["POST"])
def api_sim_backtest():
    body = request.get_json(silent=True) or {}
    inst_id = int(body.get("instrument_id") or 0)
    side = str(body.get("side") or "BUY").upper()
    size_mode = str(body.get("size_mode") or "amount").lower()
    try:
        amount_input = float(body.get("amount") or 0)
    except Exception:
        amount_input = 0.0
    if amount_input <= 0:
        return jsonify(ok=False, error="Podaj dodatnią kwotę lub ilość."), 400
    buy_dt = _parse_sim_dt_to_utc_naive(body.get("scheduled_at")) or utc_now_naive()
    sell_dt = _parse_sim_dt_to_utc_naive(body.get("exit_scheduled_at")) or utc_now_naive()

    db = SessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.id == inst_id).first()
        if not inst:
            return jsonify(ok=False, error="Nie znaleziono instrumentu."), 404
        c_in = _sim_nearest_candle(db, inst_id, buy_dt)
        c_out = _sim_nearest_candle(db, inst_id, sell_dt)
        if not c_in or not c_out:
            return jsonify(ok=False, error="Brak świec w bazie dla wybranych godzin."), 400
        p_in = float(c_in.close)
        p_out = float(c_out.close)
        units = (amount_input / p_in) if size_mode == "amount" else amount_input
        cost_basis = p_in * units
        final_val = p_out * units
        pnl_abs = (p_out - p_in) * units if side == "BUY" else (p_in - p_out) * units
        pnl_pct = (pnl_abs / cost_basis * 100.0) if cost_basis > 0 else 0.0
        return jsonify({
            "ok": True,
            "symbol": inst.symbol,
            "currency": c_out.currency or inst.currency or "USD",
            "side": side,
            "entry_price": round(p_in, 4),
            "entry_at": to_iso_utc(c_in.bucket_start),
            "exit_price": round(p_out, 4),
            "exit_at": to_iso_utc(c_out.bucket_start),
            "units": round(units, 6),
            "cost_basis": round(cost_basis, 2),
            "final_value": round(final_val, 2),
            "pnl_abs": round(pnl_abs, 2),
            "pnl_pct": round(pnl_pct, 2),
        })
    finally:
        db.close()


# ---------------------------------------------------------------------------
# System Health Diagnostics API
# ---------------------------------------------------------------------------
@app.route("/api/diagnostics/run", methods=["POST"])
def api_diagnostics_run():
    body = request.get_json(silent=True) or {}
    trigger = str(body.get("trigger_type") or "manual").strip()[:32]
    try:
        res = run_health_check(trigger_type=trigger, collector_status_fn=get_collector_status)
        st = (res or {}).get("overall_status") or "OK"
        add_log("DIAGNOSTICS", f"Diagnostyka ({trigger}): {(res or {}).get('summary_text') or st}", "ERROR" if st == "ERROR" else "OK", "err" if st == "ERROR" else ("warn" if st == "WARN" else "ok"))
        return jsonify(ok=True, run=res)
    except Exception as exc:
        add_log("DIAGNOSTICS", f"Błąd diagnostyki: {exc}", "ERROR", "err")
        return jsonify(ok=False, error=str(exc)), 500


@app.route("/api/diagnostics/latest")
def api_diagnostics_latest():
    return jsonify(ok=True, run=get_latest_diagnostic())


@app.route("/api/diagnostics/history")
def api_diagnostics_history():
    try:
        limit = max(1, min(50, int(request.args.get("limit") or 15)))
    except Exception:
        limit = 15
    return jsonify(ok=True, runs=get_diagnostic_history(limit=limit))


# ---------------------------------------------------------------------------
# Exchange Calendar / Google-Synced Stock Clock & Live Exchange Cams
# ---------------------------------------------------------------------------
@app.route("/api/market-clock")
def api_market_clock():
    from market_calendar import exchange_id_for_instrument, get_all_market_clocks
    scope = (request.args.get("scope") or "active").lower()
    only_ids = None
    if scope == "active":
        db = SessionLocal()
        try:
            insts = db.query(Instrument).filter(Instrument.deleted_at.is_(None), Instrument.active == 1).all()
            only_ids = {
                exchange_id_for_instrument(i.symbol, i.mic, i.exchange, i.currency)
                for i in insts
            }
        finally:
            db.close()
    elif scope == "displayed":
        db = SessionLocal()
        try:
            insts = db.query(Instrument).filter(Instrument.deleted_at.is_(None), Instrument.main_view == 1).all()
            only_ids = {
                exchange_id_for_instrument(i.symbol, i.mic, i.exchange, i.currency)
                for i in insts
            }
        finally:
            db.close()
    return jsonify(get_all_market_clocks(only_exchange_ids=only_ids))


@app.route("/cams")
def page_cams():
    from market_calendar import get_all_market_clocks
    return render_template("cams.html", active_page="cams", clocks=get_all_market_clocks())


@app.route("/api/cams/dax")
def api_cams_dax():
    """Proxy Deutsche Boerse DAX-Tafel live snapshot so browsers avoid CORS/cache hiccups."""
    import urllib.request
    from flask import Response
    url = f"https://api.live.deutsche-boerse.com/v1/daxcamservice/download?file=daxcam_big.jpg&reload={int(py_time.time() * 1000)}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = resp.read()
        return Response(
            data,
            mimetype=resp.headers.get("Content-Type") or "image/jpeg",
            headers={"Cache-Control": "no-store, max-age=0"},
        )
    except Exception as exc:
        return jsonify(error=f"DAX Cam niedostępna: {exc}"), 502


@app.route("/power-swap")
def page_power_swap():
    return render_template("power_swap.html", active_page="power_swap")


@app.route("/api/system/power-shutdown", methods=["POST"])
def api_system_power_shutdown():
    """Master-only safe shutdown trigger for the Orange Pi power-source swap wizard.

    Records the procedure in MariaDB (`power_swap_runs`) and writes a short-lived flag
    file into the bind-mounted /app/logs directory so a zero-privilege systemd path unit
    on the Orange Pi host cleanly stops power (`shutdown -h now`) without granting the
    container privileged access.
    """
    db = SessionLocal()
    try:
        auth_prof, _, err = _require_master(db)
        if err is not None:
            return err
        actor = f"#{auth_prof.slot_no} {auth_prof.display_name}"
        cpu_temp_before = None
        try:
            st = get_collector_status()
            if st.get("cpu_temp_c") is not None:
                cpu_temp_before = round(float(st["cpu_temp_c"]), 1)
        except Exception:
            cpu_temp_before = None
        nonce = secrets.token_hex(8)
        run_row = PowerSwapRun(
            nonce=nonce,
            actor=actor,
            started_at=utc_now_naive(),
            status="started",
            cpu_temp_before_c=cpu_temp_before,
            notes="Uruchomiono procedurę bezpiecznego wyłączenia Orange Pi.",
        )
        db.add(run_row)
        db.commit()
        run_id = run_row.id
    finally:
        db.close()

    flag_path = BASE_DIR / "logs" / ".power_swap_shutdown_request"
    watcher_marker = BASE_DIR / "logs" / ".power_swap_watcher_active"
    payload = {
        "ts": int(py_time.time()),
        "actor": actor,
        "nonce": nonce,
        "run_id": run_id,
    }
    try:
        flag_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = flag_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(flag_path)
        add_log("POWER_SWAP", f"[{actor}] Run #{run_id}: uruchomiono bezpieczne wyłączenie Orange Pi", "OK", "ok")
        return jsonify(
            ok=True,
            run_id=run_id,
            nonce=nonce,
            host_watcher_installed=watcher_marker.exists(),
            unplug_seconds=120,
            boot_seconds=60,
        )
    except Exception as exc:
        add_log("POWER_SWAP", f"Błąd zapisu żądania shutdown (run #{run_id}): {exc}", "ERROR", "err")
        return jsonify(ok=False, error=str(exc), run_id=run_id), 500


@app.route("/api/system/power-swaps")
def api_system_power_swaps():
    """Return latest persisted power-swap procedure runs from MariaDB."""
    db = SessionLocal()
    try:
        rows = (
            db.query(PowerSwapRun)
            .order_by(PowerSwapRun.started_at.desc(), PowerSwapRun.id.desc())
            .limit(20)
            .all()
        )
        return jsonify(runs=[r.to_dict() for r in rows])
    finally:
        db.close()


@app.route("/api/system/power-swaps/<int:run_id>/complete", methods=["POST"])
def api_system_power_swap_complete(run_id):
    """Update status/notes of a power_swap_runs row (Master session or matching run nonce)."""
    body = request.get_json(silent=True) or {}
    req_status = str(body.get("status") or "").strip().lower()
    if req_status not in ("started", "success", "failed", "note"):
        return jsonify(ok=False, error="Nieprawidłowy status (dozwolone: success, failed, note)."), 400
    provided_nonce = str(body.get("nonce") or "").strip()
    notes_in = str(body.get("notes") or "").strip()[:1000]
    shutdown_confirmed = bool(body.get("shutdown_confirmed"))
    boot_seconds_raw = body.get("boot_seconds")
    cpu_after_raw = body.get("cpu_temp_after_c")

    db = SessionLocal()
    try:
        row = db.query(PowerSwapRun).filter(PowerSwapRun.id == run_id).first()
        if not row:
            return jsonify(ok=False, error="Nie znaleziono procedury o tym ID."), 404
        auth_prof, _ = _get_auth_profiles(db)
        is_master = bool(auth_prof and auth_prof.is_master)
        nonce_ok = bool(provided_nonce) and secrets.compare_digest(row.nonce or "", provided_nonce)
        if not (is_master or nonce_ok):
            return jsonify(
                ok=False,
                error="Wymagane logowanie Master (#1) lub zgodny token uruchomionej procedury.",
                login_required=not bool(auth_prof),
            ), 401

        now = utc_now_naive()
        if shutdown_confirmed and row.shutdown_at is None:
            row.shutdown_at = now
        if req_status == "success":
            row.status = "success"
            if row.recovered_at is None:
                row.recovered_at = now
            if cpu_after_raw is not None:
                try:
                    row.cpu_temp_after_c = round(float(cpu_after_raw), 1)
                except Exception:
                    pass
            elif row.cpu_temp_after_c is None:
                try:
                    st = get_collector_status()
                    if st.get("cpu_temp_c") is not None:
                        row.cpu_temp_after_c = round(float(st["cpu_temp_c"]), 1)
                except Exception:
                    pass
        elif req_status == "failed":
            row.status = "failed"
        elif req_status == "note":
            if not row.status:
                row.status = "note"
        if boot_seconds_raw is not None:
            try:
                bs = int(boot_seconds_raw)
                if 0 <= bs <= 36000:
                    row.boot_seconds = bs
            except Exception:
                pass
        if notes_in:
            row.notes = notes_in
        db.commit()
        db.refresh(row)
        actor = f"#{auth_prof.slot_no} {auth_prof.display_name}" if auth_prof else "browser-nonce"
        tone = "ok" if row.status == "success" else ("err" if row.status == "failed" else "neutral")
        add_log("POWER_SWAP", f"[{actor}] Run #{row.id} → {row.status}" + (f": {notes_in[:120]}" if notes_in else ""), "OK" if tone != "err" else "WARN", tone)
        return jsonify(ok=True, run=row.to_dict())
    finally:
        db.close()


if __name__ == "__main__":
    import signal as _signal
    _ensure_safe_stdio()
    init_database(seed_defaults=True)
    detect_power_loss_on_startup()

    def _on_clean_stop(signum, _frame):
        try:
            mark_clean_power_shutdown(reason=f"signal-{signum}")
        finally:
            raise SystemExit(0)

    for _sig in (getattr(_signal, "SIGTERM", None), getattr(_signal, "SIGINT", None)):
        if _sig is not None:
            try:
                _signal.signal(_sig, _on_clean_stop)
            except Exception:
                pass

    start_background_collector()
    try:
        from waitress import serve
        print(f"Stock Market Tracker listening on http://{FLASK_HOST}:{FLASK_PORT} (waitress WSGI)")
        serve(app, host=FLASK_HOST, port=FLASK_PORT, threads=8)
    except ImportError:
        app.run(host=FLASK_HOST, port=FLASK_PORT, debug=False, use_reloader=False)
