# P0A2_R7_DOCUMENT_CHANGELOG.md

**阶段**：P0-A.2-R7 Cross-Document Consistency Reconciliation
**日期**：2026-12-06
**原则**：最小范围定点修订，保留原始调查事实，保留 R5 历史，对无法解决的冲突建立 OPEN ISSUE

---

## 一、已识别的跨文件矛盾汇总（7 项）

| # | 矛盾 | 涉及文件 | 严重程度 |
|---|---|---|---|
| CON-01 | Gate 数量 vs 文字：FINAL_REPORT L253-259 列 7 个 Gate，L261 写 "全部 6 个 Gate" | FINAL_REPORT | HIGH |
| CON-02 | EV-EXT-07 vector trusted 被归类为与 EV-EXT-01~06 同级硬阻塞，但 Phase 3D.3B.11 证据显示它是条件阻塞 | FINAL_REPORT + OAR_4_5_6_EXTERNAL_EVIDENCE_REPORT | MEDIUM |
| CON-03 | P0-A.3 授权条件被笼统归类为 "FC-14/15/13 全部满足"，应拆分为 7 个独立门禁层 | FINAL_REPORT | HIGH |
| CON-04 | Pipeline 幂等性使用 "无条件重复"、"天然幂等" 等绝对表述 | FINAL_REPORT + PIPELINE_IDEMPOTENCY_AUDIT | MEDIUM |
| CON-05 | R6-06 安全复核存在 6 处问题表述（死代码、nonce/jti、CHECK 约束、撤销、timeout、Outbox 方向、敏感日志范围） | DESIGN_SECURITY_REVIEW | HIGH |
| CON-06 | R6-07 Worker E2E 测试方案 5 处可测性缺陷（TH-04 enqueue vs Worker 边界、TH-06/07/08 竞态、TH-10 手工 payload、TH-15 测试与实际 concern 不匹配） | WORKER_E2E_ACCEPTANCE_PLAN | MEDIUM |
| CON-07 | 业务/幂等/审批/实施依赖关系未显式建模 | 跨所有文件 | LOW（信息缺失，非矛盾） |

---

## 二、定点修订清单

### 修订 1：FINAL_REPORT Gate 计数（CON-01）

| 原文 | 问题 | 修订内容 | 证据 | 原因 |
|---|---|---|---|---|
| L261: "**全部 6 个 Gate 关闭后** → 项目负责人可书面授权启动 P0-A.3" | L253-259 已列出 Gate-0 至 Gate-6 共 **7 个**，文字写成 6 个 | 改为 "**全部 7 个 Gate 关闭后**" | FINAL_REPORT L253-261 对比 | Gate-0 = 文档人工验收，是第一步，不能省略 |

### 修订 2：FINAL_REPORT EV-EXT-07 阻塞等级（CON-02）

| 原文 | 问题 | 修订内容 | 证据 | 原因 |
|---|---|---|---|---|
| L254: "Phase 3D.3B.11 **七项外部依赖全部关闭**（EV-EXT-01~07）" | EV-EXT-01~06 需外部负责人书面提交；EV-EXT-07 需 DBO 在线核验（Phase 3D.3B.11 L213 禁止本阶段连库）— 两者性质不同 | 拆为：<br>- **HARD_BLOCKER**：EV-EXT-01/02/03/04/05/06（6 项，需外部书面）<br>- **CONDITIONAL_BLOCKER**：EV-EXT-07（在线核验，若 OAR-6 批准 bootstrap superuser 迁移则 vector trusted 无关） | OAR_4_5_6_EXTERNAL_EVIDENCE_REPORT L203-214, L250 | vector 官方非 trusted，但 E2E 已证明 bootstrap superuser 可预建 |

### 修订 3：FINAL_REPORT P0-A.3 授权条件拆分（CON-03）

| 原文 | 问题 | 修订内容 | 证据 | 原因 |
|---|---|---|---|---|
| L149: "项目负责人书面批准 + **FC-14/15/13 全部满足后**" | 笼统合并为一个门 | 新增 P0-A.3 七层授权矩阵（A-G），每层级独立授权：<br>A. 总体启动 Gate<br>B. 密钥签发授权<br>C. DB Migration 授权<br>D. Worker credential 验证<br>E. Pipeline 幂等改造<br>F. Worker E2E 验收<br>G. 生产部署 | R7 任务书第五节 | 不同资源需要不同审批路径 |

### 修订 4：PIPELINE_IDEMPOTENCY_AUDIT 绝对表述修正（CON-04）

