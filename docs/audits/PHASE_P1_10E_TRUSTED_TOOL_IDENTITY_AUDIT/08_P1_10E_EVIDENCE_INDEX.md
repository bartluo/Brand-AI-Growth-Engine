# P1-10E 08：证据索引

- 阶段：PHASE P1-10E：Agent 工具调用可信身份上下文架构审计
- 授权基线 HEAD：`5e4d80902cf3b99c907240c8312f6f1984705351`
- 行号基准：本报告所有行号均对应上述基线 HEAD 的工作区源码
- 用途：把 `01`-`07` 报告中的结论映射到源码路径、函数、行号与证据说明

## 1. 基线与环境证据

| 结论 ID | 结论 | 证据来源 | 证据说明 |
|---|---|---|---|
| BASE-01 | 审计起点为授权基线 | `git rev-parse HEAD` | 实测输出 `5e4d80902cf3b99c907240c8312f6f1984705351` |
| BASE-02 | 工作区起始状态干净 | `git status --short --branch` | 起始为 `master`，无未提交变更 |
| BASE-03 | 远程 HEAD 与基线一致 | `git ls-remote origin HEAD` | 与本地基线 SHA 一致 |
| BASE-04 | 本阶段仅新增审计报告 | `git status --short` 后续复核 | 新增文件限定在 `docs/audits/PHASE_P1_10E_TRUSTED_TOOL_IDENTITY_AUDIT/` |

## 2. AuthContext 来源与可信性证据

| 结论 ID | 对应报告 | 源码位置 | 函数/对象 | 行号 | 证据说明 |
|---|---|---|---|---|---|
| AUTH-01 | 01 | `backend/app/auth/context.py` | `AuthContext` | 18-65 | 定义身份字段；dataclass 非 frozen，字段可变 |
| AUTH-02 | 01 | `backend/app/auth/middleware.py` | `AuthMiddleware` | 84 | JWT 路径构造 `AuthContext` |
| AUTH-03 | 01 | `backend/app/auth/middleware.py` | `AuthMiddleware` | 102,135 | anonymous fallback 构造 |
| AUTH-04 | 01 | `backend/app/auth/middleware.py` | `AuthMiddleware` | 141 | 生产路径唯一 `request.state.auth = ctx` |
| AUTH-05 | 01 | `backend/app/auth/dependencies.py` | `get_auth_context` | 22-27 | 路由依赖读取 `request.state.auth` |
| AUTH-06 | 01 | `backend/app/auth/resolver.py` | `ResolvedUser.load` | 64-146 | 从 DB 读用户、组织、团队、品牌授权与角色权限 |
| AUTH-07 | 01 | `backend/app/auth/resolver.py` | `can_access_brand` | 154-159 | 品牌访问判定基于 DB 解析结果 |
| AUTH-08 | 01 | `backend/app/auth/jwt.py` | `decode_token` | 54-69 | 验签、过期、token type 校验 |
| AUTH-09 | 01 | `backend/app/auth/api_key_service.py` | `_build_context_from_record` | 107-137 | DB Key 的 org/brand/permission 构造；权限为白名单 ∩ 角色权限 |
| AUTH-10 | 01 | `backend/app/auth/api_key_service.py` | `authenticate_db_key` | 140-162 | hash 查找、status/revoked/expiry 校验 |
| AUTH-11 | 01 | `backend/app/auth/api_key_service.py` | `authenticate_static_env_key` | 165-191 | 静态 Key 常量时间比较；默认无权限；全量模式来自配置 |
| AUTH-12 | 01 | `backend/app/core/config.py` | `Settings.validate_production` | 102-136 | 生产要求 `rbac_strict=true`、`REQUIRE_API_KEY=true`，禁止静态全量 |
| AUTH-13 | 01 | `backend/app/auth/dependencies.py` | `require_permission` | 126-149 | HTTP 权限码检查；非严格模式存在 anonymous 放行逻辑 |
| AUTH-14 | 01 | `backend/app/auth/middleware.py` | `BrandAccessMiddleware` | 170-193 | 从 query/json/payload 提取 brand；非严格 anonymous 可能放行 |
| AUTH-15 | 01 | `backend/scripts/p0a1_v1_asgi.py` | `FakeAuthMiddleware` | 15-43 | 测试脚本可通过 `X-Test-Auth` 注入身份；非生产 `create_app()` 路径 |
| AUTH-16 | 01 | `backend/app/core/audit.py` | `AuditMiddleware` | 60-75 | HTTP 审计记录 `ctx.user_id` |

身份来源表对应结论：

