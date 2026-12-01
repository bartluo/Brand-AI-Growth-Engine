# BILLING_ARCHITECTURE.md — 商业化架构设计

## 一、设计原则

1. **所有限制配置化**：套餐配额写在 `plans` 表，不硬编码
2. **不接真实支付**：设计预留但不实现 Stripe / webhook
3. **估算 vs 实际成本分离**：`ai_call_logs.estimated_cost_usd`（best-effort）vs `actual_cost_usd`（账单对账后填）
4. **超配额立即阻止**：返回 429 + `BILLING_PLAN_LIMIT` 错误码，不静默降级

## 二、套餐定义（plans 表，已内置 4 套）

| Tier | plan_code | 品牌数 | AI 调用/月 | 价格/月 | 目标客户 |
|------|-----------|--------|-----------|---------|----------|
| Starter | starter | 1 | 1,000 | $0 | 个人创作者、小品牌试点 |
| Professional | professional | 3 | 10,000 | $199 | 中型品牌、独立顾问 |
| Business | business | 10 | 100,000 | $999 | 多品牌企业、代理机构 |
| Enterprise | enterprise | 不限 | 不限 | 按报价 | 集团客户、定制需求 |

> 价格 + 配额全部在数据库里，可随时调整，**零代码改动**。

### 可配置配额项

- `max_brands` — 品牌数量
- `max_users` — 用户数量（未来 User 表就绪后生效）
- `ai_calls_per_month` — AI 调用次数
- `content_generations_per_month` — 内容生成次数
- `website_audits_per_month` — 官网诊断次数
- `ai_tests_per_month` — AI 测试次数
- `report_exports_per_month` — 报告导出次数
- `features` — JSONB 特性开关列表

字段为 null 表示不限量。

## 三、数据流

```
请求进入 → commercial.quotas.check_and_consume_quota()
    │
    ├─ 查 brand_plan_quotas.brand_id → plan_id
    │   （内存缓存 60s，避免每请求查 DB）
    │
    ├─ 查 plans.{ai_calls_per_month} → limit
    │
    ├─ brand_plan_quotas.{ai_calls_this_month} vs limit
    │   ├─ 足够 → 消耗（+1）
    │   └─ 不足 → raise BillingLimitError → 429 BILLING_PLAN_LIMIT
    │
    └─ 消耗后写回 brand_plan_quotas，缓存失效

AI 调用
    │
    └─ http_client.call_provider → ai_call_cost._log_ai_call
           ├─ 成功：estimated_cost_usd 填入
           └─ 失败：只记 success=false，不算成本

月度周期切换
    │
    └─ cron（待实现）：自动 reset brand_plan_quotas 计数器
```

## 四、API

| 方法 | 端点 | 说明 |
|------|------|------|
| GET | `/api/v1/plans` | 列出所有套餐（公开） |
| GET | `/api/v1/usage/{brand_id}` | 品牌当前使用量快照 |
| GET | `/api/v1/ai-costs/{brand_id}` | AI 调用成本明细 |

## 五、数据库表

### plans（套餐定义）

```
plan_code        varchar(50)   PK, unique
name             varchar(100)  展示名
tier             varchar(20)   starter/professional/business/enterprise
max_brands       integer       null=不限
max_users        integer
ai_calls_per_month           ...
content_generations_per_month
website_audits_per_month
ai_tests_per_month
report_exports_per_month
features         jsonb         ["brand_diagnosis", "ai_visibility_monitor", ...]
price_monthly_usd numeric      null=按报价（Enterprise）
is_active        boolean       true=对外展示
description      text
```

### brand_plan_quotas（品牌当前配额）

```
brand_id              uuid          FK brands.id, unique
plan_id               uuid          FK plans.id
ai_calls_this_month               integer
content_generations_this_month    integer
website_audits_this_month         integer
ai_tests_this_month               integer
report_exports_this_month         integer
period_start          timestamptz   当前计费周期开始（用于月度 reset）
```

### ai_call_logs（成本追踪 — 独立表，不参与套餐校验）

见 Stage 14 实现细节。

## 六、待接入（未实现，需用户确认）

| 能力 | 说明 | 风险 |
|------|------|------|
| Stripe 订阅管理 | 自动创建/取消订阅 + webhook 验签 | PCI 合规；需 Stripe 账号 |
| PayPal / Alipay 等 | 多支付渠道 | 地区合规 |
| 自助升级/降级 | 用户在前端自行变更套餐 | 需 Stripe Customer Portal |
| 发票/账单 | 自动生成 PDF 发票 | 税务合规 |
| 账单对账 | 从 Stripe/LLM 供应商账单回填 actual_cost_usd | 供应商 API 稳定性 |
| 月度配额自动 reset | cron 每月 1 号 00:00 重置所有 brand_plan_quotas | 需实现 pg_cron 或 Worker 定时任务 |
| 实时用量仪表盘 | 前端可视化图表 | 前端工作量 |

## 七、诚实边界

- ✅ **已实现**：4 套餐定义 + 配额校验中间件 + 成本追踪 + usage 端点
- ✅ **已内置**：配额超限自动阻止（返回 429）
- ❌ **未实现**：真实支付 + 账单 + 月度 reset 定时任务
- ❌ **未实现**：用户自助升级界面
- ⚠️ **注意**：当前所有 brand 未绑定 plan_id → check_and_consume_quota 自动放行（开发期宽松模式）

**接入支付前置条件**：用户确认 Stripe 接入 + 提供 Stripe API Key + 确认计费周期规则。
