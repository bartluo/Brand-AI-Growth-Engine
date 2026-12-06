# P0A2_R8_R1_FINAL_GOVERNANCE_MATRIX.md

**阶段**：P0-A.2-R8-R1 Final Governance Document Defect Reconciliation
**日期**：2026-12-06
**性质**：唯一权威状态矩阵（FC + DG + EV-EXT + BIZ + SEC + DB + Threat + 授权语义 + 依赖链）
**Git 基线**：HEAD = 45b773ba0f0733ca12df2576ddf35191796b83b6
**R8→R8-R1 修订**：13 项定点缺陷校正（R1-01~R1-13）
**R8 原始文件保留**：P0A2_R8_*.md 三份完整，不覆盖

---

## 一、FC-1～FC-21 完整矩阵

（R8 内容未变 — 交叉核验确认无 FC 状态矛盾）

| FC | 定义 | 当前状态 | 证据来源 | 阻塞等级 | 关闭条件 |
|---|---|---|---|---|---|
| FC-1 | Ed25519 非对称签名 | ✅ 满足 | SYS_ID_DESIGN | — | 设计明确 |
| FC-2 | 凭证字段和签名规范 | ✅ 满足 | FINAL_DESIGN_REVIEW_R6 | — | RFC 8785 + 21 canonical_fields |
| FC-3 | Scope 默认拒绝 | ✅ 满足 | SYS_ID_DESIGN | — | ScopeGrant 结构化 + None → fail-closed |
| FC-4 | Operation 三交集 | ✅ 满足 | SYS_ID_DESIGN | — | cred_ops ∩ requested ∩ worker_ops |
| FC-5 | 8 状态状态机 | ✅ 满足 | SYS_ID_DESIGN | — | 完整转换表 |
| FC-6 | Nonce + 重放防护 | ⚠️ DESIGN_GAP | SYS_ID_DESIGN | CONDITIONAL | DG-04 Redis 丢失恢复 |
| FC-7 | Fencing token | ⚠️ DESIGN_GAP | SYS_ID_DESIGN | HARD | DG-07 下游接口设计 |
| FC-8 | 密钥架构 | ❌ NOT_AUTHORIZED | R6_SECURITY_STATUS | HARD | SO 批准 B 或 C |
| FC-9 | 审计模型 | ⚠️ 部分满足 | SYS_ID_DESIGN | CONDITIONAL | DG-10 DB 授权 |
| FC-10 | DESIGN_GAP 清单完整 | ✅ 满足 | R6_AUTH_STATUS_MATRIX | — | 15 项完整 |
| FC-11 | Pipeline 业务幂等 | ❌ UNKNOWN | R6_PIPELINE_AUDIT | HARD | **DG-01-PHASE-1→2→3（三阶段）** |
| FC-12 | 原子领取事务细节 | ⚠️ DESIGN_GAP | SYS_ID_DESIGN | HARD | DG-02 claim SQL |
| FC-13 | 五类任务业务需求 | ❌ UNKNOWN | R6_BIZ_REQUIREMENTS | HARD | D-KNOWLEDGE~GROWTH 签署 |
| FC-14 | 密钥方案审批 | ❌ NOT_AUTHORIZED | R6_SECURITY_STATUS | HARD | SO 批准 B 或 C |
| FC-15 | DB 迁移授权 | ❌ NOT_AUTHORIZED | R6_SECURITY_STATUS | HARD | **三层独立授权**（§七 C 层） |
| FC-16 | Canonical Serialization | ✅ 满足 | FINAL_DESIGN_REVIEW_R6 | — | RFC 8785 |
| FC-17 | ScopeGrant 结构化 | ✅ 满足 | SYS_ID_DESIGN | — | model + fail-closed |
| FC-18 | fencing_version 单调递增 | ✅ 满足 | SYS_ID_DESIGN | CONDITIONAL | claim SQL |
| FC-19 | Pipeline 下游 fencing 接口 | ❌ DESIGN_GAP | R6_DESIGN_GAP_MATRIX | HARD | DG-07 + BIZ-03 |
| FC-20 | 密钥生命周期 | ❌ DESIGN_GAP | R6_DESIGN_GAP_MATRIX | CONDITIONAL | DG-15 + SO |
| FC-21 | Redis ↔ DB Outbox | ❌ DESIGN_GAP | R6_DESIGN_GAP_MATRIX | CONDITIONAL | DG-03（ISSUE-05）|

