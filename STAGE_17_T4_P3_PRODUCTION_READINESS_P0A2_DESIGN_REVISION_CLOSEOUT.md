# STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_DESIGN_REVISION_CLOSEOUT.md

**阶段**：P0-A.2 System Identity 设计修订与收尾
**日期**：2026-12-05
**约束**：纯文档修订，不修改任何代码/配置/数据

---

## 一、输入文档清单

| 文件 | 状态 | 说明 |
|---|---|---|
| SYSTEM_IDENTITY_INVENTORY.md | ✅ 已修订 | A1-A4 完整调查，源码路径精确 |
| THREAT_MODEL.md | ✅ 已修订 | TH-01~TH-21（新增 6 项），修正风险统计，增加 FACT/INFERENCE/NOT_VERIFIED 标签 |
| SYSTEM_IDENTITY_DESIGN.md | ✅ 已修订 | Ed25519 非对称签名 + scope 默认拒绝 + nonce/重试 + 20 点审计 + 全部 NOT_AUTHORIZED |

### 未找到文件（NOT_FOUND）

| 文件 | 状态 |
|---|---|
| STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_IMPLEMENTATION_PLAN.md | **NOT_FOUND** |
| STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_FINAL_REPORT.md | **NOT_FOUND** |
| 任何其他独立 P0-A.2 阶段汇总报告 | **NOT_FOUND** |

**如实登记，不得推定其存在或伪造。**

---

## 二、Threat Model 修订内容

### R3.1 风险统计修正

| 风险等级 | 数量 | 威胁编号 | 说明 |
|---|---|---|---|
| **Critical** | 3 | TH-02, TH-05, TH-13 | 全部 FACT 可达 |
| **High** | 4 | TH-01, TH-11, TH-12, TH-17 | 新增 TH-17 密钥权限过宽 |
| **Medium** | 7 | TH-03, TH-09, TH-14, TH-16, TH-18, TH-19, TH-20, TH-21 | 新增 TH-16/18-21 签发/撤销/密钥 |
| **Low** | 6 | TH-04, TH-06, TH-07, TH-08, TH-10, TH-15 | 源码级防护存在，但**全部 NOT_VERIFIED 真实 Worker 执行** |
| **总计** | **20** | TH-01~TH-21 | 原 15 + 新增 6（TH-02 拆为 TH-02a~d + TH-16~TH-21） |

### R3.2 TH-02 细分四种子路径

| 子路径 | 可达性 | 影响 |
|---|---|---|
| TH-02a 内部代码能调用 system enqueue | FACT | 绕过 user 授权 |
| TH-02b 内部代码能伪造凭证（设计后） | NOT_VERIFIED | 取决于非对称签名是否实施 |
| TH-02c 内部代码能访问其他品牌 | INFERENCE | 需先知道目标 entity_id |
| TH-02d 内部代码能执行本品牌未授权操作 | FACT | 绕过 user 授权，执行本品牌但未经用户意图的任务 |

### R3.3 TH-05 vs TH-13 明确区分

| 威胁 | 本质 |
|---|---|
| TH-05 | 无权限调用方**利用 system 分支**执行（调用方本身无权限） |
| TH-13 | **可信 system 身份自身**缺乏 scope 约束（身份已可信但 scope 过宽） |

### R3.4 已防护威胁的 NOT_VERIFIED 声明

以下威胁的"已防护"是**源码级可证**，但**未真实 Worker 端到端执行验证**：
- TH-04 伪造 brand_id
- TH-06 实体归属变化
- TH-07 用户权限撤销
- TH-08 用户禁用
- TH-10 旧格式任务
- TH-15 并发隔离

**不得将源码级防护写成真实端到端 PASS。**

### R3.5 新增签发权限威胁（TH-16~TH-21）

| 威胁 | 内容 |
|---|---|
| TH-16 | 签发权限被普通业务模块滥用 |
| TH-17 | 签名密钥读取权限过宽 |
| TH-18 | system 身份被暂停后已入队任务仍执行 |
| TH-19 | 授权范围收窄后已入队任务仍执行 |
| TH-20 | 正在执行的长任务无法及时取消 |
| TH-21 | Redis 重启后 nonce 状态不一致 |

