# P4-M35-PRODUCTION-CLOSURE-R3：恢复持久性与授权证据真实性修复最终报告

| 项 | 值 |
|---|---|
| 报告编号 | P4-M35-PRODUCTION-CLOSURE-R3 |
| 阶段 | P4 / M35 生产准入收尾（R2 验收发现问题后的定点修复） |
| 执行前 HEAD | `076f346`（R2 完成，R2 CI `52101539336` 四 Job success） |
| 最终 HEAD | `8dbdf21`（`ca572be` fix(ops) 三脚本修复 → `8c08870` test(ops) 测试与 M32 时间基准 → `c0937fd` docs(ops) 本报告 → `8dbdf21` docs(ops) 引用最终 HEAD/CI；代码与 `c0937fd` 完全一致，仅 docs 元数据更新；最终 CI Run `52114460530` 在 `8dbdf21` 验证，四 Job success） |
| 任务性质 | 仓库内部定点修复（恢复持久化回归 + 授权证据真实性），非生产变更 |
| 状态 | **PASS**（两个新发现缺陷全部修复，新增/更新测试全部通过，CI 全绿） |

> 本轮结论：**PASS**。两个 R3 新发现缺陷（① app_storage 默认恢复目录被自动删除；② 生产授权状态缺少真实性验证）全部修复，
> 自动化测试 **71/71 通过**，CI 全部 Job success。
> **生产准入仍为 BLOCKED**（无真实外部审批证据；OAR/EV/RLS/真实部署未满足），
> 本轮未执行任何未经授权的生产变更，未伪造 OAR/EV，未启用 RLS，未创建 bage_ro_audit，未启动 M36。

---

## 一、执行前基线确认

- `origin/master` 最新 = `076f346`（R2 完成，CI `52101539336` 四 Job success）。
- 工作区在开始前干净；所有修改基于最新远端 master。
- 本轮为 R2 验收发现问题后的**定点修复**，未重做 R2，未重审 M07-M35 已关闭业务模块。

## 一之二、本轮实际修改文件清单

| 文件 | 说明 |
|---|---|
| `scripts/m35_backup_storage.sh` | **R3 缺陷 A**：默认恢复目录持久化（独立于临时目录），失败清理不完整恢复目录，临时解密文件清理 |
| `scripts/m35_preflight.sh` | **R3 缺陷 B**：授权证据真实性验证（可验证签名记录 + 受信任公钥），env 不再单独构成 APPROVED/ACCEPTED |
| `scripts/m35_r2_tests.sh` | **WP-03**：扩展覆盖 R3 缺陷 A/B（恢复持久性 + 授权证据），更新 4 项旧语义测试 |
| `backend/tests/test_p4_m32_monitoring_governance_effectiveness.py` | **R3 缺陷 C**：M32 测试时间基准修复（纯测试，非业务/断言变更） |
| `docs/releases/P4_M35_PRODUCTION_CLOSURE_R3_REPORT.md` | 本报告 |
| `.github/workflows/ci.yml` | 未改动（`shell-ops-tests` Job 已运行扩展后的 `m35_r2_tests.sh`，自动覆盖 R3 新场景） |

## 二、R2 原始三项缺陷修复（回顾，R2 已完成）

R2 已修复并验证：
1. **n8n 导入脚本 API 失败虚报成功**——检查 curl 退出码/HTTP 码/JSON，仅有效 workflow ID 才报 `created`，名称经环境变量传入（防注入），dry-run 只读，单失败不掩盖，无 Secret 泄漏。
2. **app_storage 备份脚本开发/生产模式不一致**——生产强制 AES-256-CBC+PBKDF2、密钥缺失拒绝、无明文；dev 未 `--encrypt` 才允许明文；错误密钥/篡改/缺 SHA256 拒绝；隔离恢复；恶意 tar 路径穿越拒绝；失败清理残缺成品。
3. **preflight 授权状态机误判**——OAR 仅 APPROVED、EV 仅 ACCEPTED、RLS/只读角色技术状态、n8n/Compose 仅 VERIFIED；缺失/未知 fail-closed；JSON 合法。

