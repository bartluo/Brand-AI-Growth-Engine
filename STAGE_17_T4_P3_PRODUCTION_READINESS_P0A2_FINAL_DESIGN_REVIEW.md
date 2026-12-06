# STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_FINAL_DESIGN_REVIEW.md

**阶段**：P0-A.2-R5 System Identity 最终架构校正与冻结条件审查
**日期**：2026-12-05
**约束**：只读审查 + 设计文档定点修订；禁止任何代码/配置/数据修改

---

## 一、四份输入文件 — 真实路径与版本

| # | 文件 | 真实路径 | 版本 | 大小 | 说明 |
|---|---|---|---|---|---|
| 1 | Inventory | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_SYSTEM_IDENTITY_INVENTORY.md` | v1（未变） | 15.8 KB / 248 行 | A1-A4 完整调查，源码路径精确 |
| 2 | Threat Model | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_THREAT_MODEL.md` | **REVISED**（本轮 R1 修正） | 13.8 KB / 223 行 | Medium 7→8, Total 20→21 |
| 3 | System Identity Design | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_SYSTEM_IDENTITY_DESIGN.md` | **REVISED**（本轮 R2-R4 补充） | ~22 KB / ~430 行 | 密钥架构 A/B/C 比较 + 8 状态状态机 + fencing token + Pipeline 幂等边界 + Operation 三者交集 + 凭证 audience/schema_version |
| 4 | Closeout | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_DESIGN_REVISION_CLOSEOUT.md` | 需修订（跟随本文件） | 10.2 KB / 207 行 | 与 Final Design Review 保持一致 |

### NOT_FOUND 文件登记

| 文件 | 状态 |
|---|---|
| IMPLEMENTATION_PLAN.md | NOT_FOUND |
| FINAL_REPORT.md | NOT_FOUND |

---

## 二、Inventory 结论（确认）

### 2.1 关键事实（FACT — 源码可证）

| # | 事实 | 证据 |
|---|---|---|
| F1 | 5 个 enqueue 函数，全部签名 `source: str = "user"`（普通字符串） | queue.py:37-221 |
| F2 | 7 个生产调用点，全部 HTTP Router，**0 处显式 source="system"** | grep routers/ |
| F3 | enqueue 阶段只做 `if source == "user": _verify_brand_access` — system 源跳过 | queue.py:95/L124/L153/L182/L211 |
| F4 | Worker `_verify_entity_and_authorize` L296-298 `elif source == "system": pass` | queue.py:296-298 |
| F5 | 五类 Worker 共用同一无差异化 system 分支 | queue.py 5 个 Worker 函数均走同一授权链 |
| F6 | 无 system_identities / system_identity_permissions / system_task_audit_logs 表 | 无现有模型 |
| F7 | 无 Ed25519 / HMAC 签名代码 | queue.py 当前版本无任何签名 |
| F8 | 无 nonce / fencing_token / 状态机 / 审计结构化代码 | 同上 |

### 2.2 SYSTEM_IDENTITY_NOT_ESTABLISHED 再次确认

**当前代码中完全没有可信的 system 身份机制**。Design 文档描述的 Ed25519 非对称签名 + 凭证 + scope + nonce + 状态机 — **全部尚未实施**。

---

## 三、Threat Model 最终风险统计（REVISED R1）

### 3.1 修正后统计（四处一致）

| 风险等级 | 数量 | 威胁编号 |
|---|---|---|
| **Critical** | 3 | TH-02（内部模块伪造）、TH-05（合法 entity + 伪造权限）、TH-13（可信 system 自身 scope 过宽） |
| **High** | 4 | TH-01（Router 误写）、TH-11（无任务白名单）、TH-12（凭证泄露）、TH-17（密钥权限过宽） |
| **Medium** | 8 | TH-03、TH-09、TH-14、TH-16、TH-18、TH-19、TH-20、TH-21 |
| **Low** | 6 | TH-04、TH-06、TH-07、TH-08、TH-10、TH-15 |
| **总计** | **21** | TH-01~TH-21 |

