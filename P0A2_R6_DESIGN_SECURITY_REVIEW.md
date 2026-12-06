# P0A2_R6_DESIGN_SECURITY_REVIEW.md (R6-06)

**阶段**：P0-A.2-R6 Pre-Implementation Governance
**日期**：2026-12-05
**性质**：System Identity 设计安全约束只读复核（源码 + 设计文档交叉验证）
**原则**：只登记问题 + 原文依据 + 修订建议，不扩大修改范围，不覆盖 R5 Final Design Review

---

## 一、复核范围

| # | 检查项 | 设计文档依据 | 源码依据 |
|---|---|---|---|
| 1 | Ed25519 私钥与公钥隔离 | SYSTEM_IDENTITY_DESIGN | queue.py（无任何密钥加载代码） |
| 2 | issuer 注册及权限 | SYSTEM_IDENTITY_DESIGN | 无 issuer 注册代码 |
| 3 | credential 22/21 字段完整性 | SYSTEM_IDENTITY_DESIGN | — |
| 4 | audience 与 schema_version | SYSTEM_IDENTITY_DESIGN | — |
| 5 | canonical JSON（RFC 8785 JCS） | SYSTEM_IDENTITY_DESIGN | — |
| 6 | scope 默认拒绝 | SYSTEM_IDENTITY_DESIGN | — |
| 7 | operation 三者交集 | SYSTEM_IDENTITY_DESIGN | — |
| 8 | nonce 与 arq_job_id 绑定 | SYSTEM_IDENTITY_DESIGN | queue.py（无绑定代码） |
| 9 | fencing token | SYSTEM_IDENTITY_DESIGN | queue.py（无 fencing 传递） |
| 10 | 8 状态状态机 | SYSTEM_IDENTITY_DESIGN | — |
| 11 | 身份暂停与撤销 | SYSTEM_IDENTITY_DESIGN | — |
| 12 | 已入队任务处理 | queue.py（enqueue + system 分支 L296） | — |
| 13 | 长任务取消 | queue.py max_tries=3 + job_timeout=600 | — |
| 14 | Outbox | SYSTEM_IDENTITY_DESIGN（提到但无细节） | — |
| 15 | 审计链 | queue.py logger.warning / logger.error | — |
| 16 | 敏感信息不落日志 | queue.py L331/367/403/439/475（日志不含 ctx 完整信息） | FACT |
| 17 | Redis 与 PostgreSQL 双系统一致性 | — | — |

---

## 二、逐项复核

### 1. Ed25519 私钥与公钥隔离

| 维度 | 值 |
|---|---|
| 设计 | SYSTEM_IDENTITY_DESIGN 中 B/C 方案均隔离私钥，A 方案仅限开发 |
| 源码 | **无任何密钥加载代码**（生产代码） |
| 问题 | ✅ **未发现矛盾** — 设计与源码边界一致（源码尚未引入密钥） |
| 风险 | 无当前风险（密钥尚未实施） |

### 2. issuer 注册及权限

| 维度 | 值 |
|---|---|
| 设计 | 提到"可信 issuer"但未定义注册机制 |
| 源码 | 无 issuer 注册代码 |
| 问题 | ⚠️ **设计缺口** — 谁有权创建 system identity？如何审批？ |
| 风险 | 中（未来实施时易遗漏，导致 TH-13 过度授权） |
| 建议 | 在 DG-08 业务确认中纳入 issuer 创建审批流程 |

### 3. credential 字段完整性

| 维度 | 值 |
|---|---|
| 设计 | 22 总字段 → 21 签名字段（excl signature） |
| 源码 | 无 credential 构建代码 |
| 问题 | ✅ 未发现矛盾 |
| 风险 | 无（设计文档已锁定） |

### 4. audience 与 schema_version

| 维度 | 值 |
|---|---|
| 设计 | 均为必填字段 + 签名参与 |
| 源码 | 无 |
| 问题 | ✅ 未发现矛盾 |
| 风险 | 无 |

### 5. canonical JSON

| 维度 | 值 |
|---|---|
| 设计 | RFC 8785 JCS canonical serialization + 21 canonical_fields 固定集合 + 未知字段 reject |
| 源码 | 无 |
| 问题 | ✅ 设计已充分（RFC 锁定） |
| 风险 | 低（实现时需严格遵循 RFC，不可自创 canonical 方式） |
| 建议 | P0-A.3 实现时必须引入 RFC 8785 库，不可手写 |

### 6. scope 默认拒绝

