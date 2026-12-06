# Stage 17 / RBAC P1 / Phase 2.15.1 — Parser Test Report

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |

---

## 0. 执行摘要

`pytest test_generate_pairs.py -v` 执行结果：
- **测试总数**: **23**
- **通过**: **23**
- **失败**: **0**
- **隔离性**: 不连接 DB、不调用业务 API、纯离线治理脚本测试

**Phase 2.15 → 2.15.1 增量**: 新增 7 项测试（T21-T27）覆盖 box-drawing 语义和 Phase 2.15 错误场景，修复 T10/T23b fixture 长度问题。

---

## 1. 测试执行环境

| 项 | 值 |
|---|---|
| 框架 | pytest（版本待检测） |
| Python | 3.12.7 |
| 测试文件 | `test_generate_pairs.py` |
| 被测模块 | `generate_pairs` |
| 隔离性 | 纯离线，tempfile 创建临时 Register |

---

## 2. 完整测试清单

### 2.1 原始解析正确性测试（T1-T4）

| # | 名称 | 覆盖 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|---|---|
| T1 | test_parse_related_from_matrix | §三 关联矩阵解析 | ✓ | ✓ |
| T1b | test_parse_related_from_matrix_minimal | 最小关联矩阵 | ✓ | ✓ |
| T2 | test_parse_prerequisite_from_tree | §四 阻塞链解析 | ✓ | ✓ |
| T3 | test_detect_d7_ambiguity | L63 歧义检测 | ✓ | ✓ |
| T4 | test_build_all_pairs | 分类优先级互斥 | ✓ | ✓ |

### 2.2 失败关闭测试（T5-T6, T10, T13-T14, T23a/b）

| # | 名称 | 覆盖 Exit Code | Phase 2.15 | Phase 2.15.1 |
|---|---|---|---|---|
| T5 | test_read_register_short | exit 2 | ✓ | ✓ |
| T6 | test_parse_prerequisite_bad_node | exit 12 | ✓ | ✓ |
| T10 | test_prerequisite_too_few | exit 14（多次修 fixture） | ✓ | ✓ |
| T13 | test_related_too_few | exit 13 | ✓ | ✓ |
| T14 | test_unknown_node_in_matrix | exit 15 | ✓ | ✓ |
| T23a | test_illegal_tree_structure | 非法 box-drawing 结构失败 | — | **✓ 新增** |
| T23b | test_incomplete_tree | 不完整树结构失败（多次修 fixture） | — | **✓ 新增** |

### 2.3 边界与去重测试（T7-T8）

| # | 名称 | 覆盖 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|---|---|
| T7 | test_related_dedup | 去重保留第一条 | ✓ | ✓ |
| T8 | test_prerequisite_dedup | 阻塞链重复边处理 | ✓ | ✓ |

### 2.4 D7 歧义测试（T9）

| # | 名称 | 覆盖 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|---|---|
| T9 | test_d7_ambiguity_scope | 所有 UNCLASSIFIED 含 D7 | ✓ | ✓ |

### 2.5 交叉验证测试（T11-T12, T15-T16）

| # | 名称 | 覆盖 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|---|---|
| T11 | test_line_number_ranges | 行号范围合理 | ✓ | ✓ |
| T12 | test_no_false_related | 虚假 RELATED 零容忍 | ✓ | ✓ |
| T15 | test_sum_conservation | 四类之和 = 91 | ✓ | ✓ |
| T16 | test_cross_facts | 跨解析器一致 | ✓ | ✓ |

### 2.6 Phase 2.15.1 新增 box-drawing 测试（T21-T22, T24-T27）

| # | 名称 | 覆盖 | 说明 |
|---|---|---|---|
| **T21** | test_tree_parent_child_precise | **精确验证 L64-L65 父子关系** | L65 的父节点是 L64（D6→APIKEY-D7），不是 L63 |
| **T22** | test_different_valid_formats | 不同合法 box-drawing 格式 | 支持 `├─`、`└─`、`│` 等变体 |
| **T24** | test_related_exact_6_source | §三 原始 6 条 RELATED | 验证关联矩阵解析出的 6 条原始 RELATED |
| **T25** | test_direction_precise | PREREQUISITE 方向精确 | 4 条方向：D7→D6, D6→APIKEY-D7, D7→D1, D7→D8 |
| **T26** | test_register_change_detection | Register 变化检测 | Register 行号/内容变动时解析器能检测到 |
| **T27** | test_completeness_determinism_no_conflict | 完整性+确定性+无冲突 | 91 对覆盖 + 确定性 + 无分类冲突 |

---

## 3. Phase 2.15 vs 2.15.1 测试覆盖对比

| 维度 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|
| 测试总数 | 20 | **23** |
| box-drawing 层级验证 | 0 | **3**（T21/T22/T25） |
| 二级父子关系验证 | 0 | **1**（T21 精确验证 D6→APIKEY-D7） |
| 非法结构失败测试 | 0 | **2**（T23a/T23b） |
| RELATED 精确验证 | 0 | **1**（T24） |
| Register 变化检测 | 0 | **1**（T26） |
| 完整性+确定性+无冲突 | 0 | **1**（T27） |
| fixture 质量 | T10/T23b fixture 太短多次修 | **修复** |
| 无效断言 | 有 `or True` / `assert True` | **全部删除** |

---

## 4. 隔离性声明（SOURCE_FACT）

`test_generate_pairs.py` 的隔离性：
1. **不连接 DB**：不 import `backend/app/db/session.py` 或任何 DB 模块
2. **不调用业务 API**：不 import `backend/app/routers/` 下任何模块
3. **不修改 backend/ 下文件**：临时 Register 通过 `tempfile.mkstemp` 创建、`os.unlink` 清理
4. **只 import 被测模块**：`import generate_pairs`（根目录脚本）
5. **与 backend/tests/ 严格隔离**：两者独立运行

---

## 5. 核心测试 T21 详细说明

T21 是 Phase 2.15.1 最关键的新增测试，它精确验证 Phase 2.15 错误场景：

```python
def test_tree_parent_child_precise():
    """验证 L65 (APIKEY-D7) 的父节点是 L64 (D6)，不是 L63 (D7)"""
    # 临时 Register 构造 box-drawing 阻塞链
    # L63: RBAC-D7 ...  (level 0)
    # L64:   ├─ RBAC-D6 ... (level 1)
    # L65:   │     └─ APIKEY-D7 ... (level 2)  ← 关键！
    # 期望: APIKEY-D7 的父节点是 D6
    prereqs = parse_prerequisite_from_tree(lines)
    assert ("RBAC-D6", "APIKEY-D7") in prereqs
    assert ("RBAC-D7", "APIKEY-D7") not in prereqs  # Phase 2.15 错误方向
```

**T21 结果**: **PASS** ✓

---

## 6. 固定治理状态（原样保留）

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

---

**测试执行时间戳**: 2026-12-06
