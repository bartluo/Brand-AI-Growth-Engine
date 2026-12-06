# Stage 17 / RBAC P1 / Phase 2.12 — Organization_All Security Proof

**PREVIOUS_HEAD**：524c3f7
**SOURCE_INVESTIGATION_BASELINE**：3196152
**核心追踪**：resolver.py L79-95 + api_keys.py L91-97 + api_key_service.py L107-137
**调查日期**：2026-12-06

---

## 统一安全不变量（organization_all）

```text
对于组织 O 内的每一个目标品牌 b：

P_key_effective(b)
    ⊆
P_creator_grantable(b)

其中：
  P_key_effective(b)     = API Key 在品牌 b 上最终执行的权限集合
  P_creator_grantable(b) = 创建者在品牌 b 上有权授予的权限集合
```

---

## 完整调用链追踪（16 层）

| # | 阶段 | 实际函数/行号 | 输入 | 输出 | CODE_CONFIRMED |
|---|---|---|---|---|---|
| 1 | **Request Schema** | api_keys.py L27-36 | body.role_code + body.permission_codes + body.org_id + body.brand_scope_mode="organization_all" | ApiKeyCreate 对象 | ✅ |
| 2 | **Pydantic 校验** | FastAPI 自动 | permission_codes: list[str] = Field(default_factory=list) | 类型正确 + 默认 [] | ✅ |
| 3 | **创建路由** | api_keys.py L85-131 | ctx（AuthContext）+ body | create_api_key 调用参数 | ✅ |
| 4 | **当前请求身份** | middleware._build_jwt_context | ResolvedUser → AuthContext | ctx.role_code, ctx.org_id, ctx.brand_ids | ✅ |
| 5 | **创建者角色** | api_keys.py L96-97 | `ctx.role_code != "org_admin" → 403` | **正确拦截非 org_admin** | ✅ **关键安全检查** |
| 6 | **创建者组织归属** | api_keys.py L94 | `ctx.org_id != body.org_id → 403` | **正确拦截跨 org 创建** | ✅ |
| 7 | **Key 目标组织** | body.org_id | 已被步骤 6 校验 | 等于 ctx.org_id | ✅ |
| 8 | **organization_all 创建条件** | api_keys.py L91-97 | body.brand_scope_mode == "organization_all" | 必须有 org_id + 必须 org_admin | ✅ 步骤 5+6=双重保护 |
| 9 | **Key role_code** | api_keys.py L88-89 | `body.role_code == "super_admin" → 400` | role_code ∈ {org_admin, brand_manager, content_editor, analyst, viewer} | ✅ 正确拒绝 super_admin |
| 10 | **permission_codes** | api_keys.py L107-112 | `if body.permission_codes:` → 校验码存在（不校验创建者拥有） | 传入 Service | ⚠️ V-4 缺失 |
| 11 | **数据库持久化** | api_key_service.py L47-104 | permission_codes + role_code + org_id | ApiKey record | ✅ L95 `list(permission_codes or [])` |
| 12 | **Key 验证** | AuthMiddleware | API Key → Resolver → AuthContext | ctx 填充 | ✅ |
| 13 | **Resolver** | resolver.py L79-95 | org_admin role + Brand.org_id 匹配 | ✅ **注入 accessible_brand_ids + brand_roles[bid] = "org_admin" 对所有 bid ∈ O** | ✅ **org_admin 天然继承品牌权限的源码证据** |
| 14 | **AuthContext** | api_key_service.py L107-137 | record.org_id + record.brand_scope_mode + role_perms | ctx.role_code, ctx.permission_codes, ctx.brand_ids | ⚠️ **全局 permission_codes（非 per-brand）** |
| 15 | **Resource Guard** | resource_guard.py | ctx.can_access_brand(resource.brand_id) | ✅ 品牌隔离 | ⚠️ **只有品牌访问，无操作权限** |
| 16 | **最终权限判定** | dependencies.require_permission | ctx.has_any_permission(codes) | ✅ 全局权限检查 | ❌ **用全局并集，非 per-brand** |

---

## 关键安全分析

### 已确认的安全边界（CODE_CONFIRMED）

