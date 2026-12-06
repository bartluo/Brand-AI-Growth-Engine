# STAGE 17 — T2 CI 自动化测试流水线设计审查报告

> 性质：只读审查 + 技术设计，未创建/修改任何代码或配置。
> 审查日期：2026-12-01
> 目标：GitHub Actions 自动验证后端 184 测试、Alembic 迁移链、前端 tsc/build；失败阻断合并；不依赖生产密钥、不泄露机密、不跳过测试。

---

## 1. 任务目标

建立 CI 门禁，使每次 PR/push 自动执行：后端 pytest（184 项）、迁移链检查、前端 TypeScript 检查与生产构建；任一失败即阻止合并，保护 Stage 16.1.1 基线不回退。

## 2. 当前实现情况（实测）

- **无任何 CI**：`.github/workflows/` 不存在；无 Makefile、无 pyproject.toml。
- Python：`backend/requirements.txt` 全部 `==` 锁定（20 包，含 pytest 8.3.3、pgvector 0.3.6、playwright 1.60.0）；`backend/Dockerfile` 基于 `python:3.12-slim`，安装命令 `pip install -r requirements.txt`，另需 `playwright install --with-deps chromium`。
- Node：`frontend/package.json` Next ^15.5.29 / React 19 / TypeScript 5.7.2，包管理 npm（package-lock.json lockfileVersion 3）；`frontend/Dockerfile` 用 `node:20-slim`、`npm ci`；**无 typecheck 脚本**，类型检查须显式 `npx tsc --noEmit`。
- PostgreSQL+pgvector：dev `docker-compose.yml` 用 `pgvector/pgvector:pg16`，端口 127.0.0.1:5434→5432，健康检查 pg_isready；扩展在迁移 `0001` 中 `CREATE EXTENSION IF NOT EXISTS vector`；测试经 `tests/conftest.py` 真连数据库。
- Redis：`redis:7-alpine`，端口 6380→6379；**测试目录 grep redis/arq 零命中，测试不依赖 Redis**；限流为进程内存实现（core/rate_limit.py）；仅 `/ready` 探活且失败降级不抛错。
- Alembic：`alembic.ini` 无硬编码 url，`alembic/env.py` 运行时注入 `settings.database_url`；versions 共 13 版 0001→0013，head=0013。
- pytest：`backend/pytest.ini` testpaths=tests、pythonpath=.、addopts=-q；工作目录 backend/，命令 `pytest`。
- 配置：`app/core/config.py` 所有字段有默认值，APP_ENV 默认 dev 不触发生产自检，**测试无需任何必填环境变量即可启动，仅需 PG 可达**；DB 默认端口 5432（与 CI 服务容器默认端口一致）。

## 3. 已发现问题

- 无自动化门禁，184 基线靠人工本地守护，易回退。
- 本地依赖 Docker 端口 5434/6380，与 CI 默认端口不同，需用环境变量对齐。
- playwright 依赖较重，需确认是否真有测试触发浏览器（待核实）。

## 4. 根因分析

项目此前以本地 Docker + 手工回归为主，未建设 CI；配置高度依赖本地 .env，缺少一套"零机密、可在 Runner 复现"的测试环境定义。

## 5. 推荐技术方案（GitHub Actions，单 workflow 多 job）

### Job A：backend-test
- runs-on `ubuntu-latest`。
- services：`pgvector/pgvector:pg16`，端口 5432，healthcheck `pg_isready`，环境变量用非机密测试口令（POSTGRES_USER/PASSWORD/DB）。
- **Redis 暂不加**（测试零引用），减少复杂度；若后续 worker 测试需要再补。
- Python 3.12，`pip install -r backend/requirements.txt`，缓存 `~/.cache/pip`（setup-python cache: pip）。
- env：`APP_ENV=dev`、`RBAC_STRICT=true`（让 strict 用例在 CI 显式生效）、`POSTGRES_HOST=localhost`、`POSTGRES_PORT=5432` 及测试库账号。
- 步骤：`alembic heads`（验证单头）→ `alembic upgrade head` → `alembic current`（断言 0013）→ `pytest --junitxml=...`。

### Job B：frontend
- Node 20，`npm ci`（setup-node cache: npm）。
- `npx tsc --noEmit` → `npm run build`。
- build 不强制环境变量：NEXT_PUBLIC_API_BASE 有兜底，NEXT_PUBLIC_API_KEY 默认空串。

### 缓存、失败处理
- pip / npm 分别用官方 setup-* 的 cache。
- 任一步骤非零即 job 失败；配合仓库分支保护规则要求该 workflow 必过、禁止强制合并（仓库设置项，属仓库外操作）。
- Playwright：先不装 chromium 跑全量；若确有用例因缺浏览器失败，再单独加安装步骤（哪条测试需要＝待核实，不臆断）。

## 6. 涉及文件清单（规划，待批准）

- 不修改任何既有文件。

## 7. 新增文件清单（规划，待批准）

- `.github/workflows/ci.yml`（唯一新增）。

## 8. 数据库影响

- CI 使用一次性服务容器 + 临时数据库，迁移从零跑到 0013；不触碰任何持久/生产库，无数据影响。

## 9. API 接口影响

- 无。

## 10. 前端影响

- 仅在 CI 中执行 tsc/build，不改前端代码。

