---
document_id: ORG-HR-001
document_type: 高风险操作审批流程
authority_source: PENDING_ORG_APPROVAL（必须与 ORG-ART-001 最高决策机构一致）
effective_date: PENDING_ORG_APPROVAL
scope: Brand AI Growth Engine 项目及本组织范围
supersedes: 无
approval_status: PENDING_ORG_APPROVAL
depends_on: ORG-ART-001 + ORG-POS-001 + ORG-PERM-001
---

# 高风险操作审批流程

> **前置依赖**：ORG-ART-001 + ORG-POS-001 + ORG-PERM-001 生效后由其声明的最高决策机构批准。
> **本文件目的**：给 EV-EXT-07 四阶段状态机 + 五岗位职责分离提供正式制度依据。

---

## 1. 高风险操作定义与范围

### 1.1 强制纳入范围

| 类别 | 具体操作 | 风险等级 |
|---|---|---|
| **数据库** | 生产迁移（DB.MIGRATION.EXECUTE）、数据恢复（DB.RESTORE.EXECUTE）、DB 角色变更（DB.ROLE.MANAGE）、DB ACL 变更（DB.ACL.MANAGE）、批量数据删除 | 极高 |
| **Secret** | Secret 内容读取（SECRET.VALUE.READ）、Secret 轮换（SECRET.ROTATE）、Secret 紧急撤销（SECRET.REVOKE） | 极高 |
| **权限** | GRANT/REVOKE DB 权限、super_admin 用户创建/修改、RBAC 角色批量变更 | 极高 |
| **生产配置** | 生产环境变量变更、JWT 密钥轮换、审计日志策略变更 | 高 |
| **安全策略** | 安全策略关闭、独立治理岗位权限变更 | 极高 |

### 1.2 不纳入范围

- 日常业务操作（业务数据 CRUD，按业务常规流程走）
- DEV/STAGING 环境操作（开发环境可简化）
- 非生产 DB 备份（DB.BACKUP.EXECUTE，常规）

---

## 2. 四阶段状态机（预填充，组织方确认即生效）

```
① NOT_REQUESTED ──── 申请人提交 HIGH_RISK.REQUEST ────② AUTHORIZATION_PENDING
                                                          │
                                            GOV-02 独立审批 HIGH_RISK.APPROVE
                                                          │
                                                          ▼
                                           ④ VERIFIED ←── ③ AUTHORIZED_NOT_EXECUTED
                                               │              │
                                        GOV-03 独立验证    执行人 HIGH_RISK.EXECUTE
                                               │
                                        任何阶段可触发 HIGH_RISK.REVOKE → 回到 NOT_REQUESTED
```

| 阶段 | 含义 | 谁负责 | 系统权限 |
|---|---|---|---|
| NOT_REQUESTED | 操作未申请 | — | — |
| AUTHORIZATION_PENDING | 已申请，等待独立授权人审批 | **GOV-02 独立授权岗** | HIGH_RISK.APPROVE |
| AUTHORIZED_NOT_EXECUTED | 已授权，等待执行 | 执行人（可以 = 申请人） | HIGH_RISK.EXECUTE |
| VERIFIED | 已执行，独立验证人已验证 | **GOV-03 独立验证岗** | HIGH_RISK.VERIFY |

### 2.1 允许申请人 = 执行人（例外）

- DB 迁移中，申请人 DBO（ORG-03）= 执行人 DBO（ORG-03）**允许**
- 但独立授权人（GOV-02）**不得**与申请人/执行人为同一人
- 独立验证人（GOV-03）**不得**与执行人为同一人
- 独立监督人（GOV-01）**不得**与授权人/验证人为同一人

### 2.2 五岗位职责汇总

| 角色 | 目标岗位 | 系统权限 | SoD 约束 |
|---|---|---|---|
| 申请人 | ORG-03（DBO）等 | HIGH_RISK.REQUEST | — |
| **独立授权人** | **GOV-02** | HIGH_RISK.APPROVE | 不得 = 申请人 / 执行人 / 验证人 |
| 执行人 | ORG-03（DBO）等 | HIGH_RISK.EXECUTE + 操作权限 | 可以 = 申请人，但不得 = 独立授权/验证 |
| **独立验证人** | **GOV-03** | HIGH_RISK.VERIFY + 只读验证权限 | 不得 = 执行人 |
| **独立监督人** | **GOV-01** | AUDIT.RECORD.READ | 不得 = 授权人 / 验证人；只能审查证据 |