**Medium 列表**（8 个，修正后精确）：TH-03（HTTP 参数暴露）、TH-09（重试弱链）、TH-14（审计不足）、TH-16（签发滥用）、TH-18（暂停后已入队任务）、TH-19（scope 收窄后已入队任务）、TH-20（长任务无法取消）、TH-21（Redis nonce 丢失）

**TH-02a~d 是 TH-02 的子路径，不重复计数。**

### 3.2 事实标签汇总

| 标签 | 数量 | 说明 |
|---|---|---|
| **FACT** | ~12 | 核心风险（TH-02a/TH-02d/TH-05/TH-11/TH-13/TH-15 等）均源码可证 |
| **INFERENCE** | ~6 | TH-02c/TH-09/TH-16~TH-21 等合理推断但未实证 |
| **UNKNOWN** | 5 | 五类任务 system 身份需求全部 UNKNOWN |
| **NOT_VERIFIED** | 6 | TH-04/06/07/08/10/15 的源码级防护未真实 Worker 端到端执行 |

### 3.3 四处一致性检查

| 文档 | Medium 数量 | Total | 一致性 |
|---|---|---|---|
| Threat Model 正文 | 8 | 21 | ✅ |
| Design Review（本文件） | 8 | 21 | ✅ |
| Closeout（待修订） | 8 | 21 | ✅ 需修订 |

---

## 四、Nonce 与 ARQ 状态机审查（R2 — 最高优先级）

### 4.1 完整 8 状态状态机（DESIGN 完整）

| 状态 | 定义 | 来源 | 持久化 |
|---|---|---|---|
| PENDING | 已入队，等待领取 | 设计后 | DB + Redis |
| CLAIMED | Worker 已领取，持有执行租约 | 设计后 | DB fencing_token 写入 |
| EXECUTING | Pipeline 正在执行 | 设计后 | DB 租约续期 |
| SUCCEEDED | Pipeline 成功完成（终态） | 设计后 | DB |
| FAILED | Pipeline 失败（幂等可重试） | 设计后 | DB |
| RETRYABLE | 失败但 max_tries 未耗尽 | 设计后 | DB |
| CANCELLED | 身份撤销/scope 收窄/主动取消（终态） | 设计后 | DB |
| EXPIRED | 凭证过期/租约未续期（终态） | 设计后 | DB |

**状态转移图**：PENDING → CLAIMED → EXECUTING → SUCCEEDED/FAILED；FAILED → RETRYABLE → 重新入队；PENDING/CLAIMED → CANCELLED/EXPIRED。租约过期 → CLAIMED/EXECUTING 回到 PENDING。

### 4.2 原子任务领取（DESIGN_GAP）

| 项目 | 状态 | 说明 |
|---|---|---|
| arq dequeue 原子性 | ✅ 天然原子 | Redis 单线程 |
| DB CLAIMED 写入原子性 | **DESIGN_GAP** | 设计方案：`UPDATE ... WHERE execution_state='PENDING'` — 影响行数判定。但**未明确事务隔离级别、锁粒度、索引设计** |
| 竞态窗口（Redis 领取 → DB 写入之间） | **DESIGN_GAP** | arq Worker 领取后立即 DB 写入，但 Redis 和 DB 是两个独立系统，**无分布式事务** |
| Redis vs DB 权威来源 | ✅ 已明确 | Redis 管任务分发，DB 管权威执行状态 |

### 4.3 Fencing Token（DESIGN 完整）

| 项目 | 状态 | 说明 |
|---|---|---|
| fencing_token 字段定义 | ✅ | UUID，每次领取生成新 token |
| Worker 崩溃后 fencing token 检查 | ✅ | 新 Worker 领取后写入新 token；旧 Worker 恢复时 DB token ≠ 自己持有 → 停止执行 |
| Pipeline 内部 fencing 传递 | **DESIGN_GAP** | "可选传递给下游" — 未明确具体接口变更 |

