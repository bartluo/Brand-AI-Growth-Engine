# P1-10E 03：工具权限面完整矩阵

- 阶段：PHASE P1-10E
- 基线 HEAD：`5e4d80902cf3b99c907240c8312f6f1984705351`
- 审计性质：只读源码审计；本文件为新增审计报告，不修改任何业务代码。
- 分类口径与 `01_P1_10E_AUTH_CONTEXT_SOURCE_AUDIT.md` 一致。
- 本矩阵覆盖 `backend/app/growth/tools.py:51-76` 注册的**全部 17 个工具**，不遗漏、不沿用历史结论。

## 1. 结论摘要

1. `TOOL_SPECS` 注册 17 个工具；`IMPL` 注册 17 个实现；二者一一对应（`tools.py:51-76,388-406`）。
2. 17/17 工具函数均不接收 `AuthContext`；`call_tool()` 也不接收 `AuthContext`（`tools.py:409-417`）。因此工具层无法调用 `AuthContext.can_access_brand()`，也没有 `permission_codes` 或 `org_id` 边界。
3. 只有 4 个工具存在“资源真实 `brand_id` 与 `payload.brand_id` 一致性”校验：`content_generate`（`tools.py:203-219`）、`content_validate`（`tools.py:237-252`）、`task_execute`（`tools.py:298-313`）、`growth_strategies`（仅传入 `diagnosis_id` 时，`tools.py:340-364`）。资源一致性校验不等于调用者授权。
4. `authority_scan` 最危险：`TOOL_SPECS` 要求 `brand_id` 且 `requires_approval=True`（`tools.py:58`），但实现只调用 `check_source(payload["source_id"])`（`tools.py:261-262`），完全忽略 `brand_id`；`check_source` 以 `AuthoritySource.brand_id` 决定品牌上下文、发外部 HTTP 请求并写入 `SourceCheck`、更新 `AuthoritySource`（`authority/checker.py:38-141`）。该工具同时具备“任意非空 brand_id 通过参数校验 + 实际资源决定品牌 + 写副作用 + 外部请求 + 无审批执行”五个特征。
5. `growth_retest` 不需要 `brand_id`（`tools.py:72-73,378-380`），仅按 `retest_id` 读取资源并按 `retest.brand_id` 读写数据（`growth/retest.py:94-109`）；工具层没有品牌授权，也没有资源归属校验。
6. `knowledge_search` 只按 `KnowledgeChunk.brand_id` 过滤，未过滤 `KnowledgeDocument.brand_id`（`tools.py:187-193`）；若两表品牌归属不一致，存在跨品牌内容片段读取的潜在风险。当前仓库未证明存在该类脏数据。
7. 多个 `ToolSpec.side_effect` 与实际实现不一致：`brand_init` 标注 write 但实际只读；`growth_diagnose`、`growth_retest`、`growth_cockpit` 标注 read 但实际写入数据库。此项属于**已证实问题 / 设计缺陷**，会造成“按 spec 判断风险”的误判。
8. `_validate()` 只检查必填键是否 truthy（`tools.py:87-92`），不做授权检查；`call_tool()` 也未处理 `requires_approval`（`tools.py:409-417`）。因此 `authority_scan` 与 `task_execute` 的审批标记不会在统一工具入口生效。

## 2. 完整工具矩阵

符号说明：

- `是`：源码中存在对应行为。
- `否`：源码中未发现对应行为。
- `部分`：仅部分分支或仅资源存在性/一致性校验，不构成调用者授权。
- `不适用`：该工具不以资源 ID 作为独立授权对象，或没有该字段。
- “写副作用”指工具或其直接调用的下游管道会写数据库；“外部”指外部 HTTP、LLM、Embedding、浏览器渲染或队列/服务调用。

