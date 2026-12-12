# 07 P1-10E-R1-H1 信任边界修复报告

- 阶段：PHASE P1-10E-R1-H1（P1-10E-R1 独立验收修复，非新功能阶段）
- 授权基线 SHA：`84912ce7178d4ae8e669a940a652154d0e9cd28`
- 修复提交 SHA：`e49b70a79e9e4bba4916a89aeebe2391a15549b3`（`fix(auth): remove default production trust and tighten context derivation`）
- 涉及文件：
  - [tool_context.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/tool_context.py)
  - [tool_authorization.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/tool_authorization.py)
  - [executor.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/growth/executor.py)
  - [orchestrator.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/growth/orchestrator.py)
  - [test_p1_10e_r1_tool_execution_context.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_p1_10e_r1_tool_execution_context.py)

## 1. 原有构造器为什么存在信任缺口

修复前 `ToolExecutionContext._trust` 的字段默认值是生产信任标记：

```python
_PRODUCTION_TRUST = object()
PRODUCTION_TRUST = _PRODUCTION_TRUST          # 公开导出
TEST_TRUST = object()
...
_trust: object = field(default=_PRODUCTION_TRUST, repr=False, compare=False)
```

由此产生三个缺口：

1. **默认信任**：任何业务代码直接 `ToolExecutionContext(...)`（不传 `_trust`）都会自动携带生产信任标记，与“只有服务端工厂能签发可信上下文”的设计前提相矛盾。
2. **单字段判据**：授权服务只做 `trusted = getattr(context, "_trust", None); if trusted not in {PRODUCTION_TRUST, TEST_TRUST}`，即一个可公开导入的标记即可通过信任检查，没有任何“确实由工厂签发”的证据。
3. **公开别名**：`PRODUCTION_TRUST` 作为模块公开名字导出，业务代码可直接 `ToolExecutionContext(..., _trust=PRODUCTION_TRUST)` 伪造生产上下文。

同时 `derive_context()` 只禁止了部分身份字段，仍允许修改 `expires_at`、`authorization_timestamp`、`execution_source`、`fencing_token`、`job_id`，存在“派生即延长有效期 / 派生即改执行来源 / 派生即替换 fencing token”的越权面。

## 2. 修复前后构造机制差异

| 维度 | 修复前 | 修复后 |
| --- | --- | --- |
| `_trust` 默认值 | `_PRODUCTION_TRUST`（直接实例化即生产信任） | `_UNTRUSTED_TRUST`（直接实例化一律不可信） |
| 生产信任判据 | 单个公开标记 `PRODUCTION_TRUST` | 私有标记 `_PRODUCTION_TRUST` **且** 私有签发令牌 `_ISSUER_TOKEN` |
| 生产标记可见性 | 公开导出 `PRODUCTION_TRUST` | 模块私有，无公开别名 |
| 信任解析入口 | 授权服务内联 `getattr(context, "_trust")` | 唯一函数 `trust_level(context) -> "production" / "test" / None` |
| 测试信任 | `TEST_TRUST` 与生产标记同权 | `TEST_TRUST` 仅被识别为 `"test"`，且受来源与环境双重限制 |
| 派生 | `derive_context(**changes)` 黑名单 | `derive_context()` 严格 allowlist + 受控 `bind_execution_source()` |

修复后的信任解析（`tool_context.py`）：

```python
def trust_level(context: object) -> str | None:
    if not isinstance(context, ToolExecutionContext):
        return None
    marker = getattr(context, "_trust", None)
    issuer = getattr(context, "_issuer", None)
    if marker is _PRODUCTION_TRUST and issuer is _ISSUER_TOKEN:
        return "production"
    if marker is TEST_TRUST:
        return "test"
    return None
```

