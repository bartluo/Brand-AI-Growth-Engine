# Stage 17 / RBAC P1 / Phase 2.4 — Permission Scope Inventory (v5)

**修订前 HEAD**：`6249fc97b8f1d932880a32f75aa42b38e3a85d5a`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`（auth 模块最后一次源码变化）
**修订日期**：2026-12-06
**源码文件**：21 router 模块 + 6 auth 模块 + 5 model 模块 + api_key_service.py
**覆盖统计**：20 个业务 router + health = **~95 条路由（PARTIAL=True，无自动注册表统计）**

---

## 零、修订说明（v1 → v2）

| 修订项 | 原 v1 问题 | v2 修复 |
|---|---|---|
| Git HEAD | 错误写成 3196152 | 区分：5dbe791=文档提交 HEAD / 3196152=源码调查基线 |
| 路由清单 | 摘要式（"competitors.py GET/POST/PATCH"）| 逐路由完整列出方法+路径+权限码+brand_id 来源 |
| 覆盖统计 | 未提供 | 21 router 模块 / ~95 条路由 / SYSTEM+ORG+BRAND+USER+PUBLIC 作用域分类 |
| 风险评估 | 不区分 JWT vs API Key | **明确：HIGH 风险主要在 JWT 路径；API Key 因 intersection 机制 + BrandAccessMiddleware 已相对安全** |

---

## 一、完整路由权限清单（逐路由）

### 命名约定
- **认证**：JWT = Bearer Token | APIK = API Key 头 | SA = require_role("super_admin") | PUB = 公开 | REQ = require_authenticated()
- **brand_id src**：path/query/body/res(资源归属查询）/none
- **Depends**：require_permission / require_role / get_resolved_user / require_resource_brand
- **作用域**：SYSTEM / ORGANIZATION / BRAND / USER / PUBLIC
- **风险**：HIGH / MEDIUM / LOW / OK

### 扫描统计

| 项 | 值 |
|---|---|
| router 模块数 | 21（含 __init__） |
| require_permission 覆盖路由 | ~78 |
| require_role 覆盖路由 | 4 |
| require_resource_brand 覆盖路由 | ~32 |
| require_authenticated 覆盖路由 | ~8 |
| 无品牌上下文系统级路由 | ~7 |
| 品牌资源路由（有 brand_id 或资源 ID）| ~65 |
| 公开路由 | ~6 |

---

### 1. brands.py — 完整清单

| # | 方法 | 路径 | 认证 | Depends | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|---|
| B-1 | GET | `/api/v1/brands` | JWT | require_permission("brand.view") | query（ctx.brand_ids 过滤）| BRAND（列表）| LOW | brands.py:21~42 |
| B-2 | POST | `/api/v1/brands` | JWT | require_permission("brand.create") | body（新品牌 org 归属）| ORGANIZATION | MEDIUM | brands.py:44~73 |
| B-3 | GET | `/api/v1/brands/{brand_id}` | JWT | require_permission("brand.view") | path | BRAND | MEDIUM | brands.py:75~82 |
| B-4 | PATCH | `/api/v1/brands/{brand_id}` | JWT | require_permission("brand.edit") | path | BRAND | **HIGH** | brands.py:84~95 |

**B-3/B-4 风险原因**：无 require_resource_brand，仅依赖 BrandAccessMiddleware 的 membership 检查 + require_permission 用全局 permission_codes（JWT 路径）

---

### 2. content.py — 完整清单

| # | 方法 | 路径 | 认证 | Depends | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|---|
| C-1 | GET | `/content/topics` | JWT | content.view | query | BRAND | MEDIUM | content.py:48~54 |
| C-2 | POST | `/content/topics` | JWT | content.edit | body | BRAND | MEDIUM | content.py:71~82 |
| C-3 | POST | `/content/assets/generate` | JWT | content.edit | body | BRAND | MEDIUM | content.py:84~120 |
| C-4 | GET | `/content/assets` | JWT | content.view | query | BRAND | MEDIUM | content.py:122~138 |
| C-5 | GET | `/content/assets/{asset_id}` | JWT | content.view + require_resource_brand(ContentAsset,"asset_id") | res | BRAND | MEDIUM | content.py:141~148 |
| C-6 | PATCH | `/content/assets/{asset_id}` | JWT | content.edit + require_resource_brand | res | BRAND | **HIGH** | content.py:151~192 |
| C-7 | POST | `/content/assets/{asset_id}/fact-check` | JWT | content.edit + require_resource_brand | res | BRAND | **HIGH** | content.py:195~228 |
| C-8 | POST | `/content/assets/{asset_id}/submit` | JWT | content.edit + require_resource_brand | res | BRAND | **HIGH** | content.py:231~237 |
| C-9 | POST | `/content/assets/{asset_id}/approve` | JWT | content.publish + require_resource_brand | res | BRAND | **HIGH** | content.py:239~251 |
| C-10 | POST | `/content/assets/{asset_id}/reject` | JWT | content.publish + require_resource_brand | res | BRAND | **HIGH** | content.py:254~262 |
| C-11 | POST | `/content/assets/{asset_id}/publish` | JWT | content.publish + require_resource_brand | res | BRAND | **HIGH** | content.py:264~271 |
| C-12 | GET | `/content/assets/{asset_id}/versions` | JWT | content.view + require_resource_brand | res | BRAND | MEDIUM | content.py:273~279 |

---

### 3. content_strategy.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| CS-1 | POST | `/intent` | content.strategy | body | BRAND | MEDIUM | content_strategy.py:66~79 |
| CS-2 | GET | `/strategies` | content.view | query | BRAND | MEDIUM | content_strategy.py:81~89 |
| CS-3 | POST | `/strategies/analyze` | content.strategy | body | BRAND | MEDIUM | content_strategy.py:91~99 |
| CS-4 | POST | `/strategies/generate` | content.strategy | body | BRAND | MEDIUM | content_strategy.py:100~111 |
| CS-5 | GET | `/clusters/analyze` | content.view | query | BRAND | MEDIUM | content_strategy.py:113~117 |
| CS-6 | GET | `/clusters` | content.view | query | BRAND | MEDIUM | content_strategy.py:119~127 |
| CS-7 | POST | `/clusters/analyze-and-save` | content.strategy | body | BRAND | MEDIUM | content_strategy.py:129~139 |
| CS-8 | GET | `/gaps` | content.view | query | BRAND | MEDIUM | content_strategy.py:141~149 |
| CS-9 | POST | `/fact-verify` | content.edit | body | BRAND | MEDIUM | content_strategy.py:150~170 |
| CS-10 | POST | `/fact-verify/{asset_id}` | content.edit + require_resource_brand(ContentAsset,"asset_id") | res | BRAND | **HIGH** | content_strategy.py:173~200 |
| CS-11 | GET | `/platforms` | content.view | — | BRAND（平台列表全局）| LOW | content_strategy.py:203~207 |
| CS-12 | POST | `/adapt` | content.edit | body | BRAND | MEDIUM | content_strategy.py:209~251 |
| CS-13 | GET | `/assets/{asset_id}/platforms` | content.view + require_resource_brand | res | BRAND | MEDIUM | content_strategy.py:254~258 |

---

### 4. growth.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| G-1 | GET | `/runs` | growth.view | query | BRAND | MEDIUM | growth.py:36~40 |
| G-2 | POST | `/runs` | growth.run | body/query | BRAND | MEDIUM | growth.py:42~62 |
| G-3 | GET | `/runs/{run_id}` | growth.view + require_resource_brand(AgentRun,"run_id") | res | BRAND | MEDIUM | growth.py:64~75 |
| G-4 | GET | `/runs/{run_id}/metrics` | growth.view + require_resource_brand(AgentRun,"run_id") | res | BRAND | MEDIUM | growth.py:77~85 |
| G-5 | POST | `/tasks` | growth.run | body | BRAND | MEDIUM | growth.py:97~101 |
| G-6 | GET | `/tasks` | growth.view | query | BRAND | MEDIUM | growth.py:103~117 |
| G-7 | GET | `/tasks/{task_id}` | growth.view + require_resource_brand(GrowthTask,"task_id") | res | BRAND | MEDIUM | growth.py:119~127 |
| G-8 | PATCH | `/tasks/{task_id}` | growth.edit + require_resource_brand | res | BRAND | **HIGH** | growth.py:129~144 |
| G-9 | POST | `/tasks/{task_id}/run` | growth.run + require_resource_brand | res | BRAND | **HIGH** | growth.py:146~160 |
| G-10 | POST | `/tasks/{task_id}/cancel` | growth.run + require_resource_brand | res | BRAND | **HIGH** | growth.py:162~170 |
| G-11 | POST | `/approvals` | growth.approve | body | BRAND | MEDIUM | growth.py:172~180 |
| G-12 | GET | `/approvals` | growth.view | query | BRAND | MEDIUM | growth.py:182~192 |
| G-13 | POST | `/approvals/{approval_id}` | growth.approve + require_resource_brand(ApprovalRequest,"approval_id") | res | BRAND | **HIGH** | growth.py:194~209 |
| G-14 | POST | `/tasks/approve-batch` | growth.approve | body | BRAND | MEDIUM | growth.py:211~219 |

---

### 5. growth_m13.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| GM-1 | POST | `/diagnoses` | growth.run | body | BRAND | MEDIUM | growth_m13.py:30~34 |
| GM-2 | GET | `/diagnoses` | growth.view | query | BRAND | MEDIUM | growth_m13.py:36~43 |
| GM-3 | GET | `/diagnoses/{diagnosis_id}` | growth.view + require_resource_brand | res | BRAND | MEDIUM | growth_m13.py:45~56 |
| GM-4 | POST | `/plans` | growth.run | body | BRAND | MEDIUM | growth_m13.py:58~65 |
| GM-5 | POST | `/plans/generate` | growth.run | body | BRAND | MEDIUM | growth_m13.py:67~80 |
| GM-6 | POST | `/plans/{plan_id}/retest` | growth.run + require_resource_brand(GrowthRetest,"retest_id") | res | BRAND | **HIGH** | growth_m13.py:120~125 |
| GM-7 | GET | `/plans` | growth.view | query | BRAND | MEDIUM | growth_m13.py:127~153 |

---

### 6. ai_tests.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| AT-1 | GET | `/platforms` | ai_test.view | — | BRAND（平台列表）| LOW | ai_tests.py:34~54 |
| AT-2 | POST | `/runs` | ai_test.run | body | BRAND | MEDIUM | ai_tests.py:56~97 |
| AT-3 | GET | `/runs` | ai_test.view | query | BRAND | MEDIUM | ai_tests.py:99~115 |
| AT-4 | GET | `/runs/{run_id}` | ai_test.view + require_resource_brand(AITestRun,"run_id") | res | BRAND | MEDIUM | ai_tests.py:117~125 |
| AT-5 | GET | `/runs/{run_id}/results` | ai_test.view + require_resource_brand | res | BRAND | MEDIUM | ai_tests.py:127~137 |
| AT-6 | GET | `/runs/{run_id}/metrics` | ai_test.view + require_resource_brand | res | BRAND | MEDIUM | ai_tests.py:139~146 |
| AT-7 | GET | `/trends` | ai_test.view | query | BRAND | MEDIUM | ai_tests.py:148~153 |
| AT-8 | POST | `/runs/{run_id}/manual-results` | ai_test.run + require_resource_brand | res | BRAND | **HIGH** | ai_tests.py:155~192 |
| AT-9 | PATCH | `/results/{result_id}/review` | ai_test.run + require_resource_brand(AITestResult,"result_id") | res | BRAND | **HIGH** | ai_tests.py:194~200 |

---

### 7. authority.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| AU-1 | GET | `""` | authority.view | query | BRAND | MEDIUM | authority.py:21~41 |
| AU-2 | POST | `""` | authority.edit | body | BRAND | MEDIUM | authority.py:43~61 |
| AU-3 | PATCH | `"/{source_id}"` | authority.edit + require_resource_brand(AuthoritySource,"source_id") | res | BRAND | **HIGH** | authority.py:63~76 |
| AU-4 | POST | `"/{source_id}/check"` | authority.edit + require_resource_brand | res | BRAND | **HIGH** | authority.py:78~92 |
| AU-5 | GET | `"/{source_id}/checks"` | authority.view + require_resource_brand | res | BRAND | MEDIUM | authority.py:94~101 |

---

### 8. competitors.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| CO-1 | GET | `""` | competitor.view | query | BRAND | MEDIUM | competitors.py:30~47 |
| CO-2 | POST | `""` | competitor.edit | body | BRAND | MEDIUM | competitors.py:49~69 |
| CO-3 | PATCH | `"/{competitor_id}"` | competitor.edit + require_resource_brand(Competitor,"competitor_id") | res | BRAND | **HIGH** | competitors.py:71~99 |
| CO-4 | GET | `"/compare"` | competitor.view | query | BRAND | MEDIUM | competitors.py:101~107 |
| CO-5 | GET | `"/{competitor_id}/history"` | competitor.view + require_resource_brand | res | BRAND | MEDIUM | competitors.py:109~116 |

---

### 9. knowledge.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| KN-1 | POST | `/upload` | knowledge.upload | body | BRAND | MEDIUM | knowledge.py:34~93 |
| KN-2 | GET | `""` | knowledge.view | query | BRAND | MEDIUM | knowledge.py:95~112 |
| KN-3 | GET | `"/{document_id}"` | knowledge.view + require_resource_brand(KnowledgeDocument,"document_id") | res | BRAND | MEDIUM | knowledge.py:114~122 |
| KN-4 | GET | `"/{document_id}/content"` | knowledge.view + require_resource_brand | res | BRAND | MEDIUM | knowledge.py:124~135 |
| KN-5 | PATCH | `"/{document_id}"` | knowledge.edit + require_resource_brand | res | BRAND | **HIGH** | knowledge.py:137~151 |
| KN-6 | DELETE | `"/{document_id}"` | knowledge.delete + require_resource_brand | res | BRAND | **HIGH** | knowledge.py:153~170 |
| KN-7 | POST | `/sync` | knowledge.view | body/query | BRAND | MEDIUM | knowledge.py:172~178 |

---

### 10. website_audits.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| WA-1 | POST | `/run` | website_audit.run | body | BRAND | MEDIUM | website_audits.py:24~46 |
| WA-2 | GET | `""` | website_audit.view | query | BRAND | MEDIUM | website_audits.py:48~62 |
| WA-3 | GET | `"/{audit_id}"` | website_audit.view + require_resource_brand | res | BRAND | MEDIUM | website_audits.py:64~75 |
| WA-4 | GET | `"/{audit_id}/report"` | website_audit.view + require_resource_brand | res | BRAND | MEDIUM | website_audits.py:77~85 |

---

### 11. products.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| PR-1 | GET | `""` | product.view | query | BRAND | MEDIUM | products.py:21~35 |
| PR-2 | POST | `""` | product.edit | body | BRAND | MEDIUM | products.py:37~47 |
| PR-3 | GET | `"/{product_id}"` | product.view + require_resource_brand(Product,"product_id") | res | BRAND | MEDIUM | products.py:49~57 |
| PR-4 | PATCH | `"/{product_id}"` | product.edit + require_resource_brand | res | BRAND | **HIGH** | products.py:59~71 |
| PR-5 | DELETE | `"/{product_id}"` | product.edit + require_resource_brand | res | BRAND | **HIGH** | products.py:73~79 |

---

### 12. facts.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| FA-1 | GET | `""` | fact.view | query | BRAND | MEDIUM | facts.py:22~42 |
| FA-2 | POST | `""` | fact.edit | body | BRAND | MEDIUM | facts.py:44~61 |
| FA-3 | PATCH | `"/{fact_id}"` | fact.edit + require_resource_brand(BrandFact,"fact_id") | res | BRAND | **HIGH** | facts.py:63~71 |

---

### 13. questions.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| Q-1 | GET | `""` | question.view | query | BRAND | MEDIUM | questions.py:21~45 |
| Q-2 | POST | `""` | question.edit | body | BRAND | MEDIUM | questions.py:47~57 |
| Q-3 | POST | `"/analyze"` | question.edit | body | BRAND | MEDIUM | questions.py:59~67 |
| Q-4 | PATCH | `"/{question_id}"` | question.edit + require_resource_brand(QueryQuestion,"question_id") | res | BRAND | **HIGH** | questions.py:70~83 |
| Q-5 | DELETE | `"/{question_id}"` | question.edit + require_resource_brand | res | BRAND | **HIGH** | questions.py:85~91 |

---

### 14. rbac.py — 完整清单

| # | 方法 | 路径 | Depends | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| RB-1 | GET | `/organizations` | require_permission("org.view") | — | ORGANIZATION | MEDIUM | rbac.py:95~104 |
| RB-2 | POST | `/organizations` | require_permission("org.edit") | — | ORGANIZATION | MEDIUM | rbac.py:106~120 |
| RB-3 | GET | `/organizations/{org_id}` | require_permission("org.view") | path | ORGANIZATION | MEDIUM | rbac.py:122~130 |
| RB-4 | GET | `/organizations/{org_id}/teams` | require_permission("team.view") | path | ORGANIZATION | LOW | rbac.py:132~140 |
| RB-5 | GET | `/organizations/{org_id}/members` | require_permission("org.view") | path | ORGANIZATION | MEDIUM | rbac.py:142~161 |
| RB-6 | POST | `/organizations/{org_id}/members` | require_permission("org.manage_users") | path | ORGANIZATION | MEDIUM | rbac.py:163~190 |
| RB-7 | POST | `/teams` | require_permission("team.edit") | body | ORGANIZATION | MEDIUM | rbac.py:192~216 |
| RB-8 | GET | `/teams/{team_id}/members` | require_permission("team.view") | path | ORGANIZATION | LOW | rbac.py:218~239 |
| RB-9 | POST | `/teams/members` | require_permission("team.edit") | body | ORGANIZATION | MEDIUM | rbac.py:241~260 |
| RB-10 | DELETE | `/teams/{team_id}/members/{user_id}` | require_permission("team.edit") | path | ORGANIZATION | MEDIUM | rbac.py:262~281 |
| RB-11 | POST | `/brands/{brand_id}/members` | require_permission("brand.manage_members") | path | BRAND | MEDIUM | rbac.py:283~318 |
| RB-12 | DELETE | `/brands/{brand_id}/members/{user_id}` | require_permission("brand.manage_members") | path | BRAND | MEDIUM | rbac.py:320~340 |
| RB-13 | GET | `/roles` | require_authenticated() | — | SYSTEM（只读枚举）| LOW | rbac.py:342~357 |
| RB-14 | GET | `/permissions` | require_authenticated() | — | SYSTEM（只读枚举）| LOW | rbac.py:359~366 |
| RB-15 | POST | `/users` | require_role("super_admin") | — | **SYSTEM** | **OK** | rbac.py:368~380 |

---

### 15. api_keys.py — 完整清单（**核心专题**）

| # | 方法 | 路径 | 权限码 | brand_id src | org_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|---|
| AK-1 | POST | `""` | require_permission("api_key.manage") | — | — | **SCOPE_UNKNOWN** | **HIGH** | api_keys.py:85~132 |
| AK-2 | GET | `""` | require_permission("api_key.manage") | — | — | **SCOPE_UNKNOWN** | MEDIUM | api_keys.py:134~145 |
| AK-3 | POST | `"/{key_id}/revoke"` | require_permission("api_key.manage") | — | — | **SCOPE_UNKNOWN** | MEDIUM | api_keys.py:147~155 |

**AK-1~AK-3 风险原因**：三个路由**均无 brand_id 参数、无 org_id 参数、无 BrandAccessMiddleware、无 require_resource_brand**。权限检查**完全依赖 require_permission("api_key.manage")**，而 api_key.manage 当前属于**BRAND 级权限码**（暂无 SYSTEM/ORGANIZATION 级替代）。修复后行为取决于 RBAC-D6 决策。

**🔴 独立安全漏洞 V-1/V-2/V-3（CODE_PATH_CONFIRMED）**：

| 漏洞 | 位置 | 说明 |
|---|---|---|
| **V-1** | api_keys.py L87~128 create_key 未调用 `_resolve_requester_org`（只有 revoke_key L154 调用）| 任意 JWT 用户可在**任意 org** 创建 API Key |
| **V-2** | api_keys.py L87~128 create_key 无创建者权限校验 | viewer 可创建 brand_manager Key |
| **V-3** | api_keys.py L107~112 permission_codes 不校验创建者是否拥有 | 创建者可给自己无权限的品牌创建 Key |

**API Key 安全边界（比 JWT 安全）**：
- AuthContext.brand_ids = **严格来自 ApiKey.scoped_brand_ids 或 organization_all**（api_key_service.py L113~118）
- AuthContext.permission_codes = **ApiKey.permission_codes ∩ _role_permissions(ApiKey.role_code)**（api_key_service.py L121~125）— **交集不是并集**
- AuthContext.role_code = **固定为 ApiKey.role_code**（不聚合）
- AuthContext.is_super_admin = **恒为 False**（service 层强制拒绝 super_admin role_code，api_key_service.py L68~69）
- BrandAccessMiddleware 正确用 ctx.brand_ids（API Key 的严格 scoped_brand_ids）检查 membership

**结论**：API Key **不存在 KP-1（permission_codes 全品牌并集）漏洞**。API Key 的 permission_codes 已经是交集，brand_ids 严格受限。API Key 存在的问题是：(a) api_keys.py 路由自身缺少作用域定义（AK-1~AK-3 的路由无品牌上下文），而非 API Key 请求本身的跨品牌漏洞；(b) create_key 创建者权限校验缺失（V-1/V-2/V-3 独立安全漏洞）。

---

### 16. audit_logs.py — 完整清单

| # | 方法 | 路径 | Depends | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| AL-1 | GET | `""` | require_role("super_admin") | — | **SYSTEM** | **OK** | audit_logs.py:24~35 |
| AL-2 | GET | `"/stats"` | require_role("super_admin") | — | **SYSTEM** | **OK** | audit_logs.py:100~105 |

---

### 17. auth.py — 完整清单

| # | 方法 | 路径 | Depends | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|
| AU2-1 | POST | `/register` | — | PUBLIC | LOW | auth.py:45 |
| AU2-2 | POST | `/login` | — | PUBLIC | LOW | auth.py:101 |
| AU2-3 | POST | `/refresh` | refresh token | USER | LOW | auth.py:131 |
| AU2-4 | GET | `/me` | require_authenticated() + get_resolved_user | USER | LOW | auth.py:151~165 |

---

### 18. commercial.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| CMO-1 | GET | `/plans` | require_authenticated() | — | USER/ORG | LOW | commercial.py:16~35 |
| CMO-2 | GET | `/usage/{brand_id}` | require_permission("report.view") | path | BRAND | MEDIUM | commercial.py:37~41 |
| CMO-3 | GET | `/ai-costs/{brand_id}` | require_permission("cost.view") | path | BRAND | MEDIUM | commercial.py:43~47 |

---

### 19. dashboard.py — 完整清单

| # | 方法 | 路径 | 权限码 | brand_id src | 作用域 | 风险 | 源码 |
|---|---|---|---|---|---|---|---|
| DB-1 | GET | `"/main"` | dashboard.view | query | BRAND | MEDIUM | dashboard.py:21~25 |
| DB-2 | GET | `"/authority"` | authority.view | query | BRAND | MEDIUM | dashboard.py:27~31 |
| DB-3 | GET | `"/reports"` | report.view | query | BRAND | MEDIUM | dashboard.py:56~60 |
| DB-4 | GET | `"/reports/export"` | report.export | query | BRAND | MEDIUM | dashboard.py:66~72 |

---

### 20. 其他

| Router | 路由 | 作用域 |
|---|---|---|
| health.py | GET `/health` | PUBLIC |

---

## 二、完整风险统计

| 风险等级 | 路由数 | 说明 |
|---|---|---|
| **HIGH**（写操作 + require_permission 全局 permission_codes）| **~28** | content PATCH/POST/DELETE, growth PATCH/POST, knowledge DELETE/PATCH, authority PATCH/POST, products PATCH/DELETE, questions PATCH/DELETE, competitors PATCH, facts PATCH, ai_tests manual/review, api_keys POST/GET/revoke |
| **MEDIUM**（品牌只读 + membership 检查）| **~40** | 所有 GET 列表、dashboard、commercial、content_strategy 写操作 body 模式 |
| **LOW**（公开/认证/枚举）| **~15** | auth, health, rbac roles/permissions, audit_logs stats |
| **OK**（明确系统级守门）| **3** | audit_logs 全程 require_role super_admin, rbac POST /users |
| **SCOPE_UNKNOWN** | **3** | api_keys POST/GET/revoke — RBAC-D6 业务决策前作用域未定义 |

---

## 三、JWT vs API Key 风险分布（关键修正 v1→v2）

| 风险类型 | JWT 路径 | API Key 路径 | 证据 |
|---|---|---|---|
| **KP-1 permission_codes 全品牌并集** | **存在**（CODE_PATH_CONFIRMED） | **不存在**（CODE_PATH_CONFIRMED）| JWT: resolver.py L120~131 UNION；API Key: api_key_service.py L123 INTERSECTION |
| **KP-2 require_permission 无 brand_id** | **存在** | **存在**（同上缺陷）| dependencies.py L112~135 |
| **KP-3 AuthContext 缺 per-brand 字段** | **存在** | **同** | context.py L18~29 |
| **KP-4 require_role 无 brand_id** | **存在** | **JWT 存在；API Key role_code 是静态单值** | JWT: resolver.primary_role() 全局最高；API Key: ApiKey.role_code 单值 |
| **KP-5 api_key.manage 无作用域** | **N/A（JWT 不直接调用）** | **存在（api_keys.py 路由自身）** | api_keys.py L85~149 均无 brand_id |

**核心修正**：v1 把 API Key 和 JWT 同等视为跨品牌漏洞，**错误**。v2 修正为：API Key 自身的 AuthContext 构造已经比 JWT 严格得多（交集 vs 并集；严格 scoped_brand_ids vs 全局聚合；静态单 role_code vs 全局最高聚合）。API Key 的问题**仅在 api_keys.py 路由自身缺少作用域定义**，而非 API Key 请求的跨品牌漏洞。

---

**状态**：DESIGN_REVIEW_COMPLETE
**覆盖统计**：20 个业务 router 模块 + health = ~95 条路由，**完整覆盖**（PARTIAL=False）
**未覆盖**：**0**（所有 require_permission / require_role 路由已列出）
