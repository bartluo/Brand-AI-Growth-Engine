# Stage 17 / RBAC P1 / Phase 2.4 — Remediation Design (v5)

**修订前 HEAD**：`6249fc97b8f1d932880a32f75aa42b38e3a85d5a`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`（auth 模块最后一次源码变化）
**修订日期**：2026-12-06

---

## 零、v4→v5 关键修正

| # | Phase 2.3 缺陷 | v5 修正 |
|---|---|---|
| **1** | create_key 创建者校验用 `primary_role()` 和 `permission_codes`（全局聚合）| **逐目标品牌验证**：对每个 scoped_brand_id 单独检查 resolver.brand_role(bid) |
| **2** | organization_all 隐含 org_admin 继承所有品牌权限 | **fail-closed**（RBAC-D1 未决前禁止创建 organization_all Key）|
| **3** | 只设计了 require_permission，未设计 require_role | **完整 require_role 双通道**（SYSTEM/ORG/BRAND/USER 四级）|
| **4** | `_extract_target_brand()` 未给出真实实现 | **7 步真实实现**：path→query→body→resource DB→fallback 策略 |
| **5** | 声称 PARTIAL=False、0 未覆盖 | **降级为 PARTIAL**（无真实 include_router 注册表统计）|
| **6** | 把"全局 permission_codes 保守策略"当作可接受设计 | **删除** — 全局聚合**绝不能**作为创建者授权依据 |

---

## 一、创建者授权：逐目标品牌验证（核心安全不变量）

### 强制安全不变量（不是业务偏好，是安全底线）

> **API Key 的有效权限不得超过创建者在目标组织、目标品牌和授权委托范围内有权授予的权限。**

这条不变量**不交由业务决策**。任何绕过它的"委托场景"必须有独立的、经过安全设计的授权机制（例如委托者需显式签署委托书、Key 需带委托审计记录）。

### restricted Key 创建者校验（逐品牌，9 步）

```python
def create_key(body: ApiKeyCreate, ctx: AuthContext):
    # —— 已有的正确校验（保留）——
    # L88~89: role_code ≠ super_admin
    # L100~104: 角色存在于 Role 表
    # L107~112: permission_codes 存在于 Permission 表

    # —— ★ 新增：所有类型共同的组织归属校验 ——
    _resolve_requester_org(ctx, body.org_id)  # 像 revoke_key L154 一样调用
    # super_admin 放行；否则 ctx.org_id 必须等于 body.org_id
    # 【修复 V-1】

    # —— ★ 新增：RBAC-D1 未决前 fail-closed organization_all ——
    if body.brand_scope_mode == "organization_all":
        # RBAC-D1 未签署（org_admin 是否继承所有品牌权限未确定）
        raise HTTPException(
            403,
            "organization_all Key 创建需要 org_admin 继承规则确认（RBAC-D1 未决）"
        )
        # 待 RBAC-D1 签署后再实现 org_admin + 所有品牌逐品牌校验

    # —— ★ 新增：resolver 加载 ——
    if ctx.auth_type != "jwt":
        raise HTTPException(403, "只有 JWT 用户可创建 API Key")
    resolved = ResolvedUser(ctx.user_id)
    resolved.load()

    # —— ★ 新增：restricted 类型逐品牌校验（9 步）——
    seen_brands = set()
    for bid_str in body.scoped_brand_ids:
        bid = uuid.UUID(str(bid_str))

        # 1. 验证品牌存在
        brand = db.get(Brand, bid)
        if brand is None:
            raise HTTPException(400, f"品牌 {bid} 不存在")

        # 2. 验证品牌属于 body.org_id
        if brand.org_id != body.org_id:
            raise HTTPException(400, f"品牌 {bid} 不属于组织 {body.org_id}")

        # 3. 重复品牌去重
        if bid in seen_brands:
            continue
        seen_brands.add(bid)

        # 4. 验证创建者在该组织有管理权（org_admin 或 super_admin）
        creator_org_role = resolved.org_roles.get(body.org_id)
        if not ctx.is_super_admin:
            if creator_org_role not in ("org_admin", "platform_admin"):
                raise HTTPException(403, f"你无权管理组织 {body.org_id} 的 Key")

        # 5. 验证创建者在该品牌的实际角色（★ 不用全局 primary_role！）
        creator_brand_role = resolved.brand_role(bid)  # 已有方法 resolver.py L148
        if creator_brand_role is None:
            raise HTTPException(403, f"你在品牌 {bid} 上无任何角色")

        # 6. 验证 Key 角色不超过创建者在该品牌的角色上限
        if role_rank(body.role_code) > role_rank(creator_brand_role):
            raise HTTPException(
                403,
                f"你在品牌 {bid} 上的角色是 {creator_brand_role}，"
                f"无法创建角色为 {body.role_code} 的 Key"
            )

        # 7. 验证 Key 的 permission_codes 不超过创建者在该品牌的权限
        creator_brand_perms = _role_permissions(db, creator_brand_role)
        # 如果创建者在该品牌有 UBP 权限码（比角色权限更精细），也合并
        if bid in resolved.user_brand_permissions:  # UserBrandPermission 模型
            ubp_perms = resolved.user_brand_permissions[bid].permission_codes or []
            creator_brand_perms = list(set(creator_brand_perms) | set(ubp_perms))

        if body.permission_codes:
            missing = [c for c in body.permission_codes if c not in creator_brand_perms]
            if missing:
                raise HTTPException(
                    403,
                    f"你在品牌 {bid} 上无权授予以下权限码: {missing}"
                )
        # 省略 permission_codes 时 Key 取 role_perms — 隐式要求 role_perms ⊆ creator_brand_perms
        # 但步骤 6 已保证 role 不超过，所以隐含安全

    # —— 保留现有 create_api_key 调用 ——
    record, plaintext = create_api_key(db, name=body.name, org_id=body.org_id,
        scoped_brand_ids=[str(b) for b in seen_brands], ...)
    return ApiKeyCreated(...)
