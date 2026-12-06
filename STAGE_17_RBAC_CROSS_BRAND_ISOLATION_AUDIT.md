# Stage 17 / RBAC Security / P1 — Cross-Brand Permission Isolation Investigation

**审查 HEAD**：`7b5a91e6c6252f90df28493e14b33c2ea71ead56`
**前序基线**：`45b773ba0f0733ca12df2576ddf35191796b83b6`
**审计性质**：只读安全调查（不修改任何文件，不执行数据库写操作）
**结论**：**跨品牌权限聚合漏洞已确认（CODE_PATH_CONFIRMED + INFERENCE），修复前禁止 P0-A.3 启动**

---

## A. 权限解析调用链

### 完整调用链（逐函数）

```
HTTP Request
  │
  ▼
┌─────────────────────────────────────┐
│ AuthMiddleware.dispatch()           │ backend/app/auth/middleware.py L96~150
│   │                                 │
│   ├─ decode_token() / API Key auth  │ L111~132
│   │                                 │
│   ▼                                 │
│ _build_jwt_context(payload)         │ L76~93
│   │                                 │
│   ├─ ResolvedUser(user_id).load()  │ L79~80 → resolver.py L57~133
│   │     │                           │
│   │     ├─ (1) super_admin → early return with all perms (L68~77)
│   │     ├─ (2) org_admin → append roles + add brands (L79~95)
│   │     ├─ (3) team_members → append roles + add brands (L96~109)
│   │     ├─ (4) user_brand_permissions → append roles + add brands (L110~118)
│   │     │
│   │     ├─ 🔴 (5) PERMISSION UNION  │ L120~131
│   │     │   max_role_codes = set()   │
│   │     │   for role_code in set(self.roles):  ← ALL roles from ALL brands
│   │     │     perms = db.execute(select permission_code where role.code == role_code)
│   │     │     max_role_codes.add(pc)
│   │     │   self.permission_codes = max_role_codes  ← UNION of ALL brand permissions
│   │     │
│   │     └─ brand_roles[bid] = highest role per brand (L51, L135~138) ✅ per-brand
│   │                                 │
│   │   ✅ brand_roles 是 per-brand   │   ← 正确
│   │   ❌ permission_codes 是全品牌并集 │  ← 漏洞核心
│   │   ❌ role_code 是全局最高角色   │   ← resolver.py L164~177
│   │                                 │
│   ├─ return AuthContext(            │ L84~93
│   │     role_code=resolved.primary_role(),  ← 全局最高，来自所有品牌
│   │     permission_codes=resolved.permission_codes,  ← 全品牌并集
│   │     brand_ids=resolved.accessible_brand_ids,     ← 去重品牌集合
│   │   )                             │
│   │                                 │
│   └─ request.state.auth = ctx       │ L141
└─────────────────────────────────────┘
  │
  ▼
┌─────────────────────────────────────┐
│ BrandAccessMiddleware.dispatch()    │ backend/app/auth/middleware.py L153~207
│   │                                 │
│   ├─ _extract_from_path/query/body  │ L166~171
│   │                                 │
│   ├─ ctx.can_access_brand(brand_id) │ L194 → context.py L35~45
│   │   └─ bid in self.brand_ids      │ ✅ 只检查 membership，不检查该品牌的角色
│   │                                 │
│   └─ 放行 → call_next()             │
└─────────────────────────────────────┘
  │
  ▼
路由 handler
  │
  ├─ Depends(require_permission(...)) │ dependencies.py L112~135
  │   └─ ctx.has_any_permission(...)  ← 检查全局并集 permission_codes
  │                                   ← 不知道当前 brand_id
  │
  ├─ Depends(require_role(...))       │ dependencies.py L89~109
  │   └─ ctx.role_code in allowed     ← 全局最高角色
  │                                   ← 不知道当前 brand_id
  │
  └─ Depends(require_resource_brand(...)) │ resource_guard.py L26~66
      └─ ctx.can_access_brand(resource.brand_id) ← 只检查 membership
```

