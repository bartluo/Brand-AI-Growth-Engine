# 阶段16.1 最终 API 权限矩阵（STAGE16_1_FINAL_API_PERMISSION_MATRIX）

> 复核日期：2026-11-29 | 扫描：`scan_endpoint_permissions_0012.py`（运行时反射 app.routes guard 标记）

## 1. 总体统计（本次独立复跑）

| 类别 | 数量 |
|---|---|
| 业务端点（需保护） | 134 |
| 已挂载显式守卫 | 134 |
| 覆盖率 | 100% |
| 公开白名单 | 5（register/login/refresh、health/ready） |

守卫类型分布：permission 125 / authenticated 6 / role 3。

## 2. 全量端点权限矩阵（按模块）

### M15 Auth / RBAC / API Keys
| Method | Path | 守卫 | 组织/品牌校验 | 验证 |
|---|---|---|---|---|
| GET | /api/v1/auth/me | authenticated | 无（返回自身） | ✅ |
| POST | /api/v1/auth/register | 公开 | — | ✅ 合理 |
| POST | /api/v1/auth/login | 公开 | — | ✅ 合理 |
| POST | /api/v1/auth/refresh | 公开 | — | ✅ 合理 |
| GET | /api/v1/rbac/organizations | org.view | ❌ 无 org 过滤 | ⚠ 跨组织枚举 |
| POST | /api/v1/rbac/organizations | org.edit | ❌ 无 org 过滤 | ⚠ |
| GET | /api/v1/rbac/organizations/{org_id} | org.view | 中间件误判 org_id→403 | ❌ P1 |
| GET | /api/v1/rbac/organizations/{org_id}/teams | team.view | 中间件误判 | ❌ P1 |
| GET | /api/v1/rbac/organizations/{org_id}/members | org.view | 中间件误判 | ❌ P1 |
| POST | /api/v1/rbac/organizations/{org_id}/members | org.manage_users | 中间件误判 | ❌ P1 |
| POST | /api/v1/rbac/teams | team.edit | 函数内 org 归属校验 | ✅ |
| GET | /api/v1/rbac/teams/{team_id}/members | team.view | 中间件误判 | ❌ P1 |
| POST | /api/v1/rbac/teams/members | team.edit | 无 team 归属校验 | ⚠ P3 |
| DELETE | /api/v1/rbac/teams/{team_id}/members/{user_id} | team.edit | 中间件误判 | ❌ P1 |
| POST | /api/v1/rbac/brands/{brand_id}/members | brand.manage_members | 无 brand 归属校验 | ⚠ P3 |
| DELETE | /api/v1/rbac/brands/{brand_id}/members/{user_id} | brand.manage_members | 中间件误判 | ❌ P1 |
| GET | /api/v1/rbac/roles | authenticated | — | ✅ 元数据 |
| GET | /api/v1/rbac/permissions | authenticated | — | ✅ 元数据 |
| POST | /api/v1/rbac/users | role(super_admin) | — | ✅ |
| POST | /api/v1/api-keys | api_key.manage | org 校验(resolve) | ✅ |
| GET | /api/v1/api-keys | api_key.manage | org 过滤 | ✅ |
| POST | /api/v1/api-keys/{key_id}/revoke | api_key.manage | 中间件误判 key_id→403 | ❌ **P0/P1 revoke 不可用** |

