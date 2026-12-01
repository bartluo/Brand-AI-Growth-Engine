# 阶段 16.1.1 最终验收补证 — F-01 非品牌 UUID 资源合法访问矩阵

> 任务：Stage 16.1.1 — Final Acceptance Gap Closure（缺口二 / F-01）
> 实测时间窗：2026-11-30（Asia/Shanghai，+08:00）
> 执行方式：真实 JWT（`Authorization: Bearer`）+ 本地 dev PostgreSQL（`bage`），`RBAC_STRICT=true`，TestClient 真实 HTTP，无 mock。
> 证据脚本：[backend/scripts/_final_gap_closure.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_final_gap_closure.py)
> 原始结果：[backend/scripts/_gap_closure_results.json](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_gap_closure_results.json)
> 判定标记：PASS / FAIL / NOT IMPLEMENTED / NOT TESTED / STATIC ONLY。

---

## 1. 测试目标与身份

任务要求对 5 类**非品牌 UUID 资源**执行本组织合法访问，验证资源归属中间件（`require_resource_brand`）**不误拦**合法主体；同时保留既有 Organization / Fact / Product / Team / API Key 5 类合法访问证据（见第 4 节，引用前序报告，不重跑）。

- 测试身份：gapA（真实注册 JWT，Org-A `0c5b16d3-a5e4-40c9-9ea5-2640bbc1dcec` 的 org_admin）。
- 资源归属：5 类资源全部挂在 Org-A 的 `brand_a`（`2326a3ad-6b8a-4211-a0bc-b956478c884c`）下。
- 资源经 ORM 在 dev 库真实写入并提交，再走真实 GET HTTP 路径读取（非直接 ORM 读取替代）。
- 每条记录同时打印 `resource_org`（经 `brand.org_id` 反查）与 `actor_org`（JWT 解析的 `ctx.org_id`），两者一致方可证明"本组织"。

---

## 2. 五类非品牌 UUID 资源合法访问（G2.1–G2.5）

各详情/列表端点均叠加 `Depends(require_resource_brand(...))` + `Depends(require_permission(...))`（STATIC ONLY，源码逐行核对）。

| 用例 | 资源 | 真实请求（GET，Bearer JWT） | 资源归属 org | 用户组织 org | 状态码 | 判定 |
|---|---|---|---|---|---|---|
| G2.1 | Knowledge Document | `GET /api/v1/knowledge/documents/{document_id}` | `0c5b16d3…dcec` | `0c5b16d3…dcec` | **200** | **PASS** |
| G2.2 | Website Audit | `GET /api/v1/website-audits/{audit_id}` | `0c5b16d3…dcec` | `0c5b16d3…dcec` | **200** | **PASS** |
| G2.3 | Content Asset | `GET /api/v1/content/assets/{asset_id}` | `0c5b16d3…dcec` | `0c5b16d3…dcec` | **200** | **PASS** |
| G2.4 | AI Test Run | `GET /api/v1/ai-tests/runs/{run_id}` | `0c5b16d3…dcec` | `0c5b16d3…dcec` | **200** | **PASS** |
| G2.5 | Competitor | `GET /api/v1/competitors?brand_id={brand_a}`（列表） | `0c5b16d3…dcec` | `0c5b16d3…dcec` | **200**，列表含目标 `contains_target=true` | **PASS** |

关键事实与边界：

- **Competitor 无 `GET /{id}` 详情路由**（STATIC ONLY：路由树仅有 `GET /competitors` 列表与 `GET /competitors/{id}/history`）。按"不得虚构端点"原则，G2.5 用真实存在的列表接口验证，查询参数带本组织 `brand_id`，响应 `Page.items` 中确认包含刚写入的竞品。不标记 NOT IMPLEMENTED，因为列表访问本身是该资源合法的真实读路径。
- G2.4 AI Test Run 的 `platform_id` 为 NOT NULL 外键，脚本从 `ai_platforms` 表取真实平台行（`AIPlatform`）构造，未伪造平台；当前 dev 库存在可用平台，故未触发 NOT TESTED。
- 5 类资源 `resource_org == actor_org` 完全一致，且全部返回 200，证明 `require_resource_brand` 对**同组织合法主体正确放行**，未发生误拦。

### 测试数据真实写入字段（节选，证明非空壳）

- `KnowledgeDocument(brand_id, title, doc_type, source_uri, source_type, content_hash, status, meta, doc_version)`
- `WebsiteAudit(brand_id, target_url, root_domain, max_depth, max_pages, status, score_breakdown, report)`
- `ContentAsset(brand_id, title, content_type, target_audience, target_question, keywords, outline, body, status, current_version, generation_meta, fact_check_report, quality_scores)`（`content_assets` 表真实字段）
- `AITestRun(brand_id, platform_id, test_type, trigger_type, status, web_search, total/succeeded/failed_queries, config, metrics)`
- `Competitor(brand_id, name, website_url, status, products, pricing, features, content_themes, public_sources)`

---

## 3. 跨组织越权对照（G2.6，证明守卫反向有效）

同一批资源，改用 gapB（Org-B `dd42904b…a9ff7` 的 JWT）请求，期望被资源归属守卫拒绝：

| 资源 | 跨组织请求身份 | 实测状态码 | 判定 |
|---|---|---|---|
| Knowledge Document | gapB（Org-B） | **403** | **PASS** |
| Website Audit | gapB（Org-B） | **403** | **PASS** |
| Content Asset | gapB（Org-B） | **403** | **PASS** |
| AI Test Run | gapB（Org-B） | **403** | **PASS** |

对照意义：同一条 `require_resource_brand` 守卫，对同组织 gapA 放行 200、对跨组织 gapB 拒绝 403，双向行为正确，排除"守卫整体失效（全放行）"或"守卫误拦一切（全 403）"两种极端缺陷。Competitor 的跨组织隔离已由列表按 `brand_id` 过滤 + F-03 品牌列表组织隔离（前序 `total=0` 证据）覆盖，本节不重复构造。

---

## 4. 既有五类资源合法访问证据（保留，不重跑）

下列 5 类的本组织合法访问已在 2026-11-30 新鲜回归中通过，证据保留于 [STAGE16_1_1_FINAL_AUTHORIZATION_EVIDENCE.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_AUTHORIZATION_EVIDENCE.md) 与 [STAGE16_1_1_FINAL_REGRESSION_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_REGRESSION_REPORT.md) 第 4 节专项 1，本次按任务要求**原样保留、不篡改、不替换、不重跑**：

| 资源 | 既有结论 | 状态 |
|---|---|---|
| Organization | strict 下本组织合法访问 200，未被误拦 | 保留 PASS |
| Fact（BrandFact） | 同上 | 保留 PASS |
| Product | 同上 | 保留 PASS |
| Team | 同上 | 保留 PASS |
| API Key | 同上 | 保留 PASS |

---

## 5. 缺口二汇总

| 判定 | 数量 | 用例 |
|---|---|---|
| PASS | 9 | G2.1–G2.5（5 类合法 200）+ G2.6（4 类跨组织 403 对照） |
| NOT IMPLEMENTED | 0 | Competitor 无详情端点但列表为真实读路径，已用列表验证，不属未实现 |
| NOT TESTED | 0 | AI 平台可用，G2.4 正常执行 |
| FAIL | 0 | — |

**缺口二结论：PASS。** 5 类非品牌 UUID 资源对本组织真实 JWT 合法访问全部 200，资源归属中间件无误拦；跨组织对照全部 403，反向证明守卫有效；既有 Organization/Fact/Product/Team/API Key 合法访问证据完整保留。无新增安全问题。
