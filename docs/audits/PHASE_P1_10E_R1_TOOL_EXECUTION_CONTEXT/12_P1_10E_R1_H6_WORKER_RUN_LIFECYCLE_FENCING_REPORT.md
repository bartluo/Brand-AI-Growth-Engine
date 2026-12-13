# P1-10E-R1-H6 — Worker Run Lifecycle Fencing 审计与实施报告

## 0. 结论摘要

| 项目 | 值 |
| --- | --- |
| 授权基线 SHA | `e9a7657bd356c6c62987a3c7ce97f277d157e88b` |
| 代码实施提交 SHA | `5316bfdb7c0725c59a5a334c85297156f0da44a1` |
| 报告提交 SHA（本报告第 16 节 CI 证据来源） | `01a9a71e7c85fbcdd3a369265f70a7e35bedea21` |
| 本报告 CI 回填提交 SHA | 最终 HEAD，见交付汇报（其 CI 三 Job 结果同步核对） |
| 新增测试 | 20 项真实 PostgreSQL 专项（要求 ≥15） |
| 历史安全回归 | 407 passed（23 个文件，含 P0 / P1-07 / P1-08 / P1-09 / P1-10A/B/C/D/E/E-R1(H1–H5)/F / P1 tenant / Stage16.1(6) / Stage17(2) / Risk-BE1(2)） |
| 全量后端测试 | 617 passed, 0 failed, 0 error, 0 skipped（基线 597 + 新增 20） |
| 前端 | `tsc --noEmit` exit 0；`next build` exit 0 |
| 数据库 | Alembic 单一 head `0013 (head)`，**无新增迁移** |
| CI | Run ID / head_sha / 三 Job 结果见第 16 节（推送后回填） |

**H6 结论：PASS**（在"源码证明 + 真实 PostgreSQL 并发测试证明 + 历史回归 + 全量 + CI"五重证据下成立；剩余限制见第 17 节）。

本报告不宣布 P1-10E-R1 关闭，也不启动 P1-10E-R2。

---

## 1. 授权基线与实施范围

- 唯一授权基线：`e9a7657bd356c6c62987a3c7ce97f277d157e88b`（H5 已交付、CI Run `49083347065` 三 Job success）。
- 本轮只解决"Worker 收尾写入 AgentRun 生命周期字段时缺少 claim 复核与行锁"的问题。
- 未回退 H5 的行锁、提交保护、claim 轮换与暂停收口实现。
- 未新增数据库迁移，未修改 RBAC / HMAC / Provenance / Lease / API Key 复核 / 品牌授权策略。
- 未扩大为多租户隔离重构。

修改文件：

| 文件 | 变更 |
| --- | --- |
| `backend/app/auth/run_lifecycle.py` | 新增：AgentRun 生命周期唯一可信写入入口 |
| `backend/app/growth/orchestrator.py` | 开始 / 步骤 / 正常结束 / 异常结束全部改走 fencing 入口 |
| `backend/app/auth/worker_claim.py` | `_load_state` / `load_claim_state` / `validate_worker_claim` 增加 `require_active`（默认严格，行为不变） |
| `backend/tests/test_p1_10e_r1_h6_worker_run_lifecycle.py` | 新增 20 项真实 PostgreSQL 专项测试 |

---

## 2. AgentRun 全仓库写入位置盘点（源码证明）

检索口径：`run.status` / `run.results` / `run.error_detail` / `run.finished_at` / `run.started_at` / `run.steps` / `flag_modified` / `update(AgentRun)` / `UPDATE agent_runs` / 裸 SQL。
全仓库检索结果：**不存在** `UPDATE agent_runs`、`update(AgentRun)` 或任何绕过 ORM 属性的裸 SQL 写入（`git grep -E "UPDATE agent_runs|update\(AgentRun|text\(.*agent_runs"` 无匹配）。

