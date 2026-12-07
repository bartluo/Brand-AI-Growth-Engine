# 03 · 异步任务与 Worker 租户隔离审计（P1-05）

**审计基线：** `cdc615245e86fb15e98b14c90e7825119ea894bb`

**范围：** ARQ 队列（`backend/app/worker/queue.py`）、后台实体处理管线、增长任务执行器、
复测生成、权威信源检查、Growth Agent 工具层。

**结论先行：** 未发现 Worker 侧可被 `task_id` 篡改利用的跨品牌执行路径；队列采用
“入队校验 + Worker 二次实体归属校验 + 用户权限复查”的三层 fail-closed 模型。
存在 3 项 P3 级防御纵深/可用性观察项，不计为已确认漏洞。

---

## 1. 异步入口与 Worker 清单

### 1.1 ARQ 队列任务（5 个）

| Worker 函数 | 队列任务名 | 入队函数 | 入队调用方 | 实体模型 | 实体品牌校验 | 结论 |
|---|---|---|---|---|---|---|
| `process_document` | `process_document` | `enqueue_document_processing`（L71-103） | `knowledge.py` L109、L167 | `KnowledgeDocument` | 入队 `_verify_brand_access` + Worker 重读 `doc.brand_id` 比对 | 安全 |
| `run_website_audit` | `run_website_audit` | `enqueue_website_audit`（L106-132） | `website_audits.py` L43、L110 | `WebsiteAudit` | 同上（`audit.brand_id`） | 安全 |
| `run_ai_test_task` | `run_ai_test_task` | `enqueue_ai_test`（L135-161） | `ai_tests.py` L95 | `AITestRun` | 同上（`run.brand_id`） | 安全 |
| `generate_content_asset` | `generate_content_asset` | `enqueue_content_generation`（L164-190） | `content.py` L118 | `ContentAsset` | 同上（`asset.brand_id`） | 安全 |
| `run_growth_agent` | `run_growth_agent` | `enqueue_agent_run`（L193-219） | `growth.py` L59 | `AgentRun` | 同上（`run.brand_id`） | 安全 |

**三层模型（源码事实）：**

1. **入队阶段** `_verify_brand_access`（`queue.py` L56-68）：缺少 `ctx`、匿名、
   或 `ctx.can_access_brand(brand_id)` 为假 → 抛 `PermissionError`，不入队。
2. **Worker 参数解析** `_validate_job_params`（L226-266）：旧格式（仅 entity_id 字符串）
   直接拒绝；缺少 `entity_id/brand_id/source` 拒绝；`source` 非 `user/system` 拒绝。
3. **Worker 执行前** `_verify_entity_and_authorize`（L269-300）：
   - 重新从数据库读取实体，比较 `实体.brand_id` 与任务参数 `brand_id`，不一致拒绝；
   - `source == "user"` 时用 `ResolvedUser` 反查用户当前仍可访问该品牌，权限被撤销后拒绝；
   - `source == "system"` 仍需显式 `brand_id`，不做用户校验（系统任务语义）。

**篡改风险核对：** 即使攻击者伪造队列消息把 `entity_id` 换成他品牌实体，Worker 会因
`实体.brand_id != params.brand_id` 拒绝；若同时改 `brand_id`，则 `source=user` 时因
`user.can_access_brand` 不通过而拒绝。**未复现跨品牌执行。**

### 1.2 同步“类异步”业务（无队列）

| 入口 | 业务函数 | 资源归属 | 授权位置 | 结论 |
|---|---|---|---|---|
| `POST /api/v1/authority-sources/{source_id}/check` | `check_source`（同步单页抓取） | `AuthoritySource.brand_id` | `require_resource_brand`（路由依赖，先于抓取） | 安全 |
| `POST /api/v1/growth/tasks/{task_id}/execute` | `execute_task`（同步工具调用/外部动作门） | `GrowthTask.brand_id` | `require_resource_brand` | 安全 |
| `POST /api/v1/growth/retests/{retest_id}/run` | `run_retest` | `GrowthRetest.brand_id` | `require_resource_brand` | 安全 |
| `POST /api/v1/growth/retests/create` | `create_retest_for_task` | `GrowthTask.brand_id` | 路由先取 task → `assert_brand_access`（P1-02） | 安全 |
| `POST /api/v1/growth/diagnose` 等 | 诊断/策略/计划生成 | `brand_id`（query） | 全局中间件 | 安全 |
| `execute_task` 内部自动复测 | `create_retest_for_task`（`executor.py` L73） | 采信已授权 task 的 `brand_id` | 由已通过路由守卫的 task 派生 | 安全（by construction） |

