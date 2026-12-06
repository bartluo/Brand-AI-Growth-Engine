# Stage 17 / RBAC P1 / Phase 2.14 — Relation Statistics Report

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| PREVIOUS_HEAD | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| AUDIT_HEAD | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` |
| REMOTE_MASTER_HEAD | `bba76ed` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |

---

## 脚本执行信息

- **脚本**: `generate_pairs.py`（Phase 2.14 修正版）
- **执行时间戳**: 2026-12-06
- **退出码**: 0（成功）
- **权威源**: `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（85 行，无变更）
- **Node 集合（固定，严禁增删）**:
  - RBAC-D1 ~ RBAC-D8（8 项）
  - APIKEY-D1, D2, D4, D7, D9, D10（6 项）
  - **合计 14 项**（废弃编号 APIKEY-D3/D5/D6/D8 不存在）

---

## 完整统计指标

| 指标 | 值 | 类型 | 计算方式 |
|---|---|---|---|
| NODE_COUNT | 14 | SOURCE_FACT | 固定节点集合长度 |
| EXPECTED_UNORDERED_PAIR_COUNT | 91 | DERIVED_RESULT | 14 × 13 / 2 = 91 |
| GENERATED_PAIR_COUNT | 91 | DERIVED_RESULT | 脚本生成全部对 |
| UNIQUE_PAIR_COUNT | 91 | DERIVED_RESULT | 去重后 |
| DUPLICATE_PAIR_COUNT | 0 | DERIVED_RESULT | 无重复 |
| CONFLICTING_PAIR_COUNT | 0 | DERIVED_RESULT | 无证据冲突 |
| **PREREQUISITE_COUNT** | **4** | **SOURCE_FACT** | Register §四 阻塞链边数（有方向） |
| **RELATED_COUNT** | **2** | **SOURCE_FACT** | Register §三 关联矩阵未被 PREREQUISITE 覆盖的声明 |
| JOINT_DECISION_COUNT | 0 | DERIVED_RESULT | Register 无联合决策声明 |
| **UNCLASSIFIED_PENDING_CONFIRMATION_COUNT** | **9** | **BUSINESS_DECISION_PENDING** | D7 与 9 个歧义节点 |
| **NO_DECLARED_RELATIONSHIP_COUNT** | **76** | **SOURCE_FACT** | Register 全文无任何声明 |
| UNSUPPORTED_PREREQUISITE_COUNT | 0 | DERIVED_RESULT | 所有 4 条边都有 Register 行号可追溯 |
| UNSUPPORTED_RELATED_COUNT | 0 | DERIVED_RESULT | 所有 2 组 RELATED 都有 Register 行号可追溯 |
| MISSING_EVIDENCE_COUNT | 0 | DERIVED_RESULT | 所有 PREREQUISITE/RELATED 对都有证据 |
| UNKNOWN_NODE_COUNT | 0 | DERIVED_RESULT | 无未知节点引用 |
| **CLASSIFICATION_COVERAGE** | **91/91 (100%)** | **DERIVED_RESULT** | 所有 91 对均被四类之一覆盖 |

---

## Phase 2.13 vs 2.14 统计对比表

| 指标 | Phase 2.13（错误版本） | Phase 2.14（修正版本） | 差异原因 |
|---|---|---|---|
| NODE_COUNT | 14 | 14 | 一致 |
| EXPECTED_PAIR_COUNT | 91 | 91 | 一致 |
| GENERATED_PAIR_COUNT | 91 | 91 | 一致 |
| **PREREQUISITE** | **?**（Phase 2.13 文档未明确列出精确数） | **4** | 阻塞链实际只有 4 条边 |
| **RELATED** | **7** | **2** | Phase 2.13 硬编码了 5 组 Register 未声明的 RELATED |
| **UNSUPPORTED_RELATED** | **5**（硬编码无证据） | **0** | Phase 2.14 移除所有无证据 RELATED |
| UNCLASSIFIED_PENDING_CONFIRMATION | ? | 9 | D7 歧义链（Phase 2.13 把 D7↔D5 错误归入 RELATED 导致歧义链成员数变化） |
| NO_DECLARED_RELATIONSHIP | ? | 76 | 正确分类 |
| **证据来源** | **脚本硬编码 + Register 部分** | **仅 Register 逐行提取** | Phase 2.14 脚本只从 Register 实际存在的行提取 |
| **证据行号引用** | **虚构行号（如 L47, L48）** | **真实行号（L50~L56, L63~L67）** | Register §三表格只有 7 行数据 |

### Phase 2.13 硬编码的 5 组虚假 RELATED

