# Phase 2.15.3 — Test Coverage Matrix（测试覆盖矩阵与错误码可达性）

**审计日期**：2026-12-07
**配套**：`PARSER_TEST_REPORT`（70/70 通过）、`STRICT_TREE_PARSER_VALIDATION_REPORT`（语法规则）
**记录原则**：错误码可达性如实标注，不为不可自然到达的防御码伪造文本构造；测试 ID 保留历史稳定编号并以后缀扩展。

---

## 1. 全量测试 ID → 被测行为 → 断言要点

### 1.1 真实 Register 精确断言（15）

| ID | 被测行为 | 关键断言 |
|---|---|---|
| T1 | 基础解析 | NODE_COUNT=14、GENERATED_PAIR_COUNT=91 |
| T1b | 确定性 | 三次 run() stats 完全相等 |
| T2 | 动态节点 | 14 节点、RBAC=8/APIKEY=6、废弃 4 编号不出现 |
| T2b | 数学一致 | C(8,2)=28、C(6,2)=15、8×6=48，合计 91 |
| T2c | 分类互斥 | 每对仅一个 relation_type |
| T2d | 无重复对 | 91 对全部唯一 |
| T3 | 前置数量 | PREREQUISITE_COUNT=4 |
| T4 | 方向精确 | 四条父子方向逐一断言（含 APIKEY-D7 父=RBAC-D6） |
| T5 | 错误方向禁现 | (RBAC-D7, APIKEY-D7) 不在前置对 |
| T6 | D7 歧义 | 10 个 UNCLASSIFIED 均含 RBAC-D7 |
| T7 | 方向不反转 | (D6,APIKEY-D7) 在、反向不在 |
| T8 | 证据在界 | source_line ≤ 总行数或为 0 |
| T9 | 14/91 再确认 | 动态统计 |
| T10 | 文件缺失 | exit 1（REGISTER_MISSING） |
| T11 | 文件过短 | exit 2（TOO_SHORT） |

### 1.2 真实树/格式/矩阵/证据（9+3）

| ID | 被测行为 | 关键断言 |
|---|---|---|
| T24 | 真实树关系 | 5 树节点、4 PREREQUISITE、APIKEY-D7 记录完整 |
| T25 | 不同合法视觉格式同语义 | 等价树产出相同关系集 |
| T34 | 全周期确定性 | 多次运行结果稳定 |
| T35 | 变更后重生成 | 动态节点/矩阵重算，RELATED 不被 PREREQ 覆盖 |
| T36 | 真实 Register 仍 14 节点 | 动态提取守恒 |
| T38 | 91 对完整 | 无遗漏无多余 |
| T39 | 分类互斥 | 优先级 PREREQ>RELATED>UNCLASSIFIED>NO_DECLARED |
| T40 | 方向确定性 | 前置方向稳定 |
| T41 | run 确定性 | 重复运行等价 |
| T42 | 证据可追溯 | 每对带 source_line |
| T32 | 声明侧多节点阻断 | MISSING_FROM_DECISION_TABLE / exit 21 |
| T33 | 树注入未知节点 | TREE_UNKNOWN_NODE / exit 12 |

### 1.3 严格树语法（26，含 b 后缀）

