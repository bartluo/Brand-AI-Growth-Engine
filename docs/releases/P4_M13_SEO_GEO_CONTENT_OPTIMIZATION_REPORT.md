# P4-M13 SEO/GEO 内容优化建议与执行闭环 交付报告

- 阶段：P4-M13（SEO/GEO 内容优化建议与执行闭环）
- 分支：`master`
- 授权基线：`134884f3b59cc09a5481afaca0819c19c3a3638a`（P4-M12 收尾）
- 功能提交：`962126c0c181166f00472e28354cce9a5969e8eb`
- CI Run：`49286913720`（对应 HEAD `962126c`，三个 Job 全部 success）

---

## 一、本阶段实际完成的功能

### 1. 搜索机会识别引擎（真实数据驱动）

基于 M12 已持久化的 `SearchPerformanceDaily` / `WebAnalyticsDaily` / `AnalyticsPageMapping` 识别五类机会：

| 机会类型 | 识别依据（全部来自真实数据） | 关键限制 |
| --- | --- | --- |
| `low_ctr` | 页面曝光 ≥ 阈值且 CTR 低于同品牌基准的比例阈值；证据含曝光、点击、CTR、品牌基准 CTR、数据日期 | 只按 CTR 差距与曝光规模评分，不断言"标题有问题"，标题方向仅作为建议 |
| `ranking_opportunity` | 页面平均排名落在可优化区间且有实际曝光；附带该页面真实搜索词与点击/曝光 | 明确标注平均排名≠某关键词精确排名 |
| `content_gap` | 真实搜索词（query 维度）出现在页面报告但页面内容未覆盖该词组合 | 仅形成"待人工确认"的主题补充建议，不推断搜索意图事实 |
| `performance_decline` | 近 14 天与上一个 14 天点击对比（曝光/CTR/排名同时展示） | 只描述数据变化，不声称惩罚或算法更新；数据不足直接跳过 |
| `geo_coverage_gap` | 有曝光但内容未覆盖的搜索词 → 生成问答/定义/步骤/案例/结构化建议 | 强制标记为"内容优化建议"，不声称已测得 AI 引用率、AI 排名或品牌提及率 |

- 只使用 `match_status="confirmed"` 的页面映射；未匹配页面（如 `/other`）计入 `unmatched_page_count`，不生成任务。
- 无连接、无数据时返回 `data_state="not_connected"` / `insufficient_data=true`，`score=null`，不产生伪评分。
- 全部阈值集中在后端 `backend/app/seo_optimization/engine.py` 的 `RULES`，通过 `GET /rules` 暴露给界面说明，前端不散落阈值。

### 2. 评分与优先级

- 每类机会的证据中都写明公式，例如低 CTR：`55% × CTR 差距比例 + 45% × 曝光规模`；排名机会：`60% × 排名可优化程度 + 40% × 曝光规模`。
- `score_high=70` / `score_medium=45` 映射 `high` / `medium` / `low` 三档优先级。
- 品牌基准来自该品牌自身总量层数据（`page=""`、`query=""` 且 `device/country` 为空），不同品牌不混合计算。
- 去重：同一 `(brand_id, content_asset_id, opportunity_type)` 存在未完成任务时不重复创建，由服务层查询 + 部分唯一索引 `uq_seo_optimization_tasks_open` + `IntegrityError` 兜底三层保证。

### 3. 优化任务管理与状态机

- 新增持久化模型 `SEOOptimizationTask` / `SEOOptimizationTaskHistory`，覆盖需求文档中的全部字段（含 `evidence_snapshot`、`baseline_metrics`、`date_range`、`source_connection_ids`、`source_data_updated_at`、`suggested_*`、`geo_suggestions`、`unverified_flags`、`ai_generation_meta`、`baseline_version(_id)`、`resulting_content_version_id`、`approved_by`、`rejected_by`、`review_note`、`completed_at` 等）。
- 状态迁移完全由后端控制：`suggested → pending_review → approved → version_created → content_review → scheduled → published → monitoring → completed`，另有 `rejected` / `closed`。前端 `PATCH /tasks/{id}` 只接受建议类字段，不接受状态。
- 任务推进到 `content_review` / `scheduled` / `published` / `monitoring` 时不靠人工点按钮，而是读取真实 `ContentSchedule` 与 `PublishingRecord` 自动同步（`/sync` 与扫描时批量推进）。
- 证据快照在创建时冻结，后续数据同步不覆盖历史证据（有专项测试锁定）。

