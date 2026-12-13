# PHASE P1-10E-R1-H4 工具授权到执行原子性报告

## 0. 范围与授权基线

- 项目：Brand AI Growth Engine
- 远程仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 唯一授权基线：`a2487556f497ed1bd3c37856a29905c63adb72f0`
- 本轮范围：P1-10E-R1-H4（Tool Authorization-to-Execution TOCTOU 并发窗口治理）
- 未启动：P1-10E-R2 或其他安全阶段
- 状态：本轮源码修复、专项并发测试、历史回归、本地前端/迁移检查已完成；CI 验证结果见第 13 节。

本报告不宣布 P1-10E-R1 整体关闭，仅交付 H4 子阶段证据。

---

## 1. H4-01 完整执行链审计结论

### 1.1 审计入口

已读取并追踪以下最新 HEAD 源码，不只依赖 H3 报告描述：

- `backend/app/growth/tools.py`
- `backend/app/auth/tool_authorization.py`
- `backend/app/auth/worker_claim.py`
- `backend/app/auth/tool_context.py`
- `backend/app/worker/queue.py`
- `backend/app/growth/orchestrator.py`
- `backend/app/growth/executor.py`
- 补充：`backend/app/models/growth.py`、`backend/alembic/versions/0006_m10_growth_agent.py`

### 1.2 实际执行时序

```mermaid
sequenceDiagram
    participant ARQ as ARQ Worker
    participant Q as queue.py
    participant Ctx as tool_context.py
    participant Exec as executor/orchestrator
    participant Tools as tools.call_tool
    participant Auth as tool_authorization.py
    participant Claim as worker_claim.py
    participant DB as PostgreSQL
    participant Impl as IMPL/service

    ARQ->>Q: run_growth_agent(entity_id, job_id, signed params)
    Q->>DB: SELECT AgentRun FOR UPDATE
    Q->>Q: rotate fencing_token -> claim_token
    Q->>DB: commit（行锁释放）
    Q->>Ctx: context_for_worker(sealed claim)
    ARQ->>Exec: run_agent(run_id, context)
    Exec->>Tools: call_tool(name, payload, execution_context)

    Tools->>Auth: authorize_tool(...)
    Auth->>Auth: RBAC / approval / brand / resource checks
    Auth->>Claim: _check_run_binding -> validate_worker_claim(proof, db)
    Claim->>DB: SELECT AgentRun FOR UPDATE
    Claim-->>Auth: claim state
    Auth-->>Tools: authorization decision
    Note over Auth,DB: authorize_session 关闭，行锁释放

    Tools->>Impl: IMPL[name](payload, execution_context)
    Impl->>DB: 独立 Session / service 写入
    Impl->>Impl: HTTP / LLM / Embedding 外部调用
    Tools-->>Exec: result
    Exec->>DB: orchestrator 提交 step/run 状态
```

### 1.3 授权 Session 与锁生命周期

| 阶段 | 代码位置 | 事务/锁行为 | 生命周期 |
|---|---|---|---|
| Worker 领取 | `queue._claim_agent_run_fencing_token()` | `SELECT AgentRun ... FOR UPDATE`，写入新 claim_token，`commit()` | 短事务，领取后释放 |
| Claim 签发 | `worker_claim.seal_worker_claim()` | 重新查库校验 claim 状态 | 不跨工具执行 |
| 授权检查 | `tool_authorization._check_run_binding()` | `validate_worker_claim(proof, db=db)` 内 `FOR UPDATE` | `authorize_tool()` 自己的 Session 关闭即释放 |
| IMPL 执行 | `tools.IMPL[name]` | 各 service 打开独立 Session；可能 HTTP/LLM/Embedding | 原架构无行锁覆盖 |
| step 提交 | `orchestrator._step()` | 独立事务写 run/task/log | 无授权 claim 行锁 |

### 1.4 TOCTOU 真实触发条件

原始风险窗口存在于“授权 Session 关闭”到“IMPL 副作用提交”之间：

1. Worker A 的 `authorize_tool()` 通过 claim 校验，`FOR UPDATE` 锁随 Session 关闭释放。
2. Worker B 通过新的领取路径替换同一 `AgentRun.results.fencing_token`，生成新 claim。
3. Worker A 的旧上下文仍持有旧 `claim_token`/`fencing_token`，但已通过授权，可继续进入 IMPL。
4. 旧 IMPL 若打开独立 Session 写业务数据或调用外部 API，旧 claim 已失效但写入仍可能发生。

