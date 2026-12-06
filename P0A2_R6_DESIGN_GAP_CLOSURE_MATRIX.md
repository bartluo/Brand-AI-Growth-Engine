# P0A2_R6_DESIGN_GAP_CLOSURE_MATRIX.md

**阶段**：P0-A.2-R6 Pre-Implementation Governance
**日期**：2026-12-05
**性质**：15 项 DESIGN_GAP 完整闭环矩阵（支撑 FC-6/7/9/11/12/19/20/21 + DG-01~15）
**状态分类**：
- OPEN — 未开始设计
- DESIGN_REQUIRED — 需要补充技术设计细节
- BUSINESS_CONFIRMATION_REQUIRED — 需要业务方决策
- SECURITY_APPROVAL_REQUIRED — 需要安全审批
- DB_AUTHORIZATION_REQUIRED — 需要 DBA 授权
- READY_FOR_IMPLEMENTATION_REVIEW — 设计完成，待下一轮设计评审
- NOT_APPLICABLE — 已确认不需要（必须附依据）

---

## 一、矩阵总览

| # | 缺口 | 对应 FC | 状态 | 优先级 | 阻塞 |
|---|---|---|---|---|---|
| DG-01 | Pipeline 业务幂等性 | FC-11 | **BUSINESS_CONFIRMATION_REQUIRED** | P0 | ✅ 阻塞 System Identity 实施 |
| DG-02 | 原子领取事务隔离级别/锁粒度/索引 | FC-12 | **DESIGN_REQUIRED** | P0 | ✅ 阻塞实施 |
| DG-03 | Redis → DB Outbox 跨系统一致性 | FC-21 | **DESIGN_REQUIRED** | P1 | ⚠️ 不阻塞但影响长期一致性 |
| DG-04 | Redis 丢失 nonce 后的 DB 恢复 | FC-6 | **DESIGN_REQUIRED** | P1 | ⚠️ 不阻塞但影响重放防护完整性 |
| DG-05 | 审计写入失败策略 | — | ✅ **READY_FOR_IMPLEMENTATION_REVIEW**（R6 三级策略已补） | — | — |
| DG-06 | 任务状态不一致 DB 修复 / 对账 | FC-21 | **DESIGN_REQUIRED** | P1 | ⚠️ 不阻塞 |
| DG-07 | fencing token 下游 Pipeline 接口变更 | FC-19 | **DESIGN_REQUIRED + BUSINESS_CONFIRMATION** | P0 | ✅ 阻塞实施 |
| DG-08 | 5 类任务 System Identity 业务需求 | FC-13 | **BUSINESS_CONFIRMATION_REQUIRED** | P0 | ✅ 阻塞 System Identity 范围定义 |
| DG-09 | 密钥架构 B 或 C 选型 | FC-14 | **SECURITY_APPROVAL_REQUIRED** | P0 | ✅ 阻塞凭证签发 |
| DG-10 | DB 迁移授权 | FC-15 | **DB_AUTHORIZATION_REQUIRED** | P0 | ✅ 阻塞 4 张表创建 |
| DG-11 | arq 0.26.1 重试时 arq_job_id 稳定性 | — | **DESIGN_REQUIRED（技术验证）** | P2 | ❌ 不阻塞设计（已知不可靠，设计已排除） |
| DG-12 | canonical_fields 严格一致性 + 未知字段拒绝 | FC-2 | ✅ **READY_FOR_IMPLEMENTATION_REVIEW**（RFC 8785 已锁定） | — | — |
| DG-13 | ScopeGrant 结构化模型（mode/values/approval_id） | FC-3 | ✅ **READY_FOR_IMPLEMENTATION_REVIEW** | — | — |
| DG-14 | fencing_version 单调递增 + 下游 DB 条件写入 | FC-7/18 | ✅ **READY_FOR_IMPLEMENTATION_REVIEW**（UUID 已否决，改为整数） | — | — |
| DG-15 | 密钥注册 + 公钥版本 + 审批生命周期 | FC-20 | **DESIGN_REQUIRED**（依赖 FC-14 密钥架构批准） | P1 | ⚠️ 依赖 FC-14 |

---

## 二、逐项展开（13 列完整矩阵）

### DG-01 — Pipeline 业务幂等性

