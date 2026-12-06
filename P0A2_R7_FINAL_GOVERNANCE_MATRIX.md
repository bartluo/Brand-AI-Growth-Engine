# P0A2_R7_FINAL_GOVERNANCE_MATRIX.md

**阶段**：P0-A.2-R7 Cross-Document Consistency Reconciliation
**日期**：2026-12-06
**性质**：唯一权威状态矩阵（FC + DG + EV-EXT + BIZ + SEC + DB + Threat + 决策依赖）
**Git 基线**：HEAD = 45b773ba0f0733ca12df2576ddf35191796b83b6

---

## 一、FC-1～FC-21 完整矩阵

| FC | 定义 | 当前状态 | 证据文件 | 证据位置 | 事实等级 | 责任领域 | 前置依赖 | 阻塞等级 | 关闭条件 | 允许下一步 | 禁止事项 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| FC-1 | Ed25519 非对称签名 | ✅ 满足 | SYS_ID_DESIGN | 密钥裁决章节 | FACT | 技术 | — | — | 设计明确 | 实现 Ed25519 sign/verify | 生成真实密钥 |
| FC-2 | 凭证字段和签名规范 | ✅ 满足 | FINAL_DESIGN_REVIEW_R6 | §4.2 21字段 | FACT | 技术 | — | — | 21 canonical_fields + RFC 8785 | 实现 canonical serialization | 自定义 canonical 方式 |
| FC-3 | Scope 默认拒绝 | ✅ 满足 | SYS_ID_DESIGN | ScopeGrant 章节 | FACT | 技术 | — | — | ScopeGrant 结构化 + None/空 → fail-closed | 实现 Scope 校验 | scope 宽松匹配 |
| FC-4 | Operation 三交集 | ✅ 满足 | SYS_ID_DESIGN | 三交集章节 | FACT | 技术 | — | — | cred_ops ∩ requested ∩ worker_ops | 实现交集计算 | 任一通过即放行 |
| FC-5 | 8 状态状态机 | ✅ 满足 | SYS_ID_DESIGN | L251-265 转换表 | FACT | 技术 | — | — | 完整转换表 + status 值 | 实现状态转换 | 跳过状态直接跳转 |
| FC-6 | Nonce + 重放防护 | ⚠️ DESIGN_GAP | SYS_ID_DESIGN | nonce SETNX | FACT(设计)/UNKNOWN(恢复) | 技术 | — | CONDITIONAL | DG-04 Redis 丢失恢复设计 | 设计 nonce 恢复机制 | 无恢复机制直接实施 |
| FC-7 | Fencing token | ⚠️ DESIGN_GAP | SYS_ID_DESIGN | fencing_version 整数单调 | FACT(设计)/UNKNOWN(接口) | 技术 | FC-19 | HARD | DG-07 下游 Pipeline 接口设计 | 设计 claim SQL + 下游接口 | 跳过 fencing |
| FC-8 | 密钥架构 | ❌ NOT_AUTHORIZED | R6_SECURITY_STATUS | §1.2 A/B/C | INFERENCE(倾向)/NOT_FOUND(批准) | SO | FC-14 | HARD | SO 批准 B 或 C | 等待安全审批 | 自行选择 B/C 实施 |
| FC-9 | 审计模型 | ⚠️ 部分满足 | SYS_ID_DESIGN | 三级失败策略 | FACT(设计)/UNKNOWN(DB) | 技术+DB | FC-15 | CONDITIONAL | DG-10 DB 授权 | 设计审计表结构 | 跳过审计直接上 Worker |
| FC-10 | DESIGN_GAP 清单完整 | ✅ 满足 | R6_AUTH_STATUS_MATRIX | §四 DG-01~15 | FACT | 技术 | — | — | 15 项完整 | DG 逐项关闭 | 遗漏 DG |
| FC-11 | Pipeline 业务幂等 | ❌ UNKNOWN | R6_PIPELINE_AUDIT | §二 逐项审计 | FACT(审计)/UNKNOWN(业务决策) | 业务+技术 | BIZ-02 | HARD | P-IDEM-01~08 签署 + Pipeline 幂等改造 | 幂等方案锁定 | 跳过幂等上 System Identity |
| FC-12 | 原子领取事务细节 | ⚠️ DESIGN_GAP | SYS_ID_DESIGN | claim 事务 | FACT(需求)/UNKNOWN(细节) | 技术 | — | HARD | DG-02 claim SQL 细化 | 设计 claim 完整事务 | 用无锁事务 claim |
| FC-13 | 五类任务业务需求 | ❌ UNKNOWN | R6_BIZ_REQUIREMENTS | §二 五类分析 | FACT(源码)/UNKNOWN(业务决策) | 业务负责人 | — | HARD | D-KNOWLEDGE~GROWTH 签署 | System Identity 范围确定 | 替业务方决定范围 |
| FC-14 | 密钥方案审批 | ❌ NOT_AUTHORIZED | R6_SECURITY_STATUS | §1.4 审批状态 | NOT_FOUND(审批) | SO | — | HARD | SO 书面批准 B 或 C | 密钥生命周期设计 | 自行签发 System Identity |
| FC-15 | DB 迁移授权 | ❌ NOT_AUTHORIZED | R6_SECURITY_STATUS | §2.6 前置依赖 | NOT_FOUND(审批)/UNKNOWN(依赖) | DBA/DBO | EV-EXT-01~06 | HARD | Phase 3D.3B.11 六项外部依赖关闭 + 迁移申请签署 | 4 张表 DDL 评审 | 自行创建迁移脚本 |
| FC-16 | Canonical Serialization | ✅ 满足 | FINAL_DESIGN_REVIEW_R6 | RFC 8785 | FACT | 技术 | — | — | RFC 8785 库引入 | 实现签名序列化 | 手写 canonical |
| FC-17 | ScopeGrant 结构化 | ✅ 满足 | SYS_ID_DESIGN | mode/values/approval_id | FACT | 技术 | — | — | 模型定义 | 实现类 | 用字符串 scope |
| FC-18 | fencing_version 单调递增 | ✅ 满足 | SYS_ID_DESIGN | claim SQL 框架 | FACT | 技术 | FC-7 | CONDITIONAL | 整数递增 SQL | 实现 claim 递增 | 用 UUID |
| FC-19 | Pipeline 下游 fencing 接口 | ❌ DESIGN_GAP | R6_DESIGN_GAP_MATRIX | DG-07 | UNKNOWN | 技术+业务 | FC-7 + BIZ-03 | HARD | DG-07 设计 + BIZ-03 签署 | Pipeline 接口设计 | 不做 fencing 上 Pipeline |
| FC-20 | 密钥生命周期 | ❌ DESIGN_GAP | R6_DESIGN_GAP_MATRIX | DG-15 | UNKNOWN | 技术+SO | FC-14 | CONDITIONAL | DG-15 设计 + SO 审批 | 生命周期设计 | 一次性密钥无轮换 |
| FC-21 | Redis ↔ DB Outbox | ❌ DESIGN_GAP | R6_DESIGN_GAP_MATRIX | DG-03 | UNKNOWN | 技术 | — | CONDITIONAL | DG-03 Outbox 设计 | 设计数据流方向 | 无一致性补偿直接上 |

