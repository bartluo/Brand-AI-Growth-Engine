---
document_id: ORG-PERM-001
document_type: 系统权限管理制度
authority_source: PENDING_ORG_APPROVAL（必须与 ORG-ART-001 最高决策机构一致）
effective_date: PENDING_ORG_APPROVAL
scope: Brand AI Growth Engine 项目及本组织范围
supersedes: 无
approval_status: PENDING_ORG_APPROVAL
depends_on: ORG-ART-001 + ORG-POS-001
---

# 系统权限管理制度

> **前置依赖**：ORG-ART-001 + ORG-POS-001 生效后由其声明的最高决策机构批准。
> **本文件目的**：给 Phase 3D.3C 定义的 38 权限编码 + Phase 3D.3C-A 定义的四项 RBAC 差距收敛方案提供正式制度依据。

---

## 1. 权限分类体系（预填充，组织方确认即生效）

本组织确认采纳 Phase 3D.3C 定义的 7 大类权限分类：

| 大类 | 权限代码数 | 独立审批要求 | 依据 |
|---|---:|---|---|
| A. 组织管理（ORG.* / POSITION.*） | 7 | ORG.POLICY.APPROVE / POSITION.* 需独立审批 | 3C 权限分类 |
| B. 用户与身份（IDENTITY.* / ROLE.*） | 7 | IDENTITY.CREATE / ROLE.ASSIGN 需独立审批 | 3C 权限分类 |
| C. 业务（BUSINESS.*） | 6 | BUSINESS.DELETE / APPROVE 需独立审批 | 3C 权限分类 |
| D. 数据库（DB.*） | 8 | **MIGRATION / RESTORE / ROLE / ACL 强制独立审批** | 3C-A RBAC 收敛 C3 |
| E. 安全（SECURITY.* / SECRET.*） | 8 | **SECRET.VALUE.READ 强制独立审批 + 时间绑定 + 全程审计** | 3C-A RBAC 收敛 C2 |
| F. 审计监督（AUDIT.*） | 6 | AUDIT.REPORT.APPROVE 需独立审批 | 3C 权限分类 |
| G. 高风险授权（HIGH_RISK.*） | 5 | **APPROVE / VERIFY 强制 GOV-02 / GOV-03 独立** | 3C SoD 硬约束 |
| **总计** | **47** | — | — |

> 完整 38 权限编码清单见 [Phase 3D.3C 权限分类矩阵](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3C_PERMISSION_CLASSIFICATION_AND_MATRIX.md)。本文件不复制。

---

## 2. super_admin 收敛制度（关键治理改进）

### 2.1 当前问题

现有系统中 `super_admin` 角色有 29 项特权（resolver.py L66-77 全量 Permission + Brand 加载，三层守卫全放行），单点布尔开关控制所有权限，违反 SoD 原则。

