# P0A2_R8_FINAL_GOVERNANCE_MATRIX.md

**阶段**：P0-A.2-R8 Final Governance Defect Targeted Reconciliation
**日期**：2026-12-06
**性质**：唯一权威状态矩阵（FC + DG + EV-EXT + BIZ + SEC + DB + Threat + 决策依赖 + 授权语义）
**Git 基线**：HEAD = 45b773ba0f0733ca12df2576ddf35191796b83b6
**R7→R8 修订原因**：九项治理缺陷定点校正（R8-01~R8-09），消除依赖循环、校正授权语义、补全关闭条件

---

## 一、FC-1～FC-21 完整矩阵（R8 修订后）

| FC | 定义 | 当前状态 | 证据文件 | 事实等级 | 责任领域 | 前置依赖 | 阻塞等级 | 关闭条件（R8 重写） | 允许下一步 | 禁止事项 |
|---|---|---|---|---|---|---|---|---|---|---|
| FC-1 | Ed25519 非对称签名 | ✅ 满足 | SYS_ID_DESIGN | FACT | 技术 | — | — | 设计明确 | 实现 sign/verify | 生成真实密钥 |
| FC-2 | 凭证字段和签名规范 | ✅ 满足 | FINAL_DESIGN_REVIEW_R6 | FACT | 技术 | — | — | RFC 8785 + 21 canonical_fields | 实现 canonical | 自定义 canonical |
| FC-3 | Scope 默认拒绝 | ✅ 满足 | SYS_ID_DESIGN | FACT | 技术 | — | — | ScopeGrant 结构化 + None/空 → fail-closed | 实现 Scope 校验 | scope 宽松匹配 |
| FC-4 | Operation 三交集 | ✅ 满足 | SYS_ID_DESIGN | FACT | 技术 | — | — | cred_ops ∩ requested ∩ worker_ops | 实现交集计算 | 任一通过即放行 |
| FC-5 | 8 状态状态机 | ✅ 满足 | SYS_ID_DESIGN | FACT | 技术 | — | — | 完整转换表 | 实现状态转换 | 跳过状态 |
| FC-6 | Nonce + 重放防护 | ⚠️ DESIGN_GAP | SYS_ID_DESIGN | FACT(设计)/UNKNOWN(恢复) | 技术 | — | CONDITIONAL | DG-04 Redis 丢失恢复设计 | 设计 nonce 恢复 | 无恢复机制实施 |
| FC-7 | Fencing token | ⚠️ DESIGN_GAP | SYS_ID_DESIGN | FACT(设计)/UNKNOWN(接口) | 技术 | FC-19 | HARD | DG-07 下游 Pipeline 接口设计 | 设计 claim SQL + 下游接口 | 跳过 fencing |
| FC-8 | 密钥架构 | ❌ NOT_AUTHORIZED | R6_SECURITY_STATUS | INFERENCE(倾向)/NOT_FOUND(批准) | SO | FC-14 | HARD | SO 批准 B 或 C | 等待安全审批 | 自行选择实施 |
| FC-9 | 审计模型 | ⚠️ 部分满足 | SYS_ID_DESIGN | FACT(设计)/UNKNOWN(DB) | 技术+DB | FC-15 | CONDITIONAL | DG-10 DB 授权 | 设计审计表 | 跳过审计上 Worker |
| FC-10 | DESIGN_GAP 清单完整 | ✅ 满足 | R6_AUTH_STATUS_MATRIX | FACT | 技术 | — | — | 15 项完整 | DG 逐项关闭 | 遗漏 DG |
| FC-11 | Pipeline 业务幂等 | ❌ UNKNOWN | R6_PIPELINE_AUDIT | FACT(审计)/UNKNOWN(业务决策) | 业务+技术 | BIZ-02 | HARD | **三阶段关闭**：DG-01 PHASE-2（设计审批）完成（PHASE-1=业务确认，PHASE-3=代码实施+测试） | 幂等方案锁定 | 跳过幂等上 System Identity |
| FC-12 | 原子领取事务细节 | ⚠️ DESIGN_GAP | SYS_ID_DESIGN | FACT(需求)/UNKNOWN(细节) | 技术 | — | HARD | DG-02 claim SQL 细化 | 设计 claim 完整事务 | 无锁事务 claim |
| FC-13 | 五类任务业务需求 | ❌ UNKNOWN | R6_BIZ_REQUIREMENTS | FACT(源码)/UNKNOWN(业务决策) | 业务负责人 | — | HARD | D-KNOWLEDGE~GROWTH 签署 | System Identity 范围确定 | 替业务方决定 |
| FC-14 | 密钥方案审批 | ❌ NOT_AUTHORIZED | R6_SECURITY_STATUS | NOT_FOUND(批准) | SO | — | HARD | SO 书面批准 B 或 C | 密钥生命周期设计 | 自行签发凭证 |
| FC-15 | DB 迁移授权 | ❌ NOT_AUTHORIZED | R6_SECURITY_STATUS | NOT_FOUND(审批)/UNKNOWN(依赖) | DBA/DBO | EV-EXT-01~06A + DB-05 | HARD | **三层独立授权**：(a) 创建 Alembic 0014 迁移脚本（DG-02 + DG-14 设计完成后）(b) dev/staging 隔离环境执行迁移（DB-06 连接可用）(c) 生产环境执行迁移（Gate-1 + 备份/回滚/窗口/负责人全部签署） | 4 张表 DDL 评审 + (a) | 在生产执行任何迁移 |
| FC-16 | Canonical Serialization | ✅ 满足 | FINAL_DESIGN_REVIEW_R6 | FACT | 技术 | — | — | RFC 8785 库引入 | 实现签名序列化 | 手写 canonical |
| FC-17 | ScopeGrant 结构化 | ✅ 满足 | SYS_ID_DESIGN | FACT | 技术 | — | — | model + fail-closed | 实现类 | 用字符串 scope |
| FC-18 | fencing_version 单调递增 | ✅ 满足 | SYS_ID_DESIGN | FACT | 技术 | FC-7 | CONDITIONAL | 整数递增 SQL | 实现 claim 递增 | 用 UUID |
| FC-19 | Pipeline 下游 fencing 接口 | ❌ DESIGN_GAP | R6_DESIGN_GAP_MATRIX | UNKNOWN | 技术+业务 | FC-7 + BIZ-03 | HARD | DG-07 设计 + BIZ-03 签署 | Pipeline 接口设计 | 不做 fencing 上 Pipeline |
| FC-20 | 密钥生命周期 | ❌ DESIGN_GAP | R6_DESIGN_GAP_MATRIX | UNKNOWN | 技术+SO | FC-14 | CONDITIONAL | DG-15 设计 + SO 审批 | 生命周期设计 | 一次性密钥无轮换 |
| FC-21 | Redis ↔ DB Outbox | ❌ DESIGN_GAP | R6_DESIGN_GAP_MATRIX | UNKNOWN | 技术 | — | CONDITIONAL | DG-03 Outbox 设计（ISSUE-05 方向确认后） | 设计数据流方向 | 无一致性补偿直接上 |

