# P4-M27 自动化执行容量治理与弹性调度交付报告

## 1. 授权基线

- 仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 分支：`master`
- 授权基线：`8cebb80f74282bc20722aacb8d23e605d5d1de01`
- 前置阶段：P4-M17 至 P4-M26（均已验收关闭，本阶段未重做、未重构、未削弱其安全边界）
- 本阶段严格遵守：不删除业务任务、不把未执行任务标记为成功、不绕过 M17 状态机、M18 安全发布、M23 治理、M24 暂停、M26 fencing/租约与人工确认流程。

## 2. 实际功能提交

功能实现基线与后续 CI 定点修复提交（均已在 `master`）：

| 提交 | 说明 |
| --- | --- |
| `6bf5743` | `feat(P4-M27): automation capacity governance and elastic scheduling` |
| `b77a109` | `fix(P4-M27): CI test fixtures and frontend EmptyState props` |
| `37af15b` | `fix(P4-M27): CI backend isolation and scheduling tests` |
| `0c31d86` | `fix(P4-M27): policy version resolution and stress test data` |
| `85069a5` | `fix(P4-M27): enforce leased concurrency and latest policy state` |
| `f27a940` | `test(P4-M27): scope distributed assertions to created runs` |
| `25d4b86` | `test(P4-M27): isolate distributed scheduler test database` |
| `b10ceb3` | `test(P4-M27): assert lease state and valid dead-letter status` |

代码变更共 19 个文件、约 4309 行新增。未删除任何 M17–M26 历史字段、表、接口或测试。

## 3. 新增数据模型和迁移

新增 Alembic 迁移：[0035_capacity_governance.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/alembic/versions/0035_capacity_governance.py)，`revision = "0035"`，`down_revision = "0034"`，保持单一 head。

新增表：

- `automation_capacity_policies`：作用域（global/brand/queue/worker）、`scope_key`、JSONB 配置、版本号、启用状态、创建人/时间；唯一约束 `(scope, scope_key, version)`。
- `automation_capacity_snapshots`：真实运行指标快照、压力状态、采集时间。
- `automation_capacity_events`：容量保护/恢复/入队决策审计事件。
- `automation_scheduling_decisions`：品牌/队列/任务调度决策审计。

扩展：

- `worker_heartbeats` 增加 `max_concurrency`、`current_concurrency`、`window_succeeded`、`window_failed`、`window_started_at`、`last_job_duration_seconds`。
- `growth_automation_runs` 增加 `eligible_at`，用于安全延迟；延迟任务保持 `pending`，不删除、不伪造成成功。

ORM 模型见 [capacity_governance.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/capacity_governance.py)。

迁移验证：全新库 upgrade、重复 upgrade、downgrade 到 base、再次 upgrade 均通过（Database Migrations Job）。

## 4. API 清单

统一前缀 `/api/v1/growth-automation/operations`，读接口使用 VIEW 权限依赖，写接口使用 EDIT 权限依赖：

- `GET /capacity/overview`
- `GET /capacity/brands`
- `GET /capacity/workers`
- `GET /capacity/trends`
- `GET /capacity/retries`
- `GET /capacity/policies`
- `POST /capacity/policies`
- `PUT /capacity/policies/{policy_id}`
- `POST /capacity/policies/{policy_id}/enable`
- `POST /capacity/policies/{policy_id}/disable`
- `GET /capacity/policies/{policy_id}/versions`
- `POST /capacity/policies/{policy_id}/restore`
- `GET /capacity/protection-events`

接口实现见 [growth_automation_operations.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/growth_automation_operations.py)。

## 5. 前端功能清单

在现有 `/growth-automation/operations` 工作台内新增容量治理区域（未新建独立工作台），见 [GrowthAutomationOperationsPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/growth-automation/operations/GrowthAutomationOperationsPanel.tsx)：

