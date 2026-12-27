#!/usr/bin/env bash
# P4-M35-PRODUCTION-CLOSURE-R2：n8n 工作流导入辅助脚本（修复 API 失败虚报成功）。
#
# 用途：
#   - 从 workflows/n8n/（含 m34/）读取工作流 JSON，通过 n8n REST API 导入。
#   - 幂等：按 name 匹配已有工作流，已存在则跳过（除非 --update）。
#   - --dry-run：仅输出将要执行的导入/跳过结果，不调用任何写接口（保留只读查询）。
#   - 对缺失凭证/环境变量 fail-closed。
#
# 修复（R2）：
#   - 每次 API 请求检查 curl 退出码 + HTTP 状态码 + 响应 JSON 有效性。
#   - 创建/更新/查询失败均明确记录失败并返回非零退出码；不虚报 created/updated。
#   - 只有服务端明确返回成功且取得有效 workflow ID 才允许报告 created。
#   - 工作流名称经环境变量传入 Python（避免字符串拼接注入/解析错误）。
#   - 单工作流失败不掩盖其他工作流；最终汇总准确。
#   - 不输出 API Key / 加密密钥 / 任何 Secret。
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

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

# ---- API 调用：设置全局 API_BODY / API_HTTP_CODE / API_CURL_OK ----
# 同时把最后一次调用的 (curl_ok, http_code) 写入 API_ERR_FILE，供命令替换子壳读取（避免全局变量丢失）。
API_BODY=""
API_HTTP_CODE="000"
API_CURL_OK=0
API_ERR_FILE="$TMP_DIR/api_err_$$"

api_call() { # api_call <method> <path> [body]
  local method="$1" path="$2" body="${3:-}"
  local tmp_body tmp_code curl_exit=0
  tmp_body="$TMP_DIR/api_body_$$"; tmp_code="$TMP_DIR/api_code_$$"
  : > "$tmp_body"; : > "$tmp_code"
  if [ -n "$body" ]; then
    curl -sS -o "$tmp_body" -w '%{http_code}' -X "$method" \
      -H "X-N8N-API-KEY: $N8N_API_KEY" -H "Content-Type: application/json" \
      -d "$body" "$N8N_URL$path" > "$tmp_code" 2>/dev/null || curl_exit=$?
  else
    curl -sS -o "$tmp_body" -w '%{http_code}' -X "$method" \
      -H "X-N8N-API-KEY: $N8N_API_KEY" \
      "$N8N_URL$path" > "$tmp_code" 2>/dev/null || curl_exit=$?
  fi
  [ $curl_exit -eq 0 ] && API_CURL_OK=1 || API_CURL_OK=0
  API_BODY="$(cat "$tmp_body" 2>/dev/null || echo '')"
  API_HTTP_CODE="$(cat "$tmp_code" 2>/dev/null || echo '000')"
  printf '%s\t%s\n' "$API_CURL_OK" "$API_HTTP_CODE" > "$API_ERR_FILE"
  rm -f "$tmp_body" "$tmp_code"
}

# ---- JSON 解析：经环境变量传参，不把工作流名称拼接进 Python 源码 ----
# 输出到 stdout，退出码经 return 返回（0=成功；4=无效 JSON；5=非法 op）
json_op() { # json_op <op> <json_text> [name]
  local op="$1" json="$2" name="${3:-}"
  BAGE_OP="$op" BAGE_NAME="$name" BAGE_JSON="$json" "$PYBIN" -c '
import json,sys,os
op=os.environ.get("BAGE_OP","")
raw=os.environ.get("BAGE_JSON","")
name=os.environ.get("BAGE_NAME","")
try:
    d=json.loads(raw)
except Exception:
    print("__INVALID_JSON__"); sys.exit(4)
if op=="name":
    print(d.get("name","") or "")
elif op=="template_id":
    print((d.get("meta",{}) or {}).get("templateId","") or "")
elif op=="id":
    print(d.get("id","") or "")
elif op=="find_by_name":
    for w in d.get("data",[]) or []:
        if w.get("name","")==name:
            print(w.get("id","") or ""); break
    else:
        print("")
else:
    print("__BAD_OP__"); sys.exit(5)
' 2>/dev/null
  return $?
}

# 记录结果：RESULT_LINES（每行一个 JSON 对象，经 python 正确转义）
RESULT_LINES=()
FAIL_COUNT=0
DONE_COUNT=0

emit_record() { # emit_record <file> <templateId> <action> <id> <status>
  BAGE_FILE="$1" BAGE_TID="$2" BAGE_ACTION="$3" BAGE_ID="$4" BAGE_STATUS="$5" \
    "$PYBIN" -c '
import json,sys,os
print(json.dumps({
    "file": os.environ.get("BAGE_FILE",""),
    "templateId": os.environ.get("BAGE_TID",""),
    "action": os.environ.get("BAGE_ACTION",""),
    "id": os.environ.get("BAGE_ID",""),
    "status": os.environ.get("BAGE_STATUS",""),
}, ensure_ascii=False))
' 2>/dev/null
}

record_fail() { # record_fail <file> <tid> <action> <reason>
  FAIL_COUNT=$((FAIL_COUNT+1))
  RESULT_LINES+=("$(emit_record "$1" "$2" "$3" "" "failed: $4")")
}

