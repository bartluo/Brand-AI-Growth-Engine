# 01 P1-10E-R1 Implementation Design

- 授权阶段：`PHASE P1-10E-R1`
- 授权基线 SHA：`80578ee825c8a08ccc118a3bd4ef597a58876296`
- 实施提交 SHA：`03bfbc9b043dfb3787df9b516f886b62a0a27975`（实现）、`d6088bb0ddfe1d3df5ec196ab9584b40c346d06f`（CI 回归修复）、`f9d22b0fc40e8d339172ed997b426aee97c5713b`（拒绝语义断言对齐）
- 本文件行号以 `f9d22b0` 源码为准
- 范围：仅建立可信身份来源 → `ToolExecutionContext` → 统一授权服务 → `call_tool` 授权门 → `IMPL` 执行的闭环；不启动 R2/R3/R4。

## 1. 设计结论

本轮采用单一入口授权 + 实现调用门禁的组合：

1. `ToolExecutionContext` 是 frozen dataclass（`backend/app/auth/tool_context.py:42`），品牌与权限均为 `frozenset`，禁止由普通 payload、请求头、`triggered_by` 或 job params 构造。
2. 生产可信工厂仅从服务端认证主体和数据库重建身份：
   - HTTP：`context_for_http`（`backend/app/auth/tool_context.py:206`）
   - Worker user/api_key：`context_for_worker`（`backend/app/auth/tool_context.py:232`）
   - system：`context_for_system`（`backend/app/auth/tool_context.py:257`），空品牌/空权限，默认拒绝
   - 派生：`derive_context`（`backend/app/auth/tool_context.py:274`）
3. 统一授权服务 `authorize_tool`（`backend/app/auth/tool_authorization.py:316`）在任何 `IMPL[name](payload)` 之前执行（`backend/app/growth/tools.py:450`）；任何检查异常均 fail-closed。审批策略：`requires_approval` 工具按真实任务行判定，`APPROVAL_REQUIRED_ACTIONS`（`backend/app/auth/tool_authorization.py:44`）与执行器共用同一集合。
4. `call_tool`（`backend/app/growth/tools.py:438`）要求显式 `execution_context`；缺少上下文直接拒绝。
5. 所有 `IMPL` 条目通过 `_guarded_impl`（`backend/app/growth/tools.py:399`）包装，并由 `ContextVar` `_IN_AUTHORIZED_DISPATCH`（`backend/app/growth/tools.py:394`）限制为只能由 `call_tool` 调用；直接调用 `t_*` 或 `IMPL` 会失败。

## 2. ToolExecutionContext 字段与可信来源

| 字段 | 可信来源 | 说明 |
| --- | --- | --- |
| `actor_type` | 认证来源 + 工厂 | `user` / `api_key` / `delegated` / `system` |
| `actor_id` | JWT user_id 或 ApiKey.id 的数据库记录 | 不采信 payload/triggered_by |
| `auth_type` | 认证中间件 `AuthContext.auth_type` / Worker source | `jwt` / `api_key` / `system` |
| `api_key_id` | 认证主体 `AuthContext.api_key_id` | Worker 侧按 ID 重新查库 |
| `org_id` | DB 重新加载的用户/API Key 组织 | 不采信 job params 快照 |
| `allowed_brand_ids` | `ResolvedUser` / API Key scope 重新计算 | `frozenset[UUID]` |
| `permission_codes` | `ResolvedUser` / 角色权限与 key 权限交集 | `frozenset[str]` |
| `execution_source` | 服务端调用路径 | `http/orchestrator/executor/worker_user/worker_api_key/test` |
| `originating_run_id` | `AgentRun.id` / 签名 job params | 必须绑定真实 run |
| `delegated_by` | Worker 工厂从 source + principal 生成 | 保留原始主体链 |
| `authorization_timestamp` / `expires_at` | 工厂服务端生成 | 每次调用检查有效期 |
| `fencing_token` | 入队 `job_id` 写入 `AgentRun.results`，Worker 执行前原子轮换为 claim token | 防止并发重放与旧任务重放 |
| `request_id` / `job_id` | 请求头或 ARQ job | 审计追踪 |
| `_trust` | 生产工厂或测试工厂显式设置 | 禁止普通 dict/payload 构造 |

数据库重验入口：
- JWT：`reload_jwt_principal`（`backend/app/auth/tool_context.py:102`），检查 `User.status == active` 后由 `ResolvedUser` 重建组织/品牌/权限。
- API Key：`reload_api_key_principal`（`backend/app/auth/tool_context.py:129`），检查 `status/revoked_at/expires_at/brand_scope_mode/scoped_brand_ids/permission_codes` 并重算权限。

## 3. Fail-closed 边界

授权服务在以下任一情况拒绝且不调用实现：上下文缺失、信任标记错误、过期、source 不在白名单、system 主体、payload 注入身份字段、主体在 DB 中失效、组织不匹配、品牌越界、权限码缺失、资源品牌未知/不一致、run/job fencing 缺失或不匹配、审批主体不匹配。审计记录由 `audit_authorization`（`backend/app/auth/tool_authorization.py:139`）统一输出，拒绝以 WARNING、允许以 INFO 记录，logger 为 `auth.tool.authorization`。审核接口的 `reviewer` 由认证身份覆盖请求体（`backend/app/routers/growth.py:227-245`），不能通过 payload 指定执行主体。

## 4. 本轮明确未做的事

- 未修改数据库模型，未新增 Alembic 迁移；fencing token 写入现有 `AgentRun.results` JSONB。
- 未新增权限码；17 个工具均映射到 migration 0011/0012 中已有权限码。
- 未修改前端业务功能。
- 未启动 P1-10E-R2/R3/R4。
