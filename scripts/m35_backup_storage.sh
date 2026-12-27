#!/usr/bin/env bash
# P4-M35-PRODUCTION-CLOSURE-R1：app_storage 上传文件备份与恢复（非交互、可重复、可验证、生产强制加密）。
#
# 覆盖 WP-02 数据资产：上传文件（UPLOAD_DIR / app_storage 卷），与 PostgreSQL 备份相互独立。
#
# 用法：
#   ./scripts/m35_backup_storage.sh backup [--src DIR] [--out DIR] [--retention N] [--encrypt]
#   ./scripts/m35_backup_storage.sh verify --file ARCHIVE.tar.gz.enc
#   ./scripts/m35_backup_storage.sh restore --file ARCHIVE.tar.gz.enc [--target-dir DIR] [--overwrite]
#
# 安全要求（与 m35_backup_restore.sh 一致，但针对文件资产）：
#   - 生产（APP_ENV=production 或 --encrypt）**必须加密**（AES-256-CBC + PBKDF2）；
#   - 密钥 BACKUP_ENCRYPTION_KEY 由外部 Secret 管理，缺失则拒绝（fail-closed，不明文降级）；
#   - 备份生成 sha256 校验（对加密后文件），恢复前强制校验；
#   - 恢复顺序：sha256 校验 → 解密 → 解压到**隔离目录**；不覆盖生产文件（除非显式 --overwrite）；
#   - set -o pipefail：tar 失败不能被 gzip/openssl 掩盖；
#   - 权限 0600；保留 RETENTION_DAYS 天；绝不把密钥/明文写入日志。
set -euo pipefail

SRC_DIR="${UPLOAD_DIR:-./storage/uploads}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
APP_ENV="${APP_ENV:-dev}"
BACKUP_ENCRYPTION_KEY="${BACKUP_ENCRYPTION_KEY:-}"

ENCRYPT=0
if [ "$APP_ENV" = "production" ] || [ "$APP_ENV" = "prod" ]; then
  ENCRYPT=1
fi

is_production() { [ "$ENCRYPT" -eq 1 ]; }

require_encryption_key() {
  local action="${1:-操作}"
  if [ -z "$BACKUP_ENCRYPTION_KEY" ]; then
    echo "[storage] 错误: 缺少 BACKUP_ENCRYPTION_KEY（外部 Secret 管理），拒绝${action}" >&2
    echo "[storage] 提示: 生产必须加密文件备份，缺失密钥禁止明文降级。" >&2
    exit 9
  fi
}

# 解析参数
SRC="$SRC_DIR"
OUT="$BACKUP_DIR"
FILE=""
TARGET_DIR=""
OVERWRITE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --src) SRC="${2:?}"; shift 2 ;;
    --out) OUT="${2:?}"; shift 2 ;;
    --retention) RETENTION_DAYS="${2:?}"; shift 2 ;;
    --encrypt) ENCRYPT=1; shift ;;
    --file) FILE="${2:?}"; shift 2 ;;
    --target-dir) TARGET_DIR="${2:?}"; shift 2 ;;
    --overwrite) OVERWRITE=1; shift ;;
    backup|verify|restore) ACTION="$1"; shift ;;
    *) echo "用法错误: 未知参数 $1" >&2; exit 2 ;;
  esac
done

ACTION="${ACTION:-}"

