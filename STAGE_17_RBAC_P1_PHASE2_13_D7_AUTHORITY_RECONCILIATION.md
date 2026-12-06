# Stage 17 / RBAC P1 / Phase 2.13 — D7 Authority Reconciliation

**PREVIOUS_HEAD**：868b619
**权威文件**：BUSINESS_DECISION_REGISTER.md（HEAD=b1bcaea）
**日期**：2026-12-06
**核心问题**：Register 原文三处声明互相冲突

---

## D7 原始声明（Register 三处）

### 声明 1：L63 标题行（最顶层）

```text
RBAC-D7 三层权限分类（所有决策的前提）
```

文字暗示 D7 前置**全部 13 项其他决策**。

### 声明 2：L64-68 阻塞链图示（最具体）

```text
RBAC-D7 三层权限分类（所有决策的前提）
  ├─ RBAC-D6 api_key.manage 作用域明确
  │     └─ APIKEY-D7 create_key 创建者权限校验（前置 D6）
  ├─ RBAC-D1 org_admin 继承规则
  └─ RBAC-D8 无 brand_id fail-closed
```

只展开 3 条前置边：D7→D1, D7→D6, D7→D8。

**未展开**：D2/D3/D4/D5 + APIKEY-D1/D2/D4/D9/D10。

### 声明 3：L46-59 关联矩阵（完整但只列 RELATED）

```text
RBAC-D7 | RBAC-D1, D6, D8
```

只列 3 项 RELATED — 与阻塞链展开的 3 条一致。

---

## 三处声明冲突分析

| 维度 | L63 文字声明 | 阻塞链 L64-68 | 关联矩阵 L46-59 |
|---|---|---|---|
| 覆盖范围 | 所有 13 项 | 3 项（D1/D6/D8）| 3 项（D1/D6/D8）|
| 前置还是关联 | 文字暗示前置 | 明确 → 前置 | 只写 RELATED |
| 覆盖一致性 | **与 2+3 冲突** | ✅ 一致 | ✅ 一致（与阻塞链覆盖的 3 项相同）|

**Phase 2.13 结论**：L63 的"所有决策的前提" 是**草稿性或泛化性表达**。阻塞链和关联矩阵的**覆盖范围一致**（都是 D1/D6/D8），更具体。

---

## Phase 2.8 → 2.13 各阶段 D7 处理

| 阶段 | HEAD | D7 范围 | 证据来源 | 错误 |
|---|---|---|---|---|
| 2.8 | b6e3bbd | 未明确 | — | — |
| 2.9 | 23f88e8 | 未明确 | — | — |
| 2.10 | 1a75f3e | 阻塞链 + 关联矩阵 | Register | ✅ 正确 |
| 2.11 | 524c3f7 | 阻塞链 4 条 | Register 阻塞链 | ✅ 正确 |
| 2.12 | 868b619 | 9 UNCLASSIFIED（错误登记 RELATED）| 人为推断 | ❌ 扩展了 RELATED |
| **2.13** | 待定 | **阻塞链 3 前置 + 关联矩阵 1 RELATED + 8 UNCLASSIFIED** | Register 三处声明交叉验证 | ✅ **正确** |

---

## 历史 Git 版本追溯

`git log -p -- BUSINESS_DECISION_REGISTER.md` 未发现 D7 定义在 b1bcaea（Phase 2.6）之后有任何变更。Register b1bcaea 是**唯一权威版本**。

---

## Phase 2.13 权威解释

**权威层次**（当三处声明冲突时的优先级）：

1. **阻塞链图示**（L64-68）— 最具体的依赖箭头
2. **关联矩阵**（L46-59）— 完整的关联声明
3. **标题行文字**（L63）— 泛化性表达

**按此优先级**：
- D7 正式 PREREQUISITE：D1, D6, D8（阻塞链 → 箭头）
- D7 正式 RELATED：D5（关联矩阵 L50）
- D7 UNCLASSIFIED：D2, D3, D4, APIKEY-D1, APIKEY-D2, APIKEY-D4, APIKEY-D9, APIKEY-D10（阻塞链未展开 + 关联矩阵未声明）

---

## 最终 D7 权威关系

| D7 ↔ | Register 阻塞链 | Register 关联矩阵 | Phase 2.13 最终分类 |
|---|---|---|---|
| RBAC-D1 | ✅ D7→D1（箭头）| ✅ RELATED | **PREREQUISITE**（优先级 1）|
| RBAC-D6 | ✅ D7→D6（箭头）| ✅ RELATED | **PREREQUISITE** |
| RBAC-D8 | ✅ D7→D8（箭头）| ✅ RELATED | **PREREQUISITE** |
| RBAC-D5 | — | ✅ RELATED | **RELATED**（优先级 2）|
| RBAC-D2 | — | ❌ 未声明 | **UNCLASSIFIED** |
| RBAC-D3 | — | ❌ 未声明 | **UNCLASSIFIED** |
| RBAC-D4 | — | ❌ 未声明 | **UNCLASSIFIED** |
| APIKEY-D1 | — | ❌ 未声明 | **UNCLASSIFIED** |
| APIKEY-D2 | — | ❌ 未声明 | **UNCLASSIFIED** |
| APIKEY-D4 | — | ❌ 未声明 | **UNCLASSIFIED** |
| APIKEY-D9 | — | ❌ 未声明 | **UNCLASSIFIED** |
| APIKEY-D10 | — | ❌ 未声明 | **UNCLASSIFIED** |

---

**— 文档结束 —**
