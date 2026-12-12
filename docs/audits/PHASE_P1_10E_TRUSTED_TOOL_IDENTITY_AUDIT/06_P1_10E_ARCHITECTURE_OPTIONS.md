# P1-10E 06：工具调用身份架构方案比较

- 阶段：PHASE P1-10E
- 基线 HEAD：`5e4d80902cf3b99c907240c8312f6f1984705351`
- 审计性质：只读架构设计比较；本文件不实施代码变更。
- 分类口径与 `01_P1_10E_AUTH_CONTEXT_SOURCE_AUDIT.md` 一致。

## 1. 设计目标

必须回答的问题：

> 如何让 Agent 工具调用获得可信、可验证、不可由普通 payload 伪造的调用者身份，并在工具执行前完成品牌与权限授权？

由此派生出四条硬约束：

1. 身份必须来自 JWT 或数据库 API Key 的可信解析结果，不能来自 `payload.brand_id`、请求体 `triggered_by` 或测试注入头。
2. 资源归属校验与调用者授权校验必须分开：前者回答“资源属于哪个品牌”，后者回答“调用者是否有权操作该品牌与工具”。
3. Worker 不得被视为天然可信；排队身份必须在执行期用数据库当前状态重新验证。
4. 系统任务不得默认拥有全品牌权限，必须显式绑定品牌范围与执行目的。

## 2. 方案 A：显式传递 AuthContext

示例形态：

```python
call_tool(name, payload, auth_context=auth_context)
```

### 2.1 HTTP 注入

- `AuthMiddleware` 已经写入 `request.state.auth`（`middleware.py:141`）。
- Router 通过 `ctx: AuthContext = Depends(get_auth_context)` 获取（`dependencies.py:22-27`）。
- 创建 Agent Run 的入口可把 `ctx` 传给入队函数；当前 `growth.py:59` 已经传了 `ctx=ctx`，但没有继续传到工具层。
- 直接执行任务的入口 `growth.py:159-166` 目前没有把 `ctx` 传给 `execute_task()`，需在未来实施时补上。

### 2.2 orchestrator 保存与传递

- `run_agent(run_id)` 当前只接收 run ID；`_step()` 当前 `call_tool(tool, payload)`（`orchestrator.py:20-25,80-85`）。
- 方案 A 需要在 run 的执行内存中保存 ctx，并在每次 `_step()` 显式透传。
- 若跨进程/重试，必须传递“授权回执”而不是裸 ctx 字段：主体 ID、来源、授权时间、TTL、run ID、签名/jti；不得传递密钥或可伪造的权限字段作为权威依据。

### 2.3 Worker 恢复可信身份

- Worker 收到 job params 后，按 `source` 分支：
  - `user`：用 `user_id` 重新 `ResolvedUser.load()`，检查 active、org、brand、permission。
  - `api_key`：用 `api_key_id` 重读 Key，检查 status/revoked/expiry/scope/permission。
  - `system`：仅允许显式 scope 与 purpose，不能默认全品牌。
- 当前 Worker 已做部分 DB 复核（`queue.py:349-452`），但只覆盖品牌访问/Key 状态，且结果没有转成工具上下文。

### 2.4 测试构造

- 测试需提供显式 ctx 工厂：指定 user/key fixture、org、brand grants、permission codes。
- 不得默认 anonymous 放行；缺失 ctx 必须失败。
- 已有 44 处直接 `call_tool(name, payload)` 测试调用需要测试 helper 适配。

### 2.5 对现有直接调用的影响

生产直接调用只有 3 处：`orchestrator.py:25,82`、`executor.py:80`。改造范围小。
但方案 A 单独使用有结构性弱点：`AuthContext` 可变、字段众多，容易被某个调用点漏传或错误构造；没有统一的“工具执行前授权”概念。

## 3. 方案 B：独立 ToolExecutionContext

定义专门的工具执行上下文，例如：

- `auth_context`：来自 JWT/DB Key 的可信解析结果。
- `actor_type`：`user` / `api_key` / `system` / `delegated`。
- `actor_id`：用户 ID 或 Key ID；system 为系统主体 ID。
- `org_id`：组织 ID。
- `allowed_brand_ids`：执行期允许的品牌集合。
- `permission_codes`：执行期允许的权限集合。
- `execution_source`：HTTP、worker、scheduler、internal、test 等来源标记。
- `originating_run_id`：发起 run。
- `delegated_by`：委托发起者。
- `authorization_timestamp`：授权计算时间。