H3 的 `test_h3_21_old_worker_denied_after_new_claim` 只覆盖“新 claim 生效后的下一次授权”，不能覆盖已通过授权的旧调用。本次修复覆盖真实 `call_tool()` 调用链。

### 1.5 其他审计发现

- `orchestrator.py` / `executor.py` 的工具执行统一经 `call_tool()`，未发现绕开授权门直接调用 IMPL 的执行入口。
- 工具执行过程中可通过 `call_tool()` 递归/嵌套调用；新设计通过 ContextVar 保留同一顶层 invocation，禁止切换身份。
- 新 claim 会修改同一 `AgentRun.results` 的 fencing token、claim 元数据，因此必须在轮换时作废旧 invocation。
- 取消、重试、超时、异常与进程崩溃均可能影响 invocation 生命周期；本轮通过租约状态、TTL 回收、 bounded history 与 commit guard 统一处理。

---

## 2. H4-02 方案比较

| 方案 | 核心思路 | 优点 | 关键问题 | 结论 |
|---|---|---|---|---|
| A：持锁执行 | 将 claim 验证与完整 IMPL 放进同一事务和 `FOR UPDATE` 生命周期 | 概念上消除窗口 | IMPL 会打开独立 Session；存在 HTTP/LLM/Embedding 长耗时操作；递归调用可能死锁；长事务影响连接池、锁等待和超时恢复 | 拒绝 |
| B：执行租约 | 每次 `call_tool()` 创建短期 Invocation Lease，绑定 run/claim/job/invocation/tool/主体/时间/状态 | 短事务、明确生命周期、可处理重试/重放/崩溃残留 | 单纯 TTL 不是可靠互斥；必须与提交保护结合 | 采用，作为主方案 |
| C：DB fencing + 副作用提交保护 | 在受保护数据库提交前重新验证 fencing token；外部 API 靠幂等键或风险边界说明 | 能阻止旧 Worker 的数据库副作用；无需长锁 | 外部 HTTP/LLM/Embedding 一旦发出不可自动撤销；仅在 IMPL 开始时再查 token 不足以关闭窗口 | 采用，作为 B 的必要补充 |

负责人建议：采用 **B+C 混合最小方案**。不采用 A；不存在可在现有架构下安全实现且无需迁移的“纯持锁”方案。B+C 不新增数据库表、不新增迁移，不破坏现有工具生命周期。

---

## 3. H4-03 最小安全架构与源码修改

### 3.1 最终方案

- `call_tool()` 保留原有 `authorize_tool()` 前置授权。
- 授权通过后、IMPL 前，用短事务创建 Invocation Lease。
- Worker claim 轮换时，同一 `AgentRun.results` 内的 active invocation 被标记为 `invalidated / claim_rotated`。
- IMPL 执行期间不持有数据库行锁；但所有受保护数据库提交通过 SQLAlchemy `Session.before_commit` 重新执行租约、claim、主体和 run 状态校验。
- 旧 Worker 在 IMPL 前被拒绝，无法启动 IMPL；已进入 IMPL 的旧调用在 claim 轮换、API Key 撤销、claim 过期、run 取消后无法提交受保护数据库写入。
- 进程崩溃残留由 invocation TTL 回收，下一次合法 activation 将过期租约归档后创建新的 invocation。

### 3.2 实际修改文件

| 文件 | 修改内容 |
|---|---|
| `backend/app/auth/invocation_lease.py` | 新增 Invocation Lease、activation/checkpoint/release、全局提交保护 |
| `backend/app/growth/tools.py` | `call_tool()` 在授权后创建租约、进入 scope、checkpoint、调用 IMPL、释放租约；新增 keyword-only `invocation_id` |
| `backend/app/worker/queue.py` | claim 轮换事务中作废旧 active invocation；仅对可信轮换事务暂停提交保护 |
| `backend/app/auth/worker_claim.py` | 新增无锁 HMAC/TTL/当前状态校验 `assert_claim_current()`；`validate_worker_claim()` 行为保持不变 |
| `backend/app/auth/tool_authorization.py` | 将 `invocation_id` 加入 `_UNTRUSTED_PAYLOAD_KEYS`，禁止 payload 伪造调用 ID |
| `backend/tests/test_p1_10e_r1_tool_execution_context.py` | 新增 14 项真实调用链并发/生命周期测试 |

未修改：

- RBAC、权限码、品牌/资源授权、审批检查。
- Worker Claim HMAC、TTL、签发来源与 provenance。
- `validate_worker_claim()` 的行锁语义。
- `alembic/versions/` 下任何文件（无数据库迁移）。
- orchestrator/executor 的业务策略。

### 3.3 Invocation Lease 数据结构

