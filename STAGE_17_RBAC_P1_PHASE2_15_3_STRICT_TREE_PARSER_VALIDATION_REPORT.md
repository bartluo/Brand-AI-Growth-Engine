# Phase 2.15.3 — Strict Tree Parser Validation Report（严格树形语法解析器验证）

**审计日期**：2026-12-07
**审计对象**：`generate_pairs.py::_analyze_tree_line()` / `parse_prerequisite_from_tree()` / `detect_parent_cycle()`
**方法原则**：先定义语法（源码头部「严格树形语法规范」注释块），后编写解析器；基于实际字符列位置，不假设固定缩进网格。

---

## 1. 语法与层级规则（先语法、后解析器）

合法结构字符集（且仅允许四个）：`│`(U+2502 延续)、`├`(U+251C MIDDLE)、`└`(U+2514 LAST)、`─`(U+2500 连接线)。

| 规则 | 语义 | 违反错误码 |
|---|---|---|
| G1 | `depth = len(continuation_columns) + 1`（根 depth=0）；同一 branch_column 全树映射同一 depth | INCONSISTENT_BRANCH_COLUMN_DEPTH（见 §5 可达性） |
| G2 | depth 只能比当前最大 depth +1，禁止跳层 | ILLEGAL_DEPTH_JUMP |
| G3 | continuation_columns 必须逐列精确等于根→父路径上所有 MIDDLE 祖先的 branch_column 集合；LAST 父的分支列不得延续 | MISSING_DIRECT_PARENT_PATH / MISSING_ANCESTOR_CONTINUATION / SURPLUS_CONTINUATION_COLUMN |
| G4 | 分支符后必须紧跟至少一个 `─` | MISSING_CONNECTOR |
| G5 | 全树恰好一个 ROOT；非根节点 depth-1 必须有父；父链无环；编号不重复 | MULTIPLE_ROOTS / PARENT_NOT_FOUND / CYCLIC_PARENT_RELATION / TREE_DUPLICATE_NODE |
| G6 | 只认真实字符列，适配非规整网格（真实 Register APIKEY-D7 行 bc=8、cont={2}） | — |

词法层（先于语法）：非法盒绘字符 `┌/┐/┬` 各自独立错误码；一行多个分支符 → MULTIPLE_BRANCH_SYMBOLS；根行带结构符 → ROOT_WITH_STRUCTURE；前缀含非法字符 → ILLEGAL_PREFIX_CHAR。

## 2. 10 字段节点结构记录

每个树节点产出完整记录（U5 对真实 Register 逐字段断言）：

| # | 字段 | 含义 |
|---|---|---|
| 1 | node_id | 规范化节点编号 |
| 2 | label | 原始标签文本 |
| 3 | source_line | Register 行号（证据可追溯） |
| 4 | source_text | 原始行文本 |
| 5 | parent_id | 直接父（栈模型 stack[depth-1]） |
| 6 | depth | 延续列数 +1 |
| 7 | branch_type | ROOT / MIDDLE(├) / LAST(└) |
| 8 | branch_column | 分支符 0-based 字符列 |
| 9 | continuation_columns | `│` 字符列有序列表 |
| 10 | ancestor_path | 根→父的完整祖先编号序列 |

真实 Register APIKEY-D7 实测记录（U5 守护）：`branch_column=8`、`continuation_columns=[2]`、`depth=2`、`ancestor_path=['RBAC-D7','RBAC-D6']`、`parent_id=RBAC-D6`。

## 3. 五遍解析流程（失败层级有序）

```
第一遍  词法 + G1/G2：逐字符列位置分析，非法字符/多分支/缺连接线/根前符号/深度跳跃
第二遍  多根检测（MULTIPLE_ROOTS）+ 列深度一致性
第三遍  G3 完整祖先路径：直接父 MIDDLE 列缺失 / 高层祖先缺列 / 多余延续列
第四遍  父查找（PARENT_NOT_FOUND 兜底）+ detect_parent_cycle 循环检测
第五遍  节点归属：TREE_UNKNOWN_NODE / TREE_DUPLICATE_NODE
任一遍 errors 非空 → TREE_VALIDATION_STATUS=INVALID → relations=[] → run() exit 12，禁止部分解析
```

## 4. 循环检测纯函数（可测性修复）

