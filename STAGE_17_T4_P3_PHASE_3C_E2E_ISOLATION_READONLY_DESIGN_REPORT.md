# Stage 17 / T4 / P3 / Phase 3C — 独立 E2E 测试环境只读调查与实施设计报告

- 任务编号：Stage 17 / T4 / P3 / Phase 3C（独立 E2E 测试环境建设前置调查与实施设计）
- 调查日期：2026-12-04（Asia/Shanghai）
- 代码基线：Branch `master` @ `45b773ba0f0733ca12df2576ddf35191796b83b6`
- 前序阶段：Phase 3B — RISK-FE-1 ProtectedRoute（结论 PASS WITH FOLLOW-UP，遗留：真实浏览器 E2E 因数据库隔离不足 BLOCKED）
- 本轮性质：**只读调查与设计**。未创建/删除/修改任何数据库、Redis、配置或代码；未启动服务；未执行 migration / cleanup / E2E；未做任何 Git 写操作；未安装依赖。
- 标注约定：**FACT** = 有代码或命令证据；**INFERENCE** = 基于证据的推断（写明依据）；**UNKNOWN** = 当前无法确认（写明卡点）。
- 脱敏约定：报告不输出任何密码、JWT secret、API key、Cookie、Authorization、完整凭据；DSN/URL 仅写脱敏结构与变量名。

---

## 1. 执行摘要

**核心结论：当前不具备安全运行真实浏览器 E2E 的条件，答案是否定的。**

三条硬证据链：

1. **数据库无隔离机制**（FACT）：后端只有一组 `POSTGRES_*` 配置，库名默认值硬编码为 `bage`（[config.py:30](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L30)），全仓无任何 `TEST_DATABASE_URL` 或按环境切库逻辑；pytest 与 e2e 经后端 API 最终都落到本地 dev 库 `127.0.0.1:5434/bage`。
2. **Redis 与 worker 全共享**（FACT）：单一 `REDIS_URL`（[config.py:34](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L34)），arq 队列名不可配置（默认 `arq:queue`），无环境前缀、无 db index 区分；同 DSN 启动的 worker 会无差别消费 dev 与 E2E 任务。
3. **E2E 套件「只造不删」**（FACT）：`e2e/` 目录不存在任何 cleanup / DELETE / 残留检查 / run manifest；测试账号、组织、团队、品牌与审计日志会永久累积，无零残留断言、无中断恢复机制。

**推荐方向（仅推荐，不实施）**：方案 C（Docker Compose 临时 E2E 环境，独立 PG + Redis 容器、独立网络/卷/端口/库/凭据），并配套新增 E2E 专用 cleanup 与库名白名单门禁。理由见第 8、9 节。

**关键裁决速览**：

| 问题 | 结论 |
| --- | --- |
| 现在能否安全跑真实浏览器 E2E | **否（BLOCKED）** |
| pytest 默认连哪个库 | dev 库 `127.0.0.1:5434/bage`（与开发同库） |
| e2e/run_e2e.py 数据写到哪 | 自身不连库，经后端 API 写入后端所连的 `bage` 库 |
| 配置缺失时回退 | 库名恒回退 `bage`；host/port 再缺失则回退 `127.0.0.1:5432/bage` |
| E2E 是否有数据清理 | 无（零清理能力，仅靠命名前缀隔离） |
| worker 是否 E2E 必需 | 登录/鉴权/页面挂载非必需；异步任务类用例必需 |

---

## 2. Git 基线与工作区状态

### 2.1 基线命令与结果（FACT）

命令（cwd 仓库根，退出码均 `0`）：

```powershell
git branch --show-current          # -> master
git rev-parse HEAD                 # -> 45b773ba0f0733ca12df2576ddf35191796b83b6
git diff --cached --name-only      # -> (空)
(git diff --cached --name-only | Measure-Object).Count  # -> 0
git status --porcelain
```

- 当前分支 `master`，HEAD 与任务书指定基线完全一致。
- 暂存区为空（staged 计数 0），本轮无任何 Git 写操作。

### 2.2 工作区构成（FACT，区分历史遗留与本轮）

- **tracked modified（22 个，全部为历史阶段遗留，本轮零改动）**：
  - 后端 2 个：`backend/app/auth/middleware.py`、`backend/app/auth/resolver.py`（前序 RISK-BE-1 遗留）。
  - 前端 20 个：`package.json`、`package-lock.json`、`src/lib/api.ts`、`src/lib/auth.ts`、`src/app/login/page.tsx`，以及 Phase 3B 接入守卫的 15 个页面 `page.tsx`。
- **untracked（历史新增，本轮未触碰）**：多份 `STAGE16_*` / `STAGE_17_*` 报告 md、`frontend/src/**/__tests__/`、`frontend/src/components/protected-route.tsx`、`frontend/vitest.config.ts`、`backend/scripts/`、`backend/tests/test_risk_be1_*.py`、`e2e/` 全套脚本与 `e2e/artifacts/` 等。
- 与 Phase 3B 报告中的工作树状态**一致**：本轮调查未新增/修改/删除任何上述文件，唯一新增物为本报告（见第 15 节）。
- **INFERENCE**：HEAD 与预期基线一致、暂存区为空，满足继续只读调查的前提；不存在需要中止的基线漂移。

### 2.3 服务端口只读探测（FACT）

命令（退出码 `0`）：

```powershell
foreach ($p in 5434,8000,3000,6380) {
  Test-NetConnection -ComputerName 127.0.0.1 -Port $p -WarningAction SilentlyContinue
}
```

脱敏结果：`PORT 5434 up=True`（PostgreSQL）、`PORT 6380 up=True`（Redis）、`PORT 8000 up=False`（后端未运行）、`PORT 3000 up=False`（前端未运行）。与 Phase 3B 末态一致。