### 关键问题定位

| # | 问题 | 位置 | 严重程度 |
|---|---|---|---|
| **KP-1** | `permission_codes` 把所有品牌角色的权限码**并集**到一个全局集合 | `resolver.py L120~131` | **P1 漏洞核心** |
| **KP-2** | `require_permission` 只检查全局 `permission_codes`，**不知道当前 brand_id** | `dependencies.py L112~135` | **P1 漏洞触发点** |
| **KP-3** | `AuthContext.role_code` = `primary_role()` 全局最高角色，**丢失 per-brand role** | `middleware.py L89` + `resolver.py L164~177` | **P1 漏洞辅助** |
| **KP-4** | `BrandAccessMiddleware.can_access_brand()` 只检查 brand_id 是否在集合中 | `middleware.py L194` + `context.py L35~45` | 设计行为正确（只做 membership）|
| **KP-5** | `resource_guard.can_access_brand()` 同 KP-4 | `resource_guard.py L61` | 同上 |
| **KP-6** | **AuthContext 没有 `permissions_by_brand` 字段** | `context.py L18~29` | 架构缺失 |
| **KP-7** | **AuthContext 没有 `roles_by_brand` 字段**（虽然 ResolvedUser 有但不传递）| `context.py L18~29` vs `resolver.py L51` | 架构缺失 |

---

## B. 全部路由权限矩阵

### 有 brand_id 参数、**无** require_resource_brand 的路由（KP-2 风险点）

| 路由 | 方法 | 权限依赖 | brand_id 来源 | brand 校验机制 | **风险** |
|---|---|---|---|---|---|
| `/api/v1/brands/{brand_id}` | GET/PATCH | require_permission("brand.view"/"brand.edit") | path | BrandAccessMiddleware (membership only) | **🔴 高** — 若用户在品牌 A 有 edit，品牌 B 仅 viewer，却可以用全局 edit 改品牌 B |
| `/api/v1/brands` | GET | require_permission("brand.view") | — | — | 🟡 低（列表时按可访问品牌过滤）|
| `/api/v1/authority-sources` | GET/POST | require_permission("authority.view"/".edit") | query brand_id | BrandAccessMiddleware | **🔴 高** |
| `/api/v1/ai-tests/runs` | GET/POST | require_permission("ai_test.view"/".run") | query brand_id | BrandAccessMiddleware | **🔴 高** |
| `/api/v1/ai-tests/trends` | GET | require_permission("ai_test.view") | query brand_id | BrandAccessMiddleware | **🟡 中**（只读）|
| `/api/v1/commercial/usage/{brand_id}` | GET | require_permission("report.view") | path | BrandAccessMiddleware | **🟡 中**（只读）|
| `/api/v1/commercial/ai-costs/{brand_id}` | GET | require_permission("cost.view") | path | BrandAccessMiddleware | **🟡 中**（只读）|

### 有 require_resource_brand 防护的路由

| 路由模式 | 方法 | 权限依赖 | 额外防护 | **分析** |
|---|---|---|---|---|
| `/content/assets/{asset_id}` | 全量 | require_permission + require_resource_brand | resource_guard → brand membership only | **🟡 仍有风险** — resource_guard 只检查 membership + require_permission 用全局权限码 |
| `/growth/runs/{run_id}` | 全量 | require_permission + require_resource_brand | 同上 | **🟡 同上** |
| `/knowledge/documents/{document_id}` | 全量 | require_permission + require_resource_brand | 同上 | **🟡 同上** |
| `/ai-tests/runs/{run_id}` | 全量 | require_permission + require_resource_brand | 同上 | **🟡 同上** |
| `/authority-sources/{source_id}` | PATCH/POST | require_permission + require_resource_brand | 同上 | **🟡 同上** |

