# 数据库设计

> 文档版本：v0.1（阶段 0 规划稿）
> 数据库：PostgreSQL 16 + pgvector；所有表结构通过 Alembic 迁移落地

---

## 1. 通用约定

1. 主键：`id UUID PRIMARY KEY DEFAULT uuid_generate_v4()`。
2. 时间：`TIMESTAMPTZ`，UTC 存储；统一含 `created_at`、`updated_at`。
3. 软删除：业务主数据表含 `status` 枚举或 `deleted_at`，不物理删除主数据。
4. 多品牌隔离：除 `ai_platforms` 等全局字典表外，所有表带 `brand_id UUID NOT NULL REFERENCES brands(id)`，并建索引；启用 RLS 策略。
5. 外键统一 `ON DELETE RESTRICT`（防误删），关联快照/日志类用 `ON DELETE CASCADE` 时逐表注明。
6. JSONB 字段存放半结构化配置与报告，GIN 索引按需创建。
7. 向量字段：`embedding vector(N)`，N 由 Embedding 适配器配置（默认 1536），HNSW 索引。
8. 命名：表名复数蛇形；外键 `<单数>_id`；索引 `ix_<表>_<字段>`；唯一约束 `uq_<表>_<字段>`。

## 2. 枚举类型（Alembic 建枚举）

| 枚举名 | 取值 |
|---|---|
| brand_status | `active`, `paused`, `archived` |
| fact_status | `draft`, `verified`, `stale`, `revoked` |
| doc_status | `pending`, `processing`, `ready`, `failed` |
| run_status | `queued`, `running`, `succeeded`, `failed`, `cancelled` |
| trigger_type | `manual`, `scheduled`, `workflow`, `api` |
| sentiment | `positive`, `neutral`, `negative`, `unknown` |
| content_status | `draft`, `fact_checking`, `pending_approval`, `approved`, `published`, `rejected`, `archived` |
| publish_status | `pending`, `publishing`, `published`, `failed` |
| task_status | `open`, `in_progress`, `blocked`, `done`, `cancelled` |
| audit_type | `technical`, `robots`, `structured_data`, `rendering` |

---

## 3. 表设计明细

### 3.1 brands（品牌空间，多品牌根表）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| name | VARCHAR(120) | NOT NULL，品牌显示名 |
| slug | VARCHAR(80) | NOT NULL，URL/标识用 |
| legal_name | VARCHAR(200) | 可选，法人主体名 |
| logo_url | TEXT | |
| website_url | TEXT | NOT NULL，官网根地址 |
| description | TEXT | 品牌简介 |
| status | brand_status | NOT NULL DEFAULT active |
| config | JSONB | 品牌级配置（限流、默认模型键等） |
| created_at / updated_at | TIMESTAMPTZ | NOT NULL |

索引：`uq_brands_slug UNIQUE(slug)`；`ix_brands_status`。
关系：被全部业务表以 `brand_id` 引用，为多品牌隔离根。

### 3.2 products（产品）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id，NOT NULL |
| name | VARCHAR(200) | NOT NULL |
| sku | VARCHAR(120) | 品牌内产品编码 |
| category | VARCHAR(120) | 产品类目 |
| description | TEXT | |
| specs | JSONB | 参数规格 |
| launch_date | DATE | 上市日期 |
| status | VARCHAR(20) | active/discontinued |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`uq_products_brand_sku UNIQUE(brand_id, sku)`；`ix_products_brand_id`；`ix_products_category`。
关系：多对一 brands；被 brand_facts 以多态 subject 引用。

### 3.3 brand_facts（品牌事实库，M01/M03 核心）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| fact_type | VARCHAR(40) | profile/claim/statistic/contact/faq/pricing |
| subject_type | VARCHAR(40) | brand/product/organization |
| subject_id | UUID | 多态主体（如 products.id） |
| content | TEXT | NOT NULL，事实陈述 |
| source_url | TEXT | 来源地址，事实类必填 |
| source_type | VARCHAR(40) | official/doc/web/ai_generated |
| confidence | NUMERIC(4,3) | 0–1 置信度 |
| status | fact_status | NOT NULL DEFAULT draft |
| verified_at / effective_from / effective_to | TIMESTAMPTZ/DATE | 核验与有效期 |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`ix_brand_facts_brand_status (brand_id, status)`；`ix_brand_facts_subject (subject_type, subject_id)`；`GIN(content)` 全文索引。
关系：多对一 brands；无 source_url 的 AI 生成事实不得进入 verified。

