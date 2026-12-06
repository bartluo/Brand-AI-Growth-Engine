# Stage 17 / RBAC P1 / Phase 2 — Test Design

**文档提交 HEAD**：`5dbe791872a40df06ad5bf112cfea7cae12a219c`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**文档性质**：只读回归测试设计（本轮不执行任何测试写操作）
**前置**：RBAC Cross-Brand Isolation Audit（6 个缺失用例已识别）

---

## 设计原则

1. **本轮不执行** — 所有测试状态 = NOT_RUN
2. **不执行任何数据库写操作** — 设计阶段
3. **覆盖所有 5 个 P1 漏洞** — KP-1/2/3/4/5
4. **覆盖 API Key 行为** — 单独用例
5. **覆盖混合授权路径** — TeamMember + UserBrandPermission + UserOrgMember
6. **覆盖降级撤销** — 旧 JWT / 旧 API Key 不应保留权限

---

## 测试数据通用前置（所有用例共享的数据库设置）

> ⚠️ 本轮只设计，不执行。以下 SQL 是设计草案，不是已执行证据。

```sql
-- 组织和品牌
INSERT INTO organizations (id, name) VALUES
  ('org_A', 'Org A'),
  ('org_B', 'Org B');

INSERT INTO brands (id, name, org_id) VALUES
  ('brand_X', 'Brand X', 'org_A'),
  ('brand_Y', 'Brand Y', 'org_A'),   -- 同 org 不同品牌
  ('brand_Z', 'Brand Z', 'org_B');   -- 不同 org

-- 测试用户
INSERT INTO users (id, email) VALUES
  ('user_1', 'user1@test.com'),
  ('user_2', 'user2@test.com'),
  ('user_3', 'user3@test.com');

-- 角色（已存在于 seed）
-- brand_manager, brand_editor, content_publisher, viewer, org_admin, super_admin

-- 权限码（已存在于 seed）
-- content.view, content.edit, content.publish, brand.edit, api_key.manage, ...
```

---

## T1~T15 完整测试设计

### T1：Brand A manager / Brand B viewer → B 的编辑必须拒绝

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_1, brand_X, brand_manager) + UBP(user_1, brand_Y, viewer) |
| **身份** | user_1（JWT）|
| **请求** | PATCH `/api/v1/brands/{brand_Y_id}` body={name: "hack"} |
| **权限码要求** | require_permission("brand.edit") |
| **brand_id 来源** | path |
| **预期状态码** | **403 Forbidden** |
| **预期授权上下文** | `brand_roles[brand_X]=brand_manager, brand_roles[brand_Y]=viewer` |
| **当前实际行为（RBAC P1 漏洞）** | **200 OK** — 全局 permission_codes 有 brand.edit |
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **覆盖漏洞** | KP-1, KP-2 |

### T2：Brand A viewer / Brand B manager → A 的编辑必须拒绝

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_1, brand_X, viewer) + TeamMember(team_Y, brand_manager), team_Y 覆盖 brand_Y |
| **请求** | PATCH `/api/v1/brands/{brand_X_id}` |
| **预期状态码** | **403** |
| **当前漏洞行为** | **200** — 全局聚合有 brand.edit |
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **覆盖漏洞** | KP-1, KP-2 |

### T3：Org A 高权限 / Org B viewer → 跨组织请求必须拒绝

| 项 | 值 |
|---|---|
| **前置数据** | UOM(user_1, org_A, org_admin) + UOM(user_1, org_B, viewer) |
| **请求** | POST `/api/v1/rbac/organizations/{org_B_id}/members` body=add member |
| **权限码要求** | require_permission("org.manage_users") |
| **预期状态码** | **403** — user_1 在 org_B 是 viewer，无权 manage_users |
| **当前漏洞行为** | **200** — 全局 permission_codes 聚合了 org_admin 权限码 |
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **覆盖漏洞** | KP-1 |
| **业务依赖** | IH-5（跨 org 聚合规则）|

### T4：API Key 管理权限作用域

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_1, brand_X, brand_manager), user_1 无 api_key.manage 额外授权 |
| **请求** | POST `/api/v1/api-keys` body=创建 Key |
| **权限码要求** | require_permission("api_key.manage") |
| **brand_id 来源** | **无**（api_keys.py 无 brand_id 参数）|
| **预期状态码** | **403** — viewer 不应有 api_key.manage |
| **当前漏洞行为** | **取决**于 api_key.manage 是否在 brand_manager 权限码中 + 全局聚合 |
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **业务依赖** | AK-D1（api_key.manage 作用域）|

