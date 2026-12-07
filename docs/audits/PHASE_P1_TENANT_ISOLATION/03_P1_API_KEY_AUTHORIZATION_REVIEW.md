# P1 API Key 授权链路专项审查

**任务编号：** PHASE-P1-TENANT-ISOLATION-001
**修复提交：** `9233f6bc1d0422e765c62e6baa50988ccafea4e5`
**审查范围：** API Key 创建、授权范围、认证、撤销四条链路
**相关文件：**
- `backend/app/routers/api_keys.py`
- `backend/app/auth/api_key_service.py`
- `backend/app/auth/context.py`
- `backend/app/auth/resolver.py`
- `backend/app/auth/middleware.py`
- `backend/alembic/versions/0012_api_key_scoping_audit_context.py`

---

## 1. API Key 数据模型与授权模式

`api_keys` 表关键字段（迁移 0012）：

| 字段 | 含义 | 安全作用 |
|---|---|---|
| `org_id` | Key 所属组织 | 组织级作用域 |
| `scoped_brand_ids` | 显式品牌列表 | restricted 模式品牌白名单 |
| `brand_scope_mode` | `restricted` / `organization_all` | 授权展开方式 |
| `permission_codes` | 权限白名单 | 与绑定角色权限取交集，防提权 |
| `role_code` | 绑定角色 | 决定权限上限；禁止 `super_admin` |
| `status` / `revoked_at` / `expires_at` | 生命周期 | 认证时强制校验 |

两种模式的解析规则（`backend/app/auth/api_key_service.py:107-137`）：

- `restricted`：`brand_ids = scoped_brand_ids`；空列表 = **无任何品牌**（最小权限，拒绝所有品牌访问）。
- `organization_all`：`brand_ids = 组织内全部品牌`（显式组织级授权）。
- 权限：`permission_codes ∩ 角色权限`；白名单为空时取角色基线权限。
- `ApiKey` 永远 `is_super_admin=False`，创建时 `role_code == "super_admin"` 直接拒绝（服务层 L68–L69、路由层 L153–L154）。

---

## 2. 创建链路（P1-03 修复后）

```
POST /api/v1/api-keys
  └─ require_permission("api_key.manage")            # 身份 + 权限码
  └─ create_key()
       ├─ role_code == super_admin ? → 400
       └─ _authorize_key_creation(ctx, body, db)     # 请求者授权范围（新增）
            ├─ 未认证 → 401
            ├─ super_admin → 放行
            ├─ API Key 请求者：org_id 必须相同；禁止 organization_all；
            │                  scoped_brand_ids ⊆ 自身品牌作用域
            └─ JWT 请求者：
                 ├─ user_org_members 中目标组织 role ≥ org_admin → 可代表组织
                 ├─ 否则：目标组织内必须存在请求者可管理品牌
                 ├─ organization_all 仅限 org_admin
                 └─ restricted：每个品牌必须通过 ctx.can_access_brand()
       ├─ 角色 / 权限码存在性校验
       └─ create_api_key()                           # 服务层只做配置合法性
            ├─ role_code != super_admin
            ├─ scoped_brand_ids 全部属于 body.org_id
            ├─ organization_all 不得同时带品牌列表
            └─ 写库（哈希存储，明文仅返回一次）
```

### 2.1 修复前问题

| 问题 | 证据（修复前） | 影响 |
|---|---|---|
| restricted 无请求者校验 | `backend/app/routers/api_keys.py` 原 L91–L97 仅处理 organization_all | 任意 org 的 Key 可为其他组织/品牌创建 |
| organization_all 依赖 `ctx.org_id` + `role_code` 字符串 | 原 L92–L97 | 多组织用户被单一 `ctx.org_id` 误判；角色字符串不是真实关系 |
| 服务层以请求体 org_id 证明归属 | `backend/app/auth/api_key_service.py:76-84` | 只能证明“品牌属于该 org”，不能证明“请求者有权代表该 org” |

复现证据见 `02_P1_ATTACK_AND_REGRESSION_TEST_REPORT.md`：org_admin 跨组织创建 `201`、brand_manager 越权品牌/组织创建 `201`、伪造 org_id 创建 `201`。

### 2.2 修复后边界

