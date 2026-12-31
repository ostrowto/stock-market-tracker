# Stock Market Tracker

> 🌍 **Languages:** **English** *(Primary)* · [Polski (README.pl.md)](README.pl.md) · [Deutsch (README.de.md)](README.de.md)
> 📐 **Architecture & DB:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 📊 **Strategies:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **C++20 & Investor Zone:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md) · 🕯️ **Pattern Roadmap:** [docs/PATTERN_ROADMAP.md](docs/PATTERN_ROADMAP.md) · 📜 **Full Version History:** [CHANGELOG.md](CHANGELOG.md)
> Built-in UI language switcher: **`EN | PL | DE`** (defaults to **English**).

**See *when* markets actually move — not just where they closed.**
Stock Market Tracker is a self-hosted **Flask + MySQL/MariaDB + Waitress + C++20** market intelligence platform that gives you full ownership of your historical intraday candles, **private multi-user PIN workspaces**, **statistical time-of-day clarity**, and **modular C++20 technical analysis** across **61 global public instruments** (USA, Germany DAX 40 with **Deutsche Börse XETR/XFRA verification**, Poland GPW, Crypto 24/7, **Gold & Crude Oil Futures**, Japan, Korea, Hong Kong, Saudi Arabia, and `IBB` Biotech ETF).

---

## Current Capabilities *(Unified Overview)*

### 1. Cross-Market Hourly Distribution Analysis (`/hourly` & `/instrument/<id>`)
- **Dual-clock precision:** view every trading hour in **Warsaw time (`Europe/Warsaw`, CET/CEST)** and the **exchange's local time** (`NY`, `DE`, `PL`, `UTC`, `TYO`, `RUH` — DST-safe).
- **Strict session date scopes:** switch cleanly between **`Today`**, **`Last session`**, **`7 days`**, **`30 days`**, and **`All`** (never mixes prior-day hours into *Today*).
- **Stacked 20px bars with exact candle counts**, **`% Share`** column summing cleanly to **`100.0%`**, weekday & calendar filters (`OpEx`, `month-end`, `settlement`), and **automated EOD scans** (`22:15 CET/CEST`).
- **Rate-limited manual refresh (`5 min` cooldown):** refresh a **single company** (on `/instrument/<id>`) or **all active instruments** (on `/hourly`) safely via `POST /api/instruments/<id>/hourly-refresh` and `POST /api/hourly/refresh` (`HTTP 429` with live countdown timer prevents upstream IP throttling).

### 2. Hourly Distribution, Data Sources & 5-Min Refresh Algorithm

```mermaid
flowchart LR
  SRC["🌐 External Feeds\nYahoo Finance · Deutsche Börse XETR\n(Free .DE/XETR delayed ~15 min)"] -->|"Auto cycle (50s)\nor phone ingest"| COL["⚙️ Collector & Normalizer\nUTC floor(tf) · candle_uid\n(Zero duplicates)"]
  BTN["↻ Manual Refresh Button\n1 symbol (/instrument/:id)\nor All (/hourly)"] -->|"Guard: 300s (5 min) cooldown\n(HTTP 429 if too soon)"| COL
  PH["📱 Stock Clock One\n(LAN Push /api/ingest)"] -->|"Pauses pull 180s"| COL
  COL -->|"Upsert 1m / 5m / 15m / 1h"| DB["🗄️ MySQL / MariaDB\ninstruments · candles · logs\npattern_scan_runs · signals"]
  DB --> AGG["📊 Hourly Distribution Engine\nUTC → Europe/Warsaw (PL)\nStrict scope: Today / Last session / 7d / 30d"]
  AGG --> UI["💻 Web Dashboard\n▲/▼/— bars · net% · vol · % Share = 100.0%"]
```

