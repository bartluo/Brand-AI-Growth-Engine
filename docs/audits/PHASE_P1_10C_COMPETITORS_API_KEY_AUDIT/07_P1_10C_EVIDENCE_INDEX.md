# 07 — P1-10C 证据索引

- 阶段：`PHASE-P1-10C-COMPETITORS-API-KEY-DEFENSE-IN-DEPTH-AUDIT-001`
- 性质：只读审计
- 基线 HEAD：`93953bcf692d7fbcb00ed3229ca376f36e3021ed`
- 用途：为 `01`–`06` 中每条结论提供“文件 : 行号 : 符号”的可复核索引。

## 1. 基线与环境

| 证据 | 值 |
|---|---|
| `git rev-parse HEAD` | `93953bcf692d7fbcb00ed3229ca376f36e3021ed` |
| `git status --porcelain` | 空（clean） |
| 最近提交 | `93953bc` / `7943569` / `9943cd6` |
| CI 基线 Run | `48803389650`（Job `150047123430` / `150047124052` / `150047124153` 全 success） |
| 本轮变更 | 仅新增本目录 7 份文档；未改任何代码/测试/迁移 |

## 2. 应用装配

| 符号 | 文件 | 行号 | 说明 |
|---|---|---|---|
| `add_middleware` 顺序 | `backend/app/main.py` | L79–L95 | 后 add 先执行；Auth L94 → BrandAccess L93 |
| `include_router(competitors.router)` | `backend/app/main.py` | L112 | Competitors 在全局中间件链内 |

## 3. Competitors 路由（`backend/app/routers/competitors.py`，113 行）

| 符号 | 行号 | 关键内容 |
|---|---|---|
| `router` | L19 | `prefix="/api/v1/competitors"` |
| `_check_brand` | L22–L27 | **L24 `if ctx.user_id is not None and not ctx.is_super_admin`**（跳过 API Key） |
| `list_competitors` | L30–L46 | L34 `brand_id` query；L40 `_check_brand`；L41 `Competitor.brand_id == brand_id` |
| `create_competitor` | L49–L68 | L53 `_check_brand`；L54–L55 `db.get(Brand)`；L56 创建；L61–L66 快照 |
| `update_competitor` | L71–L98 | L72–L73 `require_permission` + `require_resource_brand`；L79 `exclude_unset`；L86–L95 快照 |
| `comparison` | L101–L106 | L103 `brand_id` query；L105 `_check_brand`；L106 `compare_competitors` |
| `history` | L109–L113 | L110–L111 `require_permission` + `require_resource_brand`；L113 `competitor_history` |
| DELETE 路由 | — | **不存在**（仅上述 5 个装饰器） |

## 4. 认证中间件（`backend/app/auth/middleware.py`，255 行）

| 符号 | 行号 | 关键内容 |
|---|---|---|
| `_BRAND_PATH_PREFIX` | L43 | `"/api/v1/brands/"` |
| `_PUBLIC_PREFIXES` | L46–L52 | 公开前缀白名单 |
| `AuthMiddleware.dispatch` | L97–L150 | 唯一认证入口 |
| API Key 提取 | L109 | `headers.get("x-api-key") or query_params.get("api_key")` |
| API Key 分支 | L130–L138 | `authenticate_db_key or authenticate_static_env_key`；失败→匿名 |
| `request.state` 写入 | L141–L146 | `auth` / `rbac_auth_error` / `brand_id` |
| `BrandAccessMiddleware.dispatch` | L156–L207 | 品牌隔离 |
| path 提取 | L166 | `_extract_from_path` |
| query 提取 | L168–L169 | `_extract_from_query` |
| body 提取 | L170–L171 | 仅 POST/PUT/PATCH |
| 无 brand_id | L174–L175 | 放行，交端点依赖 |
| strict 未认证 | L181–L185 | 401 |
| 宽松未认证 | L188–L189 | 放行 |
| super_admin | L191–L192 | 放行 |
| 品牌越权 | L194–L202 | 403 `RBAC_BRAND_ACCESS_DENIED` |
| 回写 state | L204–L206 | `brand_id` / `_body` |
| `_extract_from_path` | L210–L225 | 仅 `/api/v1/brands/` 下 UUID |
| `_extract_from_query` | L228–L235 | `brand_id` |
| `_extract_from_body` | L238–L255 | 顶层 `brand_id`；不校验 Content-Type |

