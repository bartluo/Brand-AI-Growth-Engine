# Stage 17 / RBAC P1 / Phase 2.15 — Canonical 91-Pair Matrix

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| PREVIOUS_PHASE_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| AUDIT_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| REMOTE_MASTER_HEAD | `3e774b2` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |

---

## 分类优先级规则（SOURCE_FACT，Phase 2.15 generate_pairs.py build_all_pairs()）

```
优先级（互斥，高优先级覆盖低）:
  1. PREREQUISITE — Register §四 阻塞链声明的有方向前置关系
  2. RELATED       — Register §三 关联矩阵声明的无方向关联
                     （双节点原文验证通过）
  3. UNCLASSIFIED_PENDING_CONFIRMATION — RBAC-D7 歧义链
                     （L63 "所有决策的前提" 文字 + 阻塞链/关联矩阵均未明确覆盖）
  4. NO_DECLARED_RELATIONSHIP — Register 全文（§三 + §四）无任何声明
```

**重要**：关联矩阵中 D7↔D1 / D7↔D6 / D7↔D8 也出现了（L50），但阻塞链提供了方向（D7→D1 / D7→D6 / D7→D8）→ 被覆盖为 PREREQUISITE，不再计 RELATED。

Phase 2.15 新增解析器行为：关联矩阵 L51 的 APIKEY-D7↔RBAC-D6 **未被** PREREQUISITE 覆盖——因为 Phase 2.15 解析器从阻塞链机械提取方向时，只抓到了 D7→APIKEY-D7（D7 的直接子节点），未抓到 D6→APIKEY-D7（缩进相等导致 break）。关联矩阵声明的 RELATED 自然保留。

---

## 完整 91 行矩阵

