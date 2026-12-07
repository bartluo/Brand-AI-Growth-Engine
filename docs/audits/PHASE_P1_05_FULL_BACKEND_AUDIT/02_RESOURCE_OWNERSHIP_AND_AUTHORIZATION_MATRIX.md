# 02 · 资源归属与授权矩阵（P1-05）

**审计基线：** `cdc615245e86fb15e98b14c90e7825119ea894bb`

本报告回答三个问题：每个 API 访问哪些租户资源、资源如何回溯到品牌、授权判定发生在读取/写入之前还是之后。

---

## 1. 授权基础设施事实（源码核实）

| 组件 | 位置 | 实际能力 | 明确边界 |
|---|---|---|---|
| `AuthMiddleware` | `backend/app/auth/middleware.py` L99-150 | 统一识别 JWT / DB API Key / 静态 env Key，构造 `AuthContext` | 只做身份识别，不做资源授权 |
| `BrandAccessMiddleware` | `backend/app/auth/middleware.py` L153-260 | 从 **三类来源** 提取品牌键并拦截：`/api/v1/brands/{uuid}` 路径、query `brand_id`、POST/PUT/PATCH JSON body 顶层 `brand_id` | 不解析 multipart；不解析 body 中的 `asset_id/document_id/task_id/topic_id`；不解析嵌套 JSON |
| `AuthContext.can_access_brand` | `backend/app/auth/context.py` L35-45 | 匿名拒绝；`is_super_admin` 放行；其余必须命中 `brand_ids` | 只认集合，不认“组织内品牌” |
| `assert_brand_access` | `backend/app/auth/resource_guard.py` L26-48 | 品牌键已知（path/query）时先授权后业务 | 资源不存在与无权限均返回 403（不泄露存在性） |
| `require_resource_brand` | `backend/app/auth/resource_guard.py` L51-91 | 按 path 资源 ID 查库 → 取 `brand_attr` → 授权 | 资源不存在时**放行给端点 404**；仅读 `request.path_params` |
| `require_resource_org` | `backend/app/auth/resource_guard.py` L94-136 | 资源 → 组织归属校验 | 仅 `ctx.org_id == 目标 org`，多组织用户会被误拒（保守方向） |

**关键结论：** 139 个路由中，只有落入上述三类品牌键的请求才会被全局中间件拦截；资源详情路由必须依赖 `require_resource_brand` 或端点内联断言。P1-05 的已确认风险全部位于“中间件覆盖不到、端点又未补资源级授权”的交集。

---

## 2. 资源模型 → 品牌归属链

| 资源模型 | 品牌归属字段 | 父资源链 | 品牌定位方式 |
|---|---|---|---|
| `Brand` | 自身 `id`；`org_id` | `Organization` | 直接 |
| `Product` | `brand_id` | — | 直接 |
| `BrandFact` | `brand_id` | `product_id`（可空，未校验同品牌） | 直接 |
| `QueryQuestion` | `brand_id` | — | 直接 |
| `AuthoritySource` | `brand_id` | `SourceCheck.source_id` | 直接 / 父资源 |
| `Competitor` | `brand_id` | `CompetitorSnapshot.competitor_id` | 直接 / 父资源 |
| `ContentTopic` | `brand_id` | `ContentAsset.topic_id` | 直接 |
| `ContentAsset` | `brand_id` | `ContentVersion.asset_id`；`ContentPlatformVersion.asset_id`；`ContentPerformance.asset_id` | 直接（子表冗余 `brand_id`） |
| `ContentStrategy` / `ContentCluster` / `ContentGap` | `brand_id` | — | 直接 |
| `KnowledgeDocument` | `brand_id` | `KnowledgeChunk.document_id` | 直接 / 父资源 |
| `WebsiteAudit` | `brand_id` | `WebsitePage.audit_id` | 直接 / 父资源 |
| `AITestRun` | `brand_id` | `AITestResult.run_id` | 直接 / 父资源 |
| `AgentRun` | `brand_id` | `TaskLog.run_id` | 直接 / 父资源 |
| `GrowthTask` | `brand_id` | `TaskLog.task_id`；`ApprovalRequest.task_id`（**未强制同品牌**） | 直接 / 父资源 |
| `GrowthDiagnosis` / `GrowthStrategy` / `GrowthPlan` / `GrowthRetest` | `brand_id` | `GrowthPlanItem.plan_id` | 直接 / 父资源 |
| `Organization` / `Team` / `TeamMember` / `UserOrgMember` | 组织边界（无 brand） | — | `ctx.org_id` |
| `UserBrandPermission` | `brand_id` + `user_id` | — | 直接（授权关系本身） |
| `ApiKey` | `org_id` + `scoped_brand_ids` | — | 组织 + 显式品牌集合 |

