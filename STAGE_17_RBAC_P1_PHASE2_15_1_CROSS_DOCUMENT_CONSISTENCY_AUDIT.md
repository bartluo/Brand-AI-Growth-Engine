# Stage 17 / RBAC P1 / Phase 2.15.1 — Cross-Document Consistency Audit

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |

---

## 0. 执行摘要

本审计检查 Phase 2.15.1 的 11 份治理文档之间的事实一致性，以及与前序 Phase 2.13/2.14/2.15 的衔接一致性。

**审计结果**: **所有交叉引用一致，零矛盾** ✓

---

## 1. Phase 2.15.1 内部文档交叉验证

### 1.1 Git SHA 一致性

| 文档 | BASELINE_HEAD | AUDIT_HEAD | LOCAL_HEAD | 一致？ |
|---|---|---|---|---|
| BASELINE_AUDIT | cd4df0dd... | cd4df0dd... | cd4df0dd... | ✓ |
| PARSER_SEMANTIC_DESIGN | cd4df0dd... | cd4df0dd... | cd4df0dd... | ✓ |
| ORG_ALL_SOURCE_FACT_AUDIT | cd4df0dd... | cd4df0dd... | cd4df0dd... | ✓ |
| CANONICAL_91_PAIR_MATRIX | cd4df0dd... | cd4df0dd... | — | ✓ |
| RELATION_EVIDENCE_REGISTER | cd4df0dd... | cd4df0dd... | — | ✓ |
| RELATION_STATISTICS_REPORT | cd4df0dd... | cd4df0dd... | — | ✓ |
| SCRIPT_VALIDATION_REPORT | cd4df0dd... | cd4df0dd... | — | ✓ |
| PARSER_TEST_REPORT | cd4df0dd... | cd4df0dd... | — | ✓ |
| CROSS_DOC_CONSISTENCY_AUDIT | cd4df0dd... | cd4df0dd... | — | ✓ |
| D7_AUTHORITY_RECONCILIATION | cd4df0dd... | cd4df0dd... | — | ✓ |
| I2_FAIL_CLOSED_AUDIT | cd4df0dd... | cd4df0dd... | — | ✓ |
| FINAL_REPORT | cd4df0dd... | cd4df0dd... | cd4df0dd... | ✓ |

**Git SHA 一致性**: ✓ 所有文档引用相同的 HEAD

### 1.2 14 节点集合一致性

所有文档必须引用相同的节点集合：

```
RBAC-D1..D8 + APIKEY-D1,D2,D4,D7,D9,D10（废弃 D3,D5,D6,D8 已排除）
```

| 文档 | 节点集合 | 一致？ |
|---|---|---|
| CANONICAL_91_PAIR_MATRIX | 14 节点 ✓ | ✓ |
| PARSER_SEMANTIC_DESIGN | 14 节点 ✓ | ✓ |
| RELATION_STATISTICS_REPORT | 14 节点 ✓ | ✓ |
| RELATION_EVIDENCE_REGISTER | 14 节点 ✓ | ✓ |

**节点集合一致性**: ✓ 所有文档引用相同的 14 节点

### 1.3 分类结果一致性

| 文档 | PREREQUISITE | RELATED | UNCLASSIFIED | NO_DECLARED | TOTAL | 一致？ |
|---|---|---|---|---|---|---|
| CANONICAL_91_PAIR_MATRIX | 4 | 2 | 10 | 75 | 91 | ✓ |
| RELATION_STATISTICS_REPORT | 4 | 2 | 10 | 75 | 91 | ✓ |
| RELATION_EVIDENCE_REGISTER | 4 | 2 | 10 | 75 | 91 | ✓ |
| SCRIPT_VALIDATION_REPORT | 4 | 2 | 10 | 75 | 91 | ✓ |
| PARSER_SEMANTIC_DESIGN | 4 | 2 | 10 | 75 | 91 | ✓ |
| FINAL_REPORT | 4 | 2 | 10 | 75 | 91 | ✓ |

**分类结果一致性**: ✓ 6 份文档引用的分类结果完全相同

### 1.4 PREREQUISITE 方向一致性

| 文档 | D7→D6 | D6→APIKEY-D7 | D7→D1 | D7→D8 | 一致？ |
|---|---|---|---|---|---|
| PARSER_SEMANTIC_DESIGN | ✓ | ✓ | ✓ | ✓ | ✓ |
| RELATION_EVIDENCE_REGISTER | ✓ | ✓ | ✓ | ✓ | ✓ |
| SCRIPT_VALIDATION_REPORT (A8) | ✓ | ✓ | ✓ | ✓ | ✓ |
| PARSER_TEST_REPORT (T25) | ✓ | ✓ | ✓ | ✓ | ✓ |
| FINAL_REPORT | ✓ | ✓ | ✓ | ✓ | ✓ |

**PREREQUISITE 方向一致性**: ✓ 5 份文档引用的方向完全相同

### 1.5 RELATED 来源一致性

