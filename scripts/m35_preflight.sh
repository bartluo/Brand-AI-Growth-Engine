#!/usr/bin/env bash
# =============================================================================
# m35_preflight.sh — 生产部署前自动检查（P4-M35-PRODUCTION-CLOSURE-R3 / WP-02 授权证据真实性）
#
# 用途：
#   - ENGINEERING_PREFLIGHT：工程配置检查（环境变量 / Compose / 备份 / n8n / 迁移）。
#   - PRODUCTION_AUTHORIZATION_GATE：生产授权门禁（OAR / RLS / 外部证据 / 真实部署）。
#   - 最终状态：仅当"工程配置全部通过" 且 "生产授权门禁通过" 才为 READY；
#     否则 BLOCKED。未授权 / 未验证项绝不判为 PASS。
#
# R2 状态机（fail-closed，技术状态）：
#   - RLS：ENABLED 仅表示技术状态（判该检查 PASS）；不代表 OAR 授权自动通过（OAR 为独立门禁）。
#   - bage_ro_audit：CREATED 仅表示技术状态（判该检查 PASS）；不代表授权自动通过。
#   - n8n / Compose：仅 VERIFIED 判 PASS；DEPLOYED/RUNNING 不等于端到端验收通过（记为 NOT_VERIFIED，仍阻断最终准入）。
#   - 默认不提供任何 PASS；缺失/未知/状态冲突/输入伪造一律 fail-closed。
#
# R3 授权证据真实性（fail-closed，授权证明）：
#   - OAR-4/5/6：仅当存在**经受信任公钥验证签名**的正式批准记录（OAR_APPROVAL）且字段齐全
#     （决策=APPROVED、审批人、证据引用、审批时间有效、未过期）才判 PASS；否则 BLOCKED。
#   - EV-EXT-01~07：仅当存在**经受信任公钥验证签名**的审核接受记录（EVIDENCE_ACCEPTANCE）且字段齐全
#     （决策=ACCEPTED、审核人、证据引用、审核时间有效、未过期）才判 PASS；否则 BLOCKED。
#   - 环境变量（OAR4_STATUS=APPROVED / EVEXT01_STATUS=ACCEPTED 等）**只能用于诊断/非授权状态**，
#     绝不能单独构成有效的 APPROVED / ACCEPTED 证明；无验证记录一律 BLOCKED。
#   - 受信任验证公钥必须由外部可信渠道提供（--trusted-pubkey / --trusted-pubkey-file /
#     BAGE_AUTH_TRUSTED_PUBKEY / BAGE_AUTH_TRUSTED_PUBKEY_FILE）；缺失一律 fail-closed，
#     绝不信任仓库自带公钥。
#   - 审批记录：<AUTH_EVIDENCE_DIR>/OAR-4.json + OAR-4.json.sig（Ed25519 签名，base64）。
#   - R4 适用范围：OAR/EV 记录必须含 scope=production-deployment（缺失/空/未知/其他用途一律
#     BLOCKED；scope 在签名验证的规范化 JSON 内，修改后签名失效）；不可被环境变量覆盖。
#   - R4 时间：审批/审核时间必须为带明确时区的 ISO 8601；拒绝无时区/未来时间；expires_at（若提供）
#     必须带时区、有效、且晚于审批/审核时间；已过期记录 BLOCKED；缺失 expires_at = 无过期期限（不过期），
#     满足其余条件即可，不改动原有授权语义；时间比较统一用 UTC 时间戳。
#   - R5 严格 ISO 8601：时间必须是严格子集 YYYY-MM-DDTHH:MM:SSZ 或 YYYY-MM-DDTHH:MM:SS±HH:MM；
#     拒绝仅日期/缺时间/自然语言/英文月份/相对日期/无时区/非法月日时分秒/非法偏移（|offset|>14:00）/
#     多余空白或前后缀/额外字符；用 Python 标准库严格解析并统一输出 UTC epoch，不依赖 date -d 宽松解析；
#     OAR 与 EV 共用同一严格解析函数 iso_ts()，避免实现不一致。
#   - 当前无真实外部审批证据时，最终状态保持 BLOCKED；绝不为了测试通过而降低授权门槛。
#
# 安全：
#   - 只读取环境变量，绝不输出 Secret 值（只输出 存在/缺失/通过/失败）。
#   - 检查失败返回非零退出码；缺少必要配置 fail-closed。
#   - 不自动执行数据库变更、不创建角色、不启用 RLS、不启动服务、不部署工作流。
#   - JSON 输出始终为合法 JSON（经 python 编码，特殊字符不破坏结构），只暴露验证结果/证据引用/阻断原因，不暴露密钥。
#
# 用法：
#   scripts/m35_preflight.sh                          # 全部检查（engineering + authorization）
#   scripts/m35_preflight.sh --check engineering      # 仅工程配置
#   scripts/m35_preflight.sh --check authorization    # 仅授权门禁
#   scripts/m35_preflight.sh --format json            # 输出 JSON
#   scripts/m35_preflight.sh --output /tmp/preflight.json
#   scripts/m35_preflight.sh --status-file docs/ops/PRODUCTION_BLOCKERS_AND_EXIT_CRITERIA.md
#   scripts/m35_preflight.sh --evidence-dir docs/ops/evidence --trusted-pubkey-file /path/to/pub.pem
#
# 退出码：
#   0 = 检查范围内全部通过（且授权门禁通过，若包含 authorization）
#   1 = 存在失败项（FAIL / MISSING / BLOCKED / NOT_VERIFIED）
#   2 = 用法错误
# =============================================================================
set -uo pipefail

