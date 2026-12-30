#!/usr/bin/env bash
# Jednorazowe uruchomienie lub aktualizacja Stock Market Tracker 24/7 na Synology NAS (Docker / Container Manager).
# Użycie na Synology (SSH):
#   cd /volume1/d2t/Antigravity_Projekty_Dla_Kolegi/stock-market-tracker
#   bash scripts/deploy_synology.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

echo "=== 1) Dostępne dyski na Synology (wybierz większy dla DATA_ROOT) ==="
df -h /volume* 2>/dev/null || df -h .

if [ ! -f .env.nas ]; then
  echo ""
  echo "Brak pliku .env.nas — tworzę szablon na bazie .env.example."
  cp .env.example .env.nas
  sed -i 's/^APP_ROLE=.*/APP_ROLE=nas/' .env.nas
  sed -i "s|^DATA_ROOT=.*|DATA_ROOT=${APP_DIR}|" .env.nas
  echo "Uzupełnij hasła (MYSQL_PASSWORD, MARIADB_ROOT_PASSWORD) w pliku: ${APP_DIR}/.env.nas"
  echo "a następnie uruchom ponownie: bash scripts/deploy_synology.sh"
  exit 1
fi

set -a
source .env.nas
set +a

mkdir -p "${DATA_ROOT}/mysql-data" "${DATA_ROOT}/logs/backups"

echo ""
echo "=== 2) Buduję i uruchamiam kontenery (APP_ROLE=${APP_ROLE:-nas}, DATA_ROOT=${DATA_ROOT}) ==="
docker compose --env-file .env.nas up -d --build

echo ""
echo "=== 3) Czekam na gotowość MariaDB ==="
for i in $(seq 1 30); do
  if docker exec stock-market-mariadb healthcheck.sh --connect --innodb_initialized >/dev/null 2>&1; then
    echo "MariaDB gotowa!"
    break
  fi
  sleep 2
done

# Import najnowszego backupu TYLKO gdy tabela candles jest jeszcze pusta
EXISTING=$(docker exec -e MYSQL_PWD="${MYSQL_PASSWORD}" stock-market-mariadb \
  mariadb -u"${MYSQL_USER:-stock_tracker}" -D"${MYSQL_DATABASE:-stock_tracker}" -N -s \
  -e "SELECT COUNT(*) FROM candles;" 2>/dev/null || echo "0")

if [ "${EXISTING}" = "0" ]; then
  LATEST_SQL=$(ls -1t "${APP_DIR}/logs/backups/"stock_tracker_backup_*.sql 2>/dev/null | head -n1 || true)
  if [ -n "${LATEST_SQL}" ]; then
    echo ""
    echo "=== 4) Tabela candles jest pusta — importuję backup: ${LATEST_SQL} ==="
    docker exec -i -e MYSQL_PWD="${MYSQL_PASSWORD}" stock-market-mariadb \
      mariadb -u"${MYSQL_USER:-stock_tracker}" -D"${MYSQL_DATABASE:-stock_tracker}" < "${LATEST_SQL}"
    echo "Import zakończony!"
  else
    echo "Brak pliku backupu w logs/backups/ — start z czystą bazą."
  fi
else
  echo "Tabela candles zawiera już ${EXISTING} wierszy — pomijam automatyczny import."
fi

echo ""
echo "=== GOTOWE ==="
echo "Otwórz w przeglądarce:  http://$(hostname -I 2>/dev/null | awk '{print $1}' || echo 'IP_SYNOLOGY'):${FLASK_PORT:-5050}/home"
echo "Raport miejsca na dysku: http://IP_SYNOLOGY:${FLASK_PORT:-5050}/synology#storage-panel"
