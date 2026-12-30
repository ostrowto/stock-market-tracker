# Changelog — Stock Market Tracker

> 🌍 **README:** [English](README.md) · [Polski](README.pl.md) · [Deutsch](README.de.md)
> 📐 **Architecture:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 📊 **Strategies:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **C++20 & Investor Zone:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md)

Complete release history documenting the evolution of **Stock Market Tracker** from an initial intraday quote monitor to a multi-market quantitative research platform, Synology/MariaDB hub, Android companion ecosystem, multi-user Investor Zone, and C++20 projection engine.

---

## [v6.11] — C++20 ZigZag Pivot Engine & Classic / Harmonic Fibonacci Formations

### Added
- **Clean-Room C++20 ZigZag & Harmonic Engine (`cpp/zigzag_engine.hpp`, `cpp/zigzag_scanner.cpp`, `cpp/CMakeLists.txt`)**
  - Percentage-deviation ZigZag pivot extractor guaranteeing strictly alternating `HIGH` / `LOW` swings (`--dev`, `--tol`, `--max-bars`).
  - **Classic chart structures:** *Double Top / Double Bottom*, *Head & Shoulders / Inverse H&S*, *Ascending / Descending / Symmetrical Triangles*.
  - **Harmonic / Fibonacci structures:** *AB=CD*, *Gartley*, *Bat* (bullish & bearish) with exact `AB/XA`, `BC/AB`, `AD/XA` ratio verification and structural confidence score (`0–99`).
- **CTest Unit Test Suite (`cpp/tests/test_zigzag.cpp`)**
  - Covers empty/short/flat guards, alternating invariant, every classic & harmonic formation, strict tolerance rejection, and 2000-bar latency guard.
- **Read-Only Bridge & API (`zigzag_scanner.py`, `app.py`)**
  - Added `scan_zigzag_formations()` (`1.5s` timeout, `90s` bounded cache, Python fallback) and **`GET /api/instruments/<id>/zigzag?tf=15m&dev=1.5&tol=0.08`**.
- **4th Opt-In MIT Module, Tab & Chart Polyline (`static/modules.js`, `templates/_topbar.html`, `templates/index.html`, `templates/docs.html`)**
  - Added **`zigzag_fibonacci`** (default **OFF**) to `OPTIONAL_MODULES_CATALOG` and made `static/modules.js` badge & `Enable all`/`Disable all` buttons **fully dynamic (`0/4` ↔ `4/4`)**.
  - Added **`📐 ZigZag / Fib`** tab inside `#pat-panel` (`Dev %` & `Fib Tol` selectors, EN/PL/DE formation labels, Fibonacci ratio chips) and toggleable **`📐 ZigZag`** polyline + H/L pivot overlay on `canvas#candle-chart`.

### Verified
- `g++ -O3 -std=c++20 -Wall -Wextra -static`: **0 warnings**; `test_zigzag.exe`: **`passed=20 failed=0`**, **`64 µs`** on 2000 bars (`78` pivots, `24` structures).
- Live Waitress (`http://127.0.0.1:5050/`): `GET /api/modules` → **`4` modules all default `False`**; `RHM.DE` ZigZag: `15m dev=1.0%` (`82 µs`, `25` pivots, `24` formations, top `HEAD_AND_SHOULDERS` 83), `5m dev=0.5%` (`50 µs`, `DOUBLE_TOP` 89), `1h dev=1.5%` (`55 µs`, `DOUBLE_BOTTOM` 75).
- Playwright E2E (`0/4` → `4/4` → `ZigZag / Fib` tab 24 rows → `📐 ZigZag` canvas overlay → `0/4` → `/docs#candlestick-patterns`): **0 console/page errors**; captured `docs/screenshots/zigzag_fibonacci.png` and `docs/screenshots/zigzag_chart_overlay.png`.

---

## [v6.10] — Non-Spammy Live Pattern Monitoring (`candle_uid` Dedup) & Opt-In EOD Email Digest

### Added
- **Isolated Deduplicating Pattern Monitor (`pattern_alerts.py`, `app.py`)**
  - Monitors only **newly closed candles on `5m / 15m / 1h`** (excluding noisy `1m`) for directional, **`trend_matched == true`** patterns (`score >= 60`).
  - **Deduplication keyed strictly by `candle_uid`** inside a bounded `OrderedDict` (max `4096` keys): at most 1 alert per closed candle (keeps the highest-scoring hit if multiple match).
  - **Silent startup seeding:** background daemon thread (`_pattern_monitor_loop`, 45s warm-up, 180s interval, guarded against double seeding) seeds historical keys once without flooding the live log drawer.
  - Added read-safe monitoring endpoints: **`GET /api/patterns/monitor/status`** and **`POST /api/patterns/monitor/check`**.
- **Top Live Ticker `PATTERNS` Filter (`templates/_topbar.html`, `static/shell.js`, `static/i18n.js`)**
  - Added localized **`PATTERNS` (`Formacje` / `Muster`)** filter button inside the live log drawer.
- **Opt-In Pattern Summary inside Gmail EOD Digest (`emailer.py`, `app.py`, `templates/docs.html`)**
  - Added optional `pattern_digest` parameter to `send_portfolio_summary_email()` rendering a styled plaintext + HTML ***Detected Candlestick Patterns*** table (with MIT source attribution).
  - Attached **only** for profiles with `prefs_json["optional_modules"]["candlestick_ohlc_bak"] == True` (and honoring `motivewave_trend`).

