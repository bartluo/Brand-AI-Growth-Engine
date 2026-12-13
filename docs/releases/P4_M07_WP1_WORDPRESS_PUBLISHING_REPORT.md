# P4-M07-WP1 WordPress 发布连接器交付报告

- 阶段：P4-M07-WP1 — WordPress Publishing Connector
- 分支：`master`
- 授权基线：`8df9e953a3932e557d8456638bf2ec5475c482cd`
- 本轮开发起点 HEAD：`fea77182decfa70ecae7503c6459741a6a8eb64f`（仅比授权基线多一个 docs-only 审计提交，无代码差异）
- 交付提交：见文末「CI 与最终 HEAD」

## 1. 实际实现的功能

| 能力 | 实现说明 |
| --- | --- |
| WordPress REST 发布适配器 | `app/adapters/publishing/wordpress.py`：Application Password（HTTP Basic）、仅 HTTPS/HTTP、标题/正文/摘要/slug/分类/标签、`draft`/`publish`、返回文章 ID/URL/状态、按 slug 查询文章、按 ID 查询文章、连接与读取超时 |
| 错误分类 | `config / ssrf_blocked / auth_failed / forbidden / not_found / rate_limited / server_error / timeout / network_error / tls_error / invalid_response / unknown`，并区分「可重试」与「结果不确定」 |
| SSRF 防护 | 保存时校验协议/主机名/字面 IP；每次连接前 DNS 复核全部解析 IP；重定向目标同样校验；拒绝 localhost/内网/保留/组播/云元数据（`169.254.169.254`、`fd00:ec2::254`、`metadata.google.internal`）；`PUBLISHING_ALLOW_PRIVATE` 仅在生产禁用 |
| TLS | 不存在关闭校验的开关；证书失败归类 `tls_error` 且不重试 |
| 凭证安全 | `app/security/credential_crypto.py`：HMAC-SHA256 派生 + 计数器流 + Encrypt-then-MAC（版本化 `v1.<nonce>.<ct>.<tag>`），密钥来自 `PUBLISHING_CREDENTIAL_ENCRYPTION_KEY`；生产使用默认/空密钥拒绝启动；API 只返回 `credential_configured` 与指纹；日志只记 method/path/status |
| 站点连接管理 | 品牌维度增/改/测试连接/状态（启用/禁用）/删除；同品牌同站点唯一；删除连接保留历史发布记录（`SET NULL`） |
| 审批闸门（服务端） | `publishing_blockers`：内容 `status=approved`、当前版本快照 `status=approved`、存在 `fact_check_report.unverifiable_items` 时必须有审批说明；请求体 `extra="forbid"`，无法声明 `approved=true`；`approve` 流转现在保存审批说明作为证据 |
| 发布记录与幂等 | `publishing_records` 唯一 `idempotency_key`（连接+内容+版本+模式）；重复提交返回同一记录且不重复入队；Worker 先按 slug 查询再创建；超时/5xx/网络中断 → `unknown`，禁止自动重试，仅人工核对后走显式 retry |
| 异步 Worker | `publish_content_to_wordpress` 复用现有 HMAC 任务签名、`_verify_entity_and_authorize`、Worker Claim/Lease；执行前复核品牌、记录归属；业务闸门在行锁内复核；异常收敛为返回值（避免 ARQ 盲重试） |
| 前端 | `/publishing`：站点管理（列表/新增/编辑/应用密码/测试连接/启用禁用/删除）、内容发布（可发布内容 + 审批状态 + 站点选择 + 草稿/正式 + 风险确认 + 任务进度轮询）、发布记录（标题/站点/状态/外链/失败原因/安全重试） |

## 2. 修改与新增文件

后端新增：
- `backend/app/adapters/publishing/__init__.py`
- `backend/app/adapters/publishing/wordpress.py`
- `backend/app/security/credential_crypto.py`
- `backend/app/models/publishing.py`
- `backend/app/schemas/publishing.py`
- `backend/app/publishing/__init__.py`
- `backend/app/publishing/service.py`
- `backend/app/publishing/connections.py`
- `backend/app/routers/publishing.py`
- `backend/alembic/versions/0014_publishing_wordpress.py`
- `backend/tests/test_p4_m07_wordpress_publishing.py`
- `backend/tests/test_p4_m07_wordpress_integration.py`