- **组织边界**：非 super_admin 的目标组织必须有请求者的真实授权关系（org_admin 成员关系，或该组织内存在其可管理品牌）。
- **品牌边界**：restricted 的每个 `scoped_brand_ids` 必须命中 `ctx.can_access_brand()`；仅“品牌属于目标组织”不再等同于“请求者有权授权”。
- **全量模式**：`organization_all` 仅真实 `super_admin` 或在目标组织具有 `user_org_members.role_code=org_admin` 的 JWT 用户；brand_manager 与 API Key 请求者一律拒绝。
- **空品牌列表**：保持原最小权限语义（Key 创建成功但无任何品牌访问权），未隐式扩大。
- **super_admin 字符串**：所有判定只使用 `AuthContext.is_super_admin`（来源 `users.is_super_admin`），不使用 `role_code` 字符串。

---

## 3. 认证链路

`AuthMiddleware`（`backend/app/auth/middleware.py:96-150`）优先解析 Bearer JWT，其次 `X-API-Key`：

```
X-API-Key → authenticate_db_key(plaintext)          # 先查数据库型 Key
          → authenticate_static_env_key(plaintext)  # 再回退静态 .env Key
          → 失败则 auth_type="anonymous"
```

`authenticate_db_key()`（`backend/app/auth/api_key_service.py:140-162`）：

1. SHA-256 哈希后按 `key_hash` 精确查找；
2. `status == "active"` 且 `revoked_at is None`；
3. `expires_at` 未过期（统一 UTC 比较）；
4. 解析品牌集合与权限交集；
5. 更新 `last_used_at`。

静态 `.env` Key（`backend/app/auth/api_key_service.py:165-191`）：

- 默认收敛：认证成立但 `brand_ids` 与 `permission_codes` 均为空，品牌资源访问一律 403；
- 仅显式开启 `ENV_API_KEY_FULL_ACCESS=true` 时恢复旧行为，生产启动校验禁止开启（`backend/app/core/config.py:130-131`）。

审查结论：

- API Key 未被当作匿名身份：`AuthContext.auth_type="api_key"`，`is_authenticated=True`，品牌判定仍走 `can_access_brand()`。
- 认证失败统一回退匿名上下文，不会保留半成品身份。
- 明文 Key 只在创建响应出现一次，数据库仅存哈希与前缀（既有测试覆盖）。

---

## 4. 使用链路（品牌隔离）

- 路径品牌（`/api/v1/brands/{id}`）由 `BrandAccessMiddleware` 校验（`backend/app/auth/middleware.py:153-207`）；
- query / JSON body 的 `brand_id` 同样由中间件提取；
- 不在中间件提取范围的资源路由由端点级守卫负责：
  - `require_resource_brand`（path 资源 ID）；
  - 新增 `assert_brand_access`（P1-01 路径品牌、P1-02 task 真实品牌）；
  - 既有 `_assert_brand_access`（commercial）、`_check_brand`（knowledge）、competitors 端点内校验。
- 所有路径最终都落到 `AuthContext.can_access_brand()`，同一品牌在不同接口得到一致判定。

---

## 5. 撤销链路

`POST /api/v1/api-keys/{key_id}/revoke`：

1. `require_permission("api_key.manage")`；
2. 读取 Key；不存在 → 404；
3. `_resolve_requester_org(ctx, record.org_id)`：super_admin 放行，其余要求 `ctx.org_id == record.org_id`；
4. `revoke_api_key()` 置 `status="revoked"`、`revoked_at=now`；
5. 下一次认证立即失败（专项用例验证 `authenticate_db_key(plaintext) is None`）。

剩余观察（未在本阶段修改）：

- `_resolve_requester_org` / `list_keys` 仍使用单一 `ctx.org_id`（Resolver 取首个组织）。对多组织用户表现为**fail-closed**：可能看不到或无法撤销非首个组织的 Key；不会产生越权放行。
- 建议后续阶段统一改为“逐组织真实成员关系”查询（与本次创建校验一致），属于可用性/一致性改进，不是当前 P1 越权漏洞。

---

## 6. 专项审查结论

| 审查项 | 结论 |
|---|---|
| API Key 获得 super_admin | 不可能（服务层 + 路由层双重 400） |
| API Key 权限提权 | 白名单 ∩ 角色权限，交集不扩大 |
| restricted 空列表 | 拒绝所有品牌，保持最小权限 |
| organization_all | 仅 super_admin / 目标组织 org_admin；brand_manager 与 API Key 请求者拒绝 |
| 伪造 org_id | 路由层按真实成员关系拒绝（403） |
| 混入其他组织品牌 | 路由层 `ctx.can_access_brand` + 服务层品牌∈org 双重拒绝 |
| API Key 被匿名化 | 否，统一 AuthContext 标识为 `api_key` |
| 撤销即时生效 | 是（哈希查询 + 状态/时间校验） |
| 正常创建/使用/撤销 | 回归用例通过，无行为倒退 |
