# P4-M11 增长活动与内容战役工作台交付报告

## 1. 授权与交付基线

- 项目：Brand AI Growth Engine
- 仓库：https://github.com/bartluo/Brand-AI-Growth-Engine
- 分支：`master`
- 授权基线：`5e975820fb7650df76350be77bebb8772115e3ee`
- 功能主提交：`112b6cdb11e076f800d5ffb9ce5b07e6f92fa486`
  - `feat(campaigns): add P4-M11 growth campaign workbench`
- 补充修复提交：`5a7aa27f80a70c671a35aad79efaab63efcf4b9d`
  - `fix(campaigns): link existing schedules from campaign workbench`
  - 前端新增“关联已有排期”，把真实 `ContentSchedule` 纳入活动内容计划，并保持内容版本级溯源。
- 数据模型/API/前端/测试功能代码已提交并推送到 `master`。
- 本报告提交为后续 `docs(release)` 提交；推送后的最终 `master HEAD` 以最终验收回复为准。

## 2. 完成范围

本阶段从单篇内容管理升级为围绕业务目标组织的增长活动工作台，复用 P4-M07–P4-M10 已闭环能力：

- 未重建内容编辑器、内容日历、发布连接器、AuthContext、RBAC 或审计中间件。
- 未修改 P1-10E-R1，未重写 P4-M07 WordPress 连接器，未重写 P4-M08/M09/M10。
- 未创建第二套内容资产系统或定时任务系统。
- 活动执行统计全部从真实关联实体计算，不伪造流量、曝光、点击、线索或转化数据。

## 3. 数据模型与迁移

### 3.1 新增模型

| 模型 | 说明 |
| --- | --- |
| `GrowthCampaign` | 增长活动核心实体，包含 `brand_id`、`name`、`description`、`campaign_type`、`objective`、`target_audience`、`start_at`、`end_at`、`timezone`、`status`、`budget_amount`、`currency`、`owner_id`、`planned_content_count`、`platforms`、`created_by`、`updated_by`、时间戳及 `completed_at`/`cancelled_at`/`archived_at`。 |
| `CampaignContent` | 活动与真实内容资产关联，保存 `campaign_id`、`brand_id`、`content_asset_id`、`content_version_id`、可选 `platform_variant_id`/`platform_variant_version_id`、可选 `content_schedule_id`、`content_role`、`planned_publish_at`、`status` 与时间戳。 |
| `CampaignMetric` | 人工录入/外部同步指标记录，保存指标名、类型、目标值、实际值、统计周期、数据来源、记录时间、录入人、备注、`source_kind`、`is_current` 与 `supersedes_id`。 |
| `CampaignTrackingLink` | 活动 UTM 追踪链接，保存原始 URL、生成 URL、UTM 参数、可选内容资产/平台绑定与创建人信息。 |

`brand_id` 一律由服务端从授权上下文和数据库资源推导。客户端伪造品牌归属、跨品牌关联内容、跨品牌关联排期均被拒绝。

### 3.2 Alembic 迁移

- 迁移版本：`0017_growth_campaign_workbench`
- Revision：`0017`
- Down revision：`0016`
- `alembic heads`：`0017 (head)`，单一 head。
- 迁移创建四张活动相关表和必要索引；`campaign_metrics.supersedes_id` 为自引用外键。
- `downgrade base` 会移除四张活动表；`upgrade head` 可重新创建。

### 3.3 迁移验证

已在临时 PostgreSQL 数据库 `bage_m11_verify` 上完成：

1. 全新数据库创建。
2. `alembic upgrade head` 至 `0017`。
3. `alembic current` 确认为 `0017`。
4. `alembic downgrade base`。
5. 再次 `alembic upgrade head` 至 `0017`。
6. `alembic current` 再次确认为 `0017`。
7. 临时验证数据库已删除。

## 4. API 清单

所有接口前缀为 `/api/v1/campaigns`，全部使用真实 `AuthContext` 与品牌隔离。

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| `GET` | `/campaigns` | `content.view` |
| `POST` | `/campaigns` | `content.edit` |
| `GET` | `/campaigns/{id}` | `content.view` |
| `PATCH` | `/campaigns/{id}` | `content.edit` |
| `DELETE` | `/campaigns/{id}` | `content.edit`，软归档 |
| `POST` | `/campaigns/{id}/activate` | `content.publish` |
| `POST` | `/campaigns/{id}/pause` | `content.publish` |
| `POST` | `/campaigns/{id}/complete` | `content.publish` |
| `POST` | `/campaigns/{id}/cancel` | `content.publish` |
| `GET` | `/campaigns/{id}/overview` | `content.view` |
| `GET` | `/campaigns/{id}/contents` | `content.view` |
| `POST` | `/campaigns/{id}/contents` | `content.edit` |
| `PATCH` | `/campaigns/{id}/contents/{content_id}` | `content.edit` |
| `DELETE` | `/campaigns/{id}/contents/{content_id}` | `content.edit` |
| `GET` | `/campaigns/{id}/metrics` | `content.view` |
| `POST` | `/campaigns/{id}/metrics` | `content.edit` |
| `PATCH` | `/campaigns/{id}/metrics/{metric_id}` | `content.edit`，保留历史 |
| `GET` | `/campaigns/{id}/tracking-links` | `content.view` |
| `POST` | `/campaigns/{id}/tracking-links` | `content.edit` |

