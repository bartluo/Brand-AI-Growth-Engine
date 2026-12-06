# Stage 17 / RBAC P1 / Phase 2.11 — V-4 Restricted Mode Proof

**PREVIOUS_HEAD**：1a75f3e
**SOURCE_INVESTIGATION_BASELINE**：3196152
**调查范围**：api_keys.py (L27-157) + api_key_service.py (L47-162) + context.py + resolver.py
**调查日期**：2026-12-06
**结论状态**：**NOT_PROVEN / IMPLEMENTATION_NOT_VERIFIED**

---

## 统一安全不变量

```text
对于 restricted 模式，每个 Key、每个目标品牌 b ∈ scoped_brand_ids：

P_key_effective(b) ⊆ P_creator_grantable(b)

其中：
  P_key_effective(b)     = api_key_service.py L122-125 运行时 effective
                            （⚠️ 当前是全局 effective，不是 per-brand — 架构缺陷）
  P_creator_grantable(b) = _role_permissions(
                            ResolvedUser.brand_roles[b]
                          ) + org_admin 时 L79-95 注入的 accessible_brand_ids
```

---

## 完整调用链（restricted 模式创建 → 运行时）

### 1. 请求层

| 层级 | 函数/行号 | 实际行为 | CODE_CONFIRMED |
|---|---|---|---|
| Pydantic 模型 | api_keys.py L27-36 | `permission_codes: list[str] = Field(default_factory=list)` | ✅ 类型 list[str]，非 Optional |
| JSON 传 null | Pydantic | **ValidationError 422**（list[str] 类型不接受 null）| ✅ 实际拦截 |
| 字段省略 | Pydantic | default_factory → `[]` | ✅ |
| JSON 传 [] | Pydantic | `[]` | ✅ |
| JSON 传 ["a","b"] | Pydantic | `["a","b"]` | ✅ |

### 2. create_key 路由层（api_keys.py L85-131）

| 步骤 | 行号 | 实际行为 | 安全评估 | CODE_CONFIRMED |
|---|---|---|---|---|
| role_code 拒绝 super_admin | L88-89 | ✅ 正确拒绝 | SF-1 已修 | ✅ |
| organization_all 前置 | L92-97 | 仅检查 org_admin + org_id 匹配 | **restricted 无此路径** | ✅ |
| 校验 Role 存在 | L100-104 | 查 DB Role 表 | 不构成安全校验 | ✅ |
| permission_codes 存在性校验 | L107-112 | `if body.permission_codes:` — **空列表 falsy 跳过** | ⚠️ V-4 漏洞（见 §四）| ✅ |
| **_resolve_requester_org** | L74-82 | **未调用** | ❌ V-1 漏洞（restricted 无 org 归属校验）| ✅ |
| **brand_role(bid)** | resolver.py L148-153 | **未调用** | ❌ V-2 漏洞（无创建者品牌权限校验）| ✅ |
| role_rank 比较 | resolver.py L30-41 | **未调用** | ❌ V-3 漏洞 | ✅ |
| permission_codes ⊆ creator_perms | — | **未实现** | ❌ V-4 漏洞 | ✅ |
| create_api_key 调用 | L114-128 | 传入 body.permission_codes 原样 | 无额外校验 | ✅ |

**CODE_CONFIRMED — create_key 当前 5 个缺失安全步骤**：
1. ❌ 未调用 `_resolve_requester_org`（V-1）
2. ❌ 未校验 `ResolvedUser.brand_roles` 包含所有 scoped_brand_ids（V-2）
3. ❌ 未校验 `role_rank(body.role_code) ≤ role_rank(creator_brand_role)`（V-3）
4. ❌ 未校验 `body.permission_codes ⊆ _role_permissions(creator_brand_role)`（V-4）
5. ❌ 空列表时**无显式子集检查**（V-3 扩展，Phase 2.10 设计提出但未实施）

### 3. Service 层存储（api_key_service.py L47-104）

| 行号 | 实际行为 | CODE_CONFIRMED |
|---|---|---|
| L55 | `permission_codes: list[str] \| None = None` | ✅ Service 签名接受 None（内部兼容）|
| L95 | `permission_codes=list(permission_codes or [])` | ✅ None → []；[] → []；list → list |
| L77-84 | 校验 scoped_brand_ids 都属于 target org | ✅ 防止跨组织品牌 |
| L68-69 | role_code 拒绝 super_admin | ✅ |

**CODE_CONFIRMED — Service 层 2 个缺失**：
1. ❌ 不校验 Key 创建者身份（create_api_key 签名无 creator 参数 — Phase 2.6 设计未要求）
2. ❌ 不校验 role_rank 等级（Service 层不知道创建者是谁）

### 4. 运行时权限计算（api_key_service.py L107-137）

| 行号 | 实际行为 | CODE_CONFIRMED |
|---|---|---|
| L117-118 | restricted 模式：`brand_ids = set(scoped_brand_ids)` | ✅ |
| L121 | `role_perms = _role_permissions(db, record.role_code)` | ✅ 从 RolePermission 表实时查询 |
| L122-125 | `if record.permission_codes:` truthy → 交集；falsy → role_perms 全量 | ✅ |
| L134 | `permission_codes=effective` | ⚠️ **全局一个集合，不区分品牌** |