**FC 统计**：✅9 / ⚠️7 / ❌3 / ❌2 = 21

---

## 二、DG-01～DG-15 完整矩阵

### DG-01 三阶段拆分

| 阶段 | 内容 | 当前状态 | 关闭条件 | 依赖 | 阻塞 |
|---|---|---|---|---|---|
| PHASE-1 | 业务决策确认：P-IDEM-01~08 | BUSINESS_CONFIRMATION_REQUIRED | 8 项业务决策签署 | BIZ-01 | HARD |
| PHASE-2 | 幂等性技术设计审批 | DESIGN_REQUIRED | 5 类 Pipeline 幂等方案（L2+L3 分离 + ProviderError 闸门 + 成本上限）| PHASE-1 | HARD |
| PHASE-3 | 代码实施 + 测试验收 | **NOT_STARTED** | Pipeline 改造 + E2E 通过 | PHASE-2 + **E 层独立实施授权** | HARD |

### DG-02～DG-15

| DG | 对应 FC | 当前状态 | 关闭条件 | 依赖 | 阻塞 |
|---|---|---|---|---|---|
| DG-02 claim 事务 | FC-12 | DESIGN_REQUIRED | claim SQL（隔离级别 + FOR UPDATE SKIP LOCKED + 索引 + 超时）| EV-EXT-06A（§R1-13）| HARD |
| DG-03 Outbox | FC-21 | DESIGN_REQUIRED + ISSUE-05 | Outbox 方向（ISSUE-05）+ 补偿机制 | — | ❌ |
| DG-04 nonce 恢复 | FC-6 | DESIGN_REQUIRED | nonce key 方案（ISSUE-01）+ 恢复流程 | DG-03 | ❌ |
| DG-05 审计失败策略 | — | ✅ READY_FOR_IMPLEMENTATION | 三级策略已锁定 | — | — |
| DG-06 状态对账 | FC-21 | DESIGN_REQUIRED | 对账 cron + 超时阈值 + 自动修复闸门 | — | ❌ |
| DG-07 fencing 下游 | FC-19 | DESIGN_REQUIRED + BUSINESS_CONFIRMATION | Pipeline 接口 + fencing WHERE + BIZ-03 | FC-7 + BIZ-03 | HARD |
| DG-08 五类需求 | FC-13 | BUSINESS_CONFIRMATION_REQUIRED | D-KNOWLEDGE~GROWTH 签署 | — | HARD |
| DG-09 密钥架构 | FC-14 | SECURITY_APPROVAL_REQUIRED | SO 批准 B 或 C | — | HARD |
| DG-10 DB 迁移三层 | FC-15 | DB_AUTHORIZATION_REQUIRED | (a) 脚本设计 (b) dev/staging 执行 (c) 生产执行 | 见 §五.3 | HARD |
| DG-11 arq retry job_id | — | DESIGN_REQUIRED（技术验证）| arq 源码/测试确认 | — | ❌ |
| DG-12 canonical 未知字段 | FC-2 | ✅ READY | RFC 8785 锁定 | — | — |
| DG-13 ScopeGrant | FC-3 | ✅ READY | model + fail-closed | — | — |
| DG-14 fencing_version 递增 | FC-7 | ✅ READY（依赖 DG-07）| claim SQL + fencing WHERE | DG-07 | HARD |
| DG-15 密钥生命周期 | FC-20 | DESIGN_REQUIRED | key_id + 版本切换 + 撤销流程 | FC-14 | ❌ |

### DG 统计口径（R1-06 精确化）

**口径：按 DG 编号统计，DG-01 三阶段折叠为一个 DG-01 编号项**

| 状态 | 数量 | DG 编号 |
|---|---|---|
| READY_FOR_IMPLEMENTATION_REVIEW | 4 | DG-05 / DG-12 / DG-13 / DG-14 |
| DESIGN_REQUIRED | 6 | DG-02 / DG-03 / DG-04 / DG-06 / DG-11 / DG-15 |
| BUSINESS_CONFIRMATION_REQUIRED | 2 | DG-01 / DG-08 |
| DESIGN_REQUIRED + BUSINESS_CONFIRMATION | 1 | DG-07 |
| SECURITY_APPROVAL_REQUIRED | 1 | DG-09 |
| DB_AUTHORIZATION_REQUIRED | 1 | DG-10 |
| **总计（DG 编号数）** | **15** | DG-01～DG-15 |

