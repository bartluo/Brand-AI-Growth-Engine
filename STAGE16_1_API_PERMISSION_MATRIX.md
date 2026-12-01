# 阶段 16.1：API 端点细粒度权限矩阵（全量）

> 生成时间：2026-11-29 | 扫描方式：运行时反射 app.routes 依赖树 guard 标记

> 结论：**134/134 业务端点均挂载显式认证/权限守卫，覆盖率 100%**

## 统计

| 类别 | 数量 |
|---|---|
| 业务端点（需保护） | 134 |
| 公开白名单端点 | 5 |
| 合计路由 | 139 |

## 守卫类型分布

| 守卫类型 | 使用次数 |
|---|---|
| permission | 125 |
| authenticated | 6 |
| role | 3 |

## 权限码使用频次（端点级）

| 权限码 | 覆盖端点数 |
|---|---|
| `growth.view` | 15 |
| `content.view` | 12 |
| `content.edit` | 9 |
| `growth.run` | 9 |
| `ai_test.view` | 6 |
| `knowledge.view` | 4 |
| `website_audit.view` | 4 |
| `question.edit` | 4 |
| `content.strategy` | 4 |
| `org.view` | 3 |
| `team.edit` | 3 |
| `api_key.manage` | 3 |
| `product.edit` | 3 |
| `ai_test.run` | 3 |
| `content.publish` | 3 |
| `authority.view` | 3 |
| `authority.edit` | 3 |
| `competitor.view` | 3 |
| `team.view` | 2 |
| `brand.manage_members` | 2 |
| `brand.view` | 2 |
| `product.view` | 2 |
| `fact.edit` | 2 |
| `website_audit.run` | 2 |
| `competitor.edit` | 2 |
| `growth.approve` | 2 |
| `report.view` | 2 |
| `org.edit` | 1 |
| `org.manage_users` | 1 |
| `brand.create` | 1 |
| `brand.edit` | 1 |
| `fact.view` | 1 |
| `knowledge.upload` | 1 |
| `knowledge.edit` | 1 |
| `knowledge.delete` | 1 |
| `question.view` | 1 |
| `growth.edit` | 1 |
| `dashboard.view` | 1 |
| `report.export` | 1 |
| `cost.view` | 1 |

## 公开白名单端点

| 方法 | 路径 |
|---|---|
| POST | `/api/v1/auth/register` |
| POST | `/api/v1/auth/login` |
| POST | `/api/v1/auth/refresh` |
| GET | `/health` |
| GET | `/ready` |

## 全量业务端点 → 守卫映射

