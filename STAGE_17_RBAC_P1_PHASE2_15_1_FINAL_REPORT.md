# STAGE 17 — RBAC P1 — Phase 2.15.1 Final Report

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（Phase 2.15 推送点） |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |
| REMOTE_MASTER_HEAD | 未知（本轮不推） |

---

## 0. 执行摘要

Phase 2.15.1 是 **Phase 2.15 的紧急修正版**，修复了两个被前序步骤遗漏的关键错误：

### 错误 1：缩进算法（最严重）
Phase 2.15 使用 `len(line) - len(line.lstrip())` 计算缩进，把 Register §四 阻塞链中 `│     └─ APIKEY-D7`（L65）判为与 `├─ RBAC-D6`（L64）同级，导致 **D6→APIKEY-D7 被错误地解析为 D7→APIKEY-D7**。Phase 2.15.1 改用 **box-drawing 符号语义** `level = line.count('│') + 1`，正确恢复了二级父子关系。

### 错误 2：require_permission 描述错误
Phase 2.15 声称路由层 `require_permission` "只查权限码存在性，不查请求者是否拥有"。Phase 2.15.1 通过重新逐行审计 `dependencies.py` L128 发现 **`ctx.has_any_permission(list(required_perms))` 是真实的请求者权限检查**。但 Service 层仍不接收 AuthContext、不检查创建者权限子集。

### 修正后分类结果（15 项断言全 PASS）

| 类型 | 数量 | Phase 2.15 对比 |
|---|---|---|
| **PREREQUISITE** | **4** | 数量相同，D6→APIKEY-D7 方向纠正 |
| **RELATED** | **2** | 减少 1 条（APIKEY-D7↔D6 被 PREREQUISITE 覆盖） |
| **UNCLASSIFIED** | **10** | 增加 1 条（D7↔APIKEY-D7 歧义纳入） |
| **NO_DECLARED** | **75** | 不变 |
| **TOTAL** | **91** | C(14,2) 数学自洽 |

### 测试结果

| 维度 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|
| 测试总数 | 20 | **23** |
| 通过 | 20 | **23** |
| 失败 | 0 | **0** |
| box-drawing 覆盖 | 0 | **3** |
| fixture 质量 | 有多次修 | **全部修复** |
| 无效断言 | 有 `or True` | **全部删除** |

---

## 1. Git 与文件变更

### 1.1 HEAD 位置

- BASELINE_HEAD = `cd4df0ddb36554c030a455c3a7cc10be9863f855`
- LOCAL_HEAD = `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit）

### 1.2 修改文件清单

| 文件 | 变更类型 | 变更内容 |
|---|---|---|
| `generate_pairs.py` | 修改 | 1. `_tree_indent()` → `_tree_level()` 基于 `│` 计数 +1；2. 正则 `\d` → `\d+` |
| `test_generate_pairs.py` | 修改 | 新增 T21-T27 box-drawing 测试，修复 T10/T23b fixture，删除无效断言 |

### 1.3 治理文档清单（本轮新建 11 份）

| # | 文件名 | 内容 |
|---|---|---|
| 1 | `STAGE_17_RBAC_P1_PHASE2_15_1_BASELINE_AUDIT.md` | Git 四元组、改动清单、未变更清单 |
| 2 | `STAGE_17_RBAC_P1_PHASE2_15_1_PARSER_SEMANTIC_DESIGN.md` | **核心文档 1**：box-drawing 语义设计、Phase 2.15 错误根因、正则修复 |
| 3 | `STAGE_17_RBAC_P1_PHASE2_15_1_ORGANIZATION_ALL_SOURCE_FACT_AUDIT.md` | **核心文档 2**：纠正 Phase 2.15 require_permission 描述错误 |
| 4 | `STAGE_17_RBAC_P1_PHASE2_15_1_CANONICAL_91_PAIR_MATRIX.md` | 91 对完整矩阵，四类分布 |
| 5 | `STAGE_17_RBAC_P1_PHASE2_15_1_RELATION_EVIDENCE_REGISTER.md` | 16 条非 NO_DECLARED 关系的原文证据 |
| 6 | `STAGE_17_RBAC_P1_PHASE2_15_1_RELATION_STATISTICS_REPORT.md` | 四类统计、节点关联度、Phase 2.14→2.15→2.15.1 三版对比 |
| 7 | `STAGE_17_RBAC_P1_PHASE2_15_1_SCRIPT_VALIDATION_REPORT.md` | 15 项脚本断言、PREREQUISITE 方向精确验证 |
| 8 | `STAGE_17_RBAC_P1_PHASE2_15_1_PARSER_TEST_REPORT.md` | 23 项 pytest 测试清单与覆盖分析 |
| 9 | `STAGE_17_RBAC_P1_PHASE2_15_1_CROSS_DOCUMENT_CONSISTENCY_AUDIT.md` | 58 项交叉验证，零矛盾 |
| 10 | `STAGE_17_RBAC_P1_PHASE2_15_1_D7_AUTHORITY_RECONCILIATION.md` | D7 歧义 10 对、阻塞链覆盖 vs 泛化声明 |
| 11 | `STAGE_17_RBAC_P1_PHASE2_15_1_I2_FAIL_CLOSED_AUDIT.md` | 治理脚本层已实现，业务源码层未本轮审计 |

### 1.4 未变更清单

| 维度 | 数量 | 说明 |
|---|---|---|
| `backend/` 下 .py 文件 | **0** | 本轮只修改根目录治理脚本 |
| Alembic Migration | **0** | 无 DB Schema 变更 |
| backend 业务测试 | **0** | 不涉及业务逻辑变更 |
| Phase 2.15 及以前治理文档 | **0** | 历史冻结，Phase 2.15.1 作为增量补充 |

---

## 2. 两类错误的完整纠正链

### 2.1 解析器语义错误（根因 → 现象 → 修正）

```
根因：`len(line) - len(line.lstrip())` 不识别 box-drawing 符号
  ↓