| # | 工具 | 读取 brand_id | 查询真实资源 | 验证资源 brand_id | 验证 `AuthContext.can_access_brand()` | 检查 permission_codes | 组织级边界 | 写副作用 | 外部 API / LLM / 队列等 | 缺失身份或空 brand_id 绕过 | payload.brand_id 与资源归属不一致 |
|---:|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `brand_init` | 是 | 是：`Brand`、`QueryQuestion` | 部分：按 `brand_id` 主键取品牌，无独立资源可比 | 否 | 否 | 否 | 否（实现只读，spec 标 write） | 否 | 缺失身份可调用；空 brand_id 被 `_validate` 拒绝 | 不适用：brand 自身即目标资源 |
| 2 | `brand_scan` | 是 | 是：`Brand`、`BrandFact`、`KnowledgeDocument` | 部分：按 `brand_id` 主键取品牌 | 否 | 否 | 否 | 否 | 否 | 缺失身份可调用；空 brand_id 被拒绝 | 不适用 |
| 3 | `website_audit` | 是 | 部分：创建前不校验 `Brand` 存在性 | 否 | 否 | 否 | 否 | 是：创建 `WebsiteAudit`，管道写 `WebsitePage`/审计结果 | 是：外部爬虫、httpx、Playwright 渲染（`audits/pipeline.py:42-58`） | 缺失身份可调用；任意 truthy brand_id 可被写入；空值被拒绝 | 不适用：资源 brand 由 payload 决定，未校验品牌真实性 |
| 4 | `knowledge_search` | 是 | 是：`KnowledgeChunk` join `KnowledgeDocument` | 部分：只过滤 chunk brand，未过滤 document brand | 否 | 否 | 否 | 否 | 配置相关：embedding 可本地或 OpenAI-compatible（`adapters/embedding/registry.py:10-21`） | 缺失身份可调用；空值被拒绝 | 是（潜在风险）：chunk 与 document 品牌不一致时可能返回跨品牌文档标题/片段 |
| 5 | `content_generate` | 是（UUID 归一） | 是：`ContentTopic` | **是**：`tools.py:215-219` | 否 | 否 | 否 | 是：创建 `ContentAsset`、生成快照/版本 | 是：LLM 生成与知识检索（`content_factory/pipeline.py:56-111`） | 缺失身份可调用；空/非法 brand_id 被拒绝 | 已拦截：topic 品牌与 payload 不一致会 fail |
| 6 | `content_validate` | 是（UUID 归一） | 是：`ContentAsset` | **是**：`tools.py:249-252` | 否 | 否 | 否 | 否：事实/质量评分，未写库 | 未发现外部调用 | 缺失身份可调用；空/非法值被拒绝 | 已拦截：asset 品牌与 payload 不一致会 fail |
| 7 | `authority_scan` | 是（spec 要求，实现忽略） | 是：`AuthoritySource` by `source_id` | 否 | 否 | 否 | 否 | 是：写 `SourceCheck`，更新 `AuthoritySource` | 是：外部 HTTP GET（`authority/checker.py:63-70`） | 缺失身份可调用；任意非空 brand_id 通过校验但不起作用；空值被拒绝 | **是（已证实设计问题）**：实际品牌来自 `source.brand_id`，与 payload.brand_id 无关联 |
| 8 | `ai_test_run` | 是 | 部分：先查 `AIPlatform`，创建后才由下游按 ID 读 `AITestRun` | 否 | 否 | 否 | 否 | 是：创建 `AITestRun`，写结果/引用/指标 | 是：平台 chat adapter 外部调用（`ai_visibility/pipeline.py:114-161`） | 缺失身份可调用；任意 truthy brand_id 写入；空值被拒绝 | 不适用：资源品牌由 payload 创建，未校验品牌存在 |
| 9 | `competitor_scan` | 是 | 是：`Competitor`、品牌特征、选题、AI 测试样本 | 部分：按 brand 过滤，无独立资源断言 | 否 | 否 | 否 | 否 | 未发现外部调用；`compare_competitors` 为本地聚合 | 缺失身份可读取任意已知 brand 的竞品数据；空值被拒绝 | 不适用：无外部资源 ID |
| 10 | `growth_plan` | 是 | 是：`Brand`、`WebsiteAudit`、`AITestRun`、`ContentAsset`、`Competitor` 等 | 否 | 否 | 否 | 否 | 是：创建 `GrowthTask` | 未发现直接外部调用；内部诊断为本地查询 | 缺失身份可在任意 brand 下创建任务；空值被拒绝 | 不适用：无外部资源 ID |
| 11 | `task_execute` | 是 | 是：`GrowthTask` | 是：`tools.py:305-313`，且 executor 有二次校验 `executor.py:39-43` | 否 | 否 | 否 | 是：任务状态/日志/复测创建 | 是：递归 `call_tool`，可触发外部工具 | 缺失身份可调用；空值被拒绝；审批不绑定调用者身份 | 不一致被拒绝（仅资源一致性，不是授权） |
| 12 | `growth_report` | 是 | 是：官网、AI、任务、知识、信源、竞品聚合 | 部分：按 brand 过滤，无独立资源断言 | 否 | 否 | 否 | 否 | 未发现外部调用 | 缺失身份可读取任意已知 brand 报告；空值被拒绝 | 不适用：无外部资源 ID |
| 13 | `growth_diagnose` | 是 | 是：`Brand` 与跨模块快照 | 否 | 否 | 否 | 否 | 是：`persist=True` 写入 `GrowthDiagnosis` | 未发现外部调用 | 缺失身份可在任意 brand 下生成并持久化诊断；空值被拒绝 | 不适用：无外部资源 ID |
| 14 | `growth_strategies` | 是 | 是：`GrowthDiagnosis`（仅传 `diagnosis_id` 时）、跨模块数据 | 部分：仅 `diagnosis_id` 分支校验；无 `diagnosis_id` 分支不校验资源 | 否 | 否 | 否 | 是：删除旧 `GrowthStrategy` 并写入新策略；无诊断 ID 时还会写 `GrowthDiagnosis` | 未发现外部调用 | 缺失身份可改写任意 brand 的策略；空值被拒绝 | `diagnosis_id` 不一致被拒绝；无 `diagnosis_id` 时无外部资源可比 |
| 15 | `growth_plan_create` | 是 | 是：`GrowthTask`，下游还支持可选诊断/策略 ID，但工具层未传 | 否 | 否 | 否 | 否 | 是：删除同 brand/horizon 旧计划并写入 `GrowthPlan`/`GrowthPlanItem` | 未发现外部调用 | 缺失身份可破坏性改写任意 brand 计划；空值被拒绝 | 不适用：工具层未接收外部资源 ID |
| 16 | `growth_retest` | 否 | 是：`GrowthRetest`，并按 `retest.brand_id` 读取官网/AI 数据 | 否 | 否 | 否 | 否 | 是：写 `after_data/delta/status/completed_at` | 未发现外部调用 | 缺失身份可按任意 `retest_id` 读写；无需 brand_id | 无 payload brand 可比；资源 ID 即品牌入口 |
| 17 | `growth_cockpit` | 是 | 是：任务、诊断快照、健康分数据 | 部分：按 brand 过滤/生成，无独立资源断言 | 否 | 否 | 否 | 是：默认写入 `GrowthHealthScore` | 未发现外部调用 | 缺失身份可在任意 brand 下生成并持久化健康分；空值被拒绝 | 不适用：无外部资源 ID |