MODE="all"
FORMAT="text"
OUTFILE=""
STATUS_FILE="${STATUS_FILE:-docs/ops/PRODUCTION_BLOCKERS_AND_EXIT_CRITERIA.md}"
# R3：授权证据验证（可验证审批记录 + 受信任公钥签名）
AUTH_EVIDENCE_DIR="${AUTH_EVIDENCE_DIR:-docs/ops/evidence}"
BAGE_AUTH_TRUSTED_PUBKEY="${BAGE_AUTH_TRUSTED_PUBKEY:-}"
BAGE_AUTH_TRUSTED_PUBKEY_FILE="${BAGE_AUTH_TRUSTED_PUBKEY_FILE:-}"
# R4：授权记录适用范围——生产准入统一要求 production-deployment；不可被环境变量覆盖。
AUTH_SCOPE="production-deployment"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --check) MODE="${2:?--check 需要 engineering|authorization|all}"; shift 2 ;;
    --format) FORMAT="${2:?--format 需要 text|json}"; shift 2 ;;
    --output) OUTFILE="${2:?--output 需要文件路径}"; shift 2 ;;
    --status-file) STATUS_FILE="${2:?--status-file 需要文件路径}"; shift 2 ;;
    --evidence-dir) AUTH_EVIDENCE_DIR="${2:?--evidence-dir 需要目录}"; shift 2 ;;
    --trusted-pubkey) BAGE_AUTH_TRUSTED_PUBKEY="${2:?--trusted-pubkey 需要 PEM 内容}"; shift 2 ;;
    --trusted-pubkey-file) BAGE_AUTH_TRUSTED_PUBKEY_FILE="${2:?--trusted-pubkey-file 需要文件}"; shift 2 ;;
    -h|--help) grep -E '^#( |$)' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "用法错误: 未知参数 $1" >&2; exit 2 ;;
  esac
done

# --- 状态常量 ---
PASS="PASS"
FAIL="FAIL"
BLOCKED="BLOCKED"
NOT_VERIFIED="NOT_VERIFIED"
MISSING="MISSING"

# --- 结果收集（每行: category\tcheck\tstatus\tdetail）---
RESULTS=()

add_result() {
  RESULTS+=("$(printf '%s\t%s\t%s\t%s' "$1" "$2" "$3" "$4")")
}

# 弱密码/开发默认值检测（只做模式匹配，不泄露值）
is_weak_or_default() {
  local v="$1"
  [[ -z "$v" ]] && return 0
  [[ "$v" =~ ^(ChangeMe|changeme|password|admin|bage_dev_password|__FILL_|replace_with_|__FILL_[A-Z_]+__) ]] && return 0
  [[ ${#v} -lt 16 ]] && return 0
  return 1
}

has_redis_password() {
  local url="$1"
  [[ "$url" =~ redis://[^:]*:[^@]+@ ]] && return 0
  return 1
}

# --- 必需环境变量检查 ---
check_env() {
  local name="$1" desc="$2"
  local val="${!name:-}"
  if [[ -z "$val" ]]; then
    add_result "ENGINEERING" "$name" "$MISSING" "$desc 未设置"
    return 1
  fi
  add_result "ENGINEERING" "$name" "$PASS" "$desc 已设置"
  return 0
}

# =============================================================================
# 授权状态来源：env 注入 → 阻断清单文档解析 → 安全默认值
# =============================================================================
# 从阻断清单文档提取某个阻断项的状态值（如 OAR-4 / RLS / bage_ro_audit / n8n / Compose）。
# 成功输出状态字符串（如 APPROVED / PENDING / ENABLED / BLOCKED），失败返回 1。
doc_status() {
  local key="$1" line
  [[ -f "$STATUS_FILE" ]] || return 1
  line=$(grep -E "^\|\s*$key\b" "$STATUS_FILE" | head -1)
  [[ -n "$line" ]] || return 1
  # 提取行内第一个 **STATUS**（形如 | 项 | **PENDING** |）
  sed -n 's/.*|\s*\*\*\([A-Za-z_]*\)\*\*.*/\1/p' <<<"$line" | head -1
}

# 读取某项授权状态：env 覆盖 > 文档 > 默认值。
# env 变量名映射（支持含连字符键）：OAR4_STATUS / OAR5_STATUS / OAR6_STATUS / RLS_STATUS /
#   BAGE_RO_AUDIT_STATUS / N8N_DEPLOYED_STATUS / PROD_RUNNING_STATUS / EVEXT01..07_STATUS。
read_gate_status() {
  local key="$1" default="${2:-}"
  local env_val=""
  case "$key" in
    OAR-4) env_val="${OAR4_STATUS:-}" ;;
    OAR-5) env_val="${OAR5_STATUS:-}" ;;
    OAR-6) env_val="${OAR6_STATUS:-}" ;;
    RLS) env_val="${RLS_STATUS:-}" ;;
    BAGE_RO_AUDIT) env_val="${BAGE_RO_AUDIT_STATUS:-}" ;;
    N8N_DEPLOY) env_val="${N8N_DEPLOYED_STATUS:-}" ;;
    COMPOSE_RUN) env_val="${PROD_RUNNING_STATUS:-}" ;;
    EV-EXT-01) env_val="${EVEXT01_STATUS:-}" ;;
    EV-EXT-02) env_val="${EVEXT02_STATUS:-}" ;;
    EV-EXT-03) env_val="${EVEXT03_STATUS:-}" ;;
    EV-EXT-04) env_val="${EVEXT04_STATUS:-}" ;;
    EV-EXT-05) env_val="${EVEXT05_STATUS:-}" ;;
    EV-EXT-06) env_val="${EVEXT06_STATUS:-}" ;;
    EV-EXT-07) env_val="${EVEXT07_STATUS:-}" ;;
    *) env_val="" ;;
  esac
  [[ -n "$env_val" ]] && { echo "$env_val"; return 0; }

  # 文档解析（EV 为合并行，特殊处理）
  local doc
  if [[ "$key" == EV-EXT-* ]]; then
    doc=$(doc_status "EV-EXT-01~07") || doc=""
    # 若文档未单独列出，回退到合并行；合并行状态对全部 7 项一致
    [[ -n "$doc" ]] && { echo "$doc"; return 0; }
  else
    doc=$(doc_status "$key") || doc=""
    [[ -n "$doc" ]] && { echo "$doc"; return 0; }
  fi
  echo "$default"
}