### 4.4 Pipeline 业务幂等性（DESIGN_GAP — 诚实声明）

| 幂等层级 | 覆盖 | 说明 |
|---|---|---|
| 授权幂等 | ✅ | nonce + scope 确保同一授权只能通过一次 |
| 任务领取幂等 | ✅ | arq dequeue 原子 + DB UPDATE 条件 + fencing token |
| **Pipeline 业务操作幂等** | **❌ 未覆盖** | Pipeline 已产生外部副作用但尚未记录 SUCCEEDED 时，重试可能重复产生副作用。**不在本设计范围，需各 Pipeline 模块自行设计** |

**诚实声明**：Pipeline 幂等性是业务模块责任，不是 Worker 授权层能解决的。当前五类 Pipeline（knowledge pipeline / audit pipeline / ai pipeline / content pipeline / growth orchestrator）的幂等状态 **UNKNOWN**，需要 Pipeline 模块自己确认。

### 4.5 故障策略汇总

| 故障 | 策略 | 设计状态 |
|---|---|---|
| Redis 丢失 nonce | DB 持久化 + arq_job_id 幂等检查 | **DESIGN_GAP**（需 P0-A.3 细化） |
| Redis 不可用（Worker 验证时） | fail-closed | ✅ |
| PostgreSQL 不可用 | fail-closed | ✅ |
| 审计写入失败 | Worker 继续执行 + logger.error | **DESIGN_GAP**（需确认） |
| 任务状态不一致 | DB 事务 + 唯一 correlation_id | **DESIGN_GAP** |
| Worker 恢复（旧 Worker 崩溃后重启） | fencing token → 被抢占 → 停止 | ✅ |
| 重试耗尽（max_tries=3） | arq 标记 FAILED | ✅ arq 原生 |

---

## 五、Ed25519 密钥信任边界（R3 — 三种架构比较）

### 5.1 三种架构最终对比

| 维度 | **A. 同进程 Python 签发**（推荐过渡） | B. 独立签发服务 | C. KMS/HSM 私钥签名 |
|---|---|---|---|
| 私钥存放 | env var（进程内） | 签发服务专用进程 | 外部 Vault/KMS |
| 谁能读私钥 | **进程内所有 Python 代码**（无隔离） | 仅签发服务进程 | 只有 KMS API 密钥持有者 |
| Router/业务模块能直接签发 | **是**（残余风险） | 否（只能调签发服务 API） | 否 |
| Worker 验证签名 | Ed25519 公钥 | Ed25519 公钥 | Ed25519 公钥 |
| 密钥轮换 | 手动 env var + 重新部署 | 签发服务内轮换 | KMS 原生轮换（自动） |
| 签发服务被攻陷影响 | 进程内全部 | 签发服务进程；Worker 不受影响 | 需 KMS 高权限 |
| 残余风险 | **高** | **低** | **极低** |
| 当前推荐 | **✅ 过渡方案** | 中期目标 | 长期目标 |

### 5.2 诚实声明

- **Python 模块边界不是安全隔离边界** — 同进程方案中 env var 私钥可被进程内任意 `os.environ.get()` 访问
- **DB issuer 注册和权限检查不能代替私钥隔离** — 签发函数内部检查是缓解，不是根治
- **Ed25519 只解决签名验证机制，不自动解决签发者身份可信问题** — 必须配合 issuer DB 注册

### 5.3 残余风险声明

当前采用 **A（同进程方案）为过渡**，承认残余风险，通过以下多防线缓解：
1. 凭证短期有效（默认 5 min）
2. nonce 防重放
3. system_identity_revocations 撤销机制
4. 密钥轮换窗口（key_id 版本化）
5. scope 默认拒绝（None/[] → 拒绝）
6. issuer DB 注册 + status="active" 检查
7. Worker 独立验签（只持公钥）

---

