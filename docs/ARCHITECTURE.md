# Stock Market Tracker (v5.1) — Architecture, Database & Mobile Test Specification

> 🌍 **README Languages:** [English](../README.md) · [Polski](../README.pl.md) · [Deutsch](../README.de.md)

This document provides the logical architecture diagrams, ingestion sequences, collector state machine, complete MariaDB data dictionary, Options / German Warrant (`HEBEL`) pipeline, and hardware test report for **Stock Market Tracker v5.1** and **Stock Clock One v2.0.0** (Android).

---

## 1. End-to-End Logical Architecture

The core design rule is **Single-Fetch**: external market APIs are queried **only once** per instrument window—either by the always-on Android phone (**Stock Clock One v2.0.0**) or by the backend collector when the phone is idle. This prevents rate limits / IP bans while keeping the entire history deduplicated inside **MariaDB**.

```mermaid
flowchart TD
  subgraph EXT["External Market Data APIs (Direct JSON, No Browser Scraping)"]
    YF["Yahoo Finance Chart API v8\n(OHLCV 1m / 5m / 15m / 1h + Benchmarks)"]
    DB["Deutsche Börse / Onvista API\n(XETRA / Frankfurt Quotes + Warrant HEBEL)"]
    YOPT["Yahoo Finance Options v7\n(US Call/Put OI & Volume Ratio)"]
    TV["TradingView Scanner\n(Optional Fallback)"]
  end

  subgraph EDGE["Always-On Companion Device (Optional Feeder)"]
    APP["Stock Clock One v2.0.0\nSamsung Galaxy S20 FE (SM-G781B)\nKotlin + Jetpack Compose + NTP Sync"]
    LOCALDB[("SQLite History\nstock_clock_one.db")]
    APP --> LOCALDB
  end

  subgraph SERVER["Backend Server (Windows PC or Synology NAS Docker)"]
    WSGI["Waitress WSGI Server (:5050)\nSilent pythonw.exe / Container Manager"]
    API["Flask REST API & SSR Templates\n(app.py)"]
    COL["Background Collector\n(collector.py • COLLECTOR_MODE=auto)"]
    AN["Session & Quant Analytics\n(analytics.py • SWR 60s Cache)"]
    OPT["Options / HEBEL Service\n(market_data.py • 15-min Cache)"]
    SYN["Synology Hub & Export Engine\n(CSV ZIP / Batched SQL / Docker ZIP)"]
    MARIADB[("MariaDB 13.x\ninstruments · candles · logs")]
  end

  subgraph CLIENTS["Web Clients (PL / EN / DE)"]
    WEB["Desktop & Mobile Browser\n/home · /details · /calendar · /strategies · /stats · /compare · /sources · /synology · /guide"]
  end

  YF & DB & TV -->|"When phone feeds"| APP
  APP -->|"LAN Wi-Fi or USB adb reverse\nPOST /api/ingest (X-Ingest-Token)"| API
  API -->|"Upsert 1m/5m/15m/1h\n& set last_ingest_at"| MARIADB
  API -->|"Auto-pause pull\n(180s per symbol)"| COL

  YF & DB & TV -->|"Fallback pull\n(only idle symbols)"| COL
  COL --> MARIADB

  YOPT & DB --> OPT
  OPT --> API

  MARIADB --> AN
  AN --> API
  MARIADB --> SYN
  SYN --> API
  WSGI --> API
  API --> WEB
```

---

## 2. Live Quote & Candle Ingestion Sequence

```mermaid
sequenceDiagram
  autonumber
  participant Phone as Stock Clock One v2.0.0 (S20 FE)
  participant API as Flask /api/ingest
  participant Col as Background Collector
  participant DB as MariaDB (Synology / PC)
  participant UI as Web Dashboard (/home)

  Phone->>API: POST /api/ingest {symbol, price, volume, prev_close, source, ts}
  API->>API: Optional check X-Ingest-Token
  API->>DB: Lookup instrument + upsert 1m, 5m, 15m, 1h candles (ingest_origin='stockclockone')
  API->>DB: Update instruments.last_ingest_at = UTC now
  API->>Col: Mark symbol as phone-fed (pause server HTTP pull for 180s)
  API-->>Phone: 200 OK {status: "ok", updated_timeframes: ["1m","5m","15m","1h"]}
  Phone->>Phone: Update PC/NAS pill → "→ NAS N" (green)

  loop Every 60s (REFRESH_SECONDS)
    Col->>DB: Query active instruments
    alt All instruments pushed within 180s
      Col-->>Col: Stay in Standby (0 redundant API calls)
    else Some instruments idle > 180s
      Col->>DB: Fetch only idle symbols & upsert (ingest_origin='pull')
    end
  end

  UI->>API: GET /api/overview?window=60
  API-->>UI: 200 OK (~43 ms warm SWR cache) + live collector status
```

---

## 3. Collector Mode State Machine (`COLLECTOR_MODE=auto`)