符号说明：`是` = 源码中明确存在；`否` = 全仓证据未发现；`部分` = 仅特定分支或仅数据过滤，不构成授权；`不适用` = 该维度在该工具结构上不存在。

## 2. 工具参数校验与授权校验的区别

`call_tool()` 只调用 `_validate()`（`tools.py:87-92`），后者只检查 `spec.required` 中每个 key 是否 truthy。它没有：

- UUID 格式/存在性统一校验；
- `AuthContext`；
- `can_access_brand()`；
- `permission_codes` 检查；
- 组织边界；
- `requires_approval` 执行；
- 审计身份来源记录。

因此“参数齐全”与“调用者有权执行”在当前架构中是两件完全无关的事。`authority_scan` 是最直接的反例：`brand_id` 通过 `_validate`，但实现根本不读取它。

## 3. 资源品牌一致性校验的正确定位

以下四处一致性校验是真实的源码行为，但它们回答的是：

> 这个资源是否属于 payload 声明的品牌？

而不是：

> 这个调用者是否有权操作该品牌？

| 工具 | 证据 | 校验对象 | 能阻止什么 | 不能阻止什么 |
|---|---|---|---|---|
| `content_generate` | `tools.py:203-219` | `ContentTopic.brand_id` vs `payload.brand_id` | 跨品牌选题生成 | 无身份调用者用自有品牌选题生成 |
| `content_validate` | `tools.py:237-252` | `ContentAsset.brand_id` vs `payload.brand_id` | 跨品牌资产核验 | 无身份调用者核验任意已知品牌资产 |
| `task_execute` | `tools.py:298-313`、`executor.py:39-43` | `GrowthTask.brand_id` vs `payload.brand_id` | 跨品牌任务执行 | 无身份调用者执行本品牌任务；审批不绑定调用者 |
| `growth_strategies` | `tools.py:340-364` | `GrowthDiagnosis.brand_id` vs `payload.brand_id` | 跨品牌诊断引用 | 无身份调用者改写本品牌策略；无 `diagnosis_id` 分支完全绕开该校验 |

结论：资源一致性是必要防线，但不是身份授权防线。把它当作授权会产生“资源属于品牌 A，所以谁都能操作品牌 A”的错误等价。

## 4. 逐工具证据与风险说明

### 4.1 brand_init

- 证据：`tools.py:52,123-136`。
- 读取 `Brand` 与 `QueryQuestion`；`ToolSpec.side_effect` 标为 write，但函数内没有 `db.add/commit`，实际为读操作。
- 无 `AuthContext`、无权限码、无组织边界。
- 风险：知道 `brand_id` 的无身份调用者可读取品牌名称、官网有无和问题数量。分类：**已证实工具层授权缺口**；spec/实现不一致为**设计缺陷**。

