# P4-M12 SEO/GEO 数据分析与搜索表现工作台交付报告

## 1. 授权与交付基线

- 项目：Brand AI Growth Engine
- 仓库：https://github.com/bartluo/Brand-AI-Growth-Engine
- 分支：`master`
- 授权基线：`d56c1ce917103a6c2c7802d89196a3c472a8f46f`
- 功能提交：`0fdafb1755ac81c1ffddc38074ca38c635581bcd`
  - `feat(analytics): add P4-M12 SEO/GEO analytics workbench`
- 本报告为随后的 `docs(release)` 提交；最终 `master` HEAD 即为该报告提交。
- 迁移版本：`0018`（`down_revision = 0017`，单一 head）

## 2. 完成范围

在 P4-M07 ~ P4-M11 已闭环能力之上，新增真实的 SEO/GEO 只读数据分析基础设施：

- 未重写内容生产、审核、发布、排期、活动与 RBAC 系统；
- 未重写 P1-10E-R1，未新建微服务；
- 未虚构任何搜索表现、点击、曝光、会话或转化数据；
- 未把模拟 OAuth 描述为真实授权。

## 3. 数据模型与迁移

迁移 `0018_seo_geo_analytics.py` 新增 5 张表：

| 模型 | 关键字段 |
| --- | --- |
| `AnalyticsConnection` | `brand_id`、`provider`（`google_search_console` / `google_analytics_4`）、`property_id`、`property_name`、`encrypted_credentials`、`credential_fingerprint`、`connection_status`、`oauth_state_hash`、`oauth_state_expires_at`、`last_sync_at`、`last_error`、`created_by`、时间戳 |
| `SearchPerformanceDaily` | `brand_id`、`connection_id`、`date`、`query`、`page`、`device`、`country`、`search_type`、`clicks`、`impressions`、`ctr`、`average_position`、`source`、`synced_at` |
| `WebAnalyticsDaily` | `brand_id`、`connection_id`、`date`、`page_path`、`source`(会话来源)、`medium`、`device_category`、`country`、`sessions`、`total_users`、`new_users`、`engaged_sessions`、`engagement_rate`、`conversions`、`event_count`、`page_views`、`provider`、`synced_at` |
| `AnalyticsSyncJob` | `brand_id`、`connection_id`、`provider`、`date_from`、`date_to`、`sync_status`、`started_at`、`completed_at`、`rows_received`、`rows_written`、`error_code`、`error_message`、`retry_count`、`triggered_by` |
| `AnalyticsPageMapping` | `brand_id`、`content_asset_id`、`content_version_id`、`publishing_record_id`、`url`、`normalized_url`、`match_source`、`match_status`、`confirmed_by`、`confirmed_at` |

约束与索引：

- `analytics_connections`：`(brand_id, provider, property_id)` 唯一；`brand_id+provider`、`connection_status`、`oauth_state_hash` 索引。
- `search_performance_daily`：`(brand_id, connection_id, date, query, page, device, country, search_type)` 唯一 + 品牌/日期、品牌/页面、品牌/搜索词、连接/日期索引。
- `web_analytics_daily`：`(brand_id, connection_id, date, page_path, source, medium, device_category, country)` 唯一 + 品牌/日期、品牌/页面、连接/日期索引。
- `analytics_page_mappings`：`(brand_id, normalized_url)` 唯一，保证同一品牌同一页面不会重复关联。
- 维度未使用的取值为空字符串（而非 NULL），使唯一键在 PostgreSQL 下真正生效，避免重复行。

迁移验证：

1. `alembic heads` → `0018 (head)`，单一 head。
2. 全新数据库 `bage_m12_verify` 上 `upgrade head` → `0018`。
3. `alembic current` → `0018`。
4. `downgrade base` 全链路回落成功。
5. 再次 `upgrade head` → `0018`。
6. 临时验证库已删除。

## 4. Google 连接器

模块：`backend/app/analytics/`

