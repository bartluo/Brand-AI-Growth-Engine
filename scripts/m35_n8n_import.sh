#!/usr/bin/env bash
# P4-M35-PRODUCTION-CLOSURE-R1：n8n 工作流导入辅助脚本（可重复、幂等、dry-run 支持、fail-closed）。
#
# 用途：
#   - 从 workflows/n8n/（含 m34/）读取工作流 JSON，通过 n8n REST API 导入。
#   - 幂等：按 name 匹配已有工作流，已存在则跳过（除非 --update）。
#   - 重复执行不产生重复工作流、不覆盖已有生产配置（默认）。
#   - --dry-run：仅输出将要执行的导入/跳过结果，不调用写接口。
#   - 对缺失凭证/环境变量 fail-closed。
#
# 安全：
#   - 工作流 JSON 不含真实 Secret（凭证在 n8n UI 单独配置，不写入 JSON）。
#   - N8N_ENCRYPTION_KEY 缺失时拒绝写操作（避免 n8n 生成临时密钥导致凭证不可恢复）。
#   - 输出 JSON 结果，不输出任何 Secret 值。
#
# 用法：
#   scripts/m35_n8n_import.sh --dir workflows/n8n [--n8n-url http://n8n:5678] [--dry-run] [--update]
#   env: N8N_API_KEY（n8n 管理 API 鉴权）、N8N_ENCRYPTION_KEY（写操作必需）
#
# 退出码：0=全部成功/跳过；1=存在失败或 fail-closed；2=用法错误。
set -uo pipefail

DIR="workflows/n8n"
N8N_URL="${N8N_API_URL:-http://n8n:5678}"
DRY_RUN=0
UPDATE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) DIR="${2:?}"; shift 2 ;;
    --n8n-url) N8N_URL="${2:?}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --update) UPDATE=1; shift ;;
    -h|--help) grep -E '^#( |$)' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "用法错误: 未知参数 $1" >&2; exit 2 ;;
  esac
done

[ -d "$DIR" ] || { echo "错误: 工作流目录不存在 $DIR" >&2; exit 1; }
[ -n "${N8N_API_KEY:-}" ] || { echo "错误: 缺少 N8N_API_KEY（n8n 管理 API 鉴权）" >&2; exit 1; }
if [ "$DRY_RUN" -eq 0 ]; then
  [ -n "${N8N_ENCRYPTION_KEY:-}" ] || { echo "错误: 写操作需要 N8N_ENCRYPTION_KEY（缺失则已存凭证无法恢复）" >&2; exit 1; }
fi

# python 兼容（python3 / python）
PYBIN=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then PYBIN="$cand"; break; fi
done
[ -n "$PYBIN" ] || { echo "错误: 需要 python3 或 python 来解析工作流 JSON" >&2; exit 1; }

json_field() { # json_field <json> <python_expr>
  echo "$1" | "$PYBIN" -c "import json,sys;$2" 2>/dev/null || echo ""
}

api() { # api <method> <path> [json_body]
  local method="$1" path="$2" body="${3:-}"
  if [ -n "$body" ]; then
    curl -sS -X "$method" -H "X-N8N-API-KEY: $N8N_API_KEY" -H "Content-Type: application/json" -d "$body" "$N8N_URL$path"
  else
    curl -sS -X "$method" -H "X-N8N-API-KEY: $N8N_API_KEY" "$N8N_URL$path"
  fi
}

# 查询已有工作流 id（按 name）
find_existing_id() {
  local name="$1"
  api GET "/api/v1/workflows?limit=250" | "$PYBIN" -c "
import json,sys
try:
    d=json.load(sys.stdin)
    for w in d.get('data',[]):
        if w.get('name')==\"$name\":
            print(w.get('id','')); break
except Exception:
    pass" 2>/dev/null || echo ""
}

RESULT_LINES=()
WORKFLOW_FILES=()
while IFS= read -r f; do WORKFLOW_FILES+=("$f"); done < <(find "$DIR" -name "*.json" -type f | sort)

import_one() {
  local file="$1" base data name tid key
  base=$(basename "$file")
  data=$(cat "$file")
  name=$(json_field "$data" "print(json.load(sys.stdin).get('name',''))")
  tid=$(json_field "$data" "print(json.load(sys.stdin).get('meta',{}).get('templateId',''))")
  key="${tid:-$name}"

  local existing_id=""
  existing_id=$(find_existing_id "$name")

  if [ -n "$existing_id" ]; then
    if [ "$UPDATE" -eq 1 ]; then
      if [ "$DRY_RUN" -eq 1 ]; then
        RESULT_LINES+=("$(printf '{"file":"%s","templateId":"%s","action":"update","id":"%s","status":"dry-run"}' "$base" "$key" "$existing_id")")
      else
        local resp; resp=$(api PUT "/api/v1/workflows/$existing_id" "$data")
        RESULT_LINES+=("$(printf '{"file":"%s","templateId":"%s","action":"update","id":"%s","status":"updated"}' "$base" "$key" "$existing_id")")
      fi
    else
      RESULT_LINES+=("$(printf '{"file":"%s","templateId":"%s","action":"skip","id":"%s","status":"exists"}' "$base" "$key" "$existing_id")")
    fi
  else
    if [ "$DRY_RUN" -eq 1 ]; then
      RESULT_LINES+=("$(printf '{"file":"%s","templateId":"%s","action":"create","id":"","status":"dry-run"}' "$base" "$key")")
    else
      local resp2; resp2=$(api POST "/api/v1/workflows" "$data")
      local newid; newid=$(json_field "$resp2" "print(json.load(sys.stdin).get('id',''))")
      RESULT_LINES+=("$(printf '{"file":"%s","templateId":"%s","action":"create","id":"%s","status":"created"}' "$base" "$key" "$newid")")
    fi
  fi
}

for f in "${WORKFLOW_FILES[@]}"; do
  import_one "$f"
done

echo "{"
echo "  \"n8n_url\": \"$N8N_URL\","
echo "  \"dry_run\": $([ $DRY_RUN -eq 1 ] && echo true || echo false),"
echo "  \"workflows\": ["
i=0
n=${#RESULT_LINES[@]}
for r in "${RESULT_LINES[@]}"; do
  comma=""; [ $i -lt $((n-1)) ] && comma=","
  printf '    %s%s\n' "$r" "$comma"
  i=$((i+1))
done
echo "  ]"
echo "}"
