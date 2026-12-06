# STAGE 17 — RBAC P1 — Phase 2.14 Errata（被证伪结论清单）

| Git 四元组 | 值 |
|---|---|
| PREVIOUS_PHASE_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| AUDIT_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |
| 本轮工作树 | 初始干净 → 修改 `generate_pairs.py` + 新建 `test_generate_pairs.py` + 新建 10 份 md |

---

## 0. 前言

Phase 2.14 于 `generate_pairs.py` 中保留了三组硬编码关系常量：

```python
REGISTER_RELATED = (
    ("APIKEY-D1", "APIKEY-D10"),
    ("APIKEY-D9", "RBAC-D8"),
    ("APIKEY-D7", "RBAC-D6"),
)
REGISTER_PREREQUISITE = (
    ("RBAC-D7", "RBAC-D6"),
    ("RBAC-D7", "APIKEY-D7"),
    ("RBAC-D7", "RBAC-D1"),
    ("RBAC-D7", "RBAC-D8"),
)
D7_AMBIGUOUS_NODES = [
    "RBAC-D2", "RBAC-D3", "RBAC-D4", "RBAC-D5",
    "APIKEY-D1", "APIKEY-D2", "APIKEY-D4", "APIKEY-D9", "APIKEY-D10",
]
```

Phase 2.15 版本**完全删除**上述三个常量，并改用 `parse_related_from_matrix(lines)` / `parse_prerequisite_from_tree(lines)` / `detect_d7_ambiguity(lines)` 从 Register 原文动态解析。两者输出**完全一致**（RELATED=3, PREREQUISITE=4, UNCLASSIFIED=9, NO_DECLARED=75, TOTAL=91），但数据来源的真实性被纠正。

Phase 2.14 文档中多处声称数据"来自 Register 原文"，实则是**从硬编码常量派生**。本 Errata 逐条列出被证伪结论。

---

## 1. 被证伪结论清单

### E1：generate_pairs.py 仍有 REGISTER_RELATED 硬编码常量

| 维度 | 内容 |
|---|---|
| **问题描述** | Phase 2.14 `generate_pairs.py` 定义了 `REGISTER_RELATED`（3 条 tuple）、`REGISTER_PREREQUISITE`（4 条 tuple）、`D7_AMBIGUOUS_NODES`（9 个节点 list）三个硬编码常量——**均不读取 Register 文件** |
| **证据** | Phase 2.14 版本 `generate_pairs.py` 代码行（Phase 2.15 版本已删除，当前代码仅留 `NODES` 为常量，其他全部解析生成） |
| **修正** | Phase 2.15 删除三常量，改用 `parse_related_from_matrix(lines)` 从 Register §三 关联矩阵、`parse_prerequisite_from_tree(lines)` 从 §四 阻塞链、`detect_d7_ambiguity(lines)` 从 L63 动态解析 |
| **影响** | 数据来源真实性恢复。硬编码常量与 Register 当前内容可能漂移，解析器自动追踪 Register 变更 |
| **状态分类** | SOURCE_FACT（已验证删除） |

---

### E2：RELATED 数量声称 2，实际 Register 解析出 3

| 维度 | 内容 |
|---|---|
| **问题描述** | Phase 2.14 某文档（`RELATION_STATISTICS_REPORT.md`）曾声称 RELATED=2 |
| **证据** | Phase 2.15 解析器从 Register §三 关联矩阵解析出 **3 组 RELATED**：<br>① `APIKEY-D1 ↔ APIKEY-D10` L56<br>② `APIKEY-D9 ↔ RBAC-D8` L53<br>③ `APIKEY-D7 ↔ RBAC-D6` L51<br>**均通过原文双节点同时出现验证**（T3 测试） |
| **修正** | RELATED 数量修正为 3，每条均附 Register 行号 + 原文 excerpt |
| **影响** | 91 对矩阵中 RELATED 字段与 Register 真实内容精确对齐 |
| **状态分类** | SOURCE_FACT（脚本实际运行输出） |

---

### E3：Phase 2.14 Final Report 新建文件数 5，实际 10

| 维度 | 内容 |
|---|---|
| **问题描述** | Phase 2.14 `FINAL_REPORT.md` 声称本轮新建治理文档数为 5 |
| **证据** | Phase 2.14 目录中实际 `STAGE_17_RBAC_P1_PHASE2_14_*.md` 文件为 **10 份**：Baseline Audit / Canonical 91-Pair Matrix / Cross-Document Consistency Audit / D7 Authority Reconciliation / D7 Business Confirmation Request / Final Report / Organization All Fact Correction / Relation Source Evidence Register / Relation Statistics Report / Script Validation Report |
| **修正** | 文件数修正为 10 |
| **影响** | Git 差异清单完整性描述更准确 |
| **状态分类** | SOURCE_FACT（Glob 匹配实际文件） |