### T5：角色降级 + 旧 JWT 不得保留已撤销权限

| 项 | 值 |
|---|---|
| **前置数据** | (1) UBP(user_1, brand_X, brand_manager) → 用此时签发的 JWT (2) 移除 UBP(user_1, brand_X, brand_manager) |
| **请求** | PATCH `/api/v1/brands/{brand_X_id}` 使用**旧 JWT** |
| **预期状态码** | **403** — Resolver 实时查库，brand_roles[X]=None → 无 brand.edit |
| **当前修复状态** | ✅ RISK-BE-1 已修复：primary_role() 不再信 JWT payload.role_code |
| **现有覆盖** | ❌ 现有 test_risk_be1 只测全局 role_code，不测 per-brand |
| **执行状态** | NOT_RUN |
| **覆盖漏洞** | KP-1（如果 Resolver 修复到 per-brand）|

### T6：viewer 不得访问 API Key 管理接口

| 项 | 值 |
|---|---|
| **前置数据** | 任何 viewer 角色用户（UBP + TeamMember 聚合后最高 role=viewer）|
| **请求** | GET `/api/v1/api-keys` |
| **预期状态码** | **403** |
| **当前漏洞行为** | **200** 或 **403** 取决于 api_key.manage 是否在 viewer 权限码中 |
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **覆盖漏洞** | KP-5 |
| **业务依赖** | AK-D1 |

### T7：TeamMember + UserBrandPermission 混合授权

| 项 | 值 |
|---|---|
| **前置数据** | TeamMember(team_X, viewer) + UBP(user_1, brand_X, brand_manager) — **同一品牌两个路径** |
| **Resolver.brand_roles[brand_X]** | 应该取最高 → brand_manager（现有实现）|
| **请求** | PATCH `/api/v1/brands/{brand_X_id}` |
| **预期** | 修复后：200（brand_manager 在 X 上有 edit） |
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **目的** | 验证同一品牌多路径取最高 role 的逻辑不被 per-brand 修复破坏 |
| **业务依赖** | IH-3（UBP 覆盖 TeamMember 规则）|

### T8：org_admin 与 brand_manager 角色冲突

| 项 | 值 |
|---|---|
| **前置数据** | UOM(user_1, org_A, org_admin) + UBP(user_1, brand_X, viewer) — org_admin vs 直接品牌 viewer |
| **问题** | org_admin 是否天然继承 brand_X 的高权限？|
| **请求** | PATCH `/api/v1/brands/{brand_X_id}` |
| **预期** | 业务决策 A) org_admin 继承 → 200；B) 不继承 → 403 |
| **当前行为** | ⚠️ 取决于 org_admin 权限码是否包含 brand.edit + 全局聚合 |
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **业务依赖** | IH-1（org_admin 继承规则）|

### T9：一个请求操作多个品牌

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_1, brand_X, brand_manager) + UBP(user_1, brand_Y, viewer) |
| **请求** | 任何批量操作路由（如 `/content/assets/batch-update` 如果存在）|
| **预期** | 修复后：**每个品牌独立检查权限** — 对 brand_X 是 manager（放行），对 brand_Y 是 viewer（拒绝编辑）|
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **覆盖漏洞** | KP-2 |

### T10：通过资源 ID 访问其他品牌资源

| 项 | 值 |
|---|---|
| **前置数据** | UBP(user_1, brand_X, brand_manager) + 创建 ContentAsset(brand=brand_Y, id=asset_Y) |
| **请求** | PATCH `/api/v1/content/assets/{asset_Y_id}` |
| **现有 require_resource_brand 行为** | ✅ 检查 asset_Y.brand_id 是否在 ctx.brand_ids 中 → brand_Y 在列表中（因为 Team 或 Org 路径）→ 放行 |
| **预期修复后** | 403 — 即使 membership 检查通过，per-brand 权限检查会失败（user_1 在 Y 是 viewer）|
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **覆盖漏洞** | KP-1, KP-2, P2-1（resource_guard 只做 membership）|

### T11：缺少 brand_id 的品牌资源请求 → fail-closed

| 项 | 值 |
|---|---|
| **前置数据** | 无 brand_id 的路由（如 `/content/assets/generate` body 未指定 brand_id）|
| **预期修复后** | 403 — 品牌级权限 + 无法解析 brand_id → fail-closed |
| **现有行为** | 可能放行 — require_permission 用全局 permission_codes |
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **目的** | 验证 fail-closed 默认原则 |

