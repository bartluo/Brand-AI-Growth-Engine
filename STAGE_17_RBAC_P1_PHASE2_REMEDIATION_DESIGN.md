# Stage 17 / RBAC P1 / Phase 2 — Remediation Design

**文档提交 HEAD**：`5dbe791872a40df06ad5bf112cfea7cae12a219c`
**源码调查基线**：`319615241cb33f961905653af0ec831e7060aab1`
**文档性质**：只读修复方案设计（不实施任何代码修改）
**前置**：STAGE_17_RBAC_CROSS_BRAND_ISOLATION_AUDIT.md（5 个 P1 漏洞 CODE_PATH_CONFIRMED）

---

## 一、修复总目标

| # | 目标 | 对应漏洞 |
|---|---|---|
| GOAL-1 | 品牌级权限码按 brand_id 隔离，不再全品牌并集 | KP-1（resolver.py L120~131）|
| GOAL-2 | require_permission 能够感知当前请求的 brand_id，并按品牌检查权限 | KP-2（dependencies.py L112~135）|
| GOAL-3 | AuthContext 携带 per-brand 权限映射 | KP-3（context.py L18~29）|
| GOAL-4 | require_role 能够感知 brand_id，不再全局最高角色 | KP-4（dependencies.py L89~109）|
| GOAL-5 | api_key.manage 权限有明确作用域和品牌隔离 | KP-5（api_keys.py）|
| GOAL-6 | **fail-closed** — 请求无法解析品牌上下文时，对品牌级权限一律拒绝 | 新增原则 |

---

## 二、方案一：AuthContext 扩展品牌权限映射

### 数据流

```
HTTP Request → AuthMiddleware → Resolver
  │
  ├─ Resolver.load() 修改为：
  │   ├─ roles[brand_id] = {brand_manager, ...}        （已有）
  │   ├─ org_roles[org_id] = {org_admin, ...}          （已有）
  │   ├─ brand_roles[brand_id] = highest_role           （已有）
  │   ├─ permissions_by_brand[brand_id] = {content.edit, ...}   ★ 新增
  │   ├─ org_permissions[org_id] = {org.view, ...}     ★ 新增
  │   └─ system_permissions = {audit_log.view, ...}    ★ 新增（super_admin 独占）
  │
  ├─ AuthContext 扩展：
  │   ├─ brand_ids=...                （保留）
  │   ├─ permission_codes=...         （保留，兼容无品牌上下文路由）
  │   ├─ permissions_by_brand=dict    ★ 新增
  │   ├─ roles_by_brand=dict          ★ 新增
  │   ├─ system_permissions=set       ★ 新增
  │   └─ org_permissions=dict         ★ 新增
  │
  └─ require_permission(*codes):
      ├─ brand_id = extract_brand_id(request)
      ├─ if brand_id and brand_id in ctx.permissions_by_brand:
      │     check codes against ctx.permissions_by_brand[brand_id]
      ├─ elif brand_id:
      │     raise 403 (fail-closed)    ★ 无品牌上下文时拒绝品牌级权限
      ├─ else:
      │     check against ctx.system_permissions (for system routes)
      └─   check against ctx.permission_codes (fallback for org routes)
```

### 优点
- 信息完整，权限边界清晰
- 所有 per-brand 数据一次 load() 解析，无额外 DB 查询
- 支持前端按品牌展示不同功能菜单
- JWT 和 API Key 都能复用（Resolver 查库是同源）

### 缺点
- AuthContext 结构扩展 → 所有使用 ctx 的代码都需要理解新字段
- require_permission / require_role 行为变更 → 现有测试需更新
- 品牌级/系统级/组织级的权限码分类必须业务决策（见 BUSINESS_DECISION_REGISTER）

### 向后兼容
- **保留** `permission_codes` 字段（用于无品牌上下文路由）
- **保留** `role_code` 字段（但语义变更为"全局最高角色，仅系统级使用"）
- **新增** per-brand 字段，旧代码如果不用新字段则行为不变（但新路由必须用）

### DB Migration？
**不需要。** 所有数据来源不变（RolePermission, UserBrandPermission, TeamMember, UserOrgMember）。只是 Resolver.load() 的聚合逻辑从"并集"改为"按 brand 分组"。

---

## 三、方案二：require_permission 实时查询目标品牌角色

### 数据流

