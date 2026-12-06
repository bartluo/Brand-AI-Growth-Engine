# Phase 3D.3C-A — RBAC 权限收敛设计

| 项 | 值 |
|---|---|
| 性质 | 权限收敛方案设计；**不实施任何拆分/撤销** |
| 基线 | `master` / `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 标记 | **DESIGN_ONLY / NO_PERSON_ASSIGNED / NO_ACCESS_GRANTED / NOT_IMPLEMENTED** |

---

## 0. 收敛目标

### 0.1 总体原则

```
保留最小必要 → 拆分全能特权 → 按 3C 岗位体系分配 → 强制 SoD 约束 → 保留 super_admin 作为紧急回滚安全网（但默认禁用）
```

### 0.2 收敛前 vs 收敛后

| 维度 | 收敛前（现状） | 收敛后（目标） |
|---|---|---|
| super_admin 角色 | 29 项特权，单点布尔开关 | 保留为**紧急安全网**，仅 GOV-02 + ORG-00 联合授权可临时启用 |
| 权限粒度 | 全量 Permission + Brand 跳过所有中间层 | 38 个权限编码 × 16 岗位分配，每项独立 SoD |
| SoD | super_admin 一人完成所有操作 | 申请人/审批人/执行人/验证人强制分离 |
| Secret | 无分层 | METADATA.READ ≠ VALUE.READ 强制分层 |
| DB 权限 | 无分层 | METADATA / DATA / MIGRATION / ROLE / ACL 强制分层 |
| 审计 | 仅 super_admin 能看 | GOV-01 + SYS-03 可看；super_admin 绕过审计禁用 |

---

## 1. 核心绕过点逐项收敛矩阵

### 1.1 resolver.py 全量 Permission + Brand 加载（🔴 极高风险）

| 字段 | 值 |
|---|---|
| current_role | super_admin |
| current_permission | 全量 Permission + 全量 Brand（L66-77） |
| evidence_path | `backend/app/auth/resolver.py:L66-L77` |
| target_permission | **3C 定义的 38 个权限编码，按岗位分配**（逐项） |
| target_positions | 按岗位矩阵：ORG-00 → ORG.*；ORG-01 → BUSINESS.*；ORG-03 → DB.*；ORG-04 → SECURITY.*；GOV-01 → AUDIT.*；GOV-02 → HIGH_RISK.APPROVE；GOV-03 → HIGH_RISK.VERIFY；SYS-01 → DB.MIGRATION.EXECUTE + 系统配置；SYS-02 → IDENTITY.* + ROLE.* |
| risk_level | **极高** |
| separation_rule | 每个权限编码独立 SoD；DB 高风险权限需 GOV-02 独立审批 |
| migration_strategy | **分阶段**：① 先为每个权限编码建立 RolePermission 绑定 ② 逐步取消 `is_super_admin` 直通 ③ 保留 super_admin 应急回滚开关 |
| rollback_strategy | 重新启用 `is_super_admin` 字段直通逻辑；所有之前赋予的新角色权限可以保留（增量安全） |
| implementation_status | **NOT_IMPLEMENTED** |

### 1.2 can_access_brand 直接返回（resolver.py L141-146 + context.py L39-40）

| 字段 | 值 |
|---|---|
| current_permission | `can_access_brand()` 直接 return True |
| evidence_path | `backend/app/auth/resolver.py:L143` + `backend/app/auth/context.py:L39` |
| target_permission | 品牌访问必须通过 TeamMember / UserOrgMember / UserBrandPermission 三层之一，禁止任何跳过 |
| target_positions | 品牌级 role_code 由 TeamMember 或 UserBrandPermission 显式授予 |
| separation_rule | UserBrandPermission 的 granted_by 必须是独立授权方 |
| migration_strategy | 取消 `if self.is_super_admin: return True` 放行；改为强制三层校验 |
| rollback_strategy | 恢复 `if self.is_super_admin` 条件分支 |
| implementation_status | **NOT_IMPLEMENTED** |

### 1.3 has_permission / has_any_permission 放行（resolver.py L157 + context.py L48/L53 + dependencies.py L100/L126）

| 字段 | 值 |
|---|---|
| current_permission | 三层（resolver + context + dependencies）均对 super_admin 直接放行 |
| evidence_path | 6 处 `if self.is_super_admin: return True` |
| target_permission | 每个权限码必须有显式 RolePermission 绑定；无绑定 → 403 |
| target_positions | 3C 定义的 38 权限编码 × 16 岗位 |
| separation_rule | 高风险权限（SECURITY.*、DB.* 高危、HIGH_RISK.*）强制独立审批 |
| migration_strategy | 三层逐步取消 super_admin 放行；优先取消 dependencies 层；再取消 context 层；最后取消 resolver 层 |
| rollback_strategy | 恢复所有三层的 super_admin 放行条件 |
| implementation_status | **NOT_IMPLEMENTED** |

### 1.4 资源守卫放行（resource_guard.py L59/L101）

| 字段 | 值 |
|---|---|
| current_permission | 品牌 + 组织归属守卫对 super_admin 直接 return |
| evidence_path | `backend/app/auth/resource_guard.py:L59` + `L101` |
| target_permission | 强制校验 ctx.can_access_brand() 或 org 归属；无特殊放行 |
| target_positions | 所有岗位必须显式拥有品牌/组织访问权限 |
| migration_strategy | 删除 `if ctx.is_super_admin: return` 条件分支 |
| rollback_strategy | 恢复该条件分支 |
| implementation_status | **NOT_IMPLEMENTED** |

---

## 2. 路由层权限收敛矩阵

### 2.1 硬拦截路由（require_role("super_admin") — 三项）

#### audit_logs.py — 审计日志

| 字段 | 值 |
|---|---|
| current_permission | `require_role("super_admin")` 保护 `/api/v1/audit-logs` 和 `/stats` |
| evidence_path | `routers/audit_logs.py:L24 + L100` |
| target_permission | `AUDIT.RECORD.READ` + `AUDIT.REPORT.APPROVE` |
| target_positions | **SYS-03 系统审计人员**（AUDIT.RECORD.READ）+ **GOV-01 独立复核**（AUDIT.EVIDENCE.READ + AUDIT.REVIEW.CREATE） |
| separation_rule | SYS-03 不得兼任 GOV-01；GOV-01 不得兼任任何执行岗位 |
| migration_strategy | 替换为 `require_permission("audit_logs.view")` + 后续映射到 `AUDIT.RECORD.READ` |
| rollback_strategy | 恢复 `require_role("super_admin")` |
| implementation_status | **NOT_IMPLEMENTED** |

#### rbac.py — 创建用户

| 字段 | 值 |
|---|---|
| current_permission | `require_role("super_admin")` 保护 `POST /rbac/users` |
| evidence_path | `routers/rbac.py:L368` |
| target_permission | `IDENTITY.CREATE` + `ROLE.ASSIGN` |
| target_positions | **SYS-02 用户与组织管理员** |
| separation_rule | SYS-02 不得自己批准自己的高权限申请；is_super_admin 字段设置需要额外 `AUTHORITY_NOT_ESTABLISHED` 批准 |
| migration_strategy | 替换为 `require_permission("identity.create")`；同时限制 `is_super_admin` 字段只能由 `AUTHORITY_NOT_ESTABLISHED` 设置 |
| rollback_strategy | 恢复 `require_role("super_admin")`；恢复 is_super_admin 字段默认可设置 |
| implementation_status | **NOT_IMPLEMENTED** |

### 2.2 软拦截路由（ctx.is_super_admin — 七处）

| 文件 | 行号 | 当前行为 | 目标权限 | 目标岗位 |
|---|---|---|---|---|
| rbac.py | L39 | 跳过组织校验 | `ORG.MANAGE`（限定目标 org） | ORG-01（项目范围）/ SYS-02（经批准的组织） |
| rbac.py | L99 | 看全部组织 | `ORG.VIEW`（限定范围） | SYS-02 / ORG-01 |
| api_keys.py | L76/L93/L139 | 创建/查看/禁用所有 API Key | `IDENTITY.MANAGE` | SYS-02 |
| auth.py | L165/L181/L199 | 登录返回 super_admin 状态 | —（正常数据流） | — |
| brands.py | L34/L60 | 跳过品牌归属 | 强制三层归属校验 | 所有岗位 |
| competitors.py | L24 | 跳过品牌归属 | 强制三层归属 | 所有岗位 |
| knowledge.py | L27 | 跳过品牌归属 | 强制三层归属 | 所有岗位 |

---

## 3. 四项 RBAC 差距的独立方案

### 3.1 super_admin 权限收敛（C1）

#### 拆分后权限分配

| 原 super_admin 特权 | 3C 新权限编码 | 目标岗位 | SoD 约束 | 授权条件 |
|---|---|---|---|---|
| 全量 Permission 加载 | 38 个权限编码 × 按岗位分配 | 16 岗位 | 每个编码独立 SoD | 独立岗位批准 |
| 全量 Brand 加载 | 三层品牌访问（Team/Org/UserBrand） | 显式岗位分配 | UserBrandPermission.granted_by 独立 | — |
| 品牌/组织守卫放行 | 强制三层校验 | — | — | — |
| 审计日志查看 | AUDIT.RECORD.READ / AUDIT.REPORT.APPROVE | SYS-03 + GOV-01 | SYS-03 ≠ GOV-01 | — |
| 用户创建/管理 | IDENTITY.CREATE/UPDATE/DISABLE + ROLE.ASSIGN | SYS-02 | SYS-02 不得自审自批 | GOV-02 审批高权限 |
| API Key 管理 | IDENTITY.MANAGE | SYS-02 | 同上 | — |
| is_super_admin 字段设置 | **禁止任何直接设置** | — | 必须 AUTHORITY_NOT_ESTABLISHED 批准 | 独立审批流程 |

#### 旧 Token / 缓存 / 历史角色兼容

| 风险 | 影响 | 缓解方案 |
|---|---|---|
| 旧 JWT token 中 `is_super_admin: true` | 中间件仍会读取这个值 | 版本化 JWT；中间件添加 token 过期检查；旧 token 自然失效或强制刷新 |
| Redis 缓存的权限 | super_admin 权限可能被缓存 | 权限收敛时清所有 super_admin 缓存；改为 per-user per-permission 缓存 |
| 数据库历史 RolePermission 绑定 | 旧 role 可能绑定过大权限 | 逐步收敛 RolePermission；每次变更前 dump 当前绑定 |

### 3.2 Secret 权限分层（C2）

#### 四层强制分离

| 权限编码 | 说明 | 持有者 | 审批 | SoD |
|---|---|---|---|---|
| `SECRET.METADATA.READ` | 查看 Secret 元数据（类型/标识/范围），**不看内容** | ORG-04（安全负责人）、SYS-01（系统管理员） | 常规可申请 | 不得同时拥有 VALUE.READ |
| `SECRET.VALUE.READ` | **读取 Secret 内容**（极高风险） | **默认无岗位持有**；特定场景单独临时授权 | **GOV-02 独立审批**（强制） | 必须独立于申请岗位；全程审计；时间绑定（最长 8 小时） |
| `SECRET.ROTATE` | Secret 轮换 | SYS-04（自动化服务账户管理员） | GOV-02 独立审批 | 轮换人 ≠ VALUE.READ 人 |
| `SECRET.REVOKE` | Secret 紧急撤销 | **GOV-02（独立授权岗）** 独有 | 紧急场景可口头审批 + 事后书面 | 撤销人 ≠ 轮换人 ≠ 读取人 |

#### 当前代码状态

```
SECRET.METADATA.READ — NOT_IMPLEMENTED（代码中无 Secret 存储/读取 API）
SECRET.VALUE.READ — NOT_IMPLEMENTED（代码中无独立守卫）
SECRET.ROTATE — NOT_IMPLEMENTED
SECRET.REVOKE — NOT_IMPLEMENTED
```

**实施策略**：这四项权限需要**先建 Secret 存储 API** → 再建权限守卫 → 再分配岗位。Phase 3D.3C-A 只定义规则，不实施。

### 3.3 数据库权限分层（C3）

#### 八层强制分离

| 权限编码 | 说明 | 持有者 | 审批 | 环境差异 |
|---|---|---|---|---|
| `DB.METADATA.READ` | 只读元数据（pg_roles/information_schema 等） | **所有 DBA 岗位 + GOV-01** | 常规可申请 | 生产/非生产统一 |
| `DB.DATA.READ` | 业务数据读取 | ORG-03（DBO） + BIZ-03（只读查看） | 按数据分类分级 | 生产需 GOV-02 独立审批 |
| `DB.DATA.WRITE` | 业务数据写入 | **应用身份（非自然人）** | 应用配置审批 | 生产必须绑定应用身份 + 审计 |
| `DB.MIGRATION.EXECUTE` | 迁移执行 | SYS-01（系统管理员）+ ORG-03（DBO） | 生产：**GOV-02 独立审批 + EV-EXT-07 四阶段** | 生产强制 GOV-02/GOV-03 独立 |
| `DB.BACKUP.EXECUTE` | 备份执行 | ORG-03 + 自动化脚本 | 常规 | 生产/非生产统一 |
| `DB.RESTORE.EXECUTE` | 恢复执行（= 数据写入） | ORG-03 | **GOV-02 独立审批** | 生产强制独立；恢复=写入，等同 DB.DATA.WRITE |
| `DB.ROLE.MANAGE` | 创建/删除/变更 DB 角色 | **默认无岗位持有** | **GOV-02 独立审批** + ORG-00 最终批准 | 生产强制；生产/非生产都需要独立审批 |
| `DB.ACL.MANAGE` | GRANT/REVOKE/DEFAULT PRIVILEGES | **默认无岗位持有** | 同上 | 同上 |

#### 应用身份 vs 迁移身份 vs 审计身份

| 身份 | 用途 | 权限范围 | 禁止 |
|---|---|---|---|
| 应用身份 | 应用程序运行时 DB 访问 | DB.DATA.READ + DB.DATA.WRITE（限定表） | 不得执行迁移、不得 GRANT/REVOKE |
| 迁移身份 | Alembic 迁移脚本 | DB.METADATA.READ + DB.DATA.WRITE（仅迁移相关表） | 不得执行 DROP DATABASE、不得修改 pg_roles |
| 审计身份 | 只读审计查询 | DB.METADATA.READ + DB.DATA.READ（只读） | 不得任何写入 |

#### 当前代码状态

```
DB.METADATA.READ — NOT_IMPLEMENTED
DB.DATA.READ — NOT_IMPLEMENTED
DB.DATA.WRITE — NOT_IMPLEMENTED
DB.MIGRATION.EXECUTE — NOT_IMPLEMENTED
DB.BACKUP.EXECUTE — NOT_IMPLEMENTED
DB.RESTORE.EXECUTE — NOT_IMPLEMENTED
DB.ROLE.MANAGE — NOT_IMPLEMENTED
DB.ACL.MANAGE — NOT_IMPLEMENTED
```

**实施策略**：需要**先设计 DB 层权限管理 API** → 再在应用层建立权限守卫 → 再分配岗位。Phase 3D.3C-A 只定义规则。

### 3.4 EV-EXT-07 四阶段状态机（C4）

#### 四阶段状态机（继续保留）

```
NOT_REQUESTED → AUTHORIZATION_PENDING → AUTHORIZED_NOT_EXECUTED → VERIFIED
     ↑                                                              │
     └──────── 撤销 ←──────────────────────────────────────────────┘