### 4.2 brand_scan

- 证据：`tools.py:53,139-161`。
- 读取品牌、事实、知识文档数量；`db.get(Brand, ...)` 未处理 `None`，非法/不存在品牌会在下游属性访问处异常并被 `call_tool` 包装为失败。
- 无身份授权。
- 风险：跨品牌资产完整度信息泄露。分类：**已证实工具层授权缺口**。

### 4.3 website_audit

- 证据：`tools.py:54,164-178`、`audits/pipeline.py:31-102,75-100`。
- 直接以 `payload.brand_id` 创建 `WebsiteAudit`，未验证品牌存在；随后抓取任意 `target_url`，写 `WebsitePage` 与审计报告。
- 无身份授权；无资源一致性校验（因为写入前没有既有资源）。
- 风险：任何可触发工具层的人都能把外部抓取任务与结果挂到任意 brand 下，并产生外部网络请求和 DB 写入。分类：**已证实工具层授权缺口 + 潜在风险（任意 URL 外联）**。URL 是否被 SSRF 规则拦截属于下游实现细节，当前审计未判定为已发生。

### 4.4 knowledge_search

- 证据：`tools.py:55,181-198`、`adapters/embedding/registry.py:10-21`。
- `KnowledgeChunk.brand_id == payload.brand_id`，但未约束 `KnowledgeDocument.brand_id`。
- 存在配置相关的 embedding 调用：`local-hashing` 为本地实现，`openai-compatible` 为外部服务。
- 风险：脏数据或不一致写入导致跨品牌文档内容片段被检索。当前仓库未提供此类数据已存在的证据，分类：**潜在风险**；无身份授权为**已证实问题**。

### 4.5 content_generate

- 证据：`tools.py:56,201-231`、`content_factory/pipeline.py:56-111`。
- 有资源品牌一致性校验；随后写 `ContentAsset`、调用 LLM 生成、事实评分与版本快照。
- 无身份授权。
- 风险：任何无身份调用者只要给出同品牌 `topic_id`，即可生成内容并产生 LLM 成本。分类：一致性校验**已证实存在**；授权缺失为**已证实问题**。

### 4.6 content_validate

- 证据：`tools.py:57,234-258`、`content_factory/pipeline.py:38-53`。
- 有资源品牌一致性校验；`evaluate_asset` 为本地事实/质量评分，未发现外部 API。
- 无身份授权。
- 风险：无身份调用者可对已知品牌资产执行核验并读取同品牌其他资产正文作为比对上下文的一部分。分类：授权缺失为**已证实问题**。

### 4.7 authority_scan

- 证据：`tools.py:58,261-262`、`authority/checker.py:38-141`。
- `brand_id` 被 `_validate` 要求，但实现完全忽略；真实品牌来自 `AuthoritySource.brand_id`。
- `check_source` 发送外部 HTTP 请求，写 `SourceCheck`，更新 `AuthoritySource` 状态字段。
- `requires_approval=True` 只存在于 spec；`call_tool` 没有执行审批门。
- 风险：伪造 `payload.brand_id` 可绕过“参数看上去正确”的表象，实际对任意 `source_id` 所属品牌执行外部检查与写入。分类：**已证实问题 / 高风险工具**；是否已被实际利用当前仓库无法确认。

### 4.8 ai_test_run

- 证据：`tools.py:59,265-280`、`ai_visibility/pipeline.py:102-199`。
- 未校验品牌存在；按 `payload.brand_id` 创建 `AITestRun`，调用平台适配器与本地分析，写结果、引用、指标。
- 无身份授权。
- 风险：无身份调用者可在任意品牌下触发外部 LLM 调用并产生测试数据与费用。分类：**已证实工具层授权缺口；潜在风险为外部成本滥用**。

### 4.9 competitor_scan

- 证据：`tools.py:60,283-286`、`competitor/compare.py:63-` 返回品牌聚合结果。
- 无身份授权；无外部调用证据。
- 风险：跨品牌竞品数据读取。分类：**已证实工具层授权缺口**。

### 4.10 growth_plan

- 证据：`tools.py:61,289-292`、`growth/signals.py:36-` 创建 `GrowthTask`。
- 无身份授权；写入任务。
- 风险：无身份调用者可在任意品牌生成任务，污染后续执行队列。分类：**已证实工具层授权缺口**。

### 4.11 task_execute