| # | 安全边界 | 证据 | 影响 |
|---|---|---|---|
| 1 | **非 org_admin 无法创建 org_all Key** | api_keys.py L96-97 | ✅ 最核心拦截 |
| 2 | **创建者必须属于目标 org** | api_keys.py L94 | ✅ 跨 org 拦截 |
| 3 | **super_admin role_code 被拒绝** | api_keys.py L88-89 | ✅ 防止超级管理员 Key |
| 4 | **org_admin 天然继承组织下全部品牌** | resolver.py L87-95 | ✅ `brand_roles[bid] = "org_admin"` 对所有 bid ∈ O |

### Resolver org_admin 继承完整证据

```python
# resolver.py L87-95（CODE_CONFIRMED）
if role_rank(role_code) >= role_rank("org_admin"):
    brand_rows = db.execute(
        select(Brand.id).where(Brand.org_id == org_id)
    ).all()
    for (bid,) in brand_rows:
        self.accessible_brand_ids.add(bid)    # ✅ 品牌访问权
        self._set_brand_role(bid, role_code)    # ✅ brand_roles[bid] = "org_admin"
```

**Phase 2.12 推论**：org_admin 创建 org_all Key 时，**resolver 层面已经证明**创建者对组织下所有品牌有 "org_admin" 级角色。

### Resolver permission_codes 全局并集（设计特征）

```python
# resolver.py L120-131（CODE_CONFIRMED）
for role_code in set(self.roles):
    perms = db.execute(select RolePermission where Role.code == role_code).all()
    for (pc,) in perms:
        max_role_codes.add(pc)
self.permission_codes = max_role_codes  # 全局并集
```

**Phase 2.12 推论**：org_admin 的全局 permission_codes = 所有它持有角色的权限并集（通常就是 _role_permissions("org_admin")）。

---

## V-3/V-4 在 org_all 模式下的具体分析

### V-3（角色等级上限）

| Key.role_code | role_rank | org_admin rank=5 | V-3 是否需要？|
|---|---|---|---|
| org_admin | 5 | 5 ≤ 5 ✅ | 通过 |
| brand_manager | 4 | 4 ≤ 5 ✅ | 通过 |
| content_editor | 3 | 3 ≤ 5 ✅ | 通过 |
| analyst | 2 | 2 ≤ 5 ✅ | 通过 |
| viewer | 1 | 1 ≤ 5 ✅ | 通过 |
| super_admin | 6 | 6 > 5 ❌ | 已被 L88-89 拒绝 |

**结论**：只要创建者是 org_admin（已被 L96-97 确认），**所有合法 role_code 的 role_rank 都 ≤ org_admin rank**。V-3 在 org_all 模式下**不需要额外检查**（因为 L96-97 已经等价检查了创建者身份）。

### V-4（权限码子集）

create_key L107-112 只校验 permission_codes 中的码是否存在于 Permission 表，不校验创建者是否拥有这些码。

**但运行时 api_key_service.py L122-125 交集操作自然裁剪**：
```python
effective = set(record.permission_codes) & role_permissions
```

如果 record.permission_codes = ["a", "b", "c"]（创建时传入），role_permissions = _role_permissions(Key.role_code) = {"a", "b"}，则 effective = {"a", "b"} — 自然裁剪掉创建者没有的码。

**但关键问题**：role_permissions 是 **Key.role_code 的权限**，不是创建者（org_admin）的权限。所以：

```
如果 Key.role_code = "brand_manager"：
  effective = _role_permissions("brand_manager") ∩ body.permission_codes
  创建者 org_admin 权限 = _role_permissions("org_admin")

不变量要求：effective ⊆ _role_permissions("org_admin")
等价于：_role_permissions("brand_manager") ⊆ _role_permissions("org_admin")

如果等级包含假设成立（RBAC-D7 "等级包含"）→ ✅ 成立
如果等级不包含（RBAC-D7 "等级独立"）→ ❌ 不成立
```

---

## organization_all 4 个动态场景分析

### 场景 A：组织创建新品牌

| 事实 | 证据 |
|---|---|
| org_all Key 运行时动态展开 | api_key_service.py L113-116：`select(Brand.id).where(Brand.org_id == record.org_id)` |
| 新品牌自动被 Key 覆盖 | ✅ 每次 Key 验证时重新查 Brand 表 |
| 新品牌权限从哪里来 | 取决于 Key.role_code 的权限（运行时实时查 RolePermission）|
| 创建者是否自动拥有新品牌权限 | ✅ resolver L87-95 — org_admin 在新品牌上自动获得 brand_roles[bid] = "org_admin" |
| 安全问题 | **关键**：如果新品牌的 Brand.team_id 还没设置 / 新品牌刚创建、还没有任何 RolePermission 调整 — Key 权限立即生效，但创建者权限也是即时生效 → 同步 ✅ |
| 权限撤销窗口 | RolePermission 变更即时生效（api_key_service.py L121 每次查 DB）| ✅ |

