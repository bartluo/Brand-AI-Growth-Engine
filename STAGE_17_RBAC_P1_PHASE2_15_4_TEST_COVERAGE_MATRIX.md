# Phase 2.15.4 — Test Coverage Matrix

**文档日期**：2026-12-07
**测试文件**：`test_generate_pairs.py`（SHA256 `F3DDB4A2…6C2B`，95 个测试函数）
**执行事实**：95 passed / 0 failed（详见 TEST_EXECUTION_REPORT）

---

## 1. T71-T95 逐项矩阵（全部真实执行）

| TEST_ID | TEST_NAME | TEST_INPUT（树的关键行） | TEST_TARGET | EXPECTED_RESULT | ACTUAL_RESULT | ASSERTION | PASS_OR_FAIL | SOURCE_LOCATION |
|---|---|---|---|---|---|---|---|---|
| T71 | root_prefixed_with_junk | `junk RBAC-D1 root` | 根锚定 | ROOT_PREFIX_ILLEGAL | 同 | `_assert_tree_blocked(path,"ROOT_PREFIX_ILLEGAL")` | PASS | test_generate_pairs.py T71 |
| T72 | root_prefixed_with_prefix_word | `prefix RBAC-D1 root` | 根锚定 | ROOT_PREFIX_ILLEGAL | 同 | 同上 | PASS | T72 |
| T73 | root_prefixed_with_top_left | `┌─ RBAC-D1 root` | 非法连接符 | ILLEGAL_CONNECTOR_TOP_LEFT | 同 | 同 | PASS | T73 |
| T74 | root_line_with_branch_symbol | `├─ RBAC-D1 root`（首行） | 无根 | NO_ROOT | 同 | 同 | PASS | T74 |
| T75 | child_connector_junk | `  ├─ junk RBAC-D2 child` | 子节点锚定 | NODE_ID_NOT_ANCHORED | 同 | 同 | PASS | T75 |
| T76 | child_connector_xxx | `  ├─ xxx RBAC-D2 child` | 子节点锚定 | NODE_ID_NOT_ANCHORED | 同 | 同 | PASS | T76 |
| T77 | child_node_preceded_text | `  └─ prefix RBAC-D3 child` | 子节点锚定 | NODE_ID_NOT_ANCHORED | 同 | 同 | PASS | T77 |
| T78 | child_node_not_at_position | `  ├─ ─ RBAC-D3 notpos` | 子节点锚定 | NODE_ID_NOT_ANCHORED | 同 | 同 | PASS | T78 |
| T79 | illegal_box_top_right | `  └┐ RBAC-D4 x` | 白名单 | ILLEGAL_CONNECTOR_TOP_RIGHT | 同 | 同 | PASS | T79 |
| T80 | illegal_box_tee_down | `  └┬ RBAC-D4 x` | 白名单 | ILLEGAL_CONNECTOR_TEE_DOWN | 同 | 同 | PASS | T80 |
| T81 | illegal_box_bottom_tee | `  └┴ RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T81 |
| T82 | illegal_box_cross | `  └┼ RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T82 |
| T83 | illegal_box_round_tl | `  ╭─ RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T83 |
| T84 | illegal_box_round_tr | `  └╮ RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T84 |
| T85 | illegal_box_round_bl | `  ╰─ RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T85 |
| T86 | illegal_box_round_br | `  └╯ RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T86 |
| T87 | illegal_box_double_left | `  ╠─ RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T87 |
| T88 | illegal_box_double_right | `  └╣ RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T88 |
| T89 | illegal_box_double_horizontal | `  ══ RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T89 |
| T90 | illegal_box_double_vertical | `  ║  RBAC-D4 x` | 白名单 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T90 |
| T91 | structure_char_in_label | `  └─ RBAC-D4 lab┼el` | 完整消费 | ILLEGAL_BOX_CHAR | 同 | 同 | PASS | T91 |
| T92 | trailing_structure | `  └─ RBAC-D4 leaf ─` | 完整消费 | TRAILING_STRUCTURE | 同 | 同 | PASS | T92 |
| T93 | multi_structure_combo | `  ├┌─ RBAC-D2 combo` | 组合 | TOP_LEFT + NODE_ID_NOT_ANCHORED + MISSING_CONNECTOR | 同 | 断言三码均在 | PASS | T93 |
| T94 | legal_chinese_label | 中文标签 3 节点树 | 合法接受 | errors==[]、2 关系 | 同 | `errors==[]` + 标签原文断言 | PASS | T94 |
| T95 | legal_multilayer | 6 节点多层树 | 合法接受 | errors==[]、5 关系、depth/cont/path | 同 | 精确断言 RBAC-D4 depth3/cont[2,6]/path | PASS | T95 |

## 2. 历史回归（T1-T70 + U1-U5）

| 分组 | 数量 | 结果 |
|---|---:|---|
| T1-T11 真实 Register 断言 | 15 | PASS |
| T24-T42 树/格式/矩阵/证据 | 12 | PASS |
| T26-T31、T37 旧树结构 | 7 | PASS |
| T43-T58b 严格语法（含 b 后缀） | 19 | PASS |
| T59-T70 动态节点完整性 | 12 | PASS |
| U1-U5 纯函数单测 | 5 | PASS |
| **合计** | **70** | **PASS** |

## 3. 测试质量自检（§3.3 十项）

| 要求 | 落实 |
|---|---|
| 实际调用生产解析函数 | 全部经 `_run_tree` → `gp.parse_prerequisite_from_tree` |
| 真实输入 | 每项使用独立树文本 fixture，非 mock |
| 精确断言错误码 | `_assert_tree_blocked` 强制 code 成员断言 |
| 验证无有效关系 | 拒绝类统一断言 `relations == []` |
| 验证失败关闭 | `_assert_tree_blocked` 断言 run() exit 12 |
| 合法输入精确断言 | T94/T95 断言关系数、depth、cont、path |
| 不只检查退出码 | 错误码 + 关系数 + 退出码三重 |
| 无永真断言 | 无 `assert True` / 恒真表达式 |
| 不只检查源码字符串 | 全部运行期行为断言 |
| 不以名称代替测试 | 每函数含真实 fixture 与执行 |

## 4. 错误码可达性（Phase 2.15.4 新增）

| 错误码 | 覆盖 | 可达性 |
|---|---|---|
| ROOT_PREFIX_ILLEGAL | T71/T72/T73 | 文本可达 |
| NODE_ID_NOT_ANCHORED | T75/T76/T77/T78/T93 | 文本可达 |
| NODE_ID_NOT_SEPARATED | 语法规范定义（`_parse_tree_line_strict` 分支） | 代码可达；无独立夹具（需 `RBAC-D1标签` 无空格，现有场景不产生） |
| TRAILING_STRUCTURE | T92 | 文本可达 |
| ILLEGAL_BOX_CHAR | T81-T91 | 文本可达 |
| NO_ROOT | T74/T27 相关 | 文本可达 |

诚实标注：`NODE_ID_NOT_SEPARATED` 有实现分支与应用码，但本轮未构造独立夹具（可能误伤非标准合法输入），标记 `COVERED_BY_CODE_NOT_BY_DEDICATED_TEST`，不计入 PASS 覆盖率。

## 5. 结论

```
TEST_COVERAGE_MATRIX = PASS（T71-T95 全部真实执行并通过；历史 T1-T70/U1-U5 回归通过）
```
