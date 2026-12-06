# Stage 17 / RBAC P1 / Phase 2 — API Key Authorization Design

**审查 HEAD**：`319615241cb33f961905653af0ec831e7060aab1`
**文档性质**：只读 API Key 权限模型设计（不实施）
**源文件**：`backend/app/models/api_key.py` + `backend/app/routers/api_keys.py` + `backend/app/auth/middleware.py`

---

## 一、API Key 模型现状（已实现，来自代码）

`ApiKey` 数据库模型（`backend/app/models/api_key.py`）已经设计得比较完善：

| 字段 | 类型 | 含义 | 安全设计 |
|---|---|---|---|
| `id` | UUID | 主键 | — |
| `name` | String(120) | 展示名 | — |
| `org_id` | UUID FK → organizations | **所属组织，隔离边界** | CASCADE 删除 |
| `key_prefix` | String(16) | 明文展示前缀（如 `bage_ab12…`）| **只展示前缀，不落明文** |
| `key_hash` | String(128) | SHA-256 哈希 | 唯一索引 |
| **`scoped_brand_ids`** | JSONB | 允许访问的品牌集合 | 空数组 = 最小权限 |
| **`brand_scope_mode`** | String(20) | `restricted`（仅 scoped_brand_ids）/ `organization_all`（组织内全部）| 默认 `restricted` |
| **`permission_codes`** | JSONB | 权限码白名单 | 空数组 = 仅绑定角色的只读基线 |
| **`role_code`** | String(60) | 绑定角色 | 默认 `viewer`，**服务层强制不得为 super_admin** |
| `status` | String(20) | active / revoked | 索引 |
| `created_by` | UUID FK → users | 创建者 | SET NULL on delete |
| `expires_at` | DateTime | 过期时间 | — |
| `revoked_at` | DateTime | 撤销时间 | — |
| `last_used_at` | DateTime | 最后使用时间 | — |

### 模型已具备的安全特性

✅ **明文 Key 仅创建时返回一次**，数据库只存 SHA-256 哈希
✅ **强制 role_code ≠ super_admin**（服务层校验）
✅ **revoke / expire 生命周期管理**
✅ **scoped_brand_ids 明确品牌边界**
✅ **permission_codes 白名单**（运行时与绑定角色取交集 → 防提权）

---

## 二、API Key 鉴权链现状

```
请求携带 API Key → AuthMiddleware.decode_api_key()
  │
  ├─ 用 key_hash 查 api_keys 表
  ├─ 验证 status=active, !revoked, !expired
  │
  ├─ ★ 当前问题：如何把 ApiKey.role_code + permission_codes + scoped_brand_ids → AuthContext？
  │
  ├─ 现状：AuthContext 被注入：
  │   ├─ role_code = api_key.role_code        （静态，创建时的值）
  │   ├─ permission_codes = api_key.permission_codes   （白名单，不是 Resolver 聚合）
  │   ├─ brand_ids = api_key.scoped_brand_ids  （✅ 品牌边界已正确）
  │   ├─ api_key_id = api_key.id
  │   └─ org_id = api_key.org_id
  │
  └─ ★ 关键差异 vs JWT：
      JWT → ResolvedUser.load() → 实时查库聚合（含用户所有 membership）
      API Key → 直接用 ApiKey 表的静态字段（白名单）
```

### 这个差异是正确的（不是漏洞）

API Key 白名单设计就是为了**比 JWT 更受限**：
- API Key 权限码 = 白名单（最多不超过角色的权限）
- JWT 权限码 = Resolver 从所有 membership 聚合（含可能的越权）
- API Key 的 `brand_ids` 严格受 `scoped_brand_ids` 限制
- JWT 的 `brand_ids` 来自 ResolvedUser.accessible_brand_ids（含跨 org membership）

---

## 三、API Key + RBAC P1 修复关系