### FC 状态统计

| 状态 | 数量 | 编号 |
|---|---|---|
| ✅ 满足 | 9 | FC-1/2/3/4/5/10/16/17/18 |
| ⚠️ DESIGN_GAP | 7 | FC-6/7/9/12/19/20/21 |
| ❌ NOT_AUTHORIZED | 3 | FC-8/14/15 |
| ❌ UNKNOWN | 2 | FC-11/13 |
| **总计** | **21** | |

---

## 二、DG-01～DG-15 完整矩阵

| DG | 缺口 | 对应 FC | 当前状态 | 关闭条件 | 依赖 | 优先级 | 责任领域 | 阻塞 P0-A.3 |
|---|---|---|---|---|---|---|---|---|
| DG-01 | Pipeline 业务幂等性 | FC-11 | **BUSINESS_CONFIRMATION_REQUIRED** | P-IDEM-01~08 签署 + Pipeline 幂等改造 | BIZ-02 | P0 | 业务+技术 | ✅ HARD |
| DG-02 | 原子领取事务细节 | FC-12 | **DESIGN_REQUIRED** | claim SQL（隔离级别 + 锁 + 索引） | — | P0 | 技术 | ✅ HARD |
| DG-03 | Redis → DB Outbox（方向待确认） | FC-21 | **DESIGN_REQUIRED + OPEN_ISSUE** | Outbox 数据流方向设计 + 补偿机制 | — | P1 | 技术 | ❌ |
| DG-04 | Redis 丢失 nonce 恢复 | FC-6 | **DESIGN_REQUIRED** | nonce key 方案 + 恢复流程 | DG-03 | P1 | 技术 | ❌ |
| DG-05 | 审计写入失败策略 | — | ✅ **READY_FOR_IMPLEMENTATION_REVIEW** | 三级策略已设计 + 告警渠道 | — | — | 技术 | — |
| DG-06 | 任务状态不一致 DB 对账 | FC-21 | **DESIGN_REQUIRED** | 对账 cron + 超时阈值 + 自动修复闸门 | — | P1 | 技术 | ❌ |
| DG-07 | fencing 下游 Pipeline 接口 | FC-19 | **DESIGN_REQUIRED + BUSINESS_CONFIRMATION** | Pipeline 接口 + DB fencing 条件 + BIZ-03 签署 | FC-7 + BIZ-03 | P0 | 技术+业务 | ✅ HARD |
| DG-08 | 5 类任务 System Identity 需求 | FC-13 | **BUSINESS_CONFIRMATION_REQUIRED** | D-KNOWLEDGE~GROWTH 共 5 个业务决策 | — | P0 | 业务负责人 | ✅ HARD |
| DG-09 | 密钥架构 B 或 C | FC-14 | **SECURITY_APPROVAL_REQUIRED** | SO 书面批准 B 或 C | — | P0 | SO | ✅ HARD |
| DG-10 | DB 迁移授权 | FC-15 | **DB_AUTHORIZATION_REQUIRED** | Phase 3D.3B.11 六项外部依赖关闭 + 迁移申请签署 | EV-EXT-01~06 | P0 | DBA/DBO | ✅ HARD |
| DG-11 | arq 0.26.1 重试 job_id 稳定性 | — | **DESIGN_REQUIRED（技术验证）** | arq 源码/测试确认 | — | P2 | 技术 | ❌ |
| DG-12 | canonical_fields + 未知字段拒绝 | FC-2 | ✅ **READY_FOR_IMPLEMENTATION_REVIEW** | RFC 8785 锁定 | — | — | 技术 | — |
| DG-13 | ScopeGrant 结构化 | FC-3 | ✅ **READY_FOR_IMPLEMENTATION_REVIEW** | model + fail-closed | — | — | 技术 | — |
| DG-14 | fencing_version 单调递增 + 下游条件 | FC-7 | ✅ **READY_FOR_IMPLEMENTATION_REVIEW**（依赖 DG-07） | claim SQL + fencing WHERE | DG-07 | P0 | 技术 | ✅ |
| DG-15 | 密钥注册 + 版本 + 审批生命周期 | FC-20 | **DESIGN_REQUIRED** | key_id 格式 + 版本切换 + 撤销流程 | FC-14 | P1 | 技术+SO | ❌ |