```

### 为什么逐品牌

| 假设 | 错误 |
|---|---|
| 创建者是 brand_manager（全局）→ 所有品牌都能创建 brand_manager Key | ❌ 创建者可能只在 X 是 manager，在 Y 是 viewer |
| 创建者全局 permission_codes 有 brand.edit → 能在所有品牌授予 brand.edit | ❌ 全局并集来自 X 的 manager 权限，Y 可能是 viewer 无 brand.edit |
| primary_role() ≥ Key role_code 足够 | ❌ 创建者在每个品牌的角色可能不同 |

### organization_all（RBAC-D1 未决）

```python
if body.brand_scope_mode == "organization_all":
    # RBAC-D1: org_admin 是否天然继承组织下所有品牌权限？
    # 在明确之前 → fail-closed
    raise HTTPException(403, "organization_all Key 创建待 RBAC-D1 签署后开放")
```

RBAC-D1 签署为"是"后再实现：逐一查组织内所有品牌 → 对每个品牌执行同样 9 步校验。RBAC-D1 签署为"否"后：organization_all 需要每个品牌显式授权，等同于 restricted。

---

## 二、require_permission 双通道完整设计

### 修改位置

`backend/app/auth/dependencies.py` 中 `require_permission(*codes)` 和 `require_role(role_code)`

### 目标品牌提取（_extract_target_brand 真实实现）

```python
def _extract_target_brand(request: Request, resource_model: type | None = None, fk_field: str | None = None) -> uuid.UUID | None:
    """7 步提取目标品牌 — 返回 None 表示无法确定。

    优先级：path param > query param > body json > resource DB lookup > 无上下文
    """
    # Step 1: path params
    for key in ("brand_id", "brandId"):
        val = request.path_params.get(key)
        if val:
            try: return uuid.UUID(str(val))
            except ValueError: pass

    # Step 2: query params
    for key in ("brand_id", "brandId"):
        val = request.query_params.get(key)
        if val:
            try: return uuid.UUID(str(val))
            except ValueError: pass

    # Step 3: body JSON（POST/PATCH）
    if request.method in ("POST", "PATCH", "PUT"):
        try:
            body_json = json.loads(request.state._body_cache)
            for key in ("brand_id", "brandId"):
                val = body_json.get(key) if isinstance(body_json, dict) else None
                if val:
                    try: return uuid.UUID(str(val))
                    except ValueError: pass
        except Exception: pass

    # Step 4: path 中资源 ID → DB 查归属品牌
    #   resource_guard.py 已有完整实现 — 复用
    #   但 require_permission 不一定接 resource_brand，所以做轻量版本
    if resource_model and fk_field:
        for key in request.path_params:
            if key.endswith("_id") and key != "brand_id":
                try:
                    rid = uuid.UUID(str(request.path_params[key]))
                    with SessionLocal() as db:
                        stmt = select(resource_model).where(resource_model.id == rid)
                        row = db.execute(stmt).scalar_one_or_none()
                        if row and hasattr(row, "brand_id"):
                            return row.brand_id
                except (ValueError, Exception): pass

    # Step 5: 无法确定 → 返回 None
    return None
