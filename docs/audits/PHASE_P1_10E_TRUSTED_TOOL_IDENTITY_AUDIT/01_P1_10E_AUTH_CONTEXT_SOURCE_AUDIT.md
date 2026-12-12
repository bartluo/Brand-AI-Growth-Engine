# P1-10E 01：AuthContext 来源、构造与可信性审计

- 阶段：PHASE P1-10E
- 基线 HEAD：`5e4d80902cf3b99c907240c8312f6f1984705351`
- 审计性质：只读源码审计；本文件为新增审计报告，不修改任何业务代码。
- 分类口径：
  - **已证实问题**：源码中存在直接证据，且该证据构成安全边界缺口或错误实现。
  - **潜在风险**：源码显示存在可被利用的路径，但需要特定运行时条件或脏数据才能形成实际越权。
  - **设计缺陷**：当前架构缺失必要机制，不等同于已经发生数据泄露。
  - **当前仓库无法确认**：静态源码或仓库内材料不足，标记为 `UNKNOWN`。

## 1. 结论摘要

1. 生产 HTTP 请求链中的 JWT 与数据库 API Key 上下文**有可追溯的可信来源**：JWT 验签后只取 `sub` 作为主体，用户、组织、品牌、权限均由数据库解析器或数据库 Key 记录重建；数据库 API Key 的品牌和权限来自 `api_keys`、`brands`、`roles` 等数据库记录。
2. `AuthContext` 是普通可变 `dataclass`，本身不是不可伪造凭证；其可信性完全取决于构造它的认证链。当前生产代码中只有 `AuthMiddleware.dispatch` 会写 `request.state.auth`。
3. 静态环境变量 API Key 是**配置型认证**，不是数据库授权记录：默认无 `user_id/api_key_id/org_id/brand_ids/permission_codes`；`ENV_API_KEY_FULL_ACCESS=true` 时由环境变量开关授予全品牌，但 `permission_codes` 仍为空，且生产配置校验禁止开启。
4. `anonymous` 是 fail-closed 的默认无权限身份，但 `rbac_strict=false` 时多个守卫会放行匿名请求。生产配置要求 `rbac_strict=true`，但运行时是否始终满足该配置属于部署层事实，当前仓库无法确认。
5. `AuthContext` 在工具层完全缺失：`backend/app/growth/tools.py` 的 17 个工具函数均不接收 `AuthContext`，工具内部未调用 `can_access_brand()`，也未检查 `permission_codes`。
6. 独立测试脚本 `backend/scripts/p0a1_v1_asgi.py` 允许请求头直接覆盖 `AuthContext` 字段，但该脚本不在生产 `create_app()` 路径中；它是测试夹具风险，不是已证实的生产入口。

## 2. AuthContext 定义与语义

证据：`backend/app/auth/context.py:18-65`

| 字段/方法 | 行号 | 含义 | 安全语义 |
|---|---:|---|---|
| `auth_type` | 20 | `"jwt"` / `"api_key"` / `"anonymous"` | 仅标识认证类型，不能单独证明授权 |
| `user_id` | 21 | JWT 用户主体 | 仅 JWT 链有值；来自验签后的 `sub` 与数据库用户 |
| `api_key_id` | 22 | 数据库 API Key 记录 ID | 仅 DB API Key 有值；静态 env Key 为 `None` |
| `org_id` | 23 | 单组织上下文 | JWT 来自 `user_org_members`；多组织用户取首个，选择规则 UNKNOWN |
| `role_code` | 24 | 角色码 | JWT 来自 DB 主角色；DB Key 来自 `api_keys.role_code` |
| `brand_ids` | 25 | 授权品牌集合 | JWT/DB Key 来自 DB 授权；静态全量模式来自配置开关 |
| `permission_codes` | 26 | 权限码集合 | JWT 来自 `RolePermission`；DB Key 为 Key 白名单与角色权限交集 |
| `is_super_admin` | 27 | 平台超管标志 | 仅 DB `users.is_super_admin`；API Key 硬编码 False |
| `is_static_env_key` | 29 | 静态 env Key 标记 | 用于区分配置型 Key |
| `is_authenticated` | 31-33 | `auth_type in ("jwt", "api_key")` | 静态 Key 也被视为已认证，但不等于有资源授权 |
| `can_access_brand()` | 35-45 | 匿名拒绝；超管放行；其余查 `brand_ids` | 工具层从未调用 |
| `has_permission()` | 47-50 | 超管放行；否则查 `permission_codes` | 工具层从未调用 |
| `has_any_permission()` | 52-55 | 超管放行；否则任一命中 | HTTP 依赖层调用 |
| `to_audit_dict()` | 57-65 | 审计输出 `auth_type/user_id/org_id/api_key_id/role_code` | 不包含 `brand_ids/permission_codes/授权来源` |