### 1.3 Growth Agent 工具层

| 工具 | 品牌来源 | 风险点 | 结论 |
|---|---|---|---|
| `brand_init/brand_scan/website_audit/knowledge_search/content_generate/content_validate/authority_scan/ai_test_run/competitor_scan/growth_plan/growth_report/growth_diagnose/growth_plan_create/growth_cockpit` | `payload["brand_id"]`，由 `run_agent` 用 `run.brand_id` 生成 | 工具层本身不做品牌校验 | 安全（payload 服务端生成、Worker 已校验 run 归属） |
| `t_task_execute` | `payload["task_id"]` | 工具层按 ID 直接执行任务，无品牌校验 | P3（当前不可由请求参数触达） |
| `t_growth_strategies` | `payload["diagnosis_id"]` | 查 `GrowthDiagnosis` 未校验品牌 | P3（当前不可由请求参数触达） |
| `t_growth_retest` | `payload["retest_id"]` | 同上 | P3 |

**说明：** `GET /api/v1/growth/tools` 只返回工具元数据，**不存在**接受任意工具名/任意
payload 的 HTTP 入口；`run_agent` 的执行计划是代码内静态常量（`orchestrator.py` L50-77），
不解析用户文本。因此工具层的“无品牌校验”目前不可由外部请求直接利用，列为防御纵深项。

### 1.4 定时任务 / 回调 / 装饰性 BackgroundTasks

- 未发现 ARQ `cron`、Celery beat、APScheduler 或任何定时调度注册（全仓检索 `cron/scheduled/crontab` 无调度实现）。
- 未发现 HTTP Webhook / 第三方回调路由。
- `authority.py` 导入 `BackgroundTasks` 但未使用；`check_source` 为同步调用。
- `GrowthRetest.scheduled_at` 仅为数据字段，无调度器消费。

---

## 2. 任务写入结果的品牌归属约束

| 写入点 | 品牌来源 | 是否可能写入错误品牌 | 结论 |
|---|---|---|---|
| `generate_content_asset` → `assets/pipeline` | 实体 `ContentAsset.brand_id`（Worker 已校验） | 否 | 安全 |
| `run_ai_test_task` → `AITestResult` | `run.brand_id` | 否 | 安全 |
| `run_website_audit` → `WebsitePage` | `audit.brand_id` | 否 | 安全 |
| `process_document` → `KnowledgeChunk` | `doc.brand_id` | 否 | 安全 |
| `run_growth_agent` → `GrowthTask`/`TaskLog` | `run.brand_id` | 否 | 安全 |
| `create_retest_for_task` → `GrowthRetest` | `task.brand_id` | 否 | 安全 |
| `execute_task` → `TaskLog`/`ApprovalRequest` 读取 | `task.brand_id` / `task.id` | 审批读取不校验品牌 → 见 R4 | **跨链路风险 R4** |

---

## 3. 已识别观察项（未升级为已确认漏洞）

| 编号 | 观察 | 影响 | 分类 |
|---|---|---|---|
| W-1 | API Key 触发异步任务时 `ctx.user_id is None`，Worker `source=user` 分支要求 `user_id`，任务被拒绝 | 功能可用性问题（fail-closed），不是越权 | P3 |
| W-2 | Agent 工具层 `task_execute` / `growth_strategies` / `growth_retest` 按 ID 查库不做品牌校验 | 当前无外部可控入参；一旦未来暴露“任意工具调用”将直接跨租户 | P3 |
| W-3 | `execute_task` 的审批门只按 `task_id` 查 `approved`，不校验审批 `brand_id` | 与 R4 组合可绕过审批；单独不构成读取 | 关联 R4（P2） |

---

## 4. Worker 审计结论

1. **Worker 不存在“改 task_id 即可执行他品牌任务”的路径。** 入队与执行双端均校验实体品牌，
   且执行前复查用户权限（含撤销场景）。
2. **重试/重复执行不绕过授权。** `retry_jobs=True` 时每次重新走 `_validate_job_params` +
   `_verify_entity_and_authorize`；旧格式任务被显式拒绝。
3. **不存在继承 super_admin 或组织越权的异步分支。** `is_super_admin` 仅随任务参数记录，
   不参与 Worker 授权判定；`source=system` 仍需显式品牌。
4. **唯一跨链路问题是 R4（审批记录品牌与任务品牌解耦）**，它不发生在 Worker 内部，
   而是发生在 API 创建审批 → 执行器读取审批的衔接处，已在报告 04/05 单列。
5. 未覆盖范围：Redis 队列传输层加密、Worker 进程隔离、日志脱敏不在本阶段验证范围。
