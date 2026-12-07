# Phase 2.15.4 — Baseline Audit

**文档版本**：v2（2026-12-07，Phase 2.15.5 校正字段语义）
**文档日期**：2026-12-07
**审计性质**：只读基线核对（执行前），未执行 commit / push / 分支切换 / reset

---

## 1. Git 审计字段（实测，Phase 2.15.5 语义校正）

| 字段 | 实测值 | 含义 |
|---|---|---|
| HISTORICAL_PHASE2_15_3_BASELINE_SHA | `614a843007e2d4466aca0e59fcd2edfee1e80d34` | 上一轮独立审查使用的历史比较基线 |
| PHASE2_15_4_EXECUTION_BASELINE_SHA | `f7ea77dc070ee6a41d4811a31a611a5af7647ce5` | 本阶段（2.15.4）授权执行基线 |
| PHASE2_15_4_AUTHORIZED_BASELINE_SHA | `f7ea77dc070ee6a41d4811a31a611a5af7647ce5` | 同左（显式别名，避免语义合并） |
| CURRENT_EXECUTION_HEAD_SHA | `f7ea77dc070ee6a41d4811a31a611a5af7647ce5` | 执行期间实际观察到的 HEAD |
| LOCAL_HEAD_SHA | `f7ea77dc070ee6a41d4811a31a611a5af7647ce5` | 本地 HEAD（真实 `git rev-parse HEAD`） |
| REMOTE_HEAD_SHA | `f7ea77dc070ee6a41d4811a31a611a5af7647ce5` | 真实查询到的 origin/master |
| WORKTREE_STATUS（执行前） | clean | `git status --short` 空 |
| INDEX_STATUS（执行前） | clean | `git diff --cached --stat` 空 |
| UNCOMMITTED_CHANGES（执行前） | 0 | — |
| REMOTE_SYNC_STATUS | IN_SYNC | HEAD == origin/master |
| BASELINE_VERIFICATION_RESULT | PASS | HEAD 等于授权基线 |
| TIMESTAMP | 2026-12-07 12:0x +08:00（Asia/Shanghai） | — |

### 1.1 字段语义校正说明（Phase 2.15.5）

- 原 v1 使用 `AUDIT_BASELINE_SHA` / `EXECUTION_HEAD_SHA` 两个字段，把"历史审查基线"与"本阶段执行基线"混在一个名字里，易被误读为同一 SHA。v2 拆分为上表六个独立字段。
- Phase 2.15.4 执行结束时未提交；其后经用户明确授权，才产生提交 `7624cafc3897656832720ae9ff5eb46dc7c255bf`（本阶段 2.15.5 的授权基线）。该提交**不属于** Phase 2.15.4 执行过程，不得把 `7624caf` 回填为 2.15.4 的执行 HEAD。
- 因此本文件第 3 节"COMMIT_STATUS=NOT_COMMITTED"是**执行时点事实**，与后续授权提交不矛盾。

## 2. 实测命令与输出摘要

```
git branch --show-current        → master
git rev-parse HEAD               → f7ea77dc070ee6a41d4811a31a611a5af7647ce5
git rev-parse origin/master      → f7ea77dc070ee6a41d4811a31a611a5af7647ce5
git log -5 --oneline --decorate
  f7ea77d (HEAD -> master, origin/master) fix(stage17): enforce dynamic node integrity and strict tree parser failures
  614a843 fix(rbac-p1-phase2-15-2): parser structural validation + dynamic node extraction + 33-test governance suite + 13 docs
  eaa8716 fix(rbac-p1-phase2-15-1): semantic correction of Register tree parser + audit reconciliation
  cd4df0d docs: RBAC P1 Phase 2.15 — Register parser reconstruction ...
  3e774b2 docs: RBAC P1 Phase 2.14 — evidence-based 91-pair matrix correction ...
git diff --stat                  → （空）
git diff --cached --stat         → （空）
```

基线判定：HEAD 等于规格给定 `EXECUTION_HEAD_SHA`，无未解释本地修改，允许开始执行。

## 3. 执行后工作区（真实状态，非"已推送"冒充）

| 项 | 值 |
|---|---|
| 修改文件 | `generate_pairs.py`（+176 / -49）、`test_generate_pairs.py`（+287 / -0） |
| 新增文档 | 16 份 `STAGE_17_RBAC_P1_PHASE2_15_4_*.md`（含本文档） |
| backend/ 改动 | 0 |
| Register 改动 | 0 |
| COMMIT_STATUS | NOT_COMMITTED |
| PUSH_STATUS | NOT_PUSHED |
| LOCAL_HEAD_SHA（结束时） | 仍为 `f7ea77dc070ee6a41d4811a31a611a5af7647ce5`（未产生新提交） |
| REMOTE_SYNC_STATUS（结束时） | 本地工作区有未提交改动，远端未变 |

## 4. 终值 SHA256

| 文件 | SHA256 |
|---|---|
| generate_pairs.py | `2B251D59E1FF9AE7D464B1CF85D21EA623127D2FD6AC9528DD5B092AC2523227` |
| test_generate_pairs.py | `F3DDB4A27B383BF5BED5EFC32FBBB831FFF59D7064A40E583796465722336C2B` |
| STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md（未改） | `C64D2ABC30CFB0844507097058D29917087F8B7AE1EC9189A5A7358D0F95E375` |

## 5. 授权边界遵守

| 约束 | 状态 |
|---|---|
| 只改 `generate_pairs.py` / `test_generate_pairs.py` / 新增治理文档 | ✅ |
| 未改 backend/、数据库、路由、中间件、前端、生产配置 | ✅ |
| 未修改权威 Register 正文 | ✅ |
| 未 commit / push / reset / clean / 切分支 | ✅ |
| 未进入 Phase 2.16 | ✅ |

```
BASELINE_AUDIT = PASS
```
