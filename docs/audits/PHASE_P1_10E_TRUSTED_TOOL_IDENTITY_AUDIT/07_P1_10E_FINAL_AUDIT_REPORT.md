# P1-10E 07：最终审计报告

- 阶段：PHASE P1-10E：Agent 工具调用可信身份上下文架构审计
- 项目：Brand AI Growth Engine
- 授权基线 HEAD：`5e4d80902cf3b99c907240c8312f6f1984705351`
- 远程仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 审计性质：只读安全架构审计；未修改任何业务代码
- 分类口径：`已证实问题` / `潜在风险` / `设计缺陷` / `当前仓库无法确认`

## 1. 执行结论

当前工具层存在**高等级架构风险**：所有 17 个工具都不接收 `AuthContext`，所有工具调用都无法回答“调用者是谁、是否属于目标组织、是否有权访问目标品牌、是否有权执行该工具”。工具层只接收 `payload`，而 `_validate()` 仅检查必填键是否 truthy，`call_tool()` 直接执行 `IMPL[name](payload)`。

这不是某一个工具的点状漏洞，而是认证边界与工具执行边界之间的结构性断裂。HTTP Router 的 `require_permission`、`request.state.auth`、Worker 的入队/执行期查库复核都没有随执行链进入工具层。`call_tool()` 一旦被调用，可信身份即丢失。

风险是否已被实际利用，当前仓库无法确认；本报告不描述已发生的数据泄露。但就架构现状而言，身份伪造、跨品牌调用、跨组织调用、Worker 身份丢失和内部工具绕过均具备明确的源码证据。

## 2. 核心问题 answering

> 如何让 Agent 工具调用获得可信、可验证、不可由普通 payload 伪造的调用者身份，并在工具执行前完成品牌与权限授权？

推荐答案：

1. 定义独立的 `ToolExecutionContext`，作为工具层唯一身份上下文。
2. 上下文必须由服务端可信工厂生成，来源限定为 JWT `AuthContext`、数据库 API Key 记录、或显式最小权限 system 主体。
3. Worker 不得信任 job params 中的身份快照；必须在执行前重解析用户/Key 当前状态，并绑定 run、品牌范围、委托链和 fencing token。
4. 在 `call_tool()` 内、`IMPL[name](payload)` 前设置统一授权服务，强制检查身份有效性、组织边界、品牌访问、工具权限码、资源归属、委托有效性和审批。
5. 任何缺失上下文、解析失败、状态未知、权限不明的情况一律 fail-closed。
6. `payload.brand_id` 只能作为业务参数，不能作为身份或授权依据。

审计者明确推荐 **方案 B + C**：`ToolExecutionContext` 作为模型，统一授权服务作为执行前硬门；方案 A 仅作为显式传参机制。详细比较见 `06_P1_10E_ARCHITECTURE_OPTIONS.md`。

## 3. 风险等级汇总

| 领域 | 风险等级 | 分类 | 依据 |
|---|---|---|---|
| 工具层可信身份缺失 | 高 | 已证实问题 | 17/17 工具无 `AuthContext`；`call_tool(name,payload)` 无身份参数 |
| 资源品牌一致性被误当授权 | 高 | 已证实问题 / 设计缺陷 | 仅 4 处一致性检查，且都不调用 `can_access_brand()` |
| `authority_scan` payload 与资源脱钩 | 高 | 已证实问题 | `brand_id` 被要求但忽略；实际品牌来自 `source_id`；外部 HTTP + 写库 |
| `growth_retest` 无品牌参数 | 高 | 已证实问题 | 仅凭 `retest_id` 读取/写入资源所属品牌数据 |
| Worker 身份传递断裂 | 高 | 已证实问题 | Worker 复核后只传 `entity_id` 给 `run_agent()` |
| API Key 排队撤销/过期 | 中 | 已证实控制 + 潜在风险 | 执行前拒绝已撤销/过期；运行中撤销未覆盖 |
| 静态环境变量 API Key | 中 | 设计缺陷 | 默认无权限；全量模式跨品牌；Agent 入队已拒绝静态 Key |
| system source | 中高 | 设计缺陷 / 潜在风险 | 无主体，只校验实体品牌一致；未发现生产入队调用 |
| anonymous 非严格放行 | 中 | 潜在风险 | 非严格配置下存在放行逻辑；生产启动要求 strict |
| 测试直接调用工具 | 中 | 潜在风险 | 44 处直接 `call_tool()`；未来签名变化需显式测试上下文 |
| 实际越权利用 | 无法评级 | 当前仓库无法确认 | 无运行时日志/事故证据；本报告只认定架构缺口 |