```mermaid
stateDiagram-v2
  [*] --> ServerPull : Server boot (no recent phone push)

  ServerPull --> Hybrid : First symbol pushed via /api/ingest
  Hybrid --> PhoneFeeding : All active symbols pushed within 180s
  PhoneFeeding --> Hybrid : At least 1 symbol idle > 180s
  Hybrid --> ServerPull : All symbols idle > 180s

  state ServerPull {
    [*] --> PullingAll
    PullingAll : PC / NAS polls all 50 active symbols directly
    PullingAll : Data Flow status = "Server pulling from API"
  }

  state Hybrid {
    [*] --> SplitLoad
    SplitLoad : Phone feeds active watchlist; Server fills remaining symbols
    SplitLoad : Data Flow status = "Hybrid (Phone + Server)"
  }

  state PhoneFeeding {
    [*] --> Standby
    Standby : Server pauses API calls for phone-fed symbols
    Standby : Data Flow status = "Phone feeding • Server standby"
  }
```

### Supported `COLLECTOR_MODE` Values

| Mode | Behavior | Recommended Use |
| --- | --- | --- |
| `auto` *(default)* | Polls APIs directly, but automatically pauses polling for any symbol pushed by Stock Clock One within `INGEST_PAUSE_SECONDS` (`180s`). | Home setup with optional always-on S20 FE phone |
| `pull` | Always polls APIs from the PC / Synology server; ignores phone pause state. | Headless 24/7 Synology NAS with no phone |
| `ingest` | Server never polls external APIs; relies strictly on `POST /api/ingest`. | Strict single-IP / mobile-only feeding |

---

## 4. Database Architecture & Data Dictionary (MariaDB)

```mermaid
erDiagram
  instruments ||--o{ candles : "instrument_id"

  instruments {
    int id PK "Auto-increment primary key"
    varchar name "Display company name (200)"
    varchar symbol "Exchange ticker e.g. AAPL, SAP.DE, PKO.WA (50)"
    varchar isin "Optional ISIN for cross-venue grouping (20)"
    varchar url "Source quote URL (500)"
    varchar mic "ISO 10383 MIC e.g. XNAS, XNYS, XETR, XWAR (20)"
    varchar exchange "Human label: NASDAQ, NYSE, XETRA, GPW (40)"
    varchar source "yahoo | deutsche_boerse | tradingview | stockclockone"
    varchar currency "USD | EUR | PLN | ..."
    tinyint active "1 = collected, 0 = paused"
    tinyint main_view "1 = shown on /home, 0 = hidden"
    int sort_order "Custom drag-and-drop display order"
    datetime last_ingest_at "Last UTC push from Stock Clock One"
    datetime created_at "UTC naive creation time"
    datetime updated_at "UTC naive last edit time"
    datetime deleted_at "Soft-delete timestamp (nullable)"
  }

  candles {
    int id PK "Auto-increment primary key"
    varchar candle_uid UK "YYYYMMDD-HHMM-MIC-SYMBOL-TF (100)"
    int instrument_id FK "References instruments.id"
    varchar source "Feed source name (50)"
    varchar symbol "Ticker snapshot (50)"
    varchar timeframe "1m | 5m | 15m | 1h"
    datetime bucket_start "UTC bucket open timestamp"
    float open "Candle open price"
    float high "Candle high price"
    float low "Candle low price"
    float close "Candle close price"
    float volume "Bucket volume (NULL when unavailable)"
    float cum_volume "Cumulative daily volume from exchange"
    float prev_close "Previous official session close"
    float day_low "Session low reported by exchange"
    float day_high "Session high reported by exchange"
    int direction "2 = up (close>open), 1 = down, 0 = flat"
    float change_abs "close - open"
    float change_pct "((close - open) / open) * 100"
    varchar session_tag "PRE_MARKET | REGULAR | AFTER_HOURS | ..."
    varchar currency "Quote currency code"
    varchar ingest_origin "pull | stockclockone"
    varchar status "ok | partial | error"
    datetime google_ref_at "Reference NTP/Google time"
    datetime updated_at "Last UTC upsert timestamp"
  }

  logs {
    int id PK "Auto-increment primary key"
    int log_no_day "Sequential daily log counter"
    datetime occurred_at "UTC naive event time"
    varchar session_id "Server run session identifier"
    varchar source "collector | ingest | api | system"
    text description "Short readable event summary"
    text info "Optional structured detail payload"
    varchar status "ok | warn | error"
    varchar tone "positive | negative | neutral"
  }
```

### Indexes & Uniqueness Guarantees

| Table | Index / Constraint | Purpose |
| --- | --- | --- |
| `candles` | `UNIQUE (instrument_id, timeframe, bucket_start)` | Guarantees zero duplicate bars even if phone and server overlap |
| `candles` | `INDEX (instrument_id, timeframe, bucket_start)` | Fast sliding-window and session-mode chart queries |
| `candles` | `INDEX (candle_uid)` | Instant lookup by human-readable deterministic signature |

### Deterministic `candle_uid` Format

```text
20261229-1530-XNAS-AAPL-1m
└─ UTC Date ─┘ └Time┘ └MIC┘ └Ticker┘ └TF┘
```

### Performance & Retention

