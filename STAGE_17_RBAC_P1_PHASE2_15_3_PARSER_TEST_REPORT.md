# Phase 2.15.3 — Parser Test Report（治理测试执行报告）

**执行日期**：2026-12-07
**被测对象**：`generate_pairs.py`（SHA256 `CAB1…6B48`）、`test_generate_pairs.py`（SHA256 `05BB…ADD4`）
**测试性质**：离线治理脚本测试，不涉及后端业务 / 数据库 / Migration

---

## 1. 执行证据（真实命令输出）

```
COMMAND   : python -m pytest -q test_generate_pairs.py
EXIT_CODE : 0
COLLECTED : 70
PASSED    : 70
FAILED    : 0
SKIPPED   : 0
DURATION  : 0.16s
STDERR    : （空）
汇总行    : 70 passed in 0.16s
```

脚本侧真实 Register 回归：
```
COMMAND   : python generate_pairs.py
EXIT_CODE : 0
ASSERTIONS: A1-A21 全部 ✅（含 A16-A21 真实 Register 条件守卫断言）
节点/组合 : NODE_COUNT=14，EXPECTED_UNORDERED_PAIR_COUNT=C(14,2)=91
树        : TREE_NODES=5，PREREQUISITE=4
分类      : PREREQUISITE=4 / RELATED=2 / UNCLASSIFIED=10 / NO_DECLARED=75（合计 91）
分组      : RBAC 内部 28 / APIKEY 内部 15 / 跨组 48（合计 91）
```

## 2. 拒绝类测试的断言纪律

规格硬性要求：每个拒绝测试必须同时断言**退出码**与**具体错误 code**，不得只看退出码。

- 节点完整性拒绝：helper `_assert_node_blocked(path, expected_code, exit_code=21)` 统一断言 `NODE_EXTRACTION_STATUS=="INVALID"`、`nodes==[]`（失败关闭清空集合）、errors 含目标 code、run() 以 exit 21 终止。
- 树结构拒绝：helper `_assert_tree_blocked(path, expected_code)` 统一断言 errors 含目标 code、`relations==[]`（无部分解析）、run() 以 exit 12 终止。
- 文件级拒绝：T10 断言 exit 1（REGISTER_MISSING）、T11 断言 exit 2（TOO_SHORT）。

## 3. 测试隔离（模块级动态全局污染治理）

节点集合为模块级动态全局，跨测试复用会污染。所有驱动解析的 helper 均以 `gp._reset()` 包裹 try/finally：
- `_run_tree()` / `_assert_node_blocked()`：进入前 reset，finally 再 reset；
- `_run_raises()`：进入前 reset。
本阶段曾因缺失 reset 导致 T35 误读脏 NODES_SET，修复后全量转绿（详见 ERRATA）。

## 4. 70 个测试按轴分布

| 轴 | 测试 ID | 数量 |
|---|---|---|
| A. 真实 Register 精确断言 | T1,T1b,T2,T2b,T2c,T2d,T3,T4,T5,T6,T7,T8,T9,T10,T11 | 15 |
| A2. 真实树/格式/确定性 | T24,T25,T34,T36,T38,T39,T40,T41,T42 | 9 |
| B. 旧树结构回归（已重写为真实非法构造） | T26,T27,T28,T29,T30,T31,T37 | 7 |
| C. 严格树语法 T43-T58（含 b 补充） | T43,T44,T45,T46,T47,T48,T48b,T49,T50,T50b,T51,T52,T53,T54,T55,T56,T57,T58,T58b | 19 |
| D. 动态节点完整性 T59-T70 | T59,T60,T61,T62,T63,T64,T65,T66,T67,T68,T69,T70 | 12 |
| E. 纯函数单元测试 | U1,U2,U3,U4,U5 | 5 |
| F. 节点/未知编号联动 | T32,T33,T35 | 3 |
| **合计** | | **70** |

## 5. 与规格 T43-T65 的编号映射说明

规格列出的非法结构区间 T43-T58 与动态完整性区间 T59-T65 已全部落地，并在不改变既有编号语义的前提下以后缀补充用例：

- `T48b`：ILLEGAL_PREFIX_CHAR（规格非法字符族的补充独立码）；
- `T50b`：T50 的合法对照（证明拒绝由祖先路径断裂导致，而非构造本身非法）；
- `T58b`：节点域失败关闭（T58 为树域失败关闭的对位）；
- T66-T70：在 T59-T65 八场景基础上补强跨行重复、APIKEY 重复、非法 token、未声明编号、规范化碰撞。
旧测试文件编号本有空洞（历史 T12-T23 部分废弃），本阶段保留稳定 ID、扩展新 ID，完整逐条映射见 `TEST_COVERAGE_MATRIX`。

## 6. 结论

```
PARSER_TEST_REPORT = PASS（70/70 真实执行，拒绝类全部断言错误码 + 退出码）
```
本结论仅证明**治理脚本与解析器逻辑**正确，不构成任何业务安全机制已被证明的证据（固定状态 BUSINESS_TEST_EXECUTED=NO 不变）。
