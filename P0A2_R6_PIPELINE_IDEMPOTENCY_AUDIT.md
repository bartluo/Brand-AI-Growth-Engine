# P0A2\_R6\_PIPELINE\_IDEMPOTENCY\_AUDIT.md

**阶段**：P0-A.2-R6 Pre-Implementation Governance
**日期**：2026-12-05
**性质**：Pipeline 业务幂等性专项审计（支撑 FC-11 / DG-01）
**核心规则**：

1. Worker 层 nonce/重放防护 ≠ Pipeline 业务幂等 —— 前者是授权层，后者是业务模块责任
2. Worker 层 JTI/logical\_task\_id 领取 ≠ Pipeline 外部副作用幂等 —— 前者防重复执行同一任务，后者防副作用重复产生
3. ARQ `dequeue_job` 原子出队 ≠ 业务操作幂等 —— Worker 崩溃后 `max_tries=3` 会自动重试，外部副作用仍会重复

***

## 一、幂等性三层定义（必须严格区分）

| 层级                   | 范围                   | 保护目标                                                      | 当前状态                                         |
| :------------------- | :------------------- | :-------------------------------------------------------- | :------------------------------------------- |
| **L1 身份与授权幂等**       | Worker 层             | 防止同一个 credential 被重放、防止同一个 jti 被领取两次                      | **设计中** — Ed25519 + jti 领取 + nonce SETNX     |
| **L2 Pipeline 调用幂等** | Worker → Pipeline 入口 | Worker 层把同一个 entity\_id 传给 Pipeline 两次时，Pipeline 内部能否安全处理 | **部分存在** — knowledge 有；其余 4 类 Pipeline 未显式设计 |
| **L3 外部副作用幂等**       | Pipeline → 外部系统      | 同一个业务任务的外部副作用（API 调用、HTTP 请求、文件写入）是否唯一                    | **几乎不存在** — 5 类 Pipeline 全部有不可恢复的外部副作用       |

### 禁止混淆

> L1 覆盖的是"谁能执行这个任务"。L2 覆盖的是"同一个任务被执行两次时 Pipeline 内部状态能否一致"。L3 覆盖的是"同一个任务的外部副作用是否会重复产生"。
>
> **本文件审计的是 L2 + L3（Pipeline 业务幂等）。L1 由 System Identity 设计解决。**

***

## 二、五类 Pipeline 逐项审计

### 2.1 Knowledge Pipeline（`knowledge/pipeline.py`）

#### 核心执行路径

```
process_document() → SessionLocal → 读取 KnowledgeDocument
  → parse_file() → clean_text() → chunk_text()  [本地]
  → adapter.embed_texts(chunks)                 [外部 Embedding API]
  → DELETE 所有旧 KnowledgeChunk WHERE document_id=?  [DB 幂等清理]
  → INSERT 新 KnowledgeChunk × N                 [DB 幂等重建]
  → UPDATE KnowledgeDocument status=ready
```

#### 副作用清单

| #  | 类型     | 具体                                                                         | 可重复执行                            | 证据     |
| :- | :----- | :------------------------------------------------------------------------- | :------------------------------- | :----- |
| S1 | DB 写   | `DELETE KnowledgeChunk WHERE document_id=?`                                | ✅ 幂等 —— 删除已删除的记录无副作用             | L57    |
| S2 | DB 写   | `INSERT KnowledgeChunk × N`                                                | ✅ 幂等 —— 因为 S1 先清空，chunk\_hash 相同 | L60-73 |
| S3 | DB 写   | `UPDATE KnowledgeDocument status/embedding_model/token_count/content_hash` | ✅ 幂等 —— 覆盖更新                     | L75-78 |
| S4 | 外部 API | `adapter.embed_texts(chunks)`                                              | ❌ **非幂等** —— 每次调用消耗 token/quota  | L52    |
| S5 | 文件读    | `Path(document.source_uri).exists()` + `parse_file(path)`                  | ✅ 可重复读                           | L42-46 |

#### 重试行为

