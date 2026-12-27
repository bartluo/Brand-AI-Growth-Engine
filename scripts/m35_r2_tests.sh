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
echo "=== 2b) m35_backup_storage.sh 恢复持久性（R3 WP-01，独立子进程）==="
# 默认恢复目录必须在脚本退出后仍存在；临时解密文件不残留；失败清理不完整恢复目录。
RR="$WORK/restore_root"; mkdir -p "$RR"
# 2b.1 加密归档默认恢复：脚本退出后目录仍存在 + 文件数正确 + 内容一致
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$KEY" BACKUP_DIR="$BK" RESTORE_ROOT="$RR" bash "$BS" restore --file "$ENC_FILE" 2>&1)
if [ $? -eq 0 ]; then
  RDIR=$(echo "$OUT" | grep '^STORAGE_RESTORE_DIR=' | cut -d= -f2)
  if [ -n "$RDIR" ] && [ -d "$RDIR" ]; then ok "加密默认恢复：退出后目录仍存在"; else bad "加密默认恢复目录不存在"; fi
  NF=$(find "$RDIR" -type f 2>/dev/null | wc -l)
  check "加密恢复文件数=2" "$NF" "2"
  CA=$(cat "$(find "$RDIR" -type f -name 'a.txt' 2>/dev/null | head -1)" 2>/dev/null)
  check "加密恢复 a.txt 内容" "$CA" "hello"
  # 临时解密文件不残留（恢复目录内无 tar）
  TL=$(find "$RDIR" -type f \( -name '*.tar.gz' -o -name '*.tar' \) 2>/dev/null | wc -l)
  check "恢复目录无临时 tar 残留" "$TL" "0"
else
  bad "加密默认恢复失败: $OUT"
fi

# 2b.2 明文归档默认恢复：脚本退出后目录仍存在
PLAIN_FILE2=$(APP_ENV=dev UPLOAD_DIR="$SRC" BACKUP_DIR="$BK" RESTORE_ROOT="$RR" bash "$BS" backup --src "$SRC" --out "$BK/plain2" 2>&1 | grep '^STORAGE_BACKUP_FILE=' | cut -d= -f2)
OUT=$(APP_ENV=dev BACKUP_DIR="$BK" RESTORE_ROOT="$RR" bash "$BS" restore --file "$PLAIN_FILE2" 2>&1)
if [ $? -eq 0 ]; then
  RDIR2=$(echo "$OUT" | grep '^STORAGE_RESTORE_DIR=' | cut -d= -f2)
  if [ -n "$RDIR2" ] && [ -d "$RDIR2" ]; then ok "明文默认恢复：退出后目录仍存在"; else bad "明文默认恢复目录不存在"; fi
else
  bad "明文默认恢复失败: $OUT"
fi

# 2b.3 恢复中途失败不留下不完整恢复目录（恶意路径归档）
MAL2="$WORK/mal2.tar.gz"; rm -f "$MAL2"
python3 -c 'import tarfile,io
with tarfile.open("'"$MAL2"'","w:gz") as tf:
    info=tarfile.TarInfo("../evil.txt"); d=b"evil"; info.size=len(d); tf.addfile(info, io.BytesIO(d))' 2>/dev/null
KEY="$KEY" openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:KEY -in "$MAL2" -out "$MAL2.enc" 2>/dev/null
printf '%s  %s\n' "$(sha256sum "$MAL2.enc" | awk '{print $1}')" "$MAL2.enc" > "$MAL2.enc.sha256"
BEFORE=$(ls -d "$RR"/restore_* 2>/dev/null | wc -l)
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$KEY" BACKUP_DIR="$BK" RESTORE_ROOT="$RR" bash "$BS" restore --file "$MAL2.enc" 2>&1); RC=$?
AFTER=$(ls -d "$RR"/restore_* 2>/dev/null | wc -l)
if [ $RC -ne 0 ] && [ "$AFTER" -eq "$BEFORE" ]; then ok "恢复失败不残留不完整恢复目录"; else bad "恢复失败残留目录 rc=$RC before=$BEFORE after=$AFTER"; fi

# 2b.4 显式 --target-dir 恢复后数据仍存在
TGT="$WORK/tgt1"; rm -rf "$TGT"
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$KEY" BACKUP_DIR="$BK" RESTORE_ROOT="$RR" bash "$BS" restore --file "$ENC_FILE" --target-dir "$TGT" 2>&1)
if [ $? -eq 0 ] && [ -d "$TGT" ] && [ "$(find "$TGT" -type f | wc -l)" -eq 2 ]; then ok "--target-dir 恢复数据存在"; else bad "--target-dir 恢复失败"; fi

