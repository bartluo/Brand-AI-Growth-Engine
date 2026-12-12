# P1-10E 02：完整工具调用链审计

- 阶段：PHASE P1-10E
- 基线 HEAD：`5e4d80902cf3b99c907240c8312f6f1984705351`
- 审计性质：只读源码审计；本文件为新增审计报告，不修改任何业务代码。
- 分类口径与 `01_P1_10E_AUTH_CONTEXT_SOURCE_AUDIT.md` 一致。

## 1. 结论摘要

1. `backend/app/growth/tools.py:409-423` 的统一入口为 `call_tool(name: str, payload: dict) -> dict`，**没有 AuthContext 参数**；第 416 行直接执行 `IMPL[name](payload)`。
2. 全仓检索 `call_tool(` 共 **47 处调用表达式**：生产代码 3 处，测试代码 44 处。生产 3 处为 `orchestrator.py:25`、`orchestrator.py:82`、`executor.py:80`。
3. 生产代码中 `IMPL[...]` 只有 `tools.py:416` 一处；未发现 `backend/app` 或脚本绕过 `call_tool` 直接调用 `t_*` 实现函数。测试中存在大量直接 `call_tool()`，但不经过 HTTP 鉴权。
4. Worker 在调用 Agent 前会重建身份标识并查库复核（`queue.py:601-625`），但不会创建 `AuthContext`，也不会把它传入 `orchestrator.run_agent()` / `call_tool()`。
5. HTTP Agent 入口 `growth.py:41-60` 有 `require_permission("growth.run")` 与 `enqueue_agent_run(ctx=ctx)`；这些检查发生在工具层之外，不能覆盖 `executor.py:80` 的递归 `call_tool`。
6. HTTP 还有多个直接调用下游服务函数的路径（如 `growth.py:98`、`growth_m13.py:36-39`），它们完全不经过 `call_tool`，因此不属于“工具层授权”，但说明工具层不是唯一执行面。
7. 仓库内未发现 cron / APScheduler / Celery / FastAPI `BackgroundTasks.add_task` 的 Agent 调用入口；外部或运行时调度器是否存在为 `UNKNOWN`。

## 2. 调用链矩阵

