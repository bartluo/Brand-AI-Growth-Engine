# P4-M34 增长闭环端到端集成与自动化编排交付报告

## 0. 基线、提交与分支

- 仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine`
- 分支：`master`（追加式历史，未执行 force-push，未重写已关闭阶段提交）
- 负责人批准基线 HEAD：`8fddc5ee23076ab529486e535ec31c422e557f8e`（P4-M33-R1 关闭提交，本地实施前 `git rev-parse HEAD` 核验一致）
- 功能实现提交：`53d3d629009753e8966e3597e155b63090907bd3`
- 测试提交：`8328fd7e0feeef2cd5a2f040b382a517dea9e356`
- 交付报告提交（最终 HEAD）：本报告所在提交。由于提交哈希取决于报告文件自身内容，Git 提交无法在内容中预先内嵌自身哈希（自引用不动点不可行），故不在此伪造 40 位 SHA；该提交完整 SHA 以 master HEAD 及第 11 节所列 GitHub Checks 链接对应的提交记录为准，并在最终交付说明中给出精确 40 位 SHA 与 CI run ID。
- 阶段范围：仅做 M34 集成层、局部必要扩展、工作台与测试，不重做 M07–M33 已关闭模块，不改变 M28–M33 原有业务语义；完成后停止，不启动 M35。

---

## 1. 实际复用的现有模块与接口

M34 新增 `backend/app/growth_loop/` 作为**明确设计的集成层**，跨模块业务写入优先调用既有 Service；通过 `TransactionalSessionProxy`（将内部 `commit()` 收敛为 `db.flush()`、禁止局部 `rollback()` 破坏外层原子性）使同一事务内的多步业务调用共同提交或共同回滚。Worker 执行身份由流程上记录的 `approved_user_id or created_user_id` 实时通过 `ResolvedUser` 解析受限 `AuthContext`，不提升权限、不接受客户端伪造身份。

| 环节 | 复用的既有模块 / Service / 模型 | M34 集成方式与保留的既有约束 |
| --- | --- | --- |
| 增长信号来源与指标复测 | `SearchPerformanceDaily`、`WebAnalyticsDaily`、`ContentPerformance`（M09/M13 等表现数据） | 复测前后窗口按同一品牌、同一指标口径分别查询；无样本即进入 `missing_data` 与 `insufficient_data`，绝不把缺失数据转为 0 |
| 增长信号 → 决策 | `growth_performance.service.create_decision` / `submit_decision` / `approve_decision`（GrowthDecision 既有状态机） | `create_decision` 仅创建 `draft`；人工关口 `apply_human_decision` 调用既有 `submit_decision` → `approve_decision` 或 `reject_decision`，必须关联原始证据与 `evidence_ids` |
| 决策 → 执行计划与任务 | `growth_execution.service.create_plan` / `create_task` / `start_plan` / `task_action` / `update_task`（GrowthExecutionPlan / GrowthExecutionTask，M16） | `create_plan(..., apply_template=False)` 防重复拆任务；人工批准后创建真实任务（指定 `owner_user_id`、`due_at`、`external_reference`），计划随任务启动；发布成功回写 `complete`，发布失败回写 `block` |
| 内容需求、草稿与事实核查 | `ContentAsset` / `ContentVersion` / `ContentTopic` 与 `content_factory.pipeline`（M08） | 局部抽出 `generate_asset_in_session(db, asset_id, commit=...)`，原 `generate_asset_for_topic` 委托调用它，行为不变；事实核查 `evaluate_asset` 与版本快照 `_snapshot` 完整复用；内容关联来源任务与 `content_version_id` |
| 内容人工审批状态机 | `content_factory.pipeline.transition_asset_in_session`（原 `transition_asset` 抽出会话内版本，签名与行为保持兼容）与 `ALLOWED_TRANSITIONS` | 严格经 `submit_review` → `approve`（驳回走 `reject`）流转，`current_version` 递增与 `content.review_status_changed` 事件由既有逻辑发出，不绕过审核状态机 |
| 内容日历与排期 | `content_calendar_service.create_schedule` + `ScheduleCreate` | 强制复用其内部 `assert_publishable`；平台字段映射至 `PLATFORM_SPECS` 合法值并关联 `publishing_connection_id` |
| 发布执行、幂等与失败恢复 | `publishing.service.assert_publishable` / `build_idempotency_key` / `create_or_get_record` / `execute_publish` / `retry_allowed` / `reset_for_retry` / `FINAL_OK_STATUSES` / `PublishDenied`（M07） | 未审批内容被 `PublishDenied` 拒绝；`idempotency_key` 防重复发布；外部发布在短事务外执行（幂等键不变），成功后状态回写任务与审计；网络结果不确定（`unknown`）不自动重试，由人工恢复处理 |
| 可靠事件与 Outbox | `growth_automation.outbox.emit_business_event` | 每个关键步骤与人工动作发射 `growth_loop.*` 事件，`dedup_key` 保证去重，随业务事务一起提交/回滚 |
| 权限与身份 | `AuthContext`、`ResolvedUser`、RBAC `require_permissions`（`growth.view` / `growth.edit` / `growth.approve` / `content.publish`） | 所有接口由 FastAPI 权限依赖与服务内 `_require` 双重校验；`_brand_guard` 强制品牌隔离；跨模块调用保留原 Service 权限校验，不扩大任何模块权限 |
| Worker / 队列基础设施 | ARQ `WorkerSettings`（`backend/app/worker/queue.py`） | 注册 `dispatch_growth_loop_steps`、`recover_stale_growth_loop_steps` 到 `functions` 与 `cron_jobs`（cron 每 10 秒与每 30 秒错峰触发），Worker 崩溃后由 ARQ cron 自动恢复过期租约步骤 |

### 局部既有文件改动说明（最小必要）

1. `backend/app/content_factory/pipeline.py`：将 `generate_asset_for_topic` 与 `transition_asset` 的核心逻辑抽为可传入 `commit=False` 的会话内函数，原公开函数签名与默认行为完全不变，消除“外部函数内部 `commit()` 提前提交外层编排事务”的隐患。
2. `backend/app/models/__init__.py`：导出 6 个 M34 新模型。
3. `backend/app/main.py`：挂载 `/api/v1/growth-loop` 路由。
4. `backend/app/worker/queue.py`：顶层导入并注册 M34 的 2 个 ARQ 函数与 2 个周期 cron。

---

## 2. 新增与修改的功能

### 2.1 新增后端模块

- `backend/app/models/growth_loop.py`：6 个集成层模型与枚举常量。
- `backend/app/growth_loop/state.py`：流程与步骤状态机、退避计算、稳定哈希、因果边界声明。
- `backend/app/growth_loop/integration.py`：集成层（步骤执行器、事务代理、内容审批与复测快照、发布恢复辅助）。
- `backend/app/growth_loop/service.py`：信号接入幂等、流程创建、人工决策/内容审批/复测复核、流程控制（暂停/恢复/取消/死信恢复）、租约领取与 fencing 校验、失败退避与死信、过期租约恢复、到期复测触发、n8n 回写幂等。
- `backend/app/growth_loop/worker.py`：ARQ 异步入口 `dispatch_growth_loop_steps`（单轮最多处理 10 步）与 `recover_stale_growth_loop_steps`。
- `backend/app/schemas/growth_loop.py`：Pydantic 请求模型（全部 `extra="forbid"`，拒绝 `created_by` 等未声明伪造字段）。
- `backend/app/routers/growth_loop.py`：REST API。
- `backend/alembic/versions/0042_growth_loop_integration.py`：数据库迁移（单 head `0042`）。

### 2.2 新增前端工作台

- 路由 `/growth-loop`：`frontend/src/app/growth-loop/page.tsx`
- 导航与权限菜单：`frontend/src/components/side-nav.tsx`（“增长闭环工作台”），`frontend/src/lib/auth.ts`（`super_admin`、`org_admin`、`brand_manager`、`content_editor` 可见 `growth-loop`；后端 API 仍独立强制权限，不因菜单可见而扩权）。
- 工作台分区：
  1. 增长信号列表与信号接入表单（显式展示 `data_state`：可用/数据不足/过期/来源不可用及数据告警）。
  2. 流程列表与待人工决策区（批准/驳回/修改后批准提交，附决策意见）。
  3. 增长执行计划与执行任务进度（展示 `plan_id`、任务状态与负责人、截止时间等步骤输出）。
  4. 内容生产与人工审批状态（草稿/事实核查状态、内容版本、审批通过与驳回入口）。
  5. 发布结果（发布记录 ID、发布状态、外部文章 ID、幂等键）。
  6. 效果复测结果与人工复核（复测结论、数据充分性、样本量、缺失指标、因果边界提示、复核意见）。
  7. 流程运行历史（各步骤 `status / attempt / fencing_token`、correlation/trace ID、追加式审计列表）。
  8. 失败记录与人工恢复入口（重试恢复、暂停、恢复、取消按钮；死信步骤恢复）。
- 前端交互保证：所有数据经 `apiFetch` 请求真实 API；切换品牌立即清空旧品牌详情与列表并递增 `requestSeq` 丢弃过期响应；具备 `loading / empty / error / retry` 状态；`submittingRef` 防重复提交且提交期间禁用按钮；每次写请求生成新的 `Idempotency-Key`；写操作成功后立即重新拉取真实流程详情刷新状态，不显示虚假完成态。

### 2.3 新增 n8n 版本化工作流

详见第 8 节。n8n 仅做定时触发、筛选汇总、条件通知与回写，所有业务判断、权限、幂等和状态流转均在 FastAPI 后端。

---

## 3. 端到端业务流程图

```mermaid
flowchart TD
    S[增长信号接入<br/>M09/M13/M30-M33 数据引用] --> S1{数据状态校验<br/>available / insufficient / stale / unavailable}
    S1 -->|幂等键去重| F[创建 GrowthLoopFlow<br/>步骤 signal_intake]
    F --> DM[步骤 decision_material<br/>调用 growth_performance.create_decision 生成 draft]
    DM --> HD[人工关口 human_decision<br/>AuthContext + growth.approve<br/>submit_decision + approve_decision]
    HD -->|人工驳回| END_R[流程取消/拒绝记录保留审计]
    HD -->|人工批准| EP[步骤 execution_plan<br/>create_plan + create_task + start_plan<br/>apply_template=False 防重复]
    EP --> CP[步骤 content_production<br/>生成草稿 + evaluate_asset 事实核查 + 版本快照<br/>关联 task 的 content_asset_id / content_version_id]
    CP --> HA[人工关口 human_content_approval<br/>transition_asset_in_session: submit_review -> approve<br/>权限 content.publish]
    HA -->|人工驳回| CP
    HA -->|人工批准| P[步骤 publish<br/>create_schedule -> assert_publishable<br/>build_idempotency_key -> execute_publish]
    P -->|未审批 PublishDenied| DL[失败/死信，不生成成功记录]
    P -->|发布成功| PB[回写 task_action complete<br/>记录 publishing_record_id]
    P -->|发布失败| FR[task_action block + 失败原因记录<br/>可重试则指数退避 / 超限死信人工恢复]
    FR -->|人工/自动重试，同幂等键| P
    PB --> RT[步骤 retest<br/>窗口/口径校验 -> 查询前后指标 -> 生成 GrowthLoopRetest<br/>复测不可变触发器保护]
    RT --> HR[人工关口 human_retest_review<br/>复盘确认，附因果边界声明]
    HR --> DONE[流程 completed]
    N8N[n8n 6 类定时工作流] -.->|定时查询/触发复测/结果回写<br/>均经后端权限与幂等校验| S
    N8N -.->|/retests/trigger 与 /n8n/callback| RT