| ID | 注入缺陷 | 断言错误码 | 退出码 |
|---|---|---|---|
| T26 | ┌ 非法连接符 | ILLEGAL_CONNECTOR_TOP_LEFT | 12 |
| T27 | 孤立深节点（缺层） | ILLEGAL_DEPTH_JUMP（PARENT_NOT_FOUND 不可达，docstring 记录） | 12 |
| T28 | └ 后非 ─ | MISSING_CONNECTOR | 12 |
| T29 | 树节点重复 | TREE_DUPLICATE_NODE | 12 |
| T30 | 多根 | MULTIPLE_ROOTS | 12 |
| T31 | 断裂竖线 | MISSING_ANCESTOR_CONTINUATION + MISSING_DIRECT_PARENT_PATH | 12 |
| T37 | 多根阻断矩阵 | MULTIPLE_ROOTS | 12 |
| T43 | ┌ 独立测试 | ILLEGAL_CONNECTOR_TOP_LEFT | 12 |
| T44 | ┐ 独立测试 | ILLEGAL_CONNECTOR_TOP_RIGHT | 12 |
| T45 | ┬ 独立测试 | ILLEGAL_CONNECTOR_TEE_DOWN | 12 |
| T46 | 一行多分支符 | MULTIPLE_BRANCH_SYMBOLS | 12 |
| T47 | 缺连接线 | MISSING_CONNECTOR | 12 |
| T48 | 根行带结构符 | ROOT_WITH_STRUCTURE | 12 |
| T48b | 前缀非法字符 | ILLEGAL_PREFIX_CHAR | 12 |
| T49 | 直接父 MIDDLE 列缺失 | MISSING_DIRECT_PARENT_PATH（+MISSING_ANCESTOR+SURPLUS 伴生） | 12 |
| T50 | 高层祖先延续列缺失 | MISSING_ANCESTOR_CONTINUATION（+SURPLUS 伴生） | 12 |
| T50b | **合法对照**：MIDDLE 父 cont={2,6,10} | errors==[]、depth4、path 正确、6 关系 | 0 |
| T51 | 多余延续列 | SURPLUS_CONTINUATION_COLUMN | 12 |
| T52 | 层级跳跃 | ILLEGAL_DEPTH_JUMP | 12 |
| T53 | 多根（严格语法区） | MULTIPLE_ROOTS | 12 |
| T54 | 深度处父缺失 | ILLEGAL_DEPTH_JUMP（同 T27 不可达说明） | 12 |
| T55 | 重复节点 | TREE_DUPLICATE_NODE | 12 |
| T56 | 中层后跳层 | ILLEGAL_DEPTH_JUMP | 12 |
| T57 | 循环父子（合成 parent_map） | detect_parent_cycle 纯函数：有环/无环/自引用/空 map | — |
| T58 | 树失败无部分矩阵 | relations==[] + exit 12 | 12 |
| T58b | 节点失败无部分矩阵 | nodes==[] + exit 21 | 21 |

### 1.4 动态节点完整性（12）

| ID | 场景 | 断言错误码 | 退出码 |
|---|---|---|---|
| T59 | 仅声明侧新增 | MISSING_FROM_DECISION_TABLE | 21 |
| T60 | 仅决策表新增 | UNDECLARED_DECISION_NODES | 21 |
| T61 | 声明序列重复 | DUPLICATE_DECLARATIONS | 21 |
| T62 | 决策记录重复 | DUPLICATE_DECISION_RECORDS | 21 |
| T63 | 双向同步新增 | VALID，C(15,2)=105 动态重算 | 0 |
| T64 | 双向同步删除 | VALID，C(5,2)=10 动态重算 | 0 |
| T65 | 两侧分歧新增 | 双向差集码阻断 | 21 |
| T66 | 跨行声明重复 | DUPLICATE_DECLARATIONS | 21 |
| T67 | APIKEY 决策重复 | DUPLICATE_DECISION_RECORDS | 21 |
| T68 | 非法编号 RBAC-D4X | UNKNOWN_NODE_IDS | 21 |
| T69 | 未声明 APIKEY | UNDECLARED_DECISION_NODES | 21 |
| T70 | 大小写规范化碰撞 | DUPLICATE_DECLARATIONS | 21 |

### 1.5 纯函数单元测试（5）

| ID | 被测纯函数 | 断言 |
|---|---|---|
| U1 | `_analyze_tree_line` | branch/continuation 列位置、depth、branch_type |
| U2 | `_parse_declaration_line` | 范围展开 + 显式列表 + 范围子串不双计 |
| U3 | 动态 C(N,2) 公式 | 组合数随 N 变化，无硬编码 |
| U4 | 真实 Register 双向一致性 | 8 证据字段全空差集、VALID |
| U5 | 真实树节点 10 字段记录 | APIKEY-D7 bc=8/cont=[2]/depth2/path=[D7,D6] |

