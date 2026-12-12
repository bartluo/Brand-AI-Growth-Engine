# 08 P1-10E-R1-H2 fencing 绑定绕过路径修复报告

- 阶段：PHASE P1-10E-R1-H2（P1-10E-R1-H1 的补充修复，非新阶段）
- 唯一授权基线 SHA：`7f18ac14196f04a23237504735fd3f2e747508b1`
- 修复提交 SHA：`3790b98fce1cef201a2f216906ac443a15acd2e2`（`fix(auth): remove with_run_binding and reject unbound fencing tokens`）

## 1. 实施前问题及源码证据

修复前 `backend/app/auth/tool_context.py` 中：

```python
def with_run_binding(self, *, run_id, fencing_token=None, job_id=None,
                     request_id=None) -> "ToolExecutionContext":
    """受控的 run/job 绑定：只允许生产上下文，且不得改动身份、来源与有效期。"""
    if trust_level(self) != "production":
        raise PermissionError("只有服务端工厂签发的生产上下文才能绑定 run/fencing token")
    return replace(
        self,
        originating_run_id=uuid.UUID(str(run_id)),
        fencing_token=fencing_token,
        job_id=job_id,
        request_id=request_id or self.request_id,
    )
```

问题事实：

1. 唯一检查是 `trust_level(self) == "production"`，而任何已持有生产上下文（HTTP 入口工厂产出）的普通代码都满足该条件。
2. `fencing_token` 与 `job_id` 完全由调用方传入，方法内不做任何来源校验，等于“任意字符串即视为有效 fencing token”。
3. 返回的是 `dataclasses.replace()` 生成的新生产可信上下文，因此该方法构成一条**绕过 `derive_context()` allowlist 的公开修改入口**：`derive_context` 明令禁止修改 `fencing_token` / `execution_source` / `expires_at`，但 `with_run_binding` 却可以任意写入 `fencing_token`、`job_id` 并改绑 `originating_run_id`。
4. 没有阻止已有 fencing token 被替换（可覆盖 Worker 领取后轮换的 token）。

## 2. 全仓库调用点检查结果

在实施修改前对全仓库（`backend/**/*.py`）执行搜索：

| 关键词 | 结果 |
| --- | --- |
| `with_run_binding` | 仅 2 处：`tool_context.py` 定义 + 专项测试 `test_p1_10e_r1_tool_execution_context.py`（test_18 构造夹具）。**生产代码没有任何真实调用点。** |
| `fencing_token` | `tool_context.py`（字段与 `context_for_worker`）、`tool_authorization.py`（`_check_run_binding`）、`worker/queue.py`（领取与传递）、测试 |
| `job_id` | `worker/queue.py`（`_build_job_params` / `_validate_job_params` / `_claim_agent_run_fencing_token`）、`tool_context.py`、`tool_authorization.py` |
| `context_for_worker` | 生产代码仅 `worker/queue.py` 的 `run_growth_agent`（user / api_key 两条分支） |
| `derive_context` | 仅 `tool_context.py` 定义；生产代码已无调用（H1 已迁移到 `bind_execution_source`），仅专项测试使用 |
| `bind_execution_source` | `orchestrator.run_agent`、`executor.execute_task` 两处生产调用 |

结论：`with_run_binding()` 无生产调用点，因此按 H2-02 首选策略**直接删除**，不保留可绕过 allowlist 的公开入口。

### Worker 当前如何生成、领取与传递 fencing token（真实链路）

1. 入队：`queue._build_job_params()` 生成 `job_id` 并对参数整体做 HMAC 签名（`sig`），写入 `AgentRun.results["fencing_token"] = job_id`（排队期望值）。
2. 出队：`run_growth_agent()` 先 `_validate_job_params()` 校验 HMAC 签名与参数结构，再做 `_verify_entity_and_authorize()`（品牌/主体归属），最后 `_claim_agent_run_fencing_token(entity_id, job_id)`：
   - `SELECT ... FOR UPDATE` 锁定 `AgentRun`；
   - 比对 `results["fencing_token"] == job_id`，不一致即“已失效或疑似重放”拒绝；
   - 领取成功后轮换为 `claim_token = f"{job_id}:{uuid4()}"`，写回 `results["fencing_token"]` 与 `claimed_job_id`，原子提交。