**DG-01-PHASE-3 NOT_STARTED** 是 DG-01 关闭前的子状态，不单独计入 DG 编号统计。

---

## 三、EV-EXT-01～07 阻塞等级矩阵

| ID | 主题 | 关闭条件 | 阻塞等级 | 前置依赖 | 责任 |
|---|---|---|---|---|---|
| EV-EXT-01 | 生产 PG 实例清单 | OPS 脱敏实例清单（主/副本/灾备）+ 完整性声明 | HARD_BLOCKER | — | OPS |
| EV-EXT-02 | 网络入口/安全组 | OPS 网络拓扑 + 完整性声明 | HARD_BLOCKER | — | OPS |
| EV-EXT-03 | 配置覆盖链 | OPS 覆盖链分析 + 7 问完整性声明 | HARD_BLOCKER | — | OPS |
| EV-EXT-04 | Secret 存储/访问控制 | OPS+DBO 受控存储元数据 | HARD_BLOCKER | — | OPS+DBO |
| EV-EXT-05 | 独立密码/轮换流程 | OPS+DBO 轮换流程 + 验证时间 | HARD_BLOCKER | — | OPS+DBO |
| **EV-EXT-06A** | **身份分离策略（POLICY）** | **SO+DBO 书面签署身份分离/Owner/DEFAULT PRIVILEGES 策略（DEC-OAR6-POLICY）** — 可基于仓库静态证据 + E2E 参考实现签署，不要求真实创建账号 | **HARD_BLOCKER** | **— 无真实账号依赖**（但仍需 SO+DBO 正式签署程序）| SO+DBO |
| EV-EXT-06B | 迁移账号实施（IMPLEMENTATION）| 实际环境证据 + 独立账号创建 + Owner/DEFAULT PRIVILEGES 应用 | HARD_BLOCKER | DB-01 + DB-03 + DB-04 + EV-EXT-06A | DBO |
| **EV-EXT-07** | **vector/uuid-ossp 在线 trusted/version/owner** | **DBO 在线只读核验（须独立批准后连库）** — 真实生产环境 SQL 查询 | **CONDITIONAL_BLOCKER** | EV-EXT-06A + EV-EXT-06B | DBO |

### EV-EXT-07 PostgreSQL 查询设计（R1-04 修正）

**三查询独立，缺一不可。均为查询设计草案，未在生产执行。**

**(A) 已安装扩展事实核验**：
```sql
SELECT
    extname,
    extversion,
    extowner::regrole AS owner
FROM pg_extension
WHERE extname IN ('vector', 'uuid-ossp');
```

**(B) 扩展可用版本和默认版本**：
```sql
SELECT
    name,
    default_version,
    installed_version
FROM pg_available_extensions
WHERE name IN ('vector', 'uuid-ossp');
```

**(C) 扩展版本的 trusted/superuser 属性**：
```sql
SELECT
    name,
    version,
    superuser,
    trusted
FROM pg_available_extension_versions
WHERE name IN ('vector', 'uuid-ossp');
```

### EV-EXT-07 两个独立证据维度（R1-05）

| 维度 | 内容 | 证据形式 | 不能替代 |
|---|---|---|---|
| **维度 A：生产数据库扩展事实核验** | 真实生产 PG 实例上 vector/uuid-ossp 的 installed_version、trusted、superuser、owner 状态 | 在线 SQL 查询结果 | —（主证据） |
| **维度 B：bootstrap superuser 迁移路径可行性** | Phase 3D EV-REPO-06 L194 E2E 参考实现验证 bootstrap superuser 可预建 | 开发环境 E2E 参考实现日志 | 不能替代 A — 开发环境可行不代表生产可行 |

**无真实生产查询结果时，EV-EXT-07 正式状态 = NOT_VERIFIED**。不得仅凭 B 关闭 A。

---

## 四、六项 Worker E2E 威胁矩阵（R1-05 原始风险评级核对）

