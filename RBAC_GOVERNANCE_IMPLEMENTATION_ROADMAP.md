# Phase 3D.3C-A — RBAC 治理实施路线图

| 项 | 值 |
|---|---|
| 性质 | 实施规划；**不执行任何实施步骤** |
| 基线 | `master` / `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 标记 | **DESIGN_ONLY / NO_PERSON_ASSIGNED / NO_ACCESS_GRANTED / NOT_IMPLEMENTED** |
| 当前阶段 | **Phase 3D.3C** — 岗位/权限/SoD 已定义，待批准 |
| 本路线图阶段 | **Phase 3D.3D / 4D.1 / 4D.2 / ...**（未来阶段） |

---

## 0. 路线图总览

```
Step 1: 组织岗位制度批准        ← Gate 0 （治理文件缺失，AUTHORITY_NOT_ESTABLISHED 必须先补齐）
   ↓
Step 2: RBAC 权限目标架构批准    ← Gate 0.5
   ↓
Step 3: 权限拆分实施设计         ← Gate 1 前
   ↓
Step 4: 测试环境原型验证         ← Gate 1 后（DEV 环境）
   ↓
Step 5: 旧权限迁移和兼容验证     ← DEV → STAGING
   ↓
Step 6: 独立安全审查            ← STAGING 验证通过后
   ↓
Step 7: 生产变更审批            ← Gate 1 通过后才能触发
   ↓
Step 8: 分阶段实施               ← PROD 分波次
   ↓
Step 9: 回滚验证                ← 每波次后
   ↓
