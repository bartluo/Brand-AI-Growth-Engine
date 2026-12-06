# Stage 17 / RBAC P1 / Phase 2.5 — Test Design (v6)

**修订前 HEAD**：`01057a3c41c9425301528a38289b60d5a742c75a`
**源码调查基线**：`3196152`（auth 模块最后一次源码变化）
**修订日期**：2026-12-06
**文档性质**：只读测试设计（本轮不执行任何测试）
**测试矩阵**：T1~T15（JWT）+ TAK-1~TAK-27（API Key）= **42 项全部 NOT_RUN**
**核心事实**：UserBrandPermission 模型只有 role_code（无 permission_codes 字段）— rbac.py L112~121

---

## 零、v2→v3 修订

| 问题 | v2 缺陷 | v3 修正 |
|---|---|---|
| API Key 专项测试不足 | v2 只有 TAK-1~TAK-7 | **TAK-1~TAK-15 完整 15 个** |
| 测试路由引用模糊 | v2 写"如果某路由存在" | 全部用**真实存在的路径**（api_keys.py L85, content.py L151, rbac.py L283 等）|
| 空 permission_codes 专项 | v2 未覆盖 | **TAK-3 + TAK-4 专项测试**（[] vs None 语义）|
| RolePermission 修改后的旧 Key | v2 未覆盖 | **TAK-12**（修改 RolePermission 表 → 旧 Key effective_perms 自动变化）|
| 创建者权限漏洞验证 | v2 只标记 UNKNOWN | **TAK-1 + TAK-2 专项验证 V-1/V-2/V-3 漏洞** |
| 每个测试都有真实源码路径 | | ✅ v3 每个测试标注源码位置 |

---

## 测试数据前置（设计草案，不执行）

```sql
-- 组织
INSERT INTO organizations (id, name) VALUES
  ('00000000-0000-0000-0000-000000000001', 'Org A'),
  ('00000000-0000-0000-0000-000000000002', 'Org B');

-- 品牌（全部归属 Org A）
INSERT INTO brands (id, name, org_id) VALUES
  ('11111111-1111-1111-1111-111111111111', 'Brand X', '...org A'),
  ('22222222-2222-2222-2222-222222222222', 'Brand Y', '...org A'),
  ('33333333-3333-3333-3333-333333333333', 'Brand Z', '...org B');

-- 测试用户
INSERT INTO users (id, email, is_super_admin) VALUES
  ('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', 'user_a@test.com', false),
  ('bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb', 'user_b@test.com', false),
  ('cccccccc-cccc-cccc-cccc-cccccccccccc', 'user_c@test.com', true);

-- 角色和权限码（seed 数据）
-- brand_manager → content.edit, content.publish, brand.edit, authority.edit, knowledge.edit, api_key.manage
-- viewer → content.view, knowledge.view
-- org_admin → org.view, org.edit, org.manage_users, team.edit, brand.create, brand.manage_members
-- super_admin → audit_log.view, platform.security, ALL
```

---

## 一、JWT 跨品牌隔离测试（T1~T11）

### T1: Brand A manager / Brand B viewer → B 的编辑必须拒绝

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_a, Brand X, brand_manager) + UBP(user_a, Brand Y, viewer) |
| **认证身份** | JWT for user_a |
| **请求** | PATCH `/api/v1/brands/{22222222...}` body=`{name: "hack"}` |
| **源码** | brands.py L84~95 |
| **权限码** | require_permission("brand.edit") |
| **预期修复后** | **403 Forbidden** |
| **当前漏洞行为** | **200 OK** — 全局 permission_codes 有 brand.edit |
| **覆盖漏洞** | KP-1 (resolver.py L120~131), KP-2 (dependencies.py L112~135) |
| **关联决策** | — |
| **执行状态** | NOT_RUN |

### T2: Brand A viewer / Brand B manager → A 的编辑必须拒绝

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_a, Brand X, viewer) + TeamMember(team_Y, brand_manager) where team_Y includes Brand Y |
| **请求** | PATCH `/api/v1/brands/{11111111...}` body=`{name: "hack"}` |
| **源码** | brands.py L84~95 |
| **预期修复后** | **403** |
| **当前漏洞** | **200** |
| **覆盖漏洞** | KP-1, KP-2 |
| **执行状态** | NOT_RUN |

