# Phase 2.15.4 — Tree Grammar Spec（严格树语法规范）

**文档日期**：2026-12-07
**适用实现**：`generate_pairs.py::_parse_tree_line_strict()` / `parse_prerequisite_from_tree()`
**编写顺序**：本文档先于解析器实现定稿；实现必须服从本文档，不得反向由代码解释语法。
**基线**：AUDIT_BASELINE_SHA = `614a843007e2d4466aca0e59fcd2edfee1e80d34`；EXECUTION_HEAD_SHA = `f7ea77dc070ee6a41d4811a31a611a5af7647ce5`

---

## 0. 设计目标

Phase 2.15.3 的解析器存在四类结构性漏洞：

1. 根节点无位置锚定：`_NODE_ID_RE.search()` 在整行任意位置匹配，`junk RBAC-D1 root` 会被误认为合法根；
2. 子节点无位置锚定：分支连接线之后插入任意文本仍可识别节点；
3. 盒绘字符靠有限 `_OTHER_BOX_CHARS` 列表，未覆盖全部 Unicode 结构字符；
4. 无完整行消费校验：行尾/标签区的残留结构字符被忽略。

本规范以上述四点为闭合目标，原则是**锚定、白名单、逐字符消费、失败关闭**。

---

## 1. 词法单元

### 1.1 合法结构字符集（白名单，仅四个）

| 字符 | 码位 | 名称 | 允许位置 |
|---|---|---|---|
| `│` | U+2502 | 祖先分支延续符 | 仅 CHILD 行的 PREFIX 区 |
| `├` | U+251C | 非末位子节点分支符（MIDDLE） | 仅 CHILD 行的 branch 位，每行至多 1 个 |
| `└` | U+2514 | 末位子节点分支符（LAST） | 仅 CHILD 行的 branch 位，每行至多 1 个 |
| `─` | U+2500 | 分支连接线 | 仅紧接 branch 之后的 CONNECTOR 区 |

除上述四字符外，**任何** Unicode 结构字符一律非法。

### 1.2 非法结构字符识别规则（完整范围，非列表）

以下码位区间内的字符全部视为结构字符，出现在非白名单位置即拒绝：

```
Box Drawing        U+2500 – U+257F
Block Elements     U+2580 – U+259F
Geometric Shapes   U+25A0 – U+25FF
```

判定顺序：先判白名单四字符（`│├└─`），命中则按位置规则处理；否则若码位落入上述区间，记为 `ILLEGAL_BOX_CHAR`（或 §7 中的专属错误码）。

说明：CJK 汉字（U+4E00–U+9FFF）、全角括号、ASCII 字母数字等普通文本字符不在此识别范围内，必须正常接受，不得误拒。

### 1.3 空白字符

仅普通空格 U+0020 参与结构排版，且 NODE_ID 与其后 LABEL 之间**只能**使用一个或多个 U+0020 作为分隔符。

- 制表符（U+0009）、垂直制表（U+000B）、换页（U+000C）、不间断空格（U+00A0）、全角空格（U+3000）等其他 Unicode 空白**不是**合法 SP；
- 出现在 PREFIX 区即 `ILLEGAL_PREFIX_CHAR`；出现在 NODE_ID→LABEL 分隔位置即 `NODE_ID_NOT_SEPARATED`（Phase 2.15.5 修复）；
- 出现在标签内容内部时视为普通标签字符（不参与列位置语义），但列位置仍按字符槽计数。

### 1.4 节点编号（NODE_ID）

正则（大小写敏感，与动态节点集合一致）：

```
NODE_ID := (RBAC-D[0-9]+ | APIKEY-D[0-9]+)(?!\w)
```

锚定要求：NODE_ID 必须从**语法指定的字符列**开始匹配，禁止在整行内 `search` 任意出现位置。

---

## 2. 产生式

设 `col` 为 0-based 字符列，`SP*` 为零或多个空格。

### 2.1 ROOT 语法

```
ROOT      := SP* NODE_ID ( SP+ LABEL )? SP*
             且 SP* 中不得出现任何结构字符
```

约束：
- R1 根节点前只允许空格，不得出现任意文本（`junk`、`prefix`）；
- R2 根节点行不得出现 `│`（→ `ROOT_WITH_STRUCTURE`）；
- R3 根节点行不得出现 `├/└`（出现即按 CHILD 行处理；若全树因此无根 → `NO_ROOT`）；
- R4 根节点行不得出现 `┌/┐/┬` 等非法连接符（→ 专属错误码）；
- R5 NODE_ID 必须在此行第一个非空格列开始，且其后只能是 SP+LABEL 或行尾。

### 2.2 CHILD 语法（含 FIRST / MIDDLE / LAST）

```
CHILD      := PREFIX BRANCH CONNECTOR SP* NODE_ID ( SP+ LABEL )? SP*
PREFIX     := ( SP | │ )*                      # 每个 │ 的列即一条延续列
BRANCH     := ├ | └                             # 恰好一个
CONNECTOR  := ─+                                # 至少一个，紧接 BRANCH
```