| 场景                   | 行为                                                     | 证据                  |
| :------------------- | :----------------------------------------------------- | :------------------ |
| Embedding API 调用中途崩溃 | Worker 捕获异常 → 重试（max\_tries=3）                         | queue.py:L493       |
| DB 写入前崩溃             | Pipeline rollback（已在 SessionLocal 内）→ Worker 重试        | pipeline.py:L83     |
| DB 写完但 commit 前崩溃    | SessionLocal context manager 退出自动 rollback → Worker 重试 | with SessionLocal() |

#### 幂等性判定

| 维度               | 结果                                                         |
| :--------------- | :--------------------------------------------------------- |
| L2 Pipeline 内部幂等 | ✅ **良好** —— delete + rebuild 模式                            |
| L3 外部副作用幂等       | ❌ **非幂等** —— Embedding API 每次都消耗 quota                     |
| 当前保护             | 仅靠 Worker max\_tries 限制重试次数（3 次），无更细粒度闸门                   |
| 崩溃恢复风险           | Embedding 成功但 DB 写入前崩溃 → 重试再次调用 Embedding → **重复消耗 quota** |
| 证据等级             | FACT —— 源码可证                                               |

#### 缺失的业务确认

* Embedding quota 有没有配额闸门？超限后应 fail-closed 还是允许？
* 同一 document 被重复触发的场景（用户两次点击上传）的业务预期是什么？

***

### 2.2 Audits Pipeline（`audits/pipeline.py`）

#### 核心执行路径

```
run_audit() → SessionLocal → 读取 WebsiteAudit
  → crawl(target_url, scope)                     [外部 HTTP × 10+ 次]
  → httpx.get(/robots.txt) + (/sitemap.xml)      [外部 HTTP × 2]
  → check_llms_txt(base_url, scope)              [外部 HTTP]
  → render_entry_page(target_url)                [Playwright Chromium 启动 + 渲染]
  → for page in fetched: parse_page() + db.add(WebsitePage)  [DB 累积添加]
  → build_scores() → audit.score/report/status  [DB 单次更新]
```

#### 副作用清单

| #  | 类型      | 具体                                                      | 可重复执行                                      | 证据       |
| :- | :------ | :------------------------------------------------------ | :----------------------------------------- | :------- |
| S1 | DB 写    | `audit.status/started_at` 置 running                     | ✅ 幂等                                       | L37-39   |
| S2 | 外部 HTTP | `crawl()` 对目标网站多页面抓取                                    | ❌ **非幂等** —— 对目标网站的重复请求                    | L43      |
| S3 | 外部 HTTP | `/robots.txt` + `/sitemap.xml`                          | ❌ 非幂等                                      | L50-51   |
| S4 | 外部 HTTP | `check_llms_txt()`                                      | ❌ 非幂等                                      | L57      |
| S5 | 外部进程    | `render_entry_page()` Playwright Chromium               | ❌ 非幂等 —— 启动成本高                             | L58      |
| S6 | DB 写    | `db.add(WebsitePage)` × N                               | ❌ **累积添加无幂等保护** —— 无 delete 先清空，无唯一约束（需核实） | L75-100  |
| S7 | DB 写    | `audit.score/score_breakdown/report/status/finished_at` | ✅ 幂等覆盖                                     | L103-126 |

#### 重试行为

| 场景                             | 行为                                                                          |
| :----------------------------- | :-------------------------------------------------------------------------- |
| `crawl()` 中途崩溃                 | Worker 重试 → **对目标网站再次发起全部 HTTP 请求**                                         |
| `db.add(WebsitePage)` × 5 后崩溃  | rollback（SessionLocal 内）→ Worker 重试 WebsitePage 从头添加                        |
| 写完 WebsitePage 但未 commit 时崩溃   | 自动 rollback → Worker 重试                                                     |
| 全部 WebsitePage 写完 + commit 后崩溃 | **rollback 无法回滚已 commit 的 WebsitePage** → Worker 重试 → **重复 WebsitePage 记录** |

#### 幂等性判定