| 列 | 值 |
|---|---|
| 编号 | DG-01 |
| 问题描述 | 5 类 Pipeline 的 L2（内部调用幂等）和 L3（外部副作用幂等）均未有效设计。Worker 层 nonce/arq dequeue 原子性/jti 领取均不覆盖。Worker max_tries=3 重试时外部 API 调用会重复消耗 quota。 |
| 对应威胁 | TH-02（Worker 崩溃重试 + 外部 API 重复）、TH-05（合法执行重复 = 等效伪造） |
| 影响模块 | Worker queue + 5 个 Pipeline（knowledge / audits / content_factory / ai_visibility / growth） |
| 严重程度 | **High** — 5 类 Pipeline 中有 4 类 L2+L3 完全无保护 |
| 当前设计 | 仅 knowledge 有 delete+rebuild 模式覆盖 L2，其余 4 类 Pipeline 均为累积 add 无保护；外部 API 调用均无条件 |
| 缺少的设计内容 | 1. 每类 Pipeline 的幂等性策略（delete+rebuild vs 唯一约束 vs 显式 idempotency_key）<br>2. 外部 API 调用失败恢复闸门（Provider 不可重试 → Pipeline 内 raise → Worker 盲目重试）<br>3. LLM/Embedding HTTP quota 闸门（超限 fail-closed） |
| 需要业务确认 | ✅ 是 — P-IDEM-01~08（配额闸门、唯一约束、清理机制、部分恢复） |
| 需要安全审批 | ❌ 否 |
| 需要 DB 授权 | ⚠️ 部分 — 如需新增唯一约束或 Outbox 表 |
| 建议关闭阶段 | P0-A.3 实施前（Pipeline 改造必须与 System Identity 绑定） |
| 验收标准 | 1. 每类 Pipeline 有明确幂等策略 + 文档化<br>2. LLM/Embedding 调用有 retryable flag + Pipeline 内闸门<br>3. Worker 崩溃重试时 Pipeline 无重复外部副作用 |
| 当前状态 | **BUSINESS_CONFIRMATION_REQUIRED** |

### DG-02 — 原子领取事务细节

| 列 | 值 |
|---|---|
| 编号 | DG-02 |
| 问题描述 | `system_identities` 凭证领取（jti claim）事务隔离级别、锁粒度、索引未明确。R4 设计提到 `SELECT ... FOR UPDATE SKIP LOCKED` 但未细化：<br>- 事务隔离级别（READ COMMITTED / REPEATABLE READ？PostgreSQL 默认 READ COMMITTED 下幻读如何处理？）<br>- 是 lock 行（FOR UPDATE）还是 lock 表<br>- 领取状态字段索引（`identity_id + status='claimed'`？） |
| 对应威胁 | TH-02（并发 Worker 竞争同一 jti 导致双发放） |
| 影响模块 | Worker claim 操作 + system_identities 表 |
| 严重程度 | **Critical** — 事务细节错误 = 并发双发放 |
| 当前设计 | `DESIGN.md` 提到 "claim status='claimed'" 但无 SQL + 无锁语义 |
| 缺少的设计内容 | 1. 完整的 claim SQL 草案（含事务 + 锁 + 返回值）<br>2. PostgreSQL 隔离级别选择及理由<br>3. claim 失败时重试语义（Worker 层 `max_tries`）<br>4. claim 超时清理（claimed 后长时间不 succeeded 的任务如何重新 claim） |
| 需要业务确认 | ❌ 否 |
| 需要安全审批 | ⚠️ 部分 — claim 审计策略 |
| 需要 DB 授权 | ✅ 是 — 新表 DDL 索引 + FOR UPDATE SKIP LOCKED 语法确认 |
| 建议关闭阶段 | P0-A.3 实施前 |
| 验收标准 | 1. claim SQL 可在 PostgreSQL 15+ 执行<br>2. 100 并发 Worker 压测无双发放<br>3. lock timeout + retry 策略有文档 |
| 当前状态 | **DESIGN_REQUIRED** |

### DG-03 — Redis → DB Outbox 跨系统一致性