---

## 3. 路由 → 资源 → 授权矩阵（按模块）

> “机制”列为实际生效的代码判定；`中间件` 指 `BrandAccessMiddleware` 的三类品牌键提取。

### 3.1 品牌与组织

| 路由 | 资源 | 机制 | 授权发生在读写前 | 结论 |
|---|---|---|---|---|
| `GET /api/v1/brands` | `Brand`（按 org 过滤） | 内联 org 过滤，`org_id` 为空返回空集 | 是 | 安全 |
| `POST /api/v1/brands` | `Brand` | `brand.create` + 服务端归属（请求体无 org_id） | 是 | 安全 |
| `GET/PATCH /api/v1/brands/{brand_id}` | `Brand` | 中间件路径品牌键 | 是 | 安全 |
| `POST /api/v1/rbac/brands/{brand_id}/members` | `Brand` + `UserBrandPermission` | **仅 `_assert_org_access`（组织级）** | 授权在写入前，但只到组织粒度 | **R2 存在风险** |
| `DELETE /api/v1/rbac/brands/{brand_id}/members/{user_id}` | `UserBrandPermission` | **仅 `_assert_org_access`** | 同上 | **R3 存在风险** |
| `GET /api/v1/rbac/organizations` | `Organization` | `ctx.org_id` 过滤；为空不过滤 | 是 | 待验证（P3，宽松匿名） |
| `GET /api/v1/rbac/organizations/{org_id}/*` | `Organization`/`Team`/`UserOrgMember` | `_assert_org_access` | 是 | 安全 |
| `POST /api/v1/rbac/teams` | `Team` | 目标组织 org_admin 校验 | 是 | 安全 |
| `POST /api/v1/rbac/teams/members` | `Team` + `TeamMember` | 先取 team → `_assert_org_access` | 是 | 安全 |

### 3.2 内容工厂与内容策略

| 路由 | 资源 | 机制 | 结论 |
|---|---|---|---|
| `GET /api/v1/content/topics`、`GET /assets` | `ContentTopic`/`ContentAsset` | 中间件 query `brand_id` | 安全 |
| `POST /api/v1/content/topics` | `ContentTopic` | 中间件 body `brand_id` | 安全 |
| **`POST /api/v1/content/assets/generate`** | **`ContentTopic` → `ContentAsset`** | **仅 `content.edit`；未校验 topic 品牌** | **R1 存在风险（P1）** |
| `GET/PATCH /api/v1/content/assets/{asset_id}` 等 7 个资产路由 | `ContentAsset` 及子资源 | `require_resource_brand(ContentAsset, "asset_id")` | 安全 |
| `GET /api/v1/content/m12/strategies|clusters|gaps`、`POST analyze/generate/analyze-and-save` | `ContentStrategy`/`ContentCluster`/`ContentGap` | `assert_brand_access`（P1-04） | 安全 |
| `GET /api/v1/content/m12/optimizations/{brand_id}` | 优化引擎 | `assert_brand_access`（P1-01） | 安全 |
| `POST /api/v1/content/m12/adapt` | `ContentAsset` | 按 DB `asset.brand_id` `assert_brand_access`（P1-04） | 安全 |
| `POST /api/v1/content/m12/fact-verify` | 无（桩） | 无数据访问 | 无租户数据 |
| `POST /api/v1/content/m12/fact-verify/{asset_id}`、`assets/{asset_id}/{platforms,track,performance}` | `ContentAsset` | `require_resource_brand` | 安全 |