# 2b.5 非空目录未 --overwrite 拒绝覆盖
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$KEY" BACKUP_DIR="$BK" RESTORE_ROOT="$RR" bash "$BS" restore --file "$ENC_FILE" --target-dir "$TGT" 2>&1)
if [ $? -ne 0 ]; then ok "非空目录未 --overwrite 拒绝覆盖"; else bad "非空目录应拒绝覆盖"; fi

# 2b.6 --overwrite 允许覆盖
OUT=$(APP_ENV=dev BACKUP_ENCRYPTION_KEY="$KEY" BACKUP_DIR="$BK" RESTORE_ROOT="$RR" bash "$BS" restore --file "$ENC_FILE" --target-dir "$TGT" --overwrite 2>&1)
if [ $? -eq 0 ] && [ "$(find "$TGT" -type f | wc -l)" -eq 2 ]; then ok "--overwrite 允许覆盖"; else bad "--overwrite 覆盖失败"; fi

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

# 4.2 R3：只有 env APPROVED，无审批证据 -> BLOCKED（env 不构成批准证明，须签名证据）
ST=$(pf_check_status "OAR4_STATUS=APPROVED" "OAR5_STATUS=APPROVED" "OAR6_STATUS=APPROVED" "OAR-4")
if [ "$ST" = "BLOCKED" ]; then ok "env APPROVED 无证据 -> OAR-4 BLOCKED"; else bad "env APPROVED 无证据应 BLOCKED: $ST"; fi

# 4.3 EV NOT_PROVIDED -> BLOCKED
ST=$(pf_check_status "EVEXT01_STATUS=NOT_PROVIDED" "EV-EXT-01")
if [ "$ST" = "BLOCKED" ]; then ok "EV NOT_PROVIDED -> BLOCKED"; else bad "EV NOT_PROVIDED 应 BLOCKED: $ST"; fi

# 4.4 EV PROVIDED -> 仍未审核通过（BLOCKED）
ST=$(pf_check_status "EVEXT01_STATUS=PROVIDED" "EV-EXT-01")
if [ "$ST" = "BLOCKED" ]; then ok "EV PROVIDED -> 未审核通过"; else bad "EV PROVIDED 应 BLOCKED: $ST"; fi

# 4.5 R3：只有 env ACCEPTED，无审核证据 -> BLOCKED（env 不构成审核接受证明）
ST=$(pf_check_status "EVEXT01_STATUS=ACCEPTED" "EV-EXT-01")
if [ "$ST" = "BLOCKED" ]; then ok "env ACCEPTED 无证据 -> EV-EXT-01 BLOCKED"; else bad "env ACCEPTED 无证据应 BLOCKED: $ST"; fi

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

# 4.12 R3：即使 env 全 APPROVED + 技术状态满足，无签名证据 -> 仍 BLOCKED（授权须可验证证据）
ST=$(pf_status "OAR4_STATUS=APPROVED" "OAR5_STATUS=APPROVED" "OAR6_STATUS=APPROVED" \
  "RLS_STATUS=ENABLED" "BAGE_RO_AUDIT_STATUS=CREATED" \
  "N8N_DEPLOYED_STATUS=VERIFIED" "PROD_RUNNING_STATUS=VERIFIED" \
  "EVEXT01_STATUS=ACCEPTED" "EVEXT02_STATUS=ACCEPTED" "EVEXT03_STATUS=ACCEPTED" \
  "EVEXT04_STATUS=ACCEPTED" "EVEXT05_STATUS=ACCEPTED" "EVEXT06_STATUS=ACCEPTED" "EVEXT07_STATUS=ACCEPTED")
if [ "$ST" = "BLOCKED_AUTHORIZATION" ]; then ok "env 全 APPROVED 无证据 -> 仍 BLOCKED"; else bad "env 全 APPROVED 无证据应 BLOCKED: $ST"; fi

# 4.13 R3：单项缺失（EVEXT07 未设置）且无签名证据 -> 总门禁 BLOCKED
ST=$(pf_status "OAR4_STATUS=APPROVED" "OAR5_STATUS=APPROVED" "OAR6_STATUS=APPROVED" \
  "RLS_STATUS=ENABLED" "BAGE_RO_AUDIT_STATUS=CREATED" \
  "N8N_DEPLOYED_STATUS=VERIFIED" "PROD_RUNNING_STATUS=VERIFIED" \
  "EVEXT01_STATUS=ACCEPTED" "EVEXT02_STATUS=ACCEPTED" "EVEXT03_STATUS=ACCEPTED" \
  "EVEXT04_STATUS=ACCEPTED" "EVEXT05_STATUS=ACCEPTED" "EVEXT06_STATUS=ACCEPTED")