### 3.1 可信字段与审计元数据

必须由服务端从可信来源构建，禁止来自 payload：

| 字段 | 可信来源 |
|---|---|
| `auth_context` | JWT 验签后的 `ResolvedUser.load()` 或 DB API Key 记录 |
| `actor_type` | 由认证类型推导 |
| `actor_id` | DB 用户 ID 或 DB Key ID |
| `org_id` | DB 用户/Key 记录 |
| `allowed_brand_ids` | DB 品牌授权记录或 Key scope |
| `permission_codes` | DB RolePermission ∩ Key whitelist 或用户角色权限 |
| `authorization_timestamp` | 服务端时间 |
| `fencing_token` / `jti` | 服务端生成并绑定 run/job |

主要是审计元数据，除非由服务端记录或签名绑定才可作为证据：

| 字段 | 说明 |
|---|---|
| `execution_source` | 表示入口来源，不等于授权 |
| `originating_run_id` | run 标识，需与 DB run 绑定 |
| `delegated_by` | 委托链信息，必须来自服务端 run/job 记录 |
| `purpose` | 系统任务目的，需由内部调用方声明并审计 |
| `request_id` / `job_id` | 追踪字段 |
| `client_ip` / `user_agent` | 环境元数据，不能用于授权 |

### 3.2 优点

- 工具层只依赖一个明确对象，不再从 payload 猜身份。
- 可以表达 Worker 委托、系统任务、API Key、用户直接触发的差异。
- 可以把“可信授权结果”和“审计元数据”分开，避免把来源标记当权限。
- 可以做不可变对象（frozen dataclass / mappingproxy），减少执行期篡改风险。

### 3.3 局限

- 如果只定义对象但没有统一授权门，各工具仍可能忘记检查。
- 需要设计工厂函数，否则测试可能构造出“看起来合法但不可信”的上下文。

## 4. 方案 C：统一授权服务

在 `IMPL[name](payload)` 前调用统一授权服务，例如：

```python
authorize_tool_execution(execution_context, spec, payload, resource)
```

至少检查：

1. 身份有效性：ctx 存在、未过期、主体在 DB 中有效。
2. 品牌访问权限：`payload.brand_id` 或资源真实品牌 ∈ `allowed_brand_ids`。
3. 组织隔离：资源 org 与主体 org 一致。
4. 工具权限码：spec.permission_code ∈ `permission_codes`。
5. 执行来源：HTTP/worker/system/internal 的来源是否符合工具策略。
6. Worker 委托身份：delegation token、TTL、fencing、originating run 绑定。
7. 高风险操作审批：`requires_approval` 必须绑定审批主体、品牌、动作和有效期。
8. 资源一致性：资源真实 brand 与 payload brand 必须一致（若工具带资源 ID）。

### 4.1 性能

- 每次工具调用都查库会带来开销，尤其 Agent 一次运行可能调用多个工具。
- 可以在 run 执行开始时完成一次权威身份解析，后续工具调用使用短 TTL 授权回执；高风险写入工具每次强制重查。
- Key 撤销/用户禁用场景需要 fencing token 或执行中再校验，不能依赖长缓存。

### 4.2 维护成本

- 策略集中在授权服务，工具实现只声明 spec 和资源解析器。
- 新增工具必须声明 `permission_code`、品牌解析方式、副作用等级、审批要求。
- 历史工具迁移成本集中在 spec 与资源解析器，不需要每个工具各写一套身份逻辑。

### 4.3 兼容性

- 可以保留 `call_tool(name, payload, execution_context=None)` 的过渡签名，但生产路径必须 fail-closed。
- 测试旧调用必须显式使用测试 ctx helper，不能走 anonymous fallback。
- 直接 `IMPL` 调用应被 lint、代码评审规范或封装边界禁止。

### 4.4 失败关闭策略

以下任一情况必须拒绝：

- 缺少 `ToolExecutionContext`；
- `auth_context` 不可信或未通过 DB 重解析；
- `allowed_brand_ids` 为空且工具需要品牌；
- 权限码缺失或 spec 未声明；
- 资源归属与 payload/ctx 不一致；
- 委托身份无签名/TTL/fencing；
- 高风险工具无绑定审批；
- 授权服务依赖的 DB 查询失败且无法确认状态。

不得失败开放为 anonymous，不得默认 super_admin，不得用 payload 字段补齐身份。

