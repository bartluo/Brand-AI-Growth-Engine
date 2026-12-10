# P1-10E 实施审查

## 1. 审查范围

授权基线：`dad1c8bbc4099c6c663b911e304309f6137bc2b1`
代码提交：`6e2faeff3099fee0795255fbea17b08c68ac2056`

修改文件：

```text
backend/app/routers/brands.py
backend/app/routers/api_keys.py
backend/tests/test_p1_10e_api_key_brand_ownership.py   (新增)
backend/tests/test_fact_api.py                          (必要性测试适配，见第 5 节)
```

确认未修改：

```text
backend/app/auth/context.py
backend/app/auth/resolver.py
backend/app/auth/middleware.py
backend/app/auth/dependencies.py
backend/app/auth/resource_guard.py
backend/app/auth/api_key_service.py
backend/app/worker/
backend/app/models/
backend/alembic/
frontend/
```

未新增或修改数据库迁移，未修改数据库模型，未调整 Resolver 角色优先级，未关闭 API Key 认证，未放宽 RBAC strict，未修改 Worker fail-closed。

## 2. brands.py 审查

### 2.1 新增 `_resolve_creator_org_id`（L44-L79）

```python
if ctx.is_super_admin:
    return None
if ctx.auth_type != "jwt" or ctx.user_id is None:
    raise HTTPException(status_code=403, ...)
resolved = ResolvedUser(ctx.user_id)
resolved.load()
if resolved.is_super_admin:
    return None
org_ids = db.execute(
    select(UserOrgMember.org_id).where(
        UserOrgMember.user_id == ctx.user_id,
        UserOrgMember.role_code.in_(TENANT_ROLE_CODES),
    )
).scalars().all()
if not org_ids:
    raise HTTPException(status_code=403, ...)
if len(org_ids) > 1:
    raise HTTPException(status_code=403, ...)
return org_ids[0]
```

审查结论：

1. **拒绝先于写入**：`create_brand`（L81）第一行业务语句即调用该函数；任何 403 都发生在 `Brand`/`UserBrandPermission` 写入与 `commit()` 之前。
2. **身份边界**：`auth_type != "jwt"` 覆盖数据库 API Key 与静态 `.env` Key；`user_id is None` 覆盖匿名/非用户主体。
3. **唯一组织**：只采信 `TENANT_ROLE_CODES` 内的 `UserOrgMember`，与 Resolver 的 fail-closed 口径一致；非法角色不会造成可信归属。
4. **确定性**：0 条与多条均 403，彻底移除 `next(iter(org_roles))` 的非确定性。
5. **super_admin 兼容**：保持基线“平台级创建、`org_id` 为空”的行为，未改变平台管理能力。
6. **创建者授权**：允许路径下 `ctx.user_id` 必为非空，`UserBrandPermission(role_code="brand_manager")` 行为与基线一致。
7. **信息泄露**：组织归属判定先于 slug 冲突检查，未授权主体无法通过 409/201 差异探测 slug 是否存在。

### 2.2 `create_brand`（L81-L103）

- `brand.org_id = org_id` 显式赋值，不再依赖“是否进入分支”。
- `db.flush()` 后写入创建者品牌权限，再统一 `commit()`。
- 未新增 API 字段，未改变请求/响应契约。

## 3. api_keys.py 审查

### 3.1 `_jwt_delegation_ceiling`（L109-L145）

| 委派目标 | 上限来源 | 安全含义 |
| --- | --- | --- |
| `organization_all` | `role_rank("org_admin")` | 已由 `_org_admin_membership` 证明目标组织真实 org_admin；租户级最高角色即 org_admin |
| `restricted` + 显式品牌 | `min(每个目标品牌上的真实角色)` | 品牌 A 的低权限不能被品牌 B 的高权限替代 |
| `restricted` + 空品牌 | `max(目标组织 UserOrgMember 角色, 目标组织内各品牌真实角色)` | 只取目标组织范围，避免无关组织/品牌提权 |

