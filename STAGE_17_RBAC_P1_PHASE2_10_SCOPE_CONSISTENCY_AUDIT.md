# Stage 17 / RBAC P1 / Phase 2.10 — Scope Consistency Audit

**PREVIOUS_HEAD**：17ac204
**审计日期**：2026-12-06
**审计范围**：AUTHORIZATION_CHECKLIST + Phase 2.x 全部治理文档

---

## Phase 2.10 统一 Scope 定义（六类）

| Scope | 定义 | AuthContext.auth_scope 值 | 身份验证要求 | 目标实体来源 | 缺失目标实体 | 权限来源 | 强制安全约束 |
|---|---|---|---|---|---|---|---|
| **SYSTEM** | 平台级管理操作 | `"SYSTEM"` | require_role("super_admin") | 无（全局）| N/A（系统级无目标）| 全局 permission_codes（super_admin）| SYSTEM Scope 禁止创建 Key（api_key_service.py L68-69 已修）|
| **ORGANIZATION** | 组织直接资源操作 | `"ORGANIZATION"` | require_permission("org.*") | body.org_id / path org_id | **fail-closed 403** | org_roles[target_org] → _role_permissions | 多组织用户必须 ctx.org_roles[target_org]，禁止 next(iter) |
| **BRAND** | 品牌直接资源操作 | `"BRAND"` | require_permission("brand.*") | path brand_id | **fail-closed 403** | per_brand_permissions[target_brand] | 禁止全局并集当作品牌权限 |
| **RESOURCE_BRAND** | 资源 ID → DB 查品牌 | `"RESOURCE_BRAND"` | require_permission("resource.*") | DB resource.brand_id | **fail-closed 403**（DB 查询失败）| per_brand_permissions[DB查品牌] | Resource Guard 分离：(a) 品牌访问资格 (b) 具体操作权限 |
| **USER** | 当前登录用户自身资源 | `"USER"` | require_authenticated | ctx.user_id（隐式）| N/A（总是 self）| 全局 | USER ≠ PUBLIC：USER 需要认证但不需要 Scope 级权限 |
| **PUBLIC** | 公开接口 | `"PUBLIC"` | 无 | N/A（公开）| N/A | N/A | PUBLIC ≠ USER：PUBLIC 无需认证 |

### 强制安全约束（Phase 2.10 重述）

```
BRAND / RESOURCE_BRAND
  + 缺少 target_brand（path 或 DB 查不到）
  = fail-closed 403

ORGANIZATION
  + 缺少 target_org
  = fail-closed 403

SYSTEM
  + 不是 super_admin
  = fail-closed 403
```

---

## 逐文件 Scope 一致性审计（Phase 2.10 执行）

| 文件 | Scope 定义数量 | 与 Phase 2.10 统一定义一致 | 问题 |
|---|---|---|---|
| REMEDIATION_DESIGN.md（b1bcaea 正文 §四）| 6 | ✅ 一致 | — |
| PERMISSION_SCOPE_INVENTORY.md（b1bcaea）| 6 | ✅ 一致 | PARTIAL=True（无自动注册表证据），不影响 Scope 语义定义 |
| BUSINESS_DECISION_REGISTER.md（b1bcaea）| 6（隐式）| ✅ 一致 | 通过 RBAC-D8 明确 BRAND fail-closed |
| AUTHORIZATION_CHECKLIST.md（17ac204 修订版）| 6 | ✅ 一致 | — |
| PHASE2_8_V4_REPROOF.md（23f88e8）| 6 | ✅ 一致 | — |
| PHASE2_8_DESIGN_VERSION_MATRIX.md（17ac204 修订版）| 6 | ✅ 一致 | — |
| PHASE2_8_TEST_AUTHORIZATION_REVIEW.md（23f88e8）| 6 | ✅ 一致 | — |
| PHASE2_8_AUTHORIZATION_GOVERNANCE_CORRECTION.md（23f88e8）| 6 | ✅ 一致 | — |
| PHASE2_9_FINAL_REPORT.md（23f88e8）| 6 | ✅ 一致 | — |
| **Phase 2.8 FINAL_REPORT.md（733000c 原始，含 23f88e8 历史声明）** | 6 | ✅ 一致 | 历史报告，保留原始 HEAD=733000c，已加 Phase 2.9 修订声明 |
| PHASE2_TEST_DESIGN.md（b1bcaea）| 6（隐式）| ✅ 一致 | 通过测试场景覆盖 6 类 Scope |
| PHASE2_API_KEY_AUTHORIZATION_DESIGN.md（b1bcaea）| 6（隐式）| ✅ 一致 | — |

**结论**：所有 12 份治理文档 Scope 定义与 Phase 2.10 统一版本一致。✅

---

## USER vs PUBLIC 明确区别（Phase 2.10 强制声明）

| 维度 | USER Scope | PUBLIC Scope |
|---|---|---|
| 需要认证 | ✅ 是（require_authenticated）| ❌ 否（公开接口）|
| AuthContext | 需要完整 AuthContext | 不需要 AuthContext |
| 典型路由 | `/api/v1/auth/me`, `/api/v1/auth/refresh` | `/api/v1/health`, `/api/v1/auth/register`, `/api/v1/auth/login` |
| require_permission | 通常不调用（用户自身资源无需权限检查）| 不调用（公开接口）|
| declare_scope | 可选（默认 `"USER"`）| 可选（默认 `"PUBLIC"`）|
| fail-closed 条件 | N/A（已由 require_authenticated 处理）| N/A |

**Phase 2.10 强制约束**：不得因为 USER 和 PUBLIC 都"不需要显式权限检查"就合并为一类。它们的身份验证要求不同（USER 需要认证，PUBLIC 不需要）。

---

**— 文档结束 —**
