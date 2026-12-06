# PRODUCTION_READINESS_P0A_V2_ARQ_TASK_AUTHORIZATION_REPORT.md

## 漏洞标识
- **Phase**: Stage 17 / T4 / P3 / Production Readiness P0-A
- **Issue ID**: P0-A-02 (V2)
- **漏洞类型**: Worker 任务缺乏授权上下文，可执行跨租户操作
- **修复文件**:
  - `backend/app/worker/queue.py`（核心改造）
  - `backend/app/routers/knowledge.py`（2 个调用点）
  - `backend/app/routers/website_audits.py`（2 个调用点）
  - `backend/app/routers/ai_tests.py`（1 个调用点）
  - `backend/app/routers/content.py`（1 个调用点）
  - `backend/app/routers/growth.py`（1 个调用点）

---

## 一、漏洞详情

### 5 种 arq Worker 任务（修复前）
| enqueue 函数 | 调用文件:行 | Worker 函数 | 实体模型 | brand_id 非空 |
|---|---|---|---|---|
| `enqueue_document_processing(document_id)` | knowledge.py:89, 146 | `process_document` | KnowledgeDocument | ✅ NOT NULL |
| `enqueue_website_audit(audit_id)` | website_audits.py:41, 107 | `run_website_audit` | WebsiteAudit | ✅ NOT NULL |
| `enqueue_ai_test(run_id)` | ai_tests.py:93 | `run_ai_test_task` | AITestRun | ✅ NOT NULL |
| `enqueue_content_generation(asset_id)` | content.py:116 | `generate_content_asset` | ContentAsset | ✅ NOT NULL |
| `enqueue_agent_run(run_id)` | growth.py:57 | `run_growth_agent` | AgentRun | ✅ NOT NULL |

### 原始入队函数签名（修复前）
```python
async def enqueue_document_processing(document_id: str):
    redis = await create_pool(get_redis_settings())
    await redis.enqueue_job("process_document", document_id)
```
**问题**：仅传实体 ID，Worker 执行时 `SessionLocal()` 独立连接 → 完全绕过 HTTP 请求时的 `BrandAccessMiddleware`。

### 原始 Worker 执行函数（修复前）
```python
async def process_document(ctx: dict, document_id: str) -> dict:
    logger.info("收到文档处理任务: %s", document_id)
    return run_document_pipeline(document_id)
```
**问题**：无实体归属校验、无授权上下文检查、无用户身份验证。

---

## 二、修复方案（两阶段校验）

### Phase A：入队阶段（路由层 → Redis 队列）

**新入队函数签名**：
```python
async def enqueue_document_processing(
    document_id: str,
    brand_id: uuid.UUID | None = None,
    ctx: AuthContext | None = None,
    source: str = "user",  # user | system
) -> None:
```

**流程**：
1. **获取 brand_id**：优先用参数传入；未传入则用独立 Session 反查实体
2. **用户触发任务校验**：`ctx.can_access_brand(brand_id)` → fail-closed
3. **构建 job_params dict**（不含敏感凭据）：
   ```python
   {
       "entity_id": "xxx",
       "brand_id": "1234...",      # 必须
       "source": "user",           # 必须
       "user_id": "5678...",       # user 源必须
       "org_id": "9abc...",        # 可选
       "role_code": "content_editor",
       "auth_type": "jwt",
       "is_super_admin": False,
       "enqueued_at": "2026-01-01T00:00:00",
   }
   ```
4. **Redis enqueue_job**：传递 dict 而非裸字符串

### Phase B：Worker 执行阶段（arq 独立进程）

**新 Worker 函数签名**：
```python
async def process_document(ctx: dict, job_params: dict | str) -> dict:
```

**流程**：
1. **_validate_job_params**：解析参数 + fail-closed 校验
   - 旧格式（字符串 entity_id）→ 直接拒绝 `PermissionError`
   - 新格式 dict 必须含 entity_id / brand_id / source
