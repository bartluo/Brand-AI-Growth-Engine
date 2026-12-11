# P1-10C-R1 实施报告 — Competitors API Key 防御纵深修复

**任务编号：** `PHASE-P1-10C-R1-COMPETITORS-API-KEY-DEFENSE-IMPLEMENTATION-001`
**仓库：** `bartluo/Brand-AI-Growth-Engine`
**实施日期：** 2026-12-11（Asia/Shanghai）
**前置审计：** `PHASE-P1-10C-COMPETITORS-API-KEY-DEFENSE-IN-DEPTH-AUDIT-001`（7 份报告已合并至 `docs/audits/PHASE_P1_10C_COMPETITORS_API_KEY_AUDIT/`）

---

## 1. 授权基线与实施基线核验

| 项目 | 实际值 | 结论 |
|---|---|---|
| 授权基线 HEAD | `ccc9c9400201f31903189abc8ec0020dc3d22fc9` | 与授权要求一致 |
| 父提交 | `93953bcf692d7fbcb00ed3229ca376f36e3021ed` | 即 P1-10C 只读审计基线 |
| `origin/master` | `ccc9c9400201f31903189abc8ec0020dc3d22fc9` | 与本地 HEAD 一致，无远端推进 |
| 工作区状态 | `git status --porcelain` 无输出（clean） | 无未提交变更 |
| 前置审计文档 | `docs/audits/PHASE_P1_10C_COMPETITORS_API_KEY_AUDIT/` 下 7 份 `.md` 完整存在 | 满足实施依据要求 |
| 基线 CI Run | `48808082494`（headSha = `ccc9c94…`，status=completed，conclusion=success） | 进入终态且成功，可开始实施 |

基线 CI 三个 Job 的真实结果（`gh run view 48808082494 --json …`）：

| Job | 结论 | 开始 → 结束（UTC） |
|---|---|---|
| Frontend Checks (tsc + Next build) | success | 2026-12-11T14:57:52Z → 14:58:47Z |
| Backend Tests (pytest) | success | 2026-12-11T14:57:52Z → 15:01:25Z |
| Database Migrations (Alembic + pgvector) | success | 2026-12-11T14:57:52Z → 14:58:57Z |

> 该 Run 是**变更前**基线证据，不代表本轮修改后的测试结果；本轮变更对应的 CI Run 见
> `02_P1_10C_R1_TEST_EXECUTION_REPORT.md` 与 `04_P1_10C_R1_FINAL_ACCEPTANCE_REPORT.md`。

---

## 2. 修改文件清单

| # | 文件 | 类型 | 说明 |
|---|---|---|---|
| 1 | `backend/app/routers/competitors.py` | 修改 | 删除本地 `_check_brand`，三个品牌键端点统一改用 `assert_brand_access` |
| 2 | `backend/app/routers/dashboard.py` | 修改 | `GET /api/v1/reports`、`GET /api/v1/reports/export` 增加端点级品牌授权 |
| 3 | `backend/tests/test_p1_10c_competitor_api_key_isolation.py` | 新增 | 18 个专项测试（T-01～T-18），真实 API Key + 真实 HTTP + 数据库副作用断言 |

**未修改（明确留白）：** `app/auth/context.py`、`app/auth/middleware.py`、`app/auth/resource_guard.py`、
`app/auth/api_key_service.py`、`app/worker/*`、`app/growth/*`、`app/models/*`、`alembic/**`、
`frontend/**`、`app/dashboard/reports.py`、`app/competitor/compare.py`、P1-10B / U6 相关代码与测试。

---

## 3. 修改一：Competitors 品牌授权统一

### 3.1 修改前（缺口）

`backend/app/routers/competitors.py` 使用本地函数：

```python
def _check_brand(ctx: AuthContext, brand_id: uuid.UUID, label: str) -> None:
    """JWT 用户做品牌归属校验；API Key 走其作用域；宽松模式匿名跳过。"""
    if ctx.user_id is not None and not ctx.is_super_admin:
        if not ctx.can_access_brand(brand_id):
            ...
```

API Key 身份的 `ctx.user_id is None`，因此整个 `if` 分支被跳过 —— 三个品牌键端点
（`GET /api/v1/competitors`、`POST /api/v1/competitors`、`GET /api/v1/competitors/compare`）
**没有端点级品牌授权**，安全完全依赖全局 `BrandAccessMiddleware` 这一道防线。

### 3.2 修改后

```python
from app.auth.resource_guard import assert_brand_access, require_resource_brand
```

| 路由 | 行号 | 修复后调用 |
|---|---|---|
| `GET /api/v1/competitors` | `competitors.py:32` | `assert_brand_access(ctx, brand_id, "GET /competitors")` |
| `POST /api/v1/competitors` | `competitors.py:45` | `assert_brand_access(ctx, payload.brand_id, "POST /competitors")` |
| `GET /api/v1/competitors/compare` | `competitors.py:97` | `assert_brand_access(ctx, brand_id, "GET /competitors/compare")` |

`assert_brand_access`（`app/auth/resource_guard.py:26-48`）的语义：

1. 未认证：`settings.rbac_strict` 为真 → 401；宽松模式保留历史匿名兼容（直接 return）；
2. `super_admin` → 放行；
3. JWT / API Key 一律要求命中 `ctx.can_access_brand(brand_id)`，否则 403 且带
   `X-RBAC-Error: RBAC_BRAND_ACCESS_DENIED`。

与本地 `_check_brand` 的关键差异：**不再以 `ctx.user_id` 是否存在作为是否校验的开关**，
API Key（restricted scope）同样进入品牌判定。

### 3.3 修改原因

- 审计结论 RISK-P1-10C-01（防御纵深缺陷）：中间件当前能拦截，但端点自身无第二道防线；
  一旦中间件提取范围/顺序调整，三个端点会直接暴露。
