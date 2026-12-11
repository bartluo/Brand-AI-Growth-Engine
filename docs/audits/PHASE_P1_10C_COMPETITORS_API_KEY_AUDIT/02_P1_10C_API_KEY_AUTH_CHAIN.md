# 02 — P1-10C API Key 身份链追踪

- 阶段：`PHASE-P1-10C-COMPETITORS-API-KEY-DEFENSE-IN-DEPTH-AUDIT-001`
- 性质：只读审计
- 基线：`93953bcf692d7fbcb00ed3229ca376f36e3021ed`

本文件逐环节追踪 API Key 从创建到落库查询的真实调用链，所有结论均以代码行号为证据，
不以函数命名推断安全性。

## 1. 完整链路总览

```
创建  routers/api_keys.py:POST /api/v1/api-keys
        └─ api_key_service.create_api_key()        api_key_service.py L47–L104
存储  ApiKey(key_hash=SHA-256, status="active", brand_scope_mode, scoped_brand_ids, permission_codes)
请求  AuthMiddleware.dispatch                       middleware.py L99–L150
        ├─ api_key = header "x-api-key" or query "api_key"   L109
        └─ ctx = authenticate_db_key(k) or authenticate_static_env_key(k)  L132
解析  authenticate_db_key                            api_key_service.py L140–L162
        ├─ select(ApiKey).where(key_hash == sha256(k))        L146–L148
        ├─ 校验 status == "active"                            L149
        ├─ 校验 revoked_at is None                            L149
        ├─ 校验 expires_at >= now                             L151–L158
        └─ _build_context_from_record(db, record)             L159
作用域 _build_context_from_record                    api_key_service.py L107–L137
        ├─ organization_all → org 内全部 Brand.id             L113–L116
        ├─ restricted → scoped_brand_ids（空=无品牌）          L117–L118
        ├─ permission = 白名单 ∩ 角色权限（白名单空取角色基线） L120–L125
        └─ AuthContext(auth_type="api_key", user_id=None, is_super_admin=False)  L127–L137
拦截  BrandAccessMiddleware.dispatch                middleware.py L156–L207
        └─ not ctx.can_access_brand(brand_id) → 403          L194–L202
路由  require_permission(...)                        dependencies.py L126–L149
        └─ not ctx.has_any_permission(...) → 403             L142–L146
端点  competitors._check_brand                        competitors.py L22–L27
        └─ ctx.user_id is not None 才校验 → API Key 被跳过    L24
资源  require_resource_brand(Competitor, ...)        resource_guard.py L51–L91
        └─ 不区分 auth_type，API Key 同样校验                 L84–L90
DB    SQLAlchemy select/写入（见 03 文档）
```

## 2. 创建与存储

文件：`backend/app/auth/api_key_service.py`

- L21 `_KEY_PREFIX = "bage_"`；L29–L30 `hash_key()` = SHA-256 hex。
- L33–L35 `key_prefix()` 仅保留前 12 字符用于展示，不暴露完整 Key。
- L47–L104 `create_api_key(...)`：
  - L68–L69：`role_code == "super_admin"` → `ValueError`（禁止 API Key 提权为平台超管）。
  - L70–L71：`brand_scope_mode` 必须 ∈ `{restricted, organization_all}`。
  - L72–L73：`organization_all` 与 `scoped_brand_ids` 互斥。
  - L77–L84：显式 `scoped_brand_ids` 必须全部属于该 `org_id`（防跨组织授权）。
  - L87–L100：落库 `status="active"`，`key_hash` 存哈希，明文只在返回值出现一次。

结论：Key 的组织归属与品牌作用域在**创建期**确定并写库；不存在请求期可覆盖的入口。

## 3. 请求期身份解析（唯一权威来源 = 数据库）

文件：`backend/app/auth/middleware.py`

- L109：`api_key = request.headers.get("x-api-key") or request.query_params.get("api_key")`
  → 支持 header 与 query 两种携带方式（query 方式本身不降低安全性，因为身份仍查库）。
- L130–L138：API Key 分支：
  - L132：`ctx = authenticate_db_key(api_key) or authenticate_static_env_key(api_key)`
  - L133–L136：返回 `None`（无效/撤销/过期/不存在）→ 降级为 `AuthContext(auth_type="anonymous")`
    并写 `rbac_auth_error = "API Key 无效、已撤销或已过期"`。
- L141–L146：`request.state.auth = ctx` 等写入。**没有**“JWT 快照优先”或“仅信请求参数”的分支。

