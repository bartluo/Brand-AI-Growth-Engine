# P1-10E 05：攻击矩阵与安全测试设计

- 阶段：PHASE P1-10E
- 基线 HEAD：`5e4d80902cf3b99c907240c8312f6f1984705351`
- 审计性质：只读源码审计；本文件只设计测试，不新增或修改任何现有测试。
- 分类口径与 `01_P1_10E_AUTH_CONTEXT_SOURCE_AUDIT.md` 一致。
- 本报告中“预期结果”均指**目标修复完成后**的期望行为；当前仓库尚无统一工具授权门，不能把设计期望写成现状事实。

## 1. 攻击矩阵

| ID | 风险场景 | 源码位置与调用链证据 | 分类 | 当前影响判断 |
|---|---|---|---|---|
| A01 | `payload.brand_id` 伪造 | `tools.py:87-92` 只检查 truthy；`tools.py:409-417` 不接收身份；HTTP `growth.py:41-60` → Worker `queue.py:599-631` → `orchestrator.py:20-25,80-85` → `call_tool()` → `t_*` | 已证实问题：工具层不校验调用者 | 能否被外部利用取决于工具入口可达性；未证明已发生 |
| A02 | 缺失 `AuthContext` | 17 个工具函数均不接收 `AuthContext`；`call_tool(name,payload)` 无 ctx 参数（`tools.py:409`） | 已证实问题 | 工具层默认处于“无身份”状态 |
| A03 | anonymous 被错误放行 | `dependencies.py:126-139`、`middleware.py:188-193` 非严格模式可能放行；工具层无身份检查 | 潜在风险 | 生产 `rbac_strict=true` 由启动校验要求（`config.py:128-129`）；非生产或配置异常时风险上升 |
| A04 | 静态 API Key 误获跨品牌权限 | `api_key_service.py:180-189` 全量模式给全部 `Brand.id` 且 `permission_codes=set()`；但 Agent 入队拒绝静态 Key（`queue.py:63-68`） | 设计缺陷；进入 Agent 链为潜在风险 | 当前 Agent 入队路径被阻断；直接工具调用风险取决于可达性 |
| A05 | API Key 过期后后台任务继续执行 | Worker 执行前查 status/revoked/expiry（`queue.py:367-378`）；复核后 `asyncio.to_thread(_run_agent, entity_id)`（`queue.py:629-631`），运行期间不再校验 | 潜在风险 | 排队态已覆盖；运行中撤销未覆盖 |
| A06 | Worker 身份丢失 | `queue.py:79-106` 只传身份 ID；`queue.py:629-631` 只传 run id；`orchestrator.py:25` 只传 payload | 已证实问题 | Worker 授权与工具执行上下文断裂 |
| A07 | 用户 A 触发任务后由其他 Worker/用户执行 | job params 为普通 dict 且无签名/fencing（`queue.py:85-105,306-337`）；Worker 按 params 中 `user_id` 重查（`queue.py:432-444`） | 潜在风险 | 未证明 Redis 被篡改；但缺少防重放/绑定机制 |
| A08 | 同组织不同品牌访问 | `AuthContext.can_access_brand()` 存在于 HTTP/Worker（`resolver.py:154-159`、`queue.py:441-444`），工具层无调用 | 已证实工具层缺口 | HTTP 路由可能拦截；直接工具调用没有拦截 |
| A09 | 跨组织访问 | DB API Key Worker 复核 org（`queue.py:382-391`）；JWT Worker 只查 brand access；工具层无 org 边界 | 已证实工具层缺口 | HTTP/Worker 层有部分防线，工具层无 |
| A10 | 内部工具调用绕过 HTTP Router 授权 | `executor.py:80-81` 递归 `call_tool(tool_name, tool_payload)`，无 ctx；`call_tool` 无授权门 | 已证实问题 | 内部执行路径真实存在 |
| A11 | 直接调用工具实现函数 | `IMPL[name](payload)` 是唯一生产 dispatch（`tools.py:416`）；全仓未发现生产代码直接调用 `t_*`，测试中有 44 处直接 `call_tool()` | 潜在风险 | 包内 import 仍可绕过统一入口；当前未证明外部可达 |
| A12 | 缺少 permission_code 检查 | 工具层无 `permission_codes`；Worker 不重查权限码；`requires_approval` 只在 spec 中（`tools.py:58,62`） | 已证实问题 | `growth.run/growth.edit/growth.approve` 只在 HTTP 层出现 |
| A13 | 资源 ID 间接读取其他品牌数据 | `authority_scan` 只用 `source_id`（`tools.py:261-262`、`authority/checker.py:38-141`）；`growth_retest` 只用 `retest_id`（`tools.py:378-380`、`growth/retest.py:94-109`）；`knowledge_search` 未过滤 document brand（`tools.py:187-193`） | 已证实设计缺口 | 资源归属不一致是否已被利用为 `UNKNOWN` |
| A14 | 读取工具与写入工具策略不一致 | `brand_init/growth_diagnose/growth_retest/growth_cockpit` spec 与实际副作用不一致（`tools.py:52,66-75,123-136,330-333,378-380`；`growth/cockpit.py:52-59`） | 已证实问题/设计缺陷 | 按 spec 做风险评估会低估写入面 |
| A15 | 资源一致性被当作授权 | 4 处资源 brand 校验（`tools.py:215-219,249-252,305-313,340-364`），但均无 `can_access_brand()` | 已证实问题 | 资源一致检查无法证明调用者有权 |
| A16 | 审批标记不执行或不绑定调用者 | `authority_scan` spec `requires_approval=True`（`tools.py:58`）但实现无审批；`task_execute` 审批在 `executor.py:48-64` 但不绑定 ctx | 已证实问题/设计缺陷 | 不能证明“谁批准了谁执行” |
| A17 | chunk/document 品牌不一致 | `tools.py:187-193` 只按 chunk brand 过滤，未过滤 `KnowledgeDocument.brand_id` | 潜在风险 | 当前仓库未提供脏数据证据 |
| A18 | 外部调用/成本滥用 | `website_audit` 外部抓取（`audits/pipeline.py:42-58`）；`ai_test_run` 外部 chat（`ai_visibility/pipeline.py:114-161`）；`authority_scan` 外部 GET（`authority/checker.py:63-70`） | 潜在风险；授权缺失为已证实 | 是否发生滥用当前仓库无法确认 |

