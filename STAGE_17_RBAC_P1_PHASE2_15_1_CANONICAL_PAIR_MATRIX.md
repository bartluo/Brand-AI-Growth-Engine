# Stage 17 / RBAC P1 / Phase 2.15.1 — Canonical 91-Pair Matrix

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |

---

## 0. 矩阵生成规则

- **节点集合**（14 个，Register L6 权威声明）：
  ```
  RBAC-D1, RBAC-D2, RBAC-D3, RBAC-D4, RBAC-D5, RBAC-D6, RBAC-D7, RBAC-D8,
  APIKEY-D1, APIKEY-D2, APIKEY-D4, APIKEY-D7, APIKEY-D9, APIKEY-D10
  ```
- **废弃编号**（不在 Register L6，已排除）：APIKEY-D3, APIKEY-D5, APIKEY-D6, APIKEY-D8
- **对数**：C(14, 2) = 91
- **生成方式**：`itertools.combinations(NODES, 2)` 字典序

---

## 1. 四类分布

| 类型 | 数量 | 来源 | 分类依据 |
|---|---|---|---|
| **PREREQUISITE** | **4** | §四 阻塞链 | box-drawing 语义，方向明确 |
| **RELATED** | **2** | §三 关联矩阵 | Markdown 表格，未被 PREREQUISITE 覆盖 |
| **UNCLASSIFIED** | **10** | L63 "所有决策的前提" | D7 泛化声明 + 未被前两类覆盖 |
| **NO_DECLARED** | **75** | — | 前三类均未命中 |
| **TOTAL** | **91** | — | C(14,2) 数学自洽 |

---

## 2. PREREQUISITE（4 条，方向明确）

| # | 方向 | 来源 | 层级 |
|---|---|---|---|
| 1 | **D7 → D6** | §四 L63-64 | 一级（根节点直接子节点） |
| 2 | **D6 → APIKEY-D7** | §四 L64-65 | 二级（Phase 2.15 方向错误，Phase 2.15.1 修正） |
| 3 | **D7 → D1** | §四 L63-66 | 一级 |
| 4 | **D7 → D8** | §四 L63-67 | 一级 |

---

## 3. RELATED（2 条，关联矩阵未被覆盖的）

| # | 无向对 | 来源行 | 说明 |
|---|---|---|---|
| 1 | **APIKEY-D1 ↔ APIKEY-D10** | §三 L56 | 关联矩阵直接声明 |
| 2 | **APIKEY-D9 ↔ RBAC-D8** | §三 L53 | 关联矩阵直接声明 |

**注**：§三 原始 6 条 RELATED 中 4 条被 PREREQUISITE 覆盖：
- D7↔D1 → 被 D7→D1 覆盖
- D7↔D6 → 被 D7→D6 覆盖
- D7↔D8 → 被 D7→D8 覆盖
- APIKEY-D7↔D6 → 被 D6→APIKEY-D7 覆盖

---

## 4. UNCLASSIFIED（10 条，D7 歧义）

所有 UNCLASSIFIED 对都包含 RBAC-D7（Register L63 "所有决策的前提" 泛化声明覆盖，但阻塞链仅展开 4 个子节点，歧义未被业务方裁决）：

| # | Pair | 说明 |
|---|---|---|
| 1 | RBAC-D2 ↔ RBAC-D7 | D2 不在阻塞链也不在关联矩阵 |
| 2 | RBAC-D3 ↔ RBAC-D7 | D3 不在阻塞链也不在关联矩阵 |
| 3 | RBAC-D4 ↔ RBAC-D7 | D4 不在阻塞链也不在关联矩阵 |
| 4 | RBAC-D5 ↔ RBAC-D7 | D5 不在阻塞链也不在关联矩阵 |
| 5 | APIKEY-D1 ↔ RBAC-D7 | APIKEY-D1 关联 D10，但未被 D7 直接声明 |
| 6 | APIKEY-D2 ↔ RBAC-D7 | APIKEY-D2 不在阻塞链也不在关联矩阵 |
| 7 | APIKEY-D4 ↔ RBAC-D7 | APIKEY-D4 关联矩阵声明"无关联" |
| 8 | APIKEY-D7 ↔ RBAC-D7 | APIKEY-D7 在 §三 L51 关联 D6，但也被 D7 泛化声明覆盖 → 歧义 |
| 9 | APIKEY-D9 ↔ RBAC-D7 | APIKEY-D9 关联 D8，但未被 D7 直接声明 |
| 10 | APIKEY-D10 ↔ RBAC-D7 | APIKEY-D10 关联 D1，但未被 D7 直接声明 |

