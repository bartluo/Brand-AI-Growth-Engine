# Phase 2.15.2 — 解析器测试报告

## 1. 执行记录

```
COMMAND: python -m pytest -q test_generate_pairs.py
EXECUTION_TIME: ~0.10s
EXIT_CODE: 0
TESTS_COLLECTED: 33
TESTS_PASSED: 33
TESTS_FAILED: 0
TESTS_SKIPPED: 0
```

## 2. 测试清单（33 条）

| # | 名称 | 类型 | 通过标准 |
|---|---|---|---|
| T1 | 真实 Register 可读 | 基础 | 85 行 |
| T2 | RBAC 节点 8 个 | 基础 | len(NODES.filter(RBAC)) == 8 |
| T3 | APIKEY 节点 6 个 | 基础 | len(NODES.filter(APIKEY)) == 6 |
| T4 | 总节点 14 个 | 基础 | NODE_COUNT == 14 |
| T5 | C(14,2) = 91 | 基础 | EXPECTED_PAIR_COUNT == 91 |
| T6 | 91 对实际生成 | 基础 | GENERATED_PAIR_COUNT == 91 |
| T7 | 91 对唯一 | 基础 | UNIQUE_PAIR_COUNT == 91 |
| T8 | 分类覆盖 91/91 | 基础 | CLASSIFICATION_COVERAGE == 91/91 |
| T9 | PREREQUISITE == 4 | 结构 | 树解析 4 条 |
| T10 | RELATED >= 1 | 结构 | §三 至少 1 条 |
| T11 | 91 对有 source_line | 证据 | source_line ≤ 85 |
| T12 | 91 对无未知节点 | 基础 | all in NODES_SET |
| T13 | D7 歧义检测 | 歧义 | detect_d7_ambiguity 触发 |
| T14 | 树节点 5 个 | 结构 | len(tree_nodes) == 5 |
| T15 | D6→APIKEY-D7 正确方向 | 结构 | 直接父节点 |
| T16 | D7→APIKEY-D7 不存在 | 结构 | 禁止关系 |
| T17 | RBAC-D6 父节点 = RBAC-D7 | 结构 | 精确断言 |
| T18 | APIKEY-D7 父节点 = RBAC-D6 | 结构 | 精确断言 |
| T19 | RBAC-D1 父节点 = RBAC-D7 | 结构 | 精确断言 |
| T20 | RBAC-D8 父节点 = RBAC-D7 | 结构 | 精确断言 |
| T21 | RELATED APIKEY-D1↔APIKEY-D10 存在 | 证据 | §三 L56 |
| T22 | RELATED APIKEY-D9↔RBAC-D8 存在 | 证据 | §三 L53 |
| T23 | PREREQUISITE 每条方向非空 | 结构 | prerequisite != "" |
| T24 | 不同合法树形 → 相同父关系 | 格式 | 视觉不同语义相同 |
| T25 | 不同缩进风格 → 相同父关系 | 格式 | 4-space vs 2-space |
| T26 | 非法连接符 → 失败 | 结构 | exit 14 |
| T27 | 父节点缺失 → 失败 | 结构 | exit 14 |
| T28 | 非法层级跳跃 → 失败 | 结构 | exit 14 |
| T29 | 重复节点 → 失败 | 结构 | exit 14 |
| T30 | 多根节点 → 失败 | 结构 | exit 14 |
| T31 | 断裂连接线 → 失败 | 结构 | exit 14 |
| T32 | 新增节点检测 → exit 21 | 动态提取 | NODE-ERR |
| T33 | 编号重复检测 → exit 21 | 动态提取 | NODE-ERR |

## 3. 关键结构断言

### T17-T20：真实 Register 树父子关系

```python
parent_map = {
    "RBAC-D6": "RBAC-D7",
    "APIKEY-D7": "RBAC-D6",   # 关键！必须是 D6 直接父
    "RBAC-D1": "RBAC-D7",
    "RBAC-D8": "RBAC-D7",
}
# 禁止：RBAC-D7 → APIKEY-D7（永远不应该）
```

### T24-T25：不同合法格式 → 相同结果

构造两种视觉不同但语义等价的树形输入：

```text
格式 A（4-space indent）:
RBAC-D1
    ├─ RBAC-D2
    │   └─ RBAC-D3
    └─ RBAC-D4

格式 B（2-space indent + different branch_col）:
RBAC-D1
  ├─ RBAC-D2
  │ └─ RBAC-D3
  └─ RBAC-D4
```

两种都必须解析为相同父子关系：D1→D2, D2→D3, D1→D4

### T26-T31：非法结构 → 失败关闭

每个测试构造一个 fixture，断言：

```python
with pytest.raises(SystemExit) as exc:
    gp.run(path)
assert exc.value.code == 14   # PARSER_ERROR
```

## 4. 删除的永真断言

| Phase 2.15.1 测试 | 问题 | Phase 2.15.2 处理 |
|---|---|---|
| T22 | 只是换了 fixture 再跑一次真实 Register | 重写为 T24-T25 不同格式 |
| T23a | 只删除 §三 后跑（没有真正测非法连接符） | 重写为 T26-T31 非法结构 |
| T7 | `del test_T7` 占位 | 删除 |
| 若干 | `assert True` / `or True` / `and True` | 全部删除或替换 |

## 5. generate_pairs.py 运行验证

```
$ python generate_pairs.py
  ✅ A1 节点数 >= 4（动态提取=14）
  ✅ A2 C(N,2) 数学自洽（N=14, C=91）
  ✅ A3 生成 91 对
  ✅ A4 唯一对 == 预期
  ✅ A5 无重复对
  ✅ A6 分类和 == 预期（实际 91）
  ✅ A7 PREREQUISITE == 4（实际 4）
  ✅ A8 RELATED >= 1（实际 2）
  ✅ A9 RELATED 双节点原文验证
  ✅ A10 PREREQUISITE 每条方向非空
  ✅ A11 字典序确定性排序
  ✅ A12 证据行号 ≤ 85
  ✅ A13 无未知节点
  ✅ A14 所有 UNCLASSIFIED 含 RBAC-D7
  ✅ A15 NO_DECLARED == 75
  ✅ A16 树节点数 == 5（实际 5）
  ✅ A17 树 PREREQUISITE == 4
  ✅ A18 RBAC-D6 → APIKEY-D7 必须是直接父子（不是 D7→APIKEY-D7）
  ✅ A19 RBAC-D7 → APIKEY-D7 绝不能出现
✅ ALL ASSERTIONS PASSED. EXIT 0.
```

**19 条断言全部通过。**