**require_resource_brand 防护有限**：它只检查"资源的 brand_id 是否在 ctx.brand_ids 集合中"，**不检查用户在该品牌上的角色权限是否匹配 require_permission 要求**。

### 全局路由（无品牌上下文，可能受聚合影响）

| 路由 | 权限依赖 | 分析 |
|---|---|---|
| `/api/v1/api-keys` | require_permission("api_key.manage") | **🔴 高** — 无 brand_id；用户只需在任何一个品牌上有 manage 权限码（来自全局聚合），即可管理组织内所有 API Key |
| `/api/v1/audit-logs` | require_role("super_admin") | ✅ 安全 — 用 require_role + role_code=全局最高，且是 super_admin 专用 |

---

## C. 风险场景矩阵

### 场景 1：品牌 A = brand_manager，品牌 B = viewer

| 项 | 值 |
|---|---|
| 用户配置 | UserBrandPermission(brand=A, role=brand_manager) + UserBrandPermission(brand=B, role=viewer) |
| Resolver.brand_roles | {A: brand_manager, B: viewer} ✅ per-brand 正确 |
| Resolver.roles(聚合后) | [brand_manager, viewer] |
| Resolver.permission_codes | **{content.publish, content.edit, content.view, report.view, ...} ← 全品牌并集** |
| ResolvedUser.primary_role() | **brand_manager**（全局最高，丢失 B 上是 viewer 的事实）|
| AuthContext.role_code | **brand_manager** |
| AuthContext.permission_codes | **{content.publish, content.edit, content.view, ...} ← 全并集** |

**攻击路径**：
1. 用户调用 `POST /api/v1/authority-sources`（query `brand_id=B`）
2. BrandAccessMiddleware → `can_access_brand(B)` → True（用户在 B 的集合中）→ 放行
3. require_permission("authority.edit") → `"authority.edit" in ctx.permission_codes` → **True**（全局并集）
4. **越权成功** — 用户在品牌 B 上是 viewer，却调用了 edit 操作

**风险等级**：**🔴 P1 — CODE_PATH_CONFIRMED**（resolver.py L120~131 + dependencies.py L112~135 + middleware.py L84~93 全部路径已通过静态代码确认）

---

### 场景 2：品牌 A = viewer，品牌 B = brand_manager

| 项 | 值 |
|---|---|
| 用户配置 | UserBrandPermission(A, viewer) + TeamMember(team_B, brand_manager) |
| Resolver.permission_codes | **全品牌并集 = {content.view, content.edit, content.publish, ...}** |
| 攻击路径 | 用户调用 `PATCH /api/v1/brands/{brand_id=A}` |
| 结果 | **越权成功** — 在 A 上只有 viewer，但全局 permission_codes 有 brand_manager 的 edit 权限码 |

**风险等级**：**🔴 P1 — CODE_PATH_CONFIRMED**

---

### 场景 3：同一用户属于两个组织

| 项 | 值 |
|---|---|
| 用户配置 | UserOrgMember(org_A, org_admin) + UserOrgMember(org_B, viewer) |
| Resolver.org_roles | {org_A: org_admin, org_B: viewer} ✅ per-org 正确 |
| Resolver.permission_codes | **{所有 org_admin 权限码} ∪ {viewer 权限码}** |
| 攻击路径 | 用户本应只有 org_B 的 viewer 权限，却拥有 org_admin 的全量权限码 |
| 结果 | **越权成功** — 全局聚合丢失 org 边界 |

**风险等级**：**🔴 P1 — CODE_PATH_CONFIRMED**

---

### 场景 4：TeamMember 与 UserBrandPermission 混合

| 项 | 值 |
|---|---|
| 用户配置 | TeamMember(team_B, viewer) + UserBrandPermission(brand_B, brand_manager) |
| Resolver._set_brand_role(B, brand_manager) | ✅ 正确取最高 role=brand_manager |
| 但问题 | permission_codes 仍为并集，且 role_code=brand_manager |