### Verified
- Unit tests (`pattern_alerts.py` dedup, closed-bar/freshness guard, best-per-UID pick, decoded MIME plaintext + HTML email with & without opt-in digest): **all passed**.
- Live Waitress (`http://127.0.0.1:5050/`): `seed_only=true` → `61` symbols, `111` candidates seeded (`0` emitted, `518 ms`); immediate `seed_only=false` → **`0` emitted, `111` skipped_dup**; `build_pattern_eod_digest()` → `61` scanned, `8` hits.
- Playwright E2E opening top log drawer on `/instrument/48`, filtering by `PATTERNS`, and verifying `/docs#candlestick-patterns`: **0 console/page errors**; captured `docs/screenshots/patterns_log_drawer.png`.

---

## [v6.9] — Opt-In MIT Modules Panel, Chart Overlay Markers & Cross-Market `/patterns` Scanner

### Added
- **Opt-In MIT Modules Panel (`static/modules.js`, `templates/_topbar.html`, `app.py`)**
  - Added `OPTIONAL_MODULES_CATALOG` and **`GET/POST /api/modules`** putting all third-party conceptually inspired features behind explicit, **default-OFF** toggles with direct GitHub source links & MIT license badges:
    - `revelio_signals` (`Revelio-Trading/ai-trading-contest`, MIT) — quantitative daily signals strip (`#sig-strip`).
    - `candlestick_ohlc_bak` (`przemyslawbak/OHLC_Candlestick_Patterns`, MIT) — C++20 35-pattern engine, *AccuracyTrials* backtest, `▲/▼` chart markers, and `/patterns` scanner.
    - `motivewave_trend` (`RauchenwaldC/motivewave-candlestick-pattern-study`, MIT) — Dual-MA trend-context filtering (`EMA 20/50` / `SMA 50/200`) and trend-matched bonus/cohort.
  - Persists to `investor_profiles.prefs_json["optional_modules"]` (with `MODULES` live log entry) for PIN-logged-in profiles, or `localStorage` (`smt_optional_modules_v1`) for guests.
  - Added compact **`🧩 0/3`** button in `_topbar.html`, inline opt-in bars (`#sig-optin-bar`, `#pat-optin-bar`) on `/instrument/<id>`, and an opt-in gate on `/patterns`.
- **Native C++20 `--batch` Scanner & `/api/patterns/scan` (`cpp/pattern_monitor.cpp`, `pattern_monitor.py`, `app.py`)**
  - Added **`--batch`** mode (`@INST <id>` stdin blocks) scanning all **61 active assets in a single subprocess spawn**.
  - Added `scan_market_patterns_batch()` (`90s` bounded cache, `2.5s` timeout, Python fallback) using `resolve_market_profile()` for accurate market codes (`US`, `DE`, `GPW`, `ASIA`, `ME`, `CRYPTO`, `COMMODITIES`).
- **Chart Overlay Markers & Cross-Market `/patterns` Page (`templates/index.html`, `templates/patterns.html`, `templates/docs.html`)**
  - Added toggleable **`▲/▼ Patterns`** button (`#chart-patterns-btn`, defaults OFF) rendering emerald `▲` / crimson `▼` triangles + score labels directly on `canvas#candle-chart`.
  - Created **`/patterns`** scanner page with KPIs, filters (`TF`, `Trend`, `Direction`, `Market`, `Min Score`, `Trend-matched only`), `1m` noise warning banner, and `/docs#candlestick-patterns` documentation.

### Verified
- `g++ -O3 -std=c++20 -Wall -Wextra -static`: **0 warnings**; `test_patterns.exe`: **`43/43 passed (35/35 catalog, 49 µs)`**; `test_backtest.exe`: **`43/43 passed (528 µs)`**.
- Live Waitress API: `GET /api/modules` → `3` modules all default `False`; `GET /api/patterns/scan?tf=15m&trend=ema` → `cpp-20`, **`61` instruments, `183` hits, `187 ms`** (DE: `20/60`, GPW: `9/27`, US: `22/66`, ASIA: `3/9`).
- Playwright E2E across `/instrument/48` (disabled default → modal enable → `#sig-strip`/`#pat-panel`/`▲/▼ Patterns` active), `/patterns` (disabled gate + enabled 183-row table), and `/docs#candlestick-patterns`: **0 console/page errors**; captured `docs/screenshots/modules_modal.png`, `docs/screenshots/patterns_scanner.png`, and `docs/screenshots/instrument_patterns_markers.png`.

---

## [v6.8] — C++20 Historical Pattern Effectiveness Engine (*AccuracyTrials*, MFE/MAE & Welford t-stat)

### Added
- **C++20 Multi-Horizon Backtest Engine (`cpp/pattern_backtest.hpp`, `cpp/pattern_backtest.cpp`)**
  - Reuses `cpp/pattern_library.hpp` over up to **`5000` chronological bars** with zero look-ahead leakage.
  - Uses numerically stable **Welford online mean/variance** across forward horizons **`+1 / +5 / +15` bars** to compute hit rate `%`, mean signed return `%`, **`MFE / MAE`** (*Max Favorable / Adverse Excursion*), and **one-sample `t-stat` (`+5`)**.
  - Splits every pattern into **3 cohorts** (`all`, `trend_matched`, `vol_confirmed`), evaluates neutral/indecision patterns via absolute move `|Δ%|` (never fake directional win rates), and flags **`n < 10`** as `low_confidence`.
- **Cached Read-Only API & Unit Tests (`pattern_monitor.py`, `app.py`, `cpp/tests/test_backtest.cpp`, `cpp/CMakeLists.txt`)**
  - Added `scan_patterns_backtest()` (`1.5s` timeout, `120s` bounded cache) and `GET /api/instruments/<id>/patterns/backtest?tf=15m&trend=ema&min_n=1`.
  - Added CTest-integrated **`cpp/tests/test_backtest.cpp`** verifying Welford arithmetic, exact `stddev`/`t-stat`, neutral `|Δ%|`, horizon monotonicity, flat/zero-volume safety, and 5000-bar latency.