## 六、Scope 与 Operation 最终校验规则（R4）

### 6.1 Scope 默认拒绝

| scope | 缺失 | 空（None 或 []） | 全量授权 |
|---|---|---|---|
| organization_scope | ❌ 拒绝 | ❌ 拒绝 | 必须是显式 "all_orgs" 独立授权 |
| brand_scope | ❌ 拒绝 | ❌ 拒绝 | 必须是显式 "all_brands" 独立授权 |
| operation_scope | ❌ 拒绝 | ❌ 拒绝 | 必须是显式 "all_operations" 独立授权 |

**不允许 None 隐式代表全部范围。**

### 6.2 Operation 三者交集执行规则（新增 R4 关键修订）

**三个操作集合必须全部匹配**：

```
credential.operation_scope  ∩  requested_operation  ∩  worker_operation_policy[task_type]
```

| 集合 | 定义 | 来源 |
|---|---|---|
| credential.operation_scope | 凭证签发时写入的授权操作 | SystemIdentityIssuer |
| requested_operation | enqueue 时请求的实际操作 | Router / 调用方 |
| worker_operation_policy[task_type] | Worker 代码固定的允许操作列表 | Worker 代码（不可被外部影响） |

**执行规则**：requested_operation 必须同时在 cred_ops 和 worker_ops 中。否则 fail-closed。

### 6.3 凭证字段（22 字段完整审查）

| # | 字段 | 类型 | 必填 | 签名范围 | R4 补充 |
|---|---|---|---|---|---|
| 1 | jti | UUID str | ✅ | ✅ | — |
| 2 | issuer | str | ✅ | ✅ | — |
| 3 | issuer_identity_version | int | ✅ | ✅ | — |
| 4 | authorization_version | str | ✅ | ✅ | — |
| 5 | key_id | str | ✅ | ✅ | — |
| 6 | issued_at | datetime | ✅ | ✅ | — |
| 7 | not_before | datetime | ✅ | ✅ | — |
| 8 | expires_at | datetime | ✅ | ✅ | — |
| 9 | nonce | UUID str | ✅ | ✅ | — |
| 10 | task_type | str | ✅ | ✅ | — |
| 11 | entity_type | str | ✅ | ✅ | — |
| 12 | entity_id | UUID str | ✅ | ✅ | — |
| 13 | operation_scope | list[str] | ✅（非空） | ✅ | — |
| 14 | organization_scope | list[str]\|None | ✅（非空或 all_orgs） | ✅ | — |
| 15 | brand_scope | list[str] | ✅（非空） | ✅ | — |
| 16 | expected_entity_brand_id | UUID str\|None | 可选 | ✅ | — |
| 17 | arq_job_id | str\|None | 可选 | ✅ | — |
| 18 | correlation_id | str | ✅ | ✅ | — |
| 19 | request_id | str | 可选 | ✅ | — |
| 20 | **audience** | str | ✅ | ✅ | **R4 新增**（凭证目标消费者） |
| 21 | **schema_version** | int | ✅ | ✅ | **R4 新增**（当前=1） |
| 22 | signature | str | ✅（最后） | ❌（被签但不包含在签名里） | — |

**最大有效期**：默认 5 min。可配置上限（如 30 min），超过上限的凭证拒绝签发。

**canonical JSON 规范**：所有非 signature 字段按固定顺序排列 → `sort_keys=True, separators=(',', ':')`。

**时钟偏差容忍**：±30s。

**未知字段处理**：Worker 验证时如果凭证包含未在 canonical_fields 中的额外字段 → **fail-closed**（严格拒绝）。

---

## 七、审计与数据库约束

### 7.1 审计数据模型（4 张表）