2. **独立 Session 读实体**：`db.get(Model, entity_id)`
   - 实体已删除 → 返回 `{"status": "skipped", "reason": "entity_not_found"}`
3. **_verify_entity_and_authorize**：二次校验
   - `entity.brand_id == expected_brand_id` → 不匹配拒绝（防篡改/跨租户）
   - user source：用 `ResolvedUser.load()` 反查当前用户权限（授权可能已撤销）
   - system source：仅需 brand_id 明确，不做用户授权检查
   - 未知 source → 拒绝

### 关键设计决策

| 决策点 | 选择 | 理由 |
|---|---|---|
| 旧格式任务兼容策略 | **fail-closed**（拒绝执行） | 避免为了兼容历史无授权任务而绕过安全校验。如果旧队列中有任务，它们执行时会因缺少 brand_id/source 字段被安全拒绝，不会产生跨租户操作 |
| Worker 独立 Session | **是** | Worker 是 arq 独立进程，无 HTTP context，必须自己管理 Session 生命周期 |
| ResolvedUser.load() | **Worker 内二次校验** | 入队时授权存在，但 Worker 执行时授权可能已撤销（用户被踢出品牌） |
| super_admin 处理 | **双阶段处理** | 入队阶段 super_admin 自动放行 can_access_brand；Worker 阶段仍做实体归属校验 |
| 业务 pipeline import | **lazy import** | 避免顶层 pgvector 依赖链阻塞 queue.py 模块加载 |

### 系统任务边界

| source | 身份 | 要求 |
|---|---|---|
| `user` | ctx 中的真实用户 | 必须提供 user_id + 品牌权限校验 |
| `system` | 受限系统身份 | 必须显式传入 brand_id；Worker 不做用户级授权检查 |
| 其他 | — | fail-closed 拒绝 |

**当前实现**：所有 5 个调用点都是 `source="user"`（用户触发）。若未来需要系统自动任务（定时调度），调用方需显式传 `source="system"` + `brand_id=...`。**禁止**伪造 super_admin 身份绕过。

---

## 三、Router 层调用点改造

| # | 文件 | 改造函数 | 新增内容 |
|---|---|---|---|
| 1 | knowledge.py | `upload_document` | 加 `ctx: AuthContext` 参数 → enqueue 传 ctx |
| 2 | knowledge.py | `reprocess_document` | 加 `ctx: AuthContext` 参数 → enqueue 传 ctx |
| 3 | website_audits.py | `create_audit` | 加 import + ctx 参数 |
| 4 | website_audits.py | `retry_audit` | 加 import + ctx 参数 |
| 5 | ai_tests.py | `create_run` | 加 import + ctx 参数 |
| 6 | content.py | `generate_asset` | 加 import + ctx 参数 |
| 7 | growth.py | `create_run` | 加 import + ctx 参数 |

每个调用点改造：
```python
# 前
await enqueue_document_processing(str(document.id))

# 后
await enqueue_document_processing(
    str(document.id),
    brand_id=brand_id,
    ctx=ctx,
)
```

---

## 四、测试证据

| # | 测试场景 | 测试方式 | 结果 | 证据 |
|---|---|---|---|---|
| 1 | 旧格式字符串（仅 entity_id）→ 拒绝 | 单元测试 `_validate_job_params("old_id", ...)` | PASS | PermissionError 抛出 |
| 2 | 缺 brand_id → 拒绝 | 单元测试 `_validate_job_params({"entity_id": "abc"}, ...)` | PASS | PermissionError 抛出 |
| 3 | 缺 source → 拒绝 | 同上 | PASS | PermissionError 抛出 |
| 4 | 合法 dict 解析 | 单元测试 | PASS | brand_id 正确解析为 UUID |
| 5 | brand 不匹配 → 拒绝 | `_verify_entity_and_authorize(bid1, bid2, ...)` | PASS | PermissionError |
| 6 | system source + 匹配 brand → 放行 | 单元测试 | PASS | 无异常 |
| 7 | user source + 缺 user_id → 拒绝 | 单元测试 | PASS | PermissionError |
| 8 | 未知 source → 拒绝 | 单元测试 | PASS | PermissionError |
| 9 | queue.py 可独立 import | `py_compile` | PASS | ALL COMPILE OK |
| 10 | 8 个修改文件全部编译 | `py_compile` | PASS | ALL COMPILE OK |

