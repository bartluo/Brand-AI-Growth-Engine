# 阶段16.1.1 变更日志（STAGE16_1_1_CHANGELOG）

> 日期：2026-11-29 | 前置：阶段16.1 最终验收 FAIL（F-01/F-02/F-03/F-04）

## 变更摘要

修复品牌隔离中间件误拦截、API Key 空范围权限扩大、品牌列表跨组织枚举、成员管理归属缺失，并建立双向授权测试体系。

## F-01 品牌隔离中间件缺陷修复

| 文件 | 变更 |
|---|---|
| `backend/app/auth/middleware.py` | `_extract_from_path` 仅从 `/api/v1/brands/{uuid}` 路径提取品牌；query/body 提取保留；不再猜测任意 UUID |
| `backend/app/auth/resource_guard.py` | **新增** `require_resource_brand(model, param)` 依赖：读资源→404（不泄露存在性）→校验 ctx.can_access_brand(resource.brand_id)→403 |
| 12 个 router | 52 个资源端点挂载 `require_resource_brand`（products/facts/questions/knowledge/website-audits/ai-tests/competitors/authority/content/content-strategy/growth/growth-m13） |
| `backend/app/routers/api_keys.py` | revoke 端点恢复可用（中间件不再误拦 key_id；`_resolve_requester_org` 保留 org 归属校验） |
| `backend/app/routers/knowledge.py` | 修复上传校验 bug（`doc_type` 与 `SUPPORTED_EXTENSIONS` 扩展名比较恒失败） |

## F-02 API Key 空品牌范围权限扩大修复

| 文件 | 变更 |
|---|---|
| `backend/app/models/api_key.py` | 新增 `brand_scope_mode`（restricted\|organization_all，默认 restricted） |
| `backend/alembic/versions/0013_api_key_brand_scope_mode.py` | **新增迁移**：加列 + 历史数据回填 restricted（安全收敛，不静默扩大） |
| `backend/app/auth/api_key_service.py` | `_build_context_from_record`：restricted+空列表→拒绝所有品牌；organization_all→组织全量；`create_api_key` 校验 mode 合法性 |
| `backend/app/routers/api_keys.py` | 路由校验：organization_all 仅 super_admin/org_admin 可创建；禁止 mode+scoped 同时指定 |

## F-03 品牌列表跨组织枚举修复

| 文件 | 变更 |
|---|---|
| `backend/app/routers/brands.py` | `list_brands` 非 super_admin 按 `Brand.org_id == ctx.org_id` 过滤 |
| `backend/app/routers/rbac.py` | `list_orgs` 非 super_admin 按 `Organization.id == ctx.org_id` 过滤 |

## F-04 成员管理归属校验修复

| 文件 | 变更 |
|---|---|
| `backend/app/routers/rbac.py` | `_assert_org_access(ctx, org_id)` helper；org 详情/成员/团队成员/品牌成员共 8 端点加目标归属校验 |

## 测试与基础设施

| 文件 | 变更 |
|---|---|
| `backend/tests/test_stage16_1_1_bidirectional_auth.py` | **新增 15 项**：合法访问 8 + 非法访问 7（strict 模式真实 HTTP 路径） |
| `backend/scripts/test_isolation_15.py` | S09 改为真实资源验证越权 403（原随机 UUID→404 语义已安全） |
| `backend/tests/conftest.py` | 新增 autouse fixture 每测试重置限流计数（消除全量运行时 429 误报） |

## 行为变化说明

| 变化 | 修复前 | 修复后 |
|---|---|---|
| 合法用户访问 org 详情/fact/product/revoke | 403（误拦） | 200（正常） |
| API Key revoke | 403 不可用 | 200 可用 |
| 空 scoped_brand_ids API Key | 组织内全部品牌 | 拒绝（403） |
| 品牌列表跨组织 | 全量 137 | 仅本组织 |
| 不存在的资源 UUID | 403 | 404（不泄露存在性） |
