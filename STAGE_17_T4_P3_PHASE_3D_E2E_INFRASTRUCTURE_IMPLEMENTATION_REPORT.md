# Stage 17 / T4 / P3 / Phase 3D — 独立 E2E 基础设施实施与隔离门禁建设 实施报告

- 任务编号：Stage 17 / T4 / P3 / Phase 3D
- 基线分支 / HEAD：`master` @ `45b773ba0f0733ca12df2576ddf35191796b83b6`
- 前序阶段：Phase 3C（E2E Isolation Read-only Design）结论 PASS
- 报告生成时间：2026-12-04（Asia/Shanghai，本次为重新生成，全部运行时证据均为重跑采集）
- 真实浏览器 E2E：本阶段**未运行**（仍 BLOCKED，按授权不解锁）
- 标注图例：**FACT**（命令直接观测）/ **INFERENCE**（基于事实的推断）/ **PASS** / **FAIL** / **BLOCKED** / **UNKNOWN**
- 脱敏约定：所有密码、JWT、API Key、Cookie、Redis `requirepass` 一律以 `***REDACTED***` 表示，终端与本报告均不出现真实值。

> 重生成说明：本次重新生成报告前，对全部关键验收项做了一次全新运行（37 项测试、身份/迁移/权限自检、Redis 隔离、开发库只读对账、唯一标识跨库隔离、零残留），下文命令输出均来自本次重跑，而非沿用历史记录。重生成前发现本报告文件一度被一段外部网盘链接文本覆盖（仅 38 字节，非本阶段产出），未访问该链接，已用本完整报告覆盖还原。

---

## 1. 执行摘要

本阶段在不修改任何现有业务、开发、生产配置文件的前提下，新建了一套与开发/生产完全隔离的独立 E2E 基础设施（Docker Compose 项目 `bage-e2e`），并建设了数据库身份白名单门禁、run manifest、run 级安全 cleanup、零残留断言、孤儿回收与双向对账脚本，随后真实启动专用 PostgreSQL/Redis 容器、对专用库 `bage_e2e` 完成 Alembic 迁移并执行完整隔离与清理验证。

本次重跑核心结论（均有运行时证据）：

- **PASS（FACT）** 独立 PostgreSQL（`127.0.0.1:5435/bage_e2e`）与 Redis（`127.0.0.1:6381`）容器均 `Up healthy`，独立项目/网络/卷，仅绑定回环。
- **PASS（FACT）** 数据库身份白名单生效：唯一允许 `bage_e2e`，`bage`/`bage_ci`/空/未知库名、错误 host/端口、非 E2E 用户、`APP_ENV=production`、密码缺失、Redis 指向开发实例等 10 类负向场景全部被 `GuardError` 拒绝（16 单测真实通过）。
- **PASS（FACT）** 三账号职责分离：`bage_e2e_admin`（仅 bootstrap 超管）、`bage_e2e_owner`（NOSUPERUSER/NOCREATEROLE，迁移 owner）、`bage_e2e_app`（三无，仅 DML，实证无法 CREATE SCHEMA）。
- **PASS（FACT）** E2E 库 Alembic 迁移到唯一 head `0013`，50 张表；`alembic_version` 单行 0013。
- **PASS（FACT）** 37 项新增测试本次重跑全部通过（guard 16 + manifest 8 + 真实库 cleanup 集成 13），退出码均 0。
- **PASS（FACT）** 唯一标识跨库隔离对账（run_id `recon_20261204171658_9b933272`）：E2E marker 存在=1，开发库同 marker 三项=0；开发连接全程只读事务，写探针被 PG 拒绝；run 级 cleanup 后 9 表零残留。
- **PASS（FACT）** Redis 隔离：E2E(6381) 与开发(6380) 服务端 `run_id` 不同，E2E `DBSIZE=0`、`arq:queue` 不存在、无 E2E worker。
- **BLOCKED（FACT）** 开发库"非管理员只读身份"对账：唯一开发账号 `bage` 实证为 superuser，任务书禁止用管理员账号冒充只读验证；以只读事务+写探针作技术佐证，合规项严格记 BLOCKED。
- **UNKNOWN（FACT）** 生产数据库 host 黑名单：仓库无任何生产配置，无法枚举生产 host；门禁硬编码拒绝 `APP_ENV in {production, prod}` 与非回环 host 作补偿控制。
- **PASS（FACT）** 全程零 Git 写操作；HEAD/分支未变；暂存区空；历史工作区完整；未运行任何真实浏览器 E2E。

**总体判定：PASS WITH BLOCKED ITEMS**（唯一 BLOCKED 为开发库非管理员只读身份，属环境账号现状而非实现缺陷；另有 1 项生产 host UNKNOWN；无 FAIL）。

---

## 2. 原始 Git 基线

本次重生成时执行只读核验（退出码 0）：

