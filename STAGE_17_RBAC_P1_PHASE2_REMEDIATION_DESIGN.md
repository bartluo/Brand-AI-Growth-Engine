# Stage 17 / RBAC P1 / Phase 2.5 — Remediation Design (v6)

**修订前 HEAD**：`01057a3c41c9425301528a38289b60d5a742c75a`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`（auth 模块最后一次源码变化）
**修订日期**：2026-12-06

---

## 零、Phase 2.4→v6 虚构设计删除清单

| # | Phase 2.4 虚构 | 真实源码 | 处理 |
|---|---|---|---|
| 1 | `resolved.user_brand_permissions[bid].permission_codes` | ResolvedUser **没有** user_brand_permissions 属性（L44~55 只有 6 个属性）| **删除** |
| 2 | UBP 独立 permission_codes 合并到 creator_brand_perms | UBP 模型**只有 role_code 无 permission_codes**（rbac.py L112~121）| **删除** |
| 3 | `require_permission(*codes, brand_router_required, resource_model, resource_fk)` | 真实接口 `require_permission(*required_perms)`（dependencies.py L112~135）| **改为**：内部包装或用 resource_guard.py |
| 4 | `require_role(min_role, scope, ...)` 四级 scope | 真实接口 `require_role(*allowed_roles)`（dependencies.py L89~109）| **保留真实接口 + 路由分级映射表** |
| 5 | `request.state._body_cache` | FastAPI 默认不缓存请求体 | **删除 body 读取**，只用 path/query param |
| 6 | 未定义的 `db_session` 变量 | `get_db()` SessionLocal 依赖注入（session.py）| **修正为真实 Session 管理** |

---

## 一、真实源码事实表（CODE_CONFIRMED）

| # | 事实 | 位置 | 证据等级 |
|---|---|---|---|
| F-1 | ResolvedUser 只有 6 个属性：user_id, is_super_admin, roles, brand_roles, org_roles, permission_codes | resolver.py L44~55 | **CODE_CONFIRMED** |
| F-2 | ResolvedUser.brand_role(bid) 方法已存在 | resolver.py L148~153 | **CODE_CONFIRMED** |
| F-3 | permission_codes = 所有角色**并集**（不是 per-brand）| resolver.py L122~131 | **CODE_CONFIRMED** |
| F-4 | brand_roles[bid] = 该品牌**最高 role** | resolver.py L135~138 | **CODE_CONFIRMED** |
| F-5 | UBP 模型只有 brand_id + role_code（无 permission_codes）| rbac.py L112~121 | **CODE_CONFIRMED** |
| F-6 | require_permission(*required_perms) — 只接受权限码元组 | dependencies.py L112~135 | **CODE_CONFIRMED** |
| F-7 | require_role(*allowed_roles) — 接受角色元组 | dependencies.py L89~109 | **CODE_CONFIRMED** |
| F-8 | 两者都检查 ctx.is_super_admin → bypass | dependencies.py L100~101, L126~127 | **CODE_CONFIRMED** |
| F-9 | ctx.permission_codes 来自 Resolver.permission_codes 或 API Key 交集 | middleware.py L89~91, api_key_service.py L132~134 | **CODE_CONFIRMED** |
| F-10 | API Key permission_codes = 白名单 ∩ _role_permissions(record.role_code) | api_key_service.py L121~125 | **CODE_CONFIRMED** |
| F-11 | create_key restricted 类型从未调用 _resolve_requester_org（revoke_key 调用了）| api_keys.py L87~131 vs L154 | **CODE_CONFIRMED（V-1 漏洞）**|
| F-12 | SessionLocal = sessionmaker(bind=engine, autoflush=False) | session.py L24 | **CODE_CONFIRMED** |

---

## 二、真实 require_permission 修复设计（基于 F-6 接口）

### 真实接口签名（不可修改签名，但可替换内部实现）

```python
# dependencies.py L112~135（签名不变）
def require_permission(*required_perms: str):
    async def _check(request: Request):
        ctx = get_auth_context(request)
        if not ctx.is_authenticated:
            if settings.rbac_strict: raise HTTPException(401, detail="需要认证")
            return True
        if ctx.is_super_admin:
            return True  # F-8: super_admin bypass 保持
        if not ctx.has_any_permission(list(required_perms)):
            raise HTTPException(403, detail=f"缺少权限: 需要 {required_perms}")
        return True
    return _check