```

---

## 4. API 与事件契约

### 4.1 REST API（前缀 `/api/v1/growth-loop`）

统一错误响应沿用后端 `AppError` 契约：`{"code": "...", "message": "..."}` 与对应 HTTP 状态码（401/403/404/409/422/500）。所有请求 Schema `extra="forbid"`；操作人身份仅从服务端 `AuthContext` 获取，请求体不接受 `created_by` 等身份字段（传入会被 422 拒绝）。

| 方法 | 路径 | 权限 / 幂等要求 | 请求与响应要点 |
| --- | --- | --- | --- |
| `POST` | `/signals` | `growth.edit`；强制 `Idempotency-Key` | `SignalIngestRequest`：`brand_id, source_type, source_ref, external_event_id/dedup_key, title, summary, data_state(available/insufficient/stale/unavailable), observed_at, window_start, window_end, evidence, metrics, evidence_ids`；响应 `{signal, flow, idempotent}`；同键重复提交返回同一信号且不重复创建流程 |
| `GET` | `/signals?brand_id=` | `growth.view`；品牌隔离（跨品牌 403） | 返回当前品牌信号列表（上限 `limit` ≤ 200） |
| `POST` | `/flows` | `growth.edit`；强制 `Idempotency-Key` | 按 `signal_id` 创建或幂等返回已有流程，固定 9 个步骤记录，初始状态 `running` |
| `GET` | `/flows?brand_id=` | `growth.view`；品牌隔离 | 流程摘要/详情列表（含步骤、信号、复测摘要） |
| `GET` | `/flows/{flow_id}` | `growth.view`；品牌隔离（跨品牌 404/403） | 完整流程详情：`steps, signal, retest, audits`（追加式审计），关联 `decision_id / plan_id / task_id / content_asset_id / content_version / publishing_record_id` |
| `POST` | `/flows/{flow_id}/human-decision` | `growth.approve`（路由）+ 下游 `growth_performance` 决策权限 + 下游计划权限；状态关口幂等保护 | `decision(approve/reject), note, revised_payload`；仅 `awaiting_human` 且当前关口为 `human_decision` 可执行，非此状态返回 409 |
| `POST` | `/flows/{flow_id}/content-approval` | `content.publish` | `action(approve/reject), note`；仅 `human_content_approval` 待审批时可执行；复用 `transition_asset_in_session` |
| `POST` | `/flows/{flow_id}/retest-review` | `growth.approve` | `action(confirm/follow_up/close), note`；写入复测人工复核人、复核时间、复核意见并将流程推进至 `completed`（或后续跟进） |
| `POST` | `/flows/{flow_id}/control` | `growth.edit` | `action(pause/resume/cancel/recover), step_id?, note?`；`recover` 可将 `failed/dead_letter` 步骤重置为 `pending` 并清除 `next_retry_at`，流程状态回到 `running`（`failed → running` 合法跃迁） |
| `POST` | `/retests/trigger?brand_id=` | `growth.edit`；品牌隔离 | 扫描已进入复测且满足窗口条件的流程并推进复测步骤，返回 `{triggered: N}` |
| `POST` | `/n8n/callback` | `growth.edit`；`(brand_id, workflow_id, execution_id)` 幂等去重 | `workflow_id, execution_id, brand_id, status, payload`；重复回写返回原记录且 `idempotent: true`，不重复产生业务副作用 |

### 4.2 事件契约（Outbox）

通过 `growth_automation.outbox.emit_business_event` 与业务同事务写入 Outbox：

- 事件类型：`growth_loop.<step_key>.<outcome>`（如 `growth_loop.signal_intake.succeeded`、`growth_loop.human_decision.succeeded` 等以步骤执行结果发射的 `growth_loop.*` 事件）及流程级状态事件。
- 品牌与对象字段：`brand_id = flow.brand_id`、`object_type = "growth_loop_flow"`、`object_id = flow.id`（或步骤 ID 于 payload 中标识）。
- 去重键：`dedup_key = f"{flow.trace_id}:{step.step_key}:{suffix}:{attempt}"`，保证重复领取/重复消费不会重复发射相同副作用事件。
- 下游既有模块事件不受影响：内容审核仍发 `content.review_status_changed`；决策、计划、任务、发布模块自身审计与状态历史继续由各自 Service 写入。

---

## 5. 状态机与错误恢复策略

### 5.1 流程状态机（`FLOW_TRANSITIONS`）

状态集合：`draft / running / awaiting_human / paused / failed / completed / cancelled`

- `draft → running, cancelled`
- `running → awaiting_human, paused, failed, completed, cancelled`
- `awaiting_human → running, paused, failed, completed, cancelled`
- `paused → running, cancelled`
- `failed → running, cancelled`
- `completed / cancelled`：终态（不允许再跃迁，否则抛 `GrowthLoopStateError`，HTTP 409 `INVALID_FLOW_TRANSITION`）

固定 9 步顺序（`FLOW_STEP_DEFINITIONS`）：
1. `signal_intake`（service）
2. `decision_material`（service，产出 `draft` 决策材料后进入 `awaiting_human`）
3. `human_decision`（human，人工批准/驳回）
4. `execution_plan`（service，创建计划与执行任务）
5. `content_production`（service，内容生成与事实核查）
6. `human_content_approval`（human，人工审批）
7. `publish`（service，排期与发布）
8. `retest`（service，效果复测快照）
9. `human_retest_review`（human，复盘人工复核）

### 5.2 步骤状态机（`STEP_TRANSITIONS`）

状态集合：`pending / running / awaiting_human / succeeded / failed / dead_letter / cancelled`

- `pending → running, awaiting_human, cancelled`
- `running → succeeded, awaiting_human, failed, dead_letter, cancelled, pending`
- `awaiting_human → succeeded, failed, dead_letter, cancelled, pending`
- `failed → pending, running, dead_letter, cancelled`
- `dead_letter → pending, cancelled`（人工 `recover` 后回到 `pending`）

### 5.3 租约、fencing、并发领取与顺序约束

- 领取条件：`flow.status == 'running'`、`executor_kind == 'service'`、步骤状态为 `pending` 或到期的 `failed`（`next_retry_at <= now`），且**前序步骤 `status == 'succeeded'`**（步骤 1 直接可领）。因此未通过人工关口时 `publish` 即使被误改状态也无法被统一编排器领取。
- 并发保护：领取时使用 PostgreSQL 事务级 advisory lock（`pg_advisory_xact_lock`）+ `SELECT ... FOR UPDATE OF growth_loop_flow_steps SKIP LOCKED`。
- 租约参数：`LEASE_SECONDS = 300`，每次领取生成新 `lease_token`，`fencing_token` 单调递增（初始 1，每次领取 +1），`attempt` 递增。
- **先提交租约再执行**：`dispatch_one_step` 领取后先 `db.commit()` 持久化租约与 fencing token，再执行业务步骤。这保证 Worker 在业务执行中途崩溃时，数据库中真实存在带过期时间的 `running` 租约（可被 `recover_stale_steps` 扫描恢复），同时使 M07 `execute_publish` 等使用独立 `SessionLocal` 的子服务能看到已提交的 `PublishingRecord`。
- 写回校验：步骤结果写回前调用 `verify_fencing_locked`（行锁 + 比对 `lease_token` 与 `fencing_token`），过期租约持有者写回会被拒绝，防止僵尸 Worker 覆盖新执行者状态。
- 崩溃恢复：Worker 崩溃后，步骤停在 `running`；租约到期后 `recover_stale_growth_loop_steps`（ARQ cron 每 30 秒）或人工恢复将其重置为 `pending`（记录审计 `step.recovered`），后续由 Worker 按 `attempt` 重新领取；业务幂等键保证外部发布不重复执行。

### 5.4 失败重试、退避、死信与人工恢复

- 最大尝试次数：`MAX_ATTEMPTS = 3`（每步 `max_attempts` 默认 3）。
- 退避策略：`backoff_seconds(attempt)` 指数退避（`BACKOFF_BASE_SECONDS=5`，封顶 `BACKOFF_MAX_SECONDS=300` 秒）。重试等待期步骤状态为 `failed` 且带 `next_retry_at`，流程保持 `running` 并记录 `error_code / error_message`（真实反映“尚未成功、等待重试”，不伪装成成功）。
- 非可重试判定：`PublishDenied` 或 HTTP 状态码 < 500 的 `AppError` 视为不可重试（如权限不足 403、未审批发布拒绝、状态冲突 409），立即进入 `dead_letter` 并将流程置为 `failed`；网络/5xx/未预期异常可重试，超过最大次数进入 `dead_letter` 并将流程置为 `failed`。
- 业务原子性：步骤执行抛异常时先 `db.rollback()` 回滚本步骤未提交业务写入，再开启干净事务记录失败步骤、审计与 Outbox，杜绝“失败步骤残留半截业务数据”。
- 人工恢复：`POST /flows/{flow_id}/control` 的 `recover` 将 `failed/dead_letter` 步骤恢复为 `pending`（或人工 `cancel` 终止流程）；发布记录若 `retry_allowed` 则在重试前调用 M07 `reset_for_retry`，`FINAL_OK_STATUSES` 中的记录直接幂等复用不再外发。
- 暂停/恢复/取消：仅遵循 `FLOW_TRANSITIONS`；暂停时未领取步骤不再被 `running` 条件命中；取消后流程不可恢复为运行态（409）。

### 5.5 效果复测与因果边界

- `GrowthLoopRetest` 记录明确的 `before_window_start / before_window_end / after_window_start / after_window_end`（强制 `before_start < before_end <= after_start < after_end`，窗口不得重叠），`metric_definitions`、`metric_definitions_hash`、前后指标值、`sample_sizes`、`missing_data`、`data_sources`、关联的 `decision_id / plan_id / task_id / content_asset_id / content_version`（关联到人工审批后的实际内容版本）。
- 结论区分：`insufficient_data`（前后任一窗口缺失核心指标样本，明确 `missing_data` 清单）、`observed_improvement`（可比指标无恶化且至少一项改善）、`observed_regression`（出现指标恶化）、`inconclusive`（无明确改善亦无恶化）。`is_final_conclusion` 在人工复核前保持 `false`，只有人工复核后才确认最终结论。
- 任务完成、发布成功、增长改善严格区分：`task_action('complete')` 仅证明执行任务完成；`publishing_record_id` 成功仅证明发布成功；增长效果是否改善只由复测快照与人工复盘决定。常量 `CAUSALITY_BOUNDARY`（“复测结果仅反映执行前后指标相关性，不构成因果证明”）写入流程详情与复测审计/输出。

---

## 6. 数据库迁移说明

- 迁移文件：`backend/alembic/versions/0042_growth_loop_integration.py`
- `revision = "0042"`，`down_revision = "0041"`；`alembic heads` 为单 head `0042`。
- 新增 6 张表（全部带 `brand_id` 索引或外键与必要唯一/复合索引）：
  1. `growth_loop_signals`：增长信号（`uq_growth_loop_signal_dedup`：`unique(brand_id, dedup_key)` 保证同品牌同源事件幂等，`uq_growth_loop_signal_idem`：`unique(brand_id, idempotency_key)`）
  2. `growth_loop_flows`：流程主表（`trace_id` 全局唯一、`uq_growth_loop_flow_code`：`unique(brand_id, flow_code)`、`uq_growth_loop_flow_idem`：`unique(brand_id, idempotency_key)`；FK 关联信号、决策、计划、任务、内容资产、发布记录；`approved_user_id` 记录批准决策身份）
  3. `growth_loop_flow_steps`：步骤独立记录（`uq_growth_loop_flow_step_key`：`unique(flow_id, step_key)`；`lease_token, lease_expires_at, fencing_token, attempt, max_attempts, next_retry_at`）
  4. `growth_loop_flow_audits`：追加式审计（记录 `trace_id, step_id, action, actor, from_status, to_status, payload, idempotency_key`，`uq_growth_loop_audit_idem`：`unique(brand_id, action, idempotency_key)`）
  5. `growth_loop_retests`：复测快照（`flow_id` 关联 CASCADE，避免循环外键）
  6. `growth_loop_n8n_executions`：n8n 回写记录（`(brand_id, workflow_id, execution_id)` 唯一约束保证回写幂等）
- 数据库触发器（plpgsql）：
  - `trg_growth_loop_audit_append_only`（函数 `guard_growth_loop_append_only`）：禁止对审计表执行 `UPDATE` / `DELETE`，保证审计追加式不可篡改。
  - `trg_growth_loop_retest_immutable`（函数 `guard_growth_loop_retest_immutable`）：复测快照的指标/窗口/证据字段不可变，仅允许更新人工复核 4 个字段（复核状态、复核人、复核时间、复核意见）。
- 本地真实 PostgreSQL 验证：在全新空库 `bage_m34_mig_verify` 上执行 `alembic upgrade head` → `alembic downgrade base`（与 CI `Database Migrations` 完全一致的回退目标）→ 再次 `alembic upgrade head` 全部成功，`alembic current` 为 `0042`，验证后临时库已清理。

---

## 7. 权限、安全与审计说明

- **身份不可伪造**：所有操作人字段（`created_by`、`approved_user_id`、审计 `actor`、审批人、复核人）均取自服务端 `AuthContext` 或下游 Service 解析的身份；Pydantic `extra="forbid"` 拒绝额外字段（测试中提交 `"created_by": "viewer"` 被 422 拒绝）。Worker 侧从 `flow.approved_user_id or flow.created_user_id` 实时调用 `ResolvedUser` 重新加载数据库实时权限，不缓存旧权限快照。
- **权限不扩大**：信号/流程创建与控制要求 `growth.edit`；查询要求 `growth.view`；人工决策与复测复核路由要求 `growth.approve` 并继续受下游 `growth_performance` 决策审批权限约束；内容人工审批要求 `content.publish` 并通过 M08 原有状态机。测试中降级 `UserOrgMember.role_code` 后，Worker 步骤实时遇到权限拒绝并进入 `dead_letter`（场景 20），证明权限实时生效。
- **品牌隔离**：信号接入、查询、流程详情与控制均经 `_brand_guard` / `resolve_brand` 校验 `brand_id`；跨品牌访问返回 403/404；n8n 回调校验 `auth.can_access_brand(brand_id)`。
- **人工关口不可绕过**：系统不自动批准决策（`create_decision` 产出 `draft`，只有人工 `approve` 后 `status == 'approved'` 才能创建执行计划）；不自动跳过内容审批（未审批内容发布被 `PublishDenied` 拒绝）；未经授权不发布（`execute_publish` 内部二次 `assert_publishable`）；不自动修改 M31 策略、不改变实验流量或预算、不自动宣布实验胜出。
- **外部边界治理**：M34 本身只复用后端既有外部客户端（M08 LLM、M07 WordPress 等），其超时、限流、重试与错误分类沿用既有模块；n8n HTTP 节点显式配置 `options.timeout = 120000`（通知回调与外部 Webhook 不持有明文凭证），失败不会绕过后端状态机伪造成功。
- **追加式审计**：流程创建、信号接入、每次步骤领取/成功/失败/恢复、人工决策、人工审批、发布结果、复测生成与复核、暂停/恢复/取消、n8n 回调均写入 `growth_loop_flow_audits`；审计表由数据库触发器禁止 UPDATE/DELETE；审计与业务状态变更在同一事务中提交，审计写入异常时业务事务整体回滚（场景 21 通过监听器注入真实写失败验证）。同时向 M28/M07/M08/M16 原模块审计与历史表写入各自原有审计，未做合并或替代。

---

## 8. n8n 工作流文件清单与集成方式

版本化文件目录：`workflows/n8n/m34/`（由 `scripts/dev/build_n8n_workflows.py` 的 `build_m34()` 生成，JSON 全部 `active: false`，导入后由部署管理员配置环境变量与凭证再启用）。

| 文件 | n8n 名称 / ID | 定时计划（cron） | 调用后端接口 | 通知触发逻辑（在 n8n 汇总节点计算 `notify`） | 回写后端 |
| --- | --- | --- | --- | --- | --- |
| `09_growth_loop_signal_digest.json` | BAGE-M34-01 定时增长信号汇总 / `09_growth_loop_signal_digest` | `0 */2 * * *`（每 2 小时） | `GET /api/v1/growth-loop/signals?brand_id=...` | 汇总信号数量与 `data_state` 分布，有信号时通知 | `POST /api/v1/growth-loop/n8n/callback` |
| `10_growth_loop_approval_notice.json` | BAGE-M34-02 待人工审批通知 / `10_growth_loop_approval_notice` | `0 * * * *`（每小时） | `GET /api/v1/growth-loop/flows?brand_id=...` | 筛选 `status == awaiting_human` 流程，数量 > 0 时通知 | 同上 |
| `11_growth_loop_overdue_tasks.json` | BAGE-M34-03 执行任务超期提醒 / `11_growth_loop_overdue_tasks` | `30 * * * *`（每小时 30 分） | `GET /api/v1/growth-execution/tasks?brand_id=...&overdue=true&page_size=100`（复用 M16 既有 `overdue` 筛选） | 超期未完成任务数量 > 0 时通知 | 同上 |
| `12_growth_loop_publish_failure.json` | BAGE-M34-04 发布失败通知 / `12_growth_loop_publish_failure` | `0 * * * *` | `GET /api/v1/growth-loop/flows?brand_id=...` | 步骤 `publish` 为 `failed` 或 `dead_letter` 的流程 > 0 时通知 | 同上 |
| `13_growth_loop_retest_trigger.json` | BAGE-M34-05 复测任务触发 / `13_growth_loop_retest_trigger` | `15 6 * * *`（每日 06:15） | `POST /api/v1/growth-loop/retests/trigger?brand_id=...`（body `{}`，触发在后端执行） | 后端返回 `triggered > 0` 时通知 | 同上 |
| `14_growth_loop_failure_alert.json` | BAGE-M34-06 流程失败告警 / `14_growth_loop_failure_alert` | `*/5 * * * *`（每 5 分钟） | `GET /api/v1/growth-loop/flows?brand_id=...` | `status == failed` 或存在 `dead_letter` 步骤的流程 > 0 时告警 | 同上 |

工作流结构（统一 6 节点 DAG）：`定时触发 → 调用后端 → 汇总结果(Code) → 是否需要通知(IF)`；IF true 分支进入 `通知投递`（HTTP POST `$env.NOTIFICATION_WEBHOOK_URL`）后进入 `回写工作流执行结果`，IF false 分支直接进入 `回写工作流执行结果`，确保每次运行都回写后端一次（重试时由后端 `(brand_id, workflow_id, execution_id)` 幂等去重）。

安全与边界：

- 外部凭证仅通过引用 n8n 预置 Header Auth 凭证名称 `BAGE_N8N_HEADER_AUTH`（文件内 `httpHeaderAuth.name = "BAGE_N8N_HEADER_AUTH"`，不含密码、Token、API Key）。
- 环境变量：`BAGE_BASE_URL`（默认 `http://host.docker.internal:8000`）、`BRAND_ID`（有效 UUID）、`NOTIFICATION_WEBHOOK_URL`（通知 Webhook）。6 个文件均无 `REPLACE` 占位符或固定假数据。
- n8n 不能访问业务数据库，不能自动审批或跳过发布审批；n8n 所用 API Key 在 RBAC 中仍需具备 `growth.view` / `growth.edit` 与对应品牌访问权限。
- **真实部署验证未完成声明（如实说明）**：当前仓库 `docker-compose.prod.yml` 及本地 Docker 环境中均未部署可运行的 n8n 服务实例，因此**尚未完成 n8n 实例真实导入、激活、定时运行与 Webhook 实发验证**。本次已完成：6 份版本化工作流 JSON 定义并通过结构与敏感信息断言检查、后端真实接收触发接口（`POST /retests/trigger`）与回写接口（`POST /n8n/callback`）及幂等集成测试。不得将上述定义视为已在 n8n 生产环境运行。

