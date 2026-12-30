"""
Isolated, read-only bridge between MariaDB candles and the native C++20
candlestick pattern preview binary (`cpp/pattern_monitor.exe`).

Design guarantees (v6.6):
- Strictly read-only: zero DB writes, zero background collector overhead.
- Safe subprocess timeout (1.5s) + graceful Python fallback if binary is absent.
- Thread-safe 60s in-memory cache keyed by (instrument_id, timeframe, last_bar_ts).
- Conceptual inspiration (MIT):
  * https://github.com/przemyslawbak/OHLC_Candlestick_Patterns
  * https://github.com/RauchenwaldC/motivewave-candlestick-pattern-study
"""

import json
import subprocess
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BIN_CANDIDATES = (
    BASE_DIR / "cpp" / "pattern_monitor.exe",
    BASE_DIR / "cpp" / "pattern_monitor",
)

_CACHE_TTL_SEC = 60
_SUBPROCESS_TIMEOUT_SEC = 1.5
_cache_lock = threading.Lock()
_cache = {}  # (instrument_id, tf, last_ts_iso) -> (epoch, dict)

PATTERN_META = {
    "THREE_WHITE_SOLDIERS": ("Three White Soldiers", "Trzej biali żołnierze", "Drei weiße Soldaten", "continuation", "Three consecutive strong bullish candles closing progressively higher."),
    "THREE_BLACK_CROWS": ("Three Black Crows", "Trzy czarne kruki", "Drei schwarze Krähen", "continuation", "Three consecutive strong bearish candles closing progressively lower."),
    "MORNING_STAR": ("Morning Star", "Gwiazda poranna", "Morgenstern", "reversal", "Three-bar bullish reversal: bearish bar, small indecision body, strong bullish bar."),
    "EVENING_STAR": ("Evening Star", "Gwiazda wieczorna", "Abendstern", "reversal", "Three-bar bearish reversal: bullish bar, small indecision body, strong bearish bar."),
    "BULLISH_ENGULFING": ("Bullish Engulfing", "Objęcie hossy", "Bullish Engulfing", "reversal", "Bullish body fully engulfs the previous bearish candle body."),
    "BEARISH_ENGULFING": ("Bearish Engulfing", "Objęcie bessy", "Bearish Engulfing", "reversal", "Bearish body fully engulfs the previous bullish candle body."),
    "PIERCING_LINE": ("Piercing Line", "Formacja przenikania", "Piercing Line", "reversal", "Bullish bar closes above the midpoint of the prior bearish body."),
    "DARK_CLOUD_COVER": ("Dark Cloud Cover", "Zasłona ciemnej chmury", "Dark Cloud Cover", "reversal", "Bearish bar closes below the midpoint of the prior bullish body."),
    "BULLISH_HARAMI": ("Bullish Harami", "Harami wzrostowe", "Bullish Harami", "reversal", "Small bullish candle contained inside the prior bearish body."),
    "BEARISH_HARAMI": ("Bearish Harami", "Harami spadkowe", "Bearish Harami", "reversal", "Small bearish candle contained inside the prior bullish body."),
    "DRAGONFLY_DOJI": ("Dragonfly Doji", "Doji ważka", "Libellen-Doji", "reversal", "Tiny body near the top with long lower shadow indicating buyer defense."),
    "GRAVESTONE_DOJI": ("Gravestone Doji", "Doji nagrobek", "Grabstein-Doji", "reversal", "Tiny body near the bottom with long upper shadow indicating seller rejection."),
    "LONG_LEGGED_DOJI": ("Long-Legged Doji", "Doji długonogie", "Langbeiniges Doji", "indecision", "Tiny body with long upper and lower shadows — high indecision."),
    "DOJI": ("Doji", "Doji", "Doji", "indecision", "Open and close nearly equal — balance between buyers and sellers."),
    "BULLISH_MARUBOZU": ("Bullish Marubozu", "Marubozu wzrostowe", "Bullish Marubozu", "continuation", "Strong bullish body (≥90% of range) with minimal wicks."),
    "BEARISH_MARUBOZU": ("Bearish Marubozu", "Marubozu spadkowe", "Bearish Marubozu", "continuation", "Strong bearish body (≥90% of range) with minimal wicks."),
    "HAMMER": ("Hammer", "Młot", "Hammer", "reversal", "Small body near high with lower shadow >2× body (best after a decline)."),
    "HANGING_MAN": ("Hanging Man", "Wisielec", "Hanging Man", "reversal", "Hammer-like shape appearing after an uptrend — potential exhaustion."),
    "INVERTED_HAMMER": ("Inverted Hammer", "Odwrócony młot", "Umgekehrter Hammer", "reversal", "Small body near low with long upper shadow after a decline."),
    "SHOOTING_STAR": ("Shooting Star", "Spadająca gwiazda", "Sternschnuppe", "reversal", "Small body near low with long upper shadow after an uptrend."),
    "SPINNING_TOP": ("Spinning Top", "Szpulka", "Kreisel", "indecision", "Small body with balanced upper and lower shadows — tug-of-war."),
}