| 项 | JWT（用户）| API Key | 修复后对齐方向 |
|---|---|---|---|
| 权限来源 | ResolvedUser.load() 聚合 | ApiKey.permission_codes 白名单 | API Key **保持白名单**（更安全）|
| 品牌作用域 | ResolvedUser.accessible_brand_ids | ApiKey.scoped_brand_ids | 两者都要 per-brand 权限检查 |
| require_permission | **当前漏洞**：全局 permission_codes | **当前也有漏洞**：api_key.permission_codes 是白名单但仍全局使用 | **修复后**：两者都要按请求的 brand_id 检查 per-brand 权限 |
| require_role | **当前漏洞**：全局最高 | role_code 是静态值 | **修复后**：API Key 无 per-brand role（单一 role_code），JWT 需要 |
| 权限撤销即时 | ✅ JWT 每次查库 | ✅ revoke 后 middleware 拒绝 | 都正确 |

### API Key 特有问题

| 问题 | 说明 | 严重度 |
|---|---|---|
| **API Key 的 per-brand 权限检查缺失** | 与 JWT 相同：require_permission 用全局白名单，不按 brand_id 检查 | **P1**（同 JWT 漏洞）|
| **API Key 创建者降级后 Key 是否收缩** | 创建者 role 从 brand_manager 降到 viewer，但 Key 的 role_code=brand_manager 不变（因为 Key 是独立实体）| **P2**（业务决策）|
| **API Key 能否调用系统级接口** | api_key.manage 是系统级还是品牌级？| **P1**（业务决策）|
| **API Key 能否跨组织调用** | 模型有 org_id 隔离，middleware 校验。✅ 正确 | ✅ |
| **撤销后旧凭据是否即时失效** | middleware 查 api_keys.status + revoked_at，✅ 即时 | ✅ |

---

## 四、API Key 四种类型设计（NOT_IMPLEMENTED → 业务决策）

| 类型 | 作用域 | role_code | permission_codes | 是否需要 model 变更 |
|---|---|---|---|---|
| **Organization API Key** | org 全部品牌（brand_scope_mode=organization_all）| 可选 | 白名单 | **已支持**（现有字段）|
| **Brand API Key** | 特定品牌集合（brand_scope_mode=restricted）| 可选 | 白名单 | **已支持**（现有字段）|
| **User API Key** | 跟随某个用户的 membership | 跟随用户 role（实时）| Resolver 聚合但取交集 | **NOT_IMPLEMENTED**（需关联 user_id）|
| **System API Key** | 系统级特权，无品牌边界 | 允许 super_admin？| 系统级权限码 | **NOT_IMPLEMENTED**（需额外字段允许 system 级）|

### 当前 API Key 类型判断

| 类型 | 是否被当前模型支持 | 说明 |
|---|---|---|
| Organization API Key | **✅ 已支持** | org_id + brand_scope_mode=organization_all |
| Brand API Key | **✅ 已支持** | org_id + brand_scope_mode=restricted + scoped_brand_ids |
| User API Key | **❌ NOT_IMPLEMENTED** | ApiKey 无 user_id FK（只有 created_by），无法跟随用户 membership |
| System API Key | **❌ NOT_IMPLEMENTED** | role_code 服务层强制 ≠ super_admin；permission_codes 无系统级分类 |

---

## 五、RBAC P1 修复后 API Key 的正确行为

### require_permission 对 API Key 的处理（修复后）

```
API Key 请求 → require_permission(*codes)
  │
  ├─ brand_id = extract_brand_id_from_request(request)
  │
  ├─ if brand_id:
  │     ├─ 校验 brand_id in ctx.brand_ids          ← ApiKey.scoped_brand_ids 限制
  │     ├─ role = ctx.role_code                    ← API Key 的静态 role_code
  │     ├─ perms = _get_role_permission_codes(role) ∩ ctx.permission_codes   ← 白名单与角色权限取交集
  │     ├─ ★ 只有交集中的 perms 才是 API Key 在这个品牌的有效权限码
  │     └─ 检查 codes 是否在交集中
  │
  ├─ elif brand_scope_mode == "organization_all" 且无 brand_id:
  │     ★ 业务决策：是否允许无品牌上下文的 organization_all Key？
  │     A) 拒绝（fail-closed）— 最安全
  │     B) 允许（但仅限组织级权限码，不能操作具体品牌数据）
  │
  └─ else:
        拒绝（无 brand_id + 无 organization_all → fail-closed）
```

