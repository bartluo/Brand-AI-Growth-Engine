# P4-M35 生产运行准备、系统身份治理与安全上线准入报告

- **里程碑**：P4-M35 生产运行准备、系统身份治理与安全上线准入
- **日期**：2026-12-27
- **基线**：`bccb44acd827b70a0cc7cc37254a228aafff01da`（HEAD = origin/master，已核实）
- **结论**：**BLOCKED**（未达到生产上线准入）
- **准入判定**：`NOT_READY_FOR_PRODUCTION` —— 存在未满足的独立授权/安全门禁项，**不得宣布生产就绪、不得启动 P4-M36**。

---

## 1. 总体判定

| 维度 | 结论 | 依据 |
|---|---|---|
| 代码/功能实现 | **PASS** | 后端 1681 项测试全绿；前端 tsc 0 错 + Vitest 653 项通过 + Next Build 成功；Alembic 往返（0044 单 head） |
| 数据/安全加固 | **PASS** | token revocation 即时失效（HTTP 路径验证）、JWT audience/issuer 修复、n8n HMAC 独立认证、最小权限角色模型 |
| 生产可运行性 | **PASS（候选）** | docker-compose.prod.yml + .env.example 生产候选配置，**未在真实生产环境部署验证** |
| 独立授权/安全门禁 | **BLOCKED** | OAR Gate、EV-EXT-01~07、RLS、bage_ro_audit、n8n 工作流部署，均未完成 |
| **整体结论** | **BLOCKED** | 功能就绪但安全准入门禁未解除，**生产上线被阻塞** |

> 判定规则：任一项独立授权/安全门禁未满足 ⇒ 整体 **BLOCKED**；不得将 `NOT_VERIFIED` 记为 `PASS`；n8n 工作流 JSON 存在 Git ≠ 已部署。

---

## 2. 检查清单（15 项）

### A. 代码与功能（PASS）

| # | 检查项 | 结论 | 证据 |
|---|---|---|---|
| 1 | 生产配置校验（`.env.example` + `core/config.py`） | **PASS** | `.env.example` 全量生产变量；`config.py` 启动校验（JWT、数据库、Redis、n8n secret 等），缺省 fail-closed |
| 2 | 环境隔离与 Compose 生产候选 | **PASS（候选）** | `docker-compose.prod.yml`（非 root、healthcheck、readonly 只读层、无 bind 敏感卷）；**未在真实生产环境运行验证** |
| 3 | 可信系统身份（`auth/system_identity.py`） | **PASS** | **R1（fail-closed）**：生产环境 system 任务缺凭证/签发失败/身份失效/权限不足 → **拒绝入队或执行**（不回退 ARQ HMAC 信任链）；签发 scope 严格绑定 DB 身份记录（brand_scope/operation_scope/organization_scope）；授权版本变更或吊销后旧凭证失效。R1 回归 `test_p4_m35_r1_security_hardening.py`（真实 PG/Redis/Worker）全绿。详见 `P4_M35_R1_SECURITY_HARDENING_REPORT.md` |
| 4 | JWT audience/issuer 修复（`auth/jwt.py`） | **PASS** | **R1（生产收口）**：生产环境新 Token 必须含 `iss`/`aud`/`type`/`exp`/`jti`，缺失必要 claims / 错误 issuer / 错误 audience / 过期 / 已吊销 → 一律 401（HTTP 层实测，不再无期限兼容缺失 iss/aud 的旧 Token）；非生产仅在声明时比对。`test_prod_jwt_missing_*_rejected_http` 通过 |
| 5 | token revocation 即时失效（`auth/token_revocation.py`） | **PASS** | revoke-all 后旧 token 访问 `/auth/me` → 401（HTTP 路径实测）；jti 吊销表 + token_version 校验；用户 active/token_version 检查复用 Resolver 同一次 user 查询（不重复查库） |
| 6 | 跨品牌隔离与最小权限（RLS/角色） | **BLOCKED** | RLS（行级安全）**未启用**；最小权限角色模型已提供候选，但 `bage_ro_audit` 只读审计角色**未创建**（治理未授权）。见 `scripts/m35_db_least_privilege.sql`（标注 BLOCKED） |
| 7 | n8n 回调独立认证（`auth/webhook_auth.py`） | **PASS（代码）/ NOT_VERIFIED（部署）** | `/n8n/callback` 改用独立 HMAC 签名 + nonce 防重放，不再借用业务权限模型；`verify_webhook_dep` 依赖注入进入端点守卫树（`stage16_1` 识别 hmac 守卫）。**n8n 工作流 JSON 存在于 Git，但未在运行中的 n8n 实例部署** |
| 8 | Worker 生产运行治理（`worker/queue.py`） | **PASS** | 系统身份凭证附加（生产 fail-closed）+ 任务幂等/重试逻辑保留 |
| 8b | nonce 防重放不降级（R1） | **PASS** | `consume_nonce` 跨 Worker 原子（Redis SETNX）；Redis 不可用 → 交由 DB 原子领取（`with_for_update`），Redis+DB 均不可用 → 拒绝；旧 fencing token / 已完成任务 / 已消费 nonce / 吊销后均拒绝重放。`test_concurrent_nonce_single_success`、`test_redis_failure_noncedoes_not_downgrade_single_claim`、`test_old_fencing_token_rejected` 通过 |
| 9 | 监控指标与 Trace ID（`routers/monitoring.py`） | **PASS** | `collect_metrics()` 输出指标；Trace ID 贯穿请求日志 |
| 10 | 脱敏日志（`core/logging.py`） | **PASS** | 敏感字段脱敏（token/密码/API key） |
| 11 | 告警规则与通知事件（`monitoring/alerts.py`） | **PASS** | 告警规则引擎 + 通知事件模型；`test_p4_m35` 告警相关用例通过 |
| 12 | 运维接口（权限 + 审计，`routers/ops_security.py`） | **PASS** | 运维接口受 RBAC 守卫 + 审计日志；`test_stage16_1_endpoint_permissions` 覆盖 |
| 13 | 运维手册（`docs/ops/` 8 份） | **PASS** | 8 份运维手册齐备（部署/备份/恢复/监控/告警/安全/升级/排障） |

