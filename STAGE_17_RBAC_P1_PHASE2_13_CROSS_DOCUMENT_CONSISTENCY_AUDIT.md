# Stage 17 / RBAC P1 / Phase 2.13 — Cross-Document Consistency Audit

**PREVIOUS_HEAD**：868b619
**日期**：2026-12-06
**审计 12 项**

---

| # | 审计项 | 结果 | Phase 2.12 错误 | Phase 2.13 纠正 |
|---|---|---|---|---|
| 1 | 91 组节点对完整性 | ✅ UNIQUE_PAIR_COUNT=91 | ✅ | ✅ |
| 2 | 无反向重复 | ✅ DUPLICATE_PAIR_COUNT=0 | ✅ | ✅ |
| 3 | 无互斥冲突 | ✅ CONFLICTING_PAIR_COUNT=0 | ✅ | ✅ |
| 4 | PREREQUISITE 有正式证据 | ✅ 4 条全部阻塞链声明 | ✅ | ✅ |
| 5 | RELATED 有正式证据 | ✅ 7 条全部关联矩阵声明 | ❌ Phase 2.12 有 9 条无证据 RELATED | ✅ 纠正为 NO_DECLARED |
| 6 | D7-D5 分类正确 | ✅ RELATED（L50 关联矩阵）| ❌ Phase 2.12 UNCLASSIFIED | ✅ 纠正为 RELATED |
| 7 | D7 歧义标记 | ✅ AMBIGUOUS_PENDING_CONFIRMATION | ✅ | ✅ |
| 8 | **org_all super_admin 分支** | ✅ api_keys.py L92-93 完整追踪 | ❌ Phase 2.12 **完全遗漏** | ✅ **Phase 2.13 新发现** |
| 9 | org_all I-2 fail-closed | ✅ NOT_ENFORCED（源码无实现）| ❌ Phase 2.12 条件成立但未核实 I-2 | ✅ 明确 |
| 10 | **AuthContext per-brand 字段** | ✅ 源码全部缺失 | ✅ | ✅ |
| 11 | DAG 正式 PREREQUISITE 边数 | ✅ 4 | ✅ | ✅ |
| 12 | Graph ≠ 业务授权 | ✅ 严格分离 | ✅ | ✅ |

---

**Phase 2.13 关键纠正（Phase 2.12 独立审查拒绝理由）**：

1. ✅ D7-D5 分类：UNCLASSIFIED → RELATED
2. ✅ RELATED 数量：16 → 7（Phase 2.12 有 9 条无证据 RELATED）
3. ✅ org_all super_admin 分支：遗漏 → 完整追踪
4. ✅ I-2 fail-closed：未核实 → 明确 NOT_ENFORCED

---

**— 文档结束 —**