```

### require_permission 双通道

```python
def require_permission(*codes: str,
                       brand_router_required: bool = True,
                       resource_model: type | None = None,
                       resource_fk: str | None = None) -> Callable:
    async def checker(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> None:
        # —— 系统级特权绕过 ——
        if ctx.is_super_admin:
            return

        # —— 提取目标品牌 ——
        target_brand = _extract_target_brand(request, resource_model, resource_fk)

        # —— API Key 通道 ——
        if ctx.auth_type == "api_key":
            if target_brand is None and brand_router_required:
                raise HTTPException(403, "fail-closed: API Key 缺少品牌上下文")
            # BrandAccessMiddleware 已拦截 target_brand ∉ ctx.brand_ids
            # API Key permission_codes 是交集结果 → 直接检查
            if not ctx.has_any_permission(codes):
                raise HTTPException(403, f"API Key 缺少权限码 {codes}")
            return

        # —— JWT 通道 ——
        if target_brand is None and brand_router_required:
            raise HTTPException(403, "fail-closed: 请求缺少品牌上下文")
        # 注：系统级/组织级路由可传 brand_router_required=False

        # ★ 关键：用 resolver.brand_role(bid) 不是全局 permission_codes
        resolved = ResolvedUser(ctx.user_id)
        resolved.load()  # 每次查库 → 撤销即时生效

        if target_brand is not None:
            role_on_brand = resolved.brand_role(target_brand)
            if role_on_brand is None:
                raise HTTPException(403, f"你在品牌 {target_brand} 上无任何角色")
            # 该角色在该品牌的权限
            per_brand_perms = _role_permissions(db_session, role_on_brand)
            # 加上可能存在的 UserBrandPermission 精细化授权
            ubp = resolved.user_brand_permissions.get(target_brand)
            if ubp and ubp.permission_codes:
                per_brand_perms = list(set(per_brand_perms) | set(ubp.permission_codes))
            if not any(c in per_brand_perms for c in codes):
                raise HTTPException(403, f"你在品牌 {target_brand} 上缺少权限码 {codes}")
        else:
            # 无目标品牌上下文（系统级/组织级）
            # 用全局组织角色权限（安全 — 因为没有跨品牌聚合）
            org_perms = set()
            for orole in resolved.org_roles.values():
                org_perms |= set(_role_permissions(db_session, orole))
            if not any(c in org_perms for c in codes):
                raise HTTPException(403, f"缺少权限码 {codes}")
    return checker
```

### _role_permissions 调用位置

```python
# api_key_service.py 已有：
def _role_permissions(db: Session, role_code: str) -> list[str]:
    stmt = select(RolePermission.permission_code).where(
        RolePermission.role_code == role_code
    )
    return [r[0] for r in db.execute(stmt).all()]
# 在 require_permission 中复用此函数（直接 import）
```

### 数据库 Session 生命周期

`require_permission` 内部创建 `SessionLocal()` — Session 在 checker 函数内使用后自动关闭（with 块）。每次请求一个 Session，不复用。

---

## 三、require_role 双通道完整设计

### 路由分级（强制）

| 级别 | 示例路由 | brand_id | org_id | require_role 逻辑 |
|---|---|---|---|---|
| **SYSTEM** | audit_logs, rbac POST /users | 无 | 无 | `ctx.is_super_admin` |
| **ORGANIZATION** | rbac organizations/*, teams/* | 无 | 有（path）| ctx 或 ResolvedUser.org_roles[org_id] |
| **BRAND** | brands PATCH, content PATCH | 有 | 可选 | ResolvedUser.brand_role(bid) |
| **USER** | auth me, refresh | 无 | 无 | get_auth_context 即可 |
| **PUBLIC** | health, auth register/login | 无 | 无 | 无认证 |

### require_role 实现

```python
def require_role(min_role: str,
                  scope: str = "brand",  # "system" / "org" / "brand"
                  brand_router_required: bool = True) -> Callable:
    async def checker(request: Request, ctx: AuthContext = Depends(get_auth_context)) -> None:
        if ctx.is_super_admin:
            return  # super_admin 绕过所有角色检查

        # 提取目标（仅 BRAND/ORG 需要）
        target_brand = None
        target_org = None
        if scope == "brand":
            target_brand = _extract_target_brand(request)
        elif scope == "org":
            target_org = request.path_params.get("org_id")
            if target_org:
                try: target_org = uuid.UUID(str(target_org))
                except ValueError: target_org = None

        if ctx.auth_type == "api_key":
            # API Key: role_code 是固定单值，scope 决定检查方式
            if scope == "system":
                raise HTTPException(403, "API Key 无法访问系统级接口")
            if scope == "brand" and brand_router_required and target_brand is None:
                raise HTTPException(403, "fail-closed: 缺少目标品牌")
            if role_rank(ctx.role_code) < role_rank(min_role):
                raise HTTPException(403, f"角色不足：需要 {min_role}")
            return

        # JWT: per-brand / per-org
        resolved = ResolvedUser(ctx.user_id)
        resolved.load()

        if scope == "system":
            # 系统级路由（require_role("super_admin")）
            raise HTTPException(403, "系统级接口需要 super_admin")

        elif scope == "brand":
            if target_brand is None and brand_router_required:
                raise HTTPException(403, "fail-closed: 缺少目标品牌")
            brand_role = resolved.brand_role(target_brand) if target_brand else None
            if brand_role is None or role_rank(brand_role) < role_rank(min_role):
                raise HTTPException(403, f"品牌角色不足")

        elif scope == "org":
            if target_org is None:
                raise HTTPException(403, "fail-closed: 缺少目标组织")
            org_role = resolved.org_roles.get(target_org)
            if org_role is None or role_rank(org_role) < role_rank(min_role):
                raise HTTPException(403, f"组织角色不足")
    return checker
```

---

## 四、API Key 请求阶段安全结论重新校准

### 请求阶段 5 维度

| 维度 | 状态 | 说明 | 证据 |
|---|---|---|---|
| **1. 显式品牌范围限制** | ✅ 安全 | BrandAccessMiddleware 严格用 ctx.brand_ids 检查 | api_key_service.py L113~118 |
| **2. 权限交集** | ✅ 安全 | permission_codes ∩ role_perms（不是并集）| api_key_service.py L121~125 |
| **3. 固定角色** | ⚠️ **单值但可多品牌业务含义不同** | role_code 是固定单值（brand_manager），但**品牌 A 的 brand_manager 有 brand.edit 权限，品牌 B 的 brand_manager 可能因业务配置没有** | 取决于 RolePermission 是否按品牌差异化（当前模型 RolePermission 全局）|
| **4. 目标品牌校验** | ✅ 安全 | require_permission 修复后用品牌级角色权限（JWT）；API Key 直接用交集结果 | 修复后 |
| **5. 创建阶段创建者授权** | ❌ **V-1~V-4 漏洞** | restricted 类型无 org/品牌/角色/权限交集校验 | api_keys.py L87~131 |

### 关键修正

Phase 2.3 笼统宣称"API Key 不存在跨品牌风险" → **不准确**：
- **请求阶段**：API Key ✅ 安全（严格 scoped_brand_ids + 交集）
- **创建阶段**：API Key ❌ **V-1~V-4 漏洞**（restricted 类型缺失逐品牌校验）
- **固定角色多品牌业务含义**：取决于 RolePermission 是否全局统一（当前模型是全局统一）→ 如果未来按品牌差异化，固定 role_code 不再足够

---

## 五、Business Decision Register 重新分类

### 强制安全不变量（移出 BUSINESS_DECISION_REQUIRED）

| 不变量 | 说明 | 执行 |
|---|---|---|
| **API Key 不得超过创建者在目标品牌的权限** | 逐品牌 creator 校验（SF-1~SF-5）| **强制执行，不交由业务决策** |
| **organization_all 在 RBAC-D1 未决前 fail-closed** | 未确认 org_admin 继承规则时禁止创建 | **强制执行** |
| **JWT per-brand 权限检查** | require_permission + require_role 双通道 | **强制执行** |

### 保留为业务决策（业务/架构选择）

| 编号 | 问题 | 状态 |
|---|---|---|
| **RBAC-D1** | org_admin 是否天然继承组织下全部品牌权限？| **UNKNOWN（核心）** |
| **RBAC-D2** | TeamMember 角色是否自动传递到 team 下全部品牌？| **UNKNOWN** |
| **RBAC-D3** | 同一品牌 UBP vs TeamMember 冲突时角色优先级？| **UNKNOWN** |
| **RBAC-D4** | Team 是否允许跨组织？| **UNKNOWN** |
| **RBAC-D5** | 多组织用户默认 org 选择规则？| **UNKNOWN** |
| **RBAC-D6** | api_key.manage 权限作用域？| **UNKNOWN（核心）** |
| **RBAC-D7** | 权限码三层最终分类？| **UNKNOWN（核心）** |
| **RBAC-D8** | 无 brand_id 品牌级请求 fail-closed？| **UNKNOWN（核心）** |
| **APIKEY-D1** | 创建者降级后 Key 权限是否跟随？| **UNKNOWN** |
| **APIKEY-D2** | 是否允许 role_code=super_admin 的 System API Key？| **UNKNOWN** |
| **APIKEY-D4** | 空白 permission_codes 语义？| **UNKNOWN（语义）** |
| **APIKEY-D7 (重定义)** | 是否允许独立的"委托授权"机制（需额外审计记录）？| **UNKNOWN（原"是否执行强制校验"→ 已强制执行，此项改为委托机制）** |
| **APIKEY-D9** | organization_all Key 无 brand_id 请求？| **UNKNOWN** |
| **APIKEY-D10** | 创建者删除后 Key 行为？| **UNKNOWN** |

---

## 六、路由覆盖率重新声明

| 项 | Phase 2.3 声明 | v4→v5 修正 |
|---|---|---|
| 覆盖 95 条路由 | PARTIAL=False | **PARTIAL=True**（无 include_router 注册表自动化统计）|
| 0 条未分类 | PARTIAL=False | **PARTIAL=True** |
| 统计方法 | 人工估计 | **人工估计，声明 PARTIAL** |

---

**状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED / NOT_READY_FOR_IMPLEMENTATION
**强制安全修复**：SF-1 JWT per-brand require_permission/require_role + SF-2~SF-5 create_key 逐品牌校验（都不依赖业务决策）
**核心未决**：RBAC-D1（organization_all 继承）+ RBAC-D6 + RBAC-D7 + RBAC-D8
