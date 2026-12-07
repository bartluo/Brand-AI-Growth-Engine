# 01 · 后端 API 攻击面清单（P1-05）

**审计基线：** `cdc615245e86fb15e98b14c90e7825119ea894bb`（远程 master，与授权基线一致）

**枚举方式：** 对 `backend/app/routers/` 全部 20 个路由模块做 AST 级装饰器扫描
（`@router.get/post/put/patch/delete`），不依赖 OpenAPI 生成结果；
仓库中不存在 WebSocket、`add_api_route` 动态注册或 `APIRoute` 手工注册。

**路由总数：** **139**

| 模块 | 路由数 |
|---|---|
| `backend/app/routers/ai_tests.py` | 9 |
| `backend/app/routers/api_keys.py` | 3 |
| `backend/app/routers/audit_logs.py` | 2 |
| `backend/app/routers/auth.py` | 4 |
| `backend/app/routers/authority.py` | 5 |
| `backend/app/routers/brands.py` | 4 |
| `backend/app/routers/commercial.py` | 3 |
| `backend/app/routers/competitors.py` | 5 |
| `backend/app/routers/content.py` | 12 |
| `backend/app/routers/content_strategy.py` | 16 |
| `backend/app/routers/dashboard.py` | 4 |
| `backend/app/routers/facts.py` | 3 |
| `backend/app/routers/growth.py` | 15 |
| `backend/app/routers/growth_m13.py` | 12 |
| `backend/app/routers/health.py` | 4 |
| `backend/app/routers/knowledge.py` | 7 |
| `backend/app/routers/products.py` | 5 |
| `backend/app/routers/questions.py` | 5 |
| `backend/app/routers/rbac.py` | 15 |
| `backend/app/routers/website_audits.py` | 6 |
| **合计** | **139** |

**结论分布：** 存在风险 4；安全 115；待验证 4；无租户数据 1；无租户资源 15

> 说明：`安全` 不代表已通过 RLS 验证，只表示该入口在当前代码中具备
> 资源级守卫或已落入全局品牌中间件的确定性覆盖范围。`待验证` 表示
> 资源访问链存在弱校验，但未达到已确认可利用标准。

## 全量路由明细