| 调用入口 | 认证类型 | AuthContext 来源 | 当前是否传入工具层 | 是否可验证调用者品牌权限 |
|---|---|---|---|---|
| HTTP JWT 触发 Agent Run：`routers/growth.py:41-60` | JWT | `Depends(get_auth_context)` → `middleware.py:84` | 否；`ctx` 只用于 `enqueue_agent_run`，未进入 job params 或工具层 | 否。HTTP 依赖与 Worker 入队前有校验，工具层无法校验 |
| HTTP DB API Key 触发 Agent Run：同上，`X-API-Key` | DB API Key | `api_key_service.py:127` | 否；只传 `api_key_id/org_id/source` 到队列 | 否。Worker 有部分复核，工具层无 |
| HTTP 静态 env Key 触发 Agent Run | 静态 env Key | `api_key_service.py:184/191` | 否；`queue.py:63-68` 在入队阶段 fail-closed 拒绝 | 不适用；未进入工具层 |
| HTTP 直接执行增长任务：`growth.py:159-166` | JWT / DB API Key | HTTP 中间件 + `Depends(get_auth_context)` | 否；`execute_task()` 无 ctx 参数 | 否；HTTP 有 `require_resource_brand(GrowthTask, "task_id")`，工具层无 |
| HTTP 直接调用下游服务：`growth.py:98/238`、`growth_m13.py:36-39/97-100/145-149/179-182` | JWT / DB API Key | HTTP 中间件 | 不适用，未进入 `call_tool` | 不适用；授权由 HTTP 守卫决定，工具层无可见性 |
| Worker 执行 Agent：`queue.py:599-631` | 无 AuthContext；从 job params 恢复 `source/user_id/api_key_id` | Worker 查库重建，不构造 AuthContext | 否；`run_agent(entity_id)` 不接收身份 | 否。Worker 在工具层前查库复核，但工具内部无法验证 |
| `source=user` Worker 复核 | JWT 派生身份标识 | `queue.py:432-444` 用 `ResolvedUser.load()` 重读 DB | 否 | 部分：重新检查 active 与 `can_access_brand`，未重新检查 permission code |
| `source=api_key` Worker 复核 | DB API Key 标识 | `queue.py:349-414` 重读 `ApiKey` | 否 | 部分：检查状态/撤销/过期/组织/品牌 scope，未重新检查 permission code |
| `source=system` Worker 复核 | 无主体身份 | `queue.py:448-450` 仅检查实体品牌一致 | 否 | 否；仓库内未发现生产 system 入队调用 |
| 内部 Agent 模式计划：`orchestrator.py:39-94` | 无 | 无 | 直接进入 `call_tool` | 否 |
| `executor.py:80` 递归调用工具 | 无 | 无 | 直接传 payload | 否 |
| 测试直接 `call_tool()`：44 处 | 无 | 无 | 直接传 payload | 否 |
| 直接调用 `IMPL` / `t_*` | 无生产调用点 | 无 | 不适用 | 不适用；`IMPL[name]` 仅 `tools.py:416` |
| 定时任务 / 后台任务 | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `UNKNOWN`；仓库内未发现 Agent 调度入口 |
| 仓库外内部调用者 | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` |

## 3. 生产调用点证据

### 3.1 统一工具入口

`backend/app/growth/tools.py`：

- `409`：`def call_tool(name: str, payload: dict) -> dict:`
- `410-412`：调用 `_validate(payload, name)`，只检查工具名和 `spec.required` 键是否 truthy。
- `413-415`：校验失败返回 `unknown_tool_or_missing_param`。
- `416`：`return IMPL[name](payload)`
- `418-419`：`t_` 实现异常被包装为 `{"ok": False, "error": ...}`。

没有 `AuthContext`、没有 `can_access_brand`、没有 `permission_codes`、没有 `org_id`。

### 3.2 orchestrator

`backend/app/growth/orchestrator.py`：

- `20`：`def _step(run, db, name, tool, payload)`
- `21-24`：写 `TaskLog`，只记录 `payload_keys`，不记录身份来源。
- `25`：`result = call_tool(tool, payload)`
- `39`：`def run_agent(run_id: str)`
- `48`：`brand = str(run.brand_id)`
- `50-75`：按 `run.mode` 生成 `INIT/AUDIT/GROWTH/MONITOR` 计划：
  - `INIT`：`brand_init`、`brand_scan`
  - `AUDIT`：`brand_scan`、`website_audit`、`competitor_scan`
  - `GROWTH`：`growth_plan`、`growth_report`
  - `MONITOR`：`ai_test_run`、`growth_report`
- `80-85`：逐个调用 `_step(run, db, name, tool, payload)`。
- `82`：缺目标 URL 时额外调用 `call_tool("brand_scan", {"brand_id": brand})`。

所有 payload 的 `brand_id` 都来自 `run.brand_id`，不是经过工具层校验的调用者授权。

### 3.3 executor

`backend/app/growth/executor.py`：

- `37`：`def execute_task(task_id: str, *, approved: bool = False, expected_brand: uuid.UUID | None = None)`
- `39-43`：校验 `GrowthTask.brand_id` 与 `expected_brand` 一致。
- `48-64`：检查审批状态并更新任务状态。
- `66-79`：写结果并调用 `ACTION_TO_TOOL`。
- `80-81`：`try_call_tool(...)` → `call_tool(tool_name, tool_payload)`
- `89-95`：审批通过后自动创建 `GrowthRetest`。

这是**内部递归工具调用**：不经过 HTTP Router，不经过 Worker 入队授权，也不携带 AuthContext。

### 3.4 HTTP 入口

`backend/app/routers/growth.py`：

- `41-42`：`POST /growth/runs`，依赖 `require_permission("growth.run")`。
- `43-44`：`payload: AgentRunCreate`、`ctx: AuthContext = Depends(get_auth_context)`。
- `45-55`：创建 `AgentRun`，其中 `triggered_by=payload.triggered_by` 来自请求体而不是 `ctx.user_id`。
- `59`：`await enqueue_agent_run(str(run.id), brand_id=payload.brand_id, ctx=ctx)`。
- `159-166`：`POST /growth/tasks/{task_id}/execute`，依赖 `require_permission("growth.run")` 和 `require_resource_brand(GrowthTask, "task_id")`，调用 `execute_task(...)` 但不传 ctx。

`backend/app/auth/middleware.py:170-171` 的 `get_brand_id()` 会从 JSON body 取 `brand_id`，因此 `create_run` 的 body brand 会由 `BrandAccessMiddleware` 检查；但这仍是 HTTP 层检查，不是工具层检查。

### 3.5 Worker

`backend/app/worker/queue.py`：

- `252-278`：`enqueue_agent_run`
  - `270-271`：`source != "system"` 时 `_verify_brand_access(brand_id, ctx, ...)`。
  - `273`：调用 `_build_job_params`，`ctx` 在此终止，未进入 job params。
  - `276`：`redis.enqueue_job("run_growth_agent", params)`。
- `79-106`：`_build_job_params`
  - `85-89`：公共字段 `entity_id/brand_id/source/enqueued_at`。
  - `91-97`：`api_key` 来源携带 `api_key_id/org_id/auth_type`，不携带权限码与品牌 scope。
  - `98-105`：`user` 来源携带 `user_id/org_id/role_code/auth_type/is_super_admin`，不携带 token、jti、权限码。
- `54-76`：`_resolve_source`
  - `55-60`：`system` 只允许未认证内部调用。
  - `63-68`：静态 env Key 无 DB 身份，拒绝入队。
  - `70-75`：JWT 归一为 `user`。
- `306-337`：`_validate_job_params`
  - `330-337`：Worker 只白名单化 `entity_id/brand_id/source/user_id/api_key_id`；注释明确“授权状态必须由 Worker 重新查库”。
- `417-452`：`_verify_entity_and_authorize`
  - `425-429`：实体 `brand_id` 必须与任务参数一致。
  - `432-444`：`user` 来源重读用户并检查 `can_access_brand`。
  - `445-447`：`api_key` 来源重读 DB Key。
  - `448-450`：`system` 来源不做主体授权。
- `599-625`：`run_growth_agent` 先校验/复核，拒绝则返回 `{"status": "rejected"}`。
- `629-631`：`from app.growth.orchestrator import run_agent as _run_agent` 后 `asyncio.to_thread(_run_agent, entity_id)`。
- `636-645`：`WorkerSettings.functions` 注册 5 个任务，无 `cron_jobs`。

## 4. 测试与脚本中的直接调用

### 4.1 测试直接 `call_tool()`（44 处）

按文件汇总：

| 文件 | 调用行数 | 代表行号 | 说明 |
|---|---:|---|---|
| `backend/tests/test_growth_priority.py` | 3 | 47,52,55 | 注册/错误路径测试 |
| `backend/tests/test_m13_growth.py` | 2 | 196,202 | 工具层 smoke |
| `backend/tests/test_p1_10b_agent_tool_brand_isolation.py` | 24 | 424,436,450,...,825 | content_validate / task_execute / growth_strategies 品牌一致性 |
| `backend/tests/test_p1_10d_content_generate_brand_isolation.py` | 15 | 326,349,363,...,525 | content_generate 品牌一致性及回归 |

这些测试均直接调用 `call_tool`，没有 HTTP 中间件与 `AuthContext`。它们证明了资源一致性校验行为，但不能证明调用者授权。

### 4.2 测试直接 `execute_task()`（6 处）

- `backend/tests/security_audit/test_p1_05_attack_surface.py:466`
- `backend/tests/test_p1_08_growth_approval_tenant_isolation.py:473,496,517,543,565`

其中部分测试 monkeypatch 了 `call_tool`，因此不能作为真实工具执行证据。

### 4.3 测试直接 Worker

- `backend/tests/test_p1_10c_competitor_api_key_isolation.py:698`：`asyncio.run(queue_module.run_growth_agent({}, params))`
- 该测试在 API Key 撤销后直接调用 Worker，验证拒绝路径；未进入 `run_agent/call_tool`。

### 4.4 脚本

- `backend/scripts/p0a1_v1_asgi.py`：伪造 AuthMiddleware，但不调用工具层。
- `backend/scripts/p0a1_v2_integration.py`：构造 AuthContext 并调用非 Agent 入队函数；不进入工具层。
- `backend/scripts`、根目录 `scripts/`、`e2e/` 未发现 `call_tool(...)` 直接调用。

## 5. 未发现或无法确认的入口

| 项目 | 状态 | 说明 |
|---|---|---|
| 生产代码直接调用 `IMPL[name]` | NOT_FOUND | 仅 `tools.py:416` |
| 生产代码直接调用 `t_*` 函数 | NOT_FOUND | 仅 `tools.py` 内定义与注册 |
| `AGENT_ROUTER` 独立模块 | NOT_FOUND | 实际路由是 `orchestrator.run_agent()` 的 mode 分支 |
| cron / APScheduler / Celery | NOT_FOUND | 全仓检索无 Agent 调度配置 |
| FastAPI `BackgroundTasks.add_task` | NOT_FOUND | `authority.py:5` 仅 import 未使用 |
| `source="system"` 生产入队 | NOT_FOUND | 仅 `queue.py:12` docstring 与 `_resolve_source` 支持该值 |
| 仓库外调度器 / 内部 HTTP 调用者 | UNKNOWN | 源码无法证明 |
| Redis payload 被篡改 | UNKNOWN | 当前链路只做白名单化与查库复核，无签名/jti/fencing 证据 |

## 6. 分类汇总

| 分类 | 结论 |
|---|---|
| 已证实问题 | 工具层没有 AuthContext；生产 3 处 `call_tool` 均不传身份；44 处测试直接调用工具入口；Worker 不把身份传入工具层 |
| 潜在风险 | Redis payload 仅白名单化、无签名；`source=system` 是信任标志而非身份；测试直接调用模式若被生产误用可绕过 HTTP 授权 |
| 设计缺陷 | HTTP 授权、Worker 授权与工具授权是三套割裂边界；`call_tool` 无法独立回答“谁在什么授权下调用哪个品牌” |
| 当前仓库无法确认 | 外部调度器、外部内部调用者、Redis 是否被篡改、部署环境是否启用严格模式 |

本结论与 `01_P1_10E_AUTH_CONTEXT_SOURCE_AUDIT.md`、`03_P1_10E_TOOL_PERMISSION_MATRIX.md` 保持一致：HTTP 有可信上下文，Worker 有身份标识与部分复核，工具层没有可信调用者授权。
