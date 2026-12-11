# 01 — P1-10C 攻击面清单（Competitors API）

- 阶段：`PHASE-P1-10C-COMPETITORS-API-KEY-DEFENSE-IN-DEPTH-AUDIT-001`
- 审计性质：只读（本轮未修改任何业务代码、测试、模型、迁移、契约、前端）
- 授权基线 HEAD：`93953bcf692d7fbcb00ed3229ca376f36e3021ed`
- 仓库：`bartluo/Brand-AI-Growth-Engine`
- 审计日期：2026-12-11
- 前置状态：P1-10B / U6 已由项目负责人正式关闭，本报告不回退、不覆盖、不重新解释 U6。

## 0. 基线核验

```
$ git rev-parse HEAD
93953bcf692d7fbcb00ed3229ca376f36e3021ed
$ git status --porcelain
(空，工作区 clean)
```

最近三笔提交（与 P1-10B 收尾一致）：

```
93953bc docs(security): finalize P1-10B acceptance CI evidence
7943569 docs(security): finalize P1-10B task log snapshot evidence
9943cd6 test(security): query task logs by growth task ids
```

CI 基线证据（沿用 P1-10B 收尾结论，本阶段未触发新 CI）：Run `48803389650`，三 Job
`150047123430` / `150047124052` / `150047124153` 均 success，对应提交 `93953bc`。

## 1. 应用装配与中间件顺序

文件：`backend/app/main.py`

- L79–L95：中间件 add 顺序。真实请求方向（外→内）为
  `CorsErrorHeaders → Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → route`（L71 注释）。
  - `app.add_middleware(AuthMiddleware)`（L94）→ 唯一认证入口，注入 `request.state.auth`。
  - `app.add_middleware(BrandAccessMiddleware)`（L93）→ 读取 `request.state.auth` 做品牌隔离。
- L112：`app.include_router(competitors.router)` —— Competitors 路由在全局中间件链内注册。

结论：Competitors 的每一次 HTTP 请求都必然经过 `AuthMiddleware` 与 `BrandAccessMiddleware`；
不存在“绕过中间件直接进入路由”的注册方式。

## 2. Competitors HTTP 路由全量清单

文件：`backend/app/routers/competitors.py`（113 行）
`router = APIRouter(prefix="/api/v1/competitors", tags=["M09 竞品情报"])`（L19）

| # | 方法 | 路径 | 处理函数 | 认证/权限依赖 | 品牌校验来源 | 行号 |
|---|---|---|---|---|---|---|
| R1 | GET | `/api/v1/competitors` | `list_competitors` | `require_permission("competitor.view")` | `brand_id` 必填 query + `_check_brand` | L30–L46 |
| R2 | POST | `/api/v1/competitors` | `create_competitor` | `require_permission("competitor.edit")` | body `payload.brand_id` + `_check_brand` + `db.get(Brand)` | L49–L68 |
| R3 | PATCH | `/api/v1/competitors/{competitor_id}` | `update_competitor` | `require_permission("competitor.edit")` + `require_resource_brand(Competitor, "competitor_id")` | 资源归属守卫（读库真实 `brand_id`） | L71–L98 |
| R4 | GET | `/api/v1/competitors/compare` | `comparison` | `require_permission("competitor.view")` | `brand_id` 必填 query + `_check_brand` | L101–L106 |
| R5 | GET | `/api/v1/competitors/{competitor_id}/history` | `history` | `require_permission("competitor.view")` + `require_resource_brand(Competitor, "competitor_id")` | 资源归属守卫 | L109–L113 |

关键事实：

1. **不存在 DELETE 路由**。`grep -n "@router" competitors.py` 仅返回上述 5 个装饰器，
   无 `@router.delete`。因此攻击矩阵 A4（删除他品牌竞品）在当前基线**无入口**，
   详见 `04` 文档 A4 项。
2. R1/R2/R4 的品牌校验是 `_check_brand`（L22–L27），其条件为
   `if ctx.user_id is not None and not ctx.is_super_admin`（L24）——
   **API Key（`user_id is None`）在端点层被完全跳过**。
3. R3/R5 使用 `require_resource_brand`（`backend/app/auth/resource_guard.py` L51–L91），
   该守卫**不区分 auth_type**，对 API Key 同样生效。

## 3. 相关非 Competitors 入口（间接读取 Competitor 数据）

文件：`backend/app/routers/dashboard.py`

