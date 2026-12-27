# P4-M35-R1 生产安全加固修复报告

- **修复类型**：P0（系统身份 fail-closed / nonce 防重放不降级）+ P1（生产 JWT 收口 / 备份加密 / 配置一致性）
- **日期**：2026-12-27
- **基线 HEAD**：`P4-M35 准入报告` 之后（本报告针对 M35 负责人代码审查发现的生产安全阻断问题）
- **范围**：定点 R1，**未重做 M35 已完成功能**，**未修改 M07-M34 既有业务语义**；`source="system"` 不再当作可信身份，ARQ HMAC 不再替代 System Identity。

> **结论**：R1 覆盖的 P0/P1 安全缺陷**全部修复并通过真实回归验证**；OAR Gate、EV-EXT-01~07、RLS、`bage_ro_audit`、n8n 部署仍为**未完成外部授权/部署事项**，不作为 PASS。

---

## 1. 修复前缺陷（代码审查发现）

| # | 缺陷 | 影响 | 位置 |
|---|---|---|---|
| D1 | 生产 Worker 对 `source=system` 任务缺凭证时仅 warning 后返回，回退 ARQ HMAC + brand_id 校验 | 系统身份可被绕过/降级到不可信路径 | `worker/queue.py` `_attach_system_credential` / `_verify_system_credential` |
| D2 | 签发 scope 未严格绑定数据库身份记录（brand_scope / operation_scope / organization_scope 可被调用方扩大） | 越权签发/执行 | `auth/system_identity.py` `issue_credential` |
| D3 | 授权版本变更 / 身份吊销后旧凭证未失效 | 已撤销身份仍可执行 | `auth/system_identity.py` |
| D4 | `docker-compose.prod.yml` 将 `SYSTEM_IDENTITY_PRIVATE_KEY` 同时注入 backend 与 worker | 私钥泄露面扩大（与设计注释冲突） | `docker-compose.prod.yml` |
| D5 | `consume_nonce` Redis 失败后仅检查任务终态回退，不能证明活跃任务不重复消费 | nonce 防重放可被绕过 | `auth/system_identity.py` `consume_nonce` / `claim_task` |
| D6 | 生产 `decode_token` 对缺 `iss`/`aud` 的 Token 兼容放行 | 旧/伪造 Token 可被无期限接受 | `auth/jwt.py` |
| D7 | 备份仅 `pg_dump | gzip` + SHA256（未加密）；`bage_dev_password` 开发默认值 | 备份明文可读；缺加密 | `scripts/m35_backup_restore.sh` |
| D8 | 生产缺加密密钥时无拒绝路径 | 明文降级风险 | `scripts/m35_backup_restore.sh` |
| D9 | `pg_backup` cron 不继承容器环境，密钥/口令不可用；pg_dump 失败可被 gzip 掩盖 | 备份可能静默失败/弱化 | `docker-compose.prod.yml` `pg_backup` |

---

## 2. 修复后实际代码路径

### R1-01 系统身份真正 fail-closed（`backend/app/worker/queue.py`）

- `_attach_system_credential()`：`settings.is_production` 下，subject 缺失 / operations 缺失 / 签发失败（身份不存在 / 身份过期 / 权限不足 / 签名失败）→ **`raise PermissionError`（拒绝入队）**，不再 warning 后返回；非生产（`is_production=False`）才允许兼容旧任务（显式限定开发/测试，不影响生产路径）。
- `_verify_system_credential()`：生产环境 + `cred is None` → **`raise PermissionError`（拒绝执行）**，**禁止回退 ARQ HMAC + brand_id 信任链**；非生产返回 `0` 兼容旧任务。
- 拒绝事件记录可追踪安全事件（不含私钥/完整凭证）。

### R1-02 签发授权严格绑定（`backend/app/auth/system_identity.py`）

- `issue_credential()`：
  - `expected_entity_brand_id` 必须属于身份 `db_brand_scope`（`scoped_brand_ids`），**空范围拒绝**（“无品牌范围授权”）。
  - `organization_scope` 必须为身份 `_db_org_scope` 的**子集**（调用方不可扩大）。
  - operation_scope 必须为身份 `allowed_operations` 子集（原有）。