| 方法 | 路径 | 守卫 |
|---|---|---|
| GET | `/api/v1/ai-costs/{brand_id}` | `cost.view` |
| GET | `/api/v1/ai-tests/platforms` | `ai_test.view` |
| PATCH | `/api/v1/ai-tests/results/{result_id}/review` | `ai_test.run` |
| POST | `/api/v1/ai-tests/runs` | `ai_test.run` |
| GET | `/api/v1/ai-tests/runs` | `ai_test.view` |
| GET | `/api/v1/ai-tests/runs/{run_id}` | `ai_test.view` |
| POST | `/api/v1/ai-tests/runs/{run_id}/manual-results` | `ai_test.run` |
| GET | `/api/v1/ai-tests/runs/{run_id}/metrics` | `ai_test.view` |
| GET | `/api/v1/ai-tests/runs/{run_id}/results` | `ai_test.view` |
| GET | `/api/v1/ai-tests/trends` | `ai_test.view` |
| GET | `/api/v1/ai/health` | 已认证 |
| GET | `/api/v1/ai/health/snapshot` | 已认证 |
| POST | `/api/v1/api-keys` | `api_key.manage` |
| GET | `/api/v1/api-keys` | `api_key.manage` |
| POST | `/api/v1/api-keys/{key_id}/revoke` | `api_key.manage` |
| GET | `/api/v1/audit-logs` | 角色: `super_admin` |
| GET | `/api/v1/audit-logs/stats` | 角色: `super_admin` |
| GET | `/api/v1/auth/me` | 已认证 |
| GET | `/api/v1/authority-sources` | `authority.view` |
| POST | `/api/v1/authority-sources` | `authority.edit` |
| GET | `/api/v1/authority-sources/trend` | `authority.view` |
| PATCH | `/api/v1/authority-sources/{source_id}` | `authority.edit` |
| POST | `/api/v1/authority-sources/{source_id}/check` | `authority.edit` |
| GET | `/api/v1/authority-sources/{source_id}/checks` | `authority.view` |
| GET | `/api/v1/brands` | `brand.view` |
| POST | `/api/v1/brands` | `brand.create` |
| GET | `/api/v1/brands/{brand_id}` | `brand.view` |
| PATCH | `/api/v1/brands/{brand_id}` | `brand.edit` |
| GET | `/api/v1/competitors` | `competitor.view` |
| POST | `/api/v1/competitors` | `competitor.edit` |
| GET | `/api/v1/competitors/compare` | `competitor.view` |
| PATCH | `/api/v1/competitors/{competitor_id}` | `competitor.edit` |
| GET | `/api/v1/competitors/{competitor_id}/history` | `competitor.view` |
| GET | `/api/v1/content/assets` | `content.view` |
| POST | `/api/v1/content/assets/generate` | `content.edit` |
| GET | `/api/v1/content/assets/{asset_id}` | `content.view` |
| PATCH | `/api/v1/content/assets/{asset_id}` | `content.edit` |
| POST | `/api/v1/content/assets/{asset_id}/approve` | `content.publish` |
| POST | `/api/v1/content/assets/{asset_id}/fact-check` | `content.edit` |
| POST | `/api/v1/content/assets/{asset_id}/publish` | `content.publish` |
| POST | `/api/v1/content/assets/{asset_id}/reject` | `content.publish` |
| POST | `/api/v1/content/assets/{asset_id}/submit` | `content.edit` |
| GET | `/api/v1/content/assets/{asset_id}/versions` | `content.view` |
| POST | `/api/v1/content/m12/adapt` | `content.edit` |
| GET | `/api/v1/content/m12/assets/{asset_id}/performance` | `content.view` |
| GET | `/api/v1/content/m12/assets/{asset_id}/platforms` | `content.view` |
| POST | `/api/v1/content/m12/assets/{asset_id}/track` | `content.edit` |
| GET | `/api/v1/content/m12/clusters` | `content.view` |
| GET | `/api/v1/content/m12/clusters/analyze` | `content.view` |
| POST | `/api/v1/content/m12/clusters/analyze-and-save` | `content.strategy` |
| POST | `/api/v1/content/m12/fact-verify` | `content.edit` |
| POST | `/api/v1/content/m12/fact-verify/{asset_id}` | `content.edit` |
| GET | `/api/v1/content/m12/gaps` | `content.view` |
| POST | `/api/v1/content/m12/intent` | `content.strategy` |
| GET | `/api/v1/content/m12/optimizations/{brand_id}` | `content.view` |
| GET | `/api/v1/content/m12/platforms` | `content.view` |
| GET | `/api/v1/content/m12/strategies` | `content.view` |
| POST | `/api/v1/content/m12/strategies/analyze` | `content.strategy` |
| POST | `/api/v1/content/m12/strategies/generate` | `content.strategy` |
| GET | `/api/v1/content/topics` | `content.view` |
| POST | `/api/v1/content/topics` | `content.edit` |
| GET | `/api/v1/dashboard/summary` | `dashboard.view` |
| GET | `/api/v1/facts` | `fact.view` |
| POST | `/api/v1/facts` | `fact.edit` |
| PATCH | `/api/v1/facts/{fact_id}` | `fact.edit` |
| POST | `/api/v1/growth/approvals` | `growth.approve` |
| GET | `/api/v1/growth/approvals` | `growth.view` |
| POST | `/api/v1/growth/approvals/{approval_id}/review` | `growth.approve` |
| GET | `/api/v1/growth/cockpit` | `growth.view` |
| POST | `/api/v1/growth/diagnose` | `growth.run` |
| GET | `/api/v1/growth/diagnoses` | `growth.view` |
| GET | `/api/v1/growth/diagnoses/{diagnosis_id}` | `growth.view` |
| POST | `/api/v1/growth/plan` | `growth.run` |
| GET | `/api/v1/growth/plans` | `growth.view` |
| POST | `/api/v1/growth/plans/generate` | `growth.run` |
| GET | `/api/v1/growth/plans/{plan_id}` | `growth.view` |
| GET | `/api/v1/growth/report` | `growth.view` |
| GET | `/api/v1/growth/retests` | `growth.view` |
| POST | `/api/v1/growth/retests/create` | `growth.run` |
| POST | `/api/v1/growth/retests/{retest_id}/run` | `growth.run` |
| POST | `/api/v1/growth/runs` | `growth.run` |
| GET | `/api/v1/growth/runs` | `growth.view` |
| GET | `/api/v1/growth/runs/{run_id}` | `growth.view` |
| GET | `/api/v1/growth/runs/{run_id}/logs` | `growth.view` |
| GET | `/api/v1/growth/strategies` | `growth.view` |
| POST | `/api/v1/growth/strategies/generate` | `growth.run` |
| GET | `/api/v1/growth/tasks` | `growth.view` |
| POST | `/api/v1/growth/tasks/{task_id}/cancel` | `growth.edit` |
| POST | `/api/v1/growth/tasks/{task_id}/execute` | `growth.run` |
| GET | `/api/v1/growth/tasks/{task_id}/logs` | `growth.view` |
| POST | `/api/v1/growth/tasks/{task_id}/retry` | `growth.run` |
| GET | `/api/v1/growth/tools` | `growth.view` |
| POST | `/api/v1/knowledge/documents` | `knowledge.upload` |
| GET | `/api/v1/knowledge/documents` | `knowledge.view` |
| GET | `/api/v1/knowledge/documents/{document_id}` | `knowledge.view` |
| DELETE | `/api/v1/knowledge/documents/{document_id}` | `knowledge.delete` |
| GET | `/api/v1/knowledge/documents/{document_id}/chunks` | `knowledge.view` |
| POST | `/api/v1/knowledge/documents/{document_id}/reprocess` | `knowledge.edit` |
| POST | `/api/v1/knowledge/search` | `knowledge.view` |
| GET | `/api/v1/plans` | 已认证 |
| GET | `/api/v1/products` | `product.view` |
| POST | `/api/v1/products` | `product.edit` |
| GET | `/api/v1/products/{product_id}` | `product.view` |
| PATCH | `/api/v1/products/{product_id}` | `product.edit` |
| DELETE | `/api/v1/products/{product_id}` | `product.edit` |
| GET | `/api/v1/questions` | `question.view` |
| POST | `/api/v1/questions` | `question.edit` |
| POST | `/api/v1/questions/bulk` | `question.edit` |
| PATCH | `/api/v1/questions/{question_id}` | `question.edit` |
| DELETE | `/api/v1/questions/{question_id}` | `question.edit` |
| POST | `/api/v1/rbac/brands/{brand_id}/members` | `brand.manage_members` |
| DELETE | `/api/v1/rbac/brands/{brand_id}/members/{user_id}` | `brand.manage_members` |
| GET | `/api/v1/rbac/organizations` | `org.view` |
| POST | `/api/v1/rbac/organizations` | `org.edit` |
| GET | `/api/v1/rbac/organizations/{org_id}` | `org.view` |
| GET | `/api/v1/rbac/organizations/{org_id}/members` | `org.view` |
| POST | `/api/v1/rbac/organizations/{org_id}/members` | `org.manage_users` |
| GET | `/api/v1/rbac/organizations/{org_id}/teams` | `team.view` |
| GET | `/api/v1/rbac/permissions` | 已认证 |
| GET | `/api/v1/rbac/roles` | 已认证 |
| POST | `/api/v1/rbac/teams` | `team.edit` |
| POST | `/api/v1/rbac/teams/members` | `team.edit` |
| GET | `/api/v1/rbac/teams/{team_id}/members` | `team.view` |
| DELETE | `/api/v1/rbac/teams/{team_id}/members/{user_id}` | `team.edit` |
| POST | `/api/v1/rbac/users` | 角色: `super_admin` |
| GET | `/api/v1/reports` | `report.view` |
| GET | `/api/v1/reports/export` | `report.export` |
| GET | `/api/v1/usage/{brand_id}` | `report.view` |
| POST | `/api/v1/website-audits` | `website_audit.run` |
| GET | `/api/v1/website-audits` | `website_audit.view` |
| GET | `/api/v1/website-audits/history` | `website_audit.view` |
| GET | `/api/v1/website-audits/{audit_id}` | `website_audit.view` |
| GET | `/api/v1/website-audits/{audit_id}/pages` | `website_audit.view` |
| POST | `/api/v1/website-audits/{audit_id}/retry` | `website_audit.run` |

---
注：公开端点仅限登录/注册/刷新、健康检查。`/api/v1/auth/me` 需要认证但无品牌隔离（返回当前用户自身信息）。