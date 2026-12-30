# Stock Market Tracker (DE · v6.11)

> 🌍 **Sprachen:** [English (README.md)](README.md) *(Standard)* · [Polski (README.pl.md)](README.pl.md) · **Deutsch**
> 📐 **Architektur & DB:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 📊 **Strategien:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **C++20-Engine & Investor-Zone:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md) · 🕯️ **Muster-Roadmap:** [docs/PATTERN_ROADMAP.md](docs/PATTERN_ROADMAP.md) · 📜 **Versionsverlauf:** [CHANGELOG.md](CHANGELOG.md)
> Sprachumschalter in der Navigationsleiste: **`EN | PL | DE`** (Standard: **Englisch**).

**Sehen, *wann* sich Märkte wirklich bewegen — nicht nur, wo sie geschlossen haben.**
Stock Market Tracker ist eine selbst gehostete **Flask + MariaDB + Waitress + C++20**-Analyseplattform für **61 globale Instrumente** (USA, DAX 40 mit **offiziellem Deutsche-Börse-Live-Feed XETR/XFRA**, GPW Warschau, Krypto 24/7, **Gold & Öl-Futures**, Japan, Korea, Hongkong, Saudi-Arabien & iShares Biotech ETF `IBB`). Sie vereint eigene historische Intraday-Datenhaltung, **10 private PIN-Benutzerprofile** und eine **marktübergreifende Stundenanalyse** in Warschauer Zeit sowie lokaler Börsenzeit.

---

## Neu in v6.11 *(schließt die Roadmap `v6.6 → v6.11` ab)*
- **C++20-ZigZag-Engine & Fibonacci-Formationen (`cpp/zigzag_engine.hpp`, `zigzag_scanner.py`):** erkennt **klassische Formationen** (*Doppeltop/-boden*, *SKS / inverse SKS*, *Dreiecke*) sowie **harmonische Muster** (*AB=CD*, *Gartley*, *Bat*) in **`50–82 µs`** (`test_zigzag.exe`: **20/20 bestanden, `64 µs` bei 2000 Kerzen**).
- **4. optionales MIT-Modul (`0/4` ↔ `4/4`):** `zigzag_fibonacci` (standardmäßig **AUS**), Tab **`📐 ZigZag / Fib`** (`Dev %`, `Fib Tol`) und zuschaltbare Pivot-Polylinie im Chart.

## Neu in v6.10
- **Live-Muster-Monitor ohne Spam (`pattern_alerts.py`):** prüft nur **neu geschlossene `5m / 15m / 1h`-Kerzen** im Trendkontext (`score ≥ 60`), **dedupliziert über `candle_uid`** mit stillem Startup-Seeding.
- **`Muster`-Filter (`PATTERNS`) im Live-Log & optionaler EOD-E-Mail-Abschnitt:** `GET /api/patterns/monitor/status`, `POST /api/patterns/monitor/check` und optionale Muster-Tabelle in Gmail-EOD-Zusammenfassungen (`emailer.py`) nur für Profile mit aktiviertem `candlestick_ohlc_bak`.

## Neu in v6.9
- **Opt-In-Panel für MIT-Module (`🧩` in der Topbar, `static/modules.js`, `GET/POST /api/modules`):** alle konzeptionell inspirierten Open-Source-Erweiterungen sind standardmäßig **deaktiviert** und lassen sich einzeln mit GitHub-Quelle & MIT-Hinweis zuschalten (`revelio_signals`, `candlestick_ohlc_bak`, `motivewave_trend`), gespeichert im PIN-Profil oder `localStorage`.
- **Marktübergreifender `/patterns`-Scanner (C++20 `--batch`):** scannt alle **61 Instrumente in einem Durchlauf** (~`187 ms`) über `GET /api/patterns/scan` mit Markt-, Zeitrahmen-, Richtungs-, Trend- und Score-Filtern.
- **Zuschaltbare `▲/▼ Patterns`-Chartmarker:** optionales Overlay auf `canvas#candle-chart` (standardmäßig AUS).

---

## Warum Stock Market Tracker? (Stärken im Überblick)

