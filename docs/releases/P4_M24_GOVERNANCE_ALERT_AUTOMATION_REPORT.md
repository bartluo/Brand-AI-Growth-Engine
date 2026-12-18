# P4-M24 治理预警自动巡检与通知闭环 交付报告

## 1. 授权与提交基线

| 项目 | 值 |
| --- | --- |
| 仓库 | `https://github.com/bartluo/Brand-AI-Growth-Engine.git` |
| 分支 | `master` |
| 授权基线 HEAD | `e3af5ea8f18091485aca8035f66fd7eb4d2c0e3d`（M24 主任务）；R1 授权基线 `a341473729168bc4fcfd59154d898b624f61b894` |
| 基线核对 | 开工前 `git fetch origin --prune` 后本地 HEAD == origin/master，工作区干净 |
| 功能提交 SHA | `1d4b6610a0faa34a0b35a25df073fb0aef34556c`（Run `50305376333`：后端 ✅ / 迁移 ✅ / 前端 ❌） |
| 修复提交 SHA | `a341473729168bc4fcfd59154d898b624f61b894`（Run `50306651429`：后端 ✅ / 迁移 ✅ / 前端 ❌ TypeScript） |
| R1 修复提交 SHA | `34f23be`、`3df70a7`、`c377f11`；最终 R1 代码提交 `2f6cd5ec9a65088109c65f19c876f137a8132828`（Run `50313151148` 三 Job 全 success） |
| 功能提交 CI Run ID | `50305376333` |
| 最终代码验证 Run ID | `50313151148`（✅ 三 Job success） |
| 报告提交 SHA | 报告提交在本文件所在 commit，仅文档变更，不计入功能验证 |
| 最终 HEAD | 报告提交后的 master HEAD |

本轮未重写任何历史提交，未修改 0030 及更早迁移，Alembic 保持单一 head。

## 2. 范围与原则

M24 把 M23 的治理能力转为持续运营机制，核心原则是 **自动发现、自动提醒、人工治理；不自动修改业务规则**。

- 复用：M17 ARQ Worker / 重试 / 幂等 / Outbox 调度、M19 统计口径、M20 转化关联证据、M21 诊断、M22 复盘、M23 `run_scan` / `sync_issues` / 风险指纹 / 问题状态机 / 品牌隔离与 RBAC。
- 新增（最小必要）：巡检计划、执行记录、风险变化事件、站内通知、订阅配置 5 张表及对应服务与 API。
- 未引入外部短信/邮件服务；系统此前无通知基础设施，因此站内通知为本阶段新建的最小实现。

## 3. 数据模型与迁移

迁移文件：`backend/alembic/versions/0031_governance_alert_automation.py`（`revision="0031"`，`down_revision="0030"`）。

| 表 | 作用 | 关键约束 / 索引 |
| --- | --- | --- |
| `automation_governance_schedules` | 品牌级巡检计划 | 唯一 `(brand_id, config_fingerprint)` 防重复配置；`config_version` 防旧任务覆盖新配置 |
| `automation_governance_schedule_runs` | 巡检执行记录 | 唯一 `(schedule_id, scheduled_for)` 槽位幂等；租约字段 `lease_expires_at` / `worker_id` |
| `automation_governance_changes` | 风险变化事件 | 唯一 `(brand_id, dedup_key)`；保留变化前后等级、规则版本、扫描 ID 与证据 |
| `automation_governance_notifications` | 站内通知与投递状态 | 唯一 `(brand_id, dedup_key)`；`status` 覆盖 pending/sent/failed/read/acknowledged/dismissed |
| `automation_governance_subscriptions` | 用户通知订阅 | 唯一 `(brand_id, user_id, scope)` |

所有时间字段使用 `DateTime(timezone=True)`；品牌外键均带 `ondelete` 语义与隔离校验；历史记录只追加不覆盖。

迁移验证（本地 PostgreSQL，真实执行）：

```
alembic heads      -> 0031 (head)        单一 head
alembic current    -> 0031
alembic downgrade -1 -> 0030
alembic upgrade head -> 0031              re-upgrade 通过
```

## 4. API 清单

