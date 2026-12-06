# Stage 17 / RBAC P1 / Phase 2.15.1 — Relation Evidence Register

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |

---

## 0. 概览

本文档登记 Phase 2.15.1 分类结果中**非 NO_DECLARED** 的 16 对关系的原文证据。所有证据来自 Register 权威文档，行号为 Register 中的物理行号。

**证据来源章节**：
- §三 关联矩阵（L50-56）— RELATED 原始来源
- §四 阻塞链（L63-67）— PREREQUISITE 原始来源
- L63 "所有决策的前提" — UNCLASSIFIED（D7 歧义）来源

---

## 1. PREREQUISITE 证据（4 条）

### P1: D7 → D6
| 字段 | 值 |
|---|---|
| 类型 | PREREQUISITE |
| 方向 | **RBAC-D7 → RBAC-D6** |
| 阻塞链行 | L63（父）→ L64（子） |
| 原文（L63） | `RBAC-D7 三层权限分类（所有决策的前提）` |
| 原文（L64） | `  ├─ RBAC-D6 api_key.manage 作用域明确` |
| box-drawing 层级 | level 0 → level 1 |
| 证据强度 | **强** — 直接父子层级 |

### P2: D6 → APIKEY-D7 （Phase 2.15.1 关键修正）
| 字段 | 值 |
|---|---|
| 类型 | PREREQUISITE |
| 方向 | **RBAC-D6 → APIKEY-D7** |
| 阻塞链行 | L64（父）→ L65（子） |
| 原文（L64） | `  ├─ RBAC-D6 api_key.manage 作用域明确` |
| 原文（L65） | `  │     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件）` |
| box-drawing 层级 | level 1（│=0） → level 2（│=1） |
| Phase 2.15 错误 | 把 L65 判为 level 1 → D7→APIKEY-D7 |
| Phase 2.15.1 修正 | `line.count('│') + 1 = 2` → level 2 → 父节点 RBAC-D6 |
| 证据强度 | **强** — box-drawing 符号明确指示二级层级 |

### P3: D7 → D1
| 字段 | 值 |
|---|---|
| 类型 | PREREQUISITE |
| 方向 | **RBAC-D7 → RBAC-D1** |
| 阻塞链行 | L63（父）→ L66（子） |
| 原文（L66） | `  ├─ RBAC-D1 org_admin 继承规则` |
| box-drawing 层级 | level 0 → level 1 |
| 证据强度 | **强** — 直接父子层级 |

### P4: D7 → D8
| 字段 | 值 |
|---|---|
| 类型 | PREREQUISITE |
| 方向 | **RBAC-D7 → RBAC-D8** |
| 阻塞链行 | L63（父）→ L67（子） |
| 原文（L67） | `  └─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全）` |
| box-drawing 层级 | level 0 → level 1 |
| 证据强度 | **强** — 直接父子层级 |

---

## 2. RELATED 证据（2 条）

### R1: APIKEY-D1 ↔ APIKEY-D10
| 字段 | 值 |
|---|---|
| 类型 | RELATED |
| 无向对 | **APIKEY-D1 ↔ APIKEY-D10** |
| 关联矩阵行 | L56 |
| 原文（L56） | `| APIKEY-D1 api_key.view | APIKEY-D10 api_key 品牌视图 |` |
| 是否被 PREREQUISITE 覆盖 | 否 |
| 证据强度 | **强** — 关联矩阵直接声明 |

### R2: APIKEY-D9 ↔ RBAC-D8
| 字段 | 值 |
|---|---|
| 类型 | RELATED |
| 无向对 | **APIKEY-D9 ↔ RBAC-D8** |
| 关联矩阵行 | L53 |
| 原文（L53） | `| RBAC-D8 无 brand_id fail-closed | APIKEY-D9 api_key 租户隔离 |` |
| 是否被 PREREQUISITE 覆盖 | 否 |
| 证据强度 | **强** — 关联矩阵直接声明 |

---

## 3. 被 PREREQUISITE 覆盖的 RELATED（4 条）

以下 4 条在 §三 关联矩阵中被声明为 RELATED，但因 PREREQUISITE 分类优先级更高，被覆盖为 PREREQUISITE：

### C1: D7 ↔ D1（关联矩阵 L50） → PREREQUISITE D7→D1
### C2: D7 ↔ D6（关联矩阵 L50/L51） → PREREQUISITE D7→D6
### C3: D7 ↔ D8（关联矩阵 L50） → PREREQUISITE D7→D8
### C4: APIKEY-D7 ↔ D6（关联矩阵 L51） → PREREQUISITE D6→APIKEY-D7 ← Phase 2.15 保留为 RELATED 的错误

---

## 4. UNCLASSIFIED 证据（10 条）

所有 UNCLASSIFIED 对的共同特征：
- **含 RBAC-D7**（Register L63 "所有决策的前提" 泛化声明覆盖）
- **未被 PREREQUISITE 直接声明**（D7 的直接子节点只有 D6/D1/D8，APIKEY-D7 也通过 D6 间接关联）
- **歧义未被业务方裁决**（`D7_BUSINESS_DECISION=NOT_SIGNED`）

| # | Pair | 歧义原因 | 关联矩阵有无 |
|---|---|---|---|
| U1 | D2 ↔ D7 | D2 未在阻塞链展开 | 无 |
| U2 | D3 ↔ D7 | D3 未在阻塞链展开 | 无 |
| U3 | D4 ↔ D7 | D4 未在阻塞链展开 | 无 |
| U4 | D5 ↔ D7 | D5 未在阻塞链展开 | 无 |
| U5 | APIKEY-D1 ↔ D7 | APIKEY-D1 关联 D10 但未被 D7 直接声明 | L56（D10） |
| U6 | APIKEY-D2 ↔ D7 | APIKEY-D2 未在阻塞链展开 | 无 |
| U7 | APIKEY-D4 ↔ D7 | APIKEY-D4 关联矩阵声明"无关联"（L55） | L55（"—"） |
| U8 | APIKEY-D7 ↔ D7 | APIKEY-D7 在 L51 关联 D6，但 D7 泛化声明也覆盖此对 | L51（D6） |
| U9 | APIKEY-D9 ↔ D7 | APIKEY-D9 关联 D8 但未被 D7 直接声明 | L53（D8） |
| U10 | APIKEY-D10 ↔ D7 | APIKEY-D10 关联 D1 但未被 D7 直接声明 | L56（D1） |

---

## 5. 证据强度汇总

| 类型 | 数量 | 证据强度 |
|---|---|---|
| PREREQUISITE | 4 | 强 — box-drawing 语义 + 原文父子节点验证 |
| RELATED | 2 | 强 — 关联矩阵双节点行验证 |
| UNCLASSIFIED | 10 | 中 — 基于 L63 泛化声明 + 排除法 |
| NO_DECLARED | 75 | 弱 — 未找到 Joint Decision 声明（不代表独立） |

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

**登记时间戳**: 2026-12-06