| 列 | 值 |
|---|---|
| 编号 | DG-03 |
| 问题描述 | System Identity 设计中提到 Redis 存 nonce + DB 存 credential，但 Redis 与 DB 之间无一致性保证。<br>- scenario 1：nonce SETNX 成功但 DB commit 前崩溃 → nonce 丢失 → 重放防护<br>- scenario 2：DB 已 revoke 身份但 Redis nonce 仍存活 → 重放窗口 |
| 对应威胁 | TH-04 / TH-06 / TH-07（nonce 丢失导致重放） |
| 影响模块 | nonce 存储、revocation、outbox 扫描器 |
| 严重程度 | **Medium** |
| 当前设计 | "Redis 存 nonce + DB 存 credential" 但无 Outbox 扫描器或一致性恢复 |
| 缺少的设计内容 | 1. Outbox 表设计（DB 侧记录 Redis 应写入的事件）<br>2. Outbox 扫描器（Worker 或独立进程定期扫 Outbox → 写 Redis）<br>3. 扫描器失败重试策略<br>4. Redis → DB 对账 cron（定期比对 credential.revoked 与 Redis 活跃 nonce） |
| 需要业务确认 | ❌ 否（纯技术设计） |
| 需要安全审批 | ⚠️ 部分 — nonce 存活窗口 |
| 需要 DB 授权 | ✅ 是 — Outbox 表创建 |
| 建议关闭阶段 | P0-A.4 运行时加固 |
| 验收标准 | 1. Outbox 扫描器 Redis 不可用时重试队列<br>2. 对账 cron 定期报告不一致 |
| 当前状态 | **DESIGN_REQUIRED** |

### DG-04 — Redis 丢失 nonce 后的 DB 恢复

| 列 | 值 |
|---|---|
| 编号 | DG-04 |
| 问题描述 | Redis purge / crash 后，已使用的 nonce 全部丢失 → 攻击者可以重放已使用的 credential。<br>当前仅靠 Redis SETNX，Redis 丢失后无第二来源。 |
| 对应威胁 | TH-07（nonce 丢失 → 重放攻击） |
| 影响模块 | 重放防护链 |
| 严重程度 | **Medium** |
| 当前设计 | nonce SETNX + TTL，但无 Redis 恢复后的补偿方案 |
| 缺少的设计内容 | 1. DB 侧是否存储已使用 nonce（二选一：Redis-only vs Redis+DB 双写）<br>2. Redis 恢复后的补偿流程（扫 DB 最近 N 小时已 claim → 重写 Redis nonce）<br>3. 双写性能影响评估（每次 claim 多一次 DB 写入？）<br>4. Redis 不可用时 Worker 行为（是 fail-open 还是 fail-closed？） |
| 需要业务确认 | ⚠️ 部分 — Redis 不可用时业务可接受的停机窗口 |
| 需要安全审批 | ⚠️ 部分 — nonce 丢失窗口的风险接受 |
| 需要 DB 授权 | ⚠️ 部分 — 如需 nonce_history 表 |
| 建议关闭阶段 | P0-A.3 实施前 |
| 验收标准 | 1. Redis crash 后重放防护在补偿窗口内恢复<br>2. 补偿 cron 有监控告警 |
| 当前状态 | **DESIGN_REQUIRED** |

### DG-05 — 审计写入失败策略

| 列 | 值 |
|---|---|
| 编号 | DG-05 |
| 问题描述 | 审计链（task_audit_logs 表）写入失败时 Worker 应该继续还是中止？ |
| 对应威胁 | TH-16 / TH-21（审计缺失 → 无法追溯） |
| 影响模块 | audit 模块、Worker 错误处理 |
| 严重程度 | **Medium** |
| 当前设计 | ✅ **R6 已补充三级策略**：<br>L1（fail-closed）：身份验证 + claim 审计 → 失败立即中止<br>L2（continue+alert）：Pipeline 执行审计 → 继续执行但发监控告警<br>L3（continue）：普通访问日志 → 允许继续 |
| 缺少的设计内容 | 无 — 三级策略已设计 |
| 需要业务确认 | ❌ 否 |
| 需要安全审批 | ⚠️ 部分 — 审计缺失告警渠道 |
| 需要 DB 授权 | ❌ 否（依赖 DG-10 DB 迁移授权） |
| 建议关闭阶段 | — |
| 验收标准 | 审计失败时有日志 + 告警 + 业务行为 |
| 当前状态 | **READY_FOR_IMPLEMENTATION_REVIEW** ✅ |

### DG-06 — 任务状态不一致 DB 修复