- 全局容量总览：队列总量、执行中/待执行任务、Worker 总数与健康数、可用容量、使用率、压力状态。
- 品牌容量分析、重试资源分析、Worker 分析表、容量趋势。
- 容量策略查询/创建/修改/启停/版本历史/恢复，审计记录展示。
- 自动保护记录：触发原因、时间、受影响品牌与队列、措施、恢复条件与结果。
- 全部数据来自真实 API；包含加载、空状态、错误状态与手动刷新；支持筛选与分页控件沿用工作台既有能力。
- 新增 2 项前端测试，验证真实 API 数据渲染与策略创建请求。

## 6. 容量策略设计

策略实现见 [policies.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/automation_capacity/policies.py)：

- 采用 append-only 版本模型：启用、停用、恢复历史配置均追加新版本，不改写历史任务，也不改写旧版本行。
- 支持全局、品牌、队列、Worker 四类作用域；参数包含并发上限、队列长度上限、入队速率、品牌待执行上限、优先级、重试资源占比、高低水位与恢复连续次数。
- 修改时做参数合法性校验；每次变更记录操作人与审计事件。
- 只认最新版本；最新版本停用时回退默认/上层策略，避免使用旧启用版本的过期配置。
- 历史版本 ID 可安全传入启停/恢复接口，内部解析为当前有效版本。

## 7. 多品牌公平调度机制

调度实现见 [scheduler.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/automation_capacity/scheduler.py)：

- 品牌配额为 `max(0, 品牌并发上限 - 已运行数 - 已领取未运行状态数)`；M17 对 `pending` 只写租约不改状态，因此leased pending 同样计入占用，避免多进程超额领取。
- 加权轮转分配：高优先级品牌获得更多轮次，但低优先级品牌不会被饿死；品牌达到自身上限不影响其他品牌。
- 跨进程使用 PostgreSQL 事务级 advisory lock（品牌维度、63 位 key）保护运行数判定；领取仍使用 M17 的 `FOR UPDATE SKIP LOCKED`。
- `governed_claim_runs` 保留 `claim_fn` 注入点，默认调用 M17 `claim_runs`，不绕过 M24 暂停、M26 fencing/租约。
- 调度决策逐条写入审计表。

## 8. 过载保护和恢复机制

指标与压力判断见 [metrics.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/automation_capacity/metrics.py)，保护逻辑见 [protection.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/automation_capacity/protection.py)：

- 基于真实 run/event/job_record/heartbeat 数据统计 pending、running、retrying、failed、dead-letter、等待时长、执行时长、入队/消费速率、积压趋势。
- 压力状态：`normal`、`elevated`、`overloaded`、`recovering`、`unavailable`；使用高/低水位与连续恢复次数（`recover_streak`）抑制状态抖动。
- 过载时暂停向过载队列分配新任务、限制超额品牌领取、隔离重试资源；允许延迟的任务通过设置 `eligible_at` 安全延后，不允许延迟的任务返回 `CAPACITY_INSUFFICIENT`（HTTP 503）。
- 容量变化、保护与恢复均写入审计事件；不删除任务、不改任务成功状态、不改规则业务参数、不触发广告/预算/扣款动作。

## 9. Worker 容量管理

见 [worker.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/automation_operations/worker.py) 与 [queue.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/worker/queue.py)：

- Worker 注册时写入真实 ARQ `max_jobs`（`ARQ_MAX_JOBS`，默认 16）作为 `max_concurrency`。
- 心跳更新当前并发、窗口成功/失败数、最近任务耗时；任务开始/结束钩子维护真实并发与结果计数。
- 状态：`healthy`、`busy`、`saturated`、`stale`、`unavailable`；失联 Worker 不再分配新任务，恢复后重新参与调度；执行中任务仍由 M26 租约与 fencing 保护。
- 每 30 秒 cron 采集容量快照与保护状态；不把 ARQ 队列长度等同于 Worker 真实执行能力。