### 场景 B：品牌移出组织

| 事实 | 证据 |
|---|---|
| Key 自动丢失品牌访问权 | ✅ L115 查询 `Brand.org_id == record.org_id` — 品牌 org_id 变化自动排除 |
| 无残留缓存 | ✅ 每次请求时实时查询 Brand 表 |
| 安全问题 | 无 ✅ |

### 场景 C：创建者权限变化

| 事实 | 证据 |
|---|---|
| Key 权限是否跟随变化 | **不跟随** — Key.role_code 是绑定固定值 |
| Key 运行时权限 | api_key_service.py L121 实时查 `_role_permissions(db, Key.role_code)` |
| 如果创建者从 org_admin 降为 brand_manager | Key 仍保持原 role_code 权限 |
| 安全结论 | ⚠️ **业务决策 APIKEY-D1** 决定：Key 是否自动跟随创建者降级（当前不跟随）|

### 场景 D：角色权限变化（RolePermission 表变更）

| 事实 | 证据 |
|---|---|
| 角色新增权限 | ✅ **自动扩大**所有 Key 用该角色的权限集 |
| 角色撤销权限 | ✅ **即时生效**（api_key_service.py L121 每次查 DB）|
| 安全结论 | ✅ **无陈旧权限** — 权限撤销立即生效 |

---

## 角色权限集合比较（条件性）

**Phase 2.12 分析**：当前源码没有硬性要求权限集合嵌套。以下比较取决于 RBAC-D7 签署结果：

| Role | 假设权限集合（示例）| org_admin 是否包含 | 取决于 RBAC-D7 |
|---|---|---|---|
| super_admin | {*, *, *} | ✅ 包含（但已拒绝）| N/A（被拒绝）|
| org_admin | {org.manage, brand.view, brand.edit, content.view, content.edit, content.publish, audit.view} | — | — |
| brand_manager | {brand.view, brand.edit, content.view, content.edit, content.publish} | ✅ 假设包含 | **是（等级包含）** |
| content_editor | {content.view, content.edit, content.publish} | ✅ | 是 |
| analyst | {content.view, audit.view} | ✅ | 是 |
| viewer | {content.view} | ✅ | 是 |

**如果 RBAC-D7 签署"等级包含"**：所有可绑定角色的权限集合都是 org_admin 的子集 → V-4 自然成立（Key_perms ⊆ creator_perms）。
**如果 RBAC-D7 签署"等级独立"**：必须显式子集检查（当前未实施）。

---

## organization_all V-4 最终状态

| 状态 | 含义 |
|---|---|
| **CURRENT_CODE_BEHAVIOR** | L96-97 org_admin 拦截 ✅；L113-116 动态展开 ✅；L122-125 运行时交集 ✅；但无 V-3/V-4 显式检查 |
| **PROPOSED_SECURITY_INVARIANT** | P_key_effective(b) ⊆ P_creator_grantable(b) — 正确 |
| **CONDITIONAL_DESIGN_PROOF** | ✅ **条件性成立** — 依赖 RBAC-D7 "等级包含"签署 + 创建者身份检查正确（L96-97）+ 运行时 RolePermission 实时查询（L121）|
| **IMPLEMENTATION_NOT_VERIFIED** | ✅ **最终状态** — 创建者身份检查已实施，但无额外显式子集检查（依赖 RBAC-D7 业务决策）+ 未测试 |

**与 Phase 2.11 的关键差异**：Phase 2.11 结论是 NOT_PROVEN — Phase 2.12 通过追踪 resolver L79-95 org_admin 继承链 + create_key L96-97 拦截，将结论更新为 **CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED**。

**条件**：
1. create_key L96-97 的 org_admin 身份检查继续正确 ✅
2. RBAC-D7 签署"等级包含"（或在设计中添加显式子集检查）
3. api_key_service.py L121 RolePermission 实时查询继续保持 ✅

---

**— 文档结束 —**