### 1. Herzstück — Marktübergreifende Stundenverteilung (`/hourly`)
Klassische Kursportale zeigen nur einen Tageswert. **Stock Market Tracker macht aus jeder Kerze eine präzise Tageszeit-Statistik:**
- **Doppelte Uhrzeit:** Jede Stunde wird parallel in **Warschauer Zeit (MEZ/MESZ)** und der **lokalen Börsenzeit** (`NY`, `DE`, `PL`, `UTC`, `TYO`, `RUH`, inkl. Sommer-/Winterzeit) angezeigt.
- **`% Anteil`-Spalte & `Gesamt = 100.0%`:** Rechts neben jeder Stunde sehen Sie den prozentualen Anteil am gesamten Kerzenbestand, unten fasst eine Summenzeile alle Kerzen, die gewichtete Nettorendite, das Gesamtvolumen und exakt **`100.0%`** zusammen.
- **Automatische Tagesendanalyse (EOD):** Läuft täglich um `22:15 MEZ/MESZ` oder manuell auf Abruf und hebt die stärksten Aufwärts-, Abwärts-, Volumen- und Nettorendite-Stunden über alle Börsen hinweg hervor.

### 2. Persönliche PIN-Profile & gespeicherte Benutzerdaten (`/investor`)
Eine einzelne Synology-NAS- oder PC-Installation dient als **privates Cockpit für bis zu 10 Personen**:
- **10 PIN-geschützte Profile** (`Slot #1 Master` + 9 Investoren) mit gesalzenen `PBKDF2-HMAC-SHA256`-Hashes (120.000 Iterationen).
- **Profilgebundene Oberfläche:** Nach dem PIN-Login werden **Stern-Favoriten (`★`)**, **Diagrammtyp (Balken / Donuts / Säulen)**, **Raster (`1 / 2 / 3 Spalten`)**, **Sortierung**, **Marktfilter**, **Fokus-Modus** sowie der **Ein-/Ausklapp- und Sticky-Zustand** im Profil gespeichert und automatisch wiederhergestellt.
- **Lückenlose Live-Logs:** Jede Profilaktion (Login, Profilwechsel, Favoriten, Einstellungen, Depot-Änderungen) erscheint sofort in der oberen Live-Ticker-Leiste.
- **Eigene Depotdaten bei 33 globalen Brokern:** Nach Bestätigung des Bildungshinweises können Bestände erfasst, im **Depot-Modus** auf `/home` überblendet und optional täglich per **Gmail-SMTP** zusammengefasst werden.

### 3. Native C++20-Quantitative-Engine (`cpp/`)
Ein abhängigkeitsfreies **C++20-Paket** (`candle_engine.cpp`, `hourly_stats.hpp`, `pattern_scanner.hpp`, `hourly_analyzer_cli.cpp`) im cachefreundlichen **SoA**-Layout berechnet Kerzengeometrie, `EMA(9/21)`, `RSI(14)`, `ATR(14)`, Bollinger-Bänder, MACD, Stochastic `%K/%D`, VWAP, OBV, Risikokennzahlen (`Sharpe`, `Sortino`, `Max Drawdown`, `Calmar`), Kerzenmuster sowie stationäre Log-Return ±1σ-Projektionen im Mikrosekundenbereich.

### 4. So funktioniert die Anwendung
1. **Einmal erfassen, überall nutzen:** Entweder ruft der Server OHLCV-Daten von öffentlichen Portalen ab (`Yahoo Finance`, Fallback: `Deutsche Börse`, `TradingView`, `onvista`), **oder** die Begleit-App **Stock Clock One v2.0.0** liefert sie per LAN und pausiert Server-Polls automatisch.
2. **Dauerhafte Speicherung in MariaDB:** Jede Kerze (`1m/5m/15m/1h`) erhält eine eindeutige `candle_uid` ohne Duplikate.
3. **Auswerten & personalisieren:** Kompaktes, einklappbares/fixierbares `/home`-Cockpit, Tiefenanalyse auf **`/hourly`**, Detailcharts & `HEBEL`-Daten auf **`/details`**, Methodik in **`/strategies`**, Profile & Depot in **`/investor`**.
4. **Transparenz & Rechtliches:** Eine globale Fußzeile auf jeder Seite verlinkt direkt auf **`/legal`** mit Bildungshinweis und zusammengefassten Nutzungsbedingungen aller angebundenen Datenportale.

---

## Highlights der Versionen

