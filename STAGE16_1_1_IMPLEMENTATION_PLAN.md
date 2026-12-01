# 阶段16.1.1 实施计划：权限中间件缺陷修复与双向授权回归

> 日期：2026-11-29 | 前置：阶段16.1最终验收 FAIL（F-01 P0/P1、F-02 P1、F-03 P2、F-04 P3）

## 1. 当前实现分析（基于实际源码，非报告假设）

### 1.1 缺陷根因

**F-01**：`BrandAccessMiddleware._extract_from_path`（`backend/app/auth/middleware.py` L177-184）用 `_UUID_RE.search(path)` 匹配**路径中第一个 UUID**并当作 brand_id 校验。实测证实：

- `GET /api/v1/rbac/organizations/{org_id}` → 403（误拦，应 200）
- `POST /api/v1/api-keys/{key_id}/revoke` → 403（误拦，API Key 撤销不可用）
- `GET /api/v1/facts/{fact_id}` → 403（误拦，应 200）

**F-02**：`_build_context_from_record`（`backend/app/auth/api_key_service.py` L99-105）把空 `scoped_brand_ids` 解释为"组织内全部品牌"。实测空范围 Key 访问组织内任意品牌 → 200。

**F-03**：`list_brands`（`backend/app/routers/brands.py` L21-34）无 org 过滤。实测用户可枚举全系统 137 品牌。

**F-04**：`rbac.py` 成员管理端点（add_team_member / grant_brand_access / revoke_brand_access）缺少目标 team/brand 归属校验。

### 1.2 影响端点矩阵（扫描 59 个 path 参数路由）

| 类别 | 数量 | 路由示例 | 处理 |
|---|---|---|---|
| 品牌路由 | 2 | `GET/PATCH /api/v1/brands/{brand_id}` | 中间件保留精确提取 |
| 组织路由 | 4 | `GET/POST /rbac/organizations/{org_id}...` | 端点级 org 归属校验（中间件不再提取） |
| API Key 路由 | 1 | `POST /api-keys/{key_id}/revoke` | 端点级 org 归属校验 |
| 资源路由 | 52 | `facts/{fact_id}`、`products/{product_id}`、`documents/{document_id}`、`runs/{run_id}`、`assets/{asset_id}` 等 | 端点级资源归属校验 |

## 2. 修复方案

### 方案 A（F-01 中间件）：声明式品牌提取 + 资源归属校验职责分离

1. **中间件 `_extract_from_path` 精确化**：仅当路径匹配 `/api/v1/brands/{uuid}` 及其子路径（`/members`）时提取 brand_id。query `brand_id` 与 body `brand_id` 提取保留（显式声明）。**不再对任意 UUID 猜测**。
2. **新增通用依赖 `require_resource_brand(model, param_name)`**：读资源 → 不存在 404（不泄露存在性）→ 校验 `ctx.can_access_brand(resource.brand_id)` → 越权 403。批量挂到 52 个资源端点。
3. **revoke 端点**：中间件修复后 key_id 不再误拦；端点内 `_resolve_requester_org` 已有 org 归属校验（保留并确认）。

### 方案 B（F-02 API Key 范围）：显式 brand_scope_mode

1. **模型加字段** `brand_scope_mode: str = "restricted"`（`restricted`|`organization_all`），默认 restricted。
2. **迁移 0013**：加列 + server_default `'restricted'`；历史 Key 空列表 → restricted → 默认拒绝（安全收敛，不静默扩大）。
3. **`_build_context_from_record`**：
   - `restricted` + 空列表 → 空 brand_ids（拒绝所有品牌）
   - `restricted` + 列表 → 仅列表品牌
   - `organization_all` → 组织内全部品牌（需显式授权）
4. **路由校验**：`organization_all` 仅允许 super_admin 或该 org 的 org_admin 显式创建；写入审计。

### 方案 C（F-03 品牌列表）：组织过滤
- `list_brands` 加 `ctx: AuthContext` 依赖；非 super_admin 过滤 `Brand.org_id == ctx.org_id`（org_id 缺失→空结果）；super_admin 全量。

### 方案 D（F-04 成员管理）：归属校验
- `add_team_member`：校验 team.org_id 在请求者可管理 org 内。
- `grant_brand_access` / `revoke_brand_access`：校验 brand.org_id 在请求者可管理 org 内。

## 3. 兼容性影响

- 宽松模式（rbac_strict=False，dev/测试）：匿名放行逻辑不变；JWT 已认证资源访问从"误拦 403"变为"正确 200/403"。
- 隔离测试 S03/S09 等语义：品牌路由越权仍 403；资源路由越权改为资源归属 403，行为更准确。
- 历史 API Key：空列表由"组织全部"收敛为"拒绝"——安全方向变化，需在文档声明迁移策略。
- 前端：无破坏性响应结构变化（BrandOut 不变）。

## 4. 测试方案

1. 保留 136 + 33 历史测试（不删、不改断言）。
2. 新增双向授权测试 `test_stage16_1_1_*`：
   - 合法访问 15 场景（org 详情/团队/品牌/产品/事实/文档/审计/资产/AI测试/竞品/revoke/成员管理/API Key 授权品牌/organization_all）
   - 非法访问 12 场景（跨组织/跨品牌/空范围/伪 UUID/query-body 绕过/分页绕过）
3. revoke 专项 6 场景（有权/无权/无权限/已撤销/不存在/审计）。
4. 重跑隔离攻击 16 场景 + 全量扫描。

## 5. 风险评估

| 风险 | 等级 | 缓解 |
|---|---|---|
| 中间件改动导致品牌路由保护失效 | 高 | 保留 query/body 提取 + 资源端点归属校验双保险 |
| 52 资源端点批量改动引入回归 | 高 | 分模块改造 + 每模块跑相关测试 |
| 迁移 0013 破坏历史 Key | 中 | server_default restricted，安全收敛方向 |
| organization_all 滥用 | 中 | 仅 org_admin/super_admin 可创建，审计记录 |

## 6. 执行顺序

1. F-01 中间件 + 资源守卫依赖
2. 52 资源端点挂守卫（分模块）
3. F-01 revoke 验证
4. F-02 模型+迁移+服务+路由
5. F-03 brands 列表
6. F-04 rbac 成员管理
7. 双向测试 + 全量回归
8. 文档