| 列 | 值 |
|---|---|
| 编号 | DG-06 |
| 问题描述 | `system_identities.status`（pending→claimed→running→succeeded/failed/revoked）可能出现不一致：<br>- DB 里是 claimed 但 Redis nonce 还没写入（DG-03 scenario 1）<br>- DB 里是 running 但 Worker 早已退出（无 heartbeat）<br>- DB 里是 pending 但被 Worker 领取后又异常释放 |
| 对应威胁 | TH-02 / TH-19（状态不一致 → 双发放或幽灵任务） |
| 影响模块 | 状态机、对账 cron |
| 严重程度 | **Medium** |
| 当前设计 | 状态机 8 态已定义，但无对账/修复 cron |
| 缺少的设计内容 | 1. 对账 cron 扫描逻辑（每 5 分钟扫 claimed/running 超时记录）<br>2. 超时阈值（claimed 多久没 running？running 多久无 heartbeat？）<br>3. 自动修复 vs 人工介入闸门<br>4. 修复审计日志 |
| 需要业务确认 | ⚠️ 部分 — 自动修复 vs 人工 |
| 需要安全审批 | ❌ 否 |
| 需要 DB 授权 | ❌ 否 |
| 建议关闭阶段 | P0-A.4 运行时加固 |
| 验收标准 | 状态不一致在对账周期内被检测 + 修复 |
| 当前状态 | **DESIGN_REQUIRED** |

### DG-07 — fencing token 下游 Pipeline 接口变更

| 列 | 值 |
|---|---|
| 编号 | DG-07 |
| 问题描述 | Worker claim 时 `fencing_version` 递增，Pipeline 执行外部副作用前必须带上 fencing_version 并在下游 DB 检查 `WHERE fencing_version <= ?`。但 5 类 Pipeline 当前**完全没有 fencing 感知**。<br>- knowledge: 无 fencing_version 字段<br>- audits: WebsitePage 表无 fencing<br>- content_factory: 无 fencing<br>- ai_visibility: Result/Citation 无 fencing<br>- growth: TaskLog 无 fencing |
| 对应威胁 | TH-02 / TH-05（Worker A claim N 后崩溃，Worker B claim N+1 成功，但若 Worker A 晚到写入则覆盖 Worker B 结果 — fencing token 防止过期 Worker 写入） |
| 影响模块 | 5 类 Pipeline + Worker claim + DB schema |
| 严重程度 | **Critical** — 不做 fencing = Worker 重试期间过期 Worker 可以覆盖新 Worker 结果 |
| 当前设计 | `fencing_version` 整数单调递增已设计（取代 UUID），但 Pipeline 下游接口**完全未设计** |
| 缺少的设计内容 | 1. Worker claim 时返回 fencing_version 的完整链路<br>2. 每类 Pipeline 如何接收 fencing_version（Worker 函数参数？）<br>3. 每类 Pipeline 下游 DB 写入的 fencing WHERE 条件（在哪张表 + 哪个字段）<br>4. 5 类 Pipeline 中哪些需要 fencing（全部？只有有外部副作用的？）<br>5. 旧 Pipeline（无 fencing 感知）如何处理（标记为不支持 System Identity？） |
| 需要业务确认 | ✅ 是 — 是否允许旧 Pipeline（无 fencing）继续被 System Identity 调用 |
| 需要安全审批 | ❌ 否 |
| 需要 DB 授权 | ✅ 是 — 5 类 Pipeline 的 fencing_version 字段 ALTER TABLE（每张涉及表） |
| 建议关闭阶段 | **P0-A.3 实施前必须完成** — fencing 是 System Identity 的核心安全机制 |
| 验收标准 | 1. 5 类 Pipeline 全部接收 fencing_version 参数<br>2. 所有外部副作用前有 fencing 条件<br>3. Worker 崩溃 + 新 Worker claim 场景下无过期覆盖 |
| 当前状态 | **DESIGN_REQUIRED + BUSINESS_CONFIRMATION_REQUIRED** |

### DG-08 — 5 类任务 System Identity 业务需求

