# Phase 2.15.3 — Canonical 91-Pair Matrix（规范化 91 对关系矩阵）

**生成日期**：2026-12-07
**生成方式**：`python generate_pairs.py`（exit 0），动态提取 14 节点后枚举全部 C(14,2)=91 无序对，按互斥优先级分类
**权威源 SHA256**：`C64D2ABC30CFB0844507097058D29917087F8B7AE1EC9189A5A7358D0F95E375`
**分类优先级（互斥）**：PREREQUISITE > RELATED > UNCLASSIFIED_PENDING_CONFIRMATION > NO_DECLARED_RELATIONSHIP

---

## 1. 矩阵总量守恒

```
NODE_COUNT   = 14（动态提取，无静态硬编码）
PAIR_TOTAL   = C(14,2) = 91
UNIQUE_PAIR  = 91   DUPLICATE = 0   MISSING = 0   ILLEGAL = 0
COVERAGE     = 91/91（CLASSIFICATION_COVERAGE = 91/91）
```

## 2. 分类分布（互斥，合计 91）

| relation_type | 数量 | 来源 | 方向性 |
|---|---:|---|---|
| PREREQUISITE | 4 | §四 阻塞链严格树解析 | 有向 |
| RELATED | 2 | §三 关联矩阵（6 条去重后落盘 2 对，其余被前置/分类规则归并） | 双向 |
| JOINT_DECISION | 0 | — | — |
| UNCLASSIFIED_PENDING_CONFIRMATION | 10 | RBAC-D7「所有决策的前提」叙事 vs 树仅展开 4 子节点的歧义 | 待定 |
| NO_DECLARED_RELATIONSHIP | 75 | 无任何章节声明关系 | — |
| **合计** | **91** | | |

## 3. 分组统计（动态，交叉验证 91）

| 分组 | 公式 | 数量 |
|---|---|---:|
| RBAC 内部 | C(8,2) | 28 |
| APIKEY 内部 | C(6,2) | 15 |
| RBAC × APIKEY 跨组 | 8 × 6 | 48 |
| **合计** | | **91** |

## 4. 四条 PREREQUISITE（有向，§四 树）

| prerequisite | dependent | 父行 | 子行 | validation |
|---|---|---:|---:|---|
| RBAC-D7 | RBAC-D6 | L63 | L64 | VERIFIED |
| RBAC-D6 | APIKEY-D7 | L64 | L65 | VERIFIED |
| RBAC-D7 | RBAC-D1 | L63 | L66 | VERIFIED |
| RBAC-D7 | RBAC-D8 | L63 | L67 | VERIFIED |

关键方向事实：`RBAC-D6 → APIKEY-D7` 是直接父子（APIKEY-D7 depth=2、ancestor_path=[RBAC-D7, RBAC-D6]）；**`RBAC-D7 → APIKEY-D7` 不存在**（A20 守护）。

## 5. 两条 RELATED（双向，§三 矩阵去重）

| node_a | node_b | 证据行 |
|---|---|---:|
| APIKEY-D1 | APIKEY-D10 | L56 |
| APIKEY-D9 | RBAC-D8 | L53 |

## 6. 十条 UNCLASSIFIED（全部含 RBAC-D7，A14 守护）

RBAC-D7 与下列 10 个节点的对子保持歧义，不自动归为 PREREQUISITE：
```
RBAC-D2, RBAC-D3, RBAC-D4, RBAC-D5,
APIKEY-D1, APIKEY-D2, APIKEY-D4, APIKEY-D7, APIKEY-D9, APIKEY-D10
```
（RBAC-D7 与 RBAC-D1/D6/D8 的 3 对已由树明确为 PREREQUISITE，与 RBAC-D7 自身不成对；14 节点中 RBAC-D7 共 13 个候选对，3 明确 + 10 歧义 = 13，闭合。）

## 7. NO_DECLARED 闭合校验

```
91 − 4(PREREQ) − 2(RELATED) − 10(UNCLASSIFIED) − 0(JOINT) = 75 ✅（A15 守护）
```

## 8. 矩阵结论

```
CANONICAL_PAIR_MATRIX = PASS
```
91 对全部分类、互斥不重叠、数学守恒（28+15+48=91；4+2+10+75=91）、方向确定、证据行可追溯。本矩阵为治理工具产出，不改变任何业务安全状态。