# 无签名证据，即使多数 env APPROVED，仍因授权未验证而 BLOCKED
if [ "$ST" = "BLOCKED_AUTHORIZATION" ]; then ok "单项缺失+无证据 -> 总门禁 BLOCKED"; else bad "单项缺失应 BLOCKED: $ST"; fi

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
echo "=== 4b) m35_preflight.sh 授权证据真实性（R3 WP-02，临时测试密钥）==="
# 临时测试密钥/记录只存在于测试目录，测试结束清理；绝不作为生产信任根。
EVD="$WORK/evd"; KEYDIR="$WORK/keys"; mkdir -p "$EVD" "$KEYDIR"
openssl genpkey -algorithm ed25519 -out "$KEYDIR/priv.pem" 2>/dev/null
openssl pkey -in "$KEYDIR/priv.pem" -pubout -out "$KEYDIR/pub.pem" 2>/dev/null
openssl genpkey -algorithm ed25519 -out "$KEYDIR/priv2.pem" 2>/dev/null
openssl pkey -in "$KEYDIR/priv2.pem" -pubout -out "$KEYDIR/pub2.pem" 2>/dev/null
PUBK="$KEYDIR/pub.pem"

# R4：默认时间动态——approved_at/accepted_at 取过去（1h 前），expires_at 取未来（+1y），
# 确保非未来且 expires 晚于 at；支持自定义时间/scope 用于边界测试。
NOW_PAST=$(date -u -d '1 hour ago' +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -v-1H +%Y-%m-%dT%H:%M:%SZ)
NOW_FUT=$(date -u -d '+1 year' +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -v+1y +%Y-%m-%dT%H:%M:%SZ)
sign_rec() { # <record> <priv> -> <record>.sig (base64)
  local rec="$1" priv="$2" norm; norm="$(mktemp)"
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps(d,sort_keys=True,separators=(",",":")),end="")' "$rec" > "$norm" 2>/dev/null || { rm -f "$norm"; return 1; }
  openssl pkeyutl -sign -rawin -inkey "$priv" -in "$norm" -out "$norm.sig" 2>/dev/null || { rm -f "$norm" "$norm.sig"; return 1; }
  openssl base64 -A -in "$norm.sig" -out "$rec.sig" 2>/dev/null
  rm -f "$norm" "$norm.sig"
}
mk_oar() { # <dir> <oar_id> [approver] [ref] [expires] [approved_at] [scope]
  local dir="$1" oid="$2" ap="${3:-OPS-负责人}" rf="${4:-docs/ops/evidence/EV-EXT-01.md}" ex="${5:-$NOW_FUT}" at="${6:-$NOW_PAST}" sc="${7-production-deployment}"
  mkdir -p "$dir"
  python3 -c 'import json,sys
d={"type":"OAR_APPROVAL","oar_id":sys.argv[1],"decision":"APPROVED"}
if sys.argv[2]!="__NONE__": d["approver"]=sys.argv[2]
if sys.argv[3]!="__NONE__": d["evidence_ref"]=sys.argv[3]
d["approved_at"]=sys.argv[4]
if sys.argv[5]!="__NONE__": d["expires_at"]=sys.argv[5]
if sys.argv[6]!="__NONE__": d["scope"]=sys.argv[6]
open(sys.argv[7],"w").write(json.dumps(d,ensure_ascii=False))' "$oid" "$ap" "$rf" "$at" "$ex" "$sc" "$dir/$oid.json"
}
mk_ev() { # <dir> <ev_id> [reviewer] [ref] [expires] [accepted_at] [scope]
  local dir="$1" eid="$2" rv="${3:-SO}" rf="${4:-docs/ops/evidence/$2.md}" ex="${5:-$NOW_FUT}" at="${6:-$NOW_PAST}" sc="${7-production-deployment}"
  mkdir -p "$dir"
  python3 -c 'import json,sys
d={"type":"EVIDENCE_ACCEPTANCE","ev_id":sys.argv[1],"decision":"ACCEPTED"}
if sys.argv[2]!="__NONE__": d["reviewer"]=sys.argv[2]
if sys.argv[3]!="__NONE__": d["evidence_ref"]=sys.argv[3]
d["accepted_at"]=sys.argv[4]
if sys.argv[5]!="__NONE__": d["expires_at"]=sys.argv[5]
if sys.argv[6]!="__NONE__": d["scope"]=sys.argv[6]
open(sys.argv[7],"w").write(json.dumps(d,ensure_ascii=False))' "$eid" "$rv" "$rf" "$at" "$ex" "$sc" "$dir/$eid.json"
}
# pf2：传证据目录 + 受信任公钥
pf2_overall() { # pf2_overall <env...> <evidence_dir> <pubkey> -> overall_status
  local evd="${@: -2:1}" pub="${@: -1}"; local rest="${@:1:$#-2}"
  env $rest bash "$PF" --check authorization --format json --status-file "$STATUS_FILE" \
    --evidence-dir "$evd" --trusted-pubkey-file "$pub" 2>/dev/null \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["overall_status"])' 2>/dev/null
}
pf2_check() { # pf2_check <env...> <evidence_dir> <pubkey> <check_name> -> status
  local name="${!#}"; local pub="${@: -2:1}" evd="${@: -3:1}"; local rest="${@:1:$#-3}"
  env $rest bash "$PF" --check authorization --format json --status-file "$STATUS_FILE" \
    --evidence-dir "$evd" --trusted-pubkey-file "$pub" 2>/dev/null \
    | python3 -c "import json,sys; d=json.load(sys.stdin); print(next((c['status'] for c in d['checks'] if c['check']=='$name'),'MISSING'))" 2>/dev/null
}