`AuthContext` 未声明 `frozen=True`，字段可被持有对象的代码改写。生产代码中未发现认证后改写字段的路径；测试脚本中存在直接覆盖，见第 8 节。

## 3. AuthContext 来源追踪表

| 身份类型 | 可信来源 | user_id | api_key_id | org_id | brand_ids | permission_codes |
|---|---|---|---|---|---|---|
| anonymous | 请求无有效凭证、JWT 验签失败、API Key 无效/撤销/过期后的默认构造；`middleware.py:102,128,135`、`dependencies.py:26` | `None` | `None` | `None` | `set()` | `set()` |
| JWT 用户 | `Authorization: Bearer` → `decode_token()` → `ResolvedUser.load()`；`middleware.py:76-93`、`jwt.py:54-69`、`resolver.py:64-146` | 验签 `payload["sub"]` → `ResolvedUser.user_id`，并查 DB active 用户 | `None` | `next(iter(resolved.org_roles), None)`，来自 `user_org_members`；多组织选择规则 UNKNOWN | `resolved.accessible_brand_ids`，来自 DB 超管全品牌 / 组织 / 团队 / 直接品牌授权 | `resolved.permission_codes`，来自 DB `RolePermission` |
| DB API Key | `X-API-Key` 或 `api_key` query 参数 → `authenticate_db_key()`；`middleware.py:130-136`、`api_key_service.py:140-162` | `None` | `record.id`，DB `api_keys` 主键 | `record.org_id` | `organization_all` 时查 `brands.org_id == record.org_id`；`restricted` 时取 `record.scoped_brand_ids` | `set(record.permission_codes) & RBAC_PERMISSIONS[record.role_code]` |
| 静态 env Key（默认收敛） | `API_KEYS` 环境变量 + `hmac.compare_digest`；`api_key_service.py:165-191`、`config.py:64-79` | `None` | `None` | `None` | `set()` | `set()` |
| 静态 env Key（全量开关） | 同上 + `ENV_API_KEY_FULL_ACCESS=true`；`api_key_service.py:180-189` | `None` | `None` | `None` | 全部 `Brand.id` | 显式 `set()`；配置型全品牌，不是 DB 授权记录 |
| 测试脚本 FakeAuth | `backend/scripts/p0a1_v1_asgi.py:15-43`，请求头 `X-Test-Auth` 直接覆盖字段 | 请求头可控 | 请求头可控 | 请求头可控 | 请求头可控 | 请求头可控 |

说明：静态 env Key 的凭据本身来自服务端配置，不来自客户端；但“全品牌授权”来自环境变量开关而不是数据库授权记录，因此本审计不把它归类为数据库可信授权。

## 4. 全部构造点清单

全仓检索 `AuthContext(` 得到以下生产构造点：

| 文件 | 行号 | 函数 | 说明 |
|---|---:|---|---|
| `backend/app/auth/middleware.py` | 84 | `_build_jwt_context` | JWT 验签后由 DB Resolver 重建；可信 |
| `backend/app/auth/middleware.py` | 102 | `AuthMiddleware.dispatch` | 每请求默认 anonymous；fail-closed |
| `backend/app/auth/middleware.py` | 135 | `AuthMiddleware.dispatch` | API Key 无效时回退 anonymous；fail-closed |
| `backend/app/auth/middleware.py` | 177 | `BrandAccessMiddleware.dispatch` | `getattr` 默认值；仅审计/防护读取 |
| `backend/app/auth/dependencies.py` | 26 | `get_auth_context` | 请求 state 缺失时 anonymous |
| `backend/app/auth/api_key_service.py` | 127 | `_build_context_from_record` | DB API Key 记录；可信 |
| `backend/app/auth/api_key_service.py` | 184 | `authenticate_static_env_key` | 静态 Key 全量模式；配置型授权 |
| `backend/app/auth/api_key_service.py` | 191 | `authenticate_static_env_key` | 静态 Key 默认收敛；无品牌无权限 |
| `backend/app/core/audit.py` | 60 | `AuditMiddleware.dispatch` | `getattr` 默认值；仅审计读取 |

非生产构造点包括：

- `backend/scripts/p0a1_v1_asgi.py:26,32-36`：请求头伪造身份（仅该脚本运行时）。
- `backend/scripts/p0a1_v2_integration.py:39,76,96,157`：测试夹具。
- `backend/tests/test_stage16_1_auth_unification.py:31,35`、`backend/tests/test_p0_security_closure.py:395`：测试夹具。

## 5. JWT 链的可信性边界

证据链：

