# P4-M14 第一方用户行为追踪与转化归因 交付报告

- 阶段：P4-M14（第一方用户行为追踪与转化归因系统）
- 分支：`master`
- 授权基线：`72c9ab9395a6e3637102dcc9255e906699881218`（P4-M13 收尾）
- 功能提交：`f7890f31a79b474bfb9c963daa66a7da150d6a79`
- CI Run：`49297972596`（对应 `f7890f3`，三个 Job 全部 success）

---

## 一、实际完成的功能

### 1. 第一方追踪 SDK

- 交付 `backend/app/tracking/tracker.js`（约 380 行，无依赖），通过 `GET /api/v1/tracking/sdk.js` 下发，站点一行 `<script async>` 即可安装，不改造现有架构。
- 稳定入口 `window.BageTracker`：`init / track / conversion / pageView / consent / reset / flush / consentState / visitorId / sessionId`。
- 采集能力：自动 `page_view`、`session_start`（含 SPA `pushState`/`replaceState`/`popstate` 路由切换）、自定义事件、转化事件、UTM 参数（`utm_source/medium/campaign/content/term`），记录 `page_url`、`page_path`、`referrer`、`event_time`。
- 匿名标识：`visitor_id` 与 `session_id` 为随机 UUID，存 localStorage，会话闲置 30 分钟后新开；`reset()` 立即使标识失效。
- 传输：队列批量（≤20 条/请求）+ `fetch keepalive`，失败自动重试（≤2 次）且重试复用同一 `event_id`（服务端幂等），`pagehide`/`visibilitychange` 兜底 flush，全部逻辑包裹 try/catch，不阻断宿主页面。
- 隐私：不采集密码、表单内容、支付信息、证件、联系方式；不采集完整 IP；不做设备指纹；不跨站隐蔽追踪。
- 安装文档：`docs/tracking-sdk-install.md`，后台「追踪属性」页同时提供可复制嵌入代码与安装说明。

### 2. 数据模型（6 张新表）

| 表 | 说明 |
| --- | --- |
| `tracking_properties` | 品牌维度追踪属性：公开 key（唯一）、状态、域名白名单、可解释配置 |
| `tracking_visitors` | 匿名访客：首末访问时间、首次触点快照、同意状态 |
| `tracking_sessions` | 真实会话：落地页/来源/UTM、三档触点快照、页面浏览/事件/转化计数 |
| `tracking_events` | 事件事实表：`event_id` 属性内唯一（幂等）、UTM、内容/活动归属、转化标记与价值 |
| `conversion_definitions` | 品牌转化目标：事件名唯一、类型、价值配置、启停 |
| `conversion_attributions` | 归因快照：每转化 × 每模型一行（唯一约束），含触点、匹配依据、解释文本 |

所有表均带 `brand_id` 归属与查询索引；`event_id` 幂等由 `uq_tracking_events_property_event` 保证。

### 3. 采集 API（公开入口）

- `POST /api/v1/tracking/events`、`POST /api/v1/tracking/events/batch`（单次 ≤50 条）。
- 安全与校验链：`tracking_key` → 属性状态 → 两级限流（属性 600/min、客户端 120/min，客户端键为进程内随机盐哈希，不落库）→ 域名白名单（fail-closed，`Origin` 与 `page_url` 双校验）→ 参数/体积校验（事件名、ID 长度、metadata ≤20 字段且为扁平标量、敏感字段直接 422）→ 时间合理化（未来时间纠偏、超过 30 天截断）。
- 幂等：重复 `event_id` 返回 `duplicates=1`，不重复入库、不重复累计会话与转化。
- 同意：`consent=denied` 直接忽略；属性配置 `require_consent=true` 时未授权也忽略，且不创建访客/会话记录。
- 返回逐条结果（`accepted / duplicates / ignored / rejected` + `reason`），不泄露内部细节。

### 4. 会话与 UTM

- 会话由事件真实累计：`page_views`、`events_count`、`conversion_count`、`started_at/ended_at`、落地页、来源域名、UTM。
- 会话内维护 `first_touch` / `last_non_direct_touch` / `last_touch` 三档触点快照，跨会话首次触点保存在访客记录上。

### 5. 归因引擎（四种模型，可解释、不可相加）

| 模型 | 规则 |
| --- | --- |
| `first_touch` | 访客（跨会话，受同意与保留策略约束）最早的带来源触点 |
| `last_non_direct` | 转化前最近一次非直接触点 |
| `last_touch` | 转化前最近一次触点（含直接访问） |
| `direct` | 仅当最近一次触点为直接访问时才归因给 direct，否则该模型不产生归因（保留 `attributed=false` 与解释） |

- 每条归因写入 `attribution_snapshot`：所用触点、解析路径（`visitor_first_touch`/`session_first_touch`/`latest_event`/`direct_visit` 等）、内容匹配依据（`normalized_url` / `path_key` / 未匹配原因）、活动匹配依据（`CampaignTrackingLink`）、解释文案。
- 内容归属只用 `match_status="confirmed"` 的 `AnalyticsPageMapping`；活动归属只用真实 `GrowthCampaign` + `CampaignTrackingLink` 的 UTM 匹配；匹配不到保留 `NULL` 并计入未归因，不按标题相似度推断、不跨品牌。
- 汇总口径：渠道分析只在选定模型内计数，接口显式返回"不同模型不可相加"的说明与 `unattributed_conversions`。