### 3.4 knowledge_documents（知识文档）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| title | VARCHAR(300) | NOT NULL |
| doc_type | VARCHAR(40) | article/manual/faq/webpage/file |
| source_uri | TEXT | 原始来源 URL 或对象存储键 |
| source_type | VARCHAR(40) | upload/crawl/import |
| content_hash | CHAR(64) | SHA-256，去重 |
| language | VARCHAR(10) | 如 zh-CN |
| token_count | INTEGER | |
| status | doc_status | NOT NULL DEFAULT pending |
| embedding_model | VARCHAR(120) | 实际使用的模型标识 |
| meta | JSONB | 作者、抓取时间等 |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`uq_knowledge_documents_hash UNIQUE(brand_id, content_hash)`；`ix_kd_brand_status (brand_id, status)`。
关系：一对多 knowledge_chunks（CASCADE）。

### 3.5 knowledge_chunks（知识切块与向量）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| document_id | UUID | FK→knowledge_documents.id ON DELETE CASCADE |
| brand_id | UUID | FK→brands.id（冗余便于 RLS 与过滤） |
| chunk_index | INTEGER | 文档内序号 |
| content | TEXT | NOT NULL |
| chunk_hash | CHAR(64) | NOT NULL |
| embedding | vector(1536) | 维度随配置，迁移显式声明 |
| token_count | INTEGER | |
| meta | JSONB | 标题路径、表格标记 |
| created_at | TIMESTAMPTZ | |

索引：`uq_knowledge_chunks_doc_idx UNIQUE(document_id, chunk_index)`；`ix_kc_brand_id`；向量 HNSW（余弦距离）；`GIN(content)` 全文索引。
关系：多对一 knowledge_documents、brands。

### 3.6 competitors（竞品）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id（归属监测方品牌） |
| name | VARCHAR(200) | NOT NULL |
| slug | VARCHAR(80) | NOT NULL |
| website_url | TEXT | |
| industry | VARCHAR(120) | |
| notes | TEXT | |
| status | VARCHAR(20) | active/archived |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`uq_competitors_brand_slug UNIQUE(brand_id, slug)`；`ix_competitors_brand_id`。
关系：一对多 competitor_snapshots。

### 3.7 competitor_snapshots（竞品公开信息快照）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| competitor_id | UUID | FK→competitors.id CASCADE |
| brand_id | UUID | FK→brands.id |
| snapshot_type | VARCHAR(40) | website/content/pricing/news/ai_mention |
| data | JSONB | NOT NULL，结构化快照 |
| source_url | TEXT | NOT NULL |
| content_hash | CHAR(64) | 变化对比依据 |
| collected_at | TIMESTAMPTZ | NOT NULL |
| created_at | TIMESTAMPTZ | |

索引：`ix_cs_competitor_time (competitor_id, collected_at DESC)`；`GIN(data)`。
关系：多对一 competitors、brands。

### 3.8 keywords（关键词）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| term | VARCHAR(200) | NOT NULL |
| language | VARCHAR(10) | |
| intent | VARCHAR(20) | informational/commercial/transactional/navigational |
| search_volume | INTEGER | 外部获取，可为空 |
| difficulty | NUMERIC(5,2) | |
| cluster_id | UUID | 同表自引用，关键词聚类 |
| status | VARCHAR(20) | active/archived |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`uq_keywords_brand_term UNIQUE(brand_id, term)`；`ix_keywords_brand_intent`。
关系：一对多 query_questions；自引用 cluster。

### 3.9 query_questions（AI 测试问题集）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| keyword_id | UUID | FK→keywords.id，可空 |
| question_text | TEXT | NOT NULL |
| context | VARCHAR(120) | 场景标签（选型/价格/对比等） |
| frequency | VARCHAR(20) | daily/weekly/monthly |
| priority | SMALLINT | 1–5 |
| status | VARCHAR(20) | active/archived |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`ix_qq_brand_priority (brand_id, priority)`；`ix_qq_keyword_id`。
关系：多对一 brands、keywords；被 ai_test_results 引用。

### 3.10 ai_platforms（AI 平台字典，全局表，无 brand_id）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| code | VARCHAR(40) | NOT NULL，平台编码 |
| name | VARCHAR(120) | NOT NULL |
| vendor | VARCHAR(120) | 供应方 |
| adapter_key | VARCHAR(80) | NOT NULL，对应适配器注册键 |
| capabilities | JSONB | 支持能力（文本/多模态/引用） |
| status | VARCHAR(20) | active/disabled |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`uq_ai_platforms_code UNIQUE(code)`。
关系：一对多 ai_test_runs。仅允许字典种子初始化，不产生业务脏数据。

