#!/usr/bin/env bash
# PostgreSQL 恢复脚本（生产安全转发）
#
# P4-M35-PRODUCTION-CLOSURE-R1：本脚本历史上实现为「无解密、交互 read、DROP DATABASE 后恢复」，
# 与 R1 加密备份（AES-256-CBC + sha256）不兼容。现改为**安全转发**到加密实现
# `scripts/m35_backup_restore.sh restore`（顺序：sha256 完整性 → 解密 → psql ON_ERROR_STOP=1），
# 并在生产强制 fail-closed（缺 BACKUP_ENCRYPTION_KEY 拒绝恢复）。
#
# 用法：
#   ./scripts/restore_pg.sh /path/to/backup.sql.gz.enc [host port user target_db]
#   # 目标库必须是独立隔离库，绝不覆盖生产；由 m35_backup_restore.sh 执行 DROP/CREATE 与恢复。
set -euo pipefail

BACKUP="${1:?usage: $0 /path/to/backup.sql.gz.enc [host port user target_db]}"
HOST="${2:-${POSTGRES_HOST:-localhost}}"
PORT="${3:-${POSTGRES_PORT:-5434}}"
USER="${4:-${POSTGRES_USER:-bage}}"
DB="${5:-${POSTGRES_DB:-bage}}"

# 转发到加密恢复实现；生产缺 BACKUP_ENCRYPTION_KEY 时 exit 9 拒绝恢复。
export POSTGRES_HOST="$HOST"
export POSTGRES_PORT="$PORT"
export POSTGRES_USER="$USER"
export POSTGRES_DB="$DB"

echo "[restore] forwarding to encrypted implementation m35_backup_restore.sh (target_db=$DB)"
exec "$(dirname "$0")/m35_backup_restore.sh" restore "$BACKUP" "$DB"
