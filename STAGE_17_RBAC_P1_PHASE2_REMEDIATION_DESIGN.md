# Stage 17 / RBAC P1 / Phase 2.2 — Remediation Design (v3)

**文档提交 HEAD**：当前待提交（本修订前 HEAD=2885896）
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`（所有 auth 模块最后一次有源码变化的提交）
**源码提交差异（3196152→2885896）**：**0 个 Python 文件变化**。Phase 2/2.1 提交的全是 Markdown 设计文档。所有 Phase 2.2 结论基于真实有效源码证据。

---

## 零、v2→v3 修订说明

| 问题 | v2 缺陷 | v3 修正 |
|---|---|---|
| **API Key 创建者权限校验缺失** | v2 只标记 UNKNOWN，没有定位**真实漏洞** | api_keys.py `create_key` L87~128 未调用 `_resolve_requester_org`（只有 revoke_key L154 调用）+ 无创建者在目标 org/brand/role 上的权限校验 → **CODE_PATH_CONFIRMED 漏洞** |
| **空白 permission_codes 语义** | v2 未深入 | `if record.permission_codes:` 空数组是 falsy → [] 和 None 行为相同 → **空数组取角色全部权限，不是无权限** |
| **方案二 ResolvedUser(ctx.user_id) 对 API Key 不适用** | v2 未意识到 API Key AuthContext.user_id=None | JWT 和 API Key 必须**分开进入 require_permission**：JWT→Resolver；API Key→ApiKey 记录 |

---

## 一、双通道授权架构（JWT vs API Key 严格分离）

### JWT 授权链

```
Request → AuthMiddleware.dispatch()
  │
  ├─ decode_token() → payload (sub=user_id, role_code, brand_ids, org_id)  jwt.py:28~38
  │
  └─ _build_jwt_context(payload)  middleware.py:76~93
       │
       └─ ResolvedUser(user_id).load()  resolver.py:57~133
            ├─ super_admin 早期返回全部权限 (L68~77)
            ├─ org_admin → 组织下所有 brand_ids 加入 (L79~95)
            ├─ TeamMember → 团队下所有 brand_ids + 角色 (L96~109)
            ├─ UserBrandPermission → 直接品牌 + 角色 (L110~118)
            ├─ ❌ permission_codes = UNION of ALL brand role permissions (L120~131)
            ├─ brand_roles[brand_id] = highest_role  ← 已有 per-brand 数据 (L51, L135~138)
            ├─ roles = {role_code} for ALL brands  ← 全局并集
            └─ org_roles = {org_role_code} for ALL orgs  ← 全局并集
       │
       └─ return AuthContext(  middleware.py:84~93
            auth_type="jwt",
            user_id=payload["sub"],  ← 有 user_id
            role_code=resolved.primary_role(),  ← 全局最高（resolver.py L164~177）
            brand_ids=resolved.accessible_brand_ids,  ← 所有 membership 并集
            permission_codes=resolved.permission_codes,  ← ❌ 全局并集
          )
  │
  ▼
BrandAccessMiddleware.dispatch()  middleware.py:156~225
  ├─ brand_id = _extract_from_path/query/body  L166~171
  └─ can_access_brand(brand_id) → brand_id in ctx.brand_ids  ← 只做 membership
  │
  ▼
require_permission(*codes)  dependencies.py:112~135
  └─ ctx.has_any_permission(codes)  ← 检查 ctx.permission_codes（全局并集）
  │
  ▼
Router handler
  └─ require_resource_brand(model, fk)  resource_guard.py:26~66
       └─ can_access_brand(resource.brand_id)  ← 只检查 membership
```

### API Key 授权链

```
Request → AuthMiddleware.dispatch()
  │
  └─ authenticate_db_key(api_key)  api_key_service.py:140~162
       ├─ digest = SHA-256(plaintext)  L144
       ├─ record = SELECT api_keys WHERE key_hash=digest  L146~148
       ├─ ❌ record is None → None → 401
       ├─ ❌ record.status != "active" → None → 401
       ├─ ❌ record.revoked_at IS NOT NULL → None → 401
       ├─ ❌ record.expires_at < now → None → 401
       │
       └─ _build_context_from_record(db, record)  api_key_service.py:107~137
            │
            ├─ brand_ids 品牌范围 (L113~118)
            │   ├─ organization_all → 组织内全部 brand SELECT Brand WHERE org_id=record.org_id
            │   └─ restricted → {UUID(b) for b in record.scoped_brand_ids}
            │       └─ 空数组 → **空 brand_ids 集**（无任何品牌访问）
            │
            ├─ permission_codes 权限交集 (L121~125)
            │   ├─ role_perms = _role_permissions(record.role_code) → SELECT RolePermission WHERE Role.code=role_code
            │   ├─ if record.permission_codes:  ← ⚠️ 空数组 [] 是 falsy！
            │   │    effective = record.permission_codes ∩ role_perms  ← 白名单交集
            │   └─ else:  ← None 和 [] 都走这里
            │        effective = role_perms  ← 取角色全部权限！
            │
            └─ return AuthContext(
                 auth_type="api_key",
                 user_id=None,  ← API Key 无用户身份 ★ 关键
                 api_key_id=record.id,
                 org_id=record.org_id,  ← 固定绑定组织
                 role_code=record.role_code,  ← 固定单值（不是 ResolvedUser 聚合）
                 brand_ids=brand_ids,  ← 严格受 scoped_brand_ids / organization_all 限制
                 permission_codes=effective,  ← 交集后的结果（比 JWT 安全）
                 is_super_admin=False,  ← 恒为 False（service 层强制拒绝）
               )
  │
  ▼