def _find_native_binary():
    for path in BIN_CANDIDATES:
        if path.exists() and path.is_file():
            return path
    return None


def _ema_series(vals, period):
    if not vals:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(alpha * v + (1.0 - alpha) * out[-1])
    return out


def _trend_at(ema20, ema50, idx):
    if idx < 15 or ema50[idx] <= 1e-12:
        return 0
    spread = (ema20[idx] - ema50[idx]) / ema50[idx] * 100.0
    return 1 if spread > 0.05 else (-1 if spread < -0.05 else 0)


def _python_fallback(bars):
    t0 = time.perf_counter()
    bars = bars[-1200:]
    n = len(bars)
    if n < 5:
        return {"available": False, "engine": "python-fallback", "version": "v6.6", "reason": "insufficient_bars", "bars": n}

    o = [b[0] for b in bars]
    h = [b[1] for b in bars]
    l = [b[2] for b in bars]
    c = [b[3] for b in bars]
    ema20 = _ema_series(c, 20)
    ema50 = _ema_series(c, 50)
    cur_t = _trend_at(ema20, ema50, n - 1)
    trend_str = "UP" if cur_t > 0 else ("DOWN" if cur_t < 0 else "NEUTRAL")

    def match_t(pdir, is_rev, pt):
        if pdir == 0:
            return True
        if pt == 0:
            return False
        return (pt == -pdir) if is_rev else (pt == pdir)

    hits = []
    for i in range(n - 1, max(-1, n - 81), -1):
        rng = max(0.0, h[i] - l[i])
        if rng <= 1e-12:
            continue
        bdy = abs(c[i] - o[i])
        br = bdy / rng
        up_w = max(0.0, h[i] - max(o[i], c[i]))
        lo_w = max(0.0, min(o[i], c[i]) - l[i])
        pt = _trend_at(ema20, ema50, max(0, i - 1))

        found = None
        if i >= 2:
            a, b, d = i - 2, i - 1, i
            ra, rb = max(0.0, h[a] - l[a]), max(0.0, h[b] - l[b])
            ba, bb = abs(c[a] - o[a]), abs(c[b] - o[b])
            if ra > 1e-12 and rb > 1e-12:
                if c[a] > o[a] and c[b] > o[b] and c[d] > o[d] and c[b] > c[a] and c[d] > c[b] and ba > 0.5 * ra and bb > 0.5 * rb and bdy > 0.5 * rng:
                    found = ("THREE_WHITE_SOLDIERS", 1, 3, False)
                elif c[a] < o[a] and c[b] < o[b] and c[d] < o[d] and c[b] < c[a] and c[d] < c[b] and ba > 0.5 * ra and bb > 0.5 * rb and bdy > 0.5 * rng:
                    found = ("THREE_BLACK_CROWS", -1, 3, False)
                elif c[a] < o[a] and ba > 0.5 * ra and bb < 0.30 * rb and c[d] > o[d] and c[d] > (o[a] + c[a]) * 0.5:
                    found = ("MORNING_STAR", 1, 3, True)
                elif c[a] > o[a] and ba > 0.5 * ra and bb < 0.30 * rb and c[d] < o[d] and c[d] < (o[a] + c[a]) * 0.5:
                    found = ("EVENING_STAR", -1, 3, True)
        if not found and i >= 1:
            p = i - 1
            rp = max(0.0, h[p] - l[p])
            bp = abs(c[p] - o[p])
            mid_p = (o[p] + c[p]) * 0.5
            if rp > 1e-12 and bp > 1e-12:
                if c[p] < o[p] and c[i] > o[i] and c[i] > o[p] and o[i] < c[p]:
                    found = ("BULLISH_ENGULFING", 1, 2, True)
                elif c[p] > o[p] and c[i] < o[i] and c[i] < o[p] and o[i] > c[p]:
                    found = ("BEARISH_ENGULFING", -1, 2, True)
                elif c[p] < o[p] and c[i] > o[i] and o[i] <= c[p] and c[i] > mid_p and c[i] < o[p]:
                    found = ("PIERCING_LINE", 1, 2, True)
                elif c[p] > o[p] and c[i] < o[i] and o[i] >= c[p] and c[i] < mid_p and c[i] > o[p]:
                    found = ("DARK_CLOUD_COVER", -1, 2, True)
                elif c[p] < o[p] and c[i] > o[i] and o[i] > c[p] and c[i] < o[p] and bdy < 0.7 * bp:
                    found = ("BULLISH_HARAMI", 1, 2, True)
                elif c[p] > o[p] and c[i] < o[i] and o[i] < c[p] and c[i] > o[p] and bdy < 0.7 * bp:
                    found = ("BEARISH_HARAMI", -1, 2, True)
        if not found:
            if br < 0.10:
                if lo_w > 0.65 * rng:
                    found = ("DRAGONFLY_DOJI", 1, 1, True)
                elif up_w > 0.65 * rng:
                    found = ("GRAVESTONE_DOJI", -1, 1, True)
                elif up_w > 0.30 * rng and lo_w > 0.30 * rng:
                    found = ("LONG_LEGGED_DOJI", 0, 1, False)
                else:
                    found = ("DOJI", 0, 1, False)
            elif br >= 0.90:
                found = ("BULLISH_MARUBOZU", 1, 1, False) if c[i] > o[i] else ("BEARISH_MARUBOZU", -1, 1, False)
            elif bdy > 1e-12 and lo_w > 2.0 * bdy and up_w < 0.35 * bdy:
                found = ("HANGING_MAN", -1, 1, True) if pt > 0 else ("HAMMER", 1, 1, True)
            elif bdy > 1e-12 and up_w > 2.0 * bdy and lo_w < 0.35 * bdy:
                found = ("INVERTED_HAMMER", 1, 1, True) if pt < 0 else ("SHOOTING_STAR", -1, 1, True)
            elif br < 0.30 and up_w > 0.25 * rng and lo_w > 0.25 * rng:
                found = ("SPINNING_TOP", 0, 1, False)

        if found:
            name, pdir, pb, rev = found
            hits.append({
                "idx": i,
                "offset_from_end": (n - 1) - i,
                "name": name,
                "direction": pdir,
                "bars": pb,
                "trend_matched": match_t(pdir, rev, pt),
                "body_ratio": round(br, 3),
            })
            if len(hits) >= 12:
                break

    elapsed_us = int((time.perf_counter() - t0) * 1_000_000)
    return {
        "available": True,
        "engine": "python-fallback",
        "version": "v6.6",
        "bars": n,
        "catalog_size": 21,
        "trend": trend_str,
        "ema20": round(ema20[-1], 4),
        "ema50": round(ema50[-1], 4),
        "elapsed_us": elapsed_us,
        "hits": hits,
    }