---

## 9. 真实端到端测试结果

### 9.1 后端真实 PostgreSQL / Redis / FastAPI / ARQ Worker 集成测试

文件：`backend/tests/test_p4_m34_growth_loop_integration.py`（19 个测试函数完整覆盖任务书全部 22 个场景，其中 3 个组合函数分别覆盖场景 5/6、9/10、11/12，每个场景均有独立显式断言）。

真实基础设施与隔离说明：
- 真实 PostgreSQL 16（本地 Docker 容器 `bage-postgres`）+ 真实 Redis（`bage-redis`）+ FastAPI `TestClient`（`get_db` 覆盖指向真实数据库）+ 真实 ARQ Worker（场景 17 使用 `arq.create_pool` 向独立队列投递任务并启动 `arq.worker.Worker(..., burst=True, max_burst_jobs=1)` 真实消费执行）。
- 仅对**不可本地伪造的外部网络边界**使用替身：外部大模型 HTTP 响应与外部 WordPress HTTP 客户端（`publishing` 的 `build_client` 返回复用 M07 `FakeClient`）。所有业务 Service、状态机、权限校验、数据库写入、Outbox、审计与事务均真实运行，**没有任何 Mock Service 或固定返回值冒充业务成功**。
- 每个用例自动 `TRUNCATE` 6 张 M34 表保证隔离；全流程在临时全新迁移到 `0042` 的独立数据库上运行，避免污染开发库。