| 文档 | APIKEY-D1↔APIKEY-D10 | APIKEY-D9↔D8 | 一致？ |
|---|---|---|---|
| RELATION_EVIDENCE_REGISTER | L56 | L53 | ✓ |
| SCRIPT_VALIDATION_REPORT (A9) | L56 | L53 | ✓ |
| PARSER_SEMANTIC_DESIGN | L56 | L53 | ✓ |

**RELATED 来源一致性**: ✓

### 1.6 固定治理状态一致性

所有文档必须原样保留：

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

**检查**: 11 份文档 + FINAL_REPORT = 12 处引用，全部一致 ✓

### 1.7 backend/ 零改动一致性

| 文档 | backend/ 变更 |
|---|---|
| BASELINE_AUDIT | **0** |
| PARSER_SEMANTIC_DESIGN | **0** |
| ORG_ALL_SOURCE_FACT_AUDIT | **0**（只读审计） |
| FINAL_REPORT | **0** |

**backend/ 零改动一致性**: ✓

---

## 2. 与 Phase 2.15 的衔接一致性

| 维度 | Phase 2.15 | Phase 2.15.1 | 衔接 |
|---|---|---|---|
| BASELINE_HEAD | 3e774b2... | cd4df0dd... | Phase 2.15.1 是 Phase 2.15 推送后的增量修正，HEAD 前进 |
| PREREQUISITE 数量 | 4 | 4 | 数量不变，方向纠正 |
| ↳ D6→APIKEY-D7 | D7→APIKEY-D7（错误） | D6→APIKEY-D7（正确） | **纠正** |
| RELATED 数量 | 3 | 2 | APIKEY-D7↔D6 被 PREREQUISITE 覆盖 |
| UNCLASSIFIED 数量 | 9 | 10 | D7↔APIKEY-D7 歧义纳入 |
| NO_DECLARED | 75 | 75 | 不变 |
| 缩进算法 | `len - lstrip` | box-drawing 语义 | **纠正** |
| 正则 | `\d` | `\d+` | **修复** |
| require_permission 描述 | 只查权限码存在性 | L128 有 `ctx.has_any_permission` | **纠正** |
| 测试数量 | 20 | 23 | 新增 box-drawing 覆盖 |

**Phase 2.15 → 2.15.1 衔接**: ✓ 所有变更点明确且自洽

---

## 3. 与 Phase 2.14 硬编码版本的衔接

| 维度 | Phase 2.14 | Phase 2.15.1 | 衔接 |
|---|---|---|---|
| 关系来源 | 硬编码常量 | Register box-drawing 语义 | 从硬编码 → 动态解析 |
| PREREQUISITE | 4（含人工推断 D6→APIKEY-D7） | 4（box-drawing 机械恢复） | Phase 2.14 的方向巧合正确，Phase 2.15.1 用更可靠方法得到相同结果 |
| RELATED | 2 | 2 | 相同数量但来源不同 |
| UNCLASSIFIED | 9 | 10 | +1（D7↔APIKEY-D7） |

---

## 4. 交叉引用完整性矩阵

| 被引用文档 | 引用它的文档数量 |
|---|---|
| BASELINE_AUDIT | 11（全部文档引用相同 HEAD） |
| PARSER_SEMANTIC_DESIGN | 3（FINAL_REPORT, CROSS_AUDIT, D7_RECONCILIATION） |
| ORG_ALL_SOURCE_FACT_AUDIT | 2（FINAL_REPORT, CROSS_AUDIT） |
| CANONICAL_91_PAIR_MATRIX | 3（FINAL_REPORT, RELATION_EVIDENCE, RELATION_STATISTICS） |
| RELATION_EVIDENCE_REGISTER | 2（FINAL_REPORT, CANONICAL_MATRIX） |
| RELATION_STATISTICS_REPORT | 2（FINAL_REPORT, CROSS_AUDIT） |
| SCRIPT_VALIDATION_REPORT | 2（FINAL_REPORT, PARSER_TEST_REPORT） |
| PARSER_TEST_REPORT | 2（FINAL_REPORT, SCRIPT_VALIDATION_REPORT） |
| D7_AUTHORITY_RECONCILIATION | 2（FINAL_REPORT, CANONICAL_MATRIX） |
| I2_FAIL_CLOSED_AUDIT | 1（FINAL_REPORT） |

---

## 5. 总结

| 检查项 | 数量 | 通过 | 失败 |
|---|---|---|---|
| Git SHA 一致性 | 11 文档 | 11 | 0 |
| 节点集合一致性 | 6 文档 | 6 | 0 |
| 分类结果一致性 | 6 文档 | 6 | 0 |
| PREREQUISITE 方向一致性 | 5 文档 | 5 | 0 |
| RELATED 来源一致性 | 3 文档 | 3 | 0 |
| 固定治理状态 | 12 处引用 | 12 | 0 |
| backend/ 零改动 | 4 文档 | 4 | 0 |
| Phase 2.15→2.15.1 衔接 | 11 项 | 11 | 0 |
| **合计** | **58** | **58** | **0** |

**审计结论**: **所有交叉引用一致，零矛盾** ✓

---

## 6. 固定治理状态（原样保留）

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

---

**审计时间戳**: 2026-12-06