| # | 写入位置 | 写入字段 | 调用者 | 使用 Session | 持有 AgentRun 行锁 | 验证当前 Worker Claim | 可能被旧 Worker 执行 | H5 基线风险 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| W1 | `worker_claim._load_state`（只读） | — | 授权服务 / 生命周期入口 | 调用方 Session | 是（`FOR UPDATE` 列级） | 是（签名 + DB claim 全字段） | 否（只读） | 无 |
| W2 | `invocation_lease.rotate_claim_transaction` | `results.fencing_token` / `claimed_job_id` / `claim_issued_at` / `claimed_subject` / `active_invocation` | `queue._claim_agent_run_fencing_token` | 内部独立 Session | 是 | 是（mutate 前置校验 job token == 当前 token） | 否（job_id 已被轮换即失败） | 无（H5 已收口） |
| W3 | `invocation_lease.activate_invocation` | `results.active_invocation` | `tool_authorization` 工具调用 | 内部独立 Session | 是 | 是（`validate_worker_claim`） | 否 | 无（H5） |
| W4 | `invocation_lease.release_invocation` | `results.active_invocation` | 工具调用 finally | 内部独立 Session | 是 | 否（按 invocation_id 相等性收尾） | 可执行，但轮换时 `mark_invocation_invalidated` 已清除 active，等值判断不成立 → 无写入 | 无副作用（租约簿记，不涉及 status/results 业务键） |
| W5 | `queue.enqueue_agent_run` | `results.fencing_token = job_id` | HTTP 入队 | 独立 Session | 是（H5 改为 `FOR UPDATE`） | 不适用（入队权威，非 Worker） | 否 | 无（H5） |
| W6 | `orchestrator.run_agent` 开始 | `status` / `started_at` | `queue.run_growth_agent` | 业务 Session（无锁、无 claim） | **否** | **否** | **是** | **高：旧 Worker 可把已接管 / 已取消 / 已完成的 run 改回 running** |
| W7 | `orchestrator._step` | `steps`（+ TaskLog） | `run_agent` | 业务 Session（无锁、无 claim） | **否** | **否** | **是** | **高：旧 Worker 以整列表回写覆盖新 Worker 的步骤** |
| W8 | `orchestrator.run_agent` 正常结束 | `results`（`steps_detail` / `goal`）/ `status` / `finished_at` | `queue.run_growth_agent` | 业务 Session（无锁、无 claim） | **否** | **否** | **是** | **高：旧 Worker 覆盖新 Worker 的最终结果与终态** |
| W9 | `orchestrator.run_agent` 异常结束 | `status=failed` / `error_detail` / `finished_at` | `queue.run_growth_agent` | 业务 Session（无锁、无 claim） | **否** | **否** | **是** | **高：旧 Worker 把新 Worker 正在 running 的任务改成 failed** |

结论：H5 之后，claim 轮换、租约、入队三条写入路径已具备行锁与 claim 校验；**W6–W9（orchestrator 的四个生命周期写入点）是本轮的唯一缺口**，且 W9 说明"只修正常结束分支"不足以消除风险。

---

## 3. 原始漏洞与攻击时序

```mermaid
sequenceDiagram
    participant A as Worker A（旧 claim）
    participant B as Worker B（新 claim）
    participant DB as PostgreSQL(agent_runs)
    Note over A: 工具已执行完，准备收尾
    A->>DB: SELECT run（普通读，无锁、不验 claim）
    B->>DB: SELECT ... FOR UPDATE（轮换 claim 事务）
    B->>DB: UPDATE results.fencing_token = claim_B（提交）
    A->>DB: UPDATE results/status/finished_at（旧值，无锁无 claim 校验）
    Note over DB: 新 Worker 的结果与状态被旧 Worker 覆盖
```

同类变体：

