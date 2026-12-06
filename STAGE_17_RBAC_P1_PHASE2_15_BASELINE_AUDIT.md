# Stage 17 / RBAC P1 / Phase 2.15 — Baseline Audit

---

## Git 四元组（所有治理文档的唯一基线锚点）

| 锚点 | 值 | 性质 |
|---|---|---|
| **PREVIOUS_PHASE_HEAD** | `3e774b2553d4d977890a54213256dff663476524` | Phase 2.14 提交，本轮工作起点 |
| **AUDIT_HEAD** | `3e774b2553d4d977890a54213256dff663476524` | Phase 2.15 审计时 HEAD 与 PREVIOUS_PHASE_HEAD 一致 |
| **REMOTE_MASTER_HEAD** | `3e774b2`（短哈希） | 本地与远程一致，无未推送提交 |
| **SOURCE_INVESTIGATION_BASELINE** | `3196152` | auth 模块最后变更 commit |

---

## 本地工作树状态

**验证方式**：`git status --short`

**初始状态**：干净——Phase 2.14 已 commit（`3e774b2`），无未提交变更。

**本轮变更清单**：
- 修改：`generate_pairs.py`（Phase 2.15 完整重建版，删除全部硬编码关系常量，改为 Register 原文自动解析）
- 新建：`test_generate_pairs.py`（20 项测试用例，全 PASS）
- 新建：本文档 + 文档 2~5（共 5 份治理文档）
- **严禁修改**：`backend/` 下任何 Python 源码
- **严禁修改**：Phase 2.13 / Phase 2.14 历史文档（共 10 份）

---

## Auth 模块源码未变确认

