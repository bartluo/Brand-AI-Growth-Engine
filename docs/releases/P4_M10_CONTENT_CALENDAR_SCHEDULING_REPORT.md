# P4-M10 内容日历与定时发布调度系统交付报告

## 1. 基线与提交

- 授权基线：`64e205084ffdf46554f0da1a55755ab10fcc8b63`
- 功能提交（实现交付的最终功能 HEAD）：`8caf6499c2b6c68501ac18eb2bcc114eab6de9a9`
- 交付报告提交：本文件所在提交（推送后为最终 `master` HEAD，精确 SHA 见最终回复）
- 开发分支：`master`

## 2. 实际新增功能

- 新增真实内容日历，支持月 / 周 / 日视图、日期前后导航、品牌 / 平台 / 排期状态筛选。
- 支持创建、编辑、取消、重试排期，以及批量排期和逐条结果展示。
- 支持按品牌、平台、时间窗口检查排期冲突（同一品牌同一平台 ±5 分钟仅一个待执行 / 执行中排期）。
- 排期必须绑定真实数据库中已批准的 `ContentVersion`；使用平台适配版本时必须绑定已批准的明确版本号。
- 品牌归属、版本审核、平台审核、发布权限和站点状态全部从数据库与认证上下文读取，不接受客户端声明。
- 原始内容与平台适配版本执行前均进行二次审核复核；任何条件失效时阻止发布并写入明确错误码 / 原因。
- WordPress（官网博客）为唯一真实自动发布连接器，复用既有 `PublishingConnection`、`PublishingRecord`、`WordPressClient`、凭证加密、SSRF 防护、幂等键与 `unknown` 人工核对机制。
- 小红书、微信公众号、LinkedIn、行业社区、FAQ、产品知识页可进入日历进行排期管理，但明确显示为「内容准备 / 待人工发布」，不伪装为自动发布成功。
- 新增前端 `/calendar` 页面并接入导航、角色菜单和真实 API 调用，无静态模拟排期数据。

## 3. 数据模型与迁移

- 新增 ORM：`backend/app/models/content_schedule.py` 中的 `ContentSchedule`。
- 主要字段：`brand_id`、`content_asset_id`、`content_version`、`content_version_id`、`platform_variant_id`、`platform_variant_version`、`platform_variant_version_id`、`platform`、`publishing_connection_id`、`scheduled_at`、`timezone`、`schedule_status`、`publish_mode`、`publishing_record_id`、`last_error_code`、`last_error_message`、`execution_attempt`、`claim_token`、`worker_job_id`、`created_by`、`updated_by`、`created_at`、`updated_at`、`dispatched_at`、`completed_at`、`cancelled_at`。
- 索引覆盖 `brand_id + scheduled_at`、`brand_id + schedule_status`、`platform + scheduled_at` 与 `claim_token`。
- 状态机：`draft` / `scheduled` / `dispatching` / `publishing` / `published` / `failed` / `cancelled` / `needs_review`。
- `publishing_records` 增加 `platform_variant_id` 与 `platform_variant_version`，保证平台版本定时发布可追溯原始资产版本和平台版本快照。
- Alembic 迁移：revision `0016`（`down_revision = 0015`），文件 `backend/alembic/versions/0016_content_schedules.py`。
- 历史执行结果通过 `execution_attempt` + 新 `PublishingRecord` 追加，不覆盖已有记录。

## 4. API 清单

路由前缀：`/api/v1/content/calendar`

| 方法 | 路径 | 权限 | 用途 |
| --- | --- | --- | --- |
| GET | `/calendar` | `content.view` | 按时间范围、品牌、平台、状态查询日历事件 |
| POST | `/calendar` | `content.edit` | 创建单条排期 |
| POST | `/calendar/batch` | `content.edit` | 批量创建排期并返回逐条结果 |
| GET | `/calendar/availability` | `content.view` | 检查指定品牌 / 平台 / 时间段的排期分布与冲突 |
| GET | `/calendar/summary` | `content.view` | 返回排期总数、待执行、执行中、成功、失败、需人工处理数量 |
| GET | `/calendar/{schedule_id}` | `content.view` | 查看排期详情 |
| PATCH | `/calendar/{schedule_id}` | `content.edit` | 修改尚未执行的排期 |
| POST | `/calendar/{schedule_id}/cancel` | `content.edit` | 取消尚未执行的排期 |
| POST | `/calendar/{schedule_id}/retry` | `content.publish` | 对符合条件的失败排期重新排队 |

所有查询与写操作均通过真实 `AuthContext` 和现有 RBAC 权限体系；客户端伪造的 `brand_id`、审核状态字段和版本号会被拒绝或忽略。

## 5. Worker 调度机制

