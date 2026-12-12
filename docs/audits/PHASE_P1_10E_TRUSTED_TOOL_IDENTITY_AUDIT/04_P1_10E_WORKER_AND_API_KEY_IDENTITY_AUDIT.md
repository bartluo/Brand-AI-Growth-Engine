# P1-10E 04：API Key、Worker 与系统任务身份审计

- 阶段：PHASE P1-10E
- 基线 HEAD：`5e4d80902cf3b99c907240c8312f6f1984705351`
- 审计性质：只读源码审计；本文件为新增审计报告，不修改任何业务代码。
- 分类口径与 `01_P1_10E_AUTH_CONTEXT_SOURCE_AUDIT.md` 一致。

## 1. 结论摘要

1. HTTP 入口能把可信身份交给 Worker 入队函数，但**不能把 AuthContext 交给工具层**：`growth.py:59` 传 `ctx=ctx` 给 `enqueue_agent_run`，`queue.py:79-106` 只把身份标识写入 job params，工具层看不到任何身份。
2. Worker 当前有**三种来源标识**：`user`、`api_key`、`system`（`queue.py:31,54-76`）。这只是执行来源分类，不是完整的 `AuthContext`，也不携带权限码、品牌集合快照或委托链。
3. Worker 在调用 `run_agent()` 前会做查库复核：
   - `user`：重读 `ResolvedUser` 并检查 active 与 `can_access_brand()`（`queue.py:432-444`）。
   - `api_key`：重读数据库 Key，检查 existence/status/revoked/expiry/org/brand scope（`queue.py:349-414,445-447`）。
   - `system`：只确认实体品牌与 job `brand_id` 一致，不做主体授权（`queue.py:448-450`）。
4. Worker 复核发生在**工具执行前**，一旦进入 `run_agent()` → `call_tool()`，身份信息全部丢失。权限码在 Worker 阶段没有重新检查，在工具层也没有检查。
5. 数据库 API Key 在排队后被撤销/过期，当前源码会在 Worker 执行期拒绝该任务（`queue.py:367-378`）；但如果 Key 在 Worker 复核通过之后、Agent 运行过程中被撤销，当前没有运行中续期检查或 fencing token，属于**潜在风险**。
6. 静态环境变量 API Key 在 HTTP 层是配置型身份，默认无品牌/无权限，全量模式由配置开关授予全部品牌且 `permission_codes=set()`（`api_key_service.py:165-191`）。Agent 入队时 `_resolve_source` 明确拒绝静态 Key（`queue.py:63-68`），因此它不能进入当前 Agent Worker 工具链。
7. `source="system"` 是信任标志而不是身份：当前仓库未发现生产代码以 system 源入队；如果未来启用，它只能证明“内部调用”，不能证明有权操作任意品牌。当前 system 分支没有任何主体授权检查，属于**设计缺陷**。
8. 系统任务必须绑定来源、品牌范围、执行目的、发起 run、授权时间和过期时间；当前 job params 只有 `entity_id/brand_id/source/enqueued_at` 及少量身份 ID，缺少这些字段（`queue.py:85-105`）。

## 2. API Key 身份行为

### 2.1 数据库 API Key

可信构造链：

- `api_key_service.py:140-162`：按 hash 查 `ApiKey`，拒绝不存在、非 active、已撤销、已过期记录。
- `api_key_service.py:107-137`：从 DB 记录构造 `AuthContext`：
  - `api_key_id=record.id`；
  - `org_id=record.org_id`；
  - `brand_ids` 来自组织内品牌或 `scoped_brand_ids`；
  - `permission_codes` 为 Key 白名单与角色权限交集；
  - `is_super_admin=False`，`is_static_env_key=False`。

入队链：

- `growth.py:59`：`enqueue_agent_run(..., ctx=ctx)`。
- `queue.py:70-75`：JWT 归一为 `user`；`queue.py:63-68`：静态 Key 拒绝；`ctx.auth_type=="api_key"` 且有 DB `api_key_id` 时归一为 `api_key`。
- `queue.py:91-97`：job params 只携带 `api_key_id/org_id/auth_type`，不携带 token、权限码或品牌 scope 快照。