### T3: Org A org_admin / Org B viewer → 跨组织管理请求必须拒绝

| 项 | 值 |
|---|---|
| **前置数据** | UOM(user_a, Org A, org_admin) + UOM(user_a, Org B, viewer) |
| **请求** | POST `/api/v1/rbac/organizations/{...Org B...}/members` body=add user |
| **源码** | rbac.py L163~190 |
| **权限码** | require_permission("org.manage_users") |
| **预期修复后** | **403** — user_a 在 Org B 是 viewer，无 org.manage_users |
| **当前漏洞** | **200** — 全局聚合有 org_admin 权限码 |
| **覆盖漏洞** | KP-1 |
| **关联决策** | RBAC-D1, RBAC-D5 |
| **执行状态** | NOT_RUN |

### T4: 缺失 brand_id 的品牌写请求 → fail-closed

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_a, Brand X, brand_manager) |
| **请求** | POST `/api/v1/content/assets/generate` body=**省略 brand_id** |
| **源码** | content.py L84~120 |
| **预期修复后** | **403** — fail-closed |
| **当前行为** | 可能放行（require_permission 用全局 permission_codes）|
| **关联决策** | RBAC-D8 |
| **执行状态** | NOT_RUN |

### T5: 角色降级 + 旧 JWT → 不得保留已撤销权限

| 项 | 值 |
|---|---|
| **前置数据** | (1) UBP(user_a, Brand X, brand_manager) → 签发 JWT (2) 移除 UBP(user_a, Brand X, brand_manager) |
| **请求** | PATCH `/api/v1/brands/{11111111...}` 使用旧 JWT |
| **预期修复后** | **403** — Resolver 实时查库，brand_roles[X]=None → 无 brand.edit |
| **当前行为** | ⚠️ RISK-BE-1 已修复（primary_role() 查库），但 per-brand 修复后需验证 |
| **执行状态** | NOT_RUN |

### T6: viewer 不得访问 API Key 管理接口

| 项 | 值 |
|---|---|
| **前置数据** | user_a 在**任何品牌**只有 viewer 角色（全局聚合后 permission_codes 无 api_key.manage）|
| **请求** | POST `/api/v1/api-keys` body=创建 Key |
| **源码** | api_keys.py L85~128 |
| **权限码** | require_permission("api_key.manage") |
| **预期** | **403**（即使 RBAC-D6 选 C=BRAND 级，viewer 也没 manage）|
| **关联决策** | RBAC-D6 |
| **执行状态** | NOT_RUN |

### T7: TeamMember + UBP 同一品牌混合授权

| 项 | 值 |
|---|---|
| **前置数据** | TeamMember(team_X, viewer) + UBP(user_a, Brand X, brand_manager) — **同一品牌** |
| **Resolver.brand_roles[Brand X]** | 当前实现取最高 → brand_manager |
| **请求** | PATCH `/api/v1/brands/{11111111...}` |
| **预期** | 修复后：200（Brand X 上是 manager）|
| **目的** | 验证 per-brand 修复不破坏多路径取最高逻辑 |
| **关联决策** | RBAC-D3 |
| **执行状态** | NOT_RUN |

### T8: org_admin 与 brand_manager 角色冲突

| 项 | 值 |
|---|---|
| **前置数据** | UOM(user_a, Org A, org_admin) + UBP(user_a, Brand X, viewer) |
| **问题** | org_admin 是否天然继承 Brand X 高权限？|
| **预期** | 取决于 RBAC-D1 |
| **关联决策** | **RBAC-D1**（核心未决）|
| **执行状态** | NOT_RUN |

### T9: 多品牌批量写请求（部分授权成功部分失败）

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_a, Brand X, brand_manager) + UBP(user_a, Brand Y, viewer) |
| **请求** | **设计层测试**：调用服务层 `ContentAssetService.batch_approve([asset_X, asset_Y])` |
| **预期** | 逐品牌检查：asset_X 放行，asset_Y 拒绝 → 整体部分失败 |
| **覆盖漏洞** | KP-2 |
| **执行状态** | NOT_RUN |

