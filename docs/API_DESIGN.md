# REST API 设计

> 文档版本：v0.1（阶段 0 规划稿）
> 基础路径：`/api/v1`；OpenAPI 文档由 FastAPI 自动生成于 `/docs`（开发环境）

---

## 1. 通用约定

1. 风格：RESTful 资源命名，资源名复数；JSON 请求/响应；时间 ISO 8601 UTC。
2. 认证：`Authorization: Bearer <access_token>`；登录与刷新令牌接口除外。
3. 品牌上下文：从 JWT 解析 `brand_id`，客户端不可通过参数切换越权品牌空间。
4. 分页：`?page=1&page_size=20`，响应含 `items / total / page / page_size`。
5. 排序过滤：`?sort=-created_at&status=open`；复杂查询走各资源的筛选端点。
6. 异步任务：创建接口返回 `202 Accepted` + 任务/运行 ID，前端轮询状态端点或订阅 SSE。
7. 统一错误结构：

```json
{ "code": "TASK_NOT_FOUND", "message": "任务不存在", "request_id": "req_..." }
```

8. 所有写操作记录 `audit_logs`；副作用类接口要求 `X-Approval-Id` 审批头。
9. 限流按角色与品牌维度在 Nginx/应用层两级实施，超限返回 `429`。

## 2. 系统与认证（前置接口）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/health` | 进程存活探针（无鉴权） |
| GET | `/ready` | DB/Redis 连通性就绪探针（无鉴权） |
| POST | `/api/v1/auth/login` | 登录获取令牌 |
| POST | `/api/v1/auth/refresh` | 刷新访问令牌 |
| GET | `/api/v1/auth/me` | 当前用户与权限 |

## 3. 各业务 API 组

### 3.1 `/api/v1/brands` — 品牌空间（M01）

管理品牌档案与多品牌空间。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/brands` | 品牌列表（管理员可见多品牌） |
| POST | `/brands` | 创建品牌空间 |
| GET | `/brands/{id}` | 品牌详情 |
| PATCH | `/brands/{id}` | 更新档案/配置 |
| POST | `/brands/{id}/switch` | 切换当前工作品牌上下文 |
| GET | `/brands/{id}/facts` | 品牌事实列表（对接 M03） |
| POST | `/brands/{id}/facts` | 新增事实（无来源的 AI 事实禁止 verified） |
| PATCH | `/brands/{id}/facts/{fact_id}` | 编辑/核验事实 |

### 3.2 `/api/v1/products` — 产品（M01）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/products` | 产品列表（支持 category 过滤） |
| POST | `/products` | 新增产品 |
| GET | `/products/{id}` | 产品详情 |
| PATCH | `/products/{id}` | 更新产品 |
| DELETE | `/products/{id}` | 停用产品（软删除） |

### 3.3 `/api/v1/knowledge` — 知识引擎（M03）

文档上传、入库、切块、向量化与检索；入库为异步任务。

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/knowledge/documents` | 文档列表与处理状态 |
| POST | `/knowledge/documents` | 上传/登记文档，返回 202 + 任务 ID |
| GET | `/knowledge/documents/{id}` | 文档详情与切块数 |
| POST | `/knowledge/documents/{id}/reprocess` | 换模型重建向量 |
| DELETE | `/knowledge/documents/{id}` | 删除文档（级联切块，记审计） |
| GET | `/knowledge/chunks` | 切块浏览（调试/校对） |
| POST | `/knowledge/search` | 混合检索：向量+关键词，返回 chunk 与分数 |
| POST | `/knowledge/ask` | 带引用问答（输出必须含来源） |

### 3.4 `/api/v1/website-audits` — 官网技术诊断（M04）

| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/website-audits` | 创建审计任务（202，Worker 执行 Playwright） |
| GET | `/website-audits` | 审计历史列表 |
| GET | `/website-audits/{id}` | 审计详情：评分、问题、证据 |
| GET | `/website-audits/{id}/issues` | 问题清单（支持严重级过滤） |
| POST | `/website-audits/{id}/retry` | 失败重试 |
| GET | `/website-audits/summary` | 趋势汇总（供仪表盘） |