BrandAccessMiddleware.dispatch()  ← 和 JWT 共用但效果不同
  └─ ctx.brand_ids 来自 API Key 的严格作用域 → membership 检查自然更严格
  │
  ▼
require_permission(*codes)  ← 和 JWT 共用但效果不同
  └─ ctx.permission_codes = 交集结果（不是并集）
  │
  ▼
Router handler
  └─ require_resource_brand → 同样用 ctx.brand_ids（严格作用域）
```

### 双通道关键差异

| 维度 | JWT | API Key | 证据 |
|---|---|---|---|
| **user_id** | `payload["sub"]` | **None** | middleware.py:86 vs api_key_service.py:129 |
| **permission_codes 来源** | ResolvedUser 查库 → **全品牌并集** | ApiKey 记录 → **白名单 ∩ 角色权限** | resolver.py:120~131 vs api_key_service.py:121~125 |
| **brand_ids 来源** | ResolvedUser.accessible_brand_ids → 所有 membership 并集 | ApiKey.scoped_brand_ids 或 organization_all → **严格受限** | resolver.py:135~138 vs api_key_service.py:113~118 |
| **role_code 来源** | ResolvedUser.primary_role() → **全局最高** | ApiKey.role_code → **固定单值** | resolver.py:164~177 vs api_key_service.py:132 |
| **is_super_admin** | ResolvedUser 判断 | **恒为 False** | api_key_service.py:135 |
| **创建者权限校验** | JWT 是**身份认证**（登录时验证）| **api_keys.py POST 路由未校验创建者权限** | api_keys.py L87~128 无任何 created_by 权限检查 |
| **撤销即时** | ✅ 每次 Resolver 查库 | ✅ 每次查 api_keys.status/revoked_at/expires_at | middleware.py + api_key_service.py:149~158 |

---

## 二、推荐修复方案（v3 更新）

### 核心原则

**JWT 和 API Key 分开处理，不把 API Key 强行扩展成 ResolvedUser。**

### 方案：双路径 per-brand 权限检查

```
require_permission(*codes) 修改为：

  ctx = get_auth_context(request)
  brand_id = extract_brand_id_from_request(request)
  resource_brand_id = extract_resource_brand_id_from_request(request)
  
  target_brand = brand_id or resource_brand_id
  
  if ctx.auth_type == "api_key":
    # === API Key 路径 ===
    if not target_brand:
      if ctx.brand_scope_mode == "organization_all":
        # RBAC-D8 决策：organization_all 无品牌请求是否允许
        # 推荐：仅组织级权限允许，品牌级权限 fail-closed
        return _check_org_scope_permissions(ctx, codes)
      raise HTTPException(403, "fail-closed: API Key 请求缺少品牌上下文")
    
    # 1. 首先 BrandAccessMiddleware 已验证 target_brand in ctx.brand_ids
    # 2. 现在检查 per-brand 权限
    # API Key 的 permission_codes 已经是白名单∩角色权限交集
    # 所以直接检查即可（API Key 本身没有跨品牌聚合问题）
    if not ctx.has_any_permission(codes):
      raise HTTPException(403, "API Key 缺少该品牌的权限码")
  
  elif ctx.auth_type == "jwt":
    # === JWT 路径 ===
    if not target_brand:
      # RBAC-D8 决策：无 brand_id 的品牌级请求 → fail-closed（推荐）
      raise HTTPException(403, "fail-closed: 请求缺少品牌上下文")
    
    # JWT 的 ctx.permission_codes 是全局并集 → ★ 漏洞点
    # 修复：实时查 Resolver 对目标品牌的 per-brand 权限
    resolved = ResolvedUser(ctx.user_id)
    resolved.load()  # 每次请求（或缓存）
    role_on_target_brand = resolved.brand_roles.get(target_brand)
    if not role_on_target_brand:
      raise HTTPException(403, "你在目标品牌上无任何角色")
    per_brand_perms = _role_permissions(db, role_on_target_brand)
    if not any(c in per_brand_perms for c in codes):
      raise HTTPException(403, "你在目标品牌上无所需权限码")
  
  else:
    # static_env_key 等其他 auth_type
    raise HTTPException(403, "不支持的认证类型")
