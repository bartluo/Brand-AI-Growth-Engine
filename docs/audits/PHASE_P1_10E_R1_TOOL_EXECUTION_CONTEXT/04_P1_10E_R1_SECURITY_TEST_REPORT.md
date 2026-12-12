# 04 P1-10E-R1 Security Test Report

- 授权基线 SHA：`80578ee825c8a08ccc118a3bd4ef597a58876296`
- 实施提交 SHA：待首轮提交后回填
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

## 4. CI 执行状态

待首轮提交推送后回填：Run ID、URL、head_sha、Job 结果。

## 5. 历史回归

- `test_p1_08_growth_approval_tenant_isolation.py` T2 增加断言：审核请求体中的 `reviewer` 不能覆盖认证主体；成功审核后 reviewer 必须为 `user:<user_id>`。
- 待 CI 回填：P1-10B、P1-10D、P1-10E/F、P1-07、P1 tenant、P1-08、growth priority、M13、Stage16.1 系列、risk BE1、P0 closure 等结果。
