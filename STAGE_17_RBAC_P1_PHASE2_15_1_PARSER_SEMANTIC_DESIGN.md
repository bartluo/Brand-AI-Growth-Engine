# Stage 17 / RBAC P1 / Phase 2.15.1 — Parser Semantic Design

> **Phase 2.15 → 2.15.1 核心修正文档** — 采用 box-drawing 语义替代空白缩进推断，正确解析 Register §四 阻塞链的二级父子关系

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（Phase 2.15 推送点） |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |
| REMOTE_MASTER_HEAD | 未知（本轮不推） |

---

## 0. 执行摘要

Phase 2.15 解析器使用 `len(line) - len(line.lstrip())` 计算缩进层级，把 Register §四 阻塞链中的 `│     └─ APIKEY-D7`（L65）与 `├─ RBAC-D6`（L64）判为同级缩进，导致 **APIKEY-D7 被错误地当成 RBAC-D7 的直接子节点**（D7→APIKEY-D7），丢失了二级父子关系 **D6→APIKEY-D7**。

Phase 2.15.1 采用 **box-drawing 符号语义**：`level = line.count('│') + 1`（当行包含 `├─` 或 `└─` 时），正确恢复 L65 的二级层级，使 D6→APIKEY-D7 被识别为阻塞链的二级边。

同时修复了节点 ID 正则 `\d` → `\d+`，支持 `APIKEY-D10` 两位数编号。

**最终分类**（15 项断言全 PASS）：
- PREREQUISITE = **4**（含二级边 D6→APIKEY-D7，方向纠正）
- RELATED = **2**（APIKEY-D1↔APIKEY-D10, APIKEY-D9↔D8；§三 原始 6 条中 4 条被 PREREQUISITE 覆盖）
- UNCLASSIFIED = **10**（D7 歧义覆盖 10 对）
- NO_DECLARED = **75**
- TOTAL = **91**（C(14,2) = 91 数学自洽）

---

## 1. Phase 2.15 错误的根因分析（SOURCE_FACT）

### 1.1 错误缩进算法

```python
# Phase 2.15 parse_prerequisite_from_tree
def _tree_indent(line):
    return len(line) - len(line.lstrip())  # 只算前导空白
```

### 1.2 Register §四 阻塞链原文（L63-67）

```
L63: RBAC-D7 三层权限分类（所有决策的前提）
L64:   ├─ RBAC-D6 api_key.manage 作用域明确
L65:   │     └─ APIKEY-D7 create_key 创建者权限校验
L66:   ├─ RBAC-D1 org_admin 继承规则
L67:   └─ RBAC-D8 无 brand_id fail-closed
```

### 1.3 Phase 2.15 错误推导

| 行 | 原文 | `lstrip()` 后 | 空白计数 | Phase 2.15 判断 |
|---|---|---|---|---|
| L63 | `RBAC-D7 ...` | `RBAC-D7 ...` | 0 | level 0（根节点）✓ |
| L64 | `  ├─ RBAC-D6 ...` | `├─ RBAC-D6 ...` | 2 | level 1（D7 子节点）✓ |
| L65 | `  │     └─ APIKEY-D7 ...` | `│     └─ APIKEY-D7 ...` | 2 | **level 1（D7 子节点）✗** |
| L66 | `  ├─ RBAC-D1 ...` | `├─ RBAC-D1 ...` | 2 | level 1（D7 子节点）✓ |
| L67 | `  └─ RBAC-D8 ...` | `└─ RBAC-D8 ...` | 2 | level 1（D7 子节点）✓ |

**根因**：`lstrip()` 会移除前导空白字符，但 **不会移除 box-drawing 符号 `│`**。L65 的前导空白也是 2 个，所以 `_tree_indent()` 返回 2，与 L64 相同。解析器据此把 L65 判为 L64 的同级而非子级。

### 1.4 Phase 2.15 错误结果

```
D7 → D6    ✓（正确）
D7 → APIKEY-D7  ✗（应为 D6 → APIKEY-D7）
D7 → D1    ✓（正确）
D7 → D8    ✓（正确）
```

4 条 PREREQUISITE 中 1 条方向错误，丢失了二级父子关系 D6→APIKEY-D7。

---