# 完整有效证据集
for o in OAR-4 OAR-5 OAR-6; do mk_oar "$EVD" "$o"; sign_rec "$EVD/$o.json" "$KEYDIR/priv.pem"; done
for e in EV-EXT-01 EV-EXT-02 EV-EXT-03 EV-EXT-04 EV-EXT-05 EV-EXT-06 EV-EXT-07; do mk_ev "$EVD" "$e"; sign_rec "$EVD/$e.json" "$KEYDIR/priv.pem"; done

# 4b.1 只有 env APPROVED，无审批证据 -> BLOCKED
ST=$(pf2_check "OAR4_STATUS=APPROVED" "$WORK/empty" "$PUBK" "OAR-4")
[ "$ST" = "BLOCKED" ] && ok "env APPROVED 无证据 -> BLOCKED" || bad "env APPROVED 无证据应 BLOCKED: $ST"
# 4b.2 只有 env ACCEPTED，无审核证据 -> BLOCKED
ST=$(pf2_check "EVEXT01_STATUS=ACCEPTED" "$WORK/empty" "$PUBK" "EV-EXT-01")
[ "$ST" = "BLOCKED" ] && ok "env ACCEPTED 无证据 -> BLOCKED" || bad "env ACCEPTED 无证据应 BLOCKED: $ST"
# 4b.3 缺审批人 -> BLOCKED
D="$WORK/noap"; mkdir -p "$D"; mk_oar "$D" OAR-4 "__NONE__"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "缺审批人 -> BLOCKED" || bad "缺审批人应 BLOCKED: $ST"
# 4b.4 缺证据引用 -> BLOCKED
D="$WORK/noref"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "__NONE__"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "缺证据引用 -> BLOCKED" || bad "缺证据引用应 BLOCKED: $ST"
# 4b.5 签名无效 -> BLOCKED
D="$WORK/badsig"; mkdir -p "$D"; mk_oar "$D" OAR-4; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"; printf 'AAAA' > "$D/OAR-4.json.sig"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "签名无效 -> BLOCKED" || bad "签名无效应 BLOCKED: $ST"
# 4b.6 非受信任公钥签名 -> BLOCKED
D="$WORK/wrong"; mkdir -p "$D"; mk_oar "$D" OAR-4; sign_rec "$D/OAR-4.json" "$KEYDIR/priv2.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "非受信任公钥签名 -> BLOCKED" || bad "非受信任公钥签名应 BLOCKED: $ST"
# 4b.7 过期审批记录 -> BLOCKED
D="$WORK/exp"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "docs/ops/evidence/EV-EXT-01.md" "2020-01-01T00:00:00Z"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "过期审批记录 -> BLOCKED" || bad "过期应 BLOCKED: $ST"
# 4b.8 有效测试签名 + 可信公钥 + 完整记录 -> OAR PASS
ST=$(pf2_check "" "$EVD" "$PUBK" "OAR-4"); [ "$ST" = "PASS" ] && ok "OAR-4 有效证据 -> PASS" || bad "OAR-4 有效证据应 PASS: $ST"
# 4b.9 EV 有效签名 + 完整审核记录 -> PASS
ST=$(pf2_check "" "$EVD" "$PUBK" "EV-EXT-01"); [ "$ST" = "PASS" ] && ok "EV-EXT-01 有效证据 -> PASS" || bad "EV-EXT-01 有效证据应 PASS: $ST"
# 4b.10 任一 OAR 未通过 -> 总门禁 BLOCKED
D="$WORK/oarpart"; mkdir -p "$D"; mk_oar "$D" OAR-4; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"; mk_oar "$D" OAR-6; sign_rec "$D/OAR-6.json" "$KEYDIR/priv.pem"
ST=$(pf2_overall "" "$D" "$PUBK"); [ "$ST" = "BLOCKED_AUTHORIZATION" ] && ok "任一 OAR 未通过 -> 总门禁 BLOCKED" || bad "任一 OAR 未通过应 BLOCKED: $ST"
# 4b.11 任一 EV 未通过 -> 总门禁 BLOCKED
D="$WORK/evpart"; mkdir -p "$D"
for o in OAR-4 OAR-5 OAR-6; do mk_oar "$D" "$o"; sign_rec "$D/$o.json" "$KEYDIR/priv.pem"; done
for e in EV-EXT-01 EV-EXT-02 EV-EXT-03 EV-EXT-04 EV-EXT-05 EV-EXT-06; do mk_ev "$D" "$e"; sign_rec "$D/$e.json" "$KEYDIR/priv.pem"; done
ST=$(pf2_overall "" "$D" "$PUBK"); [ "$ST" = "BLOCKED_AUTHORIZATION" ] && ok "任一 EV 未通过 -> 总门禁 BLOCKED" || bad "任一 EV 未通过应 BLOCKED: $ST"
# 4b.12 全部 OAR+EV+技术状态满足 -> READY；技术状态缺失仍 BLOCKED
ALL=$(pf2_overall "RLS_STATUS=ENABLED" "BAGE_RO_AUDIT_STATUS=CREATED" "N8N_DEPLOYED_STATUS=VERIFIED" "PROD_RUNNING_STATUS=VERIFIED" "$EVD" "$PUBK")
[ "$ALL" = "READY" ] && ok "全部满足 -> READY" || bad "全部满足应 READY: $ALL"
MISS=$(pf2_overall "" "$EVD" "$PUBK"); [ "$MISS" = "BLOCKED_AUTHORIZATION" ] && ok "技术状态缺失 -> 仍 BLOCKED" || bad "技术状态缺失应 BLOCKED: $MISS"
# 4b.13 无受信任公钥 -> fail-closed BLOCKED（即使有记录）
ST=$(env OAR4_STATUS=APPROVED bash "$PF" --check authorization --format json --status-file "$STATUS_FILE" \
  --evidence-dir "$EVD" 2>/dev/null \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); print(next((c["status"] for c in d["checks"] if c["check"]=="OAR-4"),"MISSING"))' 2>/dev/null)