---

### E4：Phase 2.14 交叉审计未覆盖 RELATED 解析真实性

| 维度 | 内容 |
|---|---|
| **问题描述** | Phase 2.14 `CROSS_DOCUMENT_CONSISTENCY_AUDIT.md` 做了 10 项交叉审计，但未检查"RELATED 是否来自 Register 原文"——数据来自硬编码常量这一事实未被暴露 |
| **证据** | Phase 2.14 审计清单只验证"RELATED=3 与其他文档一致"、"统计可复现"，但未溯源到 Register 文件是否真有这 3 条声明 |
| **修正** | Phase 2.15 新增 T3 测试：每条 RELATED 的 node_a/node_b 必须同时出现在 Register 原文行中；新增 T16 测试：精确断言 RELATED 数量与具体 pair |
| **影响** | 审计链条从「文档间自洽」升级为「文档 ↔ 源码 ↔ Register 三向一致」 |
| **状态分类** | DERIVED_RESULT（Phase 2.15 新增验证维度） |

---

### E5：Phase 2.14 脚本验证报告声称"所有 RELATED 来自 Register 原文"，但实际常量硬编码

| 维度 | 内容 |
|---|---|
| **问题描述** | Phase 2.14 `SCRIPT_VALIDATION_REPORT.md` 中关于 RELATED 的描述使用了"Register 原文驱动"、"自动解析"字样——但脚本实际用的是 `REGISTER_RELATED` 硬编码 tuple，与 Register 文件**无任何读取关系** |
| **证据** | Phase 2.14 版本 `generate_pairs.py` 无 `open("...BUSINESS_DECISION_REGISTER.md")` 调用——§三 关联矩阵从未被读取 |
| **修正** | Phase 2.15 `parse_related_from_matrix()` 显式遍历 Register §三 Markdown 表格，逐行提取"决策"列和"关联决策"列，解析结果用原文双节点同时出现验证 |
| **影响** | 本 Errata 替代 Phase 2.14 中涉及 RELATED 来源真实性的所有声明 |
| **状态分类** | SOURCE_FACT（Phase 2.15 源码对比） |

---

## 2. 被证伪项影响范围

| 被证伪项 | 直接影响文档 | 间接影响文档 |
|---|---|---|
| E1 硬编码常量存在 | Phase 2.14 `SCRIPT_VALIDATION_REPORT.md`、`CANONICAL_91_PAIR_MATRIX.md` | Phase 2.14 所有引用"脚本自动解析"的文档 |
| E2 RELATED 数量 | Phase 2.14 `RELATION_STATISTICS_REPORT.md` | Phase 2.14 Final Report 的统计章节 |
| E3 新建文件数 | Phase 2.14 `FINAL_REPORT.md` | 无重大间接影响 |
| E4 审计覆盖 | Phase 2.14 `CROSS_DOCUMENT_CONSISTENCY_AUDIT.md` | Phase 2.14 所有声称"验证完备"的文档 |
| E5 来源声明 | Phase 2.14 `SCRIPT_VALIDATION_REPORT.md` | Phase 2.14 Final Report |

---

## 3. Phase 2.15 修正策略

| 被证伪项 | Phase 2.15 修正 |
|---|---|
| E1 | 三常量删除 → 三个解析函数从 Register 原文驱动 |
| E2 | RELATED 精确 3 组，T16 测试锁定 |
| E3 | 本 Errata 记录，不回改 Phase 2.14 文档（历史冻结） |
| E4 | 新增 T3（原文双节点验证）+ T16（精确 pair 断言）+ T12（行号范围） |
| E5 | 本 Errata 显式纠正，Phase 2.15 `generate_pairs.py` docstring 明确记录"完全删除硬编码常量" |

---

## 4. Phase 2.14 历史冻结声明

**Phase 2.14 文档保持原样，不做就地修改。** 所有证伪内容由本 Errata 文档（Phase 2.15）承载。历史文档冻结的原因：
1. Git 历史完整性——就地修改会破坏 commit message 与文件内容的对应关系。
2. 审计可追溯性——Phase 2.14 文档中被证伪的段落**仍可阅读**，但读者会被引导至本 Errata。
3. 文档版本演进的自然规律——每个 Phase 产出下一 Phase 的输入和自检。

---

**执行声明**: 本 Errata 基于 Phase 2.14 `generate_pairs.py` 与 Phase 2.15 `generate_pairs.py` 源码对比、Phase 2.14/2.15 目录 Glob 匹配、以及 Phase 2.15 `python -m pytest test_generate_pairs.py -v` 20 项测试全部 PASS 的结果。**未修改 backend/ 下任何文件，未修改 Phase 2.14 历史文档。**

*报告生成时间：2026-12-06*
