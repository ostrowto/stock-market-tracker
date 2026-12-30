#!/bin/bash
set -u

APP_DIR="/opt/stock-market-tracker"
LOCAL_DIR="${APP_DIR}/logs/backups/hourly"
STATUS_FILE="${APP_DIR}/logs/synology_backup_status.json"
CRED_FILE="/etc/synology-smb.cred"
MOUNT_POINT="/mnt/synology_d2t"
SHARE="//10.124.50.188/d2t"
REMOTE_SUBDIR="Antigravity_Projekty_Dla_Kolegi/stock-market-tracker/logs/backups/hourly"
ENV_FILE="${APP_DIR}/.env.nas"

mkdir -p "${LOCAL_DIR}" "${APP_DIR}/logs"

# Read DB credentials from .env.nas safely
MYSQL_USER="stock_tracker"
MYSQL_PASSWORD=""
MYSQL_DATABASE="stock_tracker"
if [ -f "${ENV_FILE}" ]; then
  MYSQL_USER="$(grep -E '^MYSQL_USER=' "${ENV_FILE}" | head -n1 | cut -d= -f2- | tr -d '\r')"
  MYSQL_PASSWORD="$(grep -E '^MYSQL_PASSWORD=' "${ENV_FILE}" | head -n1 | cut -d= -f2- | tr -d '\r')"
  MYSQL_DATABASE="$(grep -E '^MYSQL_DATABASE=' "${ENV_FILE}" | head -n1 | cut -d= -f2- | tr -d '\r')"
fi
MYSQL_USER="${MYSQL_USER:-stock_tracker}"
MYSQL_DATABASE="${MYSQL_DATABASE:-stock_tracker}"

NOW_ISO="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
STAMP="$(date -u +%Y%m%d_%H%M%S)"
DUMP_NAME="opi_hourly_${STAMP}.sql.gz"
DUMP_PATH="${LOCAL_DIR}/${DUMP_NAME}"
TMP_PATH="${DUMP_PATH}.tmp"

write_status() {
  local configured="$1"
  local ok="$2"
  local state="$3"
  local last_ok="$4"
  local size_mb="$5"
  local local_ok="$6"
  local local_mb="$7"
  local file_name="$8"
  local err_msg="$9"
  local message="${10}"
  python3 - "$STATUS_FILE" "$configured" "$ok" "$state" "$last_ok" "$size_mb" "$local_ok" "$local_mb" "$file_name" "$err_msg" "$message" "$NOW_ISO" <<'PY'
import json, sys, os
(path, configured, ok, state, last_ok, size_mb, local_ok, local_mb, fname, err, msg, now_iso) = sys.argv[1:]
prev_last_ok = None
if os.path.exists(path):
    try:
        prev_last_ok = json.load(open(path, encoding="utf-8")).get("last_ok_at")
    except Exception:
        pass
data = {
    "configured": configured == "true",
    "ok": ok == "true",
    "state": state,
    "last_ok_at": last_ok if last_ok else prev_last_ok,
    "size_mb": float(size_mb) if size_mb else None,
    "local_backup_ok": local_ok == "true",
    "local_size_mb": float(local_mb) if local_mb else None,
    "file": fname or None,
    "target": "//10.124.50.188/d2t/Antigravity_Projekty_Dla_Kolegi/stock-market-tracker/logs/backups/hourly",
    "schedule": "co 1 h (:05)",
    "error": err or None,
    "message": msg,
    "updated_at": now_iso,
}
tmp = path + ".tmp"
with open(tmp, "w", encoding="utf-8") as fh:
    json.dump(data, fh, ensure_ascii=False, indent=2)
os.replace(tmp, path)
PY
}

# 1) Create compressed hourly DB dump from MariaDB container
LOCAL_OK="false"
LOCAL_MB=""
if docker exec -e MYSQL_PWD="${MYSQL_PASSWORD}" stock-market-mariadb     sh -c 'command -v mariadb-dump >/dev/null 2>&1 && exec mariadb-dump "$@" || exec mysqldump "$@"' _     -u"${MYSQL_USER}" --single-transaction --quick --routines "${MYSQL_DATABASE}"     2>/tmp/opi_hourly_dump.err | gzip -6 > "${TMP_PATH}"; then
  BYTES="$(stat -c%s "${TMP_PATH}" 2>/dev/null || echo 0)"
  if [ "${BYTES}" -gt 10240 ]; then
    mv "${TMP_PATH}" "${DUMP_PATH}"
    LOCAL_OK="true"
    LOCAL_MB="$(python3 -c "print(round(${BYTES}/1048576, 2))")"
    # Keep last 24 local hourly snapshots on SD card
    ls -1t "${LOCAL_DIR}"/opi_hourly_*.sql.gz 2>/dev/null | tail -n +25 | xargs -r rm -f
  else
    rm -f "${TMP_PATH}"
  fi