| # | 模块 | 行号 | 方法 | 路径 | 函数 | 资源/参数 | 权限码 | 授权机制 | 结论 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `ai_tests.py` | L36 | GET | `/platforms` | `list_platforms` | — | ai_test.view | — | 无租户资源 |
| 2 | `ai_tests.py` | L58 | POST | `/runs` | `create_run` | payload | ai_test.run | 全局 BrandAccessMiddleware(body.brand_id) | 安全 |
| 3 | `ai_tests.py` | L101 | GET | `/runs` | `list_runs` | brand_id, page, page_size | ai_test.view | 全局 BrandAccessMiddleware | 安全 |
| 4 | `ai_tests.py` | L120 | GET | `/runs/{run_id}` | `get_run` | run_id | ai_test.view | require_resource_brand | 安全 |
| 5 | `ai_tests.py` | L130 | GET | `/runs/{run_id}/results` | `list_results` | run_id | ai_test.view | require_resource_brand | 安全 |
| 6 | `ai_tests.py` | L142 | GET | `/runs/{run_id}/metrics` | `run_metrics` | run_id | ai_test.view | require_resource_brand | 安全 |
| 7 | `ai_tests.py` | L150 | GET | `/trends` | `trends` | brand_id, limit | ai_test.view | 全局 BrandAccessMiddleware | 安全 |
| 8 | `ai_tests.py` | L158 | POST | `/runs/{run_id}/manual-results` | `submit_manual_answer` | run_id, payload | ai_test.run | require_resource_brand | 安全 |
| 9 | `ai_tests.py` | L197 | PATCH | `/results/{result_id}/review` | `review_result` | result_id, payload | ai_test.run | require_resource_brand | 安全 |
| 10 | `api_keys.py` | L152 | POST | `` | `create_key` | body.org_id / body.scoped_brand_ids | api_key.manage | P1-03 _authorize_key_creation（组织成员或品牌子集） | 安全 |
| 11 | `api_keys.py` | L196 | GET | `` | `list_keys` | — | api_key.manage | 按 ctx.org_id 过滤（super_admin 例外） | 安全 |
| 12 | `api_keys.py` | L209 | POST | `/{key_id}/revoke` | `revoke_key` | path.key_id → ApiKey.org_id | api_key.manage | _resolve_requester_org（组织归属） | 安全 |
| 13 | `audit_logs.py` | L25 | GET | `` | `list_audit_logs` | method, path, status_code, user_id, call_source, is_rate_limited, start_at, end_at, page, page_size | — | require_role | 安全 |
| 14 | `audit_logs.py` | L101 | GET | `/stats` | `audit_log_stats` | — | — | require_role | 安全 |
| 15 | `auth.py` | L50 | POST | `/register` | `register` | body | — | — | 无租户资源 |
| 16 | `auth.py` | L113 | POST | `/login` | `login` | body | — | — | 无租户资源 |
| 17 | `auth.py` | L143 | POST | `/refresh` | `refresh` | body | — | — | 无租户资源 |
| 18 | `auth.py` | L163 | GET | `/me` | `me` | resolved | — | require_authenticated | 安全 |
| 19 | `authority.py` | L23 | GET | `` | `list_sources` | brand_id, source_type, status, page, page_size | authority.view | 全局 BrandAccessMiddleware | 安全 |
| 20 | `authority.py` | L45 | POST | `` | `create_source` | payload | authority.edit | 全局 BrandAccessMiddleware(body.brand_id) | 安全 |
| 21 | `authority.py` | L66 | PATCH | `/{source_id}` | `update_source` | source_id, payload | authority.edit | require_resource_brand | 安全 |
| 22 | `authority.py` | L81 | POST | `/{source_id}/check` | `run_check` | source_id | authority.edit | require_resource_brand | 安全 |
| 23 | `authority.py` | L97 | GET | `/{source_id}/checks` | `list_checks` | source_id | authority.view | require_resource_brand | 安全 |
| 24 | `brands.py` | L23 | GET | `` | `list_brands` | —（列表） | brand.view | 按 ctx.org_id 过滤；org_id 为空返回空集 | 安全 |
| 25 | `brands.py` | L46 | POST | `` | `create_brand` | body(BrandCreate 无 org_id) | brand.create | require_permission(brand.create) + 服务端归属 | 安全 |
| 26 | `brands.py` | L77 | GET | `/{brand_id}` | `get_brand` | brand_id | brand.view | 全局 BrandAccessMiddleware | 安全 |
| 27 | `brands.py` | L86 | PATCH | `/{brand_id}` | `update_brand` | brand_id, payload | brand.edit | 全局 BrandAccessMiddleware | 安全 |
| 28 | `commercial.py` | L46 | GET | `/plans` | `list_plans` | — | — | require_authenticated | 无租户资源 |
| 29 | `commercial.py` | L68 | GET | `/usage/{brand_id}` | `get_usage` | brand_id | report.view | assert_brand_access | 安全 |
| 30 | `commercial.py` | L78 | GET | `/ai-costs/{brand_id}` | `get_ai_costs` | brand_id, limit | cost.view | assert_brand_access | 安全 |
| 31 | `competitors.py` | L32 | GET | `` | `list_competitors` | request, brand_id, page, page_size | competitor.view | 内联品牌断言 | 安全 |
| 32 | `competitors.py` | L51 | POST | `` | `create_competitor` | request, payload | competitor.edit | 内联品牌断言 | 安全 |
| 33 | `competitors.py` | L74 | PATCH | `/{competitor_id}` | `update_competitor` | competitor_id, payload | competitor.edit | require_resource_brand | 安全 |
| 34 | `competitors.py` | L103 | GET | `/compare` | `comparison` | request, brand_id | competitor.view | 内联品牌断言 | 安全 |
| 35 | `competitors.py` | L112 | GET | `/{competitor_id}/history` | `history` | competitor_id | competitor.view | require_resource_brand | 安全 |
| 36 | `content.py` | L50 | GET | `/topics` | `list_topics` | brand_id, content_type, status, page, page_size | content.view | 全局 BrandAccessMiddleware | 安全 |
| 37 | `content.py` | L73 | POST | `/topics` | `create_topic` | payload | content.edit | 全局 BrandAccessMiddleware(body.brand_id) | 安全 |
| 38 | `content.py` | L86 | POST | `/assets/generate` | `generate_asset` | body.topic_id → ContentTopic.brand_id | content.edit | 仅 require_permission(content.edit) | 存在风险（P1/R1） |
| 39 | `content.py` | L124 | GET | `/assets` | `list_assets` | brand_id, status, page, page_size | content.view | 全局 BrandAccessMiddleware | 安全 |
| 40 | `content.py` | L144 | GET | `/assets/{asset_id}` | `get_asset` | asset_id | content.view | require_resource_brand | 安全 |
| 41 | `content.py` | L154 | PATCH | `/assets/{asset_id}` | `update_asset` | asset_id, payload | content.edit | require_resource_brand | 安全 |
| 42 | `content.py` | L198 | POST | `/assets/{asset_id}/fact-check` | `rerun_fact_check` | asset_id | content.edit | require_resource_brand | 安全 |
| 43 | `content.py` | L234 | POST | `/assets/{asset_id}/submit` | `submit_asset` | asset_id | content.edit | require_resource_brand | 安全 |
| 44 | `content.py` | L242 | POST | `/assets/{asset_id}/approve` | `approve_asset` | asset_id, payload | content.publish | require_resource_brand | 安全 |
| 45 | `content.py` | L257 | POST | `/assets/{asset_id}/reject` | `reject_asset` | asset_id, payload | content.publish | require_resource_brand | 安全 |
| 46 | `content.py` | L267 | POST | `/assets/{asset_id}/publish` | `publish_asset` | asset_id | content.publish | require_resource_brand | 安全 |
| 47 | `content.py` | L276 | GET | `/assets/{asset_id}/versions` | `list_versions` | asset_id | content.view | require_resource_brand | 安全 |
| 48 | `content_strategy.py` | L69 | POST | `/intent` | `api_recognize_intent` | payload | content.strategy | — | 无租户资源 |
| 49 | `content_strategy.py` | L84 | GET | `/strategies` | `list_strategies` | brand_id | content.view | assert_brand_access | 安全 |
| 50 | `content_strategy.py` | L96 | POST | `/strategies/analyze` | `analyze_strategies` | brand_id | content.strategy | assert_brand_access | 安全 |
| 51 | `content_strategy.py` | L106 | POST | `/strategies/generate` | `generate_strategies` | brand_id | content.strategy | assert_brand_access | 安全 |
| 52 | `content_strategy.py` | L121 | GET | `/clusters/analyze` | `get_cluster_analysis` | brand_id | content.view | assert_brand_access | 安全 |
| 53 | `content_strategy.py` | L128 | GET | `/clusters` | `list_clusters` | brand_id | content.view | assert_brand_access | 安全 |
| 54 | `content_strategy.py` | L140 | POST | `/clusters/analyze-and-save` | `save_clusters` | brand_id | content.strategy | assert_brand_access | 安全 |
| 55 | `content_strategy.py` | L154 | GET | `/gaps` | `get_gaps` | brand_id | content.view | assert_brand_access | 安全 |
| 56 | `content_strategy.py` | L164 | POST | `/fact-verify` | `verify_facts` | 无（桩实现） | content.edit | require_permission(content.edit) | 无租户数据（桩） |
| 57 | `content_strategy.py` | L188 | POST | `/fact-verify/{asset_id}` | `verify_asset_facts` | asset_id | content.edit | require_resource_brand | 安全 |
| 58 | `content_strategy.py` | L217 | GET | `/platforms` | `get_platforms` | — | content.view | — | 无租户资源 |
| 59 | `content_strategy.py` | L223 | POST | `/adapt` | `adapt_content` | payload | content.edit | assert_brand_access | 安全 |
| 60 | `content_strategy.py` | L273 | GET | `/assets/{asset_id}/platforms` | `list_platform_versions` | asset_id | content.view | require_resource_brand | 安全 |
| 61 | `content_strategy.py` | L287 | POST | `/assets/{asset_id}/track` | `create_performance` | asset_id | content.edit | require_resource_brand | 安全 |
| 62 | `content_strategy.py` | L318 | GET | `/assets/{asset_id}/performance` | `list_performance` | asset_id | content.view | require_resource_brand | 安全 |
| 63 | `content_strategy.py` | L331 | GET | `/optimizations/{brand_id}` | `get_optimizations` | brand_id | content.view | assert_brand_access | 安全 |
| 64 | `dashboard.py` | L22 | GET | `/api/v1/dashboard/summary` | `dashboard_summary` | brand_id | dashboard.view | 全局 BrandAccessMiddleware | 安全 |
| 65 | `dashboard.py` | L28 | GET | `/api/v1/authority-sources/trend` | `authority_trend` | brand_id | authority.view | 全局 BrandAccessMiddleware | 安全 |
| 66 | `dashboard.py` | L57 | GET | `/api/v1/reports` | `get_report` | brand_id, report_type, period | report.view | 全局 BrandAccessMiddleware | 安全 |
| 67 | `dashboard.py` | L67 | GET | `/api/v1/reports/export` | `export` | brand_id, report_type, period, format | report.export | 全局 BrandAccessMiddleware | 安全 |
| 68 | `facts.py` | L23 | GET | `` | `list_facts` | brand_id, review_status, product_id, page, page_size | fact.view | 全局 BrandAccessMiddleware | 安全 |
| 69 | `facts.py` | L45 | POST | `` | `create_fact` | body.brand_id / body.product_id | fact.edit | 全局中间件(body.brand_id) | 待验证（P3） |
| 70 | `facts.py` | L65 | PATCH | `/{fact_id}` | `update_fact` | fact_id, payload | fact.edit | require_resource_brand | 安全 |
| 71 | `growth.py` | L37 | GET | `/tools` | `tools` | — | growth.view | — | 无租户资源 |
| 72 | `growth.py` | L43 | POST | `/runs` | `create_run` | payload | growth.run | 全局 BrandAccessMiddleware(body.brand_id) | 安全 |
| 73 | `growth.py` | L65 | GET | `/runs` | `list_runs` | brand_id, page, page_size | growth.view | 全局 BrandAccessMiddleware | 安全 |
| 74 | `growth.py` | L79 | GET | `/runs/{run_id}` | `get_run` | run_id | growth.view | require_resource_brand | 安全 |
| 75 | `growth.py` | L89 | GET | `/runs/{run_id}/logs` | `run_logs` | run_id | growth.view | require_resource_brand | 安全 |
| 76 | `growth.py` | L98 | POST | `/plan` | `plan` | brand_id | growth.run | 全局 BrandAccessMiddleware | 安全 |
| 77 | `growth.py` | L104 | GET | `/tasks` | `list_tasks` | brand_id, status, page, page_size | growth.view | 全局 BrandAccessMiddleware | 安全 |
| 78 | `growth.py` | L121 | GET | `/tasks/{task_id}/logs` | `task_logs` | task_id | growth.view | require_resource_brand | 安全 |
| 79 | `growth.py` | L131 | POST | `/tasks/{task_id}/cancel` | `cancel_task` | task_id | growth.edit | require_resource_brand | 安全 |
| 80 | `growth.py` | L148 | POST | `/tasks/{task_id}/retry` | `retry_task` | task_id | growth.run | require_resource_brand | 安全 |
| 81 | `growth.py` | L164 | POST | `/tasks/{task_id}/execute` | `execute` | task_id, approved | growth.run | require_resource_brand | 安全 |
| 82 | `growth.py` | L173 | POST | `/approvals` | `create_approval` | body.brand_id / body.task_id → GrowthTask.brand_id | growth.approve | 全局中间件(body.brand_id) + require_permission(growth.approve) | 存在风险（P2/R4） |
| 83 | `growth.py` | L183 | GET | `/approvals` | `list_approvals` | brand_id, status | growth.view | 全局 BrandAccessMiddleware | 安全 |
| 84 | `growth.py` | L196 | POST | `/approvals/{approval_id}/review` | `review_approval` | approval_id, payload | growth.approve | require_resource_brand | 安全 |
| 85 | `growth.py` | L212 | GET | `/report` | `report` | brand_id | growth.view | 全局 BrandAccessMiddleware | 安全 |
| 86 | `growth_m13.py` | L38 | POST | `/diagnose` | `api_diagnose` | brand_id, trigger | growth.run | 全局 BrandAccessMiddleware | 安全 |
| 87 | `growth_m13.py` | L44 | GET | `/diagnoses` | `list_diagnoses` | brand_id | growth.view | 全局 BrandAccessMiddleware | 安全 |
| 88 | `growth_m13.py` | L54 | GET | `/diagnoses/{diagnosis_id}` | `get_diagnosis` | diagnosis_id | growth.view | require_resource_brand | 安全 |
| 89 | `growth_m13.py` | L66 | GET | `/strategies` | `list_strategies` | brand_id | growth.view | 全局 BrandAccessMiddleware | 安全 |
| 90 | `growth_m13.py` | L75 | POST | `/strategies/generate` | `api_generate_strategies` | query.brand_id / query.diagnosis_id | growth.run | 全局中间件(query.brand_id) | 待验证（P3） |
| 91 | `growth_m13.py` | L90 | POST | `/plans/generate` | `api_generate_plan` | brand_id, horizon | growth.run | 全局 BrandAccessMiddleware | 安全 |
| 92 | `growth_m13.py` | L96 | GET | `/plans` | `list_plans` | brand_id | growth.view | 全局 BrandAccessMiddleware | 安全 |
| 93 | `growth_m13.py` | L106 | GET | `/plans/{plan_id}` | `get_plan` | plan_id | growth.view | require_resource_brand | 安全 |
| 94 | `growth_m13.py` | L122 | POST | `/retests/create` | `api_create_retest` | task_id | growth.run | assert_brand_access | 安全 |
| 95 | `growth_m13.py` | L139 | POST | `/retests/{retest_id}/run` | `api_run_retest` | retest_id | growth.run | require_resource_brand | 安全 |
| 96 | `growth_m13.py` | L145 | GET | `/retests` | `list_retests` | query.brand_id | growth.view | 内联 401/403 品牌断言 + 中间件 | 安全 |
| 97 | `growth_m13.py` | L172 | GET | `/cockpit` | `api_cockpit` | brand_id | growth.view | 全局 BrandAccessMiddleware | 安全 |
| 98 | `health.py` | L17 | GET | `/health` | `health` | — | — | — | 无租户资源 |
| 99 | `health.py` | L22 | GET | `/ready` | `ready` | — | — | — | 无租户资源 |
| 100 | `health.py` | L48 | GET | `/api/v1/ai/health` | `ai_provider_health` | — | — | require_authenticated | 无租户资源 |
| 101 | `health.py` | L72 | GET | `/api/v1/ai/health/snapshot` | `ai_provider_snapshot` | — | — | require_authenticated | 无租户资源 |
| 102 | `knowledge.py` | L46 | POST | `/documents` | `upload_document` | form.brand_id / form.product_id | knowledge.upload | 内联 _check_brand + 全局中间件不解析 multipart | 待验证（P3） |
| 103 | `knowledge.py` | L115 | GET | `/documents` | `list_documents` | brand_id, status, page, page_size | knowledge.view | 全局 BrandAccessMiddleware | 安全 |
| 104 | `knowledge.py` | L135 | GET | `/documents/{document_id}` | `get_document` | document_id | knowledge.view | require_resource_brand | 安全 |
| 105 | `knowledge.py` | L145 | GET | `/documents/{document_id}/chunks` | `get_document_chunks` | document_id | knowledge.view | require_resource_brand | 安全 |
| 106 | `knowledge.py` | L158 | POST | `/documents/{document_id}/reprocess` | `reprocess_document` | document_id | knowledge.edit | require_resource_brand | 安全 |
| 107 | `knowledge.py` | L174 | DELETE | `/documents/{document_id}` | `delete_document` | document_id | knowledge.delete | require_resource_brand | 安全 |
| 108 | `knowledge.py` | L192 | POST | `/search` | `search` | payload | knowledge.view | 内联品牌断言 | 安全 |
| 109 | `products.py` | L22 | GET | `` | `list_products` | brand_id, page, page_size | product.view | 全局 BrandAccessMiddleware | 安全 |
| 110 | `products.py` | L38 | POST | `` | `create_product` | payload | product.edit | 全局 BrandAccessMiddleware(body.brand_id) | 安全 |
| 111 | `products.py` | L51 | GET | `/{product_id}` | `get_product` | product_id | product.view | require_resource_brand | 安全 |
| 112 | `products.py` | L61 | PATCH | `/{product_id}` | `update_product` | product_id, payload | product.edit | require_resource_brand | 安全 |
| 113 | `products.py` | L75 | DELETE | `/{product_id}` | `deactivate_product` | product_id | product.edit | require_resource_brand | 安全 |
| 114 | `questions.py` | L22 | GET | `` | `list_questions` | brand_id, category, language, status, page, page_size | question.view | 全局 BrandAccessMiddleware | 安全 |
| 115 | `questions.py` | L48 | POST | `` | `create_question` | payload | question.edit | 全局 BrandAccessMiddleware(body.brand_id) | 安全 |
| 116 | `questions.py` | L60 | POST | `/bulk` | `bulk_create` | payload | question.edit | 全局 BrandAccessMiddleware(body.brand_id) | 安全 |
| 117 | `questions.py` | L72 | PATCH | `/{question_id}` | `update_question` | question_id, payload | question.edit | require_resource_brand | 安全 |
| 118 | `questions.py` | L87 | DELETE | `/{question_id}` | `archive_question` | question_id | question.edit | require_resource_brand | 安全 |
| 119 | `rbac.py` | L116 | GET | `/organizations` | `list_orgs` | 无（列表） | org.view | require_permission(org.view) + ctx.org_id 过滤 | 待验证（P3） |
| 120 | `rbac.py` | L127 | POST | `/organizations` | `create_org` | body, current | org.edit | — | 无租户资源 |
| 121 | `rbac.py` | L143 | GET | `/organizations/{org_id}` | `get_org` | org_id | org.view | 组织级 _assert_org_access | 安全 |
| 122 | `rbac.py` | L153 | GET | `/organizations/{org_id}/teams` | `list_org_teams` | org_id | team.view | 组织级 _assert_org_access | 安全 |
| 123 | `rbac.py` | L163 | GET | `/organizations/{org_id}/members` | `list_org_members` | org_id | org.view | 组织级 _assert_org_access | 安全 |
| 124 | `rbac.py` | L184 | POST | `/organizations/{org_id}/members` | `add_org_member` | org_id, body | org.manage_users | 组织级 _assert_org_access | 安全 |
| 125 | `rbac.py` | L211 | POST | `/teams` | `create_team` | body.org_id | team.edit | current_user org_admin 校验 | 安全 |
| 126 | `rbac.py` | L237 | GET | `/teams/{team_id}/members` | `list_team_members` | team_id | team.view | 组织级 _assert_org_access | 安全 |
| 127 | `rbac.py` | L260 | POST | `/teams/members` | `add_team_member` | body | team.edit | 组织级 _assert_org_access | 安全 |
| 128 | `rbac.py` | L283 | DELETE | `/teams/{team_id}/members/{user_id}` | `remove_team_member` | team_id, user_id | team.edit | 组织级 _assert_org_access | 安全 |
| 129 | `rbac.py` | L304 | POST | `/brands/{brand_id}/members` | `grant_brand_access` | path.brand_id / body.brand_id / body.user_id | brand.manage_members | 组织级 _assert_org_access（仅 org 归属） | 存在风险（P1/R2） |
| 130 | `rbac.py` | L339 | DELETE | `/brands/{brand_id}/members/{user_id}` | `revoke_brand_access` | path.brand_id / path.user_id | brand.manage_members | 组织级 _assert_org_access（仅 org 归属） | 存在风险（P2/R3） |
| 131 | `rbac.py` | L361 | GET | `/roles` | `list_roles` | — | — | require_authenticated | 无租户资源 |
| 132 | `rbac.py` | L378 | GET | `/permissions` | `list_permissions` | — | — | require_authenticated | 无租户资源 |
| 133 | `rbac.py` | L387 | POST | `/users` | `create_user` | body | — | require_role | 安全 |
| 134 | `website_audits.py` | L25 | POST | `` | `create_audit` | payload | website_audit.run | 全局 BrandAccessMiddleware(body.brand_id) | 安全 |
| 135 | `website_audits.py` | L49 | GET | `` | `list_audits` | brand_id, page, page_size | website_audit.view | 全局 BrandAccessMiddleware | 安全 |
| 136 | `website_audits.py` | L65 | GET | `/history` | `audit_history` | brand_id, limit | website_audit.view | 全局 BrandAccessMiddleware | 安全 |
| 137 | `website_audits.py` | L79 | GET | `/{audit_id}` | `get_audit` | audit_id | website_audit.view | require_resource_brand | 安全 |
| 138 | `website_audits.py` | L89 | GET | `/{audit_id}/pages` | `get_audit_pages` | audit_id | website_audit.view | require_resource_brand | 安全 |
| 139 | `website_audits.py` | L101 | POST | `/{audit_id}/retry` | `retry_audit` | audit_id | website_audit.run | require_resource_brand | 安全 |