后端修改：
- `backend/app/core/config.py`（加密密钥/超时/允许内网/WP_TEST_*；生产强制校验）
- `backend/app/models/__init__.py`（注册新模型）
- `backend/app/main.py`（注册 publishing router）
- `backend/app/worker/queue.py`（`enqueue_publishing` + `publish_content_to_wordpress` + 注册）
- `backend/app/content_factory/pipeline.py`（approve 保存审批说明）

前端新增：
- `frontend/src/app/publishing/page.tsx`
- `frontend/src/app/publishing/__tests__/publishing.page.test.tsx`

前端修改：
- `frontend/src/components/side-nav.tsx`（导航项「内容发布」）
- `frontend/src/lib/auth.ts`（`ROLE_MENUS` 增加 `publishing`）

其他：
- `.env.example`（加密密钥、内网开关、超时、`WP_TEST_*` 说明）
- 本报告

## 3. 数据库迁移

`0014_publishing_wordpress`（`down_revision = "0013"`，单链）：

- `publishing_connections`：品牌 FK（`RESTRICT`）、`platform`、`name`、`site_url`、`username`、`credential_ciphertext`、`credential_fingerprint`、`status`、`last_test_status/at/error`、`default_publish_mode`、时间戳；唯一约束 `uq_publishing_connections_brand_site(brand_id, site_url)`；索引 `brand_id`、`status`、`(brand_id, status)`。
- `publishing_records`：`brand_id`（`RESTRICT`）、`content_asset_id`（`SET NULL`）、`content_version_id`（`SET NULL`）、`publishing_connection_id`（`SET NULL`）、`platform`、`publish_mode`、`external_post_id/url/slug`、`publish_status`、`idempotency_key`（唯一）、`request_id`、`job_id`、`published_at`、`last_error_code/message`、`attempts`、`last_attempt_at`、时间戳；索引 `brand_id`、`content_asset_id`、`publishing_connection_id`、`publish_status`、`(brand_id, created_at)`。
- 凭证列只存密文与指纹，无明文字段；删除站点不删除历史记录。

实测：`alembic upgrade head` → `alembic downgrade -1` → `alembic upgrade head` 均成功，`alembic current` 为 `0014`。

## 4. API