执行期复核：

- `queue.py:349-414` 重读 DB Key 当前状态：不存在/非 active/已撤销/已过期/无 org/跨 org/越 scope/未知 scope mode 均拒绝。
- `queue.py:445-447` 调用该复核。
- 未重新检查 `permission_codes`；也未传给工具层。

结论：数据库 API Key 在 HTTP 构造阶段与 Worker 执行阶段均有 DB 证据支撑，但**工具层仍无身份**，且**权限码未在执行期重检**。分类：可信来源已证实；工具层授权缺口为**已证实问题**；权限码未重检为**潜在风险/设计缺陷**。

### 2.2 静态环境变量 API Key

- 配置来源：`config.py:65-79`，`API_KEYS` 逗号分隔，`ENV_API_KEY_FULL_ACCESS` 控制全量模式。
- 认证：`api_key_service.py:165-191`，使用 `hmac.compare_digest` 常量时间比较。
- 默认收敛：返回只有 `auth_type="api_key"`、`is_static_env_key=True` 的上下文，无 `user_id/api_key_id/org_id/brand_ids/permission_codes`。
- 全量模式：`brand_ids` 为全部 `Brand.id`，`permission_codes=set()`。
- 生产配置校验禁止 `ENV_API_KEY_FULL_ACCESS=true`（`config.py:130-131`）。
- Agent 入队拒绝静态 Key：`queue.py:63-68`。

结论：静态 Key 默认不能越品牌；全量模式是配置型授权而非数据库授权记录。由于 Agent 入队拒绝静态 Key，它**当前不能进入工具层**。分类：设计缺陷（凭据与授权语义混在一起）；是否在非生产误开启为部署层 `UNKNOWN`。

### 2.3 撤销、过期、inactive

| 状态 | HTTP 认证 | Worker 入队 | Worker 执行期复核 | 已在运行中的 Agent |
|---|---|---|---|---|
| `status != active` | `api_key_service.py:149` 返回 None | 已认证 ctx 才会入队，理论上不会出现 | `queue.py:367-370` 拒绝 | 无运行中检查 |
| `revoked_at` 非空 | `api_key_service.py:149` 返回 None | 同上 | `queue.py:371-372` 拒绝 | 无运行中检查 |
| `expires_at` 已过 | `api_key_service.py:151-158` 返回 None | 同上 | `queue.py:373-378` 拒绝 | 无运行中检查 |
| 组织/品牌 scope 变更 | HTTP 构造时按当前 DB 取 | ctx 已构造 | `queue.py:382-411` 按当前 DB 重查 | 无运行中检查 |

结论：排队态撤销/过期已被当前源码覆盖；运行中撤销是**潜在风险**，需要 fencing token 或工具执行前短 TTL 再校验。当前仓库无法证明已发生该场景。

## 3. Worker 身份行为

### 3.1 当前 job params 与身份丢失点

`queue.py:79-106` 构建的公共参数：

- `entity_id`
- `brand_id`
- `source`
- `enqueued_at`

按来源附加：

- `api_key`：`api_key_id`、`org_id`、`auth_type="api_key"`。
- `user`：`user_id`、`org_id`、`role_code`、`auth_type="jwt"`、`is_super_admin`。

其中 `org_id/role_code/is_super_admin` 是身份快照，但 Worker 只白名单保留 `user_id/api_key_id`（`queue.py:329-337`），并未把它们重建为 `AuthContext`。`permission_codes` 和授权品牌集合没有传递，Worker 也不重查权限码。

### 3.2 Worker 复核矩阵

| source | 身份来源 | Worker 执行前检查 | 是否构造 AuthContext | 是否检查权限码 | 是否传入工具层 | 结论 |
|---|---|---|---|---|---|---|
| `user` | `user_id` 来自 JWT ctx | `ResolvedUser.load()` + active + `can_access_brand()`（`queue.py:432-444`） | 否 | 否 | 否 | 品牌访问部分复核；权限码与工具授权缺失 |
| `api_key` | `api_key_id` 来自 DB Key ctx | DB Key status/revoked/expiry/org/brand scope（`queue.py:349-414`） | 否 | 否 | 否 | Key 状态复核较完整；权限码与工具授权缺失 |
| `system` | 无主体 | 实体 brand 与 job brand 一致（`queue.py:425-429,448-450`） | 否 | 否 | 否 | 只有来源标志，没有身份；不得默认全局授权 |

