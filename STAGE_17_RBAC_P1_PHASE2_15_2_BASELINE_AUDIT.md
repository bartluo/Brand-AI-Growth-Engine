# Phase 2.15.2 — Git 基线审计

**审计时间**：2025-07-02（本地）  
**审计 HEAD**：eaa8716a92976aab08dcda8882471692a2a84484  
**目标分支**：master

## Git 四元组

| 指标 | 值 |
|---|---|
| BASELINE_HEAD | `eaa8716a92976aab08dcda8882471692a2a84484` |
| LOCAL_HEAD | `eaa8716a92976aab08dcda8882471692a2a84484` |
| REMOTE_MASTER_HEAD | `eaa8716a92976aab08dcda8882471692a2a84484` |
| AUDIT_HEAD | `eaa8716a92976aab08dcda8882471692a2a84484` |

LOCAL_HEAD == REMOTE_MASTER_HEAD → 无中间提交，本地与远程完全同步。

## WORKTREE_STATUS（执行 generate_pairs.py / 测试前）

| 文件 | 状态 | 变更量 |
|---|---|---|
| `generate_pairs.py` | M（未 staged） | +945 / -465（+763 行净增） |
| `test_generate_pairs.py` | M（未 staged） | 同上 |

**仅此 2 个文件被修改**；`backend/`、`alembic/`、`migrations/`、业务测试均无任何变更。

## 禁止命令检查

- `git reset` / `git checkout` / `git clean` / `git stash` — **均未执行**
- `git commit` / `git push` — **尚未执行**（Phase 2.15.2 工作完成后一次性提交）

## 最近提交历史

```
eaa8716 fix(rbac-p1-phase2-15-1): semantic correction of Register tree parser + audit reconciliation
cd4df0d docs: RBAC P1 Phase 2.15 — Register parser reconstruction
3e774b2 docs: RBAC P1 Phase 2.14 — evidence-based 91-pair matrix correction
```

## 禁止事项合规性

| 禁止项 | 状态 | 证据 |
|---|---|---|
| 修改 backend/ 业务源码 | ✅ 未违反 | `git status` 仅显示 2 个治理脚本变更 |
| 修改业务测试 | ✅ 未违反 | 无 `backend/tests/` 变更 |
| 修改 DB / Migration | ✅ 未违反 | 无 `alembic/` 变更 |
| 改变 RBAC 业务规则 | ✅ 未违反 | 脚本只读 Register |
| 自行确定 D7 业务含义 | ✅ 未违反 | 保留 D7 歧义检测 |
| 宣称 organization_all 已授权 | ✅ 未违反 | ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN |
| 宣称 I2 fail-closed | ✅ 未违反 | I2_FAIL_CLOSED_STATUS=NOT_ENFORCED |

---

## Phase 2.15.2 工作区变更文件清单（工作完成后）

| # | 文件 | 操作 | 说明 |
|---|---|---|---|
| 1 | `generate_pairs.py` | 修改（未 staged → 将 commit） | Phase 2.15.2 树解析器 + 动态节点提取 + 19 断言 |
| 2 | `test_generate_pairs.py` | 修改（未 staged → 将 commit） | 33 个真实测试，删除永真断言 |
| 3 | `STAGE_17_RBAC_P1_PHASE2_15_2_BASELINE_AUDIT.md` | 新增 | 本文件 |
| 4 | `STAGE_17_RBAC_P1_PHASE2_15_2_PARSER_STRUCTURAL_VALIDATION_REPORT.md` | 新增 | 树解析器验证 |
| 5 | `STAGE_17_RBAC_P1_PHASE2_15_2_NODE_EXTRACTION_AUDIT.md` | 新增 | 节点动态提取 |
| 6 | `STAGE_17_RBAC_P1_PHASE2_15_2_PARSER_TEST_REPORT.md` | 新增 | 测试执行记录 |
| 7 | `STAGE_17_RBAC_P1_PHASE2_15_2_CANONICAL_PAIR_MATRIX.md` | 新增 | 91 对矩阵 |
| 8 | `STAGE_17_RBAC_P1_PHASE2_15_2_RELATION_EVIDENCE_REGISTER.md` | 新增 | 关系证据 |
| 9 | `STAGE_17_RBAC_P1_PHASE2_15_2_RELATION_STATISTICS_REPORT.md` | 新增 | 统计报告 |
| 10 | `STAGE_17_RBAC_P1_PHASE2_15_2_D7_AUTHORITY_RECONCILIATION.md` | 新增 | D7 边界 |
| 11 | `STAGE_17_RBAC_P1_PHASE2_15_2_ORGANIZATION_ALL_SOURCE_FACT_AUDIT.md` | 新增 | organization_all 源码 |
| 12 | `STAGE_17_RBAC_P1_PHASE2_15_2_I2_FAIL_CLOSED_AUDIT.md` | 新增 | I2 fail-closed |
| 13 | `STAGE_17_RBAC_P1_PHASE2_15_2_CROSS_DOCUMENT_CONSISTENCY_AUDIT.md` | 新增 | 跨文档一致性 |
| 14 | `STAGE_17_RBAC_P1_PHASE2_15_2_PHASE2151_ERRATA.md` | 新增 | Phase 2.15.1 Errata |
| 15 | `STAGE_17_RBAC_P1_PHASE2_15_2_FINAL_REPORT.md` | 新增 | 最终报告 |
