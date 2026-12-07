# Phase 2.15.5 — Regression & Data Integrity Report

**文件路径**：`STAGE_17_RBAC_P1_PHASE2_15_5_REGRESSION_DATA_INTEGRITY_REPORT.md`
**文档版本**：v1
**生成时间**：2026-12-07 12:3x +08:00
**Git 基线**：`7624cafc3897656832720ae9ff5eb46dc7c255bf`
**证据来源**：`python -m pytest` 与 `python generate_pairs.py` 本轮真实输出

---

## 1. §七 十五项检查

| # | 检查项 | 结果 |
|---|---|---|
| 1 | 动态节点提取成功 | ✅ 14 节点 |
| 2 | 声明与决策表双向一致 | ✅ 6 个差异字段全空，NODE_EXTRACTION_STATUS=VALID |
| 3 | 重复节点检测正常 | ✅ T61/T62/T66/T67/T70 回归 PASS |
| 4 | 14 个节点保持不变 | ✅ |
| 5 | C(14,2)=91 | ✅ |
| 6 | 91 对全部唯一 | ✅ DUPLICATE=0 / MISSING=0 |
| 7 | 分类互斥 | ✅ 4+2+0+10+75=91 |
| 8 | 4 条 PREREQUISITE | ✅ |
| 9 | 2 条 RELATED | ✅ |
| 10 | 10 条 UNCLASSIFIED | ✅ 均含 RBAC-D7 |
| 11 | 75 条 NO_DECLARED | ✅ |
| 12 | D7 歧义保持 | ✅ RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION |
| 13 | 无未授权关系 | ✅ ILLEGAL_PAIR=0 |
| 14 | 错误输入不产生部分矩阵 | ✅ T96-T99 relations==[] + exit 12 |
| 15 | 新增空白拒绝测试失败关闭 | ✅ T96/T97/T98/T99 |

## 2. 与 Phase 2.15.4 canonical matrix 对比

| 指标 | Phase 2.15.4 | Phase 2.15.5 | 变化 |
|---|---:|---:|---|
| 节点 | 14 | 14 | 无 |
| 唯一对 | 91 | 91 | 无 |
| PREREQUISITE | 4 | 4 | 无 |
| RELATED | 2 | 2 | 无 |
| UNCLASSIFIED | 10 | 10 | 无 |
| NO_DECLARED | 75 | 75 | 无 |
| RBAC 内部 | 28 | 28 | 无 |
| APIKEY 内部 | 15 | 15 | 无 |
| 跨组 | 48 | 48 | 无 |
| 树节点 | 5 | 5 | 无 |
| 树 PREREQUISITE | 4 | 4 | 无 |

**结论：91 对中无任何一对关系分类发生变化。**

## 3. 方向与证据不变量

| 不变量 | 结果 |
|---|---|
| A19 `RBAC-D6 → APIKEY-D7` 直接父子 | ✅ |
| A20 `RBAC-D7 → APIKEY-D7` 绝不出现 | ✅ |
| A21 APIKEY-D7 ancestor_path=[RBAC-D7, RBAC-D6] | ✅ |
| A12 证据行号 ≤ 85 | ✅ |
| A14 UNCLASSIFIED 均含 D7 | ✅ |

## 4. 失败关闭有效性

| 输入 | 结果 |
|---|---|
| `RBAC-D1\troot` | errors 非空 → relations=[] → exit 12 |
| `RBAC-D1\u3000root` | 同上 |
| `└─ RBAC-D4\tleaf` | 同上 |
| `└─ RBAC-D4\u00a0leaf` | 同上 |

无部分矩阵、无降级为 warning。

```
REGRESSION_DATA_INTEGRITY = PASS（无数据漂移）
```
