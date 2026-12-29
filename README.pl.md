# Stock Market Tracker (PL)

> 🌍 **Języki:** [English (README.md)](README.md) · **Polski** · [Deutsch (README.de.md)](README.de.md)
> Wbudowany przełącznik języka w górnym pasku: **`PL | EN | DE`**.

Samodzielnie hostowana aplikacja **Flask + MariaDB + Waitress** do obserwacji sesji giełdowej na żywo i budowania bazy wiedzy o zachowaniu spółek.
Pobiera świece OHLCV (`1m`, `5m`, `15m`, `1h`) przez lekkie, bezpośrednie JSON API (bez scrapowania przeglądarki), uwzględnia **PRE-MARKET i AFTER-HOURS w USA**, porównuje kurs z indeksem bazowym (`NASDAQ`, `S&P 500`, `DAX`, `WIG20`), buduje podsumowania **Dzień → Tydzień → Miesiąc** i rozkład godzinowy w czasie warszawskim (`Europe/Warsaw`).

---

## Jak to działa?

```mermaid
flowchart LR
  A["Yahoo · Deutsche Börse · TradingView"] --> C["Kolektor (auto / pull / ingest)"]
  P["Telefon Stock Clock One (POST /api/ingest)"] -->|"Pauzuje odczyt API na 180 s"| C
  C --> M["MariaDB: 1m → 5m → 15m → 1h + candle_uid"]
  M --> U["Przeglądarka: Pasek Live Log + Przegląd + Wykresy + Statystyki"]
```

### Unikalna sygnatura świecy (`candle_uid`)
Każda świeca ma jednoznaczne ID: `20261229-1530-XNAS-AAPL-1m` (`DATA-GODZINA_UTC-GIEŁDA-TICKER-INTERWAŁ`), co eliminuje duplikaty między PC, Synology i telefonem.

---

## Główne funkcje

- **Cichy start bez czarnego okna:** `start.bat` uruchamia `start_silent.vbs` (`pythonw.exe`). Wszystkie komunikaty i stan kolektora płyną w górnym pasku **Live Ticker / rozwijanym terminalu** w przeglądarce.
- **Tryb „Sesja bieżąca” vs „Okno przesuwne”:** domyślnie analizujesz całą aktualną sesję giełdową (w tym `PRE-MARKET` i `AFTER-HOURS`), albo przełączasz na klasyczne okno `N` świec.
- **Strona `/stats` (Baza wiedzy):** podsumowania **Poprzedni dzień**, **Tydzień (7 dni)** i **Miesiąc (30 dni)** z wykresami stóp zwrotu, wolumenu, rytmu godzinowego (PL) i infografiką działania systemu.
- **Filtry kursów i archiwum:** filtrowanie po fazie sesji, kierunku (`▲`/`▼`/`—`), dacie oraz wyszukiwarce UID/czasu (automatycznie rozwija archiwum z poprzednich dni).
- **Domyślna publiczna lista 30 spółek:**
  - **20 największych z USA (NYSE / NASDAQ):** `AAPL`, `MSFT`, `NVDA`, `AMZN`, `GOOGL`, `META`, `AVGO`, `TSLA`, `BRK-B`, `LLY`, `JPM`, `WMT`, `V`, `XOM`, `MA`, `ORCL`, `COST`, `HD`, `NFLX`, `JNJ`
  - **10 największych z Warszawy (GPW):** `PKO.WA`, `PKN.WA`, `PEO.WA`, `PZU.WA`, `SPL.WA`, `KGH.WA`, `LPP.WA`, `DNP.WA`, `ALE.WA`, `CDR.WA`
- **Kalendarz sesji (`/calendar`):** widok miesięczny dla giełd `US` / `GPW` / `DE` z dniami rozliczeniowymi (5/10/15/20/25/30), końcem miesiąca i OpEx — kliknięcie daty otwiera pełną tabelę historyczną i link do wykresu.
- **Laboratorium strategii A–D (`/strategies`):** tester reguł godzinowych „na papierze” z wyłącznikiem bezpieczeństwa Claude’a (po kosztach w bp), skaner dzienny **IBS + ATR(20)** (Gemini) oraz reżim **SMA 50/150/200** (Groka), plus **ORB 30 min** (ChatGPT) i bramka jakości danych na `/details`.
- **Strona informacyjna (`/guide`):** pełny opis działania paska na żywo (`Cykl #N`), różnic w liczbie świec (`390` USA vs `~470` GPW vs `~510` Niemcy) oraz wszystkich modułów analitycznych.
- **Jedno pobranie z telefonu (`POST /api/ingest`):** tryb `COLLECTOR_MODE=auto` automatycznie pauzuje własne odpytywanie spółek zasilonych przez telefon.

## Uruchomienie

- **Windows (cicho w tle):** kliknij `start.bat` (zatrzymanie: `stop.bat`; tryb z konsolą: `start.bat --console`).
- **Synology / Docker 24/7:** skopiuj `.env.example` do `.env`, ustaw hasło MariaDB i uruchom `docker compose up -d --build`.
- **Testy:** `python tests/smoke_test.py`

## Autorstwo

Tworzone we współpracy z **Antigravity (Google DeepMind)** · Pomysły analityczne inspirowane [Revelio-Trading/ai-trading-contest](https://github.com/Revelio-Trading/ai-trading-contest).

> Wyłącznie do celów edukacyjnych i własnej obserwacji rynku. Nie stanowi porady inwestycyjnej.