### M01 品牌/产品/事实
| Method | Path | 守卫 | 校验 | 验证 |
|---|---|---|---|---|
| GET | /api/v1/brands | brand.view | ❌ 无 org/brand 过滤 | ❌ **P2 跨组织枚举** |
| POST | /api/v1/brands | brand.create | org 绑定 | ✅ |
| GET | /api/v1/brands/{brand_id} | brand.view | 中间件品牌校验 | ✅ |
| PATCH | /api/v1/brands/{brand_id} | brand.edit | 中间件品牌校验 | ✅ |
| GET | /api/v1/products | product.view | query brand_id 中间件 | ✅ |
| POST | /api/v1/products | product.edit | body brand_id 中间件 | ✅ |
| GET | /api/v1/products/{product_id} | product.view | ❌ product_id 误判 | ❌ P1 |
| PATCH | /api/v1/products/{product_id} | product.edit | ❌ 误判 | ❌ P1 |
| DELETE | /api/v1/products/{product_id} | product.edit | ❌ 误判 | ❌ P1 |
| GET | /api/v1/facts | fact.view | query brand_id | ✅ |
| POST | /api/v1/facts | fact.edit | body brand_id | ✅ |
| GET | /api/v1/facts/{fact_id} | fact.view | ❌ fact_id 误判 | ❌ P1 |
| PATCH | /api/v1/facts/{fact_id} | fact.edit | ❌ 误判 | ❌ P1 |

### M02/M03 问题库/知识
| Method | Path | 守卫 | 验证 |
|---|---|---|---|
| GET | /api/v1/questions | question.view | ✅ |
| POST | /api/v1/questions | question.edit | ✅ |
| POST | /api/v1/questions/bulk | question.edit | ✅ |
| PATCH | /api/v1/questions/{question_id} | question.edit | ❌ P1 误判 |
| DELETE | /api/v1/questions/{question_id} | question.edit | ❌ P1 误判 |
| POST | /api/v1/knowledge/documents | knowledge.upload | ✅ |
| GET | /api/v1/knowledge/documents | knowledge.view | ✅ |
| GET | /api/v1/knowledge/documents/{id} | knowledge.view | ❌ P1 误判 |
| GET | /api/v1/knowledge/documents/{id}/chunks | knowledge.view | ❌ P1 误判 |
| POST | /api/v1/knowledge/documents/{id}/reprocess | knowledge.edit | ❌ P1 误判 |
| DELETE | /api/v1/knowledge/documents/{id} | knowledge.delete | ❌ P1 误判 |
| POST | /api/v1/knowledge/search | knowledge.view | ✅ body brand_id |

### M04/M05/M06 审计/内容/信源
| Method | Path | 守卫 | 验证 |
|---|---|---|---|
| POST | /api/v1/website-audits | website_audit.run | ✅ |
| GET | /api/v1/website-audits | website_audit.view | ✅ |
| GET | /api/v1/website-audits/history | website_audit.view | ✅ |
| GET | /api/v1/website-audits/{id} | website_audit.view | ❌ P1 |
| GET | /api/v1/website-audits/{id}/pages | website_audit.view | ❌ P1 |
| POST | /api/v1/website-audits/{id}/retry | website_audit.run | ❌ P1 |
| GET | /api/v1/content/topics | content.view | ✅ |
| POST | /api/v1/content/topics | content.edit | ✅ |
| POST | /api/v1/content/assets/generate | content.edit | ✅ |
| GET | /api/v1/content/assets | content.view | ✅ |
| GET | /api/v1/content/assets/{id} | content.view | ❌ P1 |
| PATCH | /api/v1/content/assets/{id} | content.edit | ❌ P1 |
| POST | /api/v1/content/assets/{id}/fact-check | content.edit | ❌ P1 |
| POST | /api/v1/content/assets/{id}/submit|approve|reject|publish | content.edit/publish | ❌ P1 |
| GET | /api/v1/content/assets/{id}/versions | content.view | ❌ P1 |
| GET | /api/v1/authority-sources | authority.view | ✅ |
| POST | /api/v1/authority-sources | authority.edit | ✅ |
| PATCH | /api/v1/authority-sources/{id} | authority.edit | ❌ P1 |
| POST | /api/v1/authority-sources/{id}/check | authority.edit | ❌ P1 |
| GET | /api/v1/authority-sources/{id}/checks | authority.view | ❌ P1 |