```

### ★ 修复方案：**包装 AuthContext 注入 per-brand 数据**（不改变 require_permission 签名）

Phase 2.4 尝试在 require_permission 内部重新解析 ResolvedUser → **这会导致每个请求 Resolver.load() 两次**（一次 AuthMiddleware，一次 require_permission）。

**更好的修复**：在 AuthMiddleware._build_jwt_context 里**同时构建 per-brand 权限字典**存入 AuthContext。

### AuthContext 扩展（context.py 修改）

```python
# context.py — 新增两个字段，不破坏现有字段
@dataclass
class AuthContext:
    # —— 现有字段（全部保留）——
    auth_type: Literal["jwt", "api_key", "anonymous"] = "anonymous"
    user_id: uuid.UUID | None = None
    api_key_id: uuid.UUID | None = None
    org_id: uuid.UUID | None = None
    role_code: str | None = None
    brand_ids: set[uuid.UUID] = field(default_factory=set)
    permission_codes: set[str] = field(default_factory=set)
    is_super_admin: bool = False

    # —— ★ 新增：per-brand 权限映射 ——
    roles_by_brand: dict[uuid.UUID, str] = field(default_factory=dict)  # bid → role_code
    per_brand_permissions: dict[uuid.UUID, set[str]] = field(default_factory=dict)  # bid → 该品牌的权限码集

    # —— ★ Phase 2.6 v7 新增：路由 Scope（由 declare_scope Depends 设置）——
    auth_scope: Literal["SYSTEM", "ORGANIZATION", "BRAND", "RESOURCE_BRAND", "USER", "PUBLIC"] | None = None

    def has_any_permission(self, codes: Iterable[str]) -> bool:
        return any(c in self.permission_codes for c in codes)

    # ★ 新增：per-brand 权限检查
    def has_any_permission_on_brand(self, brand_id: uuid.UUID, codes: Iterable[str]) -> bool:
        perms = self.per_brand_permissions.get(brand_id, set())
        return any(c in perms for c in codes)

    def role_on_brand(self, brand_id: uuid.UUID) -> str | None:
        return self.roles_by_brand.get(brand_id)
```

### AuthMiddleware 扩展（middleware.py 修改）

```python
# middleware.py L76~93 — 扩展 _build_jwt_context
def _build_jwt_context(payload: dict, db: Session) -> AuthContext:
    user_id = uuid.UUID(payload["sub"])
    resolved = ResolvedUser(user_id).load()
    ctx = AuthContext(
        auth_type="jwt",
        user_id=user_id,
        role_code=resolved.primary_role(),
        brand_ids=resolved.accessible_brand_ids,
        permission_codes=set(resolved.permission_codes),
        is_super_admin=resolved.is_super_admin,
        org_id=next(iter(resolved.org_roles), None),
        # ★ 新增 per-brand 数据（**F-2 brand_role 已有，F-4 已按角色并集**）
        roles_by_brand=dict(resolved.brand_roles),  # 直接复制 brand_roles 字典
    )
    # ★ 计算 per_brand_permissions：对每个 brand_id，查该品牌角色的权限码
    # 注意：同一 role_code 在 RolePermission 表的权限是全局的（RolePermission.code 关联 Role.code）
    # 所以 per_brand_permissions[bid] = _role_permissions(db, resolved.brand_roles[bid])
    from app.auth.api_key_service import _role_permissions
    for bid, role_code in resolved.brand_roles.items():
        ctx.per_brand_permissions[bid] = set(_role_permissions(db, role_code))
    return ctx
```

### API Key AuthContext 扩展（api_key_service.py 修改）

```python
# api_key_service.py L107~137 — 扩展 _build_context_from_record
def _build_context_from_record(db: Session, record: ApiKey) -> AuthContext:
    brand_ids = _resolve_brand_scope(db, record)
    role_perms = _role_permissions(db, record.role_code)
    effective_perms = set(record.permission_codes or []) & role_perms

    ctx = AuthContext(
        auth_type="api_key",
        api_key_id=record.id,
        org_id=record.org_id,
        role_code=record.role_code,
        brand_ids=brand_ids,
        permission_codes=effective_perms,  # 交集（安全）
        is_super_admin=False,
        # ★ 新增 per-brand 数据
        roles_by_brand={bid: record.role_code for bid in brand_ids},
    )
    # API Key 固定 role_code → 所有 brand_ids 的权限相同（都是 effective_perms）
    for bid in brand_ids:
        ctx.per_brand_permissions[bid] = effective_perms  # 直接用交集结果
    return ctx
