# Phase 2.15.2 — Final Report

**阶段名称**：Parser Structural Validation & Evidence Reconciliation  
**执行 HEAD**：`eaa8716a92976aab08dcda8882471692a2a84484`  
**目标分支**：master  
**完成时间**：2025-07-02  
**交付状态**：GOVERNANCE_CORRECTION_COMPLETED_PENDING_BUSINESS_CONFIRMATION

---

## 1. Git 基线与最终 HEAD

```
BASELINE_HEAD = eaa8716a92976aab08dcda8882471692a2a84484   (Phase 2.15.1 commit)
LOCAL_HEAD    = eaa8716a92976aab08dcda8882471692a2a84484   (执行前)
REMOTE_MASTER = eaa8716a92976aab08dcda8882471692a2a84484   (远程同步)
WORKTREE      = 2 files modified (generate_pairs.py, test_generate_pairs.py) + 13 new docs
COMMIT_STATUS = PENDING (待本轮完成后统一 commit)
PUSH_STATUS   = PENDING (待本轮完成后统一 push)
```

## 2. 实际修改文件清单

| # | 文件 | 类型 | 变更量 |
|---|---|---|---|
| 1 | `generate_pairs.py` | 治理脚本 | +945 / -465（重写） |
| 2 | `test_generate_pairs.py` | 治理测试 | 同上（33 条真实测试） |
| 3 | `STAGE_17_RBAC_P1_PHASE2_15_2_BASELINE_AUDIT.md` | 治理文档 | 新增 |
| 4 | `STAGE_17_RBAC_P1_PHASE2_15_2_PARSER_STRUCTURAL_VALIDATION_REPORT.md` | 治理文档 | 新增 |
| 5 | `STAGE_17_RBAC_P1_PHASE2_15_2_NODE_EXTRACTION_AUDIT.md` | 治理文档 | 新增 |
| 6 | `STAGE_17_RBAC_P1_PHASE2_15_2_PARSER_TEST_REPORT.md` | 治理文档 | 新增 |
| 7 | `STAGE_17_RBAC_P1_PHASE2_15_2_CANONICAL_PAIR_MATRIX.md` | 治理文档 | 新增 |
| 8 | `STAGE_17_RBAC_P1_PHASE2_15_2_RELATION_EVIDENCE_REGISTER.md` | 治理文档 | 新增 |
| 9 | `STAGE_17_RBAC_P1_PHASE2_15_2_RELATION_STATISTICS_REPORT.md` | 治理文档 | 新增 |
| 10 | `STAGE_17_RBAC_P1_PHASE2_15_2_D7_AUTHORITY_RECONCILIATION.md` | 治理文档 | 新增 |
| 11 | `STAGE_17_RBAC_P1_PHASE2_15_2_ORGANIZATION_ALL_SOURCE_FACT_AUDIT.md` | 治理文档 | 新增 |
| 12 | `STAGE_17_RBAC_P1_PHASE2_15_2_I2_FAIL_CLOSED_AUDIT.md` | 治理文档 | 新增 |
| 13 | `STAGE_17_RBAC_P1_PHASE2_15_2_CROSS_DOCUMENT_CONSISTENCY_AUDIT.md` | 治理文档 | 新增 |
| 14 | `STAGE_17_RBAC_P1_PHASE2_15_2_PHASE2151_ERRATA.md` | 治理文档 | 新增 |

## 3. 树形解析算法说明

Phase 2.15.2 引入精确列位置 + 结构验证解析器：

```
_analyze_tree_line(content):
    branch_col         = index of ├ or └ (or None for root)
    continuation_cols  = set of │ column indices
    depth              = len(continuation_cols) + 1 (root = 0)

父链栈：stack[depth-1] = 同深度前一个节点 → 直接父节点

验证项（14 条）：
  V1 单根节点 | V2 无重复节点 | V3 非根有父节点 | V4 子 continuation_cols 覆盖父 branch_col
  V5 子 branch_col > max continuation_cols | V6 ├/└ 后紧跟 ─ | V7 无循环 | V8 无非法跳跃
  V9 无断裂竖线 | V10 连接符位置合法 | V11 所有节点可归属 | V12 节点在 NODES_SET 内
  V13 无无法解析节点 | V14 部分解析 → exit 14
```

真实 Register §四 解析结果：5 节点 / 4 条 PREREQUISITE。关键：`RBAC-D6 → APIKEY-D7` 是直接父子（不是 `RBAC-D7 → APIKEY-D7`）。

## 4. 非法结构失败关闭验证

| 输入类型 | 构造 fixture | 结果 |
|---|---|---|
| 多根节点 | 两个 root candidate | exit 14 ✅ |
| 重复节点 | 同一编号出现两次 | exit 14 ✅ |
| 父节点缺失 | 深度跳跃无父 | exit 14 ✅ |
| 非法连接符 | ├ 后不是 ─ | exit 14 ✅ |
| 断裂竖线 | continuation_cols 不覆盖父 branch_col | exit 14 ✅ |

矩阵阻断：`PARSER_ERROR_COUNT > 0` → `MATRIX_GENERATION_STATUS=BLOCKED`。

## 5. 节点提取结果

```
权威节点：14
  RBAC (8): RBAC-D1 D2 D3 D4 D5 D6 D7 D8
  APIKEY (6): APIKEY-D1 D2 D4 D7 D9 D10
提取方式：动态 extract_nodes(lines) — Register L6 声明行 + §一/§二 决策表
声明≠决策表 → exit 21（节点阻断）
```

## 6. 91 对矩阵统计

