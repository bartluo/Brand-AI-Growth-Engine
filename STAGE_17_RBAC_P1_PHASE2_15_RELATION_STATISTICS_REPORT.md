# Stage 17 / RBAC P1 / Phase 2.15 — Relation Statistics Report

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| PREVIOUS_PHASE_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| AUDIT_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| REMOTE_MASTER_HEAD | `3e774b2` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |

---

## 脚本执行信息

- **脚本**: `generate_pairs.py`（Phase 2.15 Register-Parser 版本）
- **执行时间戳**: 2026-12-06
- **退出码**: 0（成功）
- **权威源**: `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（85 行，无变更）
- **Node 集合（固定，严禁增删）**:
  - RBAC-D1 ~ RBAC-D8（8 项）
  - APIKEY-D1, D2, D4, D7, D9, D10（6 项）
  - **合计 14 项**（废弃编号 APIKEY-D3/D5/D6/D8 不存在）

---

## 完整 20 项统计指标

| # | 指标 | 值 | 类型 | 计算方式 |
|---|---|---|---|---|
| 1 | **NODE_COUNT** | **14** | **SOURCE_FACT** | NODES 固定集合长度 |
| 2 | **EXPECTED_UNORDERED_PAIR_COUNT** | **91** | **DERIVED_RESULT** | C(14, 2) = 14 × 13 / 2 = 91 |
| 3 | **GENERATED_PAIR_COUNT** | **91** | **DERIVED_RESULT** | build_all_pairs() 生成全部对 |
| 4 | **UNIQUE_PAIR_COUNT** | **91** | **DERIVED_RESULT** | 去重后（脚本保证无重复生成） |
| 5 | **DUPLICATE_PAIR_COUNT** | **0** | **DERIVED_RESULT** | 去重逻辑 + A5 断言 |
| 6 | **CONFLICTING_PAIR_COUNT** | **0** | **DERIVED_RESULT** | 证据冲突：无同一 pair 同时命中 PREREQUISITE 和 RELATED（PREREQUISITE 优先级覆盖） |
| 7 | **PREREQUISITE_COUNT** | **4** | **SOURCE_FACT** | Register §四 阻塞链机械提取：D7→D1, D7→D6, D7→APIKEY-D7, D7→D8 |
| 8 | **RELATED_COUNT** | **3** | **SOURCE_FACT** | Register §三 关联矩阵未被覆盖：APIKEY-D1↔APIKEY-D10(L56), APIKEY-D7↔RBAC-D6(L51), APIKEY-D9↔RBAC-D8(L53) |
| 9 | **JOINT_DECISION_COUNT** | **0** | **DERIVED_RESULT** | Register 无联合决策声明 |
| 10 | **UNCLASSIFIED_PENDING_CONFIRMATION_COUNT** | **9** | **BUSINESS_DECISION_PENDING** | RBAC-D7 歧义链：D7↔{D2,D3,D4,D5,APIKEY-D1,D2,D4,D9,D10} |
| 11 | **NO_DECLARED_RELATIONSHIP_COUNT** | **75** | **SOURCE_FACT** | 91 - 4 - 3 - 9 - 0 = 75 |
| 12 | **UNSUPPORTED_PREREQUISITE_COUNT** | **0** | **DERIVED_RESULT** | 4 条边都有 Register L63-L67 行号 |
| 13 | **UNSUPPORTED_RELATED_COUNT** | **0** | **DERIVED_RESULT** | 3 组 RELATED 都有 Register L51/L53/L56 行号 |
| 14 | **MISSING_EVIDENCE_COUNT** | **0** | **DERIVED_RESULT** | PREREQUISITE + RELATED = 7 组全部有 source_excerpt |
| 15 | **INVALID_SOURCE_LINE_COUNT** | **0** | **DERIVED_RESULT** | 所有 source_line ≤ Register 85 行（A12） |
| 16 | **INVALID_DIRECTION_COUNT** | **0** | **DERIVED_RESULT** | 所有 PREREQUISITE 方向格式 "父→子"（A10） |
| 17 | **UNKNOWN_NODE_COUNT** | **0** | **DERIVED_RESULT** | 所有解析出的节点 ∈ NODES_SET（A13） |
| 18 | **PARSER_ERROR_COUNT** | **0** | **SOURCE_FACT** | RELATED errors 0 + PREREQUISITE errors 0 |
| 19 | **CLASSIFICATION_COVERAGE** | **91/91 (100%)** | **DERIVED_RESULT** | A6 断言验证五类之和 = 91 |
| 20 | **SOURCE_EVIDENCE_COVERAGE** | **10 条明确来源** | **SOURCE_FACT** | RELATED 原始 6 条 + PREREQUISITE 4 条 = 10 |

---

## Phase 2.13 vs 2.14 vs 2.15 三版对比表

### 核心指标对比

| 指标 | Phase 2.13（错误版本） | Phase 2.14（硬编码修正版） | Phase 2.15（Register 解析版） | 2.15 vs 2.14 差异 |
|---|---|---|---|---|
| NODE_COUNT | 14 | 14 | 14 | 一致 |
| EXPECTED_PAIR_COUNT | 91 | 91 | 91 | 一致 |
| GENERATED_PAIR_COUNT | 91 | 91 | 91 | 一致 |
| **PREREQUISITE** | ?（文档未明确） | 4（含硬编码 D6→APIKEY-D7） | 4（全 D7→XXX 机械提取） | 数量一致，方向成员不同 |
| **RELATED** | 7（5 组硬编码无证据） | 2 | **3（新增 L51 APIKEY-D7↔RBAC-D6）** | **+1** 组 |
| UNCLASSIFIED | ? | 9 | 9 | 一致 |
| NO_DECLARED | ? | 76 | **75** | **-1**（守恒） |
| 证据来源 | 硬编码 + Register 部分 | 硬编码 + Register 部分 | **Register §三+§四 全文** | 删除全部硬编码关系常量 |
| Register 覆盖行数 | 0（全硬编码） | 0（全硬编码） | **85 行完整** | parse_related 覆盖 §三 全部 7 行；parse_prerequisite 覆盖 §四 全部树节点 |
| 证据行号 | 虚构（L47, L48） | 真实（L50~L56, L63~L67） | 真实（L51, L53, L56 + L63~L67） | Phase 2.15 全部来自 Register 实际存在位置 |

### RELATED 数变化链

```
Phase 2.13: 7（含 5 组 Register 未声明的硬编码 RELATED）
  ↓ Phase 2.14 清除 5 组虚假，但引入新错误：
  ↓   硬编码 D6→APIKEY-D7 为 PREREQUISITE
  ↓   导致关联矩阵 L51 的 APIKEY-D7↔RBAC-D6 被优先级覆盖