场景覆盖明细（22 个场景全覆盖）：

| 场景 # | 测试函数 | 覆盖场景与关键断言 |
| --- | --- | --- |
| 1 | `test_01_signal_enters_loop` | 信号接入成功生成信号与 9 步流程，记录 `trace_id`、来源与证据引用，Outbox 写入 |
| 2 | `test_02_duplicate_signal_idempotent` | 同一 `Idempotency-Key` 与去重键重复进入不重复创建信号/流程，推进到执行计划后 `GrowthExecutionTask` 数仍为 1 |
| 3 | `test_03_no_execution_plan_without_human_decision` | 未人工决策前 `decision_material` 产出 `draft` 决策且流程停在 `human_decision` 关口；未经人工批准不能进入正式执行计划 |
| 4 | `test_04_decision_creates_execution_task` | 人工批准后 `decision.status == 'approved'`，创建真实 `GrowthExecutionPlan` 与 `GrowthExecutionTask`（负责人、截止时间、任务状态） |
| 5、6 | `test_05_06_content_fact_check_and_human_approval` | 执行任务生成内容需求与草稿；`fact_check_report` 与版本快照生成；关联任务 `content_asset_id / content_version_id`；进入 `human_content_approval` 待人工审批，未经审批不流转为已发布 |
| 7 | `test_07_unapproved_content_cannot_publish` | 未通过前置人工审批关口时编排器不领取 `publish`；直接调用发布集成步骤被 `publishing_service.assert_publishable` 以 `PublishDenied` 拒绝，`publishing_record_id` 为空 |
| 8 | `test_08_publish_success_writes_back` | 审批通过后发布成功，状态回写任务（`completed`，`result_summary` 含发布记录 ID）与流程审计 |
| 9、10 | `test_09_10_publish_failure_recovery_and_retry_idempotent` | 外部 WordPress 返回可重试限流（`rate_limited`），任务进入 `blocked` 并记录失败原因，步骤按退避进入 `failed`；人工 `recover` 后重试成功；成功后再次调用 `_publish` 幂等复用既有 `PublishingRecord` 与 `idempotency_key`，不重复发布 |
| 11、12 | `test_11_12_retest_created_and_linked` | 发布执行完成后建立复测任务/快照，窗口起止不重叠、有指标口径定义，正确关联原始决策、计划、执行任务、内容资产与审批后内容版本（`content_version` 一致） |
| 13 | `test_13_insufficient_data_not_growth_success` | 无任何指标样本时 `data_sufficiency == 'insufficient'` 且 `outcome == 'insufficient_data'`（非增长成功）；补齐真实前后样本后 `data_sufficiency == 'sufficient'`、`outcome == 'observed_improvement'`（观察性结论），并附因果边界声明 |
| 14 | `test_14_brand_isolation` | 跨品牌查询信号/流程与访问流程详情返回 403/404，不泄露其他品牌数据 |
| 15 | `test_15_unauthorized_approval` | 非授权 `viewer` 调用人工决策/内容审批/复测复核均返回 403；请求体夹带 `created_by` 伪造身份字段返回 422 |
| 16 | `test_16_duplicate_event_consumption_idempotent` | 重复 n8n 回调不重复写入 `GrowthLoopN8nExecution`（第二次 `idempotent=True` 且 ID 相同）；6 份 n8n JSON 契约断言通过 |
| 17 | `test_17_worker_crash_recovery` | 模拟步骤 `running` 且租约过期后由 `recover_stale_steps` 恢复为 `pending`、写审计；旧 `lease_token` / `fencing_token` 写回被拒绝；验证 `WorkerSettings` 注册并用真实 Redis + ARQ `Worker` burst 执行步骤成功 |
| 18 | `test_18_concurrent_claim_no_duplicate` | 5 个线程并发领取同一待执行步骤，仅 1 个线程领取成功（行锁 + SKIP LOCKED + advisory lock），`fencing_token` 唯一 |
| 19 | `test_19_pause_resume_cancel_state_machine` | `pause → paused → resume → running`、`cancel → cancelled` 遵循状态机；终态再次 `resume` 或非法重复跃迁返回 409 |
| 20 | `test_20_failed_flow_resumes_from_correct_node` | 将审批人降级为只读后 `execution_plan` 因真实权限拒绝进入 `dead_letter`、流程 `failed`；恢复角色权限并人工 `recover` 后从 `execution_plan` 继续并成功推进下游，不重头创建重复决策 |
| 21 | `test_21_audit_failure_rolls_back` | 在 `GrowthLoopFlowAudit` `before_insert` 注入真实 `RuntimeError`，调用人工决策接口抛出异常，数据库事务回滚，决策与流程状态保持原值、无半提交审计 |
| 22 | `test_22_m28_m33_semantics_unchanged` | 直接验证 M28–M33 关键接口与语义（实验、治理建议、M31 策略版本、M33 实施复验等原有接口行为）保持不变 |

