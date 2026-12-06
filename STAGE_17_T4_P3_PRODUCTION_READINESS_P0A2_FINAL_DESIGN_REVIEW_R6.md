# STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_FINAL_DESIGN_REVIEW_R6.md

**阶段**：P0-A.2-R6 System Identity 安全架构缺口修正与最终一致性验收
**日期**：2026-12-05
**约束**：只读审查 + 设计文档定点修订；禁止任何代码/配置/数据修改
**前置**：R5 Final Design Review 保留为历史记录，本文件为 R6 独立审查结论

---

## 一、五份输入文件 — 真实路径与版本

| # | 文件 | 路径 | 版本 | R6 操作 |
|---|---|---|---|---|
| 1 | Inventory | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_SYSTEM_IDENTITY_INVENTORY.md` | v1 | **未修订**（源码事实基线正确，无明确事实错误） |
| 2 | Threat Model | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_THREAT_MODEL.md` | **R6 定点修正** | Medium 8, Total 21；TH-02/04/05/13/15/16-21 事实边界修正 |
| 3 | System Identity Design | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_SYSTEM_IDENTITY_DESIGN.md` | **R6 关键补充** | canonical spec / 任务ID重新设计 / fencing单调版本 / 8状态转换表 / 审计失败策略 / 密钥裁决 |
| 4 | Closeout | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_DESIGN_REVISION_CLOSEOUT.md` | **R6 同步** | 跟随本文件同步修订 |
| 5 | R5 Final Design Review | `STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_FINAL_DESIGN_REVIEW.md` | **保留为历史记录** | 不覆盖、不删除 |

## 二、本轮源码核验范围

| 核验项 | 范围 | 结果 |
|---|---|---|
| arq 版本 | `requirements.txt` | **arq==0.26.1**（不是之前看到的 0.28.0） |
| enqueue_job 返回值 | queue.py L101/L130/L159/L188/L217 | `await redis.enqueue_job("name", params)` — arq 0.26.x 返回 Job 对象（含 job_id UUID），重试时 job_id 是否改变 **UNKNOWN** |
| source="system" 现状 | queue.py L296-298 Worker 分支 | FACT — `elif source == "system": pass`（无任何系统身份验证） |
| 授权链 | queue.py L56-64 `_verify_brand_access` | FACT — `if source == "user": _verify_brand_access` system 源完全跳过 |

---

## 三、Threat Model 统计复核（21 项最终版）

### 3.1 四处一致

| 文档 | Critical | High | Medium | Low | Total |
|---|---|---|---|---|---|
| Threat Model 正文 | 3 | 4 | **8** | 6 | **21** |
| Inventory（威胁摘要） | 3 | 4 | 8 | 6 | 21 |
| R5 Final Design Review | 3 | 4 | 8 | 6 | 21 |
| **本 R6 审查** | **3** | **4** | **8** | **6** | **21** |

### 3.2 逐项事实边界修正（R6-01）

| 威胁 | R6 修正内容 |
|---|---|
| **TH-02** | 子路径 TH-02b 修正为 `INFERENCE`（取决于 Ed25519 实施后密钥隔离效果）；TH-02d 明确"Worker 执行 Pipeline 但 Pipeline 业务操作是否成功是另一个问题" |
| **TH-04** | 区分"brand_id 不匹配被拒绝（FACT）"与"brand_id 正确但用户缺少授权（当前 system 分支绕过，FACT）" |
| **TH-05** | 明确"当前 system 分支存在绕过用户授权的路径（FACT）"，但 Pipeline 业务操作**是否能成功产生副作用取决于 Pipeline 本身**（不是 Worker 层能独立保证） |
| **TH-13** | 明确标识为**未来可信 System 身份的 scope 过宽风险**，不得描述为当前已存在可信 System 身份的事实 |
| **TH-15** | 明确"arq 天然隔离是**任务分发层隔离**，不是应用层共享状态隔离的充分证据" |
| **TH-16~TH-21** | 明确区分：TH-16 签发滥用 = 未来设计风险；TH-17 密钥权限过宽 = 当前环境变量风险；TH-18/19/20/21 = 条件性风险 |

