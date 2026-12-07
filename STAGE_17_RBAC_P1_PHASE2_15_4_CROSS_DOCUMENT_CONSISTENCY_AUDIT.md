# Phase 2.15.4 — Cross-Document Consistency Audit

**文档日期**：2026-12-07
**范围**：本阶段 16 份文档交叉核对
**结论**：见 §8

---

## 1. 文档清单（16 份）

| # | 文档 | 职责 |
|---|---|---|
| 1 | BASELINE_AUDIT | Git 四元组与工作区状态 |
| 2 | TREE_GRAMMAR_SPEC | 语法规范（先于实现） |
| 3 | PARSER_IMPLEMENTATION_REPORT | 五遍与代码对应 |
| 4 | PARSER_EDGE_CASE_REPORT | V1-V4 漏洞闭合 |
| 5 | TEST_COVERAGE_MATRIX | T71-T95 逐项 |
| 6 | TEST_EXECUTION_REPORT | 真实执行证据 |
| 7 | NODE_INTEGRITY_REPORT | 节点双向一致性 |
| 8 | CANONICAL_PAIR_MATRIX | 91 对矩阵 |
| 9 | RELATION_EVIDENCE_REGISTER | 关系证据 |
| 10 | RELATION_STATISTICS_REPORT | 统计守恒 |
| 11 | I1_SOURCE_FACT_AUDIT | I-1 源码事实 |
| 12 | I2_SOURCE_FACT_AUDIT | I-2 源码事实 |
| 13 | AUTHORITY_REGISTER_ERRATA_PROPOSAL | 勘误提案 |
| 14 | 本文档 | 跨文档一致性 |
| 15 | SECURITY_BOUNDARY_STATUS | 状态边界 |
| 16 | FINAL_REPORT | 最终结论 |

## 2. 数值一致性

| 事实 | 统一值 | 文档 | 一致 |
|---|---|---|---|
| 节点 / 对 | 14 / 91 | 1,3,5,6,7,8,10,16 | ✅ |
| PREREQUISITE | 4 | 3,6,8,9,10,16 | ✅ |
| RELATED | 2 | 6,8,9,10,16 | ✅ |
| UNCLASSIFIED | 10 | 6,8,9,10,16 | ✅ |
| NO_DECLARED | 75 | 6,8,10,16 | ✅ |
| 分组 28/15/48 | 同 | 6,8,10,16 | ✅ |
| 测试通过数 | 95/95 | 1,5,6,16 | ✅ |

## 3. Git 四元组一致性

| 字段 | 值 | 文档 |
|---|---|---|
| AUDIT_BASELINE_SHA | `614a843…` | 1,16 |
| EXECUTION_HEAD_SHA | `f7ea77d…` | 1,16 |
| LOCAL_HEAD_SHA | `f7ea77d…`（未产生新提交） | 1,16 |
| REMOTE_HEAD_SHA | `f7ea77d…` | 1,16 |
| WORKTREE / INDEX | 执行前 clean；结束后 2 改 + 16 文档 | 1 |
| UNCOMMITTED / REMOTE_SYNC | 有未提交改动；未推送 | 1,15,16 |

## 4. 哈希一致性

| 文件 | 统一值 | 文档 |
|---|---|---|
| generate_pairs.py | `2B251D59…3227` | 1,3,6 |
| test_generate_pairs.py | `F3DDB4A2…6C2B` | 1,6 |
| Register | `C64D2ABC…E375` | 1,13 |
| 7 backend 文件 | I1 审计 §1 实测值 | 11,12,13 |

**一致性发现**：Phase 2.15.3 文档所载 backend 哈希与本轮实测不符，已在 ERRATA_PROPOSAL §5 记录，本轮不沿用旧值。

## 5. 解析流程口径一致性

- PARSER_IMPLEMENTATION_REPORT §3 与 PARSER_EDGE_CASE_REPORT §5 均声明：**节点归属在第一遍**，纠正 2.15.3 文档"第五遍归属"的错误描述；
- 16 份文档无相互矛盾的五遍描述。

## 6. 安全状态口径一致性

| 状态 | 值 | 文档 |
|---|---|---|
| IMPLEMENTATION_AUTHORIZATION | NOT_AUTHORIZED | 15,16 |
| RBAC_D7_SCOPE | AMBIGUOUS_PENDING_CONFIRMATION | 15,16 |
| D7_BUSINESS_DECISION | NOT_SIGNED | 15,16 |
| ORGANIZATION_ALL_SECURITY_STATUS | NOT_PROVEN | 12,15,16 |
| I2_FAIL_CLOSED_STATUS | NOT_ENFORCED | 12,15,16 |
| BUSINESS_TEST_EXECUTED | NO | 6,11,12,15,16 |
| I1_SOURCE_ENFORCEMENT_STATUS | NOT_PROVEN | 11,13,16 |
| I2_SOURCE_ENFORCEMENT_STATUS | NOT_ENFORCED | 12,13,16 |
| AUTHORITY_REGISTER_ERRATA_STATUS | PENDING_APPROVAL | 13,16 |

无任何文档把治理测试通过表述为业务安全已证明。

## 7. 错误码口径一致性

- 语法规范 §7 新增码（ROOT_PREFIX_ILLEGAL / NODE_ID_NOT_ANCHORED / NODE_ID_NOT_SEPARATED / TRAILING_STRUCTURE / ILLEGAL_BOX_CHAR）与 PARSER_IMPLEMENTATION / TEST_COVERAGE / EDGE_CASE 完全一致；
- `NODE_ID_NOT_SEPARATED` 在三处均标注"代码可达但无独立夹具"，未冒充覆盖。

## 8. 审计结论

```
CROSS_DOCUMENT_CONSISTENCY_AUDIT = PASS
```
16 份文档在数值、Git 四元组、哈希、解析流程、安全状态、错误码六个维度一致；发现并记录上阶段哈希不可复现缺陷，本轮以实测为准。
