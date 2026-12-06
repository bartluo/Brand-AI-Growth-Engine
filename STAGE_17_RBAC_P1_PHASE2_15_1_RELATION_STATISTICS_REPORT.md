# Stage 17 / RBAC P1 / Phase 2.15.1 — Relation Statistics Report

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |

---

## 0. 分类统计

| 类型 | 数量 | 占比 | Phase 2.15 对比 |
|---|---|---|---|
| **PREREQUISITE** | **4** | 4.4% | 数量相同（4），但 D6→APIKEY-D7 方向纠正 |
| **RELATED** | **2** | 2.2% | 减少 1 条（APIKEY-D7↔D6 被 PREREQUISITE 覆盖） |
| **UNCLASSIFIED** | **10** | 11.0% | 增加 1 条（D7↔APIKEY-D7 歧义纳入） |
| **NO_DECLARED** | **75** | 82.4% | 数量相同（75） |
| **合计** | **91** | 100% | C(14,2) 数学自洽 ✓ |

---

## 1. PREREQUISITE 方向分布

| 方向 | 数量 | 占比 |
|---|---|---|
| 一级（D7 直接子节点） | 3 | 75% |
| 二级（D6 的子节点） | 1 | 25% |
| **合计** | **4** | 100% |

所有 PREREQUISITE 都在阻塞链上，形成以 D7 为根的树：

```
D7
├── D6 → APIKEY-D7
├── D1
└── D8
```

---

## 2. 节点关联度

### 2.1 被声明次数（PREREQUISITE + RELATED 中的出现次数）

| 节点 | PREREQUISITE 中 | RELATED 中 | 合计 | 说明 |
|---|---|---|---|---|
| **RBAC-D7** | 3（作为 prerequisite） | 0 | **3** | 阻塞链根节点，3 个直接子节点 |
| **RBAC-D6** | 2（prerequisite + dependent） | 0（关联 D7/APIKEY-D7 都被覆盖） | **2** | 一级节点 + APIKEY-D7 的父节点 |
| **RBAC-D1** | 1（dependent） | 0 | **1** | D7 直接子节点 |
| **RBAC-D8** | 1（dependent） | 1（关联 APIKEY-D9） | **2** | D7 直接子节点 + RELATED |
| **APIKEY-D7** | 1（dependent of D6） | 0（关联 D6 被覆盖） | **1** | D6 的二级子节点 |
| **APIKEY-D9** | 0 | 1（关联 D8） | **1** | RELATED |
| **APIKEY-D1** | 0 | 1（关联 D10） | **1** | RELATED |
| **APIKEY-D10** | 0 | 1（关联 D1） | **1** | RELATED |
| RBAC-D2 | 0 | 0 | **0** | — |
| RBAC-D3 | 0 | 0 | **0** | — |
| RBAC-D4 | 0 | 0 | **0** | — |
| RBAC-D5 | 0 | 0 | **0** | — |
| APIKEY-D2 | 0 | 0 | **0** | — |
| APIKEY-D4 | 0 | 0 | **0** | — |

### 2.2 UNCLASSIFIED 中的节点分布

所有 10 个 UNCLASSIFIED 对都包含 D7，其他节点各出现一次：D2/D3/D4/D5/APIKEY-D1/D2/D4/D7/D9/D10。

---

## 3. §三 关联矩阵覆盖分析

| 指标 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|
| 原始 RELATED 条数 | 6 | 6 |
| 被 PREREQUISITE 覆盖 | 3 | **4**（多了 APIKEY-D7↔D6） |
| 最终保留 RELATED | 3 | **2** |
| 去重损失 | 0 | 0 |
| 双节点验证通过 | 6 | 6 |

---

## 4. §四 阻塞链覆盖分析

| 指标 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|
| 解析出的边数 | 4 | 4 |
| 一级边（D7→X） | 4（含错误 D7→APIKEY-D7） | 3（D7→D6, D7→D1, D7→D8） |
| 二级边（非 D7→X） | 0 | **1**（D6→APIKEY-D7） |
| 方向错误 | 1 | **0** |
| box-drawing 语义利用 | 否（用空白缩进） | 是（用 `│` 计数） |

---

## 5. Phase 2.14 → 2.15 → 2.15.1 三版对比

| 维度 | Phase 2.14（硬编码） | Phase 2.15（缩进错误） | Phase 2.15.1（box-drawing 修正） |
|---|---|---|---|
| 关系来源 | 硬编码常量 | Register 缩进解析 | Register box-drawing 语义 |
| PREREQUISITE 数 | 4 | 4 | 4 |
| ↳ D6→APIKEY-D7 | ✓（人工推断方向） | ✗（错误方向 D7→APIKEY-D7） | ✓（box-drawing 机械恢复） |
| RELATED 数 | 2 | 3 | 2 |
| UNCLASSIFIED 数 | 9 | 9 | 10 |
| NO_DECLARED | 75 | 75 | 75 |
| 断言数量 | 15 | 15 | 15 |
| 测试数量 | ~20 | 20 | 23 |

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

**报告时间戳**: 2026-12-06
