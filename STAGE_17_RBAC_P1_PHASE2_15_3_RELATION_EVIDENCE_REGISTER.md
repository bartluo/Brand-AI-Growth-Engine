# Phase 2.15.3 — Relation Evidence Register（关系证据登记册）

**登记日期**：2026-12-07
**证据原则**：每条非 NO_DECLARED 关系必须可回溯到 Register 具体行号与原文摘录；拒绝类关系（非法树）不产出任何关系，仅留错误码证据。
**权威源**：`STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（85 行，SHA256 `C64D2ABC30CFB0844507097058D29917087F8B7AE1EC9189A5A7358D0F95E375`）

---

## 1. PREREQUISITE 证据（4 条，带完整 13 字段记录）

### E-1 RBAC-D7 → RBAC-D6
- 父行 L63 / 子行 L64；depth 0→1；子 branch_col=2、continuation=[]、ancestor_path=[RBAC-D7]
- 子原文：`  ├─ RBAC-D6 api_key.manage 作用域明确`
- validation_status=VERIFIED

### E-2 RBAC-D6 → APIKEY-D7（关键直接父子）
- 父行 L64 / 子行 L65；depth 1→2；父 branch_col=2、子 branch_col=**8**、continuation_cols=**[2]**、ancestor_path=[RBAC-D7, RBAC-D6]
- 子原文：`  │     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件）`
- 非规整网格证据：bc=8 而非默认 4，解析器只认真实字符列（G6）；continuation [2] 精确延续 MIDDLE 父 RBAC-D6 的分支列
- validation_status=VERIFIED

### E-3 RBAC-D7 → RBAC-D1
- 父行 L63 / 子行 L66；depth 0→1；branch_col=2、ancestor_path=[RBAC-D7]
- 子原文：`  ├─ RBAC-D1 org_admin 继承规则`
- validation_status=VERIFIED

### E-4 RBAC-D7 → RBAC-D8
- 父行 L63 / 子行 L67；depth 0→1；LAST(└)、branch_col=2、ancestor_path=[RBAC-D7]
- 子原文：`  └─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全）`
- validation_status=VERIFIED

## 2. RELATED 证据（2 条，§三 关联矩阵）

| 证据号 | 节点对（字典序） | Register 行 | 原文依据 |
|---|---|---:|---|
| E-5 | APIKEY-D1 ↔ APIKEY-D10 | L56 | `\| APIKEY-D1 \| APIKEY-D10 \| — \| TAK-8, TAK-9 \| ApiKey FK SET NULL \|` |
| E-6 | APIKEY-D9 ↔ RBAC-D8 | L53 | RBAC-D8 行关联 APIKEY-D9（去重后双向归一） |

§三 共 7 行矩阵、解析得 6 条原始 RELATED 候选，经去重与分类优先级归并后，最终 2 对保留 RELATED 分类（其余与 PREREQUISITE 重叠或同源归并）。

## 3. UNCLASSIFIED 证据（10 条，歧义待业务签署）

依据 L63 原文 `RBAC-D7 三层权限分类（所有决策的前提）` 的全局叙事，与 §四 树实际只展开 4 个直接子节点之间的表述差异：凡含 RBAC-D7 但未被树明确为父子的 10 对，一律标记 UNCLASSIFIED_PENDING_CONFIRMATION，禁止脚本擅自归并为 PREREQUISITE。清单见 CANONICAL_PAIR_MATRIX §6。

## 4. 拒绝场景证据（不产出关系，只留错误码 + 退出码）

| 证据号 | 注入缺陷 | 实测错误码 | 退出码 | relations |
|---|---|---|---:|---|
| X-1 | ┌ 非法连接符 | ILLEGAL_CONNECTOR_TOP_LEFT | 12 | [] |
| X-2 | ┐ / ┬ | ILLEGAL_CONNECTOR_TOP_RIGHT / TEE_DOWN | 12 | [] |
| X-3 | 一行多分支 | MULTIPLE_BRANCH_SYMBOLS | 12 | [] |
| X-4 | 缺连接线 | MISSING_CONNECTOR | 12 | [] |
| X-5 | 根前结构符 / 非法前缀 | ROOT_WITH_STRUCTURE / ILLEGAL_PREFIX_CHAR | 12 | [] |
| X-6 | 直接父路径缺失 | MISSING_DIRECT_PARENT_PATH（+伴生） | 12 | [] |
| X-7 | 高层祖先缺列 | MISSING_ANCESTOR_CONTINUATION（+伴生） | 12 | [] |
| X-8 | 多余延续列 | SURPLUS_CONTINUATION_COLUMN | 12 | [] |
| X-9 | 层级跳跃 | ILLEGAL_DEPTH_JUMP | 12 | [] |
| X-10 | 多根 / 重复 / 未知 | MULTIPLE_ROOTS / TREE_DUPLICATE_NODE / TREE_UNKNOWN_NODE | 12 | [] |
| X-11 | 节点双向不一致 | MISSING/UNDECLARED/DUPLICATE/UNKNOWN 各码 | 21 | 无矩阵 |
| X-12 | 循环父子（合成） | CYCLIC_PARENT_RELATION（detect_parent_cycle） | 12 | [] |

所有 X 类证据由 T43-T70 真实执行产生，拒绝类同时断言错误码与退出码（见 TEST_COVERAGE_MATRIX）。

## 5. 证据可追溯性结论

```
RELATION_EVIDENCE_REGISTER = PASS
```
6 条有效关系（4 PREREQ + 2 RELATED）逐条带行号/原文/13 字段结构记录；10 条歧义保留待签；12 类拒绝场景以空关系 + 固定错误码留证，无任何无来源关系进入矩阵（A12 证据行号 ≤85 全过）。
