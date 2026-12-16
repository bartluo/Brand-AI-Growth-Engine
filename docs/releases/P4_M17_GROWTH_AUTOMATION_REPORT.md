# P4-M17 增长执行自动化与触发编排 交付报告

- 模块：P4-M17 增长执行自动化与触发编排
- 链路：业务事件 → 规则匹配 → 前置条件检查 → 自动化运行实例 → 执行动作 → 幂等回执 → M16 执行任务更新 → 执行历史
- 分支：`master`
- R2 基线：`293695136f244ba63d84cee8a2793d6c26578729`
- R2 范围：普通 `create_task` 幂等恢复、真实故障/同标题冲突测试与关键故障测试清理；无新增迁移（仍为 `0024`）。
- 迁移：`0024`（`down_revision = 0023`，单 head）
- API 前缀：`/api/v1/growth-automation`
- 前端页面：`/growth-automation`

---

## 1. 授权基线

本模块在 P4-M16 增长执行编排之上建设，承接以下既有能力，不修改其业务语义：

| 依赖模块 | 复用内容 |
| --- | --- |
| P4-M15 增长表现与决策 | 决策状态流转入口 `_apply_decision_action`，同事务写 Outbox 事件 |
| P4-M16 增长执行编排 | 执行计划 / 执行任务模型与服务层 `create_task`、`task_action`，任务模板 `template_for` |
| P4-M13 SEO/GEO 优化 | 优化任务完成事件 |
| P4-M08 内容审核 | 内容版本审核状态变化事件 |
| P4-M10 内容排期 | 排期状态变化事件 |
| P4-M07 发布执行 | 发布成功 / 失败事件（只读，不伪造回执） |
| P4-M12 SEO/GEO 分析 | 数据分析同步完成事件 |

动作执行器复用 M16 服务层，不直接改写 M16 业务表，保证执行任务的状态机与历史仍由 M16 单一来源维护。

---

## 2. 数据模型与迁移

迁移文件：
- `backend/alembic/versions/0023_growth_automation.py`，`revision = "0023"`，`down_revision = "0022"`。
- `backend/alembic/versions/0024_fix_growth_automation_pause_scope_fk.py`，`revision = "0024"`，`down_revision = "0023"`。修正 `growth_automation_pauses.scope` 外键作用域（全局 / 品牌 / 规则三级暂停）。

| 表 | 作用 | 关键约束 |
| --- | --- | --- |
| `growth_automation_rules` | 自动化规则（当前生效版本） | `brand_id` 外键 + 索引 |
| `growth_automation_rule_versions` | 规则版本快照（不可覆盖） | `(rule_id, version)` 唯一 |
| `growth_automation_events` | Transactional Outbox 事件行 | `dedup_key` 部分唯一索引（非空时生效） |
| `growth_automation_runs` | 自动化运行实例 | `idempotent_key` 唯一 |
| `growth_automation_run_history` | 运行实例追加式历史 | 按 `run_id` 索引 |
| `growth_automation_dependencies` | 运行实例依赖关系 | `(run_id, depends_on_run_id)` 唯一 |
| `growth_automation_action_receipts` | 动作幂等回执 | 按 `run_id` 索引 |
| `growth_automation_pauses` | 全局 / 品牌 / 规则三级暂停 | 活跃暂停按 `(scope, scope_id, resumed_at)` 判定 |

- 所有业务表均带 `brand_id` 实现品牌隔离，外键显式声明 `ondelete`。
- `growth_automation_events.object_id` 指向各业务对象（决策、计划、任务、内容等），因此只建普通 UUID 列，不建跨表硬外键。

---

## 3. 事件处理机制（Transactional Outbox）