| 维度               | 结果                                                            |
| :--------------- | :------------------------------------------------------------ |
| L2 Pipeline 内部幂等 | ❌ **无保护** —— WebsitePage 累积 add，无 delete-before-rebuild，无唯一约束 |
| L3 外部副作用幂等       | ❌ **完全非幂等** —— 对目标网站的 HTTP 请求无任何去重机制                          |
| 崩溃恢复风险           | **高** —— WebsitePage 重复 + 目标网站被重复爬虫请求，可能触发 Rate Limit / 封禁    |
| 证据等级             | FACT —— 源码可证                                                  |

#### 缺失的业务确认

* WebsitePage 是否有 `(audit_id, url)` 唯一约束？（需查 DB schema）
* 对目标网站的抓取频率闸门（Rate Limit）如何配置？
* 重复 WebsitePage 记录是否有清理机制？

***

### 2.3 Content Pipeline（`content_factory/pipeline.py`）

#### 核心执行路径

```
generate_asset_for_topic() → SessionLocal → 读取 ContentAsset + ContentTopic
  → build_generation_context()                  [DB 内部读取]
  → generate_content(topic, context_text)        [外部 LLM API]
  → evaluate_asset() → fact_check() + quality_score()  [内部分析]
  → asset.body = generated["content"]            [DB 覆盖更新]
  → _snapshot(db, asset, note) → db.add(ContentVersion)  [DB 新快照]
```

#### 副作用清单

| #  | 类型     | 具体                                                 | 可重复执行                         | 证据               |
| :- | :----- | :------------------------------------------------- | :---------------------------- | :--------------- |
| S1 | 外部 API | `generate_content()` LLM API 调用                    | ❌ **非幂等** —— 每次消耗 token/quota | L85              |
| S2 | DB 写   | `asset.body/fact_check_report/quality_scores` 覆盖更新 | ✅ 幂等覆盖                        | L97-108          |
| S3 | DB 写   | `_snapshot()` → `db.add(ContentVersion)`           | ❌ **每次生成新版本快照** —— 重复执行产生重复快照 | L23-35, L109     |
| S4 | DB 写   | `asset.generation_meta` 更新                         | ✅ 幂等覆盖                        | L66-67, L102-108 |

#### 重试行为

| 场景                                                      | 行为                                               |
| :------------------------------------------------------ | :----------------------------------------------- |
| LLM API 调用中途崩溃                                          | Worker 重试 → **再次消耗 LLM quota**                   |
| LLM 成功但 `asset.body` 赋值前崩溃                              | rollback → Worker 重试 → LLM **第三次调用**             |
| `db.commit()` 成功（含 ContentVersion snapshot）后 L218 raise | Worker 重试 → **新增 ContentVersion 快照 + 再次 LLM 调用** |

#### 幂等性判定

| 维度               | 结果                                            |
| :--------------- | :-------------------------------------------- |
| L2 Pipeline 内部幂等 | ❌ **无保护** —— ContentVersion 每次 add，重复执行产生重复快照 |
| L3 外部副作用幂等       | ❌ **完全非幂等** —— LLM quota 重复消耗                 |
| 崩溃恢复风险           | **中高** —— ContentVersion 快照膨胀 + LLM quota 重复  |
| 证据等级             | FACT —— 源码可证                                  |

#### 缺失的业务确认

* ContentVersion 是否有唯一约束？（需查 DB schema）
* 同一 asset 被触发两次（用户两次点击"生成"）的业务预期？
* LLM token quota 是否有闸门？

***

### 2.4 AI Visibility Pipeline（`ai_visibility/pipeline.py`）

#### 核心执行路径

```
run_ai_test() → SessionLocal → 读取 AITestRun + AIPlatform
  → for each QueryQuestion (active):
      → db.add(AITestResult)                    [DB 累积添加 — 每条题一条]
      → adapter.chat(ChatRequest(...))          [外部 LLM API — 每题一次]
      → analyze() → _persist_result()           [内部分析 + Citation 添加]
      → _store_raw() → file.write_text(...)     [文件落盘]
      → db.add(Citation × N)                    [DB 累积添加]
      → run.succeeded_queries / failed_queries  [DB 实时进度更新]
  → run.status/metrics/compute_run_metrics      [DB 最终更新]
```

#### 副作用清单

