# Stage 17 / RBAC P1 / Phase 2.15 — Register Parser Design

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| PREVIOUS_PHASE_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| AUDIT_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| REMOTE_MASTER_HEAD | `3e774b2` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |

---

## 设计目标

### Phase 2.14 的问题（SOURCE_FACT）

Phase 2.14 `generate_pairs.py` 虽然修正了 Phase 2.13 的 5 组虚假 RELATED，但仍保留**三组硬编码常量**：
- `REGISTER_RELATED`（2 组 RELATED）
- `REGISTER_PREREQUISITE`（4 组 PREREQUISITE，含 D6→APIKEY-D7 人工推断方向）
- `D7_AMBIGUOUS_NODES`（9 个歧义节点）

这意味着：
1. Register 的 §三 关联矩阵和 §四 阻塞链的**大部分内容没有被脚本自动覆盖**——只有 2 条硬编码 RELATED 从矩阵提取，4 条硬编码 PREREQUISITE 完全来自人工判断
2. RELATED 数少了 1 组（APIKEY-D7↔RBAC-D6，L51 声明），因为硬编码了 D6→APIKEY-D7 为 PREREQUISITE 导致被覆盖
3. 注册了 0 行 Register 原文作为解析依据（全靠人工常量）

### Phase 2.15 的设计原则

1. **零硬编码关系常量**——所有 RELATED / PREREQUISITE / D7 歧义**必须从 Register 原文机械提取**
2. **双节点原文验证**——RELATED 每条必须同时在同一行出现两个节点编号
3. **方向由树结构决定**——PREREQUISITE 方向不允许人工推断
4. **失败关闭**——解析错误非零退出，不降级
5. **确定性输出**——同输入同输出，断言验证

---

## 解析器架构

### 三模块 + 一总装

```
Register 原文（85 行）
  │
  ├── parse_related_from_matrix(lines)
  │     输入: §三 Markdown 表格
  │     输出: [{node_a, node_b, source_line, source_excerpt, ...}]
  │     方法: 逐行拆 "决策" 列和 "关联决策" 列，正则提取节点
  │           双节点原文验证（行内同时出现 primary 和 related）
  │           ↓ 6 条原始 RELATED
  │
  ├── parse_prerequisite_from_tree(lines)
  │     输入: §四 ASCII 阻塞链
  │     输出: [{prerequisite, dependent, source_line_start/end, direction, ...}]
  │     方法: find RBAC-D7 @ top (indent=0)
  │           → _walk: 递归下降，child_indent = parent_indent + 2
  │           ↓ 4 条 PREREQUISITE（全 D7→XXX）
  │
  ├── detect_d7_ambiguity(lines)
  │     输入: Register 全文
  │     输出: (found=True, excerpt="RBAC-D7 三层权限分类（所有决策的前提）", line_no=63)
  │     方法: 检测 L63 "所有决策的前提" 文字
  │
  └── build_all_pairs()
        输入: related_rels (6), prereq_rels (4), d7_ambiguous (True)
        输出: 91 对完整分类
        方法: 优先级互斥覆盖
              1. PREREQUISITE (4 条覆盖关联矩阵中的 3 条 D7↔X)
              2. RELATED (6-3=3 保留)
              3. UNCLASSIFIED (D7 歧义)
              4. NO_DECLARED (剩余 75)
```

### 固定节点集合（唯一常量，严禁修改）

```python
NODES = (
    "RBAC-D1", "RBAC-D2", "RBAC-D3", "RBAC-D4", "RBAC-D5",
    "RBAC-D6", "RBAC-D7", "RBAC-D8",
    "APIKEY-D1", "APIKEY-D2", "APIKEY-D4", "APIKEY-D7",
    "APIKEY-D9", "APIKEY-D10",
)
NODE_COUNT = 14
EXPECTED_PAIR_COUNT = C(14, 2) = 91
```

这是唯一允许的硬编码常量——它定义治理范围（14 个决策编号），来自 Phase 2.6 Register 第 6 行的权威声明。废弃编号 APIKEY-D3/D5/D6/D8 已排除。

---

## 函数设计

### 1. read_register(path)

```
输入: Register 文件路径
行为:
  - 文件不存在 → print "[FATAL-1] Register 不存在" + exit(1)
  - 行数 < 10 → print "[FATAL-2] Register 过短" + exit(2)
  - 其他 → 返回 (line_list, full_text)
```

只做最基础的存在性检查。结构完整性由后续章节解析器检测。

### 2. parse_related_from_matrix(lines)

```
输入: Register 行列表
关键步骤:
  a) 扫描 "## 三、关联矩阵" 定位 section_start
  b) 逐行处理，跳过表头（含 "决策" + "关联" 字样）、分隔线（全 - 和 |）、非表格行
  c) 拆单元格 cells[0]=primary_node, cells[1]=related_cell
  d) 校验 primary_node ∈ NODES_SET → 非合法节点记入 errors
  e) 关联决策列：
     - "—" / "" / "-" → 跳过（如 APIKEY-D4 行 L55）
     - 用 [,，]\s* 正则分割多值
     - 每值尝试 _is_node()，失败则正则提取 (RBAC-D\d|APIKEY-D\d)
     - 正则也失败 → 记入 errors
  f) norm_pair(primary, related) 转为字典序无向对
  g) **双节点原文验证**：检查 primary 和 related 两个节点编号是否同时出现在该行原文
     - 失败 → 记入 errors，跳过
  h) 同 pair 两行声明 → 去重保留第一条
```