- 使用 `ResolvedUser.brand_role()` 作为品牌角色权威来源，覆盖 org_admin、TeamMember、UserBrandPermission 三类路径。
- 未使用 `ctx.permission_codes` 聚合值，避免“权限并集”绕过目标范围。
- 目标品牌无角色时按 `rank=0` 参与 `min()`，即 fail-closed。

### 3.2 `_assert_delegation_role_allowed`（L147-L163）

- API Key 请求者：上限为 `role_rank(ctx.role_code)`，落实“API Key 创建 API Key 不得提升自身角色”。
- JWT 请求者：使用上述目标范围上限。
- super_admin：沿用既有平台管理能力，但仍由 `create_key` 首行禁止 `role_code=super_admin`。

### 3.3 调用位置

- API Key 路径：L186，在组织归属、organization_all 拒绝、品牌子集校验之后，`return` 之前。
- JWT `organization_all`：L201，在真实 org_admin 校验之后。
- JWT `restricted`：L206，在品牌子集校验之后。
- 全部发生在 `create_api_key()` 之前，拒绝不产生 `ApiKey` 记录。

### 3.4 保留的既有约束

- `organization_all` 仅目标组织真实 org_admin 可创建；
- `restricted` 必须显式品牌且属于请求者真实可访问集合；
- 品牌必须属于目标组织（服务层校验）；
- `permission_codes` 在鉴权时与角色实际权限取交集，白名单不能提权；
- API Key 不得绑定 `super_admin`。

## 4. 边界与反例核对

| 场景 | 结果 |
| --- | --- |
| org_admin 创建 `organization_all` viewer Key | 允许（既有合法能力） |
| org_admin 创建 null/空品牌 Key | 允许，上限为组织内真实最高角色 |
| brand_manager 创建同级 brand_manager Key | 允许，品牌范围不得扩大 |
| brand_manager 创建 org_admin Key | 403 |
| 品牌 A viewer + 品牌 B brand_manager 为 A 委派 brand_manager | 403 |
| API Key 创建 organization_all | 403 |
| API Key 为 scope 外品牌创建 Key | 403 |
| API Key 创建更高角色 Key | 403 |
| 多组织 JWT 创建品牌 | 403（无显式组织选择） |
| 无组织 JWT 创建品牌 | 403 |
| 匿名/API Key 创建品牌 | 403 |
| super_admin 创建品牌 | 201，`org_id` 为空 |
| 历史品牌级 org_admin 用户（无 UserOrgMember）创建品牌 | 403 |
| 历史品牌级 org_admin 用户访问组织列表 | 由 P1-10A fail-closed 继续拒绝，本阶段未改动 |

## 5. 授权范围外的必要性测试适配

`backend/tests/test_fact_api.py::_create_brand` 原先匿名调用 `POST /api/v1/brands`。U10 决策关闭匿名创建品牌后，该 helper 返回 403，导致全量测试 2 项失败。

处理方式（最小改动，仅测试 helper）：

- 先调用真实 `/api/v1/auth/register` 创建唯一测试用户与组织；
- 使用返回的 JWT 创建品牌；
- 保留原有 `assert resp.status_code == 201`，未降低或删除断言。

该文件不属于任务第七节列出的“禁止修改模块”（auth 核心、worker、models、alembic、frontend），但也不在“原则上只允许”的三文件列表内。此处作为关闭 U10 后的必要性测试适配记录；若负责人认为不应触达该文件，可在后续授权中调整测试数据构造方式（如复用 conftest 固定测试品牌），不影响本次业务修复逻辑。

## 6. 质量检查

```text
git diff --check          → 通过
git status --short        → 仅上述 4 个文件
git diff --stat           → 4 files changed
```

- 未提交临时脚本、测试输出、数据库文件或敏感信息。
- 测试使用独立前缀 `p1e10`，模块结束物理清理。
- T15 仅执行只读统计，未写入历史品牌。

## 7. 审查结论

修复为最小侵入式：仅路由层授权判定变化，未改动认证、Resolver、模型、迁移、Worker 与前端；所有拒绝均在写库前完成；合法路径与历史合法测试保持兼容。