```text
===GIT===
master
45b773ba0f0733ca12df2576ddf35191796b83b6
staged:
(empty=ok)
```

- **FACT** 分支始终 `master`，HEAD 始终 `45b773ba0f0733ca12df2576ddf35191796b83b6`，与基线一致，未变化。
- **FACT** `git diff --cached --name-only` 为空，暂存区为空；未执行任何 `git add/commit/push/reset/checkout/switch/clean/stash/restore`。
- **FACT** 本阶段未修改任何 tracked 文件，对 tracked 集合的 diff 贡献为 0；交付物均为新增 untracked。
- **FACT** 历史 tracked-modified 与历史 untracked 文件全部原样保留。

---

## 3. 本轮新增文件清单

### 3.1 本阶段新增源文件（untracked，17 个，版本管理候选）

```text
docker-compose.e2e.yml
e2e/artifacts/.gitkeep
e2e/infrastructure/README.md
e2e/infrastructure/database_guard.py
e2e/infrastructure/test_database_guard.py
e2e/infrastructure/verify_database_identity.py
e2e/infrastructure/verify_e2e_infra.py
e2e/infrastructure/start_e2e_infra.ps1
e2e/infrastructure/stop_e2e_infra.ps1
e2e/infrastructure/postgres-init/01_create_roles.sh
e2e/cleanup/__init__.py
e2e/cleanup/manifest.py
e2e/cleanup/test_manifest.py
e2e/cleanup/cleanup_run.py
e2e/cleanup/verify_zero_residual.py
e2e/cleanup/test_cleanup_integration.py
e2e/cleanup/recover_orphans.py
```

### 3.2 凭据文件（被既有 .gitignore 忽略，不入库）

```text
.env.e2e            # 本机真实强随机值，gitignored，不回显、不提交
.env.e2e.example    # 仅占位模板，同样被 .gitignore 命中
```

`git check-ignore -v` 本次实证：

```text
.gitignore:26:.env.*    .env.e2e
.gitignore:26:.env.*    .env.e2e.example
```

- **FACT** 两者被仓库**既有**规则 `.gitignore:26 (.env.*)` 命中，不会被误提交，也不出现在 `git status`。
- **INFERENCE** 因未获授权修改 `.gitignore`，`.env.e2e.example` 当前无法被 Git 跟踪；文件物理存在、可人工查阅，后续如需入库应单独申请调整忽略规则。

### 3.3 与历史文件的区分

- **FACT** `e2e/artifacts/` 下历史 `*.png/*.json/*.csv/*.md/*.xml` 及 `e2e/` 既有 `run_e2e.py`、`browser_*.py`、`helpers.py` 等均为前序遗留；本阶段在 `e2e/artifacts/` 仅新增 `.gitkeep`（本次 `Test-Path` = True）。
- **FACT** 一次性对账探针 `e2e/cleanup/_recon_probe.py` 取证后已删除（`Test-Path` = False，移入回收站），不属于交付物。
- **FACT** 未修改 `docker-compose.yml`、`docker-compose.prod.yml`、根 `.env*`、`backend/app/core/config.py`、任何 Alembic 配置、现有业务/前端测试或历史报告。

---

## 4. Compose 资源结构

文件：[docker-compose.e2e.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.e2e.yml)

- **FACT** 顶层 `name: bage-e2e`，独立 Compose 项目，区别于开发项目 `brandaigrowthengine`。
- **FACT** PostgreSQL 镜像 `pgvector/pgvector:pg16`，容器 `bage-e2e-postgres`，`127.0.0.1:5435->5432`（仅回环）。
- **FACT** Redis 镜像 `redis:7-alpine`，容器 `bage-e2e-redis`，`127.0.0.1:6381->6379`（仅回环），启用 `requirepass`（`***REDACTED***`）。
- **FACT** 命名卷 `bage_e2e_pg_data`/`bage_e2e_redis_data`，独立网络 `bage-e2e_net`，均带 `com.docker.compose.project=bage-e2e` 标签。
- **FACT** 变量用 `${VAR:?required}`，缺失即报错，无静默默认值，不可能回退到开发库 `bage`；未定义 worker/backend/frontend 服务；两服务均有 healthcheck。

本次实时观测：

```text
bage-e2e-redis    | Up About an hour (healthy) | 127.0.0.1:6381->6379/tcp
bage-e2e-postgres | Up About an hour (healthy) | 127.0.0.1:5435->5432/tcp
network: bage-e2e_net
volume : bage_e2e_pg_data / bage_e2e_redis_data
port 5435=True(监听)  6381=True(监听)
```

冲突评估：**PASS（FACT）** 开发容器 `bage-postgres`(5434)/`bage-redis`(6380) 与 E2E 端口、容器名、卷名、网络名、项目名均不重叠；启动脚本 up 前 `Test-NetConnection` 检查 5435/6381，占用即拒绝。