> 本轮未对 PostgreSQL 做任何连接列举/写验证。任务书要求「仅在已确认只读连接时才可列库」，当前无法从仓库证明一个具备只读身份的连接通道，故**未执行库列举，该项记为未开展（非 BLOCKED 故障，而是主动不冒险）**。

---

## 3. PostgreSQL 配置与连接调用链

### 3.1 配置来源与默认值（FACT）

- 配置类 [config.py:22-34](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L22-L34)：pydantic-settings v2（`BaseSettings`，无 `env_prefix`，`extra="ignore"`）。
  - `app_env="dev"`（:25）；`postgres_user="bage"`（:28）、`postgres_password` 为 dev 常量（:29，值不展开）、`postgres_db="bage"`（:30）、`postgres_host="127.0.0.1"`（:31）、`postgres_port=5432`（:32，**代码默认是 5432，不是 .env 的 5434**）。
- env 文件发现 [config.py:11-19](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L11-L19)：先找 `CWD/.env`，再找 `../.env`，否则回退 CWD 路径。
- 单例 [config.py:126-131](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L126-L131)：`@lru_cache get_settings()`，模块导入即生成全局 `settings`。
- DSN 拼接 [config.py:52-57](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L52-L57)：property 生成 `postgresql+psycopg2://USER:***@HOST:PORT/DB`。
- 驱动（FACT）：`backend/requirements.txt` 仅 `psycopg2-binary`；全仓无 `asyncpg` / `create_async_engine`，纯同步。

### 3.2 engine / session（FACT）