## 2. Phase 2.15.1 修正方案（SOURCE_FACT）

### 2.1 Box-Drawing 语义层级算法

```python
# Phase 2.15.1 新算法
def _tree_level(line):
    """基于 box-drawing 符号计算树层级"""
    stripped = line.strip()
    # 无 ├─/└─ → 顶层节点（如 L63）
    if '├─' not in stripped and '└─' not in stripped:
        return 0
    # 有 ├─/└─ → 层级 = │ 的数量 + 1
    return line.count('│') + 1
```

### 2.2 修正后的层级推导

| 行 | 原文 | `│` 计数 | 有 ├─/└─? | Phase 2.15.1 level | 父节点 | 边 |
|---|---|---|---|---|---|---|
| L63 | `RBAC-D7 ...` | 0 | 否 | **0** | —（根） | — |
| L64 | `  ├─ RBAC-D6 ...` | 0 | 是 | **1** | level 0 → RBAC-D7 | D7→D6 |
| L65 | `  │     └─ APIKEY-D7 ...` | 1 | 是 | **2** | level 1 → RBAC-D6 | **D6→APIKEY-D7** ← 关键修正 |
| L66 | `  ├─ RBAC-D1 ...` | 0 | 是 | **1** | level 0 → RBAC-D7 | D7→D1 |
| L67 | `  └─ RBAC-D8 ...` | 0 | 是 | **1** | level 0 → RBAC-D7 | D7→D8 |

### 2.3 父子节点回溯算法

```python
def _find_parent(nodes_at_level, child_level):
    """在指定层级的节点列表中返回最后一个节点"""
    return nodes_at_level[child_level - 1][-1]
```

对于 L65（level 2），找 level 1 的最后节点：L64 的 RBAC-D6 → D6→APIKEY-D7 ✓。

---

## 3. 正则修复（SOURCE_FACT）

### 3.1 Phase 2.15 问题

```python
# Phase 2.15
_NODE_RE = re.compile(r'(RBAC-D\d|APIKEY-D\d)')  # \d 只匹配单个数字
```

无法匹配 `APIKEY-D10`（两位数）。

### 3.2 Phase 2.15.1 修复

```python
# Phase 2.15.1
_NODE_RE = re.compile(r'(RBAC-D\d+|APIKEY-D\d+)')  # \d+ 匹配一位或多位数字
```

---

## 4. 分类结果对比（SOURCE_FACT）

| 分类 | Phase 2.15（错误） | Phase 2.15.1（修正） | 变化说明 |
|---|---|---|---|
| **PREREQUISITE** | 4 条 | **4 条** | 数量不变，但 APIKEY-D7 的父节点从 D7 纠正为 D6 |
| ↳ D7→D6 | ✓ | ✓ | 不变 |
| ↳ D7→APIKEY-D7 | ✗ | ✗（已修正） | **方向纠正为 D6→APIKEY-D7** |
| ↳ D7→D1 | ✓ | ✓ | 不变 |
| ↳ D7→D8 | ✓ | ✓ | 不变 |
| **RELATED** | 3 条 | **2 条** | APIKEY-D7↔D6 被 PREREQUISITE（D6→APIKEY-D7）覆盖，从 RELATED 移除 |
| ↳ APIKEY-D1↔APIKEY-D10 | ✓ | ✓ | 不变 |
| ↳ APIKEY-D9↔D8 | ✓ | ✓ | 不变 |
| ↳ APIKEY-D7↔D6 | ✓ | ✗ | **被 PREREQUISITE 覆盖** |
| **UNCLASSIFIED** | 9 条 | **10 条** | APIKEY-D7 与 D7 的配对从 UNCLASSIFIED 加入（D7 泛化声明覆盖但阻塞链未直接声明 D7→APIKEY-D7） |
| **NO_DECLARED** | 75 | **75** | 不变 |
| **TOTAL** | 91 | **91** | C(14,2) 数学守恒 |

### 4.1 §三 关联矩阵去重覆盖链

§三 原始 RELATED（6 条）：

