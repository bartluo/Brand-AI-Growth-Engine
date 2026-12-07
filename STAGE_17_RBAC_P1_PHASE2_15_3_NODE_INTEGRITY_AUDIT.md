# Phase 2.15.3 — Dynamic Node Integrity Audit（动态节点完整性审计）

**审计日期**：2026-12-07
**审计对象**：`generate_pairs.py::extract_nodes()` 及节点完整性门禁
**权威源**：`STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（14 节点，SHA256 `C64D2ABC30CFB0844507097058D29917087F8B7AE1EC9189A5A7358D0F95E375`）

---

## 1. P0 要求与实现对应

| P0 要求 | 实现位置 | 落实方式 |
|---|---|---|
| 取消静态 NODES、禁硬编码 14/91 | 模块级 `NODES=()/NODES_SET=set()` 初始为空 | 节点仅由 `extract_nodes(lines)` 动态填充；N 与 C(N,2) 全部动态计算 |
| 序列级重复检测先于 set 转换 | extract_nodes 步骤 A→B→C→D→E→F | declared_raw / decision_raw 先保留原始序列，`_sequence_duplicates()` 检测通过后才转集合 |
| 双向一致性（8 证据字段） | 步骤 E 双向差集 | `declared - collected => MISSING_FROM_DECISION_TABLE`；`collected - declared => UNDECLARED_DECISION_NODES`，任一非空即 INVALID |
| 规范化碰撞不去重掩盖 | `_canonical_node_id()` = 去空白+大写 | 规范化后重复按 DUPLICATE_* 拒绝（T70 守护） |
| 未知编号独立记录 | 步骤 D `_NODE_TOKEN_RE` | 疑似 token 但不符 `RBAC-Dn/APIKEY-Dn` 语法 → UNKNOWN_NODE_IDS（T68 守护） |
| 失败关闭无部分矩阵 | run() S2 门禁 | `NODE_EXTRACTION_STATUS != VALID` → `sys.exit(21)`，矩阵构建前阻断 |

## 2. 节点完整性 8 个证据字段（真实 Register 实测）

`LAST_NODE_INTEGRITY` 在真实 Register 上的实测值（T36/U4 断言）：

| # | 证据字段 | 实测值 |
|---|---|---|
| 1 | declared_count | 14 |
| 2 | collected_count | 14 |
| 3 | declared_minus_collected | `[]`（空） |
| 4 | collected_minus_declared | `[]`（空） |
| 5 | duplicate_declarations | `[]`（空） |
| 6 | duplicate_decision_records | `[]`（空） |
| 7 | unknown_node_ids | `[]`（空） |
| 8 | canonicalization_collisions | `[]`（空） |

双向差集均为空 → `NODE_EXTRACTION_STATUS = VALID`；动态 `NODE_COUNT=14`、`EXPECTED_PAIR_COUNT=C(14,2)=91`。

## 3. 动态提取的 14 节点

```
RBAC (8)  : RBAC-D1 D2 D3 D4 D5 D6 D7 D8
APIKEY (6): APIKEY-D1 D2 D4 D7 D9 D10
废弃编号（声明排除，T2 断言不得出现）: APIKEY-D3 D5 D6 D8
```
声明行解析（`_parse_declaration_line`）：范围 `RBAC-D1~D8` 展开 8 项；显式列表 `APIKEY-D1/D2/D4/D7/D9/D10` 经 `/Dn → /APIKEY-Dn` 裸编号补全后抓取 6 项；范围子串先剔除，杜绝范围首编号被二次计数。

## 4. 阻断场景与测试映射（序列先于集合）

| 场景 | 错误码 | 退出码 | 守护测试 |
|---|---|---|---|
| 仅声明侧新增节点（决策表缺失） | MISSING_FROM_DECISION_TABLE | 21 | T59 |
| 仅决策表新增节点（未声明） | UNDECLARED_DECISION_NODES | 21 | T60 |
| 声明序列内重复 | DUPLICATE_DECLARATIONS | 21 | T61、T66（跨行重复） |
| 决策表记录重复 | DUPLICATE_DECISION_RECORDS | 21 | T62、T67（APIKEY 重复） |
| 双向同步新增 → 动态重算 | （VALID，C(N,2) 重算） | 0 | T63（15 节点 → 105 对） |
| 双向同步删除 → 动态重算 | （VALID，C(N,2) 重算） | 0 | T64（5 节点 → 10 对） |
| 两侧分歧新增（数量不一致） | 双向差集码 | 21 | T65 |
| 非法编号 token（RBAC-D4X 等） | UNKNOWN_NODE_IDS | 21 | T68 |
| 未声明的 APIKEY 编号 | UNDECLARED_DECISION_NODES | 21 | T69 |
| 大小写/空白规范化碰撞 | DUPLICATE_DECLARATIONS | 21 | T70（rbac-d1 归一后碰撞） |
| 节点完整性失败不产出部分矩阵 | （清空 NODES，nodes==[]） | 21 | T58b |

## 5. 关键正则修复（本阶段）

```python
_NODE_ID_RE    = re.compile(r"(RBAC-D\d+|APIKEY-D\d+)(?!\w)")          # 尾部负向边界
_NODE_ID_RE_CI = re.compile(r"(RBAC-D\d+|APIKEY-D\d+)(?!\w)", re.I)    # 声明行兼容大小写
_NODE_TOKEN_RE = re.compile(r"[A-Z]{2,}-D\d+[A-Z0-9]*", re.I)          # 疑似非法 token
```
- 修复前：`_NODE_ID_RE` 无词边界，会把非法 token `RBAC-D4X` 的合法前缀 `RBAC-D4` 吞掉，导致 UNKNOWN 漏检（T68 暴露）。
- 修复后：`(?!\w)` 负向边界确保 D 后紧跟单词字符时不匹配，`RBAC-D4X` 正确进入 UNKNOWN_NODE_IDS；真实 14 节点（D 后为边界）不受影响。
- 回归验证：修复后真实 Register 仍 14/91、A1-A21 全过（见 FINAL_REPORT §测试记录）。

## 6. 审计结论

```
NODE_INTEGRITY_AUDIT = PASS
```
序列级查重严格先于集合转换；双向一致性 8 证据字段在真实 Register 全部为空差集；11 类破坏场景全部以固定错误码 + exit 21 在矩阵生成前阻断，无部分矩阵、无去重掩盖。