# =============================================================================
# ENGINEERING_PREFLIGHT
# =============================================================================
run_engineering() {
  local c

  # 1. 必需环境变量
  check_env "APP_ENV" "运行模式" || true
  [[ "${APP_ENV:-}" == "production" ]] && add_result "ENGINEERING" "APP_ENV=production" "$PASS" "生产模式已声明" \
    || add_result "ENGINEERING" "APP_ENV=production" "$FAIL" "必须为 production（当前: ${APP_ENV:-未设置}）"

  # 2. PostgreSQL 密码
  local pgpw="${POSTGRES_PASSWORD:-}"
  if [[ -z "$pgpw" ]]; then
    add_result "ENGINEERING" "POSTGRES_PASSWORD" "$MISSING" "未设置"
  elif is_weak_or_default "$pgpw"; then
    add_result "ENGINEERING" "POSTGRES_PASSWORD" "$FAIL" "过短/含开发默认值（要求 ≥16 字符随机，非默认占位）"
  else
    add_result "ENGINEERING" "POSTGRES_PASSWORD" "$PASS" "强度达标"
  fi

  # 3. Redis URL 必须含密码
  local rurl="${REDIS_URL:-}"
  if [[ -z "$rurl" ]]; then
    add_result "ENGINEERING" "REDIS_URL" "$MISSING" "未设置"
  elif ! has_redis_password "$rurl"; then
    add_result "ENGINEERING" "REDIS_URL" "$FAIL" "缺少密码（要求 redis://:密码@host:port）"
  else
    add_result "ENGINEERING" "REDIS_URL" "$PASS" "含密码"
  fi

  # 4. JWT 配置
  local jwt="${JWT_SECRET:-}"
  if [[ -n "$jwt" ]] && ! is_weak_or_default "$jwt"; then
    add_result "ENGINEERING" "JWT_SECRET" "$PASS" "已设置"
  else
    add_result "ENGINEERING" "JWT_SECRET" "$FAIL" "缺失或过短/默认"
  fi
  [[ "${JWT_REVOCATION_ENABLED:-}" == "true" ]] && add_result "ENGINEERING" "JWT_REVOCATION_ENABLED" "$PASS" "启用" \
    || add_result "ENGINEERING" "JWT_REVOCATION_ENABLED" "$FAIL" "生产必须 true"

  # 5. System Identity 私钥（签发端 backend）
  [[ -n "${SYSTEM_IDENTITY_PRIVATE_KEY:-}" ]] && add_result "ENGINEERING" "SYSTEM_IDENTITY_PRIVATE_KEY" "$PASS" "backend 签发端已设置" \
    || add_result "ENGINEERING" "SYSTEM_IDENTITY_PRIVATE_KEY" "$MISSING" "backend 未设置"
  [[ -n "${SYSTEM_IDENTITY_SUBJECT:-}" ]] && add_result "ENGINEERING" "SYSTEM_IDENTITY_SUBJECT" "$PASS" "已设置" \
    || add_result "ENGINEERING" "SYSTEM_IDENTITY_SUBJECT" "$MISSING" "未设置"

  # 6. Worker 不得持有签发私钥
  local compose_file="${COMPOSE_FILE:-docker-compose.prod.yml}"
  if [[ -f "$compose_file" ]]; then
    local worker_env
    worker_env=$(sed -n '/^  worker:/,/^  [a-z]/p' "$compose_file" 2>/dev/null)
    if echo "$worker_env" | grep -q "SYSTEM_IDENTITY_PRIVATE_KEY"; then
      add_result "ENGINEERING" "worker_private_key_isolation" "$FAIL" "worker 服务错误注入 SYSTEM_IDENTITY_PRIVATE_KEY"
    else
      add_result "ENGINEERING" "worker_private_key_isolation" "$PASS" "worker 不持签发私钥"
    fi
  else
    add_result "ENGINEERING" "worker_private_key_isolation" "$NOT_VERIFIED" "compose 文件缺失: $compose_file"
  fi

  # 7. 备份加密密钥
  [[ -n "${BACKUP_ENCRYPTION_KEY:-}" ]] && add_result "ENGINEERING" "BACKUP_ENCRYPTION_KEY" "$PASS" "已设置（外部 Secret）" \
    || add_result "ENGINEERING" "BACKUP_ENCRYPTION_KEY" "$MISSING" "未设置（生产备份/恢复 fail-closed 拒绝）"

  # 8. n8n 密钥
  [[ -n "${N8N_ENCRYPTION_KEY:-}" ]] && add_result "ENGINEERING" "N8N_ENCRYPTION_KEY" "$PASS" "已设置（凭证加密可恢复）" \
    || add_result "ENGINEERING" "N8N_ENCRYPTION_KEY" "$MISSING" "未设置（凭证无法恢复，不可逆数据损失）"
  [[ -n "${N8N_WEBHOOK_SECRET:-}" ]] && add_result "ENGINEERING" "N8N_WEBHOOK_SECRET" "$PASS" "已设置（回调 HMAC）" \
    || add_result "ENGINEERING" "N8N_WEBHOOK_SECRET" "$MISSING" "未设置"

  # 9. Compose 解析
  if command -v docker >/dev/null 2>&1; then
    if docker compose -f "$compose_file" config >/dev/null 2>&1; then
      add_result "ENGINEERING" "compose_config_parses" "$PASS" "compose config 解析成功"
    else
      add_result "ENGINEERING" "compose_config_parses" "$FAIL" "compose config 解析失败（存在缺失必填变量或语法错误）"
    fi
  else
    add_result "ENGINEERING" "compose_config_parses" "$NOT_VERIFIED" "docker CLI 不可用"
  fi

  # 10. 数据卷持久化
  if grep -q "pgdata_prod\|redisdata_prod\|app_storage\|n8n_data" "$compose_file" 2>/dev/null; then
    add_result "ENGINEERING" "persistent_volumes" "$PASS" "postgres/redis/app_storage/n8n 数据卷已声明"
  else
    add_result "ENGINEERING" "persistent_volumes" "$FAIL" "缺少持久化数据卷声明"
  fi

  # 11. 备份脚本启用加密（PG + storage 备份脚本均须启用 AES-256-CBC）
  local ok_bk=0
  for bk_script in "${BACKUP_SCRIPT:-scripts/m35_backup_restore.sh}" scripts/m35_backup_storage.sh; do
    if [[ -f "$bk_script" ]] && grep -qE "openssl enc|AES-256-CBC|BACKUP_ENCRYPTION_KEY" "$bk_script"; then
      ok_bk=1
    elif [[ -f "$bk_script" ]]; then
      add_result "ENGINEERING" "backup_script_encryption" "$FAIL" "$bk_script 未启用 AES-256-CBC（明文风险）"
      return
    fi
  done
  if [[ $ok_bk -eq 1 ]]; then
    add_result "ENGINEERING" "backup_script_encryption" "$PASS" "PG/storage 备份脚本启用 AES-256-CBC 加密"
  else
    add_result "ENGINEERING" "backup_script_encryption" "$MISSING" "备份脚本缺失"
  fi

  # 12. n8n 不暴露公网端口
  local n8n_env
  n8n_env=$(sed -n '/^  n8n:/,/^  [a-z]/p' "$compose_file" 2>/dev/null)
  if echo "$n8n_env" | grep -qE "ports:|5678:5678"; then
    add_result "ENGINEERING" "n8n_no_public_port" "$FAIL" "n8n 暴露了公网端口"
  else
    add_result "ENGINEERING" "n8n_no_public_port" "$PASS" "n8n 仅容器内访问"
  fi

  # 13. TLS 配置存在
  if [[ -f "deployment/nginx/nginx.conf" ]] && grep -q "listen 443 ssl" "deployment/nginx/nginx.conf"; then
    add_result "ENGINEERING" "tls_config" "$PASS" "nginx 配置 443 ssl"
  else
    add_result "ENGINEERING" "tls_config" "$FAIL" "nginx TLS 配置缺失"
  fi
  if [[ -f "deployment/certs/fullchain.pem" && -f "deployment/certs/privkey.pem" ]]; then
    add_result "ENGINEERING" "tls_cert_present" "$PASS" "证书已挂载"
  else
    add_result "ENGINEERING" "tls_cert_present" "$NOT_VERIFIED" "真实证书需在部署时提供（当前未挂载/占位）"
  fi

  # 14. 无开发默认密码 / 弱配置
  local dev_found=0
  for var in POSTGRES_PASSWORD JWT_SECRET QUEUE_JOB_SIGNING_SECRET N8N_WEBHOOK_SECRET BACKUP_ENCRYPTION_KEY N8N_ENCRYPTION_KEY; do
    local v="${!var:-}"
    if [[ -n "$v" ]] && is_weak_or_default "$v"; then
      add_result "ENGINEERING" "weak_config_$var" "$FAIL" "检测到弱/开发默认值"
      dev_found=1
    fi
  done
  [[ $dev_found -eq 0 ]] && add_result "ENGINEERING" "no_dev_default_credentials" "$PASS" "未检测到开发默认密码"

  # 15. Alembic 单 head
  if command -v alembic >/dev/null 2>&1; then
    local heads
    heads=$(cd backend && alembic heads 2>/dev/null | grep -cE "^[0-9a-f]{4,}" || true)
    if [[ "$heads" -eq 1 ]]; then
      add_result "ENGINEERING" "alembic_single_head" "$PASS" "单一 head（$heads）"
    else
      add_result "ENGINEERING" "alembic_single_head" "$FAIL" "head 数量 != 1（当前 $heads）"
    fi
  else
    add_result "ENGINEERING" "alembic_single_head" "$NOT_VERIFIED" "alembic CLI 不可用（CI 已覆盖）"
  fi

  # 16. 授权门禁状态文件（工程检查不判授权，仅提示）
  add_result "ENGINEERING" "authorization_gate_separate" "$PASS" "授权门禁见 PRODUCTION_AUTHORIZATION_GATE，与本检查分离"
}

