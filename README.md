# Stock Market Tracker

> 🌍 **Languages:** **English** · [Polski (README.pl.md)](README.pl.md) · [Deutsch (README.de.md)](README.de.md)
> Built-in UI language switcher: **`PL | EN | DE`** right in the top navigation bar.

A self-hosted **Flask + MariaDB + Waitress** live market tracker and intraday behavioral knowledge base.
It collects OHLCV candles (`1m`, `5m`, `15m`, `1h`) via lightweight direct JSON APIs (no browser scraping!), tracks full trading sessions including **US PRE-MARKET and AFTER-HOURS**, compares stocks against their benchmark index (`NASDAQ`, `S&P 500`, `DAX`, `WIG20`), builds **Day → Week → Month** statistics, and maps recurring hourly patterns in `Europe/Warsaw` time.

---

## How It Works

```mermaid
flowchart LR
  subgraph Sources["Data Sources (Single Fetch)"]
    Y["Yahoo Finance v8 JSON"]
    DB["Deutsche Börse JSON"]
    TV["TradingView Scanner JSON"]
    PH["Stock Clock One Phone (POST /api/ingest)"]
  end

  subgraph Backend["Python / Waitress + MariaDB"]
    COL["Collector (auto / pull / ingest)"]
    OHLC["1m → 5m → 15m → 1h Candles + candle_uid"]
    RET["Retention Policy + Backfill"]
  end

  subgraph UI["Web Dashboard (PL / EN / DE)"]
    BAR["Sticky Live Ticker & Terminal Drawer"]
    HOME["Home Overview + Market Filters"]
    DET["Session Charts + Filters + Hourly Heatmap"]
    STATS["Statistics: Day / Week / Month"]
    CMP["Multi-Source Spread Compare"]
  end

  Y & DB & TV --> COL
  PH -->|"Auto-pauses direct pull (180s)"| COL
  COL --> OHLC --> RET
  OHLC --> BAR & HOME & DET & STATS & CMP
```

### Unique Deterministic Candle Signature (`candle_uid`)

Every candle stored in MariaDB receives a human-readable, duplicate-proof identifier:

```text
20261229-1530-XNAS-AAPL-1m
└─ UTC Date ─┘ └Time┘ └MIC┘ └Ticker┘ └TF┘
```

This prevents duplicates when both the server and an optional phone feed update the same minute bucket, and makes CSV/Excel exports easy to join.

---

## Key Features

- **Silent Windows Launch + In-Browser Live Terminal:** `start.bat` launches `start_silent.vbs` (`pythonw.exe`, zero black console window). A glowing live status ticker & expandable terminal drawer stay pinned at the top of every page.
- **Session Mode (Default) vs Rolling Window Mode:**
  - *Current Session* shows the entire exchange trading day (including **PRE-MARKET** and **AFTER-HOURS** for US tickers).
  - *Rolling Window* tracks the last `N` candles (e.g. `60×1m` = last hour) and archives older candles below.
- **Statistics & Knowledge Base (`/stats`):** Previous trading day, 7-day week, and 30-day month summaries with daily return bars, daily volume bars, Warsaw hourly rhythm chart, and a visual pipeline diagram.
- **Benchmark Index & Relative Strength:** Cached index quotes (`^IXIC`, `^GSPC`, `^GDAXI`, `WIG20.WA`) with relative outperformance in percentage points (`pp`).
- **Behavioral Hourly Heatmap (`Europe/Warsaw`, `00:00–23:00`):** Tracks up/down/flat %, avg gain when up, avg drop when down, net avg %, and volume across Today / 7d / 30d / All.
- **Multi-Source Compare (`/compare`) & CSV Export:** Side-by-side price spread comparison (same currency only) and one-click CSV download including `candle_uid`.
- **Single-Fetch Phone Sync (`POST /api/ingest`):** Optional integration for an always-on Android desk device (*Stock Clock One*). In `COLLECTOR_MODE=auto`, freshly pushed instruments automatically pause direct API polling for `INGEST_PAUSE_SECONDS` (180 s).
- **Preloaded Public Watchlist (30 stocks):**
  - **20 largest US stocks (NYSE / NASDAQ):** `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ`
  - **10 largest Warsaw GPW stocks:** `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `SPL.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA`
- **PWA + Production WSGI (`waitress`) + Synology Docker:** Ready to run on Windows, Linux, or Synology NAS 24/7.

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
3. Double-click `start.bat` (starts MariaDB if needed + `pythonw.exe` silently, opens browser).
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
| `/home` | Market overview with index strip, market filters (`US` / `GPW` / `DE`), search, sparklines |
| `/details` | Candlestick + volume chart, ORB 30m box, Data Gate / IBS / ATR(20) / SMA regime strip, phase dates & ranges, Warsaw hourly heatmap with calendar filters |
| `/calendar` | Exchange session calendar (`US` / `GPW` / `DE`) with settlement/month-end/OpEx markers and clickable historical day drill-down |
| `/strategies` | Strategy Lab: Claude-style hourly paper tester with after-cost Safety Switch, risk metrics (`Max DD`, `Calmar`, `Sharpe`, `Sortino`), and daily IBS/ATR/SMA scanner |
| `/stats` | Knowledge base: Previous Day, Week (7d), Month (30d), charts, and how-it-works infographic |
| `/compare` | Multi-source price spread comparison across feeds (same currency) |
| `/sources` | Yahoo Finance quick search, add source by URL, edit/hide/purge instruments |
| `/guide` | Complete user guide explaining live telemetry (`Cycle #N`), exchange candle counts (390 US vs ~470 GPW vs ~510 DE), and all 4 quantitative modules |

---

## Credits

Built with **Antigravity (Google DeepMind)** · Quantitative analytics concepts inspired by [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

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

## Disclaimer

For educational and personal market observation purposes only. Not financial advice.