文件：`backend/app/auth/api_key_service.py` `authenticate_db_key`（L140–L162）

| 检查项 | 行号 | 行为 |
|---|---|---|
| 按 `key_hash` 查库 | L146–L148 | `select(ApiKey).where(ApiKey.key_hash == digest)` |
| 记录不存在 | L149 | `record is None` → return None |
| status 非 active | L149 | `record.status != "active"` → return None |
| 已撤销 | L149 | `record.revoked_at is not None` → return None |
| 已过期 | L151–L158 | 时区归一后 `exp < now` → return None |
| 成功 | L159–L161 | 解析上下文 + 更新 `last_used_at` 并 commit |

**每次请求都重新读库**，不使用任何缓存或登录快照 → 撤销/过期/禁用即时生效。

### 3.1 静态 .env Key 降级路径

`authenticate_static_env_key`（L165–L191）：

- L170–L174：`hmac.compare_digest` 恒定时间比较，防时序侧信道。
- L177–L189：`env_api_key_full_access=True` 时才给“全部品牌 + 空权限集”，且标记
  `is_static_env_key=True`。
- L191：默认收敛 → `AuthContext(auth_type="api_key", is_static_env_key=True)`，
  **无品牌、无权限**。
- `backend/app/core/config.py` L130–L131：生产环境 `ENV_API_KEY_FULL_ACCESS=true` 直接拒绝启动。

结论：静态 Key 在默认配置下无法访问任何品牌资源；全量模式在生产被启动校验禁止。

## 4. 品牌作用域解析

`_build_context_from_record`（L107–L137）：

- L113–L116：`organization_all` → `select(Brand.id).where(Brand.org_id == record.org_id)`。
- L117–L118：`restricted` → `{uuid.UUID(b) for b in record.scoped_brand_ids}`；空列表 = 空集合。
- L127–L137：`AuthContext(auth_type="api_key", user_id=None, api_key_id=record.id, org_id=record.org_id, is_super_admin=False, ...)`。

关键点：

1. **品牌集合来自数据库当前状态**：组织内新增品牌会被 `organization_all` Key 立即纳入；
   从 `scoped_brand_ids` 移除的品牌立即失效。
2. **`is_super_admin` 恒为 False**（L136）→ API Key 不可能走 super_admin 旁路。
3. **`user_id` 恒为 None**（L128）→ 这正是 `competitors._check_brand` L24 跳过 API Key 的根因。

## 5. 权限解析（防提权）

L120–L125：

```python
role_perms = _role_permissions(db, record.role_code)
if record.permission_codes:
    effective = set(record.permission_codes) & role_perms
else:
    effective = set(role_perms)
```

- `_role_permissions`（L38–L44）联表 `RolePermission` / `Role`，取 `Role.code == role_code` 的权限码。
- 白名单与角色权限取**交集**：Key 上写入的 `permission_codes` 不能超越其绑定角色的基线。
- 白名单为空时取角色基线（不扩大，仅等于角色本身）。

权限种子（`backend/alembic/versions/0012_api_key_scoping_audit_context.py` L25–L67）：

| 角色 | `competitor.view` | `competitor.edit` |
|---|---|---|
| `org_admin` | ✅（L44 全量） | ✅ |
| `brand_manager` | ✅（L47） | ✅（L47） |
| `content_editor` | ✅（L55） | ❌ |
| `analyst` | ✅（L60） | ❌ |
| `viewer` | ✅（L64） | ❌ |

结论：`competitor.edit` 仅 `org_admin` / `brand_manager` 拥有；`viewer` / `analyst` / `content_editor`
的 Key 即使被授予 `competitor.edit` 白名单，也会因交集为空而被拒绝（A5 的权限侧证据）。

## 6. 中间件拦截（品牌隔离实际生效点）

文件：`backend/app/auth/middleware.py` `BrandAccessMiddleware.dispatch`（L156–L207）

- L166：`brand_id = self._extract_from_path(path)` —— 仅 `/api/v1/brands/` 前缀（L43、L210–L225）。
- L168–L169：`_extract_from_query` 读取 `brand_id`（L228–L235）。
- L170–L171：POST/PUT/PATCH 时 `_extract_from_body`（L237–L255），读取顶层 `data.get("brand_id")`（L249），
  并缓存 body 回写 `request._body`（L205–L206）。