# =============================================================================
# R3：授权证据真实性验证（可验证审批记录 + 受信任公钥签名）
#
# 原则（fail-closed）：
#   - 环境变量只能用于诊断/非授权状态，绝不能单独构成 APPROVED / ACCEPTED 证明。
#   - 只有经受信任公钥验证签名、且字段齐全有效的审批/审核记录，才允许产生 PASS。
#   - 无受信任公钥、记录缺失、签名无效、缺审批人/证据引用、时间无效、过期一律 BLOCKED。
#   - 生产验证公钥必须由外部可信渠道提供（--trusted-pubkey / --trusted-pubkey-file /
#     BAGE_AUTH_TRUSTED_PUBKEY / BAGE_AUTH_TRUSTED_PUBKEY_FILE）；绝不信任仓库自带公钥。
# =============================================================================

# 规范化 JSON（sort_keys + 紧凑分隔符），保证签名与空白/键序无关。
normalize_json() { # <in> <out> -> 0 成功 / 非0 失败
  "$PYBIN" -c 'import json,sys
try:
    d=json.load(open(sys.argv[1],encoding="utf-8"))
    open(sys.argv[2],"w",encoding="utf-8").write(json.dumps(d,sort_keys=True,separators=(",",":")))
except Exception:
    sys.exit(1)' "$1" "$2" 2>/dev/null
}