### FC 状态统计

| 状态 | 数量 | 编号 |
|---|---|---|
| ✅ 满足 | 9 | FC-1/2/3/4/5/10/16/17/18 |
| ⚠️ DESIGN_GAP | 7 | FC-6/7/9/12/19/20/21 |
| ❌ NOT_AUTHORIZED | 3 | FC-8/14/15 |
| ❌ UNKNOWN | 2 | FC-11/13 |
| **总计** | **21** | |

---

## 二、DG-01～DG-15 完整矩阵（R8 修订后）

### DG-01 Pipeline 幂等性 — **三阶段拆分（R8-02）**

| 阶段 | 内容 | 当前状态 | 关闭条件 | 依赖 | 阻塞 P0-A.3 |
|---|---|---|---|---|---|
| **DG-01-PHASE-1** | 业务决策确认：P-IDEM-01~08 签署 | **BUSINESS_CONFIRMATION_REQUIRED** | 8 项业务决策（配额闸门、唯一约束、重复执行恢复、补偿策略） | BIZ-01（范围确定） | ✅ 必须先于设计 |
| **DG-01-PHASE-2** | 幂等性技术设计审批 | **DESIGN_REQUIRED** | 5 类 Pipeline 幂等方案（L2+L3 分离、ProviderError 闸门、重试语义、成本上限、补偿策略） | PHASE-1 | ✅ 必须先于实施 |
| **DG-01-PHASE-3** | 幂等性代码实施 + 测试验收 | NOT_STARTED | Pipeline 代码改造 + E2E 测试通过 + 文档更新 | PHASE-2 | ✅ 必须先于 System Identity 生产启用 |

**语义区分（R8-02 明确）**：
- **L1 身份与授权幂等**：Worker 层 nonce + jti claim — System Identity 层负责（与 Pipeline 幂等独立）
- **L2 Worker → Pipeline 调用幂等**：同一任务 Worker 层调用 Pipeline 两次时 Pipeline 内部能否安全处理（delete+rebuild / 唯一约束 / 显式 idempotency_key）
- **L3 Pipeline → 外部副作用幂等**：外部 API/HTTP/文件写入是否有唯一锚点（LLM/Embedding quota 消耗是否可去重、目标网站 HTTP 是否被 crawl delay 拦截）
- **版本历史追加**（ContentVersion、TaskLog、审计日志）：属于预期业务行为，不视为"重复副作用"
- **日志追加**：同样属于预期审计行为
- **资源消耗重复**（LLM/Embedding token、crawl request）：需要成本上限闸门，不要求 exactly-once
- **真实业务副作用**（目标网站被重复 crawl 触发封禁、外部 API 创建重复记录）：必须有幂等保护