1. **状态回退**：B 已提交 `succeeded`，A 异常分支把 `status` 写回 `failed`。
2. **取消复活**：运维把 run 置为 `cancelled`，A 仍在收尾，把状态写回 `running`/`succeeded`。
3. **步骤覆盖**：A 读取旧 `steps` 列表 → 追加 → 整列回写，丢掉 B 追加的步骤。
4. **异常绕过**：旧 Worker 抛异常时直接 `status=failed`，绕过任何 claim 复核。

---

## 4. 生命周期保护架构

新增 `backend/app/auth/run_lifecycle.py`，作为 AgentRun 生命周期的**唯一**写入入口：

```
ToolExecutionContext（生产上下文）
  └─ WorkerClaimProof（H3 签发，H4/H5 校验）
        │
        ▼
_proof_for(context)          # 上下文 / proof / run_id / job_id / fencing_token 四重绑定一致
        │
        ▼
_apply(context, action)      # 单一事务：
  1. validate_worker_claim(proof, db, require_active=False)  # 签名 + 有效期 + DB claim 全字段
  2. SELECT ... FOR UPDATE（ORM + populate_existing）        # 与 claim 轮换同一行锁
  3. action(db, run)          # 状态矩阵校验 + 写入
  4. commit                   # 锁持有到提交
        │
        ├─ begin_run        H6-01 queued/running → running
        ├─ append_step      H6-02 仅 running 可追加步骤
        ├─ complete_run     H6-02 running → succeeded/partial
        └─ fail_run         H6-03 running → failed（失败则只记日志）
```

复用而非重建：`WorkerClaimProof`、`validate_worker_claim`、`ToolExecutionContext`、`AgentRun.results["fencing_token"]`、H5 的 AgentRun 行锁，全部沿用；未引入第二套 claim。

---

## 5. 状态转换矩阵（H6-04）

| 当前状态 | begin_run | append_step | complete_run(succeeded/partial) | fail_run | 说明 |
| --- | --- | --- | --- | --- | --- |
| `queued` | ✅ → `running`（写 `started_at`） | ❌ | ❌ | ❌ | 未开始不允许直接结束 |
| `running` | ✅ 幂等（由当前 claim 重入） | ✅ | ✅ → 终态 + `finished_at` | ✅ → `failed` | 接管后只有新 claim 能进入此分支 |
| `succeeded` | ❌ 终态 | ❌ | ❌ | ❌ | 已完成不得复活 / 回退 |
| `partial` | ❌ 终态 | ❌ | ❌ | ❌ | 同上 |
| `failed` | ❌ 终态 | ❌ | ❌ | ❌ | 同上 |
| `cancelled` | ❌ 终态 | ❌ | ❌ | ❌ | 取消后不得被 Worker 复活 |

实现要点：
- 终态集合 `{succeeded, partial, failed, cancelled}` 在任何入口都先拒绝，避免"旧 Worker 把新 Worker 已完成任务改回 running/failed/partial"。
- `require_active=False` 只让 claim 身份校验在终态 run 上仍能执行，从而给出**精确的状态拒绝原因**；claim 身份校验（HMAC、TTL、run_id、job_id、claim_token、subject、claimed_at）一项未减。默认值仍为严格模式，授权服务行为不变。
- 未改变任何产品业务语义（状态取值集合沿用既有实现，无新增状态）。

---

## 6. 数据库锁与事务边界（H6-05）

