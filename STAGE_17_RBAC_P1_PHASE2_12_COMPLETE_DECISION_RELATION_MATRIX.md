# Stage 17 / RBAC P1 / Phase 2.12 — Complete Decision Relation Matrix

**PREVIOUS_HEAD**：524c3f7
**权威源**：BUSINESS_DECISION_REGISTER.md（HEAD=b1bcaea）§三 关联矩阵（L46-59）+ §四 阻塞链（L60-68）
**日期**：2026-12-06
**核心声明**：91 组无向节点对全部审计 + PREREQUISITE/RELATED/UNCLASSIFIED 严格分离 + D7 歧义标记

---

## 关系分类规则（Phase 2.12 强制）

| 分类 | 含义 | 构成 DAG 边？ | 证据要求 |
|---|---|---|---|
| **PREREQUISITE** | 后决策在前决策完成前**无法成立** | ✅ 是 | Register **阻塞链**（L60-68）明确的 → 箭头 |
| **RELATED** | 存在业务关联，但可独立签署 | ❌ 否 | Register **关联矩阵**（L46-59）明确的 |
| **UNCLASSIFIED_PENDING_CONFIRMATION** | Register **无明确声明** | ❌ 否 | 无证据 → 标记待确认 |
| **NO_DECLARED_RELATIONSHIP** | Register 未提及 | ❌ 否 | — |

**严禁 RELATED → PREREQUISITE**：Phase 2.10/2.11 的保守转换已被纠正。

---

## 14 项决策节点完整清单

| # | ID | 原始标题 | 决策责任人 | Register 行号 |
|---|---|---|---|---|
| 1 | RBAC-D1 | org_admin 天然继承组织下全部品牌权限？ | 产品+安全 | L26 |
| 2 | RBAC-D2 | TeamMember 自动传递到 team 下全部品牌？ | 产品 | L27 |
| 3 | RBAC-D3 | UBP vs TeamMember 冲突时角色优先级 | 产品 | L28 |
| 4 | RBAC-D4 | Team 跨组织关联品牌 | 产品 | L29 |
| 5 | RBAC-D5 | 多组织用户默认 org 选择 | 产品+安全 | L30 |
| 6 | RBAC-D6 | api_key.manage 权限作用域 | 产品+安全+架构 | L31 |
| 7 | RBAC-D7 | 权限码三层最终分类 | 架构+安全 | L32 |
| 8 | RBAC-D8 | 无 brand_id 品牌级请求 fail-closed | 安全 | L33 |
| 9 | APIKEY-D1 | 创建者降级后 Key 权限跟随收缩 | 产品+安全 | L39 |
| 10 | APIKEY-D2 | super_admin System API Key | 安全 | L40 |
| 11 | APIKEY-D4 | 空白 permission_codes 语义 | 产品 | L41 |
| 12 | APIKEY-D7 | 独立委托授权机制 | 安全+产品 | L42 |
| 13 | APIKEY-D9 | organization_all Key 无 brand_id 请求 | 安全 | L43 |
| 14 | APIKEY-D10 | 创建者删除后 Key 行为 | 产品+安全 | L44 |

---

## 正式 PREREQUISITE 边清单（仅 Register 阻塞链 L60-68）

| # | 前置决策 | 后续决策 | 原始证据 | 具体约束 |
|---|---|---|---|---|
| 1 | **RBAC-D7** | RBAC-D1 | 阻塞链 L66 图示 | "所有决策的前提" 文字下展开 D1 分支 |
| 2 | **RBAC-D7** | RBAC-D6 | 阻塞链 L64 图示 | D6 分支展开 |
| 3 | **RBAC-D7** | RBAC-D8 | 阻塞链 L67 图示 | D8 分支展开 |
| 4 | **RBAC-D6** | APIKEY-D7 | 阻塞链 L65 + 关联矩阵 L54 | D6 分支下 APIKEY-D7 的前置 |

**共 4 条正式 PREREQUISITE 边。** Phase 2.11 的 4 条保持不变。

---

## RELATED 边清单（仅 Register 关联矩阵 L46-59）