**语言层面的明确限制**：Python 无法在同一进程内阻止恶意代码 `from app.auth.tool_context import _ISSUER_TOKEN` 后自行拼装上下文。本轮保证的是授权书要求的下限——普通直接实例化、错误参数、伪造标记、不经过工厂的调用都不会获得信任；生产信任需要同时拿到两个模块私有对象，且只由本模块内的服务端工厂写入。同进程任意代码执行属于超出应用层信任边界的前提，已在此明确记录。

## 3. 哪些工厂能够创建生产上下文

只有 `backend/app/auth/tool_context.py` 内的以下三处会同时写入 `_trust=_PRODUCTION_TRUST` 与 `_issuer=_ISSUER_TOKEN`：

| 工厂 | 入口来源 | `execution_source` | TTL | 说明 |
| --- | --- | --- | --- | --- |
| `context_for_http(auth_context)` | HTTP 请求（JWT / API Key） | `http` | `HTTP_CONTEXT_TTL_SECONDS=300` | 只采信已认证主体 ID，权限/品牌重新查库 |
| `context_for_worker(auth_type, principal_id, ...)` | ARQ Worker 委托 | `worker_user` / `worker_api_key` | `WORKER_CONTEXT_TTL_SECONDS=1800` | 从数据库重建主体，携带 `originating_run_id` / `fencing_token` / `job_id` |
| `context_for_system()` | Worker system 主体 | `worker_system` | 1800 | 空品牌、空权限，授权服务 fail-closed |

`context_for_http` / `context_for_worker` 内部共用 `_build_context()`；`_build_context` 与 `context_for_system` 是仅有的两处写生产信任的位置。生产代码不存在其它写入点（`grep PRODUCTION_TRUST` 仅命中 `tool_context.py` 与一条“公开别名已删除”的断言）。

## 4. 测试上下文如何隔离

- 测试信任标记 `TEST_TRUST` 仍保留在 `tool_context.py`，由 `backend/tests/tool_context_factory.py` 的 `make_tool_context()` 使用；**生产代码不导入测试工厂**。
- 授权服务对 `"test"` 信任执行双重限制：

```python
if trusted == "test":
    if settings.app_env == "production":
        return _deny(..., "生产环境不接受测试信任标记")
    if context.execution_source not in _TEST_SOURCES:      # _TEST_SOURCES = {"test"}
        return _deny(..., "测试信任标记不能用于生产来源")
elif context.execution_source in _TEST_SOURCES:
    return _deny(..., "生产信任标记不能用于测试来源")
```

- 因此：测试标记在生产环境（`app_env == "production"`）无条件拒绝；测试标记即使出现在非生产环境，也只能用于 `execution_source == "test"`；生产标记不能用于 `test` 来源。测试上下文也**不能**通过 `bind_execution_source` / `with_run_binding` 升级为生产上下文（两者都要求 `trust_level == "production"`）。

## 5. derive_context 字段 allowlist

```python
_DERIVABLE_FIELDS = frozenset({"originating_run_id", "request_id", "job_id"})
```

- 非可信上下文调用 `derive_context()` 直接 `PermissionError`。
- 任何不在 allowlist 中的字段（含 `actor_type`、`actor_id`、`auth_type`、`api_key_id`、`org_id`、`allowed_brand_ids`、`permission_codes`、`is_super_admin`、`_trust`、`authorization_timestamp`、`expires_at`、`fencing_token`、`execution_source`）都会 `PermissionError("禁止派生上下文时覆盖字段: ...")`。
- `originating_run_id` 只允许首次绑定，且必须是合法 UUID；已绑定后改绑被拒绝。
- `expires_at` / `authorization_timestamp` 原样保留，**派生不可能延长有效期**。

执行来源切换从 `derive_context` 中剥离，改由独立受控函数承担：

