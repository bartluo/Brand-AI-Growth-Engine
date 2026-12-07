# Phase 2.15.4 — Relation Evidence Register

**文档日期**：2026-12-07
**原则**：每条非 NO_DECLARED 关系可回溯到 Register 行号与原文；拒绝场景不产出关系，仅留错误码。

---

## 1. PREREQUISITE 证据（4 条，13 字段）

| 证据 | 关系 | 行 | 列证据 |
|---|---|---|---|
| E-1 | RBAC-D7 → RBAC-D6 | 父 L63 / 子 L64 | depth 0→1，bc=2，cont=[]，path=[RBAC-D7] |
| E-2 | RBAC-D6 → APIKEY-D7 | 父 L64 / 子 L65 | depth 1→2，**bc=8**，**cont=[2]**，path=[RBAC-D7, RBAC-D6] |
| E-3 | RBAC-D7 → RBAC-D1 | 父 L63 / 子 L66 | depth 0→1，bc=2，cont=[]，path=[RBAC-D7] |
| E-4 | RBAC-D7 → RBAC-D8 | 父 L63 / 子 L67 | depth 0→1，LAST，bc=2，path=[RBAC-D7] |

子行原文（真实 Register）：
```
L64:   ├─ RBAC-D6 api_key.manage 作用域明确
L65:   │     └─ APIKEY-D7 create_key 创建者权限校验（V-1/V-2/V-3 漏洞修复条件）
L66:   ├─ RBAC-D1 org_admin 继承规则
L67:   └─ RBAC-D8 无 brand_id fail-closed（JWT+API Key 通用安全）
```

## 2. RELATED 证据（2 条）

| 证据 | 节点对 | 行 | 原文 |
|---|---|---:|---|
| E-5 | APIKEY-D1 ↔ APIKEY-D10 | L56 | `\| APIKEY-D1 \| APIKEY-D10 \| — \| TAK-8, TAK-9 \| ApiKey FK SET NULL \|` |
| E-6 | APIKEY-D9 ↔ RBAC-D8 | L53 | RBAC-D8 行关联 APIKEY-D9（去重归一） |

## 3. UNCLASSIFIED 证据（10 条）

含 RBAC-D7 但树未展开的 10 对，依据 L63「所有决策的前提」叙事与树实际 4 子节点之间的歧义保留，不擅自升级为 PREREQUISITE（详见 D7 协调）。

## 4. 拒绝场景证据（T71-T95，全部 relations==[]）

| 证据 | 缺陷 | 错误码 | 退出码 |
|---|---|---|---:|
| X-1 | 根前 junk/prefix | ROOT_PREFIX_ILLEGAL | 12 |
| X-2 | 根行 ┌ | ILLEGAL_CONNECTOR_TOP_LEFT | 12 |
| X-3 | ├ 冒充根 | NO_ROOT | 12 |
| X-4 | 连接线后 junk/xxx/prefix | NODE_ID_NOT_ANCHORED | 12 |
| X-5 | 连接线被空格打断 | NODE_ID_NOT_ANCHORED | 12 |
| X-6 | ┐/┬ | ILLEGAL_CONNECTOR_TOP_RIGHT / TEE_DOWN | 12 |
| X-7 | ┴┼╭╮╰╯╠╣═║ | ILLEGAL_BOX_CHAR | 12 |
| X-8 | 标签内结构字符 | ILLEGAL_BOX_CHAR | 12 |
| X-9 | 行尾残留结构 | TRAILING_STRUCTURE | 12 |
| X-10 | 组合结构符 | TOP_LEFT + NODE_ID_NOT_ANCHORED + MISSING_CONNECTOR | 12 |

## 5. 可追溯性

- 所有有效关系带 Register 行号（A12：行号 ≤ 85 通过）；
- 每条 PREREQUISITE 附 13 字段（含 parent_branch_col / child_branch_col / continuation_cols_child / ancestor_path）；
- 无无来源关系进入矩阵。

```
RELATION_EVIDENCE_REGISTER = PASS
```
