# Stock Market Tracker (DE)

> 🌍 **Sprachen:** [English (README.md)](README.md) · [Polski (README.pl.md)](README.pl.md) · **Deutsch**
> Integrierter Sprachumschalter in der Navigationsleiste: **`PL | EN | DE`**.

Selbst gehostete **Flask + MariaDB + Waitress**-Anwendung für Live-Börsensitzungen und den Aufbau einer intraday Verhaltens-Wissensbasis.
Lädt OHLCV-Kerzen (`1m`, `5m`, `15m`, `1h`) über direkte JSON-APIs (ohne Browser-Scraping), erfasst komplette Handelssitzungen inkl. **US PRE-MARKET und AFTER-HOURS**, vergleicht Aktien mit ihrem Leitindex (`NASDAQ`, `S&P 500`, `DAX`, `WIG20`), erstellt **Tag → Woche → Monat**-Auswertungen und eine Stunden-Heatmap in `Europe/Warsaw`-Zeit.

---

## Funktionsweise

```mermaid
flowchart LR
  A["Yahoo · Deutsche Börse · TradingView"] --> C["Sammler (auto / pull / ingest)"]
  P["Stock Clock One Handy (POST /api/ingest)"] -->|"Pausiert API-Abruf 180 s"| C
  C --> M["MariaDB: 1m → 5m → 15m → 1h + candle_uid"]
  M --> U["Browser: Live-Ticker · Übersicht · Charts · Statistiken"]
```

### Eindeutige Kerzensignatur (`candle_uid`)
Jede Kerze erhält eine deterministische ID: `20261229-1530-XNAS-AAPL-1m` (`DATUM-UHRZEIT_UTC-BÖRSE-SYMBOL-INTERVALL`). So entstehen keine Duplikate zwischen PC, Synology und Handy-Sync.

---

## Hauptfunktionen

- **Stiller Start ohne Konsolenfenster:** `start.bat` startet `start_silent.vbs` (`pythonw.exe`). Alle Live-Logs und der Status laufen oben im **Live-Ticker / aufklappbaren Terminal** im Browser.
- **Sitzungsmodus vs. Gleitendes Fenster:** Standardmäßig wird der komplette letzte Handelstag (inkl. `PRE-MARKET` / `AFTER-HOURS`) gezeigt, alternativ das gleitende Fenster aus `N` Kerzen.
- **Statistik- & Wissensbasis-Seite (`/stats`):** Zusammenfassungen für **Vortag**, **Woche (7 Tage)** und **Monat (30 Tage)** mit Rendite-/Volumen-Balkendiagrammen, Stundenrhythmus und Prozessgrafik.
- **Öffentliche Standardliste (30 Werte):**
  - **20 größte US-Aktien (NYSE / NASDAQ):** `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ`
  - **10 größte Warschauer Aktien (GPW):** `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `SPL.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA`
- **Sitzungskalender (`/calendar`):** Monatsansicht je Börse (`US` / `GPW` / `DE`) mit Abrechnungstagen, Monatsende und OpEx sowie Klick-Drilldown in historische Sitzungen.
- **Strategie-Labor A–D (`/strategies`):** Papier-Tester für Stundenregeln mit Claude-Schutzschalter (nach Kosten in bp), Tages-Scanner **IBS + ATR(20)** (Gemini) & **SMA 50/150/200**-Regime (Grok) sowie **ORB 30m** (ChatGPT) und Datenqualitäts-Gate in `/details`.
- **Benutzerhandbuch (`/guide`):** Erklärt die Live-Leiste (`Zyklus #N`), Kerzenzahlen je Börse (`390` USA vs. `~470` GPW vs. `~510` DE) und alle 4 Module.
- **Einmalabruf mit Handy-Sync (`POST /api/ingest`):** Im Modus `COLLECTOR_MODE=auto` pausiert der Server den eigenen Abruf für frisch gepushte Werte automatisch für 180 s.

## Schnellstart

- **Windows (Hintergrund):** `start.bat` starten (Beenden: `stop.bat`; Debug-Konsole: `start.bat --console`).
- **Synology / Docker 24/7:** `.env.example` nach `.env` kopieren, Passwort setzen und `docker compose up -d --build` ausführen.
- **Tests:** `python tests/smoke_test.py`

## Mitwirkung

Erstellt mit **Antigravity (Google DeepMind)** · Quantitative Module inspiriert von [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

> Nur zu Bildungs- und Informationszwecken. Keine Anlageberatung.
