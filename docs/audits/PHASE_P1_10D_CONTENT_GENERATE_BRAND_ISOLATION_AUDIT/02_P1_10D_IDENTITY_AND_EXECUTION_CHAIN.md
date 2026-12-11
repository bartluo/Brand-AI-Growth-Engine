# P1-10D 身份与执行链

**审计基线 HEAD：** `41b295efe11152c1486ca297e3140b3248dc6240`　**性质：** 只读审计

---

## 1. 三类身份

| 身份 | 认证位置 | 关键字段 | 进入执行链的方式 |
|---|---|---|---|
| JWT 用户 | `app/auth/middleware.py` `AuthMiddleware.dispatch` → `_build_jwt_context` | `auth_type="jwt"`、`user_id`、`org_id`、`role_code`、`permission_codes`、`brand_ids` | HTTP 请求 → 路由 → 入队参数 |
| 数据库 API Key | 同上 → `app/auth/api_key_service.py:140` `authenticate_db_key` | `auth_type="api_key"`、`user_id=None`、`api_key_id`、`brand_ids=scoped_brand_ids`、`permission_codes`（来自 Key 绑定角色） | HTTP 请求 → 路由 → 入队参数 |
| system（Worker 内部） | `app/worker/queue.py:46` `_resolve_source` | `source="system"` | 仅内部调用入队函数时允许，无外部入口 |

`AuthContext` 定义见 `app/auth/context.py`；API Key 的上下文构造见 `app/auth/api_key_service.py:107-134`（`_build_context_from_record`）。

---

## 2. 四个授权层必须分开评估

| 层 | 执行点 | 校验对象 | 代码证据 |
|---|---|---|---|
| L1 请求认证 | `AuthMiddleware` | 凭据有效性（JWT 签名/Key 状态/过期） | `app/auth/middleware.py`；`api_key_service.py:140` |
| L1b 请求品牌拦截 | `BrandAccessMiddleware` | path UUID / query `brand_id` / JSON body `brand_id` | `app/auth/middleware.py`（三层提取 + `rbac_strict`） |
| L2 入队授权 | `enqueue_*` → `_verify_brand_access` | `ctx.can_access_brand(brand_id)`；API Key 额外要求 `api_key_id` 非空（`_resolve_source`） | `queue.py:46-77`、`queue.py:109-121`、`queue.py:221-249` |
| L3 Worker 执行授权 | `_verify_api_key_authorization` + `_verify_entity_and_authorize` | 用独立 Session **重新加载** `ApiKey` 记录，校验 status/expires/scope；校验实体品牌与参数品牌一致 | `queue.py:349-414`、`queue.py:417-452` |
| L4 工具资源归属 | `t_*` 内 `_verify_resource_brand` | 真实资源品牌 vs `payload.brand_id` | `tools.py:104-117`；仅 `content_validate`/`task_execute`/`growth_strategies` 使用 |

**L1/L2/L3 通过不等于 L4 通过**：三层都只保证"调用方对入队参数中的 `brand_id` 有权"，
不保证"工具实际操作的资源属于该 `brand_id`。`content_generate` 恰好缺失 L4。

---

## 3. 入队参数（身份快照）

`_build_job_params`（`queue.py:79-106`）产出：

```
entity_id, brand_id, source, user_id, api_key_id, role_code, scoped_brand_ids, requested_at
```

- `source` 由 `_resolve_source` 从**已认证的 `AuthContext`** 推导，不接受调用方随意传入。
- `api_key_id` 只来自 `ctx.api_key_id`（`api_key` 身份缺失时直接拒绝入队）。
- Redis 中的这些字段只是**快照**，Worker 不把它们当授权依据（`queue.py:349` 重新查库）。

---

## 4. Agent 执行链与品牌来源

```
POST /api/v1/growth/runs (AgentRunCreate{brand_id, mode})
  → growth.py:45  AgentRun(brand_id=payload.brand_id, mode=…)
  → growth.py:59  enqueue_agent_run(run_id, brand_id=payload.brand_id, ctx)
  → queue.py:252  _resolve_source + _build_job_params + _verify_brand_access
  → queue.py:599  run_growth_agent(job_params)
        ├─ _validate_job_params
        ├─ _verify_api_key_authorization(params.brand_id, api_key_id, …)
        ├─ _verify_entity_and_authorize(run.brand_id, params.brand_id, …)
        └─ run_agent(str(run.id))                      ← 只传实体 ID
  → orchestrator.py:39 run_agent
        ├─ db.get(AgentRun, run_id)                    ← 品牌来自数据库
        └─ _step(tool, {"brand_id": str(run.brand_id), …})   ← 计划内置工具
  → tools.py:394 call_tool(name, payload)
```