复用 `AgentRun.results` JSONB，不新增表或列。核心结构：

```json
{
  "fencing_token": "current-claim-token",
  "active_invocation": {
    "invocation_id": "uuid",
    "run_id": "uuid",
    "claim_token": "job-id:claim-uuid",
    "job_id": "uuid",
    "tool_name": "website_audit",
    "actor_type": "api_key",
    "actor_id": "uuid",
    "auth_type": "api_key",
    "api_key_id": "uuid",
    "issued_at": "2026-...Z",
    "expires_at": "2026-...Z",
    "status": "running"
  },
  "invocation_history": [
    {
      "invocation_id": "uuid",
      "status": "invalidated",
      "reason": "claim_rotated",
      "finished_at": "2026-...Z"
    }
  ]
}
```

约束：

- `INVOCATION_TTL_SECONDS = 600`，与 Worker `job_timeout` 对齐。
- `invocation_history` 上限 32 条，状态包括 `completed`、`failed`、`expired`、`invalidated`。
- `invocation_id` 只允许通过 `call_tool(..., invocation_id=...)` 显式传入，不能来自 payload。
- 同一 `invocation_id` 出现在 history 中即拒绝重放。
- 新 Worker claim 允许启动新 invocation，但会先作废旧 active invocation。

### 3.4 事务与锁策略

| 操作 | 数据库行为 | 是否长锁 |
|---|---|---|
| `activate_invocation()` | 短 Session；`validate_worker_claim()` 使用 `FOR UPDATE`；校验 run/brand/principal/active/replay；写入 active lease 并 commit | 否 |
| `checkpoint_invocation()` | 无 `FOR UPDATE`；校验 claim HMAC/TTL、当前 DB claim、主体状态、run 状态、active lease ID/status/expiry/claim_token | 否 |
| `release_invocation()` | 短 `FOR UPDATE`；仅释放属于自己 `invocation_id` 的 active lease，写入终态 history | 否 |
| claim 轮换 | 短 `FOR UPDATE`；替换 fencing token 并作废旧 invocation；`suspended_invocation_guard()` 仅用于该可信事务本身 | 否 |
| `Session.before_commit` guard | 有 active invocation 时，对任意受保护 commit 执行 checkpoint | 否 |

无无限期数据库锁；IMPL 执行期间没有持有 AgentRun 行锁。

### 3.5 外部副作用边界

- **执行前阻止**：claim 失效、重放、并发冲突、run 结束、主体撤销等场景在 IMPL 启动前拒绝；测试验证无 HTTP/LLM/Embedding/队列调用、无业务写入。
- **执行中阻止**：claim 轮换、API Key 撤销、claim 过期、run 取消后，受保护数据库写入由 commit guard 拒绝。
- **无法撤销风险**：IMPL 已发出的 HTTP、LLM、Embedding 或第三方 API 调用不可由本地数据库事务撤销。本方案不宣称可保护此类外部副作用；若外部 API 支持幂等键应接入幂等设计，否则按不可撤销风险接受。

---

## 4. H4-04 新增并发与生命周期测试

测试文件：`backend/tests/test_p1_10e_r1_tool_execution_context.py`

所有测试均通过真实 `call_tool()`、真实数据库事务、真实 claim 轮换路径验证；不通过 mock `_check_run_binding()` 宣称安全。外部 HTTP/LLM/Embedding/队列使用既有 spy 仅用于副作用观测与同步。

| # | 测试名称 | 场景 | 结果 |
|---|---|---|---|
| 1 | `test_h4_01_authorize_then_claim_rotation_blocks_before_impl` | 授权后、IMPL 前新 claim 轮换，旧 Worker 被拒绝 | PASS |
| 2 | `test_h4_02_stale_claim_cannot_start_new_invocation` | 旧 claim 不能启动新 invocation | PASS |
| 3 | `test_h4_03_claim_rotation_during_invocation_blocks_db_commit` | invocation 中 claim 轮换后旧 DB 提交被拒绝 | PASS |
| 4 | `test_h4_04_api_key_revoked_during_invocation_blocks_db_commit` | invocation 中 API Key 撤销后受保护提交被拒绝 | PASS |
| 5 | `test_h4_05_expired_claim_blocks_db_commit` | claim 过期后旧 invocation 不得提交 | PASS |
| 6 | `test_h4_06_completed_invocation_releases_lease` | 正常完成后租约释放 | PASS |
| 7 | `test_h4_07_failed_invocation_releases_lease` | 异常后租约清理 | PASS |
| 8 | `test_h4_08_expired_lease_after_crash_is_reclaimed` | 崩溃残留过期租约可回收 | PASS |
| 9 | `test_h4_09_same_worker_concurrent_invocations_only_one_wins` | 同一 Worker 并发 invocation 只有一个成功 | PASS |
| 10 | `test_h4_10_two_worker_claim_race_same_invocation_id_only_current_wins` | 两个 Worker 争抢同一 invocation ID，只有当前 claim 成功 | PASS |
| 11 | `test_h4_11_same_invocation_id_replay_denied` | 同一 invocation ID 重放被拒绝 | PASS |
| 12 | `test_h4_12_retry_creates_new_invocation` | 重试创建新 invocation，不复用旧 ID | PASS |
| 13 | `test_h4_13_cancelled_run_blocks_db_commit` | run 取消后受保护提交被拒绝 | PASS |
| 14 | `test_h4_14_pre_impl_rejection_leaves_no_valid_invocation_or_side_effects` | IMPL 前拒绝后无有效租约、无业务写入、无外部调用、无队列任务 | PASS |