- **SWR Overview Cache:** `/api/overview` serves 50 active instruments via raw SQL tuple aggregation + a 60-second **stale-while-revalidate** in-memory cache (~**43 ms** warm response).
- **Batched SQL Export:** `/api/synology/export/sql` streams `REPLACE INTO` batches (200 rows per statement) with zero dependency on `mysqldump`.
- **Configurable Retention:** `RETENTION_DAYS_1M=30`, `RETENTION_DAYS_5M=90`, `RETENTION_DAYS_15M=180`, `RETENTION_DAYS_1H=0` (`0` = keep forever).

---

## 5. Options & German Warrant (`HEBEL`) Pipeline

Ported directly from **Stock Clock One** into `market_data.py` (`fetch_options_snapshot`) and exposed at `GET /api/instruments/<id>/options`:

```mermaid
flowchart LR
  REQ["GET /api/instruments/:id/options"] --> CACHE{"15-min\nin-memory cache?"}
  CACHE -->|Hit| OUT["JSON Response"]
  CACHE -->|Miss| ROUTE{"Exchange / Suffix"}
  ROUTE -->|".DE / .F / XETR / XFRA"| ONV["Onvista Derivatives API\n(Call/Put Count, P/C Ratio,\nTop CALL & PUT Leverage HEBEL + Strike)"]
  ROUTE -->|"US (NASDAQ / NYSE)"| YV7["Yahoo v7 Options Chain\n(Cookie/Crumb Handshake,\nCall/Put OI & Volume, P/C Ratio, Top Strikes)"]
  ROUTE -->|"GPW / Unsupported"| NONE["{ available: false }"]
  ONV & YV7 --> OUT
```

### Verified Live API Responses

| Ticker | Market | `source_label` | `kind` | Call / Put | P/C Ratio | Dominant | Top Call Leverage / Strike | Top Put Leverage / Strike |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `AAPL` | NASDAQ | `YAHOO` | `OI` | `10,558 / 10,978` | `1.04` | `PUT` | strike `345.0` | strike `340.0` |
| `RHM.DE` | XETRA | `DB/ONV` | `HEBEL` | `5,454 / 1,752` | `0.32` | `CALL` | **`7.47×`** (@ `780.0`) | **`16.75×`** (@ `800.0`) |
| `SAP.DE` | XETRA | `DB/ONV` | `HEBEL` | `3,048 / 802` | `0.26` | `CALL` | **`12.43×`** (@ `185.0`) | **`24.45×`** (@ `180.0`) |

---

## 6. Android Hardware Test Report (`Stock Clock One v2.0.0`)

Tested directly on physical hardware running the **exact same 50 public instruments** as the web tracker (`20 US + 20 DAX 40 + 10 GPW`; 20 monitored live + 30 queued for gentle 24h sweep).

| Parameter | Verified Value |
| --- | --- |
| **Test Device** | Samsung Galaxy S20 FE (`SM-G781B`) |
| **App Package / Version** | `com.example.stockclockone` · `versionCode = 2` · `versionName = "2.0.0"` |
| **Min / Target / Compile SDK** | Android API `26` / `36` / `37` |
| **Watchlist Storage Key** | `watchlist_items_v3` (auto-replaces legacy lists with the 50 public stocks) |
| **Always-Visible Status Pill** | Top-center `PC/NAS OFF` → `PC/NAS •` → `→ NAS` → `→ NAS N` → `PC/NAS !` |
| **USB Bridge Verification** | `adb reverse tcp:5050 tcp:5050` → `http://127.0.0.1:5050/api/status` (**HTTP 200 OK**) |
| **Host PC Server** | Windows workstation · Waitress WSGI (`pythonw.exe`, silent launcher) on `:5050` |
| **MariaDB Archive Size** | MariaDB `13.1.2-MariaDB` · `53,750+` candles · `~14.6 MB` |
| **Automated Smoke Tests** | `python tests/smoke_test.py` → **`ALL V3 SMOKE TESTS PASSED`** |

### Connecting S20 FE over LAN Wi-Fi

1. On the Windows host PC, allow inbound TCP `5050` on the **Private** network profile (PowerShell as Administrator):
   ```powershell
   New-NetFirewallRule -DisplayName "Stock Market Tracker 5050" -Direction Inbound -Protocol TCP -LocalPort 5050 -Action Allow -Profile Private
   ```
2. On the phone, open **Stock Clock One → Settings → Tracker Sync**, enter `http://<PC_LAN_IP>:5050`, tap **Test Link**, toggle **ON**, and tap **Save**.
3. For zero-firewall USB testing, run:
   ```bash
   adb reverse tcp:5050 tcp:5050
   ```
   and use `http://127.0.0.1:5050` in **Tracker Sync**.

---

## 7. Security & Privacy Checklist

- `.env` is ignored by Git; **Synology Docker ZIP** export explicitly excludes `.env`.
- Optional `INGEST_TOKEN` protects `POST /api/ingest` on shared Wi-Fi networks.
- Public repository contains **zero** personal tickers, tokens, passwords, or private LAN IP addresses.
- Safe file browser on `/synology` restricts browsing strictly to `logs/` and `backups/`.

---

*Built with **Antigravity (Google DeepMind)**.*