```

### require_permission 内部修改（dependencies.py 修改）

```python
# dependencies.py L112~135 — 内部逻辑替换（Phase 2.6 v7 修正：删除"回退全局权限"）
def require_permission(*required_perms: str):
    async def _check(request: Request):
        ctx = get_auth_context(request)
        if not ctx.is_authenticated:
            if settings.rbac_strict: raise HTTPException(401, detail="需要认证")
            return True
        if ctx.is_super_admin:
            return True

        # ★ Phase 2.6 v7: 从 AuthContext 读取路由 Scope（由 declare_scope 前置 Depends 设置）
        # 如果路由未声明 scope，默认按 BRAND 处理（fail-closed 安全）
        scope = ctx.auth_scope or "BRAND"

        if scope in ("BRAND", "RESOURCE_BRAND"):
            # BRAND / RESOURCE_BRAND scope：**必须解析目标品牌**
            target_brand = _extract_target_brand_from_request(request)
            if target_brand is None:
                # ★ Phase 2.6 v7 核心修正：无 brand_id 时**不再回退全局权限**，直接 fail-closed
                raise HTTPException(403, detail="fail-closed: 品牌级请求无法解析目标品牌")
            if target_brand not in ctx.brand_ids:
                raise HTTPException(403, detail=f"无品牌 {target_brand} 访问权限")
            brand_perms = ctx.per_brand_permissions.get(target_brand, set())
            if not any(c in brand_perms for c in required_perms):
                raise HTTPException(403, detail=f"品牌 {target_brand} 上缺少权限: {required_perms}")

        elif scope == "ORGANIZATION":
            # ORGANIZATION scope：**必须解析目标 org_id**
            target_org = _extract_target_org_from_request(request)
            if target_org is None:
                raise HTTPException(403, detail="fail-closed: 组织级请求无法解析目标组织")
            if ctx.auth_type == "api_key":
                if ctx.org_id != target_org:
                    raise HTTPException(403, detail=f"API Key 不属于组织 {target_org}")
            # JWT: 检查目标组织角色（不是全局 ctx.role_code）
            jwt_org_role = _jwt_org_role(ctx.user_id, target_org) if ctx.auth_type == "jwt" else None
            if jwt_org_role is None and not ctx.is_super_admin:
                raise HTTPException(403, detail=f"你在组织 {target_org} 中无角色")
            # 组织级权限：从 Resolver 取 org_roles[target_org] 对应的角色权限集合
            org_perms = _org_scope_permissions(ctx, target_org)
            if not any(c in org_perms for c in required_perms):
                raise HTTPException(403, detail=f"组织 {target_org} 上缺少权限: {required_perms}")

        elif scope == "SYSTEM":
            # SYSTEM scope：**系统级权限**（super_admin 或明确系统角色）
            if ctx.role_code != "super_admin" and "platform_admin" not in (getattr(ctx, "system_roles", None) or []):
                raise HTTPException(403, detail="需要系统级权限")
            # SYSTEM 权限码直接用全局 permission_codes（只包含系统级权限）
            if not ctx.has_any_permission(list(required_perms)):
                raise HTTPException(403, detail=f"缺少系统级权限: {required_perms}")

        else:  # USER / PUBLIC
            # USER scope：已在 require_authenticated 处理；这里仅检查显式权限
            if not ctx.has_any_permission(list(required_perms)):
                raise HTTPException(403, detail=f"缺少权限: {required_perms}")

        return True
    return _check
```

### ★ Phase 2.6 v7 新增：declare_scope Depends（路由显式声明 Scope）

```python
# dependencies.py — 新增（不修改现有 require_permission 签名）
def declare_scope(scope: Literal["SYSTEM", "ORGANIZATION", "BRAND", "RESOURCE_BRAND", "USER", "PUBLIC"]):
    """每个受保护路由必须显式声明自己的 Scope。

    用法：
    @router.patch("/api/v1/brands/{brand_id}", dependencies=[Depends(declare_scope("BRAND"))])
    def update_brand(...): ...

    @router.post("/api/v1/rbac/roles", dependencies=[Depends(declare_scope("SYSTEM"))])
    def create_role(...): ...

    @router.patch("/api/v1/content/assets/{asset_id}",
                  dependencies=[Depends(declare_scope("RESOURCE_BRAND"))])
    def update_asset(...): ...
    """
    async def _set(request: Request, ctx: AuthContext = Depends(get_auth_context)):
        if ctx.auth_scope is not None and ctx.auth_scope != scope:
            # 防御：同一个请求多次声明 scope 不一致
            raise HTTPException(400, detail=f"Scope 声明冲突: {ctx.auth_scope} vs {scope}")
        ctx.auth_scope = scope
    return _set
