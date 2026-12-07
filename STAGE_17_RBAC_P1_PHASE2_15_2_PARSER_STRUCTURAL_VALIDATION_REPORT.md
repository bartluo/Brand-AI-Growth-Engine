# Phase 2.15.2 — 树解析器结构验证报告

## 1. 算法说明

Phase 2.15.1 使用 `count('│') + 1` 推断层级，无法验证树结构完整性。Phase 2.15.2 完全重写为**精确列位置 + 结构验证**解析器。

### 1.1 核心函数：`_analyze_tree_line(content)`

对每一行树节点行，计算：

```python
{
    "branch_col": index_of_├/└ or None,
    "continuation_cols": set_of_│_column_indices,
    "has_branch": True if ├ or └ present else False,
    "is_root_candidate": True if has_branch is False and content has NODES_SET member else True
}
```

### 1.2 父子关系解析

```
depth = len(continuation_cols) + 1    # 根节点 continuation_cols = {} → depth=0
parent_label = stack[depth - 1]       # 栈顶 = 同深度前一个节点
```

根节点识别：`branch_col is None` 且内容含已知节点编号。

### 1.3 结构验证（14 条）

| # | 验证项 | 失败关闭 |
|---|---|---|
| V1 | 仅一个根节点 | ✅ |
| V2 | 无重复节点编号 | ✅ |
| V3 | 每个非根节点有明确父节点 | ✅ |
| V4 | 子节点 continuation_cols 覆盖父节点 branch_col | ✅ |
| V5 | 子节点 branch_col > max(continuation_cols)（除 level 1） | ✅ |
| V6 | ├/└ 后必须紧跟 ─ | ✅ |
| V7 | 无循环 | ✅ |
| V8 | 无非法层级跳跃 | ✅ |
| V9 | 无断裂竖线 | ✅ |
| V10 | 连接符位置合法 | ✅ |
| V11 | 所有节点可归属 | ✅ |
| V12 | 树节点在 NODES_SET 内 | ✅ |
| V13 | 无无法解析的节点 | ✅ |
| V14 | 仅部分解析 → 阻断 | ✅ |

## 2. 真实 Register §四 解析结果

输入（L63-67）：

```text
RBAC-D7 三层权限分类（所有决策的前提）
  ├─ RBAC-D6 api_key.manage 作用域明确
  │     └─ APIKEY-D7 create_key 创建者权限校验
  ├─ RBAC-D1 org_admin 继承规则
  └─ RBAC-D8 无 brand_id fail-closed
```

精确解析（5 节点，4 条 PREREQUISITE）：

```
node_id=RBAC-D7    depth=0  branch_col=None  continuation_cols=()       parent=None        branch_type=root
node_id=RBAC-D6    depth=1  branch_col=2     continuation_cols=()       parent=RBAC-D7     branch_type=middle
node_id=APIKEY-D7  depth=2  branch_col=8     continuation_cols=(2,)     parent=RBAC-D6     branch_type=leaf
node_id=RBAC-D1    depth=1  branch_col=2     continuation_cols=()       parent=RBAC-D7     branch_type=middle
node_id=RBAC-D8    depth=1  branch_col=2     continuation_cols=()       parent=RBAC-D7     branch_type=last
```

父子关系：

```
RBAC-D7  → RBAC-D6     （depth 0 → depth 1）
RBAC-D6  → APIKEY-D7   （depth 1 → depth 2）  ← 关键：必须是 RBAC-D6 直接父节点
RBAC-D7  → RBAC-D1     （depth 0 → depth 1）
RBAC-D7  → RBAC-D8     （depth 0 → depth 1）
```

**禁止关系**：

```
RBAC-D7 → APIKEY-D7   ✖  永远不允许（A19 断言保证）
```

## 3. 失败关闭验证

解析器对以下非法结构返回 `PARSER_STATUS=FAILED` + `MATRIX_GENERATION_STATUS=BLOCKED`：

| 输入 | 检测 | 结果 |
|---|---|---|
| 多根节点 | V1 失败 | exit 14 |
| 重复节点 | V2 失败 | exit 14 |
| 父节点缺失 | V3 失败 | exit 14 |
| 子 continuation_cols 不覆盖父 branch_col | V4 失败 | exit 14 |
| 非法层级跳跃 | V5/V8 失败 | exit 14 |
| 断裂竖线 | V9 失败 | exit 14 |
| 循环 | V7 失败 | exit 14 |
| 无法归属节点 | V11/V13 失败 | exit 14 |

## 4. Phase 2.15.1 遗留问题修复

| Phase 2.15.1 问题 | Phase 2.15.2 修复 |
|---|---|
| 用 `count('│')` 推断层级 | 精确列位置 `_analyze_tree_line()` |
| 无法识别 └─ 下的孙节点直接父节点 | continuation_cols 覆盖校验 |
| 无法识别非法连接符组合 | V4/V5/V6 检查 |
| 静默忽略无法解析节点 | 所有错误 → exit 14 |
| 只验证数量不验证结构 | 14 条结构验证 + A16-A19 断言 |

## 5. 运行验证

```
$ python generate_pairs.py
✅ ALL ASSERTIONS PASSED. EXIT 0.
  TREE_NODE_COUNT = 5
  TREE_PREREQUISITE_COUNT = 4
  RBAC-D6 → APIKEY-D7 ✅ 直接父子
  RBAC-D7 → APIKEY-D7 ✖ 不存在
```