```python
_SOURCE_TRANSITIONS = frozenset({
    ("http", "orchestrator"), ("http", "executor"),
    ("worker_user", "orchestrator"), ("worker_user", "executor"),
    ("worker_api_key", "orchestrator"), ("worker_api_key", "executor"),
    ("orchestrator", "executor"),
})

def bind_execution_source(base, *, execution_source, originating_run_id=None):
    if trust_level(base) != "production":
        raise PermissionError("只有服务端工厂签发的生产上下文才能绑定执行来源")
    if (base.execution_source, execution_source) not in _SOURCE_TRANSITIONS:
        raise PermissionError(f"非法的执行来源切换 {base.execution_source} -> {execution_source}")
    ...
```

调用方迁移：`orchestrator.run_agent` 与 `executor.execute_task` 原 `derive_context(..., execution_source=...)` 全部改为 `bind_execution_source(...)`；仓库内已无其它 `derive_context` 调用点。`with_run_binding()` 同样收紧为仅接受生产上下文，且不修改身份、来源与有效期。

## 6. 新增测试及结果

`backend/tests/test_p1_10e_r1_tool_execution_context.py` 新增 16 项 H1 用例（`test_h1_01` … `test_h1_16`）：

| 测试 | 覆盖要求 | 断言要点 |
| --- | --- | --- |
| `test_h1_01_direct_instantiation_has_no_trust` | 直接实例化不获生产信任 | `trust_level(ctx) is None` |
| `test_h1_02_direct_instantiation_call_tool_denied` | 直接实例化调用被拒 | 拒绝关键字“可信工厂”，`impl_calls == []`，零副作用 |
| `test_h1_03_missing_trust_marker_denied` | 缺信任标记被拒 | `_trust=None` → `trust_level` None → 拒绝 |
| `test_h1_04_forged_production_marker_cannot_bypass_factory` | 伪造生产标记不能绕过工厂 | `_trust=object(), _issuer=object()` 仍 None；`PRODUCTION_TRUST` 公开别名已不存在 |
| `test_h1_05_test_trust_rejected_for_production_source` | 测试标记不能在生产来源放行 | `source="http"` 被拒，关键字“测试信任标记” |
| `test_h1_06_08_derive_cannot_change_identity_fields` | 派生不能改 `actor_id` / `allowed_brand_ids` / `permission_codes` | 三个参数化用例均 `PermissionError` |
| `test_h1_09_derive_cannot_extend_expiry` | 派生不能改 `expires_at` / `authorization_timestamp` | 均 `PermissionError` |
| `test_h1_10_derive_cannot_change_execution_source` | 派生不能改 `execution_source` | `PermissionError` |
| `test_h1_11_derive_cannot_replace_fencing_token` | 派生不能改 `fencing_token` / `_trust` | 均 `PermissionError` |
| `test_h1_12_legal_run_binding_still_works` | 合法 run/job 绑定派生仍成功 | 身份/权限/有效期不变；`bind_execution_source` 合法切换成功，非法切换与测试上下文绑定抛错 |
| `test_h1_13_http_factory_still_creates_valid_context` | HTTP 工厂仍有效 | `trust_level == "production"`、`source == "http"`、工具调用成功 |
| `test_h1_14_worker_factory_still_creates_valid_context` | Worker 工厂仍有效 | `source == "worker_api_key"`、run/fencing 绑定保留、工具调用成功 |
| `test_h1_15_expired_context_still_fail_closed` | 过期上下文 fail-closed | 关键字“过期”，IMPL 未执行 |
| `test_h1_16_direct_impl_and_t_star_calls_still_blocked` | 直调 `t_*` / `IMPL` 不能绕过门 | 三路径均返回 `ok=False` 且含“绕过” |

所有拒绝用例统一断言：IMPL 未被调用（`_impl_spy` 的 `calls == []`）、无业务表写入（`_snapshot()` 对比 `SIDE_EFFECT_MODELS`）、无外部 HTTP / LLM / Embedding 调用、无队列任务、返回明确拒绝结果（`_deny_result` 校验 `ok is False` 与拒绝原因关键字）。

结果（CI Run `48977408026`，JUnit `pytest-report.xml`）：16 项 H1 用例全部通过，0 failure / 0 error；专项文件 `test_p1_10e_r1_tool_execution_context.py` 共 40 个用例（含参数化展开）全部通过。

