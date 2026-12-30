# Stock Market Tracker (PL · v6.11)

> 🌍 **Języki:** [English (README.md)](README.md) *(domyślny)* · **Polski** · [Deutsch (README.de.md)](README.de.md)
> 📐 **Architektura i baza:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 📊 **Strategie:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **Silnik C++20 i Strefa Inwestora:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md) · 🕯️ **Plan formacji:** [docs/PATTERN_ROADMAP.md](docs/PATTERN_ROADMAP.md) · 📜 **Historia wersji:** [CHANGELOG.md](CHANGELOG.md)
> Przełącznik języka w górnym pasku: **`EN | PL | DE`** (domyślnie startuje po **angielsku**).

**Zobacz *kiedy* rynek naprawdę się porusza — nie tylko na jakiej cenie się zamknął.**
Stock Market Tracker to samodzielnie hostowana platforma analityczna **Flask + MariaDB + Waitress + C++20** stworzona dla inwestorów, pasjonatów danych i inżynierów, którzy chcą budować **własną bazę wiedzy rynkowej**, prowadzić **prywatne profile użytkowników na PIN** i odkrywać **statystyczny rytm godzinowy** na **61 globalnych instrumentach** (USA, DAX 40 z **notowaniami na żywo Deutsche Börse XETR/XFRA**, GPW, Krypto 24/7, **Złoto i Ropa**, Japonia, Korea, Hongkong, Arabia Saudyjska oraz ETF iShares Biotechnology `IBB`).

---

## Nowości w v6.11 *(zamyka roadmapę `v6.6 → v6.11`)*
- **Silnik pivotów ZigZag C++20 i formacje Fibonacciego (`cpp/zigzag_engine.hpp`, `zigzag_scanner.py`):** wykrywa **formacje klasyczne** (*Podwójny szczyt/dno*, *RGR / odwrócone RGR*, *Trójkąty*) i **harmoniczne** (*AB=CD*, *Gartley*, *Bat*) w **`50–82 µs`** (`test_zigzag.exe`: **20/20 passed, `64 µs` na 2000 świec**).
- **4. opcjonalny moduł MIT (`0/4` ↔ `4/4`):** `zigzag_fibonacci` (domyślnie **OFF**), zakładka **`📐 ZigZag / Fib`** (`Dev %`, `Fib Tol`) oraz przełączana linia pivotów na wykresie (`#chart-zigzag-btn`).

## Nowości w v6.10
- **Nienachalny monitoring live (`pattern_alerts.py`):** obserwuje wyłącznie **nowo zamknięte świece `5m / 15m / 1h`** zgodne z trendem (`score ≥ 60`), z **deduplikacją po `candle_uid`** i cichym seedowaniem przy starcie (zero spamu).
- **Filtr `Formacje` (`PATTERNS`) w pasku logów + opcjonalna sekcja w mailu EOD:** `GET /api/patterns/monitor/status`, `POST /api/patterns/monitor/check` oraz podsumowanie formacji w Gmail EOD (`emailer.py`) wysyłane **wyłącznie** dla profili z włączonym modułem `candlestick_ohlc_bak`.

## Nowości w v6.9
- **Panel opcjonalnych modułów MIT (`🧩` w górnym pasku, `static/modules.js`, `GET/POST /api/modules`):** wszystkie funkcje koncepcyjnie inspirowane projektami open-source są domyślnie **wyłączone** — użytkownik sam decyduje, które włączyć, widząc źródło na GitHubie i licencję MIT (`revelio_signals`, `candlestick_ohlc_bak`, `motivewave_trend`). Zapis w profilu PIN lub `localStorage`.
- **Skaner całego rynku `/patterns` (C++20 `--batch`):** skanuje **61 instrumentów w jednym przebiegu** (~`187 ms`) przez `GET /api/patterns/scan` z filtrami rynku, interwału, kierunku, trendu i minimalnego score.
- **Przełączane znaczniki `▲/▼ Patterns` na wykresie:** opcjonalna nakładka na `canvas#candle-chart` (domyślnie OFF).

---

## Dlaczego Stock Market Tracker? (Największe atuty)