| 列 | 值 |
|---|---|
| 编号 | DG-08 |
| 问题描述 | 5 类 Pipeline 当前全部由用户身份触发，生产代码中 source="system" 调用数为 0，Worker system 分支是死代码。是否真的需要 System Identity？哪几类需要？为什么？ |
| 对应威胁 | 所有 System Identity 威胁（如果不引入则这些威胁不存在，但如果引入范围过大则 TH-13 过度授权成立） |
| 影响模块 | 整个 System Identity 实施范围 |
| 严重程度 | **Critical** — 决定要不要做、做多大范围 |
| 当前设计 | 设计了 System Identity 框架（完整）但未明确哪些任务使用 |
| 缺少的设计内容 | 1. 5 个 D-{MODULE}-01 业务决策全部签署<br>2. 如果全部选择 C（维持现状）：System Identity 实施范围 = 0？（需讨论是否保留防御性框架）<br>3. 如果有选择 A/B：具体 scope 范围、目标域名白名单、费用闸门 |
| 需要业务确认 | ✅ 是 — 5 类全部需要 D-{MODULE}-01 签署 |
| 需要安全审批 | ⚠️ 部分 — 如果 scope 范围大 |
| 需要 DB 授权 | ❌ 否 |
| 建议关闭阶段 | **P0-A.3 实施前必须关闭** — 范围决定所有下游 |
| 验收标准 | 5 个 D-{MODULE}-01 决策全部有责任人签字 |
| 当前状态 | **BUSINESS_CONFIRMATION_REQUIRED** |

### DG-09 — 密钥架构 B 或 C 选型

| 列 | 值 |
|---|---|
| 编号 | DG-09 |
| 问题描述 | Ed25519 密钥架构在 B（独立签发服务）和 C（KMS/HSM）之间未定。A 已锁定为仅开发/实验。 |
| 对应威胁 | TH-12（密钥泄露）、TH-17（密钥权限过宽） |
| 影响模块 | 整个凭证签发链 |
| 严重程度 | **Critical** |
| 当前设计 | B=中期生产 / C=长期 — 仅技术倾向 |
| 缺少的设计内容 | 1. SO 安全审批<br>2. 如选 B：签发服务微服务设计（容器 + API + 审计）<br>3. 如选 C：KMS 供应商选型 + API 调用链设计<br>4. 从当前到选定方案的迁移路径（如果先 B 后 C） |
| 需要业务确认 | ❌ 否（纯技术+安全决策） |
| 需要安全审批 | ✅ 是 — **SO 书面批准 B 或 C** |
| 需要 DB 授权 | ❌ 否 |
| 建议关闭阶段 | **P0-A.3 实施前必须关闭** |
| 验收标准 | SO 书面批准 + 选定方案完整技术设计 |
| 当前状态 | **SECURITY_APPROVAL_REQUIRED** |

### DG-10 — DB 迁移授权

| 列 | 值 |
|---|---|
| 编号 | DG-10 |
| 问题描述 | 4 张 System Identity 表 + 可能的 fencing_version ALTER TABLE + 可能的 Outbox 表 — 全部需要正式 DB 迁移授权。前置 Phase 3D.3B.11 六项依赖（DEP-1/2、UNKNOWN-2/3、EV-EXT-07、PENDING）未关闭。 |
| 对应威胁 | TH-02 / TH-07 / TH-12 / TH-17（无表则无整个 System Identity） |
| 影响模块 | 全部 System Identity 相关表 + 5 类 Pipeline 表的 fencing_version ALTER |
| 严重程度 | **Critical** |
| 当前设计 | 4 张表 DDL 在 System Identity Design 中存在但未被 DBA 评审 |
| 缺少的设计内容 | 1. DBA 正式 DDL 评审<br>2. Alembic 0014 迁移脚本<br>3. dev/staging 迁移验证 + 回滚验证<br>4. 正式 DB 迁移申请单（执行窗口 + 责任人 + 备份/回滚方案）<br>5. 关闭 Phase 3D.3B.11 六项前置依赖 |
| 需要业务确认 | ❌ 否 |
| 需要安全审批 | ❌ 否（但 Phase 3D.3B.11 某些 UNKNOWN 需 DBA 核验） |
| 需要 DB 授权 | ✅ **是 — DBO/DBA 书面批准** |
| 建议关闭阶段 | **P0-A.3 实施前必须关闭** |
| 验收标准 | 正式迁移申请单签署 + dev/staging 迁移成功 |
| 当前状态 | **DB_AUTHORIZATION_REQUIRED** |

### DG-11 — arq 0.26.1 重试时 arq_job_id 稳定性