### M02/M08/M09/M10/M12/M13 AI测试/竞品/增长
| Method | Path | 守卫 | 验证 |
|---|---|---|---|
| GET | /api/v1/ai-tests/platforms | ai_test.view | ✅ |
| POST | /api/v1/ai-tests/runs | ai_test.run | ✅ |
| GET | /api/v1/ai-tests/runs | ai_test.view | ✅ |
| GET | /api/v1/ai-tests/runs/{id} | ai_test.view | ❌ P1 |
| GET | /api/v1/ai-tests/runs/{id}/results | ai_test.view | ❌ P1 |
| GET | /api/v1/ai-tests/runs/{id}/metrics | ai_test.view | ❌ P1 |
| GET | /api/v1/ai-tests/trends | ai_test.view | ✅ |
| POST | /api/v1/ai-tests/runs/{id}/manual-results | ai_test.run | ❌ P1 |
| PATCH | /api/v1/ai-tests/results/{id}/review | ai_test.run | ❌ P1 |
| GET | /api/v1/competitors | competitor.view | ✅ |
| POST | /api/v1/competitors | competitor.edit | ✅ |
| PATCH | /api/v1/competitors/{id} | competitor.edit | ❌ P1 |
| GET | /api/v1/competitors/compare | competitor.view | ✅ query brand_id |
| GET | /api/v1/competitors/{id}/history | competitor.view | ❌ P1 |
| GET | /api/v1/growth/*（15 端点） | growth.view/run/edit/approve | query brand_id 端点 ✅，path UUID 端点 ❌ P1 |
| GET | /api/v1/content/m12/*（16 端点） | content.view/edit/strategy | query brand_id ✅，path UUID ❌ P1 |
| GET | /api/v1/growth/m13（12 端点） | growth.view/run | path UUID ❌ P1 |

### 仪表盘/报告/商业化/审计日志/健康
| Method | Path | 守卫 | 验证 |
|---|---|---|---|
| GET | /api/v1/dashboard/summary | dashboard.view | ✅ |
| GET | /api/v1/authority-sources/trend | authority.view | ✅ |
| GET | /api/v1/reports | report.view | ✅ |
| GET | /api/v1/reports/export | report.export | ✅ |
| GET | /api/v1/plans | authenticated（中间件公开前缀） | ✅ 定价元数据 |
| GET | /api/v1/usage/{brand_id} | report.view | ✅ brand_id |
| GET | /api/v1/ai-costs/{brand_id} | cost.view | ✅ brand_id |
| GET | /api/v1/audit-logs | role(super_admin) | ✅ |
| GET | /api/v1/audit-logs/stats | role(super_admin) | ✅ |
| GET | /health | 公开 | ✅ |
| GET | /ready | 公开 | ✅ |
| GET | /api/v1/ai/health | authenticated | ✅ |
| GET | /api/v1/ai/health/snapshot | authenticated | ✅ |

## 3. 仅认证无业务权限码的端点（6 个）

| 端点 | 合理性 |
|---|---|
| /api/v1/plans | ✅ 定价目录，无租户数据 |
| /api/v1/auth/me | ✅ 返回自身信息 |
| /api/v1/rbac/roles | ✅ 元数据字典 |
| /api/v1/rbac/permissions | ✅ 元数据字典 |
| /api/v1/ai/health | ✅ Provider 健康 |
| /api/v1/ai/health/snapshot | ✅ Provider 健康 |

结论：无"仅认证即访问业务数据"的端点。

## 4. 关键问题

1. **P0/P1**：BrandAccessMiddleware `_extract_from_path` 正则匹配路径第一个 UUID，将 org_id/key_id/fact_id/product_id/run_id 等**非品牌 UUID 误当品牌键**校验 → 合法用户访问自身资源被 403 误拦。覆盖约 40+ 端点，其中 API Key revoke 完全不可用。
2. **P2**：GET /api/v1/brands 无组织过滤，任意 brand.view（含 viewer）用户可枚举全系统品牌。
3. **P3**：rbac team/brand 成员管理端点缺少目标 team/brand 归属校验（org_admin 可改任意组织成员）。