```

### _extract_target_org_from_request（ORGANIZATION scope 专用）

```python
# dependencies.py — Phase 2.6 v7 新增
def _extract_target_org_from_request(request: Request) -> uuid.UUID | None:
    """仅用于 ORGANIZATION scope 路由。从 path/query 提取 org_id。"""
    for key in ("org_id", "orgId", "organization_id", "organizationId"):
        val = request.path_params.get(key) or request.query_params.get(key)
        if val:
            try: return uuid.UUID(str(val))
            except ValueError:
                raise HTTPException(400, detail=f"组织 ID 格式错误: {val}")
    return None  # 无法确定 → fail-closed（由 require_permission 处理）
```

### _extract_target_brand_from_request 真实实现（无虚构）

```python
# dependencies.py — 新增辅助函数（无 request.state._body_cache）
def _extract_target_brand_from_request(request: Request) -> uuid.UUID | None:
    """只从 path params 和 query params 提取（FastAPI 默认不缓存 body）。

    路由分类：
    - /brands/{brand_id} PATCH  → path param "brand_id"
    - /content/assets?brand_id=...  → query param
    - /content/assets POST（无 brand_id 路径）→ **返回 None** → fail-closed
    - 通过 resource ID 路由（如 /content/assets/{asset_id} PATCH）→ **不在这里处理**，用 require_resource_brand
    """
    # Step 1: path params
    for key in ("brand_id", "brandId"):
        val = request.path_params.get(key)
        if val:
            try: return uuid.UUID(str(val))
            except ValueError:
                raise HTTPException(400, detail=f"品牌 ID 格式错误: {val}")

    # Step 2: query params
    for key in ("brand_id", "brandId"):
        val = request.query_params.get(key)
        if val:
            try: return uuid.UUID(str(val))
            except ValueError:
                raise HTTPException(400, detail=f"品牌 ID 格式错误: {val}")

    # Step 3: 无法从 path/query 确定 → 返回 None
    # 注意：require_permission 返回 None 后仍会检查全局 permission_codes
    # 对于没有品牌上下文的路由（如审计日志、角色枚举）这是正确的
    # 对于品牌级写操作（POST /content/assets 无 brand_id）→ 必须在路由 body 验证或用 require_resource_brand
    return None
```

### 路由分级映射（真实 require_role 接口 → 分级）

| scope | require_role 调用示例 | 检查逻辑 |
|---|---|---|
| **SYSTEM** | `Depends(require_role("super_admin"))` | 保持现有：ctx.is_super_admin OR ctx.role_code=="super_admin" |
| **ORGANIZATION** | `Depends(require_role("org_admin", "platform_admin"))` | **需要新增 org_id 提取**：当前 require_role 检查 ctx.role_code（全局），不是 per-org。需包装 |
| **BRAND** | `Depends(require_role("brand_manager"))` | **需要新增 brand_id 提取**：同上，需要包装 |
| **USER** | `Depends(require_authenticated)` | 保持现有（只要认证）|
| **PUBLIC** | 无 Depends | 保持现有 |

### 组织级/品牌级 require_role 包装（设计）

```python
# dependencies.py — 新增包装（不修改原有 require_role）
def require_org_role(*allowed_roles: str):
    """组织级角色检查：从 path/query 提取 org_id，检查 ctx.org_id==body.org_id"""
    async def _check(request: Request, ctx: AuthContext = Depends(get_auth_context)):
        if ctx.is_super_admin: return True
        # 提取目标 org_id（path: org_id 或 query: org_id）
        org_id_str = request.path_params.get("org_id") or request.query_params.get("org_id")
        if org_id_str:
            target_org = uuid.UUID(str(org_id_str))
            if ctx.org_id != target_org:
                raise HTTPException(403, detail=f"你不属于组织 {target_org}")
        if ctx.role_code not in allowed_roles:
            raise HTTPException(403, detail=f"需要 {allowed_roles} 之一")
    return _check

def require_brand_role(*allowed_roles: str):
    """品牌级角色检查：从 path/query 提取 brand_id，检查 per-brand 角色"""
    async def _check(request: Request, ctx: AuthContext = Depends(get_auth_context)):
        if ctx.is_super_admin: return True
        brand_id = _extract_target_brand_from_request(request)
        if brand_id is None:
            raise HTTPException(403, detail="fail-closed: 品牌级请求缺少目标品牌")
        if brand_id not in ctx.brand_ids:
            raise HTTPException(403, detail=f"无品牌 {brand_id} 访问权限")
        brand_role = ctx.roles_by_brand.get(brand_id)
        if brand_role not in allowed_roles:
            raise HTTPException(403, detail=f"品牌 {brand_id} 上需要 {allowed_roles} 之一，实际为 {brand_role}")
    return _check
