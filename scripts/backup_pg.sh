#!/usr/bin/env bash
# PostgreSQL 备份脚本（容器内跑，或主机直接 pg_dump）
# 用法：
#   ./scripts/backup_pg.sh              # 默认连接 localhost:5434
#   ./scripts/backup_pg.sh host port user db outdir
# 输出：outdir/YYYYMMDD_HHMMSS_bage.sql.gz
# 清理：自动删除 outdir 下超过 RETENTION_DAYS 天的旧备份
set -euo pipefail

HOST="${1:-${POSTGRES_HOST:-localhost}}"
PORT="${2:-${POSTGRES_PORT:-5434}}"
USER="${3:-${POSTGRES_USER:-bage}}"
DB="${4:-${POSTGRES_DB:-bage}}"
OUTDIR="${5:-/var/backups/bage}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"

mkdir -p "$OUTDIR"
STAMP="$(date -u +%Y%m%d_%H%M%S)"
OUTFILE="$OUTDIR/${STAMP}_${DB}.sql.gz"

echo "[backup] $STAMP dumping $DB@$HOST:$PORT ..."
pg_dump -h "$HOST" -p "$PORT" -U "$USER" -d "$DB" \
  --no-owner --no-privileges --clean --if-exists \
  | gzip > "$OUTFILE"

SIZE=$(du -h "$OUTFILE" | cut -f1)
SHA=$(sha256sum "$OUTFILE" | cut -d' ' -f1)
echo "[backup] OK  file=$OUTFILE size=$SIZE sha256=$SHA"
echo "$SHA  $OUTFILE" > "$OUTFILE.sha256"

# 清理超期备份
echo "[backup] pruning backups older than $RETENTION_DAYS days ..."
find "$OUTDIR" -maxdepth 1 -name "*.sql.gz" -type f -mtime +"$RETENTION_DAYS" -delete || true

echo "[backup] done."
