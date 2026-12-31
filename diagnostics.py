import json
import os
import shutil
import urllib.request
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from config import BASE_DIR, COLLECTOR_NODE, ORANGE_PI_URL, STORAGE_REPORT_PATH, to_iso_utc, to_warsaw, utc_now_naive
from models import DiagnosticRun, SessionLocal


def _fetch_json(url, timeout=4):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get_host_ram_and_uptime():
    ram_used_mb = None
    ram_total_mb = None
    uptime_hours = None
    try:
        if os.path.exists("/proc/meminfo"):
            info = {}
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    parts = line.split(":")
                    if len(parts) == 2:
                        info[parts[0].strip()] = int(parts[1].strip().split()[0])
            tot = info.get("MemTotal")
            avail = info.get("MemAvailable") or info.get("MemFree")
            if tot and avail is not None:
                ram_total_mb = round(tot / 1024.0, 1)
                ram_used_mb = round((tot - avail) / 1024.0, 1)
    except Exception:
        pass
    try:
        if os.path.exists("/proc/uptime"):
            with open("/proc/uptime", encoding="utf-8") as f:
                uptime_hours = round(float(f.read().split()[0]) / 3600.0, 2)
    except Exception:
        pass
    return ram_used_mb, ram_total_mb, uptime_hours


def _scan_backup_dir(path):
    if not path or not os.path.isdir(path):
        return None
    try:
        files = sorted(
            [f for f in os.listdir(path) if f.endswith((".sql.gz", ".sql", ".gz"))],
            reverse=True,
        )
        total_b = 0
        latest = None
        for idx, fn in enumerate(files):
            fp = os.path.join(path, fn)
            st = os.stat(fp)
            total_b += st.st_size
            if idx == 0:
                latest = {
                    "name": fn,
                    "size_mb": round(st.st_size / 1048576.0, 2),
                    "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
                }
        return {
            "path": path,
            "count": len(files),
            "total_mb": round(total_b / 1048576.0, 2),
            "latest": latest,
        }
    except Exception as exc:
        return {"path": path, "error": str(exc)}


def _compute_diff(prev_snap, cur_snap):
    if not isinstance(prev_snap, dict) or not prev_snap:
        return {"has_previous": False, "notes": ["Pierwsze uruchomienie diagnostyki (punkt bazowy zapisany)."]}
    prev_db = prev_snap.get("db") or {}
    cur_db = cur_snap.get("db") or {}
    prev_inst = prev_snap.get("instruments") or {}
    cur_inst = cur_snap.get("instruments") or {}
    prev_mine = set(prev_inst.get("mine_symbols") or [])
    cur_mine = set(cur_inst.get("mine_symbols") or [])
    prev_btc = prev_snap.get("btc") or {}
    cur_btc = cur_snap.get("btc") or {}
    prev_syno = prev_snap.get("synology") or {}
    cur_syno = cur_snap.get("synology") or {}

    candles_delta = int(cur_db.get("total_candles") or 0) - int(prev_db.get("total_candles") or 0)
    db_mb_delta = round(float(cur_db.get("size_mb") or 0) - float(prev_db.get("size_mb") or 0), 2)
    added_mine = sorted(cur_mine - prev_mine)
    removed_mine = sorted(prev_mine - cur_mine)
    btc_delta = int(cur_btc.get("count_1m") or 0) - int(prev_btc.get("count_1m") or 0)
    prev_err_cnt = int((prev_snap.get("incidents") or {}).get("total_errors_24h") or 0)
    cur_err_cnt = int((cur_snap.get("incidents") or {}).get("total_errors_24h") or 0)

    notes = []
    if candles_delta >= 0:
        notes.append(f"+{candles_delta:,} nowych świec od ostatniego testu ({db_mb_delta:+.2f} MB).".replace(",", " "))
    else:
        notes.append(f"{candles_delta:,} świec (uruchomiono retencję lub czyszczenie).".replace(",", " "))
    if added_mine:
        notes.append("Dodane do 'Twoje spółki': " + ", ".join(added_mine))
    if removed_mine:
        notes.append("Ukryte z 'Twoje spółki': " + ", ".join(removed_mine))
    if btc_delta > 0:
        notes.append(f"BTC-USD (1m): +{btc_delta} nowych świec.")
    if cur_syno.get("hourly_file") and cur_syno.get("hourly_file") != prev_syno.get("hourly_file"):
        notes.append(f"Nowa kopia na Synology: {cur_syno.get('hourly_file')} ({cur_syno.get('size_mb')} MB).")
    if cur_err_cnt != prev_err_cnt:
        notes.append(f"Błędy (24h): {prev_err_cnt} → {cur_err_cnt} ({cur_err_cnt - prev_err_cnt:+d}).")
    prev_con = prev_snap.get("consistency") or {}
    cur_con = cur_snap.get("consistency") or {}
    prev_out = int((prev_con.get("power") or {}).get("outages_24h") or 0)
    cur_out = int((cur_con.get("power") or {}).get("outages_24h") or 0)
    if cur_out != prev_out:
        notes.append(f"Awarie zasilania (24h): {prev_out} → {cur_out}.")
    prev_empty = len(prev_con.get("empty_visible_tiles") or [])
    cur_empty = len(cur_con.get("empty_visible_tiles") or [])
    if cur_empty != prev_empty:
        notes.append(f"Puste kafelki na /home: {prev_empty} → {cur_empty}.")

    return {
        "has_previous": True,
        "previous_ran_at": prev_snap.get("ran_at"),
        "candles_delta": candles_delta,
        "db_mb_delta": db_mb_delta,
        "added_mine": added_mine,
        "removed_mine": removed_mine,
        "btc_1m_delta": btc_delta,
        "errors_24h_delta": cur_err_cnt - prev_err_cnt,
        "notes": notes,
    }