def _enrich_hits(result, candle_meta):
    """Attach timestamps, candle_uid, and localized labels to each detected hit."""
    enriched = []
    n_meta = len(candle_meta)
    for h in result.get("hits") or []:
        idx = int(h.get("idx", -1))
        meta = candle_meta[idx] if 0 <= idx < n_meta else {}
        code = h.get("name", "")
        en, pl, de, kind, desc = PATTERN_META.get(code, (code, code, code, "other", ""))
        enriched.append({
            **h,
            "label_en": en,
            "label_pl": pl,
            "label_de": de,
            "kind": kind,
            "description": desc,
            "bucket_start": meta.get("bucket_start"),
            "candle_uid": meta.get("candle_uid"),
            "close": meta.get("close"),
        })
    result["hits"] = enriched
    return result


def scan_patterns_preview(instrument_id, timeframe, rows):
    """
    Run read-only candlestick pattern preview on chronological Candle ORM rows.
    Safe against timeouts, missing binaries, and cache thrashing.
    """
    if not rows or len(rows) < 5:
        return {
            "available": False,
            "engine": "none",
            "version": "v6.6",
            "timeframe": timeframe,
            "reason": "insufficient_bars",
            "bars": len(rows) if rows else 0,
            "hits": [],
        }

    tail_rows = rows[-1200:]
    last_ts = tail_rows[-1].bucket_start.isoformat() if tail_rows[-1].bucket_start else ""
    cache_key = (int(instrument_id), str(timeframe), last_ts, len(tail_rows))
    now = time.time()
    with _cache_lock:
        cached = _cache.get(cache_key)
        if cached and (now - cached[0]) < _CACHE_TTL_SEC:
            return cached[1]

    bars = []
    meta = []
    csv_lines = ["open,high,low,close,volume"]
    for r in tail_rows:
        o = float(r.open if r.open is not None else r.close)
        h = float(r.high if r.high is not None else max(o, r.close))
        l = float(r.low if r.low is not None else min(o, r.close))
        c = float(r.close)
        v = float(r.volume or 0.0)
        bars.append((o, h, l, c, v))
        meta.append({
            "bucket_start": (r.bucket_start.isoformat(timespec="seconds") + "Z") if r.bucket_start else None,
            "candle_uid": r.candle_uid,
            "close": c,
        })
        csv_lines.append(f"{o:.6f},{h:.6f},{l:.6f},{c:.6f},{v:.2f}")

    result = None
    native_bin = _find_native_binary()
    if native_bin is not None:
        try:
            proc = subprocess.run(
                [str(native_bin)],
                input="\n".join(csv_lines) + "\n",
                text=True,
                capture_output=True,
                timeout=_SUBPROCESS_TIMEOUT_SEC,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parsed = json.loads(proc.stdout.strip().splitlines()[-1])
                if isinstance(parsed, dict) and parsed.get("available"):
                    result = parsed
        except Exception:
            result = None

    if result is None:
        result = _python_fallback(bars)

    result["timeframe"] = timeframe
    result["noise_warning"] = (timeframe == "1m")
    result = _enrich_hits(result, meta)

    with _cache_lock:
        # Keep cache bounded
        if len(_cache) > 256:
            _cache.clear()
        _cache[cache_key] = (now, result)
    return result