### 3.3 Worker 到工具的断点

`queue.py:599-631`：

- `599-625`：解析、验证、授权复核，失败返回 rejected。
- `629-631`：`asyncio.to_thread(_run_agent, entity_id)` 只传 run ID。
- `orchestrator.py:20-25,80-85`：`_step()` 调 `call_tool(tool, payload)`，无身份参数。

因此，Worker 的授权检查与工具执行之间只有“时间上的先后”，没有“上下文上的传递”。工具函数无法回答“谁在执行、凭什么授权、来源是否可信”。

## 4. 系统内部任务与无用户后台任务

### 4.1 仓库内发现

- `queue.py:54-76` 支持 `system` 源，但要求 `system` 只能由无可信身份的内部调用使用。
- `queue.py:448-450`：system 分支不做主体授权。
- `queue.py:636-645`：`WorkerSettings.functions` 注册 5 个任务函数，未注册 `cron_jobs`。
- 全仓检索未发现 cron / APScheduler / Celery / FastAPI `BackgroundTasks.add_task` 触发 Agent Run 的生产路径。
- `source="system"` 的生产入队调用：NOT_FOUND。
- `growth/signals.py` 只有 `_add_task` 创建 `GrowthTask`，不是调度执行器。

### 4.2 结论

当前仓库中没有已证实的系统自动 Agent 入口，system 身份是**为未来内部调用预留的可信标志**。由于没有主体、品牌授权、目的和委托链，不能把它视为已具备最小权限。分类：**设计缺陷 / 潜在风险**；是否存在仓库外调度器为 `UNKNOWN`。

## 5. 管理员与用户主动触发

- 管理员首先仍是 JWT 用户；权限来自 DB `users.is_super_admin` 或角色权限。`AuthContext` 层已证实不从 payload 或 JWT claim 采信超管（`01` 报告第 10 节）。
- 创建 DB API Key 时禁止 `super_admin` 角色（`api_key_service.py:68-69`、`routers/api_keys.py:212-213`，见 `01` 报告）。
- 用户主动触发 Agent Run 的 HTTP 入口有 `require_permission("growth.run")` 与 `enqueue_agent_run(ctx=ctx)`（`growth.py:41-60`），但身份在进入 `run_agent()` 后丢失。
- 直接执行任务入口有 `require_resource_brand(GrowthTask, "task_id")`（`growth.py:159-166`），但 `execute_task()` 不接收 ctx；递归 `call_tool()` 也没有身份。

结论：HTTP 入口授权是真实存在的，但不能代表工具层授权。管理员/用户主动触发与内部递归执行共用同一个无身份工具入口。

## 6. 必须回答的身份设计问题

### 6.1 Worker 是否应该继承原始用户身份？

不应简单“继承为完整身份”。对 `source=user` 的任务，Worker 应携带**委托身份**：`originating_user_id`、`delegated_by`、`authorization_timestamp`、`originating_run_id`，并在执行前重新从 DB 解析用户当前权限。当前代码只传 `user_id`，且只重查 active 与品牌访问，未重查权限码。

推荐语义：继承“主体标识与委托链”，不继承“授权结论”。

### 6.2 Worker 是否应该使用独立系统身份？

仅当任务确实由系统发起时使用独立系统身份。用户触发或 API Key 触发的任务不得切换为 system，否则会把低权限调用“洗白”成系统权限。当前 `_resolve_source` 禁止持证主体冒充 system（`queue.py:58-62`），这一点应保留。

系统身份必须是最小权限身份：显式 `brand_ids`、显式目的、显式允许工具集、短 TTL、全程审计；不得默认 `is_super_admin=True`，不得默认全品牌。

### 6.3 继承身份时如何避免凭证过期后仍继续执行？