1. `backend/app/auth/middleware.py:108-116`：仅当 `Authorization` 以 `Bearer ` 开头才解析 JWT；Bearer 优先于 API Key。
2. `backend/app/auth/jwt.py:54-69`：`jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])`，并检查 `type == expected_type`。
3. `backend/app/auth/middleware.py:76-93`：`_build_jwt_context` 只读取 `payload["sub"]`，不采信 JWT 中的 `role_code/brand_ids/org_id/is_super_admin` claim。
4. `backend/app/auth/resolver.py:69-73`：数据库加载用户，非 active 用户不会产生有效授权。
5. `backend/app/auth/resolver.py:75-84`：仅 `users.is_super_admin=true` 才取全部品牌与权限。
6. `backend/app/auth/resolver.py:86-131`：组织角色、团队、直接品牌权限均来自数据库关系。
7. `backend/app/auth/resolver.py:133-144`：权限码来自 `RolePermission`。

结论：JWT 身份主体来自验签凭证，授权字段来自数据库；**已证实为可信来源**。

UNKNOWN：`middleware.py:81` 的 `next(iter(resolved.org_roles), None)` 没有显式排序。多组织用户的单一 `ctx.org_id` 选择规则在当前源码层面无法确认；该字段来自 DB，但选择哪一个组织属于 `UNKNOWN`。

## 6. 数据库 API Key 链的可信性边界

证据链：

1. `backend/app/auth/middleware.py:130-136`：从 `X-API-Key` 或 query `api_key` 提取，要求可解析为 UUID，然后调用 `authenticate_db_key`。
2. `backend/app/auth/api_key_service.py:140-162`：按 hash 查记录，拒绝不存在、`status != "active"`、`revoked_at` 非空、已过期记录。
3. `backend/app/auth/api_key_service.py:107-137`：
   - `organization_all`：品牌来自 `brands.org_id == record.org_id`。
   - `restricted`：品牌来自 `record.scoped_brand_ids`。
   - 权限码为 Key 白名单与角色权限交集。
   - `api_key_id=record.id`、`org_id=record.org_id`、`is_super_admin=False`。
4. `backend/app/auth/api_key_service.py:68-69`：创建 Key 时拒绝 `super_admin` 角色。
5. `backend/app/routers/api_keys.py:212-213`：路由层也拒绝 `super_admin` 角色委托。

结论：数据库 API Key 的 `api_key_id/org_id/brand_ids/permission_codes` 均有数据库记录支撑；**已证实为可信来源**。

## 7. 静态环境变量 API Key 与 anonymous

### 7.1 静态 env Key

配置：`backend/app/core/config.py:64-79`，`API_KEYS` 为逗号分隔静态 Key，`ENV_API_KEY_FULL_ACCESS` 控制全品牌开关，`REQUIRE_API_KEY` 仅在配置层要求生产开启。

认证：`backend/app/auth/api_key_service.py:165-191`

- 使用 `hmac.compare_digest` 进行常量时间比较。
- 默认模式只返回 `AuthContext(auth_type="api_key", is_static_env_key=True)`，无品牌无权限。
- 全量模式返回全部 `Brand.id`，但 `permission_codes=set()`。
- 没有 `api_key_id`，没有 DB 记录，无法在 Worker 执行期复核 Key 状态。实际入队时 `_resolve_source` 会拒绝静态 Key：`backend/app/worker/queue.py:63-68`。

分类：**设计缺陷**。凭据是可信服务端配置，但授权语义不是数据库授权记录；全量模式是配置型跨品牌放行，不能作为细粒度授权证据。`backend/app/core/config.py:130-131` 禁止生产环境开启该开关，因此当前生产是否被误开启属于部署层 `UNKNOWN`。

### 7.2 anonymous

- 每个请求先默认 anonymous：`middleware.py:102`。
- JWT 验签失败保持 anonymous：`middleware.py:128-129`。
- 无效/撤销/过期 API Key 回退 anonymous：`middleware.py:133-136`。
- 依赖层无 state 也返回 anonymous：`dependencies.py:22-27`。
- `AuthContext.can_access_brand()` 首先拒绝匿名：`context.py:35-38`。
- 但 `require_permission()` 在非严格模式下放行匿名：`dependencies.py:136-139`；`BrandAccessMiddleware` 在非严格模式下也放行：`middleware.py:188-193`。
- 配置层要求生产 `rbac_strict=true`：`config.py:128-129`。

分类：anonymous 默认本身是 fail-closed；非严格模式放行是**潜在风险**，是否在生产生效为部署层 `UNKNOWN`。

## 8. 不可信构造与字段覆盖路径

### 8.1 已证实：测试脚本可伪造身份

`backend/scripts/p0a1_v1_asgi.py:15-43`：

- 从 `X-Test-Auth` 读取字段。
- 直接覆盖 `ctx.auth_type/user_id/api_key_id/org_id/brand_ids/is_super_admin/permission_codes`。
- 替换 `AuthMiddleware` 后调用 `create_app()`。