### 4. 优化建议生成

- 复用项目既有 LLM 适配器（`app.adapters.llm.get_llm`），未新建 AI 基础设施。
- 生成内容包含：SEO 标题、关键词与搜索意图匹配、大纲调整、正文重写、GEO 结构与问答建议、需人工核实事项。
- 系统提示词硬性禁止：虚构产品参数/公司信息/客户案例/统计数字/研究结论/外部引用；机械堆关键词；无提示删除原文事实；声称 AI 搜索表现。
- 失败路径明确：`AI_NOT_CONFIGURED` / `AI_PROVIDER_ERROR` / `AI_INVALID_RESPONSE` / `AI_EMPTY_RESPONSE`，失败信息写入 `ai_generation_meta` 与任务历史并落库，接口返回 502 + 业务错误码，**不会写入任何静态假内容**。
- 生成结果仅是建议，任何情况下都不会自动批准或自动发布。

### 5. 人工审批与创建新 ContentVersion（核心闭环）

- 批准（`POST /tasks/{id}/approve`）幂等，记录 `approved_by/approved_at` 与历史。
- 创建新版本（`POST /tasks/{id}/create-version`）：
  1. 校验任务为 `approved`、内容资产存在且品牌一致；
  2. 复用既有 `ContentVersion` 快照机制：先取当前版本为基线，`current_version + 1`，写入新 `ContentVersion`（`status="draft"`、`change_note` 记录任务来源）；
  3. 复用既有 `evaluate_asset`（事实核验 + 七维质量评分）生成 `fact_check_report` / `quality_scores`；
  4. 内容资产状态回到 `draft`，必须重新走 M08 审核；不覆盖历史版本、不改动历史发布记录；
  5. 回填 `baseline_version(_id)`、`resulting_content_version_id`、`resulting_version`、`version_created_at`，任务进入 `version_created`；
  6. 已创建过则直接返回（幂等）；建议与原内容一致返回 409 `NO_CHANGES`；缺少可核验来源返回 422 `NO_SOURCES`，任务不会被标成完成。
- 版本差异：`GET /tasks/{id}/versions/diff` 返回原版本与新版本标题/正文/状态及 `changed` 标记。

### 6. 优化效果追踪

- `GET /tasks/{id}/performance` 与 `GET /performance?content_asset_id=`：
  - 基线区间：发布日前一天向前 28 天；观察区间：发布日当天至今天（显式返回区间与说明）。
  - 发布时间只认 `version_created_at` 之后真实的 `PublishingRecord(publish_status="published", published_at)`；不存在则 `published_at=null` 且不计算观察期，绝不用"创建版本日期"冒充发布日。
  - 只统计已确认关联的页面 URL / path；缺失连接、缺失数据、数据延迟、URL 未匹配分别以 `not_connected` / `no_data` / notes / `unmatched` 表达。
  - 缺失数据一律为 `null`，不做补零。
  - 变化率仅在两侧都有值时计算，否则返回 `rate=null` + `reason`；接口固定返回"变化不等于因果效果"的说明。

### 7. 前端 `/seo-optimization` 工作台

- 接入侧边导航（"内容优化"）、`layout.tsx` 布局前缀、`ROLE_MENUS`（super_admin / org_admin / brand_manager / content_editor）。
- 总览卡片：高优先级未完成、待审批、已创建新版本、已发布待观察、已完成、新增机会、未匹配页面、数据状态与说明。
- 机会列表：类型/优先级/评分/页面 URL/证据文本/是否已有未完成任务，可一键创建任务。
- 任务列表：类型、优先级、状态、关键词搜索、分页、刷新。
- 任务详情：原内容与当前版本、关联发布 URL、识别原因与评分公式、未核实提醒、AI 元信息（含失败原因）、建议编辑（说明/标题/关键词/大纲/正文）、GEO 建议、操作按钮（生成/保存草稿/提交审批/批准/驳回含原因/创建新版本/同步进展/关闭）、版本差异、效果对比表、历史记录。
- 状态处理：加载、空数据、无权限（`seo-forbidden`）、接口失败、数据不足全部为真实状态，无假数据填充。
- 编辑权限按 `generate_content`、审批权限按 `publish_content` 控制；只读角色看不到任何写操作按钮。

