# Phase 2.15.2 — Canonical 91-Pair Relation Matrix

**生成时间**：2025-07-02  
**权威节点**：动态提取自 `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`  
**节点数**：14 → C(14,2) = **91 对**

## 节点列表（按字典序）

| # | 节点 | 分类 |
|---|---|---|
| 1 | APIKEY-D1 | APIKEY |
| 2 | APIKEY-D10 | APIKEY |
| 3 | APIKEY-D2 | APIKEY |
| 4 | APIKEY-D4 | APIKEY |
| 5 | APIKEY-D7 | APIKEY |
| 6 | APIKEY-D9 | APIKEY |
| 7 | RBAC-D1 | RBAC |
| 8 | RBAC-D2 | RBAC |
| 9 | RBAC-D3 | RBAC |
| 10 | RBAC-D4 | RBAC |
| 11 | RBAC-D5 | RBAC |
| 12 | RBAC-D6 | RBAC |
| 13 | RBAC-D7 | RBAC |
| 14 | RBAC-D8 | RBAC |

## 分类定义（互斥）

| 分类 | 含义 | 条件 |
|---|---|---|
| **PREREQUISITE** | 有向前置依赖 | §四 树直接父子关系 |
| **RELATED** | 明确双向关联 | §三 关联矩阵非空 cell |
| **JOINT_DECISION** | 共同决策 | （未出现） |
| **UNCLASSIFIED_PENDING_CONFIRMATION** | 含义歧义 | D7 的 "所有决策的前提" vs 树只展开 4 子节点 |
| **NO_DECLARED_RELATIONSHIP** | Register 全文无声明 | PREREQUISITE + RELATED + UNCLASSIFIED 均不适用 |

## 91 对矩阵（分类 + 方向 + 来源）

### PREREQUISITE（4 条 — 有向）

| # | 对 | 方向 | 来源 |
|---|---|---|---|
| 1 | RBAC-D7 → RBAC-D6 | 有向 | §四 L63→L64 父子 |
| 2 | RBAC-D6 → APIKEY-D7 | 有向 | §四 L64→L65 父子 |
| 3 | RBAC-D7 → RBAC-D1 | 有向 | §四 L63→L66 父子 |
| 4 | RBAC-D7 → RBAC-D8 | 有向 | §四 L63→L67 父子 |

### RELATED（2 条 — 双向）

| # | 对 | 方向 | 来源 |
|---|---|---|---|
| 1 | APIKEY-D1 ↔ APIKEY-D10 | 双向 | §三 L56 |
| 2 | APIKEY-D9 ↔ RBAC-D8 | 双向 | §三 L53 |

### UNCLASSIFIED_PENDING_CONFIRMATION（10 条 — D7 歧义对子）

| # | 对 | 歧义原因 | 来源 |
|---|---|---|---|
| 1 | RBAC-D7 ↔ RBAC-D2 | L63 "所有决策的前提" vs 树只展开 4 子 | L63 |
| 2 | RBAC-D7 ↔ RBAC-D3 | 同上 | L63 |
| 3 | RBAC-D7 ↔ RBAC-D4 | 同上 | L63 |
| 4 | RBAC-D7 ↔ RBAC-D5 | 同上 | L63 |
| 5 | RBAC-D7 ↔ APIKEY-D1 | 同上 | L63 |
| 6 | RBAC-D7 ↔ APIKEY-D2 | 同上 | L63 |
| 7 | RBAC-D7 ↔ APIKEY-D4 | 同上 | L63 |
| 8 | RBAC-D7 ↔ APIKEY-D7 | 同上 | L63 |
| 9 | RBAC-D7 ↔ APIKEY-D9 | 同上 | L63 |
| 10 | RBAC-D7 ↔ APIKEY-D10 | 同上 | L63 |

### NO_DECLARED_RELATIONSHIP（75 条）

Register 全文（§三 关联矩阵 + §四 阻塞链）未出现明确声明。详见 `RELATION_EVIDENCE_REGISTER.md`。

## 统计汇总

| 分类 | 数量 | 互斥验证 |
|---|---:|---|
| PREREQUISITE | 4 | 有向 |
| RELATED | 2 | 双向 |
| JOINT_DECISION | 0 | — |
| UNCLASSIFIED_PENDING_CONFIRMATION | 10 | — |
| NO_DECLARED_RELATIONSHIP | 75 | — |
| **合计** | **91** | ✅ 4+2+0+10+75 = 91 |

## 分组统计（Phase 2.15.1 错误 = 99 → Phase 2.15.2 修正为 91）

| 分组 | 公式 | 组合数 |
|---|---|---:|
| RBAC 内部 | C(8, 2) | 28 |
| APIKEY 内部 | C(6, 2) | 15 |
| RBAC × APIKEY | 8 × 6 | 48 |
| **合计** | — | **91** ✅ |

## D7 歧义说明

`RBAC-D7 ↔ *` 的 10 条 UNCLASSIFIED 不是自动视为 PREREQUISITE：

- Register L63 写"三层权限分类（所有决策的前提）"
- 但 §四 树只展开 4 个直接子节点（D1, D6, D8 + APIKEY-D7 孙节点）
- 不能自行扩大 D7 作用域为全部 14 节点
- 业务方尚未签署决策 → UNCLASSIFIED_PENDING_CONFIRMATION

```
RBAC_D7_SCOPE = AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION = NOT_SIGNED
```