本地真实执行结果（在全新临时库完成 `alembic upgrade head` 后运行）：

- M34 测试文件单独在全新迁移库（含真实 Redis ARQ burst Worker）上运行：**19 passed**（覆盖全部 22 个场景）。
- 合并回归命令：`pytest tests/test_p4_m34_growth_loop_integration.py tests/test_p4_m08_content_workbench.py tests/test_p4_m07_wordpress_publishing.py tests/test_p4_m07_wordpress_integration.py tests/test_p4_m16_growth_execution.py -q` → **退出码 0，92 passed, 3 skipped**（3 项 skipped 为上述既有测试文件中自带的跳过条件）。

### 9.2 前端真实 API 流程测试与静态检查

文件：`frontend/src/app/growth-loop/__tests__/m34.growth-loop.test.tsx`（5 个测试）。这里只替换全局 `fetch` 网络传输层并断言**真实请求 URL、HTTP 方法、headers（Authorization、Idempotency-Key）与请求体**，组件内部状态与渲染逻辑全部真实运行（非 Mock 组件/Service）。

覆盖内容：
1. 真实 API 路径与请求头验证（信号列表、流程列表、流程详情加载与展示）。
2. 人工决策提交携带真实接口路径、`Idempotency-Key` 与请求体，提交后触发详情重新拉取刷新状态。
3. 切换品牌立即清空旧品牌数据并丢弃慢响应过期请求（`requestSeq` 机制），最终只展示新品牌数据。
4. 接口错误展示 `ErrorState` 并提供 `retry` 重试恢复；空数据展示 `EmptyState`。
5. 提交期间防重复提交（连续点击仅发出一次写请求）。