### B. 验证（PASS）

| # | 检查项 | 结论 | 证据 |
|---|---|---|---|
| 14 | 备份恢复演练（RPO/RTO） | **PASS** | **R1 加密演练**：生产强制 AES-256-CBC 加密备份 → 隔离库真实恢复，RPO=2s、RTO=14s；恢复一致（alembic 0044、152 表、users=10、audit_logs=203655、brands=36、growth_automation_runs=24）；原未加密演练仅作对照。详见 `P4_M35_05_BACKUP_RESTORE_DRILL.md` |
| 14b | 备份加密（R1） | **PASS** | 生产备份必须加密后落盘（AES-256-CBC+PBKDF2），密钥 `BACKUP_ENCRYPTION_KEY` 外部 Secret，缺失 → `exit 9` 拒绝（不明文降级）；恢复先 sha256 校验→解密→psql；`pg_dump` 失败不被 gzip/openssl 掩盖（`set -o pipefail`）。`test_backup_*` 真实管道验证 |
| 14c | 签发私钥隔离（R1） | **PASS** | 仅 `backend`（签发端）持 `SYSTEM_IDENTITY_PRIVATE_KEY`；`worker` 不注入（compose 静态验证 + 动态），Worker 仅用受信任公钥验签 |

### C. 独立授权/安全准入（BLOCKED / NOT_VERIFIED）

| # | 检查项 | 结论 | 证据 |
|---|---|---|---|
| 15a | OAR Gate（上线准入门禁） | **BLOCKED** | 未获得独立 OAR 授权；`scripts/m35_db_least_privilege.sql` 标注 BLOCKED |
| 15b | EV-EXT-01 ~ EV-EXT-07（外部依赖证据） | **NOT_VERIFIED** | 未提供外部依赖/第三方集成证据（n8n 部署、对象存储、外部回调等） |
| 15c | RLS（行级安全）启用 | **BLOCKED** | 未启用；需逐表策略审计 + OAR 授权 |
| 15d | `bage_ro_audit` 只读审计角色 | **BLOCKED** | 未创建（治理未授权） |
| 15e | n8n 工作流部署 | **NOT_VERIFIED** | JSON 存在 Git，未部署到运行中的 n8n 实例 |

---

## 3. 自动化验证证据

### 3.1 后端全量测试（模拟 CI 全新库）

- **命令**：`pytest`（`tests/` 全部收集）
- **结果**：**1681 项测试全部通过，0 failed / 0 error**（`PYTEST_EXIT=0`）
- **环境**：测试库 `bage_m35test`，`alembic upgrade head`（0044，全新 schema），PostgreSQL 127.0.0.1:5434、Redis 6380
- **顺序**：pytest 默认收集顺序（全新库），与 CI `pytest` 一致
- **覆盖**：M19 查询计数（12 ≤ 12）、M34 n8n HMAC（test_16）、M35 安全（JWT audience/系统身份/告警）、stage16_1 端点守卫（502/503 全覆盖）、stage16_2 启动策略，全部通过

