# Phase 2.15.4 — Canonical Pair Matrix（91 对矩阵）

**文档日期**：2026-12-07
**生成方式**：`python generate_pairs.py`（exit 0，真实执行）
**分类优先级（互斥）**：PREREQUISITE > RELATED > UNCLASSIFIED_PENDING_CONFIRMATION > NO_DECLARED_RELATIONSHIP

---

## 1. 总量

```
NODE_COUNT = 14（动态）
PAIR_TOTAL = C(14,2) = 91
UNIQUE = 91   DUPLICATE = 0   MISSING = 0   ILLEGAL = 0
COVERAGE = 91/91
```

## 2. 分类分布（互斥闭合）

| 分类 | 数量 |
|---|---:|
| PREREQUISITE | 4 |
| RELATED | 2 |
| JOINT_DECISION | 0 |
| UNCLASSIFIED_PENDING_CONFIRMATION | 10 |
| NO_DECLARED_RELATIONSHIP | 75 |
| **合计** | **91** |

闭合：4+2+0+10+75 = 91 ✅

## 3. 分组统计

| 分组 | 计算 | 数量 |
|---|---|---:|
| RBAC 内部 | C(8,2) | 28 |
| APIKEY 内部 | C(6,2) | 15 |
| 跨组 | 8×6 | 48 |
| **合计** | | **91** ✅ |

## 4. 四条 PREREQUISITE（§四 树）

| prerequisite | dependent | 父行 | 子行 |
|---|---|---:|---:|
| RBAC-D7 | RBAC-D6 | L63 | L64 |
| RBAC-D6 | APIKEY-D7 | L64 | L65 |
| RBAC-D7 | RBAC-D1 | L63 | L66 |
| RBAC-D7 | RBAC-D8 | L63 | L67 |

`RBAC-D7 → APIKEY-D7` 不存在（A20）。

## 5. 两条 RELATED（§三 去重）

| node_a | node_b | 证据行 |
|---|---|---:|
| APIKEY-D1 | APIKEY-D10 | L56 |
| APIKEY-D9 | RBAC-D8 | L53 |

## 6. 十条 UNCLASSIFIED（均含 RBAC-D7）

```
RBAC-D2, RBAC-D3, RBAC-D4, RBAC-D5,
APIKEY-D1, APIKEY-D2, APIKEY-D4, APIKEY-D7, APIKEY-D9, APIKEY-D10
```

## 7. 与 2.15.3 守恒对比

| 指标 | 2.15.3 | 2.15.4 | 一致 |
|---|---:|---:|---|
| 节点 | 14 | 14 | ✅ |
| 对 | 91 | 91 | ✅ |
| PREREQ | 4 | 4 | ✅ |
| RELATED | 2 | 2 | ✅ |
| UNCLASSIFIED | 10 | 10 | ✅ |
| NO_DECLARED | 75 | 75 | ✅ |
| 分组 | 28/15/48 | 28/15/48 | ✅ |

严格语法改造未改变合法权威源语义。

```
CANONICAL_PAIR_MATRIX = PASS
```