| 文件 | 职责 |
| --- | --- |
| `google_api.py` | 唯一的 HTTP 边界（`httpx`，超时可控）。按状态码/原因映射为可重试或不可重试错误：401 → `CREDENTIALS_EXPIRED`；429 或 `rateLimitExceeded` → `RATE_LIMITED`（可重试，支持 `Retry-After`）；`quotaExceeded` → `QUOTA_EXCEEDED`（不重试）；5xx/网络/超时 → 可重试；400/403/404 → 不重试。 |
| `google_oauth.py` | 授权 URL 构造、code 换 token、refresh token 换 access token、state 生成/哈希/过期、token 新鲜度判断。任一步都不向前端返回密钥。 |
| `search_console.py` | `searchAnalytics/query` 只读查询：`clicks`/`impressions`/`ctr`/`position`，维度 `date`/`query`/`page`/`device`/`country`/`search_type`，`startRow` 翻页，单次任务翻页上限。 |
| `ga4.py` | `properties/{id}:runReport` 只读查询：`sessions`/`totalUsers`/`newUsers`/`engagedSessions`/`engagementRate`/`conversions`/`eventCount`/`screenPageViews`，维度 `date`/`pagePath`/`sessionSource`/`sessionMedium`/`deviceCategory`/`country`/`eventName`，`offset` 翻页。 |
| `url_utils.py` | URL 校验与规范化（协议、尾斜杠、跟踪参数、参数排序、片段）。 |
| `service.py` | 连接管理、OAuth 落库、同步执行、幂等 upsert、聚合查询、页面关联、活动表现。 |

Search Console 属性与 GA4 Property 严格区分：

- Search Console 只接受 `https://…`、`http://…` 或 `sc-domain:…`；
- GA4 只接受纯数字 Property ID；
- 二者字段各自独立存储，不互相替代。

## 5. OAuth 流程

1. `POST /connections/{id}/authorize`：生成 32 字节随机 state，数据库只保存 SHA-256 哈希 + 10 分钟过期时间，返回 Google 授权 URL（仅含 `client_id`/`redirect_uri`/`scope`/`state`）。
2. 用户完成 Google 授权后，Google 重定向到前端 `/analytics/callback` 页面。
3. 前端携带当前登录态调用 `POST /connections/{id}/oauth-callback`，提交 `state` 与 `code`。
4. 服务端校验：`content.edit` 权限 → 连接品牌归属 → state 哈希一致 → state 未过期 → code 换 token → 使用 AES-GCM 加密凭证落库 → 状态置 `connected` → 清空 state（一次性）。

安全保证：

- `client_secret` 只来自服务端环境变量，任何响应都不包含；
- 数据库中 `encrypted_credentials` 为 `aes256gcm.` 前缀密文，无明文 refresh token；
- 接口响应只暴露 `credential_configured` 与 `credential_fingerprint`；
- 无匿名的状态变更端点：回调同样要求真实登录身份与品牌权限（这也满足端点级权限守卫 100% 覆盖）；
- state 重放会因已清空而失败；
- OAuth 未配置时 `authorize` 返回 503 `OAUTH_NOT_CONFIGURED`，连接保持 `pending_authorization`，不伪造已连接。

## 6. 数据同步机制

- 路由 `POST /connections/{id}/sync`：服务端先写 `AnalyticsSyncJob(status=queued)` 并提交，再入队；入队失败回写 `failed` + `ENQUEUE_FAILED` 并返回 503，绝不显示为已排队成功。
- Worker 函数 `sync_analytics_connection`：复用现有签名参数、有效期、实体归属与主体授权复核（`_verify_entity_and_authorize`）；任务参数中的 brand 与数据库记录不一致时直接拒绝执行。
- 周期任务 `sync_due_analytics_connections`（每日 03:20）：仅处理 `connected` 且凭证存在的连接，跳过已有 `queued/running` 任务、跳过 20 小时内已成功同步的连接。
- 执行语义（`run_sync_job`）：
  - 数据库是事实来源：先 `running`，再 `succeeded`/`failed`；
  - 受控重试：只对可重试错误退避重试，最多 `analytics_sync_max_attempts=3` 次，不无限重试；
  - 凭证失效/权限不足 → 立即失败并把连接置 `error`；
  - 失败绝不会被写成成功。
