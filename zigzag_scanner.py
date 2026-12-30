"""
Isolated, read-only bridge to the native C++20 ZigZag pivot & Classic / Harmonic
Fibonacci formation engine (`cpp/zigzag_scanner.exe`, v6.11).

Design guarantees:
- Strictly read-only: zero DB writes.
- Hard subprocess timeout (1.5s) + bounded 90s in-memory cache.
- Graceful Python fallback if native binary is missing.
- Conceptual reference (MIT): https://github.com/przemyslawbak/OHLC_Candlestick_Patterns
"""

import json
import subprocess
import sys
import threading
import time
from pathlib import Path

BASE_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
BIN_CANDIDATES = (
    BASE_DIR / "cpp" / "zigzag_scanner.exe",
    BASE_DIR / "cpp" / "zigzag_scanner",
)

_CACHE_TTL_SEC = 90
_SUBPROCESS_TIMEOUT_SEC = 1.5
_cache_lock = threading.Lock()
_cache = {}

# (en, pl, de, description)
FORMATION_META = {
    "DOUBLE_TOP": ("Double Top", "Podwójny szczyt", "Doppeltop", "Two equal swing highs separated by a valley; classic bearish reversal structure."),
    "DOUBLE_BOTTOM": ("Double Bottom", "Podwójne dno", "Doppelboden", "Two equal swing lows separated by a peak; classic bullish reversal structure."),
    "HEAD_AND_SHOULDERS": ("Head & Shoulders", "Głowa z ramionami (RGR)", "Schulter-Kopf-Schulter", "Higher middle peak flanked by matching shoulders and neckline; bearish reversal."),
    "INVERSE_HEAD_AND_SHOULDERS": ("Inverse Head & Shoulders", "Odwrócone RGR", "Inverse SKS", "Lower middle trough flanked by matching shoulders and neckline; bullish reversal."),
    "ASCENDING_TRIANGLE": ("Ascending Triangle", "Trójkąt zwyżkujący", "Aufsteigendes Dreieck", "Flat resistance with rising swing lows; bullish consolidation breakout bias."),
    "DESCENDING_TRIANGLE": ("Descending Triangle", "Trójkąt zniżkujący", "Absteigendes Dreieck", "Flat support with falling swing highs; bearish consolidation breakout bias."),
    "SYMMETRICAL_TRIANGLE": ("Symmetrical Triangle", "Trójkąt symetryczny", "Symmetrisches Dreieck", "Converging lower highs and higher lows; neutral volatility squeeze."),
    "ABCD_BULL": ("Bullish AB=CD", "Pro-wzrostowe AB=CD", "Bullisches AB=CD", "4-pivot harmonic swing where CD mirrors AB after a 0.382–0.886 BC retracement."),
    "ABCD_BEAR": ("Bearish AB=CD", "Pro-spadkowe AB=CD", "Bärisches AB=CD", "4-pivot harmonic swing where CD mirrors AB downward reversal zone."),
    "GARTLEY_BULL": ("Bullish Gartley", "Wzrostowy Gartley", "Bullisches Gartley", "5-pivot XABCD harmonic: AB≈0.618 XA, BC∈[0.382,0.886] AB, AD≈0.786 XA."),
    "GARTLEY_BEAR": ("Bearish Gartley", "Spadkowy Gartley", "Bärisches Gartley", "5-pivot XABCD harmonic bearish completion near 0.786 XA retracement."),
    "BAT_BULL": ("Bullish Bat", "Wzrostowy Nietoperz (Bat)", "Bullisches Bat", "5-pivot XABCD harmonic: AB∈[0.382,0.50] XA, deep AD≈0.886 XA completion."),
    "BAT_BEAR": ("Bearish Bat", "Spadkowy Nietoperz (Bat)", "Bärisches Bat", "5-pivot XABCD harmonic bearish reversal zone near 0.886 XA."),
}


def _find_binary():
    for p in BIN_CANDIDATES:
        if p.is_file():
            return p
    return None


def _python_fallback_pivots(bars, dev_pct=1.5):
    if len(bars) < 3:
        return []
    dev = max(0.1, min(25.0, float(dev_pct))) / 100.0
    hi_i = lo_i = 0
    hi_p, lo_p = bars[0][1], bars[0][2]
    d = 0
    out = []
    for i in range(1, len(bars)):
        h, l = bars[i][1], bars[i][2]
        if d == 0:
            if h > hi_p: hi_p, hi_i = h, i
            if l < lo_p: lo_p, lo_i = l, i
            if lo_p > 0 and (h - lo_p) / lo_p >= dev and i > lo_i:
                out.append({"idx": lo_i, "price": lo_p, "kind": "L"})
                d, hi_i, hi_p = 1, i, h
            elif hi_p > 0 and (hi_p - l) / hi_p >= dev and i > hi_i:
                out.append({"idx": hi_i, "price": hi_p, "kind": "H"})
                d, lo_i, lo_p = -1, i, l
        elif d == 1:
            if h >= hi_p: hi_p, hi_i = h, i
            elif hi_p > 0 and (hi_p - l) / hi_p >= dev:
                out.append({"idx": hi_i, "price": hi_p, "kind": "H"})
                d, lo_i, lo_p = -1, i, l
        else:
            if l <= lo_p: lo_p, lo_i = l, i
            elif lo_p > 0 and (h - lo_p) / lo_p >= dev:
                out.append({"idx": lo_i, "price": lo_p, "kind": "L"})
                d, hi_i, hi_p = 1, i, h
    if d == 1 and (not out or out[-1]["idx"] != hi_i):
        out.append({"idx": hi_i, "price": hi_p, "kind": "H"})
    elif d == -1 and (not out or out[-1]["idx"] != lo_i):
        out.append({"idx": lo_i, "price": lo_p, "kind": "L"})
    return out