- L174–L175：**无 brand_id → 直接放行，交端点级依赖**。这是 R1/R2/R4 对 API Key 的**唯一防线**。
- L181–L185：strict 且未认证 → 401 `RBAC_AUTH_REQUIRED`。
- L188–L189：宽松模式未认证 → 放行（dev 兼容）。
- L191–L192：super_admin → 放行。
- L194–L202：`not ctx.can_access_brand(brand_id)` → 403 `RBAC_BRAND_ACCESS_DENIED`（含审计日志 L195–L198）。
- L204–L206：回写 `request.state.brand_id`。

`AuthContext.can_access_brand`（`auth/context.py` L35–L45）：anonymous → False；super_admin → True；
其余 `uuid.UUID(str(brand_id)) in self.brand_ids`。

### 6.1 提取器一致性核验（是否存在“中间件与路由看到不同 brand_id”）

| 位置 | 提取方式 | 与路由参数一致性 |
|---|---|---|
| R1 `list_competitors` | query `brand_id: uuid.UUID` | 中间件 `query_params.get("brand_id")`（L229）→ 同一个值 |
| R2 `create_competitor` | body `payload.brand_id`（顶层） | 中间件 `json.loads(body)["brand_id"]`（L246–L252）→ 同一个值 |
| R4 `comparison` | query `brand_id: uuid.UUID` | 同上 |
| R3/R5 | 无 body/query brand_id | 中间件不提取 → 由 `require_resource_brand` 读库真实归属 |

补充核验：

- `_extract_from_body` **不检查 Content-Type**，对任意 body 先尝试 JSON 解析（L245–L248）。
  这比 FastAPI 的 `application/json` 判定更严格：即使客户端用非 JSON Content-Type 发送，
  只要 body 可被 JSON 解析且含合法 `brand_id`，中间件仍会校验；若不可解析则返回
  `(None, body_bytes)` → 但 FastAPI 随后会因 Content-Type 非 JSON 返回 422，无法落库。
- 重复 query 参数：Starlette `query_params.get()` 取第一个值；FastAPI 标量参数同样取第一个
  （`request_params_to_args` 取 `getlist()[0]`）→ 不存在“中间件看 A、路由看 B”的差异。
- `brand_id` 非 UUID 字符串：中间件 `uuid.UUID(bid)` 抛 `ValueError` → 返回 None → 放行，
  但 FastAPI 参数校验随即返回 422 → 无写入副作用。

结论：**未发现中间件与路由品牌取值不一致导致的绕过**。

## 7. 端点层差异（核心发现）

`backend/app/routers/competitors.py` L22–L27：

```python
def _check_brand(ctx: AuthContext, brand_id: uuid.UUID, label: str) -> None:
    """JWT 用户做品牌归属校验；API Key 走其作用域；宽松模式匿名跳过。"""
    if ctx.user_id is not None and not ctx.is_super_admin:
        if not ctx.can_access_brand(brand_id):
            raise HTTPException(status_code=403, detail=f"无权限访问品牌 {brand_id}（{label}）")
```

- JWT（`user_id` 非空）：中间件 + `_check_brand` **双重校验**。
- API Key（`user_id is None`）：**端点层不校验**，仅剩中间件单点。
- 对照：同仓库其他模块使用 `assert_brand_access`（`resource_guard.py` L26–L48），该函数
  **不判断 `user_id`**，对 API Key 同样生效。例如
  `routers/content.py` L93、`routers/content_strategy.py` L86/L97、`routers/growth.py` L185/L190、
  `routers/growth_m13.py` L141、`routers/commercial.py` L18/L71/L84 均使用它。

因此 `_check_brand` 是 Competitors 独有的、行为与全仓库统一守卫不一致的实现。

## 8. 身份链结论

1. API Key 具备**真实可信身份链**：创建期落库 → 请求期按哈希查库 → 校验 active/未撤销/未过期 →
   品牌集合与权限集合均来自数据库 → `is_super_admin=False`。无客户端可伪造的信任字段。
2. **撤销 / 过期 / 禁用即时生效**（每请求查库），不存在“禁用后仍可访问”的窗口。
3. JWT 与 API Key 在**认证与权限层**行为一致（同一 `AuthContext`、同一 `require_permission`、
   同一中间件）；**唯一不一致点**是 `competitors._check_brand` 对 API Key 的跳过（见 `05` R1）。
4. `org_id` 在 Competitors 全部路由中**不接受客户端输入**，无法伪造。

## 9. 不确定性

- 未验证 `Role`/`RolePermission` 表在目标环境的**实际数据**是否与 0012 迁移种子一致；
  本报告以迁移脚本为准。若运维环境手工改动过角色权限，需另行核对。
- 未验证 Redis/多进程部署下 `last_used_at` 更新的并发行为（与授权判定无关）。
