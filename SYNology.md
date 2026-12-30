# Uruchomienie autonomiczne 24/7 na Synology NAS (Docker / Container Manager)

W katalogu projektu masz gotowe `Dockerfile`, `docker-compose.yml` oraz skrypty w `scripts/`:
- **`mariadb`** — baza `stock_tracker` (świece `1m`, `5m`, `15m`, `1h` z unikalnym `candle_uid`).
- **`tracker`** — serwer HTTP/PWA + kolektor `waitress` na porcie `5050` (działa **24/7 niezależnie od laptopa i telefonu**).

## 3 tryby pracy (`APP_ROLE`)

| Tryb | Gdzie uruchamiać | Co działa |
| --- | --- | --- |
| **`full`** (domyślny) | Laptop (np. kolega bez NAS) | Wszystko na jednym komputerze: zbieranie + baza + skany/backtesty C++20. |
| **`nas`** | Synology NAS (Docker 24/7) | Gromadzenie danych, baza MariaDB, podgląd WWW i API. Ciężka logika (`Lab`, `Patterns`, C++20) jest **wyszarzona** z informacją, że działa na komputerze. |
| **`compute`** | Laptop / Orange Pi | Pełna logika i skany C++20 działające bezpośrednio na bazie MariaDB na Synology (`MYSQL_HOST=10.124.50.188`, **zero duplikacji danych**). |

## Wdrożenie na Synology (krok po kroku)

1. Na laptopie wykonaj świeży backup bazy na dysk Synology:
   ```powershell
   .\scripts\backup_to_nas.ps1
   ```
   Plik `.sql` trafi do `logs\backups\`.
2. W Synology DSM włącz **Container Manager** oraz (na czas wdrożenia) **SSH** (*Panel sterowania → Terminal i SNMP → Włącz usługę SSH*).
3. Połącz się przez SSH (`ssh <użytkownik>@10.124.50.188`) i wejdź do katalogu projektu na większym dysku (u Ciebie `d2t`, ~1,82 TB):
   ```bash
   cd /volume1/d2t/Antigravity_Projekty_Dla_Kolegi/stock-market-tracker
   bash scripts/deploy_synology.sh
   ```
   *(Pierwsze uruchomienie utworzy `.env.nas` — wpisz w nim hasła `MYSQL_PASSWORD` i `MARIADB_ROOT_PASSWORD`, po czym uruchom ponownie `bash scripts/deploy_synology.sh`.)*
4. Skrypt automatycznie:
   - sprawdzi wolne miejsce (`df -h /volume*`),
   - zbuduje i uruchomi `mariadb` + `tracker` (`APP_ROLE=nas`),
   - **zaimportuje najnowszy backup z `logs/backups/`**, jeśli baza jest pusta.
5. Otwórz w przeglądarce (PC lub telefon po Wi-Fi):
   - Dashboard: `http://10.124.50.188:5050/home`
   - Raport miejsca na dysku i prognoza zapełnienia: `http://10.124.50.188:5050/synology#storage-panel`

## Przeniesienie danych na zewnętrzny dysk USB

Cała baza i logi trzymane są pod jedną zmienną **`DATA_ROOT`** w `.env.nas` (`./mysql-data`, `./logs`, `./logs/backups`). Gdy podepniesz dysk USB (np. `/volumeUSB1/usbshare`), wystarczy jedna komenda przez SSH:

```bash
bash scripts/migrate_to_usb.sh /volumeUSB1/usbshare/stock-tracker-data
```

Skrypt bezpiecznie zatrzyma kontenery, skopiuje dane (`rsync -aH`), podmieni `DATA_ROOT`, uruchomi stack i sprawdzi liczbę świec. Stare dane zostają jako kopia bezpieczeństwa.

## Tryby kolektora (`COLLECTOR_MODE`)
- **`auto` (zalecany):** Synology zbiera dane 24/7 z API. Jeśli opcjonalnie przełączysz telefon **Stock Clock One** w tryb `PC/NAS`, serwer wykryje `POST /api/ingest` i wstrzyma duplikaty dla tych spółek (`INGEST_PAUSE_SECONDS=180`).
- **`pull`:** wyłącznie serwer NAS pobiera dane z API.
- **`ingest`:** czysty odbiornik dla telefonu.

## Bezpieczeństwo
- Porty `3306` (MariaDB) i `5050` trzymaj wyłącznie w sieci domowej LAN.
- Do dostępu spoza domu użyj prywatnego VPN (np. **Tailscale**), zamiast przekierowywania portów na routerze.
