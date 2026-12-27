#!/usr/bin/env bash
# 数据库 + 存储备份脚本（生产安全转发）
#
# P4-M35-PRODUCTION-CLOSURE-R1：本脚本历史上实现为「pg_dump | gzip（无加密）+ Redis BGSAVE(RDB 快照)」，
# 与 R1 生产强制加密（AES-256-CBC）冲突。误用会明文落盘，Redis RDB 也非加密灾备。现改为**安全转发**：
#   - PostgreSQL：转发到 `scripts/m35_backup_restore.sh backup`（生产强制 AES-256-CBC 加密）
#   - app_storage：转发到 `scripts/m35_backup_storage.sh backup`（生产强制加密）
#   - Redis：不再用 RDB 快照作为备份（AOF 是持久化机制，非灾备快照）；Redis 丢失由 DB 幂等+outbox 兜底
#
# 用法：
#   ./deployment/backup.sh [--db] [--storage]
#   生产缺 BACKUP_ENCRYPTION_KEY 时对应备份 fail-closed（exit 9），不落明文。
set -euo pipefail

DO_DB=1
DO_STORAGE=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --db) DO_STORAGE=0; shift ;;
    --storage) DO_DB=0; shift ;;
    -h|--help) echo "用法: $0 [--db] [--storage]"; exit 0 ;;
    *) echo "未知参数 $1"; exit 2 ;;
  esac
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [ "$DO_DB" -eq 1 ]; then
  echo "[backup] PostgreSQL 加密备份（转发 m35_backup_restore.sh）..."
  export APP_ENV="${APP_ENV:-production}"
  "$ROOT/scripts/m35_backup_restore.sh" backup
fi

if [ "$DO_STORAGE" -eq 1 ]; then
  echo "[backup] app_storage 加密备份（转发 m35_backup_storage.sh）..."
  export APP_ENV="${APP_ENV:-production}"
  "$ROOT/scripts/m35_backup_storage.sh" backup --src "${UPLOAD_DIR:-/app/storage}" --out "${BACKUP_DIR:-/backups/storage}"
fi

echo "[backup] done（PostgreSQL 与 app_storage 均已加密落盘；Redis 不以此脚本备份，AOF 仅持久化非灾备）"
