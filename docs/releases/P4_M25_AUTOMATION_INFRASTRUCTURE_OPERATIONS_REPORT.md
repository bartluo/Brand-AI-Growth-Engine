# P4-M25 自动化执行基础设施可观测性与故障恢复工作台 — 交付报告

## 一、授权基线

| 项 | 值 |
| --- | --- |
| 授权阶段 | P4-M25 自动化执行基础设施可观测性与故障恢复工作台 |
| 授权基线 | `19cb30e4a1bcaf443d600b507ee435e4577255ec` |
| 分支 | `master` |
| 前置阶段 | P4-M24 治理预警自动巡检与通知闭环（已验收关闭） |
| 实施方式 | 连续实施，按授权范围自主决定技术细节 |

开工核对：`git fetch origin --prune` 后本地 `HEAD` 与 `origin/master` 一致且工作区干净；实施前通读了 ARQ Worker（`backend/app/worker/queue.py`）、Outbox（`backend/app/outbox/`）、M17 自动化执行（`backend/app/automation/`）、M16 执行任务、M24 治理巡检（`backend/app/automation_governance/`）相关代码，以实际代码为准，未沿用历史报告结论。

## 二、功能提交

| 提交 | SHA | 说明 |
| --- | --- | --- |
| 功能实现 + 专项测试 | `eb35f1b` | M25 全部后端/前端功能与 66 项后端专项测试、17 项前端测试 |
| 定点修复 1 | `94f8152` | 链路恢复审计查询、幂等键测试构造、授权幂等、巡检计划必填字段 |
| 定点修复 2 | `d2d1ca9` | 前端测试断言与真实渲染文案对齐 |
| 交付报告 | 见最终 HEAD（本文件所在提交） | 本报告 |

## 三、迁移版本

| 项 | 值 |
| --- | --- |
| 新增迁移 | `0032_automation_operations.py` |
| revision / down_revision | `0032` / `0031` |
| 迁移链 | 线性，单一 head `0032`（`alembic heads` 仅输出一个） |
| 历史迁移 | 未修改任何既有迁移文件 |

迁移内容：

- `worker_heartbeats`：Worker 运行实例心跳，唯一约束 `uq_worker_heartbeats_instance(instance_id)` 保证同一实例重复上报不产生重复记录；索引支撑按状态与最后心跳排序查询。
- `automation_recovery_actions`：人工恢复动作审计，索引 `brand` / `entity` / `trace` 支撑按品牌、实体、链路检索。

未新增任何统计类表：队列、Outbox、失败、死信、超时、租约全部由既有实体实时派生，避免重复持久化可派生数据。

## 四、新增 API