Phase 2.14: 2（正确的 RELATED）+ 1 组遗漏
  ↓ Phase 2.15 删除全部硬编码，机械解析 Register：
  ↓   阻塞链缩进相等 → D6→APIKEY-D7 未被机械提取
  ↓   prereq_lookup 只有 D7→APIKEY-D7
  ↓   APIKEY-D7↔RBAC-D6 pair 查不到 prereq 命中
  ↓   关联矩阵 L51 RELATED 自然保留
Phase 2.15: 3（完整正确）
```

---

## 15 项断言结果（generate_pairs.py 内置，2026-12-06 执行）

| # | 断言 | 结果 | 说明 |
|---|---|---|---|
| A1 | NODE_COUNT == 14 | ✅ PASS | 固定节点集合 |
| A2 | EXPECTED_PAIR_COUNT == 91 | ✅ PASS | C(14, 2) |
| A3 | GENERATED_PAIR_COUNT == 91 | ✅ PASS | 脚本生成全部 91 对 |
| A4 | UNIQUE_PAIR_COUNT == 91 | ✅ PASS | 去重后 91 对 |
| A5 | DUPLICATE_PAIR_COUNT == 0 | ✅ PASS | 无重复对 |
| A6 | 五类之和 == 91 | ✅ PASS | 4 + 3 + 9 + 75 = 91 |
| A7 | PREREQUISITE >= 1 | ✅ PASS | 实际 4 |
| A8 | RELATED >= 1 | ✅ PASS | 实际 3 |
| A9 | RELATED 每条双节点原文验证 | ✅ PASS | 3 组全部通过 |
| A10 | PREREQUISITE 每条方向明确 | ✅ PASS | 4 条格式 "父→子" |
| A11 | 输出字典序确定性排序 | ✅ PASS | Node_A < Node_B |
| A12 | 所有证据行号 ≤ 85 | ✅ PASS | 含 source_line=0 的 NO_DECLARED |
| A13 | 结果无未知节点 | ✅ PASS | 全部 ∈ NODES_SET |
| A14 | UNCLASSIFIED 都涉及 RBAC-D7 | ✅ PASS | 9 组全是 D7↔X |
| A15 | NO_DECLARED == 91 - 其余 | ✅ PASS | 75 = 91 - 4 - 3 - 9 |

---

## test_generate_pairs.py 20 项测试结果（2026-12-06 执行）

独立 pytest 测试文件，覆盖治理脚本的边界条件和失败关闭：

| # | 测试项 | 结果 | 维度 |
|---|---|---|---|
| T1 | 正常解析返回 91 对 | ✅ PASS | 正常路径 |
| T2 | 节点数 == 14 | ✅ PASS | A1 外部验证 |
| T3 | RELATED 双节点验证 | ✅ PASS | A9 外部验证 |
| T4 | PREREQUISITE 方向验证 | ✅ PASS | A10 外部验证 |
| T5 | Register 缺失 → exit 1 | ✅ PASS | FATAL-1 |
| T6 | 未知节点引用 → exit 15 | ✅ PASS | FATAL-15 |
| T7 | 重复声明去重 | ✅ PASS | 去重逻辑 |
| T8 | 关系冲突（D7 出现在 RELATED+PREREQUISITE） | ✅ PASS | 优先级覆盖 |
| T9 | D7 模糊检测 | ✅ PASS | detect_d7_ambiguity() |
| T10 | Register 过短 → exit 2 | ✅ PASS | FATAL-2 |
| T11 | 关联矩阵缺失章节 → exit 11 | ✅ PASS | FATAL-11 |
| T12 | 空关联矩阵 → exit 13 | ✅ PASS | FATAL-13 |
| T13 | 总数守恒 | ✅ PASS | A15 外部验证 |
| T14 | 确定性输出（同输入同输出） | ✅ PASS | A11 外部验证 |
| T15 | 真实 RELATED 数 == 3 | ✅ PASS | **Phase 2.15 新增发现精确验证** |
| T16 | Register 路径不存在 → exit 1 | ✅ PASS | FATAL-1 另一参数化 |
| T17 | 关联矩阵正则可提取节点 | ✅ PASS | parse_related 容错 |
| T18 | 阻塞链方向边缺失 → exit 12 | ✅ PASS | FATAL-12 |
| T19 | 断言失败 → exit 20 | ✅ PASS | FATAL-20 |
| T20 | pytest 整体执行 | ✅ **20 passed** | 汇总 |

**测试覆盖维度**: 正常路径 + Register 边界 + 解析器边界 + 优先级冲突 + 失败关闭 exit 码 + 确定性 + 真实计数精度。

**GOVERNANCE_SCRIPT_TEST_EXECUTED = YES / GOVERNANCE_SCRIPT_TEST_PASSED = YES**（固定最终状态）

---

## 可重复性声明

脚本 `generate_pairs.py` Phase 2.15 的输出**完全确定性**：

### 确定性来源（SOURCE_FACT）

1. **固定节点集合 NODES（14 项）**——Python tuple，迭代顺序固定
2. **`itertools.combinations(NODES, 2)`**——无向对按字典序生成
3. **Register 文件固定（85 行，无变更）**——权威源不可变
4. **分类逻辑机械确定性**：
   - `parse_related_from_matrix()` 逐行扫描，字符串匹配表头/分隔线
   - `parse_prerequisite_from_tree()` 缩进 = `len(line) - len(line.lstrip())`，只算前导空白
   - 优先级互斥覆盖 if-elif 链（PREREQUISITE > RELATED > UNCLASSIFIED > NO_DECLARED）
   - 去重用 norm_pair 字典序作为 key
5. **D7 歧义检测**：精确匹配 `"所有决策的前提"`
6. **build_all_pairs() 输出排序**：Node_A / Node_B 字典序，A11 断言验证

### 同输入同输出

只要 Register 不变，每次运行：
- RELATED = 3 组（APIKEY-D1↔APIKEY-D10 L56, APIKEY-D7↔RBAC-D6 L51, APIKEY-D9↔RBAC-D8 L53）
- PREREQUISITE = 4 条（D7→D1/D6/APIKEY-D7/D8）
- UNCLASSIFIED = 9 组（D7 歧义链）
- NO_DECLARED = 75 组
- 退出码 0，15 项断言全 PASS

### 不可变性假设

以下任一变化将导致输出不同，必须同步更新文档并重新断言：

| 变化 | 影响 |
|---|---|
| Register 行数或内容变更 | 所有统计值可能变化 |
| NODES 集合增删（严禁） | EXPECTED_PAIR_COUNT 变化 |
| parse_related_from_matrix 逻辑修改 | RELATED 数可能变化 |
| parse_prerequisite_from_tree 缩进计算修改 | PREREQUISITE 方向边数可能变化（如改 _tree_indent 包含 box-drawing） |
| build_all_pairs 优先级链修改 | 四类分布可能重排 |

---

## 四类分布概览

| 类别 | 数量 | 占比 | 典型成员 |
|---|---|---|---|
| PREREQUISITE | 4 | 4.4% | D7→D1, D7→D6, D7→APIKEY-D7, D7→D8 |
| RELATED | 3 | 3.3% | APIKEY-D1↔APIKEY-D10, APIKEY-D7↔RBAC-D6, APIKEY-D9↔RBAC-D8 |
| UNCLASSIFIED_PENDING_CONFIRMATION | 9 | 9.9% | D7↔{D2,D3,D4,D5,APIKEY-D1,D2,D4,D9,D10} |
| NO_DECLARED_RELATIONSHIP | 75 | 82.4% | 其余所有 pair |

---

## 执行声明

- **Git HEAD**: `3e774b2553d4d977890a54213256dff663476524`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码）
- **测试执行**: `GOVERNANCE_SCRIPT_TEST_PASSED`（test_generate_pairs.py 20 项全 PASS + generate_pairs.py 15 项断言全 PASS）
- **业务签署**: 不执行（9 组 UNCLASSIFIED_PENDING_CONFIRMATION 待业务负责人确认 D7 真实范围）
- **文档生成时间戳**: 2026-12-06
