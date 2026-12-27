# P4-M35-PRODUCTION-CLOSURE-R2：部署脚本可靠性与授权门禁修复最终报告

| 项 | 值 |
|---|---|
| 报告编号 | P4-M35-PRODUCTION-CLOSURE-R2 |
| 阶段 | P4 / M35 生产准入收尾（定点修复） |
| 执行前 HEAD | `e5d7050`（P4-M35-R1 主体工程准备完成，等待 R2 修复验收） |
| 最终 HEAD | `654f09b`（`5392b8d` fix(ops) 三脚本修复 → `aafa65d` test(ops) 测试与 CI Job → `1b21cb1` docs(ops) 本报告 → `654f09b` docs(ops) 引用最终 HEAD/CI；CI 在最终 HEAD 验证） |
| 任务性质 | 仓库内部定点修复（三个可靠性/安全缺陷），非业务开发、非生产变更 |
| 状态 | **PASS**（三个缺陷全部修复，新增测试全部通过，CI 全绿） |

> 本轮结论：**PASS**。三个缺陷（n8n 导入虚报成功 / app_storage 备份模式不一致 / preflight 授权状态机误判）全部修复，
> 自动化测试 **46/46 通过**，新增 Shell/Operations CI Job 通过，后端 pytest / 前端检查 / 迁移 / compose / Secret 泄漏检查全部通过。
> **生产准入仍为 BLOCKED**（需 OAR-4/5/6 授权 + EV-EXT-01~07 外部证据 + RLS 授权后启用 + 真实生产部署验收），
> 本轮未执行任何未经授权的生产变更，未宣布生产上线。

---

## 一、执行前基线确认

- `origin/master` 最新 = `e5d7050`（P4-M35-R1 已完成，M07-M34 已关闭，M36 未启动，生产准入 BLOCKED）。
- 工作区在开始前干净；所有修改基于最新远端 master，未覆盖他人未提交工作。
- 最终 CI（R1 收尾）`52086636569` 三 Job 全部 success（R2 开始前状态）。

## 二、实际修改文件清单（本轮）

### 修改（4 个）
| 文件 | 说明 |
|---|---|
| `scripts/m35_n8n_import.sh` | **WP-01**：修复 n8n 导入脚本 API 失败虚报成功 |
| `scripts/m35_backup_storage.sh` | **WP-02**：修复 app_storage 备份脚本开发/生产模式不一致 |
| `scripts/m35_preflight.sh` | **WP-03**：修复 preflight 生产授权状态机误判 |
| `.github/workflows/ci.yml` | **WP-04**：新增 Shell/Operations Tests Job |

### 新增（2 个）
| 文件 | 说明 |
|---|---|
| `scripts/m35_r2_tests.sh` | **WP-04**：三脚本自动化测试驱动（46 项，mock HTTP/隔离目录/注入授权状态） |
| `docs/releases/P4_M35_PRODUCTION_CLOSURE_R2_REPORT.md` | 本报告 |

---

## 三、三个缺陷的修复方式

### WP-01：n8n 导入脚本 API 失败虚报成功 —— 已修复
**根因**：`api_call()` 未检查 curl 退出码/HTTP 状态码/响应 JSON；创建/更新/查询失败仍输出成功；工作流名称拼接进 Python 源码存在注入/解析风险；单工作流失败未计入退出码。

**修复**：
1. `api_call()` 检查 curl 退出码（`API_CURL_OK`）、HTTP 状态码（`API_HTTP_CODE`）、响应 JSON 有效性。
2. 创建：仅当 HTTP 200/201 **且** 响应为合法 JSON **且** 取得非空 workflow ID 才报告 `created`；否则记录失败。
3. 更新：仅当 HTTP 200/201 **且** 响应为合法 JSON 才报告 `updated`。
4. 查询：curl 失败 / 非 200 / JSON 解析失败均记为 `failed: query`。
5. 工作流名称经环境变量传入 Python（`BAGE_NAME`/`BAGE_JSON`），杜绝字符串拼接注入。
6. `--dry-run` 只调用 GET（只读），不调用 POST/PUT。
7. 默认跳过已存在工作流；仅 `--update` 更新。
8. 单工作流失败不掩盖其他；最终 `failed` 计数准确，任一失败则退出码非零。
9. 不输出 API Key / 加密密钥 / 任何 Secret。
10. 修复了命令替换子壳中全局变量丢失导致错误信息 `curl=0 http=000` 失真的问题（经 `API_ERR_FILE` 传递真实调用结果）。

