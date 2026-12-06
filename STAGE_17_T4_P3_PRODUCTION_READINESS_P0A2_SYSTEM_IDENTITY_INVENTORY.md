# STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_SYSTEM_IDENTITY_INVENTORY.md

**阶段**：P0-A.2 System Identity 专项调查
**日期**：2026-12-05
**约束**：只读调查，不修改任何代码/测试/配置

---

## 一、Git 基线

```
HEAD             = 45b773b (45b773ba0f0733ca12df2576ddf35191796b83b6)
branch           = master
staged           = 0
tracked modified = 31 files
untracked        = 192 + 本阶段新增 3 份调查文档
```

---

## 二、A1：全部 enqueue 入口完整清单

### 2.1 enqueue 函数定义（5 个）

全部位于 `backend/app/worker/queue.py`：

| # | 函数名 | 行号 | 完整签名 | job_name | entity_model |
|---|---|---|---|---|---|
| E1 | `enqueue_document_processing` | 71-103 | `(document_id: str, brand_id: UUID \| None = None, ctx: AuthContext \| None = None, source: str = "user")` | `"process_document"` | KnowledgeDocument |
| E2 | `enqueue_website_audit` | 106-132 | `(audit_id: str, brand_id: UUID \| None = None, ctx: AuthContext \| None = None, source: str = "user")` | `"run_website_audit"` | WebsiteAudit |
| E3 | `enqueue_ai_test` | 135-161 | `(run_id: str, brand_id: UUID \| None = None, ctx: AuthContext \| None = None, source: str = "user")` | `"run_ai_test_task"` | AITestRun |
| E4 | `enqueue_content_generation` | 164-190 | `(asset_id: str, brand_id: UUID \| None = None, ctx: AuthContext \| None = None, source: str = "user")` | `"generate_content_asset"` | ContentAsset |
| E5 | `enqueue_agent_run` | 193-219 | `(run_id: str, brand_id: UUID \| None = None, ctx: AuthContext \| None = None, source: str = "user")` | `"run_growth_agent"` | AgentRun |

**共性**：
- 全部 5 个函数签名统一：entity_id + brand_id + ctx + source
- `source: str = "user"` — **默认值字符串，无任何类型约束或验证**
- brand_id 可 None（函数内部先反查实体获取 brand_id）
- ctx 可 None（source="system" 不需要）

### 2.2 生产代码中真实调用方（7 处，全部默认 source="user"）

| # | 文件 | 函数 | 行号 | 调用的 enqueue | 显式 source | ctx 传递 | brand_id 传递 | 调用方类型 |
|---|---|---|---|---|---|---|---|---|
| C1 | routers/knowledge.py | upload_document | 90 | E1 | ❌ 默认 "user" | ✅ ctx | ✅ brand_id=brand_id | HTTP Router |
| C2 | routers/knowledge.py | reprocess_document | 148 | E1 | ❌ 默认 "user" | ✅ ctx | ✅ brand_id=document.brand_id | HTTP Router |
| C3 | routers/website_audits.py | create_audit | 43 | E2 | ❌ 默认 "user" | ✅ ctx | ✅ brand_id=payload.brand_id | HTTP Router |
| C4 | routers/website_audits.py | retry_audit | 110 | E2 | ❌ 默认 "user" | ✅ ctx | ✅ brand_id=audit.brand_id | HTTP Router |
| C5 | routers/ai_tests.py | create_run | 95 | E3 | ❌ 默认 "user" | ✅ ctx | ✅ brand_id=payload.brand_id | HTTP Router |
| C6 | routers/content.py | generate_asset | 118 | E4 | ❌ 默认 "user" | ✅ ctx | ✅ brand_id=asset.brand_id | HTTP Router |
| C7 | routers/growth.py | create_run | 59 | E5 | ❌ 默认 "user" | ✅ ctx | ✅ brand_id=payload.brand_id | HTTP Router |

**关键事实**：
- **生产代码中 source="system" 真实调用方 = 0**
- 全部 7 处调用都是 HTTP Router 层，传递 ctx + brand_id + 默认 source="user"
- 未发现定时任务、后台任务、内部服务、Celery task 等其他调用类型
- 5 个 import 语句 ≠ 调用点（之前 P0-A.1 曾误把 import 算成调用）

### 2.3 测试代码中 source="system" 调用（仅 2 处）

全部在 `tests/test_p0a1_v2_integration.py`：
- L125: `source="system"` + brand_id=BRAND_A（正确传 brand_id）
- L141: `source="system"` + brand_id=None（期望 ValueError 因实体不存在）

**仅测试代码使用 system 源**。

### 2.4 当前风险入口矩阵

