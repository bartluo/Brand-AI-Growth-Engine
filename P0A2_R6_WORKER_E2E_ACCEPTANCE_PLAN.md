# P0A2_R6_WORKER_E2E_ACCEPTANCE_PLAN.md (R6-07)

**阶段**：P0-A.2-R6 Pre-Implementation Governance
**日期**：2026-12-05
**性质**：六项 Worker 端到端验证计划（TH-04/06/07/08/10/15）
**约束**：本阶段**不执行**任何真实 Worker E2E 测试（System Identity 未建立 + PG 密码未知 + P0-A.3 未授权）。仅输出未来验证计划。六项威胁全部保持 **NOT_VERIFIED**。

---

## 一、六项 NOT_VERIFIED 威胁总览

| # | 威胁 | 源码防护存在 | 风险等级 | NOT_VERIFIED 原因 |
|---|---|---|---|---|
| TH-04 | 伪造 brand_id 执行其他品牌任务 | ✅ queue.py L277 entity.brand_id != expected → fail | Low | PG 密码未知 + Worker 未真实启动 |
| TH-06 | 入队后实体归属变化 | ✅ Worker 重 SessionLocal + 重新读取 + L277 比较 | Low | 同上 |
| TH-07 | 用户权限撤销后 Worker 继续执行（user 源） | ✅ L286-295 ResolvedUser.load() + can_access_brand() | Low | 同上 |
| TH-08 | 用户被禁用（status != "active"）后 Worker 继续执行 | ✅ resolver.py L62-65 → accessible_brand_ids 空集 | Low | 同上 |
| TH-10 | 历史 Redis 旧格式（str）任务绕过新授权 | ✅ queue.py L234 isinstance(str) → PermissionError | Low | Worker 未真实启动 + Redis 状态未知 |
| TH-15 | 多个系统任务并发执行时授权范围混淆 | ✅ 每 Worker 独立 SessionLocal + 独立 entity.brand_id 校验 | Low | Worker 未真实启动 |

### 共同 NOT_VERIFIED 根本原因

```
当前无法真实 Worker E2E 的三大约束（全部来自 Phase 3D.3B.11 外部依赖）:

1. PostgreSQL 连接不可用（密码未知 + EV-EXT-03 注入方式 UNKNOWN）
2. Redis 真实状态不可用（不知道有没有旧格式任务 + EV-EXT-04 KMS 未就绪）
3. arq Worker 未在生产环境真实启动（无部署）
```

---

## 二、未来验证计划（六项逐项）

### TH-04：伪造 brand_id 执行其他品牌任务

| 列 | 值 |
|---|---|
| **测试前置条件** | 1. PostgreSQL dev/staging 连接可用<br>2. 存在至少两个 brand（BRAND_A + BRAND_B）<br>3. 存在一个 KnowledgeDocument 归属 BRAND_B<br>4. 有一个仅有权 BRAND_A 的测试用户<br>5. Redis + arq Worker 在 dev/staging 启动 |
| **测试环境** | dev 或 staging（独立 DB，隔离于生产） |
| **真实执行链路** | 1. 登录 BRAND_A 用户获取 AuthContext<br>2. 调用 `enqueue_document_processing(doc_B_id, brand_id=BRAND_A_id, ctx)` —— **故意传错 brand_id**<br>3. Worker 执行 → 重新读取 doc_B.brand_id = BRAND_B → 比较 BRAND_B != BRAND_A → PermissionError |
| **数据隔离** | 测试 brand + 测试文档专门创建，测试后删除。Worker 日志保留 |
| **预期结果** | Worker 返回 `{"status": "rejected", "reason": "..."}`，任务不执行 Pipeline |
| **失败标准** | Worker 执行了 Pipeline → 文档状态变 processing/ready → 未返回 rejected |
| **证据要求** | 1. arq Worker 日志（含 reject reason）<br>2. 目标实体 status 未变化（SQL 快照前/后对比）<br>3. enqueue 调用方收到 rejected 响应（如有接口）<br>4. Pipeline 无任何外部副作用（Embedding 调用次数 = 0） |

### TH-06：入队后实体归属变化