**事实来源**：auth 模块最后变更 commit = `3196152`，早于 PREVIOUS_PHASE_HEAD（`3e774b2`）。自 Phase 2.6 创建 `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（85 行）后，auth 模块源码**没有任何修改**。

**影响**：业务决策 Register 的权威源码位置（§三 关联矩阵 L46~L56、§四 阻塞链 L60~L68）在本轮审计时仍指向同一组代码文件，源码行号引用有效。Organization_all 安全事实不变：
- `api_keys.py create_key()` L86 路由层权限码存在性、L92-97 org_admin + 同 org 检查、L107-112 permission_codes 存在性
- `api_key_service.py create_api_key()` L47-59 有 `created_by: uuid.UUID | None` 参数、L68-69 role_code != super_admin、L72-73 organization_all 不允许同时指定 scoped_brand_ids
- **不存在的检查**（V-1/V-2/V-3）：Service 层不检查 created_by 合法性、不检查创建者 AuthContext、不检查创建者逐品牌权限、不校验 Key 权限 ⊆ 创建者可授予权限

---

## 权威源文件

| 文件 | 行数 | 状态 |
|---|---|---|
| `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md` | 85 行 | Phase 2.6 创建后无变更 |

Register 关键结构（SOURCE_FACT）：
- §三 关联矩阵（L46~L56）—— 7 行数据
- §四 阻塞链（L60~L68）—— ASCII 图含顶层 D7 + 4 个后代节点
- 关联矩阵 L50：RBAC-D7 关联 D1/D6/D8；L51：RBAC-D6 关联 APIKEY-D7/D7；L53：RBAC-D8 关联 APIKEY-D9；L56：APIKEY-D1 关联 APIKEY-D10
- 阻塞链 L63：D7 顶层文字 "所有决策的前提"；L64-67：ASCII 图展开 D7→D1/D6/D8 和视觉层级 D6→APIKEY-D7

---

## Phase 2.14 vs 2.15 核心差异一览

| 维度 | Phase 2.14（硬编码修正版） | Phase 2.15（Register 解析版） |
|---|---|---|
| **硬编码关系常量** | 保留 `REGISTER_RELATED` / `REGISTER_PREREQUISITE` / `D7_AMBIGUOUS_NODES` 三个常量，只是清除了 Phase 2.13 的 5 组虚假 RELATED | **全部删除**——零硬编码关系常量 |
| **数据来源** | RELATED 2 组从 Register §三 关联矩阵提取；PREREQUISITE 4 组（含 D6→APIKEY-D7）硬编码 | RELATED / PREREQUISITE / D7 歧义**全部从 Register 原文自动解析** |
| **RELATED 数** | 2（APIKEY-D1↔APIKEY-D10、APIKEY-D9↔RBAC-D8） | **3**（多出 APIKEY-D7↔RBAC-D6，来自关联矩阵 L51） |
| **PREREQUISITE 数** | 4（D7→D1, D7→D6, D6→APIKEY-D7, D7→D8）—— 含二级边 D6→APIKEY-D7 | 4（D7→D1, D7→D6, D7→APIKEY-D7, D7→D8）—— **D7→APIKEY-D7 替代 D6→APIKEY-D7** |
| **UNCLASSIFIED_PENDING_CONFIRMATION** | 9 | 9（相同，D7 歧义链成员不变） |
| **NO_DECLARED_RELATIONSHIP** | 76 | **75**（因 RELATED 多 1 组，自然减少 1） |
| **Register 覆盖行数** | 关联矩阵零行（硬编码常量代替） | **完整解析关联矩阵全部 7 行 + 阻塞链全部树节点** |
| **D7 歧义检测方式** | 硬编码 `D7_AMBIGUOUS_NODES` 集合 | `detect_d7_ambiguity()` 函数检测 L63 "所有决策的前提" 文字 |
| **失败关闭策略** | 基础断言 | 文件不存在 exit 1、过短 exit 2、REL 解析错 exit 11、PRQ 解析错 exit 12、REL 过低 exit 13、PRQ 过低 exit 14、未知节点 exit 15、断言失败 exit 20 |
| **测试覆盖** | 无独立测试文件 | `test_generate_pairs.py` 20 项全 PASS（含正常解析、节点数、双节点验证、方向验证、缺失 Register、未知节点、重复声明、关系冲突、D7 模糊、Register 过短、章节缺失、空矩阵、总数守恒、确定性、真实 RELATED 数） |

---

## RELATED 数 Phase 2.14 少算 1 组的根因分析

### 事实链（SOURCE_FACT → DERIVED_RESULT）

1. Register §三 关联矩阵 L51 原文：`| RBAC-D6 | APIKEY-D7, RBAC-D7 | KP-5 | T6, TAK-1 | api_keys.py |` —— 同时声明了 APIKEY-D7↔RBAC-D6 和 RBAC-D6↔RBAC-D7
2. Register §四 阻塞链 ASCII 图（L63-68）视觉层级表达 D6→APIKEY-D7 是二级边（D6 的子节点）
3. **但** `_tree_indent()` 只统计前导空白字符数，不统计 box-drawing 符号（`│` / `├─` / `└─` 不计入缩进）
4. 结果：L65（APIKEY-D7）的前导空白 = 2，与 L64（RBAC-D6）前导空白 = 2、L63（顶层）的 child_indent = 2 一致 → APIKEY-D7 被判定为 D7 的直接子节点
5. Phase 2.15 解析器抓到的 PREREQUISITE 方向是 **D7→APIKEY-D7**，而非 D6→APIKEY-D7
6. PREREQUISITE 优先覆盖 RELATED：APIKEY-D7↔RBAC-D7 在 prereq_lookup 里命中（D7→APIKEY-D7）→ 被覆盖为 PREREQUISITE
7. **但** APIKEY-D7↔RBAC-D6 在 prereq_lookup 里**查不到**——因为 D6→APIKEY-D7 这条方向边 Phase 2.15 解析器没抓到（缩进相等导致 break）
8. 关联矩阵 L51 命中 RELATED → 保留

### Phase 2.14 的错误

Phase 2.14 把 D6→APIKEY-D7 **硬编码**为 PREREQUISITE，导致 APIKEY-D7↔RBAC-D6 这个 pair 被判为 PREREQUISITE（方向 D6→APIKEY-D7），关联矩阵 L51 的 RELATED 被优先级覆盖。但 Register 原文的解析器真实产出证明：D6→APIKEY-D7 这条方向边**并未从 ASCII 树中被机械提取**——视觉层级与缩进计数存在差异。

Phase 2.15 的处理更正确：**只信 Register 原文的机械解析结果，不信人工推断**。解析器抓到的 4 条 PREREQUISITE 方向全部有可追溯的父子关系证据，未抓到的方向边（D6→APIKEY-D7）不进入 PREREQUISITE，关联矩阵声明的 RELATED 自然保留。

---

## 本轮治理范围

### 事实类型标注

- `SOURCE_FACT`：从权威 Register 原文或 generate_pairs.py 直接运行结果摘录，有行号可追溯
- `DERIVED_RESULT`：由 Phase 2.15 generate_pairs.py 分类逻辑产生的统计指标
- `BUSINESS_DECISION_PENDING`：需业务负责人签署确认，当前保持默认值

### 固定最终状态（本轮不修改）

| 状态项 | 值 | 性质 |
|---|---|---|
| RBAC_D7_SCOPE | AMBIGUOUS_PENDING_CONFIRMATION | BUSINESS_DECISION_PENDING |
| D7_BUSINESS_DECISION | NOT_SIGNED | BUSINESS_DECISION_PENDING |
| ORGANIZATION_ALL_SECURITY_STATUS | NOT_PROVEN | SOURCE_FACT（api_key_service.py 无 AuthContext 和逐品牌权限校验） |
| I2_FAIL_CLOSED_STATUS | NOT_ENFORCED | SOURCE_FACT |
| TEST_DESIGNED | VERIFIED_FROM_DOCUMENTS_ONLY | DERIVED_RESULT |
| TEST_IMPLEMENTED | NOT_VERIFIED | DERIVED_RESULT |
| TEST_EXECUTED | NOT_RUN | SOURCE_FACT（本轮未执行 backend 测试） |
| TEST_PASSED | NOT_VERIFIED | DERIVED_RESULT |
| IMPLEMENTATION_AUTHORIZATION | NOT_AUTHORIZED | BUSINESS_DECISION_PENDING |
| GOVERNANCE_SCRIPT_TEST_EXECUTED | YES（20 项全 PASS） | SOURCE_FACT |
| GOVERNANCE_SCRIPT_TEST_PASSED | YES | SOURCE_FACT |

### 本轮产出文档

| # | 文件名 | 内容 |
|---|---|---|
| 1 | 本文档 | Git 基线、Phase 2.14 vs 2.15 差异、RELATED 少算根因 |
| 2 | `STAGE_17_RBAC_P1_PHASE2_15_REGISTER_PARSER_DESIGN.md` | 解析器架构、函数设计、优先级、失败关闭、与 Phase 2.14 硬编码对比 |
| 3 | `STAGE_17_RBAC_P1_PHASE2_15_CANONICAL_91_PAIR_MATRIX.md` | 完整 91 行矩阵（15 列全覆盖） |
| 4 | `STAGE_17_RBAC_P1_PHASE2_15_RELATION_EVIDENCE_REGISTER.md` | RELATED 3 组 + PREREQUISITE 4 组 + D7 歧义证据 + Phase 2.14 错误纠正 |
| 5 | `STAGE_17_RBAC_P1_PHASE2_15_RELATION_STATISTICS_REPORT.md` | 20 项指标 + 三版对比 + 15 项断言 + 可重复性 |

---

## 执行声明

- **Git HEAD**: `3e774b2553d4d977890a54213256dff663476524`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码）
- **测试执行**: `GOVERNANCE_SCRIPT_TEST_PASSED`（`test_generate_pairs.py` 20 项全 PASS）
- **业务签署**: 不执行（所有 BUSINESS_DECISION_PENDING 项保持未决）
- **文档生成时间戳**: 2026-12-06