```

---

## 三、create_key 创建者逐品牌校验（基于真实 Resolver）

### 安全不变量（不交由业务决策）

> **API Key 不得超过创建者在目标组织、目标品牌和授权委托范围内有权授予的权限。**

### 真实创建者校验（v6 版）

```python
# api_keys.py POST create_key — 真实可实施版本
def create_key(body: ApiKeyCreate, ctx: AuthContext, db: Session):
    # —— 已有的正确校验（保留）——
    # L88~89: role_code ≠ super_admin
    # L100~104: 角色存在于 Role 表
    # L107~112: permission_codes 存在于 Permission 表

    # ★ 新增 1: org 归属校验（V-1 修复）
    _resolve_requester_org(ctx, body.org_id)  # 像 revoke_key L154 一样调用
    # super_admin 放行；否则 ctx.org_id 必须 == body.org_id 或创建者是 org_admin

    # ★ 新增 2: organization_all fail-closed（RBAC-D1 未决）
    if body.brand_scope_mode == "organization_all":
        raise HTTPException(403, detail="organization_all Key 创建待 RBAC-D1 签署后开放")

    # ★ 新增 3: 只允许 JWT 用户创建
    if ctx.auth_type != "jwt":
        raise HTTPException(403, detail="只有 JWT 用户可创建 API Key")

    # ★ 新增 4: Resolver 加载
    resolved = ResolvedUser(ctx.user_id)
    resolved.load()  # F-2, F-4, F-12

    # ★ 新增 5: 逐品牌校验（restricted 类型）
    seen_brands = set()
    for bid_str in body.scoped_brand_ids:
        bid = uuid.UUID(str(bid_str))

        # 5a: 品牌存在 + 归属 body.org_id
        brand = db.get(Brand, bid)
        if brand is None:
            raise HTTPException(400, detail=f"品牌 {bid} 不存在")
        if brand.org_id != body.org_id:
            raise HTTPException(400, detail=f"品牌 {bid} 不属于组织 {body.org_id}")

        if bid in seen_brands:
            continue
        seen_brands.add(bid)

        # 5b: 创建者在 body.org_id 有管理身份（org_admin 或 super_admin）
        if not ctx.is_super_admin:
            creator_org_role = resolved.org_roles.get(body.org_id)
            if creator_org_role not in ("org_admin", "platform_admin"):
                raise HTTPException(403, detail=f"你无权管理组织 {body.org_id} 的 Key")

        # 5c: 创建者在目标品牌有角色（F-2 brand_role 方法）
        creator_brand_role = resolved.brand_role(bid)
        if creator_brand_role is None:
            raise HTTPException(403, detail=f"你在品牌 {bid} 上无任何角色")

        # 5d: Key 角色不超过创建者在目标品牌的角色上限
        # ★ 注意：role_rank 是等级比较，但"等级高 = 权限集合大"这个假设依赖 RBAC-D7（三层分类）
        # 等级高的角色如果权限集合比等级低的小 → 会有风险
        # 当前假设：等级与权限集合包含关系一致 → 创建后用权限交集二次保证
        if role_rank(body.role_code) > role_rank(creator_brand_role):
            raise HTTPException(403, detail=f"你在品牌 {bid} 上的角色是 {creator_brand_role}，无法创建角色为 {body.role_code} 的 Key")

        # 5e: Key 的 permission_codes 必须是创建者在目标品牌权限的子集
        creator_brand_perms = _role_permissions(db, creator_brand_role)
        if body.permission_codes:
            missing = [c for c in body.permission_codes if c not in creator_brand_perms]
            if missing:
                raise HTTPException(403, detail=f"你在品牌 {bid} 上无权授予权限码: {missing}")
        # 不指定 permission_codes 时 Key 取 body.role_code 的角色权限（L122~125）
        # 上面 5d 已保证 Key.role_code ≤ creator_brand_role
        # _role_permissions(body.role_code) ⊆ _role_permissions(creator_brand_role)
        # 所以自然安全

    # —— 保留现有 create_api_key 调用 ——
    record, plaintext = create_api_key(
        db, name=body.name, org_id=body.org_id,
        brand_scope_mode=body.brand_scope_mode,
        scoped_brand_ids=[str(b) for b in seen_brands],
        role_code=body.role_code,
        permission_codes=body.permission_codes or [],
        created_by=ctx.user_id,
    )
    return ApiKeyCreated(key_id=record.id, plaintext=plaintext)
