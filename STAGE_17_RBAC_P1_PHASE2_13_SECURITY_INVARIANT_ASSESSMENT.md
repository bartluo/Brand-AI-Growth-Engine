# Stage 17 / RBAC P1 / Phase 2.13 — Security Invariant Assessment

**PREVIOUS_HEAD**：868b619
**日期**：2026-12-06

---

## 强制安全不变量（4 项）

| 编号 | 不变量 | 定义 | Phase 2.13 状态 |
|---|---|---|---|
| **I-1** | Key 最终有效权限 ≤ 创建者目标品牌可授予权限 | ∀ b: P_key_effective(b) ⊆ P_creator_grantable(b) | ❌ **NOT_PROVEN**（Service 层无 creator 参数 + 运行时全局权限 + org_all 双分支无逐品牌校验）|
| **I-2** | organization_all Key 未签署时 fail-closed | RBAC-D1 未决 → org_all 禁止创建 | ❌ **NOT_ENFORCED**（当前源码无 fail-closed）|
| **I-3** | JWT 品牌级请求按目标品牌检查权限 | per-brand require_permission | ❌ **NOT_IMPLEMENTED**（全局并集）|
| **I-4** | API Key restricted 类型必须校验创建者 org 归属 | api_keys.py create_key 调 _resolve_requester_org | ❌ **NOT_ENFORCED**（create_key 未调用）|

---

## I-1 详细分析

```text
P_key_effective(b) = api_key_service.py L122-125 effective（全局集合）
P_creator_grantable(b) = resolver.brand_roles[b] → _role_permissions(creator_role)

org_all 模式：
  effective = _role_permissions(Key.role_code) ∩ permission_codes
  creator_perms(b) = _role_permissions("org_admin")（对所有 b ∈ O 相同）
  
  不变量：effective ⊆ _role_permissions("org_admin")
  ↓ 等价于：_role_permissions(Key.role_code) ⊆ _role_permissions("org_admin")
  
  依赖 RBAC-D7 等级包含（未签署）
  ❌ NOT_PROVEN
```

---

## I-2 详细分析

```text
强制不变量 I-2：
  RBAC-D1（org_admin 继承）未决时，organization_all Key 必须 fail-closed

当前源码（api_keys.py L92-97）：
  super_admin → 跳过所有 org_all 校验（可为任意 org 创建）
  org_admin → ctx.org_id == body.org_id + ctx.role_code == "org_admin"

  ❌ 当前源码无 I-2 fail-closed 实现
  RBAC-D1 未签署时 org_all 创建不被禁止
```

---

## Phase 2.13 强制状态

```text
ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN
SECURITY_INVARIANT_VIOLATION = POTENTIAL_SOURCE_LEVEL_VIOLATION
I2_BUSINESS_APPROVAL = NOT_SIGNED
```

---

**— 文档结束 —**