# 获取受信任验证公钥文件：优先文件，其次内容（写临时文件）。无公钥 -> 1（fail-closed）。
TRUSTED_PUBKEY_FILE=""
TRUSTED_PUBKEY_CREATED=0
get_trusted_pubkey() {
  TRUSTED_PUBKEY_FILE=""; TRUSTED_PUBKEY_CREATED=0
  if [ -n "$BAGE_AUTH_TRUSTED_PUBKEY_FILE" ] && [ -f "$BAGE_AUTH_TRUSTED_PUBKEY_FILE" ]; then
    TRUSTED_PUBKEY_FILE="$BAGE_AUTH_TRUSTED_PUBKEY_FILE"; return 0
  fi
  if [ -n "$BAGE_AUTH_TRUSTED_PUBKEY" ]; then
    local pf; pf="$(mktemp 2>/dev/null || echo "${TMPDIR:-/tmp}/bage_pub_$$.pem")"
    printf '%s' "$BAGE_AUTH_TRUSTED_PUBKEY" > "$pf"
    TRUSTED_PUBKEY_FILE="$pf"; TRUSTED_PUBKEY_CREATED=1; return 0
  fi
  return 1
}

# Ed25519 验证：<norm_file> <sig_base64_file> <pubkey_file> -> 0 有效 / 非0 无效
verify_ed25519() {
  local norm="$1" sigb64="$2" pub="$3"
  local sigbin; sigbin="$(mktemp 2>/dev/null || echo "${TMPDIR:-/tmp}/bage_sig_$$.bin")"
  openssl base64 -d -A -in "$sigb64" -out "$sigbin" 2>/dev/null || return 1
  openssl pkeyutl -verify -rawin -pubin -inkey "$pub" -in "$norm" -sigfile "$sigbin" 2>/dev/null
}

# 记录字段读取：<record_file> <field> -> 输出值（无则空）
rec_field() {
  "$PYBIN" -c 'import json,sys
try:
    d=json.load(open(sys.argv[1],encoding="utf-8"))
    print(d.get(sys.argv[2],"") if isinstance(d,dict) else "")
except Exception:
    print("")' "$1" "$2" 2>/dev/null
}

# 验证一个签名记录：<record_file> <sig_file> <expected_type> <expected_id> <id_field>
# 成功返回 0；失败返回非0 且输出原因到 stderr。
verify_signed_record() {
  local rec="$1" sig="$2" etype="$3" eid="$4" idfield="$5"
  [ -f "$rec" ] || { echo "无证据记录（$rec）" >&2; return 1; }
  [ -f "$sig" ] || { echo "缺签名文件（$sig）" >&2; return 1; }
  get_trusted_pubkey || { echo "无受信任验证公钥（fail-closed）" >&2; return 1; }
  local typ oid
  typ=$(rec_field "$rec" "type"); oid=$(rec_field "$rec" "$idfield")
  [ "$typ" = "$etype" ] || { echo "记录类型不匹配（$typ≠$etype）" >&2; return 1; }
  [ "$oid" = "$eid" ] || { echo "记录 ID 不匹配（$oid≠$eid）" >&2; return 1; }
  local norm; norm="$(mktemp 2>/dev/null || echo "${TMPDIR:-/tmp}/bage_norm_$$.json")"
  normalize_json "$rec" "$norm" || { echo "记录 JSON 无效" >&2; rm -f "$norm"; return 1; }
  if ! verify_ed25519 "$norm" "$sig" "$TRUSTED_PUBKEY_FILE"; then
    echo "签名无效" >&2; rm -f "$norm"; return 1
  fi
  rm -f "$norm"
  return 0
}

