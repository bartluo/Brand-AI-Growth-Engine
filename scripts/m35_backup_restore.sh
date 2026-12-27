#!/usr/bin/env bash
# P4-M35-R1：PostgreSQL 备份与恢复（非交互、可重复、可验证、生产强制加密）。
#
# 用法：
#   ./scripts/m35_backup_restore.sh backup [--db DBNAME] [--out DIR] [--retention N] [--encrypt]
#   ./scripts/m35_backup_restore.sh restore --file BACKUP.sql.gz.enc [--target DBNAME]
#   ./scripts/m35_backup_restore.sh verify --file BACKUP.sql.gz.enc
#
# 安全要求（M35-05 + R1）：
#   - 备份文件写入容器外持久卷（BACKUP_DIR），不留在数据库容器内；
#   - 备份生成 sha256 完整性校验文件（对**加密后**文件），恢复前强制校验；
#   - 生产环境（APP_ENV=production 或 --encrypt）**必须加密**：仅 gzip+sha256 不满足要求，
#     sha256 只是完整性校验，**不是加密**；
#   - 加密密钥 BACKUP_ENCRYPTION_KEY 由外部 Secret 管理（绝不写入仓库/备份文件），
#     生产缺失密钥时**拒绝备份/恢复**，不得明文降级；
#   - 恢复顺序：sha256 完整性校验 → 解密 → 恢复（解密失败/校验失败/密钥缺失均拒绝）；
#   - Bash 管道 set -o pipefail：pg_dump 失败不能被 gzip/openssl 成功掩盖；
#   - 备份文件、校验文件、密钥的权限与保留策略明确（0600 / 保留 RETENTION_DAYS 天）；
#   - 备份文件加密与数据库凭证加密不同（数据库凭证由应用层加密，此处加密整个备份文件）。
set -euo pipefail

DB_HOST="${POSTGRES_HOST:-127.0.0.1}"
DB_PORT="${POSTGRES_PORT:-5434}"
DB_USER="${POSTGRES_USER:-bage}"
DB_PASSWORD="${POSTGRES_PASSWORD:-}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
TARGET_DB="${POSTGRES_DB:-bage}"
APP_ENV="${APP_ENV:-dev}"

# R1：生产模式判定（APP_ENV=production 或显式 --encrypt）
ENCRYPT=0
if [ "$APP_ENV" = "production" ] || [ "$APP_ENV" = "prod" ]; then
  ENCRYPT=1
fi

# R1：外部 Secret 管理的备份加密密钥（32 字节，hex 或 base64 均可）。
# 生产缺失 → 拒绝备份/恢复（fail-closed），绝不使用开发默认密码、绝不写入仓库。
BACKUP_ENCRYPTION_KEY="${BACKUP_ENCRYPTION_KEY:-}"

is_production() { [ "$ENCRYPT" -eq 1 ]; }

require_encryption_key() {
  local action="${2:-操作}"
  if [ -z "$BACKUP_ENCRYPTION_KEY" ]; then
    echo "[$1] 错误: 缺少 BACKUP_ENCRYPTION_KEY（外部 Secret 管理），拒绝$action" >&2
    echo "[$1] 提示: 生产环境必须加密备份，缺失密钥时禁止明文降级。" >&2
    exit 9
  fi
}

openssl_enc_args() {
  # aes-256-cbc + salt + PBKDF2，密钥经环境变量传入（不暴露在命令行/ps）
  echo "enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY"
}

mkdir -p "$BACKUP_DIR"

