# Stock Market Tracker (v6.11)

> 🌍 **Languages:** **English** *(Primary)* · [Polski (README.pl.md)](README.pl.md) · [Deutsch (README.de.md)](README.de.md)
> 📐 **Architecture & DB:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 📊 **Strategies:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **C++20 & Investor Zone:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md) · 🕯️ **Pattern Roadmap:** [docs/PATTERN_ROADMAP.md](docs/PATTERN_ROADMAP.md) · 📜 **Release History:** [CHANGELOG.md](CHANGELOG.md)
> Built-in UI language switcher: **`EN | PL | DE`** (defaults to **English**).

**See *when* markets actually move — not just where they closed.**
Stock Market Tracker is a self-hosted **Flask + MariaDB + Waitress + C++20** market intelligence platform built for traders, learners, and engineers who want full ownership of their historical intraday data, **private multi-user portfolio workspaces**, and **statistical time-of-day clarity** across **61 global instruments** (USA, Germany DAX 40 with **live Deutsche Börse XETR/XFRA enrichment**, Poland GPW, Crypto 24/7, **Gold & Crude Oil Futures**, Japan, Korea, Hong Kong, Saudi Arabia & iShares Biotech ETF `IBB`).

---

## What's New in v6.11 *(completes `v6.6 → v6.11` modular pattern roadmap)*
- **C++20 ZigZag Pivot & Fibonacci Engine (`cpp/zigzag_engine.hpp`, `cpp/zigzag_scanner.cpp`, `zigzag_scanner.py`):** detects **classic chart structures** (*Double Top/Bottom*, *Head & Shoulders / Inverse H&S*, *Ascending/Descending/Symmetrical Triangles*) and **harmonic Fibonacci patterns** (*AB=CD*, *Gartley*, *Bat*) in **`50–82 µs`** (`test_zigzag.exe`: **20/20 passed, `64 µs` on 2000 bars**).
- **4th Opt-In MIT Module & Chart Polyline Overlay:** added **`zigzag_fibonacci`** (default **OFF**, dynamic **`0/4` ↔ `4/4`** badge in `static/modules.js`), **`📐 ZigZag / Fib`** tab inside `#pat-panel` (`Dev %`, `Fib Tol`, ratio chips), and toggleable **`📐 ZigZag`** polyline + H/L pivot overlay on `canvas#candle-chart`.

### Previous Highlight — v6.10
- **Non-Spammy Live Pattern Monitor (`pattern_alerts.py`):** watches only **newly closed `5m / 15m / 1h` candles** for trend-matched patterns (`score ≥ 60`), **deduplicated strictly by `candle_uid`** (`OrderedDict`, max 4096 keys) with silent startup seeding and zero duplicate alerts.
- **`PATTERNS` Live Log Filter & Opt-In EOD Email Digest:** added localized **`PATTERNS` (`Formacje` / `Muster`)** filter in the top live ticker drawer, `GET /api/patterns/monitor/status`, `POST /api/patterns/monitor/check`, and an optional *Detected Candlestick Patterns* section in Gmail EOD summaries (`emailer.py`) sent **only** to profiles opted into `candlestick_ohlc_bak`.

### Previous Highlight — v6.9
- **Opt-In MIT Modules Panel (`🧩` in topbar, `static/modules.js`, `GET/POST /api/modules`):** every conceptually inspired open-source feature now defaults to **OFF** and can be toggled individually with explicit GitHub source links & MIT license badges (`revelio_signals`, `candlestick_ohlc_bak`, `motivewave_trend`), saved in `investor_profiles.prefs_json` (for PIN-logged-in users) or `localStorage`.
- **Cross-Market `/patterns` Scanner & C++20 `--batch` Mode:** scans all **61 active assets in one pass** (~`187 ms` end-to-end) via `GET /api/patterns/scan` with `TF`, `Trend`, `Direction`, `Market`, `Min Score`, and `Trend-matched` filters — plus an opt-in gate when disabled.
- **Toggleable `▲/▼ Patterns` Chart Markers:** optional overlay button on `canvas#candle-chart` inside `/instrument/<id>` (defaults OFF) drawing emerald `▲` / crimson `▼` triangles + confluence score labels.

