# Phase 2.15.4 — Parser Implementation Report

**文档日期**：2026-12-07
**实现文件**：`generate_pairs.py`（SHA256 `2B251D59…3227`）
**语法依据**：[TREE_GRAMMAR_SPEC](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_RBAC_P1_PHASE2_15_4_TREE_GRAMMAR_SPEC.md)（先于实现定稿）

---

## 1. 新增/修改的函数（真实位置）

| 函数 | 行 | 职责 |
|---|---|---|
| `_is_structure_char(ch)` | L110-119 | Unicode 区间完整识别结构字符（U+2500–257F / 2580–259F / 25A0–25FF），白名单 {│,├,└,─} 除外 |
| `_analyze_tree_line(content)` | L504-554 | 列位置扫描（保留供 U1 单测；不再承担节点识别职责） |
| `_parse_tree_line_strict(content)` | L556-692 | 严格单行完整消费 + 锚定（ROOT/CHILD/INVALID） |
| `detect_parent_cycle(parent_map)` | L694-713 | 循环检测纯函数（T57） |
| `parse_prerequisite_from_tree(lines)` | L715-约960 | 五遍解析主流程 |

## 2. 严格单行解析器 `_parse_tree_line_strict` 的实际逻辑

```
0) 逐字符扫描：┌/┐/┬ → 专属码；其余 _is_structure_char → ILLEGAL_BOX_CHAR
1) 分支符检测：无 ├/└ → ROOT 分支；否则 CHILD 分支
ROOT:
   - 行内 │ → ROOT_WITH_STRUCTURE
   - _NODE_ID_RE.match(content, 前导空格数)  ← 锚定，禁止 search
   - 未命中 → ROOT_PREFIX_ILLEGAL（覆盖 junk/prefix/┌ 等前置文本）
   - 命中后 rest 首字符非空白 → NODE_ID_NOT_SEPARATED
   - rest 含白名单结构字符 → TRAILING_STRUCTURE
CHILD:
   - PREFIX 非空格/非│ → ILLEGAL_PREFIX_CHAR
   - branch+1 非 ─ → MISSING_CONNECTOR；否则吞掉连续 ─
   - 吞空格后 _NODE_ID_RE.match(content, pos)  ← 锚定
   - 未命中 → NODE_ID_NOT_ANCHORED（覆盖 junk/xxx/prefix/多余 ─ 等插入）
   - rest 首字符非空白 → NODE_ID_NOT_SEPARATED
   - rest 含白名单结构字符 → TRAILING_STRUCTURE
```

关键事实：**节点编号识别只发生在锚定列**，全行 `search` 已从生产解析路径移除（`_analyze_tree_line` 中的 `search` 仅为 U1 兼容的列扫描辅助，不参与节点归属判定）。

## 3. 五遍解析与代码逐遍对应（§5.1 要求）

| 遍次 | 代码位置 | 实际内容 | 产出错误码 |
|---|---|---|---|
| 第一遍 | L739-815 | `_parse_tree_line_strict` + 多分支检测 + **节点归属**（未知/重复）+ G1 列深度一致性 + G2 跳层 | ILLEGAL_CONNECTOR_* / ILLEGAL_BOX_CHAR / ROOT_PREFIX_ILLEGAL / ROOT_WITH_STRUCTURE / NODE_ID_NOT_ANCHORED / NODE_ID_NOT_SEPARATED / TRAILING_STRUCTURE / ILLEGAL_PREFIX_CHAR / MISSING_CONNECTOR / MULTIPLE_BRANCH_SYMBOLS / NODE_UNRECOGNIZED / TREE_UNKNOWN_NODE / TREE_DUPLICATE_NODE / INCONSISTENT_BRANCH_COLUMN_DEPTH / ILLEGAL_DEPTH_JUMP |
| 第二遍 | L817-830 | 根节点计数 | NO_ROOT / MULTIPLE_ROOTS |
| 第三遍 | L832-920 | 栈式父子建立 + G3 完整祖先路径 | MISSING_ANCESTOR_CONTINUATION / MISSING_DIRECT_PARENT_PATH / SURPLUS_CONTINUATION_COLUMN / PARENT_NOT_FOUND |
| 第四遍 | L922-931 | `detect_parent_cycle` | CYCLIC_PARENT_RELATION |
| 第五遍 | L933-约958 | 输出 PREREQUISITE（13 字段证据） | — |

**对 Phase 2.15.3 报告的更正**：2.15.3 文档称"节点归属在第五遍"与当时代码不符（实际一直在第一遍）。本阶段以源码为准更正为：**节点未知/重复归属检查在第一遍执行**，第三遍只负责父子关系与祖先路径。这一更正在 `PARSER_EDGE_CASE_REPORT` §5 与 `CROSS_DOCUMENT_CONSISTENCY_AUDIT` 同步记录。

## 4. 失败关闭

- 第一遍/第三遍/第四遍任一 errors 非空 → 立即返回 `relations=[]`；
- `run()` 在 S4 检测 `TREE_VALIDATION_STATUS != VALID` → `SystemExit(EXIT_TREE_STRUCTURE=12)`；
- 不存在部分矩阵、不存在"先产关系再报错"的路径。

## 5. 合法输入语义保持

严格化只收紧非法输入。真实 Register 输出：14 节点 / 91 对 / 4 PREREQUISITE / 2 RELATED / 10 UNCLASSIFIED / 75 NO_DECLARED，与 Phase 2.15.3 完全一致（见 `RELATION_STATISTICS_REPORT`）。

```
PARSER_IMPLEMENTATION_STATUS = COMPLETE
PARSED_LINE_CONSUMPTION      = COMPLETE
```
