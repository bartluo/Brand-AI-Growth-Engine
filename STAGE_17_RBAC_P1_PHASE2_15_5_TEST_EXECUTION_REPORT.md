# Phase 2.15.5 — Test Execution Report

**文件路径**：`STAGE_17_RBAC_P1_PHASE2_15_5_TEST_EXECUTION_REPORT.md`
**文档版本**：v1
**生成时间**：2026-12-07 12:33 +08:00
**Git 基线**：`7624cafc3897656832720ae9ff5eb46dc7c255bf`
**证据来源**：本轮真实终端输出（非历史记录）

---

## 1. 治理测试

| 字段 | 值 |
|---|---|
| COMMAND | `python -m pytest -q test_generate_pairs.py` |
| EXECUTION_TIMESTAMP | 2026-12-07 12:33:34 +08:00 |
| PYTHON_VERSION | Python 3.12.7 |
| PYTEST_VERSION | pytest 9.1.1 |
| EXIT_CODE | 0 |
| COLLECTED | 101 |
| PASSED | 101 |
| FAILED | 0 |
| SKIPPED | 0 |
| STDOUT | `........................................................................ [ 71%]` / `............................. [100%]` / `101 passed in 0.24s` |
| STDERR | （空） |
| INPUT_SHA256（generate_pairs.py） | `DD7D971E23373EEEF0463E3D5919D1DD3E7CC1F498D0175ECB41087F7B819FC7` |
| INPUT_SHA256（test_generate_pairs.py） | `3E22A14F2F04F2D08A692B9E6DBCB0E74F53C62F391DB70808DD65EFD053D9FC` |
| OUTPUT_SHA256 | 无落盘产物（pytest stdout 即证据） |
| EXECUTION_STATUS | VERIFIED |

## 2. 真实 Register 矩阵

| 字段 | 值 |
|---|---|
| COMMAND | `python generate_pairs.py` |
| EXIT_CODE | 0 |
| STDOUT 摘要 | `✅ ALL ASSERTIONS PASSED. EXIT 0.`；A1-A21 全 ✅ |
| STDERR | （空） |
| INPUT_SHA256（Register） | `C64D2ABC30CFB0844507097058D29917087F8B7AE1EC9189A5A7358D0F95E375` |
| OUTPUT_SHA256 | 无落盘产物 |
| EXECUTION_STATUS | VERIFIED |

## 3. 关键统计实测值

```
NODE_COUNT                              = 14
GENERATED_PAIR_COUNT                    = 91
PREREQUISITE_COUNT                      = 4
RELATED_COUNT                           = 2
UNCLASSIFIED_PENDING_CONFIRMATION_COUNT = 10
NO_DECLARED_RELATIONSHIP_COUNT          = 75
RBAC_INTERNAL_COUNT                     = 28
APIKEY_INTERNAL_COUNT                   = 15
CROSS_RBAC_APIKEY_COUNT                 = 48
TREE_NODE_COUNT                         = 5
TREE_PREREQUISITE_COUNT                 = 4
MATRIX_GENERATION_STATUS                = OK
```

## 4. 未执行项

| 项 | 状态 | 原因 |
|---|---|---|
| 后端业务测试 | NOT_EXECUTED | 授权禁止；BUSINESS_TEST_EXECUTED=NO |
| Migration / 部署 / 生产操作 | NOT_EXECUTED | 授权禁止 |

```
TEST_EXECUTION_REPORT = PASS
```
