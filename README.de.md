# Stock Market Tracker (DE · v5.2)

> 🌍 **Sprachen:** [English (README.md)](README.md) *(Standard)* · [Polski (README.pl.md)](README.pl.md) · **Deutsch**
> 📐 **Architektur & DB:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 🐇 **Strategie-Szenarien (Formeln + Δt):** [docs/STRATEGIES.md](docs/STRATEGIES.md)
> Sprachumschalter in der Navigationsleiste: **`EN | PL | DE`** (Standard: **Englisch**).

Selbst gehostete **Flask + MariaDB + Waitress**-Anwendung für **58 globale Werte** (**USA, DAX 40, GPW Warschau, Krypto 24/7, Japan, Korea, Hongkong, Saudi-Arabien & iShares Biotech ETF `IBB`**), **Stock Clock One v2.0.0**, **Options- / `HEBEL`-Analyse**, **Stern-Pins (`★`)**, **tägliche DB-Statistiken** und leicht verständliche Strategie-Erklärungen.

---

## Neuerungen in v5.2

- **Krypto 24/7:** `BTC-USD`, `ETH-USD`, `SOL-USD` inkl. Filter **`Krypto (24/7)`** und UTC-Profil.
- **Asien, Nahost, China & Biotech-ETF live verifiziert:** `7203.T` (TSE), `005930.KS` (KRX), `2222.SR` (Tadawul), `0700.HK` (HKEX), `IBB` (**iShares Biotechnology ETF**) sowie korrekte Zeitzonen/Indizes für `.SS`, `.SZ`, `.HK`, `.T`, `.KS`, `.SR`.
- **Anpinnen per Stern (`★` / `☆`) auf `/home`:** direkt unter der **Top-Bewegung-Fokuskarte** fixiert (persistent in MariaDB `instruments.pinned`).
- **Tägliche DB-Übersicht (`GET /api/db/today`):** Leiste auf `/home` + KPI-Karte auf `/synology` (heutige Kerzen `1m/5m/15m/1h`, Telefon vs. API, aktive Symbole, Logs).
- **Kinderleichte Strategie-Szenarien (A–D) mit Formeln & Δt:** direkt in **`/strategies`** (`EN / PL / DE`) und ausführlich in [docs/STRATEGIES.md](docs/STRATEGIES.md).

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

---

## Schnellstart & Tests

- **Windows:** `start.bat` (Stopp: `stop.bat`).
- **Synology / Docker 24/7:** `cp .env.example .env` → Passwort setzen → `docker compose up -d --build`.
- **Tests:** `python tests/smoke_test.py`

## Mitwirkung

Erstellt mit **Antigravity (Google DeepMind)** · Inspiriert von [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).
