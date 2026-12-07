# Phase 2.15.3 — Relation Statistics Report（关系统计报告）

**统计日期**：2026-12-07
**数据来源**：`python generate_pairs.py` exit 0 的真实 stdout（S8/S9 节）
**性质**：治理工具离线统计，不代表任何业务安全机制已被证明

---

## 1. 核心统计量（实测原值）

| 指标 | 实测值 | 校验 |
|---|---:|---|
| NODE_COUNT | 14 | 动态提取 |
| EXPECTED_UNORDERED_PAIR_COUNT | 91 | C(14,2) 动态计算 |
| GENERATED_PAIR_COUNT | 91 | A3 ✅ |
| UNIQUE_PAIR_COUNT | 91 | A4/A5 ✅ |
| DUPLICATE_PAIR_COUNT | 0 | A5 ✅ |
| MISSING_PAIR_COUNT | 0 | A4 ✅ |
| ILLEGAL_PAIR_COUNT | 0 | A13 ✅ |
| CLASSIFICATION_COVERAGE | 91/91 | 全覆盖 |
| MATRIX_GENERATION_STATUS | OK | 失败关闭未触发（输入合法） |

## 2. 分类统计（互斥闭合）

| 分类 | 数量 | 占比 |
|---|---:|---:|
| PREREQUISITE | 4 | 4.4% |
| RELATED | 2 | 2.2% |
| JOINT_DECISION | 0 | 0% |
| UNCLASSIFIED_PENDING_CONFIRMATION | 10 | 11.0% |
| NO_DECLARED_RELATIONSHIP | 75 | 82.4% |
| **合计** | **91** | **100%** |

闭合等式（A15）：4 + 2 + 0 + 10 + 75 = 91 ✅

## 3. 分组统计（动态组合数）

| 分组 | 计算 | 数量 |
|---|---|---:|
| RBAC_INTERNAL_COUNT | C(8,2) | 28 |
| APIKEY_INTERNAL_COUNT | C(6,2) | 15 |
| CROSS_RBAC_APIKEY_COUNT | 8 × 6 | 48 |
| **合计** | 28+15+48 | **91** ✅ |

## 4. 树形结构统计

| 指标 | 值 |
|---|---:|
| TREE_NODE_COUNT | 5（RBAC-D7,D6,D1,D8 + APIKEY-D7） |
| TREE_PREREQUISITE_COUNT | 4 |
| PARSER_ERROR_COUNT | 0 |
| 最大 depth | 2（APIKEY-D7） |
| ROOT 数 | 1（RBAC-D7） |

## 5. 状态量（失败关闭三闸门）

```
NODE_EXTRACTION_STATUS = VALID
PARSER_STATUS          = VALID
TREE_VALIDATION_STATUS = VALID
```
三闸均 VALID 才允许矩阵生成；任一非 VALID 的阻断行为由 T58/T58b/T43-T70 独立验证。

## 6. 与历史阶段的数值一致性

| 指标 | Phase 2.15.2 | Phase 2.15.3 | 一致性 |
|---|---:|---:|---|
| 节点数 | 14 | 14 | ✅（动态提取，结果守恒） |
| 总对数 | 91 | 91 | ✅ |
| PREREQUISITE | 4 | 4 | ✅ |
| RELATED | 2 | 2 | ✅ |
| UNCLASSIFIED | 10 | 10 | ✅ |
| NO_DECLARED | 75 | 75 | ✅ |
| 分组 28/15/48 | 同 | 同 | ✅ |

本阶段改动集中于**完整性门禁与严格语法的强化**（序列查重、双向一致性、G3 祖先路径、循环纯函数、正则边界），在合法权威源上的产出数值与上阶段完全守恒，证明强化未改变正确输入的语义结果，仅收紧了非法输入的拦截。

## 7. 统计结论

```
RELATION_STATISTICS_REPORT = PASS
```
全部统计量由动态计算产生、互斥闭合、双向交叉守恒、与历史正确结果一致；无硬编码 14/91，节点增删由 T63/T64 证明会触发动态重算。
