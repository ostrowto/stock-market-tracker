# Stock Market Tracker (DE)

> 🌍 **Sprachen:** [English (README.md)](README.md) *(Standard)* · [Polski (README.pl.md)](README.pl.md) · **Deutsch**
> 📐 **Architektur & DB:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 📊 **Strategien:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **C++20-Engine & Investor-Zone:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md) · 📜 **Versionsverlauf:** [CHANGELOG.md](CHANGELOG.md)
> Sprachumschalter in der Topbar: **`EN | PL | DE`**.

**Sehen, *wann* sich Märkte wirklich bewegen — nicht nur, wo sie geschlossen haben.**
Stock Market Tracker ist eine selbst gehostete **Flask + MySQL/MariaDB + Waitress + C++20**-Analyseplattform für **61 globale Instrumente** (USA, DAX 40 mit **Deutsche-Börse-Live-Verifikation XETR/XFRA**, GPW Warschau, Krypto 24/7, **Gold & Öl-Futures**, Asien, Naher Osten & `IBB` Biotech ETF) mit **10 privaten PIN-Profilen**, **marktübergreifender Stundenanalyse** und **modularer C++20-Quant-Engine**.

---

## Aktueller Funktionsumfang *(zusammengefasst)*

- **Stundenverteilung (`/hourly` & `/instrument/<id>`):** parallele Anzeige in **Warschauer Zeit (`Europe/Warsaw`)** und lokaler Börsenzeit, strikte Bereiche (`Heute`, `Letzte Sitzung`, `7d`, `30d`, `Alle`), `20px`-Balken mit Kerzenanzahl, `% Anteil` (`100.0%`-Summenzeile) und **manuelles Refresh mit 5-Minuten-Limit (`300 s`, HTTP `429`)** für **ein einzelnes Wertpapier** oder **alle Instrumente**.
- **Modulare C++20-Suite (`cpp/`):** Candle Projection Engine (stationäre Log-Returns `±1σ`), Paper Tester + Claude Safety Switch, **35-Muster-Scanner (`/patterns`)** mit **Instrumentensuche oben**, **kurzer Anleger-Bedeutung rechts** und **MySQL-Speicherung (`pattern_scan_runs`, `pattern_scan_signals`)**, Backtest (`AccuracyTrials`), ZigZag & Fibonacci sowie `PATTERNS`-Live-Logs.
- **Zentraler Master-Schalter im Benutzerpanel (`/investor`):** alle optionalen MIT-Module mit **einem Schalter** aktivieren/deaktivieren (gespeichert in `investor_profiles.prefs_json`).
- **Mobile Begleit-Apps:** [ostrowto/stock-scanner](https://github.com/ostrowto/stock-scanner) (CameraX + lokales ML Kit OCR, Login per Name/E-Mail + PIN, gesperrte Bestätigungskarten, automatisches Live-Tracking-Upgrade) und Stock Clock One (LAN-Push `/api/ingest`).

## Datenfluss- & 5-Minuten-Refresh-Algorithmus

```mermaid
flowchart LR
  SRC["🌐 Externe Feeds\nYahoo Finance · Deutsche Börse XETR\n(Kostenloses .DE/XETR: ~15 Min verzögert)"] -->|"Auto-Zyklus (50 s)\noder Phone-Ingest"| COL["⚙️ Collector & Normalisierung\nUTC floor(tf) · candle_uid\n(keine Duplikate)"]
  BTN["↻ Manuelles Refresh\n1 Titel (/instrument/:id)\noder Alle (/hourly)"] -->|"Cooldown: 300 s (5 Min)\n(HTTP 429 bei zu häufigem Aufruf)"| COL
  COL -->|"Upsert 1m/5m/15m/1h"| DB["🗄️ MySQL / MariaDB\ninstruments · candles · logs\npattern_scan_runs · signals"]
  DB --> UI["💻 Stundenverteilung (PL)\n▲/▼/— · net% · Vol. · % Anteil = 100.0%"]
```

## Getestete Plattformen & Geräte

| Plattform / Gerät | Umgebung | Getestete Komponenten | Status | Hinweise |
| --- | --- | --- | :---: | --- |
| **Windows (Dev-Host)** | Windows · Python 3.13 · Waitress · MySQL 8 | Server, `smoke_test.py`, DB-Migrationen, Yahoo/XETR, 5-Min-Refresh & Scanner-Speicherung | ✅ OK | `pythonw.exe` auf `:5050` |
| **Samsung Galaxy S20 FE** (`SM-G781B`) | Android 13 (API 33) | `stock-scanner` APK (`8321e66`) & Stock Clock One LAN-Ingest | ✅ OK | Kamera-OCR, Profil-Login, Bestätigungskarten |
| **Nothing Phone (2a)** (`A142`) | Android (ADB `00060141T001506`) | `stock-scanner` APK (`e0b4ffa`) + `testDebugUnitTest` (14/14) | ✅ OK | Name/E-Mail-Login, DB-Sync, Komma/Punkt-Eingabe |
| **GitHub Actions CI** | Ubuntu Latest · `mysql:8.0` | `ci.yml` (`init_database`, `smoke_test.py`, Syntax-Checks) | ✅ OK | Automatisch bei Push/PR auf `master` |

---

## Schnellstart & Lizenz *(100 % eigenständig auf einem Laptop — ohne Handy, Orange Pi oder Synology!)*

> Standardmäßig (`APP_ROLE=full`) läuft die Anwendung **komplett allein auf einem Windows-Laptop** mit lokaler MySQL/MariaDB-Datenbank. Handy-Apps (`Stock Clock One`, `Stock Scanner`), Orange Pi und Synology NAS sind rein optionale Erweiterungen — ohne `ORANGE_PI_URL` bleiben alle Multi-Device-Hinweise automatisch ausgeblendet. Im Haupt-Dashboard schaltest du mit **1 Klick** zwischen **Twoje spółki** (sichtbar), **Obserwowane** (Hintergrund-Sammlung) und **Wszystkie** (alle) um; `Stock Clock One` synchronisiert die Sichtbarkeit automatisch in beide Richtungen.

```bash
cp .env.example .env && pip install -r requirements.txt && start.bat
# Optional 24/7 Docker / NAS:
docker compose up -d --build
python tests/smoke_test.py
```

Ausschließlich für **Bildungs- und Forschungszwecke** (keine Anlageberatung). Veröffentlicht unter **[MIT-Lizenz](LICENSE)** (`Copyright (c) 2026 ostrowto`).
Detaillierte Versionshistorie: **[CHANGELOG.md](CHANGELOG.md)**.