执行命令：

```powershell
python -m pytest -q tests/test_p1_10e_r1_tool_execution_context.py -k 'h4_'
```

结果：`14 passed`，退出码 0。

---

## 5. 历史安全回归

执行命令覆盖 P1-10B、P1-10C-R1、P1-10D、P1-10E-R1 H1/H2/H3、P1-10F、P1-08、P1-05、P0、Stage 16.1：

```powershell
python -m pytest -q `
  tests/test_p1_10b_agent_tool_brand_isolation.py `
  tests/test_p1_10c_competitor_api_key_isolation.py `
  tests/test_p1_10d_content_generate_brand_isolation.py `
  tests/test_p1_10e_r1_tool_execution_context.py `
  tests/test_p1_10f_api_key_worker_authorization.py `
  tests/test_p1_08_growth_approval_tenant_isolation.py `
  tests/security_audit/test_p1_05_attack_surface.py `
  tests/test_p0_security_closure.py `
  tests/test_stage16_1_startup_policy.py `
  tests/test_stage16_1_1_bidirectional_auth.py `
  tests/test_stage16_1_endpoint_permissions.py `
  tests/test_stage16_1_api_key_security.py `
  tests/test_stage16_1_auth_unification.py `
  tests/test_stage16_1_audit_identity.py `
  tests/test_stage16_1_brandout_scope.py