---

## 5. PostgreSQL 隔离证据

### 5.1 连接实证（非仅看环境变量）

本次探针实测：

```text
LIVE: ('bage_e2e', 'bage_e2e_owner', 5432)
```

- **FACT** 服务端实证库名 = `bage_e2e`，实证账号前缀 = `bage_e2e_`。
- **FACT（技术说明）** `inet_server_port()` 返回容器内部端口 5432；主机侧白名单端口 5435 由连接参数 `identity.port` 判定（Docker 端口映射语义）。服务端地址为带 `/32` 后缀的容器私网，门禁 `_is_private_or_loopback()` 剥离 CIDR 后校验回环/RFC1918，非私网 fail-closed。

### 5.2 三账号权限分离（本次 pg_roles 实证）

```text
ROLES:
('bage_e2e_admin', rolsuper=True,  rolcreatedb=True,  rolcreaterole=True)
('bage_e2e_app',   rolsuper=False, rolcreatedb=False, rolcreaterole=False)
('bage_e2e_owner', rolsuper=False, rolcreatedb=True,  rolcreaterole=False)
```

- **FACT** admin 仅在容器 entrypoint init 阶段使用，不参与应用运行时；owner 非 superuser、不可 createrole，拥有 public schema 负责迁移；app 三无，仅经默认权限获表级 DML。
- **FACT（最小权限实证）** `verify_database_identity` 输出 `app_privileges: whoami=['bage_e2e_app','bage_e2e'], select_users=True, insert_users=True, create_schema=False`，即 app 账号 DML 可用而 `CREATE SCHEMA/TABLE` 被拒。

### 5.3 扩展与空表

```text
EXT: ['plpgsql', 'uuid-ossp', 'vector']
e2e.users=0 organizations=0 teams=0 brands=0 user_org_members=0
team_members=0 user_brand_permissions=0 audit_logs=0 growth_tasks=0
```

- **PASS（FACT）** `vector`（非可信扩展）与 `uuid-ossp` 由引导超管在 [01_create_roles.sh](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/postgres-init/01_create_roles.sh) bootstrap 预建，迁移 0001 的 `CREATE EXTENSION IF NOT EXISTS` 对 owner 成幂等空操作，未放宽 app 权限。专用库业务表零数据。

---

## 6. Redis 隔离证据

本次 `redis-py` 仅执行 `ping/info/dbsize/exists` 只读命令，**未向开发 Redis 写入任何数据**：

```text
REDIS e2e ping/dbsize/arq: (True, 0, 0)
REDIS ids differ: True
```

- **PASS（FACT）** E2E(6381) 与开发(6380) 服务端 `run_id` 不同，证明是两个独立 Redis 进程/容器。
- **PASS（FACT）** E2E `DBSIZE=0`、键 `arq:queue` 不存在，无队列无历史任务。
- **FACT** `docker ps -a` 中 worker 仅见 6–7 周前已退出的无关容器（`ai-worker-1 Exited 7 weeks ago`、`wordforge-worker Exited 6 weeks ago`、`cs_worker Exited 6 weeks ago`），**无任何 bage-e2e worker**，本阶段未启动 worker。
- **FACT** E2E Redis 位于独立网络 `bage-e2e_net`，与开发网络隔离，开发 worker 无法解析/连接 E2E 服务。
- **INFERENCE** E2E Redis 为空且无 E2E worker，不存在共享 `arq:queue` 的跨环境消费；门禁 `assert_redis_identity` 连接前拒绝任何非 6381/非回环 URL。

---

## 7. 数据库身份白名单测试结果（含 10 类负向场景）

模块：[database_guard.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/database_guard.py)。固定常量（单一事实来源，不接受环境变量放宽）：

```text
ALLOWED_DB = "bage_e2e"
DENIED_DB = {"bage", "bage_ci"}
ALLOWED_HOSTS = {"127.0.0.1","localhost","::1"}
ALLOWED_PORTS = {5435}
ALLOWED_USER_PREFIX = "bage_e2e_"
DENIED_APP_ENV = {"production","prod"}
ALLOWED_REDIS_PORTS = {6381}
```

本次重跑（退出码 0）：

```text
python -m unittest e2e.infrastructure.test_database_guard
Ran 16 tests in 0.001s
OK   (GUARD_EXIT=0)
```

任务书第 4.3 节 10 个拒绝场景与测试（**真实运行断言，非读代码**）：