**所有 P-IDEM-01~08 必须由有权业务负责人正式签署**。技术代理不得代签。

### DG-02～DG-15（R7 原文 + R8 定点修订标注）

| DG | 缺口 | 对应 FC | 当前状态 | 关闭条件 | 依赖 | 阻塞 P0-A.3 | R8 修订 |
|---|---|---|---|---|---|---|---|
| DG-02 | 原子领取事务细节 | FC-12 | **DESIGN_REQUIRED** | claim SQL（隔离级别 + 锁粒度 + 索引 + 超时 + claim 失败重试） | — | ✅ HARD | — |
| DG-03 | Redis ↔ DB Outbox 方向确认 | FC-21 | **DESIGN_REQUIRED + OPEN_ISSUE(ISSUE-05)** | Outbox 数据流方向（DB→Redis vs Redis→DB）+ 补偿机制 + 对账 cron | — | ❌ | — |
| DG-04 | Redis 丢失 nonce 恢复 | FC-6 | **DESIGN_REQUIRED** | nonce key 方案（ISSUE-01）+ 恢复流程 | DG-03 | ❌ | — |
| DG-05 | 审计写入失败策略 | — | ✅ **READY_FOR_IMPLEMENTATION_REVIEW** | 三级策略已设计 + 告警渠道 | — | — | — |
| DG-06 | 任务状态不一致 DB 对账 | FC-21 | **DESIGN_REQUIRED** | 对账 cron + 超时阈值 + 自动修复闸门 + 失败状态设计 | — | ❌ | — |
| DG-07 | fencing 下游 Pipeline 接口 | FC-19 | **DESIGN_REQUIRED + BUSINESS_CONFIRMATION** | Pipeline 接口 + DB fencing 条件 + BIZ-03 签署 | FC-7 + BIZ-03 | ✅ HARD | — |
| DG-08 | 5 类任务 System Identity 需求 | FC-13 | **BUSINESS_CONFIRMATION_REQUIRED** | D-KNOWLEDGE~GROWTH 共 5 个业务决策 | — | ✅ HARD | — |
| DG-09 | 密钥架构 B 或 C | FC-14 | **SECURITY_APPROVAL_REQUIRED** | SO 书面批准 B 或 C | — | ✅ HARD | — |
| DG-10 | DB 迁移授权（三层） | FC-15 | **DB_AUTHORIZATION_REQUIRED** | **三层独立授权**：(a) 迁移脚本设计完成（DG-02 + DG-14）(b) dev/staging 迁移执行（DB-06）(c) 生产迁移执行（Gate-1 + 备份/回滚/窗口/负责人全部签署） | EV-EXT-01~06A + DB-05 | ✅ HARD | **R8-06 三层拆分** |
| DG-11 | arq 0.26.1 重试 job_id 稳定性 | — | **DESIGN_REQUIRED（技术验证）** | arq 源码/测试确认 | — | ❌ | — |
| DG-12 | canonical_fields + 未知字段拒绝 | FC-2 | ✅ **READY_FOR_IMPLEMENTATION_REVIEW** | RFC 8785 锁定 | — | — | — |
| DG-13 | ScopeGrant 结构化 | FC-3 | ✅ **READY_FOR_IMPLEMENTATION_REVIEW** | model + fail-closed | — | — | — |
| DG-14 | fencing_version 单调递增 + 下游条件 | FC-7 | ✅ **READY_FOR_IMPLEMENTATION_REVIEW**（依赖 DG-07） | claim SQL + fencing WHERE | DG-07 | ✅ | — |
| DG-15 | 密钥注册 + 版本 + 审批生命周期 | FC-20 | **DESIGN_REQUIRED** | key_id 格式 + 版本切换 + 撤销流程（ISSUE-05 Outbox 方向关联） | FC-14 | ❌ | — |

### DG 状态统计

| 状态 | 数量 | 编号 |
|---|---|---|
| READY_FOR_IMPLEMENTATION_REVIEW | 4 | DG-05/12/13/14 |
| DESIGN_REQUIRED | 7 | DG-02/03/04/06/11/15 + DG-01-PHASE-2 |
| BUSINESS_CONFIRMATION_REQUIRED | 2 | DG-01-PHASE-1 / DG-08 |
| DESIGN_REQUIRED + BUSINESS_CONFIRMATION | 1 | DG-07 |
| SECURITY_APPROVAL_REQUIRED | 1 | DG-09 |
| DB_AUTHORIZATION_REQUIRED | 1 | DG-10 |
| **总计** | **15**（DG-01 三阶段合并为 1 项） | |

