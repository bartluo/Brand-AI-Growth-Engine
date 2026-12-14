# P4-M15 增长表现分析与资源投入决策工作台 交付报告

- 阶段：P4-M15（增长表现分析与资源投入决策工作台）
- 分支：`master`
- 授权基线：`d3480b31624c48900864f673e0c9bab350979ceb`（P4-M14-R1 关闭后）
- 功能提交：`7d2c7e477a2d646c948ac626489511bec23543ef`
- CI Run：`49311958459`（对应 `7d2c7e4`，Database Migrations / Backend Tests / Frontend Checks 三个 Job 全部 success）

---

## 一、实现范围

本阶段把 M11 增长活动、M12 SEO/GEO 分析、M13 内容优化和 M14 第一方追踪连接成一条可追溯链路：

真实投入记录 → 第一方访问与转化（单归因模型）→ 渠道/活动/内容表现 → 建议 → 人工审批 → 历史决策。

未重写 M07–M14，未新增微服务，未引入模拟数据。新增代码：

| 文件 | 说明 |
| --- | --- |
| `backend/app/models/growth_performance.py` | 4 张新表模型与枚举常量 |
| `backend/alembic/versions/0021_growth_performance_decisions.py` | 迁移 0021（单 head） |
| `backend/app/growth_performance/rules.py` | 口径、阈值、CPA/ROI/ROAS 与内容分类纯函数 |
| `backend/app/growth_performance/service.py` | 总览/渠道/活动/内容/投入/决策服务 |
| `backend/app/schemas/growth_performance.py` | 写接口契约 |
| `backend/app/routers/growth_performance.py` | `/api/v1/growth-performance` 路由 |
| `backend/tests/test_p4_m15_growth_performance.py` | 后端专项 21 项 |
| `frontend/src/app/growth-performance/*` | 六区域工作台 + 13 项页面测试 |
| 导航与守卫 | `side-nav.tsx`、`layout.tsx`、`lib/auth.ts`、`protected-pages.test.tsx`（20 页） |

---

## 二、数据模型与迁移

### 新增 4 张表

| 表 | 说明 |
| --- | --- |
| `campaign_spend_records` | 真实投入事实：金额 `Numeric(14,2)`（CHECK `amount >= 0`）、币种必填、`occurred_at`、类别、来源类型、凭证引用、记录人；`campaign_id` / `content_asset_id` / `channel_*` 仅在显式填写时成立关联 |
| `campaign_spend_history` | 投入记录追加式审计（created/updated/deleted + 前后快照）；`spend_id` 为 `SET NULL`，删除记录后历史仍保留 |
| `growth_decisions` | 决策实体：类型、目标、优先级、可信度、固化 `evidence_snapshot`、建议、理由、拟调整预算、状态、决策人、备注 |
| `growth_decision_history` | 决策状态流转历史（from/to status、actor、备注、payload） |

- 所有表带 `brand_id` + 索引；金额一律 Numeric/Decimal；币种字段显式。
- 迁移 `0021` 单 head（`down_revision = "0020"`），`upgrade head → downgrade base → upgrade head` 在独立临时库验证通过，`alembic current` 为 `0021 (head)`。
- 决策证据快照在生成时写入，服务层拒绝对其修改（409 `EVIDENCE_IMMUTABLE`）。

---

## 三、API