### v6.8
- **Historische Trefferquoten-Engine in C++20 (`cpp/pattern_backtest.hpp`, `cpp/pattern_backtest.cpp`):** prüft alle 35 Muster über bis zu **`5000` Kerzen** in **`487 µs`** (ohne Look-ahead): Welford-Statistik, **`+1 / +5 / +15` Trefferquote & Rendite**, **`MFE / MAE`**, **`t-Stat (+5)`**, 3 Kohorten (*alle / trend-konform / Vol ≥1.2×*), `|Δ%|` für neutrale Kerzen sowie **`n < 10`**-Warnung.
- **Lazy-Loaded-Tab & Unit-Tests:** neuer Tab *Trefferquote* im `#pat-panel` (`GET /api/instruments/<id>/patterns/backtest`), **`cpp/tests/test_backtest.cpp`** (**43/43 bestanden**) und Screenshot `docs/screenshots/cpp_patterns_backtest.png`.

### v6.7
- **Wiederverwendbare C++20-Bibliothek (`cpp/pattern_library.hpp`) — 35 Muster & Scoring `0–99`:** `O(N)` `EMA(20/50)`, `SMA(50/200)`, Wilder `ATR(14)`, Volumenbestätigung (`Vol ≥ 1.2× SMA20`) und korrekte Präzedenz vor `Inside/Outside Bar` in **`33–90 µs`**.
- **Trend-Umschalter & C++-Unit-Tests:** **`EMA 20/50` | `SMA 50/200`**-Schalter, **`Score`**- und **`Vol ×`**-Badges im `#pat-panel`, synchronisierter Python-Fallback sowie **`cpp/tests/test_patterns.cpp`** (**43/43 bestanden, 35/35 Abdeckung**).

### v6.6
- **Schlankes C++20-Kerzenmuster-Vorschaumodul (`cpp/pattern_monitor.cpp`, `pattern_monitor.py`):** eigenständige Clean-Room-Implementierung ohne externe Abhängigkeiten zur Erkennung von **21 klassischen 1/2/3-Kerzen-Formationen** inkl. **`EMA20/EMA50`-Trendkontext**, `1.5s`-Timeout, `60s`-Cache und Python-Fallback.
- **Einklappbares Vorschau-Panel & modulare Roadmap (`v6.6` → `v6.11`):** asynchron geladenes Panel `#pat-panel` auf `/instrument/<id>` (`GET /api/instruments/<id>/patterns?tf=15m`), `1m`-Rauschwarnung, Dokumentation unter `/docs#candlestick-patterns`, MIT-Hinweise in `LICENSE` und vollständiger Stufenplan in [docs/PATTERN_ROADMAP.md](docs/PATTERN_ROADMAP.md). Vorschau: ![C++20-Muster-Vorschau](docs/screenshots/cpp_patterns_preview.png)

### v6.5
- **Offizieller Deutsche-Börse-Live-Feed (`XETR` / `XFRA`) für alle 20 DAX-Aktien:** verifizierte ISINs (inkl. Rheinmetall `RHM.DE` → `DE0007030009`), offizielle Tagesveränderung, EUR-Umsatz, `equity_key_data`-Kennzahlen, automatische Warnung bei Vortagesschluss-Abweichungen zwischen Yahoo und XETRA sowie 1-Klick-Tracking für `/compare`.
- **Höhere Stundenbalken (`20px`) mit zentrierter Kerzenanzahl:** gut lesbare schwarze Schrift direkt in jedem Balkensegment (alle Tabellenspalten bleiben unverändert).
- **Klickbare `candle_uid`-Vorschau & Gesamtdokumentation `/docs`:** ein Klick auf die Signatur in Spalte 2 öffnet ein modales Fenster mit symbolischer OHLC-SVG-Kerze; das eingekreiste **`i`** öffnet Ankerabschnitte auf `/docs` in einem neuen Tab.

