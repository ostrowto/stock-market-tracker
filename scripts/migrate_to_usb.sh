#!/usr/bin/env bash
# Bezpieczne przeniesienie bazy MariaDB i logów na zewnętrzny dysk USB podpięty do Synology.
# Użycie (SSH na Synology):
#   bash scripts/migrate_to_usb.sh /volumeUSB1/usbshare/stock-tracker-data
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Użycie: bash scripts/migrate_to_usb.sh <NOWA_SCIEZKA_NA_USB>"
  echo "Przykład: bash scripts/migrate_to_usb.sh /volumeUSB1/usbshare/stock-tracker-data"
  echo "Wykryte udziały:"
  df -h /volume* 2>/dev/null || df -h
  exit 1
fi

TARGET_DIR="$1"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

if [ ! -f .env.nas ]; then
  echo "Brak pliku .env.nas w ${APP_DIR}"
  exit 1
fi

set -a
source .env.nas
set +a
OLD_ROOT="${DATA_ROOT:-$APP_DIR}"

echo "Źródło: ${OLD_ROOT}"
echo "Cel USB: ${TARGET_DIR}"
mkdir -p "${TARGET_DIR}/mysql-data" "${TARGET_DIR}/logs/backups"

echo "=== 1) Zatrzymuję kontenery (spójny zapis MariaDB) ==="
docker compose --env-file .env.nas stop tracker mariadb

echo "=== 2) Kopiuję dane (rsync -aH) ==="
rsync -aH --info=progress2 "${OLD_ROOT}/mysql-data/" "${TARGET_DIR}/mysql-data/"
rsync -aH --info=progress2 "${OLD_ROOT}/logs/" "${TARGET_DIR}/logs/"

echo "=== 3) Aktualizuję DATA_ROOT w .env.nas ==="
cp .env.nas ".env.nas.bak.$(date +%Y%m%d_%H%M%S)"
if grep -q '^DATA_ROOT=' .env.nas; then
  sed -i "s|^DATA_ROOT=.*|DATA_ROOT=${TARGET_DIR}|" .env.nas
else
  echo "DATA_ROOT=${TARGET_DIR}" >> .env.nas
fi

echo "=== 4) Uruchamiam kontenery na nowym dysku USB ==="
docker compose --env-file .env.nas up -d

sleep 5
docker exec -e MYSQL_PWD="${MYSQL_PASSWORD}" stock-market-mariadb \
  mariadb -u"${MYSQL_USER:-stock_tracker}" -D"${MYSQL_DATABASE:-stock_tracker}" \
  -e "SELECT COUNT(*) AS candles_total FROM candles;"

echo ""
echo "=== MIGRACJA ZAKOŃCZONA ==="
echo "Stare dane w ${OLD_ROOT} pozostały nietknięte jako kopia bezpieczeństwa."
echo "Gdy sprawdzisz w /synology#storage-panel, że wszystko działa na USB, możesz je archiwizować/usunąć."