**风险等级**：**🟡 P1 — CODE_PATH_CONFIRMED**（此场景下 brand_roles 本身正确，但全局聚合仍有潜在风险）

---

### 场景 5：用户降级后旧 JWT

| 项 | 值 |
|---|---|
| RISK-BE-1 修复 | 旧 JWT 不再采信 payload.role_code，改用 `resolved.primary_role()` |
| 当前状态 | **✅ 降级即时生效** — 旧 JWT 再次请求时查库取新 role_code |
| 但问题 | permission_codes 仍为并集 — 如果用户从 brand_manager(A)+viewer(B) 降级为 viewer(A)+viewer(B)，则：|
| | roles 仍聚合 viewer+viewer → viewer |
| | permission_codes 失去 brand_manager 权限码 → **正确**（此场景正确）|
| 更危险的变体 | 假设从 brand_manager(A) 移除 brand A 权限，剩余 viewer(B)：|
| | roles = [viewer]，permission_codes = viewer 权限码 → **正确** |

**风险等级**：**🟢 RISK-BE-1 修复已覆盖** — 降级即时生效 ✅

---

### 场景 6：失去一个品牌权限后的跨品牌访问

| 项 | 值 |
|---|---|
| 用户配置变化 | 移除 UserBrandPermission(A, brand_manager)，保留 UserBrandPermission(B, viewer) |
| Resolver 新结果 | brand_roles={B: viewer}, roles=[viewer], permission_codes={viewer 权限码} |
| 攻击可能性 | 无法（已无高权限角色贡献）|

**风险等级**：**🟢 安全** — 但如果 team/org 路径间接授予高权限并保留，仍有风险

---

### 场景 7：系统级 API Key 管理权限

| 项 | 值 |
|---|---|
| 路由 | `POST /api/v1/api-keys` |
| 权限 | `require_permission("api_key.manage")` |
| 漏洞利用 | 用户只需在**任何一个品牌**上拥有 api_key.manage 权限码（通过全局聚合获得），即可创建组织内任何 brand 的 API Key |
| 品牌隔离 | API Key 创建时 body 中有 `role_code` 和 `scoped_brand_ids`，但**权限检查本身无品牌上下文** |
| 结果 | **🔴 高风险** — 全局权限码可绕过品牌边界 |

**风险等级**：**🔴 P1 — CODE_PATH_CONFIRMED**

---

## D. 现有测试覆盖

### test_risk_be1_primary_role_fix.py

| 覆盖项 | 状态 | 说明 |
|---|---|---|
| 全局最高角色降级 | ✅ 有 | 验证 primary_role() 取全局最高（仅限 JWT role_code 快照修复）|
| 跨品牌角色隔离 | ❌ **完全缺失** | 无任何测试覆盖 "brand A manager + brand B viewer → B 上能否用 manager 权限码" |
| per-brand role 正确性 | ❌ 缺失 | 无测试验证 brand_roles 字典在多品牌场景下的内容 |
| permission_codes 按品牌过滤 | ❌ **完全缺失** | 无任何测试验证 require_permission 是否按 brand_id 检查权限 |

### 缺失用例清单（6 个必须新增）

| # | 用例 | 预期结果 | 目的 |
|---|---|---|---|
| **T1** | User 在 A=manager, B=viewer → 调用 B 的 edit 接口 | **应该 403 但会 200**（漏洞）| 核心复现 |
| **T2** | User 在 A=viewer, B=manager → 调用 A 的 edit 接口 | **应该 403 但会 200**（漏洞）| 反向核心复现 |
| **T3** | User 跨 org 不同角色 → 调用另 org 的高权限接口 | **应该 403 但会 200**（漏洞）| 多组织场景 |
| **T4** | Team(team_B, viewer) + UBP(B, brand_manager) → 调用 manager 接口 | 正常（brand_roles 正确，但聚合仍有风险）| 混合路径 |
| **T5** | 降级移除 brand_manager(A) 权限 → 旧 JWT 访问 B 的 manager 接口 | 应该 403 | 撤销即时生效 |
| **T6** | viewer 权限用户（任何品牌）→ API Key 管理接口 | **应该 403 但会 200**（漏洞）| 全局权限绕过 |