### DG 状态统计

| 状态 | 数量 | 编号 |
|---|---|---|
| READY_FOR_IMPLEMENTATION_REVIEW | 4 | DG-05/12/13/14 |
| DESIGN_REQUIRED | 6 | DG-02/03/04/06/11/15 |
| BUSINESS_CONFIRMATION_REQUIRED | 2 | DG-01/08 |
| DESIGN_REQUIRED + BUSINESS_CONFIRMATION | 1 | DG-07 |
| SECURITY_APPROVAL_REQUIRED | 1 | DG-09 |
| DB_AUTHORIZATION_REQUIRED | 1 | DG-10 |
| **总计** | **15** | |

---

## 三、EV-EXT-01～07 阻塞等级矩阵

| ID | 主题 | Phase 3D.3B.11 状态 | 关闭条件 | 阻塞等级 | 证据类型 | 责任领域 | 前置依赖 | 关闭后允许进入 |
|---|---|---|---|---|---|---|---|---|
| EV-EXT-01 | 生产 PG 实例清单 + 主机标识 | UNKNOWN | OPS 提交脱敏实例清单（主/副本/灾备） | **HARD_BLOCKER** | 外部书面提交 | OPS | — | Phase 3D.3C DB 连接 |
| EV-EXT-02 | 网络入口/安全组/白名单/隧道 | UNKNOWN | OPS 提交网络拓扑 + 完整性声明 | **HARD_BLOCKER** | 外部书面提交 | OPS | — | Phase 3D.3C 网络验证 |
| EV-EXT-03 | 配置覆盖链 + 完整性声明 | UNKNOWN | OPS 提交覆盖链分析 + 7 问完整性声明 | **HARD_BLOCKER** | 外部书面提交 | OPS | — | Phase 3D.3C 配置确认 |
| EV-EXT-04 | Secret 存储/访问控制/审计 | NOT_PROVIDED | OPS+DBO 提交受控存储元数据 | **HARD_BLOCKER** | 外部书面提交 | OPS+DBO | — | Phase 3D.3C Secret 设计 |
| EV-EXT-05 | 独立密码/轮换/撤销流程 | NOT_PROVIDED | OPS+DBO 提交轮换流程 + 验证时间 | **HARD_BLOCKER** | 外部书面提交 | OPS+DBO | — | Phase 3D.3C 密码策略 |
| EV-EXT-06 | 身份分离/Owner/DEFAULT PRIVILEGES 策略 | NOT_PROVIDED | SO+DBO 书面决策（DEC-OAR6） | **HARD_BLOCKER** | 外部书面提交 + SO 签署 | SO+DBO | — | Phase 3D.3C 身份策略 |
| EV-EXT-07 | vector/uuid-ossp 在线 trusted/version/owner | NOT_PROVIDED | DBO **在线只读核验**（须独立批准后连库） | **CONDITIONAL_BLOCKER**（若 EV-EXT-06 批准 bootstrap superuser 迁移，则 vector trusted 无关） | 在线 SQL 核验结果 + DBO 确认 | DBO | EV-EXT-06 | DG-02 claim SQL 索引确认 |