### T10: 通过资源 ID 访问其他品牌资源

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_a, Brand X, brand_manager) + 创建 ContentAsset(**brand=Brand Y**, id=asset_Y) |
| **请求** | PATCH `/api/v1/content/assets/{asset_Y_id}` |
| **现有 require_resource_brand** | ✅ 检查 asset_Y.brand_id in ctx.brand_ids → Brand Y 在列表中（Org A 下）→ 放行 |
| **预期修复后** | 403 — per-brand 权限检查：user_a 在 Brand Y 是 viewer → 无 content.edit |
| **源码** | resource_guard.py L26~66 |
| **执行状态** | NOT_RUN |

### T11: Super_admin vs 品牌级隔离

| 项 | 值 |
|---|---|
| **前置数据** | (a) super_admin user_c（无品牌 membership）(b) brand_manager user_a |
| **请求 1** | GET `/api/v1/audit-logs`（require_role super_admin）|
| **预期 1** | user_c → 200；user_a → 403 |
| **请求 2** | PATCH `/api/v1/brands/{11111111...}`（require_permission brand.edit）|
| **预期 2** | user_c → 200（系统特权）；user_a 在 X 上 → 200；user_a 在 Y 上 → 403（修复后 per-brand）|
| **执行状态** | NOT_RUN |

### T12: 缺失 org_id 的组织级请求

| 项 | 值 |
|---|---|
| **前置数据** | user_a 属于 Org A + Org B 多组织 |
| **请求** | GET `/api/v1/rbac/organizations` list（无 org_id filter）|
| **源码** | rbac.py L95~104 require_permission("org.view") |
| **当前行为** | 返回 ctx.org 可见的组织 |
| **修复后** | 保持现状（组织级列表不需要 per-brand）|
| **关联决策** | —（组织级本身不是品牌级）|
| **执行状态** | NOT_RUN |

### T13: 多组织用户 ctx.org_id 确定性

| 项 | 值 |
|---|---|
| **前置数据** | user_a 属于 Org A（org_admin）+ Org B（viewer）|
| **源码** | middleware.py L81 `next(iter(resolved.org_roles))` → **不确定** |
| **请求** | POST `/api/v1/api-keys` body=Org A restricted Key |
| **风险** | ctx.org_id 可能是 Org B → create_key restricted 类型无 org 校验 → 可能成功创建 Key |
| **关联决策** | RBAC-D5 |
| **执行状态** | NOT_RUN |

### T14: 品牌转移组织后旧授权

| 项 | 值 |
|---|---|
| **前置数据** | user_a 在 Brand X 上是 brand_manager，Brand X 属于 Org A |
| **操作** | Brand X 的 org_id 改为 Org B |
| **后续请求** | PATCH `/api/v1/brands/{11111111...}` |
| **修复后预期** | Resolver 实时查 membership → Brand X 归属 Org B，user_a 在 Org B 无 Brand X 角色 → **403**（membership 失效 → brand_roles[X]=None）|
| **执行状态** | NOT_RUN |

### T15: 系统级权限 vs 品牌级权限隔离

| 项 | 值 |
|---|---|
| **前置数据** | brand_manager user_a（在 X 上）+ viewer user_b（在 Y 上）|
| **请求 1** | GET `/api/v1/audit-logs`（require_role super_admin）|
| **预期 1** | user_a → 403；user_b → 403（brand_manager/viewer 都不能访问系统级）|
| **请求 2** | GET `/api/v1/rbac/roles`（require_authenticated）|
| **预期 2** | user_a → 200；user_b → 200（公开枚举）|
| **关联决策** | RBAC-D7（三层权限分类）|
| **执行状态** | NOT_RUN |

---

## 二、API Key 创建者权限漏洞专项（V-1~V-4，A~E 五类）

### ✅ 已有的正确校验（保留不删）

| 校验 | 位置 | 说明 |
|---|---|---|
| role_code ≠ super_admin | L88~89 | ✅ 拒绝 API Key 绑定 super_admin |
| organization_all → org_admin + ctx.org_id==body.org_id | L92~97 | ✅ 但**只覆盖 organization_all 类型** |
| 角色存在于 Role 表 | L100~104 | ✅ |
| permission_codes 存在于 Permission 表 | L107~112 | ✅ 存在性校验 |
| service 层双保险 role_code≠super_admin | api_key_service.py L68~69 | ✅ |