- 业务事务内同事务写入 `growth_automation_events` 行（`status = pending`），业务回滚则事件一并回滚，业务提交则事件必然落库，不存在“业务成功但事件丢失”。
- 统一入口 `emit_business_event`（`backend/app/growth_automation/outbox.py`）：内部 `_json_safe` 归一 UUID / datetime 等非 JSON 原生类型，保证 payload 可序列化。
- Worker 周期扫描器 `dispatch_due_automation_events` 注册于 `backend/app/worker/queue.py`，`cron(second={15, 45})`。
- 领取采用 `SELECT ... FOR UPDATE SKIP LOCKED` + `claimed_by` / `claimed_at` 租约，多 Worker 并发不重复处理。
- 去重：`dedup_key` 部分唯一索引；重复投递经 `publish_event_safely` 以 SAVEPOINT 去重，不中断业务事务；`publish_event` 阶段即抛 `OutboxError`，不进入后续匹配。
- 乱序与重试：事件按 `created_at` 顺序领取；处理异常时 `retry_count + 1`，小于 3 回到 `pending`，达到上限置 `failed`，不允许无限重试。
- 已接入事件类型（17 种白名单）已在真实业务事务中挂载调用点，均在各自模块唯一 `db.commit()` 之前同事务写入：
  - M15 决策：`_apply_decision_action`（`decision.approved` / `decision.rejected` / `decision.completed`）。
  - M16 计划/任务：`_apply_plan_action`（`plan.submitted` / `plan.started` / `plan.completed`）、`_task_transition`（`task.assigned` / `task.blocked` / `task.resumed` / `task.completed`）、`update_task`（assign → `task.assigned`）、`_materialize_template` 与 `create_task`（`task.created`，`external_reference` 非 `auto:` 前缀防回环）。
  - M13 SEO/GEO：`complete_task` → `seo_optimization.completed`。
  - M08 内容审核：`transition_asset` / `transition_variant` approve/reject → `content.review_status_changed`（避开 note）。
  - M10 内容排期：`cancel_schedule` / `retry_schedule` / `run_due_schedule` 终态 → `schedule.status_changed`（不发 dispatching 中间态）。
  - M07 发布执行：`_succeed` → `publishing.succeeded`；`_fail`（仅 `STATUS_FAILED`）→ `publishing.failed`（只读，不伪造回执）。
  - M12 SEO/GEO 分析：`run_sync_job` 成功分支 → `analytics.sync_completed`（避开凭证/错误详情）。

---

## 4. 规则与动作执行机制

### 4.1 规则与版本

- 创建规则自动写入版本 1 快照；每次更新 `current_version + 1` 并写入新版本快照，历史版本不可覆盖。
- 运行实例创建时保存 `rule_snapshot` 与 `rule_version`，即使规则后续变更，实例仍按触发时的规则版本解释。
- 规则过滤仅支持结构化 JSON 条件与白名单前置条件类型，禁止任意代码 / 表达式求值。

### 4.2 白名单动作执行器

| 动作类型 | 行为 |
| --- | --- |
| `create_task` | 复用 M16 `create_task` 创建执行任务；保存 `external_reference = auto:{run.id}:task` |
| `create_task_group` | 复用 M16 `template_for` 按模板批量拆解任务 |
| `check_dependencies` | 前置未满足时运行实例置 `waiting` |
| `remind_owner` | 记录提醒回执，不越权发送外部消息 |
| `route_to_manual` | 运行实例转 `manual_review`，交人工处理 |

### 4.3 依赖与前置条件

- 多前置全完成、任一完成等依赖类型；前置未满足时运行实例进入 `waiting`。
- 前置失败按策略转人工，不静默跳过。
- 跨品牌依赖直接拒绝（`CROSS_BRAND_DEPENDENCY`）。
- 循环依赖检测：添加依赖前从目标节点沿已有依赖边 BFS 搜索，能回到起点则判定成环并拒绝。

---

## 5. 幂等与重试设计

- **实例幂等**：`idempotent_key = "{event_id}:{rule_id}:{rule_version}"`，唯一索引保证同一事件对同一规则版本只创建一个运行实例。
- **动作幂等**：`idempotency_key = "{run.id}:{action_type}:{retry_count}"`，执行动作前检查 `growth_automation_action_receipts` 回执，命中则直接返回既有结果，不重复创建任务；重试轮次不同则键不同，保证每轮重试各自幂等。
- **create_task 稳定业务标识（R2）**：通过 M16 `create_task` 正式服务层传递并保存 `external_reference = "auto:{run.id}:task"`。恢复时只按当前 run 专属引用查询，不按标题猜测；同一 run 同一动作多次执行仅创建一个任务，不同 run 即使同标题也各建各的任务。已删除未参与恢复的 `business_key()` 死代码。`create_task_group` 仍按 `auto:{run.id}:{seq}` 恢复，与普通任务引用不冲突。
- **失败分类**：动作异常携带 `retryable` 标记，不可重试的失败直接进入失败终态，不做无效重试。
- **重试上限**：达到规则 `max_retries` 后转 `manual_review`，不无限重试。
- **人工重执行**：`POST /runs/{id}/retry` 仅允许 `failed` 状态，重执行保留旧历史（追加式），`manual_review` 状态返回 409，防止人工接管被自动流程抢占。
- **租约恢复**：运行实例执行租约 `RUN_LEASE_SECONDS = 300`，`claimed` 超过租约的运行由扫描器重新领取，避免 Worker 崩溃导致运行实例永久悬挂；事件租约同理恢复。