- 幂等：按唯一键 `INSERT ... ON CONFLICT DO UPDATE`，重复同步只更新不累加。
- 增量与回补：默认窗口为最近 `analytics_sync_default_days=3` 天（应对 Search Console 数据延迟），也支持显式 `date_from`/`date_to` 对最近日期回补；单次区间上限 480 天，禁止未来日期。

同步维度组合（每个粒度一层，聚合时不会互相叠加）：

- Search Console：`date+search_type`、`date+query`、`date+page`、`date+device`、`date+country`
- GA4：`date`、`date+pagePath`、`date+sessionSource+sessionMedium`、`date+deviceCategory`、`date+country`

## 7. 指标口径

- `ctr` 与 `average_position` 均为按曝光加权的聚合值，不是各行 `ctr` 的平均值。
- Search Console 与 GA4 指标**分列展示**，不合成任何未定义口径的总分。
- 数据状态 `data_state`：
  - `not_connected`：该品牌没有已连接的数据源；
  - `no_data`：已连接但所选区间没有返回行；
  - `ok`：有真实返回行。
- `data_state != ok` 时，`totals` 中的指标返回 `null` 而不是 `0`，避免把缺失当成零表现。
- GA4 `conversions` 只是该 Property 中配置的转化事件计数，接口显式返回说明文案；未配置转化事件时为 0，不代表真实业务转化。
- 系统不计算任何外部流量、曝光、点击、线索或转化，也不写死任何指标。

## 8. 内容 URL 关联

- 关联来源只有两种：真实发布记录（`PublishingRecord.external_url`，可追溯到 `publishing_record_id`）与人工补充/确认。绝不按标题相似度自动归属。
- `POST /page-mappings/sync` 从 `published` 状态的发布记录批量补全关联，幂等。
- 支持同一内容关联多个页面 URL（同一品牌内一个 URL 只能属于一个内容）。
- 规范化规则：协议统一为 `https`、主机小写、去默认端口、去尾斜杠、剔除 `utm_*`/`gclid`/`fbclid`/`msclkid` 等跟踪参数、参数排序、去片段；`javascript:`/`data:`/`ftp:`、含用户信息、含空白或控制字符、非法端口的 URL 一律拒绝。
- 跨品牌内容或版本不匹配时拒绝；无法确认的页面在查询结果中标记为 `unmatched` 并单独计数。
- 溯源链路：`GrowthCampaign → CampaignContent → ContentAsset → ContentVersion → PublishingRecord → 页面 URL → Search Console 数据 → GA4 数据`。

## 9. 活动 KPI 联动

`GET /campaigns/{id}` 与 `/overview` 新增 `search_performance` 段，数据来自活动已关联内容资产下**已确认**的页面 URL：

- `clicks`、`impressions`、`ctr`、`average_position`（Search Console）
- `sessions`、`page_views`（GA4）
- `matched_url_count`、`unmatched_page_count`、`content_count`、`last_sync_at`、`data_state`

约束：

- 未匹配页面只计数、不计入活动表现；
- 不计入其它品牌或其它内容的数据；
- 无数据连接时 `data_state = not_connected`，指标为 `null`；
- 活动关联内容尚未完成页面关联时，明确提示"还没有已确认的页面 URL 关联"。

## 10. 前端交付

新增 `/analytics`（`ProtectedRoute path="/analytics"`，已加入侧边导航、`WITH_LAYOUT_PREFIXES` 与角色菜单：超管/组织管理员/品牌管理员/内容编辑/数据分析师）。

页面能力：