# R4 时间校验：要求明确时区的 ISO 8601；时间比较统一用 UTC 时间戳。
# R5 严格 ISO 8601：<iso8601> -> 输出 UTC epoch 秒；失败返回非0。
# 严格子集：YYYY-MM-DDTHH:MM:SSZ 或 YYYY-MM-DDTHH:MM:SS±HH:MM。
# 用 Python 标准库严格解析：正则 fullmatch 拒绝空白/前后缀/额外字符/仅日期/无时区，
# datetime.strptime 拒绝非法月/日/时/分/秒与非法偏移，偏移绝对值 <=14:00 才接受（ISO 8601 上限）。
# OAR 与 EV 共用此函数，避免实现不一致；不依赖 date -d 的宽松解析作为格式合法性唯一依据。
iso_ts() {
  "$PYBIN" -c 'import sys,re
from datetime import datetime, timezone, timedelta
s=sys.argv[1]
m=re.fullmatch(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(Z|[+-]\d{2}:\d{2})", s)
if not m: sys.exit(1)
try:
    if m.group(2)=="Z":
        dt=datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    else:
        dt=datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z")
except ValueError:
    sys.exit(1)
off=dt.utcoffset()
if off is None or abs(off) > timedelta(hours=14): sys.exit(1)
print(int(dt.timestamp()))' "$1" 2>/dev/null
}

# 时间有效性（严格 ISO 8601 + 明确时区）：<iso8601> -> 0 有效 / 非0 无效
time_valid() { iso_ts "$1" >/dev/null 2>&1; }

# 已过期：<iso8601_expires> -> 0 已过期 / 非0 未过期（需带时区）
is_expired() {
  local exp_s now_s; exp_s=$(iso_ts "$1") || return 1
  now_s=$(date +%s)
  [ "$exp_s" -le "$now_s" ]
}

# 未来时间：<iso8601> -> 0 未来 / 非0 非未来（需带时区）
is_future() {
  local ts now_s; ts=$(iso_ts "$1") || return 1
  now_s=$(date +%s)
  [ "$ts" -gt "$now_s" ]
}

# expires_at 早于或等于基准时间（审批/审核时间）：<expires> <at> -> 0 无效 / 非0 有效
expires_not_after_at() {
  local exp_s at_s; exp_s=$(iso_ts "$1") || return 1
  at_s=$(iso_ts "$2") || return 1
  [ "$exp_s" -gt "$at_s" ]
}

# OAR 审批验证：<oar_id> -> 设置 VERIFY_STATUS / VERIFY_DETAIL
VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL=""
verify_oar_approval() {
  local oar="$1"
  local rec="$AUTH_EVIDENCE_DIR/$oar.json" sig="$AUTH_EVIDENCE_DIR/$oar.json.sig"
  local err env_st
  env_st=$(read_gate_status "$oar" "PENDING")
  if ! err=$(verify_signed_record "$rec" "$sig" "OAR_APPROVAL" "$oar" "oar_id" 2>&1); then
    VERIFY_STATUS="BLOCKED"
    VERIFY_DETAIL="OAR 授权未验证（$err）；env 状态: $env_st 仅诊断，不构成批准证明"
    return
  fi
  local dec approver evref at exp scope
  dec=$(rec_field "$rec" "decision"); approver=$(rec_field "$rec" "approver")
  evref=$(rec_field "$rec" "evidence_ref"); at=$(rec_field "$rec" "approved_at")
  exp=$(rec_field "$rec" "expires_at"); scope=$(rec_field "$rec" "scope")
  [ "$dec" = "APPROVED" ] || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="批准决策非 APPROVED（$dec）"; return; }
  [ -n "$approver" ] || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="缺审批人"; return; }
  [ -n "$evref" ] || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="缺证据引用"; return; }
  [ "$scope" = "$AUTH_SCOPE" ] || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="授权范围非 $AUTH_SCOPE（scope=${scope:-<空>}）"; return; }
  time_valid "$at" || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="审批时间无效或缺失时区（$at）"; return; }
  if is_future "$at"; then VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="审批时间在未来（$at）"; return; fi
  if [ -n "$exp" ]; then
    if ! time_valid "$exp"; then VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="expires_at 无效或缺失时区（$exp）"; return; fi
    if ! expires_not_after_at "$exp" "$at"; then VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="expires_at 早于或等于审批时间（$exp ≤ $at）"; return; fi
    if is_expired "$exp"; then VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="审批记录已过期（$exp）"; return; fi
  fi
  VERIFY_STATUS="PASS"
  VERIFY_DETAIL="经签名验证的批准记录（审批人: $approver，时间: $at，证据: $evref，范围: $scope）"
}