| 维度 | 值 |
|---|---|
| 设计 | ScopeGrant 结构化 + None/空/unknown mode → fail-closed |
| 源码 | 无 scope 校验代码（Worker system 分支 L296 是 pass） |
| 问题 | ⚠️ **关键保护尚未接入** — 当前 Worker system 分支不做任何 scope 检查 |
| 风险 | 高（一旦有人调用 enqueue_* source="system"，将完全绕过 brand 校验） |
| 建议 | DG-08 关闭后，Scope 校验必须在 Worker 层 system 分支实施，替换当前 pass |

### 7. operation 三者交集

| 维度 | 值 |
|---|---|
| 设计 | cred.operation（credential 声明的可执行操作） ∩ requested.operation（请求操作） ∩ worker.operation（Worker 自身可执行操作） |
| 源码 | 无 operation 交集计算代码 |
| 问题 | ✅ 设计已充分（三交集 fail-closed） |
| 风险 | 低（实现时注意三者缺一 fail） |

### 8. nonce 与 arq_job_id 绑定

| 维度 | 值 |
|---|---|
| 设计 | nonce SETNX + TTL，但未明确 nonce 是否与 arq_job_id 绑定 |
| 源码 | 无 nonce 代码 |
| 问题 | ⚠️ **设计小缺口** — 如果 Worker retry 时 arq 生成新 job_id，nonce 应该绑定原任务（jti）而非 arq_job_id。当前设计 jti = logical_task_id 稳定 |
| 风险 | 低（jti 稳定 → nonce 绑定 jti 即可） |
| 建议 | 在 DG-04 细化时明确 nonce key = `nonce:{identity_id}:{jti}`，与 arq_job_id 完全脱钩 |

### 9. fencing token

| 维度 | 值 |
|---|---|
| 设计 | 整数 fencing_version + claim 时单调递增 + RETURNING 值 |
| 源码 | 无 fencing 代码 |
| 问题 | ⚠️ **设计存在但下游 Pipeline 接口未设计** — DG-07 |
| 风险 | 高（无 fencing = Worker 崩溃后过期 Worker 可覆盖） |
| 建议 | DG-07 关闭后实施 |

### 10. 8 状态状态机

| 维度 | 值 |
|---|---|
| 设计 | pending → claimed → running → succeeded / failed / revoked / paused / expired |
| 源码 | 无状态机代码 |
| 问题 | ✅ 设计已锁定 |
| 风险 | 低（实现时按设计表逐状态 transition 校验） |
| 建议 | 状态机 transition 必须在 DB 层约束（CHECK 或 trigger），不能只在应用层 |

### 11. 身份暂停与撤销

| 维度 | 值 |
|---|---|
| 设计 | 暂停（paused）阻止新 claim、撤销（revoked）永久终止、密钥轮换（expired）自动失效 |
| 源码 | 无 |
| 问题 | ✅ 设计已覆盖 |
| 风险 | 低（实现时注意 revoke → 立即停止签发 + Redis nonce 清理） |

### 12. 已入队任务处理

| 维度 | 值 |
|---|---|
| 设计 | — |
| 源码 | queue.py L71-219 enqueue 时不检查 Redis 已有同 entity 任务 |
| 问题 | ⚠️ **设计未覆盖** — 如果同一用户快速点击两次"生成"，会产生两个 Worker 任务。Worker 幂等性靠 Pipeline 内部（knowledge delete+rebuild ✅ / audits 累积 add ❌ / ...） |
| 风险 | 中（5 类 Pipeline 中 4 类对重复 enqueue 处理不佳） |
| 建议 | DG-01 关闭时一并考虑：enqueue 层是否需要"同一 entity 有 pending/running 任务时拒绝再次入队"逻辑 |

### 13. 长任务取消

| 维度 | 值 |
|---|---|
| 设计 | — |
| 源码 | queue.py L494 `job_timeout = 600`（10 分钟超时） |
| 问题 | ⚠️ **设计未覆盖** — 10 分钟超时后 Worker 杀掉进程，但：<br>1. Pipeline 内部 DB 状态会停在 "running"（已 commit 的状态）<br>2. 10 分钟是否足够 50 题的 ai_visibility pipeline（每题 LLM 调用可能 30 秒 → 总 25 分钟？） |
| 风险 | 高（DB 状态机 "running" 永远不会 transition 到 "failed"） |
| 建议 | 设计取消逻辑：超时后 Pipeline catch TimeoutError → 状态改 "failed" → Worker max_tries=3 限制重试次数 |

### 14. Outbox

| 维度 | 值 |
|---|---|
| 设计 | 只提到 "Redis → DB Outbox 模式" 但无具体设计 |
| 源码 | 无 |
| 问题 | ⚠️ **完全未设计** — DG-03 |
| 风险 | 中（Redis 不可用时 nonce 补偿） |
| 建议 | DG-03 设计 |

### 15. 审计链

