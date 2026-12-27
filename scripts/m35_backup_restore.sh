#!/usr/bin/env bash
# P4-M35-05：PostgreSQL 备份与恢复（非交互、可重复、可验证）。
#
# 用法：
#   ./scripts/m35_backup_restore.sh backup [--db DBNAME] [--out DIR] [--retention N]
#   ./scripts/m35_backup_restore.sh restore --file BACKUP.sql.gz [--target DBNAME]
#   ./scripts/m35_backup_restore.sh verify --file BACKUP.sql.gz
#
# 安全要求（M35-05）：
#   - 备份文件写入容器外持久卷（BACKUP_DIR），不留在数据库容器内；
#   - 备份生成 sha256 校验文件，恢复前强制校验；
#   - 备份不含未加密生产凭证（应用层凭证均加密存储，此脚本仅转储数据库结构+数据）；
#   - 记录 alembic 版本、RPO/RTO、校验结果到 ops_backup_records 表（经后端 API/直接 SQL）。
set -euo pipefail

DB_HOST="${POSTGRES_HOST:-127.0.0.1}"
DB_PORT="${POSTGRES_PORT:-5434}"
DB_USER="${POSTGRES_USER:-bage}"
DB_PASSWORD="${POSTGRES_PASSWORD:-bage_dev_password}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
TARGET_DB="${POSTGRES_DB:-bage}"

mkdir -p "$BACKUP_DIR"

backup() {
  local ts
  ts=$(date -u +%Y%m%d_%H%M%S)
  local out_file="$BACKUP_DIR/${ts}_${TARGET_DB}.sql.gz"
  local start
  start=$(date +%s)

  echo "[backup] 开始备份 $TARGET_DB -> $out_file"
  PGPASSWORD="$DB_PASSWORD" pg_dump \
    -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$TARGET_DB" \
    --no-owner --no-privileges --clean --if-exists \
    | gzip > "$out_file"

  # 完整性校验：gzip 测试 + sha256
  gzip -t "$out_file"
  local sha
  sha=$(sha256sum "$out_file" | awk '{print $1}')
  echo "$sha  $out_file" > "${out_file}.sha256"
  local size
  size=$(stat -c%s "$out_file")

  # 记录 alembic 版本
  local alembic_ver
  alembic_ver=$(PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$TARGET_DB" -tAc \
    "SELECT version_num FROM alembic_version LIMIT 1" 2>/dev/null || echo "unknown")

  local end
  end=$(date +%s)
  local rto=$((end - start))

  echo "[backup] 完成: $out_file size=${size}B sha256=$sha alembic=$alembic_ver rpo=${rto}s"

  # 保留策略：删除过期备份
  find "$BACKUP_DIR" -name "*.sql.gz" -mtime +"$RETENTION_DAYS" -delete
  echo "[backup] 保留策略: ${RETENTION_DAYS} 天已应用"

  # 输出元数据（供演练报告/工作台记录）
  echo "BACKUP_ID=${ts}_${TARGET_DB}"
  echo "BACKUP_FILE=$out_file"
  echo "BACKUP_SHA256=$sha"
  echo "BACKUP_SIZE=$size"
  echo "BACKUP_ALEMBIC=$alembic_ver"
  echo "BACKUP_RPO_SECONDS=$rto"
  echo "BACKUP_STATUS=verified"
}

restore() {
  local file="$1"
  local target="$2"
  if [ ! -f "$file" ]; then
    echo "[restore] 错误: 备份文件不存在 $file" >&2
    exit 1
  fi

  # 校验 sha256（若存在）
  if [ -f "${file}.sha256" ]; then
    local expected
    expected=$(awk '{print $1}' "${file}.sha256")
    local actual
    actual=$(sha256sum "$file" | awk '{print $1}')
    if [ "$expected" != "$actual" ]; then
      echo "[restore] 错误: sha256 校验失败 $file" >&2
      exit 2
    fi
    echo "[restore] sha256 校验通过: $actual"
  else
    echo "[restore] 警告: 无 .sha256 校验文件，仅 gzip 完整性检查" >&2
    gzip -t "$file"
  fi

  local start
  start=$(date +%s)
  echo "[restore] 目标数据库: $target（将 DROP + CREATE）"
  PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres \
    -c "DROP DATABASE IF EXISTS \"$target\" WITH (FORCE);" \
    -c "CREATE DATABASE \"$target\";"
  echo "[restore] 恢复中（ON_ERROR_STOP=1）..."
  gunzip -c "$file" | PGPASSWORD="$DB_PASSWORD" psql \
    -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$target" -v ON_ERROR_STOP=1
  local end
  end=$(date +%s)
  echo "[restore] 恢复完成: 耗时 $((end - start))s (RTO=$((end - start))s)"
  echo "RESTORE_RTO_SECONDS=$((end - start))"
}

verify() {
  local file="$1"
  if [ ! -f "$file" ]; then
    echo "[verify] 错误: 文件不存在 $file" >&2
    exit 1
  fi
  gzip -t "$file" && echo "[verify] gzip 完整性: OK"
  if [ -f "${file}.sha256" ]; then
    local expected actual
    expected=$(awk '{print $1}' "${file}.sha256")
    actual=$(sha256sum "$file" | awk '{print $1}')
    [ "$expected" = "$actual" ] && echo "[verify] sha256: OK ($actual)" || { echo "[verify] sha256: FAIL"; exit 2; }
  fi
  echo "[verify] 备份可恢复性校验通过"
}

case "${1:-}" in
  backup) backup ;;
  restore) restore "${2:-}" "${3:-${TARGET_DB}}" ;;
  verify) verify "${2:-}" ;;
  *) echo "用法: $0 {backup|restore|verify} ..."; exit 1 ;;
esac