关键事实：

1. `run_agent` 只接收实体 ID，**品牌、模式全部从数据库重读**（`orchestrator.py:39-48`），
   因此 Redis 参数被篡改无法改变实际执行的品牌（有 P1-10F T10-T21 覆盖）。
2. `_step` 构造的 `payload["brand_id"]` 来自 `run.brand_id`（DB），是可信值。
3. **`call_tool(name, payload)` 签名不含身份上下文**（`tools.py:394`），工具无法区分
   "Agent 内部调用 / 任务执行器调用 / 其他内部模块调用"，也无法读取 `api_key_id` 或 `permission_codes`。
4. 工具只能依赖 `payload` 与"真实资源记录"做比较；凡是没有做资源比较的工具，等价于信任 `payload`。

---

## 5. 增长任务执行链

```
POST /api/v1/growth/tasks/{task_id}/execute
  → executor.execute_task(task_id)
  → executor.py:71  tool_name = ACTION_TO_TOOL[task.suggested_action]
  → executor.py:80  payload = {"brand_id": str(task.brand_id), **task.action_payload}
  → executor.py:81  call_tool(tool_name, payload)
```

- `task.brand_id` 来自数据库，可信。
- `task.action_payload` 来自 `growth_plan` 生成的任务（`orchestrator` → `t_growth_plan`），
  内容受服务层控制，但**不是**经过资源归属验证的可信输入。
- `ACTION_TO_TOOL` 无 `content_generate`（`executor.py:105-111`），因此该链当前不可达该工具。

---

## 6. Worker 执行期再授权（与 `content_generate` 的关系）

`generate_content_asset`（`queue.py:563-596`）与 `run_growth_agent`（`queue.py:599-633`）都在
调用业务函数前执行：

1. `_validate_job_params`（`queue.py:285-338`）：字段类型、UUID 合法性、`source` 白名单。
2. `_verify_api_key_authorization`（`queue.py:349-414`）：重新加载 `ApiKey`，校验
   `status == "active"`、未过期、`brand_scope_mode` 与 `brand_id` 匹配；失败抛异常并返回 rejected。
3. `_verify_entity_and_authorize`（`queue.py:417-452`）：实体真实 `brand_id` 必须等于参数 `brand_id`。

因此"入队后撤销 Key"会在 Worker 执行前被拒绝（`test_p1_10f` T22-T26 覆盖 `content` 任务；
`test_p1_10c` T-17 覆盖 Agent `AUDIT` 任务）。

但这三层保护的对象是**入队参数中的品牌**，不是 `t_content_generate` 内部按 `topic_id`
读出的品牌。二者在 Agent 路径上当前一致（因为无计划调用该工具），在工具层则完全没有约束。

---

## 7. 身份传递结论

| 问题 | 结论 | 证据 |
|---|---|---|
| JWT 身份如何进入执行链 | `AuthContext` → 入队快照 → Worker 重新认证；工具层**不可见** | `middleware.py`、`queue.py:79-106` |
| API Key 身份如何进入 | `api_key_id` 入队 → Worker 重查 DB | `queue.py:46-77`、`349-414` |
| system 身份如何进入 | 仅内部调用 `enqueue_*` 时显式 `source="system"` | `queue.py:46-77` |
| Worker 是否保留 `api_key_id`/`brand_id`/`source` | 是，写入 job_params 并在执行期使用 | `queue.py:79-106` |
| 工具能否区分可信上下文与不可信 payload | **不能**，`call_tool` 无身份参数 | `tools.py:394` |
| 是否存在"只有 brand_id 没有可信身份"的调用路径 | 当前**无外部路径**；工具被设计为只接收 `brand_id` | `tools.py:55`、`executor.py:80` |

**这是本轮最重要的结构性结论**：工具层没有独立的可信身份，品牌授权只能靠
"资源品牌 vs payload 品牌"比较；`content_generate` 没有这个比较，因此其安全性
完全依赖"调用方一定传入与 `topic_id` 匹配的 `brand_id`"这一未被强制的前提。
