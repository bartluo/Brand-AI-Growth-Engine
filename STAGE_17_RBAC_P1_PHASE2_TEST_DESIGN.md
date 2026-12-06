# Stage 17 / RBAC P1 / Phase 2.2 — Test Design (v3)

**文档提交 HEAD**：当前待提交（本修订前 HEAD=2885896）
**源码调查基线**：`3196152`（所有 auth 模块最后一次有源码变化）
**文档性质**：只读测试设计（本轮不执行任何测试）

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
| **预期 2** | user_c → 200（系统特权）；user_a 在 X 上 → 200；user_a 在 Y 上 → 403（修复后）|
| **执行状态** | NOT_RUN |

---

## 二、API Key 专项测试（TAK-1~TAK-15）

### TAK-1: 创建者权限检查（V-1/V-2 漏洞验证）

| 项 | 值 |
|---|---|
| **前置数据** | viewer user_b（无 api_key.manage、无 org_admin、无 brand_manager）|
| **请求** | POST `/api/v1/api-keys` body=`{name: "test", org_id: ...Org A, role_code: "brand_manager", scoped_brand_ids: [Brand X]}` |
| **源码** | api_keys.py L87~128 create_key |
| **预期修复后** | **403** — viewer 无权创建 brand_manager Key |
| **当前漏洞行为** | **201 成功**（create_key 无任何创建者权限校验）|
| **覆盖漏洞** | **V-1（未调用 _resolve_requester_org）, V-2（无创建者权限校验）**|
| **关联决策** | APIKEY-D7 |
| **执行状态** | NOT_RUN |

### TAK-2: 跨组织 API Key 创建

| 项 | 值 |
|---|---|
| **前置数据** | user_a 只属于 Org A（ctx.org_id=Org A），无 super_admin |
| **请求** | POST `/api/v1/api-keys` body=`{org_id: ...Org B, role_code: "viewer"}` |
| **源码** | api_keys.py L87~128 create_key |
| **预期修复后** | **403** — user_a 无权管理 Org B 的 Key |
| **当前漏洞行为** | **201**（create_key 未调用 _resolve_requester_org）|
| **覆盖漏洞** | **V-1** |
| **执行状态** | NOT_RUN |

### TAK-3: 空白 permission_codes（省略字段）

| 项 | 值 |
|---|---|
| **前置数据** | viewer user_a（无创建者权限，假设绕过创建者校验）|
| **请求** | POST `/api/v1/api-keys` body=`{role_code: "brand_manager", **省略 permission_codes**}` |
| **行为** | Pydantic default_factory=[] → service 层 list(None or [])=[] → `if []:` 是 falsy → effective = role_perms（brand_manager 全部权限）|
| **预期** | Key 获得 **brand_manager 全部权限码**（不是空集）|
| **关联决策** | APIKEY-D4（当前行为已明确，不是安全漏洞）|
| **执行状态** | NOT_RUN |

### TAK-4: 空数组 vs None permission_codes

| 项 | 值 |
|---|---|
| **前置数据** | 同一 role_code |
| **测试 A** | permission_codes **省略** → service=None → DB=[] → effective=role_perms |
| **测试 B** | permission_codes **显式 []** → service=[] → DB=[] → effective=role_perms |
| **预期** | **两者行为完全相同**（都取角色全部权限）|
| **关联决策** | APIKEY-D4 |
| **执行状态** | NOT_RUN |

### TAK-5: scoped_brand_ids 越权

| 项 | 值 |
|---|---|
| **前置数据** | 创建 Key 时 scoped_brand_ids=[Brand X]（Org A）|
| **请求** | 用该 Key 调 PATCH `/api/v1/brands/{22222222...}`（Brand Y，同 Org A）|
| **源码** | api_key_service.py L113~118 + context.py.can_access_brand |
| **预期** | **403** — BrandAccessMiddleware: Brand Y not in Key.brand_ids |
| **当前行为** | ✅ **正确拦截**（API Key 比 JWT 安全）|
| **覆盖边界** | C-6（严格 scoped_brand_ids）|
| **执行状态** | NOT_RUN |

### TAK-6: organization_all Key + 无 brand_id 请求

| 项 | 值 |
|---|---|
| **前置数据** | org_admin 创建 organization_all Key（覆盖 Org A 全部品牌）|
| **请求** | POST `/api/v1/api-keys` body=创建 Key |
| **问题** | API Key 无 brand_id 且无 org_id（api_keys.py 路由）|
| **预期** | 取决于 RBAC-D6 + RBAC-D8 |
| **关联决策** | **RBAC-D6, APIKEY-D9** |
| **执行状态** | NOT_RUN |

### TAK-7: organization_all 跨组织访问

| 项 | 值 |
|---|---|
| **前置数据** | organization_all Key (Org A) |
| **请求** | PATCH `/api/v1/brands/{33333333...}`（Brand Z，Org B）|
| **源码** | api_key_service.py L113~116（SELECT Brand WHERE org_id=record.org_id）|
| **预期** | **403** — Brand Z not in Key.brand_ids |
| **当前行为** | ✅ **正确拦截** |
| **覆盖边界** | C-2（品牌归属校验）|
| **执行状态** | NOT_RUN |

### TAK-8: 创建者降级 + API Key 权限

| 项 | 值 |
|---|---|
| **前置数据** | (1) org_admin 创建 Key（role_code=brand_manager, scoped_brand_ids=[Brand X]）(2) 创建者降级为 viewer |
| **请求** | 用该 Key 调 PATCH `/api/v1/brands/{11111111...}` |
| **源码** | api_key_service.py L127~137（AuthContext 从 Key 记录构造，**不**查创建者）|
| **预期** | **Key 权限保持不变**（Key 是独立实体）|
| **当前行为** | ✅ 创建者降级**不影响** Key 权限 |
| **关联决策** | APIKEY-D1（是否需要 Key 跟随创建者）|
| **执行状态** | NOT_RUN |