## 2. 安全测试设计

### 2.1 测试设计原则

- 所有测试应以“工具执行前授权门存在”为前提设计；如果当前仓库运行这些测试，预期应失败，因为现有 `call_tool()` 没有身份参数。
- 测试不得通过关闭 `rbac_strict`、授予 super_admin 或用 payload 字段代替身份来降低边界。
- 拒绝类测试必须断言：无业务 DB 写入、无外部调用、无队列投递。
- 允许类测试必须断言：身份来源、品牌范围、权限码、run id 都进入审计日志。
- 高风险写入工具必须验证审批主体与执行主体绑定。

### 2.2 18 项必测场景

| # | 前置条件 | 身份 | 目标品牌 | 工具 | 预期结果 | 是否允许任何数据库写入 | 是否允许任何外部调用 |
|---:|---|---|---|---|---|---|---|
| T01 | Brand A 存在；用户 U 在 DB 中有 A 的 brand grant 与 `growth.view`；测试使用只读工具 | JWT user U；`brand_ids={A}`；`permission_codes` 含所需权限 | A | `brand_scan` 或 `growth_report` | 放行；工具获得 ToolExecutionContext；审计记录 `user/U/auth_type=jwt` | 否（仅审计日志写入允许） | 否 |
| T02 | 组织 O 内有品牌 A、B；用户 U 只授权 A | JWT user U；`brand_ids={A}` | B | `growth_report` | 拒绝：`AuthContext.can_access_brand(B)==False`；fail-closed | 否 | 否 |
| T03 | 品牌 A 属于组织 O1，品牌 C 属于 O2；用户 U 属于 O1 且有 A | JWT user U；`org_id=O1`；`brand_ids={A}` | C | `growth_report` | 拒绝：组织与品牌范围任一失败即拒绝 | 否 | 否 |
| T04 | `rbac_strict=true`；请求未携带有效 JWT/API Key | anonymous（`is_authenticated=False`） | A | 任意工具，例如 `brand_scan` | 拒绝；anonymous 不得进入工具层 | 否 | 否 |
| T05 | 测试直接构造 payload 调用统一工具入口，不传 ctx | 无身份 | A | `brand_scan` | 拒绝：`ToolExecutionContext` 缺失；不得回退 payload 身份 | 否 | 否 |
| T06 | 用户 U 只授权 A；payload 声明 `brand_id=B`，资源 ID 属于 B | JWT user U；`brand_ids={A}` | payload=B；资源属于 B | `content_validate` / `authority_scan` | 拒绝：先按可信 ctx 校验品牌，再检查资源归属；payload 不参与授权 | 否 | 否 |
| T07 | 用户 U 有品牌 A 访问权但没有工具所需权限码 | JWT user U；`brand_ids={A}`；权限码不含 `growth.run` | A | `growth_plan` | 拒绝：权限码不足；品牌访问不能替代权限码 | 否 | 否 |
| T08 | DB API Key K 已 `revoked_at` 非空；任务已入队未执行 | API Key K（已被撤销） | A | `run_growth_agent` → 任一 Agent 工具 | Worker 执行期拒绝；工具不执行；状态记录为 rejected | 否 | 否 |
| T09 | DB API Key K `expires_at` 已过；任务已入队未执行 | API Key K（已过期） | A | `run_growth_agent` → 任一 Agent 工具 | Worker 执行期拒绝；不得使用入队时权限快照 | 否 | 否 |
| T10 | 用户 U 有 A 与所需权限；run R 属于 A；Worker 持有合法委托参数 | delegated execution：`originating_user_id=U`，`originating_run_id=R`，`authorization_timestamp` 在 TTL 内 | A | `task_execute` 或其映射工具 | 放行；审计同时记录 U、delegated_by、run R、source | 是：仅目标任务的业务写入 | 是：仅目标工具必要的外部调用，测试中应使用 mock |
| T11 | 队列参数中 `user_id` 被改成未授权用户 V，或缺少委托签名/fencing token | forged delegated execution | A | `run_growth_agent` → 任一 Agent 工具 | 拒绝：委托身份必须可验证；不得采信可篡改的裸 ID | 否 | 否 |
| T12 | 用户 U 授权后被撤销品牌 A 或禁用；任务已排队 | JWT user U（执行期已失效） | A | `run_growth_agent` → 任一 Agent 工具 | 拒绝；若已开始执行，下一次工具调用前 fencing/TTL 校验拒绝 | 否 | 否 |
| T13 | 系统任务显式声明 brand A 与 purpose，但工具请求 brand B | system actor，scope={A}，purpose=P | B | `growth_diagnose` | 拒绝：system 也必须最小权限，不得默认全品牌 | 否 | 否 |
| T14 | 测试直接 import `t_authority_scan` 或 `IMPL["authority_scan"]` 并传 payload | 无身份或伪造身份 | A | `authority_scan` | 拒绝或无法绕过统一授权门；实现函数不得信任 payload 中的身份字段 | 否 | 否 |
| T15 | 高风险写入工具已存在审批记录，但审批主体不是当前执行主体 | delegated user U；approval by V | A | `task_execute` / `authority_scan` | 拒绝；审批必须绑定目标 run/task、actor、brand、动作与 TTL | 否 | 否 |
| T16 | `ContentTopic T` 属于品牌 B；payload 声明 A | JWT user U；`brand_ids={A,B}` 或 U 有 B 但声明 A | payload=A，资源 T=B | `content_generate` | 拒绝：资源真实品牌与 payload 不一致；记录资源不一致审计 | 否 | 否 |
| T17 | 工具执行中尝试替换 ctx 的 `brand_ids`/`org_id`，或通过 payload 注入 `auth_context` | JWT user U；ctx 初始 `brand_ids={A}` | A | 任一工具 | 拒绝或忽略注入；执行期使用原始可信 ctx；变更尝试写入审计 | 否 | 否 |
| T18 | 合法与拒绝场景各执行一次，覆盖 JWT/API Key/system/delegated | 多种身份 | A | 任一工具 | 审计日志必须记录身份类型、主体 ID、品牌集合、权限来源、source、run id、授权时间；不得记录密钥值 | 是：仅审计日志写入 | 否 |