该脚本只在显式运行时生效，生产 `create_app()` 路径未引用它。分类：**已证实问题（测试脚本）**，不能描述为生产数据泄露。

### 8.2 已证实：可变 AuthContext

`context.py:18` 未使用 `frozen=True`；字段可写。生产代码中未发现认证后字段覆盖路径；风险只在未来代码或测试夹具误用时出现。分类：**潜在风险 / 设计缺陷**。

### 8.3 未发现的生产覆盖路径

- JWT claim 覆盖 `role_code/brand_ids/org_id/is_super_admin`：`NOT_FOUND`。
- 请求体/查询参数覆盖 `AuthContext` 字段：`NOT_FOUND`。
- 除 `middleware.py:141` 外的生产 `request.state.auth` 赋值：`NOT_FOUND`。
- 生产 API Key 获得 `is_super_admin=true`：`NOT_FOUND`。

## 9. request.state.auth 赋值与读取

生产赋值仅一处：

- `backend/app/auth/middleware.py:141`：`request.state.auth = ctx`

生产读取：

| 文件 | 行号 | 用途 |
|---|---:|---|
| `backend/app/auth/middleware.py` | 177 | `BrandAccessMiddleware` 品牌隔离 |
| `backend/app/auth/dependencies.py` | 24 | `get_auth_context` 供所有依赖注入 |
| `backend/app/core/audit.py` | 60-75 | HTTP 审计日志读取 `ctx.user_id` |

中间件顺序：`backend/app/main.py:67-95` 注释明确请求方向为 `CorsErrorHeaders → Auth → BrandAccess → Audit → RateLimit → CORS → SecurityHeaders → route`。因此生产 HTTP 路由能拿到中间件注入的上下文；但 Worker 与工具层不在该请求栈中。

## 10. super_admin 边界

- 唯一权威来源是 DB `users.is_super_admin`：`resolver.py:73`。
- JWT 虽签发 `is_super_admin` claim，但 `_build_jwt_context` 不读取它。
- DB API Key 硬编码 `is_super_admin=False`：`api_key_service.py:135`。
- 租户角色字符串 `super_admin` 被过滤：`resolver.py:39-44,185-195`。
- `can_access_brand()` 中匿名优先拒绝，然后超管放行：`context.py:35-40`。
- `has_permission()` / `has_any_permission()` 中超管直接通过：`context.py:47-55`。
- 创建超管用户需要 `require_role("super_admin")`：`routers/rbac.py:415-436`。

结论：生产路径中未发现通过 payload 或 JWT claim 伪造超管的路径。工具层若未来接收 `AuthContext`，必须保留“匿名先拒绝、再判超管”的顺序。

## 11. 三类身份行为差异

| 项目 | anonymous | JWT 用户 | DB API Key | 静态 env Key |
|---|---|---|---|---|
| `is_authenticated` | False | True | True | True |
| 主体 | 无 | `user_id` | `api_key_id` | 无 DB 主体 |
| 品牌来源 | 空 | DB 授权关系 | DB Key scope | 默认空 / 配置全品牌 |
| 权限来源 | 空 | DB RolePermission | Key 白名单 ∩ 角色权限 | 空 |
| 超管 | False | DB `users.is_super_admin` | False | False |
| 非严格模式 | 可能被守卫放行 | 正常校验 | 正常校验 | 正常校验 |
| Worker 入队 | `_verify_brand_access` 拒绝 | source=user | source=api_key，需 DB Key ID | `_resolve_source` 拒绝 |
| 工具层可见性 | 不可见 | 不可见 | 不可见 | 不可见 |

## 12. 分类汇总

| 分类 | 结论 |
|---|---|
| 已证实问题 | 测试脚本 `p0a1_v1_asgi.py` 可从请求头覆盖身份字段；工具层 17/17 不接收 `AuthContext`；静态 env Key 全量模式是配置型全品牌授权 |
| 潜在风险 | `AuthContext` 可变；非严格模式匿名放行；多组织用户 `org_id` 选择规则 UNKNOWN |
| 设计缺陷 | AuthContext 可信性依赖调用链而非类型本身；没有工具执行上下文；静态 Key 不能作为可审计任务身份 |
| 当前仓库无法确认 | 生产部署的 `rbac_strict`、`ENV_API_KEY_FULL_ACCESS`、`REQUIRE_API_KEY` 实际值；是否存在仓库外调度器或内部直接调用者 |

本结论与 `02_P1_10E_TOOL_CALL_CHAIN_AUDIT.md`、`04_P1_10E_WORKER_AND_API_KEY_IDENTITY_AUDIT.md` 保持一致：HTTP 层有可信 AuthContext，工具层没有；Worker 有身份标识与部分复核，但没有传入工具的 AuthContext。
