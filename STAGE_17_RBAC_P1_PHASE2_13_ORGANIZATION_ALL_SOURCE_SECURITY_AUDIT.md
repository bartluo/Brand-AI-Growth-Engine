# Stage 17 / RBAC P1 / Phase 2.13 — Organization_All Source Security Audit

**PREVIOUS_HEAD**：868b619
**SOURCE_INVESTIGATION_BASELINE**：3196152（auth 模块最后一次源码变更后无修改）
**调查日期**：2026-12-06
**核心纠正**：**Phase 2.12 遗漏了 super_admin 创建分支**（api_keys.py L92-93 `if not ctx.is_super_admin` 跳过 org_all 全部校验）

---

## Phase 2.13 独立审查拒绝理由重述

1. 未证明创建者逐品牌权限集合约束。
2. 遗漏 super_admin 创建路径。

---

## 安全不变量

```text
∀ b ∈ Brands(O):
  P_key_effective(b) ⊆ P_creator_grantable(b)
```

---

## 完整调用链（两个分支）

### 分支 A：super_admin 创建者（ctx.is_super_admin=True）

| # | 阶段 | 函数/行号 | 实际行为 | 安全评估 | CODE_CONFIRMED |
|---|---|---|---|---|---|
| 1 | **请求拦截** | api_keys.py L85-86 | `require_permission("api_key.manage")` 依赖 | ✅ 正确拦截非 admin | ✅ |
| 2 | **super_admin 身份** | middleware.py | `user.is_super_admin = True` | ✅ | ✅ |
| 3 | **super_admin 权限** | resolver.py L69-76 | permission_codes = 全系统 Permission.code 并集；accessible_brand_ids = 全 Brand.id | ✅ 全权限覆盖 | ✅ |
| 4 | **create_key 入口** | api_keys.py L87 | ctx.is_super_admin = True | ✅ | ✅ |
| 5 | **role_code 拒绝 super_admin** | L88-89 | `body.role_code == "super_admin" → 400` | ✅ Key 角色被限制 | ✅ |
| 6 | **org_all 分支 A（super_admin）** | L92-93 | `if body.brand_scope_mode == "organization_all": if not ctx.is_super_admin:` → **super_admin 跳过 L93-97 全部校验** | ❌ **Phase 2.12 遗漏此分支** | ✅ **Phase 2.13 新发现** |
| 7 | **org_id 校验** | L94 | **跳过**（super_admin）| ❌ 可为任意 org 创建 | ✅ |
| 8 | **role_code == org_admin** | L96-97 | **跳过**（super_admin）| ❌ 可为任意 org 创建 org_all Key | ✅ |
| 9 | **Service 层调用** | L114-128 | `create_api_key(..., org_id=body.org_id, role_code=body.role_code, brand_scope_mode="organization_all")` | 传入由客户端指定的 org_id | ✅ |
| 10 | **Service org_all 校验** | api_key_service.py L72-73 | 只检查 brand_scope_mode 合法值，不检查 org_admin | ❌ Service 层无创建者权限校验 | ✅ |
| 11 | **Service 品牌归属** | api_key_service.py L77-84 | restricted 模式校验品牌 org_id；org_all 模式 **跳过**（因为 scoped_brand_ids=[]）| ❌ org_all 模式不校验品牌归属 | ✅ |
| 12 | **Service role_code 拒绝 super_admin** | L68-69 | 正确拒绝 | ✅ | ✅ |
| 13 | **存储** | L95 | `permission_codes=list(permission_codes or [])` | ✅ | ✅ |
| 14 | **运行时动态展开** | api_key_service.py L113-116 | `select Brand.id where Brand.org_id = record.org_id` | Key 覆盖 body.org_id 下全部品牌 | ✅ |
| 15 | **运行时权限** | L121-125 | role_perms = _role_permissions(body.role_code)；effective = 交集或全量 | Key_perms = Key.role_code 对应权限集合 | ✅ |

**分支 A 安全分析**：