## 5. 认证上下文与依赖

| 符号 | 文件 | 行号 | 关键内容 |
|---|---|---|---|
| `AuthContext` | `backend/app/auth/context.py` | L14–L58 | 字段定义 |
| `is_authenticated` | 同上 | L32–L33 | `auth_type != "anonymous"` |
| `can_access_brand` | 同上 | L35–L45 | anonymous→False；super_admin→True；L45 `bid in brand_ids` |
| `get_auth_context` | `backend/app/auth/dependencies.py` | L22–L27 | 读 `request.state.auth` |
| `require_authenticated` | 同上 | L69 | 仅要求已认证 |
| `require_permission` | 同上 | L126–L149 | L136–L138 strict 匿名 401；L142–L146 缺权限 403 |
| `require_resource_brand` | `backend/app/auth/resource_guard.py` | L51–L91 | L69–L71 非法 UUID return；L73–L75 不存在 return；L80–L83 strict 401；L84–L85 super_admin；L86–L90 越权 403 |
| `assert_brand_access` | 同上 | L26–L48 | 不判断 `user_id`；strict 匿名 401；越权 403 |
| `require_resource_org` | 同上 | L94–L133 | 组织归属守卫 |

## 6. API Key 服务（`backend/app/auth/api_key_service.py`，201 行）

| 符号 | 行号 | 关键内容 |
|---|---|---|
| `_KEY_PREFIX` | L21 | `"bage_"` |
| `hash_key` | L29–L30 | SHA-256 hex |
| `key_prefix` | L33–L35 | 前 12 字符 |
| `_role_permissions` | L38–L44 | 联表 `RolePermission`/`Role` |
| `create_api_key` | L47–L104 | L68–L69 禁 super_admin；L70–L71 scope 校验；L72–L73 互斥；L77–L84 品牌属 org；L87–L100 落库 |
| `_build_context_from_record` | L107–L137 | L113–L116 organization_all；L117–L118 restricted；L120–L125 权限交集；L127–L137 返回 ctx（`user_id=None` L128、`is_super_admin=False` L136） |
| `authenticate_db_key` | L140–L162 | L146–L148 查库；**L149 status/revoked_at**；L151–L158 expires_at；L159–L161 更新 last_used_at |
| `authenticate_static_env_key` | L165–L191 | L170–L174 `hmac.compare_digest`；L177–L189 全量模式；L191 默认收敛 |
| `revoke_api_key` | L194–L201 | `status="revoked"` + `revoked_at` |

## 7. 数据模型与 Schema

| 符号 | 文件 | 行号 | 关键内容 |
|---|---|---|---|
| `Competitor` | `backend/app/models/competitor.py` | L14 | 模型类 |
| `Competitor.brand_id` | 同上 | L18–L19 | FK `brands.id`，`ondelete=RESTRICT`，NOT NULL，index |
| `Competitor.status` | 同上 | L31 | `String(20)`，default `active` |
| `CompetitorSnapshot` | 同上 | L43 | 模型类 |
| `CompetitorSnapshot.competitor_id` | 同上 | L49–L50 | FK `competitors.id`，CASCADE |
| `CompetitorSnapshot.brand_id` | 同上 | L53 | **NOT NULL，无 FK（冗余）** |
| `CompetitorCreate.brand_id` | `backend/app/schemas/competitor.py` | L10 | 顶层 `uuid.UUID` |
| `CompetitorUpdate` | 同上 | L23–L34 | **无 `brand_id` 字段**；L34 `status` 正则 |
| `CompetitorOut` | 同上 | L37–L53 | 输出含 `brand_id` |

## 8. 服务层（`backend/app/competitor/compare.py`，126 行）