> **Why is there a ~15-minute delay on DAX `.DE` stocks (e.g. `RHM.DE`)?**
> Free public feeds from both **Yahoo Finance** and the **Deutsche Börse public web API (`XETR`)** apply the standard **15-minute exchange delay** (verified live: at `12:40 PL`, both Yahoo and DB XETR returned `12:24 PL`). Therefore, the `12:00` bucket appears automatically around **`12:15–12:16 PL`**. Real-time XETR requires a paid market-data license.
>
> **Why is manual refresh limited to once every 5 minutes?**
> The background collector already polls automatically every ~50 seconds. Enforcing a **300-second cooldown** protects your IP from upstream throttling while matching the reality of delayed public feeds.

### 3. Modular C++20 Quantitative Suite (`cpp/`) & Optional Features
All conceptually inspired open-source modules (**MIT**) default to **OFF** and can be toggled individually in **`🧩 Modules`** or enabled **all at once with one Master Switch** inside the logged-in user panel (`/investor`), persisted in MySQL (`investor_profiles.prefs_json`):
- **C++20 Quantitative Candle Projection Engine (`/strategies`):** cache-friendly SoA pipeline (`candle_engine.cpp`) computing `EMA(9/21)`, `RSI(14)`, `ATR(14)`, wick ratios, and stationary log-return cones (`r_t = ln(C_t/C_{t-1})`, `+1/+5/+15 bars`, `±1σ`). Includes inline beginner-friendly guides explaining every metric and what happens on click.
- **Paper Tester + Claude Safety Switch (`/strategies`):** zero-look-ahead intraday hourly rule backtester with round-trip costs (`bp`), Stop-Loss, calendar filters, and automatic rolling `N`-trade pause switch (`ACTIVE` / `PAUSED`).
- **35-Pattern C++20 Candlestick Library & Cross-Market Scanner (`/patterns`):**
  - Single-pass `--batch` scanner across all active instruments with `EMA 20/50` / `SMA 50/200` trend context, `ATR(14)`, volume confirmation, and `0–99` confluence score.
  - **Top searchable instrument filter** (`All` or pick 1 specific symbol/name).
  - **Concise investor-meaning column** on the right explaining what every detected pattern signals (all 35 patterns, EN/PL/DE).
  - **Persisted in MySQL:** every scan run and detected signal (plus which modules were enabled) is saved to `pattern_scan_runs` and `pattern_scan_signals`.
- **Historical Pattern Effectiveness (`AccuracyTrials`), Chart Markers, Non-Spammy Live Monitor (`PATTERNS` deduped by `candle_uid`), & EOD Email Digest.**
- **C++20 ZigZag Pivot & Fibonacci Engine:** detects classic (*Double Top/Bottom*, *H&S*, *Triangles*) and harmonic (*AB=CD*, *Gartley*, *Bat*) formations with toggleable chart polyline overlays.

