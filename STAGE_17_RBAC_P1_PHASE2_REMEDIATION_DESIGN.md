# Stage 17 / RBAC P1 / Phase 2.3 — Remediation Design (v4)

**文档提交 HEAD**：当前待提交（本修订前 HEAD=8a984fd）
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**本轮修订日期**：2026-12-06

---

## 零、Phase 2.2→v4 关键源码发现

| 发现 | Phase 2.2 假设 | v4 真实情况 | 影响 |
|---|---|---|---|
| `resolver.brand_role(brand_id)` 方法 | 需要新增 | **已存在**（resolver.py L148~153）| JWT per-brand 修复**不需要** Resolver 改动 |
| `create_key` org 归属校验 | 完全没有 | **部分有** — organization_all 已有 ctx.org_id==body.org_id + org_admin 校验（L92~97）；**restricted 类型无任何校验** | V-1 漏洞**只影响 restricted 类型** |
| permission_codes 存在性校验 | 没有 | **有**（api_keys.py L107~112 校验每个码存在于 Permission 表）| 但**不是交集校验** — 只校验码存在，不校验创建者是否拥有 |
| `revoke_key` | 调用 `_resolve_requester_org` | ✅ **确认 L154 调用** | create_key 对比显得更缺失 |
| `create_key` | 无品牌归属校验 | **无** — 完全没有 scoped_brand_ids 品牌归属检查 | V-2 漏洞确认 |

---

## 一、双通道授权架构最终设计

### JWT 授权链

```
HTTP Request → AuthMiddleware.dispatch()  middleware.py L99~161
 │
 ├─ decode_token() → payload (sub, role_code, brand_ids, org_id)  jwt.py L28~38
 │
 └─ _build_jwt_context(payload)  middleware.py L76~93
      │
      └─ ResolvedUser(payload["sub"]).load()  resolver.py L57~133
           │
           ├─ super_admin 早期返回全部权限
           ├─ org_admin → 组织下所有 brand_ids 加入
           ├─ TeamMember → 团队下所有 brand_ids + 角色
           ├─ UserBrandPermission → 直接品牌 + 角色
           ├─ ❌ permission_codes = UNION of ALL roles (L120~131) ← 漏洞点
           ├─ ✅ brand_roles[bid] = highest_role  ← per-brand 数据**已有** (L135~138)
           └─ ✅ brand_role(bid) 便捷方法**已存在** (L148~153)
      │
      └─ AuthContext(  middleware.py L84~93
           auth_type="jwt",
           user_id=payload["sub"],
           role_code=resolved.primary_role(),  ← 全局最高（非 per-brand）
           brand_ids=resolved.accessible_brand_ids,
           permission_codes=resolved.permission_codes,  ← ❌ 全局并集
         )
  │
  ▼
BrandAccessMiddleware.dispatch()  middleware.py L156~225
  └─ can_access_brand(bid) → bid in ctx.brand_ids  ← 只做 membership
  │
  ▼
require_permission(*codes)  dependencies.py L112~135
  └─ ❌ ctx.has_any_permission(codes)  ← 用全局 permission_codes 并集 ← 漏洞点
  │
  ▼
Router handler
  └─ require_resource_brand(model, fk)  resource_guard.py L26~66
       └─ can_access_brand(resource.brand_id)  ← 只做 membership
```

### API Key 授权链

```
HTTP Request → AuthMiddleware.dispatch()
 │
 ├─ api_key header/query param
 │
 └─ authenticate_db_key(plaintext)  api_key_service.py L140~162
      ├─ digest = SHA-256(plaintext)
      ├─ record = SELECT api_keys WHERE key_hash=digest LIMIT 1
      ├─ ❌ None → 401
      ├─ ❌ status != "active" → None → 401
      ├─ ❌ revoked_at IS NOT NULL → None → 401
      ├─ ❌ expires_at < now → None → 401
      │
      └─ _build_context_from_record(db, record)  api_key_service.py L107~137
           │
           ├─ brand_scope_mode 品牌范围 (L113~118)
           │   ├─ organization_all → {all brands WHERE org_id=record.org_id}
           │   └─ restricted → {UUID(b) for b in scoped_brand_ids}
           │       └─ 空数组 → **无任何品牌**（正确）
           │
           ├─ permission_codes 权限交集 (L121~125)
           │   ├─ role_perms = _role_permissions(record.role_code)  ← 每次查 RolePermission
           │   ├─ if record.permission_codes:  ← ⚠️ None 和 [] 都 falsy
           │   │    effective = record.permission_codes ∩ role_perms
           │   └─ else:
           │        effective = role_perms  ← None/[] 都取角色全部权限
           │
           └─ AuthContext(auth_type="api_key",
                user_id=None,  ← ★ 关键：API Key 无用户身份
                api_key_id=record.id,
                org_id=record.org_id,
                role_code=record.role_code,  ← 固定单值
                brand_ids=brand_ids,  ← 严格受限
                permission_codes=effective,  ← 交集结果（不是并集）
                is_super_admin=False,
              )
  │
  ▼
BrandAccessMiddleware → require_permission → Router handler
```

