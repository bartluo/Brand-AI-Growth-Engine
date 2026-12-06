# Stage 17 / RBAC P1 / Phase 2.12 — Scope Evidence Revalidation

**PREVIOUS_HEAD**：524c3f7
**原始调查阶段**：Phase 2.11（HEAD=1a75f3e）
**原始证据 SHA**：
- context.py 最后修改：3196152
- middleware.py 最后修改：3196152
- dependencies.py 最后修改：3196152
- resource_guard.py 最后修改：3196152
- resolver.py 最后修改：3196152
**Phase 2.12 结论**：**INHERITED_EVIDENCE_REVALIDATED — Phase 2.11 Scope 源码审计全部仍然有效**

---

## 关键源码 SHA 检查

| 文件 | Phase 2.11 SHA | Phase 2.12 SHA | 变化 |
|---|---|---|---|
| context.py | 3196152 | 3196152 | ❌ 无 |
| middleware.py | 3196152 | 3196152 | ❌ 无 |
| dependencies.py | 3196152 | 3196152 | ❌ 无 |
| resource_guard.py | 3196152 | 3196152 | ❌ 无 |
| resolver.py | 3196152 | 3196152 | ❌ 无 |

**auth 模块自 3196152 后零变更**。

---

## Phase 2.11 Scope 核心发现继承

| Phase 2.11 发现 | Phase 2.12 复核 |
|---|---|
| AuthContext 缺失 roles_by_brand / per_brand_permissions / auth_scope | ✅ 继承 |
| middleware.py L81 `next(iter(resolved.org_roles), None)` 多 org 用户 bug | ✅ 继承 |
| dependencies.require_permission 用全局 permission_codes（KP-1/KP-2）| ✅ 继承 |
| resolver.permission_codes 是全局并集（L120-131）| ✅ 继承 |
| Resource Guard 只有 ctx.can_access_brand 品牌层隔离 | ✅ 继承 |
| Scope 源码现状：BRAND/ORGANIZATION NOT_IMPLEMENTED；USER/PUBLIC IMPLEMENTED | ✅ 继承 |

---

## 不将设计一致性写成源码实施

| 声明 | Phase 2.12 重申 |
|---|---|
| Scope 文档设计一致性 | ✅ 12 份治理文档 Scope 六类定义一致 |
| Scope 源码实现程度 | ❌ BRAND/ORGANIZATION **NOT_IMPLEMENTED** |
| AuthContext per-brand 字段 | ❌ **源码全部缺失** |
| require_permission per-brand | ❌ **全局并集** |

文档一致性 ≠ 源码实施完成。这一点 Phase 2.10/2.11 已反复明确，Phase 2.12 继续保持。

---

**— 文档结束 —**
