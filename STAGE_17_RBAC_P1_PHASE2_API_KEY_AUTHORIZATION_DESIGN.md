# Stage 17 / RBAC P1 / Phase 2 — API Key Authorization Design (v2)

**文档提交 HEAD**：`5dbe791872a40df06ad5bf112cfea7cae12a219c`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**本轮修订**：v1→v2（完整授权链 + CODE_CONFIRMED 证据等级 + JWT vs API Key 明确区分）

---

## 一、API Key 授权链（源码证据）

### 完整请求链（函数名 + 源码路径 + 行号）

```
HTTP Request → Header "X-API-Key: <plaintext>" OR query ?api_key=<plaintext>
 │
 ▼
┌─────────────────────────────────────────────────────────────────┐
│ AuthMiddleware.dispatch()                                       │
│ backend/app/auth/middleware.py L99~161                          │
│                                                                 │
│  api_key = header or query param   L109                         │
│  ctx = authenticate_db_key(api_key)                              │
│        or authenticate_static_env_key(api_key)  L132            │
│                                                                 │
│  ctx.auth_type = "api_key"                                      │
│  request.state.auth = ctx        L141                           │
│                                                                 │
│  current_user = dict:                                           │
│    {"user_id": None,                                            │
│     "role_code": ctx.role_code,                                 │
│     "brand_ids": [str(b) for b in ctx.brand_ids],               │
│     "org_id": str(ctx.org_id) if ctx.org_id else None,          │
│     "is_super_admin": False,                                    │
│     "api_key_id": ctx.api_key_id}                               │
└─────────────────────────────────────────────────────────────────┘
 │
 ▼
┌─────────────────────────────────────────────────────────────────┐
│ authenticate_db_key(plaintext)                                   │
│ backend/app/auth/api_key_service.py L140~162                    │
│                                                                 │
│  digest = SHA-256(plaintext)                              L144  │
│  record = SELECT * FROM api_keys                              │
│     WHERE key_hash = digest LIMIT 1                         L146  │
│                                                                 │
│  [1] record IS NULL → return None                           L149  │
│  [2] record.status != "active" → return None               L149  │
│  [3] record.revoked_at IS NOT NULL → return None            L149  │
│  [4] record.expires_at IS NOT NULL AND expires_at < now       │
│      → return None                                          L157  │
│                                                                 │
│  ctx = _build_context_from_record(db, record)               L159  │
│  record.last_used_at = now; commit                         L160~161│
│                                                                 │
│  return ctx                                                       │
└─────────────────────────────────────────────────────────────────┘
 │
 ▼
┌─────────────────────────────────────────────────────────────────┐
│ _build_context_from_record(db, record)  ★ API Key 核心安全逻辑  │
│ backend/app/auth/api_key_service.py L107~137                    │
│                                                                 │
│  [品牌作用域] L113~118                                           │
│    if brand_scope_mode == "organization_all":                   │
│      brand_ids = SELECT all Brand WHERE org_id = record.org_id │
│    else: (restricted)                                           │
│      brand_ids = record.scoped_brand_ids  (空数组 → 无品牌)     │
│                                                                 │
│  [权限交集] L121~125                                             │
│    role_perms = _role_permissions(db, record.role_code)          │
│    if record.permission_codes:                                  │
│      effective_perms = record.permission_codes ∩ role_perms     │
│    else:                                                        │
│      effective_perms = role_perms                                │
│                                                                 │
│  return AuthContext(                                            │
│    auth_type="api_key",                                         │
│    user_id=None,                                                │
│    api_key_id=record.id,                                        │
│    org_id=record.org_id,                                        │
│    role_code=record.role_code,                                  │
│    brand_ids=brand_ids,                                         │
│    permission_codes=effective_perms,                            │
│    is_super_admin=False,                                        │
│    is_static_env_key=False,                                     │
│  )                                                              │
└─────────────────────────────────────────────────────────────────┘
 │
 ▼
┌─────────────────────────────────────────────────────────────────┐
│ BrandAccessMiddleware.dispatch()                                 │
│ backend/app/auth/middleware.py L156~225                         │
│                                                                 │
│  brand_id = _extract_from_path/query/body  L166~171              │
│  if brand_id:                                                   │
│    can_access = ctx.can_access_brand(brand_id)                  │
│      = brand_id IN ctx.brand_ids  (严格匹配)                    │
│    if not can_access → raise 403                               │
└─────────────────────────────────────────────────────────────────┘
 │
 ▼
┌─────────────────────────────────────────────────────────────────┐
│ Router handler Depends chain                                     │
│                                                                 │
│  require_permission(*codes)  dependencies.py L112~135           │
│    → ctx.has_any_permission(codes)                              │
│    → codes ∩ ctx.permission_codes ≠ {} ?                        │
│    → API Key 的 ctx.permission_codes = 交集结果 ★               │
│                                                                 │
│  require_resource_brand(model, fk)  resource_guard.py L26~66    │
│    → load resource → check resource.brand_id in ctx.brand_ids  │
│    → membership only (not per-brand permission check)          │
└─────────────────────────────────────────────────────────────────┘
```