前缀 `/api/v1/growth-performance`，全部走真实 `AuthContext`：读取用 `content.view`，投入/建议编辑用 `content.edit`，审批（批准/驳回/完成）用 `content.publish`；品牌隔离由中间件 + 服务层 `resolve_brand` 双重校验，跨品牌活动/内容引用直接 409/403。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/overview` | 总览指标 + 分来源 data_state + 口径说明 |
| GET | `/channels` | 渠道表现（含未归因行、渠道级投入、CPA/ROI/ROAS） |
| GET | `/campaigns`、`/campaigns/{id}` | 活动表现与详情（关联内容、投入记录、相关决策） |
| GET | `/contents`、`/contents/{id}` | 内容表现与详情（已确认映射、M13 优化任务、内容投入） |
| GET/POST | `/spend` | 投入记录查询/新增 |
| PATCH/DELETE | `/spend/{id}` | 修改/删除（写入审计历史，汇总同步变化） |
| GET | `/spend/{id}/history` | 投入记录审计历史 |
| GET/POST | `/decisions` | 决策列表 / 人工创建或 `generate=true` 批量生成建议 |
| GET/PATCH | `/decisions/{id}` | 决策详情（含历史）/ 编辑草稿 |
| POST | `/decisions/{id}/submit|approve|reject|complete|cancel` | 状态机动作 |

服务端校验：金额 ≥ 0、币种格式、活动与内容品牌一致性；`source_kind`/`spend_category`/决策类型/状态均为受限枚举。

---

## 四、成本与回报口径

统一在 `rules.return_metrics` 中计算，页面与 API 共享同一套定义（`metric_definitions` 直接返回给前端展示）：

- 实际投入 = 指定范围内 `campaign_spend_records` 金额合计；**计划预算 `budget_amount` 永不参与**。
- 转化价值 = 选定归因模型下非 NULL 的归因转化价值之和；未配置价值返回 `NULL`，不折算 0。
- CPA = 实际投入 / 归因转化数；ROI = (转化价值 − 实际投入) / 实际投入；ROAS = 转化价值 / 实际投入。
- 分母为 0/缺失、多币种、币种不一致、价值缺失时返回 `NULL` 并给出原因码（`NO_SPEND_DATA`/`ZERO_SPEND`/`NO_CONVERSIONS`/`NO_CONVERSION_VALUE`/`MULTI_CURRENCY_SPEND`/`MULTI_CURRENCY_VALUE`/`CURRENCY_MISMATCH` 等）。
- 多币种投入返回分币种明细（`by_currency`），不做相加，也不平均分摊到渠道。
- 归因转化只统计所选模型内**有真实触点**的行；无触点转化计入 `unattributed_conversions`，不分配给任何渠道/活动。
- GA4 会话/转化与第一方会话/转化分字段展示，任何汇总都不相加；GSC 仅按页面维度聚合行汇总，避免多维度重复累计。
- 内容/活动归属只使用已确认 `AnalyticsPageMapping` 与真实 `campaign_id`；未匹配页面/事件单独计数。

---

## 五、决策闭环

建议生成基于真实数据（品牌级、活动级、内容级），固定包含：目标对象、时间范围、数据来源、归因模型、指标快照、建议、理由、可信度、缺失信息、口径定义、生成时间。

- 触达规则：有投入无转化 → 先核查数据；正 ROI 且样本充足 → 增加投入；负 ROI 且样本充足 → 减少投入；样本不足 → 维持投入；无实际投入 → 核查；搜索曝光有量但 CTR 低 → 优化内容；有访问无转化 → 核查内容与转化路径；转化强 → 继续生产；GA4 与第一方差异大 → 核查口径（不判定谁错）；多币种 → 先统一币种。
- 数据不足时不生成 ROI 结论（`confidence=insufficient`，`unavailable_reasons` 明确）。
- 状态机：`draft → pending_review → approved/rejected`，`approved → completed`，`draft/pending_review/approved → cancelled`；非法流转 409，驳回必须填写理由（422）。
- 审批只记录人工结论，不修改活动预算、不创建广告、不调用任何广告账户；`evidence_snapshot` 生成后固化，后续数据变化不覆盖。

---

## 六、前端工作台

`/growth-performance` 六个区域：增长总览、渠道表现、活动表现、内容表现、投入管理、资源决策。

- 品牌切换、时间范围、归因模型选择全部进入真实查询参数；活动/内容支持服务端排序与筛选（含表现标签筛选）。
- 投入记录新增/编辑/删除；活动、内容、决策详情抽屉；决策生成、提交、批准、驳回、完成与证据/历史查看。
- 加载中、无数据、无权限、接口异常、不可计算、多币种、未归因、数据状态徽标均有明确展示。
- 页面明确分列：计划预算 / 实际投入 / 第一方转化 / GA4 转化与会话 / GSC 表现 / 未归因数据，并展示公式与不可计算原因。
- 已接入侧边导航与 `ROLE_MENUS`（super_admin / org_admin / brand_manager / content_editor），页面守卫测试同步为 20 页。

---

## 七、测试结果

### 后端

- 专项：`tests/test_p4_m15_growth_performance.py` **21 passed**，覆盖任务书 23 项要求（投入 CRUD/审计、归属与跨品牌、多币种、预算不进入成本、NULL 边界、CPA 零分母、ROI 缺价值、ROAS 正常、归因模型切换不重复累计、GA4 分列、活动/内容真实关联、未归因、证据固化、状态机与驳回理由、数据不足不生成误导 ROI、品牌级投入、时间边界、无数据/部分数据、M11–M14 回归）。
- 全量：`818 passed, 3 skipped`（基线 797 passed + 新增 21）。

### 前端

- 全量 Vitest：**20 files / 454 tests passed**（基线 19/439，新增 13 项页面测试 + 页面守卫用例）。
- `tsc --noEmit`：通过，无错误。
- `next build`：生产构建通过。

### 数据库迁移

- 独立临时库执行 `upgrade head → downgrade base → upgrade head` 全部成功，`alembic heads` 单一 head `0021`，验证后已删除临时库。

---

## 八、CI

- Run ID：`49311958459`
- 提交：`7d2c7e477a2d646c948ac626489511bec23543ef`
- Job：Database Migrations（含 downgrade/再 upgrade）、Backend Tests、Frontend Checks（tsc + Vitest + Next build）全部 success。

---

## 九、未验证事项

1. 真实 Google Search Console / GA4 线上数据的端到端联调未在本阶段重复执行（沿用 M12 已关闭的连接与同步能力，本阶段只读取已落库聚合行）。
2. 投入记录尚无批量导入/财务系统对接，`source_kind=imported/external` 目前仅作为字段与口径预留。
3. 决策建议阈值为业务可解释常量（`rules.py`），尚未做历史回测调参。
4. 渠道级投入需人工显式填写渠道字段；系统不会从活动或 UTM 自动反推渠道成本。
5. 未做大规模数据量下的性能压测（当前查询均带 `brand_id` + 时间索引）。