| 维度 | 值 |
|---|---|
| 设计 | ✅ R6 三级审计失败策略已补（fail-closed / continue+alert / continue） |
| 源码 | queue.py 全部用 `logger.warning` / `logger.error` 文本日志，无结构化 task_audit_logs 表 |
| 问题 | ✅ 设计已充分，实现依赖 DG-10 DB 授权 |
| 风险 | 低 |

### 16. 敏感信息不落日志

| 维度 | 值 |
|---|---|
| 设计 | — |
| 源码 | queue.py L331/L367/L403/L439/L475 的日志：`entity_id + brand_id + source`。**无 user_id、无 ctx 完整信息、无 credential 字段、无 LLM response、无 DB 密码** |
| 问题 | ✅ **源码级做得好** — 敏感信息（ctx 完整 auth context、LLM response、Embedding token）均不落日志 |
| 风险 | 低 |
| 建议 | System Identity 实施后继续保持：credential 全量字段、签名、密钥、nonce 均不可落日志 |

### 17. Redis 与 PostgreSQL 双系统一致性

| 维度 | 值 |
|---|---|
| 设计 | "Redis 存 nonce + DB 存 credential" 但无一致性保证 |
| 源码 | 无 nonce 代码 |
| 问题 | ⚠️ **完全未设计** — DG-03 + DG-04 |
| 风险 | 中高（Redis crash → nonce 全丢 → 重放窗口） |
| 建议 | DG-03/DG-04 设计补偿 cron + 对账机制 |

---

## 三、发现的优先级问题汇总

| # | 问题 | 严重程度 | 设计/源码 | 对应 DG | P0-A.3 阻塞 |
|---|---|---|---|---|---|
| R-01 | Worker system 分支 L296 是 `pass`，无 scope 检查 | **Critical** | 源码 | DG-08 | ✅ |
| R-02 | 长任务取消（job_timeout=600）后 Pipeline DB 状态停在 "running" 不会 rollback | **High** | 源码+设计缺口 | DG-06 | ✅ |
| R-03 | 同一 entity 快速点击两次 → 两个 Worker 任务 → Pipeline 幂等性无保障 | **High** | 源码+设计缺口 | DG-01 | ✅ |
| R-04 | nonce 未绑定 arq_job_id（正确绑定 jti 即可，但需明确） | Low | 设计小缺口 | DG-04 | ❌ |
| R-05 | Outbox 完全未设计 | Medium | 设计缺口 | DG-03 | ❌ |
| R-06 | issuer 注册/创建审批未定义 | Medium | 设计缺口 | DG-08 | ❌ |
| R-07 | Redis ↔ DB 一致性未设计 | Medium | 设计缺口 | DG-03/DG-04 | ❌ |

### R-01 详述（最重要）

**当前代码**（queue.py L296-298）：
```python
elif source == "system":
    # 系统任务：仅需 brand_id 明确（已在上面校验），不做用户授权检查
    pass
```

**风险**：如果未来有人在路由层误写或攻击调用 `enqueue_document_processing(..., source="system")`：
1. 入队阶段跳过 `_verify_brand_access()`（L124-125 的 if source=="user" 分支）
2. Worker 执行阶段跳过 ResolvedUser.load() 反查（L283 的 if source=="user" 分支）
3. 唯一检查是 `entity.brand_id == expected_brand_id`（L277）
4. **Scope 完全不受限** —— 没有 ScopeGrant 校验、没有 operation 三交集校验

**System Identity 设计就是为了填补这个 pass 分支**。但在 System Identity 实施前，这段 pass 是 TH-13/TH-05 的直接可达路径。

**保护措施**：R6 阶段保持 source="system" 在生产代码中不被调用（FACT），同时在 DG-08 关闭后必须把 pass 替换为完整的 credential + scope + operation 校验。

---

## 四、当前状态锁定

| 事项 | 状态 |
|---|---|
| System Identity 实施前 Worker system 分支风险 | 存在但 FACT 生产代码未被调用 |
| Scope 默认拒绝机制 | ✅ 设计已充分但未接入源码 |
| operation 三交集 | ✅ 设计已锁定 |
| 8 状态状态机 | ✅ 设计已锁定 |
| RFC 8785 canonical | ✅ 已锁定 |
| 敏感信息不落日志 | ✅ 源码级做得好 |
| Outbox + 双系统一致性 | ❌ 未设计 |
| 长任务取消 | ⚠️ job_timeout 存在但 rollback 未设计 |
| 同一 entity 重复入队防护 | ❌ 未设计 |
| R5 Final Design Review | **不覆盖、不修改** — 保持历史完整 |

---

**本文件为设计安全约束复核的唯一可信来源。所有问题需在 DG 闭环中逐一关闭。**