[ "$ST" = "BLOCKED" ] && ok "无受信任公钥 -> BLOCKED" || bad "无受信任公钥应 BLOCKED: $ST"
# 4b.14 JSON 合法且不泄露 Secret/密钥
OUT=$(env RLS_STATUS=ENABLED BAGE_RO_AUDIT_STATUS=CREATED N8N_DEPLOYED_STATUS=VERIFIED PROD_RUNNING_STATUS=VERIFIED \
  bash "$PF" --check authorization --format json --status-file "$STATUS_FILE" \
  --evidence-dir "$EVD" --trusted-pubkey-file "$PUBK" 2>/dev/null)
echo "$OUT" | python3 -c 'import json,sys; json.load(sys.stdin)' 2>/dev/null && ok "授权 JSON 合法可解析" || bad "授权 JSON 不可解析"
if echo "$OUT" | grep -q "PRIVATE KEY\|PUBLIC KEY\|priv.pem\|BEGIN"; then bad "授权 JSON 泄露密钥材料"; else ok "授权 JSON 不泄露密钥材料"; fi

# ============================================================
echo "=== 4c) m35_preflight.sh 授权范围(scope) 与 时间校验（R4 WP-01/02，临时测试密钥）==="
# 复用 KEYDIR 测试密钥（pub.pem=PUBK，priv.pem），独立证据目录 EVD4；测试结束清理。
EVD4="$WORK/evd4"; rm -rf "$EVD4"; mkdir -p "$EVD4"

# ---- scope 测试 ----
# OAR 缺失 scope -> BLOCKED
D="$EVD4/no_scope_oar"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$NOW_PAST" "__NONE__"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "OAR 缺失 scope -> BLOCKED" || bad "OAR 缺失 scope 应 BLOCKED: $ST"
# OAR 空 scope -> BLOCKED
D="$EVD4/empty_scope_oar"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$NOW_PAST" ""; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "OAR 空 scope -> BLOCKED" || bad "OAR 空 scope 应 BLOCKED: $ST"
# OAR 错误 scope -> BLOCKED
D="$EVD4/bad_scope_oar"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$NOW_PAST" "staging-deploy"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "OAR 错误 scope -> BLOCKED" || bad "OAR 错误 scope 应 BLOCKED: $ST"
# EV 缺失 scope -> BLOCKED
D="$EVD4/no_scope_ev"; mkdir -p "$D"; mk_ev "$D" EV-EXT-01 "SO" "ref" "$NOW_FUT" "$NOW_PAST" "__NONE__"; sign_rec "$D/EV-EXT-01.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "EV-EXT-01"); [ "$ST" = "BLOCKED" ] && ok "EV 缺失 scope -> BLOCKED" || bad "EV 缺失 scope 应 BLOCKED: $ST"
# EV 错误 scope -> BLOCKED
D="$EVD4/bad_scope_ev"; mkdir -p "$D"; mk_ev "$D" EV-EXT-01 "SO" "ref" "$NOW_FUT" "$NOW_PAST" "dev-deploy"; sign_rec "$D/EV-EXT-01.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "EV-EXT-01"); [ "$ST" = "BLOCKED" ] && ok "EV 错误 scope -> BLOCKED" || bad "EV 错误 scope 应 BLOCKED: $ST"
# 正确 scope + 有效签名 -> PASS
D="$EVD4/good_scope"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$NOW_PAST" "production-deployment"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "PASS" ] && ok "正确 scope + 有效签名 -> PASS" || bad "正确 scope 应 PASS: $ST"
# 修改已签名记录的 scope（不重签）-> 签名验证失败
D="$EVD4/tamper_scope"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$NOW_PAST" "production-deployment"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
python3 -c 'import json; p="'$D'/OAR-4.json"; d=json.load(open(p)); d["scope"]="tampered"; json.dump(d,open(p,"w"),ensure_ascii=False)'
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "修改已签名 scope -> 签名验证失败(BLOCKED)" || bad "修改 scope 应 BLOCKED: $ST"