| 列 | 值 |
|---|---|
| **测试前置条件** | 1. PostgreSQL dev/staging 连接可用<br>2. 一个 BRAND_B 的 KnowledgeDocument<br>3. 有 BRAND_B 权限的用户 AuthContext<br>4. Redis + arq Worker 启动 |
| **测试环境** | dev/staging |
| **真实执行链路** | 1. 正常 enqueue 一个 BRAND_B 文档处理任务<br>2. **快速**（在 Worker dequeue 之前）用 DB client 直接 `UPDATE documents SET brand_id = BRAND_NEW WHERE id = doc_id` 改归属<br>3. Worker dequeue → SessionLocal → 读 doc.brand_id = BRAND_NEW != expected BRAND_B → PermissionError |
| **数据隔离** | 测试文档 + 测试新 brand，测试后清理 |
| **预期结果** | Worker rejected，Pipeline 不执行 |
| **失败标准** | Pipeline 执行 + 文档被处理 |
| **证据要求** | 1. Worker 日志<br>2. 实体 status 未变<br>3. DB 归属变更前后快照 + 时间戳对齐（证明是 Worker dequeue 之前变更的） |

### TH-07：用户权限撤销后 Worker 继续执行（user 源）

| 列 | 值 |
|---|---|
| **测试前置条件** | 1. PostgreSQL dev/staging 连接可用<br>2. 用户 USER_X 有 BRAND_B 权限<br>3. Redis + arq Worker 启动<br>4. 知道用户权限撤销的方法（RBAC 表 UPDATE 或 API） |
| **测试环境** | dev/staging |
| **真实执行链路** | 1. USER_X enqueue 一个 BRAND_B 任务<br>2. **快速**（Worker dequeue 前）用 DB client 直接撤销 USER_X 的 BRAND_B 权限（`DELETE FROM user_brands WHERE user_id = USER_X AND brand_id = BRAND_B`）<br>3. Worker dequeue → ResolvedUser(USER_X).load() → can_access_brand(BRAND_B) → False → PermissionError |
| **数据隔离** | 测试用户 + 测试 brand 专门创建，测试后恢复权限 |
| **预期结果** | Worker rejected |
| **失败标准** | Pipeline 执行 + 用户已无权但任务完成 |
| **证据要求** | 1. Worker 日志<br>2. ResolvedUser.load() 的 DB 查询快照<br>3. DB 权限变更时间戳对齐 |

### TH-08：用户被禁用后 Worker 继续执行

| 列 | 值 |
|---|---|
| **测试前置条件** | 1. PostgreSQL dev/staging 连接可用<br>2. USER_X status = "active"，有 BRAND_B 权限<br>3. Redis + arq Worker 启动<br>4. 知道禁用用户的方法 |
| **测试环境** | dev/staging |
| **真实执行链路** | 1. USER_X enqueue 一个 BRAND_B 任务<br>2. **快速**（Worker dequeue 前）`UPDATE users SET status = 'disabled' WHERE id = USER_X`<br>3. Worker dequeue → ResolvedUser(USER_X).load() → resolver.py L63 status != "active" → accessible_brand_ids 空集 → can_access_brand = False → PermissionError |
| **数据隔离** | 测试用户 + 测试 brand，测试后恢复 status |
| **预期结果** | Worker rejected |
| **失败标准** | Pipeline 执行 |
| **证据要求** | 1. Worker 日志<br>2. users 表 status 变更时间戳对齐<br>3. accessible_brand_ids 查询结果快照 |

### TH-10：历史 Redis 旧格式（str）任务绕过新授权

| 列 | 值 |
|---|---|
| **测试前置条件** | 1. PostgreSQL dev/staging 连接可用<br>2. Redis 连接可用<br>3. arq Worker 启动<br>4. 有能力手动向 Redis list 中 push 一条旧格式 str 任务（或 arq CLI 注入） |
| **测试环境** | dev/staging |
| **真实执行链路** | 1. 用 `redis-cli LPUSH arq:queue:default '["process_document", "doc-123", null, 1]'` 注入一个**旧格式 str** 任务到 Redis<br>2. Worker dequeue → `_validate_job_params` → `isinstance(str) == True` → PermissionError → fail-closed<br>3. 任务状态标记为 rejected，不重试（因为 PermissionError 不应被 Worker max_tries 捕获重试 — 需确认） |
| **数据隔离** | Redis 旧格式任务清理，Worker 日志保留 |
| **预期结果** | Worker 拒绝执行 + 返回 `{"status": "rejected", "reason": "auth_validation_failed"}` |
| **失败标准** | Pipeline 执行 + doc-123 被处理 |
| **证据要求** | 1. Worker 日志（含 L234 reject）<br>2. Redis 中该任务被 Worker 清理（dequeue 确认）<br>3. 旧格式任务不进入 max_tries 重试循环（如果 arq 会重试 PermissionError 则需额外闸门） |

### TH-15：多个系统任务并发执行时授权范围混淆