---

## 三、EV-EXT-01～07 阻塞等级矩阵（R8 修订 — 消除循环依赖 R8-01）

### R8-01 核心修订：EV-EXT-06 拆分为两层

原 R7 依赖循环：DB-02 → EV-EXT-06 ← (隐含) DB-01~04，造成策略决策、迁移账号准备、DDL 评审之间的循环。

**拆分依据**（Phase 3D.3B.11 §5.4）：OAR-6 实际包含两个独立决策层：
1. **身份分离策略（POLICY）** — SO+DBO 可基于仓库静态证据 + E2E 参考实现直接签署书面策略，不要求真实创建账号
2. **迁移身份实施准备（IMPLEMENTATION）** — 需实际环境证据（生产实例、账号、Owner），依赖 KMS/密码/主机清单

| ID | 主题 | 关闭条件 | 阻塞等级 | 前置依赖 | 责任领域 | 关闭后允许进入 |
|---|---|---|---|---|---|---|
| EV-EXT-01 | 生产 PG 实例清单 + 主机标识 | OPS 提交脱敏实例清单（主/副本/灾备） | **HARD_BLOCKER** | — | OPS | Phase 3D.3C DB 连接 |
| EV-EXT-02 | 网络入口/安全组/白名单/隧道 | OPS 提交网络拓扑 + 完整性声明 | **HARD_BLOCKER** | — | OPS | Phase 3D.3C 网络验证 |
| EV-EXT-03 | 配置覆盖链 + 完整性声明 | OPS 提交覆盖链分析 + 7 问完整性声明 | **HARD_BLOCKER** | — | OPS | Phase 3D.3C 配置确认 |
| EV-EXT-04 | Secret 存储/访问控制/审计 | OPS+DBO 提交受控存储元数据 | **HARD_BLOCKER** | — | OPS+DBO | Phase 3D.3C Secret 设计 |
| EV-EXT-05 | 独立密码/轮换/撤销流程 | OPS+DBO 提交轮换流程 + 验证时间 | **HARD_BLOCKER** | — | OPS+DBO | Phase 3D.3C 密码策略 |
| **EV-EXT-06A** | **身份分离策略（POLICY）** | **SO+DBO 书面签署身份分离/Owner/DEFAULT PRIVILEGES 策略决策（DEC-OAR6-POLICY）** | **HARD_BLOCKER** | **— 无依赖** | SO+DBO | DB-02/DG-02 设计可启动 |
| EV-EXT-06B | 迁移账号实施（IMPLEMENTATION） | 实际环境证据 + 独立账号创建 + Owner/DEFAULT PRIVILEGES 应用 | **HARD_BLOCKER** | DB-01 + DB-03 + DB-04 + EV-EXT-06A | DBO | DB-05 DDL 评审可执行 |
| EV-EXT-07 | vector/uuid-ossp 在线 trusted/version/owner | **DBO 在线只读核验（须独立批准后连库）** | **CONDITIONAL_BLOCKER** | EV-EXT-06A + EV-EXT-06B | DBO | DG-02 claim SQL 索引确认 |

### EV-EXT-07 条件关闭机制明确化（R8-05）

| 维度 | 值 |
|---|---|
| **适用证据** | (a) 真实生产 PostgreSQL 16 在线核验结果（`SELECT extname, default_version, installed_version FROM pg_extension` + `SELECT rolsuper FROM pg_roles WHERE rolname = current_user`）证明 vector trusted=false 且安装权限受限 (b) 或 EV-EXT-06A 策略批准 bootstrap superuser 迁移方案且 E2E 参考实现已验证可行（EV-REPO-06 L63-69 注释 L194） |
| **不适用证据** | 仅"vector 官方非 trusted"的静态推断（无生产在线结果） |
| **正式状态（无真实证据时）** | **NOT_VERIFIED** |
| **核验负责人** | DBO（SO 见证） |
| **真实环境** | 生产 PostgreSQL 只读实例（Phase 3D.3C 连接可用后） |
| **避免设计假设关闭** | 禁止仅凭"E2E 已验证 bootstrap superuser 可行"就认定生产可行 — 生产实例版本/superuser 状态/扩展安装权限必须真实核验 |
| **关键** | 若 vector trusted=false 且生产无法使用 bootstrap superuser → EV-EXT-07 升级为 HARD_BLOCKER 阻塞 DG-02 claim SQL 的 vector 相关索引设计 |

### EV-EXT 阻塞等级汇总（R8 修订后）

| 等级 | 数量 | 编号 |
|---|---|---|
| HARD_BLOCKER | 7 | EV-EXT-01/02/03/04/05/06A/06B |
| CONDITIONAL_BLOCKER | 1 | EV-EXT-07 |