# ---- 时间测试 ----
# 审批时间无时区 -> BLOCKED
D="$EVD4/no_tz_oar"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "2026-12-27T12:00:00"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "审批时间无时区 -> BLOCKED" || bad "审批时间无时区应 BLOCKED: $ST"
# 审核时间无时区 -> BLOCKED
D="$EVD4/no_tz_ev"; mkdir -p "$D"; mk_ev "$D" EV-EXT-01 "SO" "ref" "$NOW_FUT" "2026-12-27T12:00:00"; sign_rec "$D/EV-EXT-01.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "EV-EXT-01"); [ "$ST" = "BLOCKED" ] && ok "审核时间无时区 -> BLOCKED" || bad "审核时间无时区应 BLOCKED: $ST"
# 未来审批时间 -> BLOCKED
FUT_TS=$(date -u -d '+1 day' +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -v+1d +%Y-%m-%dT%H:%M:%SZ)
D="$EVD4/fut_oar"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$FUT_TS"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "未来审批时间 -> BLOCKED" || bad "未来审批时间应 BLOCKED: $ST"
# 未来审核时间 -> BLOCKED
D="$EVD4/fut_ev"; mkdir -p "$D"; mk_ev "$D" EV-EXT-01 "SO" "ref" "$NOW_FUT" "$FUT_TS"; sign_rec "$D/EV-EXT-01.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "EV-EXT-01"); [ "$ST" = "BLOCKED" ] && ok "未来审核时间 -> BLOCKED" || bad "未来审核时间应 BLOCKED: $ST"
# expires_at 格式错误 -> BLOCKED
D="$EVD4/bad_exp_oar"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "not-a-date" "$NOW_PAST"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "expires_at 格式错误 -> BLOCKED" || bad "expires_at 格式错误应 BLOCKED: $ST"
# expires_at 早于审批时间 -> BLOCKED
D="$EVD4/exp_early_oar"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "2025-01-01T00:00:00Z" "$NOW_PAST"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "expires_at 早于审批时间 -> BLOCKED" || bad "expires_at 早于审批时间应 BLOCKED: $ST"
# expires_at 早于审核时间 -> BLOCKED
D="$EVD4/exp_early_ev"; mkdir -p "$D"; mk_ev "$D" EV-EXT-01 "SO" "ref" "2025-01-01T00:00:00Z" "$NOW_PAST"; sign_rec "$D/EV-EXT-01.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "EV-EXT-01"); [ "$ST" = "BLOCKED" ] && ok "expires_at 早于审核时间 -> BLOCKED" || bad "expires_at 早于审核时间应 BLOCKED: $ST"
# 已过期记录 -> BLOCKED（at 过去 + expires 也过去）
D="$EVD4/expired_now"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "2020-01-01T00:00:00Z" "2021-01-01T00:00:00Z"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "已过期记录 -> BLOCKED" || bad "已过期应 BLOCKED: $ST"
# 正常有效时间 -> PASS（at 过去 + expires 未来）
D="$EVD4/valid_time"; mkdir -p "$D"; mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$NOW_PAST"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "PASS" ] && ok "正常有效时间 -> PASS" || bad "正常有效时间应 PASS: $ST"

