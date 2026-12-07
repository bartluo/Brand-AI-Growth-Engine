# Phase 2.15.2 — Cross-Document Consistency Audit

## 1. 审计范围

检查 Phase 2.15.2 所有 13 份治理文档之间的一致性。

## 2. 关键数值一致性

| 指标 | BASELINE_AUDIT | NODE_EXTRACTION | STATISTICS | MATRIX | FINAL_REPORT | 一致性 |
|---|---|---|---|---|---|---|
| NODE_COUNT | 14 | 14 | 14 | 14 | — | ✅ |
| PAIR_COUNT | 91 | 91 | 91 | 91 | 91 | ✅ |
| RBAC_INTERNAL | 28 | 28 | 28 | 28 | — | ✅ |
| APIKEY_INTERNAL | 15 | 15 | 15 | 15 | — | ✅ |
| CROSS_RBAC_APIKEY | 48 | 48 | 48 | 48 | — | ✅ |
| PREREQUISITE | — | — | 4 | 4 | 4 | ✅ |
| RELATED | — | — | 2 | 2 | 2 | ✅ |
| UNCLASSIFIED | — | — | 10 | 10 | 10 | ✅ |
| NO_DECLARED | — | — | 75 | 75 | 75 | ✅ |
| 合计 | 91 | 91 | 91 | 91 | 91 | ✅ |
| 4+2+0+10+75=91 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 28+15+48=91 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |

## 3. 关键关系一致性

| 关系 | MATRIX | EVIDENCE | STATISTICS | PARSER_REPORT | 一致性 |
|---|---|---|---|---|---|
| RBAC-D7 → RBAC-D6（PREREQ） | ✅ | ✅ | ✅ | ✅ | ✅ |
| RBAC-D6 → APIKEY-D7（PREREQ） | ✅ | ✅ | ✅ | ✅ | ✅ |
| RBAC-D7 → RBAC-D1（PREREQ） | ✅ | ✅ | ✅ | ✅ | ✅ |
| RBAC-D7 → RBAC-D8（PREREQ） | ✅ | ✅ | ✅ | ✅ | ✅ |
| D7→APIKEY-D7 禁止 | ✅ | ✅ | — | ✅ | ✅ |
| APIKEY-D1↔APIKEY-D10（RELATED） | ✅ | ✅ | ✅ | ✅ | ✅ |
| APIKEY-D9↔RBAC-D8（RELATED） | ✅ | ✅ | ✅ | ✅ | ✅ |

## 4. D7 状态一致性

| 状态 | D7_AUTHORITY | MATRIX | EVIDENCE | BASELINE | ORG_ALL | I2 | 一致性 |
|---|---|---|---|---|---|---|---|
| RBAC_D7_SCOPE | AMBIGUOUS_PENDING_CONFIRMATION | — | — | — | — | — | ✅（其他文档引用） |
| D7_BUSINESS_DECISION | NOT_SIGNED | — | — | — | — | — | ✅ |

## 5. organization_all 状态一致性

| 状态 | ORG_ALL_AUDIT | I2_AUDIT | FINAL_REPORT | 一致性 |
|---|---|---|---|---|
| ORGANIZATION_ALL_SECURITY_STATUS | NOT_PROVEN | — | NOT_PROVEN | ✅ |
| I2_FAIL_CLOSED_STATUS | — | NOT_ENFORCED | NOT_ENFORCED | ✅ |

## 6. Git SHA 一致性

| 指标 | BASELINE_AUDIT | 其他文档（引用） | 一致性 |
|---|---|---|---|
| BASELINE_HEAD | `eaa8716a92976aab08dcda8882471692a2a84484` | 同 | ✅ |
| LOCAL_HEAD | 同上 | — | ✅ |
| REMOTE_MASTER_HEAD | 同上 | — | ✅ |

## 7. 测试数量一致性

| 指标 | PARSER_TEST_REPORT | generate_pairs.py A1-A19 | 一致性 |
|---|---|---|---|
| 测试总数 | 33 | — | ✅ |
| 通过数 | 33 | — | ✅ |
| 断言数 | — | 19 | ✅ |
| 真实 Register 验证 | ✅ | ✅ | ✅ |

## 8. 不一致检查结果

| 检查项 | 结果 | 说明 |
|---|---|---|
| 数值矛盾 | ✅ 无 | 所有文档数值一致 |
| 方向矛盾 | ✅ 无 | D6→APIKEY-D7 从未写成 D7→APIKEY-D7 |
| 分类矛盾 | ✅ 无 | 无同一对在不同文档分类不同 |
| 证据来源矛盾 | ✅ 无 | PREREQ 来源均为 §四，RELATED 来源均为 §三 |
| Git SHA 矛盾 | ✅ 无 | 所有文档引用同一 BASELINE_HEAD |
| 文件名称矛盾 | ✅ 无 | 13 份文档名称全部真实存在 |
| 禁止事项违反 | ✅ 无 | 所有文档明确遵守禁止事项 |

## 9. 审计结论

```
CROSS_DOCUMENT_CONSISTENCY = PASS
```

Phase 2.15.2 所有治理文档数值、方向、分类、来源、Git SHA、状态标记全部一致。无手动修正痕迹。