### 无法直接验证（NOT_VERIFIED）
| 场景 | 原因 | 标记 |
|---|---|---|
| **真实 Redis + arq 队列集成测试** | 测试环境无 Redis 实例 | NOT_VERIFIED |
| **Worker 真实实体归属校验（需 PostgreSQL + pgvector）** | pgvector 依赖缺失 | NOT_VERIFIED |
| **入队时用户授权实际验证** | 需 AuthContext + 真实 DB + JWT 完整链 | NOT_VERIFIED |
| **实体删除后 Worker 拒绝执行** | 需真实 DB | NOT_VERIFIED |
| **授权撤销后 Worker 拒绝执行** | 需真实 DB + ResolvedUser.load() | NOT_VERIFIED |
| **旧格式历史任务 fail-closed** | 需要先产生一个旧格式任务 | NOT_VERIFIED（逻辑已在 validate 中实现） |

---

## 五、兼容性与重试

| 场景 | 预期行为 | 说明 |
|---|---|---|
| 正常执行 | Worker 校验通过 → 执行业务逻辑 | 业务逻辑不变 |
| 入队时实体已不存在 | `enqueue_*` 函数 ValueError | 由上层捕获返回 400 |
| Worker 执行时实体已删除 | Worker 返回 `{"status": "skipped", "reason": "entity_not_found"}` | 安全退出，不重试 |
| Worker 执行时 brand 不匹配 | Worker 返回 rejected + 不重试 | 授权问题不应重试 |
| Worker 执行时授权已撤销 | Worker 返回 rejected | ResolvedUser.load() 反查 |
| 重试（max_tries=3） | 每次重试都会重新走完整授权校验 | 不绕过 |
| 重复执行 | 每次执行都重读实体 + 校验 | 幂等由业务逻辑保证 |
| 旧格式任务（历史） | fail-closed 拒绝 | 保护 Worker 不受历史无上下文任务影响 |

---

## 六、修复结论

**V2: PASS_WITH_FOLLOW_UP**

✅ **已通过**：
- 入队阶段：brand_id 反查 + ctx.can_access_brand() 授权校验
- Worker 阶段：实体重读 + 归属校验 + ResolvedUser.load() 二次授权反查
- fail-closed：旧格式/缺字段/未知 source 全部拒绝
- 两阶段校验闭环：enqueue 时校验 + Worker 时重新校验（防授权撤销）
- 无敏感凭据传递：job_params 不含 JWT、密码、Cookie

⏭️ **FOLLOW-UP**（当前环境无法直接验证，需后续集成测试确认）：
- 真实 Redis + arq 集成验证
- 真实 PostgreSQL 中 Worker 实体归属校验
- ResolvedUser.load() 在 Worker 环境中的可行性
- 定时/系统自动任务的 source="system" 调用路径

---

## 七、代码变更清单

| 文件 | 改动类型 | 行数 | 改动原因 |
|---|---|---|---|
| `backend/app/worker/queue.py` | 重写（lazy import + 两阶段校验） | 459 → 重写 | 核心 Worker 授权改造 |
| `backend/app/routers/knowledge.py` | +2 处 ctx 参数 + import | +8 | upload_document / reprocess_document 传 ctx |
| `backend/app/routers/website_audits.py` | +2 处 ctx 参数 + import | +13 | create_audit / retry_audit 传 ctx |
| `backend/app/routers/ai_tests.py` | +1 处 ctx 参数 + import | +8 | create_run 传 ctx |
| `backend/app/routers/content.py` | +1 处 ctx 参数 + import | +8 | generate_asset 传 ctx |
| `backend/app/routers/growth.py` | +1 处 ctx 参数 + import | +8 | create_run 传 ctx |