- FIRST_CHILD / MIDDLE_CHILD 使用 `├`；LAST_CHILD 使用 `└`；结构上对解析器等价，仅记录 `branch_type`。
- C1 PREFIX 中除空格与 `│` 之外任何字符 → `ILLEGAL_PREFIX_CHAR`；
- C2 BRANCH 之后紧邻字符必须是 `─`，否则 `MISSING_CONNECTOR`；
- C3 CONNECTOR 之后只允许空格，随后 NODE_ID 必须**恰好**起始于该列；任何其他字符（`junk`、`xxx`、`prefix`、多余 `─`、`└` 等）→ `NODE_ID_NOT_ANCHORED`；
- C4 NODE_ID 之后必须为 `SP+LABEL` 或行尾；紧跟非空白字符 → `NODE_ID_NOT_SEPARATED`；
- C5 LABEL 区不得出现任何结构字符：白名单四字符 → `TRAILING_STRUCTURE`；其余结构字符 → `ILLEGAL_BOX_CHAR`。

### 2.3 CONTINUATION 语法

只有 PREFIX 区的 `│` 计入 `continuation_columns`。标签区出现的 `│` 属于 `TRAILING_STRUCTURE`，不计入延续列。

### 2.4 LABEL 语法

```
LABEL := 任意非结构字符序列（CJK、ASCII 字母数字、标点、空格）
```

- L1 LABEL 可省略（NODE_ID 后直接行尾）；若存在则非空，且不得包含白名单结构字符或任何盒绘/结构字符；
- L2 合法中文标签（如「三层权限分类（所有决策的前提）」）必须正常接受；
- L3 标签内容不参与列位置语义，但整行仍须完整消费。

---

## 3. 完整行消费

```
PARSED_LINE_CONSUMPTION = COMPLETE
```

每行必须被 `ROOT` 或 `CHILD` 产生式从列 0 到行尾**完整匹配**。禁止：

- 只用正则抽取节点编号而忽略前后字符；
- 丢弃行尾多余字符；
- 忽略 NODE_ID 之前的垃圾字符；
- 忽略标签区的结构字符；
- 忽略多余竖线、多余分支符、未识别结构片段。

任何未被消费的字符都视为语法错误并失败关闭。

---

## 4. 层级与祖先路径规则

沿用并强化 Phase 2.15.3 已实现规则：

| 规则 | 内容 | 错误码 |
|---|---|---|
| G1 | `depth = len(continuation_columns) + 1`；根 depth=0；同一 branch_column 全树映射同一 depth | `INCONSISTENT_BRANCH_COLUMN_DEPTH` |
| G2 | depth 只能比当前最大 depth +1（禁跳层） | `ILLEGAL_DEPTH_JUMP` |
| G3 | `continuation_columns` 必须逐列等于根→父链上所有 MIDDLE 祖先的 branch_column 集合；LAST 父列不得延续 | `MISSING_ANCESTOR_CONTINUATION` / `MISSING_DIRECT_PARENT_PATH` / `SURPLUS_CONTINUATION_COLUMN` |
| G4 | 分支符后必须紧跟 ≥1 个 `─` | `MISSING_CONNECTOR` |
| G5 | 恰好一个 ROOT；非根 depth-1 必须有父；父链无环；节点编号不重复 | `NO_ROOT` / `MULTIPLE_ROOTS` / `PARENT_NOT_FOUND` / `CYCLIC_PARENT_RELATION` / `TREE_DUPLICATE_NODE` |
| G6 | 只认真实字符列，不假设固定缩进网格 | — |

---

## 5. 解析顺序（与实现逐遍对应）

| 遍次 | 内容 | 产出 |
|---|---|---|
| 第一遍 | `_parse_tree_line_strict()` 逐行完整行消费 + 词法/锚定校验 | 行内 errors + 原始节点记录 |
| 第二遍 | 多根 / 无根 | `NO_ROOT` / `MULTIPLE_ROOTS` |
| 第三遍 | 建立父子关系 + G3 祖先路径 | 10 字段记录 + G3 errors |
| 第四遍 | 循环父子（纯函数 `detect_parent_cycle`） | `CYCLIC_PARENT_RELATION` |
| 第五遍 | 输出 PREREQUISITE 关系 | relations |

任一遍 errors 非空 → 不产出 relations，调用方 `SystemExit(12)`。

---

## 6. 合法字符/非法字符对照表