**循环已消除**：DB-02 现在仅依赖 EV-EXT-06A（SO+DBO 书面策略，可独立签署，无真实账号依赖）。DB-05 依赖 EV-EXT-06A + EV-EXT-06B + DG-02（EV-EXT-06B 依赖 DB-01/03/04，符合事实因果：KMS + 主机 + 角色 → 可创建账号）。

---

## 四、六项 Worker E2E 威胁矩阵（R8 修订 — 风险等级与验证状态分离 R8-04）

### R8-04 核心修订：风险等级 ≠ 验证状态

原 R7 将六项全部标记为 "Low" 并隐含 "NOT_VERIFIED = Low"。R8 明确：

- **风险严重性等级**：来自 Threat Model 设计文档的静态分析（Critical / High / Medium / Low），基于源码路径 + 威胁利用场景
- **验证状态**：NOT_VERIFIED / PARTIALLY_VERIFIED / VERIFIED，基于真实 E2E 执行证据
- **两者独立**：高风险项可以有源码防护（防护设计降低风险等级但不自动 VERIFIED）；低风险项仍需真实 E2E 验证

### 六项矩阵（R8 修订）

| 威胁 | 风险等级（来自 Threat Model 设计） | 源码防护（静态 FACT） | 验证状态 | NOT_VERIFIED 原因 | 测试阶段 | 硬约束 | 证据文件 |
|---|---|---|---|---|---|---|---|
| TH-04 | **Low**（Worker 层 brand_id 比对可拦截伪造） | ✅ queue.py L277 entity.brand_id != expected → PermissionError | **NOT_VERIFIED** | Worker 未真实启动 + PG dev 连接不可用 | 阶段 1（当前可测） | C-1 PG 连接 / C-3 Worker 启动 | R6_WORKER_E2E_ACCEPTANCE_PLAN §二 |
| TH-06 | **Low**（Worker 重 SessionLocal + 重新读取） | ✅ 每 Worker 独立 SessionLocal 重新读取实体 | **NOT_VERIFIED** | 同上 | 阶段 1 | C-1/3 | 同上 |
| TH-07 | **Low**（ResolvedUser.load + can_access_brand） | ✅ L286-295 ResolvedUser.load() → can_access_brand() | **NOT_VERIFIED** | 同上 | 阶段 1 | C-1/3 | 同上 |
| TH-08 | **Low**（用户禁用后 accessible_brand_ids 空集） | ✅ resolver.py L62-65 status != "active" → 空集 | **NOT_VERIFIED** | 同上 | 阶段 1 | C-1/3 | 同上 |
| TH-10 | **Low**（str 格式任务 → PermissionError） | ✅ queue.py L234 isinstance(str) → PermissionError | **NOT_VERIFIED** | Worker 未启动 + Redis 状态未知 | 阶段 1 | C-1/2/3 | 同上 |
| TH-15 | **Low**（每 Worker 独立 SessionLocal + brand 校验） | ✅ 每 Worker 独立 entity.brand_id 校验 | **NOT_VERIFIED** | 同上 + system/system 阶段依赖 System Identity | 阶段 1 user/user + **阶段 2 system/system** | C-1/3 + DG-08/09/10 | 同上 |

**全部六项保持 NOT_VERIFIED**。风险等级 Low 来自 Threat Model 设计静态分析，不等同于 E2E 验证通过。源码防护存在但未被真实 Worker 执行验证。阶段 1（user/user 并发 SessionLocal 隔离）可在 Phase 3D.3C + dev Worker 启动后执行。阶段 2（system/system 身份隔离）依赖 System Identity 存在，在 P0-A.3 完成后执行。

---

## 五、BIZ / SEC / DB 决策矩阵（R8 修订 — 循环消除 R8-01）

### 5.1 业务确认（BIZ）

| ID | 内容 | 决策编号 | 必须签署 | 依赖 | 阻塞 | 责任 |
|---|---|---|---|---|---|---|
| BIZ-01 | 五类任务 System Identity 业务需求 | D-KNOWLEDGE-01~D-GROWTH-01（共 5 个） | 业务负责人 | — | P0-A.3 HARD | 业务负责人 |
| BIZ-02 | Pipeline 幂等性闸门 | P-IDEM-01~08 | 业务+运维+DBA | BIZ-01 | P0-A.3 HARD | 业务+运维+DBA |
| BIZ-03 | fencing 下游 Pipeline 接口变更通过 | — | 产品负责人 | BIZ-01 + DG-07 草案 | P0-A.3 HARD | 产品负责人 |

### 5.2 安全审批（SEC）