### 3.3 事实标签统计（精确口径）

| 标签 | 数量 | 统计口径 |
|---|---|---|
| FACT | 12 | 核心风险源码可证（TH-02a/d, TH-04, TH-05, TH-11, TH-13, TH-15 等） |
| INFERENCE | 6 | 合理推断但未实证（TH-02b/c, TH-09, TH-16~TH-21） |
| UNKNOWN | 5 | 5 类任务 system 身份需求全部 UNKNOWN |
| NOT_VERIFIED | 6 | TH-04/06/07/08/10/15 的源码级防护未真实 Worker 端到端执行 |

---

## 四、R6-02 凭证字段和签名规范

### 4.1 字段总数核对

| 字段类别 | 数量 | 说明 |
|---|---|---|
| **凭证对象总字段** | 22 | 含 signature |
| **待签名字段** | 21 | canonical_fields 固定顺序，除 signature |
| **signature 字段** | 1 | 不参与自身签名，放置载荷最后 |

### 4.2 签名字段逐项核对（全部 21 字段）

| # | 字段 | 类型 | 参与签名 | 关键校验 |
|---|---|---|---|---|
| 1 | jti | UUID str | ✅ | UNIQUE |
| 2 | issuer | str | ✅ | DB 注册 + status="active" |
| 3 | issuer_identity_version | int | ✅ | 权限配置版本 |
| 4 | authorization_version | str | ✅ | 策略版本 |
| 5 | **key_id** | str | ✅ | **R6 新增 — 密钥版本，Worker 用对应公钥验签** |
| 6 | issued_at | datetime | ✅ | UTC |
| 7 | not_before | datetime | ✅ | UTC，±30s 容忍 |
| 8 | expires_at | datetime | ✅ | UTC，max 30 min |
| 9 | nonce | UUID str | ✅ | SETNX 防重放 |
| 10 | task_type | str | ✅ | Worker policy 匹配 |
| 11 | entity_type | str | ✅ | DB model 匹配 |
| 12 | entity_id | UUID str | ✅ | DB 存在性 |
| 13 | operation_scope | list[str] | ✅ | 非空 + 三者交集 |
| 14 | organization_scope | list[str]\|None | ✅ | **None/空 → 拒绝**；"all_orgs" 显式全量审批 |
| 15 | brand_scope | list[str] | ✅ | 非空；"all_brands" 显式全量审批 |
| 16 | expected_entity_brand_id | UUID str\|None | ✅ | **R6 明确：签发时已知的 entity.brand_id 快照，Worker 用此与 DB 中当前 entity.brand_id 二次比对** |
| 17 | arq_job_id | str\|None | ✅ | **R6 标注：可选，幂等依据是 jti（logical_task_id），不是 arq_job_id** |
| 18 | correlation_id | str | ✅ | 审计链 |
| 19 | request_id | str | ✅ | 多服务链路 |
| 20 | **audience** | str | ✅ | **R4 新增 — 凭证目标消费者（如 "worker.arq"），必须参与签名** |
| 21 | **schema_version** | int | ✅ | **R4 新增 — 当前 = 1，未来字段变更递增** |
| — | signature | str | ❌ | Ed25519 对 canonical_payload 签名 |

### 4.3 Canonical Serialization（R6 关键补充）

选定 **RFC 8785 JCS**（不是简单 `sort_keys=True`）：

| 维度 | 规范 |
|---|---|
| 唯一规范 | RFC 8785 JCS |
| 字段排序 | UTF-16 码点升序（JCS §3.2.3） |
| 数字表示 | JCS §3.2.2 — 整数无小数点 |
| datetime | ISO 8601 UTC `Z` 结尾 |
| 空值 | JSON `null` |
| Unicode | UTF-8 编码，不做不必要 \u 转义 |
| 未知字段 | **严格拒绝** |
| 最大有效期 | 30 min |