前缀 `/api/v1/growth-automation/governance`，读写权限沿用项目既有 `content.view` / `content.edit`，品牌隔离与分页、错误响应规范与 M23 一致。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/alerting-overview` | 运营概览：计划数、下次巡检、失败执行、未读通知、SLA 分档计数 |
| GET / POST | `/schedules` | 巡检计划列表 / 创建（同配置返回既有计划） |
| GET / PATCH | `/schedules/{schedule_id}` | 计划详情 / 修改（提升 `config_version`） |
| POST | `/schedules/{schedule_id}/pause` | 暂停（并取消未执行的待执行槽位） |
| POST | `/schedules/{schedule_id}/resume` | 恢复 |
| POST | `/schedules/{schedule_id}/run` | 立即执行一次（生成受控槽位） |
| GET | `/schedule-runs` | 执行历史 |
| GET | `/schedule-runs/{run_id}` | 执行详情 |
| POST | `/schedule-runs/{run_id}/retry` | 失败执行人工重试 |
| GET | `/changes` | 风险变化列表 |
| GET | `/changes/{change_id}` | 变化详情（含前后等级、规则版本、证据） |
| GET | `/notifications` | 通知列表（按接收人隔离） |
| GET | `/notifications/{notification_id}` | 通知详情 |
| POST | `/notifications/{id}/read` | 标记已读 |
| POST | `/notifications/{id}/acknowledge` | 确认 |
| POST | `/notifications/{id}/dismiss` | 忽略 |
| GET / PUT | `/subscriptions` | 订阅查询 / 保存（critical、high 不可退订） |
| GET | `/subscriptions/{subscription_id}` | 订阅详情 |
| GET | `/sla/overview` | SLA 策略与分档计数 |
| GET | `/sla/issues` | SLA 问题列表（支持 `bucket` 过滤） |

## 5. Worker 执行机制

注册于 `backend/app/worker/queue.py`，复用既有 ARQ WorkerSettings：

- `run_governance_schedules`（cron `second={0,30}`）：`enqueue_due` → `claim_runs` → `execute_run` → `emit_sla_reminders` → `deliver_pending`。
- `recover_stale_governance_runs`（cron `second=15`）：回收租约过期的 running 执行。

执行链路：

1. `enqueue_due` 按频率与 `next_run_at` 生成槽位，唯一键 `(schedule_id, scheduled_for)` 保证重复调度不产生重复执行。
2. `claim_runs` 以 `SELECT ... FOR UPDATE SKIP LOCKED` 原子领取 `pending` / `failed` 且 `attempts < RUN_MAX_ATTEMPTS(3)` 的执行，写入租约。
3. 校验品牌、计划状态与 `config_version`；配置已变更的执行标记 `superseded`，不覆盖新配置。
4. 调用 M23 正式服务 `governance_scans.run_scan(...)`，**不复制任何冲突检测算法**。
5. `detect_changes` 对比上一有效扫描生成变化事件；`notify_changes` 生成通知；`deliver_pending` 投递站内通知。
6. 失败分支在 savepoint 内回滚扫描内部写入，保留领取阶段的 attempts 与租约；记录 `scan_failed` 变化，达到上限后置为 `abandoned` 等待人工重试。
7. Worker 重启后由 `recover_stale_runs` 恢复租约过期执行。

## 6. 风险变化识别

基于 M23 稳定风险指纹关联问题，不以标题关联。变化类型：`new`、`escalated`、`persistent`、`resolved`、`reopened`、`dismissed`、`scan_failed`。

`resolved` 的四重门槛：扫描成功 + 扫描范围完整 + 数据充分 + 该指纹在本次扫描中确实缺席；且**只记录变化，不改变治理问题状态**。扫描失败与数据缺失绝不生成风险消失事件。变化事件保留前后等级、规则版本、扫描 ID 与证据摘要，并以 `dedup_key` 保证重复扫描不重复生成。

## 7. 通知与订阅

- 通知类型：`new_risk`、`escalated_risk`、`persistent_risk`、`reopened_risk`、`resolved_risk`、`dismissed_risk`、`scan_failed`、`consecutive_failure`。
- 内容包含品牌、风险等级、风险类型、涉及规则与版本、治理问题 ID、证据摘要、发现时间、最近扫描时间、建议处理措施与治理问题跳转地址；不包含凭证或敏感证据原文。
- 接收人始终由品牌授权解析（`UserBrandPermission` ∪ 组织成员），订阅只做偏好过滤，**不构成访问授权**。
- 去重：通知 `dedup_key` 为 `类型 + sha256(品牌:接收人:类型:范围键)`，避免长键截断碰撞；Worker 重试不会重复发送。
- 静默窗口默认 360 分钟，`critical` 升级可突破静默但仍去重。
- 投递失败保留 `failed` 状态、失败次数与错误摘要，由后续 `deliver_pending` 重试。
- 连续失败提醒 `consecutive_failure` 在连续失败 ≥ 2 次时向品牌管理员发送，按执行 ID 去重。

## 8. SLA 与升级提醒

- 默认时限：critical 4h、high 24h、medium 72h、low 336h（informational 不设时限），品牌管理员可通过计划 `sla_policy` 在允许区间内覆盖。
- 分档：`on_track`、`due_soon`（剩余 ≤ 20%）、`overdue`、`stale_acknowledged`（已确认超 24h 未处理）。
- 提醒去重键含时间桶，同一档位在 `SLA_REPEAT_MINUTES`（720 分钟）内不重复；问题关闭后不再提醒，重新出现后恢复提醒。
- 只提醒：不自动关闭问题、不自动置 resolved、不自动修改规则、不自动创建 M16 整改任务；问题处置仍走 M23 正式状态机。

## 9. 前端运营工作台

在 `/growth-automation/governance` 原有页面基础上扩展，保留 M23 全部功能：

巡检计划管理（创建/暂停/恢复/立即执行）、最近执行状态与下次巡检时间、执行历史与失败重试、风险变化时间线、通知中心（已读/确认/忽略/跳转治理问题）、SLA 分档与问题列表、通知订阅配置、运营指标卡。侧边导航新增「规则治理与预警」入口并处理父子路由高亮。

全部数据来自真实 API，无 Mock；权限由后端返回的权限载荷决定，前端不自算；不伪造送达状态；未重复实现 M23 冲突检测界面。

## 10. 安全边界

本阶段未实现且代码中不存在：自动修改规则/触发条件/动作参数、自动启停禁用规则、自动创建版本、自动发布或回退、绕过 M18 仿真与安全发布、自动投放/扣款/改预算、自动批准内容或决策、执行任意用户代码、跨品牌生成通知、把订阅当授权、重复 Worker 造成重复通知。

## 11. 测试结果

### 11.1 M24 专项（真实 PostgreSQL）

`backend/tests/test_p4_m24_governance_alert_automation.py`，共 **62 项**，本地全绿：

| 分组 | 用例 |
| --- | --- |
| 巡检计划（01–14） | 创建、重复配置复用、非法频率/窗口/SLA 策略拒绝、修改提升版本、修改不触碰规则、暂停恢复、暂停不调度、暂停取消待执行、品牌隔离、外部人不可读、只读角色只读、读无副作用 |
| Worker（15–26） | 到期执行、调用 M23 正式扫描服务、并发保护、暂停后拒绝、旧执行不覆盖新配置、槽位幂等、扫描失败记录、超重试上限、人工重试、重启恢复、重启超限 abandoned、历史与 API |
| 风险变化（27–35） | new、persistent、重复扫描不重复、resolved 不关问题、证据不足不 resolved、范围不完整不 resolved、reopened、规则版本入证据、变化 API 与品牌隔离 |
| 通知（36–49） | 新风险通知、跨执行去重、投递失败重试、已读/确认/忽略、品牌隔离与 404、无权限不收品牌通知、静默窗口、critical 升级突破静默、订阅默认值与 PUT、必达等级不可退订、订阅不授予访问、只读不能改他人订阅、扫描失败通知、连续失败提醒去重 |
| SLA（50–57） | 默认时限、品牌覆盖、即将超期、已超期、提醒生成与去重、已关闭不提醒、重新出现恢复提醒、SLA 不改问题 |
| 回归（58–62） | M23 治理 API、M23 问题状态机、运营概览、M17 Worker 回归、M24 后 M23 扫描回归 |

本地运行：`python -m pytest tests/test_p4_m24_governance_alert_automation.py -q` → 62 passed。

### 11.2 后端全量

`python -m pytest -q`（真实 PostgreSQL + Redis）→ 退出码 0，无 failed、无 error。

CI Run `50313151148` 实测：`1170 passed, 3 skipped, 61 warnings in 206.96s`。

### 11.3 M17–M23 回归专项

`test_p4_m17_growth_automation.py`、`test_p4_m19_automation_analytics.py`、`test_p4_m20_automation_conversion_attribution.py`、`test_p4_m21_automation_rule_diagnostics.py`、`test_p4_m22_automation_optimization_review.py`、`test_p4_m23_automation_governance.py` 本地串行执行 177 passed，无 failed、无 error，并随 CI 后端全量（1170 passed）一并回归通过。

### 11.4 前端

治理页面用例文件 `growth-automation-governance.page.test.tsx` 共 21 项（含 M24 新增 10 项：指标、计划表、创建、暂停、失败重试、变化时间线、通知操作、SLA 分档、订阅保存、只读角色）。CI Run `50313151148` 实测：Test Files 23 passed，Tests **541 passed**；`tsc --noEmit` 通过；`next build` 编译成功并生成 33/33 静态页面。本机无 Node 环境，前端三项验证全部以 CI `Frontend Checks` Job 结果为准。

### 11.5 R1 定点修复记录

| 轮次 | CI Run | 前端结果 | 原因与修复 |
| --- | --- | --- | --- |
| 功能提交 `1d4b661` | `50305376333` | Vitest 538 passed / 3 failed，tsc 与 Next build 通过 | ① 变化时间线中 `rule-11` 出现多处，`getByText` 改为 `getAllByText(...).length > 0`；② SLA 区块内「已超期」同时出现在统计与列表项，改为多元素断言；③ 订阅保存断言错误地假定勾选后仍保留 `critical`，实际 UI 为取消勾选 critical，改为断言 `risk_levels` 恰为 `["high"]` |
| 修复提交 `a341473` | `50306651429` | TypeScript 失败 TS18046 | 测试桩 `state.calls` 的 `body` 类型为 `unknown`，直接访问 `put.body.risk_levels` 触发报错；改为 `body?: Record<string, unknown>` 类型守卫，未使用 `any`，断言与覆盖保持不变 |
| R1 修复提交 `34f23be` | `50307950760` | TypeScript 失败 TS18048 | `body` 改为可选类型后，`put.body.risk_levels` 可能为 `undefined`；改为先 `expect(put.body).toBeDefined()` 并收窄为局部 `putBody`，断言内容不变 |
| R1 修复提交 `3df70a7` | `50309119030` | tsc 通过；Vitest 1 failed（SLA 分档） | `remaining_seconds = -1800` 渲染为「已超期 30 分」，原断言误写「剩余 30 分」，按组件真实文案修正 |
| R1 修复提交 `c377f11` | `50311047947` | tsc 通过；Vitest 1 failed（SLA 分档） | SLA 时限策略按中文风险等级渲染为 `严重=4h`，原断言写 `critical=4h`，按组件真实文案修正 |
| **最终 R1 提交 `2f6cd5e`** | **`50313151148`** | **tsc / Vitest 541 passed / Next build 全部通过** | 三 Job 全 success |

失败均为测试代码自身缺陷（断言文案或类型写法），组件行为无误，因此未修改任何组件逻辑，也未删除或跳过测试、未放宽断言。

## 12. CI 真实结果

最终代码提交 `2f6cd5ec9a65088109c65f19c876f137a8132828`，CI Run **`50313151148`**，整体结论 `success`：

| Job | 结果 | 实测内容 |
| --- | --- | --- |
| Backend Tests (pytest) | ✅ success | 1170 passed, 3 skipped |
| Database Migrations (Alembic + pgvector) | ✅ success | 单一 head `0031`、fresh upgrade、重复 upgrade、downgrade、re-upgrade |
| Frontend Checks (tsc + Vitest + Next build) | ✅ success | tsc 通过、Vitest 541 passed（23 文件）、next build 33/33 静态页 |

历史 Run 结论（供追溯）：

| Run | 提交 | Backend | Migrations | Frontend |
| --- | --- | --- | --- | --- |
| `50305376333` | `1d4b661` 功能提交 | ✅ | ✅ | ❌ Vitest 3 failed |
| `50306651429` | `a341473` 测试修复 | ✅ | ✅ | ❌ TS18046 |
| `50307950760` | `34f23be` | ✅ | ✅ | ❌ TS18048 |
| `50309119030` | `3df70a7` | ✅ | ✅ | ❌ Vitest 1 failed（SLA 剩余时间） |
| `50311047947` | `c377f11` | ✅ | ✅ | ❌ Vitest 1 failed（SLA 策略标签） |
| `50313151148` | `2f6cd5e` | ✅ | ✅ | ✅ |

报告提交 `ca7891b7dd46023973d61df3a46ffc3aa9f9cbff` 对应 CI Run **`50315497460`**，三个 Job 同样全部 success（Backend Tests ✅ / Database Migrations ✅ / Frontend Checks ✅）。

## 13. 未验证事项

- 前端 TypeScript、Vitest、Next.js production build 仅在 CI 验证，本机无 Node/npm 环境，未在本机执行 `npx tsc --noEmit`、Vitest、`npm run build`。
- 真实环境长期运行（跨天多轮巡检、真实通知投递量）未做压测。
- 邮件 / Webhook 等外部通道投递未接入，仅站内通知。
- 报告提交仅文档变更，其对应 CI Run `50315497460` 三 Job 均 success；功能验证结论以 Run `50313151148` 为准。

## 14. 阻断问题

无。