def _iso_utc(dt):
    return dt.isoformat(timespec="seconds") + "Z" if dt else None


def scan_zigzag_formations(instrument_id, timeframe, candle_rows, dev_pct=1.5, fib_tol=0.08, max_bars=1200):
    dev_pct = max(0.1, min(25.0, float(dev_pct or 1.5)))
    fib_tol = max(0.01, min(0.25, float(fib_tol or 0.08)))
    rows = list(candle_rows or [])[-max_bars:]
    if len(rows) < 5:
        return {
            "available": True,
            "engine": "none",
            "version": "v6.11",
            "timeframe": timeframe,
            "bars": len(rows),
            "dev_pct": dev_pct,
            "fib_tol": fib_tol,
            "elapsed_us": 0,
            "pivot_count": 0,
            "pivots": [],
            "formations": [],
        }

    last_ts = _iso_utc(rows[-1].bucket_start)
    cache_key = (int(instrument_id), timeframe, round(dev_pct, 2), round(fib_tol, 3), last_ts, len(rows))
    now = time.time()
    with _cache_lock:
        hit = _cache.get(cache_key)
        if hit and (now - hit[0]) < _CACHE_TTL_SEC:
            return hit[1]

    bars = []
    meta = []
    lines = []
    for r in rows:
        c = float(r.close)
        o = float(r.open if r.open is not None else c)
        h = float(r.high if r.high is not None else c)
        l = float(r.low if r.low is not None else c)
        bars.append((o, h, l, c))
        meta.append({
            "bucket_start": _iso_utc(r.bucket_start),
            "candle_uid": getattr(r, "candle_uid", None),
        })
        lines.append(f"{o:.6f} {h:.6f} {l:.6f} {c:.6f}")

    parsed = None
    exe = _find_binary()
    if exe is not None:
        try:
            proc = subprocess.run(
                [str(exe), "--dev", f"{dev_pct:.2f}", "--tol", f"{fib_tol:.3f}", "--max-bars", str(max_bars)],
                input="\n".join(lines) + "\n",
                text=True,
                capture_output=True,
                timeout=_SUBPROCESS_TIMEOUT_SEC,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                obj = json.loads(proc.stdout.strip().splitlines()[-1])
                if isinstance(obj, dict) and obj.get("available"):
                    parsed = obj
        except Exception:
            parsed = None

    if parsed is None:
        t0 = time.perf_counter()
        piv = _python_fallback_pivots(bars, dev_pct=dev_pct)
        parsed = {
            "available": True,
            "engine": "python-fallback",
            "version": "v6.11",
            "bars": len(bars),
            "dev_pct": dev_pct,
            "fib_tol": fib_tol,
            "elapsed_us": int((time.perf_counter() - t0) * 1_000_000),
            "pivot_count": len(piv),
            "pivots": piv,
            "formations": [],
        }

    def enrich_pivot(pv):
        idx = int(pv.get("idx", -1))
        cm = meta[idx] if 0 <= idx < len(meta) else {}
        return {
            "idx": idx,
            "price": pv.get("price"),
            "kind": pv.get("kind"),
            "bucket_start": cm.get("bucket_start"),
            "candle_uid": cm.get("candle_uid"),
        }

    pivots_out = [enrich_pivot(pv) for pv in (parsed.get("pivots") or [])]
    forms_out = []
    for f in parsed.get("formations") or []:
        code = f.get("code", "")
        en, pl, de, desc = FORMATION_META.get(code, (code, code, code, ""))
        ep = [enrich_pivot(pv) for pv in (f.get("pivots") or [])]
        forms_out.append({
            "code": code,
            "label_en": en,
            "label_pl": pl,
            "label_de": de,
            "description": desc,
            "category": f.get("category", "classic"),
            "direction": int(f.get("direction", 0)),
            "score": int(f.get("score", 0)),
            "has_ratios": bool(f.get("has_ratios")),
            "ab_xa": f.get("ab_xa", 0.0),
            "bc_ab": f.get("bc_ab", 0.0),
            "cd_bc": f.get("cd_bc", 0.0),
            "ad_xa": f.get("ad_xa", 0.0),
            "pivots": ep,
            "end_bucket_start": ep[-1]["bucket_start"] if ep else None,
        })

    result = {
        "available": True,
        "engine": parsed.get("engine", "cpp-20"),
        "version": parsed.get("version", "v6.11"),
        "timeframe": timeframe,
        "bars": len(rows),
        "dev_pct": dev_pct,
        "fib_tol": fib_tol,
        "elapsed_us": parsed.get("elapsed_us", 0),
        "pivot_count": len(pivots_out),
        "pivots": pivots_out,
        "formations": forms_out,
    }
    with _cache_lock:
        if len(_cache) > 256:
            _cache.clear()
        _cache[cache_key] = (now, result)
    return result