### EV-EXT 阻塞等级汇总

- **HARD_BLOCKER × 6**（EV-EXT-01~06）：必须外部书面提交，OPS/OPS+DBO/SO+DBO 三角色
- **CONDITIONAL_BLOCKER × 1**（EV-EXT-07）：在线核验，若身份分离批准 bootstrap superuser 迁移则 vector trusted 不再阻塞

---

## 四、六项 Worker E2E 威胁矩阵

| 威胁 | 等级 | 源码防护 | NOT_VERIFIED 原因 | 测试阶段 | 硬约束 | 证据文件 | 责任领域 | 关闭后 |
|---|---|---|---|---|---|---|---|---|
| TH-04 | Low | queue.py L277 entity.brand_id 比对 | Worker 未真实启动 + PG 密码未知 | **阶段 1**（当前） | C-1/3 | R6_WORKER_E2E_ACCEPTANCE_PLAN §二 | QA | Worker E2E 通过 |
| TH-06 | Low | Worker 重 SessionLocal + 重新读取 | 同上 | **阶段 1**（当前） | C-1/3 | R6_WORKER_E2E_ACCEPTANCE_PLAN §二 | QA | Worker E2E 通过 |
| TH-07 | Low | L286-295 ResolvedUser.load() + can_access_brand | 同上 | **阶段 1**（当前） | C-1/3 | R6_WORKER_E2E_ACCEPTANCE_PLAN §二 | QA | Worker E2E 通过 |
| TH-08 | Low | resolver.py L62-65 accessible_brand_ids 空集 | 同上 | **阶段 1**（当前） | C-1/3 | R6_WORKER_E2E_ACCEPTANCE_PLAN §二 | QA | Worker E2E 通过 |
| TH-10 | Low | queue.py L234 isinstance(str) → PermissionError | Worker 未启动 + Redis 未知 | **阶段 1**（当前） | C-1/2/3 | R6_WORKER_E2E_ACCEPTANCE_PLAN §二 | QA | Worker E2E 通过 |
| TH-15 | Low | 每 Worker 独立 SessionLocal + entity.brand_id 校验 | 同上 | **阶段 1** user/user + **阶段 2** system/system（依赖 DG-08/09/10） | C-1/3 | R6_WORKER_E2E_ACCEPTANCE_PLAN §二 | QA | Worker E2E 通过 |