### 3.11 ai_test_runs（AI 测试运行）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| platform_id | UUID | FK→ai_platforms.id |
| test_type | VARCHAR(30) | visibility/recommendation/citation |
| trigger_type | trigger_type | NOT NULL |
| status | run_status | NOT NULL DEFAULT queued |
| total_queries | INTEGER | |
| succeeded_queries / failed_queries | INTEGER | 进度统计 |
| config | JSONB | 温度、超时、限流快照 |
| error_summary | TEXT | 失败原因聚合 |
| started_at / finished_at | TIMESTAMPTZ | |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`ix_ai_test_runs_brand_time (brand_id, created_at DESC)`；`ix_ai_test_runs_status`；`ix_ai_test_runs_platform`。
关系：一对多 ai_test_results。

### 3.12 ai_test_results（单题测试结果）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| run_id | UUID | FK→ai_test_runs.id CASCADE |
| brand_id | UUID | FK→brands.id |
| question_id | UUID | FK→query_questions.id，可空 |
| query_text | TEXT | NOT NULL |
| mentioned | BOOLEAN | NOT NULL，是否提及品牌 |
| rank_position | SMALLINT | 同类品牌中的出现位次，可空 |
| sentiment | sentiment | NOT NULL DEFAULT unknown |
| answer_excerpt | TEXT | 脱敏摘录 |
| answer_hash | CHAR(64) | 原始响应哈希 |
| raw_response_ref | TEXT | 对象存储键，原始响应留档 |
| latency_ms | INTEGER | |
| token_usage | JSONB | 输入/输出 token |
| created_at | TIMESTAMPTZ | |

索引：`ix_ai_test_results_run (run_id)`；`ix_ai_test_results_brand_mentioned (brand_id, mentioned)`。
关系：多对一 run、question；一对多 citations。

### 3.13 citations（回答引用）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| result_id | UUID | FK→ai_test_results.id CASCADE |
| brand_id | UUID | FK→brands.id |
| source_url | TEXT | NOT NULL |
| source_domain | VARCHAR(200) | NOT NULL |
| title | VARCHAR(300) | |
| citation_order | SMALLINT | 回答中的引用序号 |
| url_type | VARCHAR(30) | official/media/forum/wiki/other |
| created_at | TIMESTAMPTZ | |

索引：`ix_citations_result`；`ix_citations_brand_domain (brand_id, source_domain)`。
关系：多对一 ai_test_results；域名可与 authority_sources 关联分析。

### 3.14 content_assets（GEO 内容资产，M05）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| title | VARCHAR(300) | NOT NULL |
| asset_type | VARCHAR(30) | article/faq/whitepaper/script |
| topic | VARCHAR(200) | 选题/关键词 |
| status | content_status | NOT NULL DEFAULT draft |
| outline | JSONB | 大纲 |
| body | TEXT | 正文 Markdown |
| fact_check_report | JSONB | 逐条引用核验结果 |
| ai_model | VARCHAR(120) | 生成所用模型标识 |
| author_id | UUID | 责任人（用户表预留） |
| version | INTEGER | NOT NULL DEFAULT 1 |
| published_at | TIMESTAMPTZ | |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`ix_content_assets_brand_status (brand_id, status)`；`GIN(topic)` 可选。
关系：一对多 content_publications；状态流转写 audit_logs。

### 3.15 content_publications（发布记录，M07）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| asset_id | UUID | FK→content_assets.id |
| brand_id | UUID | FK→brands.id |
| platform_code | VARCHAR(40) | NOT NULL，发布目标平台 |
| external_id | VARCHAR(200) | 平台侧内容 ID |
| external_url | TEXT | 发布后的回链 |
| status | publish_status | NOT NULL DEFAULT pending |
| approval_id | UUID | 关联审批记录（audit_logs 或独立审批表） |
| error_detail | TEXT | |
| published_at | TIMESTAMPTZ | |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`uq_publications_asset_platform UNIQUE(asset_id, platform_code)`；`ix_publications_brand_status`。
关系：多对一 content_assets。

### 3.16 authority_sources（权威信源，M06）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| name | VARCHAR(200) | NOT NULL |
| domain | VARCHAR(200) | NOT NULL |
| source_type | VARCHAR(30) | media/wiki/industry/government/forum/community |
| domain_rating | NUMERIC(5,2) | 外部评级，可空 |
| relationship | VARCHAR(30) | none/partner/mentioned/verified |
| status | VARCHAR(20) | active/watch/archived |
| last_checked_at | TIMESTAMPTZ | |
| meta | JSONB | 联系方式、合作记录 |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`uq_authority_sources_brand_domain UNIQUE(brand_id, domain)`；`ix_authority_brand_status`。
关系：可与 citations 按 domain 做分析关联（非硬外键）。