生成时间戳：`2026-12-06` · 脚本：`generate_pairs.py`（Phase 2.15 Register-Parse 版本） · 权威源：`STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（85 行，无变更）

**列定义**：

| 列 | 含义 | 类型 |
|---|---|---|
| Pair_ID | 字典序编号 1-91 | DERIVED_RESULT |
| Node_A | 字典序较小节点 | SOURCE_FACT（固定 NODES 集合） |
| Node_B | 字典序较大节点 | SOURCE_FACT（固定 NODES 集合） |
| Relation_Type | PREREQUISITE / RELATED / UNCLASSIFIED_PENDING_CONFIRMATION / NO_DECLARED_RELATIONSHIP | DERIVED_RESULT |
| Direction | PREREQUISITE 方向（父→子），其他为 — | SOURCE_FACT（阻塞链） |
| Source_File | Register 文件名 | SOURCE_FACT |
| Source_Section | §三 关联矩阵 / §四 阻塞链 / §三 + §四 / §四 阻塞链标题文字歧义 | SOURCE_FACT |
| Source_Line_Start | 证据起始行号 | SOURCE_FACT |
| Source_Line_End | 证据结束行号 | SOURCE_FACT |
| Source_Excerpt | Register 原文摘录 | SOURCE_FACT |
| Evidence_Type | SOURCE_FACT / BUSINESS_DECISION_PENDING / SOURCE_FACT — 检查范围完整但无命中 | SOURCE_FACT |
| Confidence | HIGH（有原文）/ MEDIUM（歧义） | DERIVED_RESULT |
| Validation_Status | VERIFIED / AMBIGUOUS — 需业务负责人确认 | SOURCE_FACT |
| Notes | 分类说明 | DERIVED_RESULT |

| Pair_ID | Node_A | Node_B | Relation_Type | Direction | Source_File | Source_Section | Source_Line_Start | Source_Line_End | Source_Excerpt | Evidence_Type | Confidence | Validation_Status | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | APIKEY-D1 | APIKEY-D10 | RELATED | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 关联矩阵 | 56 | 56 | \| APIKEY-D1 \| APIKEY-D10 \| — \| TAK-8, TAK-9 \| ApiKey FK SET NULL \| | SOURCE_FACT | HIGH | VERIFIED | 关联矩阵双节点验证 |
| 2 | APIKEY-D1 | APIKEY-D2 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ APIKEY-D2 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 3 | APIKEY-D1 | APIKEY-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ APIKEY-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 4 | APIKEY-D1 | APIKEY-D7 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ APIKEY-D7 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 5 | APIKEY-D1 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ APIKEY-D9 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 6 | APIKEY-D1 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ RBAC-D1 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 7 | APIKEY-D1 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ RBAC-D2 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 8 | APIKEY-D1 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ RBAC-D3 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 9 | APIKEY-D1 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ RBAC-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 10 | APIKEY-D1 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 11 | APIKEY-D1 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 12 | APIKEY-D1 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链标题文字歧义 | 63 | 63 | RBAC-D7 三层权限分类（所有决策的前提） | BUSINESS_DECISION_PENDING | MEDIUM | AMBIGUOUS — 需业务负责人确认 D7 真实范围 | L63 文字泛化性声明 vs 阻塞链仅展开 3 项 → 保留歧义 |
| 13 | APIKEY-D1 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D1 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 14 | APIKEY-D10 | APIKEY-D2 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ APIKEY-D2 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 15 | APIKEY-D10 | APIKEY-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ APIKEY-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 16 | APIKEY-D10 | APIKEY-D7 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ APIKEY-D7 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 17 | APIKEY-D10 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ APIKEY-D9 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 18 | APIKEY-D10 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ RBAC-D1 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 19 | APIKEY-D10 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ RBAC-D2 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 20 | APIKEY-D10 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ RBAC-D3 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 21 | APIKEY-D10 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ RBAC-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 22 | APIKEY-D10 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 23 | APIKEY-D10 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 24 | APIKEY-D10 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链标题文字歧义 | 63 | 63 | RBAC-D7 三层权限分类（所有决策的前提） | BUSINESS_DECISION_PENDING | MEDIUM | AMBIGUOUS — 需业务负责人确认 D7 真实范围 | L63 文字泛化性声明 vs 阻塞链仅展开 3 项 → 保留歧义 |
| 25 | APIKEY-D10 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D10 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 26 | APIKEY-D2 | APIKEY-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ APIKEY-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 27 | APIKEY-D2 | APIKEY-D7 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ APIKEY-D7 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 28 | APIKEY-D2 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ APIKEY-D9 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 29 | APIKEY-D2 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ RBAC-D1 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 30 | APIKEY-D2 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ RBAC-D2 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 31 | APIKEY-D2 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ RBAC-D3 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 32 | APIKEY-D2 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ RBAC-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 33 | APIKEY-D2 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 34 | APIKEY-D2 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 35 | APIKEY-D2 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链标题文字歧义 | 63 | 63 | RBAC-D7 三层权限分类（所有决策的前提） | BUSINESS_DECISION_PENDING | MEDIUM | AMBIGUOUS — 需业务负责人确认 D7 真实范围 | L63 文字泛化性声明 vs 阻塞链仅展开 3 项 → 保留歧义 |
| 36 | APIKEY-D2 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D2 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 37 | APIKEY-D4 | APIKEY-D7 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D4 ↔ APIKEY-D7 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 38 | APIKEY-D4 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D4 ↔ APIKEY-D9 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 39 | APIKEY-D4 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D4 ↔ RBAC-D1 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 40 | APIKEY-D4 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D4 ↔ RBAC-D2 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 41 | APIKEY-D4 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D4 ↔ RBAC-D3 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 42 | APIKEY-D4 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D4 ↔ RBAC-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 43 | APIKEY-D4 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D4 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 44 | APIKEY-D4 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D4 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 45 | APIKEY-D4 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链标题文字歧义 | 63 | 63 | RBAC-D7 三层权限分类（所有决策的前提） | BUSINESS_DECISION_PENDING | MEDIUM | AMBIGUOUS — 需业务负责人确认 D7 真实范围 | L63 文字泛化性声明 vs 阻塞链仅展开 3 项 → 保留歧义 |
| 46 | APIKEY-D4 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D4 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 47 | APIKEY-D7 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D7 ↔ APIKEY-D9 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 48 | APIKEY-D7 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D7 ↔ RBAC-D1 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 49 | APIKEY-D7 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D7 ↔ RBAC-D2 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 50 | APIKEY-D7 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D7 ↔ RBAC-D3 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 51 | APIKEY-D7 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D7 ↔ RBAC-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 52 | APIKEY-D7 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D7 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 53 | APIKEY-D7 | RBAC-D6 | RELATED | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 关联矩阵 | 51 | 51 | \| RBAC-D6 \| APIKEY-D7, RBAC-D7 \| KP-5 \| T6, TAK-1 \| api_keys.py \| | SOURCE_FACT | HIGH | VERIFIED | 关联矩阵双节点验证 |
| 54 | APIKEY-D7 | RBAC-D7 | PREREQUISITE | RBAC-D7 → APIKEY-D7 | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链 | 63 | 65 | RBAC-D7 三层权限分类（所有决策的前提） \|→\|   │     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件） | SOURCE_FACT | HIGH | VERIFIED | 阻塞链明确方向 |
| 55 | APIKEY-D7 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D7 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 56 | APIKEY-D9 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D9 ↔ RBAC-D1 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 57 | APIKEY-D9 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D9 ↔ RBAC-D2 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 58 | APIKEY-D9 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D9 ↔ RBAC-D3 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 59 | APIKEY-D9 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D9 ↔ RBAC-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 60 | APIKEY-D9 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D9 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 61 | APIKEY-D9 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，APIKEY-D9 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 62 | APIKEY-D9 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链标题文字歧义 | 63 | 63 | RBAC-D7 三层权限分类（所有决策的前提） | BUSINESS_DECISION_PENDING | MEDIUM | AMBIGUOUS — 需业务负责人确认 D7 真实范围 | L63 文字泛化性声明 vs 阻塞链仅展开 3 项 → 保留歧义 |
| 63 | APIKEY-D9 | RBAC-D8 | RELATED | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 关联矩阵 | 53 | 53 | \| RBAC-D8 \| APIKEY-D9 \| KP-2 \| T4, TAK-6 \| dependencies.py \| | SOURCE_FACT | HIGH | VERIFIED | 关联矩阵双节点验证 |
| 64 | RBAC-D1 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D1 ↔ RBAC-D2 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 65 | RBAC-D1 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D1 ↔ RBAC-D3 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 66 | RBAC-D1 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D1 ↔ RBAC-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 67 | RBAC-D1 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D1 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 68 | RBAC-D1 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D1 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 69 | RBAC-D1 | RBAC-D7 | PREREQUISITE | RBAC-D7 → RBAC-D1 | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链 | 63 | 66 | RBAC-D7 三层权限分类（所有决策的前提） \|→\|   ├─ RBAC-D1 org_admin 继承规则 | SOURCE_FACT | HIGH | VERIFIED | 阻塞链明确方向 |
| 70 | RBAC-D1 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D1 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 71 | RBAC-D2 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D2 ↔ RBAC-D3 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 72 | RBAC-D2 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D2 ↔ RBAC-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 73 | RBAC-D2 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D2 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 74 | RBAC-D2 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D2 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 75 | RBAC-D2 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链标题文字歧义 | 63 | 63 | RBAC-D7 三层权限分类（所有决策的前提） | BUSINESS_DECISION_PENDING | MEDIUM | AMBIGUOUS — 需业务负责人确认 D7 真实范围 | L63 文字泛化性声明 vs 阻塞链仅展开 3 项 → 保留歧义 |
| 76 | RBAC-D2 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D2 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 77 | RBAC-D3 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D3 ↔ RBAC-D4 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 78 | RBAC-D3 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D3 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 79 | RBAC-D3 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D3 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 80 | RBAC-D3 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链标题文字歧义 | 63 | 63 | RBAC-D7 三层权限分类（所有决策的前提） | BUSINESS_DECISION_PENDING | MEDIUM | AMBIGUOUS — 需业务负责人确认 D7 真实范围 | L63 文字泛化性声明 vs 阻塞链仅展开 3 项 → 保留歧义 |
| 81 | RBAC-D3 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D3 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 82 | RBAC-D4 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D4 ↔ RBAC-D5 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 83 | RBAC-D4 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D4 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 84 | RBAC-D4 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链标题文字歧义 | 63 | 63 | RBAC-D7 三层权限分类（所有决策的前提） | BUSINESS_DECISION_PENDING | MEDIUM | AMBIGUOUS — 需业务负责人确认 D7 真实范围 | L63 文字泛化性声明 vs 阻塞链仅展开 3 项 → 保留歧义 |
| 85 | RBAC-D4 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D4 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 86 | RBAC-D5 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D5 ↔ RBAC-D6 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 87 | RBAC-D5 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链标题文字歧义 | 63 | 63 | RBAC-D7 三层权限分类（所有决策的前提） | BUSINESS_DECISION_PENDING | MEDIUM | AMBIGUOUS — 需业务负责人确认 D7 真实范围 | L63 文字泛化性声明 vs 阻塞链仅展开 3 项 → 保留歧义 |
| 88 | RBAC-D5 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D5 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 89 | RBAC-D6 | RBAC-D7 | PREREQUISITE | RBAC-D7 → RBAC-D6 | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链 | 63 | 64 | RBAC-D7 三层权限分类（所有决策的前提） \|→\|   ├─ RBAC-D6 api_key.manage 作用域明确 | SOURCE_FACT | HIGH | VERIFIED | 阻塞链明确方向 |
| 90 | RBAC-D6 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | — | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §三 + §四 | — | — | 关联矩阵 + 阻塞链完整检查后，RBAC-D6 ↔ RBAC-D8 无声明 | SOURCE_FACT — 检查范围完整但无命中 | HIGH | VERIFIED — 解析器覆盖全部关联矩阵行和阻塞链树节点 | ≠ 业务上绝对无关联，= 当前 Register 权威文档未声明 |
| 91 | RBAC-D7 | RBAC-D8 | PREREQUISITE | RBAC-D7 → RBAC-D8 | STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md | §四 阻塞链 | 63 | 67 | RBAC-D7 三层权限分类（所有决策的前提） \|→\|   └─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全） | SOURCE_FACT | HIGH | VERIFIED | 阻塞链明确方向 |

---

## RELATED 完整成员（3 组）

| # | Node_A | Node_B | 证据行 | 原文摘录 |
|---|---|---|---|---|
| 1 | APIKEY-D1 | APIKEY-D10 | L56 | `| APIKEY-D1 | APIKEY-D10 | — | TAK-8, TAK-9 | ApiKey FK SET NULL |` |
| 2 | APIKEY-D7 | RBAC-D6 | L51 | `| RBAC-D6 | APIKEY-D7, RBAC-D7 | KP-5 | T6, TAK-1 | api_keys.py |` |
| 3 | APIKEY-D9 | RBAC-D8 | L53 | `| RBAC-D8 | APIKEY-D9 | KP-2 | T4, TAK-6 | dependencies.py |` |

## PREREQUISITE 完整成员（4 组）

| # | Direction | 证据行 | 父节点原文 | 子节点原文 |
|---|---|---|---|---|
| 1 | D7 → D1 | L63-L66 | `RBAC-D7 三层权限分类（所有决策的前提）` | `├─ RBAC-D1 org_admin 继承规则` |
| 2 | D7 → D6 | L63-L64 | `RBAC-D7 三层权限分类（所有决策的前提）` | `├─ RBAC-D6 api_key.manage 作用域明确` |
| 3 | D7 → APIKEY-D7 | L63-L65 | `RBAC-D7 三层权限分类（所有决策的前提）` | `│     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件）` |
| 4 | D7 → D8 | L63-L67 | `RBAC-D7 三层权限分类（所有决策的前提）` | `└─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全）` |

**缩进说明**（SOURCE_FACT → DERIVED_RESULT）：阻塞链 L65（APIKEY-D7 行）前导空白 = 2，与 L64（RBAC-D6 行）和 L63 顶层 child_indent = 2 一致 → 被解析为 D7 的直接子节点。视觉层级（box-drawing 符号 `│` + `└─`）表达的 D6→APIKEY-D7 二级边因缩进相等未被机械提取。

## UNCLASSIFIED_PENDING_CONFIRMATION 完整成员（9 组，RBAC-D7 歧义链）

| Pair | 歧义来源 | 阻塞链是否覆盖 | 关联矩阵是否声明 |
|---|---|---|---|
| RBAC-D7 ↔ RBAC-D2 | L63 "所有决策" vs 阻塞链未展开 D2 | 否 | 否 |
| RBAC-D7 ↔ RBAC-D3 | 同上 | 否 | 否 |
| RBAC-D7 ↔ RBAC-D4 | 同上 | 否 | 否 |
| RBAC-D7 ↔ RBAC-D5 | 同上 | 否 | 否 |
| RBAC-D7 ↔ APIKEY-D1 | 同上 | 否 | 否 |
| RBAC-D7 ↔ APIKEY-D2 | 同上 | 否 | 否 |
| RBAC-D7 ↔ APIKEY-D4 | L55 显式 "—" 无关联 vs L63 泛化文字矛盾 | 否 | L55 明确无关联 |
| RBAC-D7 ↔ APIKEY-D9 | L63 "所有决策" vs 阻塞链未展开 | 否 | 否 |
| RBAC-D7 ↔ APIKEY-D10 | 同上 | 否 | 否 |

---

## 执行声明

- **Git HEAD**: `3e774b2553d4d977890a54213256dff663476524`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码）
- **测试执行**: `GOVERNANCE_SCRIPT_TEST_PASSED`（20 项全 PASS）
- **业务签署**: 不执行（9 组 UNCLASSIFIED_PENDING_CONFIRMATION 待业务负责人确认 D7 真实范围）
- **文档生成时间戳**: 2026-12-06
