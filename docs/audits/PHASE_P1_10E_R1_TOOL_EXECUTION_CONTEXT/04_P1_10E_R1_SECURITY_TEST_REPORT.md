# 04 P1-10E-R1 Security Test Report

- 授权基线 SHA：`80578ee825c8a08ccc118a3bd4ef597a58876296`
- 实施提交 SHA：`03bfbc9b043dfb3787df9b516f886b62a0a27975` / `d6088bb0ddfe1d3df5ec196ab9584b40c346d06f` / `f9d22b0fc40e8d339172ed997b426aee97c5713b`（行号以 `f9d22b0` 为准）
- 专项测试文件：`backend/tests/test_p1_10e_r1_tool_execution_context.py`
- 测试上下文工厂：`backend/tests/tool_context_factory.py`（仅测试使用，生产代码不引用）

## 1. 专项测试索引

| 测试 | 覆盖场景 |
| --- | --- |
| test_00 | 17 个工具策略与 guarded IMPL 完整性 |
| test_01 | 合法 JWT 用户访问已授权品牌，审计字段完整 |
| test_02 | 同组织未授权品牌拒绝 |
| test_03 | 跨组织品牌拒绝 |
| test_04 | anonymous 无法创建执行上下文 |
| test_05 | 直接调用 `call_tool` 不传 context 拒绝 |
| test_06 | `payload.brand_id` / `triggered_by` 伪造不能提权 |
| test_07 | 品牌合法但缺少工具权限码拒绝 |
| test_08 | 已撤销 API Key 排队任务拒绝 |
| test_09 | 已过期 API Key 排队任务拒绝 |
| test_10 | 合法 Worker 委托链完整（actor/delegated/run/job/fencing），同一签名任务重放被拒绝 |
| test_11 | 篡改 actor_id 或签名拒绝 |
| test_12 | 用户禁用 / 品牌权限撤销后后续调用拒绝 |
| test_13 | system 无显式品牌 scope 拒绝 |
| test_14 | 直接调用 `t_*` / `IMPL` 不能绕过授权门 |
| test_15 | 审批主体与执行主体不一致，`approved=True` 无法伪造 |
| test_16 | ContentTopic / ContentAsset 真实品牌不一致拒绝 |
| test_17 | payload 注入身份字段 / 修改 context 品牌集合不能提权 |
| test_18 | 审计日志记录允许与拒绝的主体、品牌、权限、run、source |
| test_19 | authority_scan 真实审批生效，未授权前无外部调用 |
| test_20 | website_audit / ai_test_run 拒绝前无写库、HTTP、LLM |
| test_21 | growth_retest 从资源解析真实品牌 |
| test_22 | knowledge_search 跨品牌 chunk 拒绝且无 embedding |
| test_23 | API Key 权限变化在后续工具调用生效 |

## 2. 零副作用断言

拒绝类测试统一使用 `_assert_no_side_effects`，断言：
- 业务表计数不变（WebsiteAudit、AITestRun、SourceCheck、ContentAsset、GrowthTask、AgentRun、TaskLog、ApprovalRequest、KnowledgeDocument）；
- HTTP / LLM / Embedding spy 无调用；
- 队列 spy 无新增任务；
- 任务状态未被错误改为 `running`；
- 返回明确 `ok=False` 和 `error`；
- 授权 logger 有审计记录（专项 01/02/18/21 断言）。

## 3. 本地执行状态

本地尝试执行专项测试时，测试数据库 `127.0.0.1:5434` 连接被拒绝（psycopg2 `Connection refused`）；Docker daemon 亦不可用（无法连接 `npipe:////./pipe/dockerDesktopLinuxEngine`）。因此**本地未能取得测试结果**，不能把上述测试写成“已通过”。

- `python -m compileall`：通过
- `pytest --collect-only tests/test_p1_10e_r1_tool_execution_context.py`：24 项收集成功
- `call_tool` 缺 context / 直接 `t_*` / 直接 `IMPL` 的本地无 DB 冒烟验证：均结构化拒绝

## 4. CI 执行状态（通过）

- Run ID：`48971536266`
- URL：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/48971536266
- head_sha：`f9d22b0fc40e8d339172ed997b426aee97c5713b`
- 结论：`success`；Job 结果：Backend Tests (pytest) success、Database Migrations (Alembic + pgvector) success、Frontend Checks (tsc + Next build) success
- 全量后端：`516 passed, 60 warnings in 159.04s`
- 专项 `tests/test_p1_10e_r1_tool_execution_context.py`：24 项全部通过（JUnit `pytest-report.xml` 中 classname `tests.test_p1_10e_r1_tool_execution_context` 计数 24，0 failure）

CI 过程中修复的本阶段问题（首轮 Run `48965669854` 失败 13 项 → 第二轮 Run `48971000538` 失败 2 项 → 第三轮通过）：

1. 执行器授权拒绝改为历史 blocked 语义（`executor.py:51-60`），不再抛 `PermissionError`，不产生外部副作用。
2. `task_execute` 审批改为按任务行 `requires_approval` / `APPROVAL_REQUIRED_ACTIONS` 判定（`tool_authorization.py:400-422`）。
3. 资源主键预校验 UUID（`tool_authorization.py:248`），非法值明确拒绝而非触发 `DataError`。
4. 拒绝审计日志升级为 WARNING（`tool_authorization.py:139-145`），满足历史 T06 捕获要求。
5. 队列 system 主体拒绝前移到实体读取之前（`queue.py:724-726`）。
6. `validate_production` 增加空 `QUEUE_JOB_SIGNING_SECRET` fail-closed（`config.py:121-123`）。
7. 专项 test_08 / test_15 断言与本轮拒绝语义对齐（撤销拒绝文案、blocked + 仅允许拒绝审计日志写入）。

## 5. 历史回归

- `test_p1_08_growth_approval_tenant_isolation.py` T2 增加断言：审核请求体中的 `reviewer` 不能覆盖认证主体；成功审核后 reviewer 必须为 `user:<user_id>`。
- CI Run `48971536266` 中以下历史安全回归全部通过（JUnit 计数，0 failure）：
  - `test_p1_05_attack_surface` 6、`test_p1_07_rbac_brand_membership_isolation` 10、`test_p1_08_growth_approval_tenant_isolation` 12
  - `test_p1_10b_agent_tool_brand_isolation` 24、`test_p1_10d_content_generate_brand_isolation` 11、`test_p1_10e_api_key_brand_ownership` 15
  - `test_p1_tenant_isolation` 22、`test_growth_priority` 6、`test_m13_growth` 19
  - `test_stage16_1_*` 合计 50（bidirectional_auth 15、api_key_security 13、audit_identity 4、auth_unification 3、brandout_scope 2、endpoint_permissions 5、startup_policy 8）
  - `test_p0_security_closure` 24、`test_risk_be1_primary_role_fix` 12、`test_risk_be1_role_demotion` 2
- `test_stage16_1_startup_policy` 由 6 项增至 8 项：新增空密钥与复用 JWT 密钥两条 fail-closed 用例。
