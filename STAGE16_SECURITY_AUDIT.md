# Stage 16 — Security Audit Report

## 审计范围

- 120 个 API 端点全量扫描
- JWT 认证链路
- 中间件执行顺序
- BrandAccessMiddleware 覆盖度
- 多租户隔离（Org / Brand 四层模型）
- 6 个系统角色 × 31 个权限码 RBAC 体系

## 发现的漏洞 + 修复

### P0 — 中间件执行顺序错误（导致所有跨品牌检查被绕过）

**根因**：Starlette `add_middleware` 用 `insert(0)`，后 add 的在执行链**最外层**（请求最先到）。原代码 AuthMiddleware 先 add（内层），BrandAccessMiddleware 后 add（外层）→ BrandAccessMiddleware 先执行时 `request.state.current_user` 还没被 AuthMiddleware 注入 → 跳过拦截。

**修复**：调换顺序 — AuthMiddleware 最后 add（最外层，最先执行，注入 current_user），BrandAccessMiddleware 倒数第二 add（内层，后执行，读取 current_user）。

**验证**：修复后跨品牌读返回 403 `RBAC_BRAND_ACCESS_DENIED`。

### P0 — BrandAccessMiddleware 只检查 path UUID，不检查 query param / body brand_id

**根因**：原代码只从 URL path 用 `_UUID_RE` 提取 UUID。`GET /competitors/compare?brand_id=X` 和 `POST /knowledge/search {brand_id: X}` 可绕过。

**修复**：重写 dispatch，三层 brand_id 提取：
1. path UUID（原有）
2. query param `brand_id=`（新增）
3. JSON body `"brand_id"` 字段（新增，仅 POST/PUT/PATCH，读完后 `request._body = cached_body` 恢复）

### P0 — BrandAccessMiddleware 对匿名请求放行（rbac_strict=true 下）

**根因**：`current_user is None` → 无条件放行（旧 API Key 向后兼容）。

**修复**：`rbac_strict=true` 且无 current_user 且无有效 API Key → 返回 401 `RBAC_AUTH_REQUIRED`。

### P1 — rbac.py POST /teams 有 team.edit 权限码但无 org scope 检查

**根因**：用户有 `team.edit` 权限码（org_admin 有），但能在 body 里传任意 org_id 创建 Team。

**修复**：路由内加 org scope 检查 — 非 super_admin 只能在 `resolved.org_roles` 包含的 org 里操作。

### P1 — competitors.py + knowledge.py 路由缺少 scope 检查（body/query brand_id）

**修复**：路由里加 `_validate_brand_access(request.state.current_user["user_id"], brand_id, label)`。
（中间件重写后已兜底，但路由层保留为纵深防御）

## 修改的文件

| 文件 | 变更类型 | 说明 |
|------|---------|------|
| `backend/app/main.py` | 修改 | 中间件顺序：Auth 最后 add（最外层先执行） |
| `backend/app/auth/middleware.py` | 重写 | BrandAccessMiddleware 三层 brand_id 提取 + 匿名 401 |
| `backend/app/auth/dependencies.py` | 新增 | `_validate_brand_access()` 辅助函数 |
| `backend/app/routers/competitors.py` | 修改 | 路由加 scope 检查 |
| `backend/app/routers/knowledge.py` | 修改 | search 路由加 scope 检查 |
| `backend/app/routers/rbac.py` | 修改 | create_team 加 org scope 检查 |

## 未修改（确认正确的现有实现）

- `app/auth/resolver.py` — ResolvedUser.load() / can_access_brand() / has_permission() 正确
- `app/auth/jwt.py` — JWT decode_token() 强制 expected_type，sub/payload 正确
- `app/auth/dependencies.py` — require_role / require_permission 正确
- `app/routers/rbac.py` — 除 create_team 外的所有路由已有正确 require_permission
- RBAC 9 张表 — 设计正确，无需 schema 变更
- AuthMiddleware — 逻辑正确，仅顺序调整
