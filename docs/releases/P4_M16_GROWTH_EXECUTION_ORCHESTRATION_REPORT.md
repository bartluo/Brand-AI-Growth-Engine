# P4-M16 增长执行编排与任务闭环交付报告

- 阶段：P4-M16（增长执行编排与任务闭环）
- 分支：`master`
- 授权基线：`2548d9e9f97da8e288714ecfeee48d42cebd4f5b`
- 功能提交：`0f4f7cdef2564037095900494282a1bc7563bef1`
- CI Run：`49322324692`（对应功能提交 `0f4f7cd`，Database Migrations / Backend Tests / Frontend Checks 三个 Job 全部 success）
- R1 修复基线：`1d664c81740148eb212961b5dc05d66d1c305518`
- R1 修复提交：`310d645a31a391278d814cc49f970d5accb2bc96`
- R1 CI Run：`49564912032`（Database Migrations / Backend Tests / Frontend Checks 三个 Job 全部 success）

---

## 一、实现范围

本阶段把 M15 已批准增长决策转为可执行计划与任务，并只读关联 M07–M15 的真实业务对象：

增长数据 → 增长决策 → 人工批准 → 执行计划 → 执行任务 → 内容生产/优化 → 审核 → 发布 → 效果追踪 → 执行复盘。

未重做 M07–M15，未新增第二套内容系统或发布日历，未修改历史决策证据，未接入广告投放或扣款能力。新增代码：

| 文件 | 说明 |
| --- | --- |
| `backend/app/models/growth_execution.py` | 执行计划、计划历史、执行任务、任务历史四张表模型 |
| `backend/alembic/versions/0022_growth_execution.py` | 迁移 0022（单 head，`down_revision = 0021`） |
| `backend/app/growth_execution/rules.py` | 状态机、任务类型、模板拆解与进度计算纯函数 |
| `backend/app/growth_execution/service.py` | 计划/任务服务、权限与品牌校验、跨模块只读联动 |
| `backend/app/schemas/growth_execution.py` | 写接口契约 |
| `backend/app/routers/growth_execution.py` | `/api/v1/growth-execution` 路由 |
| `backend/tests/test_p4_m16_growth_execution.py` | 后端专项 13 项测试 |
| `frontend/src/app/growth-execution/*` | 六区域工作台 + 14 项页面测试 |
| 导航与守卫 | `side-nav.tsx`、`layout.tsx`、`lib/auth.ts`、`protected-pages.test.tsx`（21 页） |

---

## 二、数据模型与迁移

### 新增 4 张表

| 表 | 说明 |
| --- | --- |
| `growth_execution_plans` | 执行计划：关联已批准决策 ID 与固化决策快照、可选活动、目标/范围/优先级/状态、起止时间、负责人、创建/审批/完成/取消信息 |
| `growth_execution_plan_history` | 计划状态流转追加式历史：action、from/to、actor、备注、payload |
| `growth_execution_tasks` | 执行任务：11 类任务、7 种状态、负责人、截止时间、内容资产/版本、M13 优化任务、活动、平台版本、排期/发布读取关联、完成与结果说明 |
| `growth_execution_task_history` | 任务状态与分派变化追加式历史：action、from/to、actor、备注、前后快照 |

- 所有业务表均带 `brand_id` 与索引；任务关联 M08/M09/M11/M13 对象时使用 `SET NULL`，关联业务对象删除后执行任务与历史仍保留。
- `decision_id` 使用 `RESTRICT`，M15 决策与证据快照不会被 M16 修改或级联删除。
- 部分唯一索引 `uq_growth_exec_plans_decision_name` 防止同一决策重复同名计划；已取消计划不占用名称。
- 迁移 `0022` 为单一 head，`upgrade head → downgrade base → upgrade head` 已在独立临时库验证通过，临时库验证后已删除；未改动 `0021` 及更早迁移。

---

## 三、API