- **Lazy-Loaded Backtest Tab in UI (`templates/index.html`, `templates/docs.html`, `docs/PATTERN_ROADMAP.md`)**
  - Added **`Recent` | `Effectiveness`** tabs + **`All` | `✓ Trend` | `Vol ≥1.2×`** cohort switcher inside `#pat-panel` (fetches `/patterns/backtest` only when opened), summary comparison cards, and full `+1/+5/+15` + `t (+5)` + `MFE/MAE` table.

### Verified
- `g++ -O3 -std=c++20 -Wall -Wextra -static`: **0 warnings**; `test_backtest.exe`: **`passed=43 failed=0`**, **`487 µs`** on **5000 bars**.
- Live Waitress API (`RHM.DE`): `15m` (`300` bars, `193 µs`, `28` patterns), `5m` (`187 µs`, `30` patterns), `1m` (`1000` bars, `518 µs`, `32` patterns).
- Playwright E2E on `/instrument/48` (opening Effectiveness tab & switching `all`/`trend`/`vol` cohorts) and `/docs#candlestick-patterns`: **0 console/page errors**; captured `docs/screenshots/cpp_patterns_backtest.png`.

---

## [v6.7] — Shared C++20 Pattern Library (35 Patterns), Confluence Scoring, Volume/ATR Context & Unit Tests

### Added
- **Reusable Header-Only C++20 Engine (`cpp/pattern_library.hpp`)**
  - Extracted single-source-of-truth SoA pattern engine with `O(N)` rolling indicators: `EMA(20/50)`, prefix-sum `SMA(50/200)`, Wilder `ATR(14)`, and `Vol SMA(20)` (automatically detects zero-volume markets).
  - Expanded catalog from `21` → **`35` classical 1/2/3/5-bar patterns** (*Rising/Falling Three Methods*, *Abandoned Baby Bull/Bear*, *Morning/Evening Doji Star*, *Three Inside/Outside Up/Down*, *Tweezer Top/Bottom*, *Inside/Outside Bar*), ordered from most specific to generic so `Inside/Outside Bar` never shadow reversal candles.
  - Added transparent **composite confluence score (`0–99`)** combining pattern base weight + trend alignment + volume confirmation (`≥ 1.2× SMA20`) + ATR-relative range expansion.
- **Selectable Trend Context & CLI Flags (`cpp/pattern_monitor.cpp`, `pattern_monitor.py`, `app.py`)**
  - Added `--trend ema|sma` (`EMA20/50` intraday vs `SMA50/200` swing) and `--min-score N` CLI flags, wired to `GET /api/instruments/<id>/patterns?tf=15m&trend=ema&min_score=0`.
  - Updated Python fallback to stay in exact 35-pattern parity with C++ (same ATR/volume/score/precedence rules).
- **Standalone C++20 Unit Test Suite (`cpp/tests/test_patterns.cpp`, `cpp/CMakeLists.txt`)**
  - Added CTest-integrated unit tests verifying **all 35/35 patterns**, edge cases (empty, `<5` bars, flat zero-range, zero-volume, `min_score`, volume score boost, `SMA50/200` trend), and 1200-bar latency guard.
- **Enhanced UI & Docs (`templates/index.html`, `templates/docs.html`, `docs/PATTERN_ROADMAP.md`)**
  - Added inline **`EMA 20/50` | `SMA 50/200`** switcher, color-coded **`Score` badge**, **`Vol ×`** confirmation pill, and `ATR14` summary inside `#pat-panel`.

### Verified
- `g++ -O3 -std=c++20 -Wall -Wextra -static`: **0 warnings**; `test_patterns.exe`: **`passed=43 failed=0 catalog_covered=35/35`**, **33 µs** on 1200 bars.
- Live Waitress API (`RHM.DE`): `cpp-20`, `35` patterns, `41–90 µs` pure engine time across `ema`, `sma`, and `min_score=60` queries.
- Playwright E2E on `/instrument/48` (toggling `EMA 20/50` → `SMA 50/200`) and `/docs#candlestick-patterns`: **0 console/page errors**; refreshed `docs/screenshots/cpp_patterns_preview.png`.

---

## [v6.6] — Lightweight C++20 Candlestick Pattern Preview & Modular Roadmap (`v6.6` → `v6.11`)

### Added
- **Clean-Room C++20 Pattern Monitor (`cpp/pattern_monitor.cpp`, `cpp/CMakeLists.txt`)**
  - Added a standalone, zero-dependency C++20 module reusing `cpp/pattern_scanner.hpp` (`smt::compute_ema_series`) with a hard `1200`-bar cap and strict JSON output including `elapsed_us`.
  - Detects **21 classical 1/2/3-bar candlestick patterns** (`THREE_WHITE_SOLDIERS`, `THREE_BLACK_CROWS`, `MORNING_STAR`, `EVENING_STAR`, `BULLISH_ENGULFING`, `BEARISH_ENGULFING`, `PIERCING_LINE`, `DARK_CLOUD_COVER`, `BULLISH_HARAMI`, `BEARISH_HARAMI`, `DRAGONFLY_DOJI`, `GRAVESTONE_DOJI`, `LONG_LEGGED_DOJI`, `DOJI`, `BULLISH_MARUBOZU`, `BEARISH_MARUBOZU`, `HAMMER`, `HANGING_MAN`, `INVERTED_HAMMER`, `SHOOTING_STAR`, `SPINNING_TOP`).
  - Evaluates **`EMA20/EMA50` trend context** (`UP` / `DOWN` / `NEUTRAL`) and flags `trend_matched` signals; scans the newest 80 bars and returns up to 12 most recent hits.
