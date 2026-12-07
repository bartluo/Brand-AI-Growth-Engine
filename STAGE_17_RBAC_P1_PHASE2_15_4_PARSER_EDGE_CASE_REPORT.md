# Phase 2.15.4 — Parser Edge Case Report

**文档日期**：2026-12-07
**对象**：`_parse_tree_line_strict()` 与新增测试 T71-T95
**性质**：针对 Phase 2.15.3 审查指出的四类漏洞，逐项给出漏洞、修复与证据。

---

## 1. 漏洞 V1：根节点无位置锚定

| 项 | 内容 |
|---|---|
| 2.15.3 行为 | `_NODE_ID_RE.search(content)` 在整行任意位置匹配；无分支符时 `prefix_ok` 恒 True |
| 攻击输入 | `junk RBAC-D1 root`、`prefix RBAC-D1 root` |
| 2.15.3 结果 | 被当作合法根节点接受 |
| 修复 | `_NODE_ID_RE.match(content, lead_spaces)` 锚定首个非空格列；未命中 → `ROOT_PREFIX_ILLEGAL` |
| 证据 | T71、T72 拒绝；T73 `┌` 前置被 `ILLEGAL_CONNECTOR_TOP_LEFT` 拒绝；T74 `├` 冒充根 → `NO_ROOT` |

## 2. 漏洞 V2：子节点连接线后任意文本

| 项 | 内容 |
|---|---|
| 2.15.3 行为 | 只校验 branch+1 为 `─`，之后仍用 `search` 找节点；`├─ junk RBAC-D2` 通过 |
| 修复 | 吞掉连续 `─` 与空格后，`_NODE_ID_RE.match(content, pos)` 必须命中；否则 `NODE_ID_NOT_ANCHORED` |
| 证据 | T75（junk）、T76（xxx）、T77（prefix）、T78（多余 `─ ` 打断）全部拒绝，且 relations==[] |

## 3. 漏洞 V3：盒绘字符有限列表

| 项 | 内容 |
|---|---|
| 2.15.3 行为 | `_OTHER_BOX_CHARS = frozenset("┼┤┴┘━╽╿┢┪┝┥►▸▹▻")`，未覆盖 `╭╮╰╯╠╣═║` 等 |
| 修复 | `_is_structure_char()` 按 Unicode 区间（U+2500–257F / 2580–259F / 25A0–25FF）完整识别 |
| 证据 | T79 ┐、T80 ┬ 专属码；T81 ┴、T82 ┼、T83 ╭、T84 ╮、T85 ╰、T86 ╯、T87 ╠、T88 ╣、T89 ═、T90 ║ 全部 `ILLEGAL_BOX_CHAR` 拒绝 |

## 4. 漏洞 V4：无完整行消费

| 项 | 内容 |
|---|---|
| 2.15.3 行为 | 标签区残留结构字符被忽略；`└─ RBAC-D4 leaf ─` 通过 |
| 修复 | 标签区（NODE_ID 之后）扫描白名单结构字符 → `TRAILING_STRUCTURE`；非白名单结构字符 → `ILLEGAL_BOX_CHAR` |
| 证据 | T91（标签内 `┼`）、T92（行尾 `─`）、T93（`├┌─` 组合多码）全部拒绝 |

## 5. 对 Phase 2.15.3 文档的事实更正

`STAGE_17_RBAC_P1_PHASE2_15_2/15_3` 的解析流程报告曾把"节点归属（未知/重复）"描述为靠后的遍次。实际代码从 2.15.3 起就在**第一遍**完成节点编号识别与未知/重复判定，第三遍仅做父子与祖先路径。本阶段以源码为准更正：

```
NODE_OWNERSHIP_PASS = FIRST_PASS
ANCESTOR_PATH_PASS  = THIRD_PASS
CYCLE_PASS          = FOURTH_PASS
RELATION_EMIT_PASS  = FIFTH_PASS
```

## 6. 合法输入不被误拒（反向证明）

| 输入 | 预期 | 实测 |
|---|---|---|
| 中文标签 `RBAC-D1 根节点（前提）` 等 | 接受 | T94：errors==[]、2 关系 |
| 合法多层 `D1├D2├D3└D4`、`D2└APIKEY-D1` 等 | 接受 | T95：errors==[]、5 关系、depth/cont/path 精确 |
| 真实 Register 非规整列（APIKEY-D7 bc=8） | 接受 | 回归 A21 通过 |

## 7. 边缘行为说明（非缺陷）

- `ROOT` 行前允许空格（`  RBAC-D1`），不允许制表符之外的任意文本；这是为兼容缩进而设的显式规则，已在语法规范 §2.1 记录。
- 一行出现多个 `├/└` 时，锚定解析会在第一个分支后失败（`NODE_ID_NOT_ANCHORED`），同时独立发出 `MULTIPLE_BRANCH_SYMBOLS`；两个码都为真，测试断言主码。

```
PARSER_EDGE_CASE_STATUS = CLOSED（V1-V4 全部关闭）
```