### 3.17 website_audits（官网技术审计，M04）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| url | TEXT | NOT NULL |
| audit_type | audit_type | NOT NULL |
| status | run_status | NOT NULL DEFAULT queued |
| score | NUMERIC(5,2) | 0–100 |
| report | JSONB | 问题项、证据、建议 |
| adapter_version | VARCHAR(40) | 诊断规则版本，支持回溯 |
| error_detail | TEXT | |
| started_at / finished_at | TIMESTAMPTZ | |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`ix_website_audits_brand_time (brand_id, created_at DESC)`；`ix_website_audits_status`；`GIN(report)`。
关系：多对一 brands；报告内问题可派生 growth_tasks。

### 3.18 growth_tasks（增长任务，M10）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| source_module | VARCHAR(20) | M01–M10 来源模块 |
| source_ref | UUID | 来源记录 ID（如 audit/run） |
| title | VARCHAR(300) | NOT NULL |
| description | TEXT | |
| priority | SMALLINT | 1–5 |
| status | task_status | NOT NULL DEFAULT open |
| assignee_id | UUID | 负责人，可空 |
| due_date | DATE | |
| approval_required | BOOLEAN | NOT NULL DEFAULT TRUE |
| payload | JSONB | 执行所需上下文 |
| result_summary | TEXT | 完成结论与效果 |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`ix_growth_tasks_brand_status (brand_id, status)`；`ix_growth_tasks_assignee`；`ix_growth_tasks_source (source_module, source_ref)`。
关系：多对一 brands；状态机变更全部写 audit_logs。

### 3.19 metrics_daily（每日指标）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id |
| metric_date | DATE | NOT NULL |
| metric_key | VARCHAR(80) | NOT NULL，如 ai_visibility_rate |
| metric_value | NUMERIC(18,4) | NOT NULL |
| dimensions | JSONB | 平台、类目等维度 |
| created_at / updated_at | TIMESTAMPTZ | |

索引：`uq_metrics_daily UNIQUE(brand_id, metric_date, metric_key, dimensions)`；`ix_metrics_brand_key_date (brand_id, metric_key, metric_date DESC)`。
关系：多对一 brands；由 Worker 每日聚合写入。

### 3.20 audit_logs（审计日志）

| 字段 | 类型 | 约束/说明 |
|---|---|---|
| id | UUID | PK |
| brand_id | UUID | FK→brands.id，系统级操作可空 |
| actor_type | VARCHAR(20) | user/worker/workflow/system |
| actor_id | VARCHAR(120) | 执行者标识 |
| action | VARCHAR(80) | 如 content.approve / publish.execute |
| entity_type | VARCHAR(80) | 实体表名 |
| entity_id | UUID | 实体主键 |
| before_state / after_state | JSONB | 变更前后快照 |
| request_id | VARCHAR(80) | 链路追踪 ID |
| ip_address | INET | |
| created_at | TIMESTAMPTZ | NOT NULL DEFAULT now() |

索引：`ix_audit_logs_brand_time (brand_id, created_at DESC)`；`ix_audit_logs_entity (entity_type, entity_id)`；`ix_audit_logs_request`。
关系：只追加不更新不删除；分区策略后续按月表分区。

---

## 4. 实体关系总览（Mermaid ER 简图）

```mermaid
erDiagram
    brands ||--o{ products : has
    brands ||--o{ brand_facts : owns
    brands ||--o{ knowledge_documents : owns
    knowledge_documents ||--o{ knowledge_chunks : contains
    brands ||--o{ competitors : monitors
    competitors ||--o{ competitor_snapshots : has
    brands ||--o{ keywords : tracks
    keywords ||--o{ query_questions : groups
    ai_platforms ||--o{ ai_test_runs : targets
    brands ||--o{ ai_test_runs : runs
    ai_test_runs ||--o{ ai_test_results : produces
    ai_test_results ||--o{ citations : includes
    brands ||--o{ content_assets : creates
    content_assets ||--o{ content_publications : publishes
    brands ||--o{ authority_sources : manages
    brands ||--o{ website_audits : audits
    brands ||--o{ growth_tasks : drives
    brands ||--o{ metrics_daily : aggregates
```

## 5. 多品牌隔离落地方式

1. 应用层：所有 ORM 查询经 Service 层强制注入 `brand_id` 过滤；Pydantic Schema 不接受客户端传入越权 brand_id（从令牌上下文取）。
2. 数据库层：开启 RLS，策略示例：`USING (brand_id = current_setting('app.brand_id')::uuid)`；连接池每次借出连接时设置会话变量。
3. 全局字典表（ai_platforms）单独策略：只读共享。
4. 测试必须包含"跨品牌访问返回空/403"的用例，作为每阶段回归项。
