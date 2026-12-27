#!/usr/bin/env bash
# P4-M35-PRODUCTION-CLOSURE-R3：app_storage 上传文件备份与恢复（修复默认恢复目录被自动删除）。
#
# 覆盖 WP-02 数据资产：上传文件（UPLOAD_DIR / app_storage 卷），与 PostgreSQL 备份相互独立。
#
# 用法：
#   ./scripts/m35_backup_storage.sh backup [--src DIR] [--out DIR] [--retention N] [--encrypt]
#   ./scripts/m35_backup_storage.sh verify --file ARCHIVE.tar.gz.enc
#   ./scripts/m35_backup_storage.sh restore --file ARCHIVE.tar.gz.enc [--target-dir DIR] [--overwrite]
#
# 模式（R2 修复）：
#   - 生产（APP_ENV=production|prod）：**强制 AES-256-CBC + PBKDF2 加密**；BACKUP_ENCRYPTION_KEY 缺失立即拒绝；
#     绝不生成明文备份（无降级）。
#   - 开发：未指定 --encrypt 时允许明文 tar.gz；指定 --encrypt 时必须要求 BACKUP_ENCRYPTION_KEY。
#   - 开发明文行为绝不带入生产模式。
#
# 恢复持久性（R3 修复）：
#   - 默认恢复目录（RESTORE_ROOT，默认 <BACKUP_DIR>/restore）为**持久目录**，脚本退出后仍存在；
#     不放在临时目录内，不随 EXIT trap 删除。
#   - 临时解密文件在恢复完成后清理，但绝不删除实际恢复目录。
#   - 恢复失败时清理本次创建的不完整恢复目录；--target-dir 复用已有目录时不删除用户数据。
#   - 恢复结果必须包含至少一个文件（实际内容校验），否则拒绝报告成功。
#
# 安全要求（与 m35_backup_restore.sh 一致，但针对文件资产）：
#   - 密钥 BACKUP_ENCRYPTION_KEY 由外部 Secret 管理；生产/加密模式缺失则拒绝（fail-closed）。
#   - 备份生成 sha256 校验（对加密后文件），恢复前强制校验。
#   - 恢复顺序：sha256 校验 → 解密 → **归档路径安全检查** → 解压到**隔离目录**；
#     不覆盖生产文件（除非显式 --overwrite）。
#   - 路径安全：拒绝绝对路径 / `..` 路径穿越归档，防止写出目标目录。
#   - 失败时清理未完成的备份文件，避免残缺文件被误认为有效备份。
#   - set -o pipefail：tar 失败不能被 gzip/openssl 掩盖。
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

is_production() { [ "$APP_ENV" = "production" ] || [ "$APP_ENV" = "prod" ]; }

require_encryption_key() {
  local action="${1:-操作}"
  if [ -z "$BACKUP_ENCRYPTION_KEY" ]; then
    echo "[storage] 错误: 缺少 BACKUP_ENCRYPTION_KEY（外部 Secret 管理），拒绝${action}" >&2
    echo "[storage] 提示: 生产/加密模式必须加密文件备份，缺失密钥禁止明文降级。" >&2
    exit 9
  fi
}

# 统一失败清理（R3）：
#   - 备份未完成成品（避免残缺文件被误认为有效备份）。
#   - 恢复临时解密文件（恢复完成后清理，但绝不删除实际恢复目录）。
#   - 恢复失败时清理本次创建的不完整恢复目录（成功时保留）。
CURRENT_OUT=""
RESTORE_TMP_DIR=""
CURRENT_RESTORE_DIR=""
RESTORE_DONE=0
cleanup_on_exit() {
  # 1) 备份未完成成品
  if [ -n "${CURRENT_OUT:-}" ] && [ -f "${CURRENT_OUT:-}" ]; then
    echo "[storage] 清理未完成备份: $CURRENT_OUT" >&2
    rm -f "$CURRENT_OUT" "${CURRENT_OUT}.sha256"
  fi
  # 2) 恢复临时解密文件（非恢复目录本身）
  if [ -n "${RESTORE_TMP_DIR:-}" ] && [ -d "${RESTORE_TMP_DIR:-}" ]; then
    rm -rf "$RESTORE_TMP_DIR"
  fi
  # 3) 恢复未成功时，清理本次创建的不完整恢复目录（成功保留）
  if [ "${RESTORE_DONE:-0}" -eq 0 ] && [ -n "${CURRENT_RESTORE_DIR:-}" ] && [ -d "${CURRENT_RESTORE_DIR:-}" ]; then
    echo "[storage] 清理不完整恢复目录: $CURRENT_RESTORE_DIR" >&2
    rm -rf "$CURRENT_RESTORE_DIR"
  fi
}
trap 'cleanup_on_exit' EXIT