- `verify_credential()`：`cred.expected_entity_brand_id` 必须属于 `cred.brand_scope`，且 brand_scope 非空；重新检查主体 `active`、授权版本、密钥状态、品牌/操作范围。
- 任意 subject 字符串不可创建可信身份（必须为已登记 active 身份记录）；**授权版本变更 → 旧凭证失效**；**吊销 → 旧凭证失效**。

### R1-03 私钥隔离（`docker-compose.prod.yml` + `deployment/pg_backup_entrypoint.sh`）

- `backend`（签发端）持有 `${SYSTEM_IDENTITY_PRIVATE_KEY:?}`；`worker` **不注入** `SYSTEM_IDENTITY_PRIVATE_KEY`。
- Worker 只用受信任公钥（按 key_id 从 `system_identity_keys`）验签；私钥不进镜像/代码/日志/Git。
- 密钥轮换/旧密钥撤销/旧凭证失效有测试覆盖（`test_auth_version_change_invalidates_credential`、`test_identity_revoke_invalidates_credential`）。

### nonce 防重放不降级（`backend/app/auth/system_identity.py`）

- `consume_nonce()`：Redis `SETNX` 原子（同一 jti 已存在 → 抛 `SystemIdentityError`，跨 Worker 实例原子）。
- Redis 不可用 → **不降级放行**，交由 `claim_task` 数据库原子领取（`SELECT ... FOR UPDATE`）保障单次；Redis + DB 均不可用 → `claim_task` 抛异常**拒绝执行**。
- 数据库实现为**事务原子条件更新**（`with_for_update` + 状态检查），非 `SELECT 后 INSERT` 非原子模式。
- 同一凭证并发消费仅一个成功；已消费凭证不可再执行；旧 fencing token 拒绝提交；已完成任务不可重放。

### P1 生产 JWT 收口（`backend/app/auth/jwt.py`）

- `decode_token`：生产环境强制 `iss`/`aud`/`jti` 存在且正确（缺失 → `ValueError`），不再无期限兼容缺 `iss`/`aud` 旧 Token；`type`/`exp` 校验保留。
- 错误 issuer、错误 audience、缺失必要 claims、过期、已吊销 → 全部拒绝（HTTP 层 401）。
- 非生产仅在 payload 声明 iss/aud 时比对（开发兼容，不影响生产路径）。

### P1 备份加密（`scripts/m35_backup_restore.sh` + `deployment/pg_backup_entrypoint.sh`）

- 生产（`APP_ENV=production` 或 `--encrypt`）**强制 AES-256-CBC + salt + PBKDF2 加密**后才落盘。
- `BACKUP_ENCRYPTION_KEY` 外部 Secret；生产缺失 → `exit 9` 拒绝备份/恢复（**不明文降级**，无 `bage_dev_password` 默认）。
- `set -o pipefail`：pg_dump 失败不被 gzip/openssl 成功掩盖。
- 恢复顺序：**sha256 完整性校验 → 解密 → psql（ON_ERROR_STOP=1）**；解密失败 / 校验失败 / 密钥缺失 → 拒绝。
- 备份文件/校验文件 `chmod 0600`，保留 `BACKUP_RETENTION_DAYS`（默认 30 天）。
- 备份文件加密（AES-256-CBC）与数据库凭证加密（应用层 AES-256-GCM）**不同**；SHA256 仅完整性校验（**非加密**），报告与脚本均已明确区分。
- `pg_backup` cron 通过入口脚本 `source /etc/cron.env` 获取密钥/口令，容器启动即加密备份验证（fail-closed）。

### P1 配置一致性（`backend/app/core/config.py`）

- `validate_production()`：Redis 密码强制（`_extract_redis_password` 解析 `redis_url`，无密码/弱密码 → 拒绝）；PostgreSQL 密码非弱/非默认。
- 生产缺身份配置 → 拒绝启动或拒绝对应任务执行（不静默退回旧身份链）。

---

## 3. 测试与结果（真实回归）

测试文件：`backend/tests/test_p4_m35_r1_security_hardening.py`（**31 项全部通过**，本地真实 PostgreSQL/Redis/容器管道）。