| #  | 类型     | 具体                                            | 可重复执行                                                 | 证据       |
| :- | :----- | :-------------------------------------------- | :---------------------------------------------------- | :------- |
| S1 | DB 写   | `db.add(AITestResult)` × 每道题                  | ❌ **累积添加无幂等保护** —— 同一 run\_id 下重复执行会产生重复 AITestResult | L153     |
| S2 | 外部 API | `adapter.chat()` × 每道题                        | ❌ **每题一次 LLM 调用** —— 重试意味着每题再消耗一次 quota               | L156-161 |
| S3 | 文件写    | `_store_raw()` JSON 文件落盘                      | ✅ 幂等覆盖 —— 同名文件覆盖写                                     | L52-57   |
| S4 | DB 写   | `db.add(Citation)` × 每题 × N urls              | ❌ **累积添加** —— 重复执行产生重复 Citation                       | L91-98   |
| S5 | DB 写   | `run.status/succeeded_queries/failed_queries` | ✅ 幂等覆盖                                                | L187-189 |

#### 重试行为

| 场景                                | 行为                                                                                   |          |
| :-------------------------------- | :----------------------------------------------------------------------------------- | :------- |
| 第 3 题 LLM 调用失败（基础设施故障）            | raise → Worker 重试 → **所有题从头执行**（AITestResult/Citation/LLM 调用 × N 重复）                 |          |
| 前 5 题成功 + commit 后第 6 题失败         | rollback → Worker 重试 → **前 5 题全部重新执行 + quota 重复消耗**                                  |          |
| ProviderError 且 `retryable=False` | Pipeline 内写 error\_summary 后 **正常 return（不 raise）** → Worker 不重试 —— **唯一有正确失败闸门的场景** | L209-214 |

#### 幂等性判定

| 维度               | 结果                                                                      |
| :--------------- | :---------------------------------------------------------------------- |
| L2 Pipeline 内部幂等 | ❌ **无保护** —— AITestResult + Citation 累积添加，无 delete-before-rebuild，无唯一约束 |
| L3 外部副作用幂等       | ❌ **完全非幂等** —— 每题 LLM 调用 quota 重复消耗                                     |
| 崩溃恢复风险           | **极高** —— 50 题的 run，如果在第 25 题失败，重试会从头再跑 50 题 LLM 调用                     |
| 唯一亮点             | Provider 不可重试错误有闸门（L209-214），不盲目让 Worker 重试                             |
| 证据等级             | FACT —— 源码可证                                                            |

#### 缺失的业务确认

* AITestResult 是否有 `(run_id, question_id)` 唯一约束？（需查 DB schema）
* Citation 是否有 `(result_id, source_url, citation_order)` 唯一约束？
* LLM token quota 闸门？
* 部分完成的 run 是否有"继续执行"或"跳过已完成题"的逻辑？

***

### 2.5 Growth Orchestrator Pipeline（`growth/orchestrator.py`）

#### 核心执行路径

```
run_agent() → SessionLocal → 读取 AgentRun
  → run.status/running/commit
  → 根据 mode (INIT/AUDIT/GROWTH/MONITOR) 构建 plan
  → for (name, tool, payload) in plan:
      → _step(run, db, name, tool, payload):
          → db.add(TaskLog event=f"step_start:{name}")   [DB 累积添加]
          → call_tool(tool, payload)                     [内部工具链 — 副作用取决于具体 tool]
          → db.add(TaskLog event=f"step_end:{name}")     [DB 累积添加]
          → run.steps.append({...})                      [DB JSON field 修改]
          → db.commit()                                  [每步独立 commit]
  → run.results/status/finished_at commit
```

#### 副作用清单

| #  | 类型    | 具体                                   | 可重复执行                                                                         | 证据                  |
| :- | :---- | :----------------------------------- | :---------------------------------------------------------------------------- | :------------------ |
| S1 | DB 写  | `db.add(TaskLog)` 每步 × 2             | ❌ **每步独立 commit + 累积添加** —— 重复执行产生重复 TaskLog                                  | L21-24, L29-34, L35 |
| S2 | DB 写  | `run.steps.append({...})` JSON field | ❌ **累积 append** —— 重复执行产生重复 step entry                                        | L26-28              |
| S3 | 工具链调用 | `call_tool(tool, payload)`           | ❌ **取决于具体 tool** —— `website_audit` 会再调外部 HTTP，`ai_test_run` 会再触发 AI Pipeline | L25                 |
| S4 | DB 写  | `run.status/results/finished_at`     | ✅ 幂等覆盖                                                                        | L87-93              |