### Previous Highlight — v6.8
- **C++20 Historical Effectiveness Engine (`cpp/pattern_backtest.hpp`, `cpp/pattern_backtest.cpp`):** evaluates all 35 patterns over up to **`5000` bars** (`487 µs`!) with **Welford online mean/variance**, **`+1 / +5 / +15` hit rates & returns**, **`MFE / MAE`**, **`+5` one-sample `t-stat`**, and **`all` / `trend_matched` / `vol_confirmed`** cohort splits — plus `n < 10` low-confidence guards and neutral `|Δ%|` handling.
- **Lazy-Loaded UI & Unit Tests:** added `Recent | Effectiveness` tabs inside `#pat-panel` (`GET /api/instruments/<id>/patterns/backtest`), CTest **`cpp/tests/test_backtest.cpp`** (**43/43 passed**), and screenshot `docs/screenshots/cpp_patterns_backtest.png`.

### Previous Highlight — v6.7
- **Shared C++20 Pattern Library (`cpp/pattern_library.hpp`):** expanded from `21` → **`35` classical 1/2/3/5-bar patterns** with `O(N)` `EMA(20/50)`, `SMA(50/200)`, Wilder `ATR(14)`, volume confirmation (`Vol ≥ 1.2× SMA20`), and **composite `0–99` confluence scoring** — **33–90 µs** pure engine runtime on up to 1200 bars.
- **Trend Switcher, Unit Tests & Safe Fallback:** added `EMA 20/50 | SMA 50/200` toggle + score/volume pills in `#pat-panel` (`?trend=ema|sma&min_score=N`), synced Python fallback, and CTest-integrated **`cpp/tests/test_patterns.cpp`** (**43/43 passed, 35/35 coverage**).

### Previous Highlight — v6.6
- **Lightweight C++20 Candlestick Pattern Preview (`cpp/pattern_monitor.cpp`, `pattern_monitor.py`):** clean-room native engine with `1.5s` subprocess timeout, `60s` bounded cache, automatic Python fallback, and zero DB impact.
- **Lazy-Loaded UI Panel & Modular Roadmap:** collapsible `#pat-panel` on `/instrument/<id>` (`GET /api/instruments/<id>/patterns?tf=15m`) with `1m` noise warning, `/docs#candlestick-patterns` documentation, MIT conceptual reference notices in `LICENSE`, and the modular **[`v6.6` → `v6.11` roadmap](docs/PATTERN_ROADMAP.md)**.

### Previous Highlight — v6.5
- **Live Deutsche Börse (`XETR` / `XFRA`) Feed for all 20 DAX Stocks:** verified ISIN backfill (e.g., Rheinmetall `RHM.DE` → `DE0007030009`), official day change & turnover, `equity_key_data` fundamentals, automatic **Yahoo vs XETRA close-mismatch warning**, and 1-click live venue tracking for `/compare`.
- **Hourly Distribution Bar Counts:** taller `20px` stacked bars with exact candle counts printed in crisp black font centered inside each segment (keeping all table columns intact).
- **Clickable `candle_uid` Preview & Single-Page `/docs`:** click any signature in column 2 of the candle table to inspect a proportional OHLC SVG candlestick modal; circled **`i`** icons open anchored sections of the comprehensive `/docs` reference page in a new tab.

---

## Why Stock Market Tracker? (Core Strengths)