## 攻击面口径说明

1. **全局中间件覆盖不是资源级授权。** `BrandAccessMiddleware` 只提取三类品牌键：
   `/api/v1/brands/` 路径前缀下的 UUID、query `brand_id`、JSON body 顶层 `brand_id`
   （`backend/app/auth/middleware.py` L43、L153-260）。body 中的 `asset_id`、
   `topic_id`、`task_id`、`document_id` 等间接资源 ID **不触发**全局品牌校验。
2. **权限码不是品牌授权。** `require_permission` 只回答“是否拥有该类能力”，
   不回答“这个资源属于哪个品牌”。
3. **本清单以源码为准。** OpenAPI 只反映参数结构，无法体现内部资源读取链，
   故未使用 OpenAPI 作为枚举来源。

## 关联报告

- 资源归属与授权矩阵：[02_RESOURCE_OWNERSHIP_AND_AUTHORIZATION_MATRIX.md](./02_RESOURCE_OWNERSHIP_AND_AUTHORIZATION_MATRIX.md)
- 异步任务与 Worker：[03_ASYNC_WORKER_TENANT_ISOLATION_AUDIT.md](./03_ASYNC_WORKER_TENANT_ISOLATION_AUDIT.md)
- 已确认漏洞与攻击证据：[04_CONFIRMED_VULNERABILITIES_AND_ATTACK_EVIDENCE.md](./04_CONFIRMED_VULNERABILITIES_AND_ATTACK_EVIDENCE.md)
- 风险登记与修复路线：[05_RISK_REGISTER_AND_REMEDIATION_ROADMAP.md](./05_RISK_REGISTER_AND_REMEDIATION_ROADMAP.md)
- 最终审计报告：[06_P1_05_FINAL_AUDIT_REPORT.md](./06_P1_05_FINAL_AUDIT_REPORT.md)