| 身份类型 | 可信来源证据 | user_id | api_key_id | org_id | brand_ids | permission_codes |
|---|---|---|---|---|---|---|
| anonymous | `middleware.py:102,135`；非生产 `dependencies.py:136-139` | 无 | 无 | 无 | 空 | 空 |
| JWT user | `middleware.py:84` + `resolver.py:64-146` | DB 用户 ID | 无 | DB 组织 | DB 授权记录 | DB RolePermission |
| DB API Key | `api_key_service.py:107-162` | 无 | DB Key ID | DB Key org | DB Brand/scope | Key whitelist ∩ RolePermission |
| static env Key | `api_key_service.py:165-191` | 无 | 无 | 全量模式由配置查询 Brand | 无或全部 Brand | 空 |

## 3. 调用链证据

| 结论 ID | 对应报告 | 源码位置 | 函数/符号 | 行号 | 证据说明 |
|---|---|---|---|---|---|
| CHAIN-01 | 02 | `backend/app/routers/growth.py` | `create_run` | 41-59 | `require_permission("growth.run")`，`ctx=Depends(get_auth_context)`，入队传 `ctx` |
| CHAIN-02 | 02 | `backend/app/routers/growth.py` | `execute` | 159-166 | `require_resource_brand(GrowthTask, "task_id")` 后调用 `execute_task()`，未传 ctx |
| CHAIN-03 | 02 | `backend/app/worker/queue.py` | `_resolve_source` | 54-76 | 推导 user/api_key/system；拒绝静态 Key 与冒充 system |
| CHAIN-04 | 02 | `backend/app/worker/queue.py` | `_build_job_params` | 79-106 | 只传身份 ID/来源/品牌，不传完整权限上下文 |
| CHAIN-05 | 02 | `backend/app/worker/queue.py` | `enqueue_agent_run` | 252-278 | 入队前 `_verify_brand_access`，Redis enqueue |
| CHAIN-06 | 02 | `backend/app/worker/queue.py` | `_validate_job_params` | 306-337 | job params 白名单解析；注明授权状态须 DB 重查 |
| CHAIN-07 | 02 | `backend/app/worker/queue.py` | `_verify_api_key_authorization` | 349-414 | 执行期 DB Key 状态、撤销、过期、org、scope 复核 |
| CHAIN-08 | 02 | `backend/app/worker/queue.py` | `_verify_entity_and_authorize` | 417-452 | user/api_key/system 三分支；system 无主体授权 |
| CHAIN-09 | 02 | `backend/app/worker/queue.py` | `run_growth_agent` | 599-631 | 授权通过后 `asyncio.to_thread(_run_agent, entity_id)`，身份不再传递 |
| CHAIN-10 | 02 | `backend/app/worker/queue.py` | `WorkerSettings.functions` | 636-645 | 5 个 Worker 函数，无 cron_jobs |
| CHAIN-11 | 02 | `backend/app/growth/orchestrator.py` | `_step` | 20-25 | `call_tool(tool, payload)`，无身份参数 |
| CHAIN-12 | 02 | `backend/app/growth/orchestrator.py` | `run_agent` | 39,48-85 | 四种模式 `INIT/AUDIT/GROWTH/MONITOR`，循环 `_step` |
| CHAIN-13 | 02 | `backend/app/growth/executor.py` | `execute_task` | 37-111 | 任务品牌/审批校验后递归 `call_tool` |
| CHAIN-14 | 02 | `backend/app/growth/tools.py` | `call_tool` | 409-417 | 生产统一入口；无 `AuthContext`；`IMPL[name](payload)` |
| CHAIN-15 | 02 | 全仓 Grep `call_tool(` | 生产/测试调用 | - | `.py` 中 47 处：生产 3 处，测试 44 处 |
| CHAIN-16 | 02 | 全仓 Grep `IMPL[name]` | 工具实现 dispatch | `tools.py:416` | 唯一生产 dispatch |
| CHAIN-17 | 02 | 全仓 Grep `t_*(` | 直接工具实现调用 | - | 生产代码中未发现直接调用 |
| CHAIN-18 | 02 | 全仓 Grep `source="system"` | 生产 system 入队 | - | NOT_FOUND；仅 Worker 支持与文档描述 |

## 4. 工具权限矩阵证据

### 4.1 工具注册、校验与 dispatch

| 结论 ID | 源码位置 | 行号 | 证据说明 |
|---|---|---|---|
| TOOL-01 | `backend/app/growth/tools.py` | 20-85 | `TOOL_SPECS` 注册 17 个工具 |
| TOOL-02 | `backend/app/growth/tools.py` | 87-92 | `_validate` 仅检查 required key truthy |
| TOOL-03 | `backend/app/growth/tools.py` | 105-118 | `_verify_resource_brand` 只比较资源 brand 与 payload brand |
| TOOL-04 | `backend/app/growth/tools.py` | 123-385 | 17 个 `t_*` 函数，无 `AuthContext` 参数 |
| TOOL-05 | `backend/app/growth/tools.py` | 388-406 | `IMPL` 注册 17 个实现 |
| TOOL-06 | `backend/app/growth/tools.py` | 409-417 | `call_tool(name,payload)` 不处理身份/审批 |