### 3.3 知识 / 官网审计 / 事实 / 问题 / 产品 / 信源 / 竞品

| 路由组 | 资源 | 机制 | 结论 |
|---|---|---|---|
| `POST /api/v1/knowledge/documents`（multipart） | `KnowledgeDocument` | 内联 `_check_brand`（中间件不解析 multipart） | 安全；`product_id` 未校验品牌 → P3 |
| `GET/DELETE/reprocess /knowledge/documents/{document_id}*` | `KnowledgeDocument`/`KnowledgeChunk` | `require_resource_brand` | 安全 |
| `POST /api/v1/knowledge/search` | 向量检索 | 内联 `_check_brand(payload.brand_id)` | 安全 |
| `POST/GET /api/v1/website-audits`、`/history` | `WebsiteAudit` | 中间件 body/query `brand_id` | 安全 |
| `GET /{audit_id}`、`/{audit_id}/pages`、`POST /{audit_id}/retry` | `WebsiteAudit`/`WebsitePage` | `require_resource_brand` | 安全 |
| `GET/POST /api/v1/facts` | `BrandFact` | 中间件 `brand_id`；`product_id` 未校验 | 安全；P3 引用完整性 |
| `PATCH /api/v1/facts/{fact_id}` | `BrandFact` | `require_resource_brand` | 安全 |
| `GET/POST /api/v1/questions`、`/bulk` | `QueryQuestion` | 中间件 `brand_id` | 安全 |
| `PATCH/DELETE /api/v1/questions/{question_id}` | `QueryQuestion` | `require_resource_brand` | 安全 |
| `GET/POST /api/v1/products` | `Product` | 中间件 `brand_id` | 安全 |
| `GET/PATCH/DELETE /api/v1/products/{product_id}` | `Product` | `require_resource_brand` | 安全 |
| `GET/POST /api/v1/authority-sources` | `AuthoritySource` | 中间件 `brand_id` | 安全 |
| `PATCH /{source_id}`、`POST /{source_id}/check`、`GET /{source_id}/checks` | `AuthoritySource`/`SourceCheck` | `require_resource_brand` | 安全 |
| `GET/POST /api/v1/competitors`、`GET /compare` | `Competitor` | 中间件 + 内联 `_check_brand`（内联跳过 API Key，但中间件已覆盖） | 安全（防御纵深 P3） |
| `PATCH /{competitor_id}`、`GET /{competitor_id}/history` | `Competitor`/`CompetitorSnapshot` | `require_resource_brand` | 安全 |

### 3.4 AI 可见性 / 增长 / 仪表盘 / 商业 / 审计