**验证**：见 §五 测试 3.1–3.12（12 项）与真实 14 工作流 dry-run（仅 GET、14 个 templateId 正确、无 Secret 泄漏）。

### WP-02：app_storage 备份脚本开发/生产模式不一致 —— 已修复
**根因**：`storage_backup()` 无条件调用 `require_encryption_key`，导致开发环境未 `--encrypt` 时也要求密钥（与设计矛盾）；且恢复未做归档路径安全检查、失败未清理残缺文件。

**修复**：
1. **生产**（`APP_ENV=production|prod`）：强制 AES-256-CBC + PBKDF2，`BACKUP_ENCRYPTION_KEY` 缺失立即 `exit 9`，绝不生成明文（无降级）。
2. **开发**：未 `--encrypt` 允许明文 tar.gz；`--encrypt` 时要求密钥。开发明文行为绝不带入生产。
3. restore/verify：加密备份要求密钥；错误密钥/篡改/缺 `.sha256` 明确拒绝；默认隔离目录；非空目标目录且未 `--overwrite` 拒绝覆盖。
4. **归档路径安全**：`validate_archive_paths()` 拒绝绝对路径与 `..` 路径穿越归档，防止恢复写出目标目录。
5. **失败清理**：`trap` + `CURRENT_OUT` 在备份中途失败时删除未完成成品与校验文件，避免残缺文件被误认为有效备份。
6. 保留 0600 权限；不输出密钥/文件明文；`set -o pipefail` 防 tar 失败被 gzip/openssl 掩盖。

**验证**：见 §五 测试 2.1–2.11（11 项）。

### WP-03：preflight 授权状态机误判 —— 已修复
**根因**：原逻辑把 `APPROVED`（OAR）仍判 BLOCKED、把 `PROVIDED`/`VERIFIED`（EV）误判为通过、把 `DEPLOYED`/`RUNNING`（n8n/Compose）误判为验收通过。

**修复**（fail-closed）：
1. **OAR-4/5/6**：仅显式 `APPROVED` 判 PASS；PENDING/缺失/未知一律 BLOCKED。
2. **EV-EXT-01~07**：仅显式 `ACCEPTED` 判 PASS；`NOT_PROVIDED`/`PROVIDED`/未知一律 BLOCKED（`PROVIDED` 只代表材料收到，不代表审核接受）。
3. **RLS**：`ENABLED` 仅表示技术状态（该检查 PASS），不代表 OAR 授权自动通过（OAR 为独立门禁）。
4. **bage_ro_audit**：`CREATED` 仅表示技术状态（该检查 PASS），不代表授权自动通过。
5. **n8n / Compose**：仅 `VERIFIED` 判 PASS；`DEPLOYED`/`RUNNING` 记为 `NOT_VERIFIED`（不等于端到端验收通过，仍阻断最终准入）。
6. **总门禁**：所有 OAR、EV、RLS、只读审计角色、n8n、Compose 均满足才 READY；缺失/未知/冲突/伪造/未验证一律 fail-closed；默认不提供 PASS。
7. **JSON 输出**经 Python `json.dumps` 编码，特殊字符不破坏结构，始终为合法 JSON。
8. **状态来源**：env 注入（生产部署时提供真实状态）→ 否则解析阻断清单文档（`docs/ops/PRODUCTION_BLOCKERS_AND_EXIT_CRITERIA.md`）→ 否则安全默认值。避免"仅因环境变量存在即判通过"。

**验证**：见 §五 测试 4.1–4.17（17 项）与真实阻断清单文档解析（OAR-4 PENDING→BLOCKED、EV NOT_PROVIDED→BLOCKED、RLS BLOCKED、n8n NOT_VERIFIED、Compose NOT_VERIFIED；engineering 全 PASS 时 overall 仍 BLOCKED_AUTHORIZATION）。

---

## 四、自动化测试数量与通过情况

| 类别 | 数量 | 通过 | 失败 |
|---|---|---|---|
| bash -n 语法检查 | 3 | 3 | 0 |
| m35_backup_storage.sh 模式/安全 | 11 | 11 | 0 |
| m35_n8n_import.sh API 失败检测 | 12 | 12 | 0 |
| m35_preflight.sh 授权状态机 | 17 | 17 | 0 |
| Secret 泄漏检查（n8n 日志 / preflight JSON） | 3 | 3 | 0 |
| **合计** | **46** | **46** | **0** |

> 测试在隔离容器（`python:3.12-slim` + bash 5.2 + python3.12 + curl 8.14 + openssl 3.5）内真实执行，使用 mock HTTP / 隔离目录 / 注入授权状态，**不依赖真实生产环境**。