### 4.2 17 个工具逐项证据

| 工具 | 主要源码 | 行号 | 矩阵结论证据 |
|---|---|---|---|
| `brand_init` | `tools.py` | 123-136 | 读 Brand/QueryQuestion；spec write 但实现只读；无身份 |
| `brand_scan` | `tools.py` | 139-161 | 读 Brand/BrandFact/KnowledgeDocument；无身份 |
| `website_audit` | `tools.py`；`audits/pipeline.py` | 164-178；31-102 | 以 payload brand 创建审计；外部抓取；写库；无身份 |
| `knowledge_search` | `tools.py`；`adapters/embedding/registry.py` | 181-198；10-21 | 只过滤 chunk.brand_id；embedding 可外部；document brand 未过滤 |
| `content_generate` | `tools.py`；`content_factory/pipeline.py` | 201-231；56-111 | 有 topic 品牌一致性；写资产、调用 LLM；无身份 |
| `content_validate` | `tools.py`；`content_factory/pipeline.py` | 234-258；38-53 | 有 asset 品牌一致性；本地评分；无身份 |
| `authority_scan` | `tools.py`；`authority/checker.py` | 261-262；38-141 | 忽略 brand_id；source_id 决定资源；外部 HTTP；写库；审批未执行 |
| `ai_test_run` | `tools.py`；`ai_visibility/pipeline.py` | 265-280；102-199 | payload brand 创建 run；外部 chat adapter；写结果；无身份 |
| `competitor_scan` | `tools.py`；`competitor/compare.py` | 283-286；63- | 按 brand 聚合；无外部调用证据；无身份 |
| `growth_plan` | `tools.py`；`growth/signals.py` | 289-292；36- | 按 brand 创建 GrowthTask；无身份 |
| `task_execute` | `tools.py`；`growth/executor.py` | 295-319；37-111 | task 品牌一致性；审批不绑定调用者；递归工具；写库 |
| `growth_report` | `tools.py`；`growth/report.py` | 322-325；21- | 跨模块按 brand 聚合；只读；无身份 |
| `growth_diagnose` | `tools.py`；`growth/diagnoser.py` | 330-333；294-331 | spec read 但 `persist=True` 写 GrowthDiagnosis |
| `growth_strategies` | `tools.py`；`growth/strategy_generator.py` | 336-369；119-205 | 仅 diagnosis_id 分支有资源校验；删除旧策略并写入 |
| `growth_plan_create` | `tools.py`；`growth/planner.py` | 70-71；40-97 | 删除同 brand/horizon 旧计划并写入；无身份 |
| `growth_retest` | `tools.py`；`growth/retest.py` | 378-380；94-146 | 无 brand_id；按 retest_id 读写资源品牌数据 |
| `growth_cockpit` | `tools.py`；`growth/cockpit.py` | 74-75；20-59 | spec read 但默认写 GrowthHealthScore；无身份 |

## 5. Worker 与 API Key 证据

| 结论 ID | 源码位置 | 函数 | 行号 | 证据说明 |
|---|---|---|---|---|
| WK-01 | `backend/app/worker/queue.py` | `_ALLOWED_SOURCES` | 31 | 仅 user/api_key/system |
| WK-02 | `backend/app/worker/queue.py` | `_resolve_source` | 54-76 | system 仅无身份调用；静态 Key 拒绝；JWT→user；DB Key→api_key |
| WK-03 | `backend/app/worker/queue.py` | `_build_job_params` | 79-106 | 不含 permission_codes、brand set、purpose、delegation |
| WK-04 | `backend/app/worker/queue.py` | `_verify_api_key_authorization` | 349-414 | 排队后撤销/过期/scope 变更会拒绝 |
| WK-05 | `backend/app/worker/queue.py` | `_verify_entity_and_authorize` | 417-452 | user 重读 active/brand；api_key 查 DB；system pass |
| WK-06 | `backend/app/worker/queue.py` | `run_growth_agent` | 599-631 | 工具执行前最后授权点；随后仅传 entity_id |
| WK-07 | `backend/app/auth/resolver.py` | `ResolvedUser.load` | 64-146 | 用户权限的 DB 权威来源 |
| WK-08 | `backend/app/auth/api_key_service.py` | `authenticate_db_key` | 140-162 | HTTP DB Key 状态校验 |
| WK-09 | `backend/app/auth/api_key_service.py` | `authenticate_static_env_key` | 165-191 | 静态 Key 默认/全量模式 |
| WK-10 | `backend/app/core/config.py` | `validate_production` | 124-131 | 生产 API Key 与静态全量校验 |

## 6. 攻击矩阵与测试设计证据

