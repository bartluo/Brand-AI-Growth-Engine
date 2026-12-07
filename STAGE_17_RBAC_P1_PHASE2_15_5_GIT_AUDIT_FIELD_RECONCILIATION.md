# Phase 2.15.5 — Git Audit Field Reconciliation

**文件路径**：`STAGE_17_RBAC_P1_PHASE2_15_5_GIT_AUDIT_FIELD_RECONCILIATION.md`
**文档版本**：v1
**生成时间**：2026-12-07 12:3x +08:00
**Git 基线**：`7624cafc3897656832720ae9ff5eb46dc7c255bf`
**被修正文件**：`STAGE_17_RBAC_P1_PHASE2_15_4_BASELINE_AUDIT.md`（v1→v2）
**证据来源**：真实 `git rev-parse` / `git status` / `git log`

---

## 1. 问题

Phase 2.15.4 基线审计使用 `AUDIT_BASELINE_SHA` 与 `EXECUTION_HEAD_SHA` 两个字段，混合了三种语义：
1. 历史审查基线（2.15.3 的 `614a843`）；
2. 本阶段授权基线（2.15.4 执行时的 `f7ea77d`）；
3. 后续授权提交（`7624caf`，由用户在 2.15.4 结束后另行授权提交）。

若只写两个字段，容易被误读为"2.15.4 执行 HEAD 就是 7624caf"或"远程 HEAD 等于本地 HEAD"。

## 2. 统一字段标准

| 字段 | 定义 |
|---|---|
| HISTORICAL_PHASE2_15_3_BASELINE_SHA | 历史比较基线 |
| PHASE2_15_4_EXECUTION_BASELINE_SHA | 上一阶段授权基线 |
| PHASE2_15_5_AUTHORIZED_BASELINE_SHA | 本阶段授权基线 |
| CURRENT_EXECUTION_HEAD_SHA | 执行时实际 HEAD |
| LOCAL_HEAD_SHA | `git rev-parse HEAD` |
| REMOTE_HEAD_SHA | `git rev-parse origin/master` |
| WORKTREE_STATUS / INDEX_STATUS / UNCOMMITTED_CHANGES / REMOTE_SYNC_STATUS | 工作区/暂存区/同步状态 |

规则：
1. 不同语义的 SHA 不得合并为同一字段；
2. 不得把远程 HEAD 推断为本地 HEAD；
3. 无法取得真实值时写 `NOT_VERIFIED`，不得猜测。

## 3. 各阶段实际值

| 阶段 | 字段 | 值 |
|---|---|---|
| 2.15.3 | HISTORICAL_PHASE2_15_3_BASELINE_SHA | `614a843007e2d4466aca0e59fcd2edfee1e80d34` |
| 2.15.4 | PHASE2_15_4_EXECUTION_BASELINE_SHA | `f7ea77dc070ee6a41d4811a31a611a5af7647ce5` |
| 2.15.4 结束后授权提交 | （记录为提交） | `7624cafc3897656832720ae9ff5eb46dc7c255bf` |
| 2.15.5 | PHASE2_15_5_AUTHORIZED_BASELINE_SHA | `7624cafc3897656832720ae9ff5eb46dc7c255bf` |
| 2.15.5 | CURRENT_EXECUTION_HEAD_SHA | `7624cafc3897656832720ae9ff5eb46dc7c255bf` |
| 2.15.5 | LOCAL_HEAD_SHA | `7624cafc3897656832720ae9ff5eb46dc7c255bf` |
| 2.15.5 | REMOTE_HEAD_SHA | `7624cafc3897656832720ae9ff5eb46dc7c255bf` |

## 4. 修正落点

`STAGE_17_RBAC_P1_PHASE2_15_4_BASELINE_AUDIT.md` v2：
- §1 表格改为六字段 + 四状态字段 + BASELINE_VERIFICATION_RESULT；
- §1.1 说明"2.15.4 执行时未提交"与"后续授权提交 7624caf"的区别，明确不得把 7624caf 回填为 2.15.4 执行 HEAD；
- 保留原 §2 命令输出与 §3 工作区事实。

## 5. 一致性验证

| 检查 | 结果 |
|---|---|
| 2.15.5 三个 SHA 独立记录 | ✅ |
| LOCAL 与 REMOTE 分开记录 | ✅ |
| 无 NOT_VERIFIED 伪造为已验证 | ✅（本轮全部真实可查） |
| 2.15.4 历史字段不被篡改语义 | ✅（保留 v1 事实，仅校正字段命名并加说明） |

```
GIT_AUDIT_FIELD_RECONCILIATION = PASS
```
