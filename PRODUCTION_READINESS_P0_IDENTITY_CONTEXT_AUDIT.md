# Production Readiness P0 — FastAPI / 连接池 / arq Worker 租户上下文审计

| 项 | 值 |
|---|---|
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 证据等级 | FACT / INFERENCE / UNKNOWN |
| 调查边界 | **严格只读；不修改任何文件、不执行任何数据库操作** |

---

## 0. 核心结论（一页式）

1. **HTTP 请求链租户上下文完整度良好** — AuthMiddleware 每次请求查 DB 取实时权限（RISK-BE-1 已修复），BrandAccessMiddleware 三层 brand_id 提取后在 brand_id=None 时委托端点级守卫。
2. **RLS 上下文完全不存在** — 全仓库零 `SET LOCAL` / `SET SESSION` / `SET ROLE` 调用；PostgreSQL 行级安全 100% 未启用。
3. **Worker 上下文传递缺失** — 5 个 arq 任务类型全部只传实体 ID（document_id / audit_id / run_id / asset_id），不传递 user_id / brand_id / 权限上下文。Worker 用独立 SessionLocal 查 DB，**完全绕过中间件的品牌隔离**。
4. **发现 2 个高严重度漏洞**：
   - **V1**：`routers/growth_m13.py` 的 `list_retests` 路由 brand_id 可选参数，不传时返回全表最多 100 条**跨租户复测数据**；
   - **V2**：Worker 任务参数 ID 可篡改（如伪造 document_id 为其他品牌），无显式任务归属验证。
5. **审计中间件不敏感** — 对 query 参数脱敏（password/token/secret/api_key），但 traceback 可能泄露敏感值；httpx debug 可能泄露 Authorization 头。

---

## 1. HTTP 请求链租户上下文追踪

### 1.1 完整链路图

```
HTTP Request
    ↓
[1] AuthMiddleware  (middleware.py:76-93)
    → 从 JWT 解码 sub
    → ResolvedUser(user_id)
    → resolved.load()
    → 每请求查 DB：User.is_super_admin + User.org_memberships + BrandAccessContext
    → 构建 AuthContext（permission_codes + accessible_brand_ids + is_super_admin）
    → request.state.auth = ctx
    ↓
[2] BrandAccessMiddleware  (middleware.py:140-196)
    → 如果 ctx.is_super_admin → 直接放行所有品牌（call_next）  ← 绕过点
    → 三层 brand_id 提取（Path UUID / Query / JSON Body）
    → 校验 brand_id ∈ ctx.accessible_brand_ids
    → 如果 brand_id=None（非品牌路径）→ 直接 call_next（委托端点级守卫）
    ↓
[3] RateLimitMiddleware → CORS → SecurityHeaders → AuditMiddleware → CorsErrorHeaders
    ↓
[4] API Router  (routers/*.py)
    → Depends(require_permission("xxx"))
    → Depends(require_role("xxx"))
    → Depends(require_resource_brand(Brand, "brand_id"))  ← 显式资源绑定
    ↓
[5] Service Layer
    → db.query(Model).filter(Model.brand_id == ctx.brand_id)  ← 应用层隔离
    ↓
[6] SQLAlchemy Session (db/session.py)
    → SessionLocal() → SyncSession → connect() → 执行查询
    → **无 SET LOCAL / SET SESSION**（RLS 前置条件缺失）
    ↓
[7] PostgreSQL
    → 应用进程直连（身份 UNKNOWN；高度可能 superuser）
    → 无 RLS 策略
    → **完全依赖应用层过滤**
```

### 1.2 各环节证据

#### [1] AuthMiddleware — 实时查库（已修复 RISK-BE-1）

**文件**: `backend/app/auth/middleware.py:76-93`

```python
async def __call__(self, request, call_next):
    ...
    resolved = ResolvedUser(user_id=sub)
    await resolved.load()  # 每请求查 DB，不信任 JWT 快照
    ...
```

**证据等级**：FACT — 每请求查库。角色降级即时生效。

#### [2] BrandAccessMiddleware — 三层品牌提取

**文件**: `backend/app/auth/middleware.py:140-255`

| 提取层 | 实现 | 覆盖范围 |
|---|---|---|
| Path UUID | `_BRAND_PATH_PREFIX = "/api/v1/brands/"` 下的 UUID | 品牌资源自身 |
| Query brand_id | `request.query_params.get("brand_id")` | 所有带 `?brand_id=` 的请求 |
| JSON Body brand_id | `_extract_brand_from_body()` | POST/PUT/PATCH 请求 |

**关键**：只有 `/api/v1/brands/` 前缀下的 UUID 才被拦截。其他资源路由（如 `/api/v1/facts/{fact_id}`）的 UUID 不会被误判为 brand_id —— 但也意味着这些路由**依赖端点级依赖注入**来做品牌隔离。