| 原文 | 问题 | 修订内容 | 证据 | 原因 |
|---|---|---|---|---|
| FINAL_REPORT L64: "4 类 Pipeline 的外部副作用会**无条件重复**" | "无条件" 暗示每次重试必然触发外部 API，但 Pipeline 内部 ProviderError(retryable=False) 有闸门 | 改为："4 类 Pipeline 在 Worker max_tries=3 自动重试时，若无 ProviderError 闸门，**高概率**重复外部副作用。ProviderError(retryable=False) 路径不触发重试，但仅在外部 Provider 返回明确错误码时生效" | queue.py L493 + pipeline.py L209-214 | 需要区分：可重试 vs 不可重试错误、幂等键存在 vs 不存在 |
| DESIGN_GAP_CLOSURE_MATRIX DG-01: knowledge "外部 Embedding API 调用失败恢复闸门" | knowledge L2 有 delete+rebuild，但 L3 外部 API 调用是否有闸门未细化 | 增加：knowledge L2 delete+rebuild 保证 DB 层最终一致性，但 L3 Embedding API 每次重试均消耗 quota；ProviderError(retryable=False) 在 adapter 层是否存在需核实 | 源码 adapter.embed_texts 调用点 | 不能把 L2 幂等扩展到 L3 |

### 修订 5：DESIGN_SECURITY_REVIEW 六处问题表述修正（CON-05）

| 原文 | 问题 | 修订内容 | 证据 | 原因 |
|---|---|---|---|---|
| L47: "Worker 层 queue.py:L296 的 elif source == "system": pass 分支**是死代码**" | "死代码" = 逻辑上不可达。但该分支在源码中存在，任何代码可调用 `enqueue_* source="system"` 到达 | 改为 "**当前已知生产调用点未到达的分支**"。已知生产代码搜索 `backend/app/**/*.py`（排除 tests）0 处命中；但仓库外动态调用或未来代码新增仍可到达 | Grep 搜索结果（0 处） | 精确用词不夸大 |
| L109: "nonce key = nonce:{identity_id}:{jti}，与 arq_job_id 完全脱钩" | 此为未经论证的最终方案表述。实际需要定义：nonce 防重放 vs jti 幂等锚点各自独立职责 | 改为 "nonce 防重放机制与 jti logical task 幂等锚点为**两个独立概念**。具体 key 方案 **OPEN ISSUE**：<br>(a) nonce:{identity_id}:{jti} —— 同一 nonce 不能跨 jti 复用<br>(b) nonce:{identity_id} + jti 单独处理 —— 不同 jti 可共享 nonce<br>方案选择影响 Redis 存储大小和清理策略" | 设计文档未最终锁定 | 不替代技术方案决策 |
| L130: "状态机 transition 必须在 DB 层约束（CHECK 或 trigger），不能只在应用层" | PostgreSQL CHECK 约束只能验证当前 state 的合法性（如 state IN ('pending','claimed',...)），**不能**验证 old_state→new_state 迁移合法性 | 改为 "状态机 transition 约束 **OPEN ISSUE**：<br>(a) 应用层 controlled UPDATE：`UPDATE ... SET status='running' WHERE status='claimed'` —— 条件不满足时 rowcount=0 → 拒绝<br>(b) DB BEFORE UPDATE trigger：校验 NEW.status 是否在 OLD.status 的合法后继列表<br>(c) DB CHECK 约束：仅能验证最终 state 合法性，**不能**验证迁移合法性<br>推荐 (a)+(c) 组合，(b) 待 DBA 评估维护成本" | PG 16 CREATE TRIGGER 文档 + CHECK 约束语义 | 不提前决定未经审批的 DBA 实施方案 |
| L136 + L139: "撤销（revoked）永久终止" + "revoke → 立即停止签发 + Redis nonce 清理" | Redis nonce 清理不是撤销生效的权威依据。撤销权威依据是 **DB 身份状态检查** | 改为："撤销权威依据 = DB 侧 system_identities.status='revoked'。Worker 每次处理任务前必须检查 DB 状态 → 已撤销则 reject。Redis nonce 清理是**补偿机制**，防止 Redis crash 后旧 nonce 重放。两者职责独立：DB 管权威身份有效性，Redis 管短期重放防护" | 状态机设计 + nonce SETNX 设计 | 明确权威层 vs 补偿层 |
| L159: "超时后 Pipeline catch TimeoutError → 状态改 failed → Worker max_tries=3 限制重试次数" | arq 0.26.1 job_timeout 实际语义 UNKNOWN：是否发 SIGTERM？asyncio.CancelledError？Pipeline 能否 catch？ | 改为 "长任务取消 **OPEN ISSUE**：<br>(a) arq 0.26.1 job_timeout 实际信号 = UNKNOWN（需 arq 源码核对）<br>(b) Pipeline 内部 SessionLocal commit 边界 = 当前 Pipeline 各自独立，部分 Pipeline 每步 commit（growth）<br>(c) Pipeline 能否在超时信号后正确 transition status → UNKNOWN<br>保持 UNKNOWN 直至 Worker 实施阶段真实验证" | arq 0.26.1 未实测 | 不基于假设推进 |
| L165: "Redis → DB Outbox 模式" | Transactional Outbox 标准模式是 **DB → 消息系统**，不是 Redis → DB。本项目需要的是 DB 写 credential + 补偿扫描 Redis nonce | 改为 "Outbox **OPEN ISSUE**：当前所称 Redis → DB Outbox 方向有误。标准 Transactional Outbox = DB → 消息。本项目两种可能：<br>(a) **DB 权威 + Redis 缓存**：Worker claim 时在 DB 事务内写 nonce 记录，然后 SETNX Redis；Redis 丢失时扫 DB 重写 Redis<br>(b) **双写**：每次 claim 同时写 DB 和 Redis；Redis 失败时记录补偿日志<br>方案 (a) 更符合标准模式，但需 nonce_history 表 | 标准 Outbox 论文 | 不将方向错误的方案定为已解决 |
| L186: "敏感信息均不落日志" | 基于 queue.py 有限日志检查，不等于整个系统永远不会记录敏感信息 | 改为 "queue.py **当前审计范围内**（L331/367/403/439/475）的日志均不含敏感信息。**不证明其他模块（routers/auth/db 层）永远不会记录敏感信息**。System Identity 实施后 credential、签名、密钥、nonce 继续禁止落入普通日志 —— 需全仓审计验证" | 局部检查不等于全局保证 | 精确限定证据范围 |

