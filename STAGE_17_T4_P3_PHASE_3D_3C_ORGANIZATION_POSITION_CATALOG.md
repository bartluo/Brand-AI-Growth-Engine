# Phase 3D.3C — 组织岗位目录与岗位说明书

| 项 | 值 |
|---|---|
| 性质 | 岗位体系定义；**不是个人任命、不是系统授权、不签发任何生效文件** |
| 基线 | `master` / `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 当前所有岗位状态 | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

---

## 0. 通用字段定义（所有岗位说明书统一适用）

| # | 字段 | 含义 | 本阶段值 |
|---|---|---|---|
| 1 | position_id | 岗位编号（ORG/GOV/SYS/BIZ 前缀） | 各岗位指定编号 |
| 2 | position_name | 正式岗位名称 | 各岗位指定名称 |
| 3 | position_category | 岗位类别 | 管理/独立治理/系统管理/业务操作 |
| 4 | position_purpose | 岗位目的（一段话） | — |
| 5 | core_responsibilities | 核心职责（要点列表） | — |
| 6 | daily_activities | 日常工作 | — |
| 7 | decision_authority | 决策权限（可批准什么） | — |
| 8 | approval_authority | 审批权限（可审批什么） | — |
| 9 | system_operations | 系统操作权限（可操作什么系统功能） | **仅定义"可申请权限"范围，不授予** |
| 10 | data_access_scope | 数据访问范围 | 同上 |
| 11 | prohibited_actions | 禁止事项 | 清单 |
| 12 | reports_to | 汇报关系（岗位编号，不绑定具体人） | — |
| 13 | supervision | 监督关系（谁可以独立监督该岗位） | — |
| 14 | must_separate_from | 必须分离的其他岗位编号 | SoD 清单 |
| 15 | conflict_of_interest | 利益冲突要求 | — |
| 16 | qualification_requirements | 岗位任职资格 | — |
| 17 | appointment_approval | 任命审批要求（谁批准岗位任命） | — |
| 18 | permission_lifecycle | 权限申请和撤销要求 | — |
| 19 | audit_requirements | 审计要求 | — |
| 20 | current_state | 当前岗位状态 | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

**禁止行为**：不得将罗聪/罗明登记为任何岗位的正式任职人员；不得生成签署/生效文件；不得将历史聊天中的人员确认转换为本阶段人事任命。

---

## 1. A 类：管理岗位（5 个）

### ORG-00 — 总经理（General Manager）

| 字段 | 值 |
|---|---|
| position_id | ORG-00 |
| position_name | 总经理 |
| position_category | 管理岗位 |
| position_purpose | 组织级最高授权、制度批准和重大事项最终决策 |
| core_responsibilities | ① 批准组织岗位体系 ② 批准岗位职责和权限政策 ③ 批准岗位任命 ④ 批准权限分配规则 ⑤ 审批重大例外事项 |
| decision_authority | 制度批准权、岗位体系批准权、重大例外事项审批权 |
| approval_authority | 岗位任命审批、高风险操作例外批准 |
| system_operations | 可申请：ORG.POLICY.APPROVE、POSITION.ASSIGN（**不自动获得 DB.SUPER_USER、SECRET.VALUE.READ 等**） |
| prohibited_actions | ① 不得因组织管理地位自动拥有数据库超级用户 ② 不得自动拥有 Secret 内容读取权限 ③ 不得代替独立治理岗位执行独立复核 |
| reports_to | —（最高层级） |
| supervision | **GOV-01 / GOV-02 / GOV-03**（独立治理岗位可监督组织级决策） |
| must_separate_from | GOV-01、GOV-02、GOV-03（独立治理岗位不能由被治理岗位兼任） |
| conflict_of_interest | 不得兼任独立治理岗位；审批高风险操作时不得为自己申请的操作批准 |
| current_state | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

### ORG-01 — 项目负责人

| 字段 | 值 |
|---|---|
| position_id | ORG-01 |
| position_name | 项目负责人 |
| core_responsibilities | 项目目标/资源/进度/风险/交付管理 |
| decision_authority | 项目范围内资源调度、风险决策 |
| prohibited_actions | 不得兼任独立复核/独立授权岗位（GOV-01/02）；不得批准自己申请的高风险操作 |
| reports_to | ORG-00 |
| must_separate_from | GOV-01、GOV-02、DBO（ORG-03）审批 DB 操作时申请人不得兼任 |
| current_state | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

### ORG-02 — 运营负责人

| 字段 | 值 |
|---|---|
| position_id | ORG-02 |
| position_name | 运营负责人 |
| core_responsibilities | 日常业务运营和业务流程管理 |
| reports_to | ORG-01 |
| must_separate_from | BIZ-01 业务负责人（业务审批与运营执行分离） |
| current_state | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

### ORG-03 — 数据库负责人（DBO）

| 字段 | 值 |
|---|---|
| position_id | ORG-03 |
| position_name | 数据库负责人 |
| core_responsibilities | DB 架构/迁移/备份/恢复/数据完整性 |
| system_operations | 可申请：DB.METADATA.READ、DB.MIGRATION.EXECUTE（生产需独立审批） |
| prohibited_actions | ① 不得自己申请/自己批准 EV-EXT-07 等高风险操作 ② 不得兼任独立授权岗位 GOV-02 ③ 不得兼任独立验证岗位 GOV-03 |
| must_separate_from | GOV-02（独立授权审批）、GOV-03（独立执行验证）、GOV-01（独立复核） |
| current_state | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

### ORG-04 — 安全负责人

| 字段 | 值 |
|---|---|
| position_id | ORG-04 |
| position_name | 安全负责人 |
| core_responsibilities | 安全策略/身份权限/凭据治理/安全事件 |
| system_operations | 可申请：SECURITY.POLICY.MANAGE、SECRET.METADATA.READ（内容读取需独立审批） |
| prohibited_actions | 不得兼任 GOV-01/02/03 独立治理岗位 |
| must_separate_from | GOV-01、GOV-02、GOV-03 |
| current_state | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

---

## 2. B 类：独立治理岗位（3 个，核心 SoD 角色）

### GOV-01 — 独立复核与监督负责人

| 字段 | 值 |
|---|---|
| position_id | GOV-01 |
| position_name | 独立复核与监督负责人 |
| core_responsibilities | 独立审查证据/结论/整改/治理流程 |
| system_operations | 可申请：AUDIT.RECORD.READ、AUDIT.EVIDENCE.READ（**不自动获得生产操作权限**） |
| prohibited_actions | ① 不得被任何管理岗位的自我检查替代 ② 不得兼任 ORG-0X 管理岗位或 SYS-0X 系统岗位 ③ 不得将自身复核意见当成原始业务证据 |
| reports_to | ORG-00 |
| must_separate_from | ORG-00/01/02/03/04、SYS-01/02/03/04、BIZ-01/02 |
| current_state | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

### GOV-02 — 独立授权审批负责人

| 字段 | 值 |
|---|---|
| position_id | GOV-02 |
| position_name | 独立授权审批负责人 |
| core_responsibilities | 独立审批受控高风险操作 |
| system_operations | 可申请：HIGH_RISK.APPROVE |
| prohibited_actions | 不得批准自己申请的任何高风险操作（No Self-Approval） |
| must_separate_from | **所有申请人岗位**（ORG-03 DB 迁移申请、SYS-01 Secret 申请等） |
| current_state | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

### GOV-03 — 独立执行验证负责人

| 字段 | 值 |
|---|---|
| position_id | GOV-03 |
| position_name | 独立执行验证负责人 |
| core_responsibilities | 独立验证高风险操作的执行范围和结果 |
| system_operations | 可申请：AUDIT.RECORD.READ + 受控只读验证权限 |
| prohibited_actions | 不得执行自己验证的操作（No Self-Verification） |
| must_separate_from | **所有执行人岗位**（ORG-03 DB 迁移执行、SYS-01 Secret 轮换等） |
| current_state | **POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED** |

---

## 3. C 类：系统管理岗位（4 个）

| 编号 | 岗位 | 核心职责 | 必须分离岗位 | 当前状态 |
|---|---|---|---|---|
| SYS-01 | 系统管理员 | 系统运行配置 + 经批准的系统维护 | GOV-02（不得自己批准自己的高风险操作） | POSITION_DEFINED / PERSON_NOT_ASSIGNED |
| SYS-02 | 用户与组织管理员 | 用户/组织/成员/授权关系管理 | GOV-02（不得自己批准自己的角色分配申请） | POSITION_DEFINED / PERSON_NOT_ASSIGNED |
| SYS-03 | 系统审计人员 | 查看审计记录 + 执行合规检查 | 被审计岗位自己（审计人员不得审计自己） | POSITION_DEFINED / PERSON_NOT_ASSIGNED |
| SYS-04 | 自动化服务账户管理员 | 管理自动化服务身份和凭据生命周期 | 不得赋予组织审批或独立复核身份 | POSITION_DEFINED / PERSON_NOT_ASSIGNED |

---

## 4. D 类：业务操作岗位（4 个）

| 编号 | 岗位 | 核心职责 | 必须分离岗位 | 当前状态 |
|---|---|---|---|---|
| BIZ-01 | 业务负责人 | 业务范围内管理和审批 | GOV-02（不得自己批准自己的业务高风险操作） | POSITION_DEFINED / PERSON_NOT_ASSIGNED |
| BIZ-02 | 业务操作人员 | 执行授权范围内日常业务操作 | 审批岗位 | POSITION_DEFINED / PERSON_NOT_ASSIGNED |
| BIZ-03 | 只读查看人员 | 查看获准范围内数据 | 无（只读） | POSITION_DEFINED / PERSON_NOT_ASSIGNED |
| BIZ-04 | 外部协作人员 | 访问明确授权的有限资源 | 系统管理岗位 | POSITION_DEFINED / PERSON_NOT_ASSIGNED |

---

## 5. 通用约束（所有岗位）

| 规则 | 说明 |
|---|---|
| Default Deny | 默认无权限；所有权限必须显式申请 + 显式审批 + 显式授予 |
| Least Privilege | 岗位仅能获得完成核心职责所需的最小权限集 |
| Separation of Duties | 职责冲突岗位不得兼任；冲突岗位的申请/审批/执行/验证必须分离 |
| No Self-Approval | 任何人不得批准自己申请的操作（系统层面必须拒绝） |
| Time-Bound Access | 所有权限有有效期，到期自动失效 |
| Revocation | 权限撤销必须保留审计记录、不得静默移除 |
| Auditability | 所有权限授予、变更、撤销、使用都必须有完整审计轨迹 |
| Tenant Isolation | 多租户环境下岗位权限必须有租户范围 |
| Authorization_NOT_GRANTED | **本阶段所有岗位统一此状态，不得推进** |
