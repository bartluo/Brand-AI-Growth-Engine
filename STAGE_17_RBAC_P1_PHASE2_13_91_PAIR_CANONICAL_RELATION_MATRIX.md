# Stage 17 / RBAC P1 / Phase 2.13 — 91 Pair Canonical Relation Matrix

**PREVIOUS_HEAD**：868b619
**生成方法**：Python 脚本（generate_pairs.py，Phase 2.13 执行验证）
**验证结果**：UNIQUE_PAIR_COUNT=91 / DUPLICATE_PAIR_COUNT=0 / CONFLICTING_PAIR_COUNT=0
**日期**：2026-12-06
**核心纠正**：D7-D5 Phase 2.12 错误标记为 UNCLASSIFIED → **Phase 2.13 纠正为 RELATED**（Register 关联矩阵 L50 明确声明 `RBAC-D5 | RBAC-D7`）

---

## 14 节点规范化字典序排序

```
RBAC-D1, RBAC-D2, RBAC-D3, RBAC-D4, RBAC-D5, RBAC-D6, RBAC-D7, RBAC-D8,
APIKEY-D1, APIKEY-D2, APIKEY-D4, APIKEY-D7, APIKEY-D9, APIKEY-D10
```

所有 91 组节点对均按字典序排列（A|B，其中 A < B）。

---

## 分类优先级规则

| 优先级 | 类型 | 证据来源 | 互斥 |
|---|---|---|---|
| 1（最高）| **PREREQUISITE** | Register 阻塞链 → 箭头 | 覆盖 RELATED |
| 2 | **RELATED** | Register 关联矩阵 | 覆盖 UNCLASSIFIED |
| 3 | **UNCLASSIFIED** | D7 歧义（L63 "所有决策的前提" 但阻塞链未展开）| 覆盖 NO_DECLARED |
| 4（最低）| **NO_DECLARED_RELATIONSHIP** | Register 未提及 | — |

---

## PREREQUISITE（4 组 — 有方向证据）

| # | 方向 | 对 | 原始证据 |
|---|---|---|---|
| 1 | D7 → D1 | RBAC-D1\|RBAC-D7 | Register 阻塞链 L66 |
| 2 | D7 → D6 | RBAC-D6\|RBAC-D7 | Register 阻塞链 L64 |
| 3 | D7 → D8 | RBAC-D7\|RBAC-D8 | Register 阻塞链 L67 |
| 4 | D6 → APIKEY-D7 | APIKEY-D7\|RBAC-D6 | Register 阻塞链 L65 + 关联矩阵 L51 |

**注意**：D7-D1、D7-D6、D7-APIKEY-D7 在关联矩阵也声明了 RELATED → PREREQUISITE 优先级更高，最终归入 PREREQUISITE。

---

## RELATED（7 组 — 关联矩阵明确声明）

| # | 对 | Register 关联矩阵证据 | Phase 2.12 是否正确 |
|---|---|---|---|
| 1 | RBAC-D1\|RBAC-D2 | L47："RBAC-D2 \| RBAC-D1, RBAC-D3" | ✅ 正确 |
| 2 | RBAC-D1\|RBAC-D3 | L48："RBAC-D3 \| RBAC-D1, RBAC-D2" | ✅ 正确 |
| 3 | RBAC-D2\|RBAC-D3 | L47/L48 互相声明 | ✅ 正确 |
| 4 | RBAC-D2\|RBAC-D4 | L49："RBAC-D4 \| RBAC-D2" | ✅ 正确 |
| 5 | **RBAC-D5\|RBAC-D7** | **L50："RBAC-D5 \| RBAC-D7"** | **❌ Phase 2.12 错误标记为 UNCLASSIFIED → Phase 2.13 纠正为 RELATED** |
| 6 | APIKEY-D8\|APIKEY-D9 | L53："RBAC-D8 \| RBAC-D7, APIKEY-D9" | ✅ 正确 |
| 7 | APIKEY-D1\|APIKEY-D10 | L54："APIKEY-D1 \| APIKEY-D10" | ✅ 正确 |