def _serialize_run(row):
    try:
        snap = json.loads(row.snapshot_json or "{}")
    except Exception:
        snap = {}
    try:
        diff = json.loads(row.diff_json or "{}")
    except Exception:
        diff = {}
    return {
        "id": row.id,
        "ran_at": to_iso_utc(row.ran_at),
        "trigger_type": row.trigger_type,
        "node": row.node,
        "overall_status": row.overall_status,
        "summary_text": row.summary_text or "",
        "snapshot": snap,
        "diff": diff,
    }


def _parse_iso_utc_naive(val):
    if not val:
        return None
    try:
        s = str(val).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except Exception:
        return None


def _check_consistency(db, now_utc, since_24h, total_inst_count, phones):
    """Cross-state and candle integrity checks (OHLC, 24/7 1m gaps, rollups, empty tiles, power outages, phone drift)."""
    # A. OHLC integrity (last 24h) — allow tiny 32-bit SQL FLOAT rounding epsilon
    ohlc_anomalies = 0
    ohlc_samples = []
    try:
        ohlc_cond = (
            "bucket_start >= :s AND ("
            "close IS NULL OR close <= 0 "
            "OR (open IS NOT NULL AND open <= 0) "
            "OR (high IS NOT NULL AND ("
            "(open IS NOT NULL AND high < open - GREATEST(0.0002, ABS(open) * 0.000001)) "
            "OR (close IS NOT NULL AND high < close - GREATEST(0.0002, ABS(close) * 0.000001))"
            ")) "
            "OR (low IS NOT NULL AND ("
            "(open IS NOT NULL AND low > open + GREATEST(0.0002, ABS(open) * 0.000001)) "
            "OR (close IS NOT NULL AND low > close + GREATEST(0.0002, ABS(close) * 0.000001))"
            ")) "
            "OR (high IS NOT NULL AND low IS NOT NULL AND high < low - GREATEST(0.0002, ABS(low) * 0.000001)) "
            "OR (volume IS NOT NULL AND volume < 0)"
            ")"
        )
        ohlc_anomalies = int(
            db.execute(text(f"SELECT COUNT(*) FROM candles WHERE {ohlc_cond}"), {"s": since_24h}).scalar() or 0
        )
        if ohlc_anomalies > 0:
            rows = db.execute(
                text(
                    f"SELECT symbol, timeframe, bucket_start, open, high, low, close, volume "
                    f"FROM candles WHERE {ohlc_cond} ORDER BY bucket_start DESC LIMIT 5"
                ),
                {"s": since_24h},
            ).fetchall()
            for r in rows:
                ohlc_samples.append({
                    "symbol": r[0],
                    "timeframe": r[1],
                    "bucket_start": to_iso_utc(r[2]) if r[2] else None,
                    "open": r[3],
                    "high": r[4],
                    "low": r[5],
                    "close": r[6],
                    "volume": r[7],
                })
    except Exception as exc:
        ohlc_samples = [{"error": str(exc)}]

    # B. 1m candle gaps on active 24/7 crypto instruments (last 24h)
    crypto_syms = ("BTC-USD", "ETH-USD", "SOL-USD")
    gap_count = 0
    max_gap_min = 0
    gaps_list = []
    checked_crypto = set()
    try:
        c_rows = db.execute(
            text(
                "SELECT symbol, bucket_start FROM candles "
                "WHERE timeframe = '1m' AND symbol IN ('BTC-USD', 'ETH-USD', 'SOL-USD') "
                "AND bucket_start >= :s ORDER BY symbol ASC, bucket_start ASC"
            ),
            {"s": since_24h},
        ).fetchall()
        prev_sym = None
        prev_dt = None
        for sym, bdt in c_rows:
            checked_crypto.add(sym)
            if sym == prev_sym and prev_dt is not None and bdt is not None:
                delta_sec = (bdt - prev_dt).total_seconds()
                if delta_sec > 120:
                    gap_min = round(delta_sec / 60.0, 1)
                    gap_count += 1
                    if gap_min > max_gap_min:
                        max_gap_min = gap_min
                    gaps_list.append({
                        "symbol": sym,
                        "from_at": to_iso_utc(prev_dt),
                        "to_at": to_iso_utc(bdt),
                        "from_pl": to_warsaw(prev_dt).strftime("%H:%M"),
                        "to_pl": to_warsaw(bdt).strftime("%H:%M"),
                        "gap_min": gap_min,
                    })
            prev_sym = sym
            prev_dt = bdt
        gaps_list.sort(key=lambda g: g["gap_min"], reverse=True)
    except Exception:
        pass

    # C. Rollup freshness (1m vs 5m / 15m / 1h for BTC-USD)
    rollup_ok = True
    rollup_lags_min = {}
    rollup_stale = []
    try:
        tf_rows = db.execute(
            text("SELECT timeframe, MAX(bucket_start) FROM candles WHERE symbol = 'BTC-USD' GROUP BY timeframe")
        ).fetchall()
        tf_latest = {r[0]: r[1] for r in tf_rows if r[1] is not None}
        latest_1m = tf_latest.get("1m")
        if latest_1m is not None:
            for tf, max_lag_sec in (("5m", 600), ("15m", 1800), ("1h", 7200)):
                t_dt = tf_latest.get(tf)
                if t_dt is None:
                    rollup_lags_min[tf] = None
                    rollup_ok = False
                    rollup_stale.append(f"{tf}: brak")
                else:
                    lag_sec = max(0, int((latest_1m - t_dt).total_seconds()))
                    rollup_lags_min[tf] = round(lag_sec / 60.0, 1)
                    if lag_sec > max_lag_sec:
                        rollup_ok = False
                        rollup_stale.append(f"{tf}: opóźnienie {round(lag_sec / 60.0, 1)} min")
    except Exception:
        pass

    # D. Empty visible tiles (active + main_view=1 + zero candles)
    empty_visible_tiles = []
    try:
        empty_rows = db.execute(
            text(
                "SELECT i.symbol FROM instruments i "
                "WHERE i.deleted_at IS NULL AND i.active = 1 AND i.main_view = 1 "
                "AND NOT EXISTS (SELECT 1 FROM candles c WHERE c.instrument_id = i.id LIMIT 1) "
                "ORDER BY i.symbol"
            )
        ).fetchall()
        empty_visible_tiles = [r[0] for r in empty_rows]
    except Exception:
        pass

    # E. Power outages & heartbeat (.power_state.json)
    outages_24h = 0
    outages_total = 0
    last_outage_at = None
    last_outage_boot_seconds = None
    try:
        outages_24h = int(
            db.execute(
                text("SELECT COUNT(*) FROM power_swap_runs WHERE status = 'outage' AND started_at >= :s"),
                {"s": since_24h},
            ).scalar() or 0
        )
        outages_total = int(
            db.execute(text("SELECT COUNT(*) FROM power_swap_runs WHERE status = 'outage'")).scalar() or 0
        )
        last_out = db.execute(
            text(
                "SELECT started_at, boot_seconds FROM power_swap_runs "
                "WHERE status = 'outage' ORDER BY started_at DESC LIMIT 1"
            )
        ).fetchone()
        if last_out:
            last_outage_at = to_iso_utc(last_out[0]) if last_out[0] else None
            last_outage_boot_seconds = int(last_out[1]) if last_out[1] is not None else None
    except Exception:
        pass

    heartbeat_age_sec = None
    heartbeat_ok = None
    ps_path = BASE_DIR / "logs" / ".power_state.json"
    if COLLECTOR_NODE == "orange_pi":
        try:
            if ps_path.exists():
                ps_data = json.loads(ps_path.read_text(encoding="utf-8"))
                hb_dt = _parse_iso_utc_naive(ps_data.get("last_alive_utc"))
                if hb_dt is not None:
                    heartbeat_age_sec = max(0, int((now_utc - hb_dt).total_seconds()))
                    heartbeat_ok = heartbeat_age_sec <= 300
                else:
                    heartbeat_ok = False
            else:
                heartbeat_ok = False
        except Exception:
            heartbeat_ok = False

    # F. Phone vs DB watchlist count drift
    phone_drifts = []
    for p in phones:
        wl = p.get("watchlist_count")
        if wl is not None and int(wl) > 0:
            diff = int(wl) - int(total_inst_count)
            if diff != 0:
                phone_drifts.append({
                    "device_name": p.get("device_name") or "Telefon",
                    "phone_count": int(wl),
                    "db_count": int(total_inst_count),
                    "diff": diff,
                })

    return {
        "ohlc": {
            "anomalies_24h": ohlc_anomalies,
            "samples": ohlc_samples,
        },
        "gaps_1m_crypto": {
            "symbols_checked": sorted(checked_crypto) if checked_crypto else [],
            "count_24h": gap_count,
            "max_gap_min": max_gap_min,
            "top_gaps": gaps_list[:6],
        },
        "rollup": {
            "ok": rollup_ok,
            "lags_min_vs_1m": rollup_lags_min,
            "stale": rollup_stale,
        },
        "empty_visible_tiles": empty_visible_tiles,
        "power": {
            "outages_24h": outages_24h,
            "outages_total": outages_total,
            "last_outage_at": last_outage_at,
            "last_outage_boot_seconds": last_outage_boot_seconds,
            "heartbeat_age_sec": heartbeat_age_sec,
            "heartbeat_ok": heartbeat_ok,
        },
        "phone_drifts": phone_drifts,
    }