**所有 6 个新增用例中，T1/T2/T3/T6 预计在当前代码下** 会 FAIL（暴露漏洞）。

---

## E. 修复设计三方案（仅建议，不实施）

### 方案一：AuthContext 增加 `permissions_by_brand` + `roles_by_brand`

**思路**：在 resolver 层改为 per-brand 权限解析，AuthContext 携带 per-brand 权限映射。

```python
# context.py 修改后
@dataclass
class AuthContext:
    # ... 现有字段保留 ...
    permissions_by_brand: dict[uuid.UUID, set[str]] = field(default_factory=dict)
    roles_by_brand: dict[uuid.UUID, str] = field(default_factory=dict)
    # brand_ids 改为保留（全局 membership）
    # permission_codes 改为保留（可用于无品牌上下文的系统级路由）
```

**适用路由**：
- 所有有 brand_id 上下文的路由（占绝大多数业务路由）

**优点**：
- 信息完整，每个品牌的权限边界清晰
- 支持前端按品牌展示不同功能菜单
- 向后兼容（保留 permission_codes 给无品牌上下文路由）

**缺点**：
- `require_permission(brand_id)` 需要新增参数签名变更
- 所有现有路由需要增加调用参数
- 变更量大，风险高

---

### 方案二：require_permission 实时按目标品牌验证

**思路**：require_permission 从请求中解析 brand_id（path/query/body），再调用 Resolver 对目标品牌实时检查 brand_role → 查该角色的 permission codes。

```python
def require_permission(*required_perms: str):
    async def _check(request: Request):
        ctx = get_auth_context(request)
        # 新增：解析目标 brand_id
        brand_id = extract_brand_id(request)  # 与 BrandAccessMiddleware 同样逻辑
        if brand_id:
            # 实时查 Resolver，按 brand 角色取权限
            resolved = ResolvedUser(ctx.user_id)
            resolved.load()
            role = resolved.brand_role(brand_id)
            perms = resolved._role_permission_codes(role)
            if not any(c in perms for c in required_perms):
                raise HTTPException(403, "缺少该品牌的权限")
        else:
            # 无品牌上下文 → 用全局 permission_codes（保持现有逻辑）
            if not ctx.has_any_permission(list(required_perms)):
                raise HTTPException(403, "缺少权限")
    return _check
```

**适用路由**：
- 所有有 brand_id 的路由
- 无 brand_id 的路由保持现有行为（全局）

**优点**：
- 路由签名无需修改（require_permission 内部自己解析）
- 修复点集中在 dependencies.py + resolver.py
- 向后兼容（API Key / 匿名 / 无品牌上下文）

**缺点**：
- 每个请求 require_permission 触发**额外 DB 查询**（Resolver 查权限 → role → permission codes）
- 性能开销：可通过缓存 ResolvedUser.brand_permissions 缓解
- 权限撤销即时生效（因为实时查）✅

---

### 方案三：品牌级与系统级权限分层

**思路**：permission codes 分两类：
- **系统级**（无品牌边界）：`super_admin.*`, `audit_log.view`, `api_key.manage`
- **品牌级**（有品牌边界）：`content.edit`, `brand.edit`, `authority.edit`

**实现**：
- Resolver 继续聚合系统级权限（全局 permission_codes）
- 品牌级权限改为 per-brand 存储（brand_permission_codes[brand_id] = set）
- require_permission 判断：如果请求有 brand_id → 用 brand-specific 检查；否则用全局检查