### 4. Private PIN Workspaces, Live Auto-Tracking & Mobile Companion
- **10 private PIN-protected profiles** (`Slot #1 Master` + 9 investors, salted `PBKDF2-HMAC-SHA256`), per-user saved UI prefs, **one-click "Enable all features" Master Switch**, 34 global brokers, and optional Gmail EOD summaries.
- **Master-only starter dataset controls (`/sources`):** safe hide/collect toggles, backup JSON exports (`logs/backups/`), and `HTTP 403` protection for non-master slots.
- **Android Companion — [ostrowto/stock-scanner](https://github.com/ostrowto/stock-scanner):** CameraX + on-device ML Kit OCR portfolio scanner (Revolut, Trading 212, XTB, Saxo Bank, Universal) with **private name/email + PIN login**, **locked confirmation cards** (*Odblokuj* dialog), and **automatic currency-aware Yahoo live tracking upgrade** when positions are saved.
- **Android Companion — Stock Clock One:** LAN push feed (`/api/ingest`) that auto-pauses redundant server polling.
- **Full Transparency & Legal (`/docs`, `/legal`, `/compare`):** clickable `candle_uid` SVG OHLC modals, Yahoo vs Deutsche Börse close-mismatch alerts, and direct links to every upstream provider's Terms of Use.

---

## Verified Test Matrix (Windows · Samsung · Nothing · CI)

| Platform / Device | Environment | Component Tested | Status | Notes |
| --- | --- | --- | :---: | --- |
| **Windows (Dev Host)** | Windows · Python 3.13 · Waitress · MySQL 8 | Server, `smoke_test.py`, DB migrations, live Yahoo/DB XETR feeds, 5-min refresh & scanner persistence | ✅ Passed | `pythonw.exe` sole listener on `:5050` |
| **Samsung Galaxy S20 FE** (`SM-G781B`) | Android 13 (API 33) | `stock-scanner` APK (`8321e66`) & Stock Clock One LAN ingest | ✅ Passed | Camera OCR, profile login, locked confirmation cards |
| **Nothing Phone (2a)** (`A142`) | Android (USB ADB `00060141T001506`) | `stock-scanner` APK (`e0b4ffa`) + `:stockscanner:testDebugUnitTest` (14/14) | ✅ Passed | Name/email login, locked DB sync cards, manual decimal save (`,` & `.`) |
| **Orange Pi Zero 3** (`1 GB RAM`, Allwinner H618) | Armbian Ubuntu 26.04 · Docker · MariaDB | 24/7 collector, Synology DS213j SMB backup, `/power-swap`, power-loss watchdog, InnoDB recovery & `CHECK TABLE` | ✅ Passed | Recovered 387 dirty pages after 2× hard power cuts; `CHECK TABLE` OK on all 5 core tables |
| **GitHub Actions CI** | Ubuntu Latest · `mysql:8.0` service container | `ci.yml` (`init_database`, `smoke_test.py`, syntax checks) | ✅ Passed | Automated on every push/PR to `master` |

### Real-World Resilience & Power-Loss Tests (2026-12-31)

| Scenario Tested | Observed Outcome | Engineering Fix / Lesson Added |
| --- | --- | --- |
| **Consumer power-bank pass-through test** | Plugging the power bank into wall power momentarily cut USB output and dropped Orange Pi. | Added `/power-swap` DB history (`power_swap_runs`) and documented that consumer power banks are **not** zero-switchover UPS units (use a solid 5V/3A PSU or true 5V mini-UPS). |
| **2× accidental USB-C cable unplugs (hard power cuts)** | Orange Pi booted cleanly; MariaDB InnoDB recovered **387 dirty pages** with zero EXT4 corruption; `CHECK TABLE` passed (`OK`) on `instruments`, `candles`, `logs`, `power_swap_runs`, `investor_profiles`. | Armbian `zram` volatile `journalctl` wiped prior boot history → added persistent `boot_id` watchdog (`logs/.power_state.json`) that logs unexpected cuts as `status='outage'` in `power_swap_runs` and `POWER_LOSS` in `logs`. |
| **Post-outage offline phone flush race** | When `Stock Clock One` flushed buffered quotes during a collector cycle, MariaDB threw `Deadlock (1213)` → `PendingRollbackError` dropped the rest of the batch. | Switched `ingest_quotes_from_phone()` to per-item `db.commit()` with `db.rollback()` on exception so one retry never aborts the whole batch. |
| **Tombstone resurrection guard** | Hard-deleting a ticker without a tombstone let a stale phone re-insert it as an empty tile on `/home`. | Enforced soft-delete tombstones (`deleted_at`) + paused/deleted guard in phone ingest. |
| **Candle & inter-state consistency monitoring** | Power cuts leave silent gaps even when the server returns HTTP 200. | Added automated checks in `diagnostics.py` (`consistency` block, surfaced in **`🩺 Sprawdź stan`**): 24h **OHLC anomalies** (with 32-bit `FLOAT` epsilon), 24/7 **crypto 1m gaps**, `1m → 5m/15m/1h` **rollup lag**, **empty visible tiles** (`main_view=1`), **power outages (24h)** + heartbeat age, and **DB ↔ phone watchlist drift**. |
| **Concurrent Yahoo pull vs phone ingest races** | Holding DB transactions open across Yahoo HTTP calls caused rare `1062`/`1213` `autoflush` errors (4 in 8h). | Moved `fetch_yahoo_candles()` outside DB transactions and added automatic 3-attempt retry on transient `1062`/`1213`/`1205` races in `collector.py`. |

### Automatic Failover & Self-Healing *(Zero Browsers Required)*

Think of the 24/7 setup like a **relay team**: if one device stops responding, the next healthy node picks up the baton automatically — even if your laptop and every browser tab are completely turned off.

```mermaid
flowchart TD
  PHONE["📱 Phone (Stock Clock One)\nPrimary feeder via Wi-Fi /api/ingest"]
  PC["💻 Laptop / PC\nBrowser monitor or optional compute node"]
  OPI["🟧 Orange Pi Zero 3 (24/7 Hub)\nMariaDB + Flask + Headless Collector"]
  SYNO["🗄️ Synology DS213j (Optional)\nHourly SMB Backup (:05)"]
  API["🌐 Yahoo Finance · Deutsche Börse · TradingView"]

  PHONE -->|"Push quotes every cycle\n(pauses server pull 180s/symbol)"| OPI
  API -->|"Fallback pull if silent >180s\n(runs even with 0 browsers open)"| OPI
  PC -.->|"Optional active node\n(120s heartbeat timeout)"| OPI
  OPI -->|"Hourly .sql.gz backup\n(keeps local copy if NAS offline)"| SYNO

  PHONE -.->|"✖ Battery / Wi-Fi / Crash\n(>180s silence)"| F1["⚡ Auto-Fallback to Orange Pi\nLogs HANDOVER · zero missed data"]
  F1 --> OPI
  PC -.->|"✖ Laptop off / Crash\n(>120s silence)"| F2["⚡ Auto-Fallback to Orange Pi\nLogs HANDOVER · resumes polling"]
  F2 --> OPI
  OPI -.->|"✖ Power Cut / Reboot\n(boot_id changed)"| F3["🛡️ Watchdog + InnoDB Recovery\nLogs 'outage' in power_swap_runs\nPhone flushes OfflineIngestQueue"]
  F3 --> OPI
  PHONE -.->|"✔ Phone returns online\n(auto_switch=True)"| R1["🔄 Seamless Handback\nPhone resumes as primary feeder"]
  R1 --> PHONE
```

#### In Plain Language: What Happens If One Device Dies?

| What goes wrong | What you have to do | What the system does automatically |
| --- | --- | --- |
| **📱 Phone dies, loses Wi-Fi, or runs out of battery** | **Nothing.** | After **3 minutes (`180 s`)** of silence, **Orange Pi** takes over fetching quotes directly from the market APIs, records the exact `HANDOVER` timestamp in logs, and switches back seamlessly when the phone comes online again. |
| **💻 Laptop / PC is turned off or crashes** | **Nothing** *(if browsing Orange Pi)*. | If your laptop was only displaying the web page, nothing changes. If your laptop was actively collecting, **Orange Pi** detects the lost heartbeat after **2 minutes (`120 s`)** and takes over automatically. |
| **🟧 Orange Pi loses power or restarts unexpectedly** | **Restore power.** | The phone buffers fresh quotes locally (`OfflineIngestQueue`) and replays them after reboot. MariaDB InnoDB automatically recovers committed data, and the `boot_id` watchdog logs the incident as an **`outage`** in `/power-swap` and warns you in **`🩺 Sprawdź stan`** for 24 hours. |
| **🗄️ Synology NAS is offline or rebooting** | **Nothing.** | Live market collection is completely unaffected. Hourly backups stay safely on Orange Pi's local disk (`logs/backups/hourly/`) and diagnostics flags the missed NAS copy. |

#### Technical Mechanism (`collector.py` & `diagnostics.py`)
- **Headless timeout evaluation (`run_collection_cycle()`):** `_check_auto_fallback_to_pc()` and `_check_auto_fallback_from_pc()` execute inside **every collector loop** (not only when `/api/status` is polled by a browser). Transitions are persisted in `app_settings` (`collector_control`) and audited as `HANDOVER` log rows.
- **Per-symbol safety net (`_is_fed_by_phone()`):** independently skips API polling only for symbols with `last_ingest_at < INGEST_PAUSE_SECONDS` (`180 s`). A stalled symbol falls back to server pull automatically even if the phone heartbeat is still alive.
- **Race-tolerant concurrent writes:** phone ingest commits **per item** with rollback on error; Yahoo pull fetches HTTP data **outside** open DB transactions and retries up to 3 times on transient MySQL `1062` / `1213` / `1205` errors.
- **Priority-aware auto-recovery:** when `auto_switch = True`, returning devices honor `source_priority` (`phone` / `orange_pi` / `pc`) without dropping ticks or creating duplicates (`candle_uid` unique index).
- **Power-loss detection:** persistent `logs/.power_state.json` compares Linux `/proc/sys/kernel/random/boot_id` across restarts to distinguish planned `/power-swap` / `SIGTERM` shutdowns from hard power cuts.

---

## Screenshots

| Live Overview (`EN` default, ★ Pins, Saved Today) | Expanded Data Flow + 2-col Donut View |
| :---: | :---: |
| ![Live Overview](docs/screenshots/home_overview.png) | ![2-Col Donut View](docs/screenshots/home_donuts_2col.png) |

| Rheinmetall (`RHM.DE`) — Deutsche Börse (`XETR`/`XFRA`) + Key Data | Hourly Distribution Bars (`20px` + Counts) |
| :---: | :---: |
| ![Rheinmetall Deutsche Börse](docs/screenshots/rheinmetall_deutsche_boerse.png) | ![Hourly Bar Counts](docs/screenshots/hourly_bars_counts.png) |

| Investor Zone (`/investor`) — 10 PIN Profiles & Portfolio Mode | Strategy Lab (`/strategies`) — C++20 Projection Engine |
| :---: | :---: |
| ![Investor Zone](docs/screenshots/investor_zone.png) | ![Strategy Lab C++20](docs/screenshots/strategies_playbook.png) |

| Hourly Distribution & Pattern Analysis (`/hourly`) | C++20 Candlestick Pattern Preview |
| :---: | :---: |
| ![Hourly Pattern Analysis](docs/screenshots/hourly_analysis.png) | ![C++20 Pattern Preview](docs/screenshots/cpp_patterns_preview.png) |

---

## Default Public Watchlist (`60` Instruments)

| Region / Group | Count | Examples / Tickers |
| --- | ---: | --- |
| **USA (NYSE / NASDAQ)** | 20 | `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ` |
| **Germany (DAX 40 / XETRA)** | 20 | `SAP.DE`, `SIE.DE`, `ALV.DE`, `DTE.DE`, `AIR.DE`, `MBG.DE`, `BMW.DE`, `VOW3.DE`, `MUV2.DE`, `DB1.DE`, `BAS.DE`, `BAYN.DE`, `IFX.DE`, `ADS.DE`, `DHL.DE`, `EOAN.DE`, `RWE.DE`, `RHM.DE`, `MRK.DE`, `BEI.DE` |
| **Poland (GPW Warsaw)** | 9 | `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA` |
| **Crypto (24/7 UTC)** | 3 | `BTC-USD`, `ETH-USD`, `SOL-USD` |
| **Commodities (Futures)** | 3 | `GC=F` (Gold), `CL=F` (WTI Oil), `BZ=F` (Brent Oil) |
| **Asia / Middle East / ETF** | 5 | `7203.T`, `005930.KS`, `2222.SR`, `0700.HK`, `IBB` |

---

## Quick Start *(100% Standalone on One Laptop — No Phone, Orange Pi, or Synology Required!)*

> **Don't be intimidated by the multi-device features!**
> By default (`APP_ROLE=full`), the app runs **completely standalone on a single Windows laptop or PC** with a local MySQL/MariaDB database:
> - **No phone required** — the laptop fetches quotes directly from Yahoo Finance / Deutsche Börse (`auto` mode).
> - **No Orange Pi required** — the handover banner and Power-Off button stay hidden automatically when `ORANGE_PI_URL` is empty.
> - **No Synology NAS required** — hourly DS213j backup is strictly optional for 24/7 home-server setups.
> - Phones (`Stock Clock One`, `Stock Scanner`), Orange Pi, and Synology are **optional add-ons** you can connect later if you ever want 24/7 unattended collection or camera OCR scanning.
> - **1-click dashboard views:** switch anytime between **Twoje spółki** (visible `main_view = 1`), **Obserwowane** (collected silently in the background), and **Wszystkie** (all active assets with live counts). Optional `Stock Clock One` mirrors visibility automatically in both directions every 25 s (and immediately on phone toggles).

```bash
# Option 1: Standalone Laptop / Windows (zero extra hardware)
cp .env.example .env   # keep APP_ROLE=full, set your local MySQL/MariaDB credentials
pip install -r requirements.txt
start.bat              # stop with stop.bat

# Option 2: Optional 24/7 Docker / Orange Pi / Synology NAS
cp .env.example .env   # never commit .env!
docker compose up -d --build

# Build C++20 engine & run smoke tests
cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release && cmake --build cpp/build
python tests/smoke_test.py
```

---

## How to Close Safely — Your System Still Works

When running a multi-device 24/7 setup (**Orange Pi + Phone + optional Synology NAS**), check whether you are viewing the **Orange Pi** server or running a **local PC** instance (visible in the **`⇄ Flow`** drawer):

| Device | Role in 24/7 Setup | What Happens When You Turn Off Your PC? |
| --- | --- | --- |
| **Laptop / PC** | Browser monitor (or temporary server only when `start.bat` is running) | If browsing `http://<orange-pi>:5050`, turn off your PC normally — no clicks needed. |
| **Phone (`Stock Clock One`)** | Pushes live quotes over Wi-Fi (`/api/ingest`) | Keeps collecting 24/7. *(If plugged into PC USB, move it to a wall charger first.)* |
| **Orange Pi** | **Always-on relay node** (receives phone data, writes MariaDB, serves UI, runs backups) | Keeps running 24/7; with `auto_switch` enabled, automatically takes over polling if the phone goes offline. |
| **Synology NAS** | Hourly SMB backup (every hour at `:05`) | Keeps running unchanged. |

### Simple Rule
- **Browsing Orange Pi (`http://<orange-pi>:5050`) with `Phone` or `Orange Pi` active:** your PC is only a display. **Close the browser and shut down the PC — nothing to click.**
- **Running locally on your laptop (`http://127.0.0.1:5050`) with `PC` active:** before shutting down, open **`⇄ Flow`** and click **`⏻ End Work / Zakończ pracę`** so collection hands off cleanly to your phone or Orange Pi.
- **Accidental-click protection:** the source switch panel starts in **`Inactive`** (locked) mode on every page load. Flip the safety switch to **`Active`** (requires **`Master #1`** login, remembered for 30 days) before changing the active source.

---

## Educational Disclaimer, License & Credits

Strictly for **educational, research, and personal software engineering purposes** — **not financial advice**. Upstream market data depends on public portals (`Yahoo Finance`, `TradingView`, `Deutsche Börse / Xetra`, `onvista`) — see `/legal` inside the app for summaries and official links.

Licensed under the **[MIT License](LICENSE)** (`Copyright (c) 2026 ostrowto`).
Conceptual strategy & pattern inspirations (MIT): `Revelio-Trading/ai-trading-contest`, `przemyslawbak/OHLC_Candlestick_Patterns`, and `RauchenwaldC/motivewave-candlestick-pattern-study` — full notices in [LICENSE](LICENSE).

> Detailed release-by-release archive: **[CHANGELOG.md](CHANGELOG.md)** · Android OCR guide: **[docs/STOCK_SCANNER_GUIDE.md](docs/STOCK_SCANNER_GUIDE.md)**.
