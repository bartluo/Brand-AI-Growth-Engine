# Stage 17 / RBAC P1 / Phase 2.11 — Scope Source Audit

**PREVIOUS_HEAD**：1a75f3e
**SOURCE_INVESTIGATION_BASELINE**：3196152（auth 模块最后一次源码变化）
**审计范围**：context.py + middleware.py + dependencies.py + resource_guard.py + resolver.py 完整源码
**日期**：2026-12-06
**核心声明**：Phase 2.6 v7 设计有 per-brand AuthContext 字段 + declare_scope Depends + per-brand require_permission — **当前源码全部缺失**。

---

## AuthContext 实际字段 vs 设计字段

### context.py 实际字段（CODE_CONFIRMED）

| 字段 | 类型 | 默认值 | 设计有？| 源码有？|
|---|---|---|---|---|
| auth_type | str | "anonymous" | ✅ | ✅ |
| user_id | UUID \| None | None | ✅ | ✅ |
| api_key_id | UUID \| None | None | ✅ | ✅ |
| org_id | UUID \| None | None | ✅ | ✅ |
| role_code | str \| None | None | ✅ | ✅ |
| brand_ids | set[UUID] | set() | ✅ | ✅ |
| permission_codes | set[str] | set() | ✅ | ✅ |
| is_super_admin | bool | False | ✅ | ✅ |
| is_static_env_key | bool | False | ✅ | ✅ |
| **roles_by_brand** | dict[UUID, str] | — | ✅ Phase 2.6 v7 | ❌ **源码缺失** |
| **per_brand_permissions** | dict[UUID, set[str]] | — | ✅ Phase 2.6 v7 | ❌ **源码缺失** |
| **auth_scope** | Literal[...] \| None | — | ✅ Phase 2.6 v7 | ❌ **源码缺失** |

---

## 六类 Scope 逐类审计（设计 vs 源码）

| Scope | Phase 2.6 v7 设计定义 | 当前源码实现 | 运行时证据 | 状态 |
|---|---|---|---|---|
| **SYSTEM** | role_code == super_admin 全局权限 | require_role(...) 检查 ctx.role_code | ✅ 已有 super_admin 绕过 | ⚠️ **部分实现** — 无 declare_scope 声明；无 SYSTEM 独立身份；AuthContext.role_code 是全局单一值 |
| **ORGANIZATION** | 需 target_org；ctx.org_roles[target_org] | ❌ **无实现** — middleware.py L81 `org_id = next(iter(resolved.org_roles), None)` 取 dict 第一个键（多 org 用户不确定）；没有 per-org 权限查询 | ❌ **缺失** — 依赖全局 permission_codes 并集 | ❌ **NOT_IMPLEMENTED** |
| **BRAND** | 需 target_brand；per_brand_permissions[target_brand] | ❌ **无实现** — resolver.permission_codes 是**全局并集**（L120-131）；没有 per-brand 维度 | ❌ **KP-1/KP-2 漏洞** — require_permission 用全局权限 | ❌ **NOT_IMPLEMENTED** |
| **RESOURCE_BRAND** | DB resource.brand_id → per_brand_permissions[DB品牌] | ❌ **部分实现** — resource_guard.py 只做 ctx.can_access_brand(resource.brand_id) 品牌层隔离；不做操作权限检查 | ❌ **缺失** — 只有"能否访问品牌"，没有"能否执行具体操作" | ❌ **PARTIALLY_IMPLEMENTED** |
| **USER** | require_authenticated + 不需要 Scope 权限 | ✅ Auth 中间件认证 + require_role 不调用 | ✅ 可工作 | ✅ **IMPLEMENTED**（但无 declare_scope 声明）|
| **PUBLIC** | 无需认证 | ✅ 健康检查等路由无 Auth Depends | ✅ 可工作 | ✅ **IMPLEMENTED**（但无 declare_scope 声明）|

---

## 关键架构缺陷证据链

### 缺陷 1：resolver.permission_codes 全局并集

```python
# resolver.py L120-131（CODE_CONFIRMED）
for role_code in set(self.roles):  # 遍历所有去重后的 role
    perms = db.execute(...select RolePermission where Role.code == role_code...).all()
    for (pc,) in perms:
        max_role_codes.add(pc)
self.permission_codes = max_role_codes  # ★ 全局并集，没有 per-brand 拆分
```

**影响**：Brand A manager + Brand B analyst 用户 → 两个角色的权限**并集**成全局 permission_codes → 在 Brand B 路由上也能用 Brand A manager 权限通过 require_permission 检查。

### 缺陷 2：middleware.py L81 next(iter) bug

```python
# middleware.py L81（CODE_CONFIRMED）
org_id = next(iter(resolved.org_roles), None)
# resolved.org_roles 是 dict[UUID, str]
# iter(dict) 迭代键 → 取第一个 UUID（dict 迭代顺序是插入顺序）
# 多 org 用户场景：不确定取哪个
```

**影响**：多 org 用户请求组织级资源时，AuthContext.org_id 可能是任意一个 org 的 ID。虽然 list_keys()/revoke_key 等路由会检查 ctx.org_id != requested_org_id，但中间件本身不保证 ctx.org_id 是正确的。

### 缺陷 3：require_permission 用全局权限

```python
# dependencies.py require_permission（CODE_CONFIRMED）
if not ctx.has_any_permission(list(required_perms)):
    # ctx.has_any_permission() 检查全局 ctx.permission_codes
```

**影响**：任何 require_permission("brand.content.edit") 调用都基于全局并集判断 — Brand B 路由会被 Brand A manager 权限通过。

### 缺陷 4：Resource Guard 只做品牌层隔离

```python
# resource_guard.py require_resource_brand（CODE_CONFIRMED）
# 只调用 ctx.can_access_brand(resource.brand_id)
# 不检查具体操作权限（content.edit / content.view）
```

**影响**：用户只要能访问品牌就能访问该品牌下全部资源的所有操作（取决于 require_permission 前置 — 但 require_permission 用全局权限）。

---

## Scope 源码审计结论

| 维度 | Phase 2.6 v7 设计 | 当前源码实现 | 差距 |
|---|---|---|---|
| **AuthContext per-brand 字段** | roles_by_brand + per_brand_permissions + auth_scope | 全部缺失 | ❌ 核心架构差距 |
| **declare_scope Depends** | 每个受保护路由显式声明 Scope | 缺失 | ❌ |
| **per-brand require_permission** | 按 ctx.auth_scope 分支 | 全局并集 ❌ | ❌ KP-1/KP-2 漏洞 |
| **ORGANIZATION Scope 隔离** | ctx.org_roles[target_org] | next(iter) bug ❌ | ❌ |
| **RESOURCE_BRAND 操作权限** | require_resource_permission 分离 | 只有 ctx.can_access_brand 品牌层 | ❌ |
| **SYSTEM 独立身份** | super_admin 全局权限 | super_admin 全局绕过（部分正确）| ⚠️ 无 declare_scope |
| **USER / PUBLIC** | 可工作 | 可工作 | ✅ |

---

**— 文档结束 —**
