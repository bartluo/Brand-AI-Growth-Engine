# Stage 17 / RBAC P1 / Phase 2.14 — Canonical 91-Pair Matrix

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| PREVIOUS_HEAD | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| AUDIT_HEAD | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| REMOTE_MASTER_HEAD | `bba76ed` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |

---

## 分类优先级规则

```
优先级（互斥，高优先级覆盖低）:
  1. PREREQUISITE — Register §四 阻塞链声明的有方向前置关系
  2. RELATED — Register §三 关联矩阵声明的无方向关联
  3. UNCLASSIFIED_PENDING_CONFIRMATION — D7 与关联矩阵未声明但 L63 文字暗示的 9 个节点（D2/D3/D4/D5 + APIKEY-D1/D2/D4/D9/D10）
  4. NO_DECLARED_RELATIONSHIP — Register 全文无任何声明
```

**重要**：PREREQUISITE 证据也出现在关联矩阵中（如 D7↔D1 见 L50 和 L66），但阻塞链方向信息更精确 → 分类为 PREREQUISITE，不再重复计入 RELATED。Phase 2.13 未执行此优先级规则，导致 7 组虚假 RELATED。

---

## 完整 91 行矩阵

生成时间戳：`2026-12-06` · 脚本：`generate_pairs.py`（Phase 2.14 修正版） · 权威源：`STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（85 行，无变更）

| # | Node_A | Node_B | Relation_Type | Evidence_Source | Evidence_Location | Evidence_Quote | Evidence_Classification | Confidence | Review_Note |
|---|---|---|---|---|---|---|---|---|---|
| 1 | APIKEY-D1 | APIKEY-D10 | RELATED | Register 关联矩阵 | L56 | "APIKEY-D1 \| APIKEY-D10" | SOURCE_FACT | HIGH | Register §三 L56 明确声明 |
| 2 | APIKEY-D1 | APIKEY-D2 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D2 无关联矩阵行 |
| 3 | APIKEY-D1 | APIKEY-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 4 | APIKEY-D1 | APIKEY-D7 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 5 | APIKEY-D1 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 6 | APIKEY-D1 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 7 | APIKEY-D1 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D2 无关联矩阵行 |
| 8 | APIKEY-D1 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D3 无关联矩阵行 |
| 9 | APIKEY-D1 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D4 无关联矩阵行 |
| 10 | APIKEY-D1 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D5 无关联矩阵行 |
| 11 | APIKEY-D1 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 12 | APIKEY-D1 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | Register 冲突 | L63 vs 阻塞链未展开 | L63 "所有决策的前提" 文字暗示覆盖，但阻塞链只展开 D1/D6/D8 | BUSINESS_DECISION_PENDING | MEDIUM | D7 歧义链 |
| 13 | APIKEY-D1 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 14 | APIKEY-D10 | APIKEY-D2 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | APIKEY-D10 无关联矩阵行 |
| 15 | APIKEY-D10 | APIKEY-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 16 | APIKEY-D10 | APIKEY-D7 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 17 | APIKEY-D10 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 18 | APIKEY-D10 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 19 | APIKEY-D10 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D2/D10 均无关联矩阵行 |
| 20 | APIKEY-D10 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 21 | APIKEY-D10 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 22 | APIKEY-D10 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 23 | APIKEY-D10 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 24 | APIKEY-D10 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | Register 冲突 | L63 vs 阻塞链未展开 | D7 ↔ APIKEY-D10 — 关联矩阵未声明，但 L63 暗示覆盖 | BUSINESS_DECISION_PENDING | MEDIUM | D7 歧义链 |
| 25 | APIKEY-D10 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 26 | APIKEY-D2 | APIKEY-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | APIKEY-D2 无关联矩阵行 |
| 27 | APIKEY-D2 | APIKEY-D7 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 28 | APIKEY-D2 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 29 | APIKEY-D2 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 30 | APIKEY-D2 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | 双方均无关联矩阵行 |
| 31 | APIKEY-D2 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 32 | APIKEY-D2 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 33 | APIKEY-D2 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 34 | APIKEY-D2 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 35 | APIKEY-D2 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | Register 冲突 | L63 vs 阻塞链未展开 | D7 ↔ APIKEY-D2 — 关联矩阵未声明，但 L63 暗示覆盖 | BUSINESS_DECISION_PENDING | MEDIUM | D7 歧义链 |
| 36 | APIKEY-D2 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 37 | APIKEY-D4 | APIKEY-D7 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 38 | APIKEY-D4 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 39 | APIKEY-D4 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 40 | APIKEY-D4 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 41 | APIKEY-D4 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 42 | APIKEY-D4 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 43 | APIKEY-D4 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 44 | APIKEY-D4 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 45 | APIKEY-D4 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | Register 冲突 | L63 vs 阻塞链未展开 | D7 ↔ APIKEY-D4 — 关联矩阵 L55 明确写 "—" 但 L63 暗示覆盖 | BUSINESS_DECISION_PENDING | MEDIUM | D7 歧义链；L55 明示无关联增加复杂度 |
| 46 | APIKEY-D4 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 47 | APIKEY-D7 | APIKEY-D9 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 48 | APIKEY-D7 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 49 | APIKEY-D7 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 50 | APIKEY-D7 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 51 | APIKEY-D7 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 52 | APIKEY-D7 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 53 | APIKEY-D7 | RBAC-D6 | PREREQUISITE | Register 阻塞链 | L64 | "RBAC-D6 └─ APIKEY-D7"（二级前置） | SOURCE_FACT | HIGH | RBAC-D6 → APIKEY-D7 |
| 54 | APIKEY-D7 | RBAC-D7 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D7 阻塞链未直接指向 APIKEY-D7；D7 前置 D6，D6 前置 D7 |
| 55 | APIKEY-D7 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 56 | APIKEY-D9 | RBAC-D1 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 57 | APIKEY-D9 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 58 | APIKEY-D9 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 59 | APIKEY-D9 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 60 | APIKEY-D9 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 61 | APIKEY-D9 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 62 | APIKEY-D9 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | Register 冲突 | L63 vs 阻塞链未展开 | D7 ↔ APIKEY-D9 — 关联矩阵未声明，但 L63 暗示覆盖 | BUSINESS_DECISION_PENDING | MEDIUM | D7 歧义链 |
| 63 | APIKEY-D9 | RBAC-D8 | RELATED | Register 关联矩阵 | L53 | "RBAC-D8 \| APIKEY-D9" | SOURCE_FACT | HIGH | Register §三 L53 明确声明 |
| 64 | RBAC-D1 | RBAC-D2 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D2 无关联矩阵行 |
| 65 | RBAC-D1 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D3 无关联矩阵行 |
| 66 | RBAC-D1 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D4 无关联矩阵行 |
| 67 | RBAC-D1 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D5 无关联矩阵行 |
| 68 | RBAC-D1 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 69 | RBAC-D1 | RBAC-D7 | PREREQUISITE | Register 阻塞链 | L66 | "RBAC-D7 ├─ RBAC-D1" | SOURCE_FACT | HIGH | RBAC-D7 → RBAC-D1 |
| 70 | RBAC-D1 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 71 | RBAC-D2 | RBAC-D3 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D2/D3 均无关联矩阵行 |
| 72 | RBAC-D2 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D2/D4 均无关联矩阵行 |
| 73 | RBAC-D2 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D2/D5 均无关联矩阵行 |
| 74 | RBAC-D2 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D2 无关联矩阵行 |
| 75 | RBAC-D2 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | Register 冲突 | L63 vs 阻塞链未展开 | D7 ↔ RBAC-D2 — 关联矩阵未声明，但 L63 暗示覆盖 | BUSINESS_DECISION_PENDING | MEDIUM | D7 歧义链 |
| 76 | RBAC-D2 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 77 | RBAC-D3 | RBAC-D4 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D3/D4 均无关联矩阵行 |
| 78 | RBAC-D3 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D3/D5 均无关联矩阵行 |
| 79 | RBAC-D3 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D3 无关联矩阵行 |
| 80 | RBAC-D3 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | Register 冲突 | L63 vs 阻塞链未展开 | D7 ↔ RBAC-D3 — 关联矩阵未声明，但 L63 暗示覆盖 | BUSINESS_DECISION_PENDING | MEDIUM | D7 歧义链 |
| 81 | RBAC-D3 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 82 | RBAC-D4 | RBAC-D5 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D4/D5 均无关联矩阵行 |
| 83 | RBAC-D4 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D4 无关联矩阵行 |
| 84 | RBAC-D4 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | Register 冲突 | L63 vs 阻塞链未展开 | D7 ↔ RBAC-D4 — 关联矩阵未声明，但 L63 暗示覆盖 | BUSINESS_DECISION_PENDING | MEDIUM | D7 歧义链 |
| 85 | RBAC-D4 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 86 | RBAC-D5 | RBAC-D6 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | D5 无关联矩阵行 |
| 87 | RBAC-D5 | RBAC-D7 | UNCLASSIFIED_PENDING_CONFIRMATION | Register 冲突 | L63 vs 阻塞链未展开 | D7 ↔ RBAC-D5 — 关联矩阵未声明，但 L63 暗示覆盖 | BUSINESS_DECISION_PENDING | MEDIUM | D7 歧义链；Phase 2.13 错误标记为 RELATED |
| 88 | RBAC-D5 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 89 | RBAC-D6 | RBAC-D7 | PREREQUISITE | Register 阻塞链 | L64 | "RBAC-D7 ├─ RBAC-D6" | SOURCE_FACT | HIGH | RBAC-D7 → RBAC-D6 |
| 90 | RBAC-D6 | RBAC-D8 | NO_DECLARED_RELATIONSHIP | Register 全文 | — | 无声明 | SOURCE_FACT | HIGH | — |
| 91 | RBAC-D7 | RBAC-D8 | PREREQUISITE | Register 阻塞链 | L67 | "RBAC-D7 └─ RBAC-D8" | SOURCE_FACT | HIGH | RBAC-D7 → RBAC-D8 |

---

## 执行声明

- **Git HEAD**: `bba76ed7b8d9943100b54a83efa0ef31fcdba397`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码）
- **测试执行**: NOT_RUN
- **业务签署**: 不执行（所有 BUSINESS_DECISION_PENDING 项保持未决）
- **文档生成时间戳**: 2026-12-06