## 4. 负责人决策输入：12 个问题

### 4.1 当前工具层可信身份缺口究竟有多大？

缺口覆盖全部工具层：`TOOL_SPECS` 中的 17 个工具、`IMPL` 分发表、`call_tool()` 统一入口、三个生产调用点以及递归执行路径都没有身份上下文。等价地说，工具层当前把“参数齐全”当作唯一入口条件，无法区分合法用户、API Key、Worker、system 内部调用和 anonymous。

缺口不是“部分工具漏检查”，而是“工具层没有身份概念”。

### 4.2 哪些工具存在最直接的潜在越权风险？

按直接性排序：

1. `authority_scan`：`brand_id` 是 spec 必填但实现忽略；真实资源来自 `source_id`；会发外部 HTTP、写 `SourceCheck`、更新 `AuthoritySource`；`requires_approval=True` 不在 `call_tool()` 执行。
2. `growth_retest`：无 `brand_id` 输入；按 `retest_id` 获取资源并使用资源自身 brand 读写；无调用者授权。
3. `task_execute`：递归调用工具；审批不绑定调用者；只有 task 品牌一致性，没有权限码与身份。
4. `content_generate`：有资源一致性但无调用者授权；可写入并触发 LLM 成本。
5. `website_audit`、`ai_test_run`：任意 truthy brand 可创建资源并触发外部网络/LLM 调用。

### 4.3 哪些工具已经有资源品牌一致性校验？

4 个：

- `content_generate`：`tools.py:215-219`
- `content_validate`：`tools.py:249-252`
- `task_execute`：`tools.py:305-313`，另有 `executor.py:39-43` 二次校验
- `growth_strategies`：`tools.py:340-364`，仅传入 `diagnosis_id` 时

这些校验只能阻止“资源属于另一品牌”，不能阻止“无身份调用者操作本品牌”。

### 4.4 哪些工具还缺少资源归属检查？

需要重点补资源归属/真实资源解析器：

- `authority_scan`：payload brand 与 `AuthoritySource.brand_id` 完全脱钩。
- `growth_retest`：只有 `retest_id`，无 payload brand，也无授权声明。
- `knowledge_search`：过滤 chunk brand，但未过滤 `KnowledgeDocument.brand_id`。
- `website_audit`、`ai_test_run`：写入前未验证 `Brand` 存在性。
- `growth_diagnose`、`growth_plan_create`、`growth_cockpit`：按 brand 聚合/写入，未验证品牌资源存在或组织归属。
- `brand_scan`、`brand_init`：虽按 brand 主键读取，但没有调用者授权。

### 4.5 哪些工具还缺少可信调用者授权？

全部 17 个。详细矩阵见 `03_P1_10E_TOOL_PERMISSION_MATRIX.md`。没有任何工具执行 `AuthContext.can_access_brand()`，没有任何工具检查 `permission_codes`，没有任何工具有组织边界。

### 4.6 Worker 是否需要独立身份模型？

需要区分三类，而不是让 Worker 借用一类：

- `user`：JWT 主体，Worker 代表用户执行，但执行期必须重查。
- `api_key`：数据库 Key 主体，Worker 用 `api_key_id` 重查当前 Key 状态与 scope。
- `system`：真正的内部系统主体，必须显式绑定 brand scope、purpose、工具 allowlist 和审计链。

当前 `source` 字段只是来源标志，不足以作为完整身份模型。用户触发任务不应切换为 system，否则会洗白权限。

### 4.7 API Key 是否需要在任务执行时重新验证？

需要。当前 Worker 已经对排队任务的 API Key 做状态、撤销、过期、组织和品牌 scope 复核（`queue.py:349-414`），这是正确方向，应保留并扩展到 `permission_codes`。

但复核只发生在 `run_agent()` 前；运行过程中 Key 被撤销不会中断工具执行。高风险工具执行前应短 TTL 再验证，或使用 fencing token 绑定授权与 run。