---

## 6. API 与权限

前缀 `/api/v1/growth-automation`，RBAC 复用 M15 权限码：

| 权限级 | 权限码 | 覆盖端点 |
| --- | --- | --- |
| 查看 | `content.view` | `GET /overview`、`GET /rules`、`GET /rules/{id}`、`GET /rules/{id}/versions`、`GET /events`、`GET /runs`、`GET /runs/{id}`、`GET /dependencies`、`GET /pauses` |
| 编辑 | `content.edit` | `POST /rules`、`PATCH /rules/{id}`、`POST /dependencies`、`POST /runs/{id}/retry`、`POST /runs/{id}/cancel` |
| 管理 | `content.publish` | `POST /runs/{id}/manual-review`、`POST /pauses`、`POST /pauses/{id}/resume` |

所有端点先做品牌访问校验（`can_access_brand`），跨品牌一律 403，不返回其他品牌任何数据。

---

## 7. 前端页面

路径 `/growth-automation`，接入 `ProtectedRoute` 页面守卫，全部数据来自真实 API，无 mock。七个区域：

1. **自动化总览**：规则数、启用 / 暂停规则、运行实例状态分布、事件投递状态分布、全局暂停提示、安全边界说明、最近事件。
2. **规则管理**：创建规则（事件类型 / 动作类型 / 前置条件 / 结构化 JSON 参数）、状态筛选、启用 / 暂停切换。
3. **规则详情与版本**：规则字段详情、版本快照列表、更新生成新版本。
4. **运行记录**：运行实例列表与状态筛选、事件记录列表、运行详情（前置条件结果、计划动作、实际动作、追加式历史）。
5. **失败处理**：失败与人工接管实例列表，人工重执行、取消、转人工。
6. **依赖关系**：创建运行实例依赖、依赖列表，跨品牌与循环拒绝提示。
7. **安全控制**：固定安全边界说明、品牌 / 全局 / 单规则三级暂停与解除、暂停记录。

导航与权限：`frontend/src/components/side-nav.tsx` 增加“执行自动化”；`frontend/src/lib/auth.ts` 的 `super_admin` / `org_admin` / `brand_manager` / `content_editor` 四个角色菜单加入 `growth-automation`，`analyst` / `viewer` 不加入。

---

## 8. 安全边界

本模块不具备且永不提供以下能力：

- 自动投放广告、扣款、修改预算。
- 自动批准决策或内容；审核与批准必须人工完成。
- 绕过 M08 内容审核、M10 排期、M07 发布记录；不伪造发布回执。
- 执行任意代码 / SQL / Shell；规则条件仅支持结构化 JSON 过滤。
- 全局暂停开启后，所有品牌的所有规则立即停止触发（必备止损开关）。

---

## 9. 测试与验证结果

### 9.1 后端专项测试

文件：`backend/tests/test_p4_m17_growth_automation.py`，54 项，全部通过（含 R1 执行闭环与事件接入、R2 create_task 幂等恢复专项）。

| 编号 | 用例 | 覆盖点 |
| --- | --- | --- |
| 01 | 创建规则生成版本 1 | 规则 + 版本快照 |
| 02 | 更新规则生成版本 2 | 版本递增 |
| 26 | 版本快照不可覆盖 | 历史只读 |
| 20 | 非法事件类型拒绝 | 白名单校验 |
| 21 | 非法动作类型拒绝 | 白名单校验 |
| 03 | 事件触发启用规则 | 匹配 + 创建实例 |
| 04 | 未启用规则不触发 | 状态过滤 |
| 05 | 重复事件去重 | Outbox 唯一约束 |
| 27 | 结构化过滤条件 | JSON 条件匹配 |
| 06 | 运行实例幂等 | 幂等键 |
| 07 | 跨品牌拒绝 | 品牌隔离 |
| 08 | 前置未满足进入等待 | 依赖等待 |
| 10 | 循环依赖拒绝 | BFS 成环检测 |
| 12 | 创建任务动作落库 M16 | 动作执行器 + 回执 |
| 13 | 任务创建失败可追踪 | 失败记录 |
| 14 | 可重试与不可重试分类 | 失败分类 |
| 15 | 达上限转人工 | 禁止无限重试 |
| 16 | 人工接管锁定实例 | retry 返回 409 |
| 17 | 人工重执行保留历史 | 追加式历史 |
| 18 | 全局暂停 | 全局止损 |
| 19 | 规则暂停不触发 | 规则级暂停 |
| 22 | 租约过期恢复 | Worker 崩溃恢复 |
| 23 | 业务回滚事件不丢 | 同事务 Outbox |
| 24 | 只读角色不能建规则 | RBAC |
| 25 | 非法状态重执行拒绝 | 状态机校验 |

