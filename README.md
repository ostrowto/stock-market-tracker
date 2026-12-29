# Stock Market Tracker (v5)

> 🌍 **Languages:** **English** · [Polski (README.pl.md)](README.pl.md) · [Deutsch (README.de.md)](README.de.md)
> Built-in UI language switcher: **`PL | EN | DE`** right in the top navigation bar.

A self-hosted **Flask + MariaDB + Waitress** live market tracker, energy-aware phone-to-NAS collector hub, and intraday behavioral knowledge base.
It collects OHLCV candles (`1m`, `5m`, `15m`, `1h`) via lightweight direct JSON APIs (no browser scraping!), tracks full trading sessions including **US PRE-MARKET and AFTER-HOURS**, compares stocks against their benchmark index (`NASDAQ`, `S&P 500`, `DAX`, `WIG20`), visualizes **EV-style live data & energy flow**, and lets you export your entire MariaDB archive from the **Synology Hub** in one click.

---

## Screenshots

| Live Overview (3-col, EV Flow, Spotlight & MAX/MIN Sparklines) | Rich 2-col View with Donut (`Torciki`) Breakdown |
| :---: | :---: |
| ![Live Overview](docs/screenshots/home_overview.png) | ![2-Col Donut View](docs/screenshots/home_donuts_2col.png) |

| Synology NAS & MariaDB Hub (One-Click CSV / SQL / Docker Exports) |
| :---: |
| ![Synology Hub](docs/screenshots/synology_hub.png) |

---

## EV-Style Data & Energy Flow Architecture

When an always-on desk phone running **Stock Clock One** feeds quotes over LAN (`POST /api/ingest`), the server automatically pauses direct API polling for those symbols (`COLLECTOR_MODE=auto`, `INGEST_PAUSE_SECONDS=180`). Sources are polled **only once** (avoiding rate limits) and the host PC stays in **Standby / Eco** mode.

```mermaid
flowchart LR
  PH["📱 Stock Clock One\n(Samsung Galaxy S20 FE)"] -->|"LAN POST /api/ingest\n(Auto-pauses API pull 180s)"| DB["🗄️ MariaDB · Synology NAS\n(Waitress WSGI + Flask)"]
  API["🌐 Yahoo Finance · Deutsche Börse · TradingView"] -->|"Fallback HTTP Pull\n(Only when phone idle)"| DB
  DB --> UI["💻 Web Dashboard (PL / EN / DE)\n1/2/3 Cols · Donuts · Spotlight · Synology Hub"]
```

---

## Database Schema (MariaDB)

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
    int active
    int main_view
    int sort_order
    datetime last_ingest_at
    datetime created_at
    datetime updated_at
    datetime deleted_at
  }
  candles {
    int id PK
    varchar candle_uid UK "YYYYMMDD-HHMM-MIC-SYMBOL-TF"
    int instrument_id FK
    varchar source
    varchar symbol
    varchar timeframe "1m | 5m | 15m | 1h"
    datetime bucket_start "UTC naive"
    float open
    float high
    float low
    float close
    float volume "NULL if unavailable"
    float cum_volume
    float prev_close
    float day_low
    float day_high
    int direction "2=up, 1=down, 0=flat"
    float change_abs
    float change_pct
    varchar session_tag
    varchar currency
    varchar ingest_origin "pull | stockclockone"
    varchar status
    datetime updated_at
  }
  logs {
    int id PK
    int log_no_day
    datetime occurred_at "UTC naive"
    varchar session_id
    varchar source
    text description
    text info
    varchar status
    varchar tone
  }
```

### Key Tables & Indexes

| Table | Purpose | Key Constraint / Index |
| --- | --- | --- |
| `instruments` | Active watchlist, custom display order (`sort_order`), source metadata, last phone sync timestamp | Primary key `id`; ordered by `sort_order ASC, name ASC` |
| `candles` | Deduplicated OHLCV bars across `1m`, `5m`, `15m`, `1h` with readable `candle_uid` signature | Unique `(instrument_id, timeframe, bucket_start)` + `ix_candle_uid` |
| `logs` | Structured daily telemetry streamed to the pinned live terminal drawer | Ordered by `occurred_at DESC` |

### Unique Deterministic Candle Signature (`candle_uid`)

```text
20261229-1530-XNAS-AAPL-1m
└─ UTC Date ─┘ └Time┘ └MIC┘ └Ticker┘ └TF┘
```

This prevents duplicates across PC, Synology NAS, and phone feeds while making CSV/Excel exports straightforward to join.

---

## Key Features (v5)

- **EV-Style Data & Energy Flow Strip** on both the **Web App (`/home`)** and **Android Stock Clock One**: live animated flow showing `Phone Feeding (PC Standby)` vs `Hybrid` vs `Server Polling`.
- **Flexible `/home` Dashboard Controls:**
  - **Column switcher:** `1 col` | `2 col` | `3 col` (1-col & 2-col expand rich metrics: `Prev Close`, `Day Low / High`, `Win Δ%`, `Avg ▲ / ▼`, taller sparklines).
  - **Sparklines with `MAX` / `MIN` labels** and dashed reference lines directly on every card.
  - **Timeframe chart style switcher (`1m / 5m / 15m / 1h`):** `Bars` (stacked horizontal) | `Donuts` (SVG rings) | `Columns` (vertical bars).
  - **Sort modes:** `Custom order (/sources)`, `A–Z`, `Biggest Session %`, `Biggest 1h %`, `Biggest 5m %`, `Biggest 1m %`.
  - **Sticky Spotlight Top Mover card** pinned above the grid (toggleable) so the #1 mover stays visible without making cards jump under your cursor.
- **Custom Watchlist Ordering (`/sources`):** Drag-and-drop rows (`⠿`) or use `↑ / ↓` buttons; saved directly to MariaDB (`POST /api/instruments/reorder`).
- **Synology NAS & MariaDB Hub (`/synology`):** Inspect DB engine, table row counts, disk size, date span, safe `logs/` & `backups/` file browser, and **3 one-click exports** (no secrets ever included):
  - **CSV Archive (`.zip`)** — `instruments.csv`, `candles_{tf}.csv`, `manifest.json`
  - **MariaDB SQL Dump (`.sql`)** — batched `REPLACE INTO` dump (no `mysqldump` required)
  - **Synology Docker Pack (`.zip`)** — Container Manager bundle (never includes `.env`)
- **Preloaded Public Watchlist (50 stocks):**
  - **20 US (NYSE / NASDAQ):** `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ`
  - **20 Germany (DAX 40 / XETRA):** `SAP.DE`, `SIE.DE`, `ALV.DE`, `DTE.DE`, `AIR.DE`, `MBG.DE`, `BMW.DE`, `VOW3.DE`, `MUV2.DE`, `DB1.DE`, `BAS.DE`, `BAYN.DE`, `IFX.DE`, `ADS.DE`, `DHL.DE`, `EOAN.DE`, `RWE.DE`, `RHM.DE`, `MRK.DE`, `BEI.DE`
  - **10 Poland (GPW Warsaw):** `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `SPL.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA`