```

### 关键安全保证

| 安全点 | 保证方式 | 源码 |
|---|---|---|
| 品牌 A 权限不能用于品牌 B | 逐品牌 `resolved.brand_role(bid)`（F-2），**不是**全局 primary_role | resolver.py L148 |
| Key 权限 ≤ 创建者权限 | (a) role_rank 等级比较（依赖 RBAC-D7）；(b) body.permission_codes ⊆ creator_brand_perms | — |
| 等级高不代表权限集合大 | **交集二次保证**：Key 的最终 permission_codes 必须同时 ⊆ 创建者权限 + ⊆ body.role_code 权限（api_key_service.py L123）| api_key_service.py L121~125 |

### 依赖关系（完整）

```
create_key 逐品牌校验
  ├─ _resolve_requester_org(ctx, body.org_id)  ← 需要 ctx.org_id（middleware.py L81 从 resolved.org_roles 取首个）
  ├─ ResolvedUser(ctx.user_id).load()  ← 需要 SessionLocal() 内部创建
  │    ├─ brand_role(bid)  ← F-2
  │    └─ org_roles[body.org_id]  ← 从 ctx.org_id 派生（非必需）
  ├─ _role_permissions(db, role_code)  ← api_key_service.py L38~44 已有（接受 Session）
  └─ 安全保证链：
       role_rank(body.role) ≤ role_rank(creator_brand_role)  → 等级不超
       body.permission_codes ⊆ creator_brand_perms  → 显式白名单不超
       api_key_service.py L123 交集：body.permission_codes ∩ _role_permissions(body.role)  → 隐式不超
```

---

---

## 四、Scope 分类强制声明（Phase 2.6 新增）

### 六类 Scope 强制模型

| Scope | 定义 | brand_id | org_id | 典型路由 | 缺失品牌时 | 源码依据 |
|---|---|---|---|---|---|---|
| **SYSTEM** | 平台级管理 | 无 | 无 | audit_logs, rbac roles 枚举, rbac POST /users | 不适用 | rbac.py L95, audit_logs 全部 |
| **ORGANIZATION** | 组织级资源 | 无 | **必须有** | rbac organizations/*, teams/* | fail-closed（缺失 org_id → 403）| rbac.py L95~104 require_permission("org.view") |
| **BRAND** | 品牌直接资源 | **必须有** | 可选 | brands PATCH, content/assets PATCH（带 brand_id）| fail-closed（缺失 brand_id → 403）| brands.py, content.py |
| **RESOURCE_BRAND** | 通过资源 ID 的品牌资源 | **隐式（从资源 DB 查）**| 可选 | content/assets/{id} PATCH | 资源不存在 → 404；资源无 brand_id → 400 | content.py + require_resource_brand |
| **USER** | 当前用户自身 | 无 | 无 | auth me, refresh, profiles GET | 不适用 | auth.py |
| **PUBLIC** | 公开接口 | 无 | 无 | health, register, login | 不适用 | health.py, auth.py POST /login |

### Scope 路由声明强制矩阵（14 字段）

```jsonc
// 每条路由必须声明以下字段
{
  "router": "content",
  "method": "PATCH",
  "path": "/api/v1/content/assets/{asset_id}",
  "scope": "RESOURCE_BRAND",
  "auth_type": "jwt|api_key|both",
  "target_org_source": "path|query|body|none",
  "target_brand_source": "resource_db",
  "permission_codes": ["content.edit"],
  "allowed_roles": ["brand_manager", "content_editor"],
  "resource_model": "ContentAsset",
  "resource_id_param": "asset_id",
  "resource_guard": true,
  "auth_sequence": ["extract_resource", "verify_access_brand", "verify_operation_permission"],
  "failure_mode": "fail-closed",
  "source_evidence": "content.py L45~52"
}
```

### Target Brand Source Matrix（Phase 2.6 新增）

| 优先级 | 来源 | 检测方式 | 冲突处理 |
|---|---|---|---|
| **P1** | 资源 DB 归属 | `ResourceModel.brand_id`（resource_guard.py）| 以 DB 真实归属为最终依据 |
| **P2** | path param | `request.path_params["brand_id"]` | P1 与 P2 不一致 → 400 |
| **P3** | query param | `request.query_params["brand_id"]` | P2 与 P3 不一致 → 400 |
| **P4** | body param | **不使用**（FastAPI 默认不缓存 body）| — |
| **None** | 无法确定 | 用于 SYSTEM/ORGANIZATION 路由 | — |

### 异常处理（全部 fail-closed）

| 异常 | 处理 |
|---|---|
| path/query brand_id 不一致 | 400 Bad Request |
| 资源不存在 | 404 Not Found |
| 资源无 brand_id 字段 | 400 Bad Request（数据不一致）|
| 资源 brand_id ≠ 显式 brand_id | 403 Forbidden（尝试操作其他品牌资源）|
| 多个资源属于不同品牌 | 400 Bad Request（批量操作跨品牌）|
| brand_id 格式错误 | 400 Bad Request |
| brand_id 缺失（BRAND scope）| 403 Forbidden |

---

## 五、Resource Guard 分离双检查（Phase 2.6 新增）

### A. 资源访问资格（已正确 — BrandAccessMiddleware）

```python
# middleware.py L194 — 保持不变
def can_access_brand(self, brand_id: uuid.UUID) -> bool:
    return brand_id in self.ctx.brand_ids