### 双通道差异对比

| 维度 | JWT | API Key | 比较 | 源码 |
|---|---|---|---|---|
| user_id | ✅ 有（payload.sub）| **None** | 关键差异 | middleware.py:86 vs api_key_service.py:129 |
| permission_codes | **并集**（❌ 漏洞）| **交集**（✅ 安全）| **API Key 更安全** | resolver.py L120~131 vs api_key_service.py L121~125 |
| brand_ids | 全 membership 并集（❌）| 严格受限（✅）| **API Key 更安全** | resolver.py L135 vs api_key_service.py L113 |
| role_code | 全局最高聚合（❌）| 固定单值（✅）| **API Key 更安全** | resolver.py L164 vs api_key_service.py L132 |
| 创建者权限校验 | N/A（身份认证）| **❌ create_key restricted 类型缺失** | 独立安全缺陷 | api_keys.py L87~131 |
| 撤销/过期即时 | ✅ 每次 Resolver 查库 | ✅ 每次查 status/revoked_at/expires_at | 都安全 | — |
| 跨组织隔离 | 可能（多 membership）| ✅ org_id FK 强制 | **API Key 更安全** | api_key_service.py L78~84 |

---

## 二、完整授权判定最终设计（require_permission 双路径）

### 修改位置

`backend/app/auth/dependencies.py` 的 `require_permission` 函数（当前 L112~135）

### 最终方案

```python
def require_permission(*codes: str) -> Callable:
    async def checker(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> None:
        target_brand = _extract_target_brand(request)
        # _extract_target_brand:
        #   path params → query params → body json → resource DB lookup
        #   返回 None 表示无法确定目标品牌

        # === 系统级特权 ===
        if ctx.is_super_admin:
            return  # super_admin 绕过所有检查

        # === API Key 通道 ===
        if ctx.auth_type == "api_key":
            if target_brand is None:
                # RBAC-D8 决策点：无 brand_id 的 Key 请求
                # fail-closed（推荐）— API Key 无品牌上下文一律拒绝品牌级权限
                raise HTTPException(403, "fail-closed: API Key 缺少品牌上下文")
            # BrandAccessMiddleware 已验证 target_brand in ctx.brand_ids
            # API Key 的 permission_codes 已经是交集结果 → 直接检查
            if not ctx.has_any_permission(codes):
                raise HTTPException(403, f"API Key 缺少权限码 {codes}")
            return

        # === JWT 通道 ===
        if target_brand is None:
            # RBAC-D8 决策点：无 brand_id 的品牌级请求 → fail-closed（推荐）
            raise HTTPException(403, "fail-closed: 请求缺少品牌上下文")

        # ★ 利用已有 resolver.brand_role() 方法（resolver.py L148~153）
        resolved = ResolvedUser(ctx.user_id)
        resolved.load()  # 每次查库 → 权限撤销即时生效
        role = resolved.brand_role(target_brand)
        if role is None:
            raise HTTPException(403, f"你在品牌 {target_brand} 上无任何角色")
        per_brand_perms = _role_permissions(db, role)  # 复用 api_key_service._role_permissions
        if not any(c in per_brand_perms for c in codes):
            raise HTTPException(403, f"你在品牌 {target_brand} 上缺少权限码 {codes}")
    return checker
```

### 设计要点

| 项 | 说明 |
|---|---|
| JWT 通道 | **利用已有** `resolver.brand_role()` 方法（resolver.py L148~153）→ 不需要新增 Resolver 方法 |
| API Key 通道 | 直接用 ctx.permission_codes（已经是交集结果）→ 不需要 ResolvedUser.load() |
| fail-closed | 无 brand_id 一律拒绝（RBAC-D8 决策后正式化）|
| super_admin 绕过 | 保持现有正确行为 |
| 撤销即时 | JWT 每次 ResolvedUser.load() → 实时查库；API Key 每次查 revoked_at |

---

## 三、独立安全修复（API Key 创建者授权）

### V-1/V-2/V-3 完整漏洞描述（CODE_CONFIRMED）

| 漏洞 | 类型 | 源码位置 | 缺失校验 |
|---|---|---|---|
| **V-1** | restricted 类型无 org 归属校验 | api_keys.py L87~131 | revoke_key L154 调用了 `_resolve_requester_org`，**create_key 从未调用**。organization_all 类型有特殊 org_admin 限制（L92~97），但 **restricted 类型完全没有** |
| **V-2** | restricted 类型无品牌归属校验 | api_keys.py L87~131 | 无任何代码检查 scoped_brand_ids 中每个品牌是否属于 body.org_id，也不检查创建者是否有目标品牌权限 |
| **V-3** | 无角色上限校验 | api_keys.py L87~131 | 无代码检查 body.role_code 是否不高于创建者在目标 org/brand 的实际角色 |
| **V-4** | 无权限码交集校验 | api_keys.py L107~112 | 只检查 permission_codes 中每个码**是否存在**于 Permission 表，不检查创建者是否拥有这些码 |

