# Historia i dalsze etapy

## Stan na 27 grudnia 2026

Aplikacja nie jest jeszcze zakończona ani refaktoryzowana. Jest to działający lokalny
prototyp, który nadal ma dużą część kodu w jednym pliku `app.py`.

## Co zostało zrobione

### Uruchomienie i baza
- Flask uruchamia się lokalnie na porcie 5050.
- MariaDB/MySQL przechowuje instrumenty i osobne bazy źródłowe.
- Są osobne bazy dla Xetra, Frankfurt, Yahoo i TradingView.
- Chromium jest łączony pasywnie przez Chrome DevTools Protocol na porcie 9222.
- Kolektor odczytuje renderowany DOM bez przeładowywania i bez klikania stron.
- Domyślny cykl pobierania ustawiono na 50 sekund.

### Interfejs
- Dodano sepiowy/reader-style interfejs.
- Dodano Search, indeks liter A-Z, `!` i `All`.
- Dodano zakładki instrumentów i widok główny.
- Panel „Dodaj źródło” przeniesiono na stronę `/sources`.
- Strona `/sources` zawiera tabelę instrumentów, linków i działań.
- Dodano ekran logów z przewijaniem, kalendarzem logów i trwałymi plikami sesji.
- Dodano paski 1m/5m/15m/1h oraz osobny countdown kolejnego pobrania 50 s.

### Instrumenty i źródła
- Obsługiwane są Xetra, Frankfurt, Yahoo Finance i TradingView.
- Dodawanie i edycja URL zostały dodane z rozpoznaniem źródła i symbolu.
- Zmiany wymagają potwierdzenia użytkownika.
- Aktualizacja nazw odczytuje nazwę ze źródła i proponuje zmianę.
- Przykład: ticker Yahoo `HELP` został rozpoznany jako `Helus Pharma Inc`.
- Instrumenty mają daty: dodania, modyfikacji i soft-delete.

### Historia kursów
- Historia została ograniczona do 60 ostatnich rekordów.
- Aktualny/najnowszy rekord jest u góry i numeracja jest rolowana w dół.
- Dodano marker interwałów 5M/15M/30M/1H jako osobną kolumnę.
- Usunięto sumę kursów z widoku.
- Pokazywana jest średnia dostępnych ostatnich kursów.
- Pokazywane są liczniki wzrostów, spadków, bez zmian i braków danych.
- Dodano zmianę względem poprzedniego kursu i kod kierunku 1/0/2.

### Pola rynkowe
- Dodano kolumny bid, ask, spread i ich procentowe pola.
- Xetra i Frankfurt mają osobne parsery layoutów bid/ask.
- Jeśli źródło nie publikuje danych, UI pokazuje „niedostępne”.
- Dodano otwarcie, poprzednie zamknięcie, zakres dnia i status notowania, jeśli są dostępne.
- Yahoo publikuje różne pola i nie wszystkie symbole mają otwarcie/bid/ask.
- DAX jest traktowany jako osobne pole indeksu, nie jako MIC/notowanie.
- Parser DAX obsługuje separatory tysiączne.

### Czas i logi
- Dodano referencyjny czas Google z cache 15-minutowym i sprawdzeniem o pełnej godzinie.
- Czas Google nie jest automatycznie ustawianym czasem systemowym.
- Logi są zapisywane w bazie i w plikach sesji.

### Git i prywatność
- Repozytorium GitHub jest prywatne.
- `.env`, profile Chrome, dane MariaDB, tokeny i pliki stanu nie są publikowane.
- Repo zawiera przykładowe konfiguracje i placeholdery.

## Aktualne ograniczenia

- `app.py` nadal jest monolitem.
- Stare rekordy mogą mieć brakujące/niehistoryczne pola.
- Stare timestampy instrumentów mogą zostać ustawione przez migrację, nie przez pierwotną operację.
- CDP może utracić połączenie; istnieje prosty mechanizm ponawiania, ale potrzebuje pełnego testu.
- Pola TradingView/Xetra/Frankfurt/Yahoo nie zawsze są dostępne w tym samym kształcie.
- Nie należy interpretować niedostępnych danych jako 0.

## Plan dalszych etapów

### Etap A: podział kodu

Przed dodaniem kolejnych funkcji należy podzielić monolit `app.py` na:

1. `models.py`
   - klasy SQLAlchemy `Instrument`, `Quote`, `Log`;
   - silniki i `Session`;
   - inicjalizacja tabel i migracje.

2. `scrapers.py`
   - łączenie CDP;
   - adaptery Yahoo, TradingView i Deutsche Börse;
   - parsery liczb, bid/ask, open/close, indeksu;
   - rozpoznawanie nazw i tickerów ze źródeł.

3. `routes.py`
   - trasy Flask `/`, `/sources`, `/api/...`;
   - walidacja formularzy i odpowiedzi JSON.

4. `collector.py`
   - wątek/loop kolektora;
   - ponowne łączenie CDP;
   - harmonogram 50 s i logi.

5. `time_reference.py`
   - odczyt czasu Google;
   - cache 15-minutowe i pełne godziny.

6. `app.py`
   - minimalny punkt startowy aplikacji;
   - rejestracja route'ów i uruchomienie.

7. `templates/` i `static/`
   - osobne szablony;
   - docelowo osobne CSS/JS zamiast dużego inline.

### Kolejność refaktoryzacji

1. Dodaj testy dymne dla połączenia bazy i route'ów.
2. Wyciągnij modele do `models.py`.
3. Wyciągnij parsery i CDP do `scrapers.py`.
4. Wyciągnij routes i JSON API do `routes.py`.
5. Wyciągnij kolektor i cache czasu.
6. Uruchom aplikację i porównaj wszystkie dotychczasowe funkcje.
7. Dopiero potem dodawać nowe funkcje.

## Kolejne funkcje po refaktoryzacji

1. Stabilny test utraty i powrotu Chrome/CDP.
2. Wiarygodne pola bid/ask/spread dla wszystkich dostępnych źródeł.
3. Otwarcie, zamknięcie, indeks i zmiana sesji tylko z zweryfikowanych pól.
4. Markery 5M/15M/30M/1H oparte na prawdziwym czasie rekordów.
5. Lepsza numeracja rolling 60 i historia sesji/dni.
6. Testy parserów dla danych niemieckich, Yahoo i TradingView.

## Instrukcja dla następnego agenta

- Nie zaczynaj od nowej architektury przed zapisaniem i uruchomieniem testów dymnych.
- Nie przenoś sekretów ani `.env` do repozytorium.
- Nie zmieniaj modeli źródeł bez migracji i sprawdzenia istniejących rekordów.
- Nie zastępuj błędów lub niedostępnych danych wartościami 0.
- Nie przeładowuj ani nie klikasz stron w trybie pasywnego CDP.
- Po każdym wyciągnięciu modułu uruchom aplikację i sprawdź `/`, `/sources`,
  `/api/status`, `/api/logs` oraz podstawowy cykl kolektora.