```

结果：`256 passed, 0 failed, 0 errors, 0 skipped`，退出码 0。未删除历史测试、未降低断言、未修改预期结果。

---

## 6. 全量后端测试

执行命令：

```powershell
python -m pytest -q --junitxml=<temp>/p1_10e_r1_h4_pytest.xml
```

JUnit 汇总：

| 指标 | 数值 |
|---|---|
| tests | 582 |
| failures | 0 |
| errors | 0 |
| skipped | 0 |
| exit code | 0 |

仅存在既有 DeprecationWarning / SADeprecationWarning，与 H4 修改无关。

---

## 7. 本地静态与前端/迁移检查

| 检查 | 命令/方式 | 结果 |
|---|---|---|
| Python 语法 | `python -m py_compile` 修改模块 | PASS |
| diff 空白检查 | `git diff --check` | PASS（仅 LF/CRLF 提示） |
| Alembic 文件差异 | `git status --porcelain -- backend/alembic`、`git diff --name-status -- backend/alembic` | 无变更 |
| Alembic 单 head | `alembic heads` | `0013 (head)` |
| Alembic 升级 | `alembic current`、`alembic upgrade head` 两次 | 均为 `0013 (head)`，幂等 |
| TypeScript | `tsc --noEmit` | PASS |
| Next 构建 | `next build` | PASS，22/22 静态页生成成功 |

说明：本地环境无全局 `npm/npx`，前端检查使用项目已安装依赖及本机 Node v24.15.0 直接执行；CI 仍以 Node 22 + `npm ci` 为权威验证。

---

## 8. 禁止事项核对

| 禁止事项 | 核对结果 |
|---|---|
| 放宽 RBAC / 新增权限码 | 未发生 |
| 删除 Worker HMAC / Provenance | 未发生 |
| 取消 API Key 执行期重新验证 | 未发生；`authorize_tool()` 和 commit guard 均验证 |
| 删除品牌/资源授权 | 未发生 |
| HTTP 冒充 Worker | 未发生；`activate_invocation()` 拒绝 HTTP 上下文携带 Worker Claim |
| 测试上下文升级 | 未发生；非 production trust level 不创建租约 |
| 无限期数据库锁 | 未发生；所有锁均为短事务 |
| 新增数据库迁移 | 未发生 |
| 改变已关闭阶段业务策略 | 未发生 |
| 宣称多租户隔离完成 | 本报告未作此宣称 |

---

## 9. 源码修复、并发验证、CI 验证与架构风险区分

- **源码修复**：Invocation Lease + commit guard + claim rotation invalidation 已实现，见第 3 节。
- **并发测试验证**：14 项专项测试通过真实调用链和数据库事务验证，见第 4 节。
- **本地回归验证**：历史安全回归 256 项、全量后端 582 项均通过。
- **CI 验证**：见第 13 节，等待最终 HEAD 对应的三个 Job 全部成功后回填。
- **无法彻底消除的架构风险**：IMPL 已发出的外部 HTTP/LLM/Embedding 副作用不可本地回滚，见第 3.5 节。

---

## 10. 剩余风险

1. 外部 API 副作用：执行中 claim 轮换只能阻止后续受保护数据库提交，无法撤销已发出的 HTTP/LLM/Embedding 请求。
2. 租约存在 `AgentRun.results` JSONB，并未新增数据库唯一约束；并发安全依赖短事务行锁、ContextVar 与 commit guard，而非数据库级唯一索引。
3. 进程崩溃后 active invocation 会保留到 TTL 到期才由下次合法 activation 回收；没有后台 reaper。
4. invocation TTL 固定 600 秒；超长工具调用可能在 TTL 后被拒绝提交，需与 Worker 超时策略保持一致。
5. 短 TTL 租约本身不是可靠互斥，本方案的安全性依赖 claim rotation invalidation 与 commit guard 共同生效。
6. 本轮不宣称整个系统多租户隔离已完成，也不关闭 P1-10E-R1 整体阶段。

---

## 11. 修改文件清单

1. `backend/app/auth/invocation_lease.py`（新增）
2. `backend/app/auth/tool_authorization.py`
3. `backend/app/auth/worker_claim.py`
4. `backend/app/growth/tools.py`
5. `backend/app/worker/queue.py`
6. `backend/tests/test_p1_10e_r1_tool_execution_context.py`
7. `docs/audits/PHASE_P1_10E_R1_TOOL_EXECUTION_CONTEXT/10_P1_10E_R1_H4_AUTHORIZATION_EXECUTION_ATOMICITY_REPORT.md`（本报告）

---

## 12. 提交记录

- 授权基线 SHA：`a2487556f497ed1bd3c37856a29905c63adb72f0`
- 代码提交 SHA：`01f35a22a239940fa27d9a78d707646097e2b836`
- 代码提交 message：`fix(auth): close tool authorization execution race`
- 报告提交 SHA：`b20caa3856b703e59b003185768fdd8034ecb006`
- 报告提交 message：`docs(audit): record H4 authorization execution atomicity`
- 最终 HEAD SHA：本报告回填 CI 证据后的提交，位于 `b20caa3` 之上且仅修改本报告；其 CI 运行结果见第 13 节。

---

## 13. CI 验证记录

推送 `b20caa3`（代码 + 报告首次提交）后触发的 CI 运行：

- CI Run ID：`48996444109`
- Workflow：`CI`（event=`push`，branch=`master`）
- CI head_sha：`b20caa3856b703e59b003185768fdd8034ecb006`（与推送时 HEAD 完全一致）
- 运行链接：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/48996444109
- 总体结论：`success`

| Job | Job ID | 结果 | 耗时 |
|---|---|---|---|
| Backend Tests (pytest) | 150702664231 | success | 3m34s |
| Frontend Checks (tsc + Next build) | 150702664574 | success | 45s |
| Database Migrations (Alembic + pgvector) | 150702664645 | success | 56s |

各 Job 关键步骤：

- Backend Tests：`Apply migrations (test schema)`、`Run pytest (full backend suite, JUnit report)`、`Upload JUnit report` 全部 success。
- Frontend Checks：`TypeScript type check`、`Next.js production build` 全部 success。
- Database Migrations：`Assert single Alembic head`、`Upgrade head (fresh database)`、`Re-run upgrade head (idempotency)` 全部 success。

回填本报告 CI 证据产生的最终提交仅修改 Markdown 文档，不含源码、测试、迁移或前端改动，不改变 CI 验证结论。`b20caa3` 的 CI 已确认 `head_sha` 与推送 HEAD 完全一致且三个 Job 全部 success。

本轮 H4 交付到此停止，等待项目负责人独立验收；不宣布 P1-10E-R1 整体关闭，不启动 P1-10E-R2。