本地执行结果（Node v22.16.0）：
- `npx tsc --noEmit` → 通过，0 错误。
- `npm run test:unit -- --reporter=basic` → **30 个测试文件全部通过，653/653 用例通过**（含新增 M34 5 项及既有全部工作台/路由/权限测试）。
- `npm run build`（Next.js 生产构建）→ **成功**（`/growth-loop` 页面编译通过）。

---

## 10. 未完成事项与外部依赖

1. **n8n 实例真实运行验证未完成（外部依赖）**：当前仓库 `docker-compose.prod.yml` 与本地环境均无运行中的 n8n 服务。已完成版本化工作流定义、后端触发与回调接口及集成测试；未伪称已在 n8n 平台实际执行。上线前需：
   - 在部署环境提供 n8n 服务并导入 `workflows/n8n/m34/*.json`；
   - 在 n8n 凭证管理中创建名为 `BAGE_N8N_HEADER_AUTH` 的 Header Auth（指向后端 API Key，仅授予必要 `growth.view` / `growth.edit` 权限及限定品牌）；
   - 配置环境变量 `BAGE_BASE_URL`、`BRAND_ID`、`NOTIFICATION_WEBHOOK_URL` 后再激活工作流。
2. **外部平台真实凭证依赖**：端到端测试中外部 LLM 与 WordPress HTTP 边界使用协议替身（遵循任务书“优先真实 PostgreSQL/Redis/FastAPI/Worker，不伪造业务 Service”原则）；生产环境仍需配置真实 WordPress 连接凭据与模型密钥，未审批或连接失败时系统如实返回失败/阻断状态。
3. **Redis 逻辑库隔离**：M34 ARQ Worker 使用全局 `WorkerSettings` 与 Redis 队列，生产部署需确保 ARQ Worker 进程已升级至包含 M34 函数的代码版本（否则 cron 投递的任务无法被旧版 Worker 识别）。代码已在 `WorkerSettings.functions` 与 `cron_jobs` 同时注册并通过 ARQ burst 实测。
4. 未做任何任务书“范围控制”禁止项（无自动批准决策、无跳过内容审批、无未授权发布、无修改 M31 策略或实验预算/流量、无宣布实验胜出）。完成后停止，不启动 M35。

---

## 11. CI 结果与提交记录

CI 工作流：`.github/workflows/ci.yml`，三个 Job 对应任务书名称（GitHub 显示名）：
- Backend Tests → `Backend Tests (pytest)`：独立 `pgvector/pgvector:pg16` + `redis:7` 服务容器运行完整后端 pytest 全量套件
- Frontend Checks → `Frontend Checks (tsc + Vitest + Next build)`：`tsc --noEmit`、全量 Vitest 与 `npm run build`
- Database Migrations → `Database Migrations (Alembic + pgvector)`：Alembic `upgrade head`、`downgrade base`、再次 `upgrade head`

四个检查点的 commit 级 Checks 汇总链接（固定格式，直接对应该 SHA 的全部 CI Job 结果）：

- 基线：`8fddc5ee23076ab529486e535ec31c422e557f8e`（实施前已关闭）
- 功能提交：`53d3d629009753e8966e3597e155b63090907bd3`
  - GitHub Actions CI run `51880548313`：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51880548313
  - Commit Checks：https://github.com/bartluo/Brand-AI-Growth-Engine/commit/53d3d629009753e8966e3597e155b63090907bd3/checks
  - 最终结果：**全部通过（3/3 success）**
    - `Backend Tests (pytest)`：completed / success（6m14s，全量 pytest `1625 passed, 3 skipped`，Job：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51880548313/job/160398633506 ）
    - `Frontend Checks (tsc + Vitest + Next build)`：completed / success（1m11s，Job：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51880548313/job/160398633770 ）
    - `Database Migrations (Alembic + pgvector)`：completed / success（1m4s，含 downgrade base → upgrade head，Job：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51880548313/job/160398633871 ）