- 执行前重新解析用户/Key 状态：当前 `user/api_key` 分支已部分实现。
- 权限码也必须重新解析：当前未实现。
- 委托快照必须带 `authorization_timestamp` 与 TTL：当前未实现。
- 长任务需要 fencing token 或工具执行前短 TTL 再校验：当前未实现。
- 撤销后排队任务应拒绝：当前 API Key 分支已实现；user 分支由 active/brand 重查覆盖品牌变化，但权限码撤销未覆盖。

### 6.4 系统身份如何防止跨品牌？

- 每个 system 任务必须显式绑定 `brand_ids`（最小集合，最好单品牌）与 `purpose`。
- 授权服务必须校验 `execution_source=system` 且工具的 allowed brands 包含在任务 brand scope 内。
- 禁止 system 身份访问 `is_super_admin` 语义。
- 高风险工具需要额外审批或显式 allowlist。
- 审计日志必须记录 creator/delegator、purpose、run id、brand scope、授权时间。

当前源码只有 `brand_id` 参数一致性检查，没有 scope/purpose/allowlist，因此不能证明最小权限。

### 6.5 API Key 撤销后，已排队任务如何处理？

当前源码会在 Worker 执行前查 DB Key 状态并拒绝撤销/过期任务（`queue.py:349-414`）。这是正确方向。

缺口：一旦复核通过并进入 `run_agent()`，后续工具调用期间不再校验 Key 状态。若撤销发生在运行中，当前代码仍会继续执行。该场景为**潜在风险**，不是已发生事件。

### 6.6 系统任务如何绑定发起来源、品牌范围和执行目的？

当前 job params 不足。推荐最小字段：

- `execution_source`：user/api_key/system/delegated；
- `originating_actor_type`：`user`/`api_key`/`system`；
- `originating_actor_id`；
- `delegated_by`；
- `originating_run_id`；
- `allowed_brand_ids`；
- `purpose`；
- `authorization_timestamp`；
- `expires_at`；
- `fencing_token`。

其中 `allowed_brand_ids/purpose/authorization_timestamp/fencing_token` 必须参与授权，而不是仅作审计元数据。

### 6.7 是否需要区分用户身份、系统身份和委托执行身份？

需要。至少三类：

1. `user`：JWT 主体，权限来自 DB 用户与角色。
2. `system`：内部服务主体，权限来自显式任务授权，不能默认全品牌。
3. `delegated execution`：Worker 代表 user/api_key 执行，主体标识来自上游，但权限在执行期重新解析。

当前 `source` 字段只能粗粒度表达来源，不能表达“谁委托、何时授权、允许做什么”。

### 6.8 是否默认系统任务可以访问全部品牌？

不可以。当前 system 分支没有主体授权，若未来有人以 system 源入队，它只能依赖 job `brand_id` 与实体归属一致。没有额外品牌 scope 或工具 allowlist，意味着 system 可能访问任何被显式指定 brand_id 的品牌。该设计不可接受，应视为需要补强的**设计缺陷**。

## 7. 分类汇总

| 分类 | 结论 |
|---|---|
| 已证实问题 | Worker 不构造/传递 AuthContext；`run_agent(entity_id)` 丢失身份；system 分支无主体授权；API Key 权限码未在执行期重检 |
| 潜在风险 | API Key 运行中撤销不续检；Redis 参数仅白名单化无签名/fencing；未来 system 任务可能越品牌 |
| 设计缺陷 | `source` 是来源标志而非完整身份模型；缺少 `purpose/originating_run_id/delegated_by/authorization_timestamp/TTL`；静态 Key 凭据与授权语义混在一起 |
| 当前仓库无法确认 | 仓库外调度器是否存在；生产是否使用 system 源；Redis 是否会被非 Worker 写入；生产 `ENV_API_KEY_FULL_ACCESS` 实际值；运行中撤销是否实际发生 |

本结论与 `01_P1_10E_AUTH_CONTEXT_SOURCE_AUDIT.md`、`02_P1_10E_TOOL_CALL_CHAIN_AUDIT.md`、`03_P1_10E_TOOL_PERMISSION_MATRIX.md` 保持一致：HTTP 身份可信，Worker 身份部分复核，工具层没有可信身份。
