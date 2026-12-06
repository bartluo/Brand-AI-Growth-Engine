# Stage 17 / RBAC P1 / Phase 2 — Permission Scope Inventory

**审查 HEAD**：`319615241cb33f961905653af0ec831e7060aab1`
**审计性质**：只读路由权限清单（不修改任何仓库文件）
**源文件**：21 个 router 模块 + resolver.py + dependencies.py + resource_guard.py + api_key.py + jwt.py

---

## 一、完整路由权限矩阵（全部 21 router 模块）

### 命名约定
- **Auth** = JWT / API Key / Super Admin 认证类型
- **Perm** = require_permission 码
- **Role** = require_role 角色
- **brand_id src** = path / query / body / resource / none
- **Brand Guard** = require_resource_brand 资源归属检查
- **Scope Risk** = HIGH（无品牌上下文却操作品牌数据）/ MEDIUM（有品牌上下文但无 per-brand 权限检查）/ LOW（无品牌数据 / 只读列表）/ OK（系统级明确）

---

### 1. `brands.py` — `/api/v1/brands`

| 路由 | 方法 | 认证 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|---|
| `/brands` | GET | JWT | brand.view | query（隐含 ctx.brand_ids 过滤）| — | ORGANIZATION + 品牌可访问列表 | LOW |
| `/brands` | POST | JWT | brand.create | body（新品牌归属 org）| — | ORGANIZATION（创建品牌属于组织）| MEDIUM |
| `/brands/{brand_id}` | GET | JWT | brand.view | path | — | BRAND | **MEDIUM** — 无 Brand Guard，仅依赖 BrandAccessMiddleware membership |
| `/brands/{brand_id}` | PATCH | JWT | brand.edit | path | — | BRAND | **HIGH** — 无 Brand Guard + require_permission 用全局 permission_codes |

---

### 2. `content.py` — `/api/v1/content`

| 路由 | 方法 | 认证 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|---|
| `/topics` | GET | JWT | content.view | query | — | BRAND | MEDIUM |
| `/topics` | POST | JWT | content.edit | body | — | BRAND | MEDIUM |
| `/assets/generate` | POST | JWT | content.edit | body | — | BRAND | MEDIUM |
| `/assets` | GET | JWT | content.view | query | — | BRAND | MEDIUM |
| `/assets/{asset_id}` | GET | JWT | content.view | resource | ✅ ContentAsset | BRAND | MEDIUM（Guard 只检查 membership）|
| `/assets/{asset_id}` | PATCH | JWT | content.edit | resource | ✅ ContentAsset | BRAND | **HIGH** — 全局 content.edit 可作用于任何 membership 内品牌 |
| `/assets/{asset_id}/fact-check` | POST | JWT | content.edit | resource | ✅ ContentAsset | BRAND | **HIGH** |
| `/assets/{asset_id}/submit` | POST | JWT | content.edit | resource | ✅ ContentAsset | BRAND | **HIGH** |
| `/assets/{asset_id}/approve` | POST | JWT | content.publish | resource | ✅ ContentAsset | BRAND | **HIGH** |
| `/assets/{asset_id}/reject` | POST | JWT | content.publish | resource | ✅ ContentAsset | BRAND | **HIGH** |
| `/assets/{asset_id}/publish` | POST | JWT | content.publish | resource | ✅ ContentAsset | BRAND | **HIGH** |
| `/assets/{asset_id}/versions` | GET | JWT | content.view | resource | ✅ ContentAsset | BRAND | MEDIUM（只读）|

---

### 3. `content_strategy.py` — `/api/v1/content/strategy`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `/intent` | POST | content.strategy | body | — | BRAND | MEDIUM |
| `/strategies` | GET | content.view | query | — | BRAND | MEDIUM |
| `/strategies/analyze` | POST | content.strategy | body | — | BRAND | MEDIUM |
| `/strategies/generate` | POST | content.strategy | body | — | BRAND | MEDIUM |
| `/clusters/analyze` | GET | content.view | query | — | BRAND | MEDIUM |
| `/clusters` | GET | content.view | query | — | BRAND | MEDIUM |
| `/clusters/analyze-and-save` | POST | content.strategy | body | — | BRAND | MEDIUM |
| `/gaps` | GET | content.view | query | — | BRAND | MEDIUM |
| `/fact-verify` | POST | content.edit | body | — | BRAND | MEDIUM |
| `/fact-verify/{asset_id}` | POST | content.edit | resource | ✅ ContentAsset | BRAND | **HIGH** |
| `/platforms` | GET | content.view | — | — | BRAND | LOW |
| `/adapt` | POST | content.edit | body | — | BRAND | MEDIUM |
| `/assets/{asset_id}/platforms` | GET | content.view | resource | ✅ ContentAsset | BRAND | MEDIUM |

