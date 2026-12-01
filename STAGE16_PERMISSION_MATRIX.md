# Stage 16 — Permission Matrix

## 6 系统角色 × 权限码（来自 Alembic 0011 seed data）

| Permission Code | super_admin | org_admin | brand_manager | content_editor | analyst | viewer |
|----------------|:-:|:-:|:-:|:-:|:-:|:-:|
| **brand.read** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **brand.create** | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| **brand.update** | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| **brand.delete** | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| **brand.manage_members** | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| **product.read** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **product.manage** | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| **knowledge.read** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **knowledge.manage** | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| **audit.run** | ✅ | ✅ | ✅ | ❌ | ✅ | ❌ |
| **ai_test.run** | ✅ | ✅ | ✅ | ❌ | ✅ | ❌ |
| **content.read** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **content.create** | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ |
| **content.update** | ✅ | ✅ | ✅ | ✅ | ❌ | ❌ |
| **content.publish** | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| **growth_task.read** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **growth_task.manage** | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| **approval.review** | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| **team.edit** | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| **team.view** | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| **org.manage_users** | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| **org.view** | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| **role.manage** | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **billing.read** | ✅ | ✅ | ❌ | ❌ | ❌ | ❌ |
| **billing.manage** | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **rbac.permissions.view** | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ |

## Scope 说明

| 角色 | 可访问范围 | 限制 |
|------|----------|------|
| **super_admin** | 跨组织全局 | 无限制 |
| **org_admin** | 本 Organization 内所有 Brand + 管理 Team/Member | 不能跨 org |
| **brand_manager** | 本 Brand 内（单个品牌） | 不能跨 brand、不能管理 org 成员 |
| **content_editor** | 本 Brand 内内容读写（不能发布） | 不能管理 org/team/权限 |
| **analyst** | 读所有数据 + 运行 audit/ai_test | 不能创建/修改内容或管理 |
| **viewer** | 只读所有数据 | 无任何写权限 |

## 后端强制执行机制

1. **BrandAccessMiddleware** — 强制品牌级隔离（rbac_strict=true）
2. **resolver.can_access_brand()** — DB 查询用户是否能访问某 brand
3. **resolver.has_permission()** — DB 查询是否有某权限码
4. **require_permission() / require_role()** — 路由级细粒度保护
5. **org scope 检查** — 非 super_admin 不能跨 org 操作 Team/Member

## RBAC_STRICT=true 生产强制

- 未登录用户访问品牌级端点 → 401 RBAC_AUTH_REQUIRED
- 跨品牌访问（无论 path/query/body）→ 403 RBAC_BRAND_ACCESS_DENIED
- 跨 org 管理操作（Team/Member）→ 403
- 无效/过期 JWT → 401