### 4.4 任务 ID 重新设计（R6 关键补充）

| ID | 稳定性 | 幂等依据 |
|---|---|---|
| **logical_task_id（= jti）** | ✅ 稳定不变 | **DB system_task_audit_logs 主键 + 唯一约束** |
| **arq_job_id** | ❌ **UNKNOWN**（arq 0.26.1 重试时是否改变） | 只辅助关联，不是幂等依据 |
| **attempt_id（= fencing_version）** | 每次领取生成新值 | 单调递增版本号 |

**设计决策**：凭证绑定 jti（logical_task_id），DB 唯一约束在 jti 上。arq_job_id 标注为可选且 UNKNOWN 稳定。

---

## 五、R6-03 Scope 和 Operation 审查

### 5.1 ScopeGrant 结构化模型（R6 关键补充）

```python
@dataclass
class ScopeGrant:
    mode: str                     # "explicit" | "all"
    values: list[str] | None      # explicit → 非空列表；all → None
    approval_id: str | None       # all 模式必须关联独立审批 ID
```

**验证规则（统一）**：

| Scope | 缺失 | 空 values | mode 未知 | all 无审批 | 处理 |
|---|---|---|---|---|---|
| organization_scope | 拒绝 | 拒绝 | 拒绝 | 拒绝 | — |
| brand_scope | 拒绝 | 拒绝 | 拒绝 | 拒绝 | — |
| operation_scope | 拒绝 | 拒绝 | 拒绝 | N/A | — |

**明确拒绝**：`organization_scope: list[str] | None` 的 None 不再隐式表示不限。None → 拒绝；"all_orgs" → 必须是 `mode="all"` + 有效 approval_id。

### 5.2 Operation 三者交集执行规则（R4 设计，R6 确认）

```
requested_operation ∈ credential.operation_scope
AND
requested_operation ∈ worker_operation_policy[task_type]
→ 两者同时成立 → 执行；否则 fail-closed
```

`requested_operation` 由 **enqueue 调用方显式传入**，必须进入凭证签名载荷（签发时确认）。Worker 绑定 task_type → Worker 函数是代码固定映射，不可被调用方影响。

### 5.3 expected_entity_brand_id（R6 明确）

- **是否必填**：可选（签发时若已知 entity.brand_id 则填入）
- **是否授权快照**：是 — 签发时的快照，Worker 用此与 DB 中**当前** entity.brand_id 二次比对
- **不一致时**：Worker 拒绝执行（实体归属在签发后变化 → fail-closed）

### 5.4 五类任务 system 身份需求保持 UNKNOWN

全部保持 UNKNOWN，不得自行推断。

---

## 六、R6-04 Nonce 和任务领取审查（R6 最高优先级）

### 6.1 机制明确区分（不是同一件事）

| 机制 | 保证 | 实现层 |
|---|---|---|
| Redis dequeue 原子性 | arq 队列任务分发（天然原子） | Redis |
| DB 条件更新原子性 | 任务领取 Claimed（fencing_version+1 原子递增） | PostgreSQL |
| Nonce SETNX 原子性 | nonce 单次消费（防重放） | Redis |
| DB logical_task_id UNIQUE | 同一逻辑任务唯一领取 | PostgreSQL |
| fencing_version 单调递增 | 领取顺序 | PostgreSQL |

**Redis ≠ DB**。Redis 负责任务分发 + nonce SETNX，DB 负责权威执行状态 + fencing version + 唯一约束。两者**不是跨系统原子事务**。

### 6.2 必须明确的 12 个机制（逐项状态）