- 测试提交：`8328fd7e0feeef2cd5a2f040b382a517dea9e356`
  - GitHub Actions CI run `51880565350`：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51880565350
  - Commit Checks：https://github.com/bartluo/Brand-AI-Growth-Engine/commit/8328fd7e0feeef2cd5a2f040b382a517dea9e356/checks
  - 最终结果：**全部通过（3/3 success）**
    - `Backend Tests (pytest)`：completed / success（6m11s，全量 pytest `1644 passed, 3 skipped`，较功能提交新增 19 个 M34 测试函数并全部在 CI 通过，Job：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51880565350/job/160398685862 ）
    - `Frontend Checks (tsc + Vitest + Next build)`：completed / success（1m15s，Job：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51880565350/job/160398686395 ）
    - `Database Migrations (Alembic + pgvector)`：completed / success（58s，含 downgrade base → upgrade head，Job：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51880565350/job/160398686141 ）
- 报告提交 / 最终 HEAD（本报告所在提交）：
  - Commit Checks（提交后可实时查看三个 Job 结果）：`https://github.com/bartluo/Brand-AI-Growth-Engine/commits/master`（及 master HEAD 对应 commit 的 `/checks` 页面）
  - 预期与验收标准：`Backend Tests`、`Frontend Checks`、`Database Migrations`（对应上述 GitHub 显示名）三 Job 全部 `success`；在报告提交后由 GitHub Actions 实际执行验证，最终 40 位 HEAD SHA、对应 CI run ID 与三 Job 结论在最终交付说明中如实列出（如任一 Job 失败将如实报告失败原因，不宣称通过）。

---

## 12. P4-M34-R1 定点修复记录：复测数据窗口边界与真实零值口径

### 12.1 基线与范围

- 修复前基线 HEAD：`47a950f6135e791b8ff10f8815b84150c949c804`（P4-M34 报告提交）。
- 仅修改 `backend/app/growth_loop/integration.py`、`backend/app/growth_loop/service.py`（序列化新增 `comparison_meta` 字段）、`backend/app/models/growth_loop.py`（`GrowthLoopRetest.comparison_meta` 列）、新增 Alembic 迁移 `0043_growth_loop_retest_comparison_meta.py`、测试文件 `backend/tests/test_p4_m34_growth_loop_integration.py` 与本报告。
- 未修改 M28–M33 任何代码或语义；未改变 M34 人工决策、内容审批、发布审批关口；未改变发布幂等、Worker 租约、fencing、死信恢复语义；未修改 n8n 工作流与前端工作台；未删除或弱化既有测试断言。

### 12.2 R1-01：每日数据窗口归属与去重

- 原问题：`_window_metrics()` 对 `SearchPerformanceDaily` 和 `WebAnalyticsDaily` 使用 `date >= begin.date()` 且 `date <= finish.date()` 两端闭合。时间戳窗口虽满足 `before_end <= after_start`，但交界自然日 `before_end.date()`（等于或落在 `after_start` 所在日）的记录会同时进入前后两个窗口，造成重复计入。
- 每日归属规则（前后窗口完全一致的统一规则）：日记录仅代表一个完整 UTC 自然日，仅当该自然日完整落在时间窗口 `[start, end)` 内才纳入：
  - 首日 `first_date`：`start` 为 UTC 00:00:00（含微秒 0）时取 `start.date()`，否则顺延至 `start.date() + 1 天`（窗口起点当日不完整，不纳入）；
  - 末日上界：`date < finish.date()`（无论 `finish` 是否为 00:00，`finish.date()` 当日均不完整落在 `[start, end)` 内，故不纳入）。
  - 不相交证明：`before` 纳入的日期均 `< before_end.date()`；`after` 纳入的日期均 `>= after_first_date >= after_start.date()`；由窗口合法性校验保证的 `before_end <= after_start` 可得 `before_end.date() <= after_start.date()`，因此 `before` 最大日期严格小于 `after` 最小可能日期，任何一条日记录不可能同时进入两个窗口（交界日要么只进一侧、要么两侧都不进）。
- 精确时间戳数据：`ContentPerformance.published_at` 改为半开区间 `published_at >= begin AND published_at < finish`，首尾相接窗口在边界时刻也不重复计入。
- 粒度限制显式标记：当任一侧窗口起点或终点不是 UTC 自然日 00:00 整点时，标记 `comparison_meta.daily_granularity_limited = true`，并在 `comparison_meta.before_window / after_window` 中记录实际纳入日范围 `daily_first_date / daily_last_date` 与被排除的部分覆盖边界日 `excluded_partial_boundary_dates`。存在该限制时，日粒度无法精确区分交界自然日内的前后变化，结果记为 `data_sufficiency = "limited"`、`outcome = "inconclusive"`（不输出 `observed_improvement`/`observed_regression` 等虚假精确比较），并在 `conclusion` 与 `limitations` 中明确说明限制。
- 保留项：窗口合法性校验（`before_start < before_end`、`after_start < after_end`、`before_end <= after_start`，违反返回 422 `INVALID_RETEST_WINDOW`）与 `CAUSALITY_BOUNDARY` 原文完全保留。

### 12.3 R1-02：真实零值与缺失来源区分

- 原问题：`comparable` 过滤条件包含 `(before != 0 or after != 0)`，前后均为真实 0 的有效观测被错误排除，甚至误判为 `insufficient_data`；部分来源缺失时 `limitations` 只剩缺失说明而丢失外部因素限制说明。
- 修复后区分规则：
  - 有采集记录但值为 0：`_sum_metric` 返回真实 `0`（`content_live_pages` 有行但无 `live` 时也返回真实 `0`），前后均非 `None` 即进入 `comparable` 参与差值计算（例如前后均为 0 得 `no_observed_improvement` 且 `data_sufficiency = "sufficient"`）。`gsc_ctr` 仅在 `impressions = 0` 时按既定口径为 `None`（除零无定义，不记 0），不进入差值比较。
  - 没有任何采集记录：对应指标严格为 `None`（绝不转为 `0`），`sample_sizes` 行数为 `0`，来源写入 `missing_data`；前后没有任何可比指标时返回 `data_sufficiency = "insufficient"`、`outcome = "insufficient_data"`。
  - 部分数据源缺失：按前后两侧都有记录（非 `None`）的实际覆盖指标计算差值与结论；顶层 `missing_data` 为两侧缺失来源排序并集，`comparison_meta.missing_data_by_window` 分别列出前/后窗口缺失来源；`sample_sizes.before / after` 精确记录三来源行数；此时 `data_sufficiency = "limited"`（部分覆盖，不伪装成全来源充分），`conclusion` 明确列出缺失来源未参与比较，`limitations` 同时保留缺失说明与外部因素/非因果限制。

### 12.4 R1-03：复测结论口径与 metric_definitions 支持范围