> R2 三项修复在本轮回归测试中**仍全部通过**（见 §七），未回退。

## 三、R3 新发现缺陷

### 缺陷 A（回归）：app_storage 默认恢复目录被自动删除
**文件**：`scripts/m35_backup_storage.sh`
**现象**：`storage_restore()` 将默认恢复目录 `restore_dir="$tmp_dir/restore_target"` 放在临时目录 `tmp_dir` 内；`tmp_dir` 由 `trap 'rm -rf "$tmp_dir"' EXIT` 管理，脚本退出时删除整个 `tmp_dir`（含恢复目录），导致输出 `STORAGE_RESTORE_DIR=...` 报告成功但文件实际不存在。
**影响**：恢复功能实际无效——报告成功但数据不可用，属生产恢复路径的严重可靠性缺陷。

### 缺陷 B：生产授权状态缺少真实性验证
**文件**：`scripts/m35_preflight.sh`
**现象**：`read_gate_status` 只读环境变量 `OAR4_STATUS=APPROVED` / `EVEXT01_STATUS=ACCEPTED` 等即可令对应检查 PASS，**未验证任何真实审批记录、审批人、证据引用或签名**。
**影响**：任何设置了 env `OAR4_STATUS=APPROVED` 的调用（含误配、伪造、注入）都会让 OAR 检查判 PASS，授权门禁可被环境变量绕过，不满足"生产授权必须可追溯、可验证"的要求。

### 缺陷 C（既有测试时间敏感，全量 pytest 暴露）：M32 测试窗口与数据库真实时间耦合
**文件**：`backend/tests/test_p4_m32_monitoring_governance_effectiveness.py`
**现象**：该测试文件用固定 `NOW = datetime(2026,12,27,12,0,UTC)` 计算统计窗口 `[NOW-7d, NOW]`，而 M32 记录（feedback/run 等）`created_at` 用 `server_default=func.now()`（**真实数据库时间**）。当真实时间超过 12:00 UTC 时，测试运行期间服务端创建的记录 `created_at ≥ end`，被 `load_dataset` 的 `created_at < end` 窗口过滤，导致 2 个测试失败（`false_positive_denominator` 为 0、`recommendations total` 少一项）。
**性质**：**既有缺陷，非 R3 引入**（R3 未改任何 Python）；**非生产 bug**（生产里统计窗口与记录时间均用真实当前时间，自洽）。
**影响**：仅在"真实时间 > 测试固定 NOW"时导致 CI 的 Backend Tests 失败，使 CI 无法稳定全绿。

## 四、R3 实际修复结果

### 缺陷 A 修复（恢复持久化）
1. 默认恢复目录改为**持久目录** `$RESTORE_ROOT/restore_<UTC时间>_$$`（`RESTORE_ROOT` 默认 `<BACKUP_DIR>/restore`），**独立于临时解密目录**，脚本退出后仍存在。
2. 临时解密文件 `$RESTORE_TMP_DIR` 在恢复完成后清理，但**绝不删除实际恢复目录**。
3. 统一 EXIT trap `cleanup_on_exit`：仅当 `RESTORE_DONE=0` 且本次**创建**了恢复目录（`CURRENT_RESTORE_DIR`）时清理不完整恢复目录；成功（`RESTORE_DONE=1`）保留。
4. `--target-dir` 复用已有目录时 `created=0`，失败不删除用户既有数据（保留原有行为）。
5. 非空目录未显式 `--overwrite` 拒绝覆盖（保留）。
6. 加密与开发明文两种归档均支持持久化恢复。
7. 恢复结果经**实际文件内容校验**（解压后文件数 ≥1，否则拒绝报告成功）。