```

#### 五岗位职责（强制分离）

| 角色 | 目标岗位 | 系统权限 | SoD 约束 |
|---|---|---|---|
| 申请人 | ORG-03（DBO） | HIGH_RISK.REQUEST | — |
| 独立授权人 | **GOV-02** | HIGH_RISK.APPROVE | **不得与申请人/执行人/验证人为同一人** |
| 执行人 | ORG-03（DBO） | HIGH_RISK.EXECUTE + DB.MIGRATION.EXECUTE | 可以与申请人为同一人，但**独立授权和独立验证必须独立** |
| 独立验证人 | **GOV-03** | HIGH_RISK.VERIFY + DB.METADATA.READ（只读） | **不得与执行人为同一人** |
| 独立监督人 | **GOV-01** | AUDIT.RECORD.READ（只读） | **不自动等于授权人或验证人**；只能审查证据，不能授权/验证 |

#### 当前代码状态

```
EV-EXT-07 四阶段状态机 — NOT_IMPLEMENTED
GOV-02 独立授权岗位 — POSITION_DEFINED / NOT_ASSIGNED / NOT_GRANTED
GOV-03 独立验证岗位 — POSITION_DEFINED / NOT_ASSIGNED / NOT_GRANTED
GOV-01 独立监督岗位 — POSITION_DEFINED / NOT_ASSIGNED / NOT_GRANTED
```

---

## 4. 目标岗位权限分配表（38 权限编码 × 16 岗位）

> 此表为"**可申请权限范围**"，不是"已授予权限清单"。所有权限默认状态 NOT_GRANTED。

| 权限大类 | 权限编码 | ORG-00 | ORG-01 | ORG-02 | ORG-03 | ORG-04 | GOV-01 | GOV-02 | GOV-03 | SYS-01 | SYS-02 | SYS-03 | SYS-04 | BIZ-01 | BIZ-02 | BIZ-03 | BIZ-04 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **A. 组织管理** | ORG.VIEW | ✅ | ✅ | ✅ | — | — | — | — | — | — | ✅ | — | — | ✅ | ✅ | ✅ | — |
| | ORG.MANAGE | ✅ | ✅ | — | — | — | — | — | — | — | ✅ | — | — | — | — | — | — |
| | ORG.POLICY.APPROVE | ✅ | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| | POSITION.CREATE | ✅ | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| | POSITION.UPDATE | ✅ | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| | POSITION.ASSIGN | ✅ | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| | POSITION.REVOKE | ✅ | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| **B. 用户身份** | IDENTITY.VIEW | — | — | — | — | — | — | — | — | ✅ | ✅ | — | — | — | — | — | — |
| | IDENTITY.CREATE | — | — | — | — | — | — | — | — | — | ✅ | — | — | — | — | — | — |
| | IDENTITY.UPDATE | — | — | — | — | — | — | — | — | — | ✅ | — | — | — | — | — | — |
| | IDENTITY.DISABLE | — | — | — | — | — | — | — | — | — | ✅ | — | — | — | — | — | — |
| | MEMBERSHIP.MANAGE | — | — | — | — | — | — | — | — | — | ✅ | — | — | — | — | — | — |
| | ROLE.ASSIGN | — | — | — | — | — | — | — | — | — | ✅ | — | — | — | — | — | — |
| | ROLE.REVOKE | — | — | — | — | — | — | — | — | — | ✅ | — | — | — | — | — | — |
| **C. 业务** | BUSINESS.VIEW | — | ✅ | ✅ | — | — | — | — | — | — | — | — | — | ✅ | ✅ | ✅ | ✅ |
| | BUSINESS.CREATE | — | ✅ | ✅ | — | — | — | — | — | — | — | — | — | ✅ | ✅ | — | — |
| | BUSINESS.UPDATE | — | ✅ | ✅ | — | — | — | — | — | — | — | — | — | ✅ | ✅ | — | — |
| | BUSINESS.DELETE | — | — | — | — | — | — | — | — | — | — | — | — | ✅ | — | — | — |
| | BUSINESS.APPROVE | — | ✅ | — | — | — | — | — | — | — | — | — | — | ✅ | — | — | — |
| | BUSINESS.EXPORT | — | ✅ | ✅ | — | — | — | — | — | — | — | — | — | ✅ | — | ✅ | — |
| **D. 数据库** | DB.METADATA.READ | — | — | — | ✅ | — | ✅ | — | ✅ | ✅ | — | — | — | — | — | — | — |
| | DB.DATA.READ | — | — | — | ✅ | — | — | — | — | — | — | — | — | — | — | ✅ | — |
| | DB.DATA.WRITE | — | — | — | ✅ | — | — | — | — | ✅ | — | — | — | — | — | — | — |
| | DB.MIGRATION.EXECUTE | — | — | — | ✅ | — | — | — | — | ✅ | — | — | — | — | — | — | — |
| | DB.BACKUP.EXECUTE | — | — | — | ✅ | — | — | — | — | ✅ | — | — | — | — | — | — | — |
| | DB.RESTORE.EXECUTE | — | — | — | ✅ | — | — | — | — | ✅ | — | — | — | — | — | — | — |
| | DB.ROLE.MANAGE | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| | DB.ACL.MANAGE | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| **E. 安全** | SECURITY.POLICY.VIEW | — | — | — | — | ✅ | — | — | — | ✅ | — | — | — | — | — | — | — |
| | SECURITY.POLICY.MANAGE | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — | — | — |
| | SECRET.METADATA.READ | — | — | — | — | ✅ | — | — | — | ✅ | — | — | ✅ | — | — | — | — |
| | SECRET.VALUE.READ | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| | SECRET.ROTATE | — | — | — | — | — | — | — | — | — | — | — | ✅ | — | — | — | — |
| | SECRET.REVOKE | — | — | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — |
| | SECURITY.AUDIT.READ | — | — | — | — | ✅ | ✅ | — | — | — | — | ✅ | — | — | — | — | — |
| | SECURITY.INCIDENT.MANAGE | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — | — | — |
| **F. 审计监督** | AUDIT.RECORD.READ | — | — | — | — | — | ✅ | — | ✅ | — | — | ✅ | — | — | — | — | — |
| | AUDIT.EVIDENCE.READ | — | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — | — |
| | AUDIT.REVIEW.CREATE | — | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — | — |
| | AUDIT.FINDING.CREATE | — | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — | — |
| | AUDIT.REMEDIATION.REVIEW | — | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — | — |
| | AUDIT.REPORT.APPROVE | ✅ | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — | — |
| **G. 高风险** | HIGH_RISK.REQUEST | — | ✅ | — | ✅ | ✅ | — | — | — | ✅ | — | — | — | ✅ | — | — | — |
| | HIGH_RISK.APPROVE | — | — | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — |
| | HIGH_RISK.EXECUTE | — | — | — | ✅ | — | — | — | — | ✅ | — | — | — | — | — | — | — |
| | HIGH_RISK.VERIFY | — | — | — | — | — | — | — | ✅ | — | — | — | — | — | — | — | — |
| | HIGH_RISK.REVOKE | — | — | — | — | — | — | ✅ | — | — | — | — | — | — | — | — | — |

### 强制空岗位权限

以下 3C 权限编码**默认不分配给任何岗位**，必须经过独立审批才能临时授予：

| 权限编码 | 说明 | 授予条件 |
|---|---|---|
| `DB.ROLE.MANAGE` | DB 角色管理 | GOV-02 独立审批 + AUTHORITY_NOT_ESTABLISHED 最终批准 |
| `DB.ACL.MANAGE` | DB ACL 管理 | 同上 |
| `SECRET.VALUE.READ` | Secret 内容读取 | GOV-02 独立审批 + 时间绑定（最长 8 小时）+ 全程审计 |

---

## 5. 回滚策略汇总

| 场景 | 触发条件 | 回滚操作 | 影响范围 |
|---|---|---|---|
| 权限收敛后无法登录 | 旧 JWT 不兼容 / 新逻辑 Bug | 恢复 super_admin 三层放行条件 | 所有 super_admin 用户即时恢复 |
| 新权限分配覆盖不全 | 某些端点找不到权限守卫 | 临时恢复 super_admin 守卫 + 紧急补全 | 逐步收敛 |
| DB 迁移执行失败（EV-EXT-07） | 独立验证发现异常 | HIGH_RISK.REVOKE + 数据库回滚脚本 | 已执行的迁移 |
| Secret 轮换失败 | 新 Secret 不可用 | 恢复旧 Secret（SECRET.REVOKE 反向）+ 紧急通知 | 所有依赖该 Secret 的服务 |
| GOV-02 独立审批流程卡住 | 无可用独立授权人 | 临时由 AUTHORITY_NOT_ESTABLISHED 审批 + 事后补 GOV-02 审批记录 | 单次高风险操作 |
