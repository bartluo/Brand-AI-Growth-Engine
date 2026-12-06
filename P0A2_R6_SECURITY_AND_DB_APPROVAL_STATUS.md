# P0A2_R6_SECURITY_AND_DB_APPROVAL_STATUS.md

**阶段**：P0-A.2-R6 Pre-Implementation Governance
**日期**：2026-12-05
**性质**：密钥架构 + DB 迁移审批专项核实（支撑 FC-14 / FC-15 / DG-09 / DG-10）
**核心原则**：倾向 ≠ 批准。任何未经正式书面授权的方案一律保持 NOT_AUTHORIZED。

---

## 一、密钥架构审批现状（FC-14）

### 1.1 A/B/C 三方案定义

| 方案 | 描述 | 私钥存储位置 | 签发权限 | 密钥轮换 | 撤销机制 | Worker 验签 |
|---|---|---|---|---|---|---|
| **A 同进程签发** | Python ed25519 库在 Worker/API 进程内直接加载私钥并签发 | 进程内存（来自文件/env） | 进程所有者 | 手动 | 手动删除文件 | 内置 ed25519 验签库 |
| **B 独立签发服务** | 独立 HTTP/gRPC 服务持有私钥，Worker 通过 API 请求签发 | 独立服务内存 | 签发服务（独立进程/容器） | 独立轮换机制 | 服务端撤销列表 | 内置 ed25519 验签库 |
| **C KMS/HSM 私钥签名** | 调用云厂商 KMS/HSM 的 `sign()` API，私钥永不出硬件边界 | KMS/HSM 硬件中 | 仅 KMS 所有者可 rotate/delete | KMS 原生周期轮换 | KMS Key ID 禁用 | 内置 ed25519 验签库 |

### 1.2 三维对比

| 维度 | A | B | C |
|---|---|---|---|
| 私钥隔离 | ❌ **最差** — 私钥与 Worker/API 进程同进程，进程泄露 = 私钥泄露 | ✅ 好 — 签发服务独立进程，即使 Worker 被攻破私钥仍安全 | ✅ **最佳** — 私钥永不出硬件边界，API 调用仅返回签名 |
| 签发权限控制 | ❌ 进程权限即签发权限 | ✅ 签发服务独立鉴权 | ✅ IAM 策略精细化控制 sign 调用 |
| Worker 验签开销 | ✅ 极低（本地） | ✅ 极低（本地） | ✅ 极低（本地） |
| 密钥轮换复杂度 | ❌ 手动重启所有进程 | ⚠️ 签发服务重启 + 密钥热更新 | ✅ KMS 自动轮换（AWS 默认 1 年） |
| 撤销机制 | ❌ 手动删除私钥文件 | ✅ 签发服务维护 revocation list | ✅ KMS key_id 禁用 = 立即停止签发 |
| 密钥泄露影响面 | ❌ 签发者私钥 = 系统身份伪造权限 | ⚠️ 签发服务是单点（但单点隔离了 Worker 影响） | ✅ KMS 泄露需要物理硬件 access key 同时泄露 |
| 部署依赖 | ✅ 无额外依赖 | ❌ 需额外服务部署 + 运维 | ❌ 需云厂商 KMS + 调用凭据 |
| 审计能力 | ❌ 仅应用日志 | ✅ 签发服务 API 日志 | ✅ CloudTrail / KMS API 日志原生审计 |
| 灾难恢复 | ❌ 私钥文件丢失 = 系统身份永久不可用 | ⚠️ 需备份签发服务密钥 | ✅ KMS 备份 + 多区域复制 |
| 合规要求 | ❌ 不满足 SOX/PCI/HIPAA | ⚠️ 部分满足 | ✅ 原生合规 |

### 1.3 当前设计文档的倾向（非批准）

**FACT**：R6 阶段之前的设计文档中：
- `DESIGN.md` 曾提到 "A 作为开发环境快速启动方案，B 作为中期生产方案"
- `FINAL_DESIGN_REVIEW_R6.md` 补充 "C 作为长期目标"
- **上述均为技术倾向，不是正式安全审批**

### 1.4 正式审批状态

