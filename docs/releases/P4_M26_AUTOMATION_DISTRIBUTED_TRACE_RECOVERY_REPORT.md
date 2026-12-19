# P4-M26 自动化执行端到端追踪与分布式故障恢复验证 — 交付报告

## 一、授权基线

| 项 | 值 |
| --- | --- |
| 授权阶段 | P4-M26 自动化执行端到端追踪与分布式故障恢复验证 |
| 授权基线 | `d594d7d4883ce66df01ffc5c2cb192d2f56a936c` |
| 分支 | `master` |
| 前置阶段 | P4-M25 自动化执行基础设施可观测性与故障恢复工作台（已验收关闭） |
| 实施方式 | 连续实施，按授权范围自主决定技术细节 |

开工核对：`git fetch origin --prune` 后本地 `HEAD` 与 `origin/master` 一致且工作区干净；实施前通读 M25 心跳/队列/Outbox/执行/恢复/测试实现（`backend/app/automation_operations/`、`backend/app/worker/queue.py`、`backend/app/growth_automation/`、`backend/app/automation_governance/`），以实际代码为准。严格限定在 M25 已明确保留的追踪缺口与分布式验证缺口，**未重新审计 M17–M25、未重做 M25、未重复建设运维工作台**。

贯彻核心原则：一个业务触发对应可追踪的执行链路；一次执行结果必须能够被确认；不确定的执行结果绝不盲目重放。

## 二、功能提交

| 提交 | SHA | 说明 |
| --- | --- | --- |
| 功能实现 + 专项测试 | `0e1001d` | M26 全部后端/前端功能、迁移 0033/0034、85 项后端专项测试与前端测试 |
| 定点修复 1 | `008c4d5` | `TraceContext.derive` 传参、ARQ Job 对象/字符串兼容、追踪表品牌级联删除 |
| 定点修复 2 | `2a33b83` | 品牌固定 UUID + 逐测试重建、Mock Job ID 全局唯一、节点原始 kind 文案 |
| 定点修复 3 | `4cbf82c` | `derive(outbox_event_id)`、过期租约阈值、pending 状态断言、UNCERTAIN 禁止直投 |
| 定点修复 4 | `98d729e` | 租约过期改为 1 小时、pending 领取状态断言修正 |
| 定点修复 5（功能最终 HEAD） | `4508f66` | 子进程使用 tracker 注册实例以写入 `worker_instance_id` |
| 交付报告 | 见最终 HEAD（本文件所在提交） | 本报告 |

改动范围（基线→功能 HEAD）：23 个文件，+4827 / −171 行。未删除、跳过或降低任何既有测试断言。

## 三、迁移版本

| 项 | 值 |
| --- | --- |
| 新增迁移 | `0033_automation_trace_recovery.py`、`0034_trace_tables_brand_cascade.py` |
| revision / down_revision | `0033` ← `0032`；`0034` ← `0033` |
| 迁移链 | 线性，单一 head `0034`（`alembic heads` 仅输出 `0034 (head)`） |
| 历史迁移 | 未修改任何既有迁移文件 |

- `0033`：新增追踪上下文表、ARQ Job 记录表、执行节点关联列，为执行链路持久化提供载体。
- `0034`：定点修复——把 `automation_trace_contexts.brand_id` 与 `automation_job_records.brand_id` 的外键改为 `ON DELETE CASCADE`。这两类为可观测性记录，不应阻塞品牌删除（既有大量业务/测试流程依赖品牌可删除）；`downgrade()` 恢复 `RESTRICT`。

CI Database Migrations Job 实测：单 head 断言、全新库 `upgrade head`、`current` 校验、重复 `upgrade head` 幂等、`downgrade base`、`upgrade head` 再次升级全部通过。

## 四、新增/扩展 API

