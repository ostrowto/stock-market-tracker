# Stock Market Tracker (v5.1)

> 🌍 **Languages:** **English** · [Polski (README.pl.md)](README.pl.md) · [Deutsch (README.de.md)](README.de.md)
> 📐 **Deep Dive:** [Architecture, DB Dictionary & Mobile Test Report (docs/ARCHITECTURE.md)](docs/ARCHITECTURE.md)
> Built-in UI language switcher: **`PL | EN | DE`** right in the top navigation bar.

A self-hosted **Flask + MariaDB + Waitress** live market tracker, phone-to-NAS collector hub (**Stock Clock One v2.0.0**), **Options / German Warrant `HEBEL`** sentiment viewer, and intraday behavioral knowledge base.
It collects OHLCV candles (`1m`, `5m`, `15m`, `1h`) via lightweight direct JSON APIs (no browser scraping!), tracks full trading sessions including **US PRE-MARKET and AFTER-HOURS**, compares stocks against their benchmark index (`NASDAQ`, `S&P 500`, `DAX`, `WIG20`), visualizes **Data Flow** in a compact collapsible accordion, and lets you export your entire MariaDB archive from the **Synology Hub** in one click.

---

## Screenshots

| Live Overview (3-word logo, compact Data Flow bar, 3-col & MAX/MIN Sparklines) | Expanded Data Flow Accordion + Rich 2-col Donut (`Torciki`) View |
| :---: | :---: |
| ![Live Overview](docs/screenshots/home_overview.png) | ![2-Col Donut View](docs/screenshots/home_donuts_2col.png) |

| Details View (`RHM.DE`) with Live Onvista `HEBEL` Card | Synology NAS & MariaDB Hub (CSV / SQL / Docker Exports) |
| :---: | :---: |
| ![Details Options HEBEL](docs/screenshots/details_hebel.png) | ![Synology Hub](docs/screenshots/synology_hub.png) |

| Stock Clock One v2.0.0 on Samsung Galaxy S20 FE (`SM-G781B`) — 50 Public Stocks & Live `PC/NAS` Link Pill |
| :---: |
| <img src="docs/screenshots/stock_clock_one_s20.png" width="640" alt="Stock Clock One v2.0.0 on Samsung Galaxy S20 FE" /> |

---

## Single-Fetch Data Flow Architecture

When an always-on desk phone running **Stock Clock One v2.0.0** feeds quotes over LAN or USB (`POST /api/ingest`), the server automatically pauses direct API polling for those symbols (`COLLECTOR_MODE=auto`, `INGEST_PAUSE_SECONDS=180`). Sources are polled **only once** (avoiding rate limits) and the host PC stays in **Standby**.

```mermaid
flowchart LR
  PH["📱 Stock Clock One v2.0.0\n(Samsung Galaxy S20 FE)"] -->|"LAN / USB POST /api/ingest\n(Auto-pauses API pull 180s)"| DB["🗄️ MariaDB · Synology NAS\n(Waitress WSGI + Flask)"]
  API["🌐 Yahoo Finance · Deutsche Börse · Onvista · TV"] -->|"Fallback HTTP Pull\n(Only when phone idle)"| DB
  DB --> UI["💻 Web Dashboard (PL / EN / DE)\n3-Word Logo · Collapsible Data Flow · HEBEL · Synology Hub"]
```

> See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full **sequence diagram**, **collector state machine**, **ER diagram**, **column-by-column DB dictionary**, and **Options / HEBEL pipeline**.

---

## Database Schema Overview (MariaDB)

```mermaid
erDiagram
  instruments ||--o{ candles : "has OHLCV bars"
  instruments {
    int id PK
    varchar name
    varchar symbol
    varchar isin
    varchar mic
    varchar exchange
    varchar source
    varchar currency
    int sort_order
    datetime last_ingest_at
  }
  candles {
    int id PK
    varchar candle_uid UK "YYYYMMDD-HHMM-MIC-SYMBOL-TF"
    int instrument_id FK
    varchar timeframe "1m | 5m | 15m | 1h"
    datetime bucket_start "UTC naive"
    float open
    float high
    float low
    float close
    float volume "NULL if unavailable"
    int direction "2=up, 1=down, 0=flat"
    float change_pct
    varchar session_tag
    varchar ingest_origin "pull | stockclockone"
  }
  logs {
    int id PK
    int log_no_day
    datetime occurred_at "UTC naive"
    varchar source
    text description
    varchar status
  }
```

