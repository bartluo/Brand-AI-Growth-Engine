# Stage 17 / RBAC P1 / Phase 2.14 — D7 Authority Reconciliation

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| PREVIOUS_HEAD | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| AUDIT_HEAD | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| REMOTE_MASTER_HEAD | `bba76ed` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |

---

## 固定最终状态（D7 相关）

| 状态项 | 值 | 性质 |
|---|---|---|
| RBAC_D7_SCOPE | **AMBIGUOUS_PENDING_CONFIRMATION** | BUSINESS_DECISION_PENDING |
| D7_BUSINESS_DECISION | **NOT_SIGNED** | BUSINESS_DECISION_PENDING |

---

## §一、D7 原始三处声明的重新审计

RBAC-D7（**权限码三层最终分类**）在权威 Register 中有**三处独立声明**，它们之间存在范围歧义。

### 声明 1：关联矩阵（Register §三 L50）

```
L50: RBAC-D7 | RBAC-D1, RBAC-D6, RBAC-D8 | KP-1/KP-2 | T1~T11 | resolver.py
```

**原文引用**：关联矩阵表格中 RBAC-D7 行的"关联决策"列 → **RBAC-D1, RBAC-D6, RBAC-D8**

**覆盖范围**：**仅 3 项**（D1, D6, D8）。这是关联矩阵实际声明的关联集合。

**权威类型**：SOURCE_FACT · 具体的表格行数据 · 最高可验证性（行列定位精确）

---

### 声明 2：阻塞链（Register §四 L64~L67）

```
L63: RBAC-D7 三层权限分类（所有决策的前提）
L64:   ├─ RBAC-D6 api_key.manage 作用域明确
L65:   │     └─ APIKEY-D7 create_key 创建者权限校验
L66:   ├─ RBAC-D1 org_admin 继承规则
L67:   └─ RBAC-D8 无 brand_id fail-closed
```

**ASCII 图展开的子节点**：
- 一级：D7 → D6, D7 → D1, D7 → D8（3 条边）
- 二级：D6 → APIKEY-D7（1 条边，不是 D7 直接子节点）

**D7 的直接前置覆盖**：**仅 3 项**（D1, D6, D8），与声明 1 完全一致。

**权威类型**：SOURCE_FACT · 具体的 ASCII 图 · 方向明确（前置关系）

---

### 声明 3：L63 标题文字

```
L63: RBAC-D7 三层权限分类（所有决策的前提）
```

**关键词**：**"所有决策的前提"**

**如果按字面理解**：RBAC-D7 的解决是 Register 中**全部 14 项**决策的前置条件（因为 Register 标题写 "所有决策"）。

**但实际展开只有 3 项**（声明 1 和声明 2 一致指向 D1, D6, D8）。

**权威类型**：DERIVED_RESULT · 泛化性标题文字 · 歧义性

---

### 三处声明的不一致

| 对比维度 | 声明 1（关联矩阵 L50） | 声明 2（阻塞链 L64~L67） | 声明 3（L63 标题文字） |
|---|---|---|---|
| D7 关联/前置的决策 | D1, D6, D8（3 项） | D1, D6, D8（3 项直接） | "所有决策"（14 项） |
| 来源精度 | 表格数据行，行列精确 | ASCII 图，子节点枚举完整 | 标题文字，泛化表达 |
| 可验证性 | 100%（表格有 7 行数据可对照） | 100%（ASCII 图可逐字符验证） | 低（"所有"是修辞性还是精确描述？） |
| 覆盖 D2/D3/D4/D5？ | 否（关联矩阵无这些行） | 否（阻塞链未展开） | 不确定（取决于"所有"的语义） |
| 覆盖 APIKEY-D1/D2/D4/D9/D10？ | 否 | 否（D6→APIKEY-D7 是二级，不是 D7→APIKEY-*） | 不确定 |

**核心矛盾**：L63 的泛化文字 "所有决策的前提" 与关联矩阵 + 阻塞链的**具体展开范围**（3 项 D1/D6/D8）不一致。

---

## §二、权威层次优先级分析

当 Register 内部多处声明冲突时，应按以下层次判定权威优先级：

| 优先级 | 权威来源类型 | 理由 | D7 三处声明的优先级 |
|---|---|---|---|
| **1（最高）** | 具体表格数据行（关联矩阵 L50） | 可定位到唯一单元格，行列约束最强 | 声明 1 |
| **2** | ASCII 图子节点枚举（阻塞链 L64~L67） | 方向明确，可逐字符验证 | 声明 2 |
| **3（最低）** | 标题/摘要文字（L63） | 泛化性强，易有修辞性歧义 | 声明 3 |

**Phase 2.14 处理方式**：
- 声明 1 和声明 2 **一致指向 D7→D1/D6/D8** → 这 3 对（加 D6→APIKEY-D7 二级）确认为 **PREREQUISITE**
- 声明 3 的 "所有决策" 与声明 1/2 矛盾，但优先级最低 → 不直接采纳
- D7 与关联矩阵未声明的 9 个节点（D2/D3/D4/D5 + APIKEY-D1/D2/D4/D9/D10）**既无直接关联声明也无阻塞链展开**，但 L63 文字暗示可能覆盖 → 保持 **UNCLASSIFIED_PENDING_CONFIRMATION**，不做最终分类

---

## §三、Phase 2.8~2.14 各阶段 D7 处理历史