| 审批项 | 审批主体 | 所需输入 | 状态 | 证据 |
|---|---|---|---|---|
| Ed25519 三方案技术选型 | Security Officer (SO) | 完整 A/B/C 对比 + 推荐方案 + 迁移路径 | **NOT_GRANTED** | NOT_FOUND 审批记录 |
| 密钥隔离等级批准 | Security Officer | 私钥泄露影响面分析 | **NOT_GRANTED** | NOT_FOUND 审批记录 |
| 密钥轮换策略 | DevOps | 轮换周期 + 停机窗口 | **NOT_GRANTED** | NOT_FOUND 审批记录 |
| 撤销机制设计 | Security Officer | 紧急响应流程 | **NOT_GRANTED** | NOT_FOUND 审批记录 |
| 密钥泄露应急方案 | 运维负责人 | 隔离/吊销/重签/审计流程 | **NOT_GRANTED** | NOT_FOUND 审批记录 |
| KMS/HSM 供应商选型（如选 C） | 架构负责人 | 费用评估 + 合规性 | **NOT_GRANTED** | NOT_FOUND 审批记录 |
| 独立签发服务部署方案（如选 B） | DevOps | 容器编排 + 监控 + 高可用 | **NOT_GRANTED** | NOT_FOUND 审批记录 |

### 1.5 A 方案的边界（必须明确）

> **A 方案 = 仅限本地开发/实验环境，绝不能作为任何生产过渡方案**

A 方案的"快速启动"诱惑必须被隔离到：
- 本地 dev shell
- CI unit test
- 临时实验分支

A 方案**不得**：
- 进入 staging / production 环境
- 提交任何真实私钥（即使是测试用）到 Git
- 写入 .env / 部署配置 / Docker secrets
- 出现在任何 System Identity 生产路径中

### 1.6 审批流程建议

```
FC-14 关闭路径:
  1. 安全团队出具 Ed25519 密钥架构正式技术评估报告（包含 B/C 推荐）
  2. SO 书面批准 B 或 C（或分阶段：先 B 后升级 C）
  3. 审批记录存档
  4. 如有 KMS/HSM 选型：并行启动 FC-14.1 KMS 供应商采购流程
  5. 如有签发服务：并行启动 FC-14.2 微服务部署设计
  6. 最终 FC-14 标记为 SECURITY_APPROVED
```

### 1.7 当前状态

| 事项 | 状态 |
|---|---|
| Ed25519 算法 | ✅ **已确定**（非 HMAC，基于 Curve25519） |
| A/B/C 三方案技术分析 | ✅ **已完成**（本文件 1.2 节） |
| 生产方案推荐 | ⚠️ **B/C 倾向，无正式批准** |
| A 方案使用边界 | ✅ **已锁定**（仅开发/实验，不入 staging/prod） |
| 正式安全审批 | **❌ SECURITY_APPROVAL_REQUIRED** |
| 任何真实密钥生成 | **❌ 禁止（本阶段 + 未审批前）** |
| 密钥写入 env / .env / 部署配置 | **❌ 禁止** |

---

## 二、DB 迁移授权现状（FC-15）

### 2.1 待迁移的 4 张 System Identity 表

| # | 表名 | 来源 | 状态 |
|---|---|---|---|
| 1 | `system_identities` | System Identity Design | **NOT_CREATED** |
| 2 | `identity_permissions` | System Identity Design | **NOT_CREATED** |
| 3 | `identity_revocations` | System Identity Design | **NOT_CREATED** |
| 4 | `task_audit_logs` | System Identity Design | **NOT_CREATED** |

### 2.2 当前 DB 迁移历史（FACT）

- Alembic 迁移 0001-0013 共 13 个，**零 system_identity 相关表**
- 仓库中不存在 system_identity.py model
- PostgreSQL 当前角色：应用 = `bage`（生产迁移 = 应用 = 超管身份复用）
- 外键扩展（`vector`, `uuid-ossp`）在 Phase 3D.3B 报告中列为 EV-EXT-07 UNKNOWN（生产 trusted 标记待核验）

### 2.3 所需的 DB 迁移审批项