### Unique Deterministic Candle Signature (`candle_uid`)

```text
20261229-1530-XNAS-AAPL-1m
└─ UTC Date ─┘ └Time┘ └MIC┘ └Ticker┘ └TF┘
```

Prevents duplicates across PC, Synology NAS, and phone feeds while making CSV/Excel exports easy to join.

---

## Key Features (v5.1)

- **Compact Top Bar & Stacked 3-Word Logo:** `Stock / Market / Tracker` stacked vertically next to the icon to save horizontal navigation space across all pages.
- **Collapsible Data Flow Accordion (`/home`):** Slim single-row summary bar by default (~34 px tall); click to expand the full animated `Stock Clock One ↔ MariaDB · Synology ↔ Market APIs` diagram (mirrors the collapsible live Logs drawer!).
- **Live Options & German Warrant `HEBEL` Card (`/details`):**
  - **German stocks (`.DE` / `.F` / `XETR`):** Live **Onvista Derivatives API** — `CALL / PUT` warrant counts, P/C ratio, dominant side, and highest **Call/Put leverage (`HEBEL`) + strike**.
  - **US stocks (`NASDAQ` / `NYSE`):** Live **Yahoo Finance v7 Options Chain** — `CALL / PUT` Open Interest & Volume, P/C ratio, dominant side, and top strikes.
  - 15-minute server-side cache prevents excessive upstream calls.
- **Stock Clock One v2.0.0 (Android Companion App):**
  - Bumped to **`versionCode = 2`, `versionName = "2.0.0"`**.
  - **Always-visible symbolic `PC/NAS` pill** anchored at top-center of the main screen (`PC/NAS OFF`, `PC/NAS •`, `→ NAS`, `→ NAS N`, `PC/NAS !`).
  - Preloaded with the **exact same 50 public stocks** (`watchlist_items_v3`) matching the web tracker for clean 1:1 testing.
- **Flexible `/home` Dashboard Controls:**
  - **Column switcher:** `1 col` | `2 col` | `3 col` (1-col & 2-col expand `Prev Close`, `Day Low / High`, `Win Δ%`, `Avg ▲ / ▼`, taller sparklines).
  - **Sparklines with `MAX` / `MIN` labels** and dashed reference lines on every card.
  - **Timeframe chart style switcher (`1m / 5m / 15m / 1h`):** `Bars` | `Donuts` (SVG rings) | `Columns`.
  - **Sort modes:** `Custom order (/sources)`, `A–Z`, `Biggest Session %`, `Biggest 1h %`, `Biggest 5m %`, `Biggest 1m %`.
  - **Sticky Spotlight Top Mover card** pinned above the grid (toggleable).