### v6.4
- **Starter-Datenverwaltung nur für Master (`/sources`, `/investor`):** Nur **Master (Slot #1)** kann das Starter-Set (61 Aktien, ETFs, Krypto, Gold & Öl) entfernen/wiederherstellen und die Hintergrund-Erfassung steuern (`HTTP 403` für Slave-Profile). Mit Wahlmöglichkeit für Hintergrund-Erfassung und datiertem JSON-Backup (`logs/backups/`) ohne Datenverlust.
- **Gold & Öl (`GC=F`, `CL=F`, `BZ=F`):** Im Starter-Set enthalten mit eigenem Filter **`Rohstoffe (Gold/Öl)`** auf `/home`.
- **Unabhängige Schalter `Anzeigen` & `Erfassen (HG)`** für jede Zeile auf `/sources`.

### v6.3
- **Profilgebundene Speicherung (`prefs_json`):** Favoriten-Sterne, Diagrammtyp, Spaltenanzahl, Sortierung, Filter und Panel-Zustand werden pro PIN-Profil in MariaDB gespeichert und im Log protokolliert.
- **`% Anteil`-Spalte & `Gesamt = 100.0%`** auf `/hourly` und `/details`.
- **Globale Fußzeile & Unterseite `/legal`:** Bildungshinweis, Fehlerhinweis sowie Zusammenfassung & Direktlinks zu **Yahoo Finance**, **TradingView**, **Deutsche Börse / Xetra** und **onvista**.
- **Ausführliche Produktbeschreibung (EN / PL / DE)** & lokale C++20-Kompilierung verifiziert.

### v6.2
- Erweiterte C++20-Suite (`hourly_stats.hpp`, `pattern_scanner.hpp`, `hourly_analyzer_cli.cpp`), `.gitattributes` für GitHub-Languages-Erkennung (`~5,4%` C++).
- Einklappbares/fixierbares Steuerpanel auf `/home` sowie doppelte Uhrzeit (**Warschau PL · Ortszeit**) auf `/hourly`.

### v6.1 & v6.0
- Eigene `/hourly`-Seite + automatischer EOD-Snapshot + vollständiges [CHANGELOG.md](CHANGELOG.md).
- Investor-Zone (`/investor`, 10 PIN-Profile, 33 Broker, Depot-Modus, Gmail-EOD) & `cpp/candle_engine.cpp`.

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

## Schnellstart, C++20-Build & Tests

- **Windows:** `start.bat` (Stopp: `stop.bat`).
- **Synology / Docker 24/7:** `cp .env.example .env` → Passwort setzen → `docker compose up -d --build`.
- **C++20 lokal bauen:** `cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release && cmake --build cpp/build`
- **Tests:** `python tests/smoke_test.py`

## Bildungshinweis, Modell-Grenzen & Datenquellen

Diese Anwendung dient ausschließlich **Bildungs-, Analyse- und privaten Entwicklungszwecken** — Berechnungen und Signale können Fehler enthalten und stellen **keine Anlageberatung** dar.

> **Wichtige Hinweise zu den 4 adaptierten KI-Strategien** (aus [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest), Details in [docs/STRATEGIES.md](docs/STRATEGIES.md#assumptions-model-limitations--backtest-caveats) sowie in `/strategies` & `/legal`):
> - **Ein Backtest ist kein Gewinnversprechen.** Drei der vier Wettbewerbsstrategien nutzten Hebel (bis `1:30`).
> - **Feste Spreads, kein Slippage & Gebührensensitivität** (bei ~`4×` höheren Kosten verschwindet der Vorteil).
> - **Keine Dividenden** bei S&P 500 / `QQQ`; **Anpassung auf 2012–2020**; **KI-Trainingsdaten nach 2020**.
> - **Gemini Gap-Down-Risiko** (Limit auf `Close`, Ausführung auf nächstem `Open`; seltener `High == Low`-Tag hält 3 statt 2 Tage).
> - **Edges verblassen** — einer von Claudes 3 Trades wurde 2022 vom Safety Switch pausiert.

Marktdaten stammen von öffentlich zugänglichen Portalen (`Yahoo Finance`, `TradingView`, `Deutsche Börse / Xetra`, `onvista`). Zusammenfassungen und offizielle Links finden Sie auf **`/legal`**.

## Lizenz & Mitwirkung

Veröffentlicht unter der **[MIT-Lizenz](LICENSE)** (`Copyright (c) 2026 ostrowto`).
Strategiekonzepte adaptiert aus [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest) (**MIT-Lizenz**, `Copyright (c) 2026 Revelio-Trading`) — vollständiger Hinweis in [LICENSE](LICENSE).

Erstellt mit **Antigravity (Google DeepMind)**.