3. 传递：`context_for_worker(..., originating_run_id=..., fencing_token=claim_token, job_id=parsed["job_id"])` 把**领取后轮换的新 token**写入生产上下文，再交给 `run_agent`。
4. 每次工具调用：`tool_authorization._check_run_binding()` 重新查库比对 `run.results["fencing_token"] == context.fencing_token`，不一致即拒绝。

即：fencing token 的创建与绑定只发生在“签名验证 → 任务领取 → 原子轮换”的可信 Worker 流程内，与 `with_run_binding` 无关。

## 3. 修改文件清单

| 文件 | 修改 |
| --- | --- |
| [tool_context.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/tool_context.py) | 删除 `ToolExecutionContext.with_run_binding()`；`derive_context()` 的 `job_id` 收紧为“仅首次绑定、不得为空、不得替换已有值” |
| [tool_authorization.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/tool_authorization.py) | `_check_run_binding()` 新增：生产上下文携带 `fencing_token` 却没有 `originating_run_id` 时直接拒绝 |
| [test_p1_10e_r1_tool_execution_context.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_p1_10e_r1_tool_execution_context.py) | test_18 夹具改用 Worker 工厂 + 受控来源切换；新增 12 项 H2 测试 |

未修改：Worker HMAC 签名、任务 TTL、fencing 轮换与重放保护、RBAC、权限码、数据库迁移、system 默认拒绝策略、API Key 执行期重验。

## 4. 修复前后绑定机制对照

| 维度 | 修复前 | 修复后 |
| --- | --- | --- |
| run/job/fencing 绑定入口 | 公开方法 `with_run_binding()`，任意生产上下文可调 | 无公开入口；只能由 `context_for_worker()`（Worker 领取流程）写入 |
| `fencing_token` 来源 | 调用方任意字符串 | 仅 `_claim_agent_run_fencing_token()` 轮换后的 token |
| 已有 fencing token | 可被覆盖 | 无任何公开方法可覆盖；伪造值在授权阶段被 DB 比对拒绝 |
| `job_id` | 可任意设置/替换 | `derive_context` 仅允许首次绑定，空值与替换均拒绝 |
| `originating_run_id` | 可任意改绑 | 仅首次绑定；`derive_context` 与 `bind_execution_source` 改绑均抛 `PermissionError` |
| HTTP 上下文携带 fencing token | 授权阶段不检查（若 `originating_run_id` 为空） | 直接拒绝：“fencing token 缺少 run 绑定” |
| 有效期 / 授权时间 / 身份 / 来源 / 信任标记 | 派生保留，但 `with_run_binding` 可写 run/job | 一律不可通过公开方法修改 |
| 测试上下文升级 | `with_run_binding` 已挡，但入口多余 | 无入口；`bind_execution_source` 要求生产信任，测试上下文抛错 |

## 5. fencing token 真实来源与传递链（修复后）

```
入队（路由）：
  queue._build_job_params() ── job_id + HMAC sig ──> Redis
  AgentRun.results["fencing_token"] = job_id          （排队期望值）

出队（Worker）：
  _validate_job_params()            # HMAC 签名 + 结构校验
  _verify_entity_and_authorize()    # 品牌/主体归属
  _claim_agent_run_fencing_token()  # FOR UPDATE + 比对 + 轮换 claim_token
        └─> context_for_worker(fencing_token=claim_token, job_id=job_id,
                               originating_run_id=...)
              └─> run_agent → orchestrator → executor → call_tool
                    └─> authorize_tool._check_run_binding()
                          # run.results["fencing_token"] == context.fencing_token
```

## 6. 其他上下文修改入口检查（H2-03）

