# P1-10F 实现审查（Worker 身份闭环代码走查）

- 授权基线：`8642081684b483fded70d5b6df62977e64290578`
- 变更面：`backend/app/worker/queue.py`（+182 / -30）+ 新增测试
  `backend/tests/test_p1_10f_api_key_worker_authorization.py`
- 未修改：`app/auth/*`、`app/models/**`、`alembic/**`、`frontend/**`、P1-10E 已验收代码

## 1. 代码走查结论

| 审查项 | 结论 | 证据 |
|---|---|---|
| 是否新增可信 source 类型 | 通过 | `_ALLOWED_SOURCES = {"user","api_key","system"}` |
| source 是否由身份推导而非调用方字符串 | 通过 | `_resolve_source()` 对 `system`/`api_key`/`user` 全覆盖判定 |
| 持证主体能否冒充 system | 拒绝 | `source=="system"` 且 `ctx.is_authenticated` → `PermissionError` |
| JWT 能否伪造 api_key | 拒绝 | `ctx.auth_type=="jwt"` 且 `source=="api_key"` → `PermissionError` |
| 未认证主体能否入队 | 拒绝 | 非 system 且 ctx 缺失/未认证 → `PermissionError` |
| 静态 .env Key 能否入队 | 拒绝 | `is_static_env_key` 或 `api_key_id is None` → `PermissionError` |
| api_key_id 来源是否可信 | 通过 | 只取 `ctx.api_key_id`，不接受 body/query 自定义字段 |
| 队列是否含明文/Hash/Secret | 通过 | 参数仅 `entity_id/brand_id/source/enqueued_at/api_key_id/org_id/auth_type`；T7 断言 |
| Worker 是否重新查库 | 通过 | `_verify_api_key_authorization()` 使用独立 `SessionLocal()` 重新 `db.get(ApiKey, ...)` |
| 是否用快照代替当前授权 | 通过 | 授权判定字段全部来自数据库记录；`org_id`/`api_key_id` 仅作定位标识 |
| 撤销即时生效 | 通过 | `revoked_at is not None` → 拒绝；T12/T22-T26 覆盖 |
| 过期即时生效 | 通过 | 时区归一后 `expires_at < now` → 拒绝；T13/T22-T26 覆盖 |
| 组织边界 | 通过 | `Brand.org_id != ApiKey.org_id` → 拒绝；T15 覆盖 |
| 品牌作用域 | 通过 | restricted 必须命中 `scoped_brand_ids`；T14 覆盖 |
| 未知 brand_scope_mode | 拒绝 | `else: raise PermissionError`；T19 覆盖 |
| 实体品牌一致性 | 保留 | `_verify_entity_and_authorize()` 第一段未改动；T16/T21 覆盖 |
| 拒绝路径是否调用业务 pipeline | 未调用 | 授权校验先于 pipeline import/调用；所有拒绝用例断言 spy 计数不变 |
| 拒绝是否结构化返回 | 通过 | `except PermissionError` → `{"status":"rejected"}`；未吞异常 |
| 数据库查询失败是否放行 | 不放行 | 异常向上抛出，任务失败重试，不会执行业务 pipeline |
| 缺少 api_key_id 是否降级 | 不降级 | `_verify_api_key_authorization` 首行即拒绝；T17 覆盖 |

## 2. 关键实现片段

### 2.1 source 推导（入队）

```python
def _resolve_source(ctx, source, entity_label) -> str:
    if source not in _ALLOWED_SOURCES:
        raise PermissionError(...)
    if source == "system":
        if ctx is not None and ctx.is_authenticated:
            raise PermissionError(...)
        return "system"
    if ctx is None or not ctx.is_authenticated:
        raise PermissionError(...)
    if ctx.auth_type == "api_key":
        if ctx.is_static_env_key or ctx.api_key_id is None:
            raise PermissionError(...)
        return "api_key"
    if ctx.auth_type == "jwt":
        if source == "api_key":
            raise PermissionError(...)
        if ctx.user_id is None:
            raise PermissionError(...)
        return "user"
    raise PermissionError(...)
```

### 2.2 执行期 API Key 复核（Worker）

```python
with SessionLocal() as db:
    record = db.get(ApiKey, key_id)
    # 存在性 / status / revoked_at / expires_at / org_id 逐项校验
    brand = db.get(Brand, expected_brand_id)
    if brand.org_id != record.org_id:
        raise PermissionError(...)
    if record.brand_scope_mode == "organization_all":
        return
    if record.brand_scope_mode == "restricted":
        scoped = {uuid.UUID(str(i)) for i in (record.scoped_brand_ids or [])}
        if expected_brand_id not in scoped:
            raise PermissionError(...)
        return
    raise PermissionError("未知 brand_scope_mode")
```

## 3. 行为兼容性审查

| 场景 | 修复前 | 修复后 |
|---|---|---|
| JWT 用户上传文档/生成内容/Agent/测试/审计 | `source=user` + `user_id` | 不变（T6/T20 断言） |
| 可信 system 入队（`ctx=None`） | 仅校验实体品牌 | 不变（T21 断言） |
| API Key 合法异步请求 | 入队后 Worker 拒绝（U11） | `source=api_key` + 执行期复核后通过（T22-T26） |
| API Key 越权/撤销/过期 | 入队被中间件拦截或执行期拒绝 | 执行期仍拒绝（T12-T15） |
| 未知 source | Worker 拒绝 | 入队与 Worker 双侧拒绝（T9/T21） |
| 历史旧格式（str）任务 | 拒绝 | 拒绝（未改动） |
| 非法 brand_id | 抛 `ValueError`（任务异常重试） | 转为 `PermissionError`（结构化拒绝，更严格） |

## 4. 已识别的残余风险（本阶段不处理）

1. 队列参数中的 `org_id`、`api_key_id` 仍是身份标识；若攻击者能写 Redis，
   可以替换 `api_key_id` 指向另一个**自己合法持有**的 Key。执行期复核会把授权收敛到该 Key
   的当前作用域，因此不会扩大越权，但 Redis 写权限本身仍属于基础设施可信边界（未在本阶段评估）。
2. `is_static_env_key` 路径不支持异步任务（fail-closed），若后续需要，应新增独立的
   静态 Key 复核机制，而不是放宽 `api_key` 分支。
3. 本阶段只覆盖五类异步任务的入队/执行链；P1-10B（Agent 工具资源级品牌断言）、
   P1-10C（Competitors API Key 防御纵深）、P1-10D（内部复测资源归属）、P1-10G（Fact Verify）
   与 RLS 均未进入，不在本阶段结论范围内。