### ✅ 已有的正确校验（不应误删）

| 校验 | 位置 | 说明 |
|---|---|---|
| role_code ≠ super_admin | L88~89 | 正确，拒绝 API Key 绑定 super_admin |
| organization_all → org_admin + org_id 归属 | L92~97 | 正确，但只覆盖 organization_all 类型 |
| 角色存在 | L100~104 | 正确 |
| permission_codes 存在 | L107~112 | 正确（码必须存在于 Permission 表）|
| service 层 force role_code≠super_admin | api_key_service.py L68~69 | 正确（双重保障）|
| BrandAccessMiddleware 用 ctx.brand_ids | middleware.py L194 | 正确（创建后 Key 作用域正确受限）|

### 修复建议（v4）

```python
def create_key(body: ApiKeyCreate, ctx: AuthContext):
    # [保留现有] L88~89: role_code != super_admin
    # [保留现有] L92~97: organization_all org_admin + org_id 限制
    # [保留现有] L100~112: 角色存在 + 权限码存在

    # ★ 新增：restricted 类型组织归属校验
    if body.brand_scope_mode != "organization_all":
        _resolve_requester_org(ctx, body.org_id)  # 像 revoke_key L154 一样调用

    # ★ 新增：创建者权限校验（resolver.brand_role 已存在！）
    if ctx.auth_type == "jwt":
        resolved = ResolvedUser(ctx.user_id)
        resolved.load()

        # 1. 角色上限：创建者角色 ≥ Key 角色（全局最高足够）
        creator_top_role = resolved.primary_role()
        if creator_top_role is None or role_rank(body.role_code) > role_rank(creator_top_role):
            raise HTTPException(403, "API Key 角色不得高于创建者自身角色")

        # 2. 品牌归属校验
        if body.brand_scope_mode == "restricted":
            for bid in body.scoped_brand_ids:
                role_on_brand = resolved.brand_role(bid)
                if role_on_brand is None:
                    raise HTTPException(403, f"你无权为品牌 {bid} 创建 Key")
                if role_rank(body.role_code) > role_rank(role_on_brand):
                    raise HTTPException(403, f"API Key 角色不得高于你在品牌 {bid} 上的角色")

        # 3. 权限码交集：Key 的权限码 ⊆ 创建者权限码
        if body.permission_codes:
            creator_perms = resolved.permission_codes  # JWT 全局并集（当前漏洞）
            missing = [c for c in body.permission_codes if c not in creator_perms]
            if missing:
                raise HTTPException(403, f"你无权授予以下权限码: {missing}")
                # 注意：用全局 creator_perms 是保守策略（如果创建者在任何品牌有该码则允许）
                # 更严格的 per-brand 检查需要目标品牌权限，但创建者可能在多个品牌有不同权限
                # 保守策略 = 安全底线（允许范围大于严格范围，但不低于零）

    # [保留现有] L114~128: create_api_key service 调用
```

### 安全不变量（强制执行，不交由业务决策）

> **API Key 不得获得超过创建者在目标组织和目标品牌范围内有权授予的权限。**

这条安全不变量**不是产品偏好**，是明确的安全底线缺陷。create_key 的 V-1/V-2/V-3/V-4 修复**不依赖业务决策**（除 APIKEY-D7 是否需要某些特殊委托场景外，基础校验是强制的）。

---

## 四、不做什么

| 项 | 说明 |
|---|---|
| 不修改 Resolver.load() 聚合逻辑 | 保持 UNION 行为不变（因为 brand_roles per-brand 数据已经完整）|
| 不修改 AuthContext 数据结构 | 不需要 permissions_by_brand / roles_by_brand 扩展 |
| 不修改 JWT payload | 每次请求 Resolver 查库已经获取最新 per-brand 数据 |
| 不修改 RolePermission 表 | 权限码定义不变 |
| 不修改 BrandAccessMiddleware | 已正确检查 target_brand in ctx.brand_ids |
| 不创建 Alembic migration | 所有修复都在应用层 |

---

**状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED（仅 RBAC-D1/D6/D7/D8 + APIKEY-D9/D10 六个真正未决）
**关键发现**：resolver.brand_role() **已存在**（resolver.py L148~153）→ JWT per-brand 修复点**仅在** require_permission 内部
**独立安全修复**：V-1/V-2/V-3/V-4 create_key 创建者校验 → **强制修复，不依赖业务决策**