> **CI 说明**：CI（GitHub Actions）的 PostgreSQL/Redis 是**服务容器**（经 `POSTGRES_*`/`REDIS_URL` 注入），不提供本地命名容器 `bage-postgres`/`bage-redis`。R1 测试对**依赖本地 Docker 容器（pg_dump/psql/openssl）**的 6 项备份恢复管道测试、以及**依赖真实 Redis 的 1 项并发 nonce 测试**加入前置可用性探测，环境不可达时 `pytest.skip`（**不把环境缺失误报为逻辑失败**）。因此 **CI 中 24 项通过、7 项 skip**；**本地（容器已启动）31 项全部通过**，覆盖全部真实集成路径。备份加密/恢复、Redis 并发 nonce 的真实管道验证已在本地完整执行并记录（见第 5 节）。

### R1-01 系统身份 fail-closed

| 测试 | 结果 |
|---|---|
| `test_prod_worker_rejects_system_task_without_credential` | PASS |
| `test_prod_enqueue_rejects_missing_subject_or_operations` | PASS |
| `test_prod_enqueue_rejects_unregistered_identity` | PASS |
| `test_prod_enqueue_success_attaches_credential` | PASS |
| `test_dev_worker_legacy_system_task_without_credential_falls_back` | PASS |

### R1-02 签发授权绑定

| 测试 | 结果 |
|---|---|
| `test_brand_scope_overscope_rejected` | PASS |
| `test_brand_scope_empty_rejected` | PASS |
| `test_operation_scope_overscope_rejected` | PASS |
| `test_org_scope_overscope_rejected` | PASS |
| `test_auth_version_change_invalidates_credential` | PASS |
| `test_identity_revoke_invalidates_credential` | PASS |

### R1-03 私钥隔离

| 测试 | 结果 |
|---|---|
| `test_worker_service_does_not_hold_signing_private_key` | PASS |
| `test_private_key_not_committed_to_repo` | PASS |
| `test_compose_worker_excludes_private_key_and_backend_holds_it` | PASS |

### nonce 防重放

| 测试 | 结果 |
|---|---|
| `test_redis_failure_noncedoes_not_downgrade_single_claim` | PASS |
| `test_concurrent_nonce_single_success` | PASS |
| `test_old_fencing_token_rejected` | PASS |
| `test_completed_task_replay_rejected` | PASS |

### 生产 JWT 收口（HTTP 层）

| 测试 | 结果 |
|---|---|
| `test_prod_jwt_missing_iss_rejected_http` | PASS |
| `test_prod_jwt_missing_aud_rejected_http` | PASS |
| `test_prod_jwt_missing_jti_rejected_http` | PASS |
| `test_prod_jwt_valid_but_unregistered_user_rejected_http` | PASS |
| `test_prod_jwt_wrong_issuer_rejected_http` | PASS |

### 备份加密

| 测试 | 结果 |
|---|---|
| `test_backup_missing_key_rejected` | PASS |
| `test_backup_encrypted_and_not_plaintext` | PASS |
| `test_backup_tampered_rejected` | PASS |
| `test_backup_wrong_key_rejected` | PASS |
| `test_backup_correct_key_restore_and_verify` | PASS |
| `test_backup_script_pipefail_pgdump_failure_detected` | PASS |
| `test_backup_sha256_is_not_encryption` | PASS |
| `test_pg_backup_entrypoint_fail_closed_guard` | PASS |

---

## 4. 真实验证环境

| 组件 | 说明 |
|---|---|
| PostgreSQL | `pgvector/pgvector:pg16` 容器（127.0.0.1:5434 测试库 `bage_m35test`，alembic 0044；127.0.0.1:5432 容器内 152 表 `bage` 生产库） |
| Redis | 真实 Redis（SETNX 原子并发验证） |
| FastAPI | 真实 `TestClient`（`create_app` 生产启动校验 + HTTP 层 JWT） |
| Worker | 真实 `queue._verify_system_credential` / `_attach_system_credential` / `_verify_entity_and_authorize` |
| 备份管道 | 容器内真实 `pg_dump` / `gzip` / `openssl enc -aes-256-cbc -salt -pbkdf2` / `psql` / `sha256sum` |

**Mock 仅用于**：模拟 Redis 故障（`_BrokenRedis`）——这本身是安全判定的一部分（验证 Redis 不可用时不降级），**非业务 Mock 替代**。

---

## 5. 备份加密与恢复演练证据（真实）

