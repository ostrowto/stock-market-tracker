# Stock Market Tracker (DE · v5.1)

> 🌍 **Sprachen:** [English (README.md)](README.md) · [Polski (README.pl.md)](README.pl.md) · **Deutsch**
> 📐 **Architektur & Tests:** [Diagramme, DB-Wörterbuch & S20-Testbericht (docs/ARCHITECTURE.md)](docs/ARCHITECTURE.md)
> Integrierter Sprachumschalter in der Navigationsleiste: **`PL | EN | DE`**.

Selbst gehostete **Flask + MariaDB + Waitress**-Anwendung für Live-Börsensitzungen, Telefon-zu-NAS-Datenfluss (**Stock Clock One v2.0.0**), **Options- / Optionsschein-`HEBEL`-Analyse** (Onvista & Yahoo) und den Aufbau einer intraday Verhaltens-Wissensbasis.

---

## Screenshots

| Live-Übersicht (3-Wort-Logo, kompakter Datenfluss, 3 Spalten & MAX/MIN) | Ausgeklappter Datenfluss + 2-Spalten-Donut-Ansicht |
| :---: | :---: |
| ![Übersicht](docs/screenshots/home_overview.png) | ![Donut 2 Spalten](docs/screenshots/home_donuts_2col.png) |

| Detailansicht (`RHM.DE`) mit Live-`HEBEL`-Karte (Onvista) | Synology NAS & MariaDB Hub (CSV / SQL / Docker Export) |
| :---: | :---: |
| ![Details Options HEBEL](docs/screenshots/details_hebel.png) | ![Synology Hub](docs/screenshots/synology_hub.png) |

| Stock Clock One v2.0.0 auf Samsung Galaxy S20 FE (`SM-G781B`) — 50 Aktien & `PC/NAS`-Statussymbol |
| :---: |
| <img src="docs/screenshots/stock_clock_one_s20.png" width="640" alt="Stock Clock One v2.0.0 auf Samsung Galaxy S20 FE" /> |

---

## Single-Fetch-Datenfluss

Wenn **Stock Clock One v2.0.0** bereits abgerufene Kurse über WLAN oder USB (`POST /api/ingest`) sendet, pausiert der Server den eigenen API-Abruf für diese Symbole automatisch (`COLLECTOR_MODE=auto`, 180 s). Jede Quelle wird **nur einmal** abgefragt und der PC bleibt im **Standby**.

```mermaid
flowchart LR
  PH["📱 Stock Clock One v2.0.0\n(Samsung Galaxy S20 FE)"] -->|"LAN / USB POST /api/ingest\n(Pausiert API 180 s)"| DB["🗄️ MariaDB · Synology NAS\n(Waitress WSGI + Flask)"]
  API["🌐 Yahoo Finance · Deutsche Börse · Onvista · TV"] -->|"Fallback HTTP Pull"| DB
  DB --> UI["💻 Web-Dashboard (PL / EN / DE)\n3-Wort-Logo · Akkordeon · HEBEL · Synology"]
```

> Vollständiges **Sequenzdiagramm**, **Collector-Zustandsdiagramm**, **ER-Diagramm** und **Spaltenwörterbuch** siehe [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Neuerungen in v5.1

- **Gestapeltes 3-Wort-Logo (`Stock / Market / Tracker`)** spart Platz in der oberen Navigationsleiste.
- **Kompaktes Datenfluss-Akkordeon (`/home`):** standardmäßig eingeklappt (~34 px); ein Klick öffnet das animierte Flussdiagramm.
- **Live-Karte `Options / HEBEL` (`/details`):**
  - **Deutsche Aktien (`.DE` / `.F` / `XETR`):** Live **Onvista Derivatives API** — `CALL / PUT`-Anzahl, P/C-Ratio, Dominanz sowie höchster **Call/Put-`HEBEL` + Strike**.
  - **US-Aktien (`NASDAQ` / `NYSE`):** Live **Yahoo Finance v7 Options Chain** — Open Interest / Volumen, P/C-Ratio & Top-Strikes.
- **Stock Clock One v2.0.0 (Android):** `versionCode = 2`, immer sichtbare **`PC/NAS`-Verbindungsanzeige**, identische **50 Standard-Aktien** (`watchlist_items_v3`).
- **Dashboard-Optionen (`/home`):** `1 / 2 / 3 Spalten`, **`MAX` / `MIN`-Markierungen**, `Balken | Donuts | Säulen`, Sortierung (`Eigene Folge`, `A–Z`, `Sitzung %`, `1h %`, `5m %`, `1m %`) sowie **Top-Bewegung-Fokuskarte**.
- **Eigene Reihenfolge (`/sources`):** Drag-and-Drop (`⠿`) & `↑ / ↓`-Buttons in MariaDB.
- **Synology NAS & MariaDB Hub (`/synology`):** Tabellenübersicht, sicherer Datei-Browser und Ein-Klick-Exporte (**CSV ZIP**, **SQL-Dump**, **Docker-ZIP ohne `.env`**).
- **Standard-Watchlist (50 Werte):** 20 USA (NYSE/NASDAQ) + 20 Deutschland (DAX 40/XETRA) + 10 Polen (GPW Warschau).

---

## Testumgebung & Ergebnisse

| Komponente | Verifizierte Konfiguration |
| --- | --- |
| **Host-PC** | Windows + Waitress WSGI (`pythonw.exe`), Port `5050` |
| **Datenbank** | MariaDB `13.1.2-MariaDB` (`53.750+` Kerzen, `~14,6 MB`) |
| **Begleit-Smartphone** | **Samsung Galaxy S20 FE** (`SM-G781B`) · **Stock Clock One v2.0.0** |
| **USB-Bridge** | `adb reverse tcp:5050 tcp:5050` → `http://127.0.0.1:5050/api/status` (**HTTP 200 OK**) |
| **Live-Test Options / `HEBEL`** | `AAPL` (OI `1.04` P/C) · `RHM.DE` (`7.47×` C / `16.75×` P) · `SAP.DE` (`12.43×` C / `24.45×` P) |
| **Smoke-Tests** | `python tests/smoke_test.py` → **`ALL V3 SMOKE TESTS PASSED`** |
| **NAS-Ziel** | Synology Container Manager (`docker-compose.yml`) |

## Schnellstart

- **Windows (Hintergrund):** `start.bat` starten (Beenden: `stop.bat`; Konsole: `start.bat --console`).
- **Synology / Docker 24/7:** `.env.example` nach `.env` kopieren, Passwort setzen und `docker compose up -d --build` ausführen.
- **Tests:** `python tests/smoke_test.py`

## Mitwirkung

Erstellt mit **Antigravity (Google DeepMind)** · Quantitative Module inspiriert von [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

> Nur zu Bildungs- und Informationszwecken. Keine Anlageberatung.