### R3.6 事实标签（每项结论已标记）

| 标签 | 含义 |
|---|---|
| **FACT** | 从源码或测试脚本直接可证的事实 |
| **INFERENCE** | 合理推断但未实证的结论 |
| **UNKNOWN** | 无法从现有证据确定 |
| **NOT_VERIFIED** | 源码路径存在但未真实端到端执行 |

---

## 三、System Identity Design 修订内容

### R4.1 非对称签名（关键修订）

| 维度 | 原方案 | 修订后 |
|---|---|---|
| 算法 | HMAC-SHA256 对称（签发和验证用同一密钥） | **Ed25519 非对称** |
| 签发方持密钥 | 持有共享签名密钥 | 持有私钥（仅 SystemIdentityIssuer） |
| Worker 持密钥 | 持有共享签名密钥 | **只持有验证公钥** |
| Router/业务模块 | 持有共享签名密钥 | **不得持有任何密钥** |
| 密钥轮换 | authorization_version 版本化 | key_id 字段 + Worker 支持多把公钥并行 |
| 残余风险 | 进程内所有代码可持密钥 | env var 私钥可被进程内任意代码读取（残余风险） |

**诚实声明残余风险**：Python 架构无法阻止同进程代码 import 签发函数；env var 密钥可被进程内任意代码读取。

### R4.2 nonce 与 ARQ 重试冲突解决

| 场景 | 解决方案 |
|---|---|
| 合法重试不被误判为重放 | 凭证绑定 `arq_job_id`；同一凭证 + 同一 arq_job_id 的重试合法；不同任务用同一 nonce → 重放拒绝 |
| Worker 崩溃后恢复 | SETNX 前崩溃 → 正常消费；SETNX 后崩溃 → 合法重试 |
| Redis 重启丢 nonce | **DB 持久化** system_task_audit_logs（correlation_id + arq_job_id + execution_state 幂等检查） |
| Redis 不可用 | fail-closed（Redis 成为认证基础设施） |

### R4.3 Scope 默认拒绝

**三条铁律**：
1. 缺失 scope → 拒绝
2. 空 scope（None 或 []）→ 拒绝
3. 显式全量授权必须是独立审批类型（"all_orgs"/"all_brands"/"all_operations" 不是默认值）

### R4.4 operation_scope 绑定真实操作

- task_type → Worker 函数固定映射
- Worker 定义允许的 operation 列表
- 凭证 operation 必须完全匹配
- 未知 task_type / 未知 operation → fail-closed

### R4.5 凭证结构（20 字段）

新增字段（原 12 → 20）：
- jti（credential_id）
- issuer_identity_version
- key_id（密钥轮换）
- not_before
- arq_job_id（防跨任务复用）
- request_id

### R4.6 任务类型全部 UNKNOWN

五类任务的 system 身份需求**全部保持 UNKNOWN**。设计示例中的候选身份名称不代表已授权或已注册。

### R4.7 审计链（20 事件点）

完整覆盖签发 → 入队 → 验签 → nonce → 执行 → 拒绝 → 重试 → 密钥轮换 → 取消 → 幂等检查。敏感字段清单完整（私钥、签名密钥、完整 JWT、密码、完整业务数据 — 全部不记录）。

---

## 四、风险统计（最终 — R5 校正）

| 维度 | 数量 | 威胁编号 |
|---|---|---|
| Critical 威胁 | 3 | TH-02, TH-05, TH-13 |
| High 威胁 | 4 | TH-01, TH-11, TH-12, TH-17 |
| Medium 威胁 | **8** | TH-03, TH-09, TH-14, TH-16, TH-18, TH-19, TH-20, TH-21 |
| Low 威胁（源码级防护，NOT_VERIFIED 真实执行） | 6 | TH-04, TH-06, TH-07, TH-08, TH-10, TH-15 |
| **总计** | **21** | TH-01~TH-21（TH-02a~d 为子路径，不重复计数） |
| FACT 结论 | ~12 | 核心风险源码可证 |
| INFERENCE 结论 | ~6 | 合理推断但未实证 |
| UNKNOWN 结论 | 5 | 5 类任务 system 身份需求全部 UNKNOWN |
| NOT_VERIFIED 结论 | 6 | Low 威胁的 Worker 真实执行验证 |