---

## 3. 完整审批流程（9 步）

```
Step 1 申请人提交 HIGH_RISK.REQUEST
        │  提交内容：操作类型、范围、理由、影响评估、执行时间窗口、回滚方案
        │
Step 2 系统自动 SoD 检查
        │  检测申请人是否兼任独立授权/验证角色 → 冲突 → 自动阻断
        │
Step 3 ── GOV-02 独立授权人 HIGH_RISK.APPROVE ── 审批
        │  审查：理由是否充分 / 影响是否可接受 / SoD 是否完整 / 回滚方案是否可行
        │  结果：APPROVED / REJECTED / REQUEST_MORE_INFO
        │
Step 4 进入 AUTHORIZED_NOT_EXECUTED 状态
        │  授权有时间绑定（最长 8 小时），过期自动撤销
        │
Step 5 执行人 HIGH_RISK.EXECUTE 执行操作
        │  执行内容必须严格匹配授权范围
        │  执行过程全程审计
        │
Step 6 ── GOV-03 独立验证人 HIGH_RISK.VERIFY ── 验证
        │  验证：执行范围是否匹配授权范围 / 执行结果是否符合预期 / 无副作用
        │  结果：VERIFIED / FAILED（触发回滚）
        │
Step 7 进入 VERIFIED 状态
        │
Step 8 任何阶段可触发 HIGH_RISK.REVOKE（GOV-02 或 GOV-03）
        │  紧急场景口头授权 + 事后书面
        │
Step 9 全链路审计记录归档（GOV-01 可独立复核）
```

---

## 4. 紧急情况处理

### 4.1 无可用独立授权人

| 场景 | 处理 |
|---|---|
| GOV-02 岗位无人 / 不可用 | **AUTHORITY_NOT_ESTABLISHED** 补齐前，任何高风险操作暂停，不得在无独立授权情况下执行 |
| GOV-02 可用但被 self-approve 冲突阻断 | 临时由 GOV-01 独立复核岗代理授权，事后补 GOV-02 审批记录 |

### 4.2 紧急撤销

| 场景 | 处理 |
|---|---|
| Secret 已泄露、需要立即撤销 | **GOV-02 HIGH_RISK.REVOKE** 口头授权 + 30 分钟内完成书面记录 + SECRET.REVOKE 执行 |
| DB 迁移导致数据损坏 | **GOV-03 HIGH_RISK.REVOKE** 触发回滚脚本 + 独立验证回滚结果 |

### 4.3 超时处理

| 场景 | 处理 |
|---|---|
| 授权有效期超过 8 小时未执行 | 系统自动撤销授权（HIGH_RISK.REVOKE），需重新申请 |
| 验证超过 2 小时未完成 | 升级到 GOV-01 独立复核岗 + 自动撤销授权 |

---

## 5. 待组织方确认的 4 处关键位置

| 位置 | 字段 | 如何填写 |
|---|---|---|
| 1 | authority_source | 替换为最高决策机构名称 |
| 2 | effective_date | 替换为确认日期 |
| 3 | 四阶段状态机 + 五岗位职责分离 | 逐条 ✅ / ⚠️ / ❌ |
| 4 | 紧急情况处理流程 | 逐条 ✅ / ⚠️ / ❌ |

---

## 6. 签字/确认区

| 角色 | 姓名 | 签字/确认 | 日期 |
|---|---|---|---|
| 最高决策机构代表 | | **PENDING_ORG_APPROVAL** | |
| 安全负责人（ORG-04 或代行人） | | **PENDING_ORG_APPROVAL** | |

---

## 7. 生效条件 + 当前状态

**生效条件**：ORG-ART-001 + ORG-POS-001 + ORG-PERM-001 已生效 + 所有 PENDING 标记替换 + 最高决策机构代表签字 + Git 提交。

**当前状态**：本文件未生效。EV-EXT-07 维持 NOT_REQUESTED。GOV-02/GOV-03 维持 POSITION_DEFINED / NOT_ASSIGNED / NOT_GRANTED。
