# Stage 17 / RBAC P1 / Phase 2.12 — Cross-Document Audit

**PREVIOUS_HEAD**：524c3f7
**审计日期**：2026-12-06
**审计范围**：Phase 2.12 新建 10 份 + Phase 2.11 9 份 + Register/TEST_DESIGN/源码

---

## 关键一致性检查

| # | 审计项 | 结果 | 证据 |
|---|---|---|---|
| 1 | PREREQUISITE 边数 | ✅ 全部 Phase 2.12 文档统一 **4 条** | COMPLETE_DECISION_RELATION_MATRIX §四 + DAG_VALIDATION |
| 2 | D7 歧义标记 | ✅ AMBIGUOUS_PENDING_CONFIRMATION | D7_BUSINESS_CONFIRMATION_REQUEST §一 |
| 3 | RELATED ≠ PREREQUISITE | ✅ 严格分离 | 91 组节点对审计 |
| 4 | DAG Kahn 算法 | ✅ 14 节点 4 边无环 | DAG_VALIDATION |
| 5 | Restricted V-4 状态 | ✅ CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED | V4_RESTRICTED_PROOF (Phase 2.11) + Restricted Revalidation (Phase 2.12) |
| 6 | **Org_all V-4 状态** | ✅ **CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED**（条件：RBAC-D7 等级包含 + create_key L96-97 正确 + L121 实时查询）| **ORGANIZATION_ALL_SECURITY_PROOF §十三** — Phase 2.12 关键纠正（Phase 2.11 结论 NOT_PROVEN → Phase 2.12 通过 resolver L79-95 + create_key L96-97 追踪升级为条件性成立）|
| 7 | TAK-12 历史编号复用 | ✅ 记录旧版（Session 生命周期）vs 新版（空白语义）| TEST_HISTORY_RECONCILIATION §二 |
| 8 | TAK-12 调用链 | ✅ 7 层追踪一致 | Phase 2.11 + Phase 2.12 TEST_HISTORY_RECONCILIATION |
| 9 | Scope 源码状态 | ✅ 5 个 auth 文件 SHA 未变 | Scope Evidence Revalidation |
| 10 | AuthContext 3 字段缺失 | ✅ roles_by_brand/per_brand_permissions/auth_scope 源码全部缺失 | Scope Evidence Revalidation |
| 11 | Graph ≠ 业务授权 | ✅ 严格分离 | DAG_VALIDATION §三 |
| 12 | RESTricted 不否定 org_all | ✅ 两套独立证据 | Restricted Revalidation §二 |
| 13 | 无源码变更 | ✅ Phase 2.12 0 个 .py 文件改动 | git status --short |
| 14 | 无业务签署 | ✅ 14 项保持 UNKNOWN | Phase 2.12 节点清单 |
| 15 | 无实施授权 | ✅ 不产生 | — |

---

## Phase 2.11 → Phase 2.12 关键纠正

| 维度 | Phase 2.11 | Phase 2.12 | 纠正证据 |
|---|---|---|---|
| D7 范围歧义 | 部分 RELATED 错误登记 | UNCLASSIFIED_PENDING_CONFIRMATION（9 项）| COMPLETE_DECISION_RELATION_MATRIX §五 |
| RELATED 数量 | 保守扩展 | 仅关联矩阵明确声明的 16 条 | 同上 §三 |
| **Org_all V-4 状态** | ❌ NOT_PROVEN | ✅ **CONDITIONAL_DESIGN_PROOF** | ORGANIZATION_ALL_SECURITY_PROOF（resolver L79-95 org_admin 继承 + create_key L96-97 org_admin 拦截）|
| TAK-12 历史编号 | 未追溯 | 旧版（Session 生命周期）vs 新版（空白语义）编号复用 | TEST_HISTORY_RECONCILIATION |
| Restricted 证据 | 未复核 | INHERITED_EVIDENCE_REVALIDATED | Restricted Revalidation |
| Scope 证据 | 未复核 | INHERITED_EVIDENCE_REVALIDATED | Scope Evidence Revalidation |
| Git HEAD 格式 | AUDIT_HEAD=待定 | Phase 2.12 明确区分四元组 | BASELINE_AUDIT |

---

**— 文档结束 —**