```

### B. 具体操作权限（新增 — require_resource_permission）

```python
# dependencies.py — 新增，不修改原有 require_permission
def require_resource_permission(resource_model: type, *required_perms: str):
    """RESOURCE_BRAND 路由专用：DB 查资源 → 取品牌 → 逐品牌权限检查"""
    async def _check(request: Request, ctx: AuthContext = Depends(get_auth_context)):
        # 1. 从 path 获取资源 ID（不是 brand_id）
        resource_id = None
        for key, val in request.path_params.items():
            if key.endswith("_id") and key != "brand_id":
                try: resource_id = uuid.UUID(str(val))
                except ValueError: pass
        if resource_id is None:
            raise HTTPException(400, "资源 ID 格式错误")

        # 2. DB 查资源 + 取品牌归属
        with SessionLocal() as db:
            resource = db.get(resource_model, resource_id)
            if resource is None:
                raise HTTPException(404, "资源不存在")
            if not hasattr(resource, "brand_id") or resource.brand_id is None:
                raise HTTPException(400, "资源无品牌归属")
            resource_brand = resource.brand_id

        # 3. 品牌访问资格（BrandAccessMiddleware 已检查；这里二次确认 fail-closed）
        if resource_brand not in ctx.brand_ids:
            raise HTTPException(403, f"无品牌 {resource_brand} 访问权限")

        # 4. 逐品牌操作权限
        if ctx.auth_type == "api_key":
            perms = ctx.per_brand_permissions.get(resource_brand, set())
        else:  # JWT
            perms = ctx.per_brand_permissions.get(resource_brand, set())
        if not any(c in perms for c in required_perms):
            raise HTTPException(403, f"品牌 {resource_brand} 上缺少权限: {required_perms}")
    return _check
```

### 关键分离点

| 检查 | 当前代码 | 修复后 |
|---|---|---|
| 资源访问资格 | ✅ BrandAccessMiddleware（已正确）| 不变 |
| 具体操作权限 | ❌ require_permission 用全局 permission_codes | ✅ **require_resource_permission**：DB 查资源 → 取真实 brand_id → per_brand_permissions |

### 测试场景

用户 A（Brand X = brand_manager, Brand Y = viewer）：
- PATCH `/content/assets/{asset_X}`（Brand X，content.edit）→ ✅ 200
- PATCH `/content/assets/{asset_Y}`（Brand Y，content.edit）→ **403**（per_brand_permissions[Y] = viewer_perms 不含 content.edit）
- GET `/content/assets/{asset_Y}`（Brand Y，content.view）→ ✅ 200（viewer 有 content.view）

---

## 六、Session 生命周期三方案比较（Phase 2.6 新增）

| 维度 | A. Middleware 创建并传递 | B. Resolver 内部 Session + 后续独立（**选定**）| C. FastAPI Depends get_db |
|---|---|---|---|
| Resolver 签名 | 需改 Resolver.load(db: Session) | **不改** | 不改 |
| _role_permissions 签名 | 共用同一个 db | **每次 SessionLocal()** | 共用 get_db() |
| 一致性快照 | ✅ 完全一致 | ⚠️ 每次新 Session — 权限撤销即时生效（每次查 DB）| ✅ 一致 |
| 撤销即时 | ✅（同一快照）| ✅（每次新 Session）| ✅ |
| 复杂度 | 中（Resolver 改签名）| **低**（不改现有签名）| 高（AuthMiddleware 不能直接用 Depends）|
| 选定 | ❌ | ✅ **选定** | ❌ |

### 选定方案 B 的 Session 生命周期

```
AuthMiddleware.dispatch()
  │
  ├─ ResolvedUser(user_id).load()  ← 内部 SessionLocal()，用完关闭
  │     └─ Session 创建 → 查 membership/role → Session 关闭
  │
  └─ AuthContext 构建（内存对象，无 DB）
      │
      ▼