**原始风险评级证据**：STAGE_17_T4_P3_PRODUCTION_READINESS_P0A2_THREAT_MODEL.md（Phase 3D Threat Model 文档，已存在于仓库）

| 威胁 | 原始风险评级（Threat Model）| 原始依据 | 源码路径 | 验证状态 | NOT_VERIFIED 原因 | 证据文件 | 证据位置 |
|---|---|---|---|---|---|---|---|
| TH-04 | **Low** | Threat Model L68: "Worker L277 entity.brand_id != expected → fail" + 源码防护存在 | queue.py L277 | **NOT_VERIFIED** | PG 密码未知 + Worker 未真实启动 | THREAT_MODEL | L60-69 |
| TH-06 | **Low** | Threat Model L90: "Worker 重新 SessionLocal() 读 entity → entity.brand_id != expected → fail" | queue.py L277/L314/L352 | **NOT_VERIFIED** | 同上 | THREAT_MODEL | L82-91 |
| TH-07 | **Low** | Threat Model L101: "Worker ResolvedUser.load() 重新反查 + can_access_brand() 撤销后 fail-closed" | queue.py L286-295 + resolver.py L57-141 | **NOT_VERIFIED** | 同上 | THREAT_MODEL | L93-102 |
| TH-08 | **Low** | Threat Model L112: "resolver.py L63 user.status != 'active' → accessible_brand_ids 空集 → Worker fail" | resolver.py L62-65 | **NOT_VERIFIED** | 同上 | THREAT_MODEL | L104-113 |
| TH-10 | **Low** | Threat Model L135: "_validate_job_params L234 isinstance(str) → PermissionError → fail-closed" | queue.py L234-241 | **NOT_VERIFIED** | Worker 未启动 + Redis 状态未知 | THREAT_MODEL | L126-136 |
| TH-15 | **Low** | Threat Model L184: "arq Worker 每个任务独立处理，无共享全局状态；Worker 函数参数每次独立传入" | arq 设计 + queue.py Worker 函数签名 | **NOT_VERIFIED** | Worker 未启动 + system/system 依赖 System Identity | THREAT_MODEL | L177-185 |

**风险评级核对结论**：TH-04/06/07/08/10/15 全部 Low **有完整原始 Threat Model 依据**。THREAT_MODEL §三（L247-255）风险统计 Critical 3 / High 4 / Medium 8 / Low 6 / Total 21，与四项权威文档一致。**无 RISK_RATING_NOT_RECONFIRMED 项**。

**全部六项保持 NOT_VERIFIED**。本轮不执行 Worker E2E。

---

## 五、BIZ / SEC / DB 决策矩阵

### 5.1 业务确认

| ID | 内容 | 决策编号 | 必须签署 | 依赖 | 阻塞 |
|---|---|---|---|---|---|
| BIZ-01 | 五类任务 System Identity 需求 | D-KNOWLEDGE-01~D-GROWTH-01（5 个）| 业务负责人 | — | HARD |
| BIZ-02 | Pipeline 幂等闸门 | P-IDEM-01~08 | 业务+运维+DBA | BIZ-01 | HARD |
| BIZ-03 | fencing Pipeline 接口通过 | — | 产品负责人 | BIZ-01 + DG-07 草案 | HARD |

### 5.2 安全审批

| ID | 内容 | 必须签署 | 依赖 | 阻塞 |
|---|---|---|---|---|
| SEC-01 | Ed25519 密钥架构 B/C | SO 书面 | — | HARD |
| SEC-02 | scope 过宽风险接受边界 | SO 书面 | BIZ-01 | CONDITIONAL |
| SEC-03 | 密钥泄露应急方案 | SO + 运维 | SEC-01 | CONDITIONAL |

### 5.3 DB 授权（R1-07 FC-15 三层 + R1-13 EV-EXT-06A 依赖明确化）