## 2. 错误码可达性总表

| 错误码 | 可达性 | 覆盖测试 |
|---|---|---|
| ILLEGAL_CONNECTOR_TOP_LEFT/RIGHT/TEE_DOWN | 文本可达 | T26/T43、T44、T45 |
| MULTIPLE_BRANCH_SYMBOLS | 文本可达 | T46 |
| MISSING_CONNECTOR | 文本可达 | T28、T47 |
| ROOT_WITH_STRUCTURE | 文本可达 | T48 |
| ILLEGAL_PREFIX_CHAR | 文本可达 | T48b |
| MISSING_DIRECT_PARENT_PATH | 文本可达（非规整列） | T49、T31 |
| MISSING_ANCESTOR_CONTINUATION | 文本可达（非规整列） | T50、T31 |
| SURPLUS_CONTINUATION_COLUMN | 文本可达（非规整列） | T51、T49/T50 伴生 |
| ILLEGAL_DEPTH_JUMP | 文本可达 | T52、T27、T54、T56 |
| MULTIPLE_ROOTS | 文本可达 | T53、T30、T37 |
| TREE_DUPLICATE_NODE | 文本可达 | T55、T29 |
| TREE_UNKNOWN_NODE | 文本可达 | T33 |
| CYCLIC_PARENT_RELATION | 仅合成 parent_map | T57（纯函数） |
| **PARENT_NOT_FOUND** | **文本不可自然到达（防御兜底）** | 无独立文本构造；T27/T54/T56 docstring 诚实记录被 G2 先行覆盖 |
| **INCONSISTENT_BRANCH_COLUMN_DEPTH** | **文本不可自然到达（防御兜底）** | 无干净文本构造；被 G2/G3 先行覆盖 |
| MISSING_FROM_DECISION_TABLE | 文本可达 | T32、T59 |
| UNDECLARED_DECISION_NODES | 文本可达 | T60、T69 |
| DUPLICATE_DECLARATIONS | 文本可达 | T61、T66、T70 |
| DUPLICATE_DECISION_RECORDS | 文本可达 | T62、T67 |
| UNKNOWN_NODE_IDS | 文本可达 | T68 |
| DECLARATION_UNPARSEABLE | 代码路径存在 | 由 extract_nodes 步骤 A 守卫（无独立 fixture，声明行恒存在） |

## 3. 规格 T43-T65 要求对照

| 规格要求 | 落地测试 | 满足 |
|---|---|---|
| T43-T58 非法结构独立测试 | T43-T58 逐码独立，拒绝类断言 code+exit | ✅ |
| 非法连接符 ┌/┐/┬ 不得互相或用多根替代 | T43/T44/T45 三个独立函数 | ✅ |
| 不得删整章模拟单树错误 | 全部用最小树 fixture 注入单点缺陷 | ✅ |
| 拒绝类必须断言错误类别/代码 | `_assert_tree_blocked`/`_assert_node_blocked` 强制 | ✅ |
| 序列级重复 8 场景先于 set | T61/T62/T66/T67/T70 + T59/T60/T65 | ✅ |
| 双向一致性不一致即阻断 | T32/T59-T65/T68/T69 + U4 | ✅ |
| 失败关闭无部分矩阵 | T58（树）、T58b（节点） | ✅ |
| 动态 C(N,2) 禁硬编码 | T63/T64/U3 | ✅ |

## 4. 矩阵结论

```
TEST_COVERAGE_MATRIX = PASS
```
规格 T43-T65 全部有真实执行的测试承载；2 个文本不可达防御码与 1 个无独立 fixture 的声明守卫均如实标注，无伪造触发、无空洞冒充覆盖。