- **Quant Modules, Calendar & Guide:** `/details` (candlesticks, ORB 30m, Data Gate / IBS / ATR(20) / SMA, Warsaw hourly heatmap), `/calendar` (exchange session dates, OpEx & settlement markers), `/strategies` (after-cost paper backtester + scanner), `/stats` (Day / Week / Month), `/compare`, `/guide`.
- **Fast Stale-While-Revalidate Caching:** `/api/overview` serves 50 stocks in **~43 ms** from warm cache while refreshing asynchronously in the background.

---

## Test Environment

| Component | Configuration |
| --- | --- |
| **Host PC** | Windows workstation running Waitress WSGI (`pythonw.exe` silent launcher) on port `5050` |
| **Database** | MariaDB `13.1.2-MariaDB` (53,750+ stored candles, ~14.6 MB tested) |
| **Companion Phone** | **Samsung Galaxy S20 FE** (`SM-G781B`) running **Stock Clock One** (Jetpack Compose + Kotlin `TrackerSyncClient`) |
| **Network Sync** | Local Wi-Fi LAN (`POST /api/ingest`) or USB `adb reverse tcp:5050 tcp:5050` for testing |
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

1. Copy `.env.example` to `.env` and configure your MariaDB credentials.
2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
3. Double-click `start.bat` (starts MariaDB + `pythonw.exe` silently, opens browser).
   - Use `start.bat --console` for debug output in a terminal window.
   - Use `stop.bat` to stop the background server on port `5050`.

### 3. Tests

```bash
python tests/smoke_test.py
```

---

## Pages

| Route | Purpose |
| --- | --- |
| `/home` | Live overview: EV flow strip, benchmarks, Spotlight Top Mover, 1/2/3 cols, MAX/MIN sparklines, Bars/Donuts/Columns charts |
| `/details` | Candlestick + volume chart, ORB 30m box, Data Gate / IBS / ATR(20) / SMA strip, phase ranges, Warsaw hourly heatmap |
| `/calendar` | Exchange session calendar (`US` / `GPW` / `DE`) with settlement/month-end/OpEx markers and day drill-down |
| `/strategies` | Strategy Lab: hourly paper tester with after-cost Safety Switch, risk metrics, daily IBS/ATR/SMA scanner |
| `/stats` | Knowledge base: Previous Day, Week (7d), Month (30d), charts & infographic |
| `/compare` | Multi-source price spread comparison (same currency) |
| `/sources` | Yahoo Finance search, add by URL, **drag-and-drop & `↑/↓` custom ordering**, edit/hide/purge |
| `/synology` | Synology NAS & MariaDB Hub: DB stats, safe file browser, CSV ZIP / SQL Dump / Docker ZIP exports |
| `/guide` | Complete user guide explaining live telemetry (`Cycle #N`), exchange candle counts, and all modules |

---

## Environment Variables (`.env`)

| Variable | Default | Description |
| --- | --- | --- |
| `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_DATABASE` / `MYSQL_USER` / `MYSQL_PASSWORD` | `127.0.0.1` / `3306` / `stock_tracker` | MariaDB connection |
| `FLASK_HOST` / `FLASK_PORT` | `0.0.0.0` / `5050` | HTTP bind address |
| `REFRESH_SECONDS` | `60` | Background collector interval |
| `COLLECTOR_MODE` | `auto` | `auto` (API + phone auto-pause), `pull` (API only), `ingest` (phone push only) |
| `INGEST_TOKEN` | *(empty)* | Optional `X-Ingest-Token` header for `POST /api/ingest` |
| `INGEST_PAUSE_SECONDS` | `180` | Pause direct polling for symbols pushed by phone |
| `RETENTION_DAYS_1M` / `5M` / `15M` / `1H` | `30` / `90` / `180` / `0` | Candle retention (`0` = keep forever) |

---

## Credits

Built with **Antigravity (Google DeepMind)** · Quantitative analytics concepts inspired by [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

## Disclaimer

For educational and personal market observation purposes only. Not financial advice.
