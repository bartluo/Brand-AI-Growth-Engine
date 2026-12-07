# 07 审计证据索引

**任务编号**：PROJECT-FULL-AUDIT-001
**审计日期**：2026-12-07（Asia/Shanghai）
**审计性质**：只读审计 / 审计报告写入 `docs/audits/FULL_PROJECT_AUDIT/`

---

## 一、审计基线

| 项目 | 值 |
|---|---|
| 远程仓库 | `git@github.com:bartluo/Brand-AI-Growth-Engine.git` |
| 本地/远程分支 | `master` |
| 审计 HEAD（完整 SHA） | `0041885fdbc130c8d782b4c58ef57ea8ae06c25d` |
| HEAD 父提交 | `7624cafc3897656832720ae9ff5eb46dc7c255bf` |
| HEAD 提交时间 | `2026-12-07 12:42:02 +0800` |
| HEAD 提交说明 | `fix(stage17): restrict node-label separator to U+0020 and reconcile phase 2.15.4 audit fields` |
| origin/master | `0041885fdbc130c8d782b4c58ef57ea8ae06c25d`（与本地一致） |
| 历史参考 SHA | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（Phase 2.15，已被 5 个提交超越，不作为当前基线） |

**基线确认命令**：

```powershell
git fetch origin --prune
git rev-parse HEAD
git rev-parse origin/master
git log -1 --format="%H|%ci|%s"
```

---

## 二、Git 历史证据

| 证据 | 命令/结果 |
|---|---|
| 提交总数 | `git rev-list --count HEAD` → 56 |
| 最后一次代码提交 | `7b5a91e`（2026-12-06，253 文件） |
| 最后一次代码提交后的应用代码变更 | `git log --name-only --format="" 7b5a91e..HEAD` 中 `backend/app/*`、`backend/alembic/*`、`frontend/*` 为空 |
| 最后一次代码提交后的非 Markdown 变更 | 仅 `generate_pairs.py`、`test_generate_pairs.py` |
| 巨型提交构成 | `git show --name-only 7b5a91e`：253 文件 = 134 md + 48 py + 21 tsx + 12 ts + 17 json + 其他 |
| 历史 SHA 有效性 | `cd4df0d` 为第 51 个提交（Phase 2.15），历史有效但非当前 HEAD |

---

## 三、代码证据索引

### 3.1 P0 问题

| 编号 | 结论 | 代码位置 |
|---|---|---|
| P0-01 | 注册可加入既有组织成为 org_admin | `backend/app/routers/auth.py:45`（公开端点）、`68-72`（按 slug 查既有组织）、`73-80`（写入 org_admin）、`83-91`（写入默认团队 org_admin）；`frontend/src/app/register/page.tsx:11-13,39` |
| P0-02 | 角色字符串提权 | `backend/app/routers/rbac.py:163-187`（组织成员）、`242-259`（团队成员，不校验角色）、`283-317`（品牌授权）、`368-387`（创建 super_admin）；`backend/app/auth/resolver.py:111-118`、`164-177`；`backend/app/auth/dependencies.py:89-110` |
| P0-03 | 用量/成本跨租户读取 | `backend/app/routers/commercial.py:37-40`、`43-62`；`backend/app/auth/middleware.py:210-217`（仅匹配 `/api/v1/brands/`） |
| P0-04 | 知识上传跨租户写入 | `backend/app/routers/knowledge.py:33-42`、`43-44`（仅存在性校验）、`61-72`（写文件）、`74-88`（commit）、`90`（之后才 enqueue）；`backend/app/auth/middleware.py:238-246`（仅 JSON） |

### 3.2 P1 问题

| 编号 | 结论 | 代码位置 |
|---|---|---|
| P1-01 | 优化建议跨租户读取 | `backend/app/routers/content_strategy.py:313-316` |
| P1-02 | 复测创建跨租户写入 | `backend/app/routers/growth_m13.py:113-116`；`backend/app/growth/retest.py`（`create_retest_for_task`） |
| P1-03 | API Key 创建缺 org/品牌子集校验 | `backend/app/routers/api_keys.py:85-131`、`154`（仅 revoke 校验）；`backend/app/auth/api_key_service.py:76-84`；迁移 `0012_api_key_scoping_audit_context.py:44-52` |
| P1-04 | 测试收集失败 / CI 红 | `backend/tests/test_p0a1_v1_asgi.py:138,156`；`.github/workflows/ci.yml:85-88`；GitHub Actions 运行 `47751118099` |
| P1-05 | 测试隔离污染 | `backend/tests/test_p0a1_v3_startup.py`（导入即 reload config/写文件）；`test_risk_be1_role_demotion.py`（全局 env） |
| P1-06 | 模型/DB 漂移 | `alembic check` 输出（本次执行）；迁移与模型：`brand_plan_quotas`、`cost_budgets`、`growth_retests`、`knowledge_chunks`、`teams`、`user_brand_permissions`、`website_audit_pages` |
| P1-07 | 无 RLS | `backend/alembic/versions/*.py` 检索无 `ROW LEVEL SECURITY`/`CREATE POLICY`；`README.md:212` |
| P1-08 | E2E 证据过期 | `e2e/artifacts/e2e_results.json`（preflight 时间 `2026-12-03T04:45:07Z`）；最后一次代码提交 `7b5a91e` 为 2026-12-06 |
| P1-09 | RBAC 修复仅文档 | `git log --name-only 7b5a91e..HEAD`；`STAGE_17_RBAC_P1_IMPLEMENTATION_AUTHORIZATION_CHECKLIST.md` |

### 3.3 架构与模块证据