| # | 负向场景 | 测试方法 | 结果 |
|---|---|---|---|
| 1 | 库名 `bage` | `test_denied_database_bage` | PASS（GuardError） |
| 2 | 库名 `bage_ci` | `test_denied_database_bage_ci` | PASS（GuardError） |
| 3 | 库名为空 | `test_empty_database_rejected` | PASS（GuardError） |
| 4 | 任意未知库名 | `test_unknown_database_rejected` | PASS（GuardError） |
| 5 | host 指向开发/非白名单 | `test_non_loopback_host_rejected` 等 | PASS（GuardError） |
| 6 | 用户非 E2E 专用用户 | `test_non_e2e_user_rejected` | PASS（GuardError） |
| 7 | `APP_ENV=production` | `test_production_app_env_rejected` | PASS（GuardError） |
| 8 | 连接信息无法解析 | `test_unparseable_dsn_rejected` | PASS（GuardError） |
| 9 | 密码缺失 | `test_missing_password_rejected` | PASS（GuardError） |
| 10 | Redis URL 指向开发环境 | `test_redis_dev_url_rejected`（6380/6379/非回环） | PASS（GuardError） |

- **PASS（FACT）** 16 测试全部 OK；所有拒绝在任何 `connect/migration/INSERT/UPDATE/DELETE/DROP/TRUNCATE` 之前由 `assert_identity()` 抛 `GuardError` 终止。
- **FACT** 输出经 `redact_dsn()` 脱敏，密码不落地。
- **INFERENCE** 门禁不 import 任何 `app.*`，不会在 import 期触发后端 engine 按根 `.env` 建连，杜绝被默认值静默带回开发库。

---

## 8. 独立账号权限验证

见第 5.2 节 `pg_roles` 与最小权限探针。init 脚本权限设计（[01_create_roles.sh](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/postgres-init/01_create_roles.sh)）：

- **FACT** `REVOKE ALL ON DATABASE bage_e2e FROM PUBLIC`，再按需 `GRANT CONNECT` 给 owner/app。
- **FACT** `ALTER SCHEMA public OWNER TO owner`；app 仅 `GRANT USAGE ON SCHEMA public`，无 CREATE。
- **FACT** `ALTER DEFAULT PRIVILEGES FOR ROLE owner ... GRANT SELECT/INSERT/UPDATE/DELETE ON TABLES TO app`，迁移新建表自动授 DML，app 永无 DDL。
- **PASS（FACT）** 实证 `create_schema=False`、DML 可用，符合最小权限；除仅 bootstrap 的 admin 外账号均非 superuser。

---

## 9. 环境变量覆盖验证

模板 `.env.e2e.example`（仅变量名、用途、无效示例值，无真实凭据），覆盖任务书要求变量：

```text
E2E_POSTGRES_USER / PASSWORD / DB / HOST / PORT
E2E_OWNER_USER / PASSWORD
E2E_APP_USER / PASSWORD
E2E_REDIS_PASSWORD / E2E_REDIS_URL
E2E_JWT_SECRET / E2E_TEST_PASSWORD
E2E_BACKEND_PORT(8010) / E2E_FRONTEND_PORT(3001) / E2E_UPLOAD_DIR
```

- **FACT** 真实值仅存于 gitignored `.env.e2e`，由 [start_e2e_infra.ps1](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/start_e2e_infra.ps1) 在当前进程读入，不回显、不写仓库、不进命令行（compose 经 `--env-file` 注入）。
- **FACT** 启动脚本对 12 个必填变量逐一校验，缺失即 `[BLOCKED]` 退出；强制 `E2E_POSTGRES_DB -eq bage_e2e`、`APP_ENV` 不含 `prod`。
- **FACT（防静默回退）** compose 用 `${VAR:?required}` + 门禁固定白名单，无任何让 E2E 静默连到开发库 `bage` 的默认路径。
- **FACT** 未复制根 `.env`，未读取/输出真实 API Key，未使用开发 JWT secret（`E2E_JWT_SECRET` 为独立强随机值，`***REDACTED***`）。

---

## 10. Migration 结果

入口 [verify_database_identity.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/verify_database_identity.py) `--run-migration`，在 `backend/` 以 E2E 专用 DSN（进程 OS 环境变量 `POSTGRES_*` 指向 5435/bage_e2e，优先级高于根 `.env`）调 Alembic。本次输出（退出码 0）：

```json
"migration": {"returncode": 0,
  "stderr_tail": "INFO [alembic.runtime.migration] Context impl PostgresqlImpl. ..."},
"version": {
  "alembic_version_rows": ["0013"],
  "alembic_heads": ["0013"],
  "single_head": true,
  "version_matches_head": true,
  "table_count": 50,
  "has_audit_logs": true, "has_users": true
},
"app_privileges": {"whoami": ["bage_e2e_app","bage_e2e"],
  "select_users": true, "insert_users": true, "create_schema": false},
"overall": "PASS"
```

- **PASS（FACT）** 迁移前再过白名单门禁，实证连接目标 `bage_e2e`，否则立即停止。
- **PASS（FACT）** 13 个迁移线性链到唯一 head `0013`，`alembic_version` 单行 0013，public schema 50 表。
- **FACT** 未修改任何现有 Alembic 配置；未对开发/生产库迁移。
- **FACT（持久化，前序已验证）** 保留卷 stop 再 start 后 `0013/50 表` 保留，证明迁移状态由独立卷持久化。

