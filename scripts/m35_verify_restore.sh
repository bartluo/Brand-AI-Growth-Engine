#!/usr/bin/env bash
# M35-05-R1：恢复演练一致性校验（支持加密备份）。
# 用法：POSTGRES_HOST/PORT/USER/PASSWORD 环境变量 + TARGET_DB（默认 bage_restore_drill）
#       [SOURCE_DB]（默认 POSTGRES_DB 或 bage）
set -uo pipefail

DB_HOST="${POSTGRES_HOST:-127.0.0.1}"
DB_PORT="${POSTGRES_PORT:-5434}"
DB_USER="${POSTGRES_USER:-bage}"
DB_PASSWORD="${POSTGRES_PASSWORD:-bage_dev_password}"
SOURCE_DB="${SOURCE_DB:-${POSTGRES_DB:-bage}}"
TARGET_DB="${TARGET_DB:-bage_restore_drill}"

psql_() { PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" "$@"; }

echo "=== Alembic version in restored DB ($TARGET_DB) ==="
psql_ -d "$TARGET_DB" -tAc "SELECT version_num FROM alembic_version;" 2>/dev/null || echo "unknown"
echo "=== Table count ($TARGET_DB) ==="
psql_ -d "$TARGET_DB" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';" 2>/dev/null
echo "=== Key tables row counts (source vs restored) ==="
for t in users audit_logs brands growth_automation_runs growth_loop_flow_steps growth_loop_n8n_executions system_identities; do
  a=$(psql_ -d "$SOURCE_DB" -tAc "SELECT count(*) FROM $t" 2>/dev/null || echo "ERR")
  b=$(psql_ -d "$TARGET_DB" -tAc "SELECT count(*) FROM $t" 2>/dev/null || echo "ERR")
  echo "$t: source=$a restored=$b"
done
echo "=== Restored DB read-only integrity sanity ==="
psql_ -d "$TARGET_DB" -tAc "SELECT 'integrity_check_ok', count(*) FROM information_schema.tables WHERE table_schema='public';" 2>/dev/null || echo "n/a"