| 审批项 | 审批主体 | 所需输入 | 状态 | 证据 |
|---|---|---|---|---|
| 4 张表 DDL 正式批准 | DBA + 架构负责人 | CREATE TABLE 完整 SQL + 索引/约束/外键 | **NOT_GRANTED** | NOT_FOUND |
| 迁移脚本（Alembic）授权 | DBA | migration.py 文件 | **NOT_GRANTED** | NOT_FOUND（尚未创建迁移） |
| 生产执行窗口批准 | DBA + 运维负责人 | 迁移时间 + 停机窗口 | **NOT_GRANTED** | NOT_FOUND |
| 备份与恢复方案 | DBA + 运维负责人 | 迁移前全量备份 + 回滚脚本 + 恢复时间 | **NOT_GRANTED** | NOT_FOUND |
| RLS 影响评估 | 架构负责人 | 4 张表是否需 RLS + 与现有 RLS 兼容性 | **NOT_GRANTED** | NOT_FOUND |
| PostgreSQL 权限变更 | DBA | 4 张表的 OWNER / GRANT / DEFAULT PRIVILEGES | **NOT_GRANTED** | NOT_FOUND |
| 测试环境迁移验证 | QA | dev/staging 迁移成功报告 + 回滚验证 | **NOT_GRANTED** | NOT_FOUND |
| 迁移责任人 | DBO / DBA | 负责人姓名 + 联系渠道 | **NOT_GRANTED** | NOT_FOUND |

### 2.4 PostgreSQL 密码恢复状态（FACT + 明确边界）

| 事项 | 状态 | 说明 |
|---|---|---|
| 生产数据库主机 | UNKNOWN（仓库仅证容器内 postgres:5432，compose 开发库用 5434） | Phase 3D.3B.11 EV-EXT-01 UNKNOWN |
| 生产密码 | **未知** | 本阶段未尝试任何密码恢复/重置/连接 |
| 当前连接串来源 | 应用从环境变量 DATABASE_URL 读取 | 具体值在生产注入方式 = Phase 3D.3B.11 EV-EXT-03 UNKNOWN |
| KMS / Secret Manager | **DEPENDENCY（NOT_READY）** | Phase 3D.3B.11 EV-EXT-04/DEP-1 统一标记 |
| 三密码独立模式 | 仅在 E2E 测试代码中体现（非生产决策） | Phase 3D.3B.11 EV-EXT-05 UNKNOWN |
| 本阶段是否尝试恢复密码 | **否 — 严格禁止** | 本阶段为只读调查 |
| 下一阶段是否允许恢复密码 | **需 DBA 明确授权** | |

### 2.5 迁移依赖汇总（来自既有 Phase 3D.3B.11 报告）

> 以下依赖直接阻碍 System Identity 迁移，不关闭则 DB 迁移无法执行：

| 依赖 | 来源 | 关闭要求 |
|---|---|---|
| DEP-1 KMS 强密码生成与轮换策略 | Phase 3D.3B.11 + DEP-1 | 运维提供 KMS 方案 |
| DEP-2 迁移账号、对象 owner、默认 ACL 关系 | Phase 3D.3B.11 + DEP-2 | 迁移流程归属与建号授权 |
| UNKNOWN-2 生产数据库主机权威清单 | Phase 3D.3B.11 + UNKNOWN-2 | 运维提供 |
| UNKNOWN-3 仓库外实例角色/连接 | Phase 3D.3B.11 + UNKNOWN-3 | DBA 提供 |
| EV-EXT-07 vector 扩展 trusted 标记 | Phase 3D.3B.11 | DBA 在生产实例核验 |
| PENDING 列级 GRANT 清单 | Phase 3D.3B.11 | 逐表确认 |

### 2.6 审批流程建议

```
FC-15 关闭路径（前置依赖必须先关闭）:
  1. [前置] Phase 3D.3B.11 六项依赖（DEP-1/2, UNKNOWN-2/3, EV-EXT-07, PENDING）必须全部关闭
  2. 4 张表 DDL 正式评审（DBA + 架构）
  3. 创建 Alembic 迁移 0014_system_identity_tables.py
  4. dev 环境迁移验证 + 回滚验证
  5. staging 环境迁移验证（含 RLS 影响）
  6. 正式 DB 迁移申请单填写（执行窗口 + 责任人 + 备份/回滚方案）
  7. DBO/DBA 书面批准
  8. 最终 FC-15 标记为 DB_MIGRATION_AUTHORIZED
```