---

## 五、设计残余风险

| # | 残余风险 | 缓解 |
|---|---|---|
| R1 | Python 无法阻止同进程 import 签发函数 | DB 级 issuer 注册 + 权限检查 |
| R2 | env var 密钥可被进程内任意代码读取 | 短期凭证 + nonce + 撤销 + 轮换；根治：密钥管理服务 |
| R3 | Pipeline 幂等性 | nonce 重试保护 Worker 授权层，pipeline 本身非幂等不在本设计覆盖 |
| R4 | Redis 不可用时 fail-closed | Redis 成为认证基础设施 |
| R5 | 长任务撤销 | 不在本设计覆盖 |
| R6 | 业务需求全部 UNKNOWN | 需业务方确认 |

---

## 六、未来实施前置条件（全部未满足）

| # | 前置条件 | 当前状态 |
|---|---|---|
| 1 | 业务方确认五类任务的 system 身份需求 | ❌ 全部 UNKNOWN |
| 2 | 安全审批通过 Ed25519 非对称签名方案 | ❌ |
| 3 | 密钥管理方案确定（env var / Vault / KMS） | ❌ |
| 4 | system_identities 注册审批流程建立 | ❌ |
| 5 | DB 迁移授权 | ❌ |
| 6 | 真实 PostgreSQL 密码恢复 | ❌ |
| 7 | P0-A.3 实施阶段正式授权 | ❌ |

---

## 七、Git 状态与本轮变更

### Git 基线（未变）

```
HEAD             = 45b773b
branch           = master
staged           = 0
tracked modified = 31 files
untracked        = 192 + 本轮 3 份修订文档 + 本 closeout
Git 写操作       = 未发生
```

### 本轮变更清单

| 文件 | 操作 | 变更摘要 |
|---|---|---|
| SYSTEM_IDENTITY_INVENTORY.md | **保持** | A1-A4 完整调查，源码路径精确 |
| THREAT_MODEL.md | **编辑** | 修订风险统计（15→20）+ TH-02 细分 + TH-05/TH-13 区分 + 新增 TH-16~TH-21 + FACT/INFERENCE/NOT_VERIFIED 标签 |
| SYSTEM_IDENTITY_DESIGN.md | **重写** | C2 Ed25519 非对称签名 + C3 凭证 20 字段 + scope 默认拒绝 + C4 operation 绑定 + C5 nonce/重试 + D 20 点审计 + E 全部 NOT_AUTHORIZED |
| DESIGN_REVISION_CLOSEOUT.md | **新增** | 本文件 |

---

## 八、严格约束检查

| 约束 | 结果 |
|---|---|
| 生产代码修改 | ❌ 未发生 |
| 测试代码修改 | ❌ 未发生 |
| DB 模型/迁移 | ❌ 未发生 |
| 密钥/凭证生成 | ❌ 未发生（纯设计） |
| Redis/arq 操作 | ❌ 未发生 |
| RBAC/RLS/Secret 修改 | ❌ 未发生 |
| Git 写操作 | ❌ 未发生 |
| P0-A.3 实施 | ❌ 未启动 |
| NOT_VERIFIED/BLOCKED 改写 | ❌ 未发生 |
| UNKNOWN 推断为已批准 | ❌ 未发生（5 类任务保持 UNKNOWN） |
| 剩余报告伪造 | ❌ 未发生（3 份 NOT_FOUND 如实登记） |

---

## 九、阶段结论

# **PASS_WITH_FOLLOW_UP — DESIGN_NOT_FROZEN**

### 可接受部分