### 修订 6：WORKER_E2E_ACCEPTANCE_PLAN 五处测试方案缺陷修正（CON-06）

| 原文 | 问题 | 修订内容 | 证据 | 原因 |
|---|---|---|---|---|
| TH-04 L41: "Worker 执行 → 重新读取 doc_B.brand_id = BRAND_B → 比较 BRAND_B != BRAND_A → PermissionError" | 这是 **Worker 层**检查。但 enqueue 层已经做 `_verify_brand_access()`（L124）。需要明确：TH-04 测试的是 **Worker 层**授权绕过，必须先绕过 enqueue 层或在 **Worker 授权失败场景**测试 | 新增说明："TH-04 测试的是 **Worker 独立授权**而非 enqueue 授权。测试路径：<br>1. 创建一个 AuthContext，其 **brand_scope 显式包含 BRAND_B**（绕过 enqueue 的 brand access 检查）<br>2. 故意将 `entity.brand_id` 在 DB 中改为 BRAND_B<br>3. Worker 执行时 entity.brand_id != cred.brand_scope → PermissionError<br>4. 预期：Worker 拒绝 Pipeline 执行" | queue.py L124 vs L277 两层分离 | 不能将 enqueue 拒绝冒充 Worker E2E 通过 |
| TH-06 L53: "**快速**（在 Worker dequeue 之前）用 DB client 直接修改" | 依赖时间竞争，不可靠。快速修改 ≠ 必然在 dequeue 之前 | 改为 "**可控屏障测试**：<br>1. 启动 Worker 但先暂停 Redis dequeue（`arq worker` 的 `--dequeue` 开关或 Worker 内部 sleep）<br>2. 正常 enqueue 任务到 Redis<br>3. 在 DB 中**事务性**修改 entity.brand_id（使用单独事务 COMMIT）<br>4. **确认 DB 修改已持久化**（SELECT 快照）<br>5. 恢复 Worker dequeue<br>6. Worker 读取修改后的 entity → 与 credential 声明的 brand_id 不符 → PermissionError<br>7. 预期：Worker rejected，Pipeline 未执行" | 测试屏障设计模式 | 不依赖竞态 |
| TH-10 L89: `redis-cli LPUSH arq:queue:default '["process_document", "doc-123", null, 1]'` | arq 0.26.1 的 Redis 任务序列化格式未知。手工构造 payload 可能与 arq 内部结构不匹配 | 改为 "arq 0.26.1 任务注入 **OPEN ISSUE**：<br>1. **先通过 arq CLI 或 Python API 正常 enqueue 一个任务**，然后 LPOP 查看真实 Redis 结构<br>2. 或使用 arq 的测试模式（`arq.testing.pytest_plugin`）直接注入任意格式任务<br>3. 确认 `isinstance(str) → PermissionError` 被触发后，验证 PermissionError 是否进入 arq 的 max_tries 重试循环<br>4. 若 arq 将 PermissionError 视为可重试异常 → 需确认 retry 次数上限后 Worker 如何处理" | arq 0.26.1 文档 + 源码 | 不未经验证手工构造 |
| TH-15 L101: "同时 enqueue doc_A（source="user"）和 doc_B（source="user"）" | 测试的是 **user/user** 并发 session 隔离。但 TH-15 关注的是 **system identity scope 混淆**，当前没有 system identity 可测 | 明确："TH-15 分两阶段：<br>**阶段 1（当前可测）**：user/user 并发 SessionLocal 隔离 — 验证当前 worker 架构下多 User 任务不共享 AuthContext<br>**阶段 2（System Identity 后）**：system/system 身份隔离 + mixed system/user 隔离 — 需等 DG-08（身份范围确定）+ DG-09（密钥批准）+ DG-10（DB 迁移）全部关闭后<br>阶段 1 可在 Phase 3D.3C + dev Worker 启动后执行。阶段 2 仍为 NOT_VERIFIED" | System Identity 不存在 = 无法测试 system/system | 精确界定测试阶段 |