```

### 为什么这个方案对 JWT 正确

- JWT 的 ResolvedUser 已经有 `brand_roles[brand_id] = highest_role`（resolver.py L51, L135~138）
- 只需要用这个 role 去查 RolePermission.permission_code（api_key_service.py L38~44 已有 `_role_permissions` 可以复用）
- **不需要**修改 Resolver.load() 的聚合逻辑（那会引入更大风险）
- 只修改 `require_permission` 和 `require_role` 两个函数 + 增加 `Resolver.brand_role(brand_id)` 便捷方法

### 为什么这个方案对 API Key 正确

- API Key 的 permission_codes 已经是交集结果（比 JWT 严格）
- API Key 的 brand_ids 已经严格受限
- API Key **不需要** ResolvedUser（user_id=None）
- 只需要在无 brand_id 时正确 fail-closed

### 修复点清单

| 文件 | 函数/行号 | 修改内容 | JWT/API Key |
|---|---|---|---|
| `dependencies.py` L112~135 | `require_permission` | 增加 brand_id 提取 + 双通道分支 | **两者** |
| `dependencies.py` L89~109 | `require_role` | 同上，role 检查改为 per-brand | **两者** |
| `resolver.py` | 新增 `brand_role(brand_id)` 便捷方法 | 返回 brand_roles.get(brand_id) | JWT |
| `middleware.py` L156~225 | `BrandAccessMiddleware` | 可选：在 membership 检查后加 per-brand role 提示性日志 | 可选 |
| `api_keys.py` L87~128 | `create_key` | **增加创建者权限校验**（独立安全修复）| API Key 创建 |

---

## 三、独立安全修复（不属于 per-brand 隔离范畴但必须一并修）

### SF-1: api_keys.py POST create_key 缺少创建者权限校验

**源码位置**：`backend/app/routers/api_keys.py` L87~128

**CODE_PATH_CONFIRMED 漏洞**：

| 缺失校验 | 说明 | 风险 |
|---|---|---|
| 未调用 `_resolve_requester_org(ctx, body.org_id)` | 只有 revoke_key L154 调用，create_key **从未调用** | 任意 JWT 用户可在**任何组织**创建 API Key |
| 未校验创建者在 body.role_code 上的权限 | viewer 可创建 brand_manager Key | **提权** |
| 未校验创建者在 scoped_brand_ids 上的权限 | 可给自己无权限的品牌创建 Key | **越权** |

**修复建议**：

```python
def create_key(...):
    # 1. 调用 _resolve_requester_org（像 revoke_key 一样）
    _resolve_requester_org(ctx, body.org_id)
    
    # 2. 校验创建者在 body.role_code 上的权限
    if body.role_code != "viewer":  # viewer 是基线，任何人都能创建
        creator_perms = ResolvedUser(ctx.user_id).load().permission_codes
        # 需要创建者有 brand.manage_members 或 org.manage_users 权限
        if "brand.manage_members" not in creator_perms and "org.manage_users" not in creator_perms:
            raise HTTPException(403, "无权创建非 viewer 角色 API Key")
    
    # 3. 校验创建者在每个 scoped_brand_id 上的权限
    for bid in body.scoped_brand_ids:
        if bid not in ctx.brand_ids:
            raise HTTPException(403, f"无权为品牌 {bid} 创建 Key")
    
    # 4. 校验创建者的角色不比 Key 角色低
    creator_highest = ResolvedUser(ctx.user_id).primary_role()
    if role_rank(body.role_code) > role_rank(creator_highest):
        raise HTTPException(403, "API Key 角色不得高于创建者自身角色")
```

### SF-2: 空白 permission_codes 语义模糊

**源码位置**：`api_key_service.py` L95 + L122

```python
# L95: 创建时
permission_codes=list(permission_codes or [])  # None → [] （无法区分）

# L122: 上下文构建时
if record.permission_codes:          # [] 是 falsy！
    effective = record.permission_codes ∩ role_perms
else:
    effective = role_perms           # None 和 [] 都走这里 → 角色全部权限
```

**问题**：
- None 和 [] 在**存储后行为相同**（都取角色全部权限）
- 无法通过"省略 permission_codes 字段"获得更高权限（因为交集保护），但也无法区分"故意给全部角色权限" vs "忘记指定"

**建议**（业务决策 APIKEY-D4 需明确）：

| 选项 | None 语义 | [] 语义 | 兼容性 |
|---|---|---|---|
| A（当前） | 角色全部权限 | 角色全部权限 | 100% 兼容 |
| B | 角色全部权限 | **无权限**（空集）| 可能破坏现有 Key |
| C | **默认白名单（角色基础集）**| 空集=无权限 | 需迁移 |

**推荐 A（当前行为）但在文档中明确语义**。这不是安全漏洞，是业务语义模糊。

---

**状态**：DESIGN_REVIEW_COMPLETE
**修复方案**：双路径 per-brand 权限检查（JWT 实时查 Resolver brand_role / API Key 直接用交集结果）+ 独立安全修复 SF-1 创建者校验 + SF-2 语义澄清
**实施前置**：RBAC-D7 + RBAC-D6 + RBAC-D1 + APIKEY-D7 必须明确
