#!/usr/bin/env bash
# 在后端容器内执行 Alembic 迁移到最新版本。
set -euo pipefail
docker compose -f docker-compose.prod.yml exec backend \
  python -m alembic upgrade head
echo "[migrate] database upgraded to head"
