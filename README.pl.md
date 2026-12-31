# Stock Market Tracker (PL)

> 🌍 **Języki:** [English (README.md)](README.md) *(domyślny)* · **Polski** · [Deutsch (README.de.md)](README.de.md)
> 📐 **Architektura i baza:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 📊 **Strategie:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **Silnik C++20 i Strefa Inwestora:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md) · 🕯️ **Plan formacji:** [docs/PATTERN_ROADMAP.md](docs/PATTERN_ROADMAP.md) · 📜 **Pełna historia wersji:** [CHANGELOG.md](CHANGELOG.md)
> Przełącznik języka w górnym pasku: **`EN | PL | DE`**.

**Zobacz *kiedy* rynek naprawdę się porusza — nie tylko na jakiej cenie się zamknął.**
Stock Market Tracker to samodzielnie hostowana platforma analityczna **Flask + MySQL/MariaDB + Waitress + C++20**, która daje Ci pełną własność bazy historycznych świec intraday, **10 prywatnych profili na PIN**, **statystyczny rozkład godzinowy** oraz **modularną analizę ilościową C++20** dla **61 globalnych instrumentów** (USA, DAX 40 z weryfikacją **Deutsche Börse XETR/XFRA**, GPW, Krypto 24/7, **Złoto i Ropa**, Azja, Bliski Wschód oraz ETF `IBB`).

---

## Aktualne możliwości aplikacji *(jeden scalony opis)*

### 1. Rozkład godzinowy między rynkami (`/hourly` i `/instrument/<id>`)
- **Podwójny zegar:** czas warszawski (`Europe/Warsaw`, CET/CEST) obok lokalnego czasu giełdy (`NY`, `DE`, `PL`, `UTC`, `TYO`, `RUH` z obsługą zmiany czasu DST).
- **Ścisłe zakresy dat:** osobne przyciski **`Dziś`**, **`Ostatnia sesja`**, **`7 dni`**, **`30 dni`** oraz **`Wszystko`** (widok *Dziś* nie miesza godzin z wczorajszej sesji).
- **Słupki 20px z liczbą świec**, kolumna **`% Share`** sumowana do **`100.0%`**, filtry dni tygodnia i kalendarzowe (`OpEx`, koniec miesiąca, dni rozliczeniowe) oraz automatyczne skany EOD (`22:15 CET/CEST`).
- **Ręczne odświeżanie z limitem 5 minut (`300 s`):** przycisk **`↻ Odśwież`** dla **1 spółki** (`/instrument/<id>`) oraz **`↻ Odśwież wszystkie`** (`/hourly`) z blokadą `HTTP 429` i licznikiem odliczającym czas do kolejnego pobrania.

### 2. Algorytm pobierania danych, rozkładu godzinowego i odświeżania (5 min)

```mermaid
flowchart LR
  SRC["🌐 Źródła zewnętrzne\nYahoo Finance · Deutsche Börse XETR\n(darmowe .DE/XETR: opóźn. ~15 min)"] -->|"Cykl auto (50 s)\nlub dane z telefonu"| COL["⚙️ Kolektor i normalizacja\nUTC floor(tf) · candle_uid\n(bez duplikatów)"]
  BTN["↻ Przycisk Odśwież\n1 spółka (/instrument/:id)\nlub wszystkie (/hourly)"] -->|"Blokada: 300 s (5 min)\n(HTTP 429 przy zbyt częstym kliknięciu)"| COL
  PH["📱 Stock Clock One\n(push LAN /api/ingest)"] -->|"Pauzuje pull 180 s"| COL
  COL -->|"Upsert 1m / 5m / 15m / 1h"| DB["🗄️ MySQL / MariaDB\ninstruments · candles · logs\npattern_scan_runs · signals"]
  DB --> AGG["📊 Silnik rozkładu godzinowego\nUTC → Europe/Warsaw (PL)\nDziś / Ost. sesja / 7d / 30d"]
  AGG --> UI["💻 Dashboard Web\n▲/▼/— · net% · wol. · % Share = 100.0%"]
```