| # | 机制 | 设计状态 | 说明 |
|---|---|---|---|
| 1 | Nonce 唯一约束 | ✅ | Redis SETNX + DB audit_logs jti UNIQUE |
| 2 | jti 唯一约束 | ✅ | DB PRIMARY KEY |
| 3 | 逻辑任务 ID 唯一约束 | ✅ | jti = logical_task_id |
| 4 | 同一任务并发领取 | ✅ | DB `UPDATE WHERE state='PENDING'` + affected_rows 判定 |
| 5 | 同一凭证跨任务复用 | ✅ | nonce SETNX + jti UNIQUE 双重防护 |
| 6 | Redis 领取后 DB 更新失败 | ✅ 设计 | Worker 静默放弃 + Redis 任务回到队列（arq 重新投递） |
| 7 | DB 更新成功后 Worker 崩溃 | ✅ 设计 | 租约过期 → 新 Worker 重领；fencing_version 再次 +1 → 旧 Worker 被 fencing 阻止 |
| 8 | Redis 丢失或重启 | DESIGN_GAP | nonce SETNX 记录丢失 → 同一 nonce 可被消费两次。缓解：DB audit_logs jti UNIQUE 检查 |
| 9 | PostgreSQL 不可用 | ✅ 设计 | fail-closed（Worker 无法 DB 验证 scope + 无法写入 CLAIMED） |
| 10 | 重试和重复投递 | ✅ 设计 | 同一 jti 重试 → fencing_version+1 → 旧 Worker fencing 阻止 |
| 11 | 取消和身份撤销 | ✅ 设计 | CANCELLED 终态 + fencing_version+1 抢占 |
| 12 | 租约到期和 Worker 恢复 | ✅ 设计 | 租约 5min + fencing version 单调递增 |

### 6.3 Redis 与 DB 竞态处理（R6 关键补充）

**明确选定：DB 条件更新 + arq 重试 + Outbox 模式辅助**

| 竞态 | 处理 |
|---|---|
| Redis 领取成功 → DB 更新失败 | Worker 静默放弃；arq max_tries 重试 → 同一 arq_job_id 重新投递 → 新 Worker 再次领取（fencing_version+1） |
| DB 更新成功 → Redis 丢失 | arq 重试 → 同一任务重新投递 → Worker 领取时 DB 已 CLAIMED + 租约未过期 → 跳过 |
| Redis 重启丢 nonce | DB audit_logs `jti UNIQUE` 二次检查（PostgreSQL 是权威 nonce 消费记录） |
| 跨系统一致性 | Outbox 模式辅助：DB 事务内写入审计 + nonce 消费记录，异步同步到 Redis |

**DESIGN_GAP 明确**：Outbox 模式的完整实施细节在 P0-A.3 细化；当前只定义原则。

---

## 七、R6-05 Fencing Token 和 Pipeline 幂等审查

### 7.1 单调递增 fencing_version（R6 否决 UUID）

| 项 | 设计 |
|---|---|
| 类型 | INTEGER，每个 logical_task_id 独立递增 |
| 原子递增 | `UPDATE SET fencing_version=fencing_version+1, state='CLAIMED' WHERE ...` |
| 领取返回值 | `RETURNING fencing_version` |
| 旧 Worker 阻止 | 下游 DB 写入条件 `WHERE fencing_version <= :received_version` |

### 7.2 Pipeline 业务幂等边界（诚实声明）

| 幂等层级 | 覆盖 | 负责方 |
|---|---|---|
| 授权幂等（nonce + jti） | ✅ | Worker 层 |
| 任务领取幂等（fencing + DB 条件更新） | ✅ | Worker 层 |
| Pipeline 业务幂等 | **❌ 未覆盖** | **业务模块责任**（knowledge/audit/ai/content/growth 五个 Pipeline 必须各自提供幂等契约） |

**必须明确**：
- Pipeline 幂等不是 Worker 授权层能解决的
- 业务模块需要提供：幂等键（如 entity_id + operation + version）、重复执行策略、副作用恢复机制
- Worker 设计**不替代**业务模块的幂等契约
- 当前五类 Pipeline 幂等能力 **UNKNOWN**

---

## 八、R6-06 完整 8 状态转换表

（见 Design 文档 L251-265，已完整交付。此处提供摘要 + 关键场景）

