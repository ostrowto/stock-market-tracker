# Uruchomienie na Synology

Obecne połączenie pozwala zapisować pliki na NAS przez SMB, ale nie pozwala instalować pakietów ani uruchamiać kontenerów na DSM.

## Wariant Docker/Container Manager

1. Otwórz projekt przez File Station (lub skopiuj go na volume Synology).
2. W Package Center/Container Manager sprawdź, czy Docker jest dostępny.
3. W SSH na Synology uruchom w katalogu projektu:

   `docker compose up -d`

4. Zmień hasła `change-this-root-password` i `change-me` w `docker-compose.yml`.
5. Po uruchomieniu MariaDB w `.env` ustaw:

   - `MYSQL_HOST=<adres_IP_NAS>`
   - `MYSQL_PORT=3306`
   - `MYSQL_USER=stock_tracker`
   - `MYSQL_PASSWORD=<takie_samo_haslo>`
   - `MYSQL_DATABASE=stock_tracker`

## Jeżeli Docker/Container Manager lub SSH nie jest dostępny

Zainstaluj pakiet MariaDB 10 przez DSM/Package Center, utwórz bazę `stock_tracker` i użytkownika
`stock_tracker`, nadaj prawa do tej bazy, a następnie uzupełnij `.env`.

## Bezpieczne uwagi

- Nie umieszczaj prawdziwego hasła w repozytorium udostępnianym innym.
- Port 3306 powinien być dostępny tylko z sieci lokalnej; na routerze nie przekierowuj go do internetu.
- Dane aplikacji i hasła nie są bezpiecznie przenoszone przez samo SMB bezpośrednio do kontenera.