| 入口 | 可控性 | 说明 |
|---|---|---|
| 已有 7 处 Router 调用 | ✅ 默认 "user"，不可靠 Router 开发者改 | 但 Python 代码可随意改 |
| 未来新增 Router | ❌ 新开发者可直接写 source="system" | 无代码 review guard |
| 定时任务/后台服务 | ❌ 尚未存在，但架构允许 | 当前无定时任务，但 queue.py 无类型限制 |
| 任意内部模块直接 import | ❌ `from app.worker.queue import enqueue_X` 可在任何地方执行 | Python 无访问控制 |
| 外部 API（HTTP 参数注入 source） | ❌ Router 不接受 source 作为 HTTP 参数 | 但可以在 Router 实现里直接写 source="system" |

---

## 三、A2：全部 Worker 任务完整字段

### 3.1 Worker 函数清单（5 个，全部在 queue.py）

| # | Worker 函数 | 行号 | 注册 job_name | arq max_tries | entity_model | pipeline 模块 |
|---|---|---|---|---|---|---|
| W1 | `process_document` | 303-336 | `"process_document"` | 3 | KnowledgeDocument | `app.knowledge.pipeline` |
| W2 | `run_website_audit` | 339-372 | `"run_website_audit"` | 3 | WebsiteAudit | `app.audits.pipeline` |
| W3 | `run_ai_test_task` | 375-408 | `"run_ai_test_task"` | 3 | AITestRun | `app.ai_visibility.pipeline` |
| W4 | `generate_content_asset` | 411-444 | `"generate_content_asset"` | 3 | ContentAsset | `app.content_factory.pipeline` |
| W5 | `run_growth_agent` | 447-481 | `"run_growth_agent"` | 3 | AgentRun | `app.growth.orchestrator` |

### 3.2 五类任务完整字段（共性 + 差异）

**共性（所有五类任务统一）**：

| 字段 | 值 | 源码位置 |
|---|---|---|
| enqueue_function | E1-E5 对应 | queue.py 各 enqueue 函数 |
| entity_type | KnowledgeDocument / WebsiteAudit / AITestRun / ContentAsset / AgentRun | queue.py Worker 内部 `db.get(Model, entity_id)` |
| entity_id | 由 enqueue 传入（UUID str） | `_build_job_params` L40 |
| brand_id | UUID（必须存在） | `_build_job_params` L41 |
| source | str（"user" 或 "system"） | `_build_job_params` L42 |
| user_id | user 源有值 | `_build_job_params` L47 |
| org_id | user 源有值 | `_build_job_params` L48 |
| role_code | user 源有值 | `_build_job_params` L49 |
| is_super_admin | user 源有值 | `_build_job_params` L51 |
| auth_type | user 源有值 | `_build_job_params` L50 |
| authorization（入队） | user: `_verify_brand_access(brand_id, ctx)` / system: **跳过** | queue.py L95, L124, L153, L182, L211 |
| authorization（Worker 执行） | user: ResolvedUser.load() + can_access_brand() / system: **仅实体归属** | `_verify_entity_and_authorize` L283-300 |
| retry | max_tries=3，每次全量重执行 | queue.py L493 `WorkerSettings.max_tries=3` |
| job_timeout | 600 秒 | queue.py L494 |
| audit（当前） | ✅ `logger.info()` 执行日志 + `logger.warning()` 拒绝日志 | 每个 Worker 函数内 |
| audit 详细度 | ⚠️ 只 log，**无结构化审计表** | 见下 |
| idempotency | ❌ **无** | 无唯一约束检查、无 enqueued_at 对比 |
| entity brand_id FK | ✅ 全部有 `ForeignKey("brands.id", ondelete="RESTRICT")` | models/ |

### 3.3 五类任务是否具有相同授权要求

**是的，完全相同。** 所有五类 Worker 任务共享同一个 `_validate_job_params` + `_verify_entity_and_authorize` 授权链。不存在 per-task 类型差异化授权。

### 3.4 当前审计情况（关键缺口）

