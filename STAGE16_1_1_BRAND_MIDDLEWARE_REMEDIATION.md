# 阶段16.1.1 品牌中间件修复报告（STAGE16_1_1_BRAND_MIDDLEWARE_REMEDIATION）

> 日期：2026-11-29

## 1. 根因

`BrandAccessMiddleware._extract_from_path` 用 `_UUID_RE.search(path)` 匹配路径**第一个 UUID**并当作 brand_id 校验。实测确认 org_id/key_id/fact_id/product_id/team_id 等非品牌 UUID 全部被误当品牌键 → 合法 JWT 用户访问自身资源返回 403。

## 2. 修复设计（职责分离）

| 层 | 职责 | 实现 |
|---|---|---|
| BrandAccessMiddleware | 仅验证**显式品牌上下文** | `_extract_from_path` 只匹配 `/api/v1/brands/{uuid}`；query/body 的 brand_id 保留 |
| ResourceAccess（新依赖） | 资源→品牌归属 | `require_resource_brand(model, param)`：读资源→404（不泄露存在性）→can_access_brand(resource.brand_id)→403 |
| OrganizationAccess | 组织归属 | `require_resource_org` + rbac `_assert_org_access` |
| PermissionGuard | 业务操作权限 | 既有 `require_permission` 不变 |

## 3. 修改文件

- `middleware.py`：`_BRAND_PATH_PREFIX` + 精确提取（约 20 行）
- `resource_guard.py`：新增（约 90 行）
- 52 个资源端点挂守卫（12 个 router）

## 4. 修复前后行为（实测）

| 请求 | 修复前 | 修复后 |
|---|---|---|
| GET /rbac/organizations/{org_id} | 403 | **200** |
| PATCH /facts/{fact_id} | 403 | **200** |
| GET /products/{product_id} | 403 | **200** |
| POST /api-keys/{key_id}/revoke | 403 | **200** |
| GET /rbac/teams/{team_id}/members | 403 | **200** |
| GET /api/v1/brands/{brand_id}（本品牌） | 200 | 200 |
| 跨组织 PATCH /facts/{A的fact} | 403 | 403 |
| 随机不存在的 fact UUID | 403 | **404**（更安全） |

## 5. 越权防护未削弱验证

- 隔离攻击 S01-S16 全部 MATCH（含 path/query/body 三类越权 403、API Key 越权 403）
- 跨组织资源归属仍 403（真实资源路径）
- 伪 UUID 返回 404，不泄露其他租户资源存在性

## 6. 边界说明

- 资源守卫在**宽松模式匿名**下放行（dev/旧测试兼容，与 require_permission 一致）；strict 模式匿名 401
- 资源不存在→依赖返回 None→端点 404；存在但品牌越权→403
- super_admin 在中间件与资源守卫中均放行