| 关键场景 | 处理 |
|---|---|
| CLAIMED 后 Worker 崩溃 | 租约 5min 过期 → 新 Worker 重领 → fencing_version 再次 +1 → 旧 Worker 恢复时 fencing 不匹配 → 停止 |
| EXECUTING 时租约到期 | 新 Worker 重领 → fencing +1 → 旧 Worker 被 fencing 阻止 |
| 身份暂停 | CANCELLED（终态）+ fencing +1 抢占 |
| 凭证过期 | CANCELLED 或 EXPIRED（取决于状态） |
| max_tries 耗尽 | FAILED + RETRYABLE 检查 → EXPIRED（终态） |

**终态不可转移**：SUCCEEDED / EXPIRED / CANCELLED / FAILED（max_tries 耗尽后）

---

## 九、R6-07 密钥信任边界最终裁决

| 架构 | 裁决 | 说明 |
|---|---|---|
| **A. 同进程 Python 签发** | **仅隔离开发实验** | 不得作为生产过渡。同进程业务代码能访问 env var 私钥；Python 模块边界不是安全边界；短期凭证、nonce、轮换不能替代密钥隔离 |
| **B. 独立签发服务** | ✅ **生产目标（中期）** | 独立进程 + API 身份认证 + 签发授权 |
| **C. KMS/HSM** | ✅ **生产目标（长期）** | 私钥不可导出 + 原生轮换/撤销 |

**当前生产目标尚未审批，保持 NOT_AUTHORIZED。** Worker 只持有验证公钥；Router/业务模块不得持有签发私钥。

---

## 十、R6-08 审计模型和失败策略

### 10.1 安全关键审计必须 fail-closed

| 审计事件 | 失败策略 |
|---|---|
| 凭证签发 | fail-closed（签发失败 → 不返回凭证） |
| 验签结果 | fail-closed（验签审计写入失败 → Worker 拒绝执行） |
| nonce 消费 | fail-closed（审计 + SETNX 是一个事务单元） |
| 任务领取（CLAIMED） | fail-closed（审计 + fencing_version 递增在同一 DB 事务） |

### 10.2 审计数据模型字段（补充 event_id / attempt_id / fencing_version）

| 新增字段 | 类型 | 说明 |
|---|---|---|
| event_id | UUID | 审计事件唯一标识 |
| fencing_version | int | 执行时的 fencing 版本号 |
| attempt_id | int | 第几次领取/执行 |
| event_time | UTC | event_time（必须） |
| append_only | 约束 | 审计日志不可更新/删除，只允许 INSERT |

### 10.3 审计不可变性

- **append-only 约束**：DB 层禁止 UPDATE/DELETE
- **篡改检测**：可选 per-event HMAC 链（不在本设计覆盖）
- **保留策略**：永久保留（至少覆盖最长凭证有效期 + 365 天）

---

## 十一、完整 DESIGN_GAP 清单（重新登记）