**适用路由**：
- 系统级路由（api_keys, audit_logs）→ 用全局 permission_codes
- 品牌级路由（content, growth, knowledge...）→ 用 brand-specific 检查

**优点**：
- 语义清晰，符合业务实际
- 性能好（品牌级权限在 load() 时一次解析）
- 区分全局 vs 品牌级权限的安全边界

**缺点**：
- 需要定义哪些是系统级哪些是品牌级（业务决策）
- AuthContext 仍需扩展
- 测试矩阵增大（需要覆盖两层权限）

---

### 三方案比较

| 维度 | 方案一（扩展 AuthContext）| 方案二（实时验证）| 方案三（分层）|
|---|---|---|---|
| 路由签名变更 | **是** | **否**（内部解析）| **部分**（品牌级路由需要）|
| DB 查询开销 | load() 一次 | 每 require_permission 可能触发 | load() 一次 |
| 向后兼容风险 | 高（ctx 字段语义变了）| 中（require_permission 内部行为变了）| 中 |
| API Key vs JWT 差异 | 两者都需 AuthContext 扩展 | API Key 也实时查（有 brand_ids 作用域）| 分层后自然区分 |
| 多组织场景 | ✅ per-brand 覆盖 | ✅ 实时 brand_role 正确 | ✅ 分层覆盖 |
| 权限撤销即时生效 | ✅ load() 每次请求查 | ✅ 实时查 | ✅ load() 查 |
| fail-closed | ✅ per-brand role=None → 无权限 | ✅ brand_role 返回 None → 403 | ✅ 缺失层 → 403 |
| 对现有测试影响 | 大（所有测试需注入扩展 ctx）| 中（主要 require_permission 行为变了）| 中 |
| 实施复杂度 | 中 | 低（集中修改）| 高（需业务决策）|
| 安全性 | 高 | 高 | **最高** |

---

## F. 新增回归测试用例设计（不实施）

| # | 用例 | 前置条件 | 步骤 | 预期 | 漏洞表现 |
|---|---|---|---|---|---|
| T1 | Brand A manager / Brand B viewer → B 的 edit | User(user_A) + UBP(A, manager) + UBP(B, viewer) | POST /authority-sources?brand_id=B payload=... | **403** | 200（漏洞）|
| T2 | Brand A viewer / Brand B manager → A 的 edit | User(user_A) + UBP(A, viewer) + UBP(B, manager) | PATCH /brands/{brand_id=A} payload=... | **403** | 200（漏洞）|
| T3 | 跨 org 高权限越权 | UOM(org_A, org_admin) + UOM(org_B, viewer) | 任何需要 org_admin 权限的操作 | **403** | 200（漏洞）|
| T4 | API Key 管理权限绕过 | User 仅在 brand_B 有 api_key.manage | POST /api-keys body=... | 取决于 scope | 全局权限码通过 |
| T5 | 降级撤销 + 旧 JWT 残留权限 | 移除 manager(A) 权限，保留 viewer(B) | 用旧 JWT 调 manager 接口 | **403** | 200（若残留）|
| T6 | viewer 用户访问 api_keys 管理 | 任何 viewer 用户 | GET /api-keys | **403** | 200（若 api_key.manage 全局聚合进来）|

---

## G. 问题清单（P1/P2）

### P1 级（必须修复，阻塞 P0-A.3）

