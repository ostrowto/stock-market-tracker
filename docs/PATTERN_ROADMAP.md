# Modular Candlestick Pattern Roadmap (`v6.6` → `v6.11`)

> **Design Principle:** Each release is an isolated, independently testable module with strict timeouts, read-only defaults, and automatic fallback — so the live Flask/Waitress server never freezes or loses data.

## Third-Party MIT Conceptual References
- [przemyslawbak/OHLC_Candlestick_Patterns](https://github.com/przemyslawbak/OHLC_Candlestick_Patterns) — *MIT License* (pattern taxonomy, ZigZag classic/Fibonacci structure, `AccuracyTrials` effectiveness evaluation concept)
- [RauchenwaldC/motivewave-candlestick-pattern-study](https://github.com/RauchenwaldC/motivewave-candlestick-pattern-study) — *MIT License* (dual-MA trend-context filtering reducing false signals)

All code in `cpp/pattern_monitor.cpp` and `pattern_monitor.py` is an original clean-room C++20 / Python implementation. See root [`LICENSE`](../LICENSE) for full notices.

---

## Step-by-Step Version Plan

### `v6.6` — Lightweight Read-Only Preview ✅
- Clean-room C++20 `pattern_monitor.cpp`, safe `1.5s` timeout bridge, `60s` cache, read-only API, lazy-loaded `#pat-panel` with `1m` noise warning, MIT references in `LICENSE`.

### `v6.7` — Shared C++20 Library (35 Patterns), Scoring & Unit Tests ✅
- Extracted reusable header-only **`cpp/pattern_library.hpp`** (single source of truth for CLI, tests, and upcoming `v6.8`/`v6.9` engines) with `O(N)` SoA rolling indicators (`EMA20/50`, `SMA50/200`, Wilder `ATR14`, `Vol SMA20`).
- Expanded catalog from `21` → **`35` classical 1/2/3/5-bar patterns** (*Rising/Falling Three Methods*, *Abandoned Baby Bull/Bear*, *Morning/Evening Doji Star*, *Three Inside/Outside Up/Down*, *Tweezer Top/Bottom*, *Inside/Outside Bar*), ordered specific → generic so volatility structures never shadow reversal candles.
- Added **composite `0–99` confluence score**, **volume confirmation (`≥ 1.2× SMA20`)**, **ATR-relative expansion (`atr_ratio`)**, selectable **`--trend ema|sma` (`EMA20/50` | `SMA50/200`)** and **`--min-score`** CLI flags.
- Added standalone **`cpp/tests/test_patterns.cpp`** (CTest-integrated): **43/43 assertions passed, 35/35 catalog coverage, 0 warnings**, `33–90 µs` pure engine runtime on up to 1200 bars.

### `v6.8` — Historical Effectiveness Engine (*AccuracyTrials* + MFE/MAE + t-stat) ✅ *(current)*
- Added header-only **`cpp/pattern_backtest.hpp`** and CLI **`cpp/pattern_backtest.cpp`** reusing `pattern_library.hpp` (up to `5000` bars, zero look-ahead).
- Numerically stable **Welford online mean/variance** over forward horizons **`+1 / +5 / +15` bars**: hit rate `%`, mean signed return `%`, **MFE/MAE**, and **one-sample `t-stat` (`+5`)**.
- Split into **3 cohorts** (`all`, `trend_matched`, `vol_confirmed`) with neutral-pattern `|Δ%|` evaluation and **`n < 10` low-confidence guard**.
- Added **`cpp/tests/test_backtest.cpp`** (**43/43 passed, 0 warnings, `487 µs` on 5000 bars**), `GET /api/instruments/<id>/patterns/backtest`, and lazy-loaded **Effectiveness** tab inside `#pat-panel`.

### `v6.9` — Chart Overlay Markers & Cross-Market `/patterns` Scanner
- Toggleable `▲/▼` pattern badges directly on the `/details` canvas chart (off by default to keep charts clean).
- Dedicated `/patterns` scanner page scanning all 61 assets across `5m / 15m / 1h` (filtering by direction, `trend_matched`, market, and minimum hit rate).
- Optional background caching worker with rate limit so page loads stay instant.

### `v6.10` — Non-Spammy Live Monitoring & EOD Digest
- Emit **deduplicated** log entries (`PATTERNS` filter in the top live ticker drawer) **only** for newly closed candles (`5m / 15m / 1h`) where `trend_matched == true`.
- Deduplication keyed by `candle_uid` (zero duplicate alerts).
- Optional *Detected Patterns Summary* section inside the Gmail EOD email for opted-in profiles.

### `v6.11` — ZigZag Pivot Engine & Chart / Fibonacci Formations *(optional advanced module)*
- Add C++20 ZigZag pivot extractor for multi-swing structures:
  - Classic formations: *Double Top / Double Bottom*, *Head & Shoulders*, *Triangles*.
  - Harmonic / Fibonacci ratio checks: *ABCD*, *Gartley*, *Bat* (with tolerance slider & visual overlay).
