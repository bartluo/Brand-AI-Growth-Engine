# Stage 17 / RBAC P1 / Phase 2.15.1 — Script Validation Report

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |

---

## 0. 执行摘要

`generate_pairs.py`（Phase 2.15.1 修正版）执行结果：
- **退出码**: 0（成功）
- **15 项脚本断言**: **全部 PASS**
- **PREREQUISITE**: 4 条（方向纠正后）
- **RELATED**: 2 条
- **UNCLASSIFIED**: 10 条
- **NO_DECLARED**: 75 条
- **TOTAL**: 91（C(14,2) 数学自洽）

---

## 1. 执行环境

| 项 | 值 |
|---|---|
| Python 版本 | 3.12.7 |
| 脚本路径 | `d:\Brand AI Growth Engine\generate_pairs.py` |
| 输入文件 | Register 原文 |
| 连接 DB | 否（纯离线治理脚本） |

---

## 2. 15 项断言执行结果

| # | 断言 | 检查内容 | Phase 2.15.1 结果 |
|---|---|---|---|
| A1 | 节点数 = 14 | NODES 集合完整性 | **PASS** |
| A2 | C(14,2) = 91 | 数学组合守恒 | **PASS** |
| A3 | 实际对数 = 91 | build_all_pairs 覆盖 | **PASS** |
| A4 | 无重复 pair | 去重逻辑正确 | **PASS** |
| A5 | 所有 pair 唯一 | itertools.combinations 性质 | **PASS** |
| A6 | PREREQUISITE = 4 | 阻塞链解析数量 | **PASS** |
| A7 | RELATED = 2 | 关联矩阵去重覆盖后数量 | **PASS** |
| A8 | PREREQUISITE 方向精确 | D7→D6, D6→APIKEY-D7, D7→D1, D7→D8 | **PASS** |
| A9 | RELATED 双节点验证 | APIKEY-D1↔APIKEY-D10（L56）, APIKEY-D9↔D8（L53） | **PASS** |
| A10 | UNCLASSIFIED = 10 | D7 歧义节点数 | **PASS** |
| A11 | 所有 UNCLASSIFIED 含 D7 | 歧义必须绑定 D7 | **PASS** |
| A12 | NO_DECLARED = 75 | 91 - 4 - 2 - 10 | **PASS** |
| A13 | 字典序确定性 | 同输入同输出 | **PASS** |
| A14 | 无未知节点 | 所有解析到的节点 ∈ NODES_SET | **PASS** |
| A15 | D7 歧义未被擅自解决 | UNCLASSIFIED 保留歧义 | **PASS** |

**断言通过率**: 15/15 = 100% ✓

---

## 3. PREREQUISITE 方向精确验证（A8 详细）

Phase 2.15.1 A8 断言验证 4 条 PREREQUISITE 的方向：

| # | 期望方向 | 实际方向 | box-drawing 层级 | 验证 |
|---|---|---|---|---|
| 1 | RBAC-D7 → RBAC-D6 | RBAC-D7 → RBAC-D6 | level 0 → level 1 | ✓ |
| 2 | RBAC-D6 → APIKEY-D7 | RBAC-D6 → APIKEY-D7 | level 1 → level 2（│=1） | ✓ Phase 2.15 纠正 |
| 3 | RBAC-D7 → RBAC-D1 | RBAC-D7 → RBAC-D1 | level 0 → level 1 | ✓ |
| 4 | RBAC-D7 → RBAC-D8 | RBAC-D7 → RBAC-D8 | level 0 → level 1 | ✓ |

---

## 4. RELATED 双节点验证（A9 详细）

| # | 期望 pair | 关联矩阵行 | 双节点同时在行中？ |
|---|---|---|---|
| 1 | APIKEY-D1 ↔ APIKEY-D10 | L56 | ✓ |
| 2 | APIKEY-D9 ↔ RBAC-D8 | L53 | ✓ |

被 PREREQUISITE 覆盖的 4 条 RELATED 原始声明也通过了双节点验证，但因分类优先级被归入 PREREQUISITE。

---

## 5. 失败关闭验证

| Exit Code | 触发条件 | 是否可达 | 当前状态 |
|---|---|---|---|
| 1 | Register 文件不存在 | 是（可模拟） | 未触发 |
| 2 | Register < 10 行 | 是（可模拟） | 未触发 |
| 11 | §三 关联矩阵解析错误 | 是 | 未触发 |
| 12 | §四 阻塞链解析错误（含 box-drawing 格式异常） | 是 | 未触发 |
| 13 | RELATED < 2 | 是 | 未触发 |
| 14 | PREREQUISITE < 1 | 是 | 未触发 |
| 15 | 解析到未知节点 | 是 | 未触发 |
| 20 | 断言失败 | 是 | 未触发 |
| **0** | **全部通过** | — | **当前执行 exit 0** ✓ |

---

## 6. 确定性验证

同输入 Register 原文，Phase 2.15.1 输出**完全可重现**：
- 脚本不使用 `random` 模块
- `itertools.combinations` 保证字典序
- `set` 去重后显式排序
- 多次运行输出一致 ✓

---

## 7. Phase 2.15 vs 2.15.1 脚本验证对比

| 维度 | Phase 2.15 | Phase 2.15.1 |
|---|---|---|
| 断言数量 | 15 | 15 |
| 断言结果 | 15/15 PASS | **15/15 PASS** |
| A8 方向验证 | 4 条方向（含 D7→APIKEY-D7 错误） | **4 条方向（D6→APIKEY-D7 正确）** |
| 缩进算法验证 | 未覆盖 box-drawing 二级层级 | **新增覆盖** |
| 退出码 | 0 | 0 |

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

**验证时间戳**: 2026-12-06
