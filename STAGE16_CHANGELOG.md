# Stage 16 — Changelog

## 变更摘要

**6 个文件修改，0 个新表/模型/路由**（审计修复阶段，仅强化现有安全机制）

### `backend/app/main.py` — 中间件顺序调整
- **问题**：AuthMiddleware 先 add（内层）→ BrandAccessMiddleware 后 add（外层）→ BrandAccess 先执行但 current_user=None → 跳过拦截
- **修复**：AuthMiddleware **最后 add**（最外层），先执行注入 current_user；BrandAccessMiddleware 倒数第二 add，后执行读取 current_user 做权限检查
- **正确顺序（请求方向）**：SecurityHeaders → CORS → RateLimit → Audit → BrandAccess → Auth → route

### `backend/app/auth/middleware.py` — BrandAccessMiddleware 重写
- 新增三层 brand_id 提取：
  1. URL path 中的 UUID（原有）
  2. query param `brand_id=UUID`
  3. JSON body `"brand_id"` 字段（POST/PUT/PATCH，读后缓存 `request._body` 恢复）
- 新增匿名请求 401 拦截（rbac_strict=true 且无 API Key）
- 错误响应标准化：
  - 匿名 → 401 `{"detail": "...", "error": "RBAC_AUTH_REQUIRED"}`
  - 跨品牌 → 403 `{"detail": "...", "error": "RBAC_BRAND_ACCESS_DENIED"}`

### `backend/app/auth/dependencies.py` — 新增辅助函数
- `_validate_brand_access(user_id, brand_id, label)` — 底层 scope 检查，路由内快速调用

### `backend/app/routers/competitors.py` — 路由级 scope 检查
- `GET ""`, `POST ""`, `GET /compare` 加 `_validate_brand_access`
- 中间件已覆盖 path/query/body，此为纵深防御

### `backend/app/routers/knowledge.py` — 路由级 scope 检查
- `POST /search` 加 `_validate_brand_access`（中间件已覆盖 body brand_id，纵深防御）

### `backend/app/routers/rbac.py` — org scope 检查
- `POST /teams` 加 org scope 检查：非 super_admin 只能在 `resolved.org_roles` 包含的 org 里创建 Team

## 未修改（经审计确认正确）

- `app/auth/resolver.py` — ResolvedUser DB 实时查询逻辑正确
- `app/auth/jwt.py` — JWT decode_token 强制 expected_type，防 refresh token 当 access token 用
- `app/auth/password.py` — bcrypt 哈希正确
- `app/routers/rbac.py` — 除 create_team 外所有写端点已有 require_permission
- RBAC 9 张表（Alembic 0011）— 设计正确
- 6 系统角色 × 31 权限码 seed 数据正确
- 120 个端点中 110+ 已被中间件/路由覆盖品牌隔离

## 测试结果

| 测试 | 结果 |
|------|------|
| 原有 pytest 136 个 | ✅ **136/136 通过**，0 失败，0 回归 |
| 隔离攻击 15 场景 | ✅ **15/15 拦截**，0 越权漏洞 |
| RBAC_STRICT=true 模式 | ✅ 生产级安全强制 |
| Public 端点放行 | ✅ auth/health/plans 不被中间件误拦 |