**CODE_CONFIRMED — 运行时 3 个关键事实**：
1. ✅ role_perms 实时查询 — RolePermission 变更后下一次 Key 验证自动生效
2. ❌ effective 是**全局一个集合** — 不是 per-brand
3. ❌ 空列表 → Key 角色全量权限 — 无 per-brand 创建者权限约束

### 5. AuthContext 数据模型（context.py 完整源码）

| 当前字段 | 类型 | Phase 2.6 v7 设计是否存在 |
|---|---|---|
| auth_type | str | ✅ |
| user_id | UUID \| None | ✅ |
| api_key_id | UUID \| None | ✅ |
| org_id | UUID \| None | ✅ |
| role_code | str \| None | ✅ |
| brand_ids | set[UUID] | ✅ |
| permission_codes | set[str] | ✅ |
| is_super_admin | bool | ✅ |
| is_static_env_key | bool | ✅ |
| **roles_by_brand** | — | ❌ **设计有，源码缺失** |
| **per_brand_permissions** | — | ❌ **设计有，源码缺失** |
| **auth_scope** | — | ❌ **设计有，源码缺失** |

**架构影响**：AuthContext 是扁平全局视图 → dependencies.require_permission 只能检查全局 permission_codes → 无法实现 per-brand 权限隔离 → KP-1/KP-2 漏洞存在。

---

## 三种输入的完整调用链追踪（restricted）

### 场景 1：字段省略 permission_codes

| 层级 | 值 | 证据 |
|---|---|---|
| Request JSON | 省略字段 | — |
| Pydantic ApiKeyCreate.permission_codes | `[]`（default_factory）| api_keys.py L35 |
| api_keys.py L107 `if []:` | falsy → **跳过校验** | ✅ CODE_CONFIRMED |
| 传入 create_api_key | `[]` | api_keys.py L123 |
| Service L95 `list([] or [])` | `[]` | api_key_service.py L95 |
| DB record.permission_codes | `[]` | ✅ |
| api_key_service.py L122 `if []:` | falsy → else 分支 | ✅ |
| Runtime effective | `_role_permissions(db, body.role_code)` | ✅ **Key 绑定角色全量权限** |
| create_key 是否校验 Key_perms ⊆ creator_perms？ | **否** | ❌ V-3 扩展缺失 |

### 场景 2：显式 permission_codes=[]

与场景 1 完全相同（Pydantic 得到 `[]` → Service 得到 `[]` → DB 存 `[]` → 运行时回退 role_perms）。

### 场景 3：显式 permission_codes=["content.edit"]

| 层级 | 值 | 证据 |
|---|---|---|
| Pydantic | `["content.edit"]` | — |
| api_keys.py L107-112 | truthy → 校验码存在（不校验创建者拥有）| ✅ CODE_CONFIRMED |
| DB | `["content.edit"]` | — |
| Runtime | `{"content.edit"} ∩ role_perms(body.role_code)` | ✅ L123 |
| 交集自然裁剪创建者不拥有的码 | ✅ | — |
| create_key 是否校验 body.permission_codes ⊆ creator_perms？ | **否** | ❌ V-4 缺失 |

---

## Restricted 模式安全评估

### 当前源码是否满足不变量？

**不满足** — 5 个缺失步骤（CODE_CONFIRMED）：

1. create_key 不校验 V-1（org 归属）
2. create_key 不校验 V-2（创建者品牌权限）
3. create_key 不校验 V-3（角色等级）
4. create_key 不校验 V-4（权限码子集）
5. 空列表时无显式子集检查

### 设计修复是否能满足不变量？

**能**（Phase 2.10 条件性设计证明）：

```text
设计修复（尚未实施）：
  V-1: create_key 加调 _resolve_requester_org
  V-2: create_key 调 resolver.brand_role(bid) 逐品牌校验
  V-3: 空列表时显式检查 _role_permissions(key_role).issubset(_role_permissions(creator_brand_role))
  V-4: 非空列表时显式检查 body.permission_codes ⊆ _role_permissions(creator_brand_role)

数学上成立：
  对空列表输入：Key_perms ⊆ key_role_perms ⊆ creator_role_perms = P_creator_grantable(b)
  对非空列表输入：Key_perms ⊆ body.permission_codes ⊆ P_creator_grantable(b)

✅ CONDITIONAL_DESIGN_PROOF
```

### 独立于 RBAC-D7

显式子集检查直接比较集合元素，**不依赖等级包含假设**。即使 RBAC-D7 未签署、等级高的角色权限集合不包含等级低的角色权限集合，显式子集检查仍然有效。

---

## Restricted V-4 最终状态

| 状态 | 含义 |
|---|---|
| **CURRENT_CODE_BEHAVIOR** | create_key 无 V-1~V-4 任何校验（CODE_CONFIRMED）|
| **PROPOSED_SECURITY_INVARIANT** | P_key_effective(b) ⊆ P_creator_grantable(b) — 正确 |
| **CONDITIONAL_DESIGN_PROOF** | V-1~V-4 + 空列表显式子集检查 — 数学成立（独立于 RBAC-D7）|
| **IMPLEMENTATION_NOT_VERIFIED** | ✅ **最终状态** — 修复未写入源码，未测试 |

---

**— 文档结束 —**