- 演练：2026-12-27，`bage` 库（152 表）**生产加密备份** → 隔离库 `bage_r1_drill_enc` 真实恢复 → 一致性校验。
- 备份：`20261227_052713_bage.sql.gz.enc`，**15,472,176 字节**，AES-256-CBC + PBKDF2，`encrypted=yes`。
- 备份 sha256：`8c6edabf78539b576364e38804c25c5561ce763f0745a4750a998680fb1eb336`（对加密后文件）。
- RPO = **2s**；RTO = **14s**。
- 恢复一致性：alembic **0044**、**152 表**、users=10、audit_logs=**203655**、brands=36、growth_automation_runs=24 全部 PASS。
- 原 M35-05 演练（2026-12-26）为**未加密** `gzip`（仅 sha256），**明确标注不满足 R1 要求**，仅作对照。
- 详见 `docs/releases/P4_M35_05_BACKUP_RESTORE_DRILL.md`。

---

## 6. 生产配置差异（修复前 → 修复后）

| 项 | 修复前 | 修复后 |
|---|---|---|
| worker 持有 `SYSTEM_IDENTITY_PRIVATE_KEY` | 是 | **否**（仅 backend 签发端） |
| backend 强制私钥 | 部分 | `${SYSTEM_IDENTITY_PRIVATE_KEY:?}` |
| backend/worker `REDIS_URL` | 无强制 | `${REDIS_URL:?必须带密码}` |
| Redis 密码校验 | 无 | `validate_production` 强制（`_extract_redis_password`） |
| 生产 JWT iss/aud | 兼容放行 | 缺失/错误 → 401 |
| 备份加密 | 无（gzip 明文） | AES-256-CBC + PBKDF2 强制 |
| `BACKUP_ENCRYPTION_KEY` | 无 | 外部 Secret，缺失 `exit 9` 拒绝 |
| `pg_backup` cron 环境 | 不继承（密钥不可用） | `source /etc/cron.env` + 启动即验证 |
| 管道 pipefail | 无 | `set -o pipefail`（pg_dump 失败检测） |
| `.env.example` / `.env.production.example` | 无备份密钥 | 加入 `BACKUP_ENCRYPTION_KEY`（空占位） |

---

## 7. 未完成外部授权和部署事项（**不得改为 PASS**）

| 事项 | 状态 | 责任 |
|---|---|---|
| OAR Gate（上线准入门禁） | **BLOCKED** | 安全治理 |
| EV-EXT-01 ~ EV-EXT-07 | **NOT_VERIFIED** | 平台/集成 |
| RLS（行级安全）启用 | **BLOCKED** | DBA/安全 |
| `bage_ro_audit` 只读审计角色 | **BLOCKED** | DBA |
| n8n 工作流部署到运行实例 | **NOT_VERIFIED** | 运维 |
| docker-compose.prod 真实生产环境运行验证 | **NOT_VERIFIED** | 运维 |

> 上述事项为**独立授权/部署**，非 R1 代码修复范围；本报告**不**将其标记为 PASS。

---

## 8. 完成标准核对

| 标准 | 状态 |
|---|---|
| Alembic 单 head（0044） | 已通过（本地：`alembic heads` = 0044 唯一 head） |
| upgrade/downgrade/upgrade | 已通过（本地：`bage_r1_verify` upgrade→downgrade base→upgrade head 0044） |
| 后端全量测试 | 已通过（本地：全量 pytest `PYTEST_EXIT=0`，100% 通过；R1 31 项含在内） |
| 前端 tsc / Vitest / Next Build | 已通过（本地：tsc `TSC_EXIT=0`；Vitest 653 测试/30 文件；Next Build 37 静态页） |
| Ruff / Mypy（新增代码） | 已通过（新增 R1 测试文件 ruff/mypy clean；config.py ruff clean；改动源文件无新增错误） |
| CI 三 Job success | 已通过（run `52068394554`：Backend 1703 passed/9 skipped、Database Migrations、Frontend Checks 全部 success） |
| P0/P1 安全缺陷遗留 | **0**（R1 全部修复） |
| OAR/RLS/n8n 等外部事项改为 PASS | **未改**（保持 BLOCKED/NOT_VERIFIED） |

---

*报告生成：P4-M35-R1 安全加固评审。自动化证据来自本机模拟 CI 全新库（Docker PostgreSQL/Redis）+ 真实备份加密隔离恢复演练。*
