# Stock Market Tracker (DE · v6.1)

> 🌍 **Sprachen:** [English (README.md)](README.md) *(Standard)* · [Polski (README.pl.md)](README.pl.md) · **Deutsch**
> 📐 **Architektur & DB:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 📊 **Strategien:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **C++20-Engine & Investor-Zone:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md) · 📜 **Versionsverlauf:** [CHANGELOG.md](CHANGELOG.md)
> Sprachumschalter in der Navigationsleiste: **`EN | PL | DE`** (Standard: **Englisch**).

Selbst gehostete **Flask + MariaDB + Waitress + C++20**-Anwendung für **58 globale Werte** (**USA, DAX 40, GPW Warschau, Krypto 24/7, Japan, Korea, Hongkong, Saudi-Arabien & iShares Biotech ETF `IBB`**), **marktübergreifende Stundenanalyse (`/hourly`)**, **Investor-Zone (10 PIN-Profile, 33 globale Broker, Depot-Modus, Gmail-EOD-Bericht)**, **C++20-Kerzenprojektionen**, **Stock Clock One v2.0.0**, **Options- / `HEBEL`-Analyse**, **Stern-Pins (`★`)** und **tägliche DB-Statistiken**.

---

## Neuerungen in v6.1

- **Eigene Seite für Stundenverteilung & Musteranalyse (`/hourly`):** Marktübergreifende Auswertung über **alle 58 Werte und jede Börse** (`US`, `DE`, `GPW`, `CRYPTO`, `ASIA`, `ME`) in Warschauer Zeit — erkennt automatisch die stärksten Aufwärts-, Abwärts-, Volumen- und Nettorendite-Stunden.
- **Automatische Tagesendanalyse (EOD-Snapshot):** Läuft täglich um `EMAIL_SCHEDULE_TIME` (`22:15 MEZ/MESZ`) oder manuell per Button (`logs/eod_hourly_latest.json`).
- **Vollständige Versionshistorie ([CHANGELOG.md](CHANGELOG.md)):** Alle Entwicklungsschritte von **v1.0 bis v6.1**.
- **Sachliche Strategie-Dokumentation:** Einheitlicher, professioneller Ton auf `/strategies`, in [docs/STRATEGIES.md](docs/STRATEGIES.md) und allen READMEs.

---

## Neuerungen in v6.0

- **Investor-Zone (`/investor`) mit 10 PIN-Profilen (1 Master + 9 Investoren):** gesalzene `PBKDF2-HMAC-SHA256`-Hashes (120.000 Runden). Slot **#1 (Master)** kann alle 10 Profile betreten, umbenennen, E-Mails pflegen und PINs zurücksetzen.
- **Bildungshinweis & 33 globale Broker:** Erstmalige Positionserfassung erfordert Bestätigung des Bildungshinweises. Broker aus **USA, Europa, Deutschland, Polen, Japan, Asien & Krypto**.
- **Depot-Modus auf `/home`:** Ein Schalter blendet den **Depot-Gesamtwert** (nach Währung) sowie Bestand, Broker, Marktwert und G/V direkt auf den passenden Karten ein.
- **Täglicher Gmail-Bericht (SMTP TLS):** Sofortversand oder automatischer Versand um `EMAIL_SCHEDULE_TIME` (`22:15` Warschau) via Gmail-**App-Passwort**.
- **C++20-Kerzenprojektions-Engine (`cpp/candle_engine.cpp`):** Cache-freundliche **SoA**-Pipeline mit `EMA(9/21)`, `RSI(14)`, `ATR(14)`, Kerzenmuster-Erkennung (`DOJI`, `HAMMER`, `SHOOTING_STAR`, `ENGULFING`) und **stationärem Log-Return ±1σ-Kegel (`+1 / +5 / +15` Kerzen)** inkl. `μs`-Messung. Details in [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md).

---

## Neuerungen in v5.2

- **Krypto 24/7:** `BTC-USD`, `ETH-USD`, `SOL-USD` inkl. Filter **`Krypto (24/7)`** und UTC-Profil.
- **Asien, Nahost, China & Biotech-ETF live verifiziert:** `7203.T` (TSE), `005930.KS` (KRX), `2222.SR` (Tadawul), `0700.HK` (HKEX), `IBB` (**iShares Biotechnology ETF**) sowie korrekte Zeitzonen/Indizes für `.SS`, `.SZ`, `.HK`, `.T`, `.KS`, `.SR`.
- **Anpinnen per Stern (`★` / `☆`) auf `/home`:** direkt unter der **Top-Bewegung-Fokuskarte** fixiert (persistent in MariaDB `instruments.pinned`).
- **Tägliche DB-Übersicht (`GET /api/db/today`):** Leiste auf `/home` + KPI-Karte auf `/synology` (heutige Kerzen `1m/5m/15m/1h`, Telefon vs. API, aktive Symbole, Logs).
- **Verständliche Strategie-Methodik (A–D) mit Formeln & Δt:** direkt in **`/strategies`** (`EN / PL / DE`) und ausführlich in [docs/STRATEGIES.md](docs/STRATEGIES.md).

---

## Screenshots

| Live-Übersicht (EN-Standard, 3-Wort-Logo, Saved Today, ★ Pins) | Ausgeklappter Datenfluss + 2-Spalten-Donut-Ansicht |
| :---: | :---: |
| ![Übersicht](docs/screenshots/home_overview.png) | ![Donut 2 Spalten](docs/screenshots/home_donuts_2col.png) |

| Detailansicht (`RHM.DE`) mit Live-`HEBEL`-Karte | Synology NAS & MariaDB Hub |
| :---: | :---: |
| ![Details Options HEBEL](docs/screenshots/details_hebel.png) | ![Synology Hub](docs/screenshots/synology_hub.png) |

| Stock Clock One v2.0.0 auf Samsung Galaxy S20 FE (`SM-G781B`) |
| :---: |
| <img src="docs/screenshots/stock_clock_one_s20.png" width="640" alt="Stock Clock One v2.0.0 auf Samsung Galaxy S20 FE" /> |

| Investor-Zone (`/investor`) — 10 PIN-Profile & Depot | Strategie-Labor (`/strategies`) — C++20-Engine |
| :---: | :---: |
| ![Investor-Zone](docs/screenshots/investor_zone.png) | ![Strategie-Labor C++20](docs/screenshots/strategies_playbook.png) |

| Stundenverteilung & Musteranalyse (`/hourly`) — Börsen-Aggregate & Ranking |
| :---: |
| ![Stundenanalyse](docs/screenshots/hourly_analysis.png) |

---

## Schnellstart & Tests

- **Windows:** `start.bat` (Stopp: `stop.bat`).
- **Synology / Docker 24/7:** `cp .env.example .env` → Passwort setzen → `docker compose up -d --build`.
- **Tests:** `python tests/smoke_test.py`

## Mitwirkung

Erstellt mit **Antigravity (Google DeepMind)** · Inspiriert von [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).