### 1. Największy atut — Rozkład Godzinowy i analiza powtarzalnych zachowań (`/hourly`)
Większość serwisów giełdowych pokazuje jedną zmianę dzienną i gubi cały rytm dnia sesyjnego. **Stock Market Tracker zamienia każdą zapisaną świecę w precyzyjną mapę czasu:**
- **Podwójny zegar:** każda godzina widoczna jest jednocześnie w **czasie warszawskim (CET/CEST)** oraz w **lokalnym czasie danej giełdy** (`NY`, `DE`, `PL`, `UTC`, `TYO`, `RUH`, z automatyczną obsługą zmiany czasu DST).
- **Udział `% dnia` z prawej strony i wiersz `Razem = 100.0%`:** przy każdej godzinie widzisz dokładny procent wszystkich świec przypadający na daną godzinę, a na dole tabeli pełne podsumowanie: łączną liczbę świec, ważony wynik netto, sumę wolumenu oraz **`100.0%`**.
- **Automatyczne wykrywanie wzorców na koniec dnia:** codziennie o `22:15 CET/CEST` (lub jednym kliknięciem) system analizuje wszystkie giełdy i spółki, wskazując najsilniejsze godziny wzrostowe, spadkowe, wolumenowe oraz o najwyższej średniej stopie zwrotu netto — z filtrami dnia tygodnia, typu dnia (`OpEx`, koniec miesiąca, rozliczenia) i minimalnej liczby świec.