前缀 `/api/v1/growth-execution`，全部使用真实 `AuthContext`：查看沿用 `content.view`，编辑与任务操作沿用 `content.edit`，计划启动/完成/取消等高影响转换沿用 `content.publish`。未新增权限码，未修改现有角色授权。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/overview` | 执行总览：计划数、待启动/进行中/已完成、逾期与阻塞任务 |
| GET/POST | `/plans` | 计划列表 / 从已批准决策创建计划 |
| GET/PATCH | `/plans/{plan_id}` | 计划详情 / 编辑草稿 |
| POST | `/plans/{plan_id}/submit\|start\|complete\|cancel` | 计划状态机动作 |
| GET | `/plans/{plan_id}/tasks` | 计划下任务列表 |
| GET/POST | `/tasks` | 任务列表（含逾期/未分派/类型/负责人筛选）/ 新增任务 |
| GET/PATCH/DELETE | `/tasks/{task_id}` | 任务详情 / 编辑 / 取消建议任务（保留历史） |
| POST | `/tasks/{task_id}/assign\|claim\|start\|block\|resume\|complete\|cancel` | 任务状态机动作 |
| GET | `/tasks/{task_id}/history` | 任务追加式历史 |
| GET | `/tasks/{task_id}/links` | 任务跨模块关联只读聚合 |
| GET | `/decisions/{decision_id}/plans` | 决策关联的所有执行计划 |
| GET | `/decisions/{decision_id}/suggested-tasks` | 按决策类型读取建议任务模板 |

服务端校验：品牌归属、已批准决策、同名计划防重、活动/内容/版本/M13 任务/平台版本跨品牌拒绝；取消与阻塞必须填写原因；已完成任务禁止普通编辑重开；决策快照字段禁止更新。

---

## 四、执行计划与任务闭环

- 计划默认 `draft`，批准决策不会自动启动计划；`submit → pending_review`、`start → in_progress`、`complete/completed`、`cancel/cancelled` 均为显式人工动作。
- 计划创建时复制决策类型、目标、建议、可信度与证据摘要为只读快照；M15 原始 `evidence_snapshot` 不被改写。
- 任务类型支持 `content_research`、`content_create`、`content_revise`、`seo_optimize`、`geo_optimize`、`content_review`、`platform_adapt`、`publish_prepare`、`publish_execute`、`analytics_review`、`other`。
- 任务状态支持 `pending`、`assigned`、`in_progress`、`blocked`、`review_required`、`completed`、`cancelled`；每次重要变化写入追加式历史。
- 任务支持新增、编辑、分派、领取、开始、阻塞、恢复、完成、取消；未分派任务明确显示；逾期查询与筛选在服务端完成。
- 模板仅生成建议任务：增加内容投入、优化现有内容、核查数据三类决策均有可解释拆解；不自动执行外部动作、不修改预算、不投放广告、不扣款。

---

## 五、M07–M15 联动

- **M15 决策**：仅 `approved` 决策可创建正式计划；计划保存 `decision_id` 与只读证据快照；一个决策可查看多个计划。
- **M13 优化任务**：执行任务可关联 `SEOOptimizationTask`，只读取原任务状态与结果；M16 不覆盖 M13 状态，也不伪造优化效果。
- **M08 内容工作台**：内容生产/修改任务关联 `ContentAsset` / `ContentVersion`；审核仍走现有状态机，不绕过审核，不覆盖已发布历史版本。
- **M09 多平台适配**：平台适配任务关联 `ContentPlatformVariant`，真实发布能力仍以现有平台与发布记录为准，不伪造回执。
- **M10 排期**：发布准备完成后进入现有 `ContentSchedule` 流程，不实现第二套日历，不绕过审批、原子领取与 fencing。
- **M07 WordPress 发布**：发布状态与错误摘要读取现有 `PublishingRecord`，M16 不直接调用发布服务、不绕过发布权限，失败记录保持失败状态。
- **M11 活动**：计划与任务可关联同品牌 `GrowthCampaign`，跨品牌引用被服务端拒绝。

---

## 六、前端工作台

新增 `/growth-execution`，六个区域：执行总览、执行计划、任务看板、我的任务、跨模块执行关联、执行历史与复盘。

- 品牌切换、时间筛选、状态筛选、任务类型筛选、负责人筛选、逾期筛选与分页均走真实 API 查询参数。
- 计划创建、提交、启动、完成、取消；任务创建、分派、领取、开始、阻塞、恢复、完成、取消均调用真实接口。
- 加载、空数据、错误、无权限、未分派、逾期、关联对象缺失与历史复盘均有明确展示。
- 已接入侧边导航、布局前缀与 `ROLE_MENUS`（super_admin / org_admin / brand_manager / content_editor）；页面守卫测试同步为 21 页。
- 生产代码无 mock 业务数据；测试桩仅用于前端单测隔离。

---

## 七、测试结果

### 后端

- 专项：`tests/test_p4_m16_growth_execution.py` **13 passed**，覆盖已批准决策、跨品牌决策/活动/内容/优化任务拒绝、计划与任务 CRUD、任务分派领取、状态机非法转换、取消原因、已完成任务锁定、历史完整、逾期/未分派筛选、进度计算、M07–M15 联动、权限与品牌隔离、证据快照只读等要求。
- 全量：**831 passed, 3 skipped**（M15 基线 818 passed + 新增 13）。
- Alembic 单 head：`0022 (head)`。

### 前端

- 全量 Vitest：**21 files / 470 tests passed**（新增 1 个页面测试文件、14 项测试，页面守卫新增用例）。
- `tsc --noEmit`：通过，无错误。
- `next build`：生产构建通过，包含 `/growth-execution` 路由。

### 数据库迁移

- 独立临时库执行 `upgrade head → upgrade head（幂等）→ downgrade base → upgrade head` 全部成功；最终 `alembic current` 为 `0022 (head)`，临时库已删除。

---

## 八、CI

- Run ID：`49322324692`
- 提交：`0f4f7cdef2564037095900494282a1bc7563bef1`
- Job：
  - `Frontend Checks (tsc + Vitest + Next build)`：success
  - `Backend Tests (pytest)`：success
  - `Database Migrations (Alembic + pgvector)`：success

---

## 九、未验证事项

1. 真实 WordPress 站点、GA4、Search Console 的线上端到端联调未在本阶段重复执行；本阶段只读复用 M07/M12 已落库的数据与发布记录。
2. 任务拆解模板采用可解释静态规则，尚未做历史回测调参；模板只生成待办，不自动执行外部动作。
3. 未做大规模数据量下的性能压测；新增查询均带 `brand_id` 与状态/时间索引。
4. 平台适配任务只读取现有平台版本与发布记录；未验证 WordPress 之外平台的真实发布能力（遵循现有能力边界）。
5. 报告提交后由文档变更触发的 CI 未写入本报告；最终 HEAD 的 CI 状态以 GitHub Actions 对应提交运行为准。

---

## 十、P4-M16-R1 修复记录

本轮为 P4-M16 正式交付后的定向缺陷修复，基线为 `1d664c81740148eb212961b5dc05d66d1c305518`。未重新实施 P4-M16，未开展全仓库审计，未改前端业务代码。

### 修复前问题

`backend/app/growth_execution/service.py` 的 `update_task()` 在编辑负责人时隐式改变任务状态：`pending + 分派负责人 → assigned`、`assigned + 清空负责人 → pending`。但历史记录读取的是字段变更后的 `row.status`，导致：

1. 状态已真实变化，历史却显示 `from_status == to_status`，形成“无状态流转”的假记录；
2. `action` 固定为 `updated`，无法区分分派、取消分派与普通字段编辑；
3. `payload` 未保存负责人前后值与变更前的 `status`，追加式历史不足以还原操作；
4. 普通 PATCH 未对负责人派生出的状态变化走状态机校验，存在绕过风险；
5. `note` 固定为“编辑任务”，无法记录真实操作说明。

### 修复方案

1. 在任何字段变更前保存完整 `before` 快照，包含 `status` 与全部可编辑任务字段；同时记录变更前状态与负责人。
2. 新增 `_assignment_edit_transition()`，仅在负责人发生真实变化时派生允许的状态流转：
   - `pending → assigned`，`action = assign`；
   - `assigned → pending`，`action = unassign`；
   - 其他状态或负责人未变时保持 `updated` / `owner_updated`，不生成假状态流转。
3. 派生流转统一通过 `rules.TASK_TRANSITIONS` 校验；在 `rules.py` 中补充 `unassign: assigned → pending`，避免普通 PATCH 绕过状态机。
4. 普通 PATCH 中直接传 `status` 仍返回 `409 STATUS_REQUIRES_ACTION`；`completed` / `cancelled` 任务仍返回 `409 TASK_LOCKED`。
5. 历史行在字段校验与 ORM 变更后、同一事务内写入并一次提交。历史记录包含 `action`、`from_status`、`to_status`、`actor`、操作说明与操作时间；`payload` 包含 `before` / `after` 快照、`owner_before`、`owner_after`、`owner_changed`。
6. `TaskUpdate` 增加可选 `note`（最大 2000 字符），旧客户端无需改动；`assign` / `claim` / `start` / `block` / `resume` / `complete` / `cancel` 专用动作通过 `_task_transition()` 统一补写负责人前后值，行为保持不变。
7. 未修改前端代码，未调整 API 路径与既有请求契约。

### 新增测试

`backend/tests/test_p4_m16_growth_execution.py` 新增 8 项 R1 回归测试：

| 测试 | 覆盖点 |
| --- | --- |
| `test_r1_patch_assign_owner_records_pending_to_assigned` | PATCH 分派负责人记录 `pending → assigned` |
| `test_r1_patch_clear_owner_records_assigned_to_pending` | PATCH 清空负责人记录 `assigned → pending` |
| `test_r1_patch_normal_fields_do_not_create_fake_transition` | 普通字段编辑不产生假状态流转 |
| `test_r1_patch_owner_change_without_status_change_keeps_owner_snapshot` | 状态不变的负责人变更仍记录前后负责人 |
| `test_r1_assign_endpoint_still_records_owner_and_status` | 专用 `assign` 动作保持状态与负责人历史完整 |
| `test_r1_claim_endpoint_still_records_owner_and_status` | 专用 `claim` 动作保持状态与负责人历史完整 |
| `test_r1_failed_patch_does_not_persist_partial_history` | 数据变更失败时不产生部分历史提交 |
| `test_r1_completed_task_still_locked_from_patch` | 已完成任务仍禁止普通编辑 |

### 全量验证结果

| 验证项 | 结果 |
| --- | --- |
| P4-M16 后端专项 | `21 passed, 2 warnings in 16.03s`（原 13 项 + R1 新增 8 项） |
| 后端全量 pytest | `839 passed, 3 skipped, 61 warnings in 381.87s (0:06:21)` |
| Alembic 单 head | `0022 (head)` |
| 前端 TypeScript | `tsc --noEmit` exit code `0` |
| 前端 Vitest | `21 files / 470 tests passed` |
| Next.js 生产构建 | `Compiled successfully`，`31/31` 静态页生成，`/growth-execution` 路由存在 |
| `git diff --check` | 仅 LF→CRLF 提示，无空白错误 |

### CI

- R1 修复提交 CI Run ID：`49564912032`
- 修复提交：`310d645a31a391278d814cc49f970d5accb2bc96`
- 运行结论：`completed / success`
- Job：
  - `Backend Tests (pytest)`：success
  - `Database Migrations (Alembic + pgvector)`：success
  - `Frontend Checks (tsc + Vitest + Next build)`：success
