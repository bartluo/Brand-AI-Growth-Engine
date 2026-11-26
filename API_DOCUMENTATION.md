# API 文档（API_DOCUMENTATION）

> 在线交互文档：服务启动后访问 `/docs`（Swagger UI）与 `/openapi.json`。
> 本文件描述约定与模块划分；字段细节以 OpenAPI Schema 为唯一准确来源。

## 1. 通用约定

- Base URL：`http://<host>:8000`，业务接口统一前缀 `/api/v1`；
- 鉴权：生产 `REQUIRE_API_KEY=true` 时，所有 `/api/v1/**` 必须带请求头
  `X-API-Key: <key>`，缺失/错误返回 401；`/health`、`/ready`、`/docs` 公开；
- 请求/响应：JSON（文件上传为 `multipart/form-data`）；
- 统一错误：`{"code": "...", "message": "..."}`，常见 404 `NOT_FOUND`、
  409 `CONFLICT`、422 `VALIDATION_ERROR`；
- 分页：`?page=&page_size=`，响应 `{items,total,page,page_size}`；
- 异步任务返回 202，经队列处理，轮询对应详情接口查看状态；
- 所有指标带样本量与条件说明，不存在虚构数据。

## 2. 模块端点（共 62 个业务路径）

### 系统
- `GET /health`、`GET /ready`

### M01 品牌与产品 / 事实
- `GET/POST /api/v1/brands`、`GET/PATCH /brands/{id}`
- `GET/POST /api/v1/products`、`GET/PATCH/DELETE /products/{id}`
- `GET/POST /api/v1/facts`、`PATCH /facts/{id}`（verified 必须带来源链接）

### M03 知识引擎
- `POST /knowledge/documents`（上传，202 异步入库）
- `GET /knowledge/documents`、`GET/DELETE /documents/{id}`、`GET /documents/{id}/chunks`
- `POST /knowledge/search`（向量检索，返回来源与相似度）

### M04 官网诊断
- `POST /website-audits`（创建期 SSRF 校验，202）、`GET /website-audits`、`GET /{id}`、
  `GET /{id}/pages`、`GET /{id}/history`、`POST /{id}/retry`

### M02/M08 AI 测试
- `GET /ai-tests/platforms`（实时配置状态）
- `POST /ai-tests/runs`（202）、`GET /runs`、`GET /runs/{id}`、`GET /runs/{id}/results`、
  `GET /runs/{id}/metrics`、`GET /trends`
- `POST /runs/{id}/manual-results`（无 API 平台的人工录入）
- `PATCH /ai-tests/results/{id}/review`（人工复核等级）
- `GET/POST /questions`、`POST /questions/bulk`、`PATCH/DELETE /questions/{id}`

### M05 GEO 内容
- `GET/POST /content/topics`
- `POST /content/assets/generate`（202）、`GET /content/assets`、`GET/PATCH /assets/{id}`
- `POST /assets/{id}/fact-check|submit|approve|reject|publish`
- `GET /assets/{id}/versions`

### M06 权威信源 / M09 竞品
- `GET/POST /authority-sources`、`PATCH /{id}`、`POST /{id}/check`、`GET /{id}/checks`
- `GET /authority-sources/trend`
- `GET/POST /competitors`、`PATCH /competitors/{id}`、`GET /competitors/compare`、
  `GET /competitors/{id}/history`

### M10 增长主控
- `GET /growth/tools`（12 个统一工具定义）
- `POST /growth/runs`（INIT/AUDIT/GROWTH/MONITOR，202）、`GET /runs`、`GET /runs/{id}`、
  `GET /runs/{id}/logs`
- `POST /growth/plan`、`GET /growth/tasks`、`GET /tasks/{id}/logs`、
  `POST /tasks/{id}/cancel|retry|execute`
- `GET/POST /growth/approvals`、`POST /approvals/{id}/review`
- `GET /growth/report`

### 后台与报告
- `GET /dashboard/summary`
- `GET /reports`（五类 × 三周期）、`GET /reports/export`（markdown/csv/json 下载）

## 3. 状态机

- 内容资产：draft → reviewing → approved → published；reviewing → rejected → reviewing；
- 增长任务：open → running → done/failed/blocked/cancelled/waiting_human；
- 审批：pending → approved/rejected；
- 异步运行：queued → running → succeeded/partial/failed。

## 4. 安全约束

- SSRF：私网/环回/链路本地地址默认拒绝，本地测试需显式 `AUDIT_ALLOW_PRIVATE=true`；
- 外部影响动作必须审批，未审批执行返回 blocked；
- 错误响应不回传堆栈与密钥。