| Phase | D7 处理 | D7 范围声明 | 证据来源 |
|---|---|---|---|
| **Phase 2.6**（Register 创建） | Register §三 关联矩阵 L50 声明 D7 关联 D1/D6/D8；§四 阻塞链 L63 写 "所有决策的前提"；ASCII 图展开 3 条 D7 前置边 | **歧义源头在 Register 创建时就存在** | Register 本身 |
| **Phase 2.8** | RBAC-D7 标记为 UNKNOWN（Register L32 "UNKNOWN（核心）"） | Register 原文 | Register §一 |
| **Phase 2.10** | 决策 DAG 验证确认阻塞链 4 条边有效 | 阻塞链可独立验证 | DAG 验证文档 |
| **Phase 2.11** | 交叉文档审计发现 D7 歧义链 | D7↔D2/D3/D4/D5 等对未明确 | Cross-Doc Audit |
| **Phase 2.12** | 创建 D7 Business Confirmation Request 请求业务方确认 D7 真实范围 | **请求发出，未收到答复** | Phase 2.12 文档 |
| **Phase 2.13** | **错误分类**：把 D7↔D5 标记为 RELATED，声称 RELATED=7（实际 Register 只声明 2 组） | Phase 2.13 硬编码 5 组虚假 RELATED | Phase 2.13 generate_pairs.py |
| **Phase 2.14** | **修正**：严格从 Register 提取；4 组 PREREQUISITE（阻塞链实际展开）；2 组 RELATED（关联矩阵未被覆盖）；9 组 UNCLASSIFIED_PENDING_CONFIRMATION（D7 歧义链）；76 组 NO_DECLARED | **严格区分 SOURCE_FACT vs BUSINESS_DECISION_PENDING** | 本文档 + generate_pairs.py Phase 2.14 |

---

## §四、方案 A vs 方案 B 对比及影响

针对 D7 歧义，有两种可能的业务决策：

### 方案 A：D7 只覆盖关联矩阵 + 阻塞链实际展开的范围（3 项）

| 维度 | 值 |
|---|---|
| D7→X 覆盖 | D1, D6, D8（3 项） |
| 歧义链 9 组分类 | **NO_DECLARED_RELATIONSHIP**（不纳入 D7 前置） |
| PREREQUISITE 总数 | 4（不变） |
| RELATED 总数 | 2（不变） |
| UNCLASSIFIED 总数 | 0 |
| NO_DECLARED 总数 | 91 - 4 - 2 = 85（或 76 + 9 = 85） |
| 业务含义 | D7 只对声明覆盖的 3 项有阻塞影响；其他 9 项与 D7 无声明关系，可独立解决 |
| 风险 | 如果 L63 "所有决策" 是业务方的真实意图，方案 A 会低估 D7 的范围，导致部分决策提前解决后发现需要重做 |

### 方案 B：D7 覆盖 L63 "所有决策" 的全部 14 项

| 维度 | 值 |
|---|---|
| D7→X 覆盖 | 全部 13 个其他决策（D1~D8 其他 7 项 + APIKEY 全部 6 项） |
| 歧义链 9 组分类 | 其中 D7→D2/D3/D4/D5 + D7→APIKEY-D1/D2/D4/D9/D10 全为 **PREREQUISITE**（或 RELATED，需业务方确认方向） |
| PREREQUISITE 总数 | 4 + 9 = 13 条边 |
| 业务含义 | D7 是 14 项中的核心，必须首先解决才能推进任何其他决策 |
| 风险 | 关联矩阵和阻塞链只展开了 3 项，扩展到 14 项超出文档实际声明范围；业务方可能并未此意 |

### 当前 Phase 2.14 方案：不决策（AMBIGUOUS_PENDING_CONFIRMATION）

| 维度 | 值 |
|---|---|
| PREREQUISITE | 4（基于关联矩阵 + 阻塞链实际展开，最高优先级证据） |
| RELATED | 2（关联矩阵未被覆盖的声明） |
| UNCLASSIFIED_PENDING_CONFIRMATION | 9（D7 歧义链，等业务方确认后归类） |
| NO_DECLARED | 76 |
| 风险 | **零错误分类风险**；所有有明确证据的对都已正确分类；有歧义的对保持未决等待业务输入 |

---

## §五、最终状态保持 AMBIGUOUS_PENDING_CONFIRMATION 的理由

1. **关联矩阵 + 阻塞链的具体展开范围**（3 项 D1/D6/D8）与 **L63 "所有决策" 的泛化文字**存在不可忽视的歧义。这不是技术问题，是 Register 文档的表达精度问题。

2. **Phase 2.12 已发出 D7 Business Confirmation Request**，但截至 Phase 2.14 审计时**未收到业务方明确答复**。在业务方签署确认前，任何自行扩展 D7 范围的行为都是越权。

3. **Phase 2.13 的前车之鉴**：硬编码无证据的关系导致 5 组虚假 RELATED。Phase 2.14 严格执行 "只从 Register 实际存在的行提取" 的原则，有歧义的不自行归类。

4. **安全影响**：如果 D7 实际影响范围大于声明范围，在 D7 解决前不应推进受影响决策。保持 AMBIGUOUS_PENDING_CONFIRMATION 实际上是**保守策略**——等待确认再行动，避免遗漏 D7 对其他决策的阻塞。

5. **源码影响为零**：本轮不修改 backend/ 下任何 Python 源码，Phase 2.14 是纯粹的治理文档修正和统计纠正。D7 的实际业务影响需在业务方签署后才能落实到源码层面。

---

## 执行声明

- **Git HEAD**: `bba76ed7b8d9943100b54a83efa0ef31fcdba397`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码）
- **测试执行**: NOT_RUN
- **业务签署**: 不执行（D7 歧义需业务方确认后才能定类；所有 BUSINESS_DECISION_PENDING 项保持未决）
- **文档生成时间戳**: 2026-12-06