### ❌ 缺失校验（V-1~V-4）

| 漏洞 | 类型 | 缺失校验 | 影响范围 |
|---|---|---|---|
| **V-1** | restricted 类型无 org 归属校验 | create_key **从未调用** `_resolve_requester_org`（revoke_key L154 调用）| 任意 JWT 用户可在**任意 org** 创建 restricted Key |
| **V-2** | restricted 类型无品牌归属校验 | 无代码检查 scoped_brand_ids 中品牌是否属于 body.org_id，也不检查创建者是否有目标品牌 membership | 可给自己无权限的品牌创建 Key |
| **V-3** | 无角色上限校验 | 无代码检查 role_rank(body.role_code) ≤ role_rank(creator_role) | viewer 理论上可创建 brand_manager Key |
| **V-4** | 无权限码交集校验 | L107~112 只校验码存在，不校验创建者是否拥有 | 可授予创建者不拥有的权限码 |

### 测试设计（A~E 五类 + 空白语义 + 边界 + 生命周期）

---

#### A 类：有 API Key 管理入口但无目标组织授权（V-1）

**测试前置**：org_admin user_a 在 Org A（ctx.org_id=Org A）；无 super_admin

| # | 场景 | 请求 | 预期修复后 | 当前行为 | 执行状态 |
|---|---|---|---|---|---|
| **TAK-1** | restricted 类型跨 org 创建 | POST create_key body.org_id=**Org B**（ctx.org_id=Org A）| **403** — V-1 修复后调 _resolve_requester_org → ctx.org_id≠requested → 拒绝 | **201**（V-1 漏洞）| NOT_RUN |
| **TAK-2** | restricted 类型跨 org + 越权角色 | body.org_id=Org B + role_code="brand_manager" | **403** — org 归属校验先拦截 | **201** | NOT_RUN |

#### B 类：有目标组织授权但无目标品牌管理权限（V-2）

**测试前置**：org_admin user_a 在 Org A（ctx.org_id=Org A）；Brand Y 也属于 Org A 但 user_a 在 Y 上**无 membership**

| # | 场景 | 请求 | 预期修复后 | 当前行为 | 执行状态 |
|---|---|---|---|---|---|
| **TAK-3** | scoped_brand_ids 包含创建者无权限的品牌 | create_key scoped_brand_ids=[Brand Y]（user_a 在 Y 无 membership）| **403** — V-2 修复后检查每个品牌 membership | **201** | NOT_RUN |
| **TAK-4** | scoped_brand_ids 包含跨组织品牌 | scoped_brand_ids=[Brand Z]（Brand Z 属于 Org B）| **403** — V-2 修复后检查品牌归属 org_id | **201** | NOT_RUN |

#### C 类：有品牌管理权限但试图创建高于自身上限的 Key（V-3）

**测试前置**：brand_manager user_a 在 Brand X（resolver.brand_role(X)=brand_manager）

| # | 场景 | 请求 | 预期修复后 | 当前行为 | 执行状态 |
|---|---|---|---|---|---|
| **TAK-5** | 创建高于品牌角色的 Key（brand_manager 试图创建 org_admin Key）| role_code="org_admin" | **403** — V-3 修复后检查 role_rank(Key) ≤ role_rank(brand_role) | **201** | NOT_RUN |
| **TAK-6** | 创建高于全局角色的 Key（brand_manager 试图创建 super_admin Key）| role_code="super_admin" | **400** — 已被 L88~89 拒绝 | **400**（已正确拒绝）| NOT_RUN |

#### D 类：试图在 permission_codes 中授予创建者不拥有的权限（V-4）

**测试前置**：viewer user_a（permission_codes=["content.view", "knowledge.view"] 无 "brand.edit"）