### 1. Flagship Feature — Cross-Market Hourly Distribution Analysis (`/hourly`)
Most quote apps show a single daily percentage and throw away the intraday rhythm. **Stock Market Tracker turns every collected candle into a living time-of-day map:**
- **Dual-clock precision:** inspect every trading hour simultaneously in **Warsaw time (CET/CEST)** and the **exchange's local time** (`NY`, `DE`, `PL`, `UTC`, `TYO`, `RUH` — DST-safe).
- **Exact `% Share` & `100.0%` Total row:** see immediately what percentage of a day's or week's candles belong to each hour on the right side of every table, summed cleanly to **`100.0%`** with total candle counts, weighted net return, and cumulative volume at the bottom.
- **Automatic pattern discovery:** every day at `22:15 CET/CEST` (or on demand), the PC/server runs an automated End-of-Day scan across **all exchanges and instruments**, surfacing the strongest bullish hours, bearish hours, volume spikes, and highest net-return windows — filterable by weekday, calendar event (`OpEx`, `month-end`, `settlement`), and minimum candle count.

### 2. Personal PIN Workspaces & Saved User Data (`/investor`)
Turn one shared Synology NAS or desktop instance into a **10-user private analytical suite**:
- **10 PIN-protected profiles** (`Slot #1 Master` + 9 independent investor accounts) hashed with salted `PBKDF2-HMAC-SHA256` (120,000 iterations).
- **Per-user saved preferences:** once logged in with a PIN, your **starred/pinned charts (`★`)**, preferred **chart style (Bars / Donuts / Columns)**, **grid density (`1 / 2 / 3 col`)**, **sort order**, **market filter**, **Spotlight toggle**, and **collapsible/sticky deck state** are automatically saved in your profile in MariaDB and restored every time you return.
- **Live action log transparency:** every profile action (login, switch, preference save, star pin, holding edit/delete) is logged in real time to the top live ticker bar and Logs drawer.
- **Your own holdings across 33 global brokers:** after acknowledging the educational disclaimer, enter shares, broker, and average cost to activate **Portfolio Mode** directly across `/home` cards and optional daily **Gmail EOD summary emails**.

### 3. Native C++20 Quantitative Engine (`cpp/`)
Under the hood, Stock Market Tracker includes a **zero-dependency C++20 suite** (`candle_engine.cpp`, `hourly_stats.hpp`, `pattern_scanner.hpp`, `hourly_analyzer_cli.cpp`) using cache-friendly Structure-of-Arrays (SoA) layouts for microsecond candle geometry, `EMA(9/21)`, `RSI(14)`, `ATR(14)`, Bollinger Bands, MACD, Stochastic `%K/%D`, VWAP, OBV, risk metrics (`Sharpe`, `Sortino`, `Max Drawdown`, `Calmar`), multi-bar candlestick pattern detection, and stationary log-return ±1σ volatility cones (`+1 / +5 / +15` bars).

### 4. How the Application Works (End-to-End)
1. **Collect once, serve everywhere:** Either your desktop/Synology server pulls OHLCV candles from public portals (`Yahoo Finance`, with `Deutsche Börse`, `TradingView`, and `onvista` fallbacks), **or** the companion Android app (**Stock Clock One v2.0.0**) pushes updates over LAN and automatically pauses redundant server polling.
2. **Store permanently in MariaDB:** Every `1m`, `5m`, `15m`, and `1h` bar receives a deterministic unique UID (`candle_uid`) so your historical knowledge base grows cleanly day by day without duplicates.
3. **Discover patterns & personalize:** Browse the collapsible/sticky live `/home` overview, jump into **`/hourly`** for time-of-day distributions, inspect **`/details`** for full charts and live German `HEBEL` / Yahoo Options sentiment, test frameworks in **`/strategies`**, or switch on **`Portfolio Mode`** inside **`/investor`**.
4. **Stay transparent & educational:** A global footer on every page links directly to **`/legal`**, which explains educational usage boundaries, error risk, and summarized Terms of Use with direct links to every upstream data provider.

---

## Screenshots

