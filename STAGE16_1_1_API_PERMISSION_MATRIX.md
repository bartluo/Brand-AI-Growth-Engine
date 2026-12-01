# 阶段16.1.1 API 权限矩阵（STAGE16_1_1_API_PERMISSION_MATRIX）

> 日期：2026-11-29 | 扫描：`scan_endpoint_permissions_0012.py` 运行时反射

## 1. 总体

| 类别 | 数量 |
|---|---|
| 业务端点 | 134 |
| 显式守卫 | 134（100%） |
| 公开白名单 | 5 |

守卫构成：permission + **require_resource_brand 资源归属守卫**（本阶段新增）双层。

## 2. 修复后端点归属校验覆盖

本阶段为 52 个资源路由新增 `require_resource_brand`（resource_id 不再依赖中间件误猜）：

| 模块 | 端点数 | 守卫资源模型 |
|---|---|---|
| products | 3 | Product |
| facts | 1 | BrandFact |
| questions | 2 | QueryQuestion |
| knowledge | 4 | KnowledgeDocument |
| website-audits | 3 | WebsiteAudit |
| ai-tests | 5 | AITestRun / AITestResult |
| competitors | 2 | Competitor |
| authority | 3 | AuthoritySource |
| content | 8 | ContentAsset |
| content_strategy(m12) | 4 | ContentAsset |
| growth | 8 | AgentRun / GrowthTask / ApprovalRequest |
| growth(m13) | 3 | GrowthDiagnosis / GrowthPlan / GrowthRetest |

组织路由（rbac organizations 4 项 + teams/brands 成员管理 5 项）新增 `_assert_org_access`。

## 3. 中间件提取规则（修复后）

- **path**：仅 `/api/v1/brands/{uuid}`（含子路径 /members）→ brand_id
- **query**：`brand_id` 参数
- **body**：`brand_id` 字段
- 其他资源 UUID（org_id/key_id/fact_id 等）→ 由端点级守卫处理

## 4. 公开端点合理性

5 个公开端点（register/login/refresh、health/ready）不变；6 个仅 authenticated 端点（plans/me/roles/permissions/ai-health×2）均为元数据或自身信息。

## 5. 关键结论

- 134/134 端点均有显式认证+授权守卫
- 不再存在"只认证不授权"的业务数据端点
- 资源归属校验与权限码校验双层叠加，越权防护未削弱