### 4.8 最小可行修复应该分成几个实施阶段？

建议 4 个阶段：

1. **R1 最小可行闭环**：定义 `ToolExecutionContext`；在 `call_tool()` 加入授权门；改造 3 个生产调用点；让 Worker 重建上下文；未传 ctx 默认拒绝。
2. **R2 工具策略补全**：为 17 个工具声明 permission_code、brand source、resource loader、side_effect、requires_approval；修正 spec 与实际副作用不一致。
3. **R3 高风险工具加固**：优先修复 `authority_scan`、`growth_retest`、`task_execute`、`knowledge_search`，补资源归属、审批绑定和外部调用约束。
4. **R4 回归与可观测性**：落地 18 项测试、审计日志字段、最小化监控和验收报告。

R1 是用户所说“最小可行修复”；R2-R4 是收敛长期风险的必要阶段。

### 4.9 第一阶段应该修改哪些文件？

第一阶段预计涉及：

- 新增：`backend/app/auth/tool_context.py`（上下文模型与可信工厂）
- 新增：`backend/app/auth/tool_authorization.py`（统一授权服务）
- 修改：`backend/app/growth/tools.py`（`call_tool` 接收 ctx、执行前授权、fail-closed）
- 修改：`backend/app/growth/orchestrator.py`（`run_agent`/`_step` 保存和传递执行上下文）
- 修改：`backend/app/growth/executor.py`（递归 `call_tool` 传递上下文）
- 修改：`backend/app/routers/growth.py`（HTTP ctx 注入 Agent Run 与直接执行）
- 修改：`backend/app/worker/queue.py`（Worker 重建 ToolExecutionContext、fencing、拒绝撤销/过期）
- 修改/新增测试：至少更新直接 `call_tool()` 的测试 helper，并新增 `05` 中 18 项测试
- 视需要检查：`backend/app/routers/growth_m13.py` 是否有工具/执行任务入口需要注入 ctx

第一阶段不应修改认证语义本身，不应新增权限码，不应调整数据库模型。

### 4.10 哪些历史测试必须保持通过？

必须保持其安全语义并通过（允许在 R1 引入测试 helper 适配新签名，但不得降低断言）：

- `backend/tests/test_p1_10b_agent_tool_brand_isolation.py`
- `backend/tests/test_p1_10d_content_generate_brand_isolation.py`
- `backend/tests/test_p1_10e_api_key_brand_ownership.py`
- `backend/tests/test_p1_10f_api_key_worker_authorization.py`
- `backend/tests/test_p1_07_rbac_brand_membership_isolation.py`
- `backend/tests/test_p1_tenant_isolation.py`
- `backend/tests/test_p1_08_growth_approval_tenant_isolation.py`
- `backend/tests/test_growth_priority.py`
- `backend/tests/test_m13_growth.py`
- `backend/tests/test_stage16_1_api_key_security.py`
- `backend/tests/test_stage16_1_auth_unification.py`
- `backend/tests/test_stage16_1_audit_identity.py`
- `backend/tests/test_stage16_1_1_bidirectional_auth.py`
- `backend/tests/test_stage16_1_startup_policy.py`
- `backend/tests/test_risk_be1_primary_role_fix.py`
- `backend/tests/test_risk_be1_role_demotion.py`
- `backend/tests/security_audit/test_p1_05_attack_surface.py`
- `backend/tests/test_p0_security_closure.py`

特别注意：当前 44 处测试直接调用 `call_tool()`，改造后不能通过默认 anonymous 放行来保持兼容。

### 4.11 是否需要数据迁移？

最小可行修复不需要数据迁移：

- 不新增权限码；
- 不新增品牌关系字段；
- 不修改 `AuthContext` 持久化模型；
- 可复用现有 `AgentRun`、`GrowthTask`、`ApprovalRequest`、API Key 记录作为授权证据；
- fencing token 可通过服务端签名/Redis job 参数承载，不必新增数据库表。

如果后续决定持久化长期 delegation receipt 或细粒度工具授权记录，应作为独立阶段评估迁移，不属于 P1-10E-R1。

### 4.12 如何证明修复没有破坏现有 Agent 执行链？

验收必须同时满足：