```
HTTP Request → AuthMiddleware（同现状）
  │
  ├─ Resolver.load() 保持现有逻辑（per-brand 数据已有）
  │
  ├─ AuthContext 保持现有结构（无扩展）
  │
  └─ require_permission(*codes) 修改为：
      ├─ brand_id = _extract_brand_id_from_request(request)  ★ 内部解析
      │              (path params → query params → body json)
      ├─ ctx = get_auth_context(request)
      ├─ resolved = ResolvedUser(ctx.user_id)
      ├─ resolved.load()            ★ 每次请求查库（或缓存）
      ├─ if brand_id:
      │     role = resolved.brand_roles.get(brand_id)
      │     if not role: raise 403 (fail-closed)
      │     perms = _get_role_permission_codes(role)
      │     if not any(c in perms for c in codes): raise 403
      ├─ else:
      │     ★ FAIL-CLOSED：品牌级权限需要 brand_id
      │     ★ 系统级权限用 has_permission (ctx.permission_codes 只含 system)
      └─ pass
```

### 优点
- **路由签名零变更**（require_permission 内部自己解析 brand_id）
- 修复点**集中**（dependencies.py + resolver.py 两处）
- **Fail-closed 默认安全**（无 brand_id → 品牌级权限一律拒绝）
- 权限撤销**即时生效**（每次查库）
- 性能开销可通过 ResolvedUser 缓存缓解

### 缺点
- 每个 require_permission 触发**额外 DB 查询**（Resolver.load() 再执行一遍）
- brand_id 提取逻辑必须覆盖所有路径/query/body 格式 → 需穷举所有路由
- resource_guard 的资源品牌归属检查仍需独立处理
- 多品牌操作（一个请求操作多个 brand）需要特殊处理

### DB Migration？
**不需要。** 同方案一。

### 性能分析
- 当前 Resolver.load() 涉及 4 类 membership 查询 + 权限码查询 → 约 5~6 次 SQL
- 方案二每个 require_permission 再加一次 load() → 总计 ~10~12 次 SQL
- 缓解：ResolvedUser 实例可在 request.state 中缓存一次，后续复用
- 典型请求只走一次 require_permission + 一次 require_resource_brand → **实际额外开销可忽略**

---

## 四、方案三：系统级 / 组织级 / 品牌级权限分层

### 数据流

```
核心思想：权限码在 Resolver 层就按三层分组，下游根据请求上下文取对应层。

Resolver.load():
├─ system_permissions = {audit_log.view, platform.security}
│     来源：super_admin 角色的权限码
│
├─ org_permissions[org_id] = {org.view, team.edit, brand.create}
│     来源：UserOrgMember 角色的权限码（按 org 分组）
│
└─ brand_permissions[brand_id] = {content.edit, growth.run, ...}
      来源：UserBrandPermission + TeamMember 角色的权限码（按 brand 分组）

下游：
├─ 无 brand_id 路由 → 用 system_permissions（fail-closed 默认）
├─ path 含 brand_id → 用 brand_permissions[brand_id]
├─ query/body 含 brand_id → 用 brand_permissions[brand_id]
├─ 组织管理路由（rbac.py）→ 用 org_permissions[org_id]
└─ resource 路由 → require_resource_brand 先做 membership，再 require_permission 用 resource 的 brand_permissions
```

### 优点
- **语义最清晰** — 三层权限模型直接对应业务组织架构
- **安全性最高** — 无上下文请求默认 fail-closed
- **性能最好** — 一次 load() 解析三层权限，下游零查询
- **支持细粒度业务规则** — 如 org_admin 不自动继承品牌权限

### 缺点
- **实施复杂度最高** — 需要定义每个权限码的层级归属（业务决策）
- **AuthContext 扩展** — 同方案一
- **路由需要按层级分类** — 每个路由必须明确是 system/org/brand
- **API Key 模型与三层对齐** — 需额外设计

### DB Migration？
**不需要**。但如果要在 Role / RolePermission 模型层面增加"层级"字段（用于数据库查询时过滤），则**需要 migration**。

---

## 五、三方案比较