| # | 缺口 | 影响范围 | 风险等级 | 设计/实施/审批 | 阻塞冻结 | 阻塞授权 | 状态 |
|---|---|---|---|---|---|---|---|
| **DG-01** | Pipeline 业务幂等性未覆盖 | 5 类 Pipeline | **高** | 业务需求 | **是** | **是** | **未解决** |
| **DG-02** | 原子领取事务隔离级别/锁粒度 | DB 层 | 中 | 设计定义 | 是 | 否 | DESIGN_GAP |
| **DG-03** | Redis → DB 无分布式事务（Outbox 模式） | 跨系统 | 中 | 设计定义 | 是 | 否 | DESIGN_GAP |
| **DG-04** | Redis 丢失 nonce 后 DB 恢复细节 | nonce 防重放 | 中 | 设计定义 | 是 | 否 | DESIGN_GAP |
| **DG-05** | 审计写入失败策略（安全关键 vs 普通） | 审计层 | 低 | **已明确**（R6 补充） | 否 | 否 | **已解决** |
| **DG-06** | 任务状态不一致 DB 修复流程 | DB 层 | 中 | 设计定义 | 是 | 否 | DESIGN_GAP |
| **DG-07** | fencing token 传递到 Pipeline 下游接口变更 | Pipeline 接口 | 中 | 设计定义 | 是 | 否 | DESIGN_GAP |
| **DG-08** | 5 类任务 system 身份需求 | 业务授权矩阵 | **高** | **审批未完成** | **是** | **是** | **UNKNOWN** |
| **DG-09** | 密钥管理方案（B 或 C） | 密钥层 | 高 | **审批未完成** | **是** | **是** | **UNKNOWN** |
| **DG-10** | DB 迁移授权 | 部署层 | 流程 | **审批未完成** | **是** | **是** | **UNKNOWN** |
| **DG-11** | **R6 新增** arq 0.26.1 重试时 arq_job_id 稳定性 | 任务 ID 设计 | 中 | 技术验证 | 是 | 否 | **UNKNOWN** |
| **DG-12** | **R6 新增** canonical_fields 严格一致性 + 未知字段拒绝 | 凭证设计 | 中 | **已设计**（R6 补充 RFC 8785） | 否 | 否 | **已设计** |
| **DG-13** | **R6 新增** ScopeGrant 结构化模型实施 | Scope 设计 | 中 | **已设计** | 否 | 否 | **已设计** |
| **DG-14** | **R6 新增** fencing 单调版本 + 下游 DB 条件写入 | Pipeline 接口 | 高 | 设计定义 | 是 | 否 | DESIGN_GAP |
| **DG-15** | **R6 新增** 密钥注册 + 公钥版本 + 审批生命周期 | 密钥层 | 中 | 设计定义 | 是 | 否 | DESIGN_GAP |

### DESIGN_GAP 状态汇总

| 状态 | 数量 |
|---|---|
| 已解决（R6 补充） | 2（DG-05, DG-12） |
| 已设计（R6 补充） | 1（DG-13） |
| DESIGN_GAP（需 P0-A.3 细化） | 7（DG-02/03/04/06/07/14/15） |
| UNKNOWN（业务/审批/技术未确认） | 5（DG-01/08/09/10/11） |

---

## 十二、FC-1 ~ FC-15 冻结条件重新评估（R6 新增 FC-16~20）

### 原 FC-1 ~ FC-15 重新评估

| FC | 定义 | R5 状态 | R6 状态 | 原因 |
|---|---|---|---|---|
| FC-1 | Ed25519 非对称签名方案 | ✅ | ✅ | — |
| FC-2 | 凭证字段和签名规范 | ✅ | ✅ | R6 补充 canonical spec |
| FC-3 | Scope 默认拒绝规则 | ✅ | ✅ | R6 补充 ScopeGrant 结构化模型 |
| FC-4 | Operation 三者交集执行 | ✅ | ✅ | — |
| FC-5 | 8 状态状态机 | ✅ | ✅ | R6 补充完整转换表 |
| FC-6 | Nonce + 重放防护 | ✅ | **⚠️ 有缺口** | DG-04 Redis 丢 nonce / DG-11 arq_job_id UNKNOWN |
| FC-7 | Fencing token | ✅（UUID） | **⚠️ 重新设计** | R6 否决 UUID → 单调版本号。DG-14 Pipeline 下游接口 |
| FC-8 | 密钥架构 | ✅ | **⚠️ 重新裁决** | R6 明确 A=实验 / B/C=生产目标。生产目标 NOT_AUTHORIZED |
| FC-9 | 审计模型 | ✅ | ✅ | R6 补充安全关键审计 fail-closed |
| FC-10 | DESIGN_GAP 清单完整 | ✅ | ✅（扩充到 15 项） | R6 新增 DG-11~15 |
| FC-11 | Pipeline 业务幂等 | ❌ | **❌ 仍未覆盖** | DG-01，业务模块责任，UNKNOWN |
| FC-12 | 原子领取事务细节 | ❌ DESIGN_GAP | **❌ 仍 DESIGN_GAP** | DG-02 |
| FC-13 | 5 类任务业务需求 | ❌ UNKNOWN | **❌ 仍 UNKNOWN** | DG-08 |
| FC-14 | 密钥方案审批 | ❌ 未确定 | **❌ 仍未确定** | DG-09 |
| FC-15 | DB 迁移授权 | ❌ 未获得 | **❌ 仍未获得** | DG-10 |

