# Stage 17 / RBAC P1 / Phase 2.11 — Cross-Document Audit

**PREVIOUS_HEAD**：1a75f3e
**审计日期**：2026-12-06
**审计范围**：Phase 2.11 新建 9 份 + Phase 2.10 7 份 + Register/TEST_DESIGN/源码

---

## 逐文档核对矩阵

| # | 文档 | HEAD | DAG 边数 | V-4 状态 | TAK-12 分类 | Scope | HEAD 声明 |
|---|---|---|---|---|---|---|---|
| 1 | BASELINE_AUDIT.md | 待定 | — | — | — | — | ✅ PREVIOUS/AUDIT/DOC_REV/SRC_INV 区分 |
| 2 | REGISTER_RECONCILIATION.md | 同上 | 4 正式 + 13 RELATED | — | — | — | ✅ |
| 3 | DAG_VALIDATION.md | 同上 | 4 正式（算法验证）| — | — | — | ✅ |
| 4 | V4_RESTRICTED_MODE_PROOF.md | 同上 | — | CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED | — | — | ✅ |
| 5 | V4_ORGANIZATION_ALL_PROOF.md | 同上 | — | NOT_PROVEN（取决于 RBAC-D1）| — | — | ✅ |
| 6 | TEST_FACT_CORRECTION.md | 同上 | — | — | ✅ F 类非安全漏洞 | — | ✅ |
| 7 | SCOPE_SOURCE_AUDIT.md | 同上 | — | — | — | ✅ 6 类源码现状 | ✅ |
| 8 | CROSS_DOCUMENT_AUDIT.md | 同上 | — | — | — | — | ✅ |
| 9 | Final Report.md | 同上 | — | — | — | — | ✅ |
| 10 | Phase 2.10 DAG_VALIDATION.md | 1a75f3e | 6 边（含 RELATED → PREREQUISITE 错误）| — | — | — | 历史保留 |
| 11 | Phase 2.10 V4_SECURITY_PROOF_STATUS.md | 同上 | — | CONDITIONAL_DESIGN_PROOF | — | — | 历史保留 |
| 12 | BUSINESS_DECISION_REGISTER.md | b1bcaea | — | — | — | — | **14 项决策权威源** |
| 13 | PHASE2_TEST_DESIGN.md | b1bcaea | — | — | **TAK-12 F 类原始设计** | — | **测试唯一权威源** |
| 14 | Phase 2.11 Scope 审计 | 同上 | — | — | — | ❌ 源码无 per-brand | 源码事实 |

---

## 关键一致性检查

| # | 审计项 | 结果 | 证据 |
|---|---|---|---|
| 1 | DAG 正式 PREREQUISITE 边与 Register 阻塞链一致 | ✅ | Phase 2.11 DAG 只有 4 条：D7→D1/D6/D8 + D6→APIKEY-D7 |
| 2 | D7 歧义已标记 AMBIGUOUS_PENDING_CONFIRMATION | ✅ | REGISTER_RECONCILIATION §一 |
| 3 | RELATED 不自动转 PREREQUISITE | ✅ | APIKEY-D9 ↔ D8（RELATED，保守不前置）；APIKEY-D10 ↔ D1（RELATED）|
| 4 | V-4 restricted 与 org_all 分开证明 | ✅ | 两份独立文档 |
| 5 | None 输入不可达 | ✅ | TEST_FACT_CORRECTION §三 |
| 6 | TAK-12 原始设计 F 类 | ✅ | Phase 2.10 已纠正，Phase 2.11 再次确认 |
| 7 | Scope 六类源码现状分别报告 | ✅ | SCOPE_SOURCE_AUDIT — 设计 vs 源码分开 |
| 8 | AuthContext 缺失 3 字段 | ✅ | SCOPE_SOURCE_AUDIT 表格 — roles_by_brand/per_brand_permissions/auth_scope 源码全部缺失 |
| 9 | require_permission 用全局并集 | ✅ | SCOPE_SOURCE_AUDIT 缺陷 1 |
| 10 | middleware L81 next(iter) bug | ✅ | SCOPE_SOURCE_AUDIT 缺陷 2 |
| 11 | 历史 Phase 2.10 文档保留历史状态 | ✅ | Phase 2.10 DAG 有 6 边（含 RELATED→PREREQUISITE），历史保留 |
| 12 | 无源码变更 | ✅ | 本轮 0 个 .py 文件改动 |
| 13 | 无业务签署 | ✅ | 14 项全部保持 UNKNOWN/PENDING |
| 14 | 无实施授权 | ✅ | 不产生 |

---

**— 文档结束 —**