| 结论 | 证据 |
|---|---|
| API 规模 118 路径 / 139 操作 | `app.openapi()["paths"]` |
| 路由注册清单 | `backend/app/main.py:98-117` |
| 品牌中间件逻辑 | `backend/app/auth/middleware.py:153-207` |
| 权限依赖 | `backend/app/auth/dependencies.py:89-135` |
| 资源级品牌守卫 | `backend/app/auth/resource_guard.py:26-66` |
| 角色优先级 | `backend/app/auth/resolver.py:12-20` |
| API Key 作用域解析 | `backend/app/auth/api_key_service.py:107-162` |
| Worker 入队校验 | `backend/app/worker/queue.py:35-103` |
| 生产启动校验 | `backend/app/core/config.py:102-136` |
| 审计日志脱敏 | `backend/app/core/audit.py:25-39` |
| 迁移链 | `backend/alembic/versions/0001…0013`，单 head `0013` |
| 前端页面 19 个 | `frontend/src/app/**/page.tsx` |
| 前端守卫 | `frontend/src/components/protected-route.tsx` |

---

## 四、测试执行记录

### 4.1 后端

| 命令 | 结果 |
|---|---|
| `pytest --collect-only -q` | 收集失败：`test_p0a1_v1_asgi.py` → `TypeError: Invalid type for url ... NoneType`，退出码 2 |
| `pytest -q --ignore=tests/test_p0a1_v1_asgi.py` | 241 例：217 passed / 13 failed / 11 errors / 0 skipped |
| 逐文件隔离运行（36 个文件） | 31 个 exit 0；2 个 exit 2（收集错误）；2 个 exit 5（0 用例）；1 个 exit 1（环境耦合失败） |
| `pytest test_generate_pairs.py`（根目录） | 101 passed，exit 0（仅治理文档一致性） |
| `alembic current` | `0013` |
| `alembic heads` | `0013`（单 head） |
| `alembic check` | 失败：检测到多处模型/DB 漂移 |

### 4.2 前端

| 命令 | 结果 |
|---|---|
| `npx tsc --noEmit` | 通过，exit 0 |
| `npm run build` | 通过，exit 0 |
| `npm run test:unit` | 202 / 353 通过，151 失败；根因 Node 26 的 `localStorage` 全局为 `undefined` |

### 4.3 运行检查

| 命令 | 结果 |
|---|---|
| `from app.main import app` | 成功 |
| `GET /health`（TestClient） | 200 |
| `GET /ready`（TestClient） | 200，`{"status":"ok","checks":{"postgres":"ok","redis":"ok"}}` |

### 4.4 CI

| 运行 ID | SHA | 结论 |
|---|---|---|
| `47751118099` | `0041885`（HEAD） | failure（Backend Tests 退出码 2；Database/前端通过） |
| `47749150192` | `7624caf` | failure |
| `47746722928` | `f7ea77d` | failure |
| `47735881218` | `614a843` | failure |
| `47672741725` | `eaa8716` | failure |
| `47668837026` | `cd4df0d` | failure |

---

## 五、证据与报告章节对应

| 报告 | 主要证据 |
|---|---|
| `01_PROJECT_CURRENT_STATE.md` | Git 基线、目录清单、`app.openapi()`、`main.py:98-117`、迁移、运行检查 |
| `02_HISTORICAL_DEVELOPMENT_REVIEW.md` | 56 条提交时间线、`7b5a91e` 文件构成、`7b5a91e..HEAD` 无代码变更、各阶段文档与测试 |
| `03_TECHNICAL_RISK_REGISTER.md` | 第 3.1/3.2 节代码位置、`alembic check`、CI 记录、密钥扫描 |
| `04_TEST_AND_DELIVERY_ASSESSMENT.md` | 4.1–4.4 执行记录、测试矩阵、评分依据 |
| `05_NEXT_PHASE_ROADMAP.md` | 03 的 P0/P1、04 的缺口矩阵 |
| `06_EXECUTIVE_SUMMARY.md` | 以上报告的结论汇总 |

---

## 六、无法验证的项目及原因

| 项目 | 原因 | 当前可确认的范围 |
|---|---|---|
| 当前 HEAD 的 E2E | 需要同时启动前后端、E2E 专用数据库与 Playwright；现有产物早于最后一次代码提交 | 历史登录/导出/E2E 可参考，不能证明当前 HEAD |
| 真实 Worker 端到端 | 需要启动 arq Worker、准备任务与 Redis 状态 | 代码路径与入队校验可读；运行结果未知 |
| 生产部署演练 | 未操作生产环境 | 可确认 Compose 生产变量 fail-closed |
| RLS 行为 | 数据库中不存在 RLS 策略 | 只能确认"未实现" |
| 数据库回滚 | 未执行 `alembic downgrade`（避免影响本地数据） | 可确认 13 个迁移均有 `downgrade` 函数 |
| 负载/性能 | 未执行压测 | 无结论 |
| 全量 Git 历史密钥扫描 | 仅扫描当前工作树与当前文件 | 当前树未发现硬编码密钥；历史 blob 未逐条扫描 |
| 生产数据隔离验证 | 未连接生产数据 | 仅代码级与本地库验证 |

---

## 七、审计行为声明

- 本轮仅读取代码、Git 历史与文档；执行了只读/本地测试与构建命令。
- **未修改任何业务代码、数据库结构、Migration、测试代码、认证/RBAC 逻辑、API 接口。**
- 测试运行过程中由脚本生成的临时文件 `backend/tests/_v3_final_results.json` 已删除，工作树恢复。
- 本轮唯一写入为 `docs/audits/FULL_PROJECT_AUDIT/` 下的 7 份审计报告。
- 未启动下一阶段开发，未修复任何已发现问题。
