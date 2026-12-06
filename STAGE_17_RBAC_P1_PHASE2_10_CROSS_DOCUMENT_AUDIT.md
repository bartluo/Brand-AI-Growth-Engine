# Stage 17 / RBAC P1 / Phase 2.10 — Cross-Document Audit

**PREVIOUS_HEAD**：17ac204
**审计日期**：2026-12-06
**审计范围**：13 份核心治理文档

---

## 逐文档核对矩阵（Phase 2.10 全量）

| # | 文件 | V-4 状态 | 测试编号 | DAG | Scope (6类) | HEAD | 结论 |
|---|---|---|---|---|---|---|---|
| 1 | IMPLEMENTATION_AUTHORIZATION_CHECKLIST.md (R3) | ⚠️ 需从"PROVEN"改为"CONDITIONAL_DESIGN_PROOF/NOT_VERIFIED" | 引用 42 项 | 引用 Register 权威 | ✅ | ✅ 17ac204 | Phase 2.9 V-4 状态需修订 |
| 2 | PHASE2_REMEDIATION_DESIGN.md (b1bcaea) | ⚠️ 设计正确但"修复未实施"需明确 | 引用 T1~T15 + TAK-* | — | ✅ | ✅ b1bcaea | 历史设计文档，正确保持设计状态 |
| 3 | PHASE2_API_KEY_AUTHORIZATION_DESIGN.md (b1bcaea) | 同上 | — | — | ✅ | ✅ b1bcaea | 同上 |
| 4 | PHASE2_BUSINESS_DECISION_REGISTER.md (b1bcaea) | 不涉及 | 不涉及 | ✅ **唯一权威源** | ✅ | ✅ b1bcaea | Phase 2.9/2.10 DAG 必须以此为准 |
| 5 | PHASE2_PERMISSION_SCOPE_INVENTORY.md (b1bcaea) | 不涉及 | 不涉及 | — | ✅ | ✅ b1bcaea | PARTIAL=True（无自动注册表证据），不影响 Scope 语义 |
| 6 | PHASE2_TEST_DESIGN.md (b1bcaea) | 不涉及 | ✅ **唯一权威源** | — | 隐式覆盖 6 类 | ✅ b1bcaea | TAK-12/13 明确"非安全漏洞" — Phase 2.9 错误归入 V-4 |
| 7 | PHASE2_8_BASELINE_AUDIT.md (23f88e8) | 引用 Phase 2.9 V-4 | 引用 42 项 | 引用 Phase 2.9 DAG | ✅ | ⚠️ 声明 b6e3bbd，实际 HEAD 已 17ac204 | 历史报告保留，HEAD 为当时真实值 |
| 8 | PHASE2_8_AUTHORIZATION_GOVERNANCE_CORRECTION.md (23f88e8) | Phase 2.9 PROVEN | 引用 42 项 | Phase 2.9 DAG（4 处错误）| ✅ | ⚠️ 同上 | 历史报告保留 |
| 9 | PHASE2_8_DECISION_DEPENDENCY_MATRIX.md (23f88e8) | 不涉及 | 不涉及 | ⚠️ Phase 2.9 DAG（4 处错误）引用 Register 但有虚构 | ✅ | ⚠️ 同上 | 历史报告保留，Phase 2.10 新建 DAG_VALIDATION 纠正 |
| 10 | PHASE2_8_DESIGN_VERSION_MATRIX.md (17ac204 修订版) | Phase 2.9 PROVEN | 引用 42 项 | 引用 Phase 2.9 DAG | ✅ | ✅ 17ac204 | Phase 2.10 新建文件已纠正 |
| 11 | PHASE2_8_TEST_AUTHORIZATION_REVIEW.md (23f88e8) | 引用 Phase 2.9 PROVEN | Phase 2.9 自制映射 | 不涉及 | ✅ | ⚠️ 同上 | 历史报告保留，Phase 2.10 新建 TEST_ID_RECONCILIATION 纠正 |
| 12 | PHASE2_8_V4_REPROOF.md (23f88e8) | ⚠️ Phase 2.9 PROVEN 过度宣称 | 不涉及 | 不涉及 | 不涉及 | ⚠️ 同上 | Phase 2.10 新建 V4_SECURITY_PROOF_STATUS 纠正状态 |
| 13 | PHASE2_9_FINAL_REPORT.md (23f88e8) | ⚠️ Phase 2.9 PROVEN | Phase 2.9 自制映射 | Phase 2.9 DAG | ✅ | ⚠️ 同上 | 历史报告保留 |