---

## 二、API Key vs JWT 安全边界对比（源码证据）

| 维度 | JWT 路径 | API Key 路径 | 证据 |
|---|---|---|---|
| **auth_type** | `"jwt"` | `"api_key"` | context.py L18~29 |
| **brand_ids 来源** | `ResolvedUser.accessible_brand_ids` = 所有 membership 品牌并集 | `ApiKey.scoped_brand_ids`（restricted）或组织全量（organization_all） | JWT: resolver.py L135~138; API Key: api_key_service.py L113~118 |
| **role_code 来源** | `ResolvedUser.primary_role()` = **全局最高角色** | `ApiKey.role_code` = **固定创建值** | JWT: resolver.py L164~177; API Key: api_key_service.py L132 |
| **permission_codes 来源** | Resolver 查库 → **所有 membership 角色权限码并集** | `ApiKey.permission_codes` 白名单 **∩** 角色实际权限 | JWT: resolver.py L120~131 (UNION); API Key: api_key_service.py L123 (INTERSECTION) |
| **is_super_admin** | Resolver 判断 | **恒为 False**（service 层强制 role_code≠super_admin）| API Key: api_key_service.py L68~69 |
| **权限撤销即时** | ✅ 每次请求 Resolver 查库 | ✅ revoked_at / status / expires_at 每次查询校验 | API Key: api_key_service.py L149~158 |
| **跨组织** | 可能（多 membership） | **不可能**（org_id FK + organization_all 限制在该 org）| API Key: api_key_service.py L78~84（创建时校验品牌归属）|

---

## 三、API Key 安全结论（证据等级）

### CODE_CONFIRMED 项（源码直接证明）

| # | 结论 | 源码 | 行号 |
|---|---|---|---|
| C-1 | 创建时强制 role_code ≠ super_admin | api_key_service.py | L68~69 |
| C-2 | 创建时校验 scoped_brand_ids 中每个品牌必须属于 org | api_key_service.py | L77~84 |
| C-3 | permission_codes 白名单 ∩ 角色权限（防提权）| api_key_service.py | L121~125 |
| C-4 | organization_all 与 scoped_brand_ids 互斥 | api_key_service.py | L72~73 |
| C-5 | revoked_at / status / expires_at 每次请求校验 | api_key_service.py | L149~158 |
| C-6 | BrandAccessMiddleware 用严格的 ctx.brand_ids 检查 | middleware.py | L194 + context.py L35~45 |
| C-7 | ctx.permission_codes 在 API Key 路径中是**交集**（不是并集）| api_key_service.py | L121~125 |

### UNKNOWN 项（源码无法直接证明 / 需要业务决策）

