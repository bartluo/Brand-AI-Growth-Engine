#!/usr/bin/env bash
# PostgreSQL 恢复脚本（用于灾难恢复 + 恢复演练）
# 用法：
#   ./scripts/restore_pg.sh /path/to/backup.sql.gz              # 恢复到当前 POSTGRES 环境
#   ./scripts/restore_pg.sh /path/to/backup.sql.gz host port user db
# 危险操作：会先 DROP DATABASE 再 CREATE，目标库必须是独立测试库或已确认无价值
set -euo pipefail

BACKUP="${1:?usage: $0 /path/to/backup.sql.gz [host port user db]}"
HOST="${2:-${POSTGRES_HOST:-localhost}}"
PORT="${3:-${POSTGRES_PORT:-5434}}"
USER="${4:-${POSTGRES_USER:-bage}}"
DB="${5:-${POSTGRES_DB:-bage}}"

if [ ! -f "$BACKUP" ]; then
  echo "[restore] ERROR: backup file not found: $BACKUP"
  exit 1
fi

# 验证 sha256（如有）
if [ -f "${BACKUP}.sha256" ]; then
  echo "[restore] verifying sha256 ..."
  EXPECTED=$(cut -d' ' -f1 "${BACKUP}.sha256")
  ACTUAL=$(sha256sum "$BACKUP" | cut -d' ' -f1)
  if [ "$EXPECTED" != "$ACTUAL" ]; then
    echo "[restore] ERROR: sha256 mismatch (expected=$EXPECTED actual=$ACTUAL)"
    exit 1
  fi
  echo "[restore] sha256 OK"
fi

echo "[restore] WARNING: this will DROP DATABASE '$DB' on $HOST:$PORT!"
read -rp "Type 'YES' to continue: " CONFIRM
if [ "$CONFIRM" != "YES" ]; then
  echo "[restore] aborted."
  exit 0
fi

# 断开所有连接后 DROP/CREATE
psql -h "$HOST" -p "$PORT" -U "$USER" -d postgres \
  -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='$DB' AND pid <> pg_backend_pid();" || true
psql -h "$HOST" -p "$PORT" -U "$USER" -d postgres -c "DROP DATABASE IF EXISTS $DB;"
psql -h "$HOST" -p "$PORT" -U "$USER" -d postgres -c "CREATE DATABASE $DB;"

echo "[restore] restoring $BACKUP into $DB ..."
gunzip -c "$BACKUP" | psql -h "$HOST" -p "$PORT" -U "$USER" -d "$DB" -v ON_ERROR_STOP=1

echo "[restore] OK  database '$DB' restored."