| ID | 内容 | 必须签署 | 依赖 | 阻塞 | R1 修订 |
|---|---|---|---|---|---|
| DB-01 | KMS 强密码生成与轮换 | 运维 | — | HARD | — |
| DB-02 | 迁移账号归属 + 建号授权 | DBO + SO | **EV-EXT-06A**（策略决策已签署；策略内定义的 Owner/DEFAULT PRIVILEGES 模型，据此创建账号）| HARD | R1-13：明确 6A 无真实账号依赖，但策略内定义了账号模型 |
| DB-03 | 生产主机清单 | 运维 | — | HARD | — |
| DB-04 | 仓库外实例角色 | DBA | — | HARD | — |
| **DB-05a** | **DDL 设计评审（静态）** | DBA + 架构 | EV-EXT-06A（Owner 模型）+ DG-02（claim SQL）+ DG-14（fencing_version 字段）| CONDITIONAL | R1-07：明确设计评审所需全部前置 |
| **DB-05b** | **DDL dev/staging 隔离环境执行** | DBA + DevOps | DB-06（dev 连库可用）+ DB-05a 已评审 + 迁移脚本已创建 | CONDITIONAL | R1-07：隔离环境独立授权 |
| **DB-05c** | **DDL 生产环境执行授权** | **DBA + DBO + 项目负责人** | DB-05b 隔离验证通过 + 回滚验证通过 + EV-EXT-06B（账号已创建）+ 生产实例确认 + 备份恢复演练 + 生产执行窗口 | **HARD** | R1-07：明确生产执行授权必须包含 **7 项独立签署**（DBA/DBO/项目负责人 + 备份通过 + 回滚通过 + 窗口确认 + 实例确认）|
| DB-06 | dev/staging 连接验证 | DBA | DB-01 + DB-03 + DB-04 | CONDITIONAL（Worker E2E）| — |

### FC-15 关闭条件三层独立（R1-07 权威口径）

```
FC-15 NOT_AUTHORIZED 保持，直至：

层 (a) Alembic 脚本创建授权：
  依赖：DB-05a（EV-EXT-06A + DG-02 + DG-14）
  授权人：DBA + 架构负责人
  仅允许：创建/修改 Alembic 迁移脚本（不执行）
  不代表：(b) 或 (c) 已授权

层 (b) dev/staging 隔离环境执行授权：
  依赖：DB-06（dev 连库）+ 层 (a) 已授权 + 迁移脚本已创建
  授权人：DBA + DevOps
  必须额外：回滚验证通过
  仅允许：dev/staging 隔离环境执行（不生产）
  不代表：(c) 已授权

层 (c) 生产环境执行授权：
  依赖：层 (b) 已通过 + EV-EXT-06B（账号已创建）+ 7 项独立签署
  授权人：DBA + DBO + 项目负责人 + 备份/回滚/窗口全部签署
  仅允许：生产环境执行
  不代表：System Identity 可启用（需 G 层）

FC-15 总状态 = NOT_AUTHORIZED 直至 (c) 层签署
```

---

## 六、决策依赖关系链（R1-13 EV-EXT-06A 无依赖定义）

```
第一层：独立启动（互不阻塞）
  ┌─ OPS: EV-EXT-01/02/03/04/05（书面提交）
  ├─ SO: SEC-01（密钥架构 B/C）
  ├─ 业务: BIZ-01（5 个系统身份决策）
  └─ SO+DBO: EV-EXT-06A（身份分离策略）
     注意：6A "无依赖" = 不依赖真实迁移账号创建
     但仍需 SO+DBO 正式签署程序 + 基于仓库静态证据

第二层：第一层关闭后启动
  ┌─ BIZ-01 → DG-08 关闭 + BIZ-02/BIZ-03 可签署
  ├─ SEC-01 → DG-09 关闭 + DG-15 可设计
  └─ EV-EXT-06A → DB-02 可签署 + DB-05a（DDL 设计评审）可启动

第三层：进一步推进
  ┌─ DB-01/03/04（已在第一层后并行推进）→ EV-EXT-06B（账号实施）
  ├─ DB-02 + DG-02 + DG-14 设计 → DB-05a DDL 设计评审通过
  ├─ DB-05a + DB-06（dev 连库）→ 层 (a) Alembic 脚本可创建
  ├─ (a) 层 + DB-06 → (b) 层 dev/staging 可执行
  └─ BIZ-02 签署 → DG-01-PHASE-1 关闭 → DG-01-PHASE-2 设计

第四层：技术设计
  DG-02（claim 事务 SQL）— 无前置（第一层已开始设计）
  DG-07（fencing 下游接口）— BIZ-03 + DG-14
  DG-01（幂等）— PHASE-1 → PHASE-2 → PHASE-3（需 E 层独立授权）
  DG-15（密钥生命周期）— SEC-01

第五层：实现前置
  DG-02 + DG-07 + DG-01-PHASE-2 + DG-15 → 技术设计就绪
  然后 A 层 LIMITED 授权可获批 → 代码实施启动
```