---

### 4. `growth.py` — `/api/v1/growth`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `/runs` | GET | growth.view | query | — | BRAND | MEDIUM |
| `/runs` | POST | growth.run | query/body | — | BRAND | MEDIUM |
| `/runs/{run_id}` | GET | growth.view | resource | ✅ AgentRun | BRAND | MEDIUM |
| `/runs/{run_id}/metrics` | GET | growth.view | resource | ✅ AgentRun | BRAND | MEDIUM |
| `/tasks` | POST | growth.run | body | — | BRAND | MEDIUM |
| `/tasks` | GET | growth.view | query | — | BRAND | MEDIUM |
| `/tasks/{task_id}` | GET | growth.view | resource | ✅ GrowthTask | BRAND | MEDIUM |
| `/tasks/{task_id}` | PATCH | growth.edit | resource | ✅ GrowthTask | BRAND | **HIGH** |
| `/tasks/{task_id}/run` | POST | growth.run | resource | ✅ GrowthTask | BRAND | **HIGH** |
| `/tasks/{task_id}/cancel` | POST | growth.run | resource | ✅ GrowthTask | BRAND | **HIGH** |
| `/approvals` | POST | growth.approve | body | — | BRAND | MEDIUM |
| `/approvals` | GET | growth.view | query | — | BRAND | MEDIUM |
| `/approvals/{approval_id}` | POST | growth.approve | resource | ✅ ApprovalRequest | BRAND | **HIGH** |
| `/tasks/approve-batch` | POST | growth.approve | body | — | BRAND | MEDIUM |

---

### 5. `growth_m13.py` — `/api/v1/growth/m13`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `/diagnoses` | POST | growth.run | body | — | BRAND | MEDIUM |
| `/diagnoses` | GET | growth.view | query | — | BRAND | MEDIUM |
| `/diagnoses/{id}` | GET | growth.view | resource | ✅ GrowthDiagnosis | BRAND | MEDIUM |
| `/plans` | POST | growth.run | body | — | BRAND | MEDIUM |
| `/plans/generate` | POST | growth.run | body | — | BRAND | MEDIUM |
| `/plans/{plan_id}/retest` | POST | growth.run | resource | ✅ GrowthRetest | BRAND | **HIGH** |
| `/plans` | GET | growth.view | query | — | BRAND | MEDIUM |

---

### 6. `ai_tests.py` — `/api/v1/ai-tests`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `/platforms` | GET | ai_test.view | — | — | BRAND？平台列表 | LOW |
| `/runs` | POST | ai_test.run | body | — | BRAND | MEDIUM |
| `/runs` | GET | ai_test.view | query | — | BRAND | MEDIUM |
| `/runs/{run_id}` | GET | ai_test.view | resource | ✅ AITestRun | BRAND | MEDIUM |
| `/runs/{run_id}/results` | GET | ai_test.view | resource | ✅ AITestRun | BRAND | MEDIUM |
| `/runs/{run_id}/metrics` | GET | ai_test.view | resource | ✅ AITestRun | BRAND | MEDIUM |
| `/trends` | GET | ai_test.view | query | — | BRAND | MEDIUM |
| `/runs/{run_id}/manual-results` | POST | ai_test.run | resource | ✅ AITestRun | BRAND | **HIGH** |
| `/results/{result_id}/review` | PATCH | ai_test.run | resource | ✅ AITestResult | BRAND | **HIGH** |

---

### 7. `authority.py` — `/api/v1/authority-sources`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `""` | GET | authority.view | query | — | BRAND | MEDIUM |
| `""` | POST | authority.edit | body | — | BRAND | MEDIUM |
| `"/{source_id}"` | PATCH | authority.edit | resource | ✅ AuthoritySource | BRAND | **HIGH** |
| `"/{source_id}/check"` | POST | authority.edit | resource | ✅ AuthoritySource | BRAND | **HIGH** |
| `"/{source_id}/checks"` | GET | authority.view | resource | ✅ AuthoritySource | BRAND | MEDIUM |

---