前缀：`/api/v1/growth-automation/operations`。全部端点强制品牌隔离（`resolve_brand`）与 RBAC（VIEW 用 `content.view`、EDIT 用 `content.edit`），写操作服务端二次校验。Trace ID 仅作检索维度，不作为授权凭据，跨域走品牌隔离校验。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/traces/{trace_id}` | 端到端链路详情（M26-03 扩展）：原始触发→Outbox→ARQ 入队→Worker 领取/执行→M17 run→M16 任务→M24 治理 run→重试/恢复，含节点状态、时间、ID、失败原因、缺失环节与可验证性 |
| GET | `/links/search` | M26-07 运维检索：按 Trace ID / ARQ Job ID / Outbox Event ID / Worker 实例 / 业务实体 ID 组合筛选，返回关联 job 记录、事件、run、上下文、worker、不确定记录与计数 |
| GET | `/job-records/{record_id}` | 单个 Job 记录详情 |
| POST | `/job-records/{record_id}/reconcile` | 用可验证 ARQ Job ID 核对不确定记录，收敛为明确终态（需 `content.edit`） |
| POST | `/job-records/{record_id}/confirm` | 核对不可得时的人工确认（需 `content.edit`，必填理由），转终态后才允许新 Job |

M25 既有端点（overview/workers/queues/outbox/failures/dead-letters/recovery-history/retry/resolve）全部保留，指标口径未改动。

## 五、数据模型与 Trace Context 设计

### 5.1 新增表（M26-01 / M26-02）

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `automation_trace_contexts` | 统一追踪上下文，贯穿业务事件→Outbox→ARQ→Worker | `trace_id` / `correlation_id` / `causation_id` / `outbox_event_id` / `arq_job_id` / `worker_instance_id` / `business_entity_type` / `business_entity_id` / `idempotency_key` / `brand_id` |
| `automation_job_records` | ARQ Job 生命周期与入队取证 | `brand_id` / `trace_id` / `job_name` / `enqueue_token` / `arq_job_id`（唯一）/ `state` / `business_entity_type` / `business_entity_id` / `outbox_event_id` / `correlation_id` / `causation_id` / `idempotency_key` / `replaces_job_record_id` / 时间/原因字段 |

关键约束：`arq_job_id` 唯一、`enqueue_token` 唯一，保证一次入队对应唯一记录；`replaces_job_record_id` 表达重试/恢复时“新 Job 替代旧 Job”的因果，不覆盖原始 trace。

### 5.2 Trace Context 传递（M26-01）

- 统一字段：`trace_id`、`correlation_id`、`causation_id`、`outbox_event_id`、`arq_job_id`、`worker_instance_id`、`business_entity_type`、`business_entity_id`、`idempotency_key`。
- 业务事件产生时写入真实 `trace_id`，随 Outbox 事件、ARQ 入队参数（`_JOB_SIGNED_FIELDS` 纳入签名并校验有效期）、Worker 执行上下文一路传递；Worker 恢复上下文时不伪造字段。
- `TraceContext.derive()` 支持派生子上下文（causation / outbox_event_id / 业务实体 / 幂等键），**始终保留原始 `trace_id`**；子任务可派生 causation，绝不覆盖根 trace。
- 真实关联：M17 run、M16 执行任务、M24 治理 run 均带实际 trace 字段；无根据标题/创建人/时间做近似推断；无法关联的节点明确标记为未关联；历史数据无追踪字段时明确显示“历史链路不完整”，不伪造补齐。
- 上下文禁止写入凭证、完整请求体或敏感业务数据，仅保留定位级标识。

## 六、ARQ Job ID 持久化与不确定恢复（M26-02）

核心事实：Redis 与 PostgreSQL 之间无分布式事务。因此不假定“Redis Job 存在＝业务成功”，也不假定“数据库有记录＝ARQ 已执行”。

- 入队时先以 `enqueue_token` 落一条 `PENDING` Job 记录，再入队；ARQ 返回后写回真实 `arq_job_id`（兼容 ARQ 返回 Job 对象或原始字符串两种路径）。重复入队由幂等键与唯一约束拦截，不产生重复业务动作。
- 写回 Job ID 前进程中断 → 记录置 `UNCERTAIN`，**不可直接重试入队**；只有两条收敛路径：
  1. `reconcile_job` 用可核对的真实 ARQ Job ID 收敛为 `ENQUEUED`；
  2. 核对不可得时 `confirm_manually`（必填理由）转人工确认终态（如 `ABANDONED`）。
  只有进入终态（或 `ENQUEUE_FAILED`）后，`register_enqueue` 才允许创建新 Job，且用 `replaces_job_record_id` 记录替代关系。
- 跨会话写入走独立 session；Worker 侧 `mark_started` / `mark_finished` 以真实 `arq_job_id` 定位记录，记录最终状态、worker 实例、错误原因。
- DB 持久化失败时保留可恢复证据（token/状态/原因），供重启后按 trace/token 核对，而非盲目重投。

## 七、Fencing 与并发执行权（M26-06）

- M17 `claim_runs` 使用 `SELECT ... FOR UPDATE SKIP LOCKED` 领取，领取即递增 `fencing_token`（单调递增）、写新 `lease_token` 与 `worker_instance_id`，领取事务提交后执行走独立事务。
- `verify_fencing` / `verify_fencing_locked` 在执行写入前校验执行权；`execute_run` 遇过期 token 返回 `lease_lost / fencing_token_stale`，旧 Worker 恢复后无法继续写入。
- 租约续期、完成、失败、释放均校验持有者；`_mark_run_crash` 带 fencing token，旧 Worker 的崩溃回调不得释放新执行者的租约。
- 并发恢复不可能产生两个有效执行者：回收领取递增 token，旧 token 立即失效；以真实并发测试证明。

## 八、多进程 Worker 与故障注入验证（M26-04 / M26-05）

全部测试使用真实 PostgreSQL 与 Redis（CI service container），**不以 Mock 替代多 Worker 竞争**。多进程测试脚本由 `subprocess.Popen` 启动两个独立 Python 进程，各自 `worker.get_tracker().register()` 登记独立实例，经文件栅栏同时起跑，通过真实数据库行锁（SKIP LOCKED）竞争同一任务。

并发/恢复专项（test_34–test_47）覆盖：同时启动竞争唯一领取、落败 Worker 不重复执行、独立心跳、重启新实例 ID、不继承旧租约、过期租约回收执行、执行中不得重复领取、并发重试不产生重复业务任务、领取递增 fencing token 且旧 token 失效。

故障注入 A–F（真实事务与持久化数据）：

| 场景 | 测试 | 注入方式与验证结果 |
| --- | --- | --- |
| A 事件已提交未入队 | `test_48` | 事件带 `trace_id` 提交为 pending；模拟调度重启后按唯一 `dedup_key` 重新发现该事件，trace 不变、业务动作不重复（count=1） |
| B 已入队但 Job ID 未持久化 | `test_49` | 记录置 `UNCERTAIN` → `reconcile_job(None)` 要求人工、`register_enqueue` 被拒；用可验证 ARQ Job ID 核对后收敛 `ENQUEUED`，全程不盲目重投 |
| C 已领取未开始执行 | `test_50` | 过期租约回收，fencing token 递增、lease 更换；旧 Worker `execute_run(old)` 返回 `lease_lost` |
| D 业务动作完成但回执未落库 | `test_51` | 回执未提交即回滚→重做业务动作；回执持久化后再次执行命中幂等，不再调用业务动作（M16 不重复） |
| E 回执已落库 Worker 未确认 | `test_52` | 按真实 `arq_job_id` 识别“已 started 未 finished”，链路可收敛；`mark_finished` 后转 `SUCCEEDED`，不重复执行 |
| F Worker 执行中被强杀 | `test_53` | 心跳过期判 `stale` + 租约过期回收；旧 token fencing 失效，旧 Worker 崩溃回调不得释放新执行者租约 |

历史链路、未关联标记、失败原因、M16/M24 关联等由 test_57–test_64 覆盖（含“未知 hex 不虚构节点”“M24 暂停计划不被链路查询误恢复”）。

## 九、运维展示（M26-07）

`GrowthAutomationOperationsPanel.tsx` 在 M25 工作台内扩展，不重建工作台、不改 M25 指标：

- 新增链路检索区：Trace ID / ARQ Job ID / Outbox Event ID / Worker 实例 / 业务实体 ID 组合查询，展示命中计数与无结果提示。
- 不确定记录区：展示 `UNCERTAIN` 记录并提供核对/人工确认动作（理由必填、viewer 禁用）。
- 链路详情展示：节点同时显示中文标签与原始 kind（兼容 M25 断言），含 flags、失败原因、未关联提示、重试时间线、恢复动作与结果。

## 十、测试结果

| 项目 | 结果 |
| --- | --- |
| M26 后端专项测试 | **85 项**（`tests/test_p4_m26_trace_distributed_recovery.py`），全部通过 |
| 后端全量测试 | **1321 passed, 3 skipped, 61 warnings**（253.66s），CI 实测 |
| 前端 Vitest | **24 个测试文件、571 项测试全部通过** |
| TypeScript 类型检查 | `tsc --noEmit` 通过 |
| Next.js 生产构建 | `next build` 通过 |
| Alembic 迁移 | 单 head `0034`；全新升级/重复升级/降级到 base/再升级全部通过 |
| CI 三个 Job | Backend Tests ✅ / Frontend Checks ✅ / Database Migrations ✅ |

CI 实测依据：GitHub Actions run `50466014232`，head SHA `4508f66f5236907238c711c765d98e3f8f92444e`，`status=completed`、`conclusion=success`，三个 Job 结论均为 `success`。以 `gh run watch --exit-status`（退出码 0）与逐 Job 结论为准，未将 running/queued 报告为成功。

说明：本地环境无可用 PostgreSQL/Redis（5432/6379 拒连、Docker/WSL2 不可用），本地 Vitest 在 setup 收集阶段失败（既存环境问题，CI 正常）；真实数据库/多进程并发/迁移可逆性均以 CI 真实 service container 结果为准。

## 十一、安全与边界

- 所有追踪/核对/恢复端点强制品牌隔离 + RBAC；Trace ID 不是授权凭据，禁止跨品牌读取链路。
- 不重试已确认成功的执行；不绕过 M17 幂等、M18/M23/M24 治理；不自动改动规则/参数/预算/发布；不触发广告花费或扣费；不执行用户代码。
- 不确定结果进入人工确认，不盲目重放；Redis Job 存在与 DB 记录存在均不被单独当作业务成功依据。

## 十二、未验证项

- 本地无真实 PG/Redis，未能在本机复跑多进程并发；已由 CI 真实服务容器验证，结论如第十节。
- 无新增外部 MQ；未引入跨 Redis/PostgreSQL 的分布式事务（设计上明确回避，以取证 + 核对 + 人工确认收敛）。

## 十三、最终 HEAD

| 项 | 值 |
| --- | --- |
| 功能最终 HEAD | `4508f66f5236907238c711c765d98e3f8f92444e` |
| CI run | `50466014232` |
| 三 Job 结论 | Backend Tests / Frontend Checks / Database Migrations 均 `success` |
| 交付报告提交 | 见本文件所在提交（报告推送后最终 HEAD 对应同一 CI 成功状态） |

以上功能与汇报均已完成，等待负责人验收。