### 2.7 当前状态

| 事项 | 状态 |
|---|---|
| 4 张表 SQL 设计 | ✅ 在 System Identity Design 文档中存在（非正式 DDL 评审） |
| Alembic 迁移脚本 | ❌ **NOT_CREATED** |
| 6 项前置依赖 | ❌ **全部未关闭** |
| 备份与回滚方案 | ❌ NOT_FOUND |
| 执行窗口 | ❌ NOT_FOUND |
| 正式 DB 迁移授权 | **❌ DB_MIGRATION_AUTHORIZATION_NOT_GRANTED** |

---

## 三、综合审批状态矩阵

| FC | 内容 | 审批类型 | 当前状态 | 阻塞后续 |
|---|---|---|---|---|
| FC-8 | 密钥架构选型 | 安全审批 | SECURITY_APPROVAL_REQUIRED | ✅ 阻塞 System Identity 实施 |
| FC-14 | 密钥方案正式批准 | 安全审批 | SECURITY_APPROVAL_REQUIRED | ✅ 阻塞 credential 签发 |
| FC-15 | DB 迁移授权 | DBA/DBO 审批 | DB_MIGRATION_AUTHORIZATION_NOT_GRANTED | ✅ 阻塞 4 张表创建 |
| — | Phase 3D.3B.11 DEP-1 KMS | 运维审批 | DEPENDENCY | ✅ 阻塞 FC-15 |
| — | Phase 3D.3B.11 DEP-2 迁移账号 | DBA 审批 | DEPENDENCY | ✅ 阻塞 FC-15 |
| — | Phase 3D.3B.11 UNKNOWN-2/3 主机拓扑 | 运维审批 | UNKNOWN | ✅ 阻塞 FC-15 |
| — | Phase 3D.3B.11 EV-EXT-07 vector trusted | DBA 核验 | UNKNOWN | ⚠️ 不直接阻塞但影响 |

### 审批状态链

```
FC-15 (DB迁移) ─────────── 被阻塞 ──────────┐
  │ DEP-1 KMS                      UNKNOWN-2/3 主机
  │ DEP-2 迁移账号
  │
  └──→ 关闭依赖 → 4张表DDL → Alembic → 环境验证 → 生产授权

FC-14 (密钥) ──→ 安全评估报告 → SO 批准 → B/C 选型确定 → 签发方案设计

两者是独立的审批流，但共同阻塞 System Identity 实施
```

---

## 四、严格禁止事项（当前阶段 + 未审批前）

| 禁止项 | 原因 |
|---|---|
| 生成任何 Ed25519 私钥 | 无审批 + 无安全存储 + 无轮换机制 |
| 生成任何 System Identity 凭证 | 无审批 + 无密钥 |
| 创建 alembic 迁移 0014 | 无 DB 授权 |
| 执行任何 DDL 变更 | 无 DB 授权 |
| 修改生产密码 / DATABASE_URL | 无 DBA 授权 + 密码未知 |
| 将私钥写入 .env / 环境变量 | 无审批 + 违反 3D.3B.11 禁止入 Git/日志 |
| 伪造或假设 SO/DBA 已批准 | 违反证据优先原则 |

---

## 五、当前状态锁定

| 事项 | 状态 |
|---|---|
| FC-14 密钥审批 | **SECURITY_APPROVAL_REQUIRED** |
| FC-15 DB 迁移授权 | **DB_MIGRATION_AUTHORIZATION_NOT_GRANTED** |
| KMS/SECRETS Manager | **DEPENDENCY（NOT_READY）** |
| 生产数据库主机 | **UNKNOWN** |
| 生产密码 | **UNKNOWN（未尝试恢复）** |
| 任何真实密钥生成 | **严格禁止** |
| 任何真实凭证创建 | **严格禁止** |
| 任何 DB 迁移执行 | **严格禁止** |

---

**本文件为密钥架构审批和 DB 迁移授权的唯一可信来源。**
