# Phase 2.15.4 — Test Execution Report

**文档日期**：2026-12-07
**性质**：真实命令执行证据（非虚构历史记录）

---

## 1. 治理测试执行记录

| 字段 | 值 |
|---|---|
| COMMAND | `python -m pytest -q test_generate_pairs.py` |
| EXECUTION_TIMESTAMP | 2026-12-07 12:16:41 +08:00 |
| EXIT_CODE | 0 |
| COLLECTED | 95 |
| PASSED | 95 |
| FAILED | 0 |
| SKIPPED | 0 |
| STDOUT | `........................................................................ [ 75%]` / `....................... [100%]` / `95 passed in 0.22s` |
| STDERR | （空） |
| INPUT_SHA256（被测脚本） | `2B251D59E1FF9AE7D464B1CF85D21EA623127D2FD6AC9528DD5B092AC2523227` |
| INPUT_SHA256（测试文件） | `F3DDB4A27B383BF5BED5EFC32FBBB831FFF59D7064A40E583796465722336C2B` |
| OUTPUT_SHA256 | 无落盘产物（pytest 仅 stdout）；输出原文已记入 STDOUT |
| EXECUTION_STATUS | VERIFIED |

## 2. 真实 Register 回归执行记录

| 字段 | 值 |
|---|---|
| COMMAND | `python generate_pairs.py` |
| EXECUTION_TIMESTAMP | 2026-12-07 12:1x +08:00 |
| EXIT_CODE | 0 |
| NODE_COUNT | 14（动态提取） |
| EXPECTED_UNORDERED_PAIR_COUNT | 91 = C(14,2) |
| GENERATED_PAIR_COUNT | 91 |
| CLASSIFICATION_COVERAGE | 91/91 |
| TREE_NODE_COUNT | 5 |
| TREE_PREREQUISITE_COUNT | 4 |
| STDOUT 摘要 | A1-A21 全部 `✅`；`✅ ALL ASSERTIONS PASSED. EXIT 0.` |
| STDERR | （空） |
| INPUT_SHA256（Register） | `C64D2ABC30CFB0844507097058D29917087F8B7AE1EC9189A5A7358D0F95E375` |
| OUTPUT_SHA256 | 无落盘产物（脚本仅 stdout，见 `grep .write/json.dump` = 无） |
| EXECUTION_STATUS | VERIFIED |

## 3. 断言通过明细（A1-A21，真实输出）

```
A1 节点数 >= 4（动态=14）              ✅
A2 C(N,2) 数学自洽（N=14, C=91）        ✅
A3 生成 91 对                          ✅
A4 唯一对 == 预期                      ✅
A5 无重复对                            ✅
A6 分类和 == 预期（91）                 ✅
A7 PREREQUISITE >= 1（4）               ✅
A8 RELATED >= 1（2）                    ✅
A9 RELATED 双节点原文验证               ✅
A10 PREREQUISITE 每条方向非空           ✅
A11 字典序确定性排序                    ✅
A12 证据行号 ≤ 85                       ✅
A13 无未知节点                          ✅
A14 所有 UNCLASSIFIED 含 RBAC-D7        ✅
A15 互斥分类闭合 NO_DECLARED == 75      ✅
A16 真实 Register 14 节点/91 对         ✅
A17 树节点数 == 5                       ✅
A18 树 PREREQUISITE == 4                ✅
A19 RBAC-D6 → APIKEY-D7 直接父子        ✅
A20 RBAC-D7 → APIKEY-D7 绝不出现        ✅
A21 APIKEY-D7 完整祖先路径 [D7,D6]      ✅
```

## 4. 未执行项（诚实标注）

| 项 | 状态 | 原因 |
|---|---|---|
| 后端 pytest 业务测试 | NOT_EXECUTED | 授权禁止运行后端业务测试；`BUSINESS_TEST_EXECUTED=NO` |
| Migration / 生产操作 | NOT_EXECUTED | 授权禁止 |
| T1-T70 单独历史 SHA 复跑 | VERIFIED（本轮同一文件内含全部历史用例，95 合跑即为回归） | 测试文件为累计集合 |

## 5. 证据可信性

- 所有数值来自本轮真实终端输出，未使用历史阶段结果冒充；
- 无 `EXECUTION_STATUS=NOT_VERIFIED` 项（两项治理命令均本轮重跑）；
- 治理脚本测试通过不构成业务安全证明（固定状态见 `SECURITY_BOUNDARY_STATUS`）。

```
TEST_EXECUTION_REPORT = PASS
```
