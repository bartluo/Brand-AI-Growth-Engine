# P0A2_R6_BUSINESS_REQUIREMENTS_CONFIRMATION.md

**阶段**：P0-A.2-R6 Pre-Implementation Governance
**日期**：2026-12-05
**性质**：五类任务 System Identity 业务需求调查与确认模板
**核心原则**：本文件不替业务方做决策。每个 UNKNOWN 项均需正式业务确认记录。

---

## 一、执行前置调查（源码 FACT）

### 1.1 当前 5 类任务的全部触发路径（生产代码）

| 任务 | enqueue 入口 | 路由调用点 | source 参数 | 实际触发方式 |
|---|---|---|---|---|
| knowledge pipeline | `enqueue_document_processing()` | `routers/knowledge.py:L90` | 默认 `"user"` | HTTP POST /api/v1/knowledge/documents |
| audits pipeline | `enqueue_website_audit()` | `routers/website_audits.py:L23-L44` | 默认 `"user"` | HTTP POST /api/v1/audits |
| ai pipeline | `enqueue_ai_test()` | `routers/ai_tests.py:L95` | 默认 `"user"` | HTTP POST /api/v1/ai-tests/runs |
| content pipeline | `enqueue_content_generation()` | `routers/content.py:L118` | 默认 `"user"` | HTTP POST /api/v1/content/topics |
| growth orchestrator | `enqueue_agent_run()` | `routers/growth.py:L59` | 默认 `"user"` | HTTP POST /api/v1/growth/runs |

### 1.2 关键发现（FACT — 源码可证）

**FACT-1：生产代码中不存在任何显式传 source="system" 的调用**
- 搜索范围：`backend/app/**/*.py`（排除 tests/）
- 搜索模式：`source.*=.*["']system["']`
- 结果：0 处命中
- 仅 `queue.py:L296` 有 `elif source == "system": pass` 分支，但该分支从未被生产代码触发

**FACT-2：当前不存在后台定时触发**
- 无 APScheduler 初始化
- 无 cron 表达式配置
- 无 `asyncio.create_task` 批量触发 Pipeline
- 无 `BackgroundTasks` 自触发链路
- `growth/retest.py` 写入 `GrowthRetest.status="scheduled"` + `scheduled_at`，但**未发现任何 cron 扫描 scheduled 任务并自动 enqueue 的代码**

**FACT-3：当前不存在任何脱离 user 身份的执行路径**
- 全部 5 个 Pipeline 入口均由 HTTP API 路由触发
- 全部 5 个路由端点均有认证依赖（`Depends(require_permission(...))`）
- 全部 5 个 enqueue 调用均携带 `ctx: AuthContext`
- Worker 执行阶段的 `elif source == "system"` 分支在生产中是死代码

### 1.3 结论

**当前五类任务全部在用户身份下执行。** System Identity 分支存在但未被实际使用。是否未来需要 System Identity 支撑新业务场景，由业务方正式确认。

---

## 二、五类任务逐项分析

### 2.1 Knowledge Pipeline（知识入库）

#### FACT

| 维度 | 值 |
|---|---|
| 业务用途 | 用户上传文档后，解析→清洗→分块→embedding→写入 pgvector，供知识检索 |
| 当前调用入口 | `routers/knowledge.py:L90` `enqueue_document_processing(document.id, brand_id, ctx)` |
| 当前执行主体 | Worker process_document()，携带 source="user" + ctx.user_id |
| 触发条件 | HTTP POST，有认证的用户手动上传 |
| 目标组织/品牌 | `ctx.can_access_brand(brand_id)` 限定 |
| 允许的 operation | 文档处理（内部，无跨租户） |
| 外部副作用 | Embedding API 调用（消耗 token 配额）+ 文件系统原始文件读取 |
| 当前是否需要脱离 user 身份 | **否** —— 当前全部用户触发，每次上传都有明确发起人 |

#### INFERENCE

- **可能的未来 System Identity 场景**：如果需要定时扫描某品牌的共享知识库目录自动入库（cron）
- **风险假设**：如果未来支持"定时批量处理待处理文档"，需要后台执行身份，但该场景**当前未实现**

#### UNKNOWN

- 业务方是否有"定时批量扫描并入库"的规划
- 业务方是否需要"用户离开后继续执行"（当前 Worker 独立进程，已脱离 HTTP 生命周期）

#### BUSINESS_CONFIRMATION_REQUIRED

**决策点 D-KNOWLEDGE-01**：未来知识入库是否存在脱离用户身份的后台自动化场景？

---

### 2.2 Audits Pipeline（官网审计）

#### FACT

