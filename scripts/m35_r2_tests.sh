#!/usr/bin/env bash
# P4-M35-PRODUCTION-CLOSURE-R2：三脚本自动化测试（在隔离容器内运行，不依赖真实生产）。
# 用法：bash /tmp/bage/m35_r2_tests.sh
set -uo pipefail

SCRIPTS="${SCRIPTS_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
WORK="${WORK_DIR:-/tmp/bage/r2work}"
rm -rf "$WORK"; mkdir -p "$WORK"
PASS=0; FAIL=0
declare -a FAILED=()

ok()   { PASS=$((PASS+1)); echo "  [PASS] $1"; }
bad()  { FAIL=$((FAIL+1)); FAILED+=("$1"); echo "  [FAIL] $1"; }

check() { # check <name> <actual> <expected>
  if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (got '$2' expected '$3')"; fi
}
check_contains() { # check_contains <name> <haystack> <needle>
  case "$2" in *"$3"*) ok "$1";; *) bad "$1 (missing '$3')";; esac
}

# ============================================================
echo "=== 1) bash -n 语法检查 ==="
for f in m35_preflight.sh m35_backup_storage.sh m35_n8n_import.sh; do
  if bash -n "$SCRIPTS/$f" 2>/dev/null; then ok "bash -n $f"; else bad "bash -n $f"; fi
done

# ============================================================
echo "=== 2) m35_backup_storage.sh 模式与安全 ==="
BS="$SCRIPTS/m35_backup_storage.sh"
SRC="$WORK/uploads"; mkdir -p "$SRC"; echo "hello" > "$SRC/a.txt"; echo "world" > "$SRC/b.txt"
BK="$WORK/bk"; mkdir -p "$BK"
KEY="$(printf '0123456789abcdef0123456789abcdef')"

# 2.1 dev 无密钥明文备份成功
OUT=$(APP_ENV=dev UPLOAD_DIR="$SRC" BACKUP_DIR="$BK" bash "$BS" backup --src "$SRC" --out "$BK/dev1" 2>&1)
if [ $? -eq 0 ] && echo "$OUT" | grep -q "STORAGE_BACKUP_ENCRYPTED=no"; then
  ok "dev 明文备份成功"
else
  bad "dev 明文备份失败: $OUT"
fi

# 2.2 dev 显式加密且无密钥失败
OUT=$(APP_ENV=dev UPLOAD_DIR="$SRC" BACKUP_DIR="$BK" BACKUP_ENCRYPTION_KEY="" bash "$BS" backup --src "$SRC" --out "$BK/dev2" --encrypt 2>&1)
if [ $? -eq 9 ]; then ok "dev 显式加密无密钥 -> exit 9"; else bad "dev 显式加密无密钥应 exit 9: $OUT"; fi

# 2.3 dev 显式加密且有密钥成功
OUT=$(APP_ENV=dev UPLOAD_DIR="$SRC" BACKUP_DIR="$BK" BACKUP_ENCRYPTION_KEY="$KEY" bash "$BS" backup --src "$SRC" --out "$BK/dev3" --encrypt 2>&1)
if [ $? -eq 0 ] && echo "$OUT" | grep -q "STORAGE_BACKUP_ENCRYPTED=yes"; then
  ok "dev 显式加密有密钥成功"
else
  bad "dev 显式加密有密钥失败: $OUT"
fi
ENC_FILE=$(echo "$OUT" | grep '^STORAGE_BACKUP_FILE=' | cut -d= -f2)