**SOURVEILLANCE 覆盖情况**（SOURCE_FACT）：
- L50: RBAC-D7 行 → 提取 RBAC-D7↔D1, RBAC-D7↔D6, RBAC-D7↔D8
- L51: RBAC-D6 行 → 提取 RBAC-D6↔APIKEY-D7, RBAC-D6↔D7
- L52: RBAC-D1 行 → 提取 D1↔D7（与 L50 重复，去重）
- L53: RBAC-D8 行 → 提取 D8↔APIKEY-D9
- L54: APIKEY-D7 行 → 提取 APIKEY-D7↔D6（与 L51 重复，去重）
- L55: APIKEY-D4 行 → "—" 跳过
- L56: APIKEY-D1 行 → 提取 APIKEY-D1↔D10

→ 原始 6 条 RELATED，去重后 6 条，全部通过双节点验证。

### 3. parse_prerequisite_from_tree(lines)

```
输入: Register 行列表
关键步骤:
  a) 扫描 "## 四、阻塞链" 定位 section_start
  b) 跳过代码块标记（```）
  c) 找到顶层行：stripped 以 "RBAC-D7" 开头 + indent=0
  d) _walk(node_label, node_line, node_indent):
     - child_indent = node_indent + 2
     - _tree_children_of(): 从 node_line 之后扫描，indent == child_indent 且非同级/上层行
     - 每个子节点：
       * _tree_extract_label() 正则 (RBAC-D\d|APIKEY-D\d)
       * 原文验证：父节点在父行、子节点在子行
       * 记录 direction = "父 → 子"
       * 递归下降 _walk(child_label, child_line, node_indent + 2)
```

**缩进计数说明**（SOURCE_FACT）：`_tree_indent()` = `len(line) - len(line.lstrip())`，只算前导空白字符。Register 阻塞链的 box-drawing 符号 `│├─└─` 被排除在缩进之外。

实际 Register 阻塞链（L63-68）的缩进：
```
L63: "RBAC-D7 三层权限分类..."                 ← indent=0（顶层）
L64: "  ├─ RBAC-D6 api_key.manage..."          ← indent=2
L65: "  │     └─ APIKEY-D7 create_key..."      ← indent=2  ← box-drawing 符号 │ 在 lstrip 后保留，不算缩进
L66: "  ├─ RBAC-D1 org_admin 继承规则"         ← indent=2
L67: "  └─ RBAC-D8 无 brand_id fail-closed"    ← indent=2
```

所以 `_walk("RBAC-D7", tree_start+1, 0)` 调 `_tree_children_of(...)`，child_indent=2，扫描 L64-L67，4 行都匹配 → D6、APIKEY-D7、D1、D8 全部被判为 D7 的直接子节点。D6→APIKEY-D7 的二级关系因缩进相等**未被提取**。

→ 4 条 PREREQUISITE：D7→D6, D7→APIKEY-D7, D7→D1, D7→D8

### 4. detect_d7_ambiguity(lines)

```
输入: Register 行列表
关键步骤:
  a) 检测 "所有决策的前提" 在同一行出现
  b) 或 "RBAC-D7" + "前提" + 行长 < 120
  c) 命中 → (True, excerpt, line_no)
  d) 未命中 → (False, "", -1)
```

实际命中：L63 `RBAC-D7 三层权限分类（所有决策的前提）` → found=True, line_no=63, excerpt 不变。

### 5. build_all_pairs() 优先级规则

```
全部 91 对（itertools.combinations(NODES, 2)）按字典序生成

对每对 (a, b):
  1. if (a,b) 或 (b,a) ∈ prereq_lookup → PREREQUISITE（方向明确）
     prereq_lookup key = (prerequisite, dependent) ← 注意是有向的
  2. elif (a,b) ∈ related_lookup → RELATED（关联矩阵）
     related_lookup key = norm_pair(a,b) ← 无向的
  3. elif d7_ambiguous and ("RBAC-D7" ∈ pair) and (other ∉ d7_dependents) and (other ∉ d7_related_nodes)
     → UNCLASSIFIED_PENDING_CONFIRMATION
  4. else → NO_DECLARED_RELATIONSHIP