列表支持 `brand_id`、`status`、`campaign_type`、`q` 筛选与 `page`/`page_size` 分页。查询接口对越权品牌返回 403，对不属于授权范围的活动返回 404，不泄露资源存在性。

## 5. 活动管理能力

### 5.1 生命周期

支持状态：`draft`、`planned`、`active`、`paused`、`completed`、`cancelled`、`archived`。

状态流转受服务端状态机约束：

- `draft → planned/active/cancelled/archived`
- `planned → active/cancelled/archived`
- `active → paused/completed/cancelled/archived`
- `paused → active/completed/cancelled/archived`
- `completed/cancelled → archived`
- `archived → 不可变更`

`DELETE /campaigns/{id}` 为软归档，不物理删除关联内容、KPI 历史或追踪链接。

### 5.2 活动计划

支持创建目标、起止时间、时区、计划内容数量、参与平台、预算、负责人和目标受众。活动类型支持品牌曝光、产品推广、获客转化、SEO/GEO 内容增长、节日营销、品牌活动和自定义活动。

计划与实际在 API 和前端分别展示：

- 计划：目标、受众、起止时间、时区、计划内容数、平台、目标值。
- 实际：已关联、已审核、已适配、已排期、已发布、失败、待人工处理与完成率。

## 6. 内容关联与溯源

每个活动可关联多篇内容；同一内容也可按业务规则关联多个活动。关联保存真实实体 ID，不保存标题或文本副本。

溯源链路：

`GrowthCampaign → CampaignContent → ContentAsset → ContentVersion → ContentPlatformVariantVersion → ContentSchedule → PublishingRecord`

服务端校验：

- 内容资产必须属于活动品牌且认证上下文可访问。
- 内容版本必须属于该内容资产。
- 平台适配版本必须属于同一内容资产、同一品牌，并可追溯到所选内容版本。
- `content_schedule_id` 必须与同一品牌、同一内容资产、同一内容版本一致；如指定平台版本，还要求排期与平台版本一致。
- 跨品牌内容、跨品牌排期、版本不匹配均返回业务错误。
- 重复关联按 `(campaign_id, content_asset_id, content_version_id, platform_variant_version_id, content_schedule_id)` 去重。

前端活动内容管理支持从现有资产选择内容、查看内容版本、查看排期与发布状态、关联已有日历排期，且不创建内容副本。

## 7. 活动执行统计

统计由服务端从关联真实数据计算，前端不写死统计值。

计算来源：

- 已关联内容数：`CampaignContent`
- 已审核内容数：`ContentAsset.status = approved`
- 平台适配完成度：`ContentPlatformVariantVersion`
- 已排期内容数：`ContentSchedule`
- 已发布内容数：`PublishingRecord.publish_status`
- 发布失败数：`PublishingRecord` 失败状态或 `ContentSchedule.schedule_status = failed`
- 待人工处理数：`needs_review`、失败发布和发布后缺链接等状态
- 完成率：`已关联内容数 / planned_content_count`，上限 100%，与发布成功率分开展示
- 角色分布、资产状态分布、平台分布：从 `CampaignContent` 与关联实体实时汇总

活动关联不改变原有审核规则，不绕过 Worker 二次审核，也不在活动模块创建未经审核的发布任务。排期取消或失败会正确反映到统计中。

## 8. KPI 与数据来源

`GET /campaigns/{id}/overview` 返回系统计算指标；`GET/POST/PATCH /campaigns/{id}/metrics` 管理人工录入和外部来源记录。

系统计算指标：

- `content_output`：内容产出数量
- `approved_content`：内容审核通过数量
- `published_count`：发布数量
- `publish_success_rate`：发布成功率
- `plan_completion_rate`：计划完成率

人工/外部指标支持：线索数量、转化数量、曝光量、点击量、内容产出数量、发布数量、自定义指标等。

数据真实性约束：

1. 已有真实数据的指标从现有系统计算，不落库为伪快照。
2. 曝光量、点击量、线索量、转化量等没有外部数据源时不自动填充。
3. 人工录入必须记录 `data_source`、`recorded_at`、`entered_by` 与备注。
4. 外部流量数据源仅预留 `source_kind = external` 与历史结构，本阶段未声称接通。
5. `PATCH` 不覆盖历史记录：旧记录标记 `is_current = false`，新记录通过 `supersedes_id` 建立修正链。

## 9. UTM 追踪链接

