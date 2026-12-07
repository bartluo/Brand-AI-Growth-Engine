# Phase 2.15.3 — Cross-Document Consistency Audit（跨文档一致性审计）

**审计日期**：2026-12-07
**审计方法**：对本阶段 14 份治理文档的关键事实做交叉比对，任何数值/状态/哈希冲突即判不一致
**审计结论**：见 §7

---

## 1. 文档清单（14 份）

| # | 文档 | 职责 |
|---|---|---|
| 1 | BASELINE_AUDIT | Git 基线、授权边界、改动清单 |
| 2 | NODE_INTEGRITY_AUDIT | 动态节点双向一致性、序列查重、正则修复 |
| 3 | STRICT_TREE_PARSER_VALIDATION_REPORT | 语法 G1-G6、10 字段、五遍解析、错误码可达性 |
| 4 | PARSER_TEST_REPORT | 70 测试执行证据、断言纪律、隔离 |
| 5 | TEST_COVERAGE_MATRIX | 全测试 ID 映射、错误码可达总表 |
| 6 | CANONICAL_PAIR_MATRIX | 91 对矩阵、分类、守恒 |
| 7 | RELATION_EVIDENCE_REGISTER | 关系证据行号、拒绝证据 |
| 8 | RELATION_STATISTICS_REPORT | 统计量、分组、历史守恒 |
| 9 | D7_AUTHORITY_RECONCILIATION | D7 歧义隔离 |
| 10 | ORGANIZATION_ALL_SOURCE_FACT_AUDIT | organization_all 源码事实 |
| 11 | I2_FAIL_CLOSED_AUDIT | I2 不变量复核 |
| 12 | PHASE2152_ERRATA | 6 项缺陷与修复 |
| 13 | 本文档 | 跨文档一致性 |
| 14 | FINAL_REPORT | 九节总结论 |

## 2. 核心数值一致性（全部文档须相同）

| 事实 | 统一值 | 出现文档 | 一致 |
|---|---|---|---|
| 节点数 | 14 | 1,2,4,6,8,14 | ✅ |
| 总对数 | 91 = C(14,2) | 1,2,4,6,7,8,14 | ✅ |
| PREREQUISITE | 4 | 4,6,7,8,9,14 | ✅ |
| RELATED | 2 | 4,6,7,8,9,14 | ✅ |
| UNCLASSIFIED | 10（均含 D7） | 4,6,7,8,9,14 | ✅ |
| NO_DECLARED | 75 | 4,6,8,9,14 | ✅ |
| 分组 | 28 / 15 / 48 | 1,4,6,8,14 | ✅ |
| 树节点 | 5 | 4,6,8,14 | ✅ |
| 闭合 | 4+2+10+75=91；28+15+48=91 | 6,8 | ✅ |
| 测试总数 | 70（70 passed / 0 failed） | 1,4,5,12,14 | ✅ |

## 3. 固定治理状态一致性（不得被任何文档改变）

| 状态量 | 统一值 | 文档 |
|---|---|---|
| IMPLEMENTATION_AUTHORIZATION | NOT_AUTHORIZED | 1,14 |
| RBAC_D7_SCOPE | AMBIGUOUS_PENDING_CONFIRMATION | 9,14 |
| D7_BUSINESS_DECISION | NOT_SIGNED | 9,14 |
| ORGANIZATION_ALL_SECURITY_STATUS | NOT_PROVEN | 10,14 |
| I2_FAIL_CLOSED_STATUS | NOT_ENFORCED | 11,14 |
| BUSINESS_TEST_EXECUTED | NO | 4,10,11,14 |
| GOVERNANCE_SCRIPT_TEST_PASSED | YES（70/70） | 1,4,14 |

无任何文档把治理测试通过表述为业务安全已证明（规格红线），表述统一为「仅证明离线工具正确」。

## 4. 哈希一致性

| 文件 | 统一终值 SHA256 | 引用文档 |
|---|---|---|
| generate_pairs.py | `CAB18F446D1656E40C92F5122785C345C2BF784AB4A5A36B8D671F1215C06B48` | 1,4,14 |
| test_generate_pairs.py | `05BB0DEE7572CC07495DEE4006A3FD0A6624258AB47E878BA2317414918AADD4` | 1,4,14 |
| Register（未改） | `C64D2ABC30CFB0844507097058D29917087F8B7AE1EC9189A5A7358D0F95E375` | 1,2,6,7,14 |
| 7 个 backend 文件 | 见文档 10 逐文件哈希 | 10,14 |

撰写中途曾引用过早前版本哈希，已在本审计前统一更正为终值（grep 复核无旧值残留）。

## 5. 错误码可达性口径一致性

- 文档 3、5、12 对两个不可自然到达防御码（PARENT_NOT_FOUND、INCONSISTENT_BRANCH_COLUMN_DEPTH）的表述一致：保留为防御兜底、无独立文本构造、被 G2/G3 先行覆盖、不伪造触发；
- CYCLIC_PARENT_RELATION 三处均标注仅经 T57 合成 parent_map 覆盖；
- 15 个文本可达错误码在文档 3、5、7 的测试映射完全对应，无矛盾。

## 6. 方向事实一致性

| 事实 | 统一表述 | 文档 |
|---|---|---|
| APIKEY-D7 直接父 | RBAC-D6（非 RBAC-D7） | 3,6,7,9 |
| APIKEY-D7 记录 | bc=8、cont=[2]、depth2、path=[D7,D6] | 3,7 |
| (D7, APIKEY-D7) | 永不出现 | 6,9（T5/A20 守护） |
| 四条前置方向 | D7→D6、D6→APIKEY-D7、D7→D1、D7→D8 | 6,7,8 |

## 7. 审计结论

```
CROSS_DOCUMENT_CONSISTENCY_AUDIT = PASS
```
14 份文档在核心数值、固定状态、哈希、错误码可达性、关系方向五个维度全部一致；无文档越权改变业务状态或把工具测试解释为安全证明。最终结论以 FINAL_REPORT 为准，取值限定在规格允许的两个枚举内。