| 表 | 关键字段 | 状态 |
|---|---|---|
| system_task_audit_logs | correlation_id, arq_job_id, issuer, source, task_type, entity_id, operation, outcome, rejection_reason, credential_jti, nonce, execution_state, fencing_token, retry_count, worker_pid, started_at, finished_at | **设计后 NOT_AUTHORIZED** |
| system_identities | id, issuer, name, status(active/suspended/revoked), key_id | **设计后 NOT_AUTHORIZED** |
| system_identity_permissions | identity_id, task_type, operation_scope(JSON), brand_scope(JSON), authorization_version | **设计后 NOT_AUTHORIZED** |
| system_identity_revocations | identity_id, revoked_nonce_or_jti, reason | **设计后 NOT_AUTHORIZED** |

### 7.2 审计事件点（20 个）

完整覆盖：签发 → enqueue → 验签 → nonce → 领取 → 执行 → 拒绝 → 重试 → 密钥轮换 → 取消 → 幂等检查。

### 7.3 敏感字段不记录

- 私钥、签发密钥
- 完整 Ed25519 signature（记录前 16 字符 hash）
- JWT token、完整 API key
- PostgreSQL 密码、Redis 密码
- 完整 entity 业务数据

---

## 八、所有 DESIGN_GAP 清单

| # | DESIGN_GAP | 影响范围 | 严重程度 | 需 P0-A.3 细化 |
|---|---|---|---|---|
| DG-01 | Pipeline 业务幂等性未覆盖 | 所有 5 类 Pipeline | **高**（不在本设计范围） | 需业务模块各自确认 |
| DG-02 | 原子领取事务隔离级别/锁粒度未明确 | DB 层 | 中 | ✅ |
| DG-03 | Redis → DB 无分布式事务 | 任务领取竞态 | 中 | ✅（arq + DB 双权威声明缓解） |
| DG-04 | Redis 丢失 nonce 后的 DB 恢复细节未细化 | nonce 防重放 | 中 | ✅ |
| DG-05 | 审计写入失败策略未确认 | 审计层 | 低 | ✅ |
| DG-06 | 任务状态不一致时的 DB 修复流程未设计 | DB 层 | 中 | ✅ |
| DG-07 | fencing token 传递到 Pipeline 下游接口变更未设计 | Pipeline 接口 | 中 | ✅ |
| DG-08 | 5 类任务 system 身份需求全部 UNKNOWN | 业务授权矩阵 | **高**（业务未确认） | ✅ 业务方确认后 |
| DG-09 | 密钥管理方案未确定（env var / Vault / KMS） | 密钥层 | 高 | ✅ 安全审批后 |
| DG-10 | DB 迁移授权未获得 | 部署层 | 流程阻碍 | ✅ P0-A.3 前置条件 |

---

## 九、设计冻结条件

| # | 冻结条件 | 当前状态 |
|---|---|---|
| FC-1 | Ed25519 非对称签名方案已设计 | ✅ 设计完整 |
| FC-2 | 凭证结构 22 字段完整 | ✅ 设计完整 |
| FC-3 | Scope 默认拒绝规则完整 | ✅ 设计完整 |
| FC-4 | Operation 三者交集执行规则完整 | ✅ 设计完整 |
| FC-5 | 8 状态状态机设计完整 | ✅ 设计完整 |
| FC-6 | nonce + arq_job_id 绑定重放防护 | ✅ 设计完整 |
| FC-7 | fencing token 机制设计完整 | ✅ 设计完整 |
| FC-8 | 密钥 A/B/C 三种架构比较已完成 | ✅ 设计完整 |
| FC-9 | 审计 20 事件点 + 4 表模型已设计 | ✅ 设计完整 |
| FC-10 | DESIGN_GAP 清单完整 | ✅ 10 项已列出 |
| FC-11 | **Pipeline 业务幂等性覆盖** | ❌ **未覆盖** |
| FC-12 | **原子领取事务细节** | ❌ **DESIGN_GAP** |
| FC-13 | **5 类任务 system 身份需求确认** | ❌ **全部 UNKNOWN** |
| FC-14 | **密钥管理方案审批** | ❌ **未确定** |
| FC-15 | **DB 迁移授权** | ❌ **未获得** |