# ---- 总门禁测试 ----
# 任一记录 scope 错误（签名仍有效）-> 总门禁 BLOCKED
D="$EVD4/gate_scope"; mkdir -p "$D"
for o in OAR-4 OAR-5 OAR-6; do mk_oar "$D" "$o" "OPS" "ref" "$NOW_FUT" "$NOW_PAST" "production-deployment"; sign_rec "$D/$o.json" "$KEYDIR/priv.pem"; done
for e in EV-EXT-01 EV-EXT-02 EV-EXT-03 EV-EXT-04 EV-EXT-05 EV-EXT-06 EV-EXT-07; do mk_ev "$D" "$e" "SO" "ref" "$NOW_FUT" "$NOW_PAST" "production-deployment"; sign_rec "$D/$e.json" "$KEYDIR/priv.pem"; done
python3 -c 'import json; p="'$D'/OAR-5.json"; d=json.load(open(p)); d["scope"]="staging"; json.dump(d,open(p,"w"),ensure_ascii=False)'
sign_rec "$D/OAR-5.json" "$KEYDIR/priv.pem"
ST=$(pf2_overall "" "$D" "$PUBK"); [ "$ST" = "BLOCKED_AUTHORIZATION" ] && ok "scope 错误(签名仍有效) -> 总门禁 BLOCKED" || bad "scope 错误总门禁应 BLOCKED: $ST"
# 任一记录时间无效（未来审核，签名仍有效）-> 总门禁 BLOCKED
D="$EVD4/gate_time"; mkdir -p "$D"
for o in OAR-4 OAR-5 OAR-6; do mk_oar "$D" "$o" "OPS" "ref" "$NOW_FUT" "$NOW_PAST" "production-deployment"; sign_rec "$D/$o.json" "$KEYDIR/priv.pem"; done
for e in EV-EXT-01 EV-EXT-02 EV-EXT-03 EV-EXT-04 EV-EXT-05 EV-EXT-06 EV-EXT-07; do mk_ev "$D" "$e" "SO" "ref" "$NOW_FUT" "$NOW_PAST" "production-deployment"; sign_rec "$D/$e.json" "$KEYDIR/priv.pem"; done
python3 -c 'import json; p="'$D'/EV-EXT-03.json"; d=json.load(open(p)); d["accepted_at"]="2030-01-01T00:00:00Z"; json.dump(d,open(p,"w"),ensure_ascii=False)'
sign_rec "$D/EV-EXT-03.json" "$KEYDIR/priv.pem"
ST=$(pf2_overall "" "$D" "$PUBK"); [ "$ST" = "BLOCKED_AUTHORIZATION" ] && ok "时间无效(签名仍有效) -> 总门禁 BLOCKED" || bad "时间无效总门禁应 BLOCKED: $ST"
# 全部有效（scope+时间+签名）+ 技术状态满足 -> READY
D="$EVD4/gate_ok"; mkdir -p "$D"
for o in OAR-4 OAR-5 OAR-6; do mk_oar "$D" "$o" "OPS" "ref" "$NOW_FUT" "$NOW_PAST" "production-deployment"; sign_rec "$D/$o.json" "$KEYDIR/priv.pem"; done
for e in EV-EXT-01 EV-EXT-02 EV-EXT-03 EV-EXT-04 EV-EXT-05 EV-EXT-06 EV-EXT-07; do mk_ev "$D" "$e" "SO" "ref" "$NOW_FUT" "$NOW_PAST" "production-deployment"; sign_rec "$D/$e.json" "$KEYDIR/priv.pem"; done
ALL=$(pf2_overall "RLS_STATUS=ENABLED" "BAGE_RO_AUDIT_STATUS=CREATED" "N8N_DEPLOYED_STATUS=VERIFIED" "PROD_RUNNING_STATUS=VERIFIED" "$D" "$PUBK")
[ "$ALL" = "READY" ] && ok "全部有效 + 技术满足 -> READY" || bad "全部有效应 READY: $ALL"
rm -rf "$EVD4"

# ============================================================
echo "=== 4d) m35_preflight.sh 严格 ISO 8601 时间格式（R5 WP-01/02，临时测试密钥）==="
EVD5="$WORK/evd5"; rm -rf "$EVD5"; mkdir -p "$EVD5"
# 生成"过去/未来瞬间"以指定时区偏移表示的严格 ISO 8601 字符串（微秒清零，h=0 输出 Z，否则 ±HH:MM）
# <tz_hours> -> e.g. 0->...Z, 8->...+08:00, -5->...-05:00
gen_past_tz() {
  python3 -c 'import sys
from datetime import datetime, timezone, timedelta
h=int(sys.argv[1])
dt=(datetime.now(timezone.utc)-timedelta(hours=1)).astimezone(timezone(timedelta(hours=h))).replace(microsecond=0)
print(dt.strftime("%Y-%m-%dT%H:%M:%SZ") if h==0 else dt.isoformat())' "$1" 2>/dev/null
}
gen_fut_tz() {
  python3 -c 'import sys
from datetime import datetime, timezone, timedelta
h=int(sys.argv[1])
dt=(datetime.now(timezone.utc)+timedelta(hours=1)).astimezone(timezone(timedelta(hours=h))).replace(microsecond=0)
print(dt.strftime("%Y-%m-%dT%H:%M:%SZ") if h==0 else dt.isoformat())' "$1" 2>/dev/null
}