| 风险 ID | 源码证据 | 对应报告位置 |
|---|---|---|
| A01 payload brand 伪造 | `tools.py:87-92,409-417` | 05 第 1 节 A01，T06 |
| A02 缺失 AuthContext | `tools.py:123-417` | 05 A02，T05 |
| A03 anonymous 放行 | `dependencies.py:126-149`、`middleware.py:188-193` | 05 A03，T04 |
| A04 静态 Key 跨品牌 | `api_key_service.py:165-191`、`queue.py:63-68` | 05 A04 |
| A05 运行中撤销 | `queue.py:349-414,629-631` | 05 A05，T08/T12 |
| A06 Worker 身份丢失 | `queue.py:79-106,629-631`、`orchestrator.py:25` | 05 A06，T10/T11 |
| A07 任务被其他主体执行 | `queue.py:306-337`（无签名/fencing） | 05 A07，T11 |
| A08/A09 组织/品牌隔离 | `resolver.py:154-159`、`queue.py:382-444`、`tools.py` | 05 A08/A09，T02/T03 |
| A10 内部绕过 | `executor.py:80-81` | 05 A10，T14 |
| A11 直接实现调用 | `tools.py:416`、全仓 Grep | 05 A11，T14 |
| A12 权限码缺失 | `tools.py:20-85,409-417` | 05 A12，T07 |
| A13 资源 ID 间接读取 | `tools.py:261-262,378-380,187-193` | 05 A13，T16 |
| A14 spec/副作用不一致 | `tools.py:52,66-75,330-333,378-380`、`cockpit.py:52-59` | 05 A14 |
| A15 资源一致性误作授权 | `tools.py:215-219,249-252,305-313,340-364` | 05 A15，T16 |
| A16 审批未绑定调用者 | `tools.py:58,62`、`executor.py:48-64` | 05 A16，T15 |
| A17 chunk/document 不一致 | `tools.py:187-193` | 05 A17 |
| A18 外部调用面 | `audits/pipeline.py:42-58`、`ai_visibility/pipeline.py:114-161`、`authority/checker.py:63-70` | 05 A18 |

## 7. 架构推荐证据

| 结论 ID | 对应报告 | 依据 |
|---|---|---|
| ARCH-01 | 06 | 单独 A 无法解决身份误构造与授权分散问题 |
| ARCH-02 | 06 | B 的 `ToolExecutionContext` 能区分可信字段与审计元数据 |
| ARCH-03 | 06 | C 的统一授权服务可覆盖身份、品牌、组织、权限码、委托、审批 |
| ARCH-04 | 06 | 推荐 B+C，A 仅作传输机制 |
| ARCH-05 | 06 | fail-closed 是唯一可接受默认策略 |

## 8. 分类与未知项索引

| 分类 | 索引 |
|---|---|
| 已证实问题 | AUTH-01 可变性、CHAIN-11~14、TOOL-01~06、WK-03/WK-06 |
| 潜在风险 | AUTH-13/14 非严格放行、WK-04 运行中缺口、TOOL knowledge/authority/retest 行 |
| 设计缺陷 | AUTH-11 静态 Key 语义、WK-05 system pass、TOOL spec/副作用不一致 |
| 当前仓库无法确认 | CHAIN-18 外部调度器、A07 Redis 篡改、A17 脏数据、实际越权利用、生产配置/网络 |

## 9. 一致性检查记录

| 检查项 | 结果 |
|---|---|
| 8 份报告是否齐全 | 是 |
| 工具总数是否一致 | 17 |
| `call_tool` 生产调用点是否一致 | 3：`orchestrator.py:25,82`、`executor.py:80` |
| 测试中直接 `call_tool` 数量是否一致 | 44 |
| 资源品牌一致性工具数量是否一致 | 4 |
| Worker source 是否一致 | user/api_key/system |
| 推荐方案是否一致 | B + C，A 仅作传输 |
| 是否存在业务代码修改 | 否；仅新增审计目录文件 |

## 10. CI 与最终提交证据

- 审计主体提交 SHA：`f99f273c6cc478e42523f4f0ed472bba98202fce`
- 初始 CI Run ID：`48957550593`
- 初始 CI URL：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/48957550593
- 初始 CI 状态：completed / success
- 初始 CI `head_sha`：`f99f273c6cc478e42523f4f0ed472bba98202fce`
- 初始 CI Jobs：Backend Tests (pytest) success；Database Migrations (Alembic + pgvector) success；Frontend Checks (tsc + Next build) success
- 初始 CI 结论：`head_sha` 与审计主体提交 SHA 完全一致

> 最终 CI 证据由“CI 证据补录提交”产生，并在阶段完成记录中登记；本索引与 `07_P1_10E_FINAL_AUDIT_REPORT.md` 第 7 节保持一致。