find_existing_id() { # find_existing_id <name> -> echo id（空=不存在；__API_ERROR__=查询失败）
  local name="$1" out rc
  api_call GET "/api/v1/workflows?limit=250"
  if [ "$API_CURL_OK" -ne 1 ]; then
    echo "__API_ERROR__"; return 1
  fi
  if [ "$API_HTTP_CODE" != "200" ]; then
    echo "__API_ERROR__"; return 1
  fi
  out="$(json_op find_by_name "$API_BODY" "$name")"; rc=$?
  if [ $rc -ne 0 ]; then
    echo "__API_ERROR__"; return 1
  fi
  echo "$out"
}

WORKFLOW_FILES=()
while IFS= read -r f; do WORKFLOW_FILES+=("$f"); done < <(find "$DIR" -name "*.json" -type f | sort)

import_one() {
  local file="$1" base data name tid key rc
  base=$(basename "$file")
  data=$(cat "$file")
  name="$(json_op name "$data")"; rc=$?
  if [ $rc -ne 0 ]; then
    record_fail "$base" "${name:-$base}" "parse" "工作流 JSON 解析失败"
    return 1
  fi
  tid="$(json_op template_id "$data")"; rc=$?
  if [ $rc -ne 0 ]; then tid=""; fi
  key="${tid:-$name}"

  if [ -z "$name" ]; then
    record_fail "$base" "$key" "parse" "工作流缺少 name 字段"
    return 1
  fi

  local existing_id
  existing_id="$(find_existing_id "$name")"
  if [ "$existing_id" = "__API_ERROR__" ]; then
    local cok=0 chc="000"
    if [ -f "$API_ERR_FILE" ]; then
      IFS=$'\t' read -r cok chc < "$API_ERR_FILE" 2>/dev/null || { cok=0; chc="000"; }
    fi
    record_fail "$base" "$key" "query" "查询 API 失败（curl=${cok:-0} http=${chc:-000}）"
    return 1
  fi

  if [ -n "$existing_id" ]; then
    if [ "$UPDATE" -eq 1 ]; then
      if [ "$DRY_RUN" -eq 1 ]; then
        RESULT_LINES+=("$(emit_record "$base" "$key" "update" "$existing_id" "dry-run")")
      else
        api_call PUT "/api/v1/workflows/$existing_id" "$data"
        if [ "$API_CURL_OK" -ne 1 ]; then
          record_fail "$base" "$key" "update" "PUT 连接失败（curl=${API_CURL_OK}）"
          return 1
        fi
        if [ "$API_HTTP_CODE" != "200" ] && [ "$API_HTTP_CODE" != "201" ]; then
          record_fail "$base" "$key" "update" "PUT 返回 HTTP ${API_HTTP_CODE}"
          return 1
        fi
        # 校验响应为合法 JSON（成功更新应回 workflow 对象）
        local upd_id; upd_id="$(json_op id "$API_BODY")"; rc=$?
        if [ $rc -ne 0 ]; then
          record_fail "$base" "$key" "update" "PUT 响应非合法 JSON"
          return 1
        fi
        RESULT_LINES+=("$(emit_record "$base" "$key" "update" "$existing_id" "updated")")
      fi
    else
      RESULT_LINES+=("$(emit_record "$base" "$key" "skip" "$existing_id" "exists")")
    fi
  else
    if [ "$DRY_RUN" -eq 1 ]; then
      RESULT_LINES+=("$(emit_record "$base" "$key" "create" "" "dry-run")")
    else
      api_call POST "/api/v1/workflows" "$data"
      if [ "$API_CURL_OK" -ne 1 ]; then
        record_fail "$base" "$key" "create" "POST 连接失败（curl=${API_CURL_OK}）"
        return 1
      fi
      if [ "$API_HTTP_CODE" != "200" ] && [ "$API_HTTP_CODE" != "201" ]; then
        record_fail "$base" "$key" "create" "POST 返回 HTTP ${API_HTTP_CODE}"
        return 1
      fi
      local newid
      newid="$(json_op id "$API_BODY")"; rc=$?
      if [ $rc -ne 0 ] || [ -z "$newid" ]; then
        record_fail "$base" "$key" "create" "POST 成功但缺少有效 workflow ID"
        return 1
      fi
      RESULT_LINES+=("$(emit_record "$base" "$key" "create" "$newid" "created")")
    fi
  fi
  DONE_COUNT=$((DONE_COUNT+1))
  return 0
}

for f in "${WORKFLOW_FILES[@]}"; do
  import_one "$f" || true
done

# ---- 汇总输出（经 python 保证合法 JSON）----
BAGE_URL="$N8N_URL" BAGE_DRY="$DRY_RUN" BAGE_TOTAL="${#WORKFLOW_FILES[@]}" \
BAGE_DONE="$DONE_COUNT" BAGE_FAIL="$FAIL_COUNT" \
BAGE_LINES="$(printf '%s\n' "${RESULT_LINES[@]}" 2>/dev/null || true)" \
"$PYBIN" -c '
import json,sys,os
lines=[l for l in os.environ.get("BAGE_LINES","").split("\n") if l.strip()]
wf=[]
for l in lines:
    try: wf.append(json.loads(l))
    except Exception: pass
out={
    "n8n_url": os.environ.get("BAGE_URL",""),
    "dry_run": os.environ.get("BAGE_DRY","0")=="1",
    "total": int(os.environ.get("BAGE_TOTAL","0") or 0),
    "completed": int(os.environ.get("BAGE_DONE","0") or 0),
    "failed": int(os.environ.get("BAGE_FAIL","0") or 0),
    "workflows": wf,
}
print(json.dumps(out, ensure_ascii=False, indent=2))
'

if [ "$FAIL_COUNT" -gt 0 ]; then
  echo "[m35-n8n-import] 存在 $FAIL_COUNT 个失败工作流" >&2
  exit 1
fi
exit 0