前缀：`/api/v1/growth-automation/operations`。全部端点强制品牌隔离（`resolve_brand`）与 RBAC（`content.view` / `content.edit`），写操作服务端二次校验。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/overview` | 基础设施健康概览（等级 + 证据 + 各实体快照 + 采集完整性） |
| GET | `/workers` | Worker 列表与状态汇总（在线/疑似失联/已停止） |
| GET | `/workers/{worker_id}` | 单 Worker 详情，不存在返回 404 `WORKER_NOT_FOUND` |
| GET | `/queues` | 队列健康，按 `entities` 分实体统计 + `timeouts`，无总量聚合字段 |
| GET | `/outbox` | Outbox 投递统计 + 最近投递失败 |
| GET | `/outbox/{event_id}` | 单事件投递状态与业务实体定位 |
| GET | `/failures` | 失败任务列表（含可重试性分类、恢复状态）+ `permissions` |
| GET | `/failures/{failure_id}` | 失败详情 + 执行链路 |
| GET | `/dead-letters` | 死信任务列表 + `permissions` |
| GET | `/dead-letters/{failure_id}` | 死信详情 |
| GET | `/traces/{trace_id}` | 执行链路追踪，无法关联时明确标记 |
| GET | `/recovery-history` | 恢复操作历史 |
| POST | `/failures/{failure_id}/retry` | 安全重试（需 `content.edit`） |
| POST | `/failures/{failure_id}/resolve` | 人工处置：`mark_recovered` / `mark_permanently_failed` / `ignore` |

未重复建设 M19（业务运行分析）、M23（治理问题管理）、M24（巡检计划与通知中心）任何 API。

## 五、数据模型变化

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `worker_heartbeats` | Worker 运行实例与心跳 | `instance_id`(唯一) / `hostname` / `pid` / `queue_name` / `status` / `started_at` / `last_heartbeat_at` / `last_activity_at` / `stopped_at` / `jobs_started` / `jobs_succeeded` / `jobs_failed` / `last_error` |
| `automation_recovery_actions` | 人工恢复审计 | `brand_id` / `entity_type` / `entity_id` / `trace_id` / `action` / `status_before` / `status_after` / `result` / `reason` / `operator_user_id` / `created_at` |

复用（未改动结构）：ARQ 队列、Outbox 事件、`GrowthAutomationRun`、`GrowthExecutionTask`、`GovernanceScheduleRun`、既有审计记录。

## 六、Worker 与 Outbox 实现说明

### 6.1 Worker 心跳（M25-01）

- 实例标识：`host:pid:boot`，进程启动随机段区分同一主机上的多次重启，重启后自然形成新实例记录，旧实例保持 `stopped` 或按心跳过期判为 `stale`，不会被误判在线。
- 心跳写入：`register_worker` 使用 PostgreSQL `INSERT ... ON CONFLICT(instance_id) DO UPDATE` 幂等 upsert，多进程/多实例并发上报不产生重复记录。
- 采集钩子接入 `WorkerSettings`：`on_startup` 注册并开始心跳，`on_shutdown` 标记停止，`after_job_end` 累计执行/成功/失败计数与最近错误；`cron(..., second={0,15,30,45})` 周期心跳，避免仅靠任务结束才更新。
- 状态判定：`evaluate_worker_state(status, last_heartbeat_at, stopped_at, now, stale_seconds)`，`now` 取服务端数据库时间（`select(now())`），不使用浏览器时间；心跳超过 `HEARTBEAT_STALE_SECONDS=120` 判为 `stale`，`stopped_at` 非空优先判为 `stopped`。

### 6.2 队列健康（M25-02）

- 五类实体分别统计，不求和：`entities.arq_queue`（ARQ 等待与按函数积压、等待分布 `<1m / 1m–5m / 5m–30m / >30m`、最早入队时间与等待秒数）、`entities.outbox_events`、`entities.automation_runs`（M17）、`entities.governance_runs`（M24），M16 执行任务经运行记录关联统计。
- Redis 不可达时返回 `{"status": "unavailable", "reason": ...}`，不返回零值。
- `timeouts` 由 `collect_stale_runs` 提供：自动化运行与巡检运行的 `stale_running`（阈值 900s）与 `lease_expired`（租约 300s），Outbox 认领租约过期单独计数。

### 6.3 Outbox 投递监控（M25-03）

- 完全复用既有 Outbox 实现，未改变事务一致性、认领租约（`EVENT_CLAIM_LEASE_SECONDS=300`）、幂等与最大重试（`EVENT_MAX_ATTEMPTS=3`）语义。
- 统计：`total/pending/claimed/delivered/skipped/failed`、`max_wait_seconds`、`retry_distribution{"0","1","2","3+"}`、`over_retry_limit`、`by_event_type`。
- 最近失败按事件类型、`object_type/object_id`、`dedup_key`、`retry_count`、`last_error` 输出，可直接定位业务实体。
- 未提供任何删除事件或强制清理积压的能力；积压只能通过正常投递消化。

## 七、恢复机制与安全边界

### 7.1 失败分类（M25-04）

`_classify_automation_run` 输出明确分类与原因，前端与 API 共用：

| 分类 | 含义 | 是否允许重试 |
| --- | --- | --- |
| `retryable` | 可安全重试 | 是 |
| `not_retryable` | 校验/权限/业务类失败 | 否 |
| `manual_review` | 已超重试次数或需人工确认 | 否，转人工确认 |
| `already_succeeded` | 已成功，禁止重复执行 | 否 |
| `in_progress` | 正在执行，禁止重复领取 | 否 |
| `lease_active` | 租约有效 | 否 |
| `cancelled` / `unknown` | 已取消 / 无法判定 | 否 |

恢复状态枚举：`pending_review`、`retry_eligible`、`retrying`、`recovered`、`permanently_failed`、`ignored`，与既有实体状态机不冲突。

### 7.2 安全重试（M25-05）

重试按固定顺序前置校验，任一不满足即以 409 + 明确错误码拒绝并写入 `result=rejected` 审计：

1. `ALREADY_SUCCEEDED` — 原任务已成功。
2. `RUN_IN_PROGRESS` — 存在正在执行的实例。
3. `LEASE_ACTIVE` — 租约仍有效。
4. `RUN_NOT_RETRYABLE` — 失败类别不可重试。
5. `MANUAL_CONFIRM_REQUIRED` — 人工复核任务且已有重试，结果无法确认，进入人工确认流程。
6. `IDEMPOTENT_KEY_CONFLICT` — 幂等键已被成功记录占用（数据库唯一索引在写入层同样拦截）。
7. `PRECONDITION_FAILED` — 复用 `dispatcher.check_preconditions`，业务实体当前不允许执行。
8. `SCHEDULE_PAUSED` — M24 巡检计划非 `active`。

通过后复用既有安全入口，不另建执行路径：

- M17：`dispatcher.manual_retry(db, run_id, actor, reason)`，仅 `failed/manual_review` 可回 `pending`，内部走 `transition(..., action="manual_retry")` 并重置 `retry_count`，不会新建 M16 任务或 M17 动作。
- M24：`queries.retry_run(db, auth, run_id, actor)`，内部已校验 `failed/abandoned` 与计划 `active`。

每次操作写入独立 `AutomationRecoveryAction` 记录，包含操作人、原因、时间、结果、状态前后值；前端按钮仅在后端返回 `permissions.can_retry` 为真且当前身份具备编辑权限时展示，服务端仍独立校验。

### 7.3 执行链路追踪（M25-06）

`build_trace` 仅按强引用关联：Outbox 事件 ID → 自动化运行 → 巡检执行 → 执行任务（经 `runs.execution_task_id` 反查）。输出 `nodes`、`links`（业务实体、`worker_id` 及其关联性、`arq_job_id`、幂等键、执行任务）、`attempts`、起止时间、最终状态、恢复动作。

缺失关联时如实标记：ARQ job id 因现有执行模型未持久化而标记未关联；trace_id 未命中任何记录时返回 `linked=false` 与“未找到与该 trace_id 关联的执行记录（不通过标题/创建人/时间猜测关联）”。

### 7.4 健康概览（M25-07）

判定顺序：存在不可用采集项 → `unavailable`；存在 critical 证据 → `critical`；存在降级证据 → `degraded`；否则 `healthy`。每条结论附带 `evidence` 文本与 `data_collection`（database / redis / workers），数据不可用时不会显示为 `healthy`。

### 7.5 禁止事项核对

本阶段未实现任何修改规则、启停/发布规则、批准内容、修改预算、投放广告、扣款、执行用户代码的能力；恢复入口不绕过 M18 仿真与安全发布、M23 治理状态机、M24 巡检暂停状态；不提供 Outbox 无条件重放或删除事件清理积压；不重试已成功业务动作；运维身份同样经过品牌隔离与 RBAC。

## 八、前端运维工作台（M25-08）

- 页面：`/growth-automation/operations`（`GrowthAutomationOperationsPanel` + `page.tsx`），侧边导航「执行运维工作台」入口。
- 区域：健康总览与证据、数据采集完整性、Worker 状态与心跳、队列积压、Outbox 投递统计与最近失败、失败任务列表、死信任务、执行链路详情、人工重试与处置、恢复操作历史。
- 全部数据来自真实 API（`/api/v1/growth-automation/operations/*`），无 Mock 数据。
- 权限：按钮依据后端 `permissions` 载荷与当前身份编辑权限双重判断，只读时展示“当前身份仅可查看，恢复操作需编辑权限（服务端同样会校验）”。
- 数据不可用时展示 unavailable 原因与采集状态，不展示为健康。

## 九、专项测试结果

后端专项：`backend/tests/test_p4_m25_automation_operations.py`，**66 项**，真实 PostgreSQL + Redis（CI 服务容器），全部通过。

覆盖：Worker 心跳更新/重复上报/多实例/过期识别/重启识别/停止/计数；队列口径与 unavailable；Outbox 待投递/已投递/失败/最大等待/重试分布/超上限/按类型；死信识别；超时与租约过期；失败分类；重试权限检查；跨品牌访问拒绝；只读角色禁止恢复；已成功任务禁止重试；执行中禁止领取；幂等键唯一约束；重试后任务唯一性；不重复创建 M16 任务；不重复产生 M17 动作；Worker 中断后恢复；回执提交失败后安全恢复；恢复操作审计；链路关联与无法关联标记；数据不可用时不显示健康；M17–M24 常量与 API 存活回归；无危险端点。

前端专项：`frontend/src/app/growth-automation/__tests__/growth-automation-operations.page.test.tsx`，**17 项**，全部通过。

## 十、后端全量测试结果

```
1236 passed, 3 skipped, 61 warnings in 298.60s (0:04:58)
```

（CI Job `Backend Tests (pytest)`，串行执行）

## 十一、前端测试结果

```
Test Files  24 passed (24)
Tests       558 passed (558)
```

其中 M25 工作台 17 项通过。

## 十二、TypeScript 结果

`tsc` 通过（CI Job `Frontend Checks (tsc + Vitest + Next build)`，无类型错误）。

## 十三、Next.js 构建结果

生产构建通过，页面清单正常输出，`/growth-automation/operations` 参与构建无报错。

## 十四、Alembic 验证结果

| 验证项 | 结果 |
| --- | --- |
| 单一 head | `alembic heads` 仅 `0032` |
| 全链 fresh upgrade | CI `Database Migrations (Alembic + pgvector)` 从基线逐级升级至 `0032` 成功 |
| 测试库 upgrade | 日志确认 `Running upgrade 0031 -> 0032, P4-M25 自动化执行基础设施可观测与故障恢复` |
| 重复 upgrade | 迁移 Job 通过（幂等无副作用） |
| downgrade / re-upgrade | 迁移 Job 通过 |

## 十五、CI 真实结果

| 项 | 值 |
| --- | --- |
| 功能提交 CI Run ID | `50452488280` |
| 功能提交 | `d2d1ca9` |
| Job `Backend Tests (pytest)` | success |
| Job `Database Migrations (Alembic + pgvector)` | success |
| Job `Frontend Checks (tsc + Vitest + Next build)` | success |

| 项 | 值 |
| --- | --- |
| 报告提交 CI Run ID | `50453301023` |
| 报告提交 | `b2d2a61b7c4623b02a052ebe84c163d7856b8ae8` |
| Job `Backend Tests (pytest)` | success |
| Job `Database Migrations (Alembic + pgvector)` | success |
| Job `Frontend Checks (tsc + Vitest + Next build)` | success |

说明：首次功能提交（Run `50450749328`）后端 8 项失败、第二次（Run `50451703577`）前端 2 项失败，均已定点修复后重跑，最终 Run `50452488280` 三个 Job 全部 success。未删除、跳过测试或降低断言。

## 十六、未验证事项

1. 本地环境无可用 PostgreSQL/Redis 与 Node 工具链，全部专项、全量、tsc 与构建验证均在 CI 完成，本地未独立复跑。
2. ARQ job id 未持久化，链路追踪中该项如实标记为未关联；如需补齐需扩展执行模型，本阶段未改动。
3. Outbox 事件表无 `trace_id`，链路以事件 ID 为起点关联，跨事件链路的端到端串接范围受现有模型约束。
4. 真实多机多进程 Worker 的心跳行为仅在测试中模拟多实例，未在真实多节点部署压测。

## 十七、最终 HEAD

| 提交 | 内容 | CI Run | 结果 |
| --- | --- | --- | --- |
| `eb35f1b` | 功能实现 + 66 项后端专项 + 17 项前端测试 | `50450749328` | 后端 8 项失败（已修） |
| `94f8152` | 定点修复后端测试构造与链路审计查询 | `50451703577` | 前端 2 项失败（已修） |
| `d2d1ca9` | 对齐前端测试断言与真实渲染文案 | `50452488280` | 三 Job 全部 success |
| `b2d2a61` | 交付报告 | `50453301023` | 三 Job 全部 success |
| `459a566` | 报告补充 CI 编号与最终 SHA | `50454503408` | 三 Job 全部 success |

最终 HEAD：`459a566a00c2d08750f8b48d267a665b974f4bdf`，对应 CI Run `50454503408`，`Backend Tests (pytest)` / `Database Migrations (Alembic + pgvector)` / `Frontend Checks (tsc + Vitest + Next build)` 三个 Job 均为 success。

本文件为交付报告，后续仅对报告正文的说明性更新不影响上述代码与测试状态。