- [backend/app/db/session.py:16-22](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/db/session.py#L16-L22)：模块级 `create_engine(settings.database_url, pool_pre_ping=..., pool_size=10, max_overflow=20)`，import 即建池（懒连接，不立即握手）。
- 同文件 :24 `SessionLocal = sessionmaker(bind=engine)`；:27-32 `get_db()` 生成器依赖。

### 3.3 环境识别与「是否切库」（FACT + INFERENCE）

- `is_production` 仅认 `prod/production`（[config.py:98-100](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L98-L100)）；`validate_production()`（:102-123）只校验 JWT/APIKey/RBAC/CORS，**不切换数据库**。
- 全仓搜索无任何按 `app_env` 更换 DSN 的分支。
- **INFERENCE**：`APP_ENV` 只影响安全闸门（生产 fail-closed），数据库永远由同一组 `POSTGRES_*` 决定，dev/test 不会自动换库。

### 3.4 测试库 / 自动建库 / 迁移 / 清理（FACT）

- 全仓无 `TEST_DATABASE_URL`；`backend/pytest.ini` 仅 `testpaths/pythonpath/addopts` 三行，无 env 设置。
- `backend/tests/conftest.py` 只 import `SessionLocal` 做限流重置与固定 UUID 品牌 seed，无 setenv/dotenv/monkeypatch 改库，无 transaction rollback、无独立测试库、无 `create_all/drop_all`。
- Alembic：`backend/alembic.ini` 无 `sqlalchemy.url`；`backend/alembic/env.py:13` 用 `settings.database_url` 动态注入；CI 在 `.github/workflows/ci.yml` 显式 `alembic upgrade head`，**pytest 内不自动迁移**；应用无 lifespan/startup 迁移钩子（`app/main.py` 只注册中间件与路由）。
- 全仓无 `create_all` / `CREATE DATABASE`；现网测试无 TRUNCATE/DROP；仅两个 riskbe1 测试在 finally 做 ORM 行级物理删除（见第 6 节）。
- 环境保护闸门只存在于 `test_risk_be1_*.py`（断言 `app_env != production` 且 host 为回环），**不在全局 conftest**；无库名白名单、无迁移前环境校验。

### 3.5 配置优先级与回退（FACT + INFERENCE）

- pydantic-settings 2.5.2 优先级：**进程环境变量 > .env 文件 > 字段默认值**。
- dev `docker-compose.yml:9-13`：PG 容器 `POSTGRES_DB` 默认 `bage`，主机映射 `127.0.0.1:5434:5432`，卷 `bage_pg_data`。
- **INFERENCE（回退路径）**：
  - 只要 `POSTGRES_DB` 在环境变量与 .env 中同时缺失，库名必然回退硬编码 `bage`——**任何缺失组合都不会指向独立测试库**。
  - 若 host/port 也缺失，进一步回退 `127.0.0.1:5432/bage`（注意端口 5432 与当前 dev 的 5434 不同）。
  - 仓库内不存在测试级 DSN 覆盖，不额外注入环境变量就无法把测试导向独立库。
- **UNKNOWN**：机器级 shell 是否存在全局 `POSTGRES_*` 变量无法从仓库确认；这会改变最终解析结果，实施前必须在目标进程内实测。

### 3.6 最终连接数据库裁决（INFERENCE，基于 3.1–3.5 调用链）

| 执行路径 | 最终连接（本机现状） | 依据 |
| --- | --- | --- |
| `pytest`（cwd=backend） | `postgresql+psycopg2://bage:***@127.0.0.1:5434/bage`（dev 库，与开发同库） | 父目录发现根 `.env` 生效，无测试库覆盖 |
| `e2e/run_e2e.py` | 脚本自身零 DB 连接；HTTP 打 `E2E_BACKEND_BASE`（默认 `http://127.0.0.1:8000`），由该后端进程读根 `.env` 写入 `127.0.0.1:5434/bage` | `e2e/` 无 sqlalchemy/psycopg 导入；helpers 延迟 import settings 仅为取 JWT secret |
| CI | 由流水线环境变量改为独立 `bage_ci` 库（ci.yml 内 service container） | 与本地不同，CI 已有一次性隔离 |

**结论：本地两条测试路径在不注入覆盖变量时，都会读写 dev 库 `bage`，不满足隔离前提。**

---

## 4. Redis / Worker 隔离分析

### 4.1 配置与队列（FACT）

- 唯一字段 `redis_url="redis://127.0.0.1:6379"`（[config.py:34](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L34)）；根 `.env` / `.env.example` 覆盖为 `redis://127.0.0.1:6380`，URL 无 db index、无密码。
- worker 薄壳 `workers/main.py`，真实定义在 `backend/app/worker/queue.py:95-106`：`redis_settings = RedisSettings.from_dsn(settings.redis_url)`；**未定义 `queue_name` → arq 默认 `arq:queue`**；functions 五个：`process_document / run_website_audit / run_ai_test_task / generate_content_asset / run_growth_agent`；`max_tries=3, retry_jobs=True`。
- 入队端 `queue.py:23-63`：五个 enqueue 函数各自 `create_pool(get_redis_settings())` + `enqueue_job(名称, id)`，与 worker 共用同一 DSN、同一默认队列，**队列名不可单独配置**，且无 try/except 兜底（Redis 不可达直接抛 ConnectionError → 接口 500）。
- 入队调用点：`routers/knowledge.py`、`website_audits.py`、`ai_tests.py`、`content.py`、`growth.py` 的写端点。

### 4.2 缓存 / 命名空间 / db index（FACT + INFERENCE）

- 业务无自定义 Redis 缓存：`core/rate_limit.py` 是纯进程内存限流（key 形如 `brand:{id}:...`，无环境前缀）；`routers/health.py` 仅 `ping()`。
- 全仓无 `redis://.../N` 形式 URL，所有环境默认 db0；测试不切 redis db。
- **INFERENCE**：本地 dev/E2E 同实例、同 db0、同队列名、同 key namespace；不存在 db index 隔离机制。仅靠 db index 也无法隔离，因为入队与消费共享同一 `arq:queue` 名称且不可分别配置。

### 4.3 worker 误连与跨环境消费（FACT + INFERENCE）

- 本地启动命令 `python -m arq app.worker.queue.WorkerSettings`（README），主机进程继承根 `.env` → 连 6380 dev Redis；dev `docker-compose.yml` **无 worker 服务**；prod compose 的 worker 同命令、`REDIS_URL=redis://redis:6379`。
- worker 无环境过滤。**INFERENCE**：任何以同一 REDIS_URL 启动的 worker 会无差别消费队列中的 dev/E2E 任务（跨环境消费条件成立）。
- 两份 compose 的 redis：dev 暴露 `127.0.0.1:6380:6379`、卷 `bage_redis_data`、appendonly、无密码；prod 不发布主机端口、卷 `redisdata_prod`；均无 db index、无密码变量。

### 4.4 隔离缺口裁决

| 判断项 | 本地现状 | 说明 |
| --- | --- | --- |
| 共享同一实例 | 成立 | 单一 6380 容器、单一 REDIS_URL |
| 共享队列名 | 成立 | 全局默认 `arq:queue`，不可分别配置 |
| 共享 key namespace | 成立 | 无 APP_ENV 前缀、无 db index，全 db0 |
| worker 跨环境消费 | 条件成立 | 同 DSN worker 启动即无差别消费，代码无环境路由 |
| 既有 E2E 专用 Redis | 不存在 | 两份 compose / scripts / e2e / .env.example 均无；唯一可销毁形态是 CI 临时 service container |

**INFERENCE（对 E2E 的含义）**：当前浏览器套件因 mock 了 growth 且不触碰知识/审计/AI 写接口，Redis 污染面暂时较小；但后端 pytest 已真实入队，未来 E2E 一旦覆盖异步链路，任务会写入 dev Redis 并可能被 dev worker 消费、副作用落入 dev 库。需要独立 Redis 实例（或「独立 db + 独立 queue_name + key 前缀」组合，单 db index 不足）。

---

## 5. E2E 测试基础设施分析

### 5.1 编排与配置（FACT）

- 无 `e2e/conftest.py`、无 `backend/conftest.py`、无 `pyproject.toml`、无 `playwright.config.*`；Playwright 全用 **sync API**、`chromium.launch(headless=True)`（`run_e2e.py:47-53`、`browser_auth.py`）。
- 总编排 [run_e2e.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/run_e2e.py)：preflight（:35-61）探前端 `/login`、后端 `/ready`、chromium；不可达即写 `artifacts/e2e_results.json` 并 `return 2`（:68-73）；顺序执行 E2E-09 单测 → browser_auth → browser_export；FAIL/BLOCKED 退出码 1（:118）。**开始/结束均无 DB 残留检查或清理钩子。**

### 5.2 账号 / 密码 / 真实接口（FACT）

- 唯一标识：`RUN_TAG=时间戳%Y%m%d%H%M%S`（helpers.py:34）；用户名 `e2e_<RUN_TAG>_<hex8>`（:102-103）；邮箱 `<uname>@e2e.test.local`（:109）。
- 口令：优先环境变量 `E2E_TEST_PASSWORD`，否则进程内随机 `E2e-<uuid10>-pw`（:30-32）；**e2e/ 编排链内零硬编码密码**。但旁路手工脚本 `backend/scripts/e2e_local.py:18,27` 存在硬编码口令（不在 e2e/ 编排链内）。
- 注册走真实 `POST /api/v1/auth/register`（:118，失败即 RuntimeError）；登录真实 `POST /auth/login`（:131）；刷新 `POST /auth/refresh`（auth.py:131-148）。
- 注册级联（后端 auth.py:73-91）：建 Organization + UserOrgMember(org_admin) + 默认 Team + TeamMember；建品牌（brands.py:60-69）让创建者获 UserBrandPermission `brand_manager`。
- 角色降级 `downgrade_to_viewer`（helpers.py:191-203）：org/team/brand 三层 RBAC upsert。
- token 铸造 mint_access_token（:223-250）支持短寿命/过期，密钥取后端同配置（不打印）；注入键名 localStorage `bage.access_token/refresh_token/bage.user`、cookie `bage_access`（:41-44, 257-276）。

### 5.3 异步任务与审计（FACT + INFERENCE）

- 当前浏览器 E2E 只触 auth/brands/rbac/reports-export（同步），enqueue 仅在 ai_tests/content/growth/knowledge/website_audits；browser_auth 对 growth 的调用被 `page.route` mock，**不触发真实入队**。
- 审计中间件 `core/audit.py:46-87` 每请求写一条 AuditLog（仅跳过 /health 等）；注册/登录/品牌/RBAC 全部留审计。审计表 user_id/brand_id 为普通 UUID 列、无 FK（`models/billing.py:90-91`），不阻塞删除但也**不会被级联清理**。

### 5.4 关键能力小结

- FACT：E2E 设施具备带标识注册、真实登录、短寿命/过期 token、localStorage+cookie 注入、viewer 三层级降级、429 退避（helpers http 重试）。
- FACT：E2E 仅通过 `E2E_FRONTEND_BASE / E2E_BACKEND_BASE / E2E_TEST_PASSWORD` 三个环境变量调 URL 与口令，**没有任何指向独立 DB/Redis 的变量**。

---

## 6. cleanup 安全性分析（含 Phase 1B 历史问题核查）

### 6.1 e2e/ 套件：无清理能力（FACT）

- 全目录搜索无 cleanup / DELETE 调用（仅命中注释与 artifacts JSON）；无 manifest、无 id 清单落盘、无残留检查；RUN_TAG 是进程级，中断后无发现/恢复机制。
- **INFERENCE**：e2e 是「只造不删」设施，`e2e_*` 用户 / org / team / brand / 审计日志永久累积，仅靠 RUN_TAG+uuid 保证不冲突，无对账。零误伤（因为根本不删），但也零回收。

### 6.2 Phase 1B 历史问题：关系删除后能否独立清理（FACT）

后端 riskbe1 测试提供了闭环清理范本（e2e/ 本身无此能力，问题在 e2e 层面为「无此机制」）：

- `test_risk_be1_primary_role_fix.py:184-199` 注释明确历史孤儿 org 泄漏；修复后 org 发现 = 成员反查 **∪ 名称前缀独立扫描** `Organization.name LIKE 'org_riskbe1_%'`；team/brand 再按 org 归属独立发现（:209-213），**不依赖成员关系存活**。
- 级联定义 `models/rbac.py:47,94,106,117` 为 `ondelete=CASCADE`；`models/brand.py:33-34` Brand.org/team 为 SET NULL；注释指出 ORM `delete()` 不走 DB ON DELETE，故显式按序删。
- 删除顺序（:205-238）：UserBrandPermission → TeamMember → UserOrgMember → Team → Brand → Organization → User，单事务 commit；零残留断言（:271-276，四类计数全 0）。
- **FACT 裁决**：在 riskbe1 后端测试中，「用户关系被删除后仍能独立发现并清理 org/team/brand」**已通过前缀独立扫描修复并验证**；但该能力**未移植到 e2e/ 套件**。

### 6.3 13 项 cleanup 子问题裁决

| # | 子问题 | e2e/ 套件 | riskbe1 后端测试 |
| --- | --- | --- | --- |
| 1 | 唯一 E2E 标识 | 是（e2e_RUN_TAG_hex） | 是（riskbe1_ 前缀+uuid） |
| 2 | 密码注入 | 是（env 优先，否则随机） | 部分（模块常量，非 env） |
| 3 | 硬编码密码 | e2e 内否；旁路 e2e_local.py 是 | 是（测试常量） |
| 4 | 真实接口 | 是（全 HTTP） | 是（TestClient 真实路由） |
| 5 | 创建 org/team/brand | 是 | 是 |
| 6 | 触发异步任务 | 否（growth 被 mock） | 否 |
| 7 | 写审计日志 | 是，且不清理 | 是，清理不含 audit_logs |
| 8 | 清理定位方式 | 无清理 → N/A | 成员反查 ∪ 前缀 ∪ org 归属 |
| 9 | 关系删后独立清理 | **否（无此机制）** | 是（org 前缀独立扫描） |
| 10 | 误伤非 E2E 数据 | 否（不删） | 部分（限前缀但跨 run 通杀） |
| 11 | 零残留断言 | **否** | 是（计数全 0） |
| 12 | 重复执行安全 | UNKNOWN（不清理；唯一约束使重跑只累积） | 是（幂等 delete+前缀扫描） |
| 13 | 中断残留发现 | **否（无 manifest/run 对账）** | 部分（前缀 LIKE 可发现同族） |

**INFERENCE**：未来 E2E 环境必须新建一套 cleanup，且应复用 riskbe1 已验证的「前缀独立扫描 + 显式按序删除 + 零残留断言」模式，并补上 run tag 级清单与中断残留发现，而非依赖成员关系反查。

---

## 7. 服务启动链路分析

### 7.1 后端（FACT）

- 容器 `backend/Dockerfile:17-19`：EXPOSE 8000，CMD `uvicorn app.main:app --host 0.0.0.0 --port 8000`（无 reload/gunicorn）；本地 README/OPERATIONS 用带 `--reload` 的 uvicorn，需 `PYTHONPATH=backend`。
- 无 lifespan/on_event；`app/main.py:39-118` create_app 仅做日志、`validate_production()`（失败即 raise 拒启动）、中间件与路由；DB 在 import 期建池；无启动迁移/种子/Redis 连接；`/ready` 按需探 PG+Redis，失败仅报 degraded 不阻启动。
- dev `docker-compose.yml` **只有 postgres/redis 两个服务，无 backend/worker、无 env_file、无 depends_on**（:2 注释说明应用跑在主机 venv）；backend/worker 仅存在于 prod compose。

### 7.2 前端（FACT）

- `frontend/package.json`：`dev`/`start` 均 `-p 3000`。
- API base 变量名 `NEXT_PUBLIC_API_BASE`，三处硬编码兜底 `http://127.0.0.1:8000`：`next.config.mjs:4`、`src/lib/api.ts:4`、`src/lib/auth.ts:106`；`.env.local` 同值；Dockerfile 构建期 ARG 注入（NEXT_PUBLIC_* 构建时内联）。

### 7.3 CORS / Cookie / JWT / RBAC_STRICT（FACT）

- CORS：`cors_origins_raw` 默认含 `localhost:3000` 与 `127.0.0.1:3000`（config.py:92）；逗号切分**精确匹配无正则**（:94-96）；`allow_credentials=True`，expose Content-Disposition；预检由 auth middleware 识别后透传给内层 CORSMiddleware。
- Cookie：后端**从不 set_cookie**（认证纯 Bearer/X-API-Key）；cookie 由前端写 `bage_access`，path=/、SameSite=Strict、max-age 7d、Secure 仅 https（auth.ts:35-37）。**INFERENCE**：127.0.0.1 跨端口同站（端口不参与 site 判定），且 API 不依赖 cookie，跨端口无阻断。
- JWT：`jwt_secret` 有 dev 硬编码兜底（config.py:83，值不展开）、HS256、access 60min / refresh 30d；生产校验命中默认值即拒启动（:110-111）。
- RBAC_STRICT：默认 false（:88）；生产环境非 true 即拒启动（:115-116，fail-closed）；读取点在 auth middleware/dependencies，宽松模式匿名放行。prod compose 显式 "true"。

### 7.4 环境变量覆盖与误读 .env 风险（FACT + INFERENCE）

- pydantic-settings：系统环境变量优先级高于 dotenv；`_discover_env_file` 从 backend/ 启动时 CWD 无 .env → 必读到根 `.env`。
- **INFERENCE（高风险）**：后端几乎必然加载根 `.env`（其中含 `REQUIRE_API_KEY=true` 与真实 LLM key）。隔离只能靠**系统环境变量压过**，或在一个不含上级 .env 的独立 CWD 放置 E2E 专用 .env。前端 NEXT_PUBLIC_* 须在启动/构建前设置。

### 7.5 启动链路裁决

| 问题 | 裁决 | 依据 |
| --- | --- | --- |
| 能否单独起 E2E backend | 可 | 用 OS 环境变量覆盖 POSTGRES_*、REDIS_URL、UPLOAD_DIR，换 uvicorn 端口（如 8010）；APP_ENV 留 dev 避开生产 fail-closed |
| 能否单独起 E2E frontend | 可 | `next dev -p 3001` 前设 `NEXT_PUBLIC_API_BASE` 指向 E2E backend |
| 能否明确指向专用 db/redis | 现无变量/profile，需新增 override compose（独立容器名/端口 5435、6381/独立卷/独立库） | 两份 compose 均无 profiles 键 |
| 是否写死 localhost | 存在 | 前端三处 127.0.0.1:8000 兜底；后端默认 127.0.0.1:5432/6379（被根 .env 改 5434/6380） |
| 是否可能误读根 .env | 高 | env 发现机制必然回退根 .env |
| worker 是否必需 | 鉴权/页面挂载非必需；异步任务类用例必需；Redis 不通时任务型 POST 直接 500 | 读路径全同步，入队仅写端点 |
| 如何运行时自证未连开发库 | `/ready` 不回主机名；需：① 进程内打印脱敏 database_url/redis_url 与端口；② 注册 e2e 用户后分别查两库确认只存在于 E2E 库；③ 对比两库 brands 计数 | health.py:21-39 |

---

## 8. 三种隔离方案比较（仅比较，不实施）

| 维度 | 方案 A：同实例独立库 `bage_e2e` | 方案 B：独立 PG 实例（独立端口/数据目录/账号） | 方案 C：Docker Compose 临时 E2E（独立 PG+Redis+网络+卷） |
| --- | --- | --- | --- |
| 数据库隔离强度 | 中：同实例不同库，共享 PG 进程/超级用户；依赖账号最小权限与库名白名单 | 高：独立进程、独立数据目录/卷、独立账号 | 高：独立容器+独立卷+独立网络，生命周期完全独立 |
| Redis/worker 隔离 | 需另配；本方案不解决 Redis 共享与队列消费 | 可同机独立 Redis 实例，但仍需手工对齐 | **原生一并解决**：独立 Redis 容器 + 独立网络，worker 只连 E2E 网络 |
| 与 dev 数据物理隔离 | 弱（同实例，误配或 SQL 失误可跨库） | 强 | 强（卷级隔离，销毁卷即不可达） |
| 可重复/可清理 | 中：需手写 drop/create + migration + cleanup | 高：停实例删数据目录即可重建 | **最高**：`docker compose -p e2e down -v` 一键销毁，`up` 重建 |
| 实现成本 | 低-中：建库+建账号+注入覆盖变量+写白名单门禁 | 中-高：初始化新实例/目录/账号/服务管理 | 中：编写一份 override compose（不改现有文件，新增独立文件）+ 环境变量模板 |
| 复现性 | 中（依赖实例状态） | 中 | **高**（声明式、CI 同源，可对接现有 ci.yml service container 模式） |
| 维护成本 | 低，但长期易与 dev 互相干扰 | 高（多一套常驻实例要维护） | 中（按需启停，无常驻负担） |
| 误伤生产/dev 风险 | 较高（同实例 + 库名回退 bage 的默认值陷阱） | 低 | 最低（独立项目名/网络/卷，端口不重叠） |
| 现状契合度 | 需新增测试库变量（当前完全缺失） | 需新增实例管理 | 已有 docker 与 pgvector/redis 镜像、CI 已有同类容器经验，落地路径最顺 |

> 三方案都必须叠加：**库名白名单启动校验（禁止 `bage`/生产库）、独立最小权限账号、独立 JWT secret、E2E 专用 cleanup + 零残留断言、run tag 清单与中断残留发现**。这些是横向必备项，不被任一方案自动满足。

---

## 9. 推荐方案及理由（只推荐，不实施）

**推荐方案 C：Docker Compose 临时 E2E 环境**，作为主路径；方案 A 仅在 Docker 不可用时作为受限备选。

理由（INFERENCE，基于第 3–8 节证据）：

1. **一次性同时解决 PG 与 Redis 双重共享**：当前两个数据源都无隔离变量，方案 C 用独立容器+独立网络天然切断 dev worker 跨环境消费（第 4 节缺口）。
2. **生命周期可销毁、可重复**：独立卷 + 项目名隔离，`down -v` 即可零残留回收，直接对冲 e2e「只造不删」与审计日志累积问题（第 6 节）。
3. **规避 `bage` 回退陷阱**：E2E 后端通过 OS 环境变量显式注入 `POSTGRES_DB=bage_e2e` 等，配合启动期库名白名单断言，杜绝默认值回退到 dev 库（第 3.5 节）。
4. **与现有资产同源**：dev compose 已用 `pgvector/pgvector:pg16` 与 `redis:7-alpine`，CI 已用一次性 service container 跑 `bage_ci`，团队与镜像链路成熟。
5. **不动现有文件**：以**新增**独立 override compose + 独立 env 模板 + 独立 cleanup 模块实现，满足本轮及后续「不改 docker-compose 既有文件、不改 .env」的约束（实施阶段需人工授权后才能创建这些新文件）。

方案 C 的必备组成（设计，不在本轮创建）：

- 独立 compose（建议新文件如 `docker-compose.e2e.yml`，项目名 `-p bage-e2e`）：PG 主机端口 5435、Redis 6381、独立卷 `bage_e2e_pg_data`/`bage_e2e_redis_data`、独立网络、库名 `bage_e2e`、独立最小权限账号与强口令（环境注入，不落盘）。
- E2E backend：端口 8010，OS 变量覆盖 `POSTGRES_*`/`REDIS_URL`/`UPLOAD_DIR`/`JWT_SECRET`/`CORS_ORIGINS_RAW`（加 `127.0.0.1:3001`），`APP_ENV=dev` 避开生产闸门但开启启动期库名白名单。
- E2E frontend：端口 3001，`NEXT_PUBLIC_API_BASE=http://127.0.0.1:8010`。
- 独立 E2E worker（仅 F5 异步用例需要）：只接入 E2E Redis。
- 一次性 migration：对 E2E 库手动 `alembic upgrade head`（显式指定覆盖后的 DSN），不依赖应用启动钩子。
- 新增 E2E cleanup：复用 riskbe1「前缀独立扫描 + 显式按序删 + 零残留断言」，加 run tag manifest 与中断残留发现；审计日志纳入 E2E 库范围内清理策略。

---

## 10. Phase 3B 真实浏览器测试计划（F1–F5，设计）

前置：第 11 节门禁全部通过；浏览器证据用 Playwright sync API（与现有设施一致），禁止 `route.fulfill`/`page.route` mock 鉴权与受保护数据（F1–F4 必须真实网络；F5 的任务数据通过真实 API/worker 产生）。

### F1 未登录访问 `/growth`

- 清空 localStorage/cookie → 访问 `/growth`。
- 断言：可见「需要登录」与 `/login` 链接；**Network 监听期间业务 API 请求数 = 0**（无 `/api/v1/brands`、`/api/v1/growth`）；无轮询请求；URL 停留在 `/growth`（无重定向循环、无 location 跳转）。

### F2 viewer 无权限访问 `/growth`

- 真实 `POST /auth/login`（或注册后 `downgrade_to_viewer`）取得 viewer，注入真实 token。
- 访问 `/growth`：断言可见「无访问权限」与 `/dashboard` 链接；Network 中无任何 `/api/v1/*` 业务请求、无轮询；不被送回 `/login`。

### F3 org_admin 有权限访问

- 真实登录 org_admin，访问一个明确允许页（如 `/questions` 或 `/authority`）。
- 断言：业务主体挂载（守卫占位不出现）；初始 `/api/v1/brands?page_size=100` 返回 2xx；页面无权限错误/无 forbidden 文案。

### F4 多标签页登出重评估

- 两个 context/page 登录同一账号并都进入受保护页；page A 执行登出（清存储）；page B 触发 `storage` 事件（同浏览器多标签天然派发，或 dispatch 等值 storage 事件）后等待重评估。
- 断言：page B 业务主体卸载、出现「需要登录」；其后 Network 不再出现新的业务请求。

### F5 三个轮询页正向路径（`/ai-tests`、`/growth`、`/audits`）

构造真实 queued/running 数据（经真实 API 创建并由 E2E worker 推进），**三类证据分别采集、不得互相替代**：

| 证据层 | 采集方式 | 断言 |
| --- | --- | --- |
| 浏览器 `setInterval` | 注入 `window.setInterval` 包装计数（不 mock 网络） | 授权且存在进行中任务时定时器创建；页面卸载（导航/登出）后 `clearInterval` 被调用、计数归零 |
| 实际轮询 HTTP | Playwright `page.on("request"/"response")` 记录 | 看到周期性 GET 轮询请求且 2xx；卸载后不再产生新轮询请求 |
| 后端异步 worker | E2E worker 日志 + DB 任务状态流转（queued→running→done） | worker 仅消费 E2E Redis、任务在 E2E 库内闭环；dev 库无该任务痕迹 |

- 收尾：对本 run 的 e2e 数据执行 cleanup，并做零残留断言（用户/org/team/brand/任务/审计在 E2E 库内计数归零）。

---

## 11. E2E 环境隔离验收门禁（未来正式执行前必须全部通过）

| # | 门禁 | 验证方式（设计） |
| --- | --- | --- |
| 1 | 独立 PG 实例或经证明完全隔离的专用库 | compose 项目名/容器名/卷独立，连接信息脱敏留痕 |
| 2 | 独立最小权限数据库用户 | 账号仅对 `bage_e2e` 有权限，无 superuser/跨库 |
| 3 | 明确 E2E 数据库名 | 进程内解析的 DSN 脱敏显示 DB=`bage_e2e` |
| 4 | 启动检查库名白名单 | 新增启动断言：DB 名 ∈ 白名单，否则拒启动 |
| 5 | 禁止连接 `bage` | 白名单不含 `bage`；启动断言 + 两库用户对账 |
| 6 | 禁止连接生产库 | host/端口/库名与生产清单比对，命中即拒 |
| 7 | 独立 Redis 实例 | 独立容器/端口/卷；脱敏 REDIS_URL 留痕 |
| 8 | 独立 worker 或禁用非必要 worker | worker 仅连 E2E Redis；F1–F4 可不起 worker |
| 9 | 独立 frontend/backend URL | 3001 / 8010，与 dev 3000/8000 端口不冲突 |
| 10 | 独立 JWT secret | E2E 注入专用 secret，与 dev/根 .env 不同 |
| 11 | 独立 E2E 测试账号 | `e2e_<run>_<hex>` 注册，口令走 `E2E_TEST_PASSWORD` |
| 12 | 所有测试数据带唯一 E2E 标识 | 用户名/邮箱/org/brand 前缀 + run tag |
| 13 | cleanup 仅作用于本次 E2E 数据 | 按 run manifest + 前缀双重限定 |
| 14 | cleanup 零残留断言 | 删除后计数断言全 0（含审计日志策略） |
| 15 | 失败/中断可识别残留 | manifest 落盘 + 开跑前残留扫描（发现上次残留即告警/隔离清理） |
| 16 | 停服务不影响开发服务 | 独立项目名/端口/卷，`down` 不触碰 bage-*  dev 资源 |
| 17 | 证明 E2E 数据未进开发库 | 注册后分别查 E2E 库与 dev 库：仅 E2E 库存在该用户；brands 计数对比 |

**任一门禁无法证明 → 不得执行真实 E2E，结论 BLOCKED。** 当前第 1–8、10、13–17 均不满足（无独立实例/变量/cleanup/白名单），这正是当前 BLOCKED 的直接原因。

---

## 12. 风险清单

### P0（阻断级，不解决不得跑 E2E）

- **P0-1 同库污染**：测试默认读写 dev 库 `bage`（第 3.6），无测试库变量与库名白名单，误配还会静默回退 `bage`。可污染/删除开发数据。
- **P0-2 Redis/worker 跨环境**：共享 `arq:queue` 与 db0，E2E 异步任务可被 dev worker 消费、副作用落 dev 库（第 4.3）。
- **P0-3 无清理/无残留兜底**：e2e 只造不删、无零残留断言、无中断恢复，数据与审计永久累积（第 6.1）。
- **P0-4 根 .env 误读 + 真实密钥**：后端必然回退读根 .env（含真实 LLM key、REQUIRE_API_KEY=true），E2E 进程可能在非预期密钥/限流策略下运行（第 7.4）。

### P1（高，需在实施中处理）

- **P1-1 无独立 JWT secret**：复用 dev secret 时，E2E 铸造的 token 与 dev 环境互通，存在跨环境误用面。
- **P1-2 审计日志无界增长且无 FK 级联**：每请求写 AuditLog，cleanup 易遗漏（第 5.3）。
- **P1-3 旁路硬编码口令脚本**：`backend/scripts/e2e_local.py` 硬编码口令，若被纳入 E2E 链会削弱口令治理（第 5.2）。
- **P1-4 前端 localhost 兜底**：三处硬编码 `127.0.0.1:8000`，环境变量未设时会静默打到 dev 后端（第 7.2）。
- **P1-5 任务型 POST 在 Redis 不通时 500**：无 try/except，F5 环境若 Redis 未就绪会直接失败而非降级（第 4.1）。

### P2（中低，改进项）

- **P2-1 无 Playwright 配置文件/conftest**：能力分散在各脚本，复用与标记管理弱。
- **P2-2 riskbe1 cleanup 跨 run 通杀**：前缀 LIKE 不带 run tag，多 run 并行会互删（第 6.3 第 10 项）。
- **P2-3 `/ready` 不回连接身份**：无法仅凭健康端点自证所连库，需额外对账手段（第 7.5）。
- **P2-4 CRLF/无 db index 等**：工程规范类，不影响隔离正确性。

---

## 13. 未知项及阻塞项

### UNKNOWN

- **U1 机器级 shell 全局环境变量**：是否已存在 `POSTGRES_*`/`REDIS_URL` 等系统变量无法从仓库确认，会改变最终 DSN 解析；实施时须在 E2E 进程内实测脱敏 DSN。
- **U12 数据库实际清单与角色**：本轮未建立可证明只读身份的连接，故未列举数据库列表与现有角色；方案 A/B 实施前需人工用受控只读账号核验。
- **U3 E2E 编排文档**：未见独立 E2E 环境搭建 runbook，现有仅 CI workflow 与零散报告。
- **U4 cleanup 重复执行在 e2e 层的表现**：因 e2e 本无清理，幂等性无从评估（标记 UNKNOWN 而非假设安全）。
- **U5 生产数据库的网络可达性/清单**：仓库内无生产连接信息（合理），门禁 6 需在实施时由人工提供生产 host 黑名单做比对。

### 阻塞项（导致当前 BLOCKED）

1. 无独立 PG（库/实例/账号/白名单）——门禁 1–6 不满足。
2. 无独立 Redis 与 worker 隔离——门禁 7–8 不满足。
3. 无 E2E 专用 cleanup、零残留断言、中断残留发现——门禁 13–15、17 不满足。
4. 无独立 JWT secret 与专用 env 模板——门禁 10 不满足。
5. 后端 8000 / 前端 3000 当前未运行（端口探测为 False），真实链路尚不可达。

---

## 14. 下一阶段实施建议（需人工明确授权后方可执行）

> 以下均为**建议动作**，本轮一律未执行。实施阶段应作为独立任务书授权，且仍禁止任何 Git 写操作直到人工验收。

1. **建隔离环境（方案 C）**：人工授权后**新增** `docker-compose.e2e.yml`（不改现有 compose）、E2E 专用 env 模板（不含真实密钥、不覆盖根 .env），项目名/卷/网络/端口（PG 5435、Redis 6381、backend 8010、frontend 3001）全独立；创建独立库 `bage_e2e` 与最小权限账号。
2. **显式注入覆盖变量**：以 OS 环境变量启动 E2E 后端/前端/worker，杜绝回退根 .env 与 `bage`；注入独立 `JWT_SECRET`、`CORS_ORIGINS_RAW`、`UPLOAD_DIR`。
3. **加库名白名单门禁**：在 E2E 启动路径增加「DB 名 ∈ 白名单且非 bage/生产」断言（属测试设施/启动守卫，实施时评估落点，避免改业务鉴权语义）。
4. **对 E2E 库显式 migration**：`alembic upgrade head` 指向覆盖后 DSN，验证表结构与迁移版本。
5. **新建 E2E cleanup 模块**：移植 riskbe1 的前缀独立扫描 + 显式按序删 + 零残留断言，补 run tag manifest、开跑前残留扫描、审计日志清理策略；保证幂等与中断可恢复。
6. **落地 F1–F5**：先 F1–F4（无需 worker），再 F5（起 E2E worker），三类轮询证据分层采集；全程真实网络，禁止 mock 鉴权。
7. **运行时双库对账自证**：注册 e2e 用户后分别查 E2E 库与 dev 库，确认仅 E2E 库存在；对比 brands 计数；进程内打印脱敏 DSN/Redis URL/端口留痕。
8. **收口旁路风险**：评估 `backend/scripts/e2e_local.py` 硬编码口令是否废弃或改造为 env 注入。
9. **完成后停止并出实施报告**：附真实命令/退出码/脱敏输出，等待人工验收，再决定是否纳入 CI 临时 service container 模式。

---

## 15. 文件变更清单

### 15.1 本轮实际变更

| 类型 | 路径 | 说明 |
| --- | --- | --- |
| 新增（唯一交付物） | `STAGE_17_T4_P3_PHASE_3C_E2E_ISOLATION_READONLY_DESIGN_REPORT.md` | 本报告 |

### 15.2 本轮未触碰（只读）

- `backend/**`、`frontend/**`、`e2e/**`、`alembic/**`、`workers/**`、`docker-compose*.yml`、`package.json`、`package-lock.json`、`requirements.txt`、`Dockerfile*`、`.github/**`、`.env` / `.env.*`：全部零修改。
- 未安装依赖、未生成临时配置、未创建测试账号、未启动服务/容器、未执行 SQL/migration/cleanup、未运行 E2E。
- Git：无 add/commit/push/reset/checkout/clean/stash/restore/switch；分支仍 `master` @ `45b773b`，暂存区为空；22 个历史 tracked modified 与全部 untracked 文件原样保留。

### 15.3 关键证据文件索引（FACT 来源）

- 后端配置：[backend/app/core/config.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py)
- DB 会话：[backend/app/db/session.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/db/session.py)
- 应用入口：[backend/app/main.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/main.py)
- 队列/worker：[backend/app/worker/queue.py](file:///d:/Brand%20Growth%20Engine/backend/app/worker/queue.py)
- 编排与设施：[e2e/run_e2e.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/run_e2e.py)、[e2e/helpers.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/helpers.py)
- 基础设施编排：[docker-compose.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.yml)、`docker-compose.prod.yml`
- cleanup 范本：`backend/tests/test_risk_be1_primary_role_fix.py`、`backend/tests/test_risk_be1_role_demotion.py`
- 环境样板：[.env.example](file:///d:/Brand%20AI%20Growth%20Engine/.env.example)（真实根 `.env` 仅读取变量名，敏感值未引用）

---

## 最终回答

**当前是否已经具备安全运行真实浏览器 E2E 的条件？——否。**

缺失条件（需人工授权的具体操作）：① 隔离 PG（独立库/实例 + 最小权限账号 + 库名白名单，禁止 bage/生产）；② 隔离 Redis 与 worker（独立实例/网络，杜绝 `arq:queue` 跨环境消费）；③ 独立 JWT secret 与专用 env 模板（OS 变量覆盖，避免误读根 .env）；④ E2E 专用 cleanup + 零残留断言 + 中断残留发现；⑤ 启动独立 backend(8010)/frontend(3001) 并做双库对账自证；⑥ F1–F5 分层验收。在第 11 节 17 项门禁全部可证明之前，维持 E2E **BLOCKED**，不得连接或清理任何数据库。本轮到此停止，不进入实施阶段，等待人工验收。