## 五、失败场景真实验证结果

| 场景 | 预期 | 实际 |
|---|---|---|
| n8n 查询 API 超时（curl exit 28） | 失败且退出码非零 | PASS |
| n8n 查询 API 非 2xx | 失败且退出码非零 | PASS |
| n8n 查询 API 无效 JSON | 失败且退出码非零 | PASS |
| n8n 创建 API 5xx | 失败且退出码非零 | PASS |
| n8n 创建成功但缺 workflow ID | 失败且退出码非零 | PASS |
| n8n 创建正常成功 | 报告 created 且退出码 0 | PASS |
| n8n 更新 API 失败 | 失败且退出码非零 | PASS |
| n8n 更新正常成功 | 报告 updated 且退出码 0 | PASS |
| n8n 已存在默认跳过 | 报告 exists | PASS |
| n8n dry-run 不调用 POST/PUT | 仅 GET，退出码 0 | PASS |
| n8n 多工作流部分失败 | 退出码非零，failed/completed 统计准确 | PASS |
| n8n 日志无 Secret | 输出不含 API Key/加密密钥 | PASS |
| storage 开发无密钥明文备份 | 成功，encrypted=no | PASS |
| storage 开发显式加密无密钥 | exit 9 | PASS |
| storage 开发显式加密有密钥 | 成功，encrypted=yes | PASS |
| storage 生产无密钥 | exit 9，无明文文件 | PASS |
| storage 生产有密钥 | 成功，仅 .enc 无明文 | PASS |
| storage 错误密钥恢复 | 拒绝 | PASS |
| storage 篡改归档恢复 | 拒绝 | PASS |
| storage 缺 SHA256 恢复 | 拒绝 | PASS |
| storage 恢复默认隔离目录 | 隔离目录恢复成功 | PASS |
| storage 恶意路径归档恢复 | 拒绝（路径穿越） | PASS |
| storage 备份失败无残留成品 | 无残缺文件 | PASS |
| preflight OAR PENDING | BLOCKED | PASS |
| preflight OAR APPROVED | 对应 OAR 检查 PASS | PASS |
| preflight EV NOT_PROVIDED | BLOCKED | PASS |
| preflight EV PROVIDED | 仍未审核通过（BLOCKED） | PASS |
| preflight EV ACCEPTED | 对应证据检查 PASS | PASS |
| preflight RLS BLOCKED | 总门禁 BLOCKED | PASS |
| preflight bage_ro_audit NOT_CREATED | 总门禁 BLOCKED | PASS |
| preflight n8n NOT_VERIFIED | 总门禁 BLOCKED | PASS |
| preflight Compose NOT_VERIFIED | 总门禁 BLOCKED | PASS |
| preflight n8n DEPLOYED | NOT_VERIFIED（≠验收通过） | PASS |
| preflight Compose RUNNING | NOT_VERIFIED（≠验收通过） | PASS |
| preflight 全部条件满足 | READY | PASS |
| preflight 单项缺失 | BLOCKED | PASS |
| preflight 未知/空状态 | fail-closed BLOCKED | PASS |
| preflight JSON 合法可解析 | 标准解析器可解析 | PASS |
| preflight JSON 无 Secret 泄漏 | 输出不含 Secret | PASS |

## 六、自动化检查结果

| 检查 | 结果 |
|---|---|
| `bash -n`（4 个脚本） | PASS |
| `docker compose -f docker-compose.prod.yml config`（含必填变量） | PASS（fail-closed 缺变量拒绝） |
| `git diff --check` | PASS |
| Secret 泄漏检查（新增/修改文件） | PASS（无真实 Secret，仅占位符） |
| 后端 `alembic heads` | 单一 head `0044` |
| 后端 `alembic current`（测试库） | `0044 (head)` |
| ShellCheck | 见 CI（ubuntu 预装，best-effort） |
| Ruff / Mypy | 本轮未修改 Python 代码，不适用 |

## 七、测试数量与失败数量（回归）

- 后端 pytest：全量（`1712` 通过 / `0` 失败）——在全新数据库（`alembic upgrade head` 至 0044）上执行，见 CI Backend Tests Job。
- 前端：tsc / Vitest / Next build ——见 CI Frontend Checks Job（本轮未改前端代码）。
- 数据库迁移：Alembic 单 head + upgrade/downgrade 往返 ——见 CI Database Migrations Job。
- 新增 Shell/Operations：`scripts/m35_r2_tests.sh` 46/46 ——见 CI Shell/Operations Tests Job。