| # | 结论 | 原因 | 关联决策 |
|---|---|---|---|
| U-1 | **创建时是否验证创建者在目标 org 和目标品牌上的实际授权？** | create_api_key 函数无 created_by 用户授权校验逻辑 | APIKEY-D7（见§五）|
| U-2 | **创建者降级后 API Key 是否收缩？** | ApiKey 无 creator_role_snapshot 字段；Key 权限是独立实体 | APIKEY-D1 |
| U-3 | **创建者被删除后 API Key 是否自动失效？** | 模型 created_by=SET NULL（不是 CASCADE）| APIKEY-D7 |
| U-4 | **API Key 是否可能调用系统级接口（如 audit_logs）？** | audit_logs require_role("super_admin")，API Key is_super_admin=False → 会被拦截 | **CODE_CONFIRMED + CORRECT** |
| U-5 | **无 brand_id 的 organization_all API Key 请求是否被允许？** | 取决于 RBAC-D8（无 brand_id fail-closed）| RBAC-D8 |
| U-6 | **api_keys.py 路由本身的作用域是什么？** | api_key.manage 是 BRAND 级权限，但路由无 brand_id | **RBAC-D6（核心未决）**|
| U-7 | **API Key 能否拥有比创建者自身更高的权限？** | 取决于"创建者权限校验"是否存在（U-1）| APIKEY-D7 |

### INFERENCE 项（基于源码推导但未验证）

| # | 推导 | 依据 |
|---|---|---|
| I-1 | API Key 在创建时如果未校验创建者权限，则理论上**创建者可以创建比自己权限更高的 Key**（如 viewer 创建 brand_manager Key）| ApiKey.role_code 没有创建者权限校验逻辑（U-1=UNKNOWN）|
| I-2 | API Key 的 org_id 隔离边界成立，不可能跨组织调用 | create_api_key 校验品牌归属 + organization_all 限制 |

---

## 四、API Key 四种类型（当前实现状态）

| 类型 | 作用域 | model 字段 | 实现状态 | 说明 |
|---|---|---|---|---|
| **Organization API Key** | 组织全部品牌 | org_id + brand_scope_mode="organization_all" | ✅ 已实现 | api_key_service.py L113~116 |
| **Brand API Key** | 指定品牌集合 | org_id + brand_scope_mode="restricted" + scoped_brand_ids | ✅ 已实现 | api_key_service.py L118 |
| **System API Key** | 系统级（super_admin 特权）| role_code="super_admin" | ❌ 被 service 层**强制禁止** | api_key_service.py L68~69 |
| **User API Key** | 跟随某个用户的 membership | 需额外 user_id FK + 实时 Resolver | ❌ NOT_IMPLEMENTED | 模型无此关联 |

---

## 五、统一业务决策编号（与 Business Decision Register 一致）

| 统一编号 | 决策问题 | 影响 | 状态 |
|---|---|---|---|
| **RBAC-D6** | api_key.manage 是 SYSTEM / ORGANIZATION / BRAND？ | api_keys.py 路由如何修复 | UNKNOWN |
| **RBAC-D8** | 无 brand_id 的品牌资源请求 fail-closed？ | API Key + JWT 通用 | UNKNOWN |
| **APIKEY-D1** | 创建者降级后 Key 是否跟随收缩？ | 需不需要 creator_role_snapshot 字段 | UNKNOWN |
| **APIKEY-D2** | 是否允许 System API Key（super_admin）？ | 需修改 service.py L68~69 | UNKNOWN |
| **APIKEY-D7** | 创建时是否验证创建者权限？ | viewer 能否创建 brand_manager Key？ | UNKNOWN |
| **APIKEY-D8** | 是否需要 User API Key（跟随用户 membership）？ | 需新字段 + middleware 集成 | UNKNOWN |

---

**状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED
**核心发现**：API Key 路径**比 JWT 安全得多**（交集 vs 并集；严格 scoped_brand_ids；静态单 role_code）。API Key 不存在 KP-1 漏洞。API Key 的问题**仅在 api_keys.py 路由自身缺少作用域定义** + 创建者权限未校验（U-1）。