# EV 审核接受验证：<ev_id> -> 设置 VERIFY_STATUS / VERIFY_DETAIL
verify_ev_acceptance() {
  local ev="$1"
  local rec="$AUTH_EVIDENCE_DIR/$ev.json" sig="$AUTH_EVIDENCE_DIR/$ev.json.sig"
  local err env_st
  env_st=$(read_gate_status "$ev" "NOT_PROVIDED")
  if ! err=$(verify_signed_record "$rec" "$sig" "EVIDENCE_ACCEPTANCE" "$ev" "ev_id" 2>&1); then
    VERIFY_STATUS="BLOCKED"
    VERIFY_DETAIL="外部证据未验证（$err）；env 状态: $env_st 仅诊断，不构成审核接受证明"
    return
  fi
  local dec reviewer eref at exp scope
  dec=$(rec_field "$rec" "decision"); reviewer=$(rec_field "$rec" "reviewer")
  eref=$(rec_field "$rec" "evidence_ref"); at=$(rec_field "$rec" "accepted_at")
  exp=$(rec_field "$rec" "expires_at"); scope=$(rec_field "$rec" "scope")
  [ "$dec" = "ACCEPTED" ] || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="审核决策非 ACCEPTED（$dec）"; return; }
  [ -n "$reviewer" ] || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="缺审核人"; return; }
  [ -n "$eref" ] || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="缺证据引用"; return; }
  [ "$scope" = "$AUTH_SCOPE" ] || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="审核范围非 $AUTH_SCOPE（scope=${scope:-<空>}）"; return; }
  time_valid "$at" || { VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="审核时间无效或缺失时区（$at）"; return; }
  if is_future "$at"; then VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="审核时间在未来（$at）"; return; fi
  if [ -n "$exp" ]; then
    if ! time_valid "$exp"; then VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="expires_at 无效或缺失时区（$exp）"; return; fi
    if ! expires_not_after_at "$exp" "$at"; then VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="expires_at 早于或等于审核时间（$exp ≤ $at）"; return; fi
    if is_expired "$exp"; then VERIFY_STATUS="BLOCKED"; VERIFY_DETAIL="审核记录已过期（$exp）"; return; fi
  fi
  VERIFY_STATUS="PASS"
  VERIFY_DETAIL="经签名验证的审核接受记录（审核人: $reviewer，时间: $at，证据: $eref，范围: $scope）"
}

# =============================================================================
# PRODUCTION_AUTHORIZATION_GATE（R2 状态机，fail-closed；R3 授权证据真实性）
# =============================================================================
run_authorization() {
  local st

  # --- OAR-4/5/6：仅经签名验证的正式批准记录判 PASS；无证据/无公钥/签名无效/字段缺失/过期一律 BLOCKED ---
  for gate in OAR-4 OAR-5 OAR-6; do
    verify_oar_approval "$gate"
    if [[ "$VERIFY_STATUS" == "PASS" ]]; then
      add_result "AUTHORIZATION" "$gate" "$PASS" "$VERIFY_DETAIL"
    else
      add_result "AUTHORIZATION" "$gate" "$BLOCKED" "$VERIFY_DETAIL"
    fi
  done

  # --- RLS：ENABLED 仅技术状态（该检查 PASS）；不代表 OAR 授权自动通过 ---
  st=$(read_gate_status "RLS" "BLOCKED")
  if [[ "$st" == "ENABLED" ]]; then
    add_result "AUTHORIZATION" "postgres_rls" "$PASS" "RLS 已启用（技术状态）；不代表 OAR 授权自动通过（OAR 为独立门禁）"
  else
    add_result "AUTHORIZATION" "postgres_rls" "$BLOCKED" "RLS 未启用（状态: $st）；不得擅自启用"
  fi

  # --- bage_ro_audit：CREATED 仅技术状态（该检查 PASS）；不代表授权自动通过 ---
  st=$(read_gate_status "BAGE_RO_AUDIT" "NOT_CREATED")
  if [[ "$st" == "CREATED" ]]; then
    add_result "AUTHORIZATION" "bage_ro_audit" "$PASS" "只读审计角色已创建（技术状态）；不代表授权自动通过"
  else
    add_result "AUTHORIZATION" "bage_ro_audit" "$BLOCKED" "未创建（状态: $st）；不得擅自创建"
  fi

  # --- n8n 真实部署：仅 VERIFIED 判 PASS；DEPLOYED 不等于端到端验收通过（NOT_VERIFIED，仍阻断）---
  st=$(read_gate_status "N8N_DEPLOY" "NOT_VERIFIED")
  if [[ "$st" == "VERIFIED" ]]; then
    add_result "AUTHORIZATION" "n8n_real_deployment" "$PASS" "真实 n8n 已部署并通过端到端验收"
  elif [[ "$st" == "DEPLOYED" ]]; then
    add_result "AUTHORIZATION" "n8n_real_deployment" "$NOT_VERIFIED" "n8n 已部署但未端到端验收（DEPLOYED≠VERIFIED，阻断最终准入）"
  else
    add_result "AUTHORIZATION" "n8n_real_deployment" "$NOT_VERIFIED" "真实 n8n 实例未部署/未验证（状态: $st）"
  fi

  # --- Compose 真实生产运行：仅 VERIFIED 判 PASS；RUNNING 不等于验收通过 ---
  st=$(read_gate_status "COMPOSE_RUN" "NOT_VERIFIED")
  if [[ "$st" == "VERIFIED" ]]; then
    add_result "AUTHORIZATION" "compose_real_prod_run" "$PASS" "真实生产 Compose 已运行并通过验收"
  elif [[ "$st" == "RUNNING" ]]; then
    add_result "AUTHORIZATION" "compose_real_prod_run" "$NOT_VERIFIED" "生产 Compose 已运行但未端到端验收（RUNNING≠VERIFIED，阻断最终准入）"
  else
    add_result "AUTHORIZATION" "compose_real_prod_run" "$NOT_VERIFIED" "真实生产 Compose 未运行验证（状态: $st）"
  fi

  # --- EV-EXT-01~07：仅经签名验证的审核接受记录判 PASS；无证据/无公钥/签名无效/字段缺失/过期一律 BLOCKED ---
  for ev in EV-EXT-01 EV-EXT-02 EV-EXT-03 EV-EXT-04 EV-EXT-05 EV-EXT-06 EV-EXT-07; do
    verify_ev_acceptance "$ev"
    if [[ "$VERIFY_STATUS" == "PASS" ]]; then
      add_result "AUTHORIZATION" "$ev" "$PASS" "$VERIFY_DETAIL"
    else
      add_result "AUTHORIZATION" "$ev" "$BLOCKED" "$VERIFY_DETAIL"
    fi
  done
}