def run_health_check(trigger_type="manual", collector_status_fn=None):
    now_utc = utc_now_naive()
    since_24h = now_utc - timedelta(hours=24)
    since_12h = now_utc - timedelta(hours=12)
    db = SessionLocal()
    try:
        # 1. Database metrics
        total_candles = int(db.execute(text("SELECT COUNT(*) FROM candles")).scalar() or 0)
        by_tf_rows = db.execute(
            text("SELECT timeframe, COUNT(*), MAX(bucket_start) FROM candles GROUP BY timeframe ORDER BY timeframe")
        ).fetchall()
        by_tf = {
            r[0]: {"count": int(r[1] or 0), "latest": to_iso_utc(r[2]) if r[2] else None}
            for r in by_tf_rows
        }
        ov = db.execute(
            text(
                "SELECT COUNT(*), COUNT(DISTINCT instrument_id), "
                "SUM(CASE WHEN ingest_origin='stockclockone' THEN 1 ELSE 0 END), "
                "SUM(CASE WHEN ingest_origin='pull' THEN 1 ELSE 0 END) "
                "FROM candles WHERE bucket_start >= :s"
            ),
            {"s": since_12h},
        ).fetchone()
        db_size_mb = float(
            db.execute(
                text(
                    "SELECT ROUND(SUM(data_length + index_length)/1024/1024, 2) "
                    "FROM information_schema.tables WHERE table_schema = DATABASE()"
                )
            ).scalar() or 0.0
        )

        # 2. Instruments & sync
        inst_rows = db.execute(
            text("SELECT symbol, main_view, active FROM instruments WHERE deleted_at IS NULL ORDER BY symbol")
        ).fetchall()
        mine_syms = [r[0] for r in inst_rows if int(r[1] or 0) == 1]
        watched_count = sum(1 for r in inst_rows if int(r[1] or 0) == 0)
        collecting_count = sum(1 for r in inst_rows if int(r[2] or 0) == 1)

        # 3. Bitcoin (BTC-USD) 24/7 check
        btc_1m = db.execute(
            text(
                "SELECT COUNT(*), MAX(bucket_start), SUM(CASE WHEN bucket_start >= :s THEN 1 ELSE 0 END) "
                "FROM candles WHERE symbol='BTC-USD' AND timeframe='1m'"
            ),
            {"s": since_12h},
        ).fetchone()
        btc_latest_row = db.execute(
            text(
                "SELECT bucket_start, close, ingest_origin FROM candles "
                "WHERE symbol='BTC-USD' AND timeframe='1m' ORDER BY bucket_start DESC LIMIT 1"
            )
        ).fetchone()
        btc_age_sec = None
        if btc_latest_row and btc_latest_row[0]:
            btc_age_sec = max(0, int((now_utc - btc_latest_row[0]).total_seconds()))

        # 4. Incidents / Errors (last 24h)
        err_groups = db.execute(
            text(
                "SELECT source, LEFT(description, 120), COUNT(*) FROM logs "
                "WHERE occurred_at >= :s AND UPPER(status) IN ('ERROR','FAIL') "
                "GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 8"
            ),
            {"s": since_24h},
        ).fetchall()
        total_err_24h = int(
            db.execute(
                text("SELECT COUNT(*) FROM logs WHERE occurred_at >= :s AND UPPER(status) IN ('ERROR','FAIL')"),
                {"s": since_24h},
            ).scalar() or 0
        )

        # 5. Live collector, Orange Pi, Phone & Synology status
        col = collector_status_fn() if callable(collector_status_fn) else {}
        remote_opi = None
        if ORANGE_PI_URL and COLLECTOR_NODE != "orange_pi":
            try:
                remote_opi = _fetch_json(f"{ORANGE_PI_URL.rstrip('/')}/api/status", timeout=4)
            except Exception:
                remote_opi = None

        src_opi = remote_opi if remote_opi else col
        syno = (col.get("synology_backup") or {})
        if (not syno.get("ok")) and remote_opi and remote_opi.get("synology_backup"):
            syno = remote_opi["synology_backup"]

        # Local disk & RAM/uptime
        disk_target = STORAGE_REPORT_PATH if os.path.isdir(STORAGE_REPORT_PATH) else os.getcwd()
        disk_free_gb = None
        disk_total_gb = None
        disk_used_pct = None
        try:
            du = shutil.disk_usage(disk_target)
            disk_free_gb = round(du.free / (1024 ** 3), 2)
            disk_total_gb = round(du.total / (1024 ** 3), 2)
            disk_used_pct = round((du.used / du.total) * 100.0, 1) if du.total else None
        except Exception:
            pass
        ram_used_mb, ram_total_mb, uptime_hours = _get_host_ram_and_uptime()

        hourly_dir = os.path.join(STORAGE_REPORT_PATH, "backups", "hourly")
        hourly_scan = _scan_backup_dir(hourly_dir)

        # Combine phones from local & remote Orange Pi (unique by device_id)
        phone_map = {}
        for p in (col.get("connected_phones") or []):
            if isinstance(p, dict) and p.get("device_id"):
                phone_map[p["device_id"]] = p
        if remote_opi:
            for p in (remote_opi.get("connected_phones") or []):
                if isinstance(p, dict) and p.get("device_id") and p["device_id"] not in phone_map:
                    phone_map[p["device_id"]] = p
        phones = list(phone_map.values())

        # Determine warnings/status
        warnings = []
        errors = []
        if total_candles == 0:
            errors.append("Baza świec jest pusta.")
        if btc_age_sec is None:
            warnings.append("Brak świeczek BTC-USD (1m).")
        elif btc_age_sec > 900:
            warnings.append(f"Ostatnia świeczka BTC-USD ma już {btc_age_sec // 60} min.")
        if syno.get("configured") and not syno.get("ok"):
            errors.append(f"Backup Synology DS213j: {syno.get('error') or syno.get('message')}")
        elif syno.get("configured") and int(syno.get("age_seconds") or 0) > 5400:
            warnings.append(f"Ostatnia kopia na Synology ma {int(syno.get('age_seconds') or 0) // 60} min.")
        opi_temp = src_opi.get("cpu_temp_c")
        if opi_temp is not None and float(opi_temp) >= 80.0:
            warnings.append(f"Wysoka temperatura Orange Pi: {opi_temp} °C.")
        for p in phones:
            bt = p.get("battery_temp_c")
            bp = p.get("battery_pct")
            if bt is not None and float(bt) >= 42.0:
                warnings.append(f"Telefon {p.get('device_name')}: wysoka temp. baterii {bt} °C.")
            if bp is not None and int(bp) <= 15 and not p.get("is_charging"):
                warnings.append(f"Telefon {p.get('device_name')}: niska bateria {bp}% (nie ładuje się).")
        if not phones and col.get("active_source") == "phone":
            warnings.append("Aktywne źródło to telefon, ale brak aktywnego połączenia.")
        if disk_free_gb is not None and disk_free_gb < 2.0:
            warnings.append(f"Mało wolnego miejsca na dysku: {disk_free_gb} GB.")
        top_404 = [g for g in err_groups if "404" in str(g[1] or "")]
        if top_404:
            warnings.append(f"Wykryto błędy 404 na symbolach ({len(top_404)} wpisów, np. {top_404[0][1][:40]}).")

        # Inter-state & candle consistency checks
        consistency = _check_consistency(db, now_utc, since_24h, len(inst_rows), phones)
        ohlc_bad = int(consistency["ohlc"]["anomalies_24h"] or 0)
        if ohlc_bad > 0:
            errors.append(f"Anomalie OHLC w świecach (ostatnie 24h): {ohlc_bad}.")
        gaps_info = consistency["gaps_1m_crypto"]
        if gaps_info["max_gap_min"] >= 5:
            top_g = gaps_info["top_gaps"][0]
            warnings.append(
                f"Luki 1m (krypto 24/7, 24h): {gaps_info['count_24h']} "
                f"(największa {gaps_info['max_gap_min']} min, {top_g['symbol']} {top_g['from_pl']}→{top_g['to_pl']})."
            )
        if not consistency["rollup"]["ok"] and consistency["rollup"]["stale"]:
            warnings.append("Opóźniona agregacja BTC-USD: " + ", ".join(consistency["rollup"]["stale"]) + ".")
        if consistency["empty_visible_tiles"]:
            warnings.append(
                f"Puste kafelki na /home (main_view=1, brak świec): {', '.join(consistency['empty_visible_tiles'][:8])}."
            )
        pwr = consistency["power"]
        if pwr["outages_24h"] > 0:
            last_pl = to_warsaw(_parse_iso_utc_naive(pwr["last_outage_at"])).strftime("%d.%m %H:%M") if pwr["last_outage_at"] else "—"
            warnings.append(
                f"Awarie zasilania w ostatnich 24h: {pwr['outages_24h']} (ostatnia: {last_pl} PL)."
            )
        if pwr["heartbeat_ok"] is False:
            age_txt = f"{pwr['heartbeat_age_sec']} s" if pwr["heartbeat_age_sec"] is not None else "brak pliku"
            warnings.append(f"Nieaktualny heartbeat zasilania (.power_state.json: {age_txt}).")
        for dr in consistency["phone_drifts"]:
            warnings.append(
                f"Rozjazd liczby spółek DB vs {dr['device_name']}: DB={dr['db_count']}, tel={dr['phone_count']} ({dr['diff']:+d})."
            )

        overall = "ERROR" if errors else ("WARN" if warnings else "OK")
        sync_info = col.get("last_sync_info") or (remote_opi.get("last_sync_info") if remote_opi else None)

        snap = {
            "ran_at": to_iso_utc(now_utc),
            "node": COLLECTOR_NODE,
            "db": {
                "total_candles": total_candles,
                "size_mb": db_size_mb,
                "by_tf": by_tf,
                "last_12h": {
                    "total": int(ov[0] or 0),
                    "instruments": int(ov[1] or 0),
                    "from_phone": int(ov[2] or 0),
                    "from_api": int(ov[3] or 0),
                },
                "disk_free_gb": disk_free_gb,
                "disk_total_gb": disk_total_gb,
                "disk_used_pct": disk_used_pct,
            },
            "instruments": {
                "total": len(inst_rows),
                "mine_count": len(mine_syms),
                "watched_count": watched_count,
                "collecting_count": collecting_count,
                "mine_symbols": mine_syms,
                "sync_summary": (sync_info or {}).get("summary"),
            },
            "btc": {
                "count_1m": int(btc_1m[0] or 0),
                "last_12h_1m": int(btc_1m[2] or 0),
                "latest_at": to_iso_utc(btc_latest_row[0]) if (btc_latest_row and btc_latest_row[0]) else None,
                "latest_price": float(btc_latest_row[1]) if (btc_latest_row and btc_latest_row[1] is not None) else None,
                "origin": btc_latest_row[2] if btc_latest_row else None,
                "age_seconds": btc_age_sec,
            },
            "synology": {
                "configured": bool(syno.get("configured")),
                "ok": bool(syno.get("ok")),
                "state": syno.get("state"),
                "message": syno.get("message"),
                "hourly_file": syno.get("file"),
                "size_mb": syno.get("size_mb"),
                "last_ok_at": syno.get("last_ok_at"),
                "age_seconds": syno.get("age_seconds"),
                "hourly_dir_stats": hourly_scan,
            },
            "orange_pi": {
                "reachable": bool(remote_opi is not None or COLLECTOR_NODE == "orange_pi"),
                "active_source": src_opi.get("active_source"),
                "energy_mode": src_opi.get("energy_mode"),
                "state": src_opi.get("state"),
                "cpu_temp_c": opi_temp,
                "cycle_count": src_opi.get("cycle_count"),
                "ingest_count": src_opi.get("ingest_count"),
                "ram_used_mb": ram_used_mb if COLLECTOR_NODE == "orange_pi" else None,
                "ram_total_mb": ram_total_mb if COLLECTOR_NODE == "orange_pi" else None,
                "uptime_hours": uptime_hours if COLLECTOR_NODE == "orange_pi" else None,
            },
            "phones": [
                {
                    "device_name": p.get("device_name"),
                    "ip": p.get("ip"),
                    "app_version": p.get("app_version"),
                    "collecting": bool(p.get("collecting")),
                    "watchlist_count": p.get("watchlist_count"),
                    "monitored_count": p.get("monitored_count"),
                    "battery_pct": p.get("battery_pct"),
                    "is_charging": p.get("is_charging"),
                    "power_source": p.get("power_source"),
                    "battery_temp_c": p.get("battery_temp_c"),
                    "last_seen_at": p.get("last_seen_at"),
                }
                for p in phones
            ],
            "incidents": {
                "total_errors_24h": total_err_24h,
                "top_groups": [
                    {"source": g[0], "message": g[1], "count": int(g[2] or 0)}
                    for g in err_groups
                ],
                "warnings": warnings,
                "errors": errors,
            },
            "consistency": consistency,
        }

        prev = db.query(DiagnosticRun).order_by(DiagnosticRun.id.desc()).first()
        prev_snap = None
        if prev:
            try:
                prev_snap = json.loads(prev.snapshot_json or "{}")
            except Exception:
                prev_snap = None
        diff = _compute_diff(prev_snap, snap)

        summary = (
            f"{overall} · {total_candles:,} świec ({db_size_mb:.1f} MB) · "
            f"BTC: {snap['btc']['latest_price'] or '—'} USD · "
            f"Syno: {'OK' if syno.get('ok') else (syno.get('state') or '—')} · "
            f"Tel: {len(phones)} · Err24h: {total_err_24h}"
        ).replace(",", " ")

        row = DiagnosticRun(
            ran_at=now_utc,
            trigger_type=trigger_type,
            node=COLLECTOR_NODE,
            overall_status=overall,
            summary_text=summary[:360],
            snapshot_json=json.dumps(snap, ensure_ascii=False),
            diff_json=json.dumps(diff, ensure_ascii=False),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _serialize_run(row)
    finally:
        db.close()


def get_latest_diagnostic():
    db = SessionLocal()
    try:
        row = db.query(DiagnosticRun).order_by(DiagnosticRun.id.desc()).first()
        return _serialize_run(row) if row else None
    finally:
        db.close()


def get_diagnostic_history(limit=15):
    db = SessionLocal()
    try:
        rows = db.query(DiagnosticRun).order_by(DiagnosticRun.id.desc()).limit(max(1, min(int(limit), 50))).all()
        return [_serialize_run(r) for r in rows]
    finally:
        db.close()


def should_run_auto_daily():
    """True if no auto_daily diagnostic run has been saved yet today (Europe/Warsaw)."""
    db = SessionLocal()
    try:
        today_pl = to_warsaw(utc_now_naive()).date()
        rows = (
            db.query(DiagnosticRun)
            .filter(DiagnosticRun.trigger_type == "auto_daily")
            .order_by(DiagnosticRun.id.desc())
            .limit(5)
            .all()
        )
        for r in rows:
            if to_warsaw(r.ran_at).date() == today_pl:
                return False
        return True
    finally:
        db.close()
