#!/usr/bin/env bash
# PostgreSQL 逻辑备份 + Redis RDB 快照，按日期保留，建议由 cron 每日执行。
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
TS="$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"

# 生产环境通过环境变量注入连接信息
PG_HOST="${POSTGRES_HOST:-postgres}"
PG_USER="${POSTGRES_USER:-bage}"
PG_DB="${POSTGRES_DB:-bage}"

echo "[backup] dumping $PG_DB ..."
docker compose -f docker-compose.prod.yml exec -T postgres \
  pg_dump -U "$PG_USER" -d "$PG_DB" --no-owner \
  | gzip > "$BACKUP_DIR/pg_${TS}.sql.gz"

echo "[backup] redis snapshot ..."
docker compose -f docker-compose.prod.yml exec -T redis redis-cli BGSAVE || true

# 仅保留最近 14 天
find "$BACKUP_DIR" -name "pg_*.sql.gz" -mtime +14 -delete
echo "[backup] done -> $BACKUP_DIR/pg_${TS}.sql.gz"