```
super_admin 创建者：
  ctx.org_id = next(iter(resolved.org_roles), None)  # Phase 2.10/2.11 发现的 next(iter) bug 对 super_admin 不影响
  ctx.role_code = "super_admin"
  ctx.is_super_admin = True
  
super_admin 可以：
  → 为任意 org_id 创建 org_all Key（L92-93 跳过所有 org 校验）
  → 指定任意 role_code ∈ {org_admin, brand_manager, content_editor, analyst, viewer}
  → 指定任意 permission_codes
  
Key 运行时：
  effective = _role_permissions(Key.role_code) ∩ permission_codes（交集裁剪）
  org_all 动态展开 body.org_id 下全部 Brand

不变量分析：
  P_key_effective(b) ⊆ P_creator_grantable(b)
  
  creator_permissions = 全系统权限（super_admin）
  key_effective(b) = _role_permissions(Key.role_code) ∩ permission_codes
  
  因为 Key.role_code 被限制为非 super_admin（L88-89），且 Key_perms 通过交集自动裁剪
  → key_effective(b) ⊆ 全系统权限 = creator_permissions ✅
  
  但 **Key.role_code 权限是否包含某些 super_admin 特有权限？**
  → super_admin 角色通常拥有所有权限码，而其他角色通常是子集
  → 所以 Key_perms 理论上 ⊆ super_admin_perms ✅
  
  **结论**：分支 A（super_admin 创建 org_all Key）安全不变量理论上成立，因为 Key.role_code 被限制为非 super_admin + 运行时交集裁剪 + 动态品牌展开实时查询。但 **没有显式 create_key 层面的创建者权限校验**，完全依赖 role_code 拒绝 + 运行时裁剪。
```

### 分支 B：org_admin 创建者（ctx.is_super_admin=False, ctx.role_code="org_admin"）

Phase 2.11/2.12 已完整追踪，核心事实不变：

| 步骤 | 行号 | 行为 | CODE_CONFIRMED |
|---|---|---|---|
| L92-97 | `if not ctx.is_super_admin` 分支内 | org_id 匹配 + role_code == org_admin 双重校验 | ✅ |
| L79-95 | resolver.py | org_admin 自动 brand_roles[bid] = "org_admin"（组织下全部品牌）| ✅ |
| L113-116 | api_key_service.py | 动态展开 body.org_id 下全部 Brand | ✅ |
| L122-125 | api_key_service.py | 运行时交集裁剪 | ✅ |

**分支 B 安全不变量条件性成立**：Key.role_code 权限 ⊆ org_admin 权限（取决于 RBAC-D7 等级包含）+ 运行时交集裁剪。

### 分支 C：非 super_admin + 非 org_admin

api_keys.py L96-97：`ctx.role_code != "org_admin" → 403` — 正确拒绝。✅

---

## 两个关键架构缺陷（无论分支 A/B）

### 缺陷 1：运行时权限是全局集合，非 per-brand

```python
# api_key_service.py L134
permission_codes=effective  # 全局一个 set[str]，不区分品牌
```

即使 creator 在品牌 b1 有 brand_manager 权限、在品牌 b2 只有 viewer 权限 — org_all Key 在两个品牌的权限完全相同。

### 缺陷 2：Service 层无创建者权限校验

```python
# create_api_key 签名 — api_key_service.py L55
def create_api_key(
    role_code: str,
    org_id: UUID,
    brand_scope_mode: Literal["restricted", "organization_all"],
    scoped_brand_ids: list[UUID] | None = None,
    permission_codes: list[str] | None = None,
    ...
) -> ApiKey:
# 注意：没有 creator 参数！Service 层不知道创建者是谁
# 所有创建者权限校验必须在 api_keys.py（路由层）完成
```

**影响**：如果未来新增另一个创建端点（比如 admin 端点），Service 层不会自动校验创建者权限。当前路由层 L88-97 的校验是正确的，但 Service 层缺少防御性校验。

---

## Phase 2.13 强制结论

| 项目 | 结论 |
|---|---|
| **ORGANIZATION_ALL_SECURITY_STATUS** | **NOT_PROVEN** |
| **super_admin 分支** | 安全不变量理论上成立（Key.role_code 被限制 + 运行时交集裁剪），但**无显式逐品牌权限集合校验**，完全依赖隐含的等级包含假设 |
| **org_admin 分支** | 条件性成立（取决于 RBAC-D7 等级包含 + 运行时交集裁剪）|
| **SECURITY_INVARIANT_VIOLATION** | **POTENTIAL_SOURCE_LEVEL_VIOLATION** — Service 层无创建者参数 + AuthContext 无 per-brand 字段 → 架构层面不支持 per-brand 权限隔离 |
| 静态代码风险 | 不等于真实 exploit（当前路由层校验正确）|

---

**— 文档结束 —**