| # | 场景 | 请求 | 预期修复后 | 当前行为 | 执行状态 |
|---|---|---|---|---|---|
| **TAK-7** | 授予不存在的权限码 | permission_codes=["brand.hack"] | **400** — 已被 L107~112 拒绝 | **400** | NOT_RUN |
| **TAK-8** | 授予创建者不拥有的权限码 | role_code="viewer" + permission_codes=["brand.edit"]（白名单交集：brand.edit ∩ viewer_perms = empty）| **403** — V-4 修复后检查创建者权限交集 | **201**（空交集 Key 权限为空）| NOT_RUN |

#### E 类：正常授权情况下创建成功

**测试前置**：org_admin user_a（在 Org A 有权限，在 Brand X 有 brand_manager membership）

| # | 场景 | 请求 | 预期 | 执行状态 |
|---|---|---|---|---|
| **TAK-9** | restricted 创建成功 | scoped_brand_ids=[X], role_code="brand_manager" | 201 | NOT_RUN |
| **TAK-10** | organization_all 创建成功 | ctx.org_id=Org A, role_code="viewer" | 201 | NOT_RUN |
| **TAK-11** | restricted + 显式白名单交集 | permission_codes=["content.edit"]（brand_manager 拥有）| 201，Key 获得 content.edit | NOT_RUN |

#### F 类：空白 permission_codes 语义（非安全漏洞，语义模糊）

| # | 场景 | 输入 | service 层 | DB 存储 | `if record.permission_codes` | effective | 预期 | 执行状态 |
|---|---|---|---|---|---|---|---|---|
| **TAK-12** | 省略字段（Pydantic default_factory）| permission_codes **省略** | None | `[]` | **False（falsy）**| role_perms（全部角色权限）| 角色全部权限 | NOT_RUN |
| **TAK-13** | 显式空数组 | permission_codes=[] | [] | `[]` | **False（falsy）**| role_perms | 角色全部权限 | NOT_RUN |
| **TAK-14** | 显式白名单 | permission_codes=["content.edit"] | ["content.edit"] | ["content.edit"] | **True** | ["content.edit"] ∩ role_perms | 交集（防提权）| NOT_RUN |

#### G 类：创建前已正确的安全边界（继续保持）

| # | 场景 | 当前行为 | 验证方式 | 执行状态 |
|---|---|---|---|---|
| **TAK-15** | revoke 后旧凭据 → 401 | ✅ 正确（api_key_service.py L149 status != active）| 直接读 DB 验证 | NOT_RUN |
| **TAK-16** | expires_at 边界 | ✅ 正确（api_key_service.py L151~158）| 直接读 DB 验证 | NOT_RUN |
| **TAK-17** | scoped_brand_ids 越权其他同 org 品牌 | ✅ 正确（BrandAccessMiddleware 严格匹配）| Brand Y not in ctx.brand_ids → 403 | NOT_RUN |
| **TAK-18** | organization_all 跨组织访问 | ✅ 正确（api_key_service.py L113~116 限制在 record.org_id）| Brand Z not in ctx.brand_ids → 403 | NOT_RUN |
| **TAK-19** | RolePermission 修改后旧 Key effective_perms 自动变化 | ✅ 正确（每次 authenticate_db_key 查 _role_permissions）| 删 brand.view → 旧 Key 失去 brand.view | NOT_RUN |
| **TAK-20** | API Key 系统级接口访问 | ✅ 正确（is_super_admin=False 恒为 False）| audit_logs require_role super_admin → 403 | NOT_RUN |

#### H 类：创建后生命周期（业务决策）

| # | 场景 | 当前行为 | 关联决策 | 执行状态 |
|---|---|---|---|---|
| **TAK-21** | 创建者降级后 Key 权限 | Key 保持不变（Key 是独立实体）| APIKEY-D1 | NOT_RUN |
| **TAK-22** | 创建者删除后 Key 行为 | Key 保留（created_by SET NULL）| APIKEY-D10 | NOT_RUN |

#### I 类：JWT vs API Key 同品牌一致性（修复后统一）

| # | 场景 | 前置 | 修复后预期 | 执行状态 |
|---|---|---|---|---|
| **TAK-23** | JWT brand_manager(X)/viewer(Y) vs API Key viewer(Y) 同时请求 Y 写接口 | JWT 全局并集有 brand.edit；API Key 是 viewer_perms | JWT → **403**（per-brand 修复后 Y 是 viewer）；API Key → **403**（viewer 无 brand.edit）| NOT_RUN |

