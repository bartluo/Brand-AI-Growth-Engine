#!/usr/bin/env bash
# PostgreSQL 备份脚本（生产安全转发）
#
# P4-M35-PRODUCTION-CLOSURE-R1：本脚本历史上实现为「未加密 pg_dump | gzip（仅 sha256 完整性）」，
# 与 R1 生产强制加密（AES-256-CBC）冲突。误用会明文落盘。现改为**安全转发**到加密实现
# `scripts/m35_backup_restore.sh`，并在生产强制 fail-closed（缺 BACKUP_ENCRYPTION_KEY 拒绝备份）。
#
# 用法：
#   ./scripts/backup_pg.sh [host port user db outdir]
#   # 实际加密备份由 m35_backup_restore.sh 执行；host/port/user/db/outdir 经环境变量传递。
#
# 输出：outdir/<ts>_<db>.sql.gz.enc（加密）+ .sha256
set -euo pipefail

HOST="${1:-${POSTGRES_HOST:-localhost}}"
PORT="${2:-${POSTGRES_PORT:-5434}}"
USER="${3:-${POSTGRES_USER:-bage}}"
DB="${4:-${POSTGRES_DB:-bage}}"
OUTDIR="${5:-/var/backups/bage}"

# 转发到加密备份实现；生产（APP_ENV=production）缺 BACKUP_ENCRYPTION_KEY 时 exit 9 拒绝。
export POSTGRES_HOST="$HOST"
export POSTGRES_PORT="$PORT"
export POSTGRES_USER="$USER"
export POSTGRES_DB="$DB"
export BACKUP_DIR="$OUTDIR"

echo "[backup] forwarding to encrypted implementation m35_backup_restore.sh (db=$DB)"
exec "$(dirname "$0")/m35_backup_restore.sh" backup