每个活动可生成多条渠道追踪链接，支持绑定内容资产和平台，支持复制完整 URL。

支持参数：

- `utm_source`
- `utm_medium`
- `utm_campaign`
- `utm_content`
- `utm_term`

安全与编码：

- 仅允许 `http`/`https`。
- 拒绝 `javascript:`、`data:` 等危险协议。
- 拒绝空白、控制字符、反斜杠、userinfo、非法端口和格式错误 URL。
- 使用 `urlsplit`/`urlencode`/`urlunsplit` 正确编码参数。
- 保留原始 URL 中非 UTM 查询参数，覆盖旧 `utm_*` 参数。
- 没有真实域名配置时，允许使用用户提供的合法落地页 URL，不虚构线上域名。
- 生成链接不等于已获得点击或转化数据。

## 10. 前端交付

新增 `/campaigns` 页面，接入现有导航、品牌切换和角色菜单。

- 页面入口：`/campaigns`
- 受保护路由：`ProtectedRoute path="campaigns"`
- 导航：侧边栏“增长活动”
- 角色菜单：`super_admin`、`org_admin`、`brand_manager`、`content_editor`
- 布局：`WITH_LAYOUT_PREFIXES` 已包含 `/campaigns`

功能：

- 活动列表：名称、品牌、类型、起止时间、状态、内容数、执行进度、创建时间；支持筛选与分页。
- 活动详情：基本信息、目标、计划/实际统计、内容计划、平台分布、审核进度、发布排期、发布结果、KPI、UTM 链接、审计活动。
- 活动操作：启动、暂停、完成、取消、归档。
- 内容关联：选择已有资产和版本、角色、计划发布时间、已有排期；提交真实实体 ID，不夹带伪造 `brand_id`。
- KPI：明确显示“系统 / 人工 / 外部”来源标签。
- UTM：实时预览、生成、复制完整 URL。
- 状态：加载中、空数据、错误、403 无权限均有可见状态。

所有统计来自真实 API 响应，前端无静态 JSON 或固定统计数字。

## 11. 与内容日历衔接

- 复用 P4-M10 的 `ContentSchedule` 与 `PublishingRecord`。
- 活动侧只做关联与读取，不创建第二套定时任务。
- 前端可选择同一内容资产和版本的已有排期。
- 服务端校验排期品牌、内容资产、内容版本和平台版本一致性。
- 审核与发布仍走 P4-M10/P4-M09/P4-M07 原流程，活动模块不绕过 Worker 二次审核。

## 12. 测试结果

### 12.1 后端

- P4-M11 专项：`pytest tests/test_p4_m11_growth_campaign.py -q`
  - 结果：`12 passed`
  - 覆盖：活动创建/编辑/状态变更、品牌隔离、无权限拒绝、伪造品牌拒绝、跨品牌内容拒绝、内容版本溯源、平台版本溯源、真实统计、排期/发布统计、暂停/完成规则、KPI 来源与历史、UTM 编码与非法协议、归档保留、分页筛选与并发、P4-M08/M09/M10 回归冒烟。
- 全量后端：`pytest -q --tb=short`
  - 结果：`743 passed, 3 skipped`
- 迁移：
  - `alembic heads`：`0017 (head)`
  - 全新数据库 `upgrade head → downgrade base → upgrade head` 全部成功。

### 12.2 前端

- Vitest：`389 passed`（15 个测试文件，含 7 个 P4-M11 页面测试）。
- TypeScript：`tsc --noEmit`，退出码 0。
- Next.js 生产构建：`next build`，退出码 0。
  - `/campaigns` 路由产出：Size `8.14 kB`，First Load JS `124 kB`。
- Vitest、TypeScript、Next build 均在本地顺序执行通过，避免并行构建导致 `.next/types` 临时竞争。

### 12.3 GitHub Actions

- 最新 CI Run ID：`49263462439`
- URL：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/49263462439
- 结论：`success`
- Job 状态：
  - `Database Migrations (Alembic + pgvector)`：`success`
  - `Backend Tests (pytest)`：`success`
  - `Frontend Checks (tsc + Next build)`：`success`

功能主提交对应 CI Run ID：`49261532264`，结论同为 `success`。

## 13. 尚未验证事项

1. 未接入 Google Analytics、Search Console 或第三方平台统计 API；外部曝光/点击/线索/转化仅支持人工录入与预留结构，不做自动采集或伪造。
2. 未在真实生产 WordPress 站点上验证活动维度发布回传；本阶段验证基于测试数据库、真实 API 流程和 CI 容器。
3. 未做生产高负载压测；并发修改一致性通过后端专项测试验证。
4. GitHub Actions 的 `Frontend Checks (tsc + Next build)` 不运行 Vitest；`389 passed` 为本地执行结果。
5. 外部人工录入指标的真实性依赖录入人和数据来源，本系统只保证来源、时间、操作者和历史可追溯，不替代外部数据审计。