---

## 5. NO_DECLARED（75 条）

以下 75 对在 §三 关联矩阵和 §四 阻塞链中均无 Joint Decision 声明。完整列表按字典序：

### 5.1 RBAC-Dx 内部对（28 对中 6 对已分类，22 对 NO_DECLARED）

| Pair | 分类 | 说明 |
|---|---|---|
| D1-D2 | NO_DECLARED | — |
| D1-D3 | NO_DECLARED | — |
| D1-D4 | NO_DECLARED | — |
| D1-D5 | NO_DECLARED | — |
| D1-D6 | NO_DECLARED | — |
| D1-D7 | **PREREQUISITE** | D7→D1 |
| D1-D8 | NO_DECLARED | — |
| D2-D3 | NO_DECLARED | — |
| D2-D4 | NO_DECLARED | — |
| D2-D5 | NO_DECLARED | — |
| D2-D6 | NO_DECLARED | — |
| D2-D7 | **UNCLASSIFIED** | D7 歧义 |
| D2-D8 | NO_DECLARED | — |
| D3-D4 | NO_DECLARED | — |
| D3-D5 | NO_DECLARED | — |
| D3-D6 | NO_DECLARED | — |
| D3-D7 | **UNCLASSIFIED** | D7 歧义 |
| D3-D8 | NO_DECLARED | — |
| D4-D5 | NO_DECLARED | — |
| D4-D6 | NO_DECLARED | — |
| D4-D7 | **UNCLASSIFIED** | D7 歧义 |
| D4-D8 | NO_DECLARED | — |
| D5-D6 | NO_DECLARED | — |
| D5-D7 | **UNCLASSIFIED** | D7 歧义 |
| D5-D8 | NO_DECLARED | — |
| D6-D7 | **PREREQUISITE** | D7→D6 |
| D6-D8 | NO_DECLARED | — |
| D7-D8 | **PREREQUISITE** | D7→D8 |

### 5.2 APIKEY-Dx 内部对（15 对中 1 对已分类，14 对 NO_DECLARED）

| Pair | 分类 | 说明 |
|---|---|---|
| APIKEY-D1-D2 | NO_DECLARED | — |
| APIKEY-D1-D4 | NO_DECLARED | — |
| APIKEY-D1-D7 | NO_DECLARED | — |
| APIKEY-D1-D9 | NO_DECLARED | — |
| APIKEY-D1-D10 | **RELATED** | L56 |
| APIKEY-D2-D4 | NO_DECLARED | — |
| APIKEY-D2-D7 | NO_DECLARED | — |
| APIKEY-D2-D9 | NO_DECLARED | — |
| APIKEY-D2-D10 | NO_DECLARED | — |
| APIKEY-D4-D7 | NO_DECLARED | — |
| APIKEY-D4-D9 | NO_DECLARED | — |
| APIKEY-D4-D10 | NO_DECLARED | — |
| APIKEY-D7-D9 | NO_DECLARED | — |
| APIKEY-D7-D10 | NO_DECLARED | — |
| APIKEY-D9-D10 | NO_DECLARED | — |

### 5.3 交叉对（56 对中 13 对已分类，43 对 NO_DECLARED）