| 列 | 值 |
|---|---|
| 编号 | DG-11 |
| 问题描述 | arq 0.26.1（当前项目锁定版本）中，Worker `max_tries=3` 重试同一个 job 时，`ctx["job_id"]` 是否保持稳定？<br>- 如果稳定 → arq_job_id 可以作为幂等锚点<br>- 如果每次重试生成新 job_id → 不能作为幂等锚点（当前设计已将 jti 作为幂等锚点） |
| 对应威胁 | —（设计已排除 arq_job_id 作为幂等锚点） |
| 影响模块 | 幂等锚点选择 |
| 严重程度 | **Low** — 设计已锁定用 jti（logical_task_id），不依赖 arq_job_id |
| 当前设计 | jti = 稳定的 logical_task_id（DB PK），arq_job_id 标记为 UNKNOWN 不用于幂等 |
| 缺少的设计内容 | 可选：arq 0.26.1 源码阅读验证 + 单元测试确认 |
| 需要业务确认 | ❌ 否 |
| 需要安全审批 | ❌ 否 |
| 需要 DB 授权 | ❌ 否 |
| 建议关闭阶段 | P0-A.3 实施期间（低优先级） |
| 验收标准 | 源码或测试确认后更新注释 |
| 当前状态 | **DESIGN_REQUIRED（技术验证）** — 不阻塞设计 |

### DG-12 — canonical_fields 严格一致性 + 未知字段拒绝

| 列 | 值 |
|---|---|
| 编号 | DG-12 |
| 问题描述 | Ed25519 凭证签名字段集合必须固定，签名后 canonical JSON 必须与 canonical_fields 严格一致。接收方如果收到不在 canonical_fields 中的字段，必须 reject（签名无效）。 |
| 对应威胁 | TH-02（攻击者通过额外字段注入额外权限） |
| 影响模块 | 凭证签名验证链 |
| 严重程度 | **High** |
| 当前设计 | ✅ **R6 已锁定 RFC 8785 JCS canonical serialization** + 21 个签名字段 + 未知字段 reject |
| 缺少的设计内容 | 无 — RFC 已明确 |
| 需要业务确认 | ❌ 否 |
| 需要安全审批 | ❌ 否（RFC 8785 是 IETF 标准） |
| 需要 DB 授权 | ❌ 否 |
| 建议关闭阶段 | — |
| 验收标准 | 签名实现严格遵循 RFC 8785 + reject 未知字段 |
| 当前状态 | **READY_FOR_IMPLEMENTATION_REVIEW** ✅ |

### DG-13 — ScopeGrant 结构化模型

| 列 | 值 |
|---|---|
| 编号 | DG-13 |
| 问题描述 | Scope 不能是任意字符串，必须是结构化的 ScopeGrant 对象（mode + values + approval_id）。mode 可以是 "all_orgs" / "specific_orgs" / "all_brands_in_org" / "specific_brands"，values 是对应 ID 数组。approval_id 记录业务审批来源。 |
| 对应威胁 | TH-13（可信系统 scope 过宽） |
| 影响模块 | Scope 校验链 |
| 严重程度 | **High** |
| 当前设计 | ✅ **R6 已定义 ScopeGrant 结构化模型 + None/空/unknown mode → fail-closed** |
| 缺少的设计内容 | 无 — 模型已明确 |
| 需要业务确认 | ⚠️ 部分 — approval_id 字段的业务审批来源规范 |
| 需要安全审批 | ⚠️ 部分 — mode 的风险分级 |
| 需要 DB 授权 | ❌ 否 |
| 建议关闭阶段 | — |
| 验收标准 | ScopeGrant 类实现 + None/空/unknown fail-closed 测试通过 |
| 当前状态 | **READY_FOR_IMPLEMENTATION_REVIEW** ✅ |

### DG-14 — fencing_version 单调递增 + 下游 DB 条件写入

| 列 | 值 |
|---|---|
| 编号 | DG-14 |
| 问题描述 | Worker claim 时 `UPDATE system_identities SET fencing_version = fencing_version + 1 WHERE id = ? AND status = 'pending' RETURNING fencing_version`。Pipeline 执行外部副作用前必须带 fencing_version 并在下游 DB 检查 `WHERE fencing_version <= ?`。 |
| 对应威胁 | TH-02 / TH-05（过期 Worker 写入覆盖新 Worker） |
| 影响模块 | Worker claim + 下游 Pipeline DB 写入 |
| 严重程度 | **Critical** |
| 当前设计 | ✅ **R6 已否决 UUID 改为整数** + claim 增量 SQL 框架 + fencing WHERE 条件框架 |
| 缺少的设计内容 | 依赖 DG-07 — 下游 Pipeline 接口如何接收 fencing_version |
| 需要业务确认 | ❌ 否 |
| 需要安全审批 | ❌ 否 |
| 需要 DB 授权 | ❌ 否（同 DG-10） |
| 建议关闭阶段 | — |
| 验收标准 | claim SQL 正确 + 下游 fencing WHERE 条件生效 |
| 当前状态 | **READY_FOR_IMPLEMENTATION_REVIEW** ✅（依赖 DG-07 关闭后） |