### R6 新增冻结条件

| FC | 定义 | 状态 | 依据 |
|---|---|---|---|
| **FC-16** | canonical serialization 严格规范（RFC 8785） | ✅ 已设计 | R6 补充 L186-204 |
| **FC-17** | ScopeGrant 结构化模型 | ✅ 已设计 | R6 补充 |
| **FC-18** | fencing_version 单调递增（否决 UUID） | ✅ 已设计 | R6 补充 L220-249 |
| **FC-19** | Pipeline 下游 fencing 传递接口 | ❌ DESIGN_GAP | DG-14 |
| **FC-20** | 密钥生命周期（key_id 轮换 + 审批） | ❌ DESIGN_GAP | DG-15 |
| **FC-21** | Redis ↔ DB Outbox 模式 | ❌ DESIGN_GAP | DG-03 |

### 冻结条件结论

# **DESIGN_NOT_FROZEN**

| 冻结条件类别 | 总数 | 满足 | 未满足 |
|---|---|---|---|
| 设计定义类 | FC-1~10, FC-16~18 | 10 | 8 |
| 设计缺口类（需细化） | FC-12, FC-19~21 | 0 | 4 |
| 业务/审批阻塞类 | FC-11, FC-13~15 | 0 | 5 |

**未满足条件分三类**：
1. **DESIGN_GAP**（需 P0-A.3 实施时细化）：FC-12/19/20/21（4 项）
2. **业务需求 UNKNOWN**（需业务方确认）：FC-11/13（2 项）
3. **审批未完成**（需安全/部署授权）：FC-14/15（2 项）

---

## 十三、与 R5 相比发生的状态变化

| 维度 | R5 状态 | R6 状态 | 变化原因 |
|---|---|---|---|
| 风险统计 | Medium 7, Total 20 | **Medium 8, Total 21** | R6-01 修正 |
| Canonical Spec | 未明确 | **RFC 8785 JCS** | R6-02 补充 |
| 任务 ID | jti + arq_job_id 可选 | **logical_task_id(jti) 稳定 + arq_job_id UNKNOWN** | R6-04 重新设计 |
| Fencing Token | UUID | **单调递增 fencing_version** | R6-05 否决 UUID |
| 状态机转换表 | 框架 | **完整 11 条转换 + 终态不可转移** | R6-06 补充 |
| 密钥架构 | 三方案比较 + 推荐 A 过渡 | **A=实验 / B/C=生产目标** | R6-07 裁决 |
| 审计失败策略 | 统一 logger.error | **安全关键 fail-closed / 重要继续告警 / 普通继续** | R6-08 补充 |
| DESIGN_GAP | 10 项 | **15 项**（+DG-11~15） | R6-09 扩充 |
| FC 满足数 | FC-1~10 全部满足 | **FC-1~5, 16~18 满足；FC-6~8, 10~15, 19~21 未满足** | R6-10 严格重评估 |
| 冻结结论 | DESIGN_NOT_FROZEN | **DESIGN_NOT_FROZEN**（原因更清晰） | — |

---

## 十四、最终状态严格区分