**绕过点**：`middleware.py:191-192`
```python
if ctx.is_super_admin:
    return await call_next(request)
```
super_admin 直接跳过所有品牌校验。

#### [4] 路由层依赖注入

**文件**: `backend/app/auth/dependencies.py`

| 守卫 | 位置 | 行为 | super_admin 处理 |
|---|---|---|---|
| `require_role("xxx")` | dependencies.py:95-111 | 检查 ctx.roles 包含指定角色 | is_super_admin=True 自动通过 |
| `require_permission("code")` | dependencies.py:114-130 | 检查 ctx.permission_codes 包含指定 code | 同上 |
| `require_resource_brand(Model, "pk")` | dependencies.py:150-180 | 查 DB 资源 → 检查 brand_id ∈ accessible | 同上 |

#### [5-6] SQLAlchemy Session — 无 RLS 上下文

**文件**: `backend/app/db/session.py`

```python
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```

| 项 | 现状 | 证据等级 |
|---|---|---|
| Session 类型 | **同步 SQLAlchemy Session**（非 AsyncSession） | config.py:126 `async_sessionmaker` 但代码用 Sessionmaker | FACT |
| 连接池 | pool_size=10, max_overflow=20, pool_pre_ping=True | config.py:127-129 | FACT |
| 事务管理 | try/finally 正确关闭 Session | session.py:10-14 | FACT |
| **SET LOCAL tenant_id** | **全仓库零匹配** | grep `SET LOCAL\|SET SESSION\|SET ROLE` 无结果 | FACT |
| RLS 策略 | 全仓库零 DDL | 见 TENANT_RLS_AUDIT | FACT |

### 1.3 绕过路径清单

| # | 路径 | 风险 | 类型 | 证据 |
|---|---|---|---|---|
| **V1** | `GET /api/v1/growth/retests?brand_id=` （无 brand_id 参数） | **返回全表最多 100 条跨租户复测数据** | **严重跨租户泄露** | `routers/growth_m13.py:list_retests` — brand_id 可选参数 |
| **V2** | Worker 任务参数 ID 可篡改 | 伪造其他品牌 document_id → Worker 处理（依赖实体自身 brand_id 过滤） | 中（间接） | `worker/queue.py` 5 个任务仅传实体 ID |
| V3 | 公开路径约 8 条 | 系统级无风险 | 公开设计 | middleware.py:46-52 |
| V4 | super_admin 跳过品牌校验 | 设计内的超级权限 | 授权设计 | middleware.py:191 |
| V5 | growth.ApprovalRequest 无 No Self-Approval 强制 | super_admin 可批准自己的操作 | 授权设计 | growth.py:78-80 仅 reviewer: str |

---

## 2. 数据库连接池安全性

### 2.1 当前实现

**文件**: `backend/app/db/session.py` + `backend/app/core/config.py`

| 配置 | 值 | 证据 |
|---|---|---|
| Session 工厂 | `sessionmaker(bind=engine, autoflush=False)`（同步） | session.py |
| 引擎 | `create_engine(database_url)` | session.py |
| 连接池 | pool_size=10, max_overflow=20, pool_pre_ping=True | config.py:127-129 |
| 事务管理 | get_db() try/finally → db.close() | session.py:10-14 |
| **SET LOCAL / SET SESSION** | **零匹配** | grep |
| RLS | 100% 未启用 | 见 TENANT_RLS_AUDIT |

### 2.2 连接池安全分析

| 风险 | 评估 | 证据等级 |
|---|---|---|
| Session 泄露（未 close） | **低** — try/finally 模式正确 | FACT |
| 连接泄露（池耗尽） | **低** — pool_pre_ping + 超时配置 | INFERENCE |
| 跨请求残留租户变量 | **无** — 根本没 SET LOCAL | FACT |
| 连接超时未释放 | **低** — pool_pre_ping | INFERENCE |
| superuser 直连绕过 RLS | **CRITICAL**（若成立） | STATIC_EVIDENCE_ONLY |

### 2.3 RLS 安全设计（建议）

基于当前架构，RLS 上下文传递的**最小改动方案**：

```python
# db/session.py — get_db() 改造
def get_db():
    db = SessionLocal()
    try:
        # 在事务开始前设置 RLS 上下文
        # 注意：PostgreSQL SET LOCAL 仅在当前事务内有效
        db.execute(text("SET ROLE app_user_no_rls_bypass"))
        
        # 从当前请求上下文获取 brand_id（需 FastAPI ContextVar 传递）
        brand_ids = get_current_brand_ids_from_context()  # ← 需新建
        
        # 设置 RLS 函数参数（需先在 PG 创建 current_user_accessible_brands()）
        # 方案 A：每个 Session 设置一次 SET LOCAL app.accessible_brands = '{...}'::uuid[]
        # 方案 B：用 PostgreSQL 会话参数 current_setting('app.accessible_brands')
        
        yield db
    finally:
        db.rollback()  # 任何 SET LOCAL 在事务结束后失效
        db.close()
```