| 入口 | 结论 |
| --- | --- |
| `derive_context()` | allowlist = `originating_run_id` / `request_id` / `job_id`；`fencing_token`、`expires_at`、`authorization_timestamp`、`execution_source`、身份/权限/品牌/组织/信任标记全部拒绝；`originating_run_id` 与 `job_id` 仅首次绑定 |
| `bind_execution_source()` | 要求生产信任 + `_SOURCE_TRANSITIONS` 白名单（http/worker_*→orchestrator/executor、orchestrator→executor）；不触碰 fencing token、有效期、身份 |
| `_build_context()` | 模块私有；`fencing_token` 仅由 `context_for_worker` 传入 |
| `context_for_http()` | 签名中不存在 `fencing_token` / `job_id` / `originating_run_id` 参数，HTTP 上下文无法凭空获得 Worker fencing token |
| `context_for_worker()` | 生产代码唯一调用点是 `run_growth_agent`，`fencing_token` 恒为 `_claim_agent_run_fencing_token()` 的返回值 |
| `context_for_system()` | 空品牌、空权限、`worker_system`，授权服务 fail-closed |

**明确的 Python 边界**：本修复不声称能隔离同进程恶意代码。`dataclasses.replace()` 与 `from app.auth.tool_context import _ISSUER_TOKEN, TEST_TRUST` 在 Python 语言层面仍然可用；本轮保证的是：不存在任何**应用层公开方法**可以写入或替换 fencing token / job 绑定，且即使通过 `replace()` 伪造，授权阶段仍会以数据库比对（`run.results["fencing_token"]`）与“无 run 绑定”规则拒绝执行。

## 7. 新增测试名称及断言

`backend/tests/test_p1_10e_r1_tool_execution_context.py` 新增：

| 测试 | 断言要点 |
| --- | --- |
| `test_h2_01_http_context_cannot_set_fencing_token` | `ToolExecutionContext` 不再有 `with_run_binding`；HTTP 上下文 `fencing_token is None`；`replace(ctx, fencing_token=...)` 后 `call_tool` 被拒（“fencing token 缺少 run 绑定”），IMPL 未执行，零副作用 |
| `test_h2_02_worker_context_cannot_replace_fencing_token` | `derive_context(..., fencing_token=...)` 抛 `PermissionError`；伪造 fencing 后 `call_tool` 被拒（“fencing token 与 AgentRun 绑定不一致”），IMPL 未执行，零副作用 |
| `test_h2_03_cannot_replace_bound_job_id` | 替换已绑定 `job_id` 抛错；空 `job_id` 抛错；HTTP 上下文首次绑定 `job_id` 成功且不携带 fencing token、信任仍为 production |
| `test_h2_04_cannot_rebind_originating_run_id` | `derive_context` 改绑抛错；`bind_execution_source` 带不同 run 抛错；已绑定 run 的上下文再次改绑抛错 |
| `test_h2_05_test_context_cannot_escalate_to_production` | 测试上下文调用 `bind_execution_source` 抛错；派生后 `trust_level == "test"`；强制改成 `worker_user` 来源后 `call_tool` 被拒（“测试信任标记不能用于生产来源”） |
| `test_h2_06_no_leftover_with_run_binding_call_sites` | 扫描 `backend/app/**/*.py`，无任何 `with_run_binding` 残留；类上亦无该属性 |
| `test_h2_07_worker_factory_still_binds_fencing_token` | Worker 工厂产出的上下文 `fencing_token == job_id`、来源 `worker_user`；`brand_scan` 允许；审计日志记录同一 fencing token；零副作用 |
| `test_h2_08_legal_worker_claim_path_unaffected` | 走真实 `_build_job_params` + `run_growth_agent`：状态 `ok`，执行期上下文为 production，`job_id` 保留，`fencing_token` 为领取后轮换的新值且等于 DB 中 `results["fencing_token"]`；随后 `brand_scan` 允许 |
| `test_h2_09_expired_worker_context_still_rejected` | 过期 Worker 上下文被拒（“过期”），IMPL 未执行，零副作用 |
| `test_h2_10_direct_construction_and_forged_markers_still_rejected` | 直接构造、伪造 `_trust/_issuer`、`t_brand_scan` 直调三条路径均拒绝，IMPL 未执行，零副作用 |
| `test_h2_11_fencing_mismatch_rejected` | DB 中 fencing token 被轮换为其它值后，旧上下文调用被拒（“fencing token 与 AgentRun 绑定不一致”），IMPL 未执行，零副作用 |
| `test_h2_12_all_fencing_rejections_have_no_side_effects` | 4 类拒绝（伪造 fencing / 替换 fencing / 测试上下文升级 / 直接构造）统一断言：IMPL 未执行、无业务写入、无外部 HTTP/LLM/Embedding、无队列任务 |