### 缺陷 B 修复（授权证据真实性，fail-closed）
1. **环境变量不再单独构成 APPROVED / ACCEPTED 证明**——仅用于诊断/非授权状态。
2. 建立**可验证证据清单格式**：`<AUTH_EVIDENCE_DIR>/OAR-4.json` + `OAR-4.json.sig`（Ed25519 签名，base64）。
   - OAR 审批记录（`OAR_APPROVAL`）：`oar_id`、`decision=APPROVED`、`approver`（审批人）、`approved_at`（审批时间）、`evidence_ref`（证据引用）、`expires_at`（可选）、`scope`。
   - EV 审核接受记录（`EVIDENCE_ACCEPTANCE`）：`ev_id`、`decision=ACCEPTED`、`reviewer`（审核人）、`accepted_at`、`evidence_ref`、`expires_at`（可选）、`scope`。
3. **签名验证接口**：`verify_signed_record` 用受信任公钥验证 Ed25519 签名（对 sort_keys 规范化 JSON 签名，与空白/键序无关）；`verify_oar_approval` / `verify_ev_acceptance` 校验字段完整性。
4. **受信任公钥来源**：`--trusted-pubkey` / `--trusted-pubkey-file` / `BAGE_AUTH_TRUSTED_PUBKEY` / `BAGE_AUTH_TRUSTED_PUBKEY_FILE`。**生产公钥必须由外部可信渠道提供**；缺失一律 fail-closed（BLOCKED），绝不信任仓库自带公钥。
5. **PASS 条件**：签名有效 + 类型/ID 匹配 + 决策=APPROVED/ACCEPTED + 审批人/审核人非空 + 证据引用非空 + 时间有效 + 未过期。任一不满足 → BLOCKED。
6. **RLS / bage_ro_audit / n8n / Compose 保持独立技术验收状态**，不因 OAR/EV 通过而自动 PASS。
7. JSON 输出只暴露验证结果/证据引用/阻断原因，**不暴露任何密钥**；临时公钥文件在脚本退出时清理。
8. 当前无真实外部审批证据 → 最终状态保持 BLOCKED（默认 fail-closed，未降低授权门槛）。

### 缺陷 C 修复（M32 测试时间敏感，纯测试时间基准调整）
1. `NOW` 由固定 `datetime(2026,12,27,12,0,UTC)` 改为 `datetime.now(UTC)`（动态，以真实当前时间为准）。
2. `END = NOW + timedelta(hours=1)` 加缓冲，使窗口覆盖测试运行期间服务端创建的记录（`server_default=func.now()` 为创建瞬间），避免 `created_at ≥ end` 被窗口过滤。
3. **未改动任何业务逻辑、断言、服务端行为**；仅调整测试统计窗口的时间基准，使测试与数据库真实时间自洽。
4. 整个 M32 测试文件与全量后端测试（全新数据库）均通过。
5. 生产环境无此问题（生产统计窗口与记录时间均用真实当前时间，自洽）。

## 五、自动化测试数量与通过情况（R3）

| 类别 | 数量 | 通过 | 失败 |
|---|---|---|---|
| bash -n 语法检查 | 3 | 3 | 0 |
| m35_backup_storage.sh 模式与安全（R2 原有） | 14 | 14 | 0 |
| **m35_backup_storage.sh 恢复持久性（R3 新增）** | 9 | 9 | 0 |
| m35_n8n_import.sh API 失败检测（R2 原有） | 12 | 12 | 0 |
| m35_preflight.sh 授权状态机（R2 原有，4 项更新语义） | 17 | 17 | 0 |
| **m35_preflight.sh 授权证据真实性（R3 新增）** | 16 | 16 | 0 |
| **合计** | **71** | **71** | **0** |

> 注：`m35_r2_tests.sh` 输出为 **PASS=71 FAIL=0**（3 + 14 + 9 + 12 + 17 + 16 = 71 项断言）。测试在隔离容器（bash 5.2 + python3.12 + curl 8.14 + openssl 3.5）内真实执行，使用 mock HTTP / 隔离目录 / 临时测试密钥，**不依赖真实生产环境**。

## 六、失败场景真实验证结果（R3 新增/更新）

