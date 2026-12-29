# Stock Market Tracker (PL · v5.1)

> 🌍 **Języki:** [English (README.md)](README.md) · **Polski** · [Deutsch (README.de.md)](README.de.md)
> 📐 **Szczegóły techniczne:** [Architektura, schemat bazy i testy na S20 (docs/ARCHITECTURE.md)](docs/ARCHITECTURE.md)
> Wbudowany przełącznik języka w górnym pasku: **`PL | EN | DE`**.

Samodzielnie hostowana aplikacja **Flask + MariaDB + Waitress** do obserwacji sesji giełdowej na żywo, integracji z telefonem **Stock Clock One v2.0.0**, podglądu **Opcji / niemieckiego `HEBEL` (`PUT/CALL` + dźwignia)** oraz budowania bazy wiedzy o zachowaniu spółek.
Pobiera świece OHLCV (`1m`, `5m`, `15m`, `1h`) przez lekkie JSON API, uwzględnia **PRE-MARKET i AFTER-HOURS w USA**, porównuje kursy z indeksami (`NASDAQ`, `S&P 500`, `DAX`, `WIG20`), pokazuje **kompaktowy rozwijany akordeon przepływu danych** i udostępnia **Hub Synology** z eksportem jednym kliknięciem.

---

## Zrzuty ekranu

| Widok główny (logo 3-wierszowe, zwinięty pasek przepływu, 3 kol. i MAX/MIN) | Rozwinięty akordeon przepływu + widok 2 kol. z torcikami |
| :---: | :---: |
| ![Przegląd](docs/screenshots/home_overview.png) | ![Torciki 2 kol.](docs/screenshots/home_donuts_2col.png) |

| Widok szczegółów (`RHM.DE`) z kartą `Options / HEBEL` (Onvista) | Hub Synology NAS i MariaDB (eksport CSV / SQL / Docker) |
| :---: | :---: |
| ![Details Options HEBEL](docs/screenshots/details_hebel.png) | ![Hub Synology](docs/screenshots/synology_hub.png) |

| Stock Clock One v2.0.0 na Samsung Galaxy S20 FE (`SM-G781B`) — 50 publicznych spółek i stała ikona `PC/NAS` |
| :---: |
| <img src="docs/screenshots/stock_clock_one_s20.png" width="640" alt="Stock Clock One v2.0.0 na Samsung Galaxy S20 FE" /> |

---

## Przepływ danych (Single-Fetch)

Gdy telefon **Stock Clock One v2.0.0** wysyła pobrane notowania po Wi-Fi LAN lub USB (`POST /api/ingest`), serwer automatycznie wstrzymuje własne odpytywanie tych spółek (`COLLECTOR_MODE=auto`, `INGEST_PAUSE_SECONDS=180`). Dzięki temu źródła odpytujemy **tylko raz** (bez blokad IP), a komputer pozostaje w trybie **gotowości**.

```mermaid
flowchart LR
  PH["📱 Stock Clock One v2.0.0\n(Samsung Galaxy S20 FE)"] -->|"LAN / USB POST /api/ingest\n(Pauzuje API na 180 s)"| DB["🗄️ MariaDB · Synology NAS\n(Waitress WSGI + Flask)"]
  API["🌐 Yahoo Finance · Deutsche Börse · Onvista · TV"] -->|"Zapasowe HTTP Pull\n(Gdy telefon nieaktywny)"| DB
  DB --> UI["💻 Panel WWW (PL / EN / DE)\nLogo 3-wierszowe · Akordeon · HEBEL · Synology"]
```

> Pełny **diagram sekwencji**, **maszynę stanów kolektora**, **schemat ER**, **słownik wszystkich kolumn MariaDB** i opis **pipeline'u Opcji / `HEBEL`** znajdziesz w [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Schemat bazy danych (MariaDB)