# 解析参数
SRC="$SRC_DIR"
OUT="$BACKUP_DIR"
FILE=""
TARGET_DIR=""
OVERWRITE=0
ACTION=""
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

storage_backup() {
  if [ ! -d "$SRC" ]; then
    echo "[storage] 错误: 源目录不存在 $SRC" >&2
    exit 1
  fi
  # R2：仅生产或显式 --encrypt 才要求密钥；开发未 --encrypt 允许明文。
  if is_production || [ "$ENCRYPT" -eq 1 ]; then
    require_encryption_key "备份"
  fi
  mkdir -p "$OUT"

  local ts suffix ext_msg out_file
  ts=$(date -u +%Y%m%d_%H%M%S)
  if [ "$ENCRYPT" -eq 1 ]; then
    suffix=".tar.gz.enc"; ext_msg="AES-256-CBC 加密"
  else
    suffix=".tar.gz"; ext_msg="明文(tar.gz，仅开发)"
  fi
  out_file="$OUT/${ts}_app_storage${suffix}"
  CURRENT_OUT="$out_file"

  echo "[storage] 开始备份 $SRC -> $out_file（$ext_msg）"
  local start; start=$(date +%s)

  # 管道 pipefail：tar 失败不能被 gzip/openssl 掩盖
  if [ "$ENCRYPT" -eq 1 ]; then
    tar -C "$(dirname "$SRC")" -czf - "$(basename "$SRC")" \
      | openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY -out "$out_file"
  else
    tar -C "$(dirname "$SRC")" -czf "$out_file" "$(basename "$SRC")"
  fi

  # 完整性校验（失败则清理）
  if [ "$ENCRYPT" -eq 1 ]; then
    if ! openssl enc -d -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
        -in "$out_file" 2>/dev/null | gzip -t; then
      echo "[storage] 错误: 加密文件完整性校验失败 $out_file" >&2
      exit 3
    fi
  else
    if ! gzip -t "$out_file"; then
      echo "[storage] 错误: gzip 完整性校验失败 $out_file" >&2
      exit 3
    fi
  fi

  local sha; sha=$(sha256sum "$out_file" | awk '{print $1}')
  echo "$sha  $out_file" > "${out_file}.sha256"
  chmod 0600 "$out_file" "${out_file}.sha256"
  local size; size=$(stat -c%s "$out_file")
  local count; count=$(find "$SRC" -type f 2>/dev/null | wc -l)

  # 成功完成，清除待清理标记
  CURRENT_OUT=""

  local end; end=$(date +%s)
  echo "[storage] 完成: $out_file size=${size}B files=${count} sha256=$sha encrypted=$([ "$ENCRYPT" -eq 1 ] && echo yes || echo no) rpo=$((end - start))s"

  find "$OUT" -name "*app_storage*" -mtime +"$RETENTION_DAYS" -delete 2>/dev/null || true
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
      -in "$FILE" 2>/dev/null | gzip -t || { echo "[storage] 解密校验失败（密钥错误或文件损坏）" >&2; exit 3; }
    echo "[storage] 解密校验: OK"
  else
    gzip -t "$FILE" || { echo "[storage] gzip 完整性失败" >&2; exit 3; }
    echo "[storage] gzip 完整性: OK"
  fi
  echo "[storage] 备份可恢复性校验通过"
}