- **Isolated Read-Only Bridge & API (`pattern_monitor.py`, `app.py`)**
  - `pattern_monitor.py` wraps `cpp/pattern_monitor.exe` with a **`1.5s` subprocess timeout**, bounded **`60s` thread-safe in-memory cache** (max 256 entries), EN/PL/DE labels & educational notes, `1m` noise warning, and a full Python fallback when the native binary is absent.
  - Added read-only endpoint `GET /api/instruments/<int:instrument_id>/patterns?tf=15m` supporting `1m` / `5m` / `15m` / `1h` (defaults to `15m`). Zero DB schema changes and zero collector impact.
- **Collapsible Preview Panel & Modular Roadmap (`templates/index.html`, `templates/docs.html`, `docs/PATTERN_ROADMAP.md`, `LICENSE`)**
  - Added collapsible, asynchronously lazy-loaded **`#pat-panel`** below `#dbo-panel` on `/instrument/<id>` showing `EMA20/50` badge, hit/trend-match counters, `cpp-20 · X µs` runtime badge, `1m` noise warning, pattern cards, and circled `i` link to `/docs#candlestick-patterns`.
  - Created [`docs/PATTERN_ROADMAP.md`](docs/PATTERN_ROADMAP.md) detailing modular milestones **`v6.6` → `v6.11`** (33+ patterns & C++ unit tests, *AccuracyTrials*-style hit rates, chart markers & `/patterns` scanner, deduplicated live/EOD alerts, ZigZag/Fibonacci formations).
  - Appended **MIT conceptual reference notices** to `LICENSE` crediting `przemyslawbak/OHLC_Candlestick_Patterns` and `RauchenwaldC/motivewave-candlestick-pattern-study`.

### Verified
- Local MinGW GCC `-O3 -std=c++20 -Wall -Wextra -static` build: **0 warnings**; native smoke test **~89 µs**.
- Live Waitress API check on `RHM.DE` (`/api/instruments/48/patterns`): `15m` (`300` bars, `2.7 ms`, `UP`), `5m` (`300` bars, `2.5 ms`, `DOWN`), `1m` (`1000` bars, `7.7 ms`, `noise_warning=true`).
- Playwright E2E on `/instrument/48` and `/docs#candlestick-patterns`: **0 console/page errors**; captured `docs/screenshots/cpp_patterns_preview.png`.

---

## [v6.5] — Deutsche Börse Live Feed (20 DAX ISINs), Hourly Bar Counts, Clickable Candle UID Modal & Full `/docs` Reference

### Added
- **Live Deutsche Börse (`XETR` / `XFRA`) Enrichment for All 20 DAX Stocks (`models.py`, `market_data.py`, `app.py`, `templates/index.html`)**
  - Added verified `DAX_ISINS` mapping for all 20 German DAX 40 starter stocks (including Rheinmetall `RHM.DE` → `DE0007030009`) and automatic backfill in `init_database()` for existing `.DE` rows missing an ISIN.
  - Added cached `fetch_deutsche_boerse_snapshot(isin)` combining `price_information/single`, `quote_box/single` (both `XETR` & `XFRA`, 60s TTL), and `equity_key_data` (15m TTL: market cap, P/E, EPS, dividend yield/DPS, Beta 250d/30d, volatility, Sharpe, Alpha 30d, correlation).
  - Added `GET /api/instruments/<id>/deutsche-boerse` and `POST /api/instruments/<id>/add-deutsche-boerse` (`{"mic": "XETR" | "XFRA"}`) to add a native `deutsche_boerse` tracking source in one click for `/compare`.
  - Added warm-themed **Deutsche Börse — Official Live Feed** panel inside `/instrument/<id>` (hidden automatically for non-DE/no-ISIN stocks like `AAPL`), including automatic **reference close mismatch warning** when Yahoo diverges by `> 1.5 pp` from official XETRA (e.g., `RHM.DE` `+11.01%` vs official `+1.33%`).
- **Taller Hourly Distribution Bars with Centered Candle Counts (`templates/index.html`, `templates/hourly.html`)**
  - Increased stacked `.hm-bar` height from `14px` → `20px` and rendered exact candle counts (`up` / `down` / `flat`) centered inside each bar segment in crisp small black bold text (`10px`, `#111`), while keeping all existing table columns intact.
- **Clickable Candle Signature (`candle_uid`) Modal & Single-Page `/docs` Reference (`templates/index.html`, `templates/docs.html`, `templates/_topbar.html`, `app.py`)**
  - Made every `candle_uid` in column 2 of the Active and Archive candle tables clickable, opening a modal with a **symbolic proportional OHLC SVG candlestick**, key metrics (`O/H/L/C`, `body_change_pct`, `step_change_pct`, volume, body/range share), copy-UID button, and explicit reference to column 2 (*Signature / DB UID*).
  - Added a prominent circled **`i`** link below the candle table (and on the Hourly Distribution heading / topbar right) opening **`/docs#<anchor>`** in a new tab.
  - Created comprehensive anchor-driven single-page documentation **`templates/docs.html`** (`/docs`) documenting every column of the candle table with an SVG candlestick anatomy diagram, `candle_uid` format, hourly distribution, Deutsche Börse integration, quantitative signals, sources/RBAC, database, and MIT/legal disclaimers.