### 2. Prywatne profile PIN i zapis ustawień użytkownika (`/investor`)
Jedna instancja na domowym PC lub Synology NAS obsługuje aż **10 niezależnych użytkowników**:
- **10 profili chronionych PIN-em** (Slot **#1 Master** + 9 kont inwestorów) z bezpiecznym hashowaniem `PBKDF2-HMAC-SHA256` (120 tys. iteracji + sól).
- **Trwały zapis preferencji na koncie:** po zalogowaniu PIN-em Twoje **zagwiazdkowane spółki (`★`)**, styl wykresów (**Paski / Torciki / Słupki**), układ siatki (**1 / 2 / 3 kolumny**), sortowanie, filtr rynku, przycisk **Fokus** oraz stan zwinięcia/przypięcia panelu zapisują się w bazie MariaDB w Twoim profilu i odtwarzają się po kolejnym zalogowaniu.
- **Przejrzyste logi każdej akcji:** logowanie PIN, przełączenie profilu, zmiana gwiazdek, zapis preferencji oraz dodawanie/usuwanie pozycji trafiają natychmiast do paska logów na górze ekranu.
- **Własne dane portfela (33 globalnych brokerów):** po zaakceptowaniu komunikatu edukacyjnego możesz wprowadzić liczbę akcji, brokera i średnią cenę zakupu, a następnie jednym przełącznikiem aktywować **Tryb Portfela** na `/home` oraz włączyć dzienne podsumowanie **email przez Gmail SMTP**.

### 3. Natywny pakiet ilościowy C++20 (`cpp/`)
W repozytorium znajduje się **bezzależnościowy silnik C++20** (`candle_engine.cpp`, `hourly_stats.hpp`, `pattern_scanner.hpp`, `hourly_analyzer_cli.cpp`) oparty o strukturę **SoA** (przyjazną dla pamięci cache CPU): liczy cechy geometryczne świec, `EMA(9/21)`, `RSI(14)`, `ATR(14)`, wstęgi Bollingera, MACD, Stochastic `%K/%D`, VWAP, OBV, metryki ryzyka (`Sharpe`, `Sortino`, `Max Drawdown`, `Calmar`), wykrywanie formacji świecowych oraz projekcję log-zwrotów ±1σ (`+1 / +5 / +15` świec) z pomiarem czasu w mikrosekundach.

### 4. Jak działa aplikacja krok po kroku
1. **Zbieranie danych bez duplikatów:** komputer/Synology pobiera świece z publicznych portali (`Yahoo Finance`, fallback: `Deutsche Börse`, `TradingView`, `onvista`) **albo** telefon (**Stock Clock One v2.0.0**) przesyła je przez LAN i automatycznie wstrzymuje pobieranie z serwera.
2. **Budowanie bazy wiedzy w MariaDB:** każda świeca `1m / 5m / 15m / 1h` otrzymuje unikalny identyfikator `candle_uid`, więc historia rośnie bez powtórek.
3. **Analiza i personalizacja:** na zwijanym i przypinanym panelu `/home` obserwujesz rynek na żywo, na **`/hourly`** odkrywasz rozkład godzinowy, w **`/details`** przeglądasz wykresy i `HEBEL` / Opcje, w **`/strategies`** testujesz strategie, a w **`/investor`** zarządzasz własnym profilem i portfelem.
4. **Transparentność prawna:** na samym dole każdej strony znajduje się stopka edukacyjna z bezpośrednimi linkami do podstrony **`/legal`**, która zawiera podsumowanie warunków użytkowania dostawców danych wraz z oficjalnymi odnośnikami.

---

## Najważniejsze nowości

### v6.8
- **Silnik skuteczności historycznej C++20 (`cpp/pattern_backtest.hpp`, `cpp/pattern_backtest.cpp`):** ocenia wszystkie 35 formacji na historii do **`5000` świec** w **`487 µs`** (bez look-ahead): algorytm Welforda, **`% trafień` i średni zwrot `+1 / +5 / +15`**, **`MFE / MAE`**, statystyka **`t (+5)`**, podział na 3 kohorty (*wszystkie / zgodne z trendem / wolumen ≥1.2×*), ocena neutralnych po `|Δ%|` oraz oznaczenie **`n < 10`** (niska pewność).
- **Leniwie ładowana zakładka „Skuteczność” i testy:** dodano zakładkę w `#pat-panel` (`GET /api/instruments/<id>/patterns/backtest`), testy **`cpp/tests/test_backtest.cpp`** (**43/43 OK**) oraz zrzut `docs/screenshots/cpp_patterns_backtest.png`.

### v6.7
- **Współdzielona biblioteka C++20 (`cpp/pattern_library.hpp`) — 35 formacji i scoring `0–99`:** `O(N)` `EMA(20/50)`, `SMA(50/200)`, Wilder `ATR(14)`, potwierdzenie wolumenem (`Vol ≥ 1.2× SMA20`) oraz priorytetyzacja formacji specyficznych przed `Inside/Outside Bar` — czas obliczeń **`33–90 µs`** na do 1200 świecach.
- **Przełącznik trendu i testy jednostkowe C++:** przycisk **`EMA 20/50` | `SMA 50/200`**, odznaki **`Score`** i **`Vol ×`** w panelu `#pat-panel`, zsynchronizowany fallback Python oraz **`cpp/tests/test_patterns.cpp`** (**43/43 testów OK, 35/35 pokrycia katalogu**).

### v6.6
- **Lekki moduł podglądowy formacji świecowych w C++20 (`cpp/pattern_monitor.cpp`, `pattern_monitor.py`):** autorska implementacja bez zewnętrznych zależności rozpoznająca **21 klasycznych formacji 1/2/3-świecowych** wraz z kontekstem trendu **`EMA20/EMA50`**, twardym timeoutem `1.5s`, cache'em `60s` i automatycznym fallbackiem Pythona.
- **Zwijany panel podglądu i modułowa mapa zmian (`v6.6` → `v6.11`):** asynchroniczny panel `#pat-panel` na `/instrument/<id>` (`GET /api/instruments/<id>/patterns?tf=15m`) z ostrzeżeniem o szumie na `1m`, opisem na `/docs#candlestick-patterns`, notami licencji MIT w `LICENSE` oraz planem kolejnych wersji w [docs/PATTERN_ROADMAP.md](docs/PATTERN_ROADMAP.md). Podgląd: ![Podgląd formacji C++20](docs/screenshots/cpp_patterns_preview.png)

### v6.5
- **Oficjalne notowania na żywo Deutsche Börse (`XETR` / `XFRA`) dla 20 spółek DAX:** zweryfikowane ISIN-y (w tym Rheinmetall `RHM.DE` → `DE0007030009`), oficjalna zmiana dzienna, obrót w EUR, liczba fixingów, wskaźniki fundamentalne `equity_key_data`, ostrzeżenie o rozbieżności kursu odniesienia Yahoo vs XETRA (np. `+11.01%` vs `+1.33%`) oraz przycisk `+ Śledź XETR/XFRA live` pod `/compare`.
- **Wyższe paski rozkładu godzinowego (`20px`) z liczbą świec na środku:** czarna, czytelna czcionka na zielonych, czerwonych i szarych odcinkach (bez usuwania żadnej kolumny z tabeli).
- **Klikalna sygnatura świecy (`candle_uid`) + pełna dokumentacja `/docs`:** kliknięcie w ID w kolumnie 2 otwiera okno z symboliczną świecą OHLC SVG; kółko **`i`** pod tabelą otwiera nową kartę `/docs#candle-table` z dokładnym opisem wszystkich 12 kolumn.

### v6.4
- **Zarządzanie danymi startowymi tylko dla Mastera (`/sources`, `/investor`):** wyłącznie **Master (Slot #1)** może usuwać/przywracać zestaw startowy (61 spółek, ETF, krypto, złoto i ropa) oraz włączać/wyłączać zbieranie w tle (`HTTP 403` dla kont Slave). Przy usuwaniu aplikacja pyta, czy dalej pobierać w tle, czy zatrzymać; przy przywracaniu — czy dodać do własnych spółek, czy zapisać datowaną kopię zapasową JSON (`logs/backups/`) bez kasowania świec.
- **Złoto i Ropa (`GC=F`, `CL=F`, `BZ=F`):** dodane do zestawu startowego z osobnym filtrem **`Surowce (Złoto/Ropa)`** na `/home`.
- **Niezależne przełączniki `Pokaż` i `Zbieraj (tło)`** na liście `/sources` — możesz wyświetlać walor bez zbierania danych albo zbierać w tle bez wyświetlania.

### v6.3
- **Zapis ustawień użytkownika w profilu PIN (`prefs_json`):** zagwiazdkowane spółki (`★`), paski/torciki/słupki, układ `1/2/3 col`, sortowanie, filtr rynku, Fokus i stan panelu zapisywane są bezpośrednio w profilu użytkownika z wpisem w górnych logach.
- **Kolumna `% dnia` i wiersz `Razem = 100.0%`:** dodane na `/hourly` i w szczegółach spółki (`/details`) — pokazują procentowy udział każdej godziny oraz sumę świec i `100.0%` na dole tabeli.
- **Globalna stopka edukacyjna i podstrona `/legal`:** jasna informacja, że aplikacja służy celom edukacyjnym, może się mylić i zależy od portali publicznych — z linkami do podsumowanych warunków **Yahoo Finance**, **TradingView**, **Deutsche Börse / Xetra** oraz **onvista**.
- **Rozbudowana dokumentacja (EN / PL / DE)** oraz lokalna kompilacja silnika C++20.

### v6.2
- Rozszerzony pakiet C++20 (`hourly_stats.hpp`, `pattern_scanner.hpp`, `hourly_analyzer_cli.cpp`), `.gitattributes` dla wykrywania C++ w GitHub Languages (`~5,4%`).
- Zwijany/przypinany panel sterujący na `/home` (**`▾ Ukryj / ▸ Pokaż`**, **`📌 Przypnij`**) oraz podwójny zegar **PL + czas lokalny giełdy** na `/hourly`.

### v6.1 i v6.0
- Dedykowana strona `/hourly` + automatyczny snapshot EOD + pełny [CHANGELOG.md](CHANGELOG.md).
- Strefa Inwestora (`/investor`, 10 profili PIN, 33 brokerów, Tryb Portfela, Gmail EOD) i silnik `cpp/candle_engine.cpp`.

---

## Zrzuty ekranu

| Widok główny (logo 3-wierszowe, Saved Today, ★ Pins, 3 kol. i MAX/MIN) | Rozwinięty akordeon przepływu + widok 2 kol. z torcikami |
| :---: | :---: |
| ![Przegląd](docs/screenshots/home_overview.png) | ![Torciki 2 kol.](docs/screenshots/home_donuts_2col.png) |

| Widok szczegółów (`RHM.DE`) z kartą `Options / HEBEL` (Onvista) | Hub Synology NAS i MariaDB (Saved Today + eksporty) |
| :---: | :---: |
| ![Details Options HEBEL](docs/screenshots/details_hebel.png) | ![Hub Synology](docs/screenshots/synology_hub.png) |

| Stock Clock One v2.0.0 na Samsung Galaxy S20 FE (`SM-G781B`) |
| :---: |
| <img src="docs/screenshots/stock_clock_one_s20.png" width="640" alt="Stock Clock One v2.0.0 na Samsung Galaxy S20 FE" /> |

| Strefa Inwestora (`/investor`) — 10 profili PIN i portfel | Laboratorium (`/strategies`) — silnik projekcji C++20 |
| :---: | :---: |
| ![Strefa Inwestora](docs/screenshots/investor_zone.png) | ![Laboratorium C++20](docs/screenshots/strategies_playbook.png) |

| Analiza rozkładu godzinowego (`/hourly`) — giełdy i ranking powtarzalnych godzin |
| :---: |
| ![Analiza rozkładu godzinowego](docs/screenshots/hourly_analysis.png) |

---

## Uruchomienie, kompilacja C++20 i testy

- **Windows (cicho):** `start.bat` (zatrzymanie: `stop.bat`).
- **Synology / Docker 24/7:** `cp .env.example .env` → wpisz hasło MariaDB → `docker compose up -d --build`.
- **Kompilacja C++20:** `cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release && cmake --build cpp/build`
- **Testy:** `python tests/smoke_test.py`

## Zastrzeżenie edukacyjne, ograniczenia modeli i źródła danych

Aplikacja służy wyłącznie celom **edukacyjnym, analitycznym i badawczym** — obliczenia, projekcje i sygnały mogą się mylić i **nie stanowią porady inwestycyjnej**.

> **Ważne zastrzeżenia do 4 adaptowanych strategii AI** (na podstawie [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest), pełna lista w [docs/STRATEGIES.md](docs/STRATEGIES.md#assumptions-model-limitations--backtest-caveats) oraz w aplikacji na `/strategies` i `/legal`):
> - **Backtest nie jest obietnicą przyszłych zysków.** W konkursie 3 z 4 strategii używały dźwigni (do `1:30`), na której można szybko stracić kapitał.
> - **Stały spread, brak poślizgu i wrażliwość na prowizje** — podwojenie opłat obniża zysk strategii o małej przewadze (przy ~`4×` wyższych kosztach znika).
> - **Brak dywidend** w benchmarkach S&P 500 / `QQQ`; **dopasowanie do lat 2012–2020** (in-sample); **modele AI znały teksty po 2020 r.** mimo braku cen po 2020 r.
> - **Ryzyko luki cenowej u Gemini** (limit liczony na `Close`, realizacja na kolejnym `Open`; w rzadki dzień `High == Low` pozycja trwa 3 dni zamiast 2).
> - **Przewagi zanikają** — jedna z 3 transakcji Claude'a przestała działać w 2022 r. i zatrzymał ją wyłącznik bezpieczeństwa.

Dane rynkowe zależą od publicznie dostępnych portali (`Yahoo Finance`, `TradingView`, `Deutsche Börse / Xetra`, `onvista`). Pełne podsumowanie oraz linki do oficjalnych regulaminów znajdują się w aplikacji na podstronie **`/legal`**.

## Licencja i autorstwo

Projekt udostępniany na **[Licencji MIT](LICENSE)** (`Copyright (c) 2026 ostrowto`).
Koncepcje 4 strategii zaadaptowano z [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest) (**Licencja MIT**, `Copyright (c) 2026 Revelio-Trading`) — pełna nota licencyjna znajduje się w pliku [LICENSE](LICENSE).

## Aplikacja towarzysząca: Stock Scanner (Android, OCR kamerą)

Portfel każdego użytkownika (slot `1–10` + PIN) można skanować bezpośrednio z ekranu drugiego telefonu (**Revolut, Trading 212, XTB, Saxo Bank, Uniwersalny**) dzięki aplikacji **[ostrowto/stock-scanner](https://github.com/ostrowto/stock-scanner)** (CameraX + ML Kit OCR 100% lokalnie na urządzeniu, integracja przez `/api/v1/hub/*` i `/api/investor/positions/batch`).
Zawiera **kolorowy raport każdej odczytanej pozycji**, **Dziennik skanowania i zapisu** w pamięci aplikacji (ze statusem dopasowania z serwera), **wykrywanie duplikatów tickerów** z przyciskiem **Usuń duplikaty** oraz **lokalne przetwarzanie OCR**.
Pełna instrukcja (jak to działa, po co jest i jak napisać do autora po gotowe paczki testowe / APK): **[docs/STOCK_SCANNER_GUIDE.md](docs/STOCK_SCANNER_GUIDE.md)**. Podgląd w aplikacji webowej: `/investor/scanner` · Dokumentacja w aplikacji: `/docs#stock-scanner` · Przewodnik: `/guide#stock-scanner`.

Tworzone we współpracy z **Antigravity (Google DeepMind)**.