| 维度 | 方案一（AuthContext 扩展）| 方案二（实时查询）| 方案三（三层分层）|
|---|---|---|---|
| **修复点数量** | Resolver + Middleware + Context + Dependencies + 所有路由 | Dependencies + Resolver | Resolver + Middleware + Context + Dependencies + 路由分类 + API Key 对齐 |
| **路由签名变更** | 部分路由需增加 brand_id 处理 | **零变更** | 路由需按层级分类 |
| **DB 新增查询** | **零** | ~5~6 次/请求（可缓存）| **零** |
| **Fail-closed 默认** | ✅ 可实现 | ✅ 天然实现 | ✅ 天然实现 |
| **权限撤销即时生效** | ✅ 每次请求 load() | ✅ 每次请求 load() | ✅ 每次请求 load() |
| **向后兼容** | 中（保留旧字段但语义变了）| 高（只改内部）| 中 |
| **JWT vs API Key 差异** | 两者同源 Resolver → 差异只在认证入口 | 两者同源 Resolver | API Key 模型需扩展三层字段 |
| **多组织场景** | ✅ per-brand 覆盖 | ✅ 实时 brand_role 正确 | ✅ 三层各自独立 |
| **测试改动规模** | 大（ctx 结构变了）| 中（require_permission 内部行为变了）| 中 |
| **实施复杂度** | 中 | **最低** | 高 |
| **安全性** | 高 | 高 | **最高** |
| **业务决策依赖** | 中（需明确 per-brand 权限归属）| 低（只做 brand_id 提取）| **高**（需三层权限全分类）|
| **是否需要 migration** | 否 | 否 | 不强制（但可选优化）|

---

## 六、推荐方案：**方案二（实时查询）+ 方案三（分层定义）组合**

### 理由

1. **方案二实施复杂度最低** — 只改 dependencies.py + resolver.py，路由零变更，风险最小
2. **方案三的分层定义是必要的业务设计** — 即使技术实现用方案二，业务上也必须明确每个权限码是 SYSTEM / ORG / BRAND
3. **方案一在 JWT/API Key 场景下有不必要的缓存复杂度** — AuthContext 扩展后，每次请求都要维护 per-brand 映射，但方案二直接用 Resolver 查库更简单
4. **方案二天然实现 fail-closed** — 无 brand_id 的品牌级权限请求直接拒绝

### 实施分步

| 阶段 | 内容 | 变更文件 | 前置 |
|---|---|---|---|
| **Phase 1** | 业务决策 D1~D8 完成 | — | BUSINESS_DECISION_REQUIRED |
| **Phase 2** | Resolver.brand_role(brand_id) / Resolver.role_permission_codes(role) 方法完善 | resolver.py | Phase 1 |
| **Phase 3** | require_permission 内部加 brand_id 提取 + Resolver 实时查 | dependencies.py | Phase 2 |
| **Phase 4** | require_role 同上 | dependencies.py | Phase 2 |
| **Phase 5** | BrandAccessMiddleware + require_resource_brand 增加 per-brand 权限校验 | middleware.py + resource_guard.py | Phase 3 |
| **Phase 6** | AuthContext.role_code 语义明确化（仅系统级使用）| context.py + middleware.py | Phase 3 |
| **Phase 7** | api_keys.py 路由明确 brand_id 提取 + brand_scope 对齐 | routers/api_keys.py | Phase 1 |
| **Phase 8** | T1~T15 回归测试全部通过 | backend/tests/ | Phase 2~7 |

### 关键实施原则

1. **Fail-closed 默认**：品牌级权限请求无法解析 brand_id → 一律 403
2. **Resolver 缓存**：ResolvedUser 在 request.state 中缓存一次，后续所有 require_permission / require_role / resource_guard 复用
3. **不回退**：没有全局 permission_codes 回退路径。品牌级权限**必须**有 brand_id
4. **系统级特权保留**：super_admin 不受品牌隔离限制（保持现有正确行为）
5. **API Key 与 JWT 同源**：两者都走 ResolvedUser.load() → per-brand 权限码，一致行为

---

## 七、不做什么

| # | 明确不做 | 理由 |
|---|---|---|
| 1 | **不修改 AuthContext 数据结构** | 方案二不需要 |
| 2 | **不修改 JWT payload 结构** | 方案二不依赖 JWT 中的 brand_ids/role_code，每次查库 |
| 3 | **不创建 Alembic migration** | 所有数据来源不变，只是聚合逻辑改变 |
| 4 | **不修改 RBAC 权限矩阵（RolePermission 表）** | 权限码定义不变，改变的是"聚合方式" |
| 5 | **不改变 super_admin 特殊路径** | 已经是安全的全局特权，不需要品牌隔离 |
| 6 | **不改变 TeamMember / UserOrgMember 的 membership 逻辑** | 只改变"从 membership 到 permission_codes 的聚合"这一步 |

---

**文档状态**：DESIGN_REVIEW_COMPLETE
**推荐方案**：方案二（实时查询）+ 方案三（分层定义）组合
**实施前置**：业务决策 D1~D8 全部明确 + T1~T15 测试设计完成 + 正式书面修复授权