### 6. 转化目标管理

- 类型：`lead / signup / purchase / contact / download / custom`；支持自定义事件名与显示名、启用/停用、历史查询（真实转化次数与首末事件时间）。
- 价值：`none`（保持 `NULL`）、`fixed`（固定值）、`from_event`（取事件提供的非负数值）。未配置一律 `NULL`，绝不折算成 0。
- 页面浏览不会被当作转化：只有命中启用中的转化目标的事件才置 `is_conversion=true`；显式 `conversion` 但目标缺失/停用时降级为 `custom` 并返回原因。
- 重复转化：同一 `event_id` 只产生一次转化与一组归因（4 行）。

### 7. 管理 API（真实 AuthContext + RBAC + 品牌隔离）

`GET/POST /properties`、`PATCH /properties/{id}`、`POST /properties/{id}/rotate-key`、
`GET /events`、`GET /sessions`、`GET /conversions`、
`GET/POST /conversion-definitions`、`PATCH /conversion-definitions/{id}`、`GET /conversion-definitions/{id}/history`、
`GET /overview`、`GET /attribution`、`GET /content-performance`、`GET /campaign-performance`、
`DELETE /visitors/{visitor_id}`、`POST /retention/purge`、`GET /privacy`。

- 权限复用现有码：读 `content.view`、配置 `content.edit`、轮换 key / 删除访客数据 / 保留期清理 `content.publish`。
- `resolve_brand` 二次校验品牌归属，跨品牌读取 403、跨品牌改写 404（不泄露存在性）；匿名访问管理接口 403。

### 8. 后台任务与隐私

- ARQ 新增 `purge_tracking_retention`，每日 04:30 按各属性 `retention_days` 清理过期事件/会话/访客，单品牌失败不影响其它品牌。
- 访客删除：按 `visitor_id` 级联删除事件、归因、会话、访客记录，返回真实删除行数。
- 后台「隐私与数据」页展示每属性的同意要求、保留期、跨会话开关与隐私原则。

### 9. 前端 `/tracking` 工作台

- 已接入侧边导航（「追踪归因」）、`layout.tsx` 布局前缀、`ROLE_MENUS`（super_admin / org_admin / brand_manager / content_editor）。
- 六个分区：追踪属性（列表/创建/域名编辑/安装代码复制/key 轮换/启停）、访问数据（页面浏览、访客、会话、转化与价值、页面排行、入口页、来源域名、UTM 来源与媒介）、转化目标（配置/启停/价值模式）、渠道归因（模型切换、来源/媒介/活动、访问/转化/转化率/价值、未归因数）、内容与活动效果（分别统计 + 未匹配数量）、隐私与数据（原则、删除访客、立即清理）。
- 状态：加载、未安装、无数据、无权限、接口失败全部真实呈现；未安装时不渲染任何指标卡。

### 10. 与既有模块联动

- 访问/转化可追溯到真实已发布内容（M08 内容资产 + M12 已确认页面映射）；
- 转化可追溯到真实增长活动（M11 `GrowthCampaign` + UTM 追踪链接）；
- 内容与活动效果按真实关联统计，未匹配事件单独计数；
- 第一方数据与 GA4 / Search Console 完全分离，不混算、不相加（接口与界面均有说明）。

---

## 二、关键代码

| 文件 | 作用 |
| --- | --- |
| `backend/app/models/tracking.py` | 6 张表与状态/模型/类型常量 |
| `backend/alembic/versions/0020_first_party_tracking.py` | 迁移 `0020`（down_revision `0019`） |
| `backend/app/tracking/privacy.py` | 内存盐指纹、限流、域名白名单、metadata 清洗 |
| `backend/app/tracking/attribution.py` | 触点提取、内容/活动匹配、四模型计算与快照 |
| `backend/app/tracking/ingest.py` | 采集校验、幂等落库、会话/访客累计、转化与归因写入 |
| `backend/app/tracking/service.py` | 属性/转化目标 CRUD、事件/会话/转化查询、总览、归因分析、内容与活动效果、隐私操作 |
| `backend/app/tracking/sdk.py` + `tracker.js` | SDK 下发与安装代码/说明 |
| `backend/app/routers/tracking.py` | 公开采集 + 管理端点 |
| `backend/app/worker/queue.py` | `purge_tracking_retention` 与每日 cron |
| `frontend/src/app/tracking/*` | `/tracking` 工作台与测试 |

附带的两处最小改动：
- `app/core/exceptions.py`：`_jsonable` 改为"序列化往返"，修复 `field_validator` 抛 `ValueError` 时 `ctx.error` 导致 500 的既有缺陷；
- `app/core/rate_limit.py`：公开采集路径跳过按 `brand_id` 的全局限流，改由追踪模块自身两级限流控制（避免所有匿名站点共享同一计数桶）。