### API Key 权限码交集设计（防提权）

```
API Key 创建者 role = brand_manager (权限码: {content.edit, content.view, brand.edit})
  ├─ 创建 API Key 指定：role_code=viewer, permission_codes=[content.edit]
  │   └─ 交集：viewer_perms = {content.view} ∩ [content.edit] = {} → 空！
  │   └─ 这意味着创建者无法用 viewer role 获得 content.edit 权限
  │
  └─ 创建 API Key 指定：role_code=brand_manager, permission_codes=[content.edit, brand.edit]
      └─ 交集：brand_manager_perms ∩ 白名单 = {content.edit, brand.edit}
      └─ ✅ 正确：不超过创建者自身权限
```

---

## 六、API Key 业务决策清单

| # | 问题 | 选项 | 状态 |
|---|---|---|---|
| **AK-D1** | api_key.manage 是系统级还是品牌级权限？ | A) SYSTEM（super_admin 独占）B) ORGANIZATION（org_admin 管理组织内 API Key）C) BRAND（brand_manager 管理品牌 API Key）| **UNKNOWN** |
| **AK-D2** | API Key 创建者降级后，API Key 权限是否自动收缩？ | A) 是（跟随创建者 role 实时变）B) 否（Key 是独立实体，创建者只管理生命周期）| **UNKNOWN** |
| **AK-D3** | 是否需要 System API Key（super_admin 特权）？ | A) 需要（支持 CI/CD 自动化）B) 不需要（只用 User JWT）| **UNKNOWN** |
| **AK-D4** | API Key 是否允许跨组织调用？ | A) 不允许（org_id 隔离边界，✅ 模型已保证）B) 允许（特殊场景）| **建议 A**（模型已实现）|
| **AK-D5** | 无 brand_id 的 organization_all API Key 请求如何处理？ | A) 拒绝（fail-closed）B) 仅允许组织级操作 C) 允许（按 Key 绑定的 role 执行）| **UNKNOWN** |
| **AK-D6** | 是否需要 User API Key（跟随用户 membership 实时变化）？ | A) 需要（个人 token）B) 不需要（只用 Organization / Brand Key）| **UNKNOWN** |

---

## 七、修复后 JWT vs API Key 权限模型对比

| 维度 | JWT (User) | API Key |
|---|---|---|
| 权限来源 | ResolvedUser.load() 实时聚合 | ApiKey.permission_codes 白名单 ∩ 角色权限 |
| 品牌作用域 | ResolvedUser.brand_ids（所有 membership）| ApiKey.scoped_brand_ids（严格白名单）|
| 角色来源 | ResolvedUser.primary_role() 全局最高 | ApiKey.role_code（静态）|
| per-brand 隔离 | **RBAC P1 修复后实现** | **RBAC P1 修复后实现**（同 JWT）|
| 撤销即时生效 | ✅ 每次查库 | ✅ revoke 后 middleware 拒绝 |
| 权限撤销方式 | 撤销 membership / 降级角色（DB 更新）| revoke_at 设时间 + 可选 expires_at |
| 能否调用系统级接口 | 需 super_admin | 需 ApiKey.role_code=super_admin（服务层禁止）|

---

**文档状态**：DESIGN_REVIEW_COMPLETE + BUSINESS_DECISION_REQUIRED（6 项 API Key 业务决策）
**模型现状**：大部分安全设计已完善（scoped_brand_ids / permission_codes 白名单 / org_id 隔离 / 哈希存储）
**与 RBAC P1 关系**：API Key 需要与 JWT 同步修复 require_permission 的 per-brand 检查