#### 重试行为

| 场景                                          | 行为                                                                    |
| :------------------------------------------ | :-------------------------------------------------------------------- |
| 第 2 步 `call_tool()` 成功 + commit 后崩溃         | Worker 重试 → **步骤 1 + 步骤 2 重复执行**（已 commit 的 TaskLog + run.steps 不会回滚） |
| `call_tool()` 本身崩溃                          | Pipeline rollback → Worker 重试 → **步骤 1 再执行一次**                        |
| **关键**：`_step()` 内部独立 `db.commit()` 在 `L35` | 意味着**前 N 步已持久化**，后 N 步失败时 rollback 无法回滚前 N 步                          |

#### 幂等性判定

| 维度               | 结果                                                          |
| :--------------- | :---------------------------------------------------------- |
| L2 Pipeline 内部幂等 | ❌ **最差** —— 每步独立 commit + TaskLog/run.steps 累积，无任何幂等保护      |
| L3 外部副作用幂等       | ❌ **取决于下游 tool** —— `ai_test_run` → 再次触发 AI Pipeline（见 2.4） |
| 崩溃恢复风险           | **极高** —— 部分完成状态无法回滚，run.steps 和 TaskLog 无限膨胀               |
| 证据等级             | FACT —— 源码可证                                                |

#### 缺失的业务确认

* `AgentRun.status` 的"部分完成"状态处理？用户看到部分 steps 成功应该怎么做？
* 是否有机制跳过已完成 steps？
* TaskLog 膨胀清理机制？
* tool 调用本身的幂等性（如 `brand_init` / `growth_plan`）？

***

## 三、五类 Pipeline 幂等性综合矩阵

| Pipeline         | L2 内部幂等                    | L3 外部幂等              | 崩溃恢复风险                  | 证据等级 | DB 唯一约束待核实                                                               |
| :--------------- | :------------------------- | :------------------- | :---------------------- | :--- | :----------------------------------------------------------------------- |
| knowledge        | ✅ 良好（delete+rebuild）       | ❌ Embedding quota 重复 | 低 — delete+rebuild 天然兜底 | FACT | KnowledgeChunk (document\_id, chunk\_index)                              |
| audits           | ❌ WebsitePage 累积 add       | ❌ 目标网站 HTTP 重复       | **高**                   | FACT | WebsitePage (audit\_id, url)                                             |
| content\_factory | ❌ ContentVersion 每次 add    | ❌ LLM quota 重复       | 中高                      | FACT | ContentVersion (asset\_id, version)                                      |
| ai\_visibility   | ❌ Result+Citation 累积       | ❌ LLM quota × N 重复   | **极高**                  | FACT | AITestResult (run\_id, question\_id); Citation (result\_id, source\_url) |
| growth           | ❌ 每步独立 commit + TaskLog 累积 | ❌ 取决于 tool 下游        | **极高**                  | FACT | TaskLog (run\_id, event, step\_timestamp unique?)                        |

### 统一结论

> **FC-11 Pipeline 业务幂等性 = UNKNOWN**（业务模块责任，Worker 层 nonce/arq dequeue 原子性/Worker 领取 jti 均不覆盖）
>
> 5 类 Pipeline 中仅 knowledge 有 delete+rebuild 模式的内部幂等保护，但外部 Embedding API 仍会重复消耗 quota。其余 4 类 Pipeline 在 L2+L3 两个层级均**无有效幂等设计**。

***

## 四、Worker 层保护 ≠ Pipeline 幂等（关键区分）