**循环已消除**：DB-02 仅依赖 EV-EXT-06A（策略签署），EV-EXT-06A 不依赖 DB-01~04。

---

## 七、P0-A.3 七层授权矩阵（R1-01 Gate 命名 + R1-02 A 层精确 + R1-03 A/C 边界 + R1-08 E 层 + R1-09 LIMITED vs FULL）

### 命名空间定义（R1-01）

- **GATE-0 ～ GATE-6**：七层授权门禁（唯一用于授权门禁命名）
- **REVIEW-CHECK-0 ～ REVIEW-CHECK-4**：文档审查检查点（唯一用于文档审查命名，见 §FINAL_REPORT）

### 七层授权矩阵

| 层级 | 授权类型 | 对应 GATE | 必须关闭的硬门禁 | 允许动作 | **明确禁止** | 批准人 |
|---|---|---|---|---|---|---|
| **A** | **LIMITED_IMPLEMENTATION_AUTHORIZATION** | GATE-0 | Gate-0（R8-R1 文档人工验收）+ Gate-1（EV-EXT-01~05 + 06A）+ Gate-2（BIZ-01）+ Gate-3（SEC-01）+ Gate-4 部分（DB-01~04，不含 DB-05） | **仅以下 4 项允许**：<br>(1) Worker credential 验证链单元测试<br>(2) Nonce/JTI claim 事务单元测试<br>(3) 签发服务公钥生成（**禁止签发真实凭证**）<br>(4) DG-15 密钥生命周期技术设计文档撰写 | **(1) 创建/修改/执行任何 Alembic migration**<br>**(2) 在 dev/staging/prod 启用 Worker system 分支**<br>(3) 签发真实 System Identity 凭证<br>(4) Pipeline 幂等性代码改造（需 E 层）<br>(5) Worker E2E（需 F 层）<br>(6) 生产部署（需 G 层）| 项目负责人 |
| **B** | 密钥模块 LIMITED | GATE-3 | SEC-01 + DG-15 + SEC-03 | 实现签发服务代码 + 生成公钥 | 签发真实 System Identity 凭证 | SO + 技术 |
| **C-(a)** | DB Migration LIMITED（脚本设计）| GATE-4 | DB-05a + DG-02 + DG-14 | 创建 Alembic 0014 迁移脚本（不执行） | 执行任何 Alembic upgrade/downgrade | DBA |
| **C-(b)** | DB Migration LIMITED（隔离环境执行）| GATE-4 | **C-(a) 已获批** + DB-06（dev 连库） | dev/staging 隔离环境执行迁移 + 回滚验证 | 生产执行迁移 | DBA + DevOps |
| **C-(c)** | DB Migration FULL（生产执行）| GATE-4 | **C-(b) 已通过** + DB-05c 全部签署（DBA + DBO + 项目负责人 + 备份 + 回滚 + 窗口 + 实例确认） | 生产环境执行迁移 | 自动获得 System Identity 启用权限 | DBA + DBO + 项目负责人 |
| **D** | Worker credential LIMITED | GATE-4 | DG-02 + DG-07 + DG-12 + DG-13 + DG-14 + DG-15 + DB-06 | Worker credential 验证链实现（单元测试 + dev 集成） | 在生产启用 Worker system 分支 | 技术负责人 |
| **E** | Pipeline 幂等 LIMITED | GATE-2 | **DG-01-PHASE-1 关闭（BIZ-02 已签署）+ DG-01-PHASE-2 关闭（技术设计已审批）+ E 层独立书面实施授权** | Pipeline 幂等改造实施（PHASE-3）| 跳过幂等改造直接启用 System Identity | 技术负责人 + 业务负责人 |
| **F** | Worker E2E LIMITED | GATE-5 | D（Worker 已实现）+ C-(b)（dev/staging 已执行）+ 六项 Worker E2E **阶段 1 真实通过** | Worker E2E 验收 | 通过后直接生产部署（需 G 层）| QA + SO |
| **G** | **FULL_IMPLEMENTATION_AUTHORIZATION** | GATE-6 | **A~F 全部关闭 + OAR_GATE_1 关闭（EV-EXT-06B + EV-EXT-07 已核验）+ 生产就绪清单 + 项目负责人正式书面批准** | 生产部署 System Identity | 自动获得任何额外权限 | 项目负责人 + SO + DBO |

