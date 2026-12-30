# Stock Market Tracker (v6.1)

> 🌍 **Languages:** **English** *(Primary)* · [Polski (README.pl.md)](README.pl.md) · [Deutsch (README.de.md)](README.de.md)
> 📐 **Architecture & DB:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 📊 **Strategies:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **C++20 & Investor Zone:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md) · 📜 **Release History:** [CHANGELOG.md](CHANGELOG.md)
> Built-in UI language switcher: **`EN | PL | DE`** (defaults to **English**).

A self-hosted **Flask + MariaDB + Waitress + C++20** live market tracker covering **58 global instruments** (**US, DAX 40, GPW Warsaw, Crypto 24/7, Japan, Korea, Hong Kong, Saudi Arabia & iShares Biotech ETF `IBB`**), **cross-market hourly pattern analysis & EOD snapshots (`/hourly`)**, phone-to-NAS collector hub (**Stock Clock One v2.0.0**), **Investor Zone (10 PIN profiles, 33 global brokers, Gmail EOD summaries)**, **C++20 candle projections**, **Options / German Warrant `HEBEL`** sentiment viewer, **star-pinned charts**, and **daily DB ingestion counters**.

---

## Screenshots

| Live Overview (English default, 3-word logo, Saved Today pill, ★ Pins, 3-col MAX/MIN) | Expanded Data Flow Accordion + Rich 2-col Donut View |
| :---: | :---: |
| ![Live Overview](docs/screenshots/home_overview.png) | ![2-Col Donut View](docs/screenshots/home_donuts_2col.png) |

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

## What's New in v6.1

- **Dedicated Hourly Distribution & Pattern Analysis Page (`/hourly`):** Cross-market stacked-bar breakdown across **all 58 instruments and every exchange** (`US`, `DE`, `GPW`, `CRYPTO`, `ASIA`, `ME`) in `Europe/Warsaw` time — automatically surfaces the **strongest bullish, bearish, peak-volume, and best avg net return hours** with weekday, calendar-event, and minimum-bar filters.
- **Automated End-of-Day Snapshot Pipeline (`hourly_discovery.py`):** Runs daily on the PC/server at `EMAIL_SCHEDULE_TIME` (default `22:15 CET/CEST`) or on demand (`Run EOD Analysis & Save Snapshot`) and writes `logs/eod_hourly_latest.json`.
- **Full Release History (`CHANGELOG.md`):** Documents every milestone from **v1.0 through v6.1** — see [CHANGELOG.md](CHANGELOG.md).
- **Refined Strategy Documentation:** Serious, accessible quantitative terminology across `/strategies`, [docs/STRATEGIES.md](docs/STRATEGIES.md), and all READMEs.

## What's New in v6.0

- **Investor Zone (`/investor`) with 10 PIN-Protected Profiles (1 Master + 9 Investors):** Salted `PBKDF2-HMAC-SHA256` (120k iterations) PIN hashing. Slot **#1 (Master)** can enter all 10 profiles, rename accounts, edit emails, and set/reset PINs for every slot.
- **Educational Disclaimer Gate & 33 Global Brokers:** First-time position entry requires explicit educational-only acknowledgment. Dropdown covers top brokers across **USA, Europe, Germany, Poland, Japan, Asia & Crypto**.
- **Portfolio Mode Toggle on `/home`:** Flip **`Portfolio Mode`** in the Home view bar to reveal a **Total Portfolio Summary Banner** (grouped by currency) plus per-card **shares · broker · market value · unrealized P&L**.
- **End-of-Day Gmail Summaries (SMTP TLS):** Send instant portfolio digests (`POST /api/investor/email-summary`) or enable scheduled daily emails (`EMAIL_SCHEDULE_TIME=22:15` Warsaw time) via Gmail **App Password**.
- **C++20 Quantitative Candle Projection Engine (`cpp/candle_engine.cpp`):** Zero-dependency SoA OHLCV pipeline computing geometry features, `EMA(9/21)`, `RSI(14)`, `ATR(14)`, pattern recognition (`DOJI`, `HAMMER`, `SHOOTING_STAR`, `ENGULFING`), and **stationary log-return ±1σ volatility cones (`+1 / +5 / +15` bars)** with microsecond timing (`elapsed_us`). Compiled natively in Docker (`g++ -O3 -std=c++20`) with a transparent Python mirror fallback on dev machines without a C++ compiler. See [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md).

## What's New in v5.2

- **Crypto 24/7 Added:** `BTC-USD` (Bitcoin), `ETH-USD` (Ethereum), `SOL-USD` (Solana) with dedicated UTC 24/7 session profile & **`Crypto (24/7)`** filter tab on `/home`.
- **Global Exchanges & ETF Support Verified Live:** Added `7203.T` (Tokyo/TSE), `005930.KS` (Seoul/KRX), `2222.SR` (Saudi Tadawul), `0700.HK` (Hong Kong/HKEX), and **`IBB`** (**iShares Biotechnology ETF**), plus accurate timezone & benchmark index routing for **China A-shares** (`.SS` / `.SZ`), **HKEX**, **TSE**, **KRX**, **Tadawul**, and **Crypto**.
- **Star-Pin Charts (`★` / `☆`) on `/home`:** Click the star on any card to pin it directly **below the Spotlight Top Mover** and above the main grid (saved in MariaDB `instruments.pinned` via `POST /api/instruments/<id>/pin`).
- **Daily DB Ingestion Overview (`GET /api/db/today`):** Live strip on `/home` and KPI card on `/synology` showing **exact candles saved today (`1m/5m/15m/1h`)**, **Phone vs API pull split**, **symbols updated today**, **logs today**, and total archive size.
- **English Default (`EN | PL | DE`):** First load defaults to English everywhere while keeping instant 1-click switching to Polish & German.
- **Clear Strategy Methodology + Math ($\Delta t$):** Added interactive `EN / PL / DE` formula cards right on `/strategies` AND a complete technical guide in [docs/STRATEGIES.md](docs/STRATEGIES.md) covering Claude Safety Switch, Gemini IBS + ATR(20), Grok SMA 50/150/200, and ChatGPT ORB 30m + Data Gate.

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
> Tested live! All load immediately via Yahoo Chart API v8 with proper local timezone, benchmark index (`^HSI`, `000001.SS`, `^IXIC`), and currency (`HKD`, `CNY`, `USD`). US-listed ADRs (`BABA`) and ETFs (`IBB`) even display **live Yahoo Options OI** (verified: `BABA` P/C `0.65`, `IBB` P/C `1.24`). See the full matrix in [docs/STRATEGIES.md](docs/STRATEGIES.md#global-asset-compatibility-test-matrix-live-verified).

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

### 3. Tests

```bash
python tests/smoke_test.py
```

---

## Credits

Built with **Antigravity (Google DeepMind)** · Quantitative modules inspired by [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

> For educational and personal market observation purposes only. Not financial advice.