- ✅ Threat Model 修订：风险统计修正（Critical 3 / High 4 / **Medium 8** / Low 6 / **Total 21**）、TH-02 细分、TH-05/TH-13 区分、新增 TH-16~TH-21 签发权限威胁、所有结论标记 FACT/INFERENCE/NOT_VERIFIED
- ✅ Design 修订：Ed25519 非对称签名、A/B/C 三种密钥架构比较、8 状态状态机 + fencing token、Pipeline 业务幂等边界诚实声明、Operation 三者交集执行规则、凭证 22 字段（含 audience/schema_version）、scope 默认拒绝、nonce+重试、20 点审计链、残余风险诚实声明
- ✅ Final Design Review 新增（R1-R5 完整审查，DESIGN_GAP 10 项列出，冻结条件 FC-1~15 检查）
- ✅ NOT_FOUND 文件如实登记
- ✅ 全部 NOT_AUTHORIZED 正确标记
- ✅ 严格约束全部遵守

### FOLLOW_UP 遗留（DESIGN_NOT_FROZEN 原因）

| 遗留 | 状态 | 冻结条件 |
|---|---|---|
| **Pipeline 业务幂等性** | ❌ 未覆盖 | FC-11 |
| **原子领取事务细节** | ❌ DESIGN_GAP | FC-12 |
| **5 类任务 system 身份需求** | ❌ 全部 UNKNOWN（需业务方确认） | FC-13 |
| **密钥管理方案** | ❌ 未确定 | FC-14 |
| **DB 迁移授权** | ❌ 未获得 | FC-15 |
| DESIGN_GAP 清单 | 10 项（见 Final Design Review 第八节） | P0-A.3 实施时细化 |
| SYSTEM_IDENTITY_NOT_ESTABLISHED | 保持 | — |
| OAR Gate 1 | BLOCKED | — |
| Production Readiness | NOT_READY | — |
| P0-A.3 实施 | **未授权** | — |

### DESIGN_NOT_FROZEN 说明

**R6 审查后，冻结条件缺口明确为三类**（详见 R6 Final Design Review 第十二节）：

1. **业务需求 UNKNOWN**（需业务方确认）：
   - FC-11 Pipeline 幂等（DG-01，业务模块责任）
   - FC-13 5 类任务 system 身份需求（DG-08）
2. **审批未完成**（需安全/部署授权）：
   - FC-14 密钥方案（DG-09，生产目标 B 或 C）
   - FC-15 DB 迁移授权（DG-10）
3. **DESIGN_GAP**（需 P0-A.3 细化）：
   - FC-12 原子领取事务细节（DG-02）
   - FC-19 Pipeline 下游 fencing 传递接口（DG-14）
   - FC-20 密钥生命周期（DG-15）
   - FC-21 Redis ↔ DB Outbox 模式（DG-03）

**R6 新增关键补充**：
- 密钥裁决：A=仅隔离开发实验 / B=生产目标（中期） / C=生产目标（长期）
- Fencing Token：否决 UUID → 单调递增 fencing_version（整数）
- Canonical Serialization：选定 RFC 8785 JCS
- Pipeline 业务幂等：诚实声明（Worker 层不覆盖，业务模块责任）
- DESIGN_GAP 扩充到 15 项（DG-11~15 R6 新增）
- arq 版本确认 0.26.1；重试语义 UNKNOWN（DG-11）

**设计文档可作为 P0-A.3 实施基础，但尚未达到冻结条件。**

**详见 Final Design Review 第十二节冻结条件、第九节 DESIGN_GAP 清单。**

### 本轮只做了什么

- 设计文档修订（Threat Model + System Identity Design）
- 证据收尾报告（本文件）

### 本轮没做什么

- ❌ 没有修改任何生产代码或测试代码
- ❌ 没有创建任何密钥、凭证、系统身份或数据库表
- ❌ 没有修改 Redis 或 arq 配置
- ❌ 没有实施任何系统身份
- ❌ 没有完成真实 Worker E2E 验证
- ❌ 没有解除 OAR Gate 1
- ❌ 没有宣布生产就绪
- ❌ 没有启动 P0-A.3

### 停止声明

P0-A.2 设计修订阶段完成。下一阶段需要另行授权（P0-A.3 实施）。

**等待人工审查和授权。**
