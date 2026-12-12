# 03 P1-10E-R1 Identity Propagation

- 授权基线 SHA：`80578ee825c8a08ccc118a3bd4ef597a58876296`
- 实施提交 SHA：`03bfbc9b043dfb3787df9b516f886b62a0a27975` / `d6088bb0ddfe1d3df5ec196ab9584b40c346d06f` / `f9d22b0fc40e8d339172ed997b426aee97c5713b`（行号以 `f9d22b0` 为准）

## 1. HTTP → 工具

- `backend/app/routers/growth.py:execute`（`:165`）保留原 HTTP `require_permission` / `resource_brand` 依赖，并新增 `Request`，通过 `context_for_http(request.state.auth, request_id=...)`（`:168`）构造生产上下文传给 `execute_task`。
- 审批审核接口使用认证身份覆盖请求体 `reviewer`（`backend/app/routers/growth.py:227-245`），防止 payload 伪造审批主体。
- `get_auth_context` 仍用于 Agent 入队路由，身份只来自认证中间件；`triggered_by` 只作为审计展示字段，不进入可信主体。
- `backend/app/routers/growth_m13.py` 已检查，无直接调用 `run_agent` / `execute_task` / `call_tool` 的入口。

## 2. orchestrator → 工具

- `run_agent(run_id, execution_context=None)`（`backend/app/growth/orchestrator.py:41`）：缺上下文抛 `PermissionError`。
- 校验 run 品牌在授权范围，若 context 已绑定 run 则 must match；未绑定时通过 `derive_context(..., execution_source="orchestrator")` 绑定。
- `_step`（`backend/app/growth/orchestrator.py:21`）将同一 context 传给全部 `call_tool`，包括官网 URL 为空时的 `brand_scan` 分支（`backend/app/growth/orchestrator.py:27`）。

## 3. executor → 递归工具

- `execute_task`（`backend/app/growth/executor.py:33`）缺 context 抛 `PermissionError`；在任务状态改为 `running` 前调用 `authorize_tool("task_execute", ...)`（`backend/app/growth/executor.py:51`）。授权拒绝按历史 blocked 语义返回 `{"status": "blocked"}` 并写 `authorization_denied` 日志，不进入 running、不调用工具（`backend/app/growth/executor.py:54-60`）。
- 审批检查使用 `approval_reviewer_matches(row.reviewer, execution_context)`（`backend/app/growth/executor.py:87`），且是否需要审批以任务行 `requires_approval` / `EXTERNAL_ACTIONS` 决定（`:74`），`approved=True` 无法伪造 reviewer。
- 递归工具调用统一传 `execution_context`（`backend/app/growth/executor.py:112`）。

## 4. Worker 三类身份

| source | 处理 | 结果 |
| --- | --- | --- |
| user | 用签名 job 中的 user_id 重新查 `User`/`ResolvedUser`，重建品牌与权限，构造 `delegated` context，`delegated_by=jwt:<user_id>` | 保留原始主体与 run 绑定 |
| api_key | 用 api_key_id 重新读 `ApiKey`，检查 active/revoked/expired/org/scope/permission，构造 `delegated` context，`delegated_by=api_key:<key_id>` | 执行期重验撤销/过期/权限变化 |
| system | `run_growth_agent` 在读取任何实体之前直接返回 `system_agent_tool_execution_denied`（`backend/app/worker/queue.py:724-726`）；`context_for_system` 空品牌/空权限且授权服务拒绝 | 不再默认全品牌放行 |

生产调用点：`backend/app/worker/queue.py:756`、`backend/app/worker/queue.py:764` 分别恢复 user/api_key 身份；不存在把 user/api_key 转换为 system 的路径。

## 5. 队列完整性与 fencing

- 独立密钥 `QUEUE_JOB_SIGNING_SECRET` 定义于 `backend/app/core/config.py`，生产校验禁止默认值及与 `JWT_SECRET` 相同；`.env.example` 已增加配置说明。
- `_sign_job_params`（`backend/app/worker/queue.py:57`）对 `entity_id/brand_id/source/enqueued_at/user_id/api_key_id/job_id/originating_run_id/expires_at` 做 HMAC-SHA256 签名。
- `_verify_job_signature`（`backend/app/worker/queue.py:71`）在所有身份校验前执行；`_validate_job_params`（`backend/app/worker/queue.py:390`）统一校验签名与 TTL。
- `enqueue_agent_run`（`backend/app/worker/queue.py:343`）把 `job_id` 作为 `fencing_token` 写入 `AgentRun.results`；Worker 执行前通过 `_claim_agent_run_fencing_token`（`backend/app/worker/queue.py:95`）行锁原子轮换为 claim token，重复签名任务因旧 token 失配被拒绝。
- `_check_run_binding`（`backend/app/auth/tool_authorization.py:224`）在每次工具调用时校验 run 品牌、状态、委托绑定及 fencing token；token 缺失也拒绝。
- Redis job params 中的 `role_code`、`is_super_admin`、品牌快照均不参与授权；被篡改的 actor/signature 因签名不匹配而拒绝。

## 6. 运行期撤销

- 每次 `authorize_tool` 对生产信任上下文执行 DB 重验（`backend/app/auth/tool_authorization.py:316`）。
- 用户禁用、品牌权限移除、API Key 撤销/过期/权限收敛后，同一上下文的后续工具调用会被拒绝。
- 未声称“即时推送撤销”；当前保证是“每次工具调用前重新验证”。
