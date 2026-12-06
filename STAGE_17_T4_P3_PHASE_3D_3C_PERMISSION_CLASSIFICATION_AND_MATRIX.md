# Phase 3D.3C — 权限分类体系与岗位权限矩阵

| 项 | 值 |
|---|---|
| 性质 | 权限分类定义 + 岗位权限映射矩阵 + 与现有 RBAC 映射分析；**不是实际授权** |
| 基线 | `master` / `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 当前所有权限默认状态 | **NOT_GRANTED** |

---

## 1. 统一权限分类体系（7 大类）

### A. 组织管理权限

| 权限代码 | 权限名称 | 高风险 |
|---|---|---|
| ORG.VIEW | 查看组织信息 | 否 |
| ORG.MANAGE | 管理组织 | 是 |
| ORG.POLICY.APPROVE | 批准组织权限政策 | 是 |
| POSITION.CREATE | 创建岗位 | 是 |
| POSITION.UPDATE | 更新岗位 | 是 |
| POSITION.ASSIGN | 岗位分配（人事任命） | 是 |
| POSITION.REVOKE | 岗位撤销 | 是 |

### B. 用户与身份权限

| 权限代码 | 权限名称 | 高风险 |
|---|---|---|
| IDENTITY.VIEW | 查看用户和身份 | 否 |
| IDENTITY.CREATE | 创建用户 | 是 |
| IDENTITY.UPDATE | 更新用户 | 是 |
| IDENTITY.DISABLE | 禁用用户 | 是 |
| MEMBERSHIP.MANAGE | 管理成员关系 | 是 |
| ROLE.ASSIGN | 分配 RBAC 角色 | 是 |
| ROLE.REVOKE | 撤销 RBAC 角色 | 是 |

### C. 业务权限

| 权限代码 | 权限名称 | 说明 |
|---|---|---|
| BUSINESS.VIEW | 查看业务数据 | — |
| BUSINESS.CREATE | 创建业务记录 | — |
| BUSINESS.UPDATE | 更新业务记录 | — |
| BUSINESS.DELETE | 删除业务记录 | 高风险 |
| BUSINESS.APPROVE | 批准业务操作 | 高风险 |
| BUSINESS.EXPORT | 导出业务数据 | 数据泄露风险 |

> **注意**：实际业务权限必须与现有 API、服务和模块对应；**本阶段不凭空扩充**。

### D. 数据库权限（严格分层）

| 权限代码 | 权限名称 | 风险等级 | 需独立审批 |
|---|---|---|---|
| DB.METADATA.READ | 数据库元数据只读（目录查询、pg_roles 等） | 低 | EV-EXT-07 场景需独立审批 |
| DB.DATA.READ | 业务数据读取 | 中 | 视数据分类 |
| DB.DATA.WRITE | 业务数据写入 | 高 | 是 |
| DB.MIGRATION.EXECUTE | 数据库迁移执行 | 高 | 是 |
| DB.BACKUP.EXECUTE | 数据库备份执行 | 中 | 否（常规） |
| DB.RESTORE.EXECUTE | 数据库恢复执行 | 高 | 是（恢复=写入） |
| DB.ROLE.MANAGE | 创建/删除/变更数据库角色 | 极高 | 是 |
| DB.ACL.MANAGE | 管理 GRANT/REVOKE/DEFAULT PRIVILEGES | 极高 | 是 |

### E. 安全权限（Secret 分层是核心 SoD）

| 权限代码 | 权限名称 | 高风险 | 独立审批 |
|---|---|---|---|
| SECURITY.POLICY.VIEW | 查看安全策略 | 否 | — |
| SECURITY.POLICY.MANAGE | 管理安全策略 | 是 | 是 |
| SECRET.METADATA.READ | 查看 Secret 元数据（类型/标识/范围，**不看内容**） | 中 | 否 |
| SECRET.VALUE.READ | **读取 Secret 内容** | 极高 | 是（必须独立审批、最小化范围、全程审计） |
| SECRET.ROTATE | Secret 轮换 | 高 | 是 |
| SECRET.REVOKE | Secret 紧急撤销 | 极高 | 是 |
| SECURITY.AUDIT.READ | 查看安全审计记录 | 中 | 否 |
| SECURITY.INCIDENT.MANAGE | 管理安全事件 | 高 | 是 |

> **强制分层**：`SECRET.METADATA.READ ≠ SECRET.VALUE.READ`。元数据查看可以常规授予；内容读取必须独立审批 + 最小化范围 + 全程审计 + 时间绑定。

### F. 审计与监督权限

| 权限代码 | 权限名称 | 说明 |
|---|---|---|
| AUDIT.RECORD.READ | 读取审计记录 | — |
| AUDIT.EVIDENCE.READ | 读取审计证据副本 | 受控；独立复核人员不自动获得生产操作权限 |
| AUDIT.REVIEW.CREATE | 创建独立复核意见 | — |
| AUDIT.FINDING.CREATE | 创建审计发现 | — |
| AUDIT.REMEDIATION.REVIEW | 复核整改结果 | — |
| AUDIT.REPORT.APPROVE | 批准审计报告 | 高风险 |

### G. 高风险授权权限（必须四角色分离）

| 权限代码 | 权限名称 | 持有者 | SoD 约束 |
|---|---|---|---|
| HIGH_RISK.REQUEST | 高风险操作申请 | 申请人 | — |
| HIGH_RISK.APPROVE | 高风险操作独立审批 | **独立授权人（GOV-02）** | 不得与申请人/执行人/验证人为同一人 |
| HIGH_RISK.EXECUTE | 高风险操作执行 | 执行人 | 不得自己批准自己 |
| HIGH_RISK.VERIFY | 高风险操作独立验证 | **独立验证人（GOV-03）** | 不得与执行人为同一人 |
| HIGH_RISK.REVOKE | 撤销高风险操作授权 | 独立授权人 | — |

---

## 2. 岗位权限矩阵（节选；完整矩阵含 17 岗位 × 7 大类权限）

| 岗位 | ORG | IDENTITY | BUSINESS | DB | SECURITY | AUDIT | HIGH_RISK | 默认状态 |
|---|---|---|---|---|---|---|---|---|
| ORG-00 总经理 | ORG.POLICY.APPROVE / POSITION.ASSIGN | — | — | （仅限 ORG 权限） | — | — | （仅限批准，不执行） | **NOT_GRANTED** |
| ORG-01 项目负责人 | ORG.MANAGE（项目范围） | — | BUSINESS.*（项目范围） | — | — | — | HIGH_RISK.REQUEST | **NOT_GRANTED** |
| ORG-03 数据库负责人 | — | — | — | DB.METADATA.READ / DB.DATA.READ / DB.MIGRATION.EXECUTE | — | — | HIGH_RISK.REQUEST | **NOT_GRANTED** |
| ORG-04 安全负责人 | — | — | — | — | SECURITY.POLICY.MANAGE / SECRET.METADATA.READ | SECURITY.AUDIT.READ | HIGH_RISK.REQUEST | **NOT_GRANTED** |
| **GOV-01 独立复核** | — | — | — | — | — | AUDIT.RECORD.READ / AUDIT.EVIDENCE.READ / AUDIT.REVIEW.CREATE / AUDIT.FINDING.CREATE | — | **NOT_GRANTED** |
| **GOV-02 独立授权** | — | — | — | — | — | — | HIGH_RISK.APPROVE（**不申请不执行不验证**） | **NOT_GRANTED** |
| **GOV-03 独立验证** | — | — | — | — | — | AUDIT.RECORD.READ + 受控只读 | HIGH_RISK.VERIFY（**不申请不批准不执行**） | **NOT_GRANTED** |
| SYS-01 系统管理员 | — | IDENTITY.VIEW | — | — | SECRET.METADATA.READ | — | HIGH_RISK.REQUEST | **NOT_GRANTED** |
| SYS-02 用户管理员 | — | IDENTITY.CREATE/UPDATE/DISABLE + MEMBERSHIP.MANAGE + ROLE.ASSIGN | — | — | — | — | HIGH_RISK.REQUEST | **NOT_GRANTED** |
| BIZ-01 业务负责人 | — | — | BUSINESS.APPROVE | — | — | — | HIGH_RISK.REQUEST | **NOT_GRANTED** |
| BIZ-02 业务操作人员 | — | — | BUSINESS.CREATE/UPDATE | — | — | — | — | **NOT_GRANTED** |
| BIZ-03 只读查看 | — | — | BUSINESS.VIEW | DB.METADATA.READ / DB.DATA.READ（只读范围） | — | — | — | **NOT_GRANTED** |
| BIZ-04 外部协作 | — | — | BUSINESS.VIEW（有限范围） | — | — | — | — | **NOT_GRANTED** |

> **强制规则**：
> - 所有岗位默认权限状态 = **NOT_GRANTED**；
> - 上表是"可申请权限范围"，不是"已授予权限清单"；
> - 任何实际授权必须经过申请 → 审批 → 授予 → 审计四步流程。

---

## 3. 与现有仓库 RBAC 的映射分析

### 3.1 现有 RBAC 代码证据（仓库真实存在）

| 文件 | 内容 | 说明 |
|---|---|---|
| `backend/app/models/rbac.py` | `Role` 模型（6 系统角色，code 如 `brand_manager`） | 现有 6 角色 |
| 同上 | `Permission` 模型（code 如 `content.publish`、category 字段） | 现有权限点 |
| 同上 | `RolePermission` 多对多关联表 | 角色-权限绑定 |
| 同上 | `UserOrgMember` / `TeamMember` / `UserBrandPermission` | 三级成员关系 + 绕过 Team 的直接 Brand 访问 |
| `backend/app/auth/middleware.py` | `require_role("super_admin")` 权限守卫 | API 层权限验证 |
| `backend/app/auth/resolver.py` | 认证上下文解析 | 身份关联 |

### 3.2 现有角色 vs 新岗位的映射

| 现有系统角色 code | 仓库证据 | 对应新岗位 | 映射程度 | 说明 |
|---|---|---|---|---|
| `super_admin` | require_role 守卫硬编码 | GOV-02 + SYS-01 功能 | **部分映射** | super_admin 权限过大（DB 超管 + 安全 + 审批），新岗位体系将其拆分为 GOV-02 独立授权审批 + SYS-01 系统管理员，必须实现权限收敛 |
| `brand_manager` | Permission.category 存在 | BIZ-01 业务负责人 | **可直接映射** | 职责匹配 |
| `org_admin` | UserOrgMember.role_code | ORG-01 项目负责人 部分 | **部分映射** | org_admin 管组织，ORG-01 管项目范围，粒度不同 |
| 其他 3 系统角色 | 角色表 code 枚举 | 待补充 | 设计时补齐 | 代码已有角色但映射关系未完全建立 |

### 3.3 现有 Permission.code vs 新权限分类映射

| 现有 Permission.category | 现有 Permission.code 样例 | 对应新权限分类 | 映射程度 |
|---|---|---|---|
| content | `content.publish` | BUSINESS.CREATE / BUSINESS.UPDATE | 可直接映射 |
| audit_logs | `audit_logs.view` | AUDIT.RECORD.READ | 可直接映射 |
| secrets | `secrets.view` | SECRET.METADATA.READ（**不得映射为 VALUE.READ**） | **强制降级**（代码现有可能包含 Secret 内容读取，新体系强制拆分） |

### 3.4 关键映射差距（必须单独审批，不能直接迁移）

| 差距 | 说明 | 处理 |
|---|---|---|
| **super_admin 全能权限** | 现有 super_admin 隐含 DB 超管 + 安全策略 + Secret 读取 + 审批权限；新岗位体系拆分为 GOV-02/SYS-01/ORG-04/ORG-03 等多个岗位 | **必须单独审批权限收敛方案**，不能直接映射 |
| **SECRET.VALUE.READ** | 代码现有无强制拆分（metadata vs value） | **必须新建**，现有 secrets 权限点强制降级为 METADATA.READ，VALUE.READ 单独建立并强制独立审批 |
| **DB.ROLE.MANAGE / DB.ACL.MANAGE** | 代码现有无明确权限点 | **必须新建**，由 ORG-03 DBO 岗位申请 + GOV-02 独立审批 |
| **EV-EXT-07 独立授权体系** | 现有代码无四阶段状态机 | **必须新建**，属于 3D 系列核心治理改进 |

### 3.5 设计文档缺失登记（仓库不存在）

| 文档编号 | 预期路径 | 仓库实际存在 | 处理 |
|---|---|---|---|
| 06_RBAC_PERMISSION_MATRIX | `docs/06_RBAC_PERMISSION_MATRIX.md` | ❌ 不存在 | UNKNOWN；本阶段权限体系基于代码证据建立 |
| 04_DATABASE_DESIGN | `docs/04_DATABASE_DESIGN.md` | ❌ 不存在 | 同上 |
| 05_DATA_DICTIONARY | `docs/05_DATA_DICTIONARY.md` | ❌ 不存在 | 同上 |
| 14_IMPLEMENTATION_BACKLOG | `docs/14_IMPLEMENTATION_BACKLOG.md` | ❌ 不存在 | 同上 |

---

## 4. 强制 SoD 规则（继续强化 3B.16 已建立的约束）

| 操作类型 | 申请人 | 审批人 | 执行人 | 验证人 | SoD 硬约束 |
|---|---|---|---|---|---|
| DB 迁移执行 | ORG-03（DBO） | **GOV-02（独立授权）** | ORG-03（DBO） | **GOV-03（独立验证）** | ORG-03 不得兼任审批人/验证人 |
| DB 权限变更 | 申请岗位 | GOV-02 | SYS-01 | GOV-03 | 申请人不得批准自己的申请 |
| Secret 读取 | 申请岗位 | GOV-02 | SYS-04 | GOV-03 | **SECRET.VALUE.READ 必须独立审批 + 全程审计** |
| EV-EXT-07 在线目录 | DBO（ORG-03） | **GOV-02（独立授权）** | DBO（ORG-03） | **GOV-03（独立验证）** | 申请人=执行人允许，但审批/验证必须独立于罗聪 |
| 审计监督 | 被审计岗位提交证据 | — | GOV-01 独立复核 | — | 被审计岗位不得自己复核自己 |

---

## 5. 生命周期定义（本阶段不推进任何状态）

| 状态 | 含义 | 本阶段值 |
|---|---|---|
| POSITION_DEFINED | 岗位定义完成 | ✅ 全部 17 岗位 |
| POSITION_APPROVAL_PENDING | 岗位等待 ORG-00 总经理批准 | **NOT_REACHED**（总经理岗位也只是 POSITION_DEFINED） |
| POSITION_APPROVED | 岗位已批准 | NOT_REACHED |
| PERSON_ASSIGNMENT_PENDING | 岗位等待人员分配 | NOT_REACHED |
| PERSON_ASSIGNED | 人员已分配到岗位 | **NOT_REACHED**（不得把罗聪/罗明登记为任职人员） |
| ACCESS_REQUEST_PENDING | 等待权限申请 | NOT_REACHED |
| ACCESS_APPROVED | 权限申请已批准 | NOT_REACHED |
| ACCESS_GRANTED | 权限已实际授予 | **NOT_REACHED**（所有权限统一 NOT_GRANTED） |
| ACCESS_SUSPENDED | 权限临时暂停 | N/A |
| ACCESS_REVOKED | 权限已撤销（保留审计记录） | N/A |

**关键声明**：本阶段不得将任何岗位推进到 PERSON_ASSIGNED 或任何权限推进到 ACCESS_GRANTED。
