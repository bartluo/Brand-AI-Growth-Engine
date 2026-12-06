# Stage 17 / RBAC P1 / Phase 2.11 — Decision DAG Validation

**PREVIOUS_HEAD**：1a75f3e
**验证方法**：Python Kahn 拓扑排序（一次性只读脚本）
**PREREQUISITE 边来源**：仅 Register 阻塞链（L60-68），不含 RELATED

---

## 一、正式 PREREQUISITE 边（4 条 — 阻塞链证据）

```text
("RBAC-D7", "RBAC-D1")     L66 图示
("RBAC-D7", "RBAC-D6")     L64 图示
("RBAC-D7", "RBAC-D8")     L67 图示
("RBAC-D6", "APIKEY-D7")   L65 + L54 关联矩阵（阻塞链明确）
```

---

## 二、Kahn 算法输入（可复现）

```python
# Phase 2.11 DAG — 仅阻塞链证据
nodes = [
    "RBAC-D1", "RBAC-D2", "RBAC-D3", "RBAC-D4", "RBAC-D5",
    "RBAC-D6", "RBAC-D7", "RBAC-D8",
    "APIKEY-D1", "APIKEY-D2", "APIKEY-D4",
    "APIKEY-D7", "APIKEY-D9", "APIKEY-D10",
]

edges = [
    ("RBAC-D7", "RBAC-D1"),
    ("RBAC-D7", "RBAC-D6"),
    ("RBAC-D7", "RBAC-D8"),
    ("RBAC-D6", "APIKEY-D7"),
]

# Kahn 算法
from collections import defaultdict, deque
indeg = defaultdict(int)
adj = defaultdict(list)
for u, v in edges:
    adj[u].append(v)
    indeg[v] += 1

levels = []
queue = deque(n for n in nodes if indeg[n] == 0)
visited = set()
while queue:
    level = []
    next_q = deque()
    for n in queue:
        if n in visited:
            continue
        visited.add(n)
        level.append(n)
        for m in adj[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                next_q.append(m)
    levels.append(level)
    queue = next_q

print(f"节点总数: {len(nodes)}")
print(f"边总数: {len(edges)}")
print(f"环检测: {'存在' if len(visited) < len(nodes) else '不存在'}")
print(f"无法排序节点: {set(nodes) - visited}")
for i, lvl in enumerate(levels):
    print(f"Level {i} ({len(lvl)}): {sorted(lvl)}")
```

---

## 三、实际执行输出

```
节点总数: 14
边总数: 4
环检测: 不存在 ✅
无法排序节点: set()
Level 0 (10): ['APIKEY-D1', 'APIKEY-D10', 'APIKEY-D2', 'APIKEY-D4', 'APIKEY-D9',
               'RBAC-D2', 'RBAC-D3', 'RBAC-D4', 'RBAC-D5', 'RBAC-D7']
Level 1 (3):  ['RBAC-D1', 'RBAC-D6', 'RBAC-D8']
Level 2 (1):  ['APIKEY-D7']
```

---

## 四、拓扑层级（保守版）

| Level | 决策 | 数量 | 性质 |
|---|---|---|---|
| **Level 0** | RBAC-D2, RBAC-D3, RBAC-D4, RBAC-D5, **RBAC-D7** ⭐, APIKEY-D1, APIKEY-D2, APIKEY-D4, **APIKEY-D9**, **APIKEY-D10** | **10** | 无前置 — 可先行签署（注意：APIKEY-D9 保守放在 Level 0，因为 Register 只写 RELATED RBAC-D8；如果业务确认 D9 需要 D8 → 移到 Level 2）|
| **Level 1** | RBAC-D1, RBAC-D6, RBAC-D8 | **3** | 前置 RBAC-D7 |
| **Level 2** | APIKEY-D7 | **1** | 前置 RBAC-D6 |

**Level 0 与 Phase 2.10 的差异**：
- Phase 2.10：Level 0（8 项，含 D7）；Level 1（3 项）；Level 2（2 项 D7/D9 保守前置）；Level 3（APIKEY-D10）
- Phase 2.11：Level 0（**10 项** — APIKEY-D9 和 APIKEY-D10 从 Level 2/3 移回 Level 0）；Level 1（3 项）；Level 2（1 项）
- **差异原因**：Phase 2.11 不再将 RELATED 保守转为 PREREQUISITE。APIKEY-D9 与 D8 是 RELATED，APIKEY-D10 与 D1 是 RELATED，都不构成前置。

---

## 五、GRAPH_VALIDATION vs BUSINESS_DEPENDENCY_AUTHORIZATION

| 项 | Phase 2.11 结果 |
|---|---|
| **GRAPH_VALIDATION**（算法验证） | ✅ **通过** — 14 节点 4 边无环，拓扑排序成功 |
| **BUSINESS_DEPENDENCY_AUTHORIZATION**（业务授权） | ⚠️ **PENDING** — 算法只证明给定输入图无环，不证明输入关系本身获得业务授权。D7 "所有决策的前提" 歧义未解决 |

二者分离，不得合并。

---

## 六、尚未确认的依赖（Phase 2.11 标记）

| 关系 | 当前状态 | 需谁确认 | 业务影响 |
|---|---|---|---|
| RBAC-D7 是否前置 APIKEY-D1/D2/D4/D9/D10 | **PREREQUISITE_PENDING_CONFIRMATION** | 架构+产品负责人 | 如果是 → 这些决策需等 D7 签署 |
| RBAC-D7 是否前置 D2/D3/D4/D5 | **PREREQUISITE_PENDING_CONFIRMATION** | 架构负责人 | 如果是 → Team 跨组织/混合授权需等 D7 |
| RBAC-D8 是否 PREREQUISITE APIKEY-D9 | **RELATED**（Phase 2.11 保守处理）| 安全负责人 | 如果改为 PREREQUISITE → APIKEY-D9 移到 Level 2 |

---

**— 文档结束 —**
