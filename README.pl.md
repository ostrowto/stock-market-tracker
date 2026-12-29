# Stock Market Tracker (PL · v5)

> 🌍 **Języki:** [English (README.md)](README.md) · **Polski** · [Deutsch (README.de.md)](README.de.md)
> Wbudowany przełącznik języka w górnym pasku: **`PL | EN | DE`**.

Samodzielnie hostowana aplikacja **Flask + MariaDB + Waitress** do obserwacji sesji giełdowej na żywo, integracji z telefonem **Stock Clock One** oraz budowania bazy wiedzy o zachowaniu spółek.
Pobiera świece OHLCV (`1m`, `5m`, `15m`, `1h`) przez lekkie JSON API, uwzględnia **PRE-MARKET i AFTER-HOURS w USA**, porównuje kursy z indeksami (`NASDAQ`, `S&P 500`, `DAX`, `WIG20`), pokazuje **przepływ danych i energii w stylu auta elektrycznego (EV)** oraz udostępnia **Hub Synology** z eksportem jednym kliknięciem.

---

## Zrzuty ekranu

| Widok główny (3 kol., przepływ EV, Fokus i wykresy MAX/MIN) | Widok 2 kol. z większymi detalami i torcikami |
| :---: | :---: |
| ![Przegląd](docs/screenshots/home_overview.png) | ![Torciki 2 kol.](docs/screenshots/home_donuts_2col.png) |

| Hub Synology NAS i MariaDB (eksport CSV / SQL / Docker) |
| :---: |
| ![Hub Synology](docs/screenshots/synology_hub.png) |

---

## Przepływ danych i energii (EV Flow)

Gdy telefon **Stock Clock One** wysyła pobrane już notowania po Wi-Fi LAN (`POST /api/ingest`), serwer automatycznie wstrzymuje własne odpytywanie tych spółek (`COLLECTOR_MODE=auto`, `INGEST_PAUSE_SECONDS=180`). Dzięki temu źródła odpytujemy **tylko raz** (bez blokad IP), a komputer przechodzi w tryb **gotowości (oszczędność energii)**.

```mermaid
flowchart LR
  PH["📱 Stock Clock One\n(Samsung Galaxy S20 FE)"] -->|"LAN POST /api/ingest\n(Pauzuje API na 180 s)"| DB["🗄️ MariaDB · Synology NAS\n(Waitress WSGI + Flask)"]
  API["🌐 Yahoo Finance · Deutsche Börse · TradingView"] -->|"Zapasowe HTTP Pull\n(Gdy telefon nieaktywny)"| DB
  DB --> UI["💻 Panel WWW (PL / EN / DE)\n1/2/3 kol. · Torciki · Fokus · Synology"]
```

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
    int active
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

### Tabele

| Tabela | Rola | Klucze / Indeksy |
| --- | --- | --- |
| `instruments` | Obserwowane spółki, własna kolejność (`sort_order`), źródło i czas ostatniego push z telefonu | PK `id`, sortowanie `sort_order ASC, name ASC` |
| `candles` | Świece OHLCV `1m / 5m / 15m / 1h` bez duplikatów z unikalną sygnaturą `candle_uid` | Unique `(instrument_id, timeframe, bucket_start)` + `ix_candle_uid` |
| `logs` | Dziennik zdarzeń strumieniowany do górnego terminala na żywo | Sortowanie `occurred_at DESC` |

---

## Nowości w v5

- **Wizualizacja przepływu danych i energii (EV Flow)** na `/home` oraz w aplikacji **Stock Clock One** na Androidzie.
- **Nowe opcje na `/home`:**
  - **Liczba kolumn:** `1 kol.` | `2 kol.` | `3 kol.` (tryby 1 i 2 kol. mają wyższe wykresy oraz dodatkowe pola: `Prev Close`, `Day Low/High`, `Win Δ%`, `Avg ▲/▼`).
  - **Etykiety `MAX` / `MIN`** narysowane bezpośrednio na każdym wykresie iskrowym.
  - **Styl wykresów dla `1m / 5m / 15m / 1h`:** `Paski` | `Torciki` (pierścienie SVG) | `Słupki`.
  - **Sortowanie:** `Własna kolejność (/sources)`, `A–Z`, `Największa zmiana sesji`, `1h`, `5m`, `1m`.
  - **Przyklejona karta „Fokus / Lider ruchu”** nad siatką (można wyłączyć) — najmocniejszy ruch zawsze na górze bez skakania kafelków pod myszą!
- **Własna kolejność spółek (`/sources`):** przeciąganie wierszy (`⠿`) oraz przyciski `↑ / ↓`, zapisywane w MariaDB.
- **Hub Synology NAS i MariaDB (`/synology`):** statystyki bazy, przeglądarka bezpiecznych plików (`logs/` i `backups/`) i 3 paczki eksportowe jednym kliknięciem: **CSV ZIP**, **MariaDB SQL Dump** (bez `mysqldump`), **Docker Pack ZIP** (nigdy nie zawiera `.env`).
- **Domyślna publiczna lista 50 spółek:**
  - **20 USA (NYSE / NASDAQ):** `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ`
  - **20 Niemcy (DAX 40 / XETRA):** `SAP.DE`, `SIE.DE`, `ALV.DE`, `DTE.DE`, `AIR.DE`, `MBG.DE`, `BMW.DE`, `VOW3.DE`, `MUV2.DE`, `DB1.DE`, `BAS.DE`, `BAYN.DE`, `IFX.DE`, `ADS.DE`, `DHL.DE`, `EOAN.DE`, `RWE.DE`, `RHM.DE`, `MRK.DE`, `BEI.DE`
  - **10 Polska (GPW):** `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `SPL.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA`
- **Szybki cache SWR:** `/api/overview` dla 50 spółek odpowiada w **~43 ms** z pamięci podręcznej i odświeża się w tle.

---

## Środowisko testowe

| Element | Konfiguracja |
| --- | --- |
| **Komputer (serwer lokalny)** | Windows + Waitress WSGI (`pythonw.exe`, cichy start), port `5050` |
| **Baza danych** | MariaDB `13.1.2-MariaDB` (przetestowane na `53 750+` świec / `~14.6 MB`) |
| **Telefon towarzyszący** | **Samsung Galaxy S20 FE** (`SM-G781B`) z aplikacją **Stock Clock One** (Kotlin / Jetpack Compose) |
| **Połączenie** | Domowe Wi-Fi LAN (`POST /api/ingest`) lub USB `adb reverse tcp:5050 tcp:5050` |
| **Cel 24/7** | Synology Container Manager (`docker-compose.yml`) |

## Uruchomienie

- **Windows (cicho w tle):** kliknij `start.bat` (zatrzymanie: `stop.bat`; tryb z konsolą: `start.bat --console`).
- **Synology / Docker 24/7:** skopiuj `.env.example` do `.env`, ustaw hasło MariaDB i uruchom `docker compose up -d --build`.
- **Testy:** `python tests/smoke_test.py`

## Autorstwo

Tworzone we współpracy z **Antigravity (Google DeepMind)** · Pomysły analityczne inspirowane [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

> Wyłącznie do celów edukacyjnych i własnej obserwacji rynku. Nie stanowi porady inwestycyjnej.