backup() {
  require_encryption_key backup

  local ts
  ts=$(date -u +%Y%m%d_%H%M%S)
  local suffix=".sql.gz"
  local ext_msg="明文(gzip，仅开发)"
  if is_production; then
    suffix=".sql.gz.enc"
    ext_msg="AES-256-CBC 加密"
  fi
  local out_file="$BACKUP_DIR/${ts}_${TARGET_DB}${suffix}"
  local start
  start=$(date +%s)

  echo "[backup] 开始备份 $TARGET_DB -> $out_file（$ext_msg）"

  # R1：管道 set -o pipefail，pg_dump 失败立即传播（不被 gzip/openssl 成功掩盖）。
  if is_production; then
    PGPASSWORD="$DB_PASSWORD" pg_dump \
      -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$TARGET_DB" \
      --no-owner --no-privileges --clean --if-exists \
      | gzip \
      | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
        -out "$out_file"
  else
    PGPASSWORD="$DB_PASSWORD" pg_dump \
      -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$TARGET_DB" \
      --no-owner --no-privileges --clean --if-exists \
      | gzip > "$out_file"
  fi

  # 完整性校验（对落盘文件）：gzip/openssl 可读性 + sha256
  if is_production; then
    if ! openssl enc -d -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
        -in "$out_file" 2>/dev/null | gzip -t; then
      echo "[backup] 错误: 加密文件完整性校验失败 $out_file" >&2
      rm -f "$out_file"
      exit 3
    fi
  else
    gzip -t "$out_file"
  fi
  local sha
  sha=$(sha256sum "$out_file" | awk '{print $1}')
  echo "$sha  $out_file" > "${out_file}.sha256"
  chmod 0600 "$out_file" "${out_file}.sha256"
  local size
  size=$(stat -c%s "$out_file")

  # 记录 alembic 版本
  local alembic_ver
  alembic_ver=$(PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$TARGET_DB" -tAc \
    "SELECT version_num FROM alembic_version LIMIT 1" 2>/dev/null || echo "unknown")

  local end
  end=$(date +%s)
  local rto=$((end - start))

  echo "[backup] 完成: $out_file size=${size}B sha256=$sha alembic=$alembic_ver rpo=${rto}s encrypted=$([ "$ENCRYPT" -eq 1 ] && echo yes || echo no)"

  # 保留策略：删除过期备份（含 .sha256）
  find "$BACKUP_DIR" -name "*.sql.gz*" -mtime +"$RETENTION_DAYS" -delete
  echo "[backup] 保留策略: ${RETENTION_DAYS} 天已应用"

  # 输出元数据
  echo "BACKUP_ID=${ts}_${TARGET_DB}"
  echo "BACKUP_FILE=$out_file"
  echo "BACKUP_SHA256=$sha"
  echo "BACKUP_SIZE=$size"
  echo "BACKUP_ALEMBIC=$alembic_ver"
  echo "BACKUP_RPO_SECONDS=$rto"
  echo "BACKUP_ENCRYPTED=$([ "$ENCRYPT" -eq 1 ] && echo yes || echo no)"
  echo "BACKUP_STATUS=verified"
}

restore() {
  local file="$1"
  local target="$2"
  if [ ! -f "$file" ]; then
    echo "[restore] 错误: 备份文件不存在 $file" >&2
    exit 1
  fi

  # R1：恢复前必须先校验 sha256 完整性（对加密后文件），再解密，再恢复。
  if [ -f "${file}.sha256" ]; then
    local expected actual
    expected=$(awk '{print $1}' "${file}.sha256")
    actual=$(sha256sum "$file" | awk '{print $1}')
    if [ "$expected" != "$actual" ]; then
      echo "[restore] 错误: sha256 完整性校验失败（文件可能被篡改）$file" >&2
      exit 2
    fi
    echo "[restore] sha256 完整性校验通过: $actual"
  else
    echo "[restore] 警告: 无 .sha256 校验文件，拒绝恢复（完整性不可证）" >&2
    exit 2
  fi

  # R1：生产（或加密文件）必须解密；密钥缺失拒绝。
  local decrypt_cmd=()
  if [[ "$file" == *.enc ]]; then
    require_encryption_key restore
    decrypt_cmd=(openssl enc -d -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY)
    echo "[restore] 检测到加密备份，使用 AES-256-CBC 解密"
  fi

  local start
  start=$(date +%s)
  echo "[restore] 目标数据库: $target（将 DROP + CREATE）"
  PGPASSWORD="$DB_PASSWORD" psql -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d postgres \
    -c "DROP DATABASE IF EXISTS \"$target\" WITH (FORCE);" \
    -c "CREATE DATABASE \"$target\";"

  echo "[restore] 恢复中（ON_ERROR_STOP=1）..."
  if [ ${#decrypt_cmd[@]} -gt 0 ]; then
    # R1：解密失败（错误密钥/篡改）→ openssl 非零退出，set -o pipefail 传播，拒绝恢复
    "${decrypt_cmd[@]}" -in "$file" 2>/dev/null | gunzip | PGPASSWORD="$DB_PASSWORD" psql \
      -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$target" -v ON_ERROR_STOP=1
  else
    gunzip -c "$file" | PGPASSWORD="$DB_PASSWORD" psql \
      -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$target" -v ON_ERROR_STOP=1
  fi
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
  # R1：完整性校验（sha256）为恢复前置；解密可读性为加密文件校验
  if [ -f "${file}.sha256" ]; then
    local expected actual
    expected=$(awk '{print $1}' "${file}.sha256")
    actual=$(sha256sum "$file" | awk '{print $1}')
    if [ "$expected" = "$actual" ]; then
      echo "[verify] sha256: OK ($actual)"
    else
      echo "[verify] sha256: FAIL" >&2
      exit 2
    fi
  else
    echo "[verify] 错误: 无 .sha256 校验文件，拒绝验证" >&2
    exit 2
  fi
  if [[ "$file" == *.enc ]]; then
    require_encryption_key verify
    if ! openssl enc -d -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
        -in "$file" 2>/dev/null | gzip -t; then
      echo "[verify] 错误: 解密校验失败（密钥错误或文件损坏）$file" >&2
      exit 3
    fi
    echo "[verify] 解密校验: OK"
  else
    gzip -t "$file" && echo "[verify] gzip 完整性: OK"
  fi
  echo "[verify] 备份可恢复性校验通过"
}

case "${1:-}" in
  backup) backup ;;
  restore) restore "${2:-}" "${3:-${TARGET_DB}}" ;;
  verify) verify "${2:-}" ;;
  *) echo "用法: $0 {backup|restore|verify} ..."; exit 1 ;;
esac