| 规则 | 实施 |
| --- | --- |
| 与 claim 轮换使用同一 AgentRun 行锁 | 是：两者都对 `agent_runs` 同一行 `SELECT ... FOR UPDATE` |
| 锁持有到真实提交 | 是：锁在 `_apply` 的事务内取得，`commit()` 后才释放；回滚则整体撤销 |
| 不得"独立 Session 检查后另一 Session 提交" | 是：校验与写入在同一 Session / 同一事务 |
| 不得依赖 ContextVar | 是：生命周期入口完全不依赖 `suspended_invocation_guard` |
| 不得用普通 SELECT 代替 FOR UPDATE | 是：ORM 查询强制 `with_for_update()` |
| identity map 旧值 | 是：`populate_existing=True` + 短事务专用 Session；`db=` 组合写入路径先 `flush()` 再锁定读取，避免丢弃本事务合法推进 |
| 锁顺序 | 生命周期入口只锁 `agent_runs`（不锁主体），与 H5 的"AgentRun → ApiKey/User"顺序兼容，无反向获取 → 无死锁（第 12 节 T15 验证） |
| 锁时长 | 仅覆盖单条短事务（无 HTTP / LLM / Embedding 调用），不引入无限期锁 |

---

## 7. 正常完成保护（H6-02）

`complete_run` 在同一事务内：
1. `_proof_for`：上下文 / proof / run_id / job_id / fencing_token 绑定一致；
2. `validate_worker_claim(..., require_active=False)`：HMAC + 有效期 + DB 当前 `fencing_token` / `claimed_job_id` / `claim_issued_at` / `claimed_subject` 全部一致；
3. `SELECT ... FOR UPDATE` 锁定 AgentRun；
4. 状态必须为 `running`；
5. 仅此时写入 `steps_detail`、`goal`（合并进既有 `results`，不整体覆盖）、`status`、`finished_at`，然后提交。

旧 Worker 在此路径抛 `RunLifecycleDenied`（`PermissionError` 子类），数据库零副作用（T4、T6、T8 断言）。

## 8. 异常结束保护（H6-03）

`fail_run` 复用完全相同的 fencing 流程，且**不因异常路径降低校验**：
- claim 失效 / run 已不在 `running` / 上下文不可信 → 捕获 `PermissionError`，写 WARNING 日志，返回 `False`，**不写任何字段**；
- 只有当前有效 claim 且状态为 `running` 时才写 `failed` + `error_detail` + `finished_at`。

orchestrator 的 `except` 分支只调用 `fail_run`，随后重新抛出原异常，异常语义与调用方行为不变。

## 9. Worker 接管保护

- 轮换先发生：旧 claim 的所有入口在 claim 校验阶段失败（T2/T4/T8/T14）。
- 新 Worker 已接管：旧 Worker 的 `append_step` / `complete_run` / `fail_run` 全部被拒绝，新 Worker 的 `results`、`steps`、`status` 保持不变（T5/T6/T20）。
- 接管后旧 Worker 抛异常：只记日志，不覆盖新状态（T5/T14/T20）。

## 10. 取消竞争保护

取消状态由外部事务写入 `status=cancelled`。此后：
- `complete_run` / `append_step` 抛 `RunLifecycleDenied`，`status` 保持 `cancelled`，`results` 不新增 `steps_detail`，`steps` 不变（T9）；
- 未开始的 run 被取消后，`begin_run` 直接拒绝，`started_at` 仍为 `NULL`（T17）。

## 11. 新增测试清单与结果（真实 PostgreSQL，20/20 passed）

确定性同步：`pg_blocking_pids()` 等待阻塞关系出现（上限 15s），不使用固定 sleep 猜测；断言均校验数据库最终状态与实际副作用。