| 维度 | 值 |
|---|---|
| 业务用途 | 用户发起官网诊断，抓取→解析→策略检测→Playwright 渲染→评分→持久化 |
| 当前调用入口 | `routers/website_audits.py:L23-L44` `enqueue_website_audit(audit.id, brand_id, ctx)` |
| 当前执行主体 | Worker run_website_audit()，携带 source="user" + ctx.user_id |
| 触发条件 | HTTP POST，有认证的用户手动发起 |
| 目标组织/品牌 | `ctx.can_access_brand(brand_id)` 限定 |
| 允许的 operation | 外部 HTTP 抓取 + 目标网站反复请求 |
| 外部副作用 | 10+ 次对目标网站的 HTTP 请求 + Playwright Chromium 启动 + robots.txt/sitemap.xml/llms.txt 抓取 |
| 当前是否需要脱离 user 身份 | **否** |

#### INFERENCE

- **可能的未来场景**：定时监测（Daily/Weekly 自动跑官网健康检查）
- **重要安全点**：Worker 对外发起 HTTP 请求，如果有 System Identity，必须严格限制目标域名白名单（TH-02 内部模块伪造 + TH-13 可信系统 scope 过宽）

#### UNKNOWN

- 业务方是否规划定时监测
- 目标网站是否需要 Rate-Limit 避免被爬虫封禁

#### BUSINESS_CONFIRMATION_REQUIRED

**决策点 D-AUDIT-01**：是否需要定时自动执行官网审计？频率如何？目标域名白名单如何管理？

---

### 2.3 AI Pipeline（AI 可见性测试）

#### FACT

| 维度 | 值 |
|---|---|
| 业务用途 | 用户发起 AI 平台品牌可见性测试，逐题调用 LLM→分析→持久化 |
| 当前调用入口 | `routers/ai_tests.py:L95` `enqueue_ai_test(run.id, brand_id, ctx)` |
| 当前执行主体 | Worker run_ai_test_task()，携带 source="user" + ctx.user_id |
| 触发条件 | HTTP POST，有认证的用户手动发起 |
| 目标组织/品牌 | `ctx.can_access_brand(brand_id)` 限定 |
| 允许的 operation | 对多个 AI 平台发起 API 调用 |
| 外部副作用 | 每个问题一次 LLM API 调用（token/quota 消耗）+ 原始响应 JSON 文件落盘 |
| 当前是否需要脱离 user 身份 | **否** |

#### INFERENCE

- **可能的未来场景**：定期复测 growth/retest.py 已创建 `GrowthRetest` 表（含 `scheduled_at` 和 `retest_type`），但 cron 扫描器不存在
- **关键幂等性点**：同一 run_id 重复执行会产生重复 AITestResult + Citation + 外部 token 消耗

#### UNKNOWN

- GrowthRetest 的 cron 扫描器是否规划
- 复测任务是否应该以 system 身份执行

#### BUSINESS_CONFIRMATION_REQUIRED

**决策点 D-AI-01**：GrowthRetest 定时复测是否需要 system 身份？频率和费用预算？

---

### 2.4 Content Pipeline（内容工厂）

#### FACT

| 维度 | 值 |
|---|---|
| 业务用途 | 用户创建选题后，AI 生成内容→事实核查→质量评分→快照 |
| 当前调用入口 | `routers/content.py:L118` `enqueue_content_generation(asset.id, brand_id, ctx)` |
| 当前执行主体 | Worker generate_content_asset()，携带 source="user" + ctx.user_id |
| 触发条件 | HTTP POST，有认证的用户手动创建选题 |
| 目标组织/品牌 | `ctx.can_access_brand(brand_id)` 限定 |
| 允许的 operation | LLM API 调用 + ContentVersion 快照创建 |
| 外部副作用 | 每次生成调用 LLM API（token/quota 消耗） |
| 当前是否需要脱离 user 身份 | **否** |

#### INFERENCE

- **可能的未来场景**：定时自动生成新内容（"每周自动生成 3 篇 GEO 内容"）—— 但业务风险高（低质量内容、token 成本失控）
- **当前**：全部用户手动选题

#### UNKNOWN

- 业务方是否规划自动内容生成
- 选题来源是否需要自动发现（基于关键词/竞品）

#### BUSINESS_CONFIRMATION_REQUIRED

**决策点 D-CONTENT-01**：是否需要自动内容生成？如果需要，选题来源和质量闸门如何配置？

---

### 2.5 Growth Orchestrator（增长主控）

#### FACT