else
  rm -f "${TMP_PATH}"
fi

if [ "${LOCAL_OK}" != "true" ]; then
  ERR_TXT="$(head -n 2 /tmp/opi_hourly_dump.err 2>/dev/null | tr '\n' ' ' | sed 's/"//g')"
  echo "[${NOW_ISO}] ERROR: Local mysqldump failed: ${ERR_TXT}"
  write_status "true" "false" "error" "" "" "false" "" "" "mysqldump failed: ${ERR_TXT}" "Błąd zrzutu bazy na Orange Pi"
  exit 1
fi

# 2) Check SMB credentials for Synology DS213j
if [ ! -f "${CRED_FILE}" ]; then
  echo "[${NOW_ISO}] LOCAL OK (${DUMP_NAME}, ${LOCAL_MB} MB) - SMB credentials missing (${CRED_FILE})"
  write_status "false" "false" "unconfigured" "" "" "true" "${LOCAL_MB}" "${DUMP_NAME}" "" "Synology DS213j: brak /etc/synology-smb.cred (lokalna kopia ${LOCAL_MB} MB OK)"
  exit 0
fi

# 3) Mount Synology DS213j SMB share (wakes HDDs automatically once per hour!)
mkdir -p "${MOUNT_POINT}"
MOUNTED_NOW="false"
if ! mountpoint -q "${MOUNT_POINT}"; then
  if mount -t cifs "${SHARE}" "${MOUNT_POINT}" -o "credentials=${CRED_FILE},vers=2.0,iocharset=utf8,file_mode=0644,dir_mode=0755,noperm" 2>/tmp/opi_smb_mount.err \
     || mount -t cifs "${SHARE}" "${MOUNT_POINT}" -o "credentials=${CRED_FILE},vers=3.0,iocharset=utf8,file_mode=0644,dir_mode=0755,noperm" 2>>/tmp/opi_smb_mount.err \
     || mount -t cifs "${SHARE}" "${MOUNT_POINT}" -o "credentials=${CRED_FILE},vers=2.1,iocharset=utf8,file_mode=0644,dir_mode=0755,noperm" 2>>/tmp/opi_smb_mount.err; then
    MOUNTED_NOW="true"
  else
    ERR_TXT="$(tail -n 2 /tmp/opi_smb_mount.err 2>/dev/null | tr '\n' ' ' | sed 's/"//g')"
    echo "[${NOW_ISO}] ERROR: SMB mount failed: ${ERR_TXT}"
    write_status "true" "false" "error" "" "" "true" "${LOCAL_MB}" "${DUMP_NAME}" "SMB mount failed: ${ERR_TXT}" "Błąd połączenia SMB z DS213j (lokalna kopia OK)"
    exit 1
  fi
fi

# 4) Copy compressed dump to Synology & prune >48 hourly files
DEST_DIR="${MOUNT_POINT}/${REMOTE_SUBDIR}"
if mkdir -p "${DEST_DIR}" && cp -f "${DUMP_PATH}" "${DEST_DIR}/${DUMP_NAME}.tmp" && mv -f "${DEST_DIR}/${DUMP_NAME}.tmp" "${DEST_DIR}/${DUMP_NAME}"; then
  ls -1t "${DEST_DIR}"/opi_hourly_*.sql.gz 2>/dev/null | tail -n +49 | xargs -r rm -f
  sync
  [ "${MOUNTED_NOW}" = "true" ] && umount "${MOUNT_POINT}" 2>/dev/null || true
  echo "[${NOW_ISO}] OK: Synced ${DUMP_NAME} (${LOCAL_MB} MB) -> Synology DS213j"
  write_status "true" "true" "ok" "${NOW_ISO}" "${LOCAL_MB}" "true" "${LOCAL_MB}" "${DUMP_NAME}" "" "Synology DS213j OK · ${LOCAL_MB} MB (co 1 h)"
  exit 0
else
  [ "${MOUNTED_NOW}" = "true" ] && umount "${MOUNT_POINT}" 2>/dev/null || true
  echo "[${NOW_ISO}] ERROR: Copy to Synology DS213j failed"
  write_status "true" "false" "error" "" "" "true" "${LOCAL_MB}" "${DUMP_NAME}" "Copy failed" "Błąd zapisu kopii na DS213j (lokalna kopia OK)"
  exit 1
fi