---

## 二、关键代码与 API

### 后端

| 文件 | 作用 |
| --- | --- |
| `backend/app/models/seo_optimization.py` | `SEOOptimizationTask` / `SEOOptimizationTaskHistory`、状态与机会类型常量、部分唯一索引 |
| `backend/alembic/versions/0019_seo_content_optimization.py` | 迁移 0019（down_revision `0018`） |
| `backend/app/seo_optimization/engine.py` | 规则参数 `RULES`、五类机会识别、评分与证据、概览统计 |
| `backend/app/seo_optimization/generator.py` | 提示词、消息构造、JSON 解析、失败分类、未核实提醒 |
| `backend/app/seo_optimization/service.py` | 扫描落库与去重、任务 CRUD、状态机、审批、创建版本、差异、效果追踪、历史 |
| `backend/app/schemas/seo_optimization.py` | 请求/响应模型（`TaskUpdate` 不含状态字段） |
| `backend/app/routers/seo_optimization.py` | 18 个端点，统一 `AuthContext` + 权限 + 品牌校验 |
| `backend/app/worker/queue.py` | `scan_seo_opportunities` 任务与每日 04:10 cron，复用既有签名/fencing/身份校验 |

### API（前缀 `/api/v1/seo-optimization`）

`GET /rules`、`GET /opportunities`、`POST /opportunities/scan`、`GET /overview`、
`GET /tasks`、`POST /tasks`、`GET /tasks/{id}`、`PATCH /tasks/{id}`、
`POST /tasks/{id}/generate`、`/submit`、`/approve`、`/reject`、`/create-version`、`/close`、`/complete`、`/sync`、
`GET /tasks/{id}/history`、`GET /tasks/{id}/versions/diff`、`GET /tasks/{id}/performance`、`GET /performance`。

- 权限：查看 `content.view`、编辑/生成/提交/创建版本 `content.edit`、批准/驳回 `content.publish`。
- 所有写操作服务端校验状态与归属；跨品牌任务返回 404/403；不暴露任何第三方凭证。

### 前端

`frontend/src/app/seo-optimization/page.tsx`、`SeoOptimizationPanel.tsx`、`__tests__/seo-optimization.page.test.tsx`；
改动 `frontend/src/components/side-nav.tsx`、`frontend/src/app/layout.tsx`、`frontend/src/lib/auth.ts`、`frontend/src/app/__tests__/protected-pages.test.tsx`。

---

## 三、数据库迁移

- 版本：`0019`（`0019_seo_content_optimization.py`），`down_revision = "0018"`，`alembic heads` 单 head。
- 新建：`seo_optimization_tasks`（41 列）、`seo_optimization_task_history`（10 列）。
- 约束与索引（已在临时库实测）：主键 2 个、外键 5 个（`brand_id` RESTRICT、`content_asset_id` CASCADE、`source_mapping_id`/`baseline_version_id`/`resulting_content_version_id` SET NULL）、普通索引 7 个、部分唯一索引 `uq_seo_optimization_tasks_open (brand_id, content_asset_id, opportunity_type) WHERE task_status IN (未完成状态集合)`。
- 迁移链路验证（临时库 `bage_m13_verify`）：`upgrade head → current=0019 → downgrade base → current=空 → upgrade head → current=0019`，完成后已删除临时库。

---

## 四、测试数量与结果

### 后端