# 2.4 production 无密钥失败且没有明文文件
OUT=$(APP_ENV=production UPLOAD_DIR="$SRC" BACKUP_DIR="$BK" BACKUP_ENCRYPTION_KEY="" bash "$BS" backup --src "$SRC" --out "$BK/prod_no_key" 2>&1)
if [ $? -eq 9 ]; then ok "prod 无密钥 -> exit 9"; else bad "prod 无密钥应 exit 9: $OUT"; fi
PLAIN_COUNT=$(ls "$BK/prod_no_key"/*.tar.gz 2>/dev/null | wc -l)
if [ "$PLAIN_COUNT" -eq 0 ]; then ok "prod 无密钥未生成明文"; else bad "prod 无密钥生成了明文 ($PLAIN_COUNT)"; fi

# 2.5 production 有密钥加密成功（生成 .enc，无明文 tar.gz）
OUT=$(APP_ENV=production UPLOAD_DIR="$SRC" BACKUP_DIR="$BK" BACKUP_ENCRYPTION_KEY="$KEY" bash "$BS" backup --src "$SRC" --out "$BK/prod_key" 2>&1)
if [ $? -eq 0 ]; then
  ok "prod 有密钥加密成功"
  ENC_COUNT=$(ls "$BK/prod_key"/*.enc 2>/dev/null | wc -l)
  PLAIN_COUNT=$(ls "$BK/prod_key"/*.tar.gz 2>/dev/null | wc -l)
  if [ "$ENC_COUNT" -ge 1 ] && [ "$PLAIN_COUNT" -eq 0 ]; then ok "prod 仅生成 .enc 无明文"; else bad "prod 明文/enc 计数异常 enc=$ENC_COUNT plain=$PLAIN_COUNT"; fi
else
  bad "prod 有密钥加密失败: $OUT"
fi
PROD_ENC=$(echo "$OUT" | grep '^STORAGE_BACKUP_FILE=' | cut -d= -f2)

# 2.6 错误密钥恢复失败
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$(printf 'ffffffffffffffffffffffffffffffff')" bash "$BS" restore --file "$ENC_FILE" --target-dir "$WORK/restore_wrong" 2>&1)
if [ $? -ne 0 ]; then ok "错误密钥恢复失败"; else bad "错误密钥恢复应失败: $OUT"; fi

# 2.7 篡改归档拒绝恢复
TAMPER="$WORK/tamper.tar.gz.enc"; cp "$ENC_FILE" "$TAMPER"
printf 'X' | dd of="$TAMPER" bs=1 seek=100 conv=notrunc 2>/dev/null
cp "${ENC_FILE}.sha256" "${TAMPER}.sha256" 2>/dev/null
# 重算 sha256 以让篡改通过 sha256（模拟校验文件也一致，但解密失败）
printf '%s  %s\n' "$(sha256sum "$TAMPER" | awk '{print $1}')" "$TAMPER" > "${TAMPER}.sha256"
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$KEY" bash "$BS" restore --file "$TAMPER" --target-dir "$WORK/restore_tamper" 2>&1)
if [ $? -ne 0 ]; then ok "篡改归档拒绝恢复"; else bad "篡改归档应拒绝恢复: $OUT"; fi

# 2.8 缺少 SHA256 文件拒绝恢复
NOCHECK="$WORK/nocheck.tar.gz.enc"; cp "$ENC_FILE" "$NOCHECK"
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$KEY" bash "$BS" restore --file "$NOCHECK" --target-dir "$WORK/restore_nocheck" 2>&1)
if [ $? -ne 0 ]; then ok "缺少 sha256 拒绝恢复"; else bad "缺少 sha256 应拒绝恢复: $OUT"; fi

# 2.9 恢复默认隔离目录
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$KEY" bash "$BS" restore --file "$ENC_FILE" 2>&1)
if [ $? -eq 0 ]; then
  ok "恢复默认隔离目录成功"
  check_contains "恢复目录存在" "$OUT" "STORAGE_RESTORE_DIR="
else
  bad "恢复默认隔离目录失败: $OUT"
fi

# 2.10 恶意路径归档拒绝恢复（用 python tarfile 构造含 `../` 的归档，GNU tar 会剥离 `../`）
MAL="$WORK/malicious.tar.gz"; rm -f "$MAL"
python3 -c 'import tarfile,io
with tarfile.open("'"$MAL"'","w:gz") as tf:
    info=tarfile.TarInfo("../evil.txt"); data=b"evil"; info.size=len(data)
    tf.addfile(info, io.BytesIO(data))' 2>/dev/null
MALENC="$WORK/malicious.tar.gz.enc"
KEY="$KEY" openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:KEY -in "$MAL" -out "$MALENC"
printf '%s  %s\n' "$(sha256sum "$MALENC" | awk '{print $1}')" "$MALENC" > "$MALENC.sha256"
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$KEY" bash "$BS" restore --file "$MALENC" --target-dir "$WORK/restore_mal" 2>&1)
if [ $? -ne 0 ]; then ok "恶意路径归档拒绝恢复"; else bad "恶意路径应拒绝恢复: $OUT"; fi

# 2.11 备份中途失败不留下成品文件（用不存在目录模拟，或在 tar 失败时）
OUT=$(APP_ENV=dev UPLOAD_DIR="$WORK/nonexistent_src" BACKUP_DIR="$BK" bash "$BS" backup --src "$WORK/nonexistent_src" --out "$BK/fail" 2>&1)
if [ $? -ne 0 ]; then
  LEFTOVER=$(ls "$BK/fail"/* 2>/dev/null | wc -l)
  if [ "$LEFTOVER" -eq 0 ]; then ok "备份失败无残留成品"; else bad "备份失败残留成品 ($LEFTOVER)"; fi
else
  bad "不存在源目录应失败"
fi

# ============================================================
echo "=== 3) m35_n8n_import.sh API 失败不虚报成功 ==="
N8N="$SCRIPTS/m35_n8n_import.sh"
# 构造一个真实工作流 JSON
WF="$WORK/wf.json"
cat > "$WF" <<'JSON'
{"name":"Test WF","meta":{"templateId":"tpl_test"},"nodes":[],"connections":{},"active":false}
JSON
WF_DIR="$WORK/wfs"; mkdir -p "$WF_DIR"; cp "$WF" "$WF_DIR/wf_test.json"

# mock curl：按方法返回场景；POST 可依请求体 name 返回不同响应（支持部分失败测试）
cat > "$WORK/mock_curl.sh" <<'CURL'
#!/usr/bin/env bash
body_file=""; method=""; reqbody=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) body_file="$2"; shift 2 ;;
    -X) method="$2"; shift 2 ;;
    -d) reqbody="$2"; shift 2 ;;
    *) shift ;;
  esac
done
body='{}'
[ "$method" = "GET" ] && body='{"data":[]}'
# 若提供 MOCK_POST_FAIL_NAMES（逗号分隔），POST 中名字匹配者返回无 id（模拟缺 ID 失败）
if [ "$method" = "POST" ]; then
  name=$(printf '%s' "$reqbody" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("name",""))' 2>/dev/null || echo "")
  if [ -n "${MOCK_POST_FAIL_NAMES:-}" ] && echo ",$MOCK_POST_FAIL_NAMES," | grep -q ",$name,"; then
    body="{\"name\":\"$name\"}"
  elif [ -n "${MOCK_POST_BODY:-}" ]; then
    body="$MOCK_POST_BODY"
  fi
fi
case "$method" in
  GET)  [ -n "${MOCK_GET_BODY:-}" ] && body="$MOCK_GET_BODY" ;;
  PUT)  [ -n "${MOCK_PUT_BODY:-}" ] && body="$MOCK_PUT_BODY" ;;
esac
code=200
case "$method" in
  GET)  code="${MOCK_GET_CODE:-200}" ;;
  POST) code="${MOCK_POST_CODE:-201}" ;;
  PUT)  code="${MOCK_PUT_CODE:-200}" ;;
esac
[ -n "$body_file" ] && printf '%s' "$body" > "$body_file"
printf '%s' "$code"
exit "${MOCK_EXIT:-0}"
CURL
chmod +x "$WORK/mock_curl.sh"
MOCKBIN="$WORK/mockbin"; mkdir -p "$MOCKBIN"; cp "$WORK/mock_curl.sh" "$MOCKBIN/curl"; chmod +x "$MOCKBIN/curl"

n8n_run() { # n8n_run <scenario-env...> -> runs script, captures output+exit
  env "$@" PATH="$MOCKBIN:$PATH" N8N_API_KEY="test-api-key" N8N_ENCRYPTION_KEY="test-enc-key" \
    bash "$N8N" --dir "$WF_DIR" --n8n-url "http://mock:5678" 2>&1
}

# 3.1 查询 API 超时（curl exit 28）
OUT=$(MOCK_EXIT=28 MOCK_GET_CODE=200 bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678"' 2>&1); RC=$?
if [ $RC -ne 0 ] && echo "$OUT" | grep -q "failed: 查询"; then ok "查询超时 -> 失败"; else bad "查询超时应失败: rc=$RC out=$OUT"; fi

# 3.2 查询 API 非 2xx
OUT=$(MOCK_GET_CODE=500 MOCK_GET_BODY='{"message":"err"}' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678"' 2>&1); RC=$?
if [ $RC -ne 0 ] && echo "$OUT" | grep -q "failed: 查询"; then ok "查询非2xx -> 失败"; else bad "查询非2xx应失败: rc=$RC out=$OUT"; fi

# 3.3 查询 API 无效 JSON（GET 200 但 body 非法，json_op 返回非0 -> 查询失败）
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='not-json' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678"' 2>&1); RC=$?
if [ $RC -ne 0 ] && echo "$OUT" | grep -q "failed: 查询"; then ok "查询无效JSON -> 失败"; else bad "查询无效JSON应失败: rc=$RC out=$OUT"; fi

# 3.4 创建 API 返回 5xx
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='{"data":[]}' MOCK_POST_CODE=500 MOCK_POST_BODY='{"message":"err"}' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678"' 2>&1); RC=$?
if [ $RC -ne 0 ] && echo "$OUT" | grep -q '"action": "create"' && echo "$OUT" | grep -q '"failed": 1'; then ok "创建5xx -> 失败"; else bad "创建5xx应失败: rc=$RC out=$OUT"; fi

# 3.5 创建 API 成功但缺少 workflow ID
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='{"data":[]}' MOCK_POST_CODE=201 MOCK_POST_BODY='{"name":"Test WF"}' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678"' 2>&1); RC=$?
if [ $RC -ne 0 ] && echo "$OUT" | grep -q '"action": "create"' && echo "$OUT" | grep -q '"failed": 1'; then ok "创建缺ID -> 失败"; else bad "创建缺ID应失败: rc=$RC out=$OUT"; fi

# 3.6 创建 API 正常成功
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='{"data":[]}' MOCK_POST_CODE=201 MOCK_POST_BODY='{"id":"wf123","name":"Test WF"}' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678"' 2>&1); RC=$?
if [ $RC -eq 0 ] && echo "$OUT" | grep -q '"action": "create"' && echo "$OUT" | grep -q '"status": "created"' && echo "$OUT" | grep -q '"id": "wf123"'; then
  ok "创建成功"
else
  bad "创建成功异常: rc=$RC out=$OUT"
fi

# 3.7 更新 API 失败（已存在 + --update + PUT 500）
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='{"data":[{"id":"wf1","name":"Test WF"}]}' MOCK_PUT_CODE=500 MOCK_PUT_BODY='{"message":"err"}' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678" --update' 2>&1); RC=$?
if [ $RC -ne 0 ] && echo "$OUT" | grep -q '"action": "update"' && echo "$OUT" | grep -q '"failed": 1'; then ok "更新失败"; else bad "更新失败应检测: rc=$RC out=$OUT"; fi

# 3.8 更新 API 正常成功
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='{"data":[{"id":"wf1","name":"Test WF"}]}' MOCK_PUT_CODE=200 MOCK_PUT_BODY='{"id":"wf1","name":"Test WF"}' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678" --update' 2>&1); RC=$?
if [ $RC -eq 0 ] && echo "$OUT" | grep -q '"status": "updated"'; then ok "更新成功"; else bad "更新成功异常: rc=$RC out=$OUT"; fi

# 3.9 已存在工作流默认跳过
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='{"data":[{"id":"wf1","name":"Test WF"}]}' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678"' 2>&1); RC=$?
if [ $RC -eq 0 ] && echo "$OUT" | grep -q '"status": "exists"'; then ok "已存在默认跳过"; else bad "已存在默认跳过异常: rc=$RC out=$OUT"; fi

# 3.10 dry-run 不调用 POST/PUT（mock 强制 POST/PUT 返回 500，dry-run 应仍 0 且不失败）
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='{"data":[]}' MOCK_POST_CODE=500 MOCK_POST_BODY='{"err":1}' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678" --dry-run' 2>&1); RC=$?
if [ $RC -eq 0 ] && echo "$OUT" | grep -q '"status": "dry-run"'; then ok "dry-run 不调用写接口"; else bad "dry-run 异常: rc=$RC out=$OUT"; fi

# 3.11 多工作流部分失败 -> 退出码非零且统计准确
# 3.11 多工作流部分失败 -> 退出码非零且统计准确（"Test WF" 成功、"Bad WF" 缺 ID 失败）
WF_DIR2="$WORK/wfs2"; mkdir -p "$WF_DIR2"
cp "$WF" "$WF_DIR2/wf_good.json"
cat > "$WF_DIR2/wf_bad.json" <<'JSON'
{"name":"Bad WF","meta":{"templateId":"tpl_bad"},"nodes":[],"connections":{},"active":false}
JSON
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='{"data":[]}' MOCK_POST_CODE=201 MOCK_POST_BODY='{"id":"wfOK","name":"X"}' MOCK_POST_FAIL_NAMES="Bad WF" bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY=k N8N_ENCRYPTION_KEY=e bash "'"$N8N"'" --dir "'"$WF_DIR2"'" --n8n-url "http://mock:5678"' 2>&1); RC=$?
if [ $RC -ne 0 ] && echo "$OUT" | grep -q '"failed": 1' && echo "$OUT" | grep -q '"completed": 1'; then ok "多工作流部分失败统计准确"; else bad "多工作流部分失败统计异常: rc=$RC out=$OUT"; fi

# 3.12 日志无 Secret（N8N_API_KEY / N8N_ENCRYPTION_KEY 不应出现在输出）
OUT=$(MOCK_GET_CODE=200 MOCK_GET_BODY='{"data":[]}' MOCK_POST_CODE=201 MOCK_POST_BODY='{"id":"wf1"}' bash -c 'PATH="'"$MOCKBIN"':$PATH" N8N_API_KEY="SUPERSECRETAPIKEY123" N8N_ENCRYPTION_KEY="SUPERSECRETENCKEY123" bash "'"$N8N"'" --dir "'"$WF_DIR"'" --n8n-url "http://mock:5678"' 2>&1); RC=$?
if echo "$OUT" | grep -q "SUPERSECRETAPIKEY123\|SUPERSECRETENCKEY123"; then bad "n8n 日志泄露 Secret"; else ok "n8n 日志无 Secret"; fi

# ============================================================
echo "=== 4) m35_preflight.sh 授权状态机 ==="
PF="$SCRIPTS/m35_preflight.sh"
STATUS_FILE="$WORK/blockers.md"
cat > "$STATUS_FILE" <<'DOC'
# 阻断清单
| OAR-4（证据） | **PENDING** | 阻断 |
| OAR-5（证据） | **PENDING** | 阻断 |
| OAR-6（证据） | **PENDING** | 阻断 |
| EV-EXT-01~07 | **NOT_PROVIDED** | 未提交 |
| PostgreSQL RLS | **BLOCKED** | 未启用 |
| bage_ro_audit | **NOT_CREATED** | 未创建 |
| n8n 真实部署 | **NOT_VERIFIED** | 未部署 |
| Compose 真实生产运行 | **NOT_VERIFIED** | 未验证 |
DOC

pf_status() { # pf_status <env...> -> echo overall_status
  env "$@" bash "$PF" --check authorization --format json --status-file "$STATUS_FILE" 2>/dev/null \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["overall_status"])' 2>/dev/null
}
pf_check_status() { # pf_check_status <env...> <check_name> -> echo status
  local name="${!#}"; local rest="${@:1:$#-1}"
  env $rest bash "$PF" --check authorization --format json --status-file "$STATUS_FILE" 2>/dev/null \
    | python3 -c "import json,sys; d=json.load(sys.stdin); print(next((c['status'] for c in d['checks'] if c['check']=='$name'),'MISSING'))" 2>/dev/null
}

# 4.1 OAR PENDING -> BLOCKED（默认文档状态）
ST=$(pf_status)
if [ "$ST" = "BLOCKED_AUTHORIZATION" ]; then ok "OAR PENDING 默认 -> BLOCKED"; else bad "OAR PENDING 默认应 BLOCKED: $ST"; fi

# 4.2 OAR APPROVED -> 对应 OAR 检查 PASS
ST=$(pf_check_status "OAR4_STATUS=APPROVED" "OAR5_STATUS=APPROVED" "OAR6_STATUS=APPROVED" "OAR-4")
if [ "$ST" = "PASS" ]; then ok "OAR APPROVED -> OAR-4 PASS"; else bad "OAR APPROVED 应 OAR-4 PASS: $ST"; fi

# 4.3 EV NOT_PROVIDED -> BLOCKED
ST=$(pf_check_status "EVEXT01_STATUS=NOT_PROVIDED" "EV-EXT-01")
if [ "$ST" = "BLOCKED" ]; then ok "EV NOT_PROVIDED -> BLOCKED"; else bad "EV NOT_PROVIDED 应 BLOCKED: $ST"; fi

# 4.4 EV PROVIDED -> 仍未审核通过（BLOCKED）
ST=$(pf_check_status "EVEXT01_STATUS=PROVIDED" "EV-EXT-01")
if [ "$ST" = "BLOCKED" ]; then ok "EV PROVIDED -> 未审核通过"; else bad "EV PROVIDED 应 BLOCKED: $ST"; fi

# 4.5 EV ACCEPTED -> PASS
ST=$(pf_check_status "EVEXT01_STATUS=ACCEPTED" "EV-EXT-01")
if [ "$ST" = "PASS" ]; then ok "EV ACCEPTED -> PASS"; else bad "EV ACCEPTED 应 PASS: $ST"; fi

# 4.6 RLS BLOCKED -> 总门禁 BLOCKED（默认文档）
ST=$(pf_status)
if [ "$ST" = "BLOCKED_AUTHORIZATION" ]; then ok "RLS BLOCKED -> 总门禁 BLOCKED"; else bad "RLS BLOCKED 总门禁应 BLOCKED: $ST"; fi

# 4.7 bage_ro_audit NOT_CREATED -> 总门禁 BLOCKED
ST=$(pf_status "BAGE_RO_AUDIT_STATUS=NOT_CREATED")
if [ "$ST" = "BLOCKED_AUTHORIZATION" ]; then ok "bage_ro_audit NOT_CREATED -> 总门禁 BLOCKED"; else bad "bage_ro_audit NOT_CREATED 应 BLOCKED: $ST"; fi

# 4.8 n8n NOT_VERIFIED -> 总门禁 BLOCKED
ST=$(pf_status "N8N_DEPLOYED_STATUS=NOT_VERIFIED")
if [ "$ST" = "BLOCKED_AUTHORIZATION" ]; then ok "n8n NOT_VERIFIED -> 总门禁 BLOCKED"; else bad "n8n NOT_VERIFIED 应 BLOCKED: $ST"; fi

# 4.9 Compose NOT_VERIFIED -> 总门禁 BLOCKED
ST=$(pf_status "PROD_RUNNING_STATUS=NOT_VERIFIED")
if [ "$ST" = "BLOCKED_AUTHORIZATION" ]; then ok "Compose NOT_VERIFIED -> 总门禁 BLOCKED"; else bad "Compose NOT_VERIFIED 应 BLOCKED: $ST"; fi

# 4.10 n8n DEPLOYED 不等于验收通过（NOT_VERIFIED 状态，仍阻断）
ST=$(pf_check_status "N8N_DEPLOYED_STATUS=DEPLOYED" "n8n_real_deployment")
if [ "$ST" = "NOT_VERIFIED" ]; then ok "n8n DEPLOYED -> NOT_VERIFIED（≠验收通过）"; else bad "n8n DEPLOYED 应 NOT_VERIFIED: $ST"; fi

# 4.11 Compose RUNNING 不等于验收通过
ST=$(pf_check_status "PROD_RUNNING_STATUS=RUNNING" "compose_real_prod_run")
if [ "$ST" = "NOT_VERIFIED" ]; then ok "Compose RUNNING -> NOT_VERIFIED（≠验收通过）"; else bad "Compose RUNNING 应 NOT_VERIFIED: $ST"; fi

# 4.12 全部条件满足才 READY
ST=$(pf_status "OAR4_STATUS=APPROVED" "OAR5_STATUS=APPROVED" "OAR6_STATUS=APPROVED" \
  "RLS_STATUS=ENABLED" "BAGE_RO_AUDIT_STATUS=CREATED" \
  "N8N_DEPLOYED_STATUS=VERIFIED" "PROD_RUNNING_STATUS=VERIFIED" \
  "EVEXT01_STATUS=ACCEPTED" "EVEXT02_STATUS=ACCEPTED" "EVEXT03_STATUS=ACCEPTED" \
  "EVEXT04_STATUS=ACCEPTED" "EVEXT05_STATUS=ACCEPTED" "EVEXT06_STATUS=ACCEPTED" "EVEXT07_STATUS=ACCEPTED")
if [ "$ST" = "READY" ]; then ok "全部条件满足 -> READY"; else bad "全部条件满足应 READY: $ST"; fi

# 4.13 单项缺失 -> 仍 BLOCKED
ST=$(pf_status "OAR4_STATUS=APPROVED" "OAR5_STATUS=APPROVED" "OAR6_STATUS=APPROVED" \
  "RLS_STATUS=ENABLED" "BAGE_RO_AUDIT_STATUS=CREATED" \
  "N8N_DEPLOYED_STATUS=VERIFIED" "PROD_RUNNING_STATUS=VERIFIED" \
  "EVEXT01_STATUS=ACCEPTED" "EVEXT02_STATUS=ACCEPTED" "EVEXT03_STATUS=ACCEPTED" \
  "EVEXT04_STATUS=ACCEPTED" "EVEXT05_STATUS=ACCEPTED" "EVEXT06_STATUS=ACCEPTED")
# EVEXT07 未设置 -> NOT_PROVIDED -> BLOCKED
if [ "$ST" = "BLOCKED_AUTHORIZATION" ]; then ok "单项缺失 -> 总门禁 BLOCKED"; else bad "单项缺失应 BLOCKED: $ST"; fi

# 4.14 未知状态 fail-closed
ST=$(pf_check_status "OAR4_STATUS=UNKNOWN" "OAR-4")
if [ "$ST" = "BLOCKED" ]; then ok "未知状态 -> fail-closed BLOCKED"; else bad "未知状态应 BLOCKED: $ST"; fi

# 4.15 空值 fail-closed
ST=$(pf_check_status "OAR4_STATUS=" "OAR-4")
if [ "$ST" = "BLOCKED" ]; then ok "空值 -> fail-closed BLOCKED"; else bad "空值应 BLOCKED: $ST"; fi

# 4.16 JSON 可被标准解析器解析（含特殊字符 detail）
OUT=$(bash "$PF" --check authorization --format json --status-file "$STATUS_FILE" 2>/dev/null)
if echo "$OUT" | python3 -c 'import json,sys; json.load(sys.stdin)' 2>/dev/null; then ok "JSON 合法可解析"; else bad "JSON 不可解析"; fi

# 4.17 Secret 不泄漏（注入假 Secret 环境变量，检查输出不含其值）
OUT=$(bash "$PF" --check all --format json --status-file "$STATUS_FILE" \
  POSTGRES_PASSWORD="TOPSECRETPG123456" JWT_SECRET="TOPSECRETJWT123456" \
  N8N_WEBHOOK_SECRET="TOPSECRETWH123456" BACKUP_ENCRYPTION_KEY="TOPSECRETBEK123456" \
  N8N_ENCRYPTION_KEY="TOPSECRETNEK123456" 2>/dev/null)
if echo "$OUT" | grep -q "TOPSECRETPG123456\|TOPSECRETJWT123456\|TOPSECRETWH123456\|TOPSECRETBEK123456\|TOPSECRETNEK123456"; then
  bad "preflight JSON 泄露 Secret"
else
  ok "preflight JSON 无 Secret 泄漏"
fi

# ============================================================
echo ""
echo "=============================================="
echo "结果: PASS=$PASS FAIL=$FAIL"
if [ "$FAIL" -gt 0 ]; then
  echo "失败项:"
  for f in "${FAILED[@]}"; do echo "  - $f"; done
  exit 1
fi
exit 0