- **Custom Watchlist Ordering (`/sources`):** Drag-and-drop rows (`⠿`) or `↑ / ↓` buttons persisted in MariaDB (`POST /api/instruments/reorder`).
- **Synology NAS & MariaDB Hub (`/synology`):** DB stats, safe `logs/` & `backups/` browser, and **3 one-click exports** (no secrets ever included): **CSV Archive (`.zip`)**, **MariaDB SQL Dump (`.sql`, batched `REPLACE INTO`)**, **Synology Docker Pack (`.zip`, excludes `.env`)**.
- **Preloaded Public Watchlist (50 stocks):**
  - **20 US (NYSE / NASDAQ):** `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ`
  - **20 Germany (DAX 40 / XETRA):** `SAP.DE`, `SIE.DE`, `ALV.DE`, `DTE.DE`, `AIR.DE`, `MBG.DE`, `BMW.DE`, `VOW3.DE`, `MUV2.DE`, `DB1.DE`, `BAS.DE`, `BAYN.DE`, `IFX.DE`, `ADS.DE`, `DHL.DE`, `EOAN.DE`, `RWE.DE`, `RHM.DE`, `MRK.DE`, `BEI.DE`
  - **10 Poland (GPW Warsaw):** `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `SPL.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA`
- **Fast Stale-While-Revalidate Caching:** `/api/overview` serves 50 stocks in **~43 ms** from warm cache.

---

## Test Environment & Verification Matrix

| Component | Verified Configuration |
| --- | --- |
| **Host PC** | Windows workstation · Waitress WSGI (`pythonw.exe` silent launcher) on port `5050` |
| **Database** | MariaDB `13.1.2-MariaDB` (`53,750+` candles, `~14.6 MB`) |
| **Companion Phone** | **Samsung Galaxy S20 FE** (`SM-G781B`) · **Stock Clock One v2.0.0** (`versionCode = 2`) |
| **USB Test Bridge** | `adb reverse tcp:5050 tcp:5050` → `http://127.0.0.1:5050/api/status` (**HTTP 200 OK**) |
| **Options / HEBEL Live Check** | `AAPL` (Yahoo OI `1.04` P/C) · `RHM.DE` (`7.47×` C / `16.75×` P) · `SAP.DE` (`12.43×` C / `24.45×` P) |
| **Automated Tests** | `python tests/smoke_test.py` → **`ALL V3 SMOKE TESTS PASSED`** |
| **NAS Target** | Synology Container Manager (`docker-compose.yml`, MariaDB persistent volume) |

> **Windows Firewall note (LAN Wi-Fi):** If your phone on the same Wi-Fi cannot reach port `5050`, allow inbound TCP `5050` on the **Private** network profile in Windows Defender Firewall.

---

## Quick Start

### 1. Docker / Synology NAS (Recommended 24/7)

```bash
cp .env.example .env
# Edit .env with your MariaDB password (never commit .env!)
docker compose up -d --build
```

Open `http://<host-ip>:5050` in your browser. See [SYNology.md](SYNology.md) for NAS notes.

### 2. Local Windows (Silent Mode)

1. Copy `.env.example` to `.env` and configure MariaDB credentials.
2. Install dependencies: `pip install -r requirements.txt`
3. Double-click `start.bat` (starts MariaDB + `pythonw.exe` silently, opens browser). Use `start.bat --console` for debug output or `stop.bat` to stop.

### 3. Smoke Tests

```bash
python tests/smoke_test.py
```

---

## Pages

| Route | Purpose |
| --- | --- |
| `/home` | Live overview: collapsible Data Flow bar, benchmarks, Spotlight Top Mover, 1/2/3 cols, MAX/MIN sparklines, Bars/Donuts/Columns |
| `/details` | Candlestick + volume chart, **Options / `HEBEL` card**, ORB 30m box, Data Gate / IBS / ATR(20) / SMA, Warsaw hourly heatmap |
| `/calendar` | Exchange session calendar (`US` / `GPW` / `DE`) with settlement/month-end/OpEx markers and day drill-down |
| `/strategies` | Strategy Lab: hourly paper tester with after-cost Safety Switch, risk metrics, daily IBS/ATR/SMA scanner |
| `/stats` | Knowledge base: Previous Day, Week (7d), Month (30d), charts & infographic |
| `/compare` | Multi-source price spread comparison (same currency) |
| `/sources` | Yahoo Finance search, add by URL, **drag-and-drop & `↑/↓` custom ordering**, edit/hide/purge |
| `/synology` | Synology NAS & MariaDB Hub: DB stats, safe file browser, CSV ZIP / SQL Dump / Docker ZIP exports |
| `/guide` | Complete user guide explaining live telemetry (`Cycle #N`), exchange candle counts, and all modules |

---

## Credits

Built with **Antigravity (Google DeepMind)** · Quantitative analytics concepts inspired by [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

## Disclaimer

For educational and personal market observation purposes only. Not financial advice.