### DG-15 — 密钥注册 + 公钥版本 + 审批生命周期

| 列 | 值 |
|---|---|
| 编号 | DG-15 |
| 问题描述 | 密钥架构选定后（DG-09），公钥注册、版本管理、签发/撤销审批链未设计。<br>- key_id 是 UUID 还是 version number？<br>- 公钥在哪里注册（DB 表？文件？）<br>- 密钥版本切换是否需要审批？<br>- 旧版本何时自动废弃？<br>- 密钥泄露后的紧急撤销流程？ |
| 对应威胁 | TH-12（密钥泄露）、TH-17（密钥权限过宽） |
| 影响模块 | 密钥管理全生命周期 |
| 严重程度 | **High** |
| 当前设计 | 无 — 依赖 DG-09 密钥架构选定 |
| 缺少的设计内容 | 1. key_id 格式 + 公钥注册机制<br>2. 密钥版本切换审批流程<br>3. 自动废弃规则<br>4. 紧急撤销流程（revocation list + 立即停止签发）<br>5. 密钥泄露后的审计链 |
| 需要业务确认 | ❌ 否 |
| 需要安全审批 | ✅ 是 — 整个密钥生命周期审批 |
| 需要 DB 授权 | ❌ 否（同 DG-10） |
| 建议关闭阶段 | DG-09 关闭后 P0-A.3 实施前 |
| 验收标准 | 密钥生命周期流程图 + 审批记录 |
| 当前状态 | **DESIGN_REQUIRED**（依赖 DG-09） |

---

## 三、状态分类统计

| 状态 | DG 编号 | 数量 |
|---|---|---|
| READY_FOR_IMPLEMENTATION_REVIEW | DG-05 / DG-12 / DG-13 / DG-14 | 4 |
| DESIGN_REQUIRED | DG-02 / DG-03 / DG-04 / DG-06 / DG-11 / DG-15 | 6 |
| BUSINESS_CONFIRMATION_REQUIRED | DG-01 / DG-08 | 2 |
| DESIGN_REQUIRED + BUSINESS_CONFIRMATION | DG-07 | 1 |
| SECURITY_APPROVAL_REQUIRED | DG-09 | 1 |
| DB_AUTHORIZATION_REQUIRED | DG-10 | 1 |
| **总计** | **DG-01 ~ DG-15** | **15** |

---

## 四、阻塞链（Critical DG 按依赖关系）

```
DG-08 (业务确认范围) ──→ DG-07 (fencing 下游) ──→ DG-02 (claim 事务)
   │                    │                            │
   │                    └──→ DG-01 (Pipeline 幂等)   └──→ DG-14 (fencing_version)
   │
   └──→ DG-09 (密钥审批) ──→ DG-15 (密钥生命周期)
   │
   └──→ DG-10 (DB 迁移) ──→ 全部 ALTER TABLE / 新表
```

**最短关闭路径**：
1. **必须同步启动** DG-08（业务确认） + DG-09（SO 密钥审批） + DG-10（DB 迁移授权）— 三者独立
2. 三者全部关闭后 → DG-02 / DG-07 / DG-15 可并行技术设计
3. DG-01（Pipeline 幂等）必须与 DG-07 同步（fencing 需要 Pipeline 幂等配合）

---

## 五、当前状态锁定

| 事项 | 状态 |
|---|---|
| DESIGN_GAP 总数 | **15** — 与 FC-10 一致 |
| 已 READY | 4 项（DG-05/12/13/14） |
| 需 BUSINESS_CONFIRMATION | 2 项（DG-01/08） |
| 需 SECURITY_APPROVAL | 1 项（DG-09） |
| 需 DB_AUTHORIZATION | 1 项（DG-10） |
| 需纯技术 DESIGN_REQUIRED | 6 项（DG-02/03/04/06/11/15） |
| 需 DESIGN + BUSINESS 混合 | 1 项（DG-07） |
| 未关闭 | **11 项**（4 READY 可视为已设计完成但需评审） |
| 阻塞 P0-A.3 | **DG-02/07/08/09/10（Critical × 5）** |

---

**本文件为 15 项 DESIGN_GAP 的唯一可信来源。任何状态变更必须附明确依据。**