# 归档路径安全检查：拒绝绝对路径 / `..` 路径穿越，防止恢复写出目标目录
validate_archive_paths() {
  local tf="$1" p c safe=1
  while IFS= read -r p; do
    [ -z "$p" ] && continue
    case "$p" in
      /*) echo "[storage] 拒绝: 绝对路径 $p" >&2; safe=0; break ;;
    esac
    IFS='/' read -ra comps <<<"$p"
    for c in "${comps[@]}"; do
      if [ "$c" = ".." ]; then
        echo "[storage] 拒绝: 路径穿越 $p" >&2; safe=0; break 2
      fi
    done
  done < <(tar -tzf "$tf" 2>/dev/null)
  [ "$safe" -eq 1 ]
}

storage_restore() {
  [ -n "$FILE" ] || { echo "[storage] 错误: --file 必填" >&2; exit 2; }
  [ -f "$FILE" ] || { echo "[storage] 错误: 文件不存在 $FILE" >&2; exit 1; }

  # 恢复顺序：先校验完整性（sha256 + 解密/解压校验），再解密，再路径安全检查，再解压到隔离目录
  storage_verify >/dev/null 2>&1 || { echo "[storage] 校验失败，拒绝恢复" >&2; exit 2; }

  # 临时解密目录（仅存放解密后的 tar，恢复完成后清理；不存放恢复目录本身）
  local tmp_dir="" tar_file="$FILE"
  if [[ "$FILE" == *.enc ]]; then
    require_encryption_key "恢复"
    tmp_dir="$(mktemp -d)"
    RESTORE_TMP_DIR="$tmp_dir"
    tar_file="$tmp_dir/restore_$$.tar.gz"
    if ! openssl enc -d -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY \
        -in "$FILE" -out "$tar_file" 2>/dev/null; then
      echo "[storage] 解密失败（密钥错误或文件损坏），拒绝恢复" >&2
      exit 3
    fi
  fi

  # 路径安全检查
  if ! validate_archive_paths "$tar_file"; then
    echo "[storage] 归档路径不安全，拒绝恢复" >&2
    exit 2
  fi

  # 恢复目录：
  #   - --target-dir：保留原有行为（已有目录 + 未 --overwrite + 非空 -> 拒绝；目录已存在则复用不标记清理）。
  #   - 默认：持久隔离目录（RESTORE_ROOT，独立于临时目录），脚本退出后仍存在，不随 EXIT trap 删除。
  local restore_dir created=0
  if [ -n "$TARGET_DIR" ]; then
    restore_dir="$TARGET_DIR"
    if [ "$OVERWRITE" -eq 0 ] && [ -e "$restore_dir" ] && [ -n "$(ls -A "$restore_dir" 2>/dev/null)" ]; then
      echo "[storage] 错误: 目标目录非空且未指定 --overwrite，拒绝覆盖: $restore_dir" >&2
      exit 2
    fi
    if [ -d "$restore_dir" ]; then
      created=0   # 复用已有目录：失败时不删除用户既有目录
    else
      mkdir -p "$restore_dir"; created=1
    fi
  else
    local root="${RESTORE_ROOT:-${BACKUP_DIR%/}/restore}"
    restore_dir="$root/restore_$(date -u +%Y%m%d_%H%M%S)_$$"
    mkdir -p "$restore_dir"; created=1
  fi
  # 仅对本次创建的恢复目录标记失败清理
  if [ "$created" -eq 1 ]; then
    CURRENT_RESTORE_DIR="$restore_dir"
  fi

  echo "[storage] 恢复目录: $restore_dir"
  if ! tar -C "$restore_dir" -xzf "$tar_file"; then
    echo "[storage] 解压失败，不完整恢复目录将被清理" >&2
    exit 4
  fi

  # 实际文件内容校验：恢复结果必须包含至少一个文件，否则拒绝报告成功
  local n; n=$(find "$restore_dir" -type f | wc -l)
  if [ "$n" -eq 0 ]; then
    echo "[storage] 错误: 恢复结果为空（无文件），拒绝报告成功" >&2
    exit 4
  fi

  # 恢复成功：标记完成，保留恢复目录；清理临时解密文件（不删除恢复目录）
  RESTORE_DONE=1
  echo "[storage] 恢复完成: $n 个文件到 $restore_dir"
  echo "STORAGE_RESTORE_DIR=$restore_dir"
  echo "STORAGE_RESTORE_FILES=$n"
  echo "STORAGE_RESTORE_STATUS=verified"
  if [ -n "$RESTORE_TMP_DIR" ] && [ -d "$RESTORE_TMP_DIR" ]; then
    rm -rf "$RESTORE_TMP_DIR"
    RESTORE_TMP_DIR=""
  fi
}

case "${ACTION:-}" in
  backup) storage_backup ;;
  verify) storage_verify ;;
  restore) storage_restore ;;
  *) echo "用法: $0 {backup|verify|restore} [--src DIR] [--out DIR] [--file ARCHIVE] [--target-dir DIR] [--encrypt]"; exit 1 ;;
esac