### 8. `knowledge.py` — `/api/v1/knowledge`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `/upload` | POST | knowledge.upload | body | — | BRAND | MEDIUM |
| `""` | GET | knowledge.view | query | — | BRAND | MEDIUM |
| `"/{doc_id}"` | GET | knowledge.view | resource | ✅ KnowledgeDocument | BRAND | MEDIUM |
| `"/{doc_id}/content"` | GET | knowledge.view | resource | ✅ KnowledgeDocument | BRAND | MEDIUM |
| `"/{doc_id}"` | PATCH | knowledge.edit | resource | ✅ KnowledgeDocument | BRAND | **HIGH** |
| `"/{doc_id}"` | DELETE | knowledge.delete | resource | ✅ KnowledgeDocument | BRAND | **HIGH** |
| `"/sync"` | POST | knowledge.view | query/body | — | BRAND | MEDIUM |

---

### 9. `website_audits.py` — `/api/v1/website-audits`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `"/run"` | POST | website_audit.run | body | — | BRAND | MEDIUM |
| `""` | GET | website_audit.view | query | — | BRAND | MEDIUM |
| `"/{audit_id}"` | GET | website_audit.view | resource | ✅ | BRAND | MEDIUM |
| `"/{audit_id}/report"` | GET | website_audit.view | resource | ✅ | BRAND | MEDIUM |

---

### 10. `api_keys.py` — `/api/v1/api-keys` — **专题**

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `""` | POST | api_key.manage | — | — | **SCOPE_UNKNOWN** | **HIGH** — 无 brand_id，无 Brand Guard；创建 API Key 时 body 含 `role_code` 和 `scoped_brand_ids`，但权限检查本身无品牌上下文 |
| `""` | GET | api_key.manage | — | — | **SCOPE_UNKNOWN** | **MEDIUM**（只读）|
| `"/{key_id}/revoke"` | POST | api_key.manage | — | — | **SCOPE_UNKNOWN** | **MEDIUM**（撤销为管理操作）|

---

### 11. `rbac.py` — `/api/v1/rbac`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `/organizations` | GET | org.view | — | — | ORGANIZATION | MEDIUM |
| `/organizations` | POST | org.edit | — | — | ORGANIZATION | MEDIUM |
| `/organizations/{org_id}` | GET | org.view | path | — | ORGANIZATION | MEDIUM |
| `/organizations/{org_id}/teams` | GET | team.view | path | — | ORGANIZATION | LOW |
| `/organizations/{org_id}/members` | GET | org.view | path | — | ORGANIZATION | MEDIUM |
| `/organizations/{org_id}/members` | POST | org.manage_users | path | — | ORGANIZATION | MEDIUM |
| `/teams` | POST | team.edit | body | — | ORGANIZATION | MEDIUM |
| `/teams/{team_id}/members` | GET | team.view | path | — | ORGANIZATION | LOW |
| `/teams/members` | POST | team.edit | body | — | ORGANIZATION | MEDIUM |
| `/teams/{team_id}/members/{user_id}` | DELETE | team.edit | path | — | ORGANIZATION | MEDIUM |
| `/brands/{brand_id}/members` | POST | brand.manage_members | path | — | BRAND | MEDIUM |
| `/brands/{brand_id}/members/{user_id}` | DELETE | brand.manage_members | path | — | BRAND | MEDIUM |
| `/roles` | GET | authenticated | — | — | SYSTEM | LOW |
| `/permissions` | GET | authenticated | — | — | SYSTEM | LOW |
| `/users` | POST | role=super_admin | — | — | **SYSTEM** | **OK** — require_role("super_admin") 是明确的系统级守门 |

---

### 12. `audit_logs.py` — `/api/v1/audit-logs`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `""` | GET | role=super_admin | — | — | **SYSTEM** | **OK** |
| `"/stats"` | GET | role=super_admin | — | — | **SYSTEM** | **OK** |

---

### 13. `auth.py` — `/api/v1/auth`

| 路由 | 方法 | 认证 | 权限码 | 作用域 | 风险 |
|---|---|---|---|---|---|
| `/register` | POST | 公开 | — | PUBLIC | LOW |
| `/login` | POST | 公开 | — | PUBLIC | LOW |
| `/refresh` | POST | refresh token | — | USER | LOW |
| `/me` | GET | JWT | authenticated | USER | LOW |

---

### 14. `commercial.py` — `/api/v1/commercial`