| # | Pair | 关联矩阵来源 | Phase 2.15.1 是否被 PREREQUISITE 覆盖 | 最终分类 |
|---|---|---|---|---|
| 1 | D7↔D1 | L50 | ✓（D7→D1） | **PREREQUISITE** |
| 2 | D7↔D6 | L50/L51 | ✓（D7→D6） | **PREREQUISITE** |
| 3 | D7↔D8 | L50 | ✓（D7→D8） | **PREREQUISITE** |
| 4 | APIKEY-D7↔RBAC-D6 | L51 | ✓（D6→APIKEY-D7，Phase 2.15 漏掉的二级边） | **PREREQUISITE** ← Phase 2.15 错误保留为 RELATED |
| 5 | APIKEY-D9↔RBAC-D8 | L53 | ✗ | **RELATED** |
| 6 | APIKEY-D1↔APIKEY-D10 | L56 | ✗ | **RELATED** |

---

## 5. 断言与确定性保证（SOURCE_FACT）

### 5.1 固定节点集合（唯一允许的硬编码）

```python
NODES = (
    "RBAC-D1", "RBAC-D2", "RBAC-D3", "RBAC-D4", "RBAC-D5",
    "RBAC-D6", "RBAC-D7", "RBAC-D8",
    "APIKEY-D1", "APIKEY-D2", "APIKEY-D4", "APIKEY-D7",
    "APIKEY-D9", "APIKEY-D10",
)
NODE_COUNT = 14
EXPECTED_PAIR_COUNT = 91
```

来自 Register L6 权威声明。废弃编号 APIKEY-D3/D5/D6/D8 已排除。

### 5.2 15 项脚本断言（Phase 2.15.1 全 PASS）

| # | 断言 | Phase 2.15.1 结果 |
|---|---|---|
| A1 | 节点数 = 14 | PASS |
| A2 | 预期对数 = C(14,2) = 91 | PASS |
| A3 | 实际对数 = 91 | PASS |
| A4 | 无重复 pair | PASS |
| A5 | 所有 pair 唯一 | PASS |
| A6 | PREREQUISITE 数量 = 4 | PASS |
| A7 | RELATED 数量 = 2 | PASS |
| A8 | PREREQUISITE 方向正确（D7→D6, D6→APIKEY-D7, D7→D1, D7→D8） | PASS |
| A9 | RELATED 双节点验证（L53, L56） | PASS |
| A10 | UNCLASSIFIED 数量 = 10 | PASS |
| A11 | 所有 UNCLASSIFIED 都含 D7 | PASS |
| A12 | NO_DECLARED = 91 - 4 - 2 - 10 = 75 | PASS |
| A13 | 字典序确定性 | PASS |
| A14 | 无未知节点 | PASS |
| A15 | D7 歧义未被擅自解决 | PASS |

---

## 6. 失败关闭策略

| Exit Code | 触发条件 | Phase 2.15.1 状态 |
|---|---|---|
| 0 | 全部通过 | 当前执行 exit 0 |
| 1 | Register 不存在 | — |
| 2 | Register < 10 行 | — |
| 11 | §三 关联矩阵解析错误 | — |
| 12 | §四 阻塞链解析错误（含 box-drawing 格式错误） | — |
| 13 | RELATED < 2 | — |
| 14 | PREREQUISITE < 1 | — |
| 15 | 解析到未知节点 | — |
| 20 | 断言失败 | — |

---

## 7. 分类优先级（严格互斥）

```
1. PREREQUISITE (方向明确)  — §四 阻塞链 box-drawing 语义
2. RELATED (关联矩阵)       — §三 Markdown 表格，未被 PREREQUISITE 覆盖的
3. UNCLASSIFIED (D7 歧义)   — 含 D7 但未被前两类覆盖的
4. NO_DECLARED              — 前三类均未命中
```

---

## 8. 固定治理状态（原样保留）

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

---

## 9. 执行声明

- **Git HEAD**: `cd4df0ddb36554c030a455c3a7cc10be9863f855`
- **源码变更**: `generate_pairs.py`（修复缩进算法 + 正则），`test_generate_pairs.py`（新增 box-drawing 测试）
- **backend/ 下变更**: **0**
- **测试执行**: `pytest test_generate_pairs.py -v` → 23 tests passed, 0 failed
- **Python 版本**: 3.12.7
- **文档生成时间戳**: 2026-12-06
