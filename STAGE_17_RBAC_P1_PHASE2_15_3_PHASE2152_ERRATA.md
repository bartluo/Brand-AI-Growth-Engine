# Phase 2.15.3 — Phase 2.15.2 勘误与修复记录（Errata）

**记录日期**：2026-12-07
**性质**：仅记录治理脚本 `generate_pairs.py` / `test_generate_pairs.py` 的缺陷与修复，不涉及 backend 业务源码
**回归基线**：修复后真实 Register 产出与 2.15.2 数值完全守恒（14/91/4/2/10/75）

---

## E-1 节点编号正则缺少词边界，吞掉非法 token 的合法前缀

- **发现测试**：T68（`RBAC-D4X` 应识别为 UNKNOWN_NODE_IDS）
- **根因**：`_NODE_ID_RE = (RBAC-D\d+|APIKEY-D\d+)` 无尾部边界，对非法 token `RBAC-D4X` 也能匹配出前缀 `RBAC-D4`，导致未知编号漏检、被误当合法节点。
- **修复**：
  ```python
  _NODE_ID_RE    = re.compile(r"(RBAC-D\d+|APIKEY-D\d+)(?!\w)")
  _NODE_ID_RE_CI = re.compile(r"(RBAC-D\d+|APIKEY-D\d+)(?!\w)", re.IGNORECASE)
  _NODE_TOKEN_RE = re.compile(r"[A-Z]{2,}-D\d+[A-Z0-9]*", re.IGNORECASE)
  ```
  负向边界 `(?!\w)` 使 D 后紧跟单词字符时不匹配；声明行用大小写不敏感版本；token 正则加 `[A-Z0-9]*` 后缀捕获非法尾缀。
- **回归**：T68 转绿；真实 14 节点（D 后为边界）解析不变，14/91 守恒。

## E-2 声明行大小写差异未归一，规范化碰撞漏检

- **发现测试**：T70（声明含小写 `rbac-d1` 与大写 `RBAC-D1`）
- **根因**：声明解析用大小写敏感正则，小写编号未被同一通道抓取并归一，碰撞被放过。
- **修复**：`_parse_declaration_line` 显式列表抓取改用 `_NODE_ID_RE_CI`，抓取后统一经 `_canonical_node_id`（去空白+大写）归一，碰撞在序列级重复检测中按 DUPLICATE_DECLARATIONS 拒绝。
- **回归**：T70 转绿；真实 Register（全大写）不受影响。

## E-3 测试间模块级动态全局污染

- **发现测试**：T35（首轮 exit 20，A8「RELATED ≥ 1（实际 0）」）
- **根因双重**：
  1. `_run_tree` / `_assert_node_blocked` 填充模块级 NODES_SET 后未 `_reset()`，后续 run() 沿用脏集合；
  2. T35 fixture 唯一 RELATED 对 (RBAC-D1, RBAC-D2) 同时是树中父子，被分类优先级 PREREQUISITE 覆盖，最终 RELATED=0 触发 A8。
- **修复**：
  1. 两个 helper 以 try/finally 包裹，进入前与结束后均 `gp._reset()`，保证测试隔离；
  2. T35 矩阵行改为非父子对 `(RBAC-D1, APIKEY-D1)`，分类后正确保留 RELATED。
- **回归**：全量 70/70 通过；隔离机制不影响真实 Register 单跑结果。

## E-4 循环父子关系在纯文本树下不可构造导致不可测

- **发现测试**：T57
- **根因**：延续列数先决定 depth，缺层必先触发 G2 ILLEGAL_DEPTH_JUMP，CYCLIC_PARENT_RELATION 无法由文本树自然到达，原测试无法真实覆盖循环检测分支。
- **修复**：抽出纯函数 `detect_parent_cycle(parent_map)`，第四遍解析复用之；T57 以合成 parent_map 直接单测有环/无环/自引用/空 map 四种情形。
- **诚实记录**：这是解析模型的自然后果，CYCLIC_PARENT_RELATION 的文本不可达性在 TEST_COVERAGE_MATRIX 中明确标注，未伪造文本构造。

## E-5 两个叙事性错误码在列位置模型下不可自然到达

- **涉及错误码**：PARENT_NOT_FOUND、INCONSISTENT_BRANCH_COLUMN_DEPTH
- **事实**：
  - PARENT_NOT_FOUND：延续列数决定深度，缺层必先触发 G2 ILLEGAL_DEPTH_JUMP；栈模型下同深度必有父。属防御性兜底。
  - INCONSISTENT_BRANCH_COLUMN_DEPTH：延续列驱动下，同分支列深度不一致已被 G2/G3 先行覆盖，无干净文本构造。
- **处置**：保留为防御代码（不删除，防御纵深），测试矩阵如实标注「文本不可自然到达」；T27/T54/T56 诚实断言实际可达的 ILLEGAL_DEPTH_JUMP 并在 docstring 记录该事实，不伪造触发。

## E-6 T50b 合法对照树的 LAST/MIDDLE 父语义修正

- **发现测试**：T50b（首轮误报 SURPLUS_CONTINUATION_COLUMN，期望 {2,6} vs 实际 {2,6,10}）
- **根因**：初版对照树 depth3 父为 LAST(└ bc10)，按 G3 其分支列 10 不得延续，depth4 子节点 cont 含 10 即多余；构造本身违反 G3，并非解析器错误。
- **修复**：重构对照树，令 depth3 父 RBAC-D4 为 MIDDLE(├ bc10)，depth4 兄弟 APIKEY-D1(├)/APIKEY-D2(└) 的 cont={2,6,10} 恰等于 MIDDLE 祖先列集；同步把树节点扩到 7 个（增 APIKEY-D10）并更新 fixture 声明/决策表维持双向一致。
- **回归**：T50b VALID、6 关系、ancestor_path=[D1,D2,D3,D4]、depth4 断言全过；反证 T50/T51 的拒绝确由祖先路径断裂导致。

## 修复总览

| 编号 | 类型 | 影响面 | 修复后守护测试 |
|---|---|---|---|
| E-1 | 正则边界（漏检） | 未知编号识别 | T68 |
| E-2 | 归一化碰撞 | 声明解析 | T70 |
| E-3 | 测试隔离 + fixture 数据 | 测试可信度 | T35 + 全量 |
| E-4 | 可测性设计 | 循环检测 | T57 |
| E-5 | 可达性诚实标注 | 文档真实性 | 覆盖矩阵 |
| E-6 | 对照树构造语义 | G3 验证 | T50b |

所有修复均在授权的两个治理文件内完成；权威源 Register 与 backend 零改动；修复后正确输入产出与历史守恒，非法输入拦截更严。
