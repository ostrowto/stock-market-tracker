# Stock Market Tracker (DE · v5)

> 🌍 **Sprachen:** [English (README.md)](README.md) · [Polski (README.pl.md)](README.pl.md) · **Deutsch**
> Integrierter Sprachumschalter in der Navigationsleiste: **`PL | EN | DE`**.

Selbst gehostete **Flask + MariaDB + Waitress**-Anwendung für Live-Börsensitzungen, energiesparenden Telefon-zu-NAS-Datenfluss (**Stock Clock One**) und den Aufbau einer intraday Verhaltens-Wissensbasis.

---

## Screenshots

| Live-Übersicht (3 Spalten, EV-Fluss, Fokus & MAX/MIN Sparklines) | 2-Spalten-Ansicht mit Donut-Diagrammen |
| :---: | :---: |
| ![Übersicht](docs/screenshots/home_overview.png) | ![Donut 2 Spalten](docs/screenshots/home_donuts_2col.png) |

| Synology NAS & MariaDB Hub (Ein-Klick CSV / SQL / Docker Export) |
| :---: |
| ![Synology Hub](docs/screenshots/synology_hub.png) |

---

## EV-Daten- & Energiefluss

Wenn **Stock Clock One** bereits abgerufene Kurse über WLAN (`POST /api/ingest`) sendet, pausiert der Server den eigenen API-Abruf für diese Symbole automatisch (`COLLECTOR_MODE=auto`, 180 s). Jede Quelle wird **nur einmal** abgefragt und der PC bleibt im **Standby (Energie gespart)**.

```mermaid
flowchart LR
  PH["📱 Stock Clock One\n(Samsung Galaxy S20 FE)"] -->|"LAN POST /api/ingest\n(Pausiert API 180 s)"| DB["🗄️ MariaDB · Synology NAS\n(Waitress WSGI + Flask)"]
  API["🌐 Yahoo Finance · Deutsche Börse · TradingView"] -->|"Fallback HTTP Pull"| DB
  DB --> UI["💻 Web-Dashboard (PL / EN / DE)\n1/2/3 Spalten · Donuts · Fokus · Synology"]
```

---

## Datenbankschema (MariaDB)

```mermaid
erDiagram
  instruments ||--o{ candles : "hat OHLCV-Kerzen"
  instruments {
    int id PK
    varchar name
    varchar symbol
    varchar isin
    varchar mic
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
    datetime bucket_start "UTC"
    float open
    float high
    float low
    float close
    float volume
    int direction "2=hoch, 1=runter, 0=flat"
    float change_pct
    varchar session_tag
    varchar ingest_origin "pull | stockclockone"
  }
  logs {
    int id PK
    int log_no_day
    datetime occurred_at "UTC"
    varchar source
    text description
    varchar status
  }
```

---

## Neuerungen in v5

- **EV-Daten- & Energiefluss** in der Web-App (`/home`) und in **Stock Clock One** (Android).
- **Dashboard-Optionen (`/home`):** `1 / 2 / 3 Spalten`, **`MAX` / `MIN`-Markierungen** in den Sparklines, Diagrammtyp-Umschalter (`Balken | Donuts | Säulen`), Sortierung (`Eigene Folge`, `A–Z`, `Sitzung %`, `1h %`, `5m %`, `1m %`) sowie eine fixierte **Top-Bewegung-Fokuskarte**.
- **Eigene Reihenfolge (`/sources`):** Drag-and-Drop (`⠿`) und `↑ / ↓`-Buttons, gespeichert in MariaDB.
- **Synology NAS & MariaDB Hub (`/synology`):** Tabellenübersicht, sicherer Datei-Browser (`logs/` & `backups/`) und Ein-Klick-Exporte (**CSV ZIP**, **SQL-Dump**, **Docker-ZIP ohne `.env`**).
- **Standard-Watchlist (50 Werte):**
  - **20 USA (NYSE / NASDAQ):** `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ`
  - **20 Deutschland (DAX 40 / XETRA):** `SAP.DE`, `SIE.DE`, `ALV.DE`, `DTE.DE`, `AIR.DE`, `MBG.DE`, `BMW.DE`, `VOW3.DE`, `MUV2.DE`, `DB1.DE`, `BAS.DE`, `BAYN.DE`, `IFX.DE`, `ADS.DE`, `DHL.DE`, `EOAN.DE`, `RWE.DE`, `RHM.DE`, `MRK.DE`, `BEI.DE`
  - **10 Polen (GPW Warschau):** `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `SPL.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA`

---

## Testumgebung

| Komponente | Konfiguration |
| --- | --- |
| **Host-PC** | Windows + Waitress WSGI (`pythonw.exe`), Port `5050` |
| **Datenbank** | MariaDB `13.1.2-MariaDB` (`53.750+` Kerzen getestet, `~14,6 MB`) |
| **Begleit-Smartphone** | **Samsung Galaxy S20 FE** (`SM-G781B`) mit **Stock Clock One** |
| **Verbindung** | WLAN LAN (`POST /api/ingest`) oder USB `adb reverse tcp:5050 tcp:5050` |
| **NAS-Ziel** | Synology Container Manager (`docker-compose.yml`) |

## Schnellstart

- **Windows (Hintergrund):** `start.bat` starten (Beenden: `stop.bat`; Konsole: `start.bat --console`).
- **Synology / Docker 24/7:** `.env.example` nach `.env` kopieren, Passwort setzen und `docker compose up -d --build` ausführen.
- **Tests:** `python tests/smoke_test.py`

## Mitwirkung

Erstellt mit **Antigravity (Google DeepMind)** · Quantitative Module inspiriert von [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

> Nur zu Bildungs- und Informationszwecken. Keine Anlageberatung.