所有拒绝用例均经真实入口 `call_tool`（即 `authorize_tool` → `IMPL` 派发）验证执行结果，而非只测孤立 helper。

结果（CI Run `48979461460`，JUnit `pytest-report.xml`）：12 项 H2 用例全部通过；专项文件共 52 个用例（含 H1 16 项、H2 12 项及既有用例）全部通过。

## 8. 历史回归测试结果

同一 CI Run 的 `Backend Tests (pytest)` Job 内执行，JUnit 按文件计数（全部通过，0 failure / 0 error）：

| 套件 | 用例数 | 结果 |
| --- | --- | --- |
| P1-10E-R1 专项（含 H1 16 项、H2 12 项） | 52 | 通过 |
| P1-10B Agent 工具品牌隔离 | 24 | 通过 |
| P1-10C-R1 API Key 品牌隔离 | 18 | 通过 |
| P1-10D content_generate 品牌隔离 | 11 | 通过 |
| P1-10F API Key Worker 授权 | 21 | 通过 |
| P1-08 审批租户隔离 | 12 | 通过 |
| P1-05 攻击面回归 | 6 | 通过 |
| P0 安全闭环 | 24 | 通过 |
| Stage 16.1 认证与 RBAC | 50 | 通过 |

历史测试安全断言未被删除或弱化；唯一改动是 test_18 的**夹具构造方式**（原 `with_run_binding` 调用改为 Worker 工厂 + `bind_execution_source`），其允许/拒绝断言保持原样。

## 9. 全量后端测试结果

- CI Job `Backend Tests (pytest)`：`544 passed, 60 warnings in 120.77s (0:02:00)`
- JUnit `pytest-report.xml`：`total=544 failures=0 errors=0`
- 相对 H1 基线 532 项新增 12 项（本轮 H2 用例），无历史用例被删除。

## 10. CI 证据

- 授权基线 SHA：`7f18ac14196f04a23237504735fd3f2e747508b1`
- 修复提交 SHA：`3790b98fce1cef201a2f216906ac443a15acd2e2`
- CI Run ID：`48979461460`
- Run URL：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/48979461460
- head_sha：`3790b98fce1cef201a2f216906ac443a15acd2e2`（与修复提交 SHA 完全一致）
- 结论：`success`
- Job 结果：
  - `Backend Tests (pytest)`：success（`544 passed`，JUnit 0 failure）
  - `Database Migrations (Alembic + pgvector)`：success（单 head 断言、fresh upgrade、幂等重跑均通过）
  - `Frontend Checks (tsc + Next build)`：success

## 11. 剩余限制与未解决问题

1. **同进程 Python 边界**：`dataclasses.replace()` 与私有名导入仍可在进程内构造看似可信的上下文；本轮依靠授权阶段的数据库比对（run 存在性、品牌、状态、fencing token 一致性）与“无 run 绑定即拒绝”兜底，而不是语言级隔离。
2. **`request_id` 仍可派生覆盖**：它只用于审计追踪，不参与任何授权判定。
3. **`job_id` 首次绑定仍由普通派生完成**：允许首次绑定，但不允许替换；`job_id` 本身不是授权凭据，授权只认 `fencing_token` + run 绑定。
4. 本报告只说明 H2 范围内的 fencing 绑定绕过路径已封闭，**不代表 P1-10E-R1、H1 或系统多租户隔离整体关闭**。

（测试通过不等于架构风险全部关闭；上述限制需项目负责人在独立验收中确认是否接受。）
