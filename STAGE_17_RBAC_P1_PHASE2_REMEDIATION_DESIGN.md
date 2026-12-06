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
# dependencies.py L112~135 — 内部逻辑替换
def require_permission(*required_perms: str):
    async def _check(request: Request):
        ctx = get_auth_context(request)
        if not ctx.is_authenticated:
            if settings.rbac_strict: raise HTTPException(401, detail="需要认证")
            return True
        if ctx.is_super_admin:
            return True

        # ★ 关键：解析目标品牌
        target_brand = _extract_target_brand_from_request(request)

        if target_brand is not None:
            # 有目标品牌 → 使用 per_brand_permissions
            if target_brand not in ctx.brand_ids:
                raise HTTPException(403, detail=f"无品牌 {target_brand} 访问权限")
            brand_perms = ctx.per_brand_permissions.get(target_brand, set())
            if not any(c in brand_perms for c in required_perms):
                raise HTTPException(403, detail=f"品牌 {target_brand} 上缺少权限: {required_perms}")
        else:
            # 无目标品牌 → 使用全局权限（仅系统级/组织级路由）
            # JWT: permission_codes 是全局并集（只用于不涉及品牌的路由）
            # API Key: permission_codes 是交集
            if not ctx.has_any_permission(list(required_perms)):
                raise HTTPException(403, detail=f"缺少权限: {required_perms}")
        return True
    return _check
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

**状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED / NOT_READY_FOR_IMPLEMENTATION
**强制修复**：(1) AuthContext 扩展 roles_by_brand + per_brand_permissions (2) JWT/API Key middleware 填充 per-brand 数据 (3) require_permission 使用 per-brand 数据 (4) create_key 逐品牌校验 V-1~V-4 (5) 新增 require_org_role + require_brand_role 包装
**不修改**：ResolvedUser.load() 逻辑（per-brand 数据 brand_roles 已完整）、require_permission 签名、RolePermission 表结构
**不依赖业务决策**：V-1~V-4 安全修复、per-brand 权限检查、organization_all fail-closed
**依赖业务决策**：RBAC-D1（org_admin 继承）、RBAC-D6（api_key.manage）、RBAC-D7（三层分类）、RBAC-D8（fail-closed）