- 证据：`tools.py:62-63,295-319`、`growth/executor.py:27-111`。
- 有资源品牌一致性校验和 executor 二次校验；有审批门，但审批绑定的是 task/brand/action/status，不绑定调用者身份。
- 成功后自动创建 `GrowthRetest`，并经 `ACTION_TO_TOOL` 递归调用工具。
- 风险：无身份调用者在品牌一致且审批存在时可触发执行；权限码 `growth.run` 只在 HTTP 路由层检查，递归路径没有。分类：**已证实工具层授权缺口**；审批设计不绑定调用者为**设计缺陷**。

### 4.12 growth_report

- 证据：`tools.py:64,322-325`、`growth/report.py:21-`。
- 跨模块聚合查询均按 brand 过滤，但无调用者授权。
- 风险：跨品牌经营数据读取。分类：**已证实工具层授权缺口**。

### 4.13 growth_diagnose

- 证据：`tools.py:66-67,330-333`、`growth/diagnoser.py:294-331`。
- `TOOL_SPECS` 标 read，但调用 `run_diagnosis(..., persist=True, trigger="agent")` 会写 `GrowthDiagnosis`。
- 无身份授权。
- 风险：无身份调用者可在任意品牌下生成并持久化诊断。分类：**已证实工具层授权缺口 + spec/实现不一致**。

### 4.14 growth_strategies

- 证据：`tools.py:68-69,336-369`、`growth/strategy_generator.py:119-205`。
- 传入 `diagnosis_id` 时有资源品牌一致性校验；否则直接以 payload brand 生成诊断并写策略。
- 写策略前会删除同品牌旧策略（`strategy_generator.py:191-194`）。
- 风险：无身份调用者可删除/重写任意品牌策略。分类：**已证实工具层授权缺口**；删除旧策略属于高风险写入副作用。

### 4.15 growth_plan_create

- 证据：`tools.py:70-71`、`growth/planner.py:40-`。
- 按 horizon 删除同品牌旧计划后写入新计划和条目（`planner.py:78-97`）。
- 工具层未传 `task_ids/diagnosis_id/strategy_id`，因此本入口的跨资源风险有限，但品牌授权仍缺失。
- 风险：无身份调用者可破坏性改写任意品牌计划。分类：**已证实工具层授权缺口**。

### 4.16 growth_retest

- 证据：`tools.py:72-73,378-380`、`growth/retest.py:94-146`。
- 无 `brand_id` 参数，按 `retest_id` 获取资源；使用资源自身 `brand_id` 读官网/AI 数据，并写回复测结果。
- 无身份授权，也无资源归属断言。
- 风险：枚举/获知 `retest_id` 后可读其他品牌数据并改写复测状态。分类：**高风险已证实工具层授权缺口**；是否已有真实枚举行为当前仓库无法确认。

### 4.17 growth_cockpit

- 证据：`tools.py:74-75`、`growth/cockpit.py:20-59`。
- 标 read，但默认 `generate_health_score=True` 写 `GrowthHealthScore`。
- 无身份授权。
- 风险：无身份调用者可在任意品牌下写入健康分快照并读取驾驶舱数据。分类：**已证实工具层授权缺口 + spec/实现不一致**。

## 5. 权限面总体分类

| 分类 | 结论 |
|---|---|
| 已证实问题 | 17/17 工具无 `AuthContext`；17/17 工具无 `can_access_brand()`；17/17 工具无 `permission_codes`；17/17 工具无组织边界；`authority_scan` 忽略 `brand_id` 且无审批执行；`growth_retest` 无品牌参数即可读写 |
| 潜在风险 | `knowledge_search` 的 chunk/document 品牌不一致；`website_audit` 与 `ai_test_run` 的外部调用成本/外联面；`growth_strategies`/`growth_plan_create` 的破坏性写入 |
| 设计缺陷 | 资源品牌一致性被误当作授权；多处 `ToolSpec.side_effect` 与实际实现不一致；`requires_approval` 只在 spec 中存在，`call_tool` 不执行 |
| 当前仓库无法确认 | 是否有外部调用者直接调用工具实现；是否存在 chunk/document 跨品牌脏数据；部署环境对外部 HTTP/LLM 的网络可达性；`authority_scan`/`growth_retest` 是否已被实际越权利用 |

本结论与 `01_P1_10E_AUTH_CONTEXT_SOURCE_AUDIT.md`、`02_P1_10E_TOOL_CALL_CHAIN_AUDIT.md`、`04_P1_10E_WORKER_AND_API_KEY_IDENTITY_AUDIT.md` 保持一致：工具层目前只能看到 payload，看不到可信调用者。