```
PREREQUISITE                            4  有向（§四 树）
RELATED                                 2  双向（§三 关联矩阵）
JOINT_DECISION                          0
UNCLASSIFIED_PENDING_CONFIRMATION      10  RBAC-D7 的 10 个歧义对子
NO_DECLARED_RELATIONSHIP               75
─────────────────────────────────────────
合计                                    91 ✅
```

分组：
```
RBAC 内部     = C(8,2) = 28
APIKEY 内部   = C(6,2) = 15
RBAC × APIKEY = 8 × 6 = 48
合计          = 91 ✅ (Phase 2.15.1 错误 = 99 → 修正)
```

## 7. 关键关系证据

### PREREQUISITE（4 条，§四 阻塞链）
- L63→L64: `RBAC-D7 → RBAC-D6`
- L64→L65: `RBAC-D6 → APIKEY-D7`（直接父子，不是 D7→APIKEY-D7）
- L63→L66: `RBAC-D7 → RBAC-D1`
- L63→L67: `RBAC-D7 → RBAC-D8`

### RELATED（2 条，§三 关联矩阵）
- L56: `APIKEY-D1 ↔ APIKEY-D10`
- L53: `APIKEY-D9 ↔ RBAC-D8`

### UNCLASSIFIED（10 条，L63 "所有决策的前提" vs 树只展开 4 子节点）
D7 × {D2, D3, D4, D5, APIKEY-D1, D2, D4, D7, D9, D10}

## 8. 测试执行记录

```
COMMAND: python -m pytest -q test_generate_pairs.py
EXIT_CODE: 0
TESTS_COLLECTED: 33
TESTS_PASSED: 33
TESTS_FAILED: 0
TESTS_SKIPPED: 0
EXECUTION_TIME: ~0.10s

generate_pairs.py 运行：
COMMAND: python generate_pairs.py
EXIT_CODE: 0
ASSERTIONS: 19/19 ALL PASSED
```

测试覆盖：动态节点提取 + 树结构解析 + 非法结构失败关闭 + 91 对矩阵完整性 + 分类互斥 + 方向确定性 + D6→APIKEY-D7 正确父链。

## 9. organization_all 源码事实

**审计范围**（只读）：`api_keys.py`, `api_key_service.py`, `dependencies.py`, `resolver.py`, `resource_guard.py`

关键发现：
- ✅ 路由层校验 `api_key.manage` + `org_admin/super_admin` + org 归属
- ❌ Service 层不接收 creator 的 AuthContext → 无法校验创建者权限上限
- ❌ 不变量 $P_{\text{key\_effective}}(b) \subseteq P_{\text{creator\_grantable}}(b)$ 未强制
- ⚠️ `created_by` 字段存在 = 审计用途 ≠ 授权校验
- ✅ Key 生效时有 Key 权限码 ∩ 角色权限的交集机制（非创建者权限）

## 10. D7 权威边界

```
RBAC_D7_SCOPE         = AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION  = NOT_SIGNED
```

Register L63 "所有决策的前提" 与 §四 树只展开 4 子节点存在歧义。10 个歧义对子保持 UNCLASSIFIED，不自动归为 PREREQUISITE。

## 11. Phase 2.15.1 Errata

已记录 8 类错误（见 `PHASE2151_ERRATA.md`）：
1. 树形父子关系错误（D7→APIKEY-D7 vs D6→APIKEY-D7）
2. 解析器结构验证缺失
3. 节点集合硬编码
4. T22/T23 测试范围不一致
5. 矩阵分组统计错误（99 vs 91）
6. Git 四元组记录缺失
7. 文件清单不完整
8. 其他小问题（表头跳过、regex 覆盖等）

## 12. 跨文档一致性

```
CROSS_DOCUMENT_CONSISTENCY = PASS
```

13 份治理文档数值、方向、分类、来源、Git SHA、状态标记全部一致。

## 13. 未解决问题

| 问题 | 状态 | 后续 |
|---|---|---|
| D7 歧义 10 对子的最终分类 | 待业务方签署决策 | 业务决策会议 |
| I2 创建者权限校验缺失 | 不变量未强制 | 后续业务修复阶段 |
| organization_all 路由层门禁是否足够覆盖威胁模型 | 待业务方确认 | 威胁建模会议 |

## 14. 验收条件

| 条件 | 满足 |
|---|---|
| 树形结构真实解析 | ✅（精确列位置 + 14 条结构验证） |
| 非法树形失败关闭 | ✅（exit 14） |
| 节点集合动态提取 | ✅（extract_nodes + exit 21） |
| 节点增删可检测 | ✅（declared ≠ collected → exit 21） |
| 测试覆盖与报告一致 | ✅（33/33 真实执行） |
| 关系矩阵完整（91 对） | ✅ |
| 分类互斥 | ✅（PREREQ > RELATED > UNCLASSIFIED > NO_DECLARED） |
| 证据可追溯 | ✅（每条有 source_line） |
| 数学统计正确 | ✅（28+15+48=91） |
| Git 状态真实 | ✅（基线审计四元组） |
| 跨文档一致性通过 | ✅ |
| 未越权修改业务源码 | ✅（无 backend/ 变更） |

```
GOVERNANCE_CORRECTION_COMPLETED_PENDING_BUSINESS_CONFIRMATION
```

## 15. 固定治理状态

```
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
BUSINESS_TEST_EXECUTED=NO
GOVERNANCE_SCRIPT_TEST_EXECUTED=YES
GOVERNANCE_SCRIPT_TEST_PASSED=YES
```

---

**执行原则**：先修代码 → 再用真实测试证明代码 → 再生成矩阵 → 最后统一文档。不得先写报告反向修改代码。

本轮所有治理脚本/测试/文档基于 `generate_pairs.py` exit 0 + 33/33 tests passed 的真实结果生成。