**全部六项保持 NOT_VERIFIED**。Phase 3D.3C DB 建号授权 + P0-A.3 Worker 实施后先执行阶段 1（user/user）。阶段 2（system/system）依赖 System Identity 存在。

---

## 五、BIZ / SEC / DB 决策矩阵

### 5.1 业务确认（BIZ）

| ID | 内容 | 决策编号 | 必须签署 | 依赖 | 阻塞 | 责任 |
|---|---|---|---|---|---|---|
| BIZ-01 | 五类任务 System Identity 业务需求 | D-KNOWLEDGE-01/ D-AUDIT-01/ D-AI-01/ D-CONTENT-01/ D-GROWTH-01 | 业务负责人（共 5 个） | — | P0-A.3 HARD | 业务负责人 |
| BIZ-02 | Pipeline 幂等性闸门 | P-IDEM-01~08 | 业务+运维+DBA | BIZ-01 | P0-A.3 HARD | 业务+运维+DBA |
| BIZ-03 | fencing 下游 Pipeline 接口变更通过 | — | 产品负责人 | BIZ-01 + DG-07 草案 | P0-A.3 HARD | 产品负责人 |

### 5.2 安全审批（SEC）

| ID | 内容 | 必须签署 | 依赖 | 阻塞 | 责任 |
|---|---|---|---|---|---|
| SEC-01 | Ed25519 密钥架构 B 或 C 正式批准 | SO 书面 | — | P0-A.3 HARD（密钥签发） | Security Officer |
| SEC-02 | scope 过宽风险接受边界 | SO 书面 | BIZ-01（范围确定后） | P0-A.3 CONDITIONAL | Security Officer |
| SEC-03 | 密钥泄露应急方案签署 | SO + 运维 | SEC-01 | P0-A.3 CONDITIONAL | 安全+运维 |

### 5.3 DB 授权（DB）

| ID | 内容 | 必须签署 | 依赖 | 阻塞 | 责任 |
|---|---|---|---|---|---|
| DB-01 | KMS 强密码生成与轮换方案 | 运维 | — | P0-A.3 HARD（前置 Gate-1） | DevOps |
| DB-02 | 迁移账号归属 + 建号授权 | DBO + SO | EV-EXT-06 | P0-A.3 HARD | DBO |
| DB-03 | 生产主机清单 | 运维 | — | P0-A.3 HARD | DevOps |
| DB-04 | 仓库外实例角色 | DBA | — | P0-A.3 HARD | DBA |
| DB-05 | 4 张 System Identity 表 DDL 评审 | DBA + 架构 | EV-EXT-06 + DG-02 | P0-A.3 HARD | DBA |
| DB-06 | dev/staging 连接验证 + Worker E2E 前置 | DBA | DB-01~04 | P0-A.3 CONDITIONAL（Worker E2E） | DBA |

---

## 六、决策依赖关系链

```
外部授权域（可并行，互不阻塞）:
  ┌─ OPS: EV-EXT-01/02/03 → Gate-1
  ├─ SO: SEC-01（密钥）→ Gate-3
  └─ 业务: BIZ-01（5 个 D-{MODULE}-01）→ Gate-2

外部域关闭后内部技术域（依赖关闭）:
  ┌─ BIZ-01 关闭 → DG-08 关闭 + BIZ-02/BIZ-03 可签署
  ├─ SEC-01 关闭 → DG-09 关闭 + DG-15（密钥生命周期）可设计
  └─ DB-01~04 关闭 → EV-EXT-06 关闭 + EV-EXT-07 可核验 + DB-05 可评审

内部技术设计域:
  DG-02（claim 事务）— 依赖 EV-EXT-06（身份分离）
  DG-07（fencing 下游）— 依赖 BIZ-03 + DG-14（fencing_version）
  DG-01（Pipeline 幂等）— 依赖 BIZ-02
  DG-15（密钥生命周期）— 依赖 SEC-01

实现前置:
  DG-02 + DG-07 + DG-01 + DG-15 全部关闭 → P0-A.3 技术设计就绪
```