### Verified
- Live API check: 61 instruments, 20/20 `.DE` rows backfilled with ISIN, `RHM.DE` live XETRA (`861.80`, `+1.33%`, prev `850.50`, €140.0M turnover, 885 fixings) + XFRA + `equity_key_data`, `AAPL` hidden, bad MIC returns HTTP `400`.
- Playwright E2E across `/instrument/48`, `/hourly`, `/docs#candle-table`, and `/instrument/1`: **0 console/page errors**; captured `rheinmetall_deutsche_boerse.png`, `hourly_bars_counts.png`, `candle_uid_modal.png`, and `docs_candle_table.png`.

---

## [v6.4] — Master-Only Starter Data Management, Gold & Oil Commodities & Per-Source Collect/Show Switches

### Added
- **Gold & Crude Oil Futures in Starter Catalog (`models.py`, `config.py`, `templates/home.html`, `static/i18n.js`)**
  - Added **Gold Futures (`GC=F`)**, **WTI Crude Oil (`CL=F`)**, and **Brent Crude Oil (`BZ=F`)** to `DEFAULT_INSTRUMENTS` (bringing the starter catalog from 58 → **61 global assets**).
  - Added a dedicated **`COMMODITIES`** market profile (`CMX`/`NYM`/`COMEX`/`NYMEX`) and EN/PL/DE filter button on `/home` (`Commodities (Gold/Oil)` / `Surowce (Złoto/Ropa)` / `Rohstoffe (Gold/Öl)`).
  - Added auto-migrated `instruments.is_default` column distinguishing starter entries from custom user-added symbols.
- **Master-Only Starter Dataset Controls & Dated Backups (`app.py`, `templates/sources.html`, `templates/investor.html`)**
  - **Strict RBAC:** Only **Master (`Slot #1`)** may remove/restore starter data or change background collection (`active`). Non-Master (`Slots #2–#10`, Slave) receive **HTTP `403 Forbidden`** and see a read-only lock banner; guests receive **HTTP `401`**.
  - **Remove Starter Data modal (`POST /api/sources/starter-remove`):** hides all starter stocks, ETFs, crypto, gold & oil from `/home` while asking whether to:
    1. *Keep collecting in background* (`collect_in_bg=true`, `main_view=0, active=1`) — preserves history for instant restore.
    2. *Stop collecting in background* (`collect_in_bg=false`, `main_view=0, active=0`) — pauses fetching completely.
  - **Restore Starter Data modal (`POST /api/sources/starter-restore`):** asks whether to:
    1. *Add starter assets to existing custom ones* (`mode="merge"`).
    2. *Save dated backup first, then restore starter set* (`mode="snapshot_and_replace"`) — writes `logs/backups/instruments_backup_YYYY-MM-DD_HHMMSS.json` (Master-only download via `GET /api/sources/backups/<filename>`), hides & pauses custom rows without hard-deleting candles, and restores all 61 starter assets.
  - Added **Starter Data & Background Collection** status/access card inside `/investor` showing live counts and Master vs Slave role status.
- **Orthogonal Per-Instrument `Show` & `Collect (BG)` Switches (`templates/sources.html`, `app.py`)**
  - Added independent **`Show` (`main_view`)** and **`Collect (BG)` (`active`, Master-only)** switches on every row of `/sources`, plus `Starter` / `Custom` origin pills.
  - Decoupled `/home` (`_build_overview_payload`) from `Instrument.active` (now filters `main_view == 1, deleted_at IS NULL`), enabling *display-without-collecting* as well as *collect-silently-while-hidden*.
  - Logged every Master/source action (`MASTER` / `SOURCES`) directly in the top ticker bar.

---

## [v6.3] — Per-Profile Preferences & Logs, Hourly `% Share` Totals, Global Legal Footer & C++20 Verified

### Added
- **Per-User Saved Preferences & Action Logs (`models.py`, `app.py`, `templates/home.html`)**
  - Added auto-migrated `investor_profiles.prefs_json` column storing each PIN user's workspace: starred/pinned symbols (`★`), chart style (`bars`/`donuts`/`columns`), grid columns (`1/2/3`), sort mode, market filter, session/rolling mode, Spotlight toggle, Data Flow accordion state, Portfolio Mode toggle, and collapsible/sticky deck state.
  - Added `GET/POST /api/investor/preferences` and profile-scoped overlay inside `/api/overview` (without mutating shared cache) plus profile-scoped pinning in `POST /api/instruments/<id>/pin`.
  - Added active profile sync badge (`#1 Master · synced`) inside the `/home` deck summary bar.
  - Logged every user action (`PROFILE` / `UI`: PIN login, logout, Master profile switch, disclaimer acknowledgment, profile update, preference save, star pin/unpin, holding save/delete) straight to the top live ticker bar and Logs drawer.
- **Hourly `% Share` Column & `100.0%` Total Row (`templates/hourly.html`, `templates/index.html`)**
  - Added a right-aligned **`% Share` / `% dnia` / `% Anteil`** column showing the exact share of total candles represented by each trading hour.
  - Added a bottom **Total (`Razem` / `Total` / `Gesamt`)** row summarizing total candles, aggregate green/red/flat stacked bar, weighted net return, total volume, and **`100.0%`**.
- **Global Educational Disclaimer Footer & `/legal` Subpage (`static/shell.js`, `static/shell.css`, `templates/legal.html`)**
  - Added a permanent EN/PL/DE footer across every page explaining that the app is strictly for educational use, calculations may contain errors, and data depends on publicly accessible portals.
  - Added dedicated **`/legal`** page with concise clause summaries (checked 2026-12-30) and direct official links to **Yahoo Finance**, **TradingView**, **Deutsche Börse / Xetra**, and **onvista** Terms of Use.