- 专项：`backend/tests/test_p4_m13_seo_optimization.py` —— **15 passed**，覆盖：五类机会识别与真实证据、无数据不生成伪评分、证据快照冻结、AI 生成成功、AI 失败明确且不造假内容、状态机与权限、驳回原因与重新提交、创建版本保留历史并回到审核、无变化/无来源拒绝、跨品牌隔离、筛选分页、效果追踪使用确认 URL 与真实发布日期、缺失数据为 null 不补零、关闭与历史、既有模块回归。
- 全量：`779 passed, 3 skipped`（M12 收尾基线 764 passed / 3 skipped，本阶段新增 15 条）。
- 接口权限覆盖测试 `test_stage16_1_endpoint_permissions.py`：5 passed（新路由未引入未受保护端点）。

### 前端

- Vitest 全量：**17 个测试文件 / 411 tests passed**（含本阶段新增 `seo-optimization.page.test.tsx` 11 条：列表、空/未连接、筛选分页、编辑保存、提交/批准/创建版本、驳回必填原因、版本差异、效果对比与"缺失不显示为 0"、扫描成功与失败、无权限面板、只读角色按钮隐藏）。
- `tsc --noEmit`：通过。
- `next build`：通过（新增路由 `/seo-optimization` 7.76 kB）。

### 数据库

- 单 head、全新库 upgrade、downgrade、再次 upgrade：本地与 CI 双通过。

### CI

- 前端 Job 已纳入 Vitest，数据库 Job 已纳入 downgrade/upgrade 循环（本阶段新增）。

---

## 五、最终 master HEAD 与 CI 结果

- 最终 HEAD：功能提交 `962126c0c181166f00472e28354cce9a5969e8eb`，其后仅为文档提交（本报告），不改变功能代码
- 功能提交 CI Run ID：`49286913720`（对应 `962126c`）
- 报告提交 `512dee6` 的 CI Run ID：`49288598023`（同样三个 Job 全部 success）

| Job | 名称 | 结果 |
| --- | --- | --- |
| 1 | `Database Migrations (Alembic + pgvector)` | ✅ success（含单 head 断言、全新库 upgrade、幂等 upgrade、downgrade base、再次 upgrade） |
| 2 | `Backend Tests (pytest)` | ✅ success（5m20s） |
| 3 | `Frontend Checks (tsc + Vitest + Next build)` | ✅ success（1m18s，Vitest 步骤真实执行） |

---

## 六、真实 AI / 真实 Google 数据 / 生产环境验证情况

| 项目 | 状态 | 说明 |
| --- | --- | --- |
| 真实 AI 服务联通 | **PARTIAL** | 本地 `llm_provider=openai-compatible` 已配置，实际调用到达提供商（`provider=doubao`、`model=doubao-seed-2.1-lite`），返回 `429 AccountQuotaExceeded`。系统按设计记录为 `AI_PROVIDER_ERROR` + `QUOTA_EXHAUSTED`，未写入任何虚构建议。**在配额可用的账号上可直接成功，无需改代码。** |
| 真实 Search Console / GA4 数据 | **NOT_VERIFIED** | 本环境无真实 Google OAuth 授权与站点数据；机会识别、证据、效果追踪均以 M12 真实数据链路为输入，使用测试数据完成端到端验证。 |
| AI 搜索引擎引用数据 | **不适用** | 当前无 AI 搜索引用数据源，GEO 建议一律标记为内容优化建议，不声称 AI 引用率/AI 排名/品牌提及率。 |
| 生产环境 | **NOT_VERIFIED** | 本阶段仅在本地与 CI 环境完成验证，未部署到生产。 |

---

## 七、尚未验证事项

1. 真实 Search Console / GA4 账号下的机会识别与效果对比数值（需真实 OAuth 授权与至少 28 天数据）。
2. 真实 AI 配额可用时的建议生成质量与事实一致性（当前被账号配额阻断，仅验证了失败路径与错误暴露）。
3. 从"创建优化版本 → 审核通过 → 排期 → 真实平台发布 → 观察 7 天进入 monitoring"的完整时间线（需要真实发布目标平台与时间跨度）。
4. 前端在真实浏览器中的交互走查（本阶段为 Vitest + 构建验证，未做浏览器端人工验收）。
5. 生产部署与线上数据库迁移执行。