## 11. 权限与租户隔离影响

- 无产品逻辑改动；CI 以 RBAC_STRICT=true 运行，持续守护 134 端点守卫与 16 项多租户隔离不回退。

## 12. 安全风险

- 低。**不需要任何 GitHub Secrets**：测试库用公开非机密测试口令、JWT 用 dev 默认值（APP_ENV=dev 不触发生产自检）。
- 严禁将真实 API_KEYS / LLM key / JWT_SECRET 配进 CI；workflow 不打印 env，避免机密进入日志。

## 13. 测试方案

- 提 draft PR 观察两个 job 全绿；
- 在临时分支制造一次失败确认会变红并阻断（验证后丢弃该分支）；
- 确认 CI 中 pytest 收集数仍为 184、无 skip。

## 14. 回滚方案

- 删除 `.github/workflows/ci.yml` 即完全回滚，无残留配置。

## 15. 实施顺序与依赖关系

- 与 T1/T3 无代码耦合，可最先实施（建议 Wave 0/1 先行），为后续任务提供门禁。
- 待核实：① 是否有测试真实依赖 playwright 浏览器；② 是否需要显式 Redis service（当前证据倾向不需要）；③ 仓库是否确实托管在 GitHub（当前无远端信息）。

---

# 实施后记（2026-12-01，CI 上线后据实补记）

> 本节为流水线在 GitHub 托管运行器真实跑通后的复盘，用于订正上文已被证伪的假设；上文原文保留，不作改写。

## A. 对原报告的事实订正

1. **「测试不依赖 Redis」证伪（订正第 2、5、15 节相关结论）**
   - 全量 184 用例中，`tests/test_stage16_1_1_bidirectional_auth.py::test_legit_own_knowledge_document` 会真实连接 Redis。
   - 调用链：知识文档创建接口 `app/routers/knowledge.py:89` 在请求内 `await enqueue_document_processing(...)` → `app/worker/queue.py:25` 的 `arq.create_pool(settings.redis_url)` 真实建连，**无 try/except 降级**，Redis 不可达即抛 `redis.exceptions.ConnectionError`（127.0.0.1:6379，ECONNREFUSED）。
   - 本地全量通过是因为本地 Docker 一直有 Redis；CI 首跑未起 Redis 即暴露。
   - 本地因果验证：将 `REDIS_URL` 指向死端口 6390 复现同一 ConnectionError；指回真实 6379 即通过。
   - 处置：仅给 `backend-tests` Job 增加 `redis:7` 服务容器（`redis-cli ping` 健康检查）并设 `REDIS_URL=redis://localhost:6379`；迁移 Job 不碰 Redis，保持不变。零业务/测试代码改动。

2. **requirements.txt 漏报直接依赖（第 2 节「20 包锁定」之外的隐患）**
   - CI 干净环境首跑在 pytest 收集阶段即 `ModuleNotFoundError: No module named 'jwt'`（exit 2）。
   - 根因：`app/auth/jwt.py` 依赖 PyJWT、`app/auth/password.py` 依赖 passlib（其 bcrypt scheme 还需 bcrypt），三者此前只存在于本地手工安装的 venv，未写入 requirements。
   - 处置：补 `PyJWT==2.15.1`、`passlib==1.9.5`、`bcrypt==5.0.0`（版本取自本地已验证环境，官方 PyPI 实测可装）；新建临时 venv 仅装 requirements 后 184 全过，验证闭环。

## B. 真实 CI 运行轨迹（仓库 bartluo/Brand-AI-Growth-Engine）

| Run | 触发 | 结果 | 说明 |
|---|---|---|---|
| 46595011379 | push | 失败 | 缺 PyJWT，收集阶段 exit 2 |
| 46598202773 | push | 失败 | 依赖修复后进入执行，183 passed / 1 failed（Redis 连接） |
| 46598909604 | push | **全绿** | 加 Redis 服务后三 Job success，后端 184 passed |
| 46599782553 | pull_request | **全绿** | PR #1 检查通过 |
| 46600233489 | master push（合并后） | **全绿** | 确认主干门禁绿色 |

最终落地 Job 与原设计一致（backend-tests / database-migrations / frontend-checks），`permissions: contents: read`、零 Secrets、仅 CI 临时凭据；Playwright 经实测无任何用例触发浏览器，故未安装 chromium（待核实项①结论：不需要）。

## C. 后续硬化（PR #2，进行中）

- 将 4 个 action 由浮动 tag 固定到完整 commit SHA（供应链安全），行尾保留 `# vX` 注释。
- `setup-node` 的项目 Node 由 20 升到 22（本地 node v22.22.2 下 tsc/build 通过）。
- **重要认知**：GitHub 的「Node.js 20 deprecated」告警针对的是 **action 自身运行时**，与 setup-node 给项目配置的 Node 版本无关，pin SHA 也不改变 action 内部运行时。实测各 action 运行时：
  - checkout v4 / setup-python v5 / setup-node v4 / upload-artifact v4、v5 均为 node20（告警来源）。
  - 升级到 **checkout v5、setup-python v6、setup-node v5、upload-artifact v6（或 v7）后均为 node24**，才能彻底消除告警。此为 action 主版本升级，超出「仅 pin + 项目 Node 升 22」的原授权范围，需单独批准。