| Live Overview (English default, 3-word logo, Saved Today pill, ★ Pins, 3-col MAX/MIN) | Expanded Data Flow Accordion + Rich 2-col Donut View |
| :---: | :---: |
| ![Live Overview](docs/screenshots/home_overview.png) | ![2-Col Donut View](docs/screenshots/home_donuts_2col.png) |

| Rheinmetall (`RHM.DE`) — Live Deutsche Börse (`XETR` / `XFRA`) + Key Data | Hourly Distribution Bars (`20px` + Centered Candle Counts) |
| :---: | :---: |
| ![Rheinmetall Deutsche Börse](docs/screenshots/rheinmetall_deutsche_boerse.png) | ![Hourly Bar Counts](docs/screenshots/hourly_bars_counts.png) |

| C++20 Candlestick Pattern Preview (`RHM.DE`, `EMA20/50`) | Single-Page Documentation (`/docs#candle-table`) |
| :---: | :---: |
| ![C++20 Pattern Preview](docs/screenshots/cpp_patterns_preview.png) | ![Docs Reference](docs/screenshots/docs_candle_table.png) |

| Clickable `candle_uid` OHLC Modal | Synology NAS & MariaDB Hub (Saved Today + Exports) |
| :---: | :---: |
| ![Candle UID Modal](docs/screenshots/candle_uid_modal.png) | ![Synology Hub](docs/screenshots/synology_hub.png) |

| Details View (`RHM.DE`) with Live Onvista `HEBEL` Card | Synology NAS & MariaDB Hub (Saved Today + Exports) |
| :---: | :---: |
| ![Details Options HEBEL](docs/screenshots/details_hebel.png) | ![Synology Hub](docs/screenshots/synology_hub.png) |

| Stock Clock One v2.0.0 on Samsung Galaxy S20 FE (`SM-G781B`) — Live `PC/NAS` Link Pill |
| :---: |
| <img src="docs/screenshots/stock_clock_one_s20.png" width="640" alt="Stock Clock One v2.0.0 on Samsung Galaxy S20 FE" /> |

| Investor Zone (`/investor`) — 10 PIN Profiles & Portfolio Mode | Strategy Lab (`/strategies`) — C++20 Projection Engine |
| :---: | :---: |
| ![Investor Zone](docs/screenshots/investor_zone.png) | ![Strategy Lab C++20](docs/screenshots/strategies_playbook.png) |

| Hourly Distribution & Pattern Analysis (`/hourly`) — Exchange Aggregates & Leaderboard |
| :---: |
| ![Hourly Pattern Analysis](docs/screenshots/hourly_analysis.png) |

---

## Release Highlights