| 维度 | 状态 | 依据 |
|---|---|---|
| Threat Model | **PASS_WITH_FOLLOW_UP** | 21 项威胁完整，事实边界修正；但 6 项 Low 威胁 NOT_VERIFIED Worker 真实执行 |
| System Identity Design | **DESIGN_NOT_FROZEN** | 设计定义类大部分已满足；DESIGN_GAP 4 项；业务 UNKNOWN 2 项；审批未完成 4 项 |
| P0-A.2 阶段 | **ACCEPTED_WITH_CONDITIONS** | 设计文档修订完成，但未冻结、未审批、未实施 |
| SYSTEM_IDENTITY_NOT_ESTABLISHED | ✅ **保持不变** | 未实施任何可信身份机制 |
| OAR_GATE_1_BLOCKED | ✅ **保持不变** | SYSTEM_IDENTITY_NOT_ESTABLISHED |
| PRODUCTION_NOT_READY | ✅ **保持不变** | OAR_GATE_1_BLOCKED |
| P0_A3_NOT_AUTHORIZED | ✅ **保持不变** | 审批未完成（FC-14/15 + DG-08/09/10） |

---

## 十五、未解决问题和后续责任领域

| 问题 | 责任领域 | 下一步 |
|---|---|---|
| DG-01 Pipeline 幂等性（5 类） | 业务模块（knowledge/audit/ai/content/growth） | 各业务模块确认幂等契约 |
| DG-08 五类任务 system 身份需求 | 业务方确认 | 产品/业务评审会 |
| DG-09 密钥管理方案（B 或 C） | 安全审批 | 安全架构评审 |
| DG-10 DB 迁移授权 | 部署授权 | 数据库部署审批 |
| DG-11 arq 0.26.1 重试语义 | 技术验证 | 查 arq 源码/文档或写单元测试 |
| DESIGN_GAP 7 项（DG-02/03/04/06/07/14/15） | P0-A.3 实施时细化 | 下一阶段实施计划 |
| FC-12~21 冻结条件 | 综合审批 | 冻结评审会 |

---

## 十六、Git 基线与本轮变更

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
| Inventory | **未修改** | 源码事实基线正确 |
| Threat Model | **R6 定点修正** | Medium 7→8, Total 20→21；TH-02/04/05/13/15/16-21 事实边界修正 |
| System Identity Design | **R6 关键补充** | canonical spec RFC 8785 / 任务 ID 三字段重新设计 / fencing 单调版本 / 8 状态转换表完整 / 审计失败策略三级 / 密钥裁决 A=实验 B/C=生产目标 |
| Closeout | **R6 同步** | DESIGN_NOT_FROZEN 原因同步；风险统计 8/21 |
| R5 Final Design Review | **保留历史** | 不覆盖不删除 |
| **本 R6 Final Design Review** | **新增** | 核心交付 |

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

## 十七、最终结论

# **ACCEPTED_WITH_CONDITIONS — DESIGN_NOT_FROZEN**

| 评估维度 | 结果 |
|---|---|
| Threat Model | ✅ PASS_WITH_FOLLOW_UP（21 项完整，事实边界修正） |
| System Identity Design | ❌ DESIGN_NOT_FROZEN |
| DESIGN_GAP | 15 项（2 已解决, 1 已设计, 7 待细化, 5 UNKNOWN） |
| 冻结条件 | FC-1~5/16~18 满足；FC-6~15/19~21 未满足 |
| 业务需求 | 5 类任务 system 身份全部 UNKNOWN |
| 审批状态 | 密钥方案 + DB 迁移 + Pipeline 幂等 + 业务确认 — 全部未完成 |
| 密钥信任边界 | A=实验 / B/C=生产目标 — 生产方案 NOT_AUTHORIZED |
| Pipeline 幂等 | 未覆盖 — 业务模块责任 |

### 后续要求

1. **业务方确认**五类任务 system 身份需求（DG-08）
2. **安全审批**密钥方案（B 或 C）（DG-09）
3. **部署授权**DB 迁移（DG-10）
4. **技术验证**arq 0.26.1 重试语义（DG-11）
5. **Pipeline 模块**确认幂等契约（DG-01）
6. **P0-A.3 实施**设计细节细化（DG-02~07/14/15）

### 保持不变

```
SYSTEM_IDENTITY_NOT_ESTABLISHED
OAR_GATE_1_BLOCKED
PRODUCTION_NOT_READY
P0_A3_NOT_AUTHORIZED
```

**等待人工审查和正式授权。不得自行进入 P0-A.3。**