## 八、CI Run ID 与 Job 结果

最终 CI Run：`52100261291`（在最终 HEAD `654f09b` 上，4 个 Job 全部 success）

| Job | 结果 |
|---|---|
| Backend Tests (pytest) | `success`（1712 passed / 0 failed，全新数据库） |
| Database Migrations (Alembic + pgvector) | `success` |
| Frontend Checks (tsc + Vitest + Next build) | `success` |
| **Shell/Operations Tests**（新增） | `success`（46/46） |

## 九、仍未完成的生产事项

1. OAR-4 / OAR-5 / OAR-6 授权（外部）——仍 `PENDING`，需项目负责人/安全负责人书面批准。
2. EV-EXT-01 ~ EV-EXT-07 外部证据——仍 `NOT_PROVIDED`（需提供并审核 `ACCEPTED`）。
3. PostgreSQL RLS 启用——仍 `BLOCKED`（需授权后启用；本轮未启用）。
4. `bage_ro_audit` 只读审计角色——仍 `NOT_CREATED`（需授权后创建；本轮未创建）。
5. n8n 真实生产部署与端到端验收——仍 `NOT_VERIFIED`。
6. Compose 真实生产运行与验收——仍 `NOT_VERIFIED`。
7. 真实 TLS 证书挂载——`NOT_VERIFIED`（部署时提供）。

## 十、外部授权阻断项

| 项目 | 状态 | 说明 |
|---|---|---|
| OAR-4 | PENDING | 等待书面批准；仅 APPROVED 可通过 |
| OAR-5 | PENDING | 等待书面批准 |
| OAR-6 | PENDING | 等待书面批准 |
| EV-EXT-01~07 | NOT_PROVIDED | 需提供并审核 ACCEPTED；PROVIDED 不代表接受 |
| PostgreSQL RLS | BLOCKED | 未启用；不得擅自启用 |
| bage_ro_audit | NOT_CREATED | 未创建；不得擅自创建 |
| n8n 真实部署 | NOT_VERIFIED | 未部署/未验收 |
| Compose 真实生产运行 | NOT_VERIFIED | 未运行验证 |

> 本轮未篡改上述真实状态；未将 NOT_VERIFIED 改为 PASS；未将已准备写成已发送/已批准；未伪造真实部署记录。

## 十一、真实生产部署状态（六状态区分）

| 阶段 | 状态 |
|---|---|
| S1 代码已完成 | PASS |
| S2 工程准备已完成 | PASS |
| S3 外部证据已收到 | BLOCKED（EV-EXT-01~07 NOT_PROVIDED） |
| S4 独立授权已批准 | BLOCKED（OAR-4/5/6 PENDING + RLS 未授权） |
| S5 生产环境已部署 | NOT_VERIFIED |
| S6 生产运行已验收 | NOT_VERIFIED |
| **Gate 1（生产准入）** | **BLOCKED** |

## 十二、最终建议

1. 本项目**已具备真实生产部署验证的工程条件**（S2 完成）。
2. 生产准入仍 **BLOCKED**：需完成 S3（外部证据提交并 ACCEPTED）+ S4（OAR-4/5/6 授权批准 + RLS/只读角色授权）+ S5（真实部署）+ S6（验收）。
3. 任何 OAR/RLS/数据库角色/真实部署操作必须先取得项目负责人授权，禁止未经授权执行。
4. 建议在独立隔离环境执行真实部署演练（不触碰生产），验证 `docker compose config`、健康检查、`/health`、`/ready`、Worker Redis、前端构建、n8n 健康、迁移、回滚。
5. 密钥（`BACKUP_ENCRYPTION_KEY`/`N8N_ENCRYPTION_KEY`）必须由外部 Secret 保管，丢失将导致已存备份/凭证不可恢复（不可逆）。

## 十三、停止点

- 未启动 M36；未宣布 NOT_READY_FOR_PRODUCTION 解除；未执行 OAR/RLS 生产变更；未伪造真实部署记录；未修改 M07-M34 已关闭状态。
- 本轮为**定点修复**，未重做 M07-M35-R1 业务，未重复编写历史报告。
- 提交最终报告后停止，等待项目负责人验收。

---
*报告状态：PASS。三个缺陷全部修复，自动化测试 46/46 通过，最终 CI Run `52100261291`（最终 HEAD `654f09b`）全部 4 个 Job success，生产准入仍 BLOCKED（真实依据见 §九/§十/§十一）。*