#### R1 执行闭环与事件接入专项

`TestR1ExecutionLoop`：运行实例从 `pending` 经真实入口（`claim_runs` → `execute_run` → 状态迁移）到达终态，动作回执幂等（同 `retry_count` 不重复执行）、重试轮次与幂等键、失败注入可追踪。租约恢复经真实领取 + running 崩溃现场 + 过期租约 + 真实回收验证；任务组部分恢复经真实动作执行 + 第 2 个模板创建故障注入，恢复后仅补建缺失任务。

`TestR1EventIntegration`（r1e_01 .. r1e_09）：`service.create_plan`（draft）→ `submit_plan` 后断言事件；`emit_business_event` payload 自动 `_json_safe`（UUID 转 str）；合法 `task_type="content_create"` 且 `brand_id` 传 UUID；并扩展检查 M16 / M13 / M12 / M07 / M08 / M10 七模块源码均含 `emit_business_event(` 调用点。Outbox rollback 通过真实 `emit_business_event` 写入后 `db.rollback()` / `db.commit()` 验证事件回滚与落库；`task.created` 经真实 M16 `create_task` 服务调用验证。

`TestR2CreateTaskIdempotency`（r2_01 .. r2_06）：
- r2_01：任务保存专属 `external_reference = auto:{run.id}:task`。
- r2_02：真实 M16 `create_task` 提交后删除成功回执、重置 run 模拟 Worker 故障，重新执行通过稳定引用找回原任务；验证数据库仅 1 条任务、任务 ID 不变、成功回执重新持久化、run → succeeded。
- r2_03：预先存在 system 创建的同标题任务，自动化仍创建自己的任务，不复用。
- r2_04：同一 run 重试仅恢复自己的任务，数据库总数不变。
- r2_05：两个不同 run 创建同标题任务，任务 ID 与专属引用互不干扰。
- r2_06：`business_key()` 伪幂等死代码已移除。

R2 关键故障测试清理（不依赖人工删除回执 / 直接重置状态作为唯一证据）：
- 租约恢复（r1_08）：真实 `claim_runs` 领取获得租约 → running 崩溃现场 + 租约过期 → 真实 `claim_runs` 回收，断言 `lease_recovered` 历史与状态回收。
- 任务组部分恢复（r1_13）：真实动作执行 + 第 2 个模板 `create_task` 故障注入，可重试失败回到 `pending`；恢复后已建任务不重复（`partial_ids ⊆ final_ids`），任务总数等于模板数。
- Outbox rollback（r1e_02）：真实 `emit_business_event` 写入后 `db.rollback()` 事件不存在、`db.commit()` 后事件落库。
- 事件接入（r1e_07 / r1e_08）：真实 M16 `create_task` 服务调用后断言 `task.created` 事件落库。

### 9.2 后端全量回归

```
896 passed, 0 failed, 0 error, 3 skipped
```

无既有用例回归（R1 阶段为 900 项；R2 合并/重写部分重复用例后为 896 项，M17 专项由 48 项增至 54 项）。此前因 M09 teardown 未清 `growth_automation_events` 导致外键违规，已在 `tests/test_p4_m09_platform_adaptation.py` 导入 `GrowthAutomationEvent` 并在删除品牌前清理事件行，修复后全绿。

### 9.3 Alembic 验证

| 验证项 | 结果 |
| --- | --- |
| 单 head 检查（`alembic heads`） | `0024 (head)` 唯一 |
| 主库 `alembic current` | `0024 (head)` |
| `downgrade 0023` → `upgrade head` 往返 | 成功 |
| 全新空库 `upgrade head`（0001 → 0024） | 成功 |