- **Expanded Product READMEs (`README.md`, `README.pl.md`, `README.de.md`)**
  - Added engaging product/how-it-works narratives highlighting Hourly Distribution Analysis and multi-user PIN workspaces while preserving all existing diagrams and screenshots.

### Verified
- Installed **LLVM-MinGW (Clang C++20)** locally on Windows and compiled + executed both `cpp/candle_engine.cpp` and `cpp/hourly_analyzer_cli.cpp` with `-O3 -std=c++20 -Wall -Wextra`.

---

## [v6.2] — C++20 Quantitative Suite, Collapsible/Sticky `/home` Deck & Local Exchange Time

### Added
- **Expanded C++20 Quantitative Suite (`cpp/`)**
  - [`cpp/hourly_stats.hpp`](cpp/hourly_stats.hpp): zero-dependency C++20 Structure-of-Arrays (`IntradaySeriesSoA`) hourly distribution analyzer, `compute_hourly_distribution()`, `HourlyInsights`, and hour formatting helpers.
  - [`cpp/pattern_scanner.hpp`](cpp/pattern_scanner.hpp): C++20 technical indicator suite (Bollinger Bands, MACD, Stochastic `%K/%D`, VWAP, OBV, Z-Score, IBS, SMA 50/150/200 regime), risk metrics (`Sharpe`, `Sortino`, `Max Drawdown`, `Calmar`), Pearson correlation, and multi-bar candlestick pattern scanner (Three White Soldiers/Black Crows, Morning/Evening Star, Engulfing, Harami, Dragonfly/Gravestone Doji, Hammer, Shooting Star).
  - [`cpp/hourly_analyzer_cli.cpp`](cpp/hourly_analyzer_cli.cpp): standalone C++20 CLI binary producing JSON hourly distributions, indicators, risk metrics, detected patterns, and microsecond timing (`elapsed_us`).
  - Updated [`cpp/CMakeLists.txt`](cpp/CMakeLists.txt) and [`Dockerfile`](Dockerfile) to compile both `candle_engine` and `hourly_analyzer` with `g++ -O3 -std=c++20 -Wall -Wextra`.
- **GitHub Linguist Detection (`.gitattributes`)**
  - Added [`.gitattributes`](.gitattributes) explicitly tagging `*.cpp`, `*.hpp`, `*.h`, `*.cc` as `C++`, `CMakeLists.txt` as `CMake`, and `*.png` as binary so GitHub's Languages breakdown reflects the C++20 engine accurately.
- **Collapsible & Sticky Control Deck on `/home` (`templates/home.html`, `static/i18n.js`)**
  - Grouped the Data Flow strip, today's DB counter pill, Portfolio Mode banner, index strip, market/search filter bar, and layout/chart/sort bar inside a single `.smt-deck` container.
  - Added **`▾ Hide / ▸ Show`** collapse trigger and **`📌 Sticky`** pin trigger (both persisted in `localStorage` via `smt_deck_collapsed` / `smt_deck_sticky`), letting stock cards scroll cleanly underneath when pinned or maximize screen space when collapsed.
  - Disabled competing sticky positioning on the spotlight wrap while the deck is pinned so layers never overlap.
  - Added EN/PL/DE translations (`deck_title`, `deck_sticky`, `deck_hide`, `deck_show`).

### Changed
- **Dual-Clock `Warsaw PL · Local Time` on `/hourly` (`templates/hourly.html`)**
  - Updated EN/PL/DE page titles and subtitles to explicitly indicate both Warsaw time and local exchange time (`Warsaw PL · Local Time` / `czas warszawski PL · czas lokalny` / `Warschau PL · Ortszeit`).
  - Added DST-safe `formatLocalFromWarsaw()` (`Intl.DateTimeFormat` with `MARKET_TZ` map) displaying a dedicated **Local Time** column (`NY`, `DE`, `PL`, `UTC`, `TYO`, `RUH`) directly beside `Hour (PL)` in both exchange aggregate and per-company tables.

---

## [v6.1] — Hourly Pattern Discovery, EOD Analysis & Full Release Documentation

### Added
- **Dedicated Hourly Distribution & Pattern Analysis Page (`/hourly`)**
  - Cross-market analysis across **all active exchanges (`US`, `DE`, `GPW`, `CRYPTO`, `ASIA`, `ME`) and all 58 instruments** in `Europe/Warsaw` time (`00:00–23:00`).
  - **Top Recurring Hourly Behaviors Leaderboard** automatically surfacing strongest bullish hours, strongest bearish hours, peak volume spikes, and best average net return hours across the selected universe.
  - **Exchange-Level Aggregate Stacked-Bar Breakdown** (green/red/grey candle split, `▲ / ▼ · net`, `avg +Δ% / -Δ%`, total volume, and insight pills).
  - **Expandable Per-Company Matrix** with live search, `min_bars` significance filter, weekday filter, calendar day-type filter (`settlement`, `month_end`, `opex`, `normal`), and direct links to full instrument charts.
- **Automated End-of-Day (EOD) Snapshot Pipeline (`hourly_discovery.py`)**
  - `GET /api/hourly/discovery` — computes live cross-market hourly distributions with memory-efficient SQLAlchemy row streaming (`yield_per`).
  - `POST /api/hourly/run-eod` & `GET /api/hourly/eod-snapshot` — manually generates or inspects the persisted snapshot (`logs/eod_hourly_latest.json`).
  - Integrated into the background daily scheduler (`EMAIL_SCHEDULE_TIME`, default `22:15 CET/CEST`) so the PC automatically saves a fresh end-of-day hourly report even when SMTP email is not configured.
- **Dockerfile & Synology Export Updated:** Bundled `hourly_discovery.py` in both `Dockerfile` and the 1-click Docker ZIP export.
- **Complete Version History (`CHANGELOG.md`)** linked from all three READMEs.

