"""
Bridge between MariaDB candles and the C++20 quantitative projection engine
(`cpp/candle_engine.cpp`). Uses the compiled native binary when available
(Docker / Linux / Windows with g++ or MSVC), otherwise runs the exact same
log-return Ridge drift + volatility cone + pattern algorithm in Python.
"""

import json
import math
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
BIN_CANDIDATES = (
    BASE_DIR / "cpp" / "candle_engine.exe",
    BASE_DIR / "cpp" / "candle_engine",
)


def _find_native_binary():
    for path in BIN_CANDIDATES:
        if path.exists() and path.is_file():
            return path
    return None


def _python_mirror(bars):
    t0 = time.perf_counter()
    n = len(bars)
    if n < 5:
        return {"available": False, "engine": "python-mirror", "reason": "insufficient_bars", "bars": n}

    opens = [b[0] for b in bars]
    highs = [b[1] for b in bars]
    lows = [b[2] for b in bars]
    closes = [b[3] for b in bars]

    def ema(vals, period):
        alpha = 2.0 / (period + 1.0)
        out = vals[0]
        for v in vals[1:]:
            out = alpha * v + (1.0 - alpha) * out
        return out

    ema9 = ema(closes, 9)
    ema21 = ema(closes, 21)

    if len(closes) <= 14:
        rsi14 = 50.0
    else:
        gains = losses = 0.0
        for i in range(len(closes) - 14, len(closes)):
            d = closes[i] - closes[i - 1]
            if d > 0:
                gains += d
            else:
                losses -= d
        ag, al = gains / 14.0, losses / 14.0
        rsi14 = 50.0 if al <= 1e-12 and ag == 0 else (100.0 if al <= 1e-12 else 100.0 - 100.0 / (1.0 + ag / al))

    trs = [
        max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        for i in range(max(1, n - 14), n)
    ]
    atr14 = sum(trs) / len(trs) if trs else 0.0

    def feats(o, h, l, c):
        body = abs(c - o)
        rng = max(0.0, h - l)
        up = max(0.0, h - max(o, c))
        lo = max(0.0, min(o, c) - l)
        ratio = body / rng if rng > 1e-12 else 0.0
        return body, rng, up, lo, ratio, c >= o

    body, rng, up, lo, ratio, is_bull = feats(opens[-1], highs[-1], lows[-1], closes[-1])
    pattern = "NONE"
    if rng > 1e-12 and ratio < 0.12:
        pattern = "DOJI"
    elif body > 1e-12 and lo > 2.0 * body and up < 0.35 * body:
        pattern = "HAMMER"
    elif body > 1e-12 and up > 2.0 * body and lo < 0.35 * body:
        pattern = "SHOOTING_STAR"
    elif n >= 2:
        _, _, _, _, _, prev_bull = feats(opens[-2], highs[-2], lows[-2], closes[-2])
        if (not prev_bull) and is_bull and closes[-1] > opens[-2] and opens[-1] < closes[-2]:
            pattern = "BULLISH_ENGULFING"
        elif prev_bull and (not is_bull) and closes[-1] < opens[-2] and opens[-1] > closes[-2]:
            pattern = "BEARISH_ENGULFING"

    lrs = [math.log(closes[i] / closes[i - 1]) for i in range(1, n) if closes[i - 1] > 0 and closes[i] > 0]
    tail = lrs[-60:]
    mean_lr = sum(tail) / len(tail) if tail else 0.0
    var_lr = sum((x - mean_lr) ** 2 for x in tail) / (len(tail) - 1) if len(tail) > 1 else 0.0
    sigma_lr = math.sqrt(var_lr)

    last_close = closes[-1]
    ema_spread_lr = math.log(ema9 / ema21) * 0.12 if ema21 > 0 else 0.0
    pat_bias = 0.25 * sigma_lr if pattern in ("HAMMER", "BULLISH_ENGULFING") else (
        -0.25 * sigma_lr if pattern in ("SHOOTING_STAR", "BEARISH_ENGULFING") else 0.0
    )
    mu_hat = 0.55 * mean_lr + 0.30 * (ema_spread_lr / 10.0) + pat_bias

    def proj(h):
        pred = last_close * math.exp(mu_hat * h)
        band = sigma_lr * math.sqrt(h)
        return {
            "horizon": h,
            "price": round(pred, 4),
            "low_1sigma": round(last_close * math.exp(mu_hat * h - band), 4),
            "high_1sigma": round(last_close * math.exp(mu_hat * h + band), 4),
            "delta_pct": round((pred - last_close) / last_close * 100.0, 3),
        }

    score = 0
    score += 1 if ema9 > ema21 else -1
    score += 1 if last_close > ema9 else -1
    if pattern in ("HAMMER", "BULLISH_ENGULFING"):
        score += 2
    elif pattern in ("SHOOTING_STAR", "BEARISH_ENGULFING"):
        score -= 2
    if rsi14 < 32.0:
        score += 1
    if rsi14 > 68.0:
        score -= 1
    signal = "BULLISH_BIAS" if score >= 2 else ("BEARISH_BIAS" if score <= -2 else "NEUTRAL")

    elapsed_us = (time.perf_counter() - t0) * 1_000_000.0
    return {
        "available": True,
        "engine": "python-mirror (compile cpp/candle_engine.cpp for native C++20)",
        "bars": n,
        "elapsed_us": round(elapsed_us, 1),
        "last_close": round(last_close, 4),
        "ema9": round(ema9, 4),
        "ema21": round(ema21, 4),
        "rsi14": round(rsi14, 2),
        "atr14": round(atr14, 4),
        "sigma_log_return_pct": round(sigma_lr * 100.0, 3),
        "drift_bp_per_bar": round(mu_hat * 10000.0, 2),
        "pattern": pattern,
        "signal": signal,
        "score": score,
        "features": {
            "body_size": round(body, 4),
            "upper_shadow": round(up, 4),
            "lower_shadow": round(lo, 4),
            "body_ratio_pct": round(ratio * 100.0, 1),
            "is_bullish": is_bull,
        },
        "projections": [proj(1), proj(5), proj(15)],
    }


def run_cpp_forecast(candle_rows):
    """
    candle_rows: ascending iterable of Candle ORM objects with open/high/low/close/volume.
    """
    bars = []
    for c in candle_rows:
        if c.close is None or c.close <= 0:
            continue
        o = c.open if c.open is not None else c.close
        h = c.high if c.high is not None else max(o, c.close)
        l = c.low if c.low is not None else min(o, c.close)
        v = c.volume if c.volume is not None else 0.0
        bars.append((float(o), float(h), float(l), float(c.close), float(v)))

    binary = _find_native_binary()
    if binary:
        csv_lines = ["open,high,low,close,volume"] + [
            f"{o},{h},{l},{c},{v}" for o, h, l, c, v in bars
        ]
        try:
            proc = subprocess.run(
                [str(binary)],
                input="\n".join(csv_lines) + "\n",
                text=True,
                capture_output=True,
                timeout=3,
                check=True,
            )
            return json.loads(proc.stdout.strip())
        except Exception:
            pass

    return _python_mirror(bars)