### 修订 7：新增 FINAL_REPORT Gate 定义细化（CON-03）

新增 5.1~5.7 各 Gate 精确定义章节，每个 Gate 明确：硬阻塞条件、责任人、证据形式、是否允许部分关闭、关闭后允许进入的阶段、不允许自动获得的权限。

### 修订 8：新增 BIZ/SEC/DB 决策依赖关系矩阵（CON-07）

---

## 三、OPEN ISSUE 清单（本轮无法自行决策）

| # | 问题 | 涉及修订 | 必须决策 | 决策类型 | 责任人 |
|---|---|---|---|---|---|
| ISSUE-01 | nonce 防重放 key 具体格式：nonce:{identity_id}:{jti} vs nonce:{identity_id} 独立处理 | 修订 5-R7-05 | 是 | 技术设计 | 架构负责人 |
| ISSUE-02 | 状态机 transition DB 约束方式：controlled UPDATE vs BEFORE UPDATE trigger vs CHECK 组合 | 修订 5-R7-05 | 是 | 技术设计 + DBA | 架构 + DBA |
| ISSUE-03 | arq 0.26.1 job_timeout 实际信号语义（SIGTERM / asyncio.CancelledError / 进程杀） | 修订 5-R7-05 | 是 | 技术验证 | 技术负责人 |
| ISSUE-04 | arq 0.26.1 真实 Redis 任务序列化结构 | 修订 6-R7-06 | 是 | 技术验证 | 技术负责人 |
| ISSUE-05 | Outbox 数据流方向：DB→Redis vs Redis→DB（确认标准模式应用） | 修订 5-R7-05 | 是 | 技术设计 | 架构负责人 |
| ISSUE-06 | Worker E2E 是否允许 enqueue 层作为第一道拒绝屏障（当前 TH-04 设计已包含） | 修订 6-R7-06 | 是 | 安全验证 | Security Officer |

以上 OPEN ISSUE 不阻塞文档治理阶段验收（R7），但阻塞 P0-A.3 实施阶段。

---

## 四、修订边界声明

| 边界 | 遵守 |
|---|---|
| R5 Final Design Review 原始历史 | ✅ 不覆盖、不修改 |
| 原始调查事实（源码搜索结果、Pipeline 源码审计结果） | ✅ 不改变 |
| UNKNOWN 状态 | ✅ 不覆盖为 CLOSED |
| 未审批方案 → 已批准 | ✅ 不发生 |
| 生产代码 | ✅ 不触碰 |
| 测试代码 | ✅ 不触碰 |
| DB model / migration | ✅ 不触碰 |
| 配置 / Secret | ✅ 不触碰 |
| Git HEAD | ✅ 保持 45b773ba |
| 历史 modified/untracked 文件 | ✅ 保护 |

---

**本文件为 R7 阶段文档修订的唯一可信来源。任何修订必须在此记录。**