| 列 | 值 |
|---|---|
| **测试前置条件** | 1. PostgreSQL dev/staging 连接可用<br>2. 至少两个 brand（BRAND_A / BRAND_B）<br>3. 至少两个 entity（doc_A 归属 BRAND_A / doc_B 归属 BRAND_B）<br>4. Redis + **多个 Worker 进程**（至少 2 个）启动 |
| **测试环境** | dev/staging — 多 Worker 并发（`arq worker --concurrent 2` 或两个独立进程） |
| **真实执行链路** | 1. 同时 enqueue doc_A（source="user" + BRAND_A ctx）和 doc_B（source="user" + BRAND_B ctx）<br>2. 两个 Worker 进程**同时** dequeue 两个任务<br>3. Worker A 执行 doc_A：SessionLocal 独立 → doc_A.brand_id == BRAND_A（Worker A expected）→ OK<br>4. Worker B 执行 doc_B：SessionLocal 独立 → doc_B.brand_id == BRAND_B（Worker B expected）→ OK<br>5. **并发执行期间** Worker A 不会读到 doc_B 的 brand_id，Worker B 不会读到 doc_A 的 brand_id（SessionLocal 各自独立）<br>6. 扩展：混合 system/user 源 — 验证 Worker session 不混淆 AuthContext |
| **数据隔离** | 测试实体 + 测试 brand，测试后清理 |
| **预期结果** | 两个 Pipeline 都正确执行各自的任务，互不干扰，各自 Pipeline 只处理自己 brand 的实体 |
| **失败标准** | Worker A 的 Pipeline 处理了 doc_B（跨 brand 混淆） / Worker B 引用了 doc_A 的 AuthContext |
| **证据要求** | 1. 两个 Worker 的独立日志（各自 entity_id + brand_id 可追踪）<br>2. Pipeline 执行结果各自独立<br>3. 可通过 Worker PID + 时间戳对齐并发执行顺序 |

---

## 三、当前无法执行的硬约束

| # | 约束 | 关闭条件 | Phase |
|---|---|---|---|
| C-1 | PostgreSQL dev/staging 密码不可用 | DBA 提供 + 连接串在 dev 环境验证 | Phase 3D.3C（DB 建号授权后） |
| C-2 | Redis 真实状态未知 | 连接 dev/staging Redis 并 LPOP 扫描（只读） | Phase 3D.3C |
| C-3 | arq Worker 未真实部署 | dev/staging 环境启动 arq worker 进程 | P0-A.3 Worker 实现阶段 |
| C-4 | 用户禁用/权限撤销的 DB schema 确认 | PostgreSQL dev 库连接后读 users/user_brands 表结构 | Phase 3D.3C |
| C-5 | 旧格式 Redis 任务存在性 | 只读扫描 dev/staging Redis 队列 | Phase 3D.3C |

**C-1/C-2/C-3 是六项 E2E 的共同硬约束**，在 Phase 3D.3C DB 建号授权后才能部分解除。C-1 解除 + C-3 部分解除（dev Worker 启动）后，可先执行 TH-04/06/07/08/10 五项（需要真实 DB + Worker 启动）。TH-15 需要 C-1 + C-3 完全解除（多 Worker 并发）。

---

## 四、通过标准

| 条件 | 值 |
|---|---|
| **所有 6 项在 dev/staging 环境真实执行** | ✅ |
| **每项都通过预期结果** | ✅ |
| **失败标准全部未触发** | ✅ |
| **每项都有完整证据包**（Worker 日志 + DB 快照 + 时间戳对齐） | ✅ |
| **Phase 3D.3C 六项前置关闭** | ✅ |
| **P0-A.3 授权**（Worker 实施阶段） | ✅ |

### 当前状态

| 事项 | 状态 |
|---|---|
| 6 项 Threat Model 风险等级 | **全部 Low（源码防护存在）** |
| 源码路径 | **全部清晰可证** |
| Worker E2E 执行 | **NOT_VERIFIED（本阶段明确不执行）** |
| 未来验证计划 | ✅ **本文件已制定** |
| 硬约束关闭 | ❌ Phase 3D.3C + P0-A.3 未完成 |
| **不得自行执行** | ✅ 严格遵守 — 等待 Phase 3D.3C DB 建号授权 + P0-A.3 实施授权 |

---

## 五、风险接受声明（当前）

> 六项 Low 风险当前仅靠**源码级防护**。源码路径清晰、fail-closed 逻辑明确，但因无真实 Worker 执行证据，必须标记 NOT_VERIFIED。这不代表源码有缺陷，而是验证未执行。Phase 3D.3C DB 建号 + P0-A.3 Worker 实施后必须先完成这六项 E2E，再考虑后续阶段。

---

**本文件为 Worker E2E 验证计划的唯一可信来源。六项 Threat 保持 NOT_VERIFIED 直至真实执行。**
