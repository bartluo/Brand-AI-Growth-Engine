# Stage 17 / RBAC P1 / Phase 2.13 — I-2 Fail-Closed Audit

**PREVIOUS_HEAD**：868b619
**权威源**：IMPLEMENTATION_AUTHORIZATION_CHECKLIST §强制安全修复 I-2
**日期**：2026-12-06

---

## I-2 强制不变量定义

```text
organization_all Key 在 RBAC-D1（org_admin 继承规则）未签署时必须 fail-closed
```

即：RBAC-D1 业务决策 PENDING → api_keys.py create_key 拒绝 brand_scope_mode="organization_all"。

---

## 四层验证

| 层 | 要求 | 业务要求 | 技术设计 | 当前源码 | 签署证据 |
|---|---|---|---|---|---|
| **业务要求** | RBAC-D1 未决时 org_all fail-closed | ✅ Checklist I-2 | ✅ Phase 2.6 v7 设计 | ❌ **NOT_IMPLEMENTED**（api_keys.py L92-97 无此检查）| ❌ NOT_SIGNED |
| **技术设计** | create_key 加调 I-2 检查 | — | ✅ 设计有 | —（未实施）| — |
| **当前源码** | brand_scope_mode="organization_all" 只需 org_admin 身份 | — | — | ❌ **不校验 RBAC-D1 签署** | — |
| **实施授权** | 需业务决策 RBAC-D1 签署 + 强制修复 10 项三方同意 | — | — | — | ❌ NOT_SIGNED |

---

## Phase 2.13 强制结论

```text
I2_FAIL_CLOSED_STATUS = NOT_ENFORCED
I2_BUSINESS_APPROVAL = NOT_SIGNED
ORGANIZATION_ALL_PREVENTS_I2_VIOLATION = NO — 当前源码允许 org_all 创建无 RBAC-D1 前置
```

---

**— 文档结束 —**