## 5. 方案比较表

| 维度 | 方案 A：显式传递 AuthContext | 方案 B：独立 ToolExecutionContext | 方案 C：统一授权服务 |
|---|---|---|---|
| 身份可信性 | 取决于调用点是否正确传入；ctx 可变，易被误构造 | 高：可不可变，并明确区分可信字段与审计元数据 | 高：可在执行前从 DB 重新解析并集中判定 |
| 多品牌隔离 | 依赖每个调用点记得校验 | 高：`allowed_brand_ids` 是显式字段 | 高：品牌校验成为执行前硬门 |
| Worker 支持 | 需手工重建 ctx，容易丢失委托链 | 高：可表达 delegated、source、TTL | 高：可统一验证委托与 fencing |
| API Key 支持 | 可传 DB Key ctx，但权限码/状态易漏检 | 高：`actor_type=api_key` 与 `api_key_id` 明确 | 高：执行前重查 Key 状态与 scope |
| 权限码支持 | 弱：只是传字段，不保证检查 | 中高：字段存在，仍需授权门使用 | 高：权限码是授权服务必检项 |
| 向后兼容 | 最高：改动签名即可 | 中：测试需构造 ctx | 中低：所有工具需声明策略，调用需过门 |
| 改造范围 | 小：3 个生产调用点 + 测试 helper | 中：新增 context 模型与工厂 | 中高：新增服务、策略、资源解析与测试 |
| 测试复杂度 | 低，但容易漏测授权组合 | 中：需覆盖字段来源与不可变性 | 高：需覆盖策略矩阵、拒绝语义、审计 |
| 长期维护性 | 低：授权逻辑分散在调用点 | 中高：模型稳定后易于扩展 | 最高：策略集中，新增工具强制受控 |

## 6. 推荐方案

**审计者推荐：采用 B + C 的组合方案，A 仅作为传输机制。**

具体决策：

1. 使用 `ToolExecutionContext` 作为工具层唯一身份上下文模型。
2. 使用统一授权服务作为 `IMPL` 执行前的强制授权门。
3. `call_tool()` 显式接收 `execution_context`，但这只是把 B 的上下文送到 C 的通道，不把 A 单独作为安全边界。
4. `AuthContext` 仍是认证层结果，不直接暴露给工具函数随意读取/修改。
5. 工具实现不再自行判断“谁有权”；它只负责声明资源解析规则和副作用等级。

### 6.1 推荐理由

- 单独 A 只能解决“能不能拿到身份”，不能解决“有没有统一授权”和“身份是否被误构造”。
- 单独 B 能表达身份，但不能防止工具忘记检查。
- 单独 C 能集中检查，但缺少一致的上下文模型，委托、系统任务、审计元数据仍会很混乱。
- B + C 同时满足：可信来源、不可伪造、Worker 委托、API Key 重验、权限码、组织边界、审批、失败关闭和审计一致性。

### 6.2 最小可行实施顺序

1. 定义 `ToolExecutionContext` 与可信工厂（B）。
2. 定义 `ToolSpec` 的授权元数据：required_permission、brand_source、resource_loader、side_effect、requires_approval。
3. 在 `call_tool()` 中加入统一授权门（C），未传 ctx 默认拒绝。
4. 改造 3 个生产调用点，透传 ctx/execution context。
5. 改造 Worker 重建上下文并加 fencing。
6. 用 `05` 中的 18 项测试验证边界。

详细阶段划分见 `07_P1_10E_FINAL_AUDIT_REPORT.md`。

## 7. 分类汇总

| 分类 | 结论 |
|---|---|
| 已证实问题 | 单独 A 无法解决工具层授权缺口；当前无统一授权门 |
| 潜在风险 | 仅 A 实施时可能出现漏传、误传、可变 ctx 被篡改 |
| 设计缺陷 | `AuthContext` 直接暴露给工具层会混淆认证结果与执行上下文 |
| 当前仓库无法确认 | 未来是否已有未发现的内部 context 机制；本阶段以当前 HEAD 源码为准 |

本方案比较与 `03_P1_10E_TOOL_PERMISSION_MATRIX.md`、`04_P1_10E_WORKER_AND_API_KEY_IDENTITY_AUDIT.md`、`05_P1_10E_ATTACK_MATRIX_AND_TEST_DESIGN.md` 的建议保持一致：使用 B + C，失败关闭，payload 永远不作为身份来源。
