# Uruchomienie na Synology NAS (Docker / Container Manager)

W katalogu projektu masz gotowe `Dockerfile` oraz `docker-compose.yml` zawierające:
1. **`mariadb`** — baza `stock_tracker` (świece `1m`, `5m`, `15m`, `1h` z unikalnym `candle_uid`).
2. **`tracker`** — serwer HTTP/PWA + kolektor `waitress` na porcie `5050` (działa 24/7 bez włączonego PC!).

## Szybki start na Synology

1. Skopiuj katalog `stock-market-tracker` do np. `/volume1/docker/stock-market-tracker`.
2. Utwórz plik `.env` (na bazie `.env.example`) i ustaw bezpieczne hasła (`MARIADB_ROOT_PASSWORD`, `MYSQL_PASSWORD`, opcjonalnie `INGEST_TOKEN`).
3. W SSH lub Container Manager uruchom:
   ```bash
   docker compose up -d --build
   ```
4. Otwórz w przeglądarce (PC i Android po Wi-Fi):
   `http://<IP_SYNOLOGY>:5050/`
   Na telefonie Android w Chrome wybierz **„Dodaj do ekranu głównego"**, aby zainstalować jako pełnoekranową aplikację PWA.

## Tryby kolektora (`COLLECTOR_MODE`) — jedno pobranie bez blokad!

- **`auto` (zalecany):** gdy Twój stały telefon z **Stock Clock One** wysyła dane na `POST http://<IP_SYNOLOGY>:5050/api/ingest`, serwer automatycznie wstrzymuje własne pobieranie dla tych instrumentów (przez `INGEST_PAUSE_SECONDS`, domyślnie 180 s). Każdy rynek jest odpytywany **tylko raz**!
- **`ingest`:** czysty odbiornik/podgląd — serwer sam nigdy nie pyta giełd, tylko zapisuje to, co prześle telefon.
- **`pull`:** serwer samodzielnie pobiera dane z API (np. gdy telefon jest wyłączony).

## Bezpieczeństwo
- Port `3306` (MariaDB) i `5050` zostaw wyłącznie w sieci domowej LAN.
- Do dostępu z zewnątrz użyj prywatnego VPN (np. **Tailscale**), zamiast przekierowywania portów na routerze.