# ---- 非法时间反例（OAR）----
for bad in "Dec 27 2026 12:00:00 +00:00" "December 27, 2026 12:00:00 UTC" "tomorrow +00:00" "2026-12-27" "2026-12-27 12:00:00Z" "2026-13-27T12:00:00Z" "2026-02-30T12:00:00Z" "2026-12-27T25:00:00Z" "2026-12-27T12:60:00Z" "2026-12-27T12:00:00+25:00"; do
  D="$EVD5/oar_bad"; rm -rf "$D"; mkdir -p "$D"
  mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$bad" "production-deployment"
  sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
  ST=$(pf2_check "" "$D" "$PUBK" "OAR-4")
  [ "$ST" = "BLOCKED" ] && ok "OAR 反例 [$bad] -> BLOCKED" || bad "OAR 反例 [$bad] 应 BLOCKED: $ST"
done

# ---- 非法时间反例（EV，代表性）----
for bad in "Dec 27 2026 12:00:00 +00:00" "2026-12-27" "2026-13-27T12:00:00Z"; do
  D="$EVD5/ev_bad"; rm -rf "$D"; mkdir -p "$D"
  mk_ev "$D" EV-EXT-01 "SO" "ref" "$NOW_FUT" "$bad" "production-deployment"
  sign_rec "$D/EV-EXT-01.json" "$KEYDIR/priv.pem"
  ST=$(pf2_check "" "$D" "$PUBK" "EV-EXT-01")
  [ "$ST" = "BLOCKED" ] && ok "EV 反例 [$bad] -> BLOCKED" || bad "EV 反例 [$bad] 应 BLOCKED: $ST"
done

# ---- 合法时间（OAR）----
PAST_Z=$(gen_past_tz 0); PAST_P8=$(gen_past_tz 8); PAST_M5=$(gen_past_tz -5)
FUT_Z=$(gen_fut_tz 0); FUT_P8=$(gen_fut_tz 8)
# 合法 UTC（过去瞬间，Z）-> PASS
D="$EVD5/ok_z"; rm -rf "$D"; mkdir -p "$D"
mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$PAST_Z" "production-deployment"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "PASS" ] && ok "合法 UTC(Z) 过去 -> PASS" || bad "合法 UTC(Z) 应 PASS: $ST"
# 合法 +08:00（同一过去瞬间）-> PASS（证明偏移按 UTC 正确比较，而非当成另一瞬间）
D="$EVD5/ok_p8"; rm -rf "$D"; mkdir -p "$D"
mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$PAST_P8" "production-deployment"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "PASS" ] && ok "合法 +08:00 过去 -> PASS (UTC 正确比较)" || bad "合法 +08:00 应 PASS: $ST"
# 合法 -05:00（同一过去瞬间）-> PASS
D="$EVD5/ok_m5"; rm -rf "$D"; mkdir -p "$D"
mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$PAST_M5" "production-deployment"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "PASS" ] && ok "合法 -05:00 过去 -> PASS (UTC 正确比较)" || bad "合法 -05:00 应 PASS: $ST"
# 合法 UTC 未来瞬间 -> BLOCKED（未来拒绝）
D="$EVD5/fut_z"; rm -rf "$D"; mkdir -p "$D"
mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$FUT_Z" "production-deployment"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "合法 UTC 未来 -> BLOCKED" || bad "合法 UTC 未来应 BLOCKED: $ST"
# 合法 +08:00 未来瞬间 -> BLOCKED（偏移正确解析为未来 UTC）
D="$EVD5/fut_p8"; rm -rf "$D"; mkdir -p "$D"
mk_oar "$D" OAR-4 "OPS" "ref" "$NOW_FUT" "$FUT_P8" "production-deployment"; sign_rec "$D/OAR-4.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "OAR-4"); [ "$ST" = "BLOCKED" ] && ok "合法 +08:00 未来 -> BLOCKED" || bad "合法 +08:00 未来应 BLOCKED: $ST"

# ---- 合法时间（EV 代表性）----
D="$EVD5/ev_ok"; rm -rf "$D"; mkdir -p "$D"
mk_ev "$D" EV-EXT-01 "SO" "ref" "$NOW_FUT" "$PAST_P8" "production-deployment"; sign_rec "$D/EV-EXT-01.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "EV-EXT-01"); [ "$ST" = "PASS" ] && ok "EV 合法 +08:00 过去 -> PASS" || bad "EV 合法 +08:00 应 PASS: $ST"
D="$EVD5/ev_fut"; rm -rf "$D"; mkdir -p "$D"
mk_ev "$D" EV-EXT-01 "SO" "ref" "$NOW_FUT" "$FUT_Z" "production-deployment"; sign_rec "$D/EV-EXT-01.json" "$KEYDIR/priv.pem"
ST=$(pf2_check "" "$D" "$PUBK" "EV-EXT-01"); [ "$ST" = "BLOCKED" ] && ok "EV 合法 UTC 未来 -> BLOCKED" || bad "EV 合法 UTC 未来应 BLOCKED: $ST"
rm -rf "$EVD5"

# 测试结束清理临时密钥/记录
rm -rf "$EVD" "$KEYDIR"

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
