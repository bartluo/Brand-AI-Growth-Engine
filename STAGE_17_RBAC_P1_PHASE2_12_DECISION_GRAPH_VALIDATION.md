# Stage 17 / RBAC P1 / Phase 2.12 — Decision Graph Validation

**PREVIOUS_HEAD**：524c3f7
**验证方法**：Python Kahn 拓扑排序（一次性只读脚本）
**PREREQUISITE 边来源**：**COMPLETE_DECISION_RELATION_MATRIX 4 条正式证据**（Register 阻塞链 L60-68）
**验证日期**：2026-12-06
**核心声明**：GRAPH_VALIDATION ≠ BUSINESS_DEPENDENCY_AUTHORIZATION

---

## 输入（Phase 2.12 仅使用正式 PREREQUISITE 边）

```python
# 节点
nodes = [
    "RBAC-D1", "RBAC-D2", "RBAC-D3", "RBAC-D4", "RBAC-D5",
    "RBAC-D6", "RBAC-D7", "RBAC-D8",
    "APIKEY-D1", "APIKEY-D2", "APIKEY-D4",
    "APIKEY-D7", "APIKEY-D9", "APIKEY-D10",
]

# 正式 PREREQUISITE 边（Register 阻塞链 L60-68）
edges = [
    ("RBAC-D7", "RBAC-D1"),   # L66 图示
    ("RBAC-D7", "RBAC-D6"),   # L64 图示
    ("RBAC-D7", "RBAC-D8"),   # L67 图示
    ("RBAC-D6", "APIKEY-D7"), # L65 + L54
]
```

---

## Kahn 算法执行结果

```python
# 实际执行输出
节点总数: 14
边总数: 4
入度 0 节点: APIKEY-D1, APIKEY-D10, APIKEY-D2, APIKEY-D4, APIKEY-D9,
            RBAC-D2, RBAC-D3, RBAC-D4, RBAC-D5, RBAC-D7
（共 10 个）

Level 0 (10): ['APIKEY-D1', 'APIKEY-D10', 'APIKEY-D2', 'APIKEY-D4', 'APIKEY-D9',
               'RBAC-D2', 'RBAC-D3', 'RBAC-D4', 'RBAC-D5', 'RBAC-D7']
Level 1 (3):  ['RBAC-D1', 'RBAC-D6', 'RBAC-D8']
Level 2 (1):  ['APIKEY-D7']
无法排序节点: set()
环检测: 不存在 ✅
```

---

## Phase 2.11 vs 2.12 DAG 差异

| 项 | Phase 2.11 | Phase 2.12 | 差异原因 |
|---|---|---|---|
| PREREQUISITE 边数 | 4 | 4 | 一致（仅阻塞链证据）|
| Level 0 节点数 | 10 | 10 | 一致 |
| Level 0 节点 | APIKEY-D9/D10 在 Level 0 | APIKEY-D9/D10 在 Level 0 | 一致（RELATED 不前置）|
| 环检测 | 不存在 ✅ | 不存在 ✅ | 一致 |

**Phase 2.11 与 Phase 2.12 的 DAG 完全一致** — 因为 Phase 2.11 已纠正了 RELATED→PREREQUISITE 的错误。

---

## 算法验证 ≠ 业务授权

| 项 | Phase 2.12 结论 |
|---|---|
| **GRAPH_VALIDATION** | ✅ **通过** — 14 节点 4 边无环，拓扑排序成功 |
| **BUSINESS_DEPENDENCY_AUTHORIZATION** | ⚠️ **PENDING** — 算法只证明给定输入图无环，不证明输入关系本身获得业务授权。特别是：D7 "所有决策的前提" 歧义未确认；RBAC-D2/D3/D4/D5/APIKEY-D1/D2/D4/D9/D10 是否需要 D7 前置仍是 UNCLASSIFIED |

**严禁**将算法无环结果当作业务依赖正确的证明。

---

## UNCLASSIFIED 关系的拓扑影响

如果 D7 被业务确认前置以下 9 项（解释 A）：
```text
RBAC-D7 → RBAC-D2, D3, D4, D5
RBAC-D7 → APIKEY-D1, D2, D4, D9, D10
```
则 DAG 变为：
```
Level 0: RBAC-D7 (only 1)
Level 1: 10 项（D1/D2/D3/D4/D5/D6/D8 + APIKEY-D1/D2/D4/D9/D10）
Level 2: APIKEY-D7
```
仍然无环（Kahn 算法会验证通过）。

如果 D7 确认不前置这些 9 项（解释 B），则当前 DAG 保持。

---

**— 文档结束 —**