循环父子无法由纯文本树自然构造（延续列数先决定深度，缺层必先触发 G2）。本阶段抽出可独立单测的纯函数：

```python
def detect_parent_cycle(parent_map: dict[str, str | None]) -> list[str] | None:
    # 返回首个环（访问序列首尾闭合），无环返回 None；父链指向 map 外按链终止处理
```
T57 以合成 parent_map 直接覆盖：有环返回闭合序列、无环返回 None、自引用返回 `["X","X"]`、空 map 返回 None。第四遍解析复用该函数，命中 append `CYCLIC_PARENT_RELATION`（line=0）。

## 5. 错误码可达性诚实记录（不得伪造触发）

经程序化诊断实证，错误码分三类如实标注：

### 5.1 纯文本树可自然到达（均有独立拒绝测试，断言错误码 + exit 12 + relations==[]）

| 错误码 | 守护测试 |
|---|---|
| ILLEGAL_CONNECTOR_TOP_LEFT（┌） | T43 |
| ILLEGAL_CONNECTOR_TOP_RIGHT（┐） | T44 |
| ILLEGAL_CONNECTOR_TEE_DOWN（┬） | T45 |
| MULTIPLE_BRANCH_SYMBOLS | T46 |
| MISSING_CONNECTOR | T47 |
| ROOT_WITH_STRUCTURE | T48 |
| ILLEGAL_PREFIX_CHAR | T48b |
| MISSING_DIRECT_PARENT_PATH（+伴生码） | T49 |
| MISSING_ANCESTOR_CONTINUATION（+SURPLUS 伴生） | T50 |
| SURPLUS_CONTINUATION_COLUMN | T51 |
| ILLEGAL_DEPTH_JUMP | T52、T27、T54、T56 |
| MULTIPLE_ROOTS | T53、T30、T37 |
| TREE_DUPLICATE_NODE | T55、T29 |
| TREE_UNKNOWN_NODE | T33 |
| CYCLIC_PARENT_RELATION | T57（纯函数合成，非文本树） |

### 5.2 防御性兜底码 — 纯文本树不可自然到达（诚实标注，不伪造）

| 错误码 | 不可达根因 | 处置 |
|---|---|---|
| PARENT_NOT_FOUND | 延续列数决定深度，缺层必先触发 G2 ILLEGAL_DEPTH_JUMP；栈模型下同深度必有父 | 保留为防御兜底；T27/T54/T56 诚实断言实际可达的 ILLEGAL_DEPTH_JUMP，docstring 记录此事实 |
| INCONSISTENT_BRANCH_COLUMN_DEPTH | 延续列驱动模型下，同 branch_column 深度不一致已被 G2/G3 先行覆盖，无干净文本构造 | 保留为防御码，测试覆盖矩阵中标注「无独立文本构造，被 G2/G3 覆盖」 |

### 5.3 合法对照（证明拒绝确由目标缺陷导致，而非构造本身非法）

- T50b：depth3 父为 MIDDLE(├ bc=10)，depth4 子 cont={2,6,10} 恰等于 MIDDLE 祖先列集 → VALID、6 关系、ancestor_path 正确。反证 T50/T51 的拒绝确由祖先路径断裂导致。
- U1：`_analyze_tree_line` 列位置纯函数单测；U3：动态 C(N,2) 公式单测。

## 6. 失败关闭验证

| 失败域 | 状态量 | 非 VALID 行为 | 守护测试 |
|---|---|---|---|
| 节点提取 | NODE_EXTRACTION_STATUS | exit 21，NODES 清空 | T58b |
| 树结构 | TREE_VALIDATION_STATUS | exit 12，relations=[] | T58、T43-T56 全部 |
| 解析器 | PARSER_STATUS | 词法错误不降级为 warning | T43-T48b |

T58 明确断言：树非法时 `relations == []`（不做部分解析）且 run() 以 exit 12 终止。

## 7. 验证结论

```
STRICT_TREE_PARSER_VALIDATION = PASS
```
先语法后解析、实际字符列、10 字段记录、完整祖先路径 G3、失败关闭全部落实；15 个文本可达错误码均有独立拒绝测试并断言具体 code；2 个不可自然到达的防御码诚实标注而非伪造触发；循环关系经纯函数 T57 独立验证。