| 输入形态 | 判定 | 错误码 |
|---|---|---|
| `RBAC-D1 root` | 合法根 | — |
| `junk RBAC-D1 root` | 根前文本 | `ROOT_PREFIX_ILLEGAL` |
| `prefix RBAC-D1 root` | 根前文本 | `ROOT_PREFIX_ILLEGAL` |
| `┌─ RBAC-D1 root` | 非法连接符 | `ILLEGAL_CONNECTOR_TOP_LEFT` |
| `│ RBAC-D1 root` | 根带竖线 | `ROOT_WITH_STRUCTURE` |
| `├─ RBAC-D1 root`（首行） | 无根 | `NO_ROOT` |
| `  ├─ RBAC-D2 child` | 合法子节点 | — |
| `  ├─ junk RBAC-D2 child` | 节点未锚定 | `NODE_ID_NOT_ANCHORED` |
| `  ├─ xxx RBAC-D2 child` | 节点未锚定 | `NODE_ID_NOT_ANCHORED` |
| `  └─ prefix RBAC-D3 child` | 节点未锚定 | `NODE_ID_NOT_ANCHORED` |
| `  └─ RBAC-D4 标签┼` | 标签含结构字符 | `ILLEGAL_BOX_CHAR` |
| `  └─ RBAC-D4 leaf ─` | 行尾残留结构 | `TRAILING_STRUCTURE` |
| `  └─ RBAC-D4 三层权限分类（所有决策的前提）` | 合法中文标签 | — |

---

## 7. 错误码定义（Phase 2.15.4 新增）

| 错误码 | 触发条件 | 退出码 |
|---|---|---|
| `ROOT_PREFIX_ILLEGAL` | ROOT 行首个非空格列之前存在非空格文本 | 12 |
| `NODE_ID_NOT_ANCHORED` | CHILD 行 CONNECTOR+SP 之后、语法指定列上不是 NODE_ID 起始 | 12 |
| `NODE_ID_NOT_SEPARATED` | NODE_ID 之后紧跟非空白字符（未用空格分隔标签） | 12 |
| `TRAILING_STRUCTURE` | NODE_ID/LABEL 区出现白名单结构字符（`│├└─`） | 12 |
| `ILLEGAL_BOX_CHAR` | 任意位置出现白名单之外的盒绘/结构字符 | 12 |

沿用错误码：`ILLEGAL_CONNECTOR_TOP_LEFT/TOP_RIGHT/TEE_DOWN`、`MULTIPLE_BRANCH_SYMBOLS`、`MISSING_CONNECTOR`、`ROOT_WITH_STRUCTURE`、`ILLEGAL_PREFIX_CHAR`、`ILLEGAL_DEPTH_JUMP`、`MULTIPLE_ROOTS`、`NO_ROOT`、`TREE_DUPLICATE_NODE`、`TREE_UNKNOWN_NODE`、`MISSING_DIRECT_PARENT_PATH`、`MISSING_ANCESTOR_CONTINUATION`、`SURPLUS_CONTINUATION_COLUMN`、`PARENT_NOT_FOUND`、`INCONSISTENT_BRANCH_COLUMN_DEPTH`、`CYCLIC_PARENT_RELATION`。

---

## 8. 合法权威源必须保持语义不变

严格化只收紧**非法输入**的拦截，不得改变合法权威源的解析结果：

- 14 节点、C(14,2)=91 对、4 PREREQUISITE、2 RELATED、10 UNCLASSIFIED（含 D7）、75 NO_DECLARED 必须守恒；
- APIKEY-D7 仍为 `branch_column=8`、`continuation_columns=[2]`、`depth=2`、`ancestor_path=['RBAC-D7','RBAC-D6']`；
- `RBAC-D7 → APIKEY-D7` 仍不得出现。

---

## 9. 文档状态（Phase 2.15.5 校正）

```
TREE_GRAMMAR_SPEC_STATUS       = FROZEN
PARSER_IMPLEMENTATION_STATUS   = IMPLEMENTED
PARSER_VALIDATION_STATUS       = LOCAL_TESTS_PASSED_PENDING_INDEPENDENT_REVIEW
INDEPENDENT_ACCEPTANCE_STATUS  = PENDING
```

### 9.1 状态说明（保留历史，不删除）

| 时间点 | 状态 |
|---|---|
| Phase 2.15.4 编写时 | `DEFINED_PRIOR_TO_IMPLEMENTATION` / `PENDING_IMPLEMENTATION`（语法先于代码，属真实历史） |
| Phase 2.15.4 实现完成后 | 解析器已实现，但文档未同步，形成状态矛盾（审查发现项） |
| Phase 2.15.5（本阶段） | 语法冻结 + 实现已落地 + 本地 101 项测试通过，等待独立审查 |

### 9.2 Phase 2.15.5 修复内容

- 修复 `_parse_tree_line_strict()` 中 NODE_ID→LABEL 分隔符原用 `str.isspace()` 导致的宽松判定；
- 现在仅接受 U+0020，其他 Unicode 空白 → `NODE_ID_NOT_SEPARATED`；
- 新增 T96-T101 覆盖制表符 / 全角空格 / 不间断空格拒绝与多空格接受；
- Phase 2.15.4 的 95 项历史测试记录保持不变，不与 Phase 2.15.5 的 101 项记录混同（见 Phase 2.15.5 测试报告）。

### 9.3 验收边界

最终验收仍需独立审查；本文件**不得**标记 `INDEPENDENT_ACCEPTED`。