## 7. 历史回归结果

按授权书第六节范围复核（均在同一 CI Run 的 `Backend Tests (pytest)` Job 内执行）：

- `backend/tests/test_p1_10e_r1_tool_execution_context.py`（含本轮 16 项 H1）
- P1-10B Agent 工具隔离、P1-10D content_generate 隔离、P1-10E API Key 品牌归属、P1-10F API Key Worker 授权
- P1-08 审批租户隔离、P0 安全闭环、Stage 16.1 认证与 RBAC
- 全量后端测试

JUnit 按用例所属文件的计数（同一 CI Run）：

| 套件 | 用例数 | 结果 |
| --- | --- | --- |
| P1-10E-R1 专项（`test_p1_10e_r1_tool_execution_context.py`，含 H1 16 项） | 40 | 通过 |
| P1-10B Agent 工具隔离 | 24 | 通过 |
| P1-10D content_generate 隔离 | 11 | 通过 |
| P1-10E 系列（`test_p1_10e_*` 合计） | 55 | 通过 |
| P1-10F API Key Worker 授权 | 21 | 通过 |
| P1-08 审批租户隔离 | 12 | 通过 |
| P1-05 攻击面回归 | 6 | 通过 |
| P0 安全闭环 | 24 | 通过 |
| Stage 16.1 认证与 RBAC | 50 | 通过 |

保持不变的契约：17 个工具全部经过统一授权门；HTTP → Worker → orchestrator → executor → `call_tool` 身份链未变；Worker HMAC 签名与 fencing 机制未变；API Key 执行期重验未变；system 默认拒绝未变；历史 blocked 语义未变；未新增权限码；未新增数据库迁移。

兼容性复核说明：`executor.execute_task` 与 `orchestrator.run_agent` 的受控来源切换只在上下文的 `originating_run_id` 为空且任务/运行确实带 run 绑定时触发；仓库内历史调用方（P1-05、P1-08、专项）传入的上下文均为 HTTP 上下文或工厂测试上下文，且其 `GrowthTask` 无 `run_id`，因此不会触发来源切换，也不会因受控函数而失败（CI 已实证）。

## 8. 全量后端测试结果

- CI Job `Backend Tests (pytest)`：`532 passed, 60 warnings in 163.04s (0:02:43)`
- JUnit `pytest-report.xml`：`total=532 failures=0 errors=0 skipped=0`
- 相对上一轮基线 516 项，新增 16 项即本轮 H1 用例，无历史用例被删除或改写为通过。

## 9. CI 证据

- 代码提交 SHA：`e49b70a79e9e4bba4916a89aeebe2391a15549b3`
- GitHub CI Run ID：`48977408026`
- Run URL：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/48977408026
- head_sha：`e49b70a79e9e4bba4916a89aeebe2391a15549b3`（与代码提交 SHA 完全一致）
- 结论：`success`
- Job 结果：
  - `Database Migrations (Alembic + pgvector)`：success（单 head 断言、fresh upgrade、幂等重跑均通过）
  - `Backend Tests (pytest)`：success（`532 passed`，JUnit 0 failure）
  - `Frontend Checks (tsc + Next build)`：success

## 10. 结论与遗留

- 构造器默认信任缺口已消除：直接实例化、错误参数、伪造标记、未经工厂的调用均不被授权服务接受。
- 派生权限已收紧为 allowlist，有效期、授权时间、来源、fencing token 与身份字段不可通过普通派生修改。
- 遗留限制（已在第 2 节记录）：Python 同进程内仍可导入私有名 `_ISSUER_TOKEN` / `TEST_TRUST`，本修复保证的是普通构造与普通派生路径不获得信任。

本报告仅用于 P1-10E-R1-H1 独立验收修复，不宣布 P1-10E-R1 全部关闭，等待项目负责人独立验收。