| ID | 内容 | 必须签署 | 依赖 | 阻塞 | 责任 |
|---|---|---|---|---|---|
| SEC-01 | Ed25519 密钥架构 B 或 C 正式批准 | SO 书面 | — | P0-A.3 HARD（密钥签发） | Security Officer |
| SEC-02 | scope 过宽风险接受边界 | SO 书面 | BIZ-01（范围确定后） | P0-A.3 CONDITIONAL | Security Officer |
| SEC-03 | 密钥泄露应急方案签署 | SO + 运维 | SEC-01 | P0-A.3 CONDITIONAL | 安全+运维 |

### 5.3 DB 授权（DB）— **R8-01 消除循环后的矩阵**

| ID | 内容 | 必须签署 | 依赖 | 阻塞 | 责任 | R8 修订 |
|---|---|---|---|---|---|---|
| DB-01 | KMS 强密码生成与轮换方案 | 运维 | — | P0-A.3 HARD（前置 Gate-1） | DevOps | — |
| DB-02 | 迁移账号归属 + 建号授权 | DBO + SO | **EV-EXT-06A（策略决策，无真实账号依赖）** | P0-A.3 HARD | DBO | **原依赖 EV-EXT-06，现仅依赖 06A** — 消除循环 |
| DB-03 | 生产主机清单 | 运维 | — | P0-A.3 HARD | DevOps | — |
| DB-04 | 仓库外实例角色 | DBA | — | P0-A.3 HARD | DBA | — |
| DB-05 | 4 张表 DDL 三层独立评审 | DBA + 架构 | **EV-EXT-06A + DG-02** | P0-A.3 HARD | DBA | — |
| DB-05a | DDL 设计评审（静态） | DBA + 架构 | EV-EXT-06A + DG-02 | — | DBA | — |
| DB-05b | DDL dev/staging 验证 | DBA + DevOps | DB-06 + DG-10(a) | — | DBA | — |
| DB-05c | DDL 生产执行授权 | DBA + DBO + 项目负责人 | **EV-EXT-06A + EV-EXT-06B + DB-01~04 + DB-06 + DG-10(a)** | HARD | DBO | **三层拆分（R8-06）** |
| DB-06 | dev/staging 连接验证 + Worker E2E 前置 | DBA | DB-01 + DB-03 + DB-04（无 EV-EXT-06 依赖） | P0-A.3 CONDITIONAL（Worker E2E） | DBA | — |

---

## 六、决策依赖关系链（R8 修订 — 循环已消除）

```
第一层：无依赖外部域（可并行，互不阻塞）
  ┌─ OPS: EV-EXT-01/02/03/04/05（6A 已拆出）
  ├─ SO: SEC-01（密钥）— 完全独立，无 DB 依赖
  ├─ 业务: BIZ-01（5 个 D-{MODULE}-01）— 完全独立
  └─ SO+DBO: EV-EXT-06A（身份分离策略决策）— 无真实账号依赖

第二层：第一层关闭后
  ┌─ BIZ-01 关闭 → DG-08 关闭 + BIZ-02/BIZ-03 可签署
  ├─ SEC-01 关闭 → DG-09 关闭 + DG-15（密钥生命周期）可设计
  └─ EV-EXT-06A 关闭 → DB-02 可签署 + DB-05a DDL 评审可启动

第三层：第二层 + 更多证据
  ┌─ DB-01/03/04 关闭（已在第一层后推进）→ EV-EXT-06B（账号实施）可执行
  ├─ EV-EXT-06A + DB-02 + DG-02 关闭 → DB-05a DDL 评审通过
  └─ BIZ-02 关闭 → DG-01-PHASE-1 关闭 → DG-01-PHASE-2 设计

第四层：内部技术设计
  DG-02（claim 事务）— 无依赖（第一层已开始设计）
  DG-07（fencing 下游）— BIZ-03 + DG-14
  DG-01（幂等）— PHASE-1 → PHASE-2 → PHASE-3
  DG-15（密钥生命周期）— SEC-01

第五层：实现前置
  DG-02 + DG-07 + DG-01-PHASE-2 + DG-15 全部关闭 → P0-A.3 技术设计就绪
```

**循环已消除**：DB-02 仅依赖 EV-EXT-06A（可独立签署），不再依赖 DB-01~04。DB-05 三层分别有不同依赖，DDL 设计评审（DB-05a）在 EV-EXT-06A 关闭后即可启动。

---

## 七、P0-A.3 七层授权矩阵（唯一权威口径 — R8 修订）

### R8-03 核心修订：LIMITED_IMPLEMENTATION_AUTHORIZATION vs FULL_IMPLEMENTATION_AUTHORIZATION

原 R7 A 层授权"启动 P0-A.3"过于模糊。R8 区分：
- **有限授权（LIMITED）**：仅允许特定文件/模块/功能的实施，明确禁止、期限、授权人、撤销条件
- **完整授权（FULL）**：所有硬门禁关闭后授予，System Identity 可在生产启用

### 七层矩阵（R8 修订）