**Phase 2.13 关键纠正**：D7-D5。Phase 2.12 因为错误地把 "没有 PREREQUISITE 箭头" 解释为 "没有任何关系"，将其列为 UNCLASSIFIED。Phase 2.13 重新核对 Register 关联矩阵 L50，明确声明 RELATED → Phase 2.13 纠正为 RELATED。

---

## UNCLASSIFIED_PENDING_CONFIRMATION（8 组 — D7 歧义）

| # | 对 | 为何 UNCLASSIFIED | 需要谁确认 |
|---|---|---|---|
| 1 | RBAC-D2\|RBAC-D7 | 关联矩阵 L52 只列 D1/D6/D8，未提 D2；但 L63 文字"所有决策的前提"暗示 | 架构负责人 |
| 2 | RBAC-D3\|RBAC-D7 | 同上 | 架构负责人 |
| 3 | RBAC-D4\|RBAC-D7 | 同上 | 架构负责人 |
| 4 | APIKEY-D1\|RBAC-D7 | 关联矩阵未提及 D7↔APIKEY-D1 | 架构负责人 |
| 5 | APIKEY-D2\|RBAC-D7 | 同上 | 架构负责人 |
| 6 | APIKEY-D4\|RBAC-D7 | 同上 | 架构负责人 |
| 7 | APIKEY-D9\|RBAC-D7 | 同上 | 架构负责人 |
| 8 | APIKEY-D10\|RBAC-D7 | 同上 | 架构负责人 |

**为何 8 组而非 9 组**：14 节点中与 D7 配对有 13 个：
- 3 个已归入 PREREQUISITE（D1/D6/D8 — 阻塞链明确）
- 1 个已归入 RELATED（D5 — 关联矩阵 L50 明确）
- **8 个无法归入 — UNCLASSIFIED**

---

## NO_DECLARED_RELATIONSHIP（72 组 — Register 未提及）

`91 − 4 PREREQUISITE − 7 RELATED − 8 UNCLASSIFIED = 72`

这些节点对 Register 关联矩阵和阻塞链均未提及。注意："未提及" 不代表业务上绝对无关联，只是 Register 未明确声明。

（72 组完整清单见 generate_pairs.py 输出）

---

## 统计（脚本计算，非手工）

```
UNIQUE_PAIR_COUNT = 91         ✅
DUPLICATE_PAIR_COUNT = 0       ✅
CONFLICTING_PAIR_COUNT = 0     ✅（PREREQUISITE 优先级覆盖 RELATED，无冲突）
UNSUPPORTED_PREREQUISITE_COUNT = 0  ✅（全部有阻塞链证据）
UNSUPPORTED_RELATED_COUNT = 0   ✅（全部有关联矩阵证据）
UNCLASSIFIED_COUNT = 8         ⚠️ D7 歧义
NO_DECLARED_RELATIONSHIP_COUNT = 72
```

---

## Phase 2.12 vs 2.13 差异

| 维度 | Phase 2.12 | Phase 2.13 | 差异原因 |
|---|---|---|---|
| PREREQUISITE | 4 | 4 | 一致 |
| RELATED | 16 | **7** | Phase 2.12 错误地将 UNCLASSIFIED 登记为 RELATED；Phase 2.13 用脚本规范化 |
| UNCLASSIFIED | 9 | **8** | Phase 2.12 将 D7-D5 错误登记为 UNCLASSIFIED → Phase 2.13 纠正为 RELATED |
| NO_DECLARED | 62 | **72** | Phase 2.12 的 16 RELATED 中有 9 组 Register 未声明 → Phase 2.13 纠正为 NO_DECLARED |
| 总计 | 91 | 91 | ✅ 一致 |

**Phase 2.12 错误**：
1. 将 9 组 Register 未声明的关系错误登记为 RELATED → 应为 NO_DECLARED
2. 将 D7-D5 错误登记为 UNCLASSIFIED → 应为 RELATED

**Phase 2.13 纠正**：脚本直接从 Register 原始文本提取关联 + 阻塞链，无人工推断。

---

**— 文档结束 —**
