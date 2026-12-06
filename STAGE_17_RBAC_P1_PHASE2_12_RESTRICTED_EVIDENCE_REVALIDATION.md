# Stage 17 / RBAC P1 / Phase 2.12 — Restricted Evidence Revalidation

**PREVIOUS_HEAD**：524c3f7
**原始调查阶段**：Phase 2.11（HEAD=1a75f3e）
**原始证据 SHA**：
- resolver.py 最后修改：3196152
- api_keys.py 最后修改：3196152
- api_key_service.py 最后修改：3196152
**Phase 2.12 重读日期**：2026-12-06
**结论**：**INHERITED_EVIDENCE_REVALIDATED — Phase 2.11 全部 restricted 模式证据仍然有效**

---

## 源码变化检查

| 文件 | Phase 2.11 HEAD | Phase 2.12 HEAD | 是否变化 |
|---|---|---|---|
| backend/app/auth/resolver.py | 3196152 | 3196152 | ❌ **无变化** |
| backend/app/routers/api_keys.py | 3196152 | 3196152 | ❌ 无变化 |
| backend/app/auth/api_key_service.py | 3196152 | 3196152 | ❌ 无变化 |
| backend/app/auth/context.py | 3196152 | 3196152 | ❌ 无变化 |
| backend/app/auth/middleware.py | 3196152 | 3196152 | ❌ 无变化 |
| backend/app/auth/dependencies.py | 3196152 | 3196152 | ❌ 无变化 |
| backend/app/auth/resource_guard.py | 3196152 | 3196152 | ❌ 无变化 |

**auth 模块自 3196152 后零变更** → Phase 2.11 的全部 restricted 模式源码事实仍然成立。

---

## Phase 2.11 restricted 模式证据继承

| Phase 2.11 结论 | Phase 2.12 复核 |
|---|---|
| create_key 无 V-1~V-4 任何校验（CODE_CONFIRMED）| ✅ 继承 — api_keys.py L87-128 确认 |
| 5 层调用链追踪完整 | ✅ 继承 |
| CONDITIONAL_DESIGN_PROOF（独立于 RBAC-D7）| ✅ 继承 |
| IMPLEMENTATION_NOT_VERIFIED | ✅ 继承 |
| None 输入不可达（Pydantic 拦截）| ✅ 继承 |
| 空列表回退 Key 角色全量权限 | ✅ 继承 |

---

## 不被 organization_all 证明影响

| 声明 | 理由 |
|---|---|
| 不得因 org_all 证明成功而否定 restricted | restricted 模式有独立证据链（api_keys.py L114-128 restricted 调用路径完全不同）|
| 不得用 restricted 证明替代 org_all | org_all 模式有额外动态品牌行为 + org_admin 角色继承（resolver L79-95）|

---

**— 文档结束 —**