- 数据源连接管理：创建（区分 Search Console 属性与 GA4 Property）、授权链接、断开、状态、最后同步时间、凭证是否已配置、错误信息。
- 手动同步 + 同步记录（状态、写入行数、重试次数、错误码与原因）。
- 总览卡片：搜索点击/曝光/CTR/平均排名、GA4 Sessions/Users/页面浏览量/Engagement Rate。
- 数据来源标识：Search Console 与 GA4 分别标注状态与更新时间，未连接/无数据有明确提示，缺失值显示 `—`。
- 搜索词分析：搜索词、点击、曝光、CTR、平均排名 + 关键词过滤。
- 页面表现：分别展示 Search Console 与 GA4 指标，未匹配页面可人工选择内容资产进行关联，支持"从发布记录补全关联"。
- 内容表现：仅展示已确认关联的内容，含发布 URL、点击、曝光、平均排名、Sessions、浏览量。
- 日期范围：近 7/28/90 天与自定义起止时间。
- 状态：加载中、空数据、未连接、数据延迟提示、无权限（403）、API 失败均可见。

OAuth 回调页 `/analytics/callback`：读取 `connection_id`/`state`/`code`，携带登录态转发后端，展示结果并返回分析页。

## 11. 测试结果

### 11.1 后端专项

`pytest tests/test_p4_m12_seo_analytics.py` → **21 passed**，覆盖：

连接创建与属性校验、OAuth state 防伪造与重放、凭证加密与不回显、断开清空凭证、跨品牌连接拒绝、Search Console 同步与真实总量、GA4 同步与口径说明、分页、限流重试、失败不标记成功（重试上限 3 次）、最近窗口回补只更新不新增、Worker 身份与品牌上下文篡改拒绝、凭证过期置连接异常、URL 规范化与非法协议、页面关联 CRUD 与跨品牌拒绝、版本不匹配拒绝、发布记录关联幂等、页面/内容表现与未匹配计数、缺失数据不为零、活动搜索表现联动、权限拒绝、同步范围守卫、P4-M07~M11 回归。

### 11.2 后端全量

`pytest` → **764 passed, 3 skipped**（含端点权限守卫覆盖率 100%：207/207）。

### 11.3 迁移

- `alembic heads` → `0018`（单一 head）
- 全新库 `upgrade → downgrade base → upgrade` 全部成功

### 11.4 前端

- Vitest：**16 个测试文件 / 398 passed**（其中 `/analytics` 页面 7 个）
- TypeScript：`tsc --noEmit` 退出码 0
- Next.js 生产构建：退出码 0，`/analytics` 路由 6.29 kB / First Load 123 kB

### 11.5 GitHub Actions

- CI Run ID：`49277249208`
- URL：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/49277249208
- 结论：`success`
- Job 状态：
  - `Database Migrations (Alembic + pgvector)`：success
  - `Backend Tests (pytest)`：success
  - `Frontend Checks (tsc + Next build)`：success

## 12. Google 真实授权与数据同步验证情况

- **NOT_VERIFIED**：未使用真实 Google 生产账号完成 OAuth 授权，未从真实 Search Console 属性或 GA4 Property 拉取数据。当前环境未提供 Google OAuth 客户端凭证。
- 已完成的是：真实 OAuth 流程代码（授权 URL、state 防伪、code 换 token、refresh）、真实 HTTP 适配层、真实加密落库与真实幂等同步逻辑，并通过受控 mock 在测试中验证请求构造、分页、限流、失败与回补行为。
- 未配置 OAuth 时系统行为正确：`authorize` 返回 503 `OAUTH_NOT_CONFIGURED`，连接保持 `pending_authorization`，页面不会显示已连接。

## 13. 尚未验证事项

1. Google 生产 OAuth 授权与真实数据拉取（NOT_VERIFIED，见第 12 节）。
2. 生产环境 Google Cloud 项目中的 OAuth 客户端、授权回调地址（前端 `/analytics/callback`）与 Search Console/GA4 服务启用未在真实项目中验证。
3. 同步入队路径（Redis / ARQ）未做端到端自动化验证；路由在队列不可用时返回 503 并将任务标记失败，Worker 执行与授权复核已由测试覆盖。
4. 未做生产规模压测；大数据量下的翻页上限（默认 20 页/维度）可能需要按配额调整。
5. GA4 转化指标依赖 Property 中已配置的转化事件；未配置时返回 0 且已在接口中明确说明，本系统不替代该配置。
6. CI 的 Frontend Job 只运行 `tsc + next build`，不运行 Vitest；`398 passed` 为本地执行结果。
