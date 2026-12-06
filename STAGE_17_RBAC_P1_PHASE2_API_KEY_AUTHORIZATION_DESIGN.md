# Stage 17 / RBAC P1 / Phase 2.5 — API Key Authorization Design (v6)

**修订前 HEAD**：`01057a3c41c9425301528a38289b60d5a742c75a`
**源码调查基线**：`3196152`（auth 模块最后一次源码变化）
**修订日期**：2026-12-06
**核心修正**：UBP 模型只有 role_code（无 permission_codes 字段）；固定角色多品牌含义基于 RolePermission 全局；请求阶段 vs 创建阶段风险分离

---

## 一、API Key 完整安全边界证据表

### CODE_CONFIRMED（源码直接证明）

| # | 约束 | 源码 | 行号 | 证据等级 |
|---|---|---|---|---|
| C-1 | role_code ≠ super_admin | service | L68~69 | CODE_CONFIRMED |
| C-2 | scoped_brand_ids 每个品牌属于 org | service | L77~84 | CODE_CONFIRMED |
| C-3 | permission_codes ∩ role_perms（防提权）| service | L121~125 | CODE_CONFIRMED |
| C-4 | organization_all 与 scoped_brand_ids 互斥 | service | L72~73 | CODE_CONFIRMED |
| C-5 | revoked_at / status / expires_at 每次请求校验 | service | L149~158 | CODE_CONFIRMED |
| C-6 | AuthContext.is_super_admin 恒为 False | service | L135 | CODE_CONFIRMED |
| C-7 | organization_all 仅限 super_admin 或目标组织 org_admin | api_keys.py | L92~97 | CODE_CONFIRMED |
| C-8 | 撤销时调用 _resolve_requester_org 校验组织归属 | api_keys.py | L154 | CODE_CONFIRMED |
| C-9 | 列表时非 super_admin 只能看自己 org 的 Key | api_keys.py | L139~142 | CODE_CONFIRMED |

### 🔴 CODE_CONFIRMED 漏洞

| # | 漏洞 | 源码 | 行号 | 说明 |
|---|---|---|---|---|
| **V-1** | **create_key 未调用 _resolve_requester_org** | api_keys.py | L87~128 | revoke_key 调用了 L154，但 create_key **从未调用** → 任意 JWT 用户可在任意 org 创建 API Key |
| **V-2** | **create_key 未校验创建者在目标 org/brand/role 上的权限** | api_keys.py | L87~128 | 无任何 created_by 用户授权检查 → viewer 理论上可创建 brand_manager Key 并授权给自己无权限的品牌 |
| **V-3** | **permission_codes 白名单不强制要求创建者在目标品牌上有该权限码** | api_keys.py | L107~112 | 只校验权限码存在，不校验创建者自身是否拥有这些权限码 → 提权风险 |

### UNKNOWN（源码无法直接证明 / 需要业务决策）

| # | 问题 | 关联决策 |
|---|---|---|
| U-1 | 创建者降级后 Key 是否收缩权限 | APIKEY-D1 |
| U-2 | 创建者被删除后 Key 行为 | APIKEY-D10 |
| U-3 | 空白 permission_codes [] 的确切语义 | APIKEY-D4 |
| U-4 | organization_all Key 无 brand_id 请求是否允许 | APIKEY-D9 |
| U-5 | 品牌转移组织后 Key 是否自动失效 | RBAC-D6 间接 |

---

## 二、空白 permission_codes 专项

### 数据流追踪

```
Pydantic Schema (api_keys.py L35)
  permission_codes: list[str] = Field(default_factory=list)
    → 省略字段 → []
    → 显式 null（如 JSON body） → FastAPI 会拒绝（类型校验）
    → 显式 [] → []
    → 显式 ["content.edit", "brand.edit"] → ["content.edit", "brand.edit"]

Service 层（api_key_service.py L55）
  permission_codes: list[str] | None = None
    → create_key 调用方未传 → None
    → create_key 传 list → list

Service L95
  permission_codes=list(permission_codes or [])
    → None → []
    → [] → []
    → ["a", "b"] → ["a", "b"]

_DB 存储
  permission_codes JSONB
    → [] 存为空数组

_build_context_from_record L122~125
  if record.permission_codes:       ← 关键！[] 是 falsy
    effective = record.permission_codes ∩ role_perms
  else:                              ← None 和 [] 都走这里
    effective = role_perms          ← 角色的全部权限码
```

