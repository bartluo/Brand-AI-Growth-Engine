# Phase 2.15.4 — Relation Statistics Report

**文档日期**：2026-12-07
**数据来源**：`python generate_pairs.py` exit 0 真实输出

---

## 1. 核心统计量

| 指标 | 值 |
|---|---:|
| NODE_COUNT | 14 |
| EXPECTED_UNORDERED_PAIR_COUNT | 91 |
| GENERATED_PAIR_COUNT | 91 |
| UNIQUE_PAIR_COUNT | 91 |
| DUPLICATE_PAIR_COUNT | 0 |
| MISSING_PAIR_COUNT | 0 |
| ILLEGAL_PAIR_COUNT | 0 |
| CLASSIFICATION_COVERAGE | 91/91 |
| MATRIX_GENERATION_STATUS | OK |

## 2. 分类统计

| 分类 | 数量 | 占比 |
|---|---:|---:|
| PREREQUISITE | 4 | 4.4% |
| RELATED | 2 | 2.2% |
| JOINT_DECISION | 0 | 0% |
| UNCLASSIFIED_PENDING_CONFIRMATION | 10 | 11.0% |
| NO_DECLARED_RELATIONSHIP | 75 | 82.4% |
| **合计** | **91** | **100%** |

闭合：4+2+0+10+75 = 91。

## 3. 分组统计

| 分组 | 公式 | 数量 |
|---|---|---:|
| RBAC_INTERNAL | C(8,2) | 28 |
| APIKEY_INTERNAL | C(6,2) | 15 |
| CROSS_RBAC_APIKEY | 8×6 | 48 |
| **合计** | | **91** |

## 4. 树结构统计

| 指标 | 值 |
|---|---:|
| TREE_NODE_COUNT | 5 |
| TREE_PREREQUISITE_COUNT | 4 |
| PARSER_ERROR_COUNT | 0 |
| 最大 depth | 2（APIKEY-D7） |
| ROOT 数 | 1（RBAC-D7） |

## 5. 三闸门状态

```
NODE_EXTRACTION_STATUS = VALID
PARSER_STATUS          = VALID
TREE_VALIDATION_STATUS = VALID
```

## 6. 与历史阶段守恒

| 指标 | 2.15.2 | 2.15.3 | 2.15.4 |
|---|---:|---:|---:|
| 节点 | 14 | 14 | 14 |
| 对 | 91 | 91 | 91 |
| PREREQ | 4 | 4 | 4 |
| RELATED | 2 | 2 | 2 |
| UNCLASSIFIED | 10 | 10 | 10 |
| NO_DECLARED | 75 | 75 | 75 |
| 分组 | 28/15/48 | 28/15/48 | 28/15/48 |

严格语法闭合未改变正确输入的业务语义。

```
RELATION_STATISTICS_REPORT = PASS
```