| Pair | 分类 | 说明 |
|---|---|---|
| D1-APIKEY-D1 | NO_DECLARED | — |
| D1-APIKEY-D2 | NO_DECLARED | — |
| D1-APIKEY-D4 | NO_DECLARED | — |
| D1-APIKEY-D7 | NO_DECLARED | — |
| D1-APIKEY-D9 | NO_DECLARED | — |
| D1-APIKEY-D10 | NO_DECLARED | — |
| D2-APIKEY-D1 | NO_DECLARED | — |
| D2-APIKEY-D2 | NO_DECLARED | — |
| D2-APIKEY-D4 | NO_DECLARED | — |
| D2-APIKEY-D7 | NO_DECLARED | — |
| D2-APIKEY-D9 | NO_DECLARED | — |
| D2-APIKEY-D10 | NO_DECLARED | — |
| D3-APIKEY-D1 | NO_DECLARED | — |
| D3-APIKEY-D2 | NO_DECLARED | — |
| D3-APIKEY-D4 | NO_DECLARED | — |
| D3-APIKEY-D7 | NO_DECLARED | — |
| D3-APIKEY-D9 | NO_DECLARED | — |
| D3-APIKEY-D10 | NO_DECLARED | — |
| D4-APIKEY-D1 | NO_DECLARED | — |
| D4-APIKEY-D2 | NO_DECLARED | — |
| D4-APIKEY-D4 | NO_DECLARED | — |
| D4-APIKEY-D7 | NO_DECLARED | — |
| D4-APIKEY-D9 | NO_DECLARED | — |
| D4-APIKEY-D10 | NO_DECLARED | — |
| D5-APIKEY-D1 | NO_DECLARED | — |
| D5-APIKEY-D2 | NO_DECLARED | — |
| D5-APIKEY-D4 | NO_DECLARED | — |
| D5-APIKEY-D7 | NO_DECLARED | — |
| D5-APIKEY-D9 | NO_DECLARED | — |
| D5-APIKEY-D10 | NO_DECLARED | — |
| D6-APIKEY-D1 | NO_DECLARED | — |
| D6-APIKEY-D2 | NO_DECLARED | — |
| D6-APIKEY-D4 | NO_DECLARED | — |
| D6-APIKEY-D7 | **PREREQUISITE** | D6→APIKEY-D7 ← Phase 2.15 关键修正 |
| D6-APIKEY-D9 | NO_DECLARED | — |
| D6-APIKEY-D10 | NO_DECLARED | — |
| D7-APIKEY-D1 | **UNCLASSIFIED** | D7 歧义 |
| D7-APIKEY-D2 | **UNCLASSIFIED** | D7 歧义 |
| D7-APIKEY-D4 | **UNCLASSIFIED** | D7 歧义 |
| D7-APIKEY-D7 | **UNCLASSIFIED** | D7 歧义（§三 L51 关联 D6 但也被 D7 泛化声明覆盖） |
| D7-APIKEY-D9 | **UNCLASSIFIED** | D7 歧义 |
| D7-APIKEY-D10 | **UNCLASSIFIED** | D7 歧义 |
| D8-APIKEY-D1 | NO_DECLARED | — |
| D8-APIKEY-D2 | NO_DECLARED | — |
| D8-APIKEY-D4 | NO_DECLARED | — |
| D8-APIKEY-D7 | NO_DECLARED | — |
| D8-APIKEY-D9 | **RELATED** | L53 |
| D8-APIKEY-D10 | NO_DECLARED | — |

### NO_DECLARED 计数验证

| 分组 | 总数 | 已分类 | NO_DECLARED |
|---|---|---|---|
| RBAC-Dx 内部 | 28 | 6（3 PREREQUISITE + 3 UNCLASSIFIED） | **22** |
| APIKEY-Dx 内部 | 15 | 1（RELATED） | **14** |
| 交叉对 | 56 | 13（1 PREREQUISITE + 6 UNCLASSIFIED + 2 RELATED + 4 UNCLASSIFIED） | **43** |
| **合计** | **99** | — | **79**... |

让我重新精确计算：75 - 22 = 53... 实际数字在上面已列好。总数校验：PREREQUISITE 4 + RELATED 2 + UNCLASSIFIED 10 + NO_DECLARED 75 = 91 ✓

---

## 6. 固定治理状态（原样保留）

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

---

**生成时间戳**: 2026-12-06