### Changed
- Standardized strategy documentation tone across **`/strategies`**, [`docs/STRATEGIES.md`](docs/STRATEGIES.md), and all three READMEs to clear, professional quantitative terminology while keeping every intuitive explanation and exact mathematical formula.
- Added **`Hourly / Godziny / Stunden`** tab to the main navigation bar (`EN | PL | DE`).

---

## [v6.0] — Investor Zone (10 PIN Profiles), Global Brokers, Gmail EOD & C++20 Engine

### Added
- **Investor Zone (`/investor`) with Role-Based Access Control (10 Profiles)**
  - Slot **#1 (`Master`)**: accesses all 10 profiles, edits names and email addresses, switches directly into any investor view, and sets/resets PINs for all slots.
  - Slots **#2–#10 (`Investors`)**: isolated personal portfolios unlocked by individual PINs.
  - Cryptographic PIN storage via salted **`PBKDF2-HMAC-SHA256` (120,000 iterations)** and constant-time `hmac.compare_digest` verification (plaintext PINs are never persisted).
  - Persistent Flask session secret (`SECRET_KEY` env or gitignored `.session_secret`).
- **Educational Disclaimer Gate (`edu_ack`)** requiring explicit acknowledgment before adding or modifying holdings.
- **33 Global Brokers Directory (`GET /api/brokers`)** grouped by region: USA (8), Europe/Germany/UK (11), Poland (4), Japan & Asia (6), Crypto & Self-Custody (4).
- **Portfolio Mode Overlay on `/home`**
  - Toggle button in the Home control bar activates a **Total Portfolio Summary Banner** (grouped by currency) and per-card badges displaying owned shares, broker, live market value, and unrealized P&L.
- **End-of-Day Gmail Summary Reports (`emailer.py`)**
  - TLS SMTP integration using dedicated Google **App Passwords** (`SMTP_USER`, `SMTP_APP_PASSWORD`).
  - Supports both instant manual dispatch (`POST /api/investor/email-summary`) and scheduled daily delivery (`EMAIL_SCHEDULE_TIME`).
- **C++20 Quantitative Candle Projection Engine (`cpp/candle_engine.cpp`, `cpp/CMakeLists.txt`, `cpp_forecast.py`)**
  - Zero-dependency cache-friendly **Structure of Arrays (SoA)** OHLCV pipeline computing candle geometry, `EMA(9/21)`, `RSI(14)`, `ATR(14)`, pattern recognition (`DOJI`, `HAMMER`, `SHOOTING_STAR`, `BULLISH_ENGULFING`, `BEARISH_ENGULFING`), and **stationary log-return drift + `±1σ·√h` confidence cones** (`+1`, `+5`, `+15` bars) with microsecond timing (`elapsed_us`).
  - Compiled natively inside Docker (`g++ -O3 -std=c++20`) with a transparent, mathematically identical `python-mirror` fallback on development hosts without a C++ compiler.
  - Live projection panel added to **`/strategies`** (`GET /api/instruments/<id>/cpp-forecast?tf=5m`).
- **Technical Guide:** Added [`docs/CPP_ENGINE.md`](docs/CPP_ENGINE.md) covering the 4-stage C++20 pipeline, non-stationarity log-returns, production evolution roadmap (`TA-Lib`, `ONNX Runtime`, `XGBoost`, `Eigen`, `libcurl`), RBAC security, and Gmail SMTP setup.

### Fixed
- Upgraded SQLAlchemy 2.x tuple bind in `_build_portfolio_payload` to `bindparam("ids", expanding=True)` for reliable multi-instrument portfolio valuation.

---

## [v5.2] — Global Markets (58 Assets), Crypto 24/7, Star Pins & Daily DB Stats

### Added
- **Crypto 24/7 Support:** Added `BTC-USD`, `ETH-USD`, and `SOL-USD` with dedicated UTC 24/7 session handling and filter tab.
- **Asia, Middle East, China & ETF Expansion (58 Total Public Instruments):** Added `7203.T` (Toyota/TSE), `005930.KS` (Samsung/KRX), `2222.SR` (Saudi Aramco/Tadawul), `0700.HK` (Tencent/HKEX), and **`IBB`** (`iShares Biotechnology ETF`). Added timezone and benchmark routing for China A-shares (`.SS`/`.SZ`), HKEX, TSE, KRX, and Tadawul.
- **Star-Pin Charts (`★` / `☆`) on `/home`:** Persistent pinning (`instruments.pinned` + `POST /api/instruments/<id>/pin`) placing starred cards directly below the Spotlight Top Mover.
- **Daily Database Ingestion Stats (`GET /api/db/today`):** Live summary strip on `/home` and KPI card on `/synology` tracking candles saved today (`1m/5m/15m/1h`), phone vs API pull split, active symbols, logs, and archive total.
- **Interactive Strategy Formulas (`EN / PL / DE`)** on `/strategies` and [`docs/STRATEGIES.md`](docs/STRATEGIES.md) with live global asset test matrix (`BABA`, `600519.SS`, `0700.HK`, `IBB`, etc.).

### Changed
- Set **English (`EN`)** as the default interface language while retaining instant `EN | PL | DE` switching.

---

## [v5.1] — Compact Data Flow Accordion, Options / `HEBEL` & Stock Clock One v2.0.0