### 行为语义表

| Pydantic 输入 | Service 参数 | DB 存储 | `if record.permission_codes` | effective_perms | 实际权限 |
|---|---|---|---|---|---|
| 省略（default_factory）| None | `[]` | **False**（falsy）| role_perms | **角色全部权限** |
| 显式 `[]` | `[]` | `[]` | **False**（falsy）| role_perms | **角色全部权限** |
| 显式 `["content.edit"]` | `["content.edit"]` | `["content.edit"]` | True | `["content.edit"] ∩ role_perms` | **白名单 ∩ 角色权限**（提权保护）|

### 关键结论

| 项 | 结论 |
|---|---|
| None 和 [] 行为**完全相同** | 都取角色全部权限 |
| **不存在**"空数组 = 无权限"的语义 | 当前实现 |
| 不存在通过省略字段获得更高权限的提权路径 | 省略 → 角色全部权限；显式白名单 → 交集（更少）|
| 白名单机制有效防提权 | 显式指定的权限码不会超过角色权限 |
| 修改 RolePermission 表后旧 Key 会怎样？| 取交集时会自动反映新权限 → **旧 Key 跟随角色权限变化**（INFERENCE，因为每次 authenticate_db_key 都查 _role_permissions）|

### 这是安全漏洞吗？

**不是提权漏洞**（省略字段 = 角色全部权限，不比交集更高），但**是语义模糊**（业务不知道省略和空数组都是角色全权限）。建议：

1. **保持当前行为**（兼容性）
2. 在文档和 API schema 中明确说明
3. 如需"空数组 = 无权限"语义，**需要 APIKEY-D4 业务决策 + 代码修改**（把 `if record.permission_codes:` 改为显式 None/空判断）

---

## 三、JWT vs API Key 安全边界总结

| 维度 | JWT | API Key | 比较 |
|---|---|---|---|
| **auth_type** | jwt | api_key | 独立 |
| **user_id** | 有（payload.sub）| **None** | 关键差异 |
| **permission_codes 来源** | Resolver 查库 → **全品牌并集**（漏洞）| **ApiKey 记录** → **白名单 ∩ 角色权限**（安全）| API Key 更安全 |
| **brand_ids 来源** | Resolver.accessible_brand_ids → **所有 membership 并集** | scoped_brand_ids 或 organization_all → **严格受限** | API Key 更安全 |
| **role_code 来源** | Resolver.primary_role() → **全局最高**（漏洞）| ApiKey.role_code → **固定单值** | API Key 更安全 |
| **is_super_admin** | Resolver 判断 | **恒为 False** | API Key 更安全 |
| **创建者权限校验** | N/A（JWT 是身份认证）| **❌ create_key 缺失校验（V-1/V-2/V-3）**| 必须修复 |
| **撤销即时生效** | ✅ 每次 Resolver 查库 | ✅ 每次查 status/revoked_at | 都安全 |
| **过期即时生效** | JWT 自带 exp claim | ✅ 每次查 expires_at | 都安全 |
| **跨组织隔离** | 可能（多 membership）| ✅ org_id FK 强制 | API Key 更安全 |

---

**状态**：DESIGN_REVIEW_COMPLETE / BUSINESS_DECISION_REQUIRED
**核心发现**：API Key 权限模型**比 JWT 安全得多**（交集 vs 并集；严格 scoped_brand_ids vs 全品牌并集；固定 role_code vs 全局最高聚合）。API Key 的核心问题**不在**请求时（请求时权限边界正确），而**在创建时**（create_key 缺失创建者权限校验 V-1/V-2/V-3）。空白 permission_codes 是语义模糊不是提权漏洞。