| 符号 | 行号 | 关键内容 |
|---|---|---|
| `_brand_feature_matrix` | L22–L28 | `Product.brand_id == brand_id, status=="active"` |
| `feature_diff` | L31–L39 | 纯函数 |
| `_ai_cooccurrence` | L42–L60 | `AITestRun.brand_id == brand_id` 子查询 |
| `compare_competitors` | L63–L105 | L64 `uuid.UUID`；L66–L71 `Competitor.brand_id`；L73–L77 `ContentTopic.brand_id`；**无身份参数** |
| `competitor_history` | L108–L126 | **L113–L117 仅按 `competitor_id` 查询，无品牌过滤** |

## 9. 间接路径

| 符号 | 文件 | 行号 | 关键内容 |
|---|---|---|---|
| `dashboard_summary` | `backend/app/routers/dashboard.py` | L20–L23 | 无 `assert_brand_access` |
| `authority_trend` | 同上 | L26–L31 | 同上 |
| `get_report` | 同上 | L55–L62 | 无 `assert_brand_access` |
| `export` | 同上 | L65–L73 | 同上 |
| `build_report` | `backend/app/dashboard/reports.py` | L30–L53 | L47–L48 `report_type=="competitor"` → `compare_competitors` |
| `create_run` | `backend/app/routers/growth.py` | L41–L60 | L59 `enqueue_agent_run` |
| `list_runs` | 同上 | L63–L74 | query brand_id |
| `_verify_brand_access` | `backend/app/worker/queue.py` | L109–L121 | 入队前 `can_access_brand` |
| `enqueue_agent_run` | 同上 | L252 | 入队 |
| `_verify_api_key_authorization` | 同上 | L349–L414 | 读库复核 Key（fail-closed） |
| `_verify_entity_and_authorize` | 同上 | L417–L452 | L426–L429 实体品牌一致；L445–L447 API Key 分支 |
| `run_growth_agent` | 同上 | L599–L633 | L618–L625 调授权校验 |
| `run_agent` | `backend/app/growth/orchestrator.py` | L39–L102 | L48 `brand = str(run.brand_id)`（DB 真值）；L55/L61 `mode=="AUDIT"` → `competitor_scan` |
| `ToolSpec competitor_scan` | `backend/app/growth/tools.py` | L59 | 声明 |
| `t_competitor_scan` | 同上 | L268–L271 | L271 `compare_competitors(payload["brand_id"])`，无内建断言 |

## 10. 权限种子（`backend/alembic/versions/0012_api_key_scoping_audit_context.py`）

| 符号 | 行号 | 关键内容 |
|---|---|---|
| `competitor.view` | L28 | 权限码定义 |
| `competitor.edit` | L29 | 权限码定义 |
| `org_admin` | L44 | 全部新增权限（含 view+edit） |
| `brand_manager` | L45–L48 | L47 含 `competitor.view`/`competitor.edit` |
| `content_editor` | L54–L57 | L55 含 `competitor.view` |
| `analyst` | L59–L62 | L60 含 `competitor.view` |
| `viewer` | L63–L66 | L64 含 `competitor.view` |

## 11. 生产配置守卫（`backend/app/core/config.py`）

| 符号 | 行号 | 关键内容 |
|---|---|---|
| `env_api_key_full_access` | L75 | 默认 `False` |
| `rbac_strict` | L88 | 默认 `False`（dev） |
| 生产校验 | L127–L131 | L128–L129 生产必须 `RBAC_STRICT=true`；L130–L131 禁止 `ENV_API_KEY_FULL_ACCESS=true` |

## 12. 测试证据