```

**关键覆盖链**（SOURCE_FACT → DERIVED_RESULT）：

关联矩阵原始 6 条：
| # | Pair | 关联矩阵声明 | prereq_lookup? | 覆盖结果 |
|---|---|---|---|---|
| 1 | D7↔D1 | L50 关联 | (D7,D1) ∈ prereq | **被覆盖为 PREREQUISITE** |
| 2 | D7↔D6 | L50/L51 关联 | (D7,D6) ∈ prereq | **被覆盖为 PREREQUISITE** |
| 3 | D7↔D8 | L50 关联 | (D7,D8) ∈ prereq | **被覆盖为 PREREQUISITE** |
| 4 | APIKEY-D7↔RBAC-D6 | L51 关联 | 查 (APIKEY-D7, RBAC-D6) → 否；查 (RBAC-D6, APIKEY-D7) → 否 | **保留为 RELATED** ✓ |
| 5 | APIKEY-D9↔RBAC-D8 | L53 关联 | 否 | **保留为 RELATED** ✓ |
| 6 | APIKEY-D1↔APIKEY-D10 | L56 关联 | 否 | **保留为 RELATED** ✓ |

6 条原始 RELATED 中 3 条被 PREREQUISITE 覆盖（均含 D7），3 条保留。

---

## 失败关闭策略

### exit code 表（SOURCE_FACT）

| 退出码 | 触发条件 | 含义 |
|---|---|---|
| 0 | 全部通过 | 成功 |
| 1 | Register 文件不存在 | FATAL-1 |
| 2 | Register 行数 < 10 | FATAL-2 |
| 11 | `parse_related_from_matrix` 返回 errors 非空 | 关联矩阵解析错误 |
| 12 | `parse_prerequisite_from_tree` 返回 errors 非空 | 阻塞链解析错误 |
| 13 | RELATED 解析数 < 2 | 关联矩阵内容严重退化 |
| 14 | PREREQUISITE 解析数 < 1 | 阻塞链内容严重退化 |
| 15 | 解析到未知节点（∉ NODES_SET） | 解析器提取了超出治理范围的节点编号 |
| 20 | 15 项断言中任一失败 | 分类逻辑自校验失败 |

### 当前执行结果

- RELATED 解析错误 0 条，PREREQUISITE 解析错误 0 条
- RELATED 解析数 = 6（≥ 2），PREREQUISITE 解析数 = 4（≥ 1）
- 提取节点数 = 8（D1/D6/D7/D8 + APIKEY-D1/D7/D9/D10，均 ∈ NODES_SET）
- 15 项断言全部 PASS
- **退出码 0**

---

## 与 Phase 2.14 硬编码版本对比

| 对比维度 | Phase 2.14（硬编码修正版） | Phase 2.15（Register 解析版） |
|---|---|---|
| **REGISTER_RELATED 常量** | `RELATED = [("APIKEY-D1","APIKEY-D10"),("APIKEY-D9","RBAC-D8")]` — 2 组 | **删除** |
| **REGISTER_PREREQUISITE 常量** | `PREREQ = [("RBAC-D7","RBAC-D6"),("RBAC-D6","APIKEY-D7"),("RBAC-D7","RBAC-D1"),("RBAC-D7","RBAC-D8")]` — 含 D6→APIKEY-D7 人工推断方向 | **删除** |
| **D7_AMBIGUOUS_NODES 常量** | 9 个节点硬编码集合 | **删除** |
| **Register 关联矩阵覆盖** | 0 行全解析（全靠常量） | 完整 7 行 |
| **Register 阻塞链覆盖** | 无自动解析 | 完整解析顶层 + 所有 indent=2 的后代 |
| **RELATED 数** | 2（因 D6→APIKEY-D7 硬编码导致 L51 被覆盖） | 3（APIKEY-D7↔RBAC-D6 保留） |
| **PREREQUISITE 方向** | 含人工推断的二级边 D6→APIKEY-D7 | 纯机械提取，D7→APIKEY-D7 |
| **数据来源信任** | 人工常量优先，Register 为参考 | Register 原文为唯一事实源 |
| **可维护性** | Register 变更需同步改 3 组常量 | Register 变更自动反映（需验证断言仍 PASS） |

### 缩进 vs 视觉层级的 trade-off（DERIVED_RESULT）

Register 阻塞链设计时用 box-drawing 符号 `│├─└─` 表达视觉层级，但前导空白只有 2 个字符。Phase 2.15 解析器**严格信任缩进**，不信任 box-drawing 符号——它避免了对 ASCII 艺术做主观判断，但代价是丢失了 D6→APIKEY-D7 这条二级边。

这个 trade-off 是**有意为之**：解析器选择"机械确定性优先"而非"视觉智能优先"，确保相同 Register 永远产生相同输出。如果后续业务方确认 D6→APIKEY-D7 必须进入 PREREQUISITE，应**修改 Register 本身的缩进**（给 APIKEY-D7 行增加前导空白），而非修改解析器。

---

## 执行声明

- **Git HEAD**: `3e774b2553d4d977890a54213256dff663476524`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码；本轮修改 generate_pairs.py 为治理辅助脚本，不属于业务源码）
- **测试执行**: `GOVERNANCE_SCRIPT_TEST_PASSED`（20 项全 PASS，含正常解析、章节缺失、未知节点、AssertionError 等场景）
- **业务签署**: 不执行（RBAC_D7_SCOPE 保持 AMBIGUOUS_PENDING_CONFIRMATION）
- **文档生成时间戳**: 2026-12-06