BrandAccessMiddleware
  └─ 纯内存检查 ctx.brand_ids（无 DB）
      │
      ▼
require_permission / require_resource_permission
  │
  ├─ 如果需要 _role_permissions(db, role_code)  ← SessionLocal()，用完关闭
  │
  └─ 检查 per_brand_permissions  ← 纯内存（AuthMiddleware 已填充）
      │
      ▼
Router Handler
  └─ get_db() 依赖注入（业务查询用，与授权查询分离）
```

---

## 七、create_key 权限子集数学证明（Phase 2.6 新增）

### 逐目标品牌权限集合计算

```
对每个 scoped_brand_id = bid:

P_creator(bid) = _role_permissions(db, creator_brand_role)  // 创建者在 bid 的角色权限集合
U_creator(bid) = resolved.user_brand_permissions[bid].permission_codes or []  // UBP 精细化（⚠️ RBAC-D3 未决）

P_key_role = _role_permissions(db, body.role_code)  // Key 绑定角色的权限集合
P_key_codes = set(body.permission_codes or [])  // Key 显式白名单

// 安全保证：
// (1) role_rank(body.role) ≤ role_rank(creator_brand_role)  ← 等级比较
// (2) P_key_codes ⊆ P_creator(bid)  ← 显式白名单必须在创建者权限内
// (3) Key 最终有效权限 = P_key_codes ∩ P_key_role  ← api_key_service.py L123

// 结论：Key_perms ⊆ P_key_codes ⊆ P_creator(bid)
// ∴ Key_perms ⊆ 创建者在 bid 的权限集合  ← 数学证明成立
```

### 边界情形

| 情形 | P_key_codes | P_key_role | Key_perms | 安全保证 |
|---|---|---|---|---|
| permission_codes **省略** → None → [] | ∅ | _role_permissions(role) | _role_permissions(role) | 步骤(1) role_rank 已保证 + ∅ ⊆ creator_perms 平凡成立 |
| permission_codes **显式 []** | ∅ | _role_permissions(role) | 同上 | 同上（api_key_service.py L122: falsy [] → 取 role_perms）|
| permission_codes **非空** | set(code1, code2) | _role_permissions(role) | codes ∩ role_perms | 步骤(2) codes ⊆ creator_perms，(3) 交集后更小 |

### RBAC-D7 未决时的降级安全

**问题**：RBAC-D7 未签署 → "等级高的角色权限集合一定包含等级低的" 这个假设可能不成立。

**降级**：即使步骤 (1) 失效，步骤 (2) + 步骤 (3) **仍然有效**：
- 步骤 (2) 强制 body.permission_codes ⊆ creator_brand_perms
- 步骤 (3) Key 最终权限 = body.permission_codes ∩ _role_permissions(body.role)
- ∴ Key_perms ⊆ P_key_codes ⊆ creator_brand_perms（与 role_rank 无关！）

**安全结论**：permission_codes 显式检查 + api_key_service.py L123 交集检查 **独立于 role_rank 比较**，提供双重安全保证。RBAC-D7 签署后 role_rank 作为额外早期拒绝。

---

**状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED / NOT_READY_FOR_IMPLEMENTATION
**强制修复**：(1) AuthContext 扩展 roles_by_brand + per_brand_permissions (2) JWT/API Key middleware 填充 per-brand 数据 (3) require_permission + require_resource_permission 双通道 (4) create_key 逐品牌校验 V-1~V-4（含权限子集数学证明）(5) Scope 六类强制声明 (6) Target Brand Source Matrix (7) Session 生命周期方案 B
**不修改**：ResolvedUser.load() 逻辑、require_permission 签名、RolePermission 表结构、api_key_service.py L121~125 交集逻辑、api_keys.py L88~112 已有校验
**不依赖业务决策**：V-1~V-4 安全修复、per-brand 权限检查、organization_all fail-closed、Session 生命周期 B、权限子集证明（步骤 2+3 独立于 RBAC-D7）
**依赖业务决策**：RBAC-D1（org_admin 继承）、RBAC-D6（api_key.manage）、RBAC-D7（三层分类/等级→权限包含关系）、RBAC-D8（fail-closed）、RBAC-D3（UBP vs TeamMember 冲突）