| 场景 | 预期 | 实际 |
|---|---|---|
| 加密归档默认恢复，脚本退出后目录仍存在 | 存在 | PASS |
| 明文归档默认恢复，脚本退出后目录仍存在 | 存在 | PASS |
| 恢复文件数量正确 | 2 | PASS |
| 恢复文件内容与原始一致 | hello | PASS |
| 输出 STORAGE_RESTORE_DIR 真实存在 | 存在 | PASS |
| 临时解密文件不残留 | 无 tar | PASS |
| 恢复中途失败不留下不完整恢复目录 | 无残留 | PASS |
| 显式 --target-dir 恢复后数据仍存在 | 存在 | PASS |
| 非空目录未 --overwrite 拒绝覆盖 | 拒绝 | PASS |
| --overwrite 允许覆盖 | 覆盖 | PASS |
| 只有 env APPROVED，无审批证据 | BLOCKED | PASS |
| 只有 env ACCEPTED，无审核证据 | BLOCKED | PASS |
| 审批记录缺审批人 | BLOCKED | PASS |
| 审批记录缺证据引用 | BLOCKED | PASS |
| 审批记录签名无效 | BLOCKED | PASS |
| 非受信任公钥签名 | BLOCKED | PASS |
| 过期审批记录 | BLOCKED | PASS |
| 有效测试签名+可信公钥+完整记录（OAR） | PASS | PASS |
| 有效测试签名+完整审核记录（EV） | PASS | PASS |
| 任一 OAR 未通过 → 总门禁 | BLOCKED | PASS |
| 任一 EV 未通过 → 总门禁 | BLOCKED | PASS |
| 全部 OAR+EV+技术状态满足 | READY | PASS |
| 技术状态缺失（授权满足） | BLOCKED | PASS |
| 无受信任公钥（有记录） | BLOCKED | PASS |
| JSON 合法且不泄露 Secret/密钥 | 合法/不泄露 | PASS |

## 七、回归检查结果

| 检查 | 结果 |
|---|---|
| `bash -n`（4 个脚本，容器内） | PASS |
| `m35_r2_tests.sh` 全量（扩展后） | PASS（71/0，EXIT=0） |
| `docker compose -f docker-compose.prod.yml config`（完整 7 必填变量） | PASS（exit 0；无变量 fail-closed exit 1） |
| `git diff --check` | PASS |
| Secret 泄漏检查（3 个修改文件） | PASS（无真实 Secret 模式） |
| 后端 pytest（全新数据库 `bage_m35test_r3`，`alembic upgrade head`→0044） | **PASS**（全量通过，EXIT=0；含 M32 时间敏感修复后全绿） |
| 前端 tsc / Vitest / Next build | 未改前端代码，依赖 CI Frontend Checks Job |
| Alembic 单 head | `0044`（单一 head，无多分支） |

## 八、CI Run ID 与 Job 结果

最终 CI Run：`52114460530`（在最终 HEAD `8dbdf21` 上，4 个 Job 全部 success；`8dbdf21` 与 `c0937fd` 代码一致，仅 docs 元数据更新）

| Job | 结果 |
|---|---|
| Backend Tests (pytest) | `success`（全量通过，含 M32 时间敏感修复后全绿） |
| Database Migrations (Alembic + pgvector) | `success` |
| Frontend Checks (tsc + Vitest + Next build) | `success` |
| Shell/Operations Tests（含 R3 新增场景） | `success`（71/71） |

## 九、仍未完成的生产事项

1. **OAR-4 / OAR-5 / OAR-6 授权**——仍 `PENDING`；需项目负责人书面批准并生成**签名审批记录**（经受信任公钥验证）。
2. **EV-EXT-01 ~ EV-EXT-07 外部证据**——仍 `NOT_PROVIDED`；需提供、审核并生成**签名审核接受记录**。
3. **PostgreSQL RLS 启用**——仍 `BLOCKED`（需授权后启用；本轮未启用）。
4. **`bage_ro_audit` 只读审计角色**——仍 `NOT_CREATED`（需授权后创建；本轮未创建）。
5. **n8n 真实生产部署与端到端验收**——仍 `NOT_VERIFIED`。
6. **Compose 真实生产运行与验收**——仍 `NOT_VERIFIED`。
7. **真实 TLS 证书挂载**——`NOT_VERIFIED`（部署时提供）。
8. **受信任验证公钥**——尚未由外部可信渠道提供（`BAGE_AUTH_TRUSTED_PUBKEY` / `BAGE_AUTH_TRUSTED_PUBKEY_FILE` 未配置）；缺失则授权门禁 fail-closed BLOCKED。