### v6.4
- **Master-Only Starter Data Management (`/sources`, `/investor`):** Only **Master (Slot #1)** can remove or restore the full starter dataset (61 stocks, ETFs, crypto, gold & oil) or stop/start background collection (`HTTP 403` enforced for Slave profiles). Removing asks whether to keep collecting silently in the background or pause; restoring asks whether to merge with custom instruments or save a dated JSON backup (`logs/backups/`) first without ever deleting candle history.
- **Gold & Crude Oil Futures (`GC=F`, `CL=F`, `BZ=F`):** Added to the starter catalog with a dedicated **`Commodities (Gold/Oil)`** filter tab on `/home`.
- **Per-Source `Show` & `Collect (BG)` Switches:** Independent toggles let logged-in users display an instrument without collecting, or collect silently while hidden from `/home`.

### v6.3
- **Per-Profile Saved Workspace:** Starred symbols (`★`), chart style (`bars`/`donuts`/`columns`), grid (`1/2/3 col`), sort mode, market filter, Spotlight, and deck state persist per PIN profile in MariaDB (`investor_profiles.prefs_json`) with live log events in the top ticker bar.
- **`% Share` Column & `100.0%` Total Row on `/hourly` and `/details`:** Displays every hour's exact percentage share of total candles on the right side and a bottom total row summarizing total candles, weighted net return, volume, and `100.0%`.
- **Global Educational Disclaimer Footer & `/legal` Subpage:** Permanent footer on every page linking to `/legal`, featuring concise summaries and direct official links to **Yahoo Finance**, **TradingView**, **Deutsche Börse / Xetra**, and **onvista** Terms of Use.
- **Expanded Product Documentation (EN / PL / DE):** Clear narrative overview highlighting Hourly Distribution Analysis and multi-user PIN workspaces.
- **C++20 Toolchain Verified Locally:** Compiled and benchmarked with Clang/LLVM-MinGW (`-O3 -std=c++20`).

### v6.2
- **Expanded C++20 Quantitative Suite (`cpp/`):** Added `hourly_stats.hpp`, `pattern_scanner.hpp`, `hourly_analyzer_cli.cpp`, updated `CMakeLists.txt` & `Dockerfile`, and added `.gitattributes` so GitHub Linguist accurately reports C++ share (`~5.4%`).
- **Collapsible & Sticky Control Deck on `/home`:** Compact trigger bar with **`▾ Hide / ▸ Show`** and **`📌 Sticky`** controls persisted in `localStorage`.
- **Dual-Clock `Warsaw PL · Local Time` on `/hourly`:** DST-safe local exchange time (`NY`, `DE`, `PL`, `UTC`, `TYO`, `RUH`) directly beside `Hour (PL)`.

### v6.1 & v6.0
- Dedicated `/hourly` discovery page + automated EOD snapshots (`logs/eod_hourly_latest.json`) + full [CHANGELOG.md](CHANGELOG.md).
- Investor Zone (`/investor`) with 10 PIN profiles, 33 global brokers, Portfolio Mode overlay on `/home`, Gmail EOD SMTP summaries, and `cpp/candle_engine.cpp` projection engine.

---

## Single-Fetch Data Flow Architecture

```mermaid
flowchart LR
  PH["📱 Stock Clock One v2.0.0\n(Samsung Galaxy S20 FE)"] -->|"LAN / USB POST /api/ingest\n(Auto-pauses API pull 180s)"| DB["🗄️ MariaDB · Synology NAS\n(Waitress WSGI + Flask)"]
  API["🌐 Yahoo Finance · Deutsche Börse · Onvista · TV"] -->|"Fallback HTTP Pull\n(Only when phone idle)"| DB
  DB --> UI["💻 Web Dashboard (EN / PL / DE)\n★ Pins · Daily DB Pill · HEBEL · Strategy Lab"]
```

> See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the **sequence diagram**, **collector state machine**, **ER diagram**, **column-by-column DB dictionary**, and **Options / HEBEL pipeline**.

---

## Default Global Watchlist (58 Public Instruments)

| Region / Group | Count | Tickers |
| --- | ---: | --- |
| **USA (NYSE / NASDAQ)** | 20 | `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ` |
| **Germany (DAX 40 / XETRA)** | 20 | `SAP.DE`, `SIE.DE`, `ALV.DE`, `DTE.DE`, `AIR.DE`, `MBG.DE`, `BMW.DE`, `VOW3.DE`, `MUV2.DE`, `DB1.DE`, `BAS.DE`, `BAYN.DE`, `IFX.DE`, `ADS.DE`, `DHL.DE`, `EOAN.DE`, `RWE.DE`, `RHM.DE`, `MRK.DE`, `BEI.DE` |
| **Poland (GPW Warsaw)** | 10 | `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `SPL.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA` |
| **Crypto (24/7 UTC)** | 3 | `BTC-USD`, `ETH-USD`, `SOL-USD` |
| **Asia / Middle East / ETF** | 5 | `7203.T` (Toyota), `005930.KS` (Samsung), `2222.SR` (Saudi Aramco), `0700.HK` (Tencent), `IBB` (iShares Biotechnology ETF) |

> **What happens if you add a Chinese stock (`0700.HK`, `600519.SS`, `BABA`) or `IBB` (iShares Biotech ETF)?**
> Tested live! All load immediately via Yahoo Chart API v8 with proper local timezone, benchmark index (`^HSI`, `000001.SS`, `^IXIC`), and currency (`HKD`, `CNY`, `USD`). US-listed ADRs (`BABA`) and ETFs (`IBB`) even display **live Yahoo Options OI** (verified: `BABA` P/C `0.65`, `IBB` P/C `1.24`). See [docs/STRATEGIES.md](docs/STRATEGIES.md).

---

## Quick Start

### 1. Docker / Synology NAS (Recommended 24/7)

```bash
cp .env.example .env
# Edit .env with your MariaDB password (never commit .env!)
docker compose up -d --build
```

### 2. Local Windows (Silent Mode)

1. Copy `.env.example` to `.env` and configure MariaDB credentials.
2. `pip install -r requirements.txt`
3. Double-click `start.bat` (starts MariaDB + `pythonw.exe` silently; `stop.bat` stops it).

### 3. Build C++20 Engine Locally

```bash
cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/build
```

### 4. Tests

```bash
python tests/smoke_test.py
```

---

## Educational Disclaimer, Model Caveats & Upstream Data Terms

Stock Market Tracker is strictly for **educational, research, and personal software engineering purposes**. Calculations, projections, and signals may contain errors and are **not financial advice**.

> **Important caveats for the 4 adapted AI strategies** (from [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest), read full list in [docs/STRATEGIES.md](docs/STRATEGIES.md#assumptions-model-limitations--backtest-caveats) and inside `/strategies` & `/legal`):
> - **A backtest is not a promise.** Three of the four original contest strategies used leverage (up to `1:30`), which can cause fast losses.
> - **Fixed spreads, zero slippage & fee sensitivity** — doubling FX commission/spread sharply reduces small-edge results (negative near `4×`).
> - **No dividends** on S&P 500 / `QQQ` benchmarks; **in-sample fitting** (2012–2020); **LLMs had post-2020 training text** despite no price series after 2020.
> - **Gemini gap-down sizing risk** (limit checked on `Close`, order filled on next `Open`; rare `High == Low` day holds 3 days instead of 2).
> - **Edges fade** — one of Claude's 3 contest trades stopped working in 2022 and was paused by its safety switch.

Market data depends on publicly accessible third-party portals (`Yahoo Finance`, `TradingView`, `Deutsche Börse / Xetra`, `onvista`) and remains subject to their respective Terms of Use — see the built-in **`/legal`** page inside the app for summarized clauses and direct official links.

## License & Credits

Licensed under the **[MIT License](LICENSE)** (`Copyright (c) 2026 ostrowto`).
Quantitative strategy concepts adapted from [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest) (**MIT License**, `Copyright (c) 2026 Revelio-Trading`) — full third-party notice preserved in [LICENSE](LICENSE).

## Companion App: Stock Scanner (Android, Camera OCR)

Each user profile (slots `1–10` + PIN) can scan broker holdings directly from another phone (**Revolut, Trading 212, XTB, Saxo Bank, Universal**) using **[ostrowto/stock-scanner](https://github.com/ostrowto/stock-scanner)** (on-device CameraX + ML Kit OCR, connected via `/api/v1/hub/*` and `/api/investor/positions/batch`).
Features include **per-position color-coded scan/save feedback**, an in-memory **scan & save activity log** (with server match status per holding), **duplicate-ticker detection with one-tap removal**, and **local-only OCR privacy**.
Full Polish guide (purpose, setup, and how to contact the author for test packages / APK): **[docs/STOCK_SCANNER_GUIDE.md](docs/STOCK_SCANNER_GUIDE.md)**. Web overview: `/investor/scanner` · In-app docs: `/docs#stock-scanner` · Guide: `/guide#stock-scanner`.

Built with **Antigravity (Google DeepMind)**.