| 审计类型 | 是否存在 | 证据 |
|---|---|---|
| 入队时 logger | ✅ | `logger.info("执行 %s 任务: ..."`, entity_id, brand, source)` 在 Worker 执行前 |
| 入队时结构化审计表 | ❌ | 无 system_task_audit_logs 表或类似 |
| enqueue 发起方身份记录 | ❌ | job_params 只存 user_id（user 源），system 源无发起方 |
| Worker 拒绝原因记录 | ⚠️ 仅 logger.warning | `logger.warning("%s 授权失败: %s", job_name, exc)` |
| 执行结果审计 | ❌ | Worker 返回 dict，不持久化 |
| 跨品牌任务告警 | ❌ | 无 |
| 任务超时审计 | ❌ | arq 默认超时，无结构化记录 |
| 任务重试审计 | ❌ | max_tries=3 重试不记录 |

---

## 四、A3：当前用户身份授权链

### 4.1 完整授权链时序图

```
HTTP Request
    │
    ├─ AuthMiddleware（真实版本） → JWT 验签 → request.state.auth = AuthContext(...)
    │     ├─ 从 JWT 解 user_id
    │     ├─ ResolvedUser(user_id).load() → DB 反查 org/team/brand 权限
    │     └─ 构造 AuthContext 挂到 request.state.auth
    │
    ├─ BrandAccessMiddleware → ctx.is_authenticated? → 401 / ctx.can_access_brand(brand)? → 403
    │
    ├─ require_permission("growth.view") → ctx.has_permission() → 403
    │
    ├─ Router handler → ctx: AuthContext = Depends(get_auth_context)
    │     ├─ enqueue_X(entity_id, brand_id=..., ctx=ctx, source="user")
    │     │
    │     ├─ queue.py enqueue_* 阶段
    │     │     └─ _verify_brand_access(brand_id, ctx) [user 源 only]
    │     │           ├─ ctx is None? → fail
    │     │           ├─ ctx.is_authenticated? → fail
    │     │           ├─ ctx.is_super_admin? → pass
    │     │           └─ ctx.can_access_brand(brand_id)? → pass/fail
    │     │
    │     └─ redis.enqueue_job(job_name, params)
    │
    ▼
Redis（异步队列）
    │
    ▼
arq Worker 进程（独立，无 HTTP 上下文）
    │
    ├─ _validate_job_params(job_params, job_name)
    │     ├─ isinstance(str)? → fail-closed（旧格式拒绝）
    │     ├─ dict entity_id / brand_id / source 缺失? → fail-closed
    │     └─ return parsed dict
    │
    ├─ SessionLocal() → db.get(Entity, entity_id) → entity.brand_id
    │
    ├─ _verify_entity_and_authorize(entity.brand_id, expected_brand_id, source, user_id)
    │     ├─ entity.brand_id != expected_brand_id? → fail-closed（实体归属变化防篡改）
    │     ├─ source == "user"?
    │     │     ├─ ResolvedUser.load() [Worker 内重新从 DB 加载]
    │     │     └─ user.can_access_brand(expected_brand_id)? → 权限撤销后 fail-closed
    │     ├─ source == "system"?
    │     │     └─ **只 pass（不做任何用户级检查）**
    │     └─ 其他 source? → fail-closed
    │
    └─ 执行 pipeline(entity_id)
```

### 4.2 各阶段授权分离表

| 阶段 | 授权发生 | DB 读取 | 用户撤销后 | 实体归属变化后 |
|---|---|---|---|---|
| 入队前（Router） | `_verify_brand_access` | ❌ 无 | ❌ 无法感知（仅做 brand_id 匹配） | ❌ 无法感知（入队时反查一次） |
| 入队 enqueue_* | 同 Router（_verify_brand_access） | ⚠️ 仅当 brand_id=None 时反查实体 | ❌ 无法感知 | ❌ 入队后实体 brand_id 变化不触发 |
| Worker 执行 | `_verify_entity_and_authorize` | ✅ 重新 SessionLocal() 读实体 | ✅ ResolvedUser.load() 重新反查 → 撤销后 fail-closed | ✅ entity.brand_id != expected 时 fail-closed |
| Worker 重试 | **每次从 Worker 函数头开始** | ✅ 每次重试重新读 | ✅ 每次重试重新 load ResolvedUser | ✅ 每次重试重新比较 brand_id |

### 4.3 关键发现

| 发现 | 影响 |
|---|---|
| enqueue 阶段和 Worker 阶段对 user 源都做了完整 brand 权限校验 | ✅ 用户授权撤销在 Worker 执行时能被感知 |
| Worker 重试（max_tries=3）每次从头走完整授权链 | ✅ 重试不绕过授权 |
| system 源在 enqueue 阶段跳过 `_verify_brand_access` | ❌ system 源入队时**不检查任何东西**（除了 brand_id 必须传） |
| system 源在 Worker 阶段只做实体 brand_id 匹配 | ❌ system 源 Worker **不检查任何系统身份** |
| 当前**不存在任何可信的 system 身份机制** | ❌ source="system" 是可伪造的字符串 |

---

## 五、A4：system 身份当前实现完整分析

### 5.1 source 参数传递路径

```
任意调用方（Router / 内部模块 / 定时任务）
    │
    └─ await enqueue_X(entity_id, brand_id, ctx, source="system")
                                      ↑ source 是普通字符串参数
                                        无类型约束、无验证、无签名
                                        可以是任何值
                                        完全由调用方控制