**关键注意**：
- **SET LOCAL** 在 PostgreSQL 中仅在当前事务内有效 → 每次新事务都要重新设置
- **SET SESSION** 在连接生命周期内有效 → 如果连接池连接复用且不重置，会导致跨请求残留 → **必须用 SET LOCAL**（事务级）
- **SET ROLE** 在连接生命周期内有效 → 同理，建议用 **SET LOCAL** 配合当前事务边界

---

## 3. arq Worker 租户上下文

### 3.1 Worker 初始化

**文件**: `workers/main.py` + `backend/app/worker/queue.py`

| 项 | 现状 | 证据等级 |
|---|---|---|
| Worker 入口 | `workers/main.py`（模块级定义 Functions） | FACT |
| 队列 | Redis 连接（settings.redis_url） | FACT |
| Session 来源 | **独立 SessionLocal()**（不依赖 FastAPI 请求上下文） | FACT |
| 身份来源 | **完全缺失**（不传递 JWT / user_id / org_id） | FACT |

### 3.2 5 个 arq 任务类型上下文传递分析

| 任务类型 | 入队参数 | 是否携带 user_id | 是否携带 brand_id | 身份恢复方式 | 篡改风险 | 证据 |
|---|---|---|---|---|---|---|
| `process_document` | document_id | ❌ | ❌ 间接（document.brand_id） | db.get(Document, document_id).brand_id | **中** — 伪造其他品牌 document_id → Worker 处理 | queue.py |
| `run_website_audit` | audit_id | ❌ | ❌ 间接 | db.get(WebsiteAudit, audit_id).brand_id | **中** | queue.py |
| `run_ai_test_task` | run_id | ❌ | ❌ 间接 | db.get(AITestRun, run_id).brand_id | **中** | queue.py |
| `generate_content_asset` | asset_id | ❌ | ❌ 间接 | db.get(ContentAsset, asset_id).brand_id | **中** | queue.py |
| `run_growth_agent` | run_id | ❌ | ❌ 间接（run.brand_id） | db.get(AgentRun, run_id).brand_id | **中** | orchestrator.py |

### 3.3 Worker 身份传递缺失风险

| # | 风险 | 严重度 | 描述 | 证据 |
|---|---|---|---|---|
| W1 | **任务参数 ID 可篡改** | **MEDIUM** | 攻击者伪造 document_id 为其他品牌 → Worker 处理 → 读取/写入跨品牌数据（依赖实体自身 brand_id 字段过滤，但 Worker 无 RLS 上下文） | queue.py 无任务归属验证 |
| W2 | **无任务归属验证** | MEDIUM | Worker 执行时不验证"调用发起用户是否属于该品牌" | queue.py 无 user_id 参数 |
| W3 | **无 RLS 上下文** | MEDIUM | Worker 用独立 SessionLocal → 完全绕过 BrandAccessMiddleware → 无 brand_id 过滤 | orchestrator.py:41 `SessionLocal()` |
| W4 | **无审计关联** | LOW | Worker 执行不记录调用发起用户 → 审计追溯困难 | Worker 无 audit_logs 中间件 |
| W5 | **generate_asset_for_topic 无显式 rollback** | LOW | content_factory/pipeline.py 某函数缺少 try/finally rollback | 代码审阅 |

### 3.4 Worker RLS 上下文设计（建议）

```python
# worker/queue.py — 任务入队时携带完整上下文
async def enqueue_process_document(ctx: dict, document_id: str):
    brand = db.get(Document, document_id)
    if not brand:
        raise ValueError("Document not found")
    return {
        "document_id": document_id,
        "brand_id": str(brand.brand_id),  # 显式携带
        "user_id": str(ctx["user_id"]),   # 显式携带
        "org_id": str(ctx["org_id"]),
        "is_system_task": False,
    }

# workers/main.py — 任务执行前恢复上下文
async def process_document(ctx, document_id, brand_id, user_id, org_id, is_system_task):
    with SessionLocal() as db:
        # 1. SET ROLE 切换到应用身份（无 BYPASSRLS）
        # 2. SET LOCAL app.accessible_brands = '{brand_id}'
        # 3. 执行业务逻辑（RLS 自动隔离）
        # 4. 事务结束后 SET LOCAL 自动失效
```

### 3.5 Worker 任务分类