> **Dlaczego po godz. 12:00 spółki z DAX (np. `RHM.DE`) nie mają od razu świecy `12:00`?**
> Darmowe notowania giełdy XETRA z **Yahoo Finance** oraz publicznego API **Deutsche Börse** mają standardowe **~15-minutowe opóźnienie** (zweryfikowane na żywo: o `12:40 PL` oba źródła zwracały świece do `12:24 PL`). Godzina `12:00` pojawia się automatycznie ok. **`12:15–12:16 PL`**.
>
> **Dlaczego limit odświeżania wynosi 5 minut?**
> Kolektor w tle i tak odświeża świece automatycznie co ~50 s. Limit **5 minut** chroni adres IP przed blokadą u dostawców danych i jest optymalny przy ~15-minutowym opóźnieniu darmowego feedu XETRA.

### 3. Pakiet ilościowy C++20 (`cpp/`) i przełącznik „Wszystkie funkcje”
Wszystkie moduły opcjonalne (MIT) są domyślnie wyłączone — możesz je włączać pojedynczo przez **`🧩 Modules`** albo **wszystkie naraz jednym przełącznikiem Master Switch** w panelu zalogowanego użytkownika (`/investor`, zapis w MySQL `investor_profiles.prefs_json`):
- **Silnik projekcji C++20 (`/strategies`):** `EMA(9/21)`, `RSI(14)`, `ATR(14)`, cienie świec oraz stożek zmienności na stacjonarnych log-zwrotach (`+1/+5/+15` świec, `±1σ`) wraz z jasnymi wyjaśnieniami w języku polskim.
- **Tester reguł godzinowych na papierze + wyłącznik bezpieczeństwa Claude’a:** backtest bez look-ahead z kosztami (`bp`), `Stop-Loss %` i automatyczną pauzą po słabej serii `N` transakcji.
- **Skaner formacji świecowych C++20 (`/patterns`, 35 formacji):**
  - **Wyszukiwarka spółek na górze** (`Wszystkie` lub wybór 1 konkretnej spółki).
  - **Kolumna z prawej strony** z krótkim, zwięzłym opisem **co dana formacja oznacza dla inwestora** (wszystkie 35 formacji).
  - **Trwały zapis w bazie MySQL** (`pattern_scan_runs`, `pattern_scan_signals`) razem z listą włączonych modułów.
- **Skuteczność historyczna (`AccuracyTrials`), znaczniki `▲/▼`, alerty live (`PATTERNS` po `candle_uid`), ZigZag & Fibonacci oraz opcjonalny skrót w e-mailu EOD.**