## 10. 真实多进程测试结果

专项分布式测试见 [test_p4_m27_capacity_distributed.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m27_capacity_distributed.py)，共 18 项，使用真实 PostgreSQL、Redis 与独立 Python Worker/claimer 子进程（非 Mock 模拟）。

覆盖：两个以上 Worker 并发领取无重复、三品牌公平调度、单品牌积压不阻塞其他品牌、品牌/全局并发上限、队列过载与恢复、Worker 饱和/失联/恢复、进程崩溃后任务不丢失、策略变更与并发领取事务一致性、失败与正常任务隔离、重试上限、不重复执行已确认业务动作、保护过程不改任务状态、M26 fencing、M24 暂停、快照持久化与品牌 RBAC 隔离。

CI 中全部通过，并验证了数据库锁/事务、`FOR UPDATE SKIP LOCKED`、Redis 队列交互、子进程独立性与崩溃恢复。

## 11. 专项测试结果

专项治理测试见 [test_p4_m27_capacity_governance.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m27_capacity_governance.py)，共 57 项。

覆盖：策略校验、版本历史、启停与恢复、审计、真实指标统计、压力状态、入队 allow/delay/reject、安全延迟资格、公平分配、品牌配额、保护事件与恢复、容量 API 与 RBAC。专项合计 75 项，满足“至少新增 40 项有效专项测试”。

## 12. 后端全量测试结果

CI Job `Backend Tests (pytest)`（Job ID `155746950246`）成功：

```text
1396 passed, 3 skipped, 61 warnings in 342.48s (0:05:42)
```

真实 PostgreSQL/Redis 容器 + Alembic 测试库；原有测试未删除、未跳过新增项。

## 13. 前端测试结果

CI Job `Frontend Checks (tsc + Vitest + Next build)`（Job ID `155746950051`）成功：

```text
Tests 573 passed (573)
```

包含新增容量治理区域与策略管理前端测试。

## 14. TypeScript 检查结果

同一 Job 的 `TypeScript type check` 步骤成功，无 TS 错误。

## 15. Next.js 生产构建结果

同一 Job 的 `Next.js production build` 步骤成功，产出正常路由清单。

## 16. Alembic 迁移结果

CI Job `Database Migrations (Alembic + pgvector)`（Job ID `155746950184`）成功，步骤包括：

- Assert single Alembic head
- Upgrade head（fresh database）
- Re-run upgrade head（幂等）
- Downgrade to base
- Upgrade head again（downgrade 后重新升级）
- Show final revision

## 17. CI Run 编号及每个 Job 的真实状态

功能提交 `b10ceb3` 对应 CI Run：`50475849849`

| Job | 状态 |
| --- | --- |
| Backend Tests (pytest) | success（`155746950246`） |
| Frontend Checks (tsc + Vitest + Next build) | success（`155746950051`） |
| Database Migrations (Alembic + pgvector) | success（`155746950184`） |

三个 Job 全部 success，Run 结论 success。

## 18. 未验证项及其边界

- 本地开发机没有 PostgreSQL/Redis/Docker/WSL2 与 `node_modules`，因此完整测试与构建以 CI 容器环境为准；本地仅完成 `python -m compileall` 静态编译检查。
- 容量预测/趋势基于已真实采集的快照与运行数据，不引入外部预测服务；长期趋势质量取决于快照保留周期。
- 本阶段未验证生产环境灰度放量、跨地域 Worker 调度与真实广告投放链路；这些不属于 M27 授权范围。
- 人工确认流程保持 M26 原状，本阶段不自动代替人工决策。

## 19. 最终 HEAD

- 功能代码最终 HEAD：`b10ceb3`（`test(P4-M27): assert lease state and valid dead-letter status`）
- 本报告提交后，仓库 `master` HEAD 以 GitHub 最新提交为准；报告提交仅新增本文档，不改变功能代码。