| 层级 | 门禁 | 授权类型 | 必须关闭的硬门禁 | 允许动作 | 不允许 | 责任批准人 | 对应 Gate |
|---|---|---|---|---|---|---|---|
| **A** | 总体启动 | **LIMITED_IMPLEMENTATION_AUTHORIZATION** | Gate-0（R8 文档人工验收）+ Gate-1（EV-EXT-01~05 + EV-EXT-06A，不含 06B/07）+ Gate-2（BIZ-01）+ Gate-3（SEC-01）+ **Gate-4 有限部分**（DB-01/02/03/04，不含 DB-05 生产执行） | 启动 P0-A.3 System Identity 技术设计 + 有限代码实施范围：<br>(1) Worker credential 验证链单元测试<br>(2) Nonce/JTI claim 事务单元测试<br>(3) 签发服务公钥生成（非真实凭证）<br>(4) DG-15 密钥生命周期技术设计文档 | (1) 签发真实 System Identity 凭证<br>(2) 创建/执行任何 Alembic migration<br>(3) 在 dev/staging/prod 启用 Worker system 分支<br>(4) Pipeline 幂等性代码改造（需 E 层授权）<br>(5) Worker E2E（需 F 层授权）<br>(6) 生产部署（需 G 层授权） | 项目负责人 | Gate-0 |
| **B** | 密钥签发 | LIMITED（密钥模块内部） | SEC-01（密钥 B/C SO 批准）+ DG-15（密钥生命周期设计）+ SEC-03（泄露应急） | 生成公钥 + 实现签发服务（非真实凭证） | 签发真实 System Identity 凭证 | SO + 技术 | Gate-3 |
| **C** | DB Migration | **两层独立授权**：<br>(a) Alembic 脚本创建<br>(b) dev/staging 执行<br>(c) 生产执行（独立） | **(a)** DB-05a（DDL 设计评审）+ DG-02 + DG-14<br>**(b)** DB-06（dev 连库）<br>**(c)** EV-EXT-06B + DB-01~04 + DB-05c（备份/回滚/窗口/负责人全部签署） | **(a)** 创建 Alembic 0014 迁移脚本<br>**(b)** dev/staging 隔离环境执行迁移 + 回滚验证<br>**(c)** 生产环境执行迁移 | 生产执行任何迁移脚本 | DBA + DBO + 项目负责人 | Gate-4 |
| **D** | Worker credential 验证 | LIMITED（Worker 内部） | DG-02 + DG-07 + DG-12 + DG-13 + DG-14 + DG-15 + DB-06（dev 连库） | Worker credential 验证链实现（单元测试 + dev 环境集成） | 在生产启用 Worker system 分支 | 技术负责人 | Gate-4 |
| **E** | Pipeline 幂等改造 | **有限授权（Pipeline 范围）** | DG-01-PHASE-1（业务确认）+ DG-01-PHASE-2（设计审批） | Pipeline 幂等改造实施 | 跳过幂等改造直接 System Identity | 技术负责人 + 业务负责人 | Gate-2 |
| **F** | Worker E2E | **FULL_IMPLEMENTATION_AUTHORIZATION 触发前的最终验证** | D（Worker 已实现）+ C-(b)（dev/staging 已执行）+ 六项 Worker E2E **真实通过**（阶段 1 全部 PASS） | Worker E2E 验收 | 通过后直接生产部署 | QA + SO | Gate-5 |
| **G** | 生产部署 | **FULL_IMPLEMENTATION_AUTHORIZATION** | **A~F 全部 + 生产就绪清单 + OAR_GATE_1 关闭（EV-EXT-06B/07 已核验）** | 生产部署 System Identity | 自动获得任何额外权限 | 项目负责人 + SO + DBO | Gate-6 |

### R8-03 关键规则

1. **有限授权 A/B/D/E 均为模块内权限**，不代表 System Identity 可在任何环境启用
2. **每层级独立书面批准**，不能"一次批准，层层通过"
3. **C 层三层必须独立批准** — 创建脚本 ≠ 隔离环境执行 ≠ 生产执行
4. **F 层通过后需再次书面批准 G 层**，不能自动触发生产部署
5. **G 层关闭后自动触发状态转移**：SYSTEM_IDENTITY_NOT_ESTABLISHED → ESTABLISHED

---

## 八、六项 OPEN ISSUE 完整矩阵（R8-07 补全）