```

### 5.2 enqueue 阶段授权分支

全部 5 个 enqueue 函数的分支逻辑完全相同：

```python
# queue.py L95, L124, L153, L182, L211（等号右侧）
if source == "user":
    _verify_brand_access(brand_id, ctx, "enqueue_X")
# source == "system" 或任何其他值 → 直接跳过
```

**关键缺陷**：
- `if source == "user":` 是**仅对 user 做检查**，其他值（system / 任何伪造字符串）全部跳过
- source 完全由调用方决定，无任何验证
- ctx 对 system 源是可选（可 None），enqueue 不强制要求
- **系统身份在 enqueue 阶段不被认证、不被验证、不被授权**

### 5.3 Worker 阶段授权分支

`_verify_entity_and_authorize` L283-300：

```python
if source == "user":
    # ResolvedUser.load() + can_access_brand() — 完整用户级校验
elif source == "system":
    pass  # ← 仅实体归属（已在上面校验），不做任何系统身份验证
else:
    raise PermissionError(...)  # 其他值 → 拒绝
```

**关键缺陷**：
- source="system" 时 Worker 只 pass — **不验证任何系统身份**
- 只依赖 Worker 函数 L277 的实体 brand_id 匹配（`entity_brand_id != expected_brand_id → fail`）
- 该 brand_id 匹配是**实体归属防篡改**，不是**系统身份认证**
- **Worker 对 system 任务完全没有独立验证**

### 5.4 system 分支完整能力矩阵

| 能力 | 当前状态 | 代码位置 |
|---|---|---|
| source="system" 能否被伪造 | **完全可以** | Python 函数参数，无任何检查 |
| enqueue 阶段 system 身份认证 | **无** | queue.py L95 仅 if source=="user" 检查 |
| enqueue 阶段 system ctx 强制 | **否** | ctx 是可选的 |
| system 任务类型白名单 | **无** | 所有 5 类任务都接受 system 源 |
| system 品牌范围限制 | **无** | 可传任意 brand_id（只要是 UUID 格式） |
| system 操作范围限制 | **无** | Worker 执行完整 pipeline |
| Worker system 身份独立验证 | **无** | `_verify_entity_and_authorize` L296-298 直接 pass |
| system 任务发起方审计 | **无** | job_params 无 system_actor / system_identity_id |
| system 身份签发机制 | **无** | — |
| system 身份过期机制 | **无** | — |
| system 身份撤销机制 | **无** | — |
| 防止普通模块伪造 | **无** | Python 无包级访问控制 |

### 5.5 已有的 fail-closed 保护（user 源）

以下保护针对 user 源，system 源**完全不受这些保护**：

| 保护 | user 源 | system 源 |
|---|---|---|
| enqueue 时 ctx 强制要求 | ✅ | ❌ ctx=None 可入队 |
| enqueue 时 ctx.is_authenticated 检查 | ✅ | ❌ 跳过 |
| enqueue 时 can_access_brand(brand_id) | ✅ | ❌ 跳过 |
| Worker 时 ResolvedUser.load() | ✅ | ❌ 跳过 |
| Worker 时 can_access_brand() 反查 | ✅ | ❌ 跳过 |
| Worker 时实体 brand_id 匹配 | ✅ | ✅（system 也检查） |
| Worker 重试时重新授权 | ✅ | ✅（重试从头来，但 system 分支还是 pass） |
| 旧格式历史任务拒绝 | ✅ | ✅（统一 `isinstance(str) → fail`） |
| 未知 source 拒绝 | ✅ | ✅（只有 "user"/"system" 通过） |

---

## 六、关键结论

### SYSTEM_IDENTITY_NOT_ESTABLISHED 再次确认

当前代码中 **没有任何可信的 system 身份机制**。

source="system" 是普通字符串参数，可被任意调用方伪造。enqueue 阶段跳过用户校验、Worker 阶段只 pass。所有 5 类任务都接受 system 源。

**当前 0 处真实 system 调用方不是安全证明**。这是尚未被触发的可利用路径。

### 风险类型

- **架构级**：Python 无访问控制 + source 是字符串参数
- **执行级**：enqueue + Worker 两阶段都不验证 system 身份
- **保护缺失**：无白名单、无范围限制、无审计、无撤销、无过期
- **当前影响**：0 处伪造（尚未被触发）
- **可利用路径**：任何具备代码引入权的模块 → 直接写 `await enqueue_X(id, brand_id=..., source="system")`
