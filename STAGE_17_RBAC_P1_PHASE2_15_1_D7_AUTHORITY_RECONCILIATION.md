# Stage 17 / RBAC P1 / Phase 2.15.1 — D7 Authority Reconciliation

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |

---

## 0. 执行摘要

RBAC-D7 在 Register L63 被声明为"所有决策的前提"，但 §四 阻塞链仅展开了 4 个直接子节点（D6/D1/D8 + APIKEY-D7 通过 D6 二级关联）。这个冲突导致 **10 个涉及 D7 的 pair** 无法被机械分类为 PREREQUISITE 或 RELATED，保留为 UNCLASSIFIED_PENDING_CONFIRMATION。

Phase 2.15.1 的 box-drawing 修正恢复了 D6→APIKEY-D7 二级边，使阻塞链覆盖更完整，但 D7 的泛化声明 vs 阻塞链展开范围的冲突**仍然存在**。

---

## 1. D7 在 Register 中的声明

### 1.1 §三 关联矩阵中 D7 的直接关联

| 行 | 原文 | D7 关联节点 |
|---|---|---|
| L50 | `| RBAC-D7 三层权限分类 | RBAC-D1 继承规则, RBAC-D6 api_key.manage 作用域明确, RBAC-D8 fail-closed |` | D1, D6, D8 |

### 1.2 §四 阻塞链中 D7 的子节点（Phase 2.15.1 修正后）

```
L63: RBAC-D7 三层权限分类（所有决策的前提）   ← 根节点 level 0
L64:   ├─ RBAC-D6 api_key.manage ...          ← level 1
L65:   │     └─ APIKEY-D7 create_key ...      ← level 2（D6 的子节点）
L66:   ├─ RBAC-D1 org_admin 继承规则          ← level 1
L67:   └─ RBAC-D8 无 brand_id fail-closed     ← level 1
```

阻塞链声明的 D7 直接子节点：**D6, D1, D8**（3 个一级节点）
阻塞链声明的 D7 间接子节点：**APIKEY-D7**（通过 D6 二级关联）

### 1.3 关联矩阵 vs 阻塞链覆盖对比

| D7 关联节点 | 关联矩阵声明 | 阻塞链声明 | 最终分类 |
|---|---|---|---|
| D1 | ✓ L50 | ✓ L66 | **PREREQUISITE**（D7→D1） |
| D6 | ✓ L50 | ✓ L64 | **PREREQUISITE**（D7→D6） |
| D8 | ✓ L50 | ✓ L67 | **PREREQUISITE**（D7→D8） |
| APIKEY-D7 | ✗ 未直接声明 | ✓ L65（通过 D6 间接） | **PREREQUISITE**（D6→APIKEY-D7，二级） |

---

## 2. D7 未覆盖的关联节点（UNCLASSIFIED 来源）

以下 10 个涉及 D7 的 pair 未被 PREREQUISITE 或 RELATED 直接覆盖：

| # | Pair | 关联矩阵有无 | 阻塞链有无 | 最终分类 | 歧义原因 |
|---|---|---|---|---|---|
| 1 | D7 ↔ D2 | ✗ | ✗ | **UNCLASSIFIED** | D2 未被阻塞链展开 |
| 2 | D7 ↔ D3 | ✗ | ✗ | **UNCLASSIFIED** | D3 未被阻塞链展开 |
| 3 | D7 ↔ D4 | ✗ | ✗ | **UNCLASSIFIED** | D4 未被阻塞链展开 |
| 4 | D7 ↔ D5 | ✗ | ✗ | **UNCLASSIFIED** | D5 未被阻塞链展开 |
| 5 | D7 ↔ APIKEY-D1 | ✗（APIKEY-D1 关联 D10） | ✗ | **UNCLASSIFIED** | APIKEY-D1 未被阻塞链展开 |
| 6 | D7 ↔ APIKEY-D2 | ✗ | ✗ | **UNCLASSIFIED** | APIKEY-D2 未被阻塞链展开 |
| 7 | D7 ↔ APIKEY-D4 | ✗（L55 "—"） | ✗ | **UNCLASSIFIED** | APIKEY-D4 明确"无关联"但被 L63 泛化覆盖 → 反向歧义 |
| 8 | D7 ↔ APIKEY-D7 | ✗（APIKEY-D7 关联 D6） | 间接（D6→APIKEY-D7） | **UNCLASSIFIED** | APIKEY-D7 通过 D6 间接关联，但 D7→APIKEY-D7 未直接声明 |
| 9 | D7 ↔ APIKEY-D9 | ✗（APIKEY-D9 关联 D8） | ✗ | **UNCLASSIFIED** | APIKEY-D9 未被阻塞链展开 |
| 10 | D7 ↔ APIKEY-D10 | ✗（APIKEY-D10 关联 D1） | ✗ | **UNCLASSIFIED** | APIKEY-D10 未被阻塞链展开 |

---

## 3. Phase 2.15 → 2.15.1 D7 覆盖变化

| 维度 | Phase 2.15 | Phase 2.15.1 | 变化 |
|---|---|---|---|
| D7 直接子节点（阻塞链） | 4（D6, APIKEY-D7, D1, D8 — 含错误） | 3（D6, D1, D8 — 正确） | APIKEY-D7 降级为二级 |
| D7 间接子节点 | 0 | 1（APIKEY-D7 通过 D6） | 新增 |
| D7↔APIKEY-D7 分类 | RELATED（因 Phase 2.15 错误把 APIKEY-D7 判为 D7 直接子节点） | **UNCLASSIFIED**（Phase 2.15.1 纠正后 D7→APIKEY-D7 未被直接声明） | 从 RELATED → UNCLASSIFIED |
| UNCLASSIFIED 总数 | 9 | 10 | +1（D7↔APIKEY-D7） |

---

## 4. D7 歧义本质

```
L63 泛化声明："RBAC-D7 三层权限分类（所有决策的前提）"
    ↓
    D7 应该关联所有 14 节点？
    ↓
    但阻塞链只展开了 4 个子节点
    ↓
    关联矩阵只直接列出 D1/D6/D8 三个
    ↓
    → 歧义：D7 的真实范围是什么？
```

**歧义未被业务方裁决**: `D7_BUSINESS_DECISION=NOT_SIGNED`

---

## 5. 消除歧义的两种路径

| 路径 | 行动 | 影响 |
|---|---|---|
| **窄范围** | L63 "所有决策的前提" 为夸张修辞，D7 实际只阻塞阻塞链展开的 4 个子节点 | UNCLASSIFIED 可缩小到 0，但需业务方签字 |
| **宽范围** | L63 字面理解，D7 阻塞所有 13 个其他节点 | UNCLASSIFIED 变成 PREREQUISITE，阻塞链需补全 |

**当前状态**: **保留歧义**，等待业务方确认。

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

**协调时间戳**: 2026-12-06