```mermaid
erDiagram
  instruments ||--o{ candles : "posiada świece OHLCV"
  instruments {
    int id PK
    varchar name
    varchar symbol
    varchar isin
    varchar mic
    varchar exchange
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
    int direction "2=wzrost, 1=spadek, 0=flat"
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

### Unikalna sygnatura świecy (`candle_uid`)

```text
20261229-1530-XNAS-AAPL-1m
└─ Data UTC ─┘ └Czas┘ └MIC┘ └Ticker┘ └TF┘
```

---

## Nowości w v5.1

- **Pionowe 3-wierszowe logo `Stock / Market / Tracker`** obok ikony — oszczędza miejsce w górnym pasku nawigacji.
- **Kompaktowy rozwijany akordeon „Przepływ danych” (`/home`):** domyślnie zwinięty do wąskiego paska (~34 px); kliknięcie rozwija pełny animowany schemat `Stock Clock One ↔ MariaDB · Synology ↔ API`.
- **Karta `Options / HEBEL` na `/details`:**
  - **Spółki niemieckie (`.DE` / `.F` / `XETR`):** live **Onvista Derivatives API** — liczba warrantów `CALL / PUT`, wskaźnik P/C, dominująca strona oraz najwyższa dźwignia **`HEBEL`** i strike!
  - **Spółki USA (`NASDAQ` / `NYSE`):** live **Yahoo Finance v7 Options Chain** — `CALL / PUT` Open Interest & Volume, P/C ratio i główne poziomy strike.
  - 15-minutowy cache po stronie serwera chroni przed limitami API.
- **Stock Clock One v2.0.0 (Android):**
  - Nowa wersja **`versionCode = 2`, `versionName = "2.0.0"`**.
  - **Zawsze widoczna symboliczna ikona połączenia `PC/NAS`** na głównym ekranie (`PC/NAS OFF`, `PC/NAS •`, `→ NAS`, `→ NAS N`, `PC/NAS !`).
  - Wgrana **dokładnie ta sama lista 50 publicznych spółek** (`watchlist_items_v3`) co w aplikacji WWW.
- **Opcje widoku `/home`:** `1 / 2 / 3 kol.`, etykiety **`MAX / MIN`** na wykresach iskrowych, styl **`Paski | Torciki | Słupki`**, sortowanie (`Własna kolejność`, `A–Z`, `Sesja %`, `1h %`, `5m %`, `1m %`) oraz przyklejona karta **Fokus / Lider ruchu**.
- **Własna kolejność spółek (`/sources`):** przeciąganie (`⠿`) i przyciski `↑ / ↓` zapisywane w MariaDB.
- **Hub Synology NAS i MariaDB (`/synology`):** statystyki bazy, przeglądarka `logs/` i `backups/` oraz 3 eksporty jednym kliknięciem: **CSV ZIP**, **MariaDB SQL Dump**, **Docker Pack ZIP** (bez `.env`).
- **Domyślna publiczna lista 50 spółek:**
  - **20 USA (NYSE / NASDAQ):** `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ`
  - **20 Niemcy (DAX 40 / XETRA):** `SAP.DE`, `SIE.DE`, `ALV.DE`, `DTE.DE`, `AIR.DE`, `MBG.DE`, `BMW.DE`, `VOW3.DE`, `MUV2.DE`, `DB1.DE`, `BAS.DE`, `BAYN.DE`, `IFX.DE`, `ADS.DE`, `DHL.DE`, `EOAN.DE`, `RWE.DE`, `RHM.DE`, `MRK.DE`, `BEI.DE`
  - **10 Polska (GPW):** `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `SPL.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA`
- **Cache SWR:** `/api/overview` dla 50 spółek odpowiada w **~43 ms**.

---

## Środowisko testowe i wyniki weryfikacji

| Element | Zweryfikowana konfiguracja |
| --- | --- |
| **Komputer (serwer lokalny)** | Windows + Waitress WSGI (`pythonw.exe`, cichy start), port `5050` |
| **Baza danych** | MariaDB `13.1.2-MariaDB` (`53 750+` świec / `~14.6 MB`) |
| **Telefon towarzyszący** | **Samsung Galaxy S20 FE** (`SM-G781B`) · **Stock Clock One v2.0.0** (`versionCode = 2`) |
| **Test połączenia USB** | `adb reverse tcp:5050 tcp:5050` → `http://127.0.0.1:5050/api/status` (**HTTP 200 OK**) |
| **Test live Opcje / `HEBEL`** | `AAPL` (OI `1.04` P/C) · `RHM.DE` (`7.47×` C / `16.75×` P) · `SAP.DE` (`12.43×` C / `24.45×` P) |
| **Testy automatyczne** | `python tests/smoke_test.py` → **`ALL V3 SMOKE TESTS PASSED`** |
| **Cel 24/7** | Synology Container Manager (`docker-compose.yml`) |

## Uruchomienie

- **Windows (cicho w tle):** kliknij `start.bat` (zatrzymanie: `stop.bat`; tryb z konsolą: `start.bat --console`).
- **Synology / Docker 24/7:** skopiuj `.env.example` do `.env`, ustaw hasło MariaDB i uruchom `docker compose up -d --build`.
- **Testy:** `python tests/smoke_test.py`

## Autorstwo

Tworzone we współpracy z **Antigravity (Google DeepMind)** · Pomysły analityczne inspirowane [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

> Wyłącznie do celów edukacyjnych i własnej obserwacji rynku. Nie stanowi porady inwestycyjnej.