| 路由组 | 资源 | 机制 | 结论 |
|---|---|---|---|
| `POST /api/v1/ai-tests/runs` | `AITestRun` | 中间件 body `brand_id` + 入队校验 | 安全 |
| `GET /runs`、`/trends` | `AITestRun` | 中间件 query `brand_id` | 安全 |
| `GET /runs/{run_id}*`、`POST /runs/{run_id}/manual-results`、`PATCH /results/{result_id}/review` | `AITestRun`/`AITestResult` | `require_resource_brand` | 安全 |
| `POST /api/v1/growth/runs`、`GET /runs`、`GET /tasks`、`GET /approvals`、`GET /report`、`POST /plan` | `AgentRun`/`GrowthTask`/`ApprovalRequest` | 中间件 `brand_id` | 安全 |
| `GET /growth/runs/{run_id}*`、`POST /tasks/{task_id}/{cancel,retry,execute}`、`POST /approvals/{approval_id}/review` | `AgentRun`/`GrowthTask`/`ApprovalRequest` | `require_resource_brand` | 安全 |
| **`POST /api/v1/growth/approvals`** | **`ApprovalRequest` + `GrowthTask`** | **中间件只校验 body `brand_id`；`task_id` 未校验** | **R4 存在风险（P2）** |
| `POST /api/v1/growth/diagnose`、`/strategies/generate`、`/plans/generate`、`GET /diagnoses|strategies|plans|cockpit` | `GrowthDiagnosis` 等 | 中间件 query `brand_id` | 安全 |
| `POST /growth/retests/create` | `GrowthTask` → `GrowthRetest` | 先取 task → `assert_brand_access`（P1-02） | 安全 |
| `POST /growth/retests/{retest_id}/run`、`GET /diagnoses/{id}`、`GET /plans/{id}` | 对应模型 | `require_resource_brand` | 安全 |
| `GET /growth/retests` | `GrowthRetest` | 内联 401/403 + WHERE brand_id（P1） | 安全 |
| `GET /api/v1/dashboard/summary`、`/authority-sources/trend`、`/reports`、`/reports/export` | 聚合数据 | 中间件 query `brand_id` | 安全 |
| `GET /api/v1/usage/{brand_id}`、`/ai-costs/{brand_id}` | 商业数据 | `assert_brand_access`（P0-03） | 安全 |
| `GET /api/v1/audit-logs*` | `AuditLog`（全局） | `require_role(super_admin)` | 安全（平台级） |
| `POST/GET/revoke /api/v1/api-keys*` | `ApiKey` | P1-03 请求者授权 + 组织过滤 | 安全 |

---

## 4. 父子资源链攻击面逐项核对（对应任务书第五节）

| # | 检查项 | 结论 | 证据 |
|---|---|---|---|
| 1 | 只检查资源 ID 是否存在、不检查品牌归属 | **存在** | R1 `content.py` L86-114 |
| 2 | 只检查组织归属、不检查品牌权限 | **存在** | R2/R3 `rbac.py` L303-355 |
| 3 | 只检查父资源权限、允许访问其他品牌子资源 | 未发现 | 子资源均带 `brand_id` 或经父资源守卫 |
| 4 | 通过 `asset_id` 读取其他品牌 document | 未发现（无此资源链） | — |
| 5 | 通过 `task_id` 读取其他品牌 GrowthTask | 未发现 | 5 个 task 路由均有 `require_resource_brand`；`retests/create` P1-02 已修复 |
| 6 | 通过 `run_id` 获取其他品牌执行结果 | 未发现 | `AITestRun`/`AgentRun` 路由均有守卫 |
| 7 | 通过 `report_id` 获取其他品牌报告 | 未发现（报告按 brand_id 生成，无 report_id 路由） | — |
| 8 | 批量 ID 一次读取多个品牌资源 | 未发现 | 无批量 ID 入参（`/questions/bulk` 仅单品牌） |
| 9 | 查询后在业务层过滤导致越权数据已被读取 | 未发现 | 列表接口均为 SQL `WHERE brand_id` 先行 |
| 10 | 先调用 AI/第三方再检查资源归属 | 未发现（R1 属先写入后入队失败，不是先 AI 后授权） | `/adapt` 已按 P1-04 先授权 |

---

## 5. 矩阵结论

- **4 条已确认越权路径**全部集中在“间接资源 ID（topic_id/task_id/user_id）+ 组织级或缺失授权”。
- **115 条路由**具备确定性品牌守卫（资源守卫、内联断言或中间件三类品牌键）。
- **4 条待验证**为间接引用完整性/宽松模式问题，均未达到“已确认可利用跨租户读写”标准。
- 未发现 P0 级（跨组织敏感数据直接泄露或身份提权至平台级）路径。
