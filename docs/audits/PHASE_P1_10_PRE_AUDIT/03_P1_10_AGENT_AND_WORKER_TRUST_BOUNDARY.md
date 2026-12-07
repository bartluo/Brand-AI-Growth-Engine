# 03 · P1-10 Agent 与 Worker 信任边界

**授权基线：** `3f352166cfd04bcebdc434cfc1c84dfd3cdc3709`

---

## 1. Agent 工具层

### 1.1 工具注册与调用入口

- 工具规格与实现：`backend/app/growth/tools.py`（`TOOL_SPECS`、`TOOL_IMPLS`、`call_tool`）。
- 唯一外部可见的工具端点：`GET /api/v1/growth/tools`（`backend/app/routers/growth.py` L35-L38），**只返回规格，不执行工具**。
- 实际调用点仅两处：
  - `backend/app/growth/orchestrator.py` L20-L25 `_step` → `call_tool`；L48-L84 的计划中 `brand_id` 全部取自 `AgentRun.brand_id`。
  - `backend/app/growth/executor.py` L68-L69：`payload = {"brand_id": str(task.brand_id), **task.action_payload}` → `call_tool`；`task` 由 L30 `db.get(GrowthTask, task_id)` 读取。
- 未发现任何路由直接把用户 payload 传给 `call_tool`。

### 1.2 按资源 ID 查库的工具

| 工具 | 位置 | 按 ID 读取 | 是否校验资源品牌 | 当前可达性 |
|---|---|---|---|---|
| `t_content_validate` | `tools.py` L190-L201 | `ContentAsset.asset_id` | **否**（使用资产自身 `brand_id` 查询同品牌历史） | 仅内部；当前无计划调用 |
| `t_task_execute` | `tools.py` L238-L242 | `GrowthTask.task_id` → `execute_task` | **否** | 工具已注册，但无 orchestrator 计划/路由调用 |
| `t_growth_strategies` | `tools.py` L259-L280 | `GrowthDiagnosis.diagnosis_id` | **否**（只查存在） | 仅 `diagnosis_id=None` 的内部计划；当前计划不传诊断 |
| `t_growth_retest` | `tools.py` L288 | `GrowthRetest.retest_id` → `run_retest` | 内部按 ID 读取 | 仅内部 |
| `t_ai_test_run` | `tools.py` L208-L223 | `payload["brand_id"]` | 品牌来自 payload | orchestrator MONITOR，brand 来自 Run |

### 1.3 信任边界判断

- 工具层本质是**内部服务层**：入参品牌来自数据库实体（AgentRun / GrowthTask），不是直接来自 HTTP。
- AgentRun 创建：`POST /api/v1/growth/runs`（`growth.py` L41-L63），`brand_id` 由中间件按 JSON body 校验；随后 `enqueue_agent_run` 再校验品牌作用域。
- Worker 执行：`run_agent` 以 `run.brand_id` 生成全部工具 payload；`_verify_entity_and_authorize` 先校验 `AgentRun.brand_id == 入队 brand_id`。
- 因此 U6 的真实状态是 **DEFENSE_IN_DEPTH**：当前没有外部可控的 `asset_id/task_id/diagnosis_id` 进入工具层；但工具函数自身缺少“资源品牌 == 调用品牌”的断言，一旦未来开放工具直调或新增计划，风险会立即变为可利用。

### 1.4 建议的内部断言（下一阶段）

- `t_content_validate`：`asset.brand_id != payload["brand_id"]` → `_fail`。
- `t_task_execute`：`task.brand_id != payload["brand_id"]` → `_fail`（`execute_task` 内部可通过可选 `expected_brand_id` 参数实现）。
- `t_growth_strategies`：`d.brand_id != payload["brand_id"]` → `_fail`。
- 保持现有工具签名与返回结构；仅增加前置断言，不改算法与模板。

## 2. Worker 信任边界

### 2.1 入队参数

`backend/app/worker/queue.py` L35-L53 `_build_job_params`：

```text
entity_id / brand_id / source / enqueued_at
+ 已认证时：user_id / org_id / role_code / auth_type / is_super_admin / api_key 上下文
```

- JWT：`user_id` 有值；API Key：`user_id` 为 `None`（`api_key_service.py` L127-L134）。
- `source` 默认 `"user"`；路由层 enqueue 调用均未伪造 `source="system"`（P0 已有回归约束）。

### 2.2 入队前校验

`_verify_brand_access` L56-L68：

- 无 ctx / 未认证 → 拒绝；
- super_admin → 放行；
- `ctx.can_access_brand(brand_id)` 失败 → 拒绝。

API Key 在入队阶段可以通过（品牌作用域有效），这与 U11 的“入队成功”一致。

### 2.3 Worker 执行期校验

`_validate_job_params` L226-L266 + `_verify_entity_and_authorize` L269-L300：

1. 校验 `entity_id / brand_id / source` 必填；
2. `entity_brand_id != expected_brand_id` → 拒绝（防篡改/跨租户）；
3. `source="user"`：必须有 `user_id`，重新加载 `ResolvedUser` 并校验品牌访问权；
4. `source="system"`：跳过用户授权，但仍校验实体品牌一致；
5. 其他 source → 拒绝。

### 2.4 API Key 异步链路（U11）

运行期探针结果：

```text
API Key 上传知识文档 → HTTP 202，enqueue 调用 1 次
_build_job_params → source=user, user_id=None, org_id=<key.org_id>, auth_type=api_key
_verify_entity_and_authorize → PermissionError: 用户触发任务缺少 user_id
```

结论：入队成功、执行期必然拒绝。所有走 `source="user"` 的异步入口（知识处理、Agent 运行、内容生成、官网审计、AI 测试）对 API Key 均不可用。

### 2.5 修复边界

- **禁止**将 `source` 直接改为 `"system"` 来绕过用户校验（会导致任意 Key 触发系统任务）。
- 建议新增受信主体类型 `source="api_key"`，参数包含 `api_key_id` 与品牌作用域快照；Worker 重新加载 Key 记录并校验 `status / expires_at / revoked_at / brand_scope_mode / scoped_brand_ids`，同时保留实体品牌一致校验。
- 必须新增 API Key 异步端到端测试与撤销/越权反例，证明 fail-closed 仍有效。

## 3. 信任边界结论

| 边界 | 当前状态 | 结论 |
|---|---|---|
| 外部 → AgentRun（HTTP） | 中间件 + enqueue 品牌校验 | 可信输入，跨品牌被拒 |
| AgentRun → 工具 payload | brand 来自 Run 实体 | 可信输入 |
| GrowthTask → 工具 payload | brand 来自 Task 实体 | 可信输入 |
| 工具 → 资源（asset/task/diagnosis） | 无内部品牌断言 | 纵深缺口（U6） |
| API Key → 异步队列 | 入队通过、执行拒绝 | 可用性缺陷（U11），fail-closed |
| Worker → 用户授权 | 依赖 `user_id` | API Key 无用户主体，需显式扩展 |