1. `list_tools()` 仍返回 17 个工具，spec 基本结构兼容。
2. `INIT`、`AUDIT`、`GROWTH`、`MONITOR` 四种模式的步骤序列保持不变。
3. `AgentRun` → Worker → `run_agent()` → `call_tool()` → `IMPL` 的端到端链路成功，并产生 `TaskLog`。
4. 用户 JWT、数据库 API Key 两类合法入口均可触发合法品牌上的 Agent Run。
5. Worker 对撤销/过期 Key、无权品牌、非 active 用户继续拒绝。
6. `04` 中三类 source 的行为符合委托语义，system 不再默认全品牌。
7. `05` 中 18 项测试全部通过，拒绝场景没有业务 DB 写入、没有外部调用。
8. `4.10` 中的历史测试通过或其安全断言被等价保留。
9. 审计日志记录身份来源、主体、品牌集合、权限来源、run id、授权时间。
10. CI 全绿，且最终提交 SHA 与 CI `head_sha` 一致。

## 5. 推荐实施路线与验收标准

| 阶段 | 目标 | 关键验收 |
|---|---|---|
| R1 | 建立可信上下文和统一授权门，堵住无身份调用 | 缺失 ctx 一律拒绝；3 个生产调用点透传；Worker 重建上下文；合法 run 仍成功 |
| R2 | 为 17 个工具声明策略并统一权限码 | 所有工具有 permission_code/brand source/side effect/approval 声明；spec 与实现一致 |
| R3 | 加固高风险工具与委托执行 | `authority_scan`、`growth_retest`、`task_execute`、`knowledge_search` 通过攻击测试 |
| R4 | 审计、回归、监控 | 18 项测试通过；审计字段完整；历史安全测试不降级；CI head_sha 一致 |

最终验收标准：

- 不存在任何生产路径可以在无 `ToolExecutionContext` 的情况下执行工具；
- 不存在任何工具仅凭 payload 声明品牌即放行；
- 不存在任何 system 路径默认跨品牌；
- 撤销/过期/非 active 身份在任务执行前被拒绝；
- 每项拒绝都有审计记录；
- 所有结论可在 `08_P1_10E_EVIDENCE_INDEX.md` 中找到源码证据。

## 6. 分类汇总

| 分类 | 结论 |
|---|---|
| 已证实问题 | 工具层身份缺失、payload 授权误用、资源一致性不等于授权、Worker 到工具身份断裂、审批未绑定调用者 |
| 潜在风险 | 外部调用成本滥用、运行中撤销、Redis job 参数篡改、chunk/document 跨品牌脏数据 |
| 设计缺陷 | `AuthContext` 与工具上下文混用；system 无最小权限；spec side_effect 失准；静态 Key 与 DB Key 语义混杂 |
| 当前仓库无法确认 | 是否有外部调用者直接调用工具实现、是否已被越权利用、是否存在仓库外调度器、部署环境网络与配置状态 |

## 7. CI 与提交证据

- 审计主体提交 SHA：`f99f273c6cc478e42523f4f0ed472bba98202fce`
- 审计主体提交信息：`docs(audit): add P1-10E trusted tool identity audit`
- 初始 CI Run ID：`48957550593`
- 初始 CI URL：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/48957550593
- 初始 CI 状态：completed / success
- 初始 CI `head_sha`：`f99f273c6cc478e42523f4f0ed472bba98202fce`
- 初始 CI Jobs：Backend Tests (pytest) success；Database Migrations (Alembic + pgvector) success；Frontend Checks (tsc + Next build) success
- 初始 CI 结论：审计主体提交的全部 CI Job 通过，且 CI `head_sha` 与审计主体提交 SHA 完全一致

> 本文件随后进行一次“CI 证据补录”文档提交。补录提交只修改本报告与 `08_P1_10E_EVIDENCE_INDEX.md`，不修改任何业务代码。补录提交推送后产生的最终 CI Run 与最终提交 SHA 在阶段完成记录中登记；最终 SHA 必须以该补录提交为准。

## 8. 停止条件

完成 8 份报告、交叉一致性检查、仅审计目录提交、推送和 CI 验证后停止。不得自行开始 P1-10E-R1 代码实施；等待项目负责人独立复核并批准下一阶段。