---

## Phase 2.10 新建/修订文件（作为 Phase 2.10 权威源）

| # | Phase 2.10 新建文件 | 替换/纠正的旧文件 | 内容 |
|---|---|---|---|
| 1 | PHASE2_10_BASELINE_AUDIT.md | 无（新）| HEAD 基线定义 + 权威源声明 |
| 2 | PHASE2_10_V4_SECURITY_PROOF_STATUS.md | PHASE2_8_V4_REPROOF.md（历史保留）| V-4 状态从 PROVEN 纠正为 CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED |
| 3 | PHASE2_10_TEST_ID_RECONCILIATION.md | PHASE2_8_TEST_AUTHORIZATION_REVIEW.md（历史保留）| 直接从原始 TEST_DESIGN.md 逐项核实 + 纠正 TAK-12/13 分类 |
| 4 | PHASE2_10_DECISION_DAG_VALIDATION.md | PHASE2_8_DECISION_DEPENDENCY_MATRIX.md（历史保留）| 以 Register 阻塞链为权威源重建 DAG + 拓扑验证 + 纠正 4 处 Phase 2.9 虚构依赖 |
| 5 | PHASE2_10_SCOPE_CONSISTENCY_AUDIT.md | 无（新）| 六类 Scope 统一定义 + 12 份文档交叉审计 |
| 6 | PHASE2_10_CROSS_DOCUMENT_AUDIT.md | 本文件 | 13 份全量核对矩阵 |
| 7 | PHASE2_10_FINAL_REPORT.md | 新建 | Phase 2.10 汇总 |

---

## Phase 2.9 历史文件处理原则

| 原则 | 执行 |
|---|---|
| 历史 HEAD 保留为当时真实值 | ✅ 不覆盖 Phase 2.8/2.9 报告中的 HEAD 引用 |
| 历史结论保留 | ✅ Phase 2.9 声称 PROVEN 的报告原样保留 |
| 历史报告加修订声明 | ✅ Phase 2.8 FINAL_REPORT.md 已有 Phase 2.9 声明；Phase 2.9 报告由 Phase 2.10 Final Report 引用纠正 |
| 新权威源覆盖旧权威源 | ✅ Phase 2.10 新建文件作为 Phase 2.10 阶段的权威源 |

---

## 遗留修正（Phase 2.10 未直接修改旧文件正文）

以下修正通过 Phase 2.10 Final Report 和新建文件声明覆盖，历史文件原样保留：

| 旧文件 | 错误 | Phase 2.10 权威源 |
|---|---|---|
| PHASE2_8_V4_REPROOF.md（声称 PROVEN）| 过度宣称 | PHASE2_10_V4_SECURITY_PROOF_STATUS.md（正确状态 CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED）|
| PHASE2_8_DECISION_DEPENDENCY_MATRIX.md（4 处虚构依赖）| D3→D2 / D1→D2,D3 / APIKEY-D7 无前置 / D8 无前置 / D9→D1 | PHASE2_10_DECISION_DAG_VALIDATION.md（Register 权威 + 拓扑验证）|
| PHASE2_8_TEST_AUTHORIZATION_REVIEW.md（自制映射）| TAK-12/13 归入安全漏洞 | PHASE2_10_TEST_ID_RECONCILIATION.md（原始设计逐项核实）|
| AUTHORIZATION_CHECKLIST.md R3（Phase 2.9 V-4 状态）| 引用 Phase 2.9 V-4 PROVEN | Phase 2.10 新建权威文件 + Final Report 引用纠正 |

---

**— 文档结束 —**
