# Stock Market Tracker

Lokalna aplikacja Flask do śledzenia kursów z Yahoo Finance i stron Deutsche Börse.

## Wymagania

- Python 3.11+
- działający serwer MySQL
- opcjonalnie Chromium dla adaptera Deutsche Börse (Playwright)

## Uruchomienie

1. Skopiuj `.env.example` do `.env` i uzupełnij dane MySQL.
2. Zainstaluj zależności:

   `python -m pip install -r requirements.txt`

3. Zainstaluj przeglądarkę Playwright (tylko adapter Deutsche Börse):

   `python -m playwright install chromium`

4. Utwórz bazę i użytkownika MySQL, następnie uruchom:

   `python app.py`

5. Otwórz `http://127.0.0.1:5050`.

Pierwsze uruchomienie tworzy tabele i dodaje przykładowe instrumenty.