### 4. Prywatne profile PIN, automatyczne śledzenie i aplikacje mobilne
- **10 profili PIN** (`Slot #1 Master` + 9 kont), 34 globalnych brokerów, przełącznik **„Włącz wszystkie funkcje”** w `/investor`, backupy JSON w `logs/backups/` i kontrola Master-only na `/sources`.
- **Aplikacja Android — [ostrowto/stock-scanner](https://github.com/ostrowto/stock-scanner):** skanowanie portfela kamerą (Revolut, Trading 212, XTB, Saxo Bank, Uniwersalny; OCR 100% lokalnie), **logowanie po nazwie/e-mailu + PIN**, **zablokowane karty potwierdzenia** (*Odblokuj*) oraz **automatyczny upgrade do śledzenia live Yahoo** po zapisie pozycji.
- **Aplikacja Android — Stock Clock One:** zasilanie bazy przez LAN (`/api/ingest`) z automatyczną pauzą odpytywania serwera.

---

## Tabela testów (Windows · Samsung · Nothing · GitHub CI)

| Platforma / Urządzenie | Środowisko | Zakres testów | Status | Uwagi |
| --- | --- | --- | :---: | --- |
| **Windows (host PC)** | Windows · Python 3.13 · Waitress · MySQL 8 | Serwer, `smoke_test.py`, migracje DB, live Yahoo/DB XETR, limit 5 min i zapis skanów | ✅ OK | Jedyny proces `pythonw.exe` na `:5050` |
| **Samsung Galaxy S20 FE** (`SM-G781B`) | Android 13 (API 33) | `stock-scanner` APK (`8321e66`) + Stock Clock One (LAN ingest) | ✅ OK | OCR kamerą, logowanie profilem, karty potwierdzenia |
| **Nothing Phone (2a)** (`A142`) | Android (ADB `00060141T001506`) | `stock-scanner` APK (`e0b4ffa`) + `testDebugUnitTest` (14/14) | ✅ OK | Logowanie nazwą/e-mailem, synchronizacja zapisanych pozycji, przecinek i kropka |
| **Orange Pi Zero 3** (`1 GB RAM`, Allwinner H618) | Armbian Ubuntu 26.04 · Docker · MariaDB | Kolektor 24/7, backup Synology DS213j, `/power-swap`, watchdog zasilania, auto-fallback i `CHECK TABLE` | ✅ OK | Odzyskano 387 stron InnoDB po 2× zanikach zasilania; `CHECK TABLE` OK na 5 kluczowych tabelach |
| **GitHub Actions CI** | Ubuntu Latest · kontener `mysql:8.0` | `ci.yml` (`init_database`, `smoke_test.py`, sprawdzanie składni) | ✅ OK | Uruchamiane automatycznie przy push/PR do `master` |

---

## Automatyczne przełączanie awaryjne i samonaprawa *(bez otwartej przeglądarki)*

Wyobraź sobie ten system jak **sztafetę**: jeśli jedno urządzenie przestaje działać, kolejne samo przejmuje pałeczkę — nawet wtedy, gdy laptop jest wyłączony i nikt nie patrzy w przeglądarkę.

```mermaid
flowchart TD
  PHONE["📱 Telefon (Stock Clock One)\nGłówne źródło przez Wi-Fi /api/ingest"]
  PC["💻 Laptop / PC\nPodgląd w przeglądarce lub opcjonalny węzeł"]
  OPI["🟧 Orange Pi Zero 3 (serwer 24/7)\nMariaDB + Flask + Kolektor w tle"]
  SYNO["🗄️ Synology DS213j (opcjonalny)\nGodzinna kopia SMB (:05)"]
  API["🌐 Yahoo Finance · Deutsche Börse · TradingView"]

  PHONE -->|"Wysyła notowania co cykl\n(pauzuje pull serwera na 180 s)"| OPI
  API -->|"Awaryjne pobieranie po >180 s ciszy\n(działa nawet bez przeglądarki)"| OPI
  PC -.->|"Opcjonalny aktywny węzeł\n(timeout 120 s)"| OPI
  OPI -->|"Kopia .sql.gz co godzinę\n(lokalnie, jeśli NAS niedostępny)"| SYNO

  PHONE -.->|"✖ Rozładowanie / Wi-Fi / awaria\n(>180 s ciszy)"| F1["⚡ Auto-przejęcie przez Orange Pi\nLog HANDOVER · brak utraty danych"]
  F1 --> OPI
  PC -.->|"✖ Wyłączenie laptopa / awaria\n(>120 s ciszy)"| F2["⚡ Auto-przejęcie przez Orange Pi\nLog HANDOVER · kontynuacja zapisu"]
  F2 --> OPI
  OPI -.->|"✖ Zanik prądu / restart\n(zmiana boot_id)"| F3["🛡️ Watchdog + odzyskiwanie InnoDB\nWpis 'outage' w power_swap_runs\nTelefon dosypuje OfflineIngestQueue"]
  F3 --> OPI
  PHONE -.->|"✔ Powrót telefonu do sieci\n(auto_switch=True)"| R1["🔄 Automatyczny powrót\nTelefon znów jest źródłem głównym"]
  R1 --> PHONE
```

### Po ludzku: co się stanie, gdy padnie jeden element?

| Co się stało | Co musisz zrobić | Co system zrobi sam |
| --- | --- | --- |
| **📱 Padł telefon (bateria, Wi-Fi, zawieszenie)** | **Nic.** | Po **3 minutach (`180 s`)** ciszy **Orange Pi** sam zaczyna pobierać notowania prosto z API, zapisuje dokładną godzinę przejęcia w logach (`HANDOVER`) i oddaje rolę telefonowi, gdy ten wróci do sieci. |
| **💻 Wyłączyłeś laptopa albo się zawiesił** | **Nic** *(jeśli oglądasz Orange Pi)*. | Jeśli laptop był tylko ekranem, nic się nie zmienia. Jeśli zbierał dane jako aktywny węzeł, **Orange Pi** wykryje brak sygnału po **2 minutach (`120 s`)** i sam przejmie pobieranie. |
| **🟧 Zabrakło prądu na Orange Pi** | **Przywrócić zasilanie.** | Telefon buforuje notowania lokalnie (`OfflineIngestQueue`) i dosypuje je po powrocie serwera. MariaDB InnoDB automatycznie odzyskuje zatwierdzone dane, a watchdog `boot_id` zapisuje zdarzenie jako **`outage`** w `/power-swap` i ostrzega w **`🩺 Sprawdź stan`** przez 24h. |
| **🗄️ Synology NAS nie odpowiada** | **Nic.** | Zbieranie notowań idzie dalej bez przerwy. Kopie godzinowe zostają lokalnie na Orange Pi (`logs/backups/hourly/`), a diagnostyka zgłasza brak wysyłki na NAS. |

### Jak to działa technicznie (`collector.py` i `diagnostics.py`)
- **Kontrola timeoutów w pętli bez przeglądarki (`run_collection_cycle()`):** `_check_auto_fallback_to_pc()` i `_check_auto_fallback_from_pc()` wykonują się w **każdym cyklu kolektora**, nie tylko przy otwartym `/api/status`. Zmiana zapisuje się w `app_settings` (`collector_control`) i w logu `HANDOVER`.
- **Niezależna siatka bezpieczeństwa per spółka (`_is_fed_by_phone()`):** pomija odpytywanie API wyłącznie dla symboli z `last_ingest_at < 180 s`. Nawet jeśli telefon wciąż wysyła heartbeat, ale nie odświeża jednej spółki, serwer pobierze ją sam.
- **Odporność na wyścigi zapisu:** ingest telefonu zatwierdza każdą pozycję osobno z rollbackiem błędu; pull Yahoo pobiera dane HTTP **poza** otwartą transakcją bazy i ponawia zapis do 3 razy przy przejściowych błędach MySQL `1062` / `1213` / `1205`.
- **Spójność świec i stanów (`diagnostics.py`):** sprawdza anomalie OHLC (z tolerancją 32-bit `FLOAT`), luki 1m na krypto 24/7, opóźnienie rollupów `1m→5m/15m/1h`, puste kafelki na `/home`, nieplanowane zaniki zasilania (`power_swap_runs`) oraz rozjazd listy `DB ↔ Telefon`.

---

## Uruchomienie i testy *(działa w 100% na samym laptopie — bez telefonu, Orange Pi i Synology!)*

> **Nie bój się zaawansowanych funkcji!**
> Domyślnie (`APP_ROLE=full`) aplikacja działa **całkowicie samodzielnie na jednym komputerze/laptopie** z lokalną bazą MySQL lub MariaDB:
> - **Nie potrzebujesz telefonu** — komputer sam pobiera notowania z Yahoo Finance / Deutsche Börse (`COLLECTOR_MODE=auto`).
> - **Nie potrzebujesz Orange Pi** — gdy nie ustawisz `ORANGE_PI_URL`, baner przełączania i przycisk wyłączania pozostają ukryte.
> - **Nie potrzebujesz Synology NAS** — godzinny backup na DS213j jest wyłącznie opcją dla osób uruchamiających własny serwer 24/7.
> - Aplikacje Android (`Stock Clock One`, `Stock Scanner`), Orange Pi i Synology to **opcjonalne dodatki**, które możesz podpiąć później, jeśli zechcesz.
> - **Przełącznik widoków 1-klik na panelu głównym:** **Twoje spółki** (widoczne `main_view = 1`), **Obserwowane** (ukryte z panelu, nadal zbierane w tle) oraz **Wszystkie** (pełna lista z licznikami na żywo). Opcjonalny telefon `Stock Clock One` automatycznie synchronizuje widoczność 1:1 w obie strony (co 25 s i od razu po zmianie na telefonie; pigułka statusu znika po 5 s i wraca po dotknięciu ekranu).

```bash
# Opcja 1: Sam laptop / Windows (bez żadnego dodatkowego sprzętu)
cp .env.example .env   # zostaw APP_ROLE=full, wpisz dane lokalnej bazy MySQL/MariaDB
pip install -r requirements.txt
start.bat   # zatrzymanie: stop.bat

# Opcja 2: Opcjonalny serwer 24/7 (Docker / Orange Pi / Synology NAS)
cp .env.example .env && docker compose up -d --build

# Testy
python tests/smoke_test.py
```

## Zastrzeżenie edukacyjne i licencja

Wyłącznie do celów **edukacyjnych, badawczych i prywatnego śledzenia portfela** — nie stanowi porady inwestycyjnej. Licencja **[MIT](LICENSE)** (`Copyright (c) 2026 ostrowto`).
Pełna historia wersji: **[CHANGELOG.md](CHANGELOG.md)** · Instrukcja skanera Android: **[docs/STOCK_SCANNER_GUIDE.md](docs/STOCK_SCANNER_GUIDE.md)**.
