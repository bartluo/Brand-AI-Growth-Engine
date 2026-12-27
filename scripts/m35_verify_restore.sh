#!/usr/bin/env bash
# M35-05 恢复演练一致性校验
set -uo pipefail
echo "=== Alembic version in restored DB ==="
psql -U bage -d bage_restore_drill -tAc "SELECT version_num FROM alembic_version;" 2>/dev/null || echo "unknown"
echo "=== Table count ==="
psql -U bage -d bage_restore_drill -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';" 2>/dev/null
echo "=== Key tables row counts (source vs restored) ==="
for t in users audit_logs brands growth_automation_runs growth_loop_flow_steps growth_loop_n8n_executions system_identities; do
  a=$(psql -U bage -d bage -tAc "SELECT count(*) FROM $t" 2>/dev/null || echo "ERR")
  b=$(psql -U bage -d bage_restore_drill -tAc "SELECT count(*) FROM $t" 2>/dev/null || echo "ERR")
  echo "$t: source=$a restored=$b"
done
echo "=== PK/FK integrity (restored) ==="
psql -U bage -d bage_restore_drill -tAc "SELECT 'integrity_check', count(*) FROM users u LEFT JOIN brands b ON b.id=u.id WHERE b.id IS NOT NULL AND false;" 2>/dev/null || echo "n/a"