### 3.5 `/api/v1/ai-tests` — AI 可见性与推荐测试（M02/M08）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/ai-tests/platforms` | 平台字典与适配器能力 |
| POST | `/ai-tests/runs` | 创建测试运行（选平台+问题集，202） |
| GET | `/ai-tests/runs` | 运行历史与状态 |
| GET | `/ai-tests/runs/{id}` | 运行详情与进度 |
| POST | `/ai-tests/runs/{id}/cancel` | 取消运行 |
| GET | `/ai-tests/runs/{id}/results` | 单题结果（提及/位次/情感） |
| GET | `/ai-tests/runs/{id}/citations` | 引用域名分析 |
| POST | `/ai-tests/experiments` | 对照实验（A/B 问题集/复测） |
| GET | `/ai-tests/visibility-metrics` | 可见性指标趋势（对接 metrics_daily） |

### 3.6 `/api/v1/content` — GEO 内容工厂（M05/M07）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/content/assets` | 内容资产列表（按状态过滤） |
| POST | `/content/assets` | 创建资产/触发 Agent 草稿（202） |
| GET | `/content/assets/{id}` | 资产详情含版本与核查报告 |
| PATCH | `/content/assets/{id}` | 人工编辑正文 |
| POST | `/content/assets/{id}/fact-check` | 触发事实核查 |
| POST | `/content/assets/{id}/submit-approval` | 提交审批 |
| POST | `/content/assets/{id}/approve` | 审批通过（审批人角色） |
| POST | `/content/assets/{id}/reject` | 驳回并注明原因 |
| POST | `/content/publications` | 发起发布（需审批 ID，202） |
| GET | `/content/publications` | 发布记录与回链 |
| POST | `/content/publications/{id}/retry` | 发布失败重试 |

### 3.7 `/api/v1/competitors` — 竞品情报（M09）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/competitors` | 竞品列表 |
| POST | `/competitors` | 新增竞品 |
| PATCH | `/competitors/{id}` | 编辑竞品 |
| POST | `/competitors/{id}/snapshots` | 触发公开信息快照采集（202） |
| GET | `/competitors/{id}/snapshots` | 快照历史 |
| GET | `/competitors/compare` | 品牌对比分析（可见性/信源/内容） |

### 3.8 `/api/v1/authority` — 权威信源（M06）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/authority/sources` | 信源列表（类型/关系过滤） |
| POST | `/authority/sources` | 登记信源 |
| PATCH | `/authority/sources/{id}` | 更新评级/合作状态 |
| POST | `/authority/discover` | 触发信源发现任务（基于 citations 与搜索） |
| GET | `/authority/coverage` | 引用覆盖率分析 |

### 3.9 `/api/v1/growth-tasks` — 增长任务（M10）

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/growth-tasks` | 任务看板（状态/优先级/负责人过滤） |
| POST | `/growth-tasks` | 手工建任务 |
| GET | `/growth-tasks/{id}` | 任务详情含来源追溯 |
| POST | `/growth-tasks/{id}/claim` | 领取任务 |
| POST | `/growth-tasks/{id}/transition` | 状态流转（open/in_progress/blocked/done） |
| POST | `/growth-tasks/generate` | 触发规则引擎自动生成任务 |
| GET | `/growth-tasks/metrics` | 任务吞吐与阻塞统计 |

### 3.10 `/api/v1/reports` — 报告

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/reports/overview` | 总览看板聚合数据 |
| GET | `/reports/visibility` | AI 可见性报告（按平台/时间） |
| GET | `/reports/website` | 官网健康度报告 |
| GET | `/reports/content` | 内容生产与发布报告 |
| POST | `/reports/export` | 异步导出 PDF/CSV（202 + 下载任务） |

## 4. Webhook / 回调约定

1. n8n 与 Worker 回调统一走 `/api/v1/webhooks/{source}`，校验签名头 `X-Signature`。
2. 回调 payload 同样视为不可信输入，Schema 校验失败返回 422 并记日志。
3. 发布平台回调只更新 `content_publications`，不直接改资产状态。

## 5. 版本与兼容策略

1. URL 路径版本 `/api/v1`；破坏性变更升版本，旧版本至少保留一个迭代周期。
2. 响应字段只增不删；废弃字段在 OpenAPI 标注 `deprecated`。
3. 每个接口在 FastAPI 中声明 `response_model`，自动生成带 Schema 的 OpenAPI 文档。