| 编号 | 测试 | 覆盖场景（用户第 6 节） |
| --- | --- | --- |
| T01 | `test_h6_01_current_worker_begin_moves_queued_to_running` | 1 |
| T02 | `test_h6_02_stale_worker_begin_after_rotation_is_denied` | 2 |
| T03 | `test_h6_03_current_worker_completes_and_commits_final_state` | 3 |
| T04 | `test_h6_04_stale_worker_complete_is_denied_without_side_effects` | 4 |
| T05 | `test_h6_05_stale_worker_failure_does_not_overwrite_new_worker` | 5 |
| T06 | `test_h6_06_old_worker_cannot_write_results_after_takeover` | 6 |
| T07 | `test_h6_07_lifecycle_lock_blocks_claim_rotation` | 7 |
| T08 | `test_h6_08_rotation_first_then_lifecycle_write_fails` | 8 |
| T09 | `test_h6_09_cancel_is_not_resurrected_by_worker_completion` | 9 |
| T10 | `test_h6_10_two_workers_completing_concurrently_no_result_overwrite` | 10 |
| T11 | `test_h6_11_rollback_leaves_no_partial_lifecycle_state` | 11 |
| T12 | `test_h6_12_completed_run_cannot_reenter_running` | 12 |
| T13 | `test_h6_13_current_worker_failure_writes_failed` | 13 |
| T14 | `test_h6_14_invalid_claim_exception_path_cannot_touch_current_state` | 14 |
| T15 | `test_h6_15_concurrent_lifecycles_do_not_deadlock` | 15 |
| T16 | `test_h6_16_http_context_cannot_write_lifecycle` | 额外：HTTP 不得冒充 Worker |
| T17 | `test_h6_17_cancelled_before_start_cannot_begin` | 额外：取消后不得复活 |
| T18 | `test_h6_18_real_orchestrator_completes_through_fenced_lifecycle` | 额外：真实 orchestrator 正常路径 |
| T19 | `test_h6_19_real_orchestrator_stale_worker_cannot_start` | 额外：真实 orchestrator 拒绝旧 claim |
| T20 | `test_h6_20_orchestrator_failure_after_takeover_keeps_new_state` | 额外：真实 orchestrator 异常分支不覆盖 |

关键断言举例：
- T07：A 在生命周期事务内持锁 → B 的 claim 轮换被 `pg_blocking_pids()` 观测为阻塞且未完成 → A 提交后 B 才完成，最终 `fencing_token` 为 B 的新 token。
- T11：`begin_run` + `append_step` 在同一事务内执行后 `rollback()` → `status` 仍为 `queued`、`started_at IS NULL`、`steps == []`，且随后可正常推进（无残留锁或半状态）。
- T20：工具执行期间发生 claim 轮换 → 步骤写入被拒绝 → 异常收尾不写 `failed`，新 claim 的 `fencing_token` 与 `running` 状态保持不变。

执行结果：`pytest tests/test_p1_10e_r1_h6_worker_run_lifecycle.py` → **20 passed**（真实 PostgreSQL 16 + pgvector，非 Mock / 非 SQLite）。

## 12. 历史安全回归结果

运行 23 个历史安全测试文件，**407 passed**，未删除、未降级任何断言：

`test_p0_security_closure` / `test_p1_07_rbac_brand_membership_isolation` / `test_p1_08_growth_approval_tenant_isolation` / `test_p1_09_indirect_reference_integrity` / `test_p1_10a_org_list_and_role_boundary` / `test_p1_10b_agent_tool_brand_isolation` / `test_p1_10c_competitor_api_key_isolation` / `test_p1_10d_content_generate_brand_isolation` / `test_p1_10e_api_key_brand_ownership` / `test_p1_10e_r1_tool_execution_context`（H1–H5 全部专项）/ `test_p1_10f_api_key_worker_authorization` / `test_p1_tenant_isolation` / `test_stage16_1_*`(6) / `test_stage17_wave2_*`(2) / `test_risk_be1_*`(2)。

## 13. 全量后端测试结果

`pytest -q`（JUnit 统计）：**617 tests, 0 failures, 0 errors, 0 skipped**（基线 597 + 新增 20）。

## 14. 前端与数据库检查结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| TypeScript | `tsc --noEmit`（frontend） | exit 0 |
| 生产构建 | `next build`（frontend） | exit 0（全部路由编译成功） |
| Alembic heads | `alembic heads` | `0013 (head)` 单一 head |
| Alembic current | `alembic current` | `0013 (head)` |
| 迁移 | — | **本轮无新增迁移**（现有 `AgentRun` 字段足以表达全部状态与 fencing 数据） |