Step 10: 上线后持续审计          ← 永久运行
```

### 关键门禁声明

| 门禁 | 含义 | 当前状态 |
|---|---|---|
| Gate 0 | 组织授权依据补齐（AUTHORITY_NOT_ESTABLISHED 消失） | **BLOCKED** |
| Gate 0.5 | L1+L2 岗位体系制度批准 | **BLOCKED** |
| Gate 1 | OAR-4/5/6 外部证据 + DEC 批准 + bage_ro_audit | **BLOCKED** |
| Gate 1.5 | DEV 环境 super_admin 收敛验证通过 | **NOT_TRIGGERED** |
| Gate 2 | STAGING 环境全权限 SoD 验证通过 | **NOT_TRIGGERED** |
| Gate 3 | PROD 环境第一波次回滚演练通过 | **NOT_TRIGGERED** |

---

## Step 1：组织岗位制度批准

| 字段 | 值 |
|---|---|
| **目标** | 完成 L1 岗位体系制度 + L2 16 岗位设置批准 |
| **前置条件** | Gate 0（AUTHORITY_NOT_ESTABLISHED 必须补齐） |
| **发起方** | ORG-00 总经理岗位 |
| **审查方** | GOV-01 独立复核 |
| **批准方** | AUTHORITY_NOT_ESTABLISHED |
| **执行方** | —（制度批准不涉及代码） |
| **验证方** | GOV-01 独立复核（验证批准流程合规性） |
| **验收标准** | ① 有正式组织级批准文件（非聊天记录、非草案） ② 16 岗位全部完成 L2 岗位设置批准 ③ 批准文件归档到仓库（单独目录） ④ GOV-01 复核无 SoD 冲突 |
| **失败回退** | 若批准被否决，返回 3C 岗位体系修改 → 重新提交审批 |
| **Gate** | Gate 0 / Gate 0.5 |
| **当前状态** | **NOT_TRIGGERED** |

---

## Step 2：RBAC 权限目标架构批准

| 字段 | 值 |
|---|---|
| **目标** | 完成 3C 定义的 38 权限编码 + SoD 规则 + 权限收敛设计批准 |
| **前置条件** | Step 1 完成（岗位体系已批准） |
| **发起方** | ORG-04 安全负责人 |
| **审查方** | GOV-01 独立复核 + GOV-02 独立授权（审查 SoD 规则） |
| **批准方** | ORG-00 总经理 |
| **执行方** | —（制度批准） |
| **验证方** | GOV-01 + GOV-03 |
| **验收标准** | ① 38 权限编码获得 ORG-00 批准 ② 29 项 super_admin 收敛方案获得 ORG-00 批准 ③ 五项强制空权限（DB.ROLE.MANAGE 等）获得 GOV-02 审查 |
| **失败回退** | 若 SoD 规则有冲突，返回 3C 修订 → 重新提交 |
| **Gate** | Gate 0.5 |
| **当前状态** | **NOT_TRIGGERED** |

---

## Step 3：权限拆分实施设计

| 字段 | 值 |
|---|---|
| **目标** | 完成代码级权限拆分详细设计文档 |
| **前置条件** | Step 2 完成 |
| **发起方** | ORG-03 DBO + SYS-01 系统管理员 |
| **审查方** | GOV-01 + GOV-02（审查 SoD 不被破坏） |
| **批准方** | ORG-01 项目负责人 |
| **执行方** | —（设计文档） |
| **验证方** | GOV-03 独立验证（审查迁移策略可执行性） |
| **验收标准** | ① 每个 super_admin 绕过点有明确拆分方案（文件 + 行号 + 修改点） ② 旧 Token/缓存/历史兼容有缓解方案 ③ 回滚方案可执行 ④ 测试用例覆盖所有 29 项权限 |
| **失败回退** | 若拆分方案会破坏现有功能，返回修改设计 → 重新审批 |
| **Gate** | Gate 1 前（内部设计） |
| **当前状态** | **NOT_TRIGGERED** |

---

## Step 4：测试环境原型验证

| 字段 | 值 |
|---|---|
| **目标** | 在 DEV 环境实现最小权限拆分原型 |
| **前置条件** | Step 3 设计文档批准 |
| **发起方** | SYS-01 系统管理员 |
| **审查方** | GOV-03 独立验证 |
| **批准方** | ORG-01 项目负责人（批准进入 DEV） |
| **执行方** | SYS-01 + ORG-03 |
| **验证方** | GOV-03（功能验证） + GOV-01（SoD 验证） |
| **验收标准** | ① DEV 环境 Permission 表全量导入 38 编码 ② RolePermission 绑定按 3C 矩阵建立 ③ 至少 3 个高风险端点（DB 迁移、审计日志、用户创建）已从 require_role("super_admin") 改为 require_permission ④ super_admin 绕过条件已在 DEV 代码中逐步移除（分阶段） ⑤ DEV 测试通过 + 旧 Token 兼容通过 |
| **失败回退** | 任何验证失败 → 恢复 DEV 代码 → 重新设计 |
| **Gate** | Gate 1.5 |
| **当前状态** | **NOT_TRIGGERED** |

---

## Step 5：旧权限迁移和兼容验证

| 字段 | 值 |
|---|---|
| **目标** | 在 STAGING 环境完成全量权限迁移 + 兼容测试 |
| **前置条件** | Step 4 DEV 验证通过 |
| **发起方** | SYS-02 用户管理员 |
| **审查方** | GOV-02 |
| **批准方** | ORG-01 项目负责人（批准进入 STAGING） |
| **执行方** | SYS-02 + SYS-04（API Key 迁移） |
| **验证方** | GOV-03 |
| **验收标准** | ① 所有现有用户的权限迁移到新 RolePermission 绑定 ② 历史 UserBrandPermission 保留但重新校验 granted_by 合法性 ③ API Key 权限按 scope 白名单重新配置 ④ super_admin 用户的旧权限收敛到最小必要集 ⑤ STAGING 端到端测试通过 |
| **失败回退** | 恢复 STAGING 数据库 + 恢复旧代码 + 重新迁移 |
| **Gate** | Gate 2 |
| **当前状态** | **NOT_TRIGGERED** |

---

## Step 6：独立安全审查

| 字段 | 值 |
|---|---|
| **目标** | GOV-01 + GOV-02 完成独立安全审查 |
| **前置条件** | Step 5 STAGING 验证通过 |
| **发起方** | GOV-01 独立复核 |
| **审查方** | GOV-01 + GOV-02（联合审查） |
| **批准方** | —（独立审查，非批准） |
| **执行方** | —（审查） |
| **验证方** | —（审查报告即验证） |
| **验收标准** | ① GOV-01 SoD 冲突审计（无冲突） ② GOV-02 高风险权限审批流程审计（四角色分离） ③ 独立审查报告归档 ④ 无 Critical 或 High 严重度发现 |
| **失败回退** | 若有发现，返回 Step 3 重新设计 + Step 4/5 重新验证 |
| **Gate** | Gate 1 阻塞解除前置 |
| **当前状态** | **NOT_TRIGGERED** |

---

## Step 7：生产变更审批

| 字段 | 值 |
|---|---|
| **目标** | 完成 PROD 环境变更审批（OAR-4/5/6 外部证据 + DEC 批准） |
| **前置条件** | Step 6 独立审查通过 + Gate 1 现有外部证据流程（EV-EXT-07 等） |
| **发起方** | ORG-01 项目负责人 |
| **审查方** | GOV-01 + GOV-02 + GOV-03 |
| **批准方** | AUTHORITY_NOT_ESTABLISHED |
| **执行方** | —（审批） |
| **验证方** | GOV-01 |
| **验收标准** | ① OAR-4/5/6 外部证据全部齐备（EV-EXT-01~07） ② DEC-OAR4/5/6 从 PENDING → APPROVED ③ bage_ro_audit 创建并启用 ④ Gate 1 从 BLOCKED → PASSED |
| **失败回退** | 若 Gate 1 未通过，所有后续步骤暂停 |
| **Gate** | **Gate 1**（本项目全局门禁） |
| **当前状态** | **BLOCKED** |

---

## Step 8：分阶段实施（PROD 波次）

### 波次划分

| 波次 | 范围 | 独立审批 | 独立验证 |
|---|---|---|---|
| **Wave 0：紧急安全网** | 保留 super_admin 作为紧急回滚（默认禁用）；设置 `AUTHORITY_NOT_ESTABLISHED` 联合授权启用机制 | GOV-02 | GOV-03 |
| **Wave 1：基础权限收敛** | resolver + context + dependencies 三层逐步移除 super_admin 放行 | GOV-02 | GOV-03 |
| **Wave 2：资源守卫收敛** | resource_guard + 路由层软拦截移除 super_admin 放行 | GOV-02 | GOV-03 |
| **Wave 3：硬拦截替换** | audit_logs + rbac 用户创建从 require_role("super_admin") 改为 require_permission | GOV-02 | GOV-03 |
| **Wave 4：DB 权限分层** | DB.MIGRATION.EXECUTE / DB.RESTORE.EXECUTE 强制 EV-EXT-07 四阶段 | GOV-02 | GOV-03 |
| **Wave 5：Secret 权限分层** | Secret 存储 API + SECRET.VALUE.READ 独立守卫 | GOV-02 | GOV-03 |
| **Wave 6：全量 SoD 审计** | 所有 38 权限编码 + 16 岗位全量 SoD 审计 | GOV-01 + GOV-02 | GOV-03 |

### 每波次流程

```
① SYS-01 实施代码变更 → ② GOV-02 独立审批（EV-EXT-07） → 
③ SYS-01 执行迁移（带回滚脚本） → ④ GOV-03 独立验证 → 
⑤ ORG-01 项目负责人验收 → ⑥ GOV-01 独立复核
```

---

## Step 9：回滚验证

| 字段 | 值 |
|---|---|
| **目标** | 每波次实施后立即演练回滚 |
| **前置条件** | Step 8 每波次 |
| **发起方** | SYS-01 |
| **审查方** | GOV-02 |
| **批准方** | ORG-01 |
| **执行方** | SYS-01 |
| **验证方** | GOV-03 |
| **验收标准** | ① 回滚脚本演练通过（模拟失败 → 执行回滚 → 验证恢复） ② 回滚时间在 5 分钟内 ③ 回滚后数据完整性验证通过 ④ 审计记录完整 |
| **失败回退** | 若回滚失败，维持 PROD 旧版本 → 调查原因 |
| **当前状态** | **NOT_TRIGGERED** |

---

## Step 10：上线后持续审计

| 字段 | 值 |
|---|---|
| **目标** | 永久运行的权限审计和监控 |
| **前置条件** | Step 8 Wave 6 完成 |
| **发起方** | GOV-01 独立复核 |
| **审查方** | GOV-01 + GOV-02 |
| **批准方** | ORG-00（季度复核） |
| **执行方** | SYS-03 + GOV-01 |
| **验证方** | GOV-03 |
| **验收标准** | ① 每周：权限异常访问告警 ② 每月：SoD 冲突扫描 ③ 每季度：全量权限审计报告 ④ 每年：岗位体系重新评估 |
| **失败回退** | 发现高危异常 → 立即触发 Wave 0 安全网（临时启用 super_admin）→ 事后独立审查 |
| **当前状态** | **NOT_TRIGGERED** |

---

## 审批与验证要求汇总

### 所有高风险操作必须满足

| 要求 | 说明 |
|---|---|
| 独立审批 | 申请人 ≠ 审批人（GOV-02） |
| 独立验证 | 执行人 ≠ 验证人（GOV-03） |
| 独立监督 | 整个流程可被 GOV-01 独立复核 |
| 四阶段状态机 | NOT_REQUESTED → AUTHORIZATION_PENDING → AUTHORIZED_NOT_EXECUTED → VERIFIED |
| 审计轨迹 | 每一步有完整审计记录 |
| 时间绑定 | 临时权限最长 8 小时 |
| 自动失效 | 到期自动 revoke |

### 禁止操作

| 禁止 | 说明 |
|---|---|
| 同一人完成申请+审批+执行+验证 | 四角色必须分离 |
| super_admin 自动绕过任何审批 | Wave 0 后 super_admin 默认禁用 |
| 生产操作无独立验证 | 必须有 GOV-03 |
| 审批人同时执行自己审批的操作 | No Self-Approval |

---

## 角色分配状态（路线图中只使用岗位名称）

| 岗位 | 路线图中使用 | 当前状态 |
|---|---|---|
| ORG-00 总经理 | 批准方 | POSITION_DEFINED / NOT_ASSIGNED |
| ORG-01 项目负责人 | 执行方 + 验收方 | POSITION_DEFINED / NOT_ASSIGNED |
| ORG-03 DBO | 设计方 + 执行方 | POSITION_DEFINED / NOT_ASSIGNED |
| ORG-04 安全负责人 | 发起方（权限架构批准） | POSITION_DEFINED / NOT_ASSIGNED |
| **GOV-01 独立复核** | 审查方 + 验证方 | POSITION_DEFINED / NOT_ASSIGNED |
| **GOV-02 独立授权** | 独立审批方 | POSITION_DEFINED / NOT_ASSIGNED |
| **GOV-03 独立验证** | 独立验证方 | POSITION_DEFINED / NOT_ASSIGNED |
| SYS-01 系统管理员 | 执行方 | POSITION_DEFINED / NOT_ASSIGNED |
| SYS-02 用户管理员 | 执行方（权限迁移） | POSITION_DEFINED / NOT_ASSIGNED |
| SYS-03 系统审计 | 持续审计 | POSITION_DEFINED / NOT_ASSIGNED |
| AUTHORITY_NOT_ESTABLISHED | Gate 0 补齐前的批准方占位 | — |

> **关键声明**：路线图中所有"负责人"都是**岗位名称**，不是具体自然人。当前所有岗位均为 POSITION_DEFINED / NOT_ASSIGNED。