- 数据库 `content_schedules` 是排期事实来源；Redis / ARQ 只负责按时触发与执行，不保存排期真相。
- `dispatch_due_content_schedules` 每 30 秒扫描到期 `scheduled` 记录，使用 `SELECT ... FOR UPDATE SKIP_LOCKED` 原子领取，最多 50 条，领取后写入 `dispatching`、`dispatched_at` 和 `claim_token`。
- 领取成功后通过现有受保护的签名队列入口 `_build_job_params` / `enqueue_content_schedule` 投递 `execute_content_schedule` 任务；任务签名覆盖实体、品牌、来源、有效期、身份和 `job_id`。
- `execute_content_schedule` 在执行前复核任务签名、有效期、品牌授权和数据库排期记录，再用 `claim_token` 做 fencing，防止重复 scan / 重复任务重复发布。
- `run_due_schedule` 在独立 Session 中重新加载排期与内容资源，执行审核、平台、品牌、站点、凭证和发布权限二次检查，然后复用 `create_or_get_record` + `execute_publish` 完成幂等发布。
- `recover_stale_content_schedules` 每分钟运行：超时未确认的 `dispatching` 任务放回 `scheduled`；`publishing` 超时任务先核对 `PublishingRecord`，已发布则标记成功，未确认则转入人工处理，不盲目重新创建外部文章。
- Worker 重启后可依靠周期扫描从数据库恢复到期排期。

## 6. 审核与幂等控制

- 创建 / 编辑时：`ContentAsset.status == approved`、指定 `ContentVersion.status == approved`、资产 / 版本品牌一致。
- 平台版本排期：必须指定明确 `platform_variant_version`，`ContentPlatformVariant` 与对应版本均需 `approved`，且 `source_version` 与原始版本一致。
- 执行前：`revalidate_existing` 从数据库重新检查资产、版本、审核状态、平台版本、品牌、站点 `active`、凭证和创建者发布权限。
- 阻断原因写入 `last_error_code` / `last_error_message`，如 `approval_changed`、`connection_disabled`、`brand_mismatch`、`publish_permission_missing`。
- WordPress 幂等键由 `schedule.id + execution_attempt` 生成；重试递增尝试号，历史 `PublishingRecord` 不覆盖。
- `unknown` 外部发布结果转为 `needs_review`，系统不会自动盲目重试。

## 7. 前端功能

- 新增 `/calendar` 页面：`frontend/src/app/calendar/page.tsx`、`CalendarPanel.tsx`。
- 月 / 周 / 日视图切换、前后周期导航、日期选择。
- 品牌 / 平台 / 排期状态筛选，认证 Context 下真实 API 请求。
- 事件详情展示内容标题、平台、计划时间、时区、审核状态、排期状态、发布状态与失败原因。
- 新建排期、编辑时间、取消排期、重试入口、批量排期与逐条结果展示。
- 明确区分已排期、等待执行、正在发布、发布成功、发布失败、等待人工处理和仅需人工发布。
- 导航与角色菜单已加入「内容日历」。

## 8. 测试结果

### 后端专项

- `pytest tests/test_p4_m10_content_calendar.py -q --disable-warnings`：**19 passed**，退出码 0。
- 覆盖：日期范围、品牌隔离、无权限、原始内容未批准、平台版本未批准、伪造 brand_id / 版本 / 审核状态、时区转换、编辑与取消、批量部分失败、并发领取、重复扫描、Worker 重启恢复、执行前审核变化、站点禁用、WordPress 幂等、unknown 不重试、平台版本溯源、P4-M07 / M08 / M09 回归。

### 后端全量

- `pytest -q --disable-warnings`：退出码 0。
- 收集 734 项，其中 3 项跳过，731 项通过。
- 专项与全量测试运行在同一本地 PostgreSQL 数据库，使用真实 ORM、API、权限和 Worker 调用；仅 WordPress 外部 HTTP 使用 FakeWP 替代。

### 前端

- Vitest 全量：`vitest run`，**380 passed**，退出码 0。
- TypeScript：`tsc --noEmit`，退出码 0。
- Next.js 生产构建：`next build`，退出码 0。

### 数据库迁移

- `alembic heads`：`0016 (head)`，单一 head。
- 在临时 PostgreSQL 数据库 `bage_m10_verify` 上执行全新 `upgrade head`：成功，`alembic current = 0016`。
- 执行 `downgrade base`：成功，`alembic current` 为空。
- 再次 `upgrade head`：成功，`alembic current = 0016`。
- 验证完成后已删除临时数据库。

### CI

- 功能提交 `8caf6499c2b6c68501ac18eb2bcc114eab6de9a9` 对应 GitHub Actions Run ID：`49251874464`。
- 结论：`success`。
- Job：`backend` success、`frontend` success、`security` success。
- Run URL：`https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/49251874464`

## 9. 尚未验证事项

- 未连接真实 WordPress 站点执行外部网络发布；测试使用 FakeWP 验证幂等、unknown、错误码和状态回写。
- 未在生产多进程 Worker 集群环境验证并发领取；已通过真实 PostgreSQL 行锁与并发测试覆盖同一排期的原子领取和 fencing。
- 小红书、微信公众号、LinkedIn、行业社区、FAQ、产品知识页仍无真实自动发布连接器，仅支持日历管理与人工发布提示。
- 前端全量 Vitest、TypeScript、Next build 在本地完成；GitHub Actions 的 `frontend` Job 覆盖 TypeScript 与生产构建，未配置 Vitest 全量作业。