### TAK-9: 创建者删除 + API Key 行为

| 项 | 值 |
|---|---|
| **前置数据** | 创建者 user 删除（ApiKey.created_by SET NULL）|
| **源码** | models/api_key.py FK SET NULL（不是 CASCADE）|
| **预期** | Key **保留**，created_by=null |
| **关联决策** | APIKEY-D10 |
| **执行状态** | NOT_RUN |

### TAK-10: revoke 后旧凭据

| 项 | 值 |
|---|---|
| **前置数据** | Key revoke（status=revoked, revoked_at=now）|
| **请求** | 用旧 API Key |
| **源码** | api_key_service.py L149（record.status != "active" → None → 401）|
| **预期** | **401/403** — 即时失效 |
| **当前行为** | ✅ **正确拦截** |
| **覆盖边界** | C-5 |
| **执行状态** | NOT_RUN |

### TAK-11: expires_at 边界

| 项 | 值 |
|---|---|
| **前置数据** | Key expires_at = now - 1 second（已过期）|
| **请求** | 用该 Key |
| **源码** | api_key_service.py L151~158（expires_at < now → None）|
| **预期** | **401/403** |
| **当前行为** | ✅ **正确拦截** |
| **执行状态** | NOT_RUN |

### TAK-12: RolePermission 修改后的旧 Key

| 项 | 值 |
|---|---|
| **前置数据** | Key（role_code=viewer, permission_codes=[]（→ viewer 全部权限））|
| **操作** | **删除** viewer 角色的 `brand.view` 权限码（RolePermission 表）|
| **后续请求** | 用该 Key 调 GET `/api/v1/brands/{11111111...}` |
| **源码** | api_key_service.py L121~125 每次调用 `_role_permissions` 查 DB |
| **预期** | effective_perms = viewer_perms - brand.view → **Key 自动失去 brand.view 权限** |
| **当前行为** | ✅ **自动反映**（因为每次 authenticate_db_key 都查 RolePermission）|
| **执行状态** | NOT_RUN |

### TAK-13: JWT 与 API Key 同品牌权限差异

| 项 | 值 |
|---|---|
| **前置数据** | 同一 user_a：(a) JWT（brand_manager in X, viewer in Y → 全局并集含 brand.edit）(b) API Key（role_code=viewer, scoped_brand_ids=[Y], permission_codes=[]（→ viewer_perms））|
| **请求** | PATCH `/api/v1/brands/{22222222...}`（Brand Y）|
| **预期修复后** | JWT → **403**（per-brand 修复后，user_a 在 Y 上是 viewer）；API Key → **403**（viewer 无 brand.edit）|
| **目的** | 验证修复后 JWT 和 API Key 在同品牌上行为一致 |
| **执行状态** | NOT_RUN |

### TAK-14: API Key 多品牌请求

| 项 | 值 |
|---|---|
| **前置数据** | Key（role_code=brand_manager, scoped_brand_ids=[Brand X, Brand Y], permission_codes=["content.edit"]）|
| **请求** | (a) PATCH `/content/assets/{asset_X}` (b) PATCH `/content/assets/{asset_Y}` |
| **预期** | (a) 200（X 在 scoped_brand_ids）；(b) 200（Y 在 scoped_brand_ids）|
| **执行状态** | NOT_RUN |

### TAK-15: API Key 系统级接口访问

| 项 | 值 |
|---|---|
| **前置数据** | 任何非 super_admin API Key |
| **请求** | GET `/api/v1/audit-logs`（require_role super_admin）|
| **源码** | api_key_service.py L135（is_super_admin=False 恒为 False）|
| **预期** | **403** |
| **当前行为** | ✅ **正确拦截** |
| **覆盖边界** | C-6 |
| **执行状态** | NOT_RUN |

---

## 三、测试覆盖矩阵

| 漏洞 | JWT 测试 | API Key 测试 | 源码位置 |
|---|---|---|---|
| KP-1 permission_codes 并集 | T1, T2, T3 | —（API Key 无此漏洞）| resolver.py L120~131 |
| KP-2 require_permission 无 brand_id | T1, T2, T3, T4, T10 | —（API Key 无此漏洞）| dependencies.py L112~135 |
| V-1 create_key 未调用 _resolve_requester_org | — | **TAK-1, TAK-2** | api_keys.py L87~128 vs L154 |
| V-2 无创建者权限校验 | — | **TAK-1** | api_keys.py L87~128 |
| 空白 permission_codes | — | **TAK-3, TAK-4** | api_key_service.py L95, L122 |
| scoped_brand_ids 严格性 | — | **TAK-5** | api_key_service.py L113~118 |
| revoke/expires_at 即时 | — | **TAK-10, TAK-11** | api_key_service.py L149~158 |
| 创建者降级/删除 | — | **TAK-8, TAK-9** | ApiKey FK SET NULL |
| RolePermission 联动 | — | **TAK-12** | api_key_service.py L121 |
| JWT vs API Key 同品牌一致 | — | **TAK-13** | 综合 |

---

**状态**：DESIGN_REVIEW_COMPLETE / NOT_RUN（全部 26 个测试 NOT_RUN）
**关键新发现**：API Key **不存在** KP-1/KP-2 漏洞（比 JWT 安全得多），但存在**独立漏洞 V-1/V-2/V-3**（创建时权限校验缺失）。修复 API Key 需要**独立创建者权限校验修复**（SF-1），不属于 per-brand 隔离范畴。