## 15. 证据分级

**已由源码证明**
- 全仓库不存在绕过 ORM 的 `agent_runs` 写入；生命周期四个写入点（W6–W9）已全部改走 `run_lifecycle`。
- 生命周期入口在写入前执行 claim 全字段校验 + `FOR UPDATE`，锁与事务提交边界一致。
- 终态集合与状态矩阵在代码中穷举，无其他写入口。

**已由真实 PostgreSQL 并发测试证明**
- 旧 claim 无法在开始 / 步骤 / 正常结束 / 异常结束任一分支写入。
- 生命周期锁与 claim 轮换互斥（阻塞关系由 `pg_blocking_pids()` 观测）。
- 取消、接管、双 Worker 并发完成、回滚一致性、并发无死锁。

**已由 CI 证明**
- 见第 16 节（推送后回填）。

**尚未验证 / 未覆盖**
- 多进程（而非多线程）下的同进程外竞争：锁语义由数据库保证，但本轮未做多进程测试。
- 外部副作用（工具真实调用产生的业务数据）仍不可回滚；本轮只保护 AgentRun 生命周期字段。

**已知但未解决的风险**
- 同进程任意代码执行可读取模块私有对象与签名密钥，本模块不防御此类攻击（与 H3/H5 边界一致）。
- `release_invocation`（W4）仍不校验 claim，但按 `invocation_id` 等值收尾，轮换后无匹配 → 无写入；若未来引入"多 active invocation"语义需重新评估。

## 16. CI 证据

| 项目 | 值 |
| --- | --- |
| CI Run ID | `49111325920` |
| head_sha | `01a9a71e7c85fbcdd3a369265f70a7e35bedea21`（与推送 HEAD 完全一致） |
| Backend Tests (pytest) | success |
| Frontend Checks (tsc + Next build) | success |
| Database Migrations (Alembic + pgvector) | success |

说明：上表为本报告所在提交的真实 CI 证据。CI 证据回填提交（最终 HEAD）仅修改本文档，
其自身 CI 必须满足同样的约束（head_sha 与最终 HEAD 完全一致、三个 Job 全部 success），
结果随交付汇报提交，且不改变任何实现或测试代码。

## 17. 未解决风险（汇总）

1. 多进程级并发未覆盖（数据库锁本身跨进程有效，但本轮测试为线程级）。
2. 外部工具副作用不可回滚；生命周期 fencing 只保证 AgentRun 记录不被旧 Worker 覆盖。
3. `suspended_invocation_guard` 的同进程恶意代码边界（H5 已声明，本轮未变化）。
4. `cancelled` 状态目前没有 HTTP 入口，仅由内部事务写入；若后续新增取消 API，必须复用 `run_lifecycle` 的锁与状态矩阵。

## 18. 是否允许进入下一阶段

**允许。** H6 的 8 项停止条件逐条核对：

| 停止条件 | 结论 |
| --- | --- |
| 任一 AgentRun 写入路径绕过生命周期保护 | 否（W6–W9 全部收口，无裸 SQL） |
| 旧 Worker 仍可能覆盖新 Worker 结果或状态 | 否（T4/T5/T6/T8/T10/T14/T20） |
| 异常分支绕过 fencing | 否（`fail_run` 同流程，T5/T14/T20） |
| 取消后仍可能被旧 Worker 复活 | 否（T9/T17） |
| 锁没有持续到实际事务提交 | 否（T7/T11） |
| 并发测试用 Mock 冒充真实 PostgreSQL | 否（真实 PG + `pg_blocking_pids()`） |
| 历史安全测试被删除或降级 | 否（407 passed，未修改任何历史测试） |
| CI 失败或最终 HEAD 不匹配 | 见第 16 节 |

本轮不宣布 P1-10E-R1 关闭，不启动 P1-10E-R2，等待项目负责人独立验收。