统一前缀 `/api/v1/publishing`，全部走现有身份认证、`BrandAccessMiddleware` 与品牌作用域校验，返回 `{code,message}` 错误结构（审计事件由现有中间件写入 `audit_logs`）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/connections?brand_id=` | 站点列表（不含凭证） |
| POST | `/connections` | 新增站点（加密存储应用密码） |
| PATCH | `/connections/{id}` | 修改名称/地址/用户名/应用密码/默认模式/状态 |
| DELETE | `/connections/{id}` | 删除站点（历史记录保留） |
| POST | `/connections/{id}/test` | 测试连接（不发布内容） |
| GET | `/records?brand_id=` | 发布记录列表（含内容标题/站点名） |
| GET | `/records/{id}` | 发布记录详情 |
| GET | `/content/publishable?brand_id=` | 已审批可发布内容 + 最近发布状态 |
| POST | `/content/{content_id}` | 发起发布（服务端审批闸门 → 幂等记录 → 入队，202） |
| POST | `/records/{id}/retry` | 安全重试（`unknown` 与不可重试错误返回 409） |

闸门拒绝返回 `403` 且错误码稳定：`PUBLISH_CONTENT_NOT_APPROVED`、`PUBLISH_CONNECTION_DISABLED`、`PUBLISH_CONNECTION_MISSING`、`PUBLISH_CROSS_BRAND`、`PUBLISH_CREDENTIAL_UNAVAILABLE` 等。

## 5. 测试命令与真实结果

后端（`backend` 目录，真实 PostgreSQL）：

```
.venv\Scripts\python.exe -m pytest tests/test_p4_m07_wordpress_publishing.py -q
.venv\Scripts\python.exe -m pytest -q
```

结果：
- 本轮新增 `test_p4_m07_wordpress_publishing.py`：**42 passed**（Adapter 协议 mock 12 项、业务/API 30 项，覆盖认证成功/失败、404、草稿/正式创建、ID+URL、429、5xx、超时、TLS、SSRF 拒绝、跨品牌、凭证不泄露、密文可解密、重复提交幂等、超时不确定不重复、同名文章状态不一致转人工核对、Worker 重复执行、站点禁用、删除站点保留历史）。
- 全量后端回归（本地真实 PostgreSQL，与 CI 相同命令）：**664 passed, 3 skipped, 0 failed, 0 error**（exit 0，耗时 204.6s）。
- `test_p4_m07_wordpress_integration.py`：未配置 `WP_TEST_*`，3 项 **skipped**（符合"默认跳过"要求）。
- `alembic heads`：单头 `0014`。

前端（`frontend` 目录）：

```
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vitest/vitest.mjs run
node node_modules/next/dist/bin/next build
```

结果：TypeScript 严格检查通过；新增 6 条 `/publishing` 页面测试通过；既有前端测试全绿；`next build` 通过。

> 说明：Adapter 测试使用 `httpx.MockTransport` 验证 HTTP 协议行为，**不代表**真实 WordPress 站点发布成功。真实发布验证需负责人配置 `WP_TEST_*` 后运行集成测试。

## 6. CI 与最终 HEAD

- 代码交付提交：`fdcadb434deaac3800949a69fcb84a22e0b54ec0`（`feat(publishing): add WordPress publishing integration`）
- 对应 CI Run：`49126178810`（workflow `CI`），结论 **success**
- 三个 Job：

| Job | 结果 |
| --- | --- |
| Backend Tests (pytest) | success |
| Database Migrations (Alembic + pgvector) | success |
| Frontend Checks (tsc + Next build) | success |

- 本报告的 CI 证据回填为 docs-only 提交，最终 HEAD 为其后的 `master` 顶端提交；功能代码仍以 `fdcadb4` 为交付基线。

## 7. 尚未完成的事项

- 真实 WordPress 站点发布验证：需负责人提供测试站点凭证（`WP_TEST_SITE_URL` / `WP_TEST_USERNAME` / `WP_TEST_APPLICATION_PASSWORD`），然后运行 `pytest tests/test_p4_m07_wordpress_integration.py`。
- 凭证密钥轮换：当前为单密钥；轮换需重写密文（未纳入本轮）。
- 媒体库上传、分类/标签自动创建、定时发布、多平台（Medium/自建 CMS）未纳入本轮。

## 8. 如何配置 WordPress 并完成第一次真实发布

1. WordPress 后台 → 用户 → 个人资料 → 页面底部「应用程序密码」→ 输入名称（如 `BAGE`）→ 添加，复制形如 `xxxx xxxx xxxx xxxx xxxx xxxx` 的密码。
2. 确认站点已开启 REST API（`https://站点域名/wp-json/wp/v2/posts` 可访问），账号具备 `edit_posts`/`publish_posts` 权限。
3. 部署环境配置：
   - `PUBLISHING_CREDENTIAL_ENCRYPTION_KEY`：强随机密钥（生产必填，禁止默认值）
   - `PUBLISHING_ALLOW_PRIVATE=false`（生产）
   - 可选 `PUBLISHING_CONNECT_TIMEOUT_SECONDS` / `PUBLISHING_READ_TIMEOUT_SECONDS`
4. 前端 `/publishing` → 站点管理 → 新增站点（名称、`https://` 地址、用户名、应用密码）→「测试连接」显示成功。
5. 内容工厂把内容推进到 `approved`（若事实核验存在无法核验项，审批时填写说明）。
6. `/publishing` → 内容发布 → 选择站点与模式（建议先「先创建 WordPress 草稿」）→ 发起发布 → 在「发布记录」查看状态与真实文章链接；正式发布需勾选风险确认。
7. 真实集成测试（可选）：配置 `WP_TEST_SITE_URL`、`WP_TEST_USERNAME`、`WP_TEST_APPLICATION_PASSWORD`，如需创建正式文章再加 `WP_TEST_ALLOW_PUBLISH=1`，然后运行上面的集成测试命令；测试文章统一带 `[BAGE-TEST]` 前缀。