| # | 描述 | 位置 | 状态 | 修复方案建议 |
|---|---|---|---|---|
| **P1-1** | **permission_codes 全品牌并集** — 不同品牌角色的权限码合并成全局集合 | `resolver.py L120~131` | CODE_PATH_CONFIRMED | 方案二或方案三 |
| **P1-2** | **require_permission 不知道当前 brand_id** — 只检查全局 permission_codes | `dependencies.py L112~135` | CODE_PATH_CONFIRMED | 方案二 |
| **P1-3** | **AuthContext 缺少 per-brand 权限映射** | `context.py L18~29` | CODE_PATH_CONFIRMED | 方案一或三 |
| **P1-4** | **require_role 不知道 brand_id** — 只检查全局最高 role_code | `dependencies.py L89~109` | CODE_PATH_CONFIRMED | 与 P1-2 同步修复 |
| **P1-5** | **系统级 API Key 管理权限不受品牌隔离** — 无 brand_id 的 api_key.manage 路由依赖全局 permission_codes 聚合 | `routers/api_keys.py L85~149` | CODE_PATH_CONFIRMED | 方案三（将 api_key.manage 定位为系统级或品牌级）|

### P2 级（建议修复）

| # | 描述 | 位置 | 说明 |
|---|---|---|---|
| P2-1 | require_resource_brand 只做 membership 不检查该品牌的 role 权限 | `resource_guard.py L61` | 补充 per-brand 权限检查（非独立问题，跟随 P1 修复）|
| P2-2 | ResolvedUser.primary_role() 全局取最高，丢失品牌边界 | `resolver.py L164~177` | AuthContext.role_code 改为 per-brand 或移除 |
| P2-3 | 跨 org 场景 org_roles 只取首个（middleware.py L81 `next(iter(resolved.org_roles))`）| `middleware.py L81` | 多组织场景 ctx.org_id 不完整 |
| P2-4 | BrandAccessMiddleware 的 `_BRAND_PATH_PREFIX = "/api/v1/brands/"` 仅覆盖 brands 路由，content/growth/knowledge 等品牌资源依赖 query/body brand_id 提取 | `middleware.py L43` | 已有 query/body 提取，但路径前缀限制可能覆盖不全 |

### P3 级（代码卫生）

| # | 描述 |
|---|---|
| P3-1 | ResolvedUser 同时提供 brand_roles（per-brand）和 roles（全局并集）但下游只用到后者的权限码 |
| P3-2 | require_permission 的 guard tuple `("permission", (codes))` 不含 brand_id 上下文，审计日志无法追踪 |

---

## H. 实施所需的业务决策清单

修复前必须明确的业务规则（Trae 不负责决策）：

| # | 决策点 | 选项 | 负责方 |
|---|---|---|---|
| **D1** | 权限码是否按品牌隔离？ | A) 是（修复 P1 漏洞）B) 否（接受聚合风险）| **产品/安全负责人** |
| **D2** | api_key.manage 是系统级权限还是品牌级权限？ | A) 系统级（全局一个 manage 即可）B) 品牌级（每个品牌独立 manage）| **产品负责人** |
| **D3** | org_admin 的权限范围？ | A) 管该 org 所有 brand（保持现状）B) 仅管 org 级资源，brand 权限单独授予 | **产品/安全负责人** |
| **D4** | 多 org 用户的全局角色如何计算？ | A) 全局最高（保持现状）B) 每次请求按当前 org 取 | **产品/安全负责人** |
| **D5** | 修复方案选择 | 方案一 / 方案二 / 方案三（或组合）| **架构师 + 安全负责人** |
| **D6** | 修复优先级 | A) 先修再 P0-A.3 B) P0-A.3 并行修复 | **项目负责人** |

---

## I. 停止声明

本轮仅输出只读审计结果，未执行任何 Git 写操作、代码修改、测试写操作、数据库连接或生产部署。

**必须在 P1-1~P1-5 修复 + T1~T6 回归测试通过 + 业务决策 D1~D6 明确后，才能启动 P0-A.3 LIMITED 实施。**

**等待项目负责人审查并单独授权。**

---

**审计员**：Trae AI（独立只读安全调查，静态代码分析）
**审计日期**：2026-12-06
**审计性质**：只读调查（不修改任何仓库文件、不执行任何写操作）
**结论**：**跨品牌权限聚合漏洞已确认 — 5 个 P1 级问题阻塞 P0-A.3 启动**