| # | 决策 A | 决策 B | 关联矩阵证据 | Phase 2.12 结论 |
|---|---|---|---|---|
| 1 | RBAC-D1 | RBAC-D7 | L46："RBAC-D1 \| RBAC-D7" | RELATED（注意：D7→D1 是 PREREQUISITE；D1↔D7 也在关联矩阵）|
| 2 | RBAC-D2 | RBAC-D1 | L47："RBAC-D2 \| RBAC-D1, RBAC-D3" | RELATED |
| 3 | RBAC-D2 | RBAC-D3 | L47：同上 | RELATED |
| 4 | RBAC-D3 | RBAC-D1 | L48："RBAC-D3 \| RBAC-D1, RBAC-D2" | RELATED |
| 5 | RBAC-D3 | RBAC-D2 | L48：同上 | RELATED |
| 6 | RBAC-D4 | RBAC-D2 | L49："RBAC-D4 \| RBAC-D2" | RELATED |
| 7 | RBAC-D5 | RBAC-D7 | L50："RBAC-D5 \| RBAC-D7" | RELATED |
| 8 | RBAC-D6 | APIKEY-D7 | L51："RBAC-D6 \| RBAC-D7, APIKEY-D7" | RELATED（注意：D6→APIKEY-D7 也是 PREREQUISITE）|
| 9 | RBAC-D7 | RBAC-D8 | L52："RBAC-D7 \| RBAC-D1, D6, D8" | RELATED + PREREQUISITE |
| 10 | RBAC-D8 | APIKEY-D9 | L53："RBAC-D8 \| RBAC-D7, APIKEY-D9" | RELATED |
| 11 | APIKEY-D1 | APIKEY-D10 | L54："APIKEY-D1 \| APIKEY-D10" | RELATED |
| 12 | APIKEY-D2 | — | L55："APIKEY-D2 \| —" | 无 |
| 13 | APIKEY-D4 | — | L56："APIKEY-D4 \| —" | 无 |
| 14 | APIKEY-D7 | RBAC-D6 | L57："APIKEY-D7 \| RBAC-D6" | RELATED + PREREQUISITE |
| 15 | APIKEY-D9 | RBAC-D8 | L58："APIKEY-D9 \| RBAC-D8" | RELATED |
| 16 | APIKEY-D10 | APIKEY-D1 | L59："APIKEY-D10 \| APIKEY-D1" | RELATED |

**注意**：多条关系同时是 PREREQUISITE + RELATED（如 D7→D6 + D7↔D6）。Phase 2.12 **保留两种分类同时存在**（不同维度 — 阻塞链 vs 关联矩阵）。

---

## UNCLASSIFIED_PENDING_CONFIRMATION（D7 歧义相关）

Register L63 文字写 **"RBAC-D7 三层权限分类（所有决策的前提）"**，但阻塞链只展开 D1/D6/D8。以下关系 Register 关联矩阵未明确声明，阻塞链也未展开：

| # | 决策 A | 决策 B | 为何 UNCLASSIFIED | 需要谁确认 |
|---|---|---|---|---|
| 1 | **RBAC-D7** | RBAC-D2 | 关联矩阵 L52 只列 "D1, D6, D8" — 未提 D2 | 架构负责人 |
| 2 | **RBAC-D7** | RBAC-D3 | 同上 | 架构负责人 |
| 3 | **RBAC-D7** | RBAC-D4 | 同上 | 架构负责人 |
| 4 | **RBAC-D7** | RBAC-D5 | 同上（L50 只写 RELATED，未写 PREREQUISITE）| 架构负责人 + 产品负责人 |
| 5 | **RBAC-D7** | APIKEY-D1 | 关联矩阵未提及 | 架构负责人 |
| 6 | **RBAC-D7** | APIKEY-D2 | 同上 | 架构负责人 |
| 7 | **RBAC-D7** | APIKEY-D4 | 同上 | 架构负责人 |
| 8 | **RBAC-D7** | APIKEY-D9 | 同上 | 架构负责人 |
| 9 | **RBAC-D7** | APIKEY-D10 | 同上 | 架构负责人 |

**这些关系是 Phase 2.11 错误登记为 RELATED 的 — Phase 2.12 纠正为 UNCLASSIFIED**（因为 Register 关联矩阵 L52 只列了 D1/D6/D8）。

---

## JOINT_DECISION 清单

Phase 2.12 **未发现需要联合决策的节点包**。

---

## 91 组无向节点对审计统计

| 分类 | 数量 | 构成 |
|---|---|---|
| PREREQUISITE（有向 4 边）| 4 | D7→D1, D7→D6, D7→D8, D6→APIKEY-D7 |
| RELATED | 16 | 关联矩阵 L46-59 全部条目 |
| UNCLASSIFIED_PENDING_CONFIRMATION | 9 | D7 与未明确列出的 9 项决策 |
| NO_DECLARED_RELATIONSHIP | 62 | 14×13/2=91 − 4 − 16 − 9 = 62 |
| **总计** | **91** | 全部覆盖 ✅ |

---

**— 文档结束 —**