| 路由 | 方法 | 权限码 | brand_id 来源 | Brand Guard | 作用域 | 风险 |
|---|---|---|---|---|---|---|
| `/plans` | GET | authenticated | — | — | USER/ORG | LOW |
| `/usage/{brand_id}` | GET | report.view | path | — | BRAND | MEDIUM（只读）|
| `/ai-costs/{brand_id}` | GET | cost.view | path | — | BRAND | MEDIUM（只读）|

---

### 15. 其他 router

| Router | 路由 | 权限码 | 作用域 | 风险 |
|---|---|---|---|---|
| competitors.py | GET/POST/PATCH + compare | competitor.view/edit | BRAND | HIGH on PATCH/POST |
| facts.py | GET/POST/PATCH | fact.view/edit | BRAND | HIGH on PATCH/POST |
| products.py | GET/POST/PATCH/DELETE | product.view/edit | BRAND | HIGH on PATCH/POST/DELETE |
| questions.py | GET/POST/PATCH/DELETE | question.view/edit | BRAND | HIGH on PATCH/POST/DELETE |
| dashboard.py | GET /views | dashboard.view / authority.view / report.view / report.export | BRAND（query brand_id 过滤）| LOW |
| health.py | GET /health | — | PUBLIC | LOW |

---

## 二、SYSTEM / ORGANIZATION / BRAND 三层作用域分类草案

### 三层权限模型定义

| 层级 | 定义 | 示例权限码 | 说明 |
|---|---|---|---|
| **SYSTEM** | 跨组织全局操作，仅 super_admin | super_admin.\*, audit_log.view, platform.security | 不与任何 brand/org 关联 |
| **ORGANIZATION** | 组织范围操作，由 org_admin 等角色授予 | org.view/edit/manage_users, team.view/edit | 隐含该组织内所有 brand |
| **BRAND** | 品牌范围操作，必须关联 brand_id | content.view/edit/publish, brand.edit, growth.\*, knowledge.\* | **核心漏洞层 — 当前全并集** |

### 权限码分类草案

| 权限码 | 当前代码事实 | 建议作用域 | 业务确认状态 | 依据 |
|---|---|---|---|---|
| super_admin.* | 全局唯一角色 | **SYSTEM** | ✅ 明确 | require_role("super_admin") 直接拦截 |
| audit_log.view | 仅 require_role("super_admin") | **SYSTEM** | ✅ 明确 | audit_logs.py L24 |
| org.view | require_permission + org_id 路由 | **ORGANIZATION** | BUSINESS_DECISION_REQUIRED | 是否允许 org_admin 自动获得品牌权限？|
| org.edit | 同上 | **ORGANIZATION** | BUSINESS_DECISION_REQUIRED | |
| org.manage_users | 同上 | **ORGANIZATION** | BUSINESS_DECISION_REQUIRED | |
| team.view/edit | 同上 | **ORGANIZATION** | BUSINESS_DECISION_REQUIRED | |
| brand.view | require_permission + brand_id path | **BRAND** | ✅ 合理 | |
| brand.edit | 同上 | **BRAND** | ✅ 合理 | |
| brand.create | POST /brands（新品牌归属 org）| **ORGANIZATION** | BUSINESS_DECISION_REQUIRED | 创建品牌是组织级操作？|
| brand.manage_members | rbac.py /brands/{bid}/members | **BRAND** | ✅ 合理 | |
| content.view/edit/publish/strategy | require_permission + asset resource | **BRAND** | ✅ 合理 | |
| knowledge.view/edit/delete/upload | require_permission + document resource | **BRAND** | ✅ 合理 | |
| growth.view/run/edit/approve | require_permission + run/task resource | **BRAND** | ✅ 合理 | |
| ai_test.view/run | require_permission + run resource | **BRAND** | ✅ 合理 | |
| authority.view/edit | require_permission + source resource | **BRAND** | ✅ 合理 | |
| competitor.view/edit | require_permission + competitor resource | **BRAND** | ✅ 合理 | |
| fact.view/edit | require_permission + fact resource | **BRAND** | ✅ 合理 | |
| product.view/edit | require_permission + product resource | **BRAND** | ✅ 合理 | |
| question.view/edit | require_permission + question resource | **BRAND** | ✅ 合理 | |
| website_audit.view/run | require_permission + audit resource | **BRAND** | ✅ 合理 | |
| report.view/export | commercial.py / dashboard.py | **BRAND** | ✅ 合理 | |
| cost.view | commercial.py | **BRAND** | ✅ 合理 | |
| dashboard.view | dashboard.py | **BRAND** | ✅ 合理 | |
| **api_key.manage** | 无 brand_id + 无 resource guard | **BUSINESS_DECISION_REQUIRED** | ❓ 核心未决 | 见 api_key.py 专题文档 |

