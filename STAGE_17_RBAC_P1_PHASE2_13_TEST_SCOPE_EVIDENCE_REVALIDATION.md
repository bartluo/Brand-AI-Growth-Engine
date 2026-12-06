# Stage 17 / RBAC P1 / Phase 2.13 — Test & Scope Evidence Revalidation

**PREVIOUS_HEAD**：868b619
**日期**：2026-12-06

---

## TAK-12 历史与当前

| 维度 | Phase 2 v1 (5dbe791) | Phase 2.6 (b1bcaea 当前) |
|---|---|---|
| 含义 | RolePermission 修改后旧 Key 权限变化（Session 生命周期）| 省略 permission_codes（空白语义）|
| 分类 | Session 生命周期 | F 类非安全漏洞 |
| 编号复用 | — | ✅ 是 |

**当前调用链（CODE_CONFIRMED）**：
```
Request omitted → Pydantic default_factory=[] → Router [] → Service [] → DB [] → Runtime falsy → role_perms
```

**测试状态**：
```
TEST_DESIGNED = VERIFIED_FROM_DOCUMENTS_ONLY
TEST_IMPLEMENTED = NOT_VERIFIED
TEST_EXECUTED = NOT_RUN
TEST_PASSED = NOT_VERIFIED
```

---

## Scope 源码 SHA 检查

| 文件 | Phase 2.11 SHA | Phase 2.13 SHA | 变化 |
|---|---|---|---|
| context.py | 3196152 | 3196152 | ❌ 无 |
| middleware.py | 3196152 | 3196152 | ❌ 无 |
| dependencies.py | 3196152 | 3196152 | ❌ 无 |
| resource_guard.py | 3196152 | 3196152 | ❌ 无 |
| resolver.py | 3196152 | 3196152 | ❌ 无 |

**结论**：`SCOPE_EVIDENCE_STATUS = INHERITED_EVIDENCE_REVALIDATED`

AuthContext 3 字段缺失 + require_permission 全局并集 + middleware L81 next(iter) bug — 全部仍然有效。

---

**— 文档结束 —**