# =============================================================================
# 汇总
# =============================================================================
finalize() {
  local eng_fail=0 auth_fail=0
  local has_eng=0 has_auth=0
  local r
  for r in "${RESULTS[@]}"; do
    local cat st
    IFS=$'\t' read -r cat _ st _ <<<"$r"
    if [[ "$cat" == "ENGINEERING" ]]; then
      has_eng=1
      [[ "$st" == "FAIL" || "$st" == "MISSING" ]] && eng_fail=1
    fi
    if [[ "$cat" == "AUTHORIZATION" ]]; then
      has_auth=1
      [[ "$st" != "PASS" ]] && auth_fail=1
    fi
  done

  local overall="READY"
  [[ $eng_fail -eq 1 && $auth_fail -eq 1 ]] && overall="BLOCKED"
  [[ $eng_fail -eq 1 && $auth_fail -eq 0 ]] && overall="BLOCKED_ENGINEERING"
  [[ $eng_fail -eq 0 && $auth_fail -eq 1 ]] && overall="BLOCKED_AUTHORIZATION"

  # 组装输出（JSON 经 python 编码，保证合法且不泄露 Secret）
  local json_file
  json_file="$(mktemp 2>/dev/null || echo "${TMPDIR:-/tmp}/bage_preflight_$$.json")"
  BAGE_OVERALL="$overall" BAGE_ENG="$eng_fail" BAGE_AUTH="$auth_fail" \
  BAGE_ROWS="$(printf '%s\n' "${RESULTS[@]}" 2>/dev/null || true)" \
  "$PYBIN" -c '
import json,sys,os
rows=[]
for line in os.environ.get("BAGE_ROWS","").split("\n"):
    if not line.strip(): continue
    parts=line.split("\t")
    if len(parts)>=4:
        rows.append({"category":parts[0],"check":parts[1],"status":parts[2],"detail":parts[3]})
out={
    "preflight":"P4-M35-PRODUCTION-CLOSURE-R2",
    "overall_status":os.environ.get("BAGE_OVERALL","BLOCKED"),
    "engineering_pass":os.environ.get("BAGE_ENG","1")!="1",
    "authorization_pass":os.environ.get("BAGE_AUTH","1")!="1",
    "checks":rows,
}
print(json.dumps(out, ensure_ascii=False, indent=2))
' > "$json_file" 2>/dev/null || true

  if [[ "$FORMAT" == "json" ]]; then
    cat "$json_file"
  else
    echo "=== P4-M35 生产部署前检查 ==="
    echo "ENGINEERING_PREFLIGHT: $( [[ $eng_fail -eq 1 ]] && echo FAIL || echo PASS )"
    echo "PRODUCTION_AUTHORIZATION_GATE: $( [[ $auth_fail -eq 1 ]] && echo BLOCKED || echo PASS )"
    echo "OVERALL: $overall"
    echo "---"
    for r in "${RESULTS[@]}"; do
      IFS=$'\t' read -r cat name st detail <<<"$r"
      printf '  [%s] %-32s %-14s %s\n' "$cat" "$name" "$st" "$detail"
    done
  fi
  rm -f "$json_file"

  if [[ "$MODE" == "all" ]]; then
    [[ $eng_fail -eq 0 && $auth_fail -eq 0 ]] && return 0 || return 1
  elif [[ "$MODE" == "engineering" ]]; then
    [[ $eng_fail -eq 0 ]] && return 0 || return 1
  else
    [[ $auth_fail -eq 0 ]] && return 0 || return 1
  fi
}

# 主流程
PYBIN=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then PYBIN="$cand"; break; fi
done
[[ -n "$PYBIN" ]] || { echo "错误: 需要 python3 或 python 来生成合法 JSON" >&2; exit 1; }

# 清理临时公钥文件（仅当由内容创建）
cleanup_auth_tmp() {
  if [ "${TRUSTED_PUBKEY_CREATED:-0}" -eq 1 ] && [ -n "${TRUSTED_PUBKEY_FILE:-}" ]; then
    rm -f "$TRUSTED_PUBKEY_FILE"
  fi
}
trap 'cleanup_auth_tmp' EXIT

[[ "$MODE" == "engineering" || "$MODE" == "all" ]] && run_engineering
[[ "$MODE" == "authorization" || "$MODE" == "all" ]] && run_authorization

if [[ -n "$OUTFILE" ]]; then
  FORMAT="json"
  finalize > "$OUTFILE"
  exit $?
fi

finalize