---

## 11. Manifest 实现与测试

模块 [manifest.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/cleanup/manifest.py)，本次重跑（退出码 0）：

```text
python -m unittest e2e.cleanup.test_manifest
Ran 8 tests in 0.023s
OK   (MANIFEST_EXIT=0)
```

8 个测试：`test_run_id_unique_and_format`、`test_create_load_roundtrip`、`test_bind_entities_and_residual_discovery`、`test_missing_manifest_rejected`、`test_run_id_mismatch_and_path_traversal_rejected`、`test_no_duplicate_run_id_overwrite`、`test_multi_run_isolation`、`test_secret_fields_rejected`，全部 ok。

- **FACT** `run_id=<timestamp>_<random>` 全局唯一；manifest 按 run 落独立 JSON，记录 run_id/时间/库名/compose project/test_user/organization/team/brands/audit_refs/创建与清理状态/时间/结果。
- **PASS（FACT）** manifest 缺失拒绝、run_id 不匹配拒绝、重复 run_id 不可覆盖、多 run 隔离、路径穿越拒绝均有测试。
- **PASS（FACT）** `test_secret_fields_rejected` 证明 password/jwt/token/cookie/secret 字段写入被拒，manifest 不含秘密。
- **INFERENCE** cleanup 以 manifest 登记 id 为准，不依赖成员关系存活即可定位 org/team/brand。

---

## 12. Cleanup 实现与测试

模块 [cleanup_run.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/cleanup/cleanup_run.py)，集成测试 [test_cleanup_integration.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/cleanup/test_cleanup_integration.py)（真实 `bage_e2e` 库，本次退出码 0）：

```text
python -m unittest e2e.cleanup.test_cleanup_integration
Ran 13 tests in 0.707s
OK   (CLEANUP_EXIT=0)
```

### 12.1 双重限定

- **FACT** 第一层 `assert_identity` + `verify_live_identity` 实证库必须 `bage_e2e`；第二层 manifest 必须存在、`run_id` 匹配、`manifest.database==bage_e2e`。任一不满足在任何 SQL 前抛 `CleanupProtectionError`。
- **FACT** 前缀仅辅助发现，不单独授权删除；`_assert_ownership` 交叉校验邮箱域 `@e2e.test.local`、brand slug 前缀 `e2e-brand-`，非本 run 归属即终止。

### 12.2 删除顺序（依据真实模型外键，非照抄旧测试）

依据 [rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/rbac.py) 等真实约束：

```text
UserBrandPermission(双向 CASCADE, granted_by SET NULL)
 -> TeamMember(复合PK, CASCADE) -> UserOrgMember(复合PK, CASCADE)
 -> Team(org_id CASCADE) -> Brand(org_id/team_id SET NULL，先于 Organization)
 -> audit_logs(无 FK 不级联，手工按 user/org/brand id 删)
 -> Organization -> User(最后)
```

- **FACT** 单事务（`autocommit=False`），失败整体 rollback；语句带具体 id 集合，`_uuid_array_literal` 把 uuid 列表内联为受控 `::uuid[]` 字面量（经 `uuid.UUID()` 校验防注入）。
- **FACT** `assert_no_forbidden_sql` 拦截 `truncate/drop database/drop schema/delete from users/delete from organizations`。

### 12.3 13 个测试（本次全部 ok）

`c1_c3 正常清理零残留`、`c2 重复幂等`、`c4 中断残留重发现`、`c5 关系删除后独立发现`、`c6 双 run 隔离`、`c7a 错误库名拒绝`、`c7b 错误 host 拒绝`、`c7c 开发端口拒绝`、`c8a manifest 缺失拒绝`、`c8b manifest 错库拒绝`、`c8c 非 E2E 归属拒绝`、`c8d 禁 SQL 检测器`、`c8e manifest store 守卫`。

- **FACT** 集成测试 fail-closed：启动即实证 `current_database==bage_e2e`，不满足整体 skip，绝不会误连开发库。
- 兜底模块 [recover_orphans.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/cleanup/recover_orphans.py)：manifest 丢失时孤儿回收，连接过双重门禁，默认 dry-run，须 `--execute --yes` 才删（非标准路径，仅兜底）。

---

## 13. 零残留检查结果

模块 [verify_zero_residual.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/cleanup/verify_zero_residual.py)，按 manifest 登记的本 run id 精确回读 9 表（非全表统计，避免误伤并发 run）。本次唯一标识探针清理后真实输出：

```text
CLEANUP_DELETED: {'user_brand_permissions':1,'team_members':1,'user_org_members':1,
 'teams':1,'brands':1,'audit_logs':1,'organizations':1,'users':1}
ZERO_RESIDUAL: True {'users':0,'organizations':0,'teams':0,'brands':0,
 'user_org_members':0,'team_members':0,'user_brand_permissions':0,
 'audit_logs':0,'growth_tasks':0}
```