### Added
- **Compact Collapsible Data Flow Accordion** on `/home` showing live phone-to-NAS vs server-pull routing without cluttering the viewport.
- **3-Word Stacked Header Logo (`Stock / Market / Tracker`)** saving horizontal navigation space.
- **Options / German Warrant `HEBEL` Sentiment Card** (`/api/instruments/<id>/options`) integrating Yahoo Options v7 (US/ETFs/ADRs) and Onvista Warrants (German DAX stocks like `RHM.DE`, `SAP.DE`).
- **Stock Clock One v2.0.0 Companion Sync** with persistent `PC/NAS` connection badge and synchronized 58-instrument public watchlist (`watchlist_items_v4`), verified on Samsung Galaxy S20 FE (`SM-G781B`).
- **Architecture Documentation:** Added [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) with Mermaid sequence, ER, and state-machine diagrams plus complete MariaDB column dictionary.

---

## [v5.0] — DAX 40 Expansion, Multi-Chart Cards, Spotlight Mover & Synology Hub

### Added
- **20 Largest German DAX 40 Stocks (XETRA)** bringing the public watchlist from 30 to 50 instruments (`SAP.DE`, `SIE.DE`, `ALV.DE`, `RHM.DE`, etc.).
- **Selectable Card Visualizations** on `/home`: **Bars**, **Donuts**, and **Columns**.
- **Configurable Grid Density:** `1 col`, `2 col`, and `3 col` layouts (with expanded metrics in 1- and 2-column views).
- **Sticky Top Mover Spotlight Card** pinned above the grid based on active sort metric (`Session %`, `1h %`, `5m %`, `1m %`).
- **`MAX / MIN` Annotated Sparklines** on every card.
- **Custom Drag-and-Drop Watchlist Ordering** on `/sources` (`sort_order` + `POST /api/instruments/reorder`).
- **Synology NAS & MariaDB Hub (`/synology`):** Table/size browser, log/backup viewer, and 1-click exports (**CSV `.zip`**, **`REPLACE INTO` `.sql` dump**, clean **Docker `.zip`** without `.env`).

---

## [v4.0] — Quantitative Strategy Lab (A–D), Session Calendar & Interactive Guide

### Added
- **Strategy Lab (`/strategies`)** inspired by [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest):
  - **Module A (Claude Style):** Hourly rule paper tester with zero look-ahead bias, transaction cost deduction (bp), stop-loss, and rolling `ACTIVE`/`PAUSED` safety switch.
  - **Module B (Gemini Style):** Daily `IBS` (Internal Bar Strength) and `ATR(20)` adaptive stop scanner with gap-down risk note.
  - **Module C (Grok Style):** `SMA 50 / 150 / 200` regime score and allocation guide.
  - **Module D (ChatGPT Style):** 30-minute Opening Range Breakout (`ORB 30m`) + Data Quality Gate.
- **Exchange Session Calendar (`/calendar`):** Interactive historical date browser highlighting settlement days (`5/10/15/20/25/30`), month-end rebalancing, and 3rd-Friday OpEx.
- **Comprehensive User Guide (`/guide`):** Documentation of live telemetry, `Cycle #N`, exchange candle counts (`~470` GPW vs `390` US regular), and `candle_uid` schema.
- **Phase Dates & Timezone Accuracy** inside `/details`.

---

## [v3.0] — Silent Launcher, Live Telemetry Bar, Knowledge Base & i18n

### Added
- **Silent Windows Startup (`start_silent.vbs`, `start.bat`, `stop.bat`):** Runs Waitress WSGI + background collector invisibly via `pythonw.exe` without keeping a console window open.
- **Live Telemetry Top Bar & Log Drawer:** Real-time collector status LED, `Cycle #N` counter, countdown, and expandable searchable log terminal (`All / OK / Errors / Phone`).
- **Statistics & Knowledge Base (`/stats`):** Progressive summaries across **Previous Trading Day**, **7 Days**, and **30 Days** with volume and hourly rhythm charts.
- **Trilingual UI (`EN | PL | DE`)** via `static/i18n.js`.
- **Public Watchlist Reset:** Replaced private test tickers with top **20 US (NYSE/NASDAQ)** and **10 Polish (GPW)** equities for public release.

---

## [v2.0] — Multi-Timeframe Aggregation, Benchmarks, A–Z Navigation & Single-Fetch Ingest

### Added
- **Deterministic Candle Signature (`candle_uid`)** (`YYYYMMDD-HHMM-VENUE-SYMBOL-TF`) guaranteeing idempotent, duplicate-free ingestion across PC, Synology NAS, and phone.
- **Live Session Mode (`PRE-MARKET` + `REGULAR` + `AFTER-HOURS`)** alongside **Rolling Window Mode** (`last N bars`).
- **Benchmark Index Relative Strength** (`NASDAQ ^IXIC`, `DAX ^GDAXI`, `WIG20`).
- **Alphabetical `A–Z + Other` Instrument Selector** replacing wrapped ticker buttons.
- **Single-Fetch Phone Bridge (`POST /api/ingest`):** Automatically pauses direct API polling for symbols actively pushed by Stock Clock One.
- **Multi-Source Comparison View (`/compare`)** highlighting cross-venue price spreads in matching currencies.

---

## [v1.0] — Foundation & Reliable Market Data Collector

### Added
- Initial **Flask + MariaDB** architecture with `1m / 5m / 15m / 1h` candle storage and REST endpoints.
- **Synchronized Countdown Bars** tracking seconds remaining until the close of each timeframe candle.
- **Multi-Source Parsers:** Support for Yahoo Finance Chart v8, Deutsche Börse (both Xetra and Frankfurt bid/ask layouts), and TradingView quote feeds.
- **Instrument Audit Timestamps**, rolling descending quote numbering, bid/ask spread visibility, and resilient collector reconnection handling.
- **Alphabetical Home Start Screen** and source management panel (`/sources`).