**证据**：[super_admin 权限清单](file:///d:/Brand%20AI%20Growth%20Engine/SUPER_ADMIN_PRIVILEGE_INVENTORY.md) — 14 文件 38 处 is_super_admin 引用，全部 FACT 等级。

### 2.2 收敛目标（预填充，组织方确认即生效）

| # | 收敛原则 | 目标 |
|---|---|---|
| C1 | super_admin 从全能角色降级为**紧急安全网** | 默认禁用；仅 GOV-02 + ORG-00 联合授权可临时启用 |
| C2 | 所有特权按 38 权限编码拆分 | 每项权限独立分配到 16 岗位 |
| C3 | 四层守卫逐步取消 super_admin 放行 | resolver → context → dependencies → resource_guard 分阶段 |
| C4 | 所有高风险权限强制独立审批 | GOV-02 独立审批岗 必须独立于申请岗位 |
| C5 | SoD 冲突强制扫描 | 系统检测到冲突时自动阻断授权 |

### 2.3 当前状态

```
super_admin 收敛：NOT_IMPLEMENTED（制度已定义，代码未改）
所有权限默认状态：NOT_GRANTED
所有岗位默认状态：POSITION_DEFINED / PERSON_NOT_ASSIGNED
```

---

## 3. 强制分层规则

### 3.1 Secret 四层强制分离

| 权限编码 | 说明 | 持有者 | 审批 | SoD |
|---|---|---|---|---|
| SECRET.METADATA.READ | 只看 Secret 类型/标识（不看内容） | ORG-04 / SYS-01 | 常规可申请 | 不得同时持有 VALUE.READ |
| SECRET.VALUE.READ | **读取 Secret 内容**（极高风险） | 默认无岗位持有 | **GOV-02 独立审批**（强制） | 必须独立于申请岗位 + 时间绑定（≤8 小时） + 全程审计 |
| SECRET.ROTATE | Secret 轮换 | SYS-04 | GOV-02 独立审批 | 轮换人 ≠ VALUE.READ 人 |
| SECRET.REVOKE | Secret 紧急撤销 | GOV-02 独有 | 紧急场景口头 + 事后书面 | 撤销人 ≠ 轮换人 ≠ 读取人 |

> **禁止**：普通系统管理员（SYS-01）自动拥有 SECRET.VALUE.READ。任何 Secret 内容读取必须有独立审批记录。

### 3.2 DB 八层强制分离

| 权限编码 | 说明 | 独立审批 | 环境差异 |
|---|---|---|---|
| DB.METADATA.READ | 只读元数据 | 否 | 统一 |
| DB.DATA.READ | 业务数据读取 | 视数据分类 | 生产需 GOV-02 |
| DB.DATA.WRITE | 业务数据写入 | 是 | 生产绑定应用身份 |
| DB.MIGRATION.EXECUTE | 迁移执行 | **强制 GOV-02** | 生产必须 EV-EXT-07 四阶段 |
| DB.BACKUP.EXECUTE | 备份执行 | 否 | 统一 |
| DB.RESTORE.EXECUTE | 恢复执行（= 数据写入） | **强制 GOV-02** | 生产强制 |
| DB.ROLE.MANAGE | DB 角色管理 | **强制 GOV-02 + ORG-00** | 默认不分配给任何岗位 |
| DB.ACL.MANAGE | GRANT/REVOKE | **强制 GOV-02 + ORG-00** | 默认不分配给任何岗位 |

### 3.3 应用身份 vs 迁移身份 vs 审计身份（强制分离）

| 身份 | 用途 | 权限范围 | 禁止 |
|---|---|---|---|
| 应用身份 | 应用程序运行时 DB 访问 | DB.DATA.READ + DB.DATA.WRITE（限定表） | 不得执行迁移、不得 GRANT/REVOKE |
| 迁移身份 | Alembic 迁移脚本 | DB.METADATA.READ + DB.DATA.WRITE（仅迁移表） | 不得 DROP DATABASE、不得修改 pg_roles |
| 审计身份 | 只读审计查询 | DB.METADATA.READ + DB.DATA.READ | 不得任何写入 |

---

## 4. 权限授予生命周期

```
申请 → SoD 自动检查 → 审批（普通: ORG-00 / 高风险: GOV-02 独立）→ 系统配置 → 验证（GOV-03 高风险）→ 审计记录
                                                                              ↓
                                                              到期自动失效（Time-Bound）→ 审计记录
```

| 阶段 | 负责方 | 强制要求 |
|---|---|---|
| 申请 | 岗位人员 | 必须说明用途 + 有效期 |
| SoD 检查 | 系统自动 + GOV-01 独立审查 | 冲突 → 自动阻断 |
| 审批 | ORG-00（普通）/ GOV-02 独立（高风险） | 不得 self-approve |
| 系统配置 | SYS-01 / SYS-02 | 按审批范围精确授予 |
| 验证 | GOV-03（高风险） | 验证权限范围精确匹配 |
| 审计 | SYS-03 + GOV-01 | 全链路记录，不可篡改 |

---

## 5. 待组织方确认的 4 处关键位置

| 位置 | 字段 | 如何填写 |
|---|---|---|
| 1 | authority_source | 替换为最高决策机构名称 |
| 2 | effective_date | 替换为确认日期 |
| 3 | 38 权限分类 + 4 项 RBAC 差距收敛 | 逐条 ✅ / ⚠️ / ❌ |
| 4 | Secret 四层 + DB 八层 + 三身份分离 | 逐条 ✅ / ⚠️ / ❌ |

---

## 6. 签字/确认区

| 角色 | 姓名 | 签字/确认 | 日期 |
|---|---|---|---|
| 最高决策机构代表 | | **PENDING_ORG_APPROVAL** | |
| 安全负责人（ORG-04 或代行人） | | **PENDING_ORG_APPROVAL** | |

---

## 7. 生效条件 + 当前状态

**生效条件**：ORG-ART-001 + ORG-POS-001 已生效 + 所有 PENDING 标记替换 + 最高决策机构代表签字 + Git 提交。

**当前状态**：本文件未生效。所有权限维持 NOT_GRANTED。