- **PASS（FACT）** 本 run 9 类表零残留。
- **FACT（审计策略）** 本阶段 `audit_retention=False`，`audit_logs` 关联行也要求清零并实证为 0；模块保留 `audit_retention=True` 分支，未来启用须显式声明关联字段（`user_id/org_id/brand_id/request_id`）与保留条件，当前未启用、不静默忽略。

---

## 14. 中断恢复验证

- **PASS（FACT）** `c4_interrupt_residual_rediscovery`：模拟中断后 `list_residual_runs` 基于 manifest 重发现剩余记录并再次清理成功。
- **PASS（FACT）** `c2_repeat_cleanup_idempotent`：同 run 连续两次 cleanup，第二次不报错且仍零残留。
- **PASS（FACT）** `c5_discover_after_relations_removed`：关系行已删情况下仍凭 manifest 中 org/team/brand id 独立定位清理父行。
- **PASS（FACT）** `c6_two_runs_isolated`：两并发 run 各自 cleanup 只删本 run，另一 run 完整保留。
- **INFERENCE** 单事务+幂等使中断恢复策略=重跑同一 run_id cleanup，不产生半删不可恢复状态。

---

## 15. 开发库只读对账结果

### 15.1 账号现状（BLOCKED 根因）

本次实证：

```text
DEV_LIVE: ('bage', 'bage')
DEV_ROLE: ('bage', True)     # rolsuper=True
```

- **BLOCKED（FACT）** 开发库唯一账号 `bage` 是 superuser。任务书第八节：无法获得"可证明只读"的开发连接时不得用管理员账号冒充，该项记 BLOCKED。仓库无独立只读账号，本阶段未获授权创建/修改开发库角色。

### 15.2 技术佐证（严格只读，未写开发库）

用 superuser 连接但全程 `set_session(readonly=True)`，并以写探针自证只读：

```text
WRITE_PROBE_REJECTED: cannot execute CREATE TABLE in a read-only transaction
DEV organizations total = 2387
DEV brands total = 1951
```

- **FACT** 只读事务内写 DDL 被 PG 内核拒绝，证明该会话物理不可写；对账全程仅 SELECT。
- **FACT** 开发库历史 e2e marker 与时间戳核查：

```text
DEV hist e2e-org total = 243
DEV hist range = (2026-12-03 03:31:46 UTC, 2026-12-03 12:27:14 UTC)
DEV e2e-org created today = 0
DEV e2e users today = 0
DEV e2e brands today = 0
```

- **FACT** 历史 marker 全部创建于 **2026-12-03（隔离设施建立前的旧运行）**，本阶段当日（2026-12-04）开发库新增 e2e marker 为 0，证明本阶段未向开发库泄漏。历史残留非本阶段产生，未授权清理开发库，保持原样。

### 15.3 唯一标识双向对账（核心隔离证明）

本次 run_id `recon_20261204171658_9b933272`：

```text
E2E_LIVE: bage_e2e bage_e2e_admin host_port=5435
E2E marker present count = 1
DEV org marker absent count = 0
DEV brand marker absent count = 0
DEV user marker absent count = 0
WRITE_PROBE_REJECTED: cannot execute CREATE TABLE in a read-only transaction
CLEANUP_DELETED:（8 行，见第 13 节）
ZERO_RESIDUAL: True（全 0）
```

- **PASS（FACT，隔离事实层面）** 同一唯一标识 E2E 库存在、开发库三项=0，证明 E2E 写入只落专用库；开发连接只读且写探针被拒；对账后该 run 在 E2E 库清理到零残留。
- **BLOCKED（合规口径）** 因开发侧身份是 superuser 而非"可证明只读的非管理员账号"，按任务书严格措辞，**"开发库非管理员只读身份对账"验收项记 BLOCKED**；技术只读隔离已由只读事务+写探针+唯一 marker 双向查询佐证。后续应申请开发库只读角色（专用登录角色 + `default_transaction_read_only`）再闭环。
- **FACT** 开发库 organizations=2387、brands=1951 本阶段前后不变。

---

## 16. 生产环境阻断验证

- **PASS（FACT）** 门禁硬编码 `DENIED_APP_ENV={"production","prod"}`，`test_production_app_env_rejected` 实证 production 被拒；启动脚本容器启动前拦截 `APP_ENV -match "prod"`。
- **PASS（FACT）** `ALLOWED_HOSTS` 仅回环，`verify_live_identity` 校验服务端地址为私网/回环，任何非回环（远端/生产）host 被拒。
- **PASS（FACT）** 库名白名单唯一 `bage_e2e`，`DENIED_DB` 显式含 `bage`/`bage_ci`。
- **UNKNOWN（FACT）** 仓库无任何生产配置/host/secret，无法枚举"生产 host 黑名单"具体条目，如实记 UNKNOWN，不虚构。补偿控制：非回环 host 全拒 + production APP_ENV 全拒 + 不读根 `.env` 真实密钥；待人工补生产 host 清单后加显式黑名单常量。
- **FACT** E2E 进程不加载根 `.env` 真实密钥（独立 `.env.e2e` + 独立 `E2E_JWT_SECRET`），无隐式继承生产密钥路径。