| Worker 层机制                             | 保护目标                      | 覆盖了 Pipeline 幂等吗？                                        |
| :------------------------------------- | :------------------------ | :------------------------------------------------------- |
| `source="user"` + AuthContext brand 校验 | 防止未授权用户触发                 | ❌ 不覆盖 — 已授权用户也能重复触发                                      |
| `jti`（task claim）+ 领取状态机               | 防止同一个 job 被两个 Worker 同时执行 | ❌ 不覆盖 — Worker 崩溃后重试是**同一个 Worker 重新执行**，不是并发 Worker     |
| nonce SETNX + 重放防护                     | 防止伪造 credential 重复领取      | ❌ 不覆盖 — 合法 credential 在 Worker retry 时会被正确地再次领取（同一个 jti） |
| ARQ `dequeue_job` 原子性                  | 防止多个 Worker 取同一个 job      | ❌ 不覆盖 — Worker 崩溃后重试是 Worker 自己重新入队，dequeue 保护的是并发竞争     |
| `max_tries = 3`                        | 限制 Worker 自动重试次数          | ⚠️ **部分覆盖但有代价** —— 限制了重复次数，但每次重试 Pipeline 内部幂等性问题依然存在    |

### 崩溃重试场景详解（关键漏洞）

```
Worker 执行 Pipeline:
  1. 领取 jti（claim）✅ 原子成功 — L1 幂等保护
  2. Pipeline 内部开始执行...
     → 写 WebsitePage × 3 → commit
     → crawl() HTTP 抓取 10 页
     → 调用 Playwright 渲染
     → 写 WebsitePage × 7 → commit 前崩溃 💥
  3. Worker 捕获异常 → max_tries=3 → 自动重试
  4. 重试：重新领取同一个 jti（claim 已完成？—— 这取决于设计中的领取状态机）
  5. Pipeline 从头执行 → 重复步骤 2

L1（Worker 领取幂等）保护了"只有一个 Worker 领取"
但 L2（Pipeline 内部）和 L3（外部副作用）完全没有保护
```

***

## 五、对 System Identity 设计的影响

如果未来引入 System Identity（FC-13 业务确认），System Identity Worker 执行时的幂等性问题比 user 身份更严重，因为：

1. **system 身份可能是定时/批量触发** —— 一次 cron 扫描触发 100 个任务，其中部分失败重试 = 更多重复
2. **system 身份没有 user 交互层** —— 用户看不到"我点了两次"的情况，但 cron 可能因为心跳抖动而重复 enqueue
3. **system 身份可能有更高的并发** —— 多个 Worker 同时执行 system 任务

**因此，System Identity 的实施必须与 Pipeline 幂等性改造（L2+L3）绑定**。不能先上 System Identity、后补幂等。

***

## 六、业务确认清单

| 确认编号      | 内容                                              | 责任人    | 状态      |
| :-------- | :---------------------------------------------- | :----- | :------ |
| P-IDEM-01 | knowledge Embedding quota 闸门配置                  | 业务+运维  | UNKNOWN |
| P-IDEM-02 | audits WebsitePage (audit\_id, url) 唯一约束 + 清理机制 | 业务+DBA | UNKNOWN |
| P-IDEM-03 | audits 目标网站抓取频率闸门                               | 安全+运维  | UNKNOWN |
| P-IDEM-04 | content\_factory ContentVersion 膨胀闸门            | 业务+运维  | UNKNOWN |
| P-IDEM-05 | ai\_visibility AITestResult/Citation 唯一约束       | 业务+DBA | UNKNOWN |
| P-IDEM-06 | ai\_visibility 部分完成 run 的恢复机制                   | 业务+产品  | UNKNOWN |
| P-IDEM-07 | growth TaskLog 膨胀清理 + steps 幂等跳过                | 业务+运维  | UNKNOWN |
| P-IDEM-08 | growth tool 调用幂等性（brand\_init/growth\_plan 等）   | 技术负责人  | UNKNOWN |

***

## 七、当前状态锁定

| 事项                       | 状态                            |
| :----------------------- | :---------------------------- |
| FC-11 Pipeline 业务幂等      | **UNKNOWN**                   |
| 5 类 Pipeline L2+L3 幂等设计  | **knowledge 部分 ✅ / 其余 4 类 ❌** |
| Worker 层保护覆盖 Pipeline 幂等 | **否 — 严格不覆盖**                 |
| System Identity 实施前提     | **必须先做 Pipeline 幂等改造**        |

***

**本文件为 Pipeline 业务幂等性的唯一可信来源。**