| Issue ID | 问题描述 | 当前状态 | 影响范围 | 关闭条件 | 所需证据 | 责任角色 | 前置依赖 | 允许的下一步 |
|---|---|---|---|---|---|---|---|---|
| ISSUE-01 | nonce 防重放 key 具体格式：<br>(a) `nonce:{identity_id}:{jti}` — 同一 nonce 不能跨 jti 复用<br>(b) `nonce:{identity_id}` 独立处理 — 不同 jti 可共享 nonce | **OPEN** | 设计 + 实现 | (a) 或 (b) 方案选定 + 理由文档 + Redis 存储/清理策略文档 | 架构设计文档 + Redis 存储成本估算 | 架构负责人 | — | 撰写方案对比文档，供技术评审 |
| ISSUE-02 | 状态机 transition DB 约束方式：<br>(a) 应用层 controlled UPDATE<br>(b) DB BEFORE UPDATE trigger<br>(c) CHECK 约束（仅验证最终状态，不能验证迁移） | **OPEN** | 设计 + 实现 + DBA | 方案选定 + 与 DBA 评估维护成本 + 与 PG16 兼容性确认 | DBA 评估 + PG16 trigger 性能测试 | 架构 + DBA | — | 方案对比文档 + 提交 DBA 评审 |
| ISSUE-03 | arq 0.26.1 `job_timeout` 实际信号语义：<br>发 SIGTERM？asyncio.CancelledError？直接杀进程？ | **OPEN（NOT_VERIFIED）** | 设计 + 测试 | arq 源码核对 + 单元测试确认 + Pipeline 能否正确 catch 的验证 | Python 单元测试 + arq 源码阅读 + 实际信号捕获验证 | 技术负责人 | — | 阅读 arq 0.26.1 源码 timeout 实现 |
| ISSUE-04 | arq 0.26.1 真实 Redis 任务序列化结构 | **OPEN（NOT_VERIFIED）** | 测试 | (a) 通过 arq CLI 正常 enqueue 任务后 LPOP 查看 Redis 结构<br>(b) 或 arq 测试模式注入任意格式验证 `isinstance(str)` 路径<br>(c) PermissionError 是否进入 max_tries 循环 | Python 验证脚本 + Redis LPOP 原始结构截图 | 技术负责人 | — | 编写验证脚本（需 dev Redis 环境） |
| ISSUE-05 | Outbox 数据流方向：<br>当前所称 "Redis→DB Outbox" 方向有误。标准 Transactional Outbox = DB→消息。本项目真实需求是：<br>(a) **DB 权威 + Redis 缓存**：claim 时 DB 事务内写 nonce，然后 SETNX Redis；Redis 丢失时扫 DB 重写 Redis<br>(b) **双写**：每次 claim 同时写 DB 和 Redis，Redis 失败记录补偿日志 | **OPEN** | 设计 + 实现 | (a) 或 (b) 方案选定 + DB schema 变更需求评估 + 补偿机制文档 | 架构设计文档 + nonce_history 表评估 | 架构负责人 | ISSUE-01（nonce key 方向关联） | 撰写方案对比文档 |
| ISSUE-06 | Worker E2E 是否允许 enqueue 层作为第一道拒绝屏障（当前 TH-04 设计已包含绕过 enqueue 直接测 Worker） | **OPEN** | 测试 + 安全验证 | SO 书面确认：<br>(a) 允许 — enqueue+Worker 两层独立验证<br>(b) 不允许 — Worker 必须在 enqueue 已验证的基础上再独立验证 | SO 书面签署 | Security Officer | — | 提交安全决策请求单 |

---

## 九、最终状态保护（必须保持直至证据）

| 状态 | 当前值 | 改变条件 |
|---|---|---|
| SYSTEM_IDENTITY_NOT_ESTABLISHED | ✅ 保持 | P0-A.3 G 层关闭（生产部署）后 |
| OAR_GATE_1_BLOCKED | ✅ 保持 | EV-EXT-01~06A 全部关闭 + EV-EXT-06B + EV-EXT-07 核验完成后 |
| PRODUCTION_NOT_READY | ✅ 保持 | 生产就绪清单全部满足 + G 层关闭后 |
| P0_A3_NOT_AUTHORIZED | ✅ 保持 | P0-A.3 A 层（LIMITED）授权后 |
| DESIGN_NOT_FROZEN | ✅ 保持 | FC-1~21 全部满足后 |
| TH-04/06/07/08/10/15 NOT_VERIFIED | ✅ 保持 | Worker E2E 阶段 1 真实通过后 |
| FC-13 = 全部 UNKNOWN | ✅ 保持 | D-KNOWLEDGE~GROWTH 共 5 个签署后 |
| FC-14 = SECURITY_APPROVAL_REQUIRED | ✅ 保持 | SO 批准 B 或 C 后 |
| FC-15 = DB_MIGRATION_AUTHORIZATION_NOT_GRANTED | ✅ 保持 | Gate-1 关闭 + DB-05c 生产执行授权后 |

---

**本文件为 P0-A.2-R8 阶段后治理状态的唯一可信来源。任何 FC/DG/EV-EXT/BIZ/SEC/DB 状态变更必须在此更新。**