- 保留全部 5 种结论值：`insufficient_data`、`observed_improvement`、`no_observed_improvement`、`observed_regression`、`inconclusive`；`data_sufficiency` 取值为 `sufficient`（全来源覆盖且边界对齐）、`limited`（部分来源覆盖或存在日粒度边界限制）或 `insufficient`（无可比较指标）。
- 所有结论均继续声明观察性比较、不构成因果证明，且不得将任务完成或内容发布成功解释为增长成功；`data_sources`、品牌隔离、不可变快照触发器与人工复核状态机保持不变。
- 自定义 `metric_definitions` 支持范围：当前计算**只支持内置固定口径指标**（`gsc_clicks`、`gsc_impressions`、`gsc_ctr`、`ga4_sessions`、`content_live_pages`，以及仅作状态快照展示的 `content_status`、`publish_status`）。原实现把用户传入的自定义 `metric_definitions` 原样覆盖保存进 `metric_definitions` 列，造成“自定义口径已参与计算”的误导。
  - 修复后：`metric_definitions` 列只保存本次实际采用的内置口径 `DEFAULT_METRIC_DEFINITIONS`；用户请求传入的自定义定义完整保存在 `comparison_meta.requested_metric_definitions`，并显式记录 `comparison_meta.custom_metric_definitions_applied = false`、`supported_metric_keys`，同时在 `limitations` 中声明自定义定义未参与计算。未引入任何未经验证的新指标。

### 12.5 数据库迁移 `0043`

- 文件：`backend/alembic/versions/0043_growth_loop_retest_comparison_meta.py`（`revision="0043"`, `down_revision="0042"`，单 head `0043`）。
- `upgrade`：为 `growth_loop_retests` 增加 `comparison_meta JSONB NOT NULL DEFAULT '{}'::jsonb`，并 `CREATE OR REPLACE FUNCTION guard_growth_loop_retest_immutable()` 将 `comparison_meta` 纳入不可变快照保护（人工复核字段仍可正常更新）。
- `downgrade`：删除 `comparison_meta` 列并恢复 `0042` 原版的触发器函数体（触发器绑定函数名，自动沿用）。
- 本地全新数据库实测：`alembic upgrade head`（至 `0043`）→ `alembic downgrade base` → `alembic upgrade head`（回到 `0043`）全部成功，单 head `0043`。

### 12.6 新增回归测试（真实 PostgreSQL 记录，不 Mock 复测计算）

在 `backend/tests/test_p4_m34_growth_loop_integration.py` 纯新增 6 个独立测试函数（280 行新增，0 行删除）：

1. `test_r1_01_boundary_day_same_date_not_double_counted`：非整点交界（同日 12:00）与午夜整点相接两种子场景，验证交界日大数值记录不重复计入任何一侧或只计入应属一侧，`sample_sizes` 与日期范围精确。
2. `test_r1_02_real_zero_values_are_valid_observations`：前后窗口均写入 clicks=0、impressions=0、sessions=0 和非 live 的 ContentPerformance 行，四项指标为真实 `0`（非 `None`），`missing_data=[]`，结论 `no_observed_improvement`、`sufficient`。
3. `test_r1_03_no_collection_records_still_insufficient`：无任何采集记录时全部指标为 `None`、行数为 0、`missing_data` 齐全，返回 `insufficient_data`。
4. `test_r1_04_partial_sources_missing_coverage_and_counts`：仅采集 GSC（前窗口 2 行合计 10、后窗口 1 行 25），验证 `missing_data`、`missing_data_by_window`、`sample_sizes` 精确，缺失指标为 `None`，按实际 GSC 覆盖计算且明确标注部分覆盖。
5. `test_r1_05_granularity_limit_blocks_fake_precise_comparison`：非整点边界且完整日数值大涨、交界日有干扰数据时，`daily_granularity_limited=true`、`compared_metrics=[]`、结论为 `inconclusive`（`limited`）并明确写出粒度限制。
6. `test_r1_06_four_outcomes_and_metric_definitions_scope`：分别验证 `observed_improvement`、`observed_regression`、`no_observed_improvement`、混合变化 `inconclusive` 四种结论（均 `sufficient` 且保留非因果/不冒充增长成功声明），并验证自定义 `metric_definitions` 只作元数据留存、未参与计算。

既有测试兼容说明：修复提交中仅将模块级常量 `NOW` 对齐到前一日 UTC 00:00（原本含随机时分秒的非整点窗口夹具对齐到日界），`test_11_12`、`test_13` 等所有既有断言一字未改且继续通过。

### 12.7 本地验证与 CI 实测结果

- 本地真实环境（Docker PostgreSQL `bage-postgres`、Redis `bage-redis`，独立隔离数据库与独立 Redis DB 运行）：
  - M34 专项：修复提交代码树（既有 19 个测试函数）`19 passed`；测试提交完整代码树 25 个测试函数全部通过（含新增 6 个 R1 场景）。
  - 相关模块回归（M34 + M07 WordPress publishing/integration + M08 content workbench + M16 growth execution）：**97 passed, 3 skipped，退出码 0**。
  - 本地全量后端 pytest：**1650 passed, 3 skipped**（19m14s，退出码 0，在全新 `alembic upgrade head` 迁移的独立数据库与独立 Redis DB 上完整执行）
  - 前端：`npx tsc --noEmit` 0 错误；Vitest 30 个文件 **653 passed**；`npm run build` 成功（本次未改前端源码，回归无影响）。
  - Alembic：全新库 `upgrade head → downgrade base → upgrade head` 通过。
- CI 提交与结果（GitHub Actions `.github/workflows/ci.yml`）：

| 提交 | 40 位 SHA | CI Run ID 与链接 | 结果 |
|---|---|---|---|
| R1 修复提交 | `ca6d2cbd8314961600f332228a65f64e85d046d5` | `51883880429`（https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51883880429 ） | **3/3 success**：Backend Tests `1644 passed, 3 skipped`（[Job 160409413229](https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51883880429/job/160409413229)）、Frontend Checks success（[Job 160409412990](https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51883880429/job/160409412990)）、Database Migrations success（[Job 160409413249](https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51883880429/job/160409413249)） |
| R1 测试提交 | `ad01108992a13f6ab3ffaaa4673118cca0934728` | `51884047957`（https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51884047957 ） | **3/3 success**：Backend Tests `1650 passed, 3 skipped`（较修复提交净增 6 个 R1 测试并全部通过，[Job 160409956831](https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51884047957/job/160409956831)）、Frontend Checks success（[Job 160409957016](https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51884047957/job/160409957016)）、Database Migrations success（[Job 160409957236](https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/51884047957/job/160409957236)） |
| R1 报告提交 / 最终 HEAD | 本报告所在提交（自引用哈希无法在文件内写入自身 40 位 SHA） | 提交后对应 master HEAD 的 CI Run（Commit Checks：`https://github.com/bartluo/Brand-AI-Growth-Engine/commit/HEAD/checks` 需替换为实际 SHA，或查看 https://github.com/bartluo/Brand-AI-Growth-Engine/actions/workflows/ci.yml ） | 最终 HEAD 精确 40 位 SHA、CI Run ID 与三 Job `success` 结论由最终交付回复如实列出 |

- R1 完成状态说明：以上修复与测试交付后停止，不启动 M35；是否正式关闭 M34 由负责人验收决定，本节不自行宣布 M34 关闭。