| 虚假 RELATED | Register 实际情况 | Phase 2.14 正确分类 |
|---|---|---|
| RBAC-D1 ↔ RBAC-D2 | Register 关联矩阵无 D2 行，D1 的关联决策列只有 RBAC-D7（L52） | NO_DECLARED_RELATIONSHIP |
| RBAC-D1 ↔ RBAC-D3 | Register 关联矩阵无 D3 行 | NO_DECLARED_RELATIONSHIP |
| RBAC-D2 ↔ RBAC-D3 | Register 关联矩阵既无 D2 也无 D3 行 | NO_DECLARED_RELATIONSHIP |
| RBAC-D2 ↔ RBAC-D4 | Register 关联矩阵既无 D2 也无 D4 行 | NO_DECLARED_RELATIONSHIP |
| RBAC-D5 ↔ RBAC-D7 | Register 关联矩阵无 D5 行 | **UNCLASSIFIED_PENDING_CONFIRMATION**（D7 歧义链） |

---

## 12 项校验结果

`generate_pairs.py` Phase 2.14 内置的 12 项断言，全部通过：

| # | 校验项 | 结果 | 说明 |
|---|---|---|---|
| V1 | NODE_COUNT == 14 | ✅ PASS | 固定节点集合 14 项 |
| V2 | EXPECTED_PAIR_COUNT == 91 | ✅ PASS | C(14,2) = 91 |
| V3 | GENERATED_PAIR_COUNT == 91 | ✅ PASS | 脚本生成全部 91 对 |
| V4 | UNIQUE_PAIR_COUNT == 91 | ✅ PASS | 去重后仍 91 对 |
| V5 | DUPLICATE_PAIR_COUNT == 0 | ✅ PASS | 无重复对 |
| V6 | CLASSIFICATION_SUM == 91 | ✅ PASS | 四类之和 = 91 |
| V7 | UNKNOWN_NODE_COUNT == 0 | ✅ PASS | 所有节点都在固定集合内 |
| V8 | All pairs in correct lexicographic order | ✅ PASS | Node_A < Node_B 字典序 |
| V9 | All PREREQUISITE edges have directional evidence | ✅ PASS | 4 条边都含 "→" 方向信息 |
| V10 | RELATED count == 2（Register 实际声明 + 未被 PREREQUISITE 覆盖） | ✅ PASS | Register §三实际只声明 2 组未被覆盖的 RELATED |
| V11 | All relation types in expected set | ✅ PASS | {PREREQUISITE, RELATED, UNCLASSIFIED_PENDING_CONFIRMATION, NO_DECLARED_RELATIONSHIP} |
| V12 | Output is deterministically sorted | ✅ PASS | 同输入同输出 |

---

## 可重复性声明

脚本 `generate_pairs.py` Phase 2.14 的输出**完全确定性**：
- 固定节点集合 NODES（14 项），按代码中的列表顺序排列
- 使用 `itertools.combinations(NODES, 2)` 生成所有无向对，按字典序
- 分类逻辑完全由 Register 原文 + 代码中硬编码的 D7_AMBIGUOUS_NODES 集合决定
- 脚本内置的 V12 断言验证了输出排序的确定性

**同输入同输出**：只要 Register 文件不变（85 行，无变更），Phase 2.14 generate_pairs.py 的输出每次运行完全一致。

---

## 四类分布概览

```
PREREQUISITE (4)  ████                          4.4%
RELATED (2)       ██                            2.2%
UNCLASSIFIED (9)  █████████                    9.9%
NO_DECLARED (76)  ████████████████████████████████████████████████████████████████████████████████████████████████  83.5%
```

### PREREQUISITE 完整成员

1. RBAC-D7 → RBAC-D6（L64）
2. RBAC-D6 → APIKEY-D7（L65，二级）
3. RBAC-D7 → RBAC-D1（L66）
4. RBAC-D7 → RBAC-D8（L67）

### RELATED 完整成员

1. APIKEY-D1 ↔ APIKEY-D10（L56）
2. RBAC-D8 ↔ APIKEY-D9（L53）

### UNCLASSIFIED_PENDING_CONFIRMATION 完整成员（9 组 D7 歧义链）

1. RBAC-D7 ↔ RBAC-D2
2. RBAC-D7 ↔ RBAC-D3
3. RBAC-D7 ↔ RBAC-D4
4. RBAC-D7 ↔ RBAC-D5
5. RBAC-D7 ↔ APIKEY-D1
6. RBAC-D7 ↔ APIKEY-D2
7. RBAC-D7 ↔ APIKEY-D4
8. RBAC-D7 ↔ APIKEY-D9
9. RBAC-D7 ↔ APIKEY-D10

### NO_DECLARED_RELATIONSHIP 完整成员（76 组）

即所有不在上述三类中的 76 对。详见文档 2 完整矩阵 #2~#11, #13~#23, #25~#46, #47~#52, #54~#61, #64~#74, #76~#79, #81~#83, #85~#86, #88, #90 行。

---

## 执行声明

- **Git HEAD**: `bba76ed7b8d9943100b54a83efa0ef31fcdba397`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码）
- **测试执行**: NOT_RUN
- **业务签署**: 不执行（9 组 UNCLASSIFIED_PENDING_CONFIRMATION 待业务负责人确认）
- **文档生成时间戳**: 2026-12-06