#### J 类：API Key 多品牌操作

| # | 场景 | 预期 | 执行状态 |
|---|---|---|---|
| **TAK-24** | Key（scoped_brand_ids=[X,Y], permission_codes=["content.edit"]）同时操作两个品牌 | X → 200；Y → 200（都在 scoped_brand_ids）| NOT_RUN |
| **TAK-25** | Key（scoped_brand_ids=[X]）批量操作 X+Y | X → 200；Y → 403（BrandAccessMiddleware）| NOT_RUN |

#### K 类：无 brand_id 上下文（API Key）

| # | 场景 | 前置 | 预期 | 关联决策 | 执行状态 |
|---|---|---|---|---|---|
| **TAK-26** | organization_all Key（无 brand_id 品牌请求）| org_admin 创建 organization_all Key | fail-closed 或 org-only（取决于决策）| RBAC-D6 + APIKEY-D9 | NOT_RUN |
| **TAK-27** | restricted Key（无 brand_id 品牌请求）| scoped_brand_ids=[X] | **403 fail-closed**（没有 brand_id 无法确定访问目标）| RBAC-D8 | NOT_RUN |

---

## 三、最终测试矩阵统计

| 分组 | 范围 | 数量 | 全部 NOT_RUN |
|---|---|---|---|
| JWT 跨品牌隔离 | T1~T15 | **15** | ✅ |
| API Key 创建者漏洞（V-1~V-4）| TAK-1~TAK-8 | 8 | ✅ |
| API Key 创建成功（E 类）| TAK-9~TAK-11 | 3 | ✅ |
| 空白 permission_codes（F 类）| TAK-12~TAK-14 | 3 | ✅ |
| 已正确边界（G 类）| TAK-15~TAK-20 | 6 | ✅ |
| 生命周期（H 类）| TAK-21~TAK-22 | 2 | ✅ |
| JWT vs API Key 一致（I 类）| TAK-23 | 1 | ✅ |
| 多品牌（J 类）| TAK-24~TAK-25 | 2 | ✅ |
| 无 brand_id 上下文（K 类）| TAK-26~TAK-27 | 2 | ✅ |
| **总计** | | **42** | ✅ 全部 NOT_RUN |

---

## 四、漏洞覆盖矩阵

| 漏洞 | 代码位置 | 修复类型 | 测试覆盖 | 强制执行 |
|---|---|---|---|---|
| KP-1 permission_codes 并集 | resolver.py L120~131 | JWT per-brand 修复（require_permission）| T1, T2, T3 | 是 |
| KP-2 require_permission 无 brand_id | dependencies.py L112~135 | require_permission 双通道 + brand_id 提取 | T1, T2, T3, T4, T10 | 是 |
| **V-1** restricted 无 org 归属 | api_keys.py create_key vs revoke_key | create_key 加 _resolve_requester_org | **TAK-1, TAK-2** | **是（安全底线）**|
| **V-2** 无品牌归属校验 | api_keys.py create_key | 加 scoped_brand_ids 品牌归属 + 创建者 membership | **TAK-3, TAK-4** | **是（安全底线）**|
| **V-3** 无角色上限 | api_keys.py create_key | 加 role_rank(body.role_code) ≤ role_rank(creator_role) | **TAK-5, TAK-6** | **是（安全底线）**|
| **V-4** 无权限码交集 | api_keys.py create_key | 加 body.permission_codes ⊆ creator_perms | **TAK-7, TAK-8** | **是（安全底线）**|
| 空白 permission_codes 语义 | api_key_service.py L95+L122 | 文档明确（不是安全漏洞）| TAK-12~TAK-14 | —（业务语义）|

---

**状态**：DESIGN_REVIEW_COMPLETE / NOT_RUN（全部 42 个测试 NOT_RUN）
**强制安全修复**：
1. **JWT per-brand 修复**（require_permission + resolver.brand_role 已存在）
2. **create_key 创建者权限校验**（V-1~V-4）

两项修复**不依赖任何业务决策**（RBAC-D1~D8 + APIKEY-D7 等业务决策只影响"委托场景是否允许"，不影响基础校验机制）。