| # | 方法 | 路径 | 处理函数 | 权限依赖 | 品牌校验来源 | 行号 |
|---|---|---|---|---|---|---|
| R6 | GET | `/api/v1/reports` | `report`（`report_type` 允许 `competitor`） | `require_permission("report.view")` | **仅** `BrandAccessMiddleware` query 提取 | L55–L62 |
| R7 | GET | `/api/v1/reports/export` | `export_report` | `require_permission("report.export")` | **仅** `BrandAccessMiddleware` query 提取 | L65–L73 |
| R8 | GET | `/api/v1/dashboard/summary` | `dashboard_summary` | `require_permission("dashboard.view")` | **仅** `BrandAccessMiddleware` query 提取 | L20–L23 |
| R9 | GET | `/api/v1/authority-sources/trend` | `authority_trend` | `require_permission("authority.view")` | **仅** `BrandAccessMiddleware` query 提取 | L26–L31 |

其中 R6/R7 在 `report_type=competitor` 时经
`backend/app/dashboard/reports.py` L47–L48 调用 `compare_competitors(brand_id)`，
**真实读取 Competitor 表数据**。这构成 Competitors 数据的第二条访问路径。

文件：`backend/app/routers/growth.py`

| # | 方法 | 路径 | 处理函数 | 权限依赖 | 品牌校验来源 | 行号 |
|---|---|---|---|---|---|---|
| R10 | POST | `/api/v1/growth/runs` | `create_run` | `require_permission("growth.run")` | body `brand_id`（中间件）+ `enqueue_agent_run` 内 `_verify_brand_access` | L41–L60 |
| R11 | GET | `/api/v1/growth/runs` | `list_runs` | `require_permission("growth.view")` | 仅中间件 query | L63–L74 |

R10 的 Agent 运行在 `mode=AUDIT` 时经
`backend/app/growth/orchestrator.py` L61 触发 `competitor_scan` 工具
（`backend/app/growth/tools.py` L268–L271）读取 Competitors 数据。这是第三条访问路径。

## 4. API Key 管理入口（身份来源）

文件：`backend/app/routers/api_keys.py`

- L31 `org_id`、L35 `brand_scope_mode`（`^(restricted|organization_all)$`）为请求体字段。
- L75–L85 `_resolve_requester_org`：请求者 `ctx.org_id` 必须等于 `requested_org_id`，否则 403。
- L115/L182/L198：`organization_all` 分支做额外授权判断。
- L241：最终调用 `create_api_key(..., brand_scope_mode=body.brand_scope_mode)`。

结论：Key 的 `org_id` 与品牌作用域由创建期写入数据库，运行期**不再采信请求体**（见 `02` 文档）。

## 5. 认证依赖符号清单

| 符号 | 文件:行 | 作用 | 对 API Key 是否生效 |
|---|---|---|---|
| `AuthMiddleware.dispatch` | `auth/middleware.py` L99–L150 | 唯一认证入口，写 `request.state.auth` | 是（L130–L138） |
| `BrandAccessMiddleware.dispatch` | `auth/middleware.py` L156–L207 | 品牌隔离拦截 | 是（L194–L202） |
| `get_auth_context` | `auth/dependencies.py` L22–L27 | 读取 `request.state.auth` | 是 |
| `require_permission` | `auth/dependencies.py` L126–L149 | 权限码判定 | 是（L142–L146） |
| `require_authenticated` | `auth/dependencies.py` L69–L86 | 仅要求已认证 | 是 |
| `require_resource_brand` | `auth/resource_guard.py` L51–L91 | 资源→品牌归属校验 | 是（不区分 auth_type） |
| `assert_brand_access` | `auth/resource_guard.py` L26–L48 | 统一品牌判定 | 是（不区分 auth_type） |
| `_check_brand`（本地私有） | `routers/competitors.py` L22–L27 | 端点级品牌判定 | **否**（L24 排除 API Key） |

## 6. 攻击面小结

1. Competitors 直接路由 5 个，全部位于全局中间件链内。
2. 其中 3 个（R1/R2/R4）端点层品牌判定对 API Key 失效，实际隔离**单点依赖** `BrandAccessMiddleware`。
3. 2 个（R3/R5）由 `require_resource_brand` 提供端点级兜底，对 API Key 有效。
4. 间接读取 Competitors 数据的路径至少 3 条：R6/R7（报告）、R10→`competitor_scan`（Agent）、
   以及 `growth/signals.py` L108 / `growth/opportunity.py` L108 / `growth/diagnoser.py` L72–L73 /
   `growth/report.py` L87–L88 的只读计数（这些在请求期由各自路由的品牌断言保护，见 `03`）。
5. 无 DELETE 路由 → A4 不适用（有代码证据）。

## 7. 不确定性

- 本报告为静态代码审计，未在本轮执行任何测试或数据库操作；“测试是否通过”以代码断言与
  CI 历史为依据，非本轮运行结果。
- 未审计前端是否直接拼装 `brand_id`；前端不构成后端授权边界，故不纳入漏洞判定。
