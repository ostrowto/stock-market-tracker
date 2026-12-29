import csv
import io
import sys
import threading
from collections import defaultdict
from datetime import datetime, timezone

from flask import Flask, Response, jsonify, redirect, render_template, request
from sqlalchemy import func

from analytics import (
    build_instrument_summary,
    compute_hourly_pattern,
    compute_knowledge_base_stats,
    compute_window_stats,
)
from collector import (
    add_log,
    collector_loop,
    get_collector_status,
    ingest_quotes_from_phone,
    invalidate_backfill,
    trigger_immediate_refresh,
)
from config import (
    BASE_DIR,
    DEFAULT_ROLLING_WINDOWS,
    FLASK_HOST,
    FLASK_PORT,
    INGEST_TOKEN,
    TIMEFRAMES,
    WINDOW_SIZE,
    resolve_market_profile,
    to_iso_utc,
    to_warsaw,
    utc_now_naive,
)
from market_data import (
    fetch_benchmark_index,
    parse_instrument_url,
    preview_instrument,
    search_yahoo,
)
from models import Candle, Instrument, Log, SessionLocal, init_database
from time_reference import get_google_reference

app = Flask(__name__)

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


@app.route("/compare")
def compare_page():
    return render_template("compare.html", active_page="compare")


@app.route("/sources")
def sources_page():
    db = SessionLocal()
    try:
        instruments = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.name.asc()).all()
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
        return render_template("sources.html", instruments=rows, active_page="sources")
    finally:
        db.close()


# ---------------------------------------------------------------------------
# JSON APIs
# ---------------------------------------------------------------------------

@app.route("/api/status")
def api_status():
    return jsonify(get_collector_status())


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


@app.route("/api/overview")
def api_overview():
    mode = request.args.get("mode", "session").lower()
    if mode not in ("session", "rolling"):
        mode = "session"
    window_size = min(max(request.args.get("window", WINDOW_SIZE, type=int), 5), 240)
    db = SessionLocal()
    try:
        instruments = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.name.asc()).all()
        rows = []
        for inst in instruments:
            candles_by_tf = _load_candles_by_tf(db, inst.id, max_rows=1000)
            rows.append(build_instrument_summary(inst, candles_by_tf, window_size=window_size, mode=mode))

        # Shared benchmark strip (1 cached request per index!)
        benchmarks = {
            "^IXIC": fetch_benchmark_index("^IXIC", "NASDAQ"),
            "^GSPC": fetch_benchmark_index("^GSPC", "S&P 500"),
            "^GDAXI": fetch_benchmark_index("^GDAXI", "DAX"),
        }
        return jsonify({
            "collector": get_collector_status(),
            "mode": mode,
            "window_size": window_size,
            "benchmarks": benchmarks,
            "items": rows,
        })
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
        rows = db.query(Instrument).filter(Instrument.active == 1).order_by(Instrument.name.asc()).all()
        return jsonify([r.to_dict() for r in rows])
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
        inst = db.query(Instrument).filter(Instrument.id == instrument_id, Instrument.active == 1).first()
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
            "report": active_rep,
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
    db = SessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.id == instrument_id, Instrument.active == 1).first()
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
            **compute_hourly_pattern(rows, days=days),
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
            Instrument.active == 1,
        ).first()
        if dup:
            return jsonify(error="Ten instrument z tego źródła jest już na liście."), 409

        now = utc_now_naive()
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
            created_at=now,
            updated_at=now,
        )
        db.add(inst)
        db.commit()
        add_log("Sources", f"Dodano {inst.name} ({inst.symbol})", "OK")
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
        inst = db.query(Instrument).filter(Instrument.id == instrument_id, Instrument.active == 1).first()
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
        invalidate_backfill(inst.id)
        trigger_immediate_refresh()
        add_log("Sources", f"Zaktualizowano {inst.name} ({inst.symbol})", "OK")
        return jsonify(status="updated", instrument=inst.to_dict())
    finally:
        db.close()


@app.route("/api/instruments/<int:instrument_id>", methods=["DELETE"])
def api_delete_instrument(instrument_id):
    purge = request.args.get("purge", "").lower() in ("1", "true", "yes")
    db = SessionLocal()
    try:
        inst = db.query(Instrument).filter(Instrument.id == instrument_id).first()
        if not inst:
            return jsonify(error="Instrument nie istnieje."), 404
        inst.active = 0
        inst.deleted_at = utc_now_naive()
        inst.updated_at = utc_now_naive()
        purged = 0
        if purge:
            purged = db.query(Candle).filter(Candle.instrument_id == instrument_id).delete(synchronize_session=False)
        db.commit()
        add_log("Sources", f"Usunięto {inst.name} (usunięte świece: {purged})", "OK")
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


def start_background_collector():
    t = threading.Thread(target=collector_loop, name="stock-collector", daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    _ensure_safe_stdio()
    init_database(seed_defaults=True)
    start_background_collector()
    try:
        from waitress import serve
        print(f"Stock Market Tracker listening on http://{FLASK_HOST}:{FLASK_PORT} (waitress WSGI)")
        serve(app, host=FLASK_HOST, port=FLASK_PORT, threads=8)
    except ImportError:
        app.run(host=FLASK_HOST, port=FLASK_PORT, debug=False, use_reloader=False)