---

## 三、跨层继承规则问题

### 当前代码的实际继承行为（非预期）

```
Resolver.load()
├─ super_admin → 直接返回所有权限码（含 BRAND 级权限）    ← 正确的 SYSTEM 特权
├─ org_admin → 添加所有组织下属 brand 到 accessible_brand_ids
├─ team_members → 添加 team 下所有 brand 到 accessible_brand_ids
├─ user_brand_permissions → 添加用户直接授权的 brand
└─ permission_codes = UNION of ALL brand_roles's role permissions
   └─ ❌ 把不同品牌的权限码合并到全局集合（漏洞核心）
```

### 业务必须决策的继承规则

| # | 问题 | 选项 | 业务确认 |
|---|---|---|---|
| IH-1 | org_admin 是否自动拥有下属 brand 的所有权限？ | A) 是（保持现状）B) 否（需逐品牌授权）| **UNKNOWN** |
| IH-2 | TeamMember(role=X) 是否自动把 role X 作用于 team 下所有 brand？ | A) 是（保持现状）B) 否（Team 只组织成员，角色单独授予）| **UNKNOWN** |
| IH-3 | UserBrandPermission(brand=B, role=X) 是否覆盖 TeamMember(brand=B, role=Y)？ | A) 取最高优先级（当前实现）B) 后写覆盖 C) 拒绝冲突 | **UNKNOWN** |
| IH-4 | 跨组织的 TeamMember 是否应该被允许？ | A) 允许（team 可跨 org）B) 不允许（team 绑定 org）| **UNKNOWN** |
| IH-5 | 用户同时属于两个 org，角色如何聚合？ | A) 全局最高（当前实现）B) 按请求中的 org_id 取 C) 拒绝 | **UNKNOWN** |

---

## 四、风险统计汇总

| 风险等级 | 路由数 | 主要分布 |
|---|---|---|
| **HIGH**（有品牌写操作 + require_permission 用全局权限码）| **~28** | content/assets PATCH/POST, growth/tasks PATCH/POST, knowledge DELETE/PATCH, ai_tests run POST/PATCH, authority PATCH/POST, api_keys 所有路由, competitor/fact/product/question PATCH/POST/DELETE |
| **MEDIUM**（有品牌上下文 + 只读）| **~35** | GET 列表、dashboard、commercial |
| **LOW**（无品牌上下文 / 公开 / 系统级明确）| **~15** | auth/public、health、rbac roles/permissions、audit_logs、dashboard 部分 |
| **OK**（明确系统级守门）| **~3** | audit_logs（super_admin）、rbac /users（super_admin）|
| **SCOPE_UNKNOWN** | **3** | api_keys 全部 3 条路由 |

---

## 五、证据索引

| 项 | 位置 | 行号 |
|---|---|---|
| resolver 权限码并集 | `backend/app/auth/resolver.py` | L120~131 |
| AuthContext.role_code 取全局最高 | `backend/app/auth/middleware.py` | L89 |
| ResolvedUser.primary_role() 全局最高 | `backend/app/auth/resolver.py` | L164~177 |
| require_permission 无 brand_id 感知 | `backend/app/auth/dependencies.py` | L112~135 |
| require_role 无 brand_id 感知 | `backend/app/auth/dependencies.py` | L89~109 |
| resource_guard 仅 membership | `backend/app/auth/resource_guard.py` | L61 |
| api_keys 无 brand_id 路由 | `backend/app/routers/api_keys.py` | L85~149 |
| ApiKey.scoped_brand_ids（模型有但权限检查不用）| `backend/app/models/api_key.py` | L40 |
| ApiKey.permission_codes 白名单 | `backend/app/models/api_key.py` | L44 |
| JWT payload 极简（无 per-brand 字段）| `backend/app/auth/jwt.py` | L28~38 |

---

**文档状态**：DESIGN_REVIEW_COMPLETE
**未决业务决策**：api_key.manage 作用域、org_admin 品牌继承、team 角色传递、跨 org 聚合（全部 BUSINESS_DECISION_REQUIRED）