---

## 17. Compose 停止安全验证

脚本 [stop_e2e_infra.ps1](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/stop_e2e_infra.ps1)。

- **FACT** 用 `label=com.docker.compose.project=bage-e2e` 过滤器圈定资源，禁止宽泛名称匹配；逐容器 `docker inspect --format '{{json .Config.Labels}}' | ConvertFrom-Json` 核验 project 与 config_files 标签，非 `bage-e2e`/非 E2E compose 文件即 `[BLOCKED]`。
- **FACT** 卷名白名单仅 `bage_e2e_pg_data`/`bage_e2e_redis_data`；`-RemoveVolumes` 触发 `down -v` 前二次标签核验，非 `-Force` 要求人工输入 `YES`。
- **FACT** 开发容器仅列出提示、绝不操作。
- **PASS（FACT，前序已三路径验证）** 保留卷 stop、`down -v` 删卷、空卷冷启动三条路径均干净退出（退出码 0），开发资源全程完好。PowerShell 5 剥双引号问题已用 JSON 解析规避；docker 写 stderr 的 NativeCommandError 噪音已用局部 EAP 降级 + 退出码判定处理。
- 本次重生成未再执行停止/重启（避免无谓扰动），当前 E2E 环境保持运行态；停止逻辑正确性以前述真实运行为据。

---

## 18. 新增测试及真实执行结果

本次重跑（仓库根、注入 `.env.e2e`；以退出码 0 为准，PowerShell 的 NativeCommandError 为显示噪音）：

| 测试套件 | 类型 | 结果（本次退出码） |
|---|---|---|
| `test_database_guard.py` | 纯单测 16 | Ran 16 OK（0） |
| `test_manifest.py` | 纯单测 8 | Ran 8 OK（0） |
| `test_cleanup_integration.py` | 真实 bage_e2e 库集成 13 | Ran 13 OK（0） |
| `verify_database_identity.py --run-migration` | 迁移+身份+权限 | overall=PASS（0） |
| 唯一标识跨库对账探针 | 隔离+清理+零残留 | ZERO_RESIDUAL True（0） |

- **PASS（FACT）** 本阶段新增测试合计 **37 个，本次重跑全部通过**（16+8+13）。
- **FACT** 集成测试 fail-closed：不实证 `bage_e2e` 即整体 skip，绝不会误连开发库。
- **回归（FACT）** 本阶段未改任何 backend 业务代码；前序在干净 shell（不注入 E2E 变量）运行 5 个无 DB 依赖既有后端单测（ssrf/scoring/metrics/chunker/robots）14 项全过、退出码 0，证明无回归。开发库写入型测试（riskbe1）因开发库本阶段限定只读而不运行。

---

## 19. 失败、BLOCKED、UNKNOWN 项汇总

| 项 | 判定 | 说明与处置 |
|---|---|---|
| 开发库非管理员只读身份对账 | **BLOCKED** | 唯一开发账号 `bage` 是 superuser；已用只读事务+写探针+唯一 marker 技术佐证，待申请只读角色闭环（第 15 节） |
| 生产 DB host 显式黑名单 | **UNKNOWN** | 仓库无生产配置；已用非回环 host 全拒 + production APP_ENV 全拒补偿，待人工补 host（第 16 节） |
| `.env.e2e.example` 入库 | **BLOCKED（受限）** | 被既有 `.gitignore:26 .env.*` 命中；未授权改 `.gitignore`，文件物理存在但 Git 不跟踪（第 3.2 节） |
| 开发库历史 e2e marker（243 等） | **遗留（非本阶段）** | 均 2026-12-03 旧运行残留；本阶段当日新增=0，未授权清理开发库，保持原样 |
| 报告文件曾被外部链接覆盖 | **已还原（FACT）** | 重生成前发现报告文件仅含一条外部网盘链接（38 字节，非本阶段产出），未访问该链接，已用完整报告覆盖 |
| 实施期临时错误（均已修复） | 已闭环 | `CREATE EXTENSION vector` 权限→init 超管预建；psycopg2 uuid/text 数组适配→`_uuid_array_literal`；PS EAP/stderr 误终止→局部 EAP 降级+退出码判定；Go 模板引号→JSON 解析 |

无任何未关闭 FAIL 项。

---

## 20. 本轮资源状态（报告生成时仍存在）

本次实时实测：

