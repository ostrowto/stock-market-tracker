# Stock Market Tracker

Historia dzisiejszych zmian i plan kolejnych etapów: [HISTORY_AND_NEXT_STAGES.md](HISTORY_AND_NEXT_STAGES.md).

## Cel aplikacji

Aplikacja ma gromadzić w czasie sesji dane rynkowe pochodzące z legalnie otwartych i dostępnych właścicielowi źródeł w lokalnej bazie danych właściciela. Obsługiwane źródła to Deutsche Börse Xetra, Deutsche Börse Frankfurt, Yahoo Finance i TradingView. Aplikacja jest narzędziem lokalnego monitorowania i archiwizacji obserwacji, a nie usługą publiczną ani przeznaczeniem do obchodzenia ograniczeń stron.

## Dane prywatne i publikacja

Repozytorium ma być prywatne. Nie opublikowano ani nie powinno się publikować:

- prawdziwych haseł i hasła root MariaDB,
- pliku `.env`,
- plików stanu sesji i historii lokalnej,
- danych użytkownika oraz profilu Chrome,
- katalogów danych MariaDB,
- tokenów, kluczy i secretów.

W repo są tylko przykładowe placeholdery i instrukcje uruchomienia. Zmienne środowiskowe należy skonfigurować lokalnie.

## Schemat logiczny

```text
INSTRUMENT (stock_tracker.instruments)
  id
  name
  symbol
  mic
  source
  currency
  active
  main_view
        |
        | instrument_id
        v
QUOTE (jedna z baz źródłowych: stock_xetra, stock_frankfurt,
       stock_yahoo, stock_tradingview)
  id
  instrument_id
  source
  symbol
  mic
  last_price
  bid
  ask
  currency
  source_timestamp
  fetched_at
  status
  raw_text
```

Relacja: jeden instrument ma wiele rekordów kursowych. Zbiory bazują na `instrument_id`.

## Architektura

```text
Widoczny Chrome -> strony źródłowe
       |
       | Chrome DevTools Protocol :9222
       v
Collector Flask/Python -> odczyt renderowanego DOM co 50 s
       |
       v
MariaDB 3306 -> osobne bazy źródłowe i stock_tracker
       |
       v
Flask UI :5050 -> aktualny kurs, historia i kalendarz
```

Google jest używane opcjonalnie tylko jako referencyjne źródło czasu przez nagłówek HTTP; aplikacja nie zmienia systemowo czasu bez osobnej, jawnej operacji administratora.

Referencyjny czas Google jest pobierany raz przy starcie kolektora, następnie cache jest odświeżany co 15 minut oraz o pełnej godzinie. Wartość cache jest zapisywana jako `google_reference_at` do wszystkich rekordów kursów pobranych w tym okresie. Pole może być `NULL`, jeśli Google nie zwróciło referencji; aplikacja nie wypełnia go wartością lokalną jako fałszywym odpowiednikiem czasu Google.

## Źródła i ograniczenia

Źródła są ograniczone do Xetra, Frankfurt, Yahoo Finance i TradingView. Automatyzacja nie obejmuje CAPTCHA ani logowania i nie powinna obchodzić ograniczeń serwisów. Dane opóźnione mogą być oznaczane przez źródło; Yahoo może mieć fallback ceny zamknięcia, jeśli bieżąca cena nie jest dostępna w DOM.

## Uruchomienie lokalne

1. Skopiuj `.env.example` do `.env` i uzupełnij lokalne dane MariaDB.
2. Zainstaluj: `python -m pip install -r requirements.txt`
3. Uruchom MariaDB i Chrome z portem CDP 9222.
4. Uruchom: `python app.py`
5. Otwórz `http://127.0.0.1:5050`