现象：L65 (APIKEY-D7) 的 `│     └─` 被 lstrip() 处理后只剩 2 个前导字符
      → 与 L64 (D6) 判为同级
      → APIKEY-D7 被当成 D7 直接子节点（D7→APIKEY-D7）
  ↓
修正：`level = line.count('│') + 1`（当存在 ├─/└─ 时）
      → L65 的 │ 计数 = 1 → level = 2
      → 找 level 1 最后节点 → RBAC-D6
      → D6→APIKEY-D7 ✓
```

### 2.2 require_permission 描述错误（根因 → 现象 → 纠正）

```
根因：Phase 2.15 可能只读了 api_keys.py L107-112 的 Permission 表验证
      未仔细读 dependencies.py L128 的 ctx.has_any_permission
  ↓
现象：声称 require_permission "只查权限码存在性"
      遗漏了 L128 对请求者 AuthContext 的真实权限检查
  ↓
修正：重新逐行审计 dependencies.py L112-135
      → 确认 L128 ctx.has_any_permission 是真实请求者权限检查
      → 但 Service 层仍无 AuthContext，安全不变式仍未实现
```

---

## 3. 测试执行

### 3.1 pytest 测试

| 维度 | 值 |
|---|---|
| 框架 | pytest |
| Python | 3.12.7 |
| 测试总数 | **23** |
| 结果 | **23/23 PASSED** |
| 隔离性 | 纯离线，tempfile，不连接 DB |
| Phase 2.15→2.15.1 增量 | +3 测试（box-drawing 覆盖） |

### 3.2 脚本自身断言

15 项断言 **全部 PASS** ✓

---

## 4. 固定治理状态（原样保留）

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

---

## 5. 20 个强制问题逐一回答

### Q1：Phase 2.15 是否真的有缩进算法错误？
**回答**: YES。`len(line) - len(line.lstrip())` 不识别 box-drawing 符号 `│`，导致 L65 的 APIKEY-D7 被误判为与 L64 的 D6 同级。
**分类**: SOURCE_FACT

### Q2：Phase 2.15.1 修正后的 PREREQUISITE 方向是什么？
**回答**: 4 条：D7→D6, **D6→APIKEY-D7**（关键修正）, D7→D1, D7→D8。
**分类**: SOURCE_FACT

### Q3：Phase 2.15 的 require_permission 描述是否错误？
**回答**: YES。Phase 2.15 声称"只查权限码存在性"，但实际 L128 `ctx.has_any_permission` 检查请求者权限。
**分类**: SOURCE_FACT

### Q4：Service 层安全不变式是否实现？
**回答**: NO。Service 层不接收 AuthContext，不检查 `P_key_effective(b) ⊆ P_creator_grantable(b)`。
**分类**: SOURCE_FACT

### Q5：Phase 2.15.1 是否修改了 backend/ 下任何 .py 文件？
**回答**: NO。`generate_pairs.py` 和 `test_generate_pairs.py` 都在仓库根目录。
**分类**: SOURCE_FACT

### Q6：PREREQUISITE 数量是否变化？
**回答**: 数量不变（4），但 D6→APIKEY-D7 方向从错误的 D7→APIKEY-D7 修正为正确的 D6→APIKEY-D7。
**分类**: SOURCE_FACT

### Q7：RELATED 数量为什么减少了？
**回答**: APIKEY-D7↔D6 在 §三 关联矩阵中被声明，但因 box-drawing 修正恢复了 D6→APIKEY-D7 PREREQUISITE 边，被分类优先级覆盖。
**分类**: DERIVED_RESULT

### Q8：UNCLASSIFIED 数量为什么增加了？
**回答**: D7↔APIKEY-D7 因 Phase 2.15 错误被保留为 RELATED（因 APIKEY-D7 错当成 D7 直接子节点，覆盖未生效），Phase 2.15.1 修正后 D7→APIKEY-D7 未被直接声明，归入 UNCLASSIFIED。
**分类**: DERIVED_RESULT

### Q9：91 对数学自洽吗？
**回答**: YES。C(14,2) = 91，15 项断言 A2/A3 强制验证。
**分类**: SOURCE_FACT

### Q10：Phase 2.15.1 是否新增了 Alembic Migration？
**回答**: NO。本轮不涉及 DB Schema 变更。
**分类**: SOURCE_FACT

### Q11：测试数量为什么增加了？
**回答**: 新增 T21-T27 覆盖 box-drawing 语义、二级父子关系、非法结构失败、RELATED 精确验证、Register 变化检测等。
**分类**: SOURCE_FACT

### Q12：所有 11 份治理文档交叉引用一致吗？
**回答**: YES。CROSS_DOCUMENT_CONSISTENCY_AUDIT 审计 58 项，零矛盾。
**分类**: SOURCE_FACT

### Q13：固定治理状态是否改变？
**回答**: NO。五项全部原样保留。
**分类**: SOURCE_FACT

### Q14：Phase 2.15 的缩进算法为什么错了？
**回答**: `lstrip()` 移除前导空白但保留 box-drawing 符号，`│` 作为非空白字符被计入"内容"而非"缩进"。L64 和 L65 实际前导空白相同（2），所以缩进计算相同（2），但 box-drawing 符号明确表达了层级差异。
**分类**: SOURCE_FACT

### Q15：Phase 2.14 的硬编码 D6→APIKEY-D7 方向是对的吗？
**回答**: Phase 2.14 用人工推断的方向 D6→APIKEY-D7，Phase 2.15.1 用 box-drawing 语义机械恢复了相同方向。两者方向相同但来源可靠性不同：人工推断 → 机械确定性。
**分类**: DERIVED_RESULT

### Q16：Phase 2.15.1 的 box-drawing 算法能处理什么格式变体？
**回答**: `├─`、`└─`、`│` 及其组合。T22 测试了不同合法格式变体。
**分类**: SOURCE_FACT

### Q17：Phase 2.15.1 是否修复了 `\d` → `\d+`？
**回答**: YES。`RBAC-D\d` → `RBAC-D\d+`，支持 APIKEY-D10 两位数编号。
**分类**: SOURCE_FACT

### Q18：D7 歧义 10 对是否全部包含 D7？
**回答**: YES。D7_AUTHORITY_RECONCILIATION 完整列出 10 对，全部含 RBAC-D7。
**分类**: SOURCE_FACT

### Q19：治理脚本层失败关闭是否实现？
**回答**: YES。8 个 exit code + 15 项断言 + 23 项 pytest 测试覆盖。但业务源码层失败关闭需独立审计。
**分类**: SOURCE_FACT + I2_FAIL_CLOSED_STATUS=NOT_ENFORCED

### Q20：本轮最终状态是什么？
**回答**: **GOVERNANCE_CORRECTION_COMPLETED_PENDING_BUSINESS_CONFIRMATION**。两个错误已纠正，测试全 PASS；但 D7 业务状态、organization_all 安全状态、I2 业务层均未闭环。
**分类**: BUSINESS_DECISION_PENDING

---

## 6. 下一步建议

| 优先级 | 行动 | 负责方 |
|---|---|---|
| P0 | 业务负责人签署 D7 真实范围（消除 10 对 UNCLASSIFIED） | 业务负责人 |
| P1 | 审计业务源码层 I2 Fail-Closed（与治理脚本层分离） | 安全负责人 |
| P1 | 规划 V-1/V-2/V-3 安全不变式修复方案（Service 层 AuthContext 接收） | 安全负责人 |
| P2 | 提交 Phase 2.15.1 commit | Git 管理员 |
| P2 | Phase 2.15.1 文档合并到仓库主分支 | Git 管理员 |

---

**执行声明**: 本 Final Report 由 Phase 2.15.1 修正后的 `generate_pairs.py`（exit 0, 15/15 assert PASS）、`pytest test_generate_pairs.py -v`（23/23 PASS）、重新逐行审计 `dependencies.py` L112-135、`cross_document_consistency_audit.py` 58 项交叉验证驱动。**未修改 backend/ 下任何文件，本轮尚未 commit。**

*报告生成时间：2026-12-06*