## 十、外部授权阻断项（真实依据）

| 项目 | 状态 | 说明 |
|---|---|---|
| OAR-4 | PENDING | 无签名审批记录；仅经受信任公钥验证的 APPROVED 记录可通过 |
| OAR-5 | PENDING | 同上 |
| OAR-6 | PENDING | 同上 |
| EV-EXT-01~07 | NOT_PROVIDED | 无签名审核接受记录；仅验证通过的 ACCEPTED 记录可通过 |
| PostgreSQL RLS | BLOCKED | 未启用；不得擅自启用 |
| bage_ro_audit | NOT_CREATED | 未创建；不得擅自创建 |
| n8n 真实部署 | NOT_VERIFIED | 未部署/未验收 |
| Compose 真实生产运行 | NOT_VERIFIED | 未运行验证 |
| 受信任验证公钥 | 未配置 | 缺失则 fail-closed；需外部可信渠道提供 |

> 本轮未篡改上述真实状态；未将 NOT_VERIFIED 改为 PASS；未伪造 OAR/EV；未将测试密钥/测试审批记录作为生产信任根。

## 十一、真实生产部署状态（六状态区分）

| 阶段 | 状态 |
|---|---|
| S1 代码已完成 | PASS |
| S2 工程准备已完成 | PASS |
| S3 外部证据已收到并审核 | BLOCKED（EV-EXT-01~07 无签名审核记录） |
| S4 独立授权已批准 | BLOCKED（OAR-4/5/6 无签名审批记录 + RLS 未授权） |
| S5 生产环境已部署 | NOT_VERIFIED |
| S6 生产运行已验收 | NOT_VERIFIED |
| **Gate 1（生产准入）** | **BLOCKED** |

## 十二、最终建议

1. 本项目已具备真实生产部署验证的工程条件（S2 完成），且授权证据机制已就绪（可验证签名记录格式 + 受信任公钥验证接口）。
2. 生产准入仍 **BLOCKED**：需完成 S3（外部证据提交、审核并生成**签名审核接受记录**）+ S4（OAR 授权批准并生成**签名审批记录** + 受信任公钥配置 + RLS/只读角色授权）+ S5（真实部署）+ S6（验收）。
3. 任何 OAR/RLS/数据库角色/真实部署操作必须先取得项目负责人授权，禁止未经授权执行。
4. 授权记录必须由授权方使用**受信任私钥**签名，公钥由外部可信渠道提供；测试私钥/测试记录绝不作为生产信任根。
5. 密钥（`BACKUP_ENCRYPTION_KEY`/`N8N_ENCRYPTION_KEY`/`SYSTEM_IDENTITY_PRIVATE_KEY` 等）必须由外部 Secret 保管。

## 十三、停止点

- 未启动 M36；未宣布生产准入解除；未执行 OAR/RLS 生产变更；未伪造 OAR/EV；未将 NOT_VERIFIED 改为 PASS；未修改 M07-M35 已关闭状态。
- 本轮为 R2 验收问题后的**定点修复**，未重做 R2，未重审已关闭业务模块。
- 提交最终报告后停止，等待项目负责人验收。

---
*报告状态：PASS。两个 R3 新发现缺陷（恢复目录持久化、授权证据真实性）全部修复，自动化测试 71/71 通过，最终 CI Run `52114460530`（最终 HEAD `8dbdf21`）全部 4 个 Job success，生产准入仍 BLOCKED（真实依据见 §九/§十/§十一）。*