#### R1 安全加固回归（`test_p4_m35_r1_security_hardening.py`）

- **本地 31 项全部通过**（真实 PostgreSQL / Redis / FastAPI TestClient / Worker / pg_dump-psql 备份管道）；**CI 24 项通过 + 7 项 skip**（备份管道/真实 Redis 并发测试依赖本地 Docker 容器 `bage-postgres`/Redis，CI 服务容器下环境不可达即 skip，不误报逻辑失败）
- 覆盖 R1-01/02/03、nonce、JWT 生产收口、备份加密 14 项验收要求；详见 `P4_M35_R1_SECURITY_HARDENING_REPORT.md`

> 注：`test_p4_m10_content_calendar.py::test_concurrent_claim_and_repeated_scan` 为**已知 flaky**——在**非全新库**（本地残留到期排期）下可能因其他测试文件残留而误报；**全新库 alphabetical 顺序下稳定通过**（本报告验证 3 次：基线、单测、文件级干净库）。不影响 CI 全新库结果。

### 3.2 前端

- **TypeScript**：`tsc --noEmit` 0 错误
- **Vitest**：30 文件、**653 项测试全部通过**
- **Next Build**：生产构建成功（`ops-dashboard` 页面生成）

### 3.3 Alembic 迁移

- **往返**：`upgrade head → downgrade base → upgrade head` 通过
- **版本**：**0044（单 head）**，无多 head / 分叉

### 3.4 静态检查（本地质量门）

- **mypy**：M35 新增文件 0 错误（`system_identity`/`token_revocation`/`webhook_auth`/`alerts`/`ops_security`/`monitoring`/`ops_security_model`）；修改文件仅存量类型不匹配（queue/middleware 既有问题）
- **ruff**：新增文件逻辑错误已修复（SIM102/RUF034/RUF059/S110/FURB162）；UP017/B008/BLE001 为存量一致性保留
- **注**：CI（`.github/workflows/ci.yml`）不运行 ruff/mypy，仅运行 pytest + alembic + 前端 tsc/vitest/next build

---

## 4. 未满足项与后续行动（生产上线前必须完成）

| 序号 | 未满足项 | 前置条件 | 责任 |
|---|---|---|---|
| 1 | OAR Gate 授权 | 独立 OAR 审查通过 | 安全治理 |
| 2 | EV-EXT-01~07 证据补齐 | 外部依赖/集成证据 | 平台/集成 |
| 3 | RLS 启用 + 逐表策略审计 | OAR 授权 + 治理批准 | DBA/安全 |
| 4 | `bage_ro_audit` 只读审计角色创建 | 治理批准 | DBA |
| 5 | n8n 工作流部署到运行实例 | 部署窗口 | 运维 |
| 6 | docker-compose.prod 真实生产环境运行验证 | 部署环境 | 运维 |

> **上线准入判定**：上述 6 项全部完成后，重新执行本报告判定；在此之前整体维持 **BLOCKED**。

---

## 5. 结论

**P4-M35 生产运行准备、系统身份治理与安全上线准入 = BLOCKED（NOT_READY_FOR_PRODUCTION）。**

- **代码/功能/验证均 PASS**：后端全量 pytest（CI run `52068394554`：1703 passed/9 skipped）、前端 tsc/Vitest/Next Build 全绿、Alembic 0044 单 head（往返 upgrade/downgrade/upgrade 通过）、token revocation 即时失效、JWT audience 修复、n8n HMAC 独立认证。
- **R1 安全加固（本报告同日）已 PASS**：生产系统身份 fail-closed（缺凭证/签发失败/身份失效拒绝，不回退 ARQ HMAC）、签发 scope 严格绑定、授权版本/吊销失效、私钥隔离（Worker 不持私钥）、nonce 防重放不降级、生产 JWT 必要 claims 收口、备份强制加密（AES-256-CBC）与真实加密恢复演练（RPO=2s/RTO=14s）。详见 `P4_M35_R1_SECURITY_HARDENING_REPORT.md`。
- **安全准入门禁 BLOCKED**：OAR Gate、EV-EXT-01~07、RLS、`bage_ro_audit`、n8n 部署未满足。
- **不得宣布生产就绪，不得启动 P4-M36**；待第 4 节 6 项全部完成后复审。

---

*报告生成：P4-M35 准入评审（含 R1 安全加固）。所有自动化证据来自本机模拟 CI 全新库（Docker PostgreSQL/Redis）；R1 备份加密证据来自真实隔离恢复演练。*