| 类型 | 身份传递方式 | RLS 策略 | 示例 |
|---|---|---|---|
| **用户触发任务** | 携带 user_id + brand_id | RLS 按 brand_id 隔离 | run_growth_agent, run_ai_test_task |
| **系统自动任务** | 携带 brand_id + is_system_task=true | RLS 允许系统级访问（但仍按 brand_id） | Knowledge chunk 自动解析, GEO 内容自动生成 |
| **管理员任务** | 携带 brand_id + user_id + operator | 同用户触发，但记录审计 | API Key 轮换, 高风险操作执行 |
| **跨租户运维任务** | 无 brand_id + operator | **不在 RLS 范围内**（运维用独立身份） | 全量数据导出, RLS 策略部署 |

---

## 4. 审计中间件

### 4.1 实现

**文件**: `backend/app/core/audit.py`

| 项 | 现状 | 证据等级 |
|---|---|---|
| 何时写入 | 请求完成后（finally 块） | audit.py:67-82 | FACT |
| 写入方式 | 新建 SessionLocal() → INSERT AuditLog | audit.py:72-77 | FACT |
| 记录字段 | user_id / brand_id / org_id / role_code / api_key_id / request_id | audit.py:50-56 | FACT |
| **不记录** | body / headers / 明文凭证 | ✅ 已实现 | FACT |
| query 脱敏 | _SENSITIVE_PARAMS 白名单（password/token/secret/api_key 等）→ `***` | audit.py:25-43 | FACT |
| 失败处理 | warning 日志 → 不阻塞主流程 | audit.py:79-80 | FACT |

### 4.2 审计中间件不敏感点

| # | 风险 | 描述 | 证据等级 |
|---|---|---|---|
| L1 | **Traceback 可能泄露敏感值** | Python 默认 traceback 包含局部变量值（如 headers dict 中的 Authorization） | INFERENCE |
| L2 | **httpx debug 可能泄露** | http_client.py 只记录响应，不记录请求头；但 httpx 内部 debug 可能打印 | MEDIUM risk | INFERENCE |
| L3 | **审计日志写失败只 warning** | 极端情况下审计可能丢失 | 设计决策 | FACT |
| L4 | **auth_type=api_key 的 brand_id 归属** | api_key_service.py:135 强制 is_super_admin=False，但 brand_id 过滤走 api_key.scoped_brand_ids | FACT |

---

## 5. 可信身份来源设计（RLS 前置）

基于现有架构，RLS 上下文的可信来源建议：

| 维度 | 可信来源 | 不可信来源 | 证据 |
|---|---|---|---|
| **用户身份** | JWT sub → DB User.is_super_admin / User.role_code | 客户端传入的 user_id / role_code | resolver.py 每请求查 DB |
| **品牌归属** | BrandAccessMiddleware 三层提取 + Resolver 实时权限加载 | 客户端直接传 brand_id 跳过中间件 | middleware.py:209-255 |
| **RLS 上下文** | **PostgreSQL SET LOCAL（事务级）+ SET ROLE（连接级，但必须每次重新设置）** | Postgres SET SESSION（连接池跨请求残留） | PostgreSQL 文档 |
| **Worker 身份** | 任务参数显式携带 brand_id + user_id | 不携带，从 DB 反查（可被篡改） | queue.py 当前问题 |
| **系统任务标识** | 任务参数 is_system_task=true + 审计中明确标识 | 不区分 | queue.py 未实现 |

---

## 6. 风险汇总

| # | 风险 | 严重度 | 描述 | 证据 |
|---|---|---|---|---|
| **V1** | `growth_m13.py:list_retests` brand_id 可选 → 跨租户返回 | **CRITICAL** | 最多 100 条全表复测数据泄露 | agents 调查 E |
| **V2** | Worker 任务 ID 可篡改 | **MEDIUM** | 伪造其他品牌实体 ID → Worker 处理 | queue.py 无归属验证 |
| W3 | Worker 完全绕过中间件品牌隔离 | **MEDIUM** | 用独立 SessionLocal → 无 BrandAccessMiddleware | orchestrator.py:41 |
| R1 | 应用进程可能用 superuser 直连 → RLS 完全无效 | **CRITICAL**（若成立） | config.py 默认 bage + prod compose 无独立身份 | STATIC_EVIDENCE_ONLY |
| L1 | Traceback 可能泄露敏感值 | **MEDIUM** | Python 默认 traceback 机制 | INFERENCE |
| V4 | growth.ApprovalRequest 无 No Self-Approval 强制 | **MEDIUM** | reviewer 仅字符串字段 | growth.py:78-80 |

---

*证据索引：同阶段 BASELINE_INVENTORY / SECRET_ACCESS_AUDIT / TENANT_RLS_AUDIT / IMPLEMENTATION_PLAN*
