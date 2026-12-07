# Phase 2.15.5 — Test Coverage Matrix

**文件路径**：`STAGE_17_RBAC_P1_PHASE2_15_5_TEST_COVERAGE_MATRIX.md`
**文档版本**：v1
**生成时间**：2026-12-07 12:3x +08:00
**Git 基线**：`7624cafc3897656832720ae9ff5eb46dc7c255bf`
**测试文件**：`test_generate_pairs.py`（SHA256 `3E22A14F…D9FC`）
**证据来源**：T96-T101 真实执行

---

## 1. 新增测试逐项

| TEST_ID | TEST_NAME | TEST_INPUT | TEST_TARGET | EXPECTED | ACTUAL | ASSERTION | RESULT | SOURCE |
|---|---|---|---|---|---|---|---|---|
| T96 | root_tab_separator | `RBAC-D1\troot` + 子节点 | ROOT 分隔符 | NODE_ID_NOT_SEPARATED | 同 | `_assert_tree_blocked` + issue 含 U+0009 与 RBAC-D1 | PASS | T96 |
| T97 | child_tab_separator | `└─ RBAC-D4\tleaf` | CHILD 分隔符 | NODE_ID_NOT_SEPARATED | 同 | 同上 + issue 含 RBAC-D4 | PASS | T97 |
| T98 | root_ideographic_space | `RBAC-D1\u3000root` | 全角空格 | NODE_ID_NOT_SEPARATED | 同 | issue 含 U+3000 | PASS | T98 |
| T99 | child_nbsp_separator | `└─ RBAC-D4\u00a0leaf` | 不间断空格 | NODE_ID_NOT_SEPARATED | 同 | issue 含 U+00A0 | PASS | T99 |
| T100 | root_multiple_spaces | `RBAC-D1    root` | 多空格 | ACCEPTED | 同 | errors==[]、1 关系、2 节点、label/ancestor/depth 精确 | PASS | T100 |
| T101 | child_multiple_spaces | `└─ RBAC-D4    leaf` | 多空格 | ACCEPTED | 同 | errors==[]、1 关系、2 节点、label/ancestor 精确 | PASS | T101 |

## 2. 断言强度核对（§4.4）

| 要求 | T96-T99 | T100-T101 |
|---|---|---|
| 真实调用 `parse_prerequisite_from_tree` | ✅ `_run_tree` | ✅ `_run_tree` |
| 真实调用 `run()` | ✅ `_run_raises(path, EXIT_TREE_STRUCTURE)` | —（合法，不需失败路径） |
| 精确断言错误码 | ✅ | — |
| `relations == []` | ✅ `_assert_tree_blocked` | — |
| 退出码 == EXIT_TREE_STRUCTURE | ✅ | — |
| errors == [] | — | ✅ |
| 关系数量正确 | — | ✅ 1 |
| 节点数量正确 | — | ✅ 2 |
| 标签正确 | — | ✅ 原文包含 root/leaf |
| 祖先路径正确 | — | ✅ `["RBAC-D1"]` |

## 3. 历史回归（A10 要求 T71-T95 全通过）

| 分组 | 数量 | 结果 |
|---|---:|---|
| T1-T70 + U1-U5 + T71-T95 | 95 | PASS |
| T96-T101 新增 | 6 | PASS |
| **合计** | **101** | **PASS** |

## 4. 未被覆盖状态（诚实标注）

| 项 | 状态 |
|---|---|
| `\v`(U+000B) / `\f`(U+000C) 独立夹具 | 未单列（同一代码路径 `!= " "` 已覆盖，T96/T98/T99 代表 Unicode 空白族）；标记 COVERED_BY_SHARED_CODE_PATH |
| 后端业务测试 | NOT_EXECUTED（`BUSINESS_TEST_EXECUTED=NO`，授权禁止） |

```
TEST_COVERAGE_MATRIX = PASS
```