---

## 三、数据库迁移

- 版本：`0020_first_party_tracking.py`，`down_revision = "0019"`，`alembic heads` 单 head（`0020`）。
- 临时库 `bage_m14_verify` 实测：`upgrade head → current=0020 → downgrade base → current=空 → upgrade head → current=0020`，随后删除临时库。
- 结构核验（psycopg2 直查 `pg_constraint` / `pg_indexes`）：
  - `tracking_properties`：10 列，唯一约束 1（public key）+ 索引 2；
  - `tracking_visitors`：10 列，唯一约束 1（property+visitor）+ 索引 1；
  - `tracking_sessions`：23 列，唯一约束 1（property+session）+ 索引 2；
  - `tracking_events`：26 列，唯一约束 1（property+event_id）+ 外键 4（brand/property/content_asset/campaign）+ 索引 6；
  - `conversion_definitions`：10 列，唯一约束 1（brand+event）+ 索引 1；
  - `conversion_attributions`：16 列，唯一约束 1（conversion_event+model）+ 外键 4 + 索引 4。

---

## 四、测试结果

### 后端

- 专项 `backend/tests/test_p4_m14_tracking.py`：**18 passed**，覆盖
  公开 key 有效/无效/停用、域名白名单（含未配置 fail-closed、子域、跨域 Origin）、参数与体积校验（敏感字段、嵌套、超 20 字段、控制字符、非法 URL、批量 51 条）、限流 429、`event_id` 幂等与批量、page_view/会话/UTM 计算、首次触点/最近非直接/最后触点/直接访问归因、跨会话可关闭、同意状态控制、内容与活动关联、转化目标启停与价值 `NULL`、重复转化去重、品牌隔离与未授权、访客数据删除、保留期清理、**120 条事件分页与按名称/路径查询**、SDK 下发与安装代码、M11/M12/M13 回归。
- 全量：**797 passed, 3 skipped**（M13 收尾 779 → 新增 18 条，无回归）。
- 接口守卫覆盖测试 `test_stage16_1_endpoint_permissions.py`：5 passed（公开采集入口已显式列入白名单，其余 14 个管理端点全部受 RBAC 保护）。

### 前端

- Vitest 全量：**18 个测试文件 / 427 tests passed**（新增 `tracking.page.test.tsx` 14 条 + 页面守卫新增 2 条）。
- `tsc --noEmit`：通过；`next build`：通过（`/tracking` 7.23 kB）。

### 数据库

- 单 head、全新库 upgrade、downgrade、再次 upgrade：本地与 CI 双通过。

---

## 五、最终 HEAD 与 CI

- 最终 HEAD：功能提交 `f7890f31a79b474bfb9c963daa66a7da150d6a79`（其后仅本报告提交）
- CI Run ID：`49297972596`

| Job | 结果 |
| --- | --- |
| `Database Migrations (Alembic + pgvector)` | ✅ success（1m12s，含单 head、全新库 upgrade、幂等 upgrade、downgrade base、再次 upgrade） |
| `Backend Tests (pytest)` | ✅ success（5m54s） |
| `Frontend Checks (tsc + Vitest + Next build)` | ✅ success（1m0s，Vitest 真实执行） |

---

## 六、真实环境验证情况

| 项目 | 状态 | 说明 |
| --- | --- | --- |
| 事件采集链路 | **已验证（HTTP 层真实调用）** | 全部测试通过真实 `POST /api/v1/tracking/events`、`/events/batch` 写入 PostgreSQL，未 mock 业务逻辑 |
| 真实站点安装 SDK | **NOT_VERIFIED** | 本环境无公网站点与真实域名，未在真实网站嵌入 `tracker.js` |
| 真实浏览器中的 SDK 行为 | **NOT_VERIFIED** | SPA 路由监听、localStorage、批量重试、`sendBeacon` 兜底未做浏览器实测；SDK 源码由接口下发并在测试中断言 |
| 真实 Google Structured Data / GA4 对照 | **不适用/未验证** | 本阶段为第一方数据，与 GA4 完全分离；未做真实 GA4 数据对照 |
| 生产环境 | **NOT_VERIFIED** | 仅在本地与 CI 环境完成验证，未部署生产 |

---

## 七、尚未验证事项

1. 真实站点嵌入 SDK 后的端到端采集（需公网域名 + HTTPS 站点 + 域名白名单配置）。
2. 真实浏览器行为：SPA 路由切换产生的 `page_view`、`keepalive`/`sendBeacon` 兜底、隐私插件拦截场景。
3. 高并发下的限流表现（当前限流为进程内滑动窗口，多 worker 各自计数；如需全局配额需引入共享存储）。
4. 大数据量（百万级事件）下的归因与聚合查询性能，当前仅验证 120 条量级的分页与查询。
5. 第一方转化数据与 GA4 / Search Console 的真实业务口径对照。
6. 生产部署与线上数据库迁移执行。
