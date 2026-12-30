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

### `v6.8` — Historical Effectiveness Engine (*AccuracyTrials* + MFE/MAE + t-stat) ✅
- Added header-only **`cpp/pattern_backtest.hpp`** and CLI **`cpp/pattern_backtest.cpp`** reusing `pattern_library.hpp` (up to `5000` bars, zero look-ahead).
- Numerically stable **Welford online mean/variance** over forward horizons **`+1 / +5 / +15` bars**: hit rate `%`, mean signed return `%`, **MFE/MAE**, and **one-sample `t-stat` (`+5`)**.
- Split into **3 cohorts** (`all`, `trend_matched`, `vol_confirmed`) with neutral-pattern `|Δ%|` evaluation and **`n < 10` low-confidence guard**.
- Added **`cpp/tests/test_backtest.cpp`** (**43/43 passed, 0 warnings, `487 µs` on 5000 bars**), `GET /api/instruments/<id>/patterns/backtest`, and lazy-loaded **Effectiveness** tab inside `#pat-panel`.

### `v6.9` — Opt-In MIT Modules Panel, Chart Overlay Markers & Cross-Market `/patterns` Scanner ✅
- **Opt-In MIT Modules Panel (`static/modules.js`, `GET/POST /api/modules`, topbar `🧩` button):** all third-party conceptually inspired modules default to **OFF** and display exact GitHub source links + MIT badges so users choose explicitly:
  - `revelio_signals` (`Revelio-Trading/ai-trading-contest`, MIT) — daily quantitative signals strip (`Data Gate`, `ORB 30m`, `IBS`, `ATR(20)/Stop`, `SMA 50/150/200`, `Options/HEBEL`).
  - `candlestick_ohlc_bak` (`przemyslawbak/OHLC_Candlestick_Patterns`, MIT) — C++20 35-pattern engine, *AccuracyTrials* effectiveness backtest, `▲/▼` chart markers, and `/patterns` scanner.
  - `motivewave_trend` (`RauchenwaldC/motivewave-candlestick-pattern-study`, MIT) — Dual-MA trend-context filtering (`EMA 20/50` / `SMA 50/200`), trend-matched bonus & cohort.
- Persists to `investor_profiles.prefs_json["optional_modules"]` (with `MODULES` audit log) when PIN-logged-in, or `localStorage` (`smt_optional_modules_v1`) for guests.
- **Native C++20 `--batch` Scanner (`cpp/pattern_monitor.cpp`, `pattern_monitor.py`):** scans all **61 active instruments** in one subprocess spawn (~`187 ms` end-to-end incl. pipe I/O), with `90s` bounded cache, `2.5s` timeout, and Python fallback.
- **Chart Overlay Markers & `/patterns` UI (`templates/index.html`, `templates/patterns.html`):** toggleable **`▲/▼ Patterns`** button on `canvas#candle-chart` (defaults OFF), plus dedicated **`/patterns`** scanner page with KPIs, filters (`TF`, `Trend`, `Direction`, `Market`, `Min Score`, `Trend-matched only`), `1m` noise warning, and opt-in gate.

### `v6.10` — Non-Spammy Live Monitoring & EOD Digest ✅
- Added isolated **`pattern_alerts.py`** emitting **deduplicated `PATTERNS` log entries** ONLY for **newly closed candles (`5m / 15m / 1h`)** where `trend_matched == true` and `direction != 0` (`score >= 60`).
- **Deduplication keyed strictly by `candle_uid`** (bounded `OrderedDict`, max `4096` keys; picks highest-scoring pattern per candle) + silent startup seeding so restarts never spam historical alerts.
- Added **`PATTERNS` (`Formacje` / `Muster`) filter button** in the top live ticker drawer (`_topbar.html`, `shell.js`, `i18n.js`) plus `GET /api/patterns/monitor/status` and `POST /api/patterns/monitor/check`.
- Added opt-in ***Detected Candlestick Patterns*** section (plaintext + HTML) to **`emailer.py`**, sent **only** to profiles with `optional_modules["candlestick_ohlc_bak"] == True` (and honoring `motivewave_trend`).

### `v6.11` — ZigZag Pivot Engine & Chart / Fibonacci Formations *(optional advanced module)* ✅ *(current)*
- Added header-only **`cpp/zigzag_engine.hpp`**, CLI **`cpp/zigzag_scanner.cpp`**, and CTest **`cpp/tests/test_zigzag.cpp`** (**20/20 passed, 0 warnings, `64 µs` on 2000 bars**).
  - **Classic structures:** *Double Top / Bottom*, *Head & Shoulders / Inverse H&S*, *Ascending / Descending / Symmetrical Triangles*.
  - **Harmonic / Fibonacci structures:** *AB=CD*, *Gartley*, *Bat* (with exact `AB/XA`, `BC/AB`, `AD/XA` ratios & configurable tolerance).
- Added isolated read-only bridge **`zigzag_scanner.py`** (`1.5s` timeout, `90s` bounded cache, Python fallback) and **`GET /api/instruments/<id>/zigzag?tf=15m&dev=1.5&tol=0.08`**.
- Wired as **4th opt-in MIT module** **`zigzag_fibonacci`** (default **OFF**; dynamic **`0/4` → `4/4`** badge in `static/modules.js`), with **`📐 ZigZag / Fib`** tab (`Dev %`, `Fib Tol`), and toggleable **`📐 ZigZag`** polyline + H/L pivot overlay on `canvas#candle-chart`.