### 9.4 前端验证

- 新增测试 `frontend/src/app/growth-automation/__tests__/growth-automation.page.test.tsx`，11 项：总览真实接口与全局暂停提示、规则列表与状态筛选、创建规则提交真实字段、版本快照与更新生成新版本、运行记录与追加式历史、失败实例人工重执行、依赖创建、安全控制暂停与解除、只读角色无写操作入口、403 无权限提示、接口异常提示。
- 页面守卫测试 `frontend/src/app/__tests__/protected-pages.test.tsx` 增加 `growth-automation` 用例，用例总数 21 → 22。
- 本机无 Node.js 运行环境，`tsc --noEmit`、Vitest、`next build` 未在本地执行，由 CI 的 `Frontend Checks` Job 完成验证。

---

## 10. 未验证事项与上线风险

### 未验证事项

- 前端 `tsc` / Vitest / `next build` 仅由 CI 验证，本地未执行（本机无 Node.js）。
- Outbox 扫描器为真实 ARQ Worker 依赖，端到端“业务操作 → 事件投递 → 自动建任务”的跨进程链路未做人工实机演练，仅由单元与接口级测试覆盖。
- 事件接入已覆盖 M15 / M16 / M13 / M08 / M10 / M07 / M12 七模块真实业务事务（见第 3 节），无需再挂载调用点。
- R2 的 create_task 回执丢失恢复在单进程内通过删除回执 + 重置运行实例复现（模拟 Worker 故障），未做真实 Worker 进程被强杀的实机演练。

### 上线前事项

- 生产首次部署前确认 `growth_automation_events` / `growth_automation_runs` 扫描 cron 已随 Worker 启动，并配置全局暂停开关的操作手册。
- 观察首个自动化规则上线后的运行实例成功率与 `manual_review` 占比，确认重试阈值符合业务预期。

### 上线风险

| 风险 | 说明 | 缓解 |
| --- | --- | --- |
| 事件投递延迟 | Outbox 为周期扫描（每 30 秒两次），非实时推送 | 自动化场景容忍秒级延迟；需要时提高 cron 频率 |
| 扫描积压 | 单轮最多领取 50 条 | 提高扫描频率或并发 Worker |
| 动作误触发 | 规则配置错误可能批量创建执行任务 | 全局暂停开关 + 规则级暂停 + 失败转人工 + 人工重执行可取消 |
| 重试放大 | 重试策略不当可能造成任务重复 | 实例幂等键 + 动作回执双重去重 + `external_reference` 稳定恢复 |

---

## 11. 提交记录

| 提交 | 内容 |
| --- | --- |
| 功能提交 | P4-M17 增长执行自动化与触发编排：数据模型、迁移 0023、Outbox、规则与版本、动作执行器、依赖与循环检测、幂等与重试、API、前端工作台、专项测试 |
| R1 修复提交 | `fix(P4-M17): complete reliable automation execution loop`：迁移 0024 修正暂停作用域外键、运行实例自动执行闭环（dispatcher / state / 租约 / 三级暂停 / 重试）、动作回执幂等、M16/M13/M08/M10/M07/M12 真实业务事务接入 Outbox 事件、事件接入与执行闭环专项测试 |
| R2 修复提交 | `f67532a` `fix(P4-M17): recover create_task idempotency by external_reference`：稳定业务标识、真实回执丢失恢复、同标题冲突与故障注入测试、租约/任务组/Outbox 故障测试清理 |
| 报告提交 | 本交付报告 |

CI 三个 Job：`Backend Tests (pytest)`、`Database Migrations (Alembic + pgvector)`、`Frontend Checks (tsc + Vitest + Next build)`。

R1 提交 `cf42964` 推送 master 后，CI Run `49758320278` 三 Job 全绿：

- `Backend Tests (pytest)` ✓（4m51s）
- `Database Migrations (Alembic + pgvector)` ✓（1m6s）
- `Frontend Checks (tsc + Vitest + Next build)` ✓（1m25s）

R2 提交 `f67532a` 推送 master 后，CI Run `49789632939` 三 Job 全绿：

- `Backend Tests (pytest)` ✓（5m51s，全量后端套件 + JUnit 报告）
- `Database Migrations (Alembic + pgvector)` ✓
- `Frontend Checks (tsc + Vitest + Next build)` ✓

CI 结论以仓库 Actions 页面为准。
