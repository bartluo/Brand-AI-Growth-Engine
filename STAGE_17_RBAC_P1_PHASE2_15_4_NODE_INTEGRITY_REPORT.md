# Phase 2.15.4 — Node Integrity Report

**文档日期**：2026-12-07
**对象**：`extract_nodes()` 动态节点完整性（本阶段未改动该逻辑，需回归确认未被严格化影响）

---

## 1. 真实 Register 双向一致性（实测）

| 证据字段 | 值 |
|---|---|
| DECLARED_NODES（14） | APIKEY-D1/D2/D4/D7/D9/D10 + RBAC-D1~D8 |
| COLLECTED_NODES（14） | 同上，集合完全一致 |
| MISSING_FROM_DECISION_TABLE | `[]` |
| UNDECLARED_DECISION_NODES | `[]` |
| DUPLICATE_DECLARATIONS | `[]` |
| DUPLICATE_DECISION_RECORDS | `[]` |
| UNKNOWN_NODE_IDS | `[]` |
| NODE_EXTRACTION_STATUS | `VALID` |
| NODE_COUNT | 14 |
| EXPECTED_PAIR_COUNT | C(14,2)=91 |

## 2. 序列级查重仍先于集合转换

`extract_nodes` 顺序未变：A 声明序列 → B 决策序列 → C 序列查重（DUPLICATE_DECLARATIONS / DUPLICATE_DECISION_RECORDS / 规范化碰撞）→ D 未知编号 → E 才转集合做双向差集 → F 动态 C(N,2)。回归测试 T59-T70 全部通过。

## 3. 与严格语法改造的隔离

严格语法只作用于 `parse_prerequisite_from_tree`，`extract_nodes` 未改；两域的失败关闭相互独立：

| 失败域 | 状态量 | 退出码 | 本轮回归 |
|---|---|---|---|
| 节点完整性 | NODE_EXTRACTION_STATUS | 21 | T58b、T59-T70 PASS |
| 树结构 | TREE_VALIDATION_STATUS | 12 | T43-T58、T71-T95 PASS |

## 4. 树侧节点归属（第一遍）

树节点必须属于 `NODES_SET`，否则 `TREE_UNKNOWN_NODE`；重复则 `TREE_DUPLICATE_NODE`（T33/T29/T55 回归 PASS）。该检查在第一遍执行（详见 PARSER_IMPLEMENTATION_REPORT §3）。

```
NODE_INTEGRITY_REPORT = PASS
```