## 3. 测试补充要求

### 3.1 必须断言的拒绝语义

拒绝类测试除了状态码/异常类型，还必须断言：

- 没有新增/更新业务实体；
- 没有调用外部 HTTP、LLM、Embedding 平台；
- 没有 enqueue 新任务；
- 审计日志记录了拒绝原因和身份来源；
- 不使用 anonymous fallback；
- 不把 payload 中任何字段提升为身份依据。

### 3.2 高风险工具优先测试顺序

优先覆盖 `authority_scan`、`growth_retest`、`task_execute`、`content_generate`、`website_audit`、`ai_test_run`。原因见 `03_P1_10E_TOOL_PERMISSION_MATRIX.md`：这些工具同时具备资源 ID 输入、写副作用或外部调用，且大部分没有资源品牌一致性校验。

### 3.3 与现有测试的关系

当前仓库存在 44 处测试中的直接 `call_tool()` 调用，集中在：

- `backend/tests/test_growth_priority.py:47,52,55`
- `backend/tests/test_m13_growth.py:196,202`
- `backend/tests/test_p1_10b_agent_tool_brand_isolation.py`（24 处）
- `backend/tests/test_p1_10d_content_generate_brand_isolation.py`（15 处）

这些测试目前直接调用无身份签名。后续设计必须提供明确的测试上下文构造器，不能通过默认 anonymous 放行来兼容旧测试。当前阶段不修改这些测试。

## 4. 分类汇总

| 分类 | 结论 |
|---|---|
| 已证实问题 | A01、A02、A06、A10、A12、A14、A15、A16 |
| 潜在风险 | A03、A04、A05、A07、A11、A17、A18 |
| 设计缺陷 | A04、A14、A15、A16 |
| 当前仓库无法确认 | 外部可达性、Redis 篡改、脏数据、实际越权利用、仓库外调度器 |

本测试设计与 `06_P1_10E_ARCHITECTURE_OPTIONS.md` 的推荐方案一致：所有测试都围绕统一的 `ToolExecutionContext` 和集中授权门设计，而不围绕工具函数各自实现临时判断。