- 统一守卫可消除"同一仓库两套品牌判定语义"的实现分歧（本地函数与 `resource_guard`）。

### 3.4 行为保持

- 合法 JWT 行为不变（仍走 `can_access_brand`）；
- 合法 API Key 行为不变（restricted 作用域内品牌放行）；
- 同组织未授权品牌 / 跨组织品牌 → 403；
- strict 模式匿名 → 401；非 strict 模式匿名兼容行为不变；
- `super_admin` 行为不变；
- 未修改 `AuthContext` 字段、未修改中间件、未扩大任何 Key 的品牌作用域。

---

## 4. 修改二：创建竞品的写入前品牌归属断言

`create_competitor` 现在的顺序（`competitors.py:43-62`）：

1. `assert_brand_access(ctx, payload.brand_id, "POST /competitors")`（第 45 行，**数据库写入之前**）
2. `db.get(Brand, payload.brand_id)` 存在性检查（保留，未删除）
3. `Competitor` 创建 + `commit`
4. `CompetitorSnapshot`（`brand_id=comp.brand_id`）写入 + `commit`
5. 返回 `CompetitorOut`（请求/响应契约未变）

设计约束遵守情况：

- 未使用 `ctx.org_id == brand.org_id` 作为授权依据（JWT 单一 `org_id` 不是用户全部组织关系的权威集合）；
- 未删除 Brand 存在性检查；
- 未修改 `Competitor` / `CompetitorSnapshot` 模型；
- 拒绝发生在任何 `db.add` 之前 → 越权创建不产生 `Competitor`，也不产生 `CompetitorSnapshot`
  （由 T-05 / T-06 的计数断言证明）。

---

## 5. 修改三：报告与导出接口的端点级品牌校验

`backend/app/routers/dashboard.py`：

| 接口 | 行号 | 变更 |
|---|---|---|
| `GET /api/v1/reports` | `dashboard.py:59-68` | 注入 `ctx: AuthContext = Depends(get_auth_context)`；`build_report` 之前 `assert_brand_access(ctx, brand_id, "GET /reports")` |
| `GET /api/v1/reports/export` | `dashboard.py:73-82` | 同上，标签 `GET /reports/export`，在 `build_report` 之前执行 |

修改原因：`report_type=competitor` 时 `build_report` 会调用
`compare_competitors(brand_id)`（`app/dashboard/reports.py:45-46`），属于 Competitors 数据的
**间接读取入口**，此前只有中间件一道防线。

保持：`report_type` / `period` / `format` 参数与校验正则、响应结构、其他报告类型行为均未改动；
未注入 `dashboard_summary` 与 `authority_trend`（非 Competitors 直接数据路径，本轮明确排除）。

---

## 6. 明确不实施项（审计建议的处理决定）

| 风险编号 | 审计建议 | 本轮决定与理由 |
|---|---|---|
| RISK-P1-10C-03 | `compare_competitors(brand_id, expected_brand_id=brand_id)` 同值比较 | **不实施**。两个值同源（都来自未验证输入），不构成授权检查，只增加无效参数。调用方身份与品牌授权在可信边界（路由 + 中间件）完成 |
| RISK-P1-10C-06 | `CompetitorSnapshot.brand_id` 加 FK / 历史数据修复 | **不实施**。本轮禁止数据库迁移；该列为 NOT NULL 且写入侧已与父 `Competitor.brand_id` 一致（T-04 断言） |
| RISK-P1-10C-07 | Agent 工具授权模型改造 | **不实施**。Worker 执行期 API Key 授权逻辑保持原样，仅补 `mode=AUDIT` 真实链路测试（T-17） |
| RISK-P1-10C-08 | 静态环境 Key 权限集调整 | **不实施**。不授予额外权限 |

---

## 7. 实际 Git diff 摘要

```
 backend/app/routers/competitors.py                  |  11 +--    （-7 / +4：删本地守卫，改 3 处调用 + 导入）
 backend/app/routers/dashboard.py                    |  10 ++-    （+8 / -2：导入、ctx 注入、2 处断言）
 backend/tests/test_p1_10c_competitor_api_key_isolation.py | 新增 735 行（18 个测试）
```

净变更范围：**2 个源文件 + 1 个新增测试文件**，无模型、迁移、Worker、前端、API 契约改动。

---

## 8. 与 P1-10B / U6 的关系

- 本轮未修改 U6 已关闭涉及的任何代码与测试（`app/growth/*`、`app/worker/*`、P1-10B 测试文件均零改动）；
- `mode=AUDIT` 新增测试只**调用**现有 Worker 入口 `run_growth_agent`，不修改其授权逻辑；
- P1-10B 回归测试（`test_p1_10b_agent_tool_brand_isolation.py`，24 项）在本轮全部通过，见测试执行报告。

---

## 9. 未完成事项与残留风险

| 项 | 状态 | 说明 |
|---|---|---|
| 前端 `tsc` / `next build` 本地执行 | **未执行（环境限制）** | 本机未安装 Node.js（`where.exe node` 无结果），前端零改动；由 CI `Frontend Checks` Job 验证，不写成"本地通过" |
| 端点级守卫与中间件的顺序关系 | 已知 | 品牌键端点由中间件先返回 403；端点守卫是第二道防线，其自身判定由 T-18 单点证明，端到端只证明外部可观测契约 |
| `CompetitorSnapshot.brand_id` 无 FK | 保留（RISK-06） | 本轮不迁移；写入一致性由应用层保证并有测试断言 |
| `dashboard_summary` / `authority_trend` 无端点级品牌断言 | 保留（范围外） | 非本轮审计确认的 Competitors 数据直接访问路径 |
