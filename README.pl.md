# Stock Market Tracker (PL · v6.0)

> 🌍 **Języki:** [English (README.md)](README.md) *(domyślny)* · **Polski** · [Deutsch (README.de.md)](README.de.md)
> 📐 **Architektura i baza:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 🐇 **Scenariusze strategii:** [docs/STRATEGIES.md](docs/STRATEGIES.md) · ⚡ **Silnik C++20 i Strefa Inwestora:** [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md)
> Przełącznik języka w górnym pasku: **`EN | PL | DE`** (domyślnie startuje po **angielsku**).

Samodzielnie hostowana aplikacja **Flask + MariaDB + Waitress + C++20** obejmująca **58 globalnych instrumentów** (**USA, DAX 40, GPW, Krypto 24/7, Japonia, Korea, Hongkong, Arabia Saudyjska oraz ETF iShares Biotechnology `IBB`**), **Strefę Inwestora (10 profili PIN, 33 globalnych brokerów, Tryb Portfela, raporty Gmail EOD)**, **silnik projekcji świec C++20**, integrację z **Stock Clock One v2.0.0**, karty **Opcji / `HEBEL`**, **przypinanie gwiazdką `★`** i **dzienne statystyki zapisów w bazie**.

---

## Nowości w v6.0

- **Strefa Inwestora (`/investor`) — 10 profili na PIN (1 Master + 9 Inwestorów):** bezpieczne hashowanie `PBKDF2-HMAC-SHA256` (120 tys. iteracji + sól). Slot **#1 (Master)** może wchodzić na wszystkie 10 kont, zmieniać nazwy, maile oraz resetować/ustawiać PIN-y.
- **Zastrzeżenie edukacyjne i lista 33 globalnych brokerów:** pierwsze dodanie pozycji wymaga akceptacji komunikatu edukacyjnego. Lista obejmuje brokerów z **USA, Europy, Niemiec, Polski, Japonii, Azji i Krypto**.
- **Tryb Portfela na `/home`:** przełącznik **`Portfel`** pokazuje **zbiorczy baner wartości portfela** (wg waluty) oraz na każdym posiadanym kafelku liczbę akcji, brokera, wycenę na żywo i niezrealizowany zysk/stratę (P&L).
- **Email EOD z Gmaila (SMTP TLS):** wysyłka ręczna (**Wyślij podsumowanie teraz**) oraz automatyczna codziennie o `EMAIL_SCHEDULE_TIME` (domyślnie `22:15` czasu warszawskiego) przez **Hasło aplikacji Google**.
- **Silnik predykcji świec w C++20 (`cpp/candle_engine.cpp`):** zoptymalizowana struktura **SoA** obliczająca cechy świec, `EMA(9/21)`, `RSI(14)`, `ATR(14)`, rozpoznawanie formacji (`DOJI`, `HAMMER`, `SHOOTING_STAR`, `ENGULFING`) oraz **projekcję log-zwrotów z stożkiem zmienności ±1σ (`+1 / +5 / +15` świec)** i pomiarem czasu w `μs`. Kompilowany automatycznie w Dockerze (`g++ -O3 -std=c++20`), z dokładnym odpowiednikiem Pythona na komputerach bez kompilatora C++. Szczegóły w [docs/CPP_ENGINE.md](docs/CPP_ENGINE.md).

---

## Nowości w v5.2

- **Kryptowaluty 24/7:** `BTC-USD` (Bitcoin), `ETH-USD` (Ethereum), `SOL-USD` (Solana) z osobną zakładką **`Krypto (24/7)`** na `/home` i profilem UTC 24/7.
- **Azja, Arabia Saudyjska, Chiny i ETF biotechnologiczny:** dodane `7203.T` (Toyota, TSE), `005930.KS` (Samsung, KRX), `2222.SR` (Saudi Aramco, Tadawul), `0700.HK` (Tencent, HKEX) oraz **`IBB`** (**iShares Biotechnology ETF**).
- **Co się stanie po dodaniu chińskiej spółki lub `IBB`?** Sprawdzone na żywo! Zarówno `0700.HK` (`HKD`, `1 474` świece), `600519.SS` (`CNY`, `1 191` świec), chińskie ADR `BABA` (`USD`, `2 791` świec + live **Opcje OI** P/C `0.65`), jak i `IBB` (`USD`, `1 667` świec + live **Opcje OI** P/C `1.24`) działają od strzału! Pełna tabela w [docs/STRATEGIES.md](docs/STRATEGIES.md).
- **Przypinanie gwiazdką (`★` / `☆`) na `/home`:** kliknij gwiazdkę na dowolnym kafelku, aby przypiąć go **bezpośrednio pod liderem ruchu** (zapisywane trwale w MariaDB `instruments.pinned`).
- **Dzienna przeglądówka zapisów w bazie (`GET /api/db/today`):** pasek na `/home` oraz karta KPI na `/synology` pokazują, **ile świec zapisało się dzisiaj (`1m/5m/15m/1h`)**, podział **Telefon vs API**, liczbę zaktualizowanych symboli i logów.
- **Łopatologiczne scenariusze strategii (A–D) z wzorami i $\Delta t$:** wbudowane w **`/strategies`** (`EN / PL / DE`) oraz rozbudowane w [docs/STRATEGIES.md](docs/STRATEGIES.md).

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

---

## Uruchomienie i testy

- **Windows (cicho):** `start.bat` (zatrzymanie: `stop.bat`).
- **Synology / Docker 24/7:** `cp .env.example .env` → wpisz hasło MariaDB → `docker compose up -d --build`.
- **Testy:** `python tests/smoke_test.py`

## Autorstwo

Tworzone we współpracy z **Antigravity (Google DeepMind)** · Inspirowane [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).