---

## 七、P0-A.3 七层授权矩阵（唯一权威口径）

| 层级 | 门禁 | 必须关闭 | 允许动作 | 不允许 | 责任批准人 |
|---|---|---|---|---|---|
| **A** | 总体启动 Gate-0 | Gate-0（本 R7 报告人工验收）+ Gate-1（EV-EXT-01~06）+ Gate-2（BIZ-01）+ Gate-3（SEC-01）+ Gate-4（DB-01~05） | 启动 P0-A.3 System Identity 实施 | 跳过 A 直接进入 B/C/D/E/F | 项目负责人 |
| **B** | 密钥签发 | SEC-01（密钥架构 SO 批准）+ DG-15（密钥生命周期设计）+ SEC-03（泄露应急） | 生成公钥 + 实现签发服务（非真实凭证） | 签发真实 System Identity 凭证 | SO + 技术负责人 |
| **C** | DB Migration | DB-01~05 全部关闭 + DG-02（claim 事务 SQL）+ DG-14（fencing_version 字段 ALTER） | 创建 Alembic 0014 迁移脚本 | 生产执行迁移 | DBA + DBO |
| **D** | Worker credential 验证 | DG-02 + DG-07 + DG-12 + DG-13 + DG-14 + DG-15 全部关闭 + DB-06（dev 连库） | Worker credential 验证链实现 | 在生产启用 Worker system 分支 | 技术负责人 |
| **E** | Pipeline 幂等改造 | BIZ-02（P-IDEM-01~08）+ DG-01（幂等方案） | Pipeline 幂等改造实施 | 跳过幂等改造直接 System Identity | 技术负责人 + 业务负责人 |
| **F** | Worker E2E | D（Worker credential 已实现）+ C（DB 迁移已执行 dev/staging）+ 六项 Worker E2E 真实通过 + 阶段 1 全部 PASS | Worker E2E 验收 | 通过后直接生产部署 | QA + SO |
| **G** | 生产部署 | A~F 全部 + 生产就绪清单 + OAR_GATE_1 关闭 + PRODUCTION_NOT_READY → READY | 生产部署 System Identity | 自动获得任何额外权限 | 项目负责人 + SO + DBO |

### 关键规则

- 各层级可**提前开展文档设计工作**（如 B 在 A 前可以写密钥生命周期设计草案），但**不能获得代码/DB/Secret 实施权限**
- 每层级关闭必须有**书面批准**，不能自动跳转
- F 层（Worker E2E）仅在 dev/staging 通过，不代表生产安全
- G 层（生产部署）关闭后自动触发：SYSTEM_IDENTITY_NOT_ESTABLISHED → ESTABLISHED

---

## 八、最终状态保护（必须保持直至证据）

| 状态 | 当前值 | 改变条件 |
|---|---|---|
| SYSTEM_IDENTITY_NOT_ESTABLISHED | ✅ 保持 | P0-A.3 G 层关闭（生产部署）后 |
| OAR_GATE_1_BLOCKED | ✅ 保持 | Gate-1（EV-EXT-01~06 全部关闭 + EV-EXT-07 核验完成）后 |
| PRODUCTION_NOT_READY | ✅ 保持 | 生产就绪清单全部满足 + G 层关闭后 |
| P0_A3_NOT_AUTHORIZED | ✅ 保持 | A 层授权后 |
| DESIGN_NOT_FROZEN | ✅ 保持 | FC-1~21 全部满足后 |
| TH-04/06/07/08/10/15 NOT_VERIFIED | ✅ 保持 | 阶段 1 Worker E2E 真实通过后 |
| FC-13 = 全部 UNKNOWN | ✅ 保持 | D-KNOWLEDGE~GROWTH 共 5 个签署后 |
| FC-14 = SECURITY_APPROVAL_REQUIRED | ✅ 保持 | SO 批准 B 或 C 后 |
| FC-15 = DB_MIGRATION_AUTHORIZATION_NOT_GRANTED | ✅ 保持 | Gate-1 关闭 + DB-05 评审后 |

---

**本文件为 R7 阶段后治理状态的唯一可信来源。任何 FC/DG/EV-EXT/BIZ/SEC/DB 状态变更必须在此更新。**