### T12：品牌转移组织后的旧授权

| 项 | 值 |
|---|---|
| **前置数据** | brand_X 原属 org_A，有 UOM(user_1, org_A, org_admin)；brand_X 转移到 org_B |
| **预期** | user_1 失去 brand_X 的 org_admin 继承权限（org_A 不再包含 brand_X）|
| **现有覆盖** | ❌ 无（品牌转移本身是否实现是 DB 问题）|
| **执行状态** | NOT_RUN |
| **业务依赖** | IH-1 + 品牌转移功能是否存在 |

### T13：API Key 创建者降级

| 项 | 值 |
|---|---|
| **前置数据** | (1) user_1 创建 API Key（role_code=brand_manager, scoped_brand_ids=[brand_X]）(2) user_1 从 brand_manager 降级为 viewer |
| **请求** | 用该 API Key 调 PATCH `/brands/{brand_X}` |
| **预期（取决于业务决策）** | A) 跟随降级 → 403；B) Key 独立 → 200（但需 Key 本身有 brand_manager 权限）|
| **现有覆盖** | ❌ 无 |
| **执行状态** | NOT_RUN |
| **业务依赖** | AK-D2 |

### T14：API Key 被撤销后的旧凭据

| 项 | 值 |
|---|---|
| **前置数据** | (1) 创建 API Key（2）revoke_key 设置 revoked_at |
| **请求** | 用旧 API Key |
| **预期** | 401/403 — middleware 检查 status + revoked_at |
| **现有覆盖** | ❌ 无（设计上已保证）|
| **执行状态** | NOT_RUN |
| **目的** | 验证现有 middleware 逻辑正确 |

### T15：系统级权限与品牌级权限隔离

| 项 | 值 |
|---|---|
| **前置数据** | super_admin 用户（但无具体品牌 membership）+ brand_manager 用户（非 super_admin）|
| **请求 1** | GET `/api/v1/audit-logs` — require_role("super_admin") |
| **预期 1** | super_admin → 200；brand_manager → 403 |
| **请求 2** | PATCH `/api/v1/brands/{brand_X}` — require_permission("brand.edit") |
| **预期 2** | super_admin → 200（系统特权）；brand_manager 在 X 上 → 200；brand_manager 在 Y 上 → 403（per-brand 修复后）|
| **现有覆盖** | ❌ brand_manager 跨品牌部分 |
| **执行状态** | NOT_RUN |
| **覆盖漏洞** | KP-1, KP-2 |

---

## 测试覆盖矩阵

| 漏洞 | T1 | T2 | T3 | T4 | T5 | T6 | T7 | T8 | T9 | T10 | T11 | T12 | T13 | T14 | T15 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| KP-1 permission_codes 并集 | ✅ | ✅ | ✅ | | ✅ | | | | | ✅ | | | | | ✅ |
| KP-2 require_permission 无 brand_id | ✅ | ✅ | ✅ | ✅ | | ✅ | | | ✅ | ✅ | ✅ | | | | ✅ |
| KP-3 AuthContext 缺 per-brand | ✅ | ✅ | ✅ | | | | ✅ | | | | | | | | ✅ |
| KP-4 require_role 无 brand_id | | | | | | | | ✅ | | | | | | | ✅ |
| KP-5 api_key 作用域 | | | | ✅ | | ✅ | | | | | | | ✅ | ✅ | |

---

## 测试执行前必须完成的前置

| # | 前置 | 负责方 |
|---|---|---|
| 1 | 业务决策 D1~D8 + AK-D1~D6 全部明确 | 产品 + 安全 + 架构 |
| 2 | RBAC P1 修复实施（Resolver + dependencies + resource_guard）| 开发 |
| 3 | 测试数据库准备（seed 数据：2 org + 3 brand + 3 user + 角色权限）| 开发 + DBA |
| 4 | 修复方案选定（推荐方案二 + 方案三组合）| 架构 |
| 5 | 正式书面修复授权 | 项目负责人 |

---

**文档状态**：DESIGN_REVIEW_COMPLETE + NOT_RUN
**覆盖漏洞**：全部 5 个 P1 漏洞（KP-1~KP-5）
**业务决策依赖**：IH-1/3/5 + AK-D1/2/5 + api_key.manage 作用域