| 测试 | 文件 | 行号 | 真实断言 |
|---|---|---|---|
| `test_feature_diff_matrix` | `backend/tests/test_competitor_compare.py` | L5–L10 | shared/brand_only/competitor_only/coverage |
| `test_feature_diff_empty_brand` | 同上 | L13–L14 | `coverage is None` |
| `test_scope_brand_200_other_brand_403` | `backend/tests/test_stage16_1_api_key_security.py` | L99–L117 | 作用域内 `/brands/{id}` 200；同组织未授权 403 |
| `test_cross_org_brand_403` | 同上 | L120–L134 | 跨组织 `/brands/{id}` 403 |
| `test_revoked_key_401` | 同上 | L137–L150 | `status=="revoked"`；`authenticate_db_key is None` |
| `test_expired_key_401` | 同上 | L153–L163 | `authenticate_db_key is None` |
| `test_static_env_key_default_converged` | 同上 | L166–L181 | `len(ctx.brand_ids)==0`；`/brands/{id}` 403 |
| `test_permission_codes_intersection_no_escalation` | 同上 | L184–L198 | `content.edit` 不在；`brand.view` 在 |
| `test_t12_revoked_after_enqueue_rejected` | `backend/tests/test_p1_10f_api_key_worker_authorization.py` | L693 | 入队后撤销 → Worker 拒绝 |
| `test_t13_expired_after_enqueue_rejected` | 同上 | L706 | 入队后过期 → 拒绝 |
| `test_t26_growth_agent_api_key_end_to_end` | 同上 | L932 | 经 `_api_key_task_e2e`；入队 `mode="GROWTH"`（L524） |
| `_api_key_task_e2e` | 同上 | L853–L910 | 断言 `source=="api_key"`、`api_key_id`、`brand_id`、`entity_id`、明文不入队、合法 `status=="ok"` |
| T14 生命周期回归 | `backend/tests/test_p1_10e_api_key_brand_ownership.py` | L573–L612 | `/brands/{id}` 200/403/401/401 |
| competitors 关键词 | `backend/tests/security_audit/test_p1_05_attack_surface.py` | — | `grep -i competitor` **无命中** |

## 13. 风险 → 证据映射

| 风险编号 | 主要证据位置 |
|---|---|
| RISK-P1-10C-01 | `competitors.py` L22–L27（尤其 L24）；对照 `resource_guard.py` L26–L48 |
| RISK-P1-10C-02 | `competitors.py` L53–L56；`middleware.py` L170–L171、L194–L202 |
| RISK-P1-10C-03 | `compare.py` L63–L105、L108–L126 |
| RISK-P1-10C-04 | `routers/dashboard.py` L20–L73；`dashboard/reports.py` L47–L48 |
| RISK-P1-10C-05 | 第 12 节全部；`04` 文档第 3 节清单 |
| RISK-P1-10C-06 | `models/competitor.py` L53；`competitors.py` L63、L92 |
| RISK-P1-10C-07 | `growth/tools.py` L268–L271；`worker/queue.py` L349–L414 |
| RISK-P1-10C-08 | `api_key_service.py` L186、L191；`dependencies.py` L142–L146 |

## 14. 复核命令（只读）

```powershell
git rev-parse HEAD
git log --oneline -3
git status --porcelain
```

```powershell
# 路由清单
Select-String -Path "backend\app\routers\competitors.py" -Pattern "@router"
# 中间件顺序
Select-String -Path "backend\app\main.py" -Pattern "add_middleware"
# API Key 生命周期校验
Select-String -Path "backend\app\auth\api_key_service.py" -Pattern "status != |revoked_at|expires_at"
# 测试覆盖
Select-String -Path "backend\tests\*.py" -Pattern "competitor" -CaseSensitive:$false
```

## 15. 文档清单

| 文件 | 内容 |
|---|---|
| `01_P1_10C_ATTACK_SURFACE_INVENTORY.md` | 路由、中间件、入口、间接路径清单 |
| `02_P1_10C_API_KEY_AUTH_CHAIN.md` | 创建→存储→解析→作用域→权限→拦截全链 |
| `03_P1_10C_COMPETITOR_RESOURCE_OWNERSHIP.md` | 模型归属、逐端点校验、同组织跨品牌、IDOR |
| `04_P1_10C_ATTACK_MATRIX_AND_TEST_GAPS.md` | A1–A12 矩阵、13 项测试覆盖判定 |
| `05_P1_10C_REMEDIATION_DESIGN.md` | 风险分级、修复设计、回归清单、最小范围 |
| `06_P1_10C_FINAL_AUDIT_REPORT.md` | 12 问结论、风险汇总、声明 |
| `07_P1_10C_EVIDENCE_INDEX.md` | 本文件：文件:行号:符号索引 |