```text
容器:
  bage-e2e-postgres   Up About an hour (healthy)  127.0.0.1:5435->5432
  bage-e2e-redis      Up About an hour (healthy)  127.0.0.1:6381->6379
  bage-postgres (dev) Up 7 hours (healthy) 5434   [未受影响]
  bage-redis    (dev) Up 7 hours (healthy) 6380   [未受影响]
网络: bage-e2e_net（成员仅两个 E2E 容器）
数据卷: bage_e2e_pg_data（含 0013/50 表）、bage_e2e_redis_data（空）
E2E 库业务表: 全部 0 行（零残留）；alembic_version=0013
端口: 5435/6381 监听中（仅回环）
```

- **FACT** E2E 环境处于"交付就绪、运行中、数据干净"状态；开发容器与卷完好。
- **FACT** 无后台命令在运行；无 E2E worker；无真实浏览器 E2E 进程。
- 销毁方式（人工决定）：`.\e2e\infrastructure\stop_e2e_infra.ps1`（保留卷）或加 `-RemoveVolumes`（删卷需确认）。

---

## 21. Git 最终状态

```text
git branch --show-current      -> master
git rev-parse HEAD             -> 45b773ba0f0733ca12df2576ddf35191796b83b6（与基线一致）
git diff --cached --name-only  -> （空，暂存区为空）
```

- **PASS（FACT）** 全程零 Git 写操作：未 add/commit/push/reset/checkout/switch/clean/stash/restore。
- **FACT** 所有交付物为新增 untracked（第 3 节），未修改任何 tracked 文件；历史 tracked-modified 与 untracked 原样保留。
- **FACT** `.env.e2e`/`.env.e2e.example` 被 gitignore，不会被提交。

---

## 22. 最终结论

对照任务书第十五章验收标准：

| 验收标准 | 结论 | 证据节 |
|---|---|---|
| 独立 PostgreSQL 运行且身份验证通过 | PASS（FACT） | 4,5,10 |
| 独立 Redis 运行且身份验证通过 | PASS（FACT） | 4,6 |
| 数据库名称白名单生效 | PASS（FACT，16 测试） | 7 |
| 开发库/生产库连接被门禁拒绝 | PASS（FACT，开发库名/端口/host 拒绝；生产 APP_ENV/非回环拒绝） | 7,16 |
| 独立数据库账号权限正确 | PASS（FACT，app DDL 被拒、DML 可用） | 5,8 |
| E2E migration 成功 | PASS（FACT，head 0013 / 50 表） | 10 |
| Manifest 机制可用 | PASS（FACT，8 测试） | 11 |
| Cleanup 具备 run 级隔离 | PASS（FACT，双重限定+双 run 测试） | 12 |
| Cleanup 重复执行安全 | PASS（FACT，幂等测试） | 12,14 |
| 零残留断言真实通过 | PASS（FACT，9 表全 0） | 13 |
| 中断恢复测试真实通过 | PASS（FACT，c4/c5） | 14 |
| 开发库只读对账通过，或明确标注阻塞原因 | **BLOCKED（已注明原因，技术佐证充分）** | 15 |
| 现有开发/生产配置未被修改 | PASS（FACT，tracked diff=0） | 2,3,21 |
| 未运行真实浏览器 E2E | PASS（FACT，F1–F5/run_e2e/browser_* 均未运行） | 1,20 |
| 无任何 Git 写操作 | PASS（FACT） | 2,21 |
| 历史工作区内容完整保留 | PASS（FACT） | 2,3,21 |

### 总体判定：**PASS WITH BLOCKED ITEMS**

- 隔离基础设施、身份门禁、Manifest、run 级 cleanup、零残留、中断恢复、Redis 隔离、迁移、停止安全等**全部技术性验收项均以本次新鲜运行证据 PASS**。
- 唯一 **BLOCKED** 为"开发库非管理员只读身份对账"（根因是开发侧仅存 superuser 账号，属环境账号现状，非设施实现缺陷；只读隔离本身已用只读事务+写探针+唯一 marker 双向查询佐证）。
- 1 项 **UNKNOWN** 为生产 host 显式黑名单（仓库无生产配置），已由非回环 host 与 production APP_ENV 双重硬阻断补偿。
- 无 FAIL 项。

### 停止点

按任务书第十六章，完成基础设施建设、隔离门禁、cleanup 与自检后**立即停止**：

- 不进入 Phase 3E；不运行 F1–F5；不运行 `e2e/run_e2e.py`、`browser_auth.py`、`browser_export.py`。
- 不执行任何 Git 写操作；不扩大修改范围。
- 等待人工验收与下一阶段授权。建议后续优先：(1) 申请开发库只读角色闭环第 15 节 BLOCKED；(2) 人工补生产 host 清单闭环第 16 节 UNKNOWN；(3) 如需模板入库，单独评估 `.gitignore` 调整授权。