| 维度 | 值 |
|---|---|
| 业务用途 | 用户手动触发增长 Agent，四种模式编排工具链 |
| 当前调用入口 | `routers/growth.py:L59` `enqueue_agent_run(run.id, brand_id, ctx)` |
| 当前执行主体 | Worker run_growth_agent()，携带 source="user" + ctx.user_id |
| 触发条件 | HTTP POST，有认证的用户手动触发 |
| 目标组织/品牌 | `ctx.can_access_brand(brand_id)` 限定 |
| 允许的 operation | 调用内部工具链（brand_init / brand_scan / website_audit / competitor_scan / growth_plan / growth_report / ai_test_run） |
| 外部副作用 | 取决于工具链（可能触发 AI 测试、官网审计、知识库扫描等） |
| 当前是否需要脱离 user 身份 | **否** |

#### INFERENCE

- **可能的未来场景**：定时增长监测（每周自动跑 MONITOR 模式）+ 异常告警
- **复杂度最高的场景**：growth orchestrator 可能级联触发其他 Pipeline（如 `ai_test_run` 工具可能内部再 enqueue AI Pipeline），如果 orchestrator 以 system 身份跑，下游 Pipeline 也需要授权

#### UNKNOWN

- 业务方是否需要定时增长监测
- 是否需要跨 Pipeline 的 system 身份传播

#### BUSINESS_CONFIRMATION_REQUIRED

**决策点 D-GROWTH-01**：是否需要定时增长监测 + 告警？频率？触发哪些下游 Pipeline？

---

## 三、五类任务 System Identity 需求综合矩阵

| 任务 | 当前 source | 生产 source="system" 调用 | 后台 cron | 需要 System Identity | 证据等级 | 业务确认 |
|---|---|---|---|---|---|---|
| knowledge | "user" | 0 处 | 无 | **UNKNOWN** | FACT | D-KNOWLEDGE-01 |
| audits | "user" | 0 处 | 无 | **UNKNOWN** | FACT | D-AUDIT-01 |
| ai_visibility | "user" | 0 处 | 无 | **UNKNOWN** | FACT | D-AI-01 |
| content_factory | "user" | 0 处 | 无 | **UNKNOWN** | FACT | D-CONTENT-01 |
| growth | "user" | 0 处 | 无 | **UNKNOWN** | FACT | D-GROWTH-01 |

### 综合结论（严格限定）

1. **当前不需要 System Identity** —— 五类任务全部在用户身份下执行，没有后台自动化场景
2. **Worker 层 system 分支是死代码** —— queue.py:L296 的 `elif source == "system": pass` 在生产代码中永远不会触发
3. **未来可能需要，但必须由业务方确认** —— GrowthRetest（已建 scheduled 表但无 cron 扫描器）和定时监测是最可能的两个场景

---

## 四、正式业务确认记录模板

以下每个确认项必须由业务方正式签署。**未签署前一律保持 UNKNOWN。**

### 决策模板（每个确认事项填写）

```
决策编号: D-{MODULE}-{NN}
业务场景: {一句话描述}
需要确认的问题: {具体问题}
可选决策:
  A. {描述}
  B. {描述}
  C. 维持现状（不引入 System Identity）
业务影响: {如果做了 A/B/C 分别影响什么}
技术影响: {对架构/Pipeline/数据库的影响}
风险: {安全风险/费用风险/运维风险}
确认责任人: {职务/姓名}
确认时间: {YYYY-MM-DD}
原始确认依据: {会议纪要编号/文档编号/截图链接}
最终结论: {A / B / C}
```

---

## 五、当前状态锁定

| 事项 | 状态 |
|---|---|
| 五类任务当前 source | **全部 "user"（FACT）** |
| 生产代码 source="system" 调用数 | **0（FACT）** |
| 后台 cron 调度 | **不存在（FACT）** |
| Worker system 分支运行状态 | **死代码（FACT）** |
| 五类任务 System Identity 正式需求 | **全部 UNKNOWN** |
| 正式业务确认记录 | **NOT_FOUND** |

**保护**：在收到以下确认之前，不得将任何任务标记为"需要 System Identity"：
- D-KNOWLEDGE-01 至 D-GROWTH-01 全部签署
- 或业务方明确批准维持现状（C）

---

## 六、下一阶段行动建议

1. **业务负责人** 审阅本文件并签署 D-{MODULE}-01 ~ D-{MODULE}-05 共 5 个决策
2. 如果全部选择 C（维持现状）：System Identity 实施范围可大幅缩小
3. 如果有选择 A/B：必须启动相应 System Identity 场景的技术设计（scope 范围、目标域名白名单、费用闸门）
4. 建议先做 GrowthRetest cron 扫描器的技术设计（该业务场景已有 DB 表），再决定是否需要 System Identity

---

**本文件为业务需求确认的唯一可信来源。任何 UNKNOWN 不得被技术推断升级。**