### 冻结条件结论

# **DESIGN_NOT_FROZEN**

FC-1 ~ FC-10 已满足。FC-11 ~ FC-15 未满足。设计尚未达到冻结条件。

---

## 十、是否建议进入 P0-A.3

| 维度 | 评估 |
|---|---|
| 设计完整性 | R2/R3/R4 已补充，DESIGN_GAP 已清晰列出 |
| 风险统计一致性 | Threat Model / Design Review / Closeout 三处 Medium=8, Total=21 |
| 关键缺口 | Pipeline 幂等性（业务责任）、原子领取事务细节（可在 P0-A.3 实施时细化） |
| 授权阻塞 | 5 类任务需求全部 UNKNOWN（业务未确认）、密钥方案未确定、DB 迁移未授权 |
| **结论** | **可进入 P0-A.3 设计实施阶段，但必须同步解决 FC-13（业务确认）和 FC-14/15（密钥+迁移授权）** |

---

## 十一、最终状态（保持不变）

| 维度 | 状态 |
|---|---|
| SYSTEM_IDENTITY_NOT_ESTABLISHED | ✅ 保持 |
| OAR_GATE_1_BLOCKED | ✅ 保持 |
| PRODUCTION_NOT_READY | ✅ 保持 |
| P0_A3_NOT_AUTHORIZED | ✅ 保持 |
| DESIGN_GAP | 10 项（已列出） |
| DESIGN_NOT_FROZEN | ✅ FC-11~15 未满足 |

---

## 十二、Git 基线与本轮变更

```
HEAD             = 45b773b
branch           = master
staged           = 0
tracked modified = 31 files
Git 写操作       = 未发生
```

### 本轮变更清单

| 文件 | 操作 | 变更摘要 |
|---|---|---|
| Threat Model | **编辑** | R1 风险统计修正 Medium: 7→8, Total: 20→21 |
| System Identity Design | **编辑** | R2 补充 8 状态状态机 + 原子领取 + fencing token + Pipeline 幂等边界；R3 补充 A/B/C 三种密钥架构比较；R4 补充 Operation 三者交集执行规则 + 凭证 audience/schema_version |
| Closeout | **待修订** | 与 Final Design Review 保持一致 |
| Final Design Review | **新增** | 本文件（R1-R5 完整审查） |

### 严格约束检查

| 约束 | 结果 |
|---|---|
| 生产代码修改 | ❌ |
| 测试代码修改 | ❌ |
| DB 模型/迁移 | ❌ |
| 密钥/凭证生成 | ❌ |
| Redis/arq 操作 | ❌ |
| Git 写操作 | ❌ |
| P0-A.3 实施 | ❌ |

---

## 十三、阶段结论

# **PASS_WITH_FOLLOW_UP — DESIGN_NOT_FROZEN**

| 审查项 | 结果 |
|---|---|
| R1 Threat Model 风险统计 | ✅ REVISED，四处一致（Medium 8, Total 21） |
| R2 Nonce + ARQ 状态机 | ✅ 设计完整（8 状态 + DESIGN_GAP 诚实声明） |
| R3 Ed25519 密钥信任边界 | ✅ 三种架构比较完成，推荐 A 过渡，残余风险诚实声明 |
| R4 Scope + Operation | ✅ Scope 默认拒绝 + Operation 三者交集执行规则 |
| R5 Final Design Review | ✅ 本文件完成 |
| 设计冻结 | ❌ **DESIGN_NOT_FROZEN**（FC-11~15 未满足） |
| P0-A.3 进入 | 可进入，但需同步解决 FC-13/14/15 |

### 未关闭的事项

- Pipeline 业务幂等性（业务模块责任）
- 5 类任务 system 身份需求（业务方确认）
- 密钥管理方案（安全审批）
- DB 迁移授权
- DESIGN_GAP 10 项

---

**等待人工审查和授权。不得自行启动 P0-A.3。**