### 关键授权边界规则（R1-02/03/08 精确化）

| 规则 | 依据 |
|---|---|
| A 层允许动作 = 精确 4 项（Matrix §§七 权威口径）| R1-02 与 Final Report 矛盾修正 |
| A 层 **完全不授予任何 Alembic migration 权限**（创建/修改/执行均禁止）| R1-03 与 C 层边界明确化 |
| C-(a) 获批 ≠ C-(b) 获批 ≠ C-(c) 获批 | R1-07 FC-15 三层独立 |
| E 层获批 = 要求 DG-01-PHASE-1 + DG-01-PHASE-2 已关闭 **且 E 层独立书面授权**（不是自动获得）| R1-08 E 层独立授权条件 |
| A 层 LIMITED 获批 ≠ G 层 FULL 获批 | R1-09 LIMITED vs FULL 区分 |
| A 层 LIMITED 获批 ≠ System Identity 可在任何环境启用 | R1-09 |
| G 层是唯一 FULL 授权，触发 SYSTEM_IDENTITY_NOT_ESTABLISHED → ESTABLISHED | R1-09 |

---

## 八、六项 OPEN ISSUE 完整矩阵

（R8 内容未变 — R1 交叉核验确认无 OPEN ISSUE 状态被虚假关闭）

| Issue ID | 当前状态 | 责任 | 关闭条件 |
|---|---|---|---|
| ISSUE-01 nonce key 格式 | **OPEN** | 架构 | 方案选定 + Redis 存储策略 |
| ISSUE-02 状态机 DB 约束方式 | **OPEN** | 架构 + DBA | 方案选定 + DBA 评审 |
| ISSUE-03 arq job_timeout 信号 | **OPEN（NOT_VERIFIED）** | 技术 | 源码核对 + 单元测试 |
| ISSUE-04 arq Redis 序列化 | **OPEN（NOT_VERIFIED）** | 技术 | 验证脚本 + LPOP |
| ISSUE-05 Outbox 方向 | **OPEN** | 架构 | DB→Redis vs Redis→DB 方案对比 |
| ISSUE-06 E2E enqueue 边界 | **OPEN** | SO | SO 书面签署 |

---

## 九、最终状态保护（R1-09 LIMITED vs FULL 区分）

| 状态 | 当前值 | 改变条件 |
|---|---|---|
| SYSTEM_IDENTITY_NOT_ESTABLISHED | ✅ 保持 | **仅 GATE-6（FULL 授权）关闭后** |
| OAR_GATE_1_BLOCKED | ✅ 保持 | EV-EXT-01~06A 关闭 + EV-EXT-06B + EV-EXT-07 核验 |
| PRODUCTION_NOT_READY | ✅ 保持 | 生产就绪清单 + GATE-6 |
| P0_A3_LIMITED_NOT_AUTHORIZED | ✅ 保持 | GATE-0 关闭后（LIMITED 启动）|
| P0_A3_FULL_NOT_AUTHORIZED | ✅ 保持 | GATE-6 关闭后（FULL 生产部署）|
| DESIGN_NOT_FROZEN | ✅ 保持 | FC-1~21 全部满足后 |
| TH-04/06/07/08/10/15 NOT_VERIFIED | ✅ 保持 | Worker E2E 阶段 1 真实通过后 |
| FC-13 = UNKNOWN | ✅ 保持 | D-KNOWLEDGE~GROWTH 签署 |
| FC-14 = SECURITY_APPROVAL_REQUIRED | ✅ 保持 | SO 批准 B 或 C |
| FC-15 = DB_MIGRATION_AUTHORIZATION_NOT_GRANTED | ✅ 保持 | C-(c) 层 7 项签署后 |

---

**本文件 = 唯一权威状态矩阵。任何状态变更必须在此更新。其他两份 R8-R1 文件引用本文件。**