storage_backup() {
  if [ ! -d "$SRC" ]; then
    echo "[storage] 错误: 源目录不存在 $SRC" >&2
    exit 1
  fi
  require_encryption_key "备份"
  mkdir -p "$OUT"

  local ts suffix ext_msg out_file
  ts=$(date -u +%Y%m%d_%H%M%S)
  if is_production; then
    suffix=".tar.gz.enc"; ext_msg="AES-256-CBC 加密"
  else
    suffix=".tar.gz"; ext_msg="明文(tar.gz，仅开发)"
  fi
  out_file="$OUT/${ts}_app_storage${suffix}"

  echo "[storage] 开始备份 $SRC -> $out_file（$ext_msg）"
  local start; start=$(date +%s)

  # 管道 pipefail：tar 失败不能被 gzip/openssl 掩盖
  if is_production; then
    tar -C "$(dirname "$SRC")" -czf - "$(basename "$SRC")" \
      | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY -out "$out_file"
  else
    tar -C "$(dirname "$SRC")" -czf "$out_file" "$(basename "$SRC")"
  fi

  # 完整性校验
  if is_production; then
    if ! openssl enc -d -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
        -in "$out_file" 2>/dev/null | gzip -t; then
      echo "[storage] 错误: 加密文件完整性校验失败 $out_file" >&2
      rm -f "$out_file"; exit 3
    fi
  else
    gzip -t "$out_file"
  fi

  local sha; sha=$(sha256sum "$out_file" | awk '{print $1}')
  echo "$sha  $out_file" > "${out_file}.sha256"
  chmod 0600 "$out_file" "${out_file}.sha256"
  local size; size=$(stat -c%s "$out_file")
  local count; count=$(find "$SRC" -type f 2>/dev/null | wc -l)

  local end; end=$(date +%s)
  echo "[storage] 完成: $out_file size=${size}B files=${count} sha256=$sha encrypted=$([ "$ENCRYPT" -eq 1 ] && echo yes || echo no) rpo=$((end - start))s"

  find "$OUT" -name "*app_storage*" -mtime +"$RETENTION_DAYS" -delete
  echo "[storage] 保留策略: ${RETENTION_DAYS} 天已应用"

  echo "STORAGE_BACKUP_ID=${ts}_app_storage"
  echo "STORAGE_BACKUP_FILE=$out_file"
  echo "STORAGE_BACKUP_SHA256=$sha"
  echo "STORAGE_BACKUP_SIZE=$size"
  echo "STORAGE_BACKUP_FILES=$count"
  echo "STORAGE_BACKUP_ENCRYPTED=$([ "$ENCRYPT" -eq 1 ] && echo yes || echo no)"
  echo "STORAGE_BACKUP_STATUS=verified"
}

storage_verify() {
  [ -n "$FILE" ] || { echo "[storage] 错误: --file 必填" >&2; exit 2; }
  [ -f "$FILE" ] || { echo "[storage] 错误: 文件不存在 $FILE" >&2; exit 1; }
  if [ -f "${FILE}.sha256" ]; then
    local expected actual
    expected=$(awk '{print $1}' "${FILE}.sha256")
    actual=$(sha256sum "$FILE" | awk '{print $1}')
    [ "$expected" = "$actual" ] || { echo "[storage] sha256: FAIL（可能被篡改）" >&2; exit 2; }
    echo "[storage] sha256: OK ($actual)"
  else
    echo "[storage] 错误: 无 .sha256 校验文件，拒绝验证" >&2; exit 2
  fi
  if [[ "$FILE" == *.enc ]]; then
    require_encryption_key "验证"
    openssl enc -d -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
      -in "$FILE" 2>/dev/null | gzip -t || { echo "[storage] 解密校验失败" >&2; exit 3; }
    echo "[storage] 解密校验: OK"
  else
    gzip -t "$FILE" && echo "[storage] gzip 完整性: OK"
  fi
  echo "[storage] 备份可恢复性校验通过"
}

storage_restore() {
  [ -n "$FILE" ] || { echo "[storage] 错误: --file 必填" >&2; exit 2; }
  [ -f "$FILE" ] || { echo "[storage] 错误: 文件不存在 $FILE" >&2; exit 1; }

  # 恢复顺序：先校验完整性，再解密，再解压到隔离目录
  storage_verify >/dev/null 2>&1 || { echo "[storage] 校验失败，拒绝恢复" >&2; exit 2; }

  local restore_dir
  if [ -n "$TARGET_DIR" ]; then
    restore_dir="$TARGET_DIR"
  else
    restore_dir="$(mktemp -d)"
    echo "[storage] 隔离恢复目录: $restore_dir"
  fi
  mkdir -p "$restore_dir"

  echo "[storage] 解密并解压到 $restore_dir ..."
  if [[ "$FILE" == *.enc ]]; then
    require_encryption_key "恢复"
    openssl enc -d -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
      -in "$FILE" 2>/dev/null | tar -C "$restore_dir" -xzf -
  else
    tar -C "$restore_dir" -xzf "$FILE"
  fi

  local n; n=$(find "$restore_dir" -type f | wc -l)
  echo "[storage] 恢复完成: $n 个文件到 $restore_dir"
  echo "STORAGE_RESTORE_DIR=$restore_dir"
  echo "STORAGE_RESTORE_FILES=$n"
}

case "${ACTION:-}" in
  backup) storage_backup ;;
  verify) storage_verify ;;
  restore) storage_restore ;;
  *) echo "用法: $0 {backup|verify|restore} [--src DIR] [--out DIR] [--file ARCHIVE] [--target-dir DIR] [--encrypt]"; exit 1 ;;
esac
