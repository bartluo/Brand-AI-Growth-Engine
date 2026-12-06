---
document_id: ORG-ART-001
document_type: 组织章程摘要（治理权限边界）
authority_source: PENDING_ORG_APPROVAL
effective_date: PENDING_ORG_APPROVAL
scope: Brand AI Growth Engine 项目及本组织范围内所有项目
supersedes: 无
approval_status: PENDING_ORG_APPROVAL
---

# Brand AI Growth Engine — 组织治理权限边界

> **文档性质**：本文件由项目方根据 Phase 3D.3C / 3C-A 治理框架预填充，所有需要组织方正式确认的位置标记 `PENDING_ORG_APPROVAL`。组织方确认后替换标记即可生效。本文件内容不得与组织正式章程冲突——若有冲突，以组织正式章程为准，项目方将同步修订。

---

## 1. 组织基本信息

| 字段 | 值 |
|---|---|
| 组织名称 | **Brand AI Growth Engine**（项目代号）/ `[PENDING_ORG_APPROVAL — 填写正式组织名称]` |
| 注册/成立日期 | `[PENDING_ORG_APPROVAL]` |
| 注册编号 | `[PENDING_ORG_APPROVAL]` |
| 组织类型 | `[PENDING_ORG_APPROVAL — 例如：有限责任公司 / 个体工商户 / 合伙企业 / 其他]` |

---

## 2. 决策机构及权限范围

### 2.1 机构清单

组织内以下机构拥有治理权限（按优先级从高到低）：

| 序号 | 机构名称 | 性质 | 有权力批准 | 无权力批准 |
|---:|---|---|---|---|
| 1 | **最高决策机构** | `[PENDING_ORG_APPROVAL — 例如：股东会 / 唯一股东 / 创始合伙人会议 / 其他]` | ① 组织章程变更 ② 岗位体系制度 ③ 总经理任命 ④ 高风险事项例外批准 | ① 日常业务操作 ② 单人权限变更 ③ 常规团队调整 |
| 2 | **总经理（ORG-00）** | 岗位（当前 POSITION_DEFINED / NOT_ASSIGNED） | ① 岗位设置（每个岗位单独批准） ② 常规系统权限授予（须遵守 SoD） ③ 项目资源调度 | ① 自我批准岗位任命 ② 自我批准高风险权限 ③ 自动获得 DB superuser / SECRET.VALUE.READ |
| 3 | **独立治理岗位组** | GOV-01 / GOV-02 / GOV-03（POSITIONS_DEFINED / NOT_ASSIGNED） | ① 独立复核（GOV-01） ② 独立授权审批（GOV-02） ③ 独立执行验证（GOV-03） | ① 生产操作 ② 组织人事任命 ③ 代替管理岗位执行自我检查 |

### 2.2 权限层级关系图

```
最高决策机构
  ├── 批准岗位体系制度（L1）
  ├── 批准总经理任命
  └── 审批高风险事项例外
      │
      ▼
总经理（ORG-00）
  ├── 批准岗位设置（L2）
  ├── 批准系统权限授予（L4，需 GOV-02 独立审批高风险）
  └── 禁止：自我批准 / 自动 super_admin
      │
      ▼
独立治理岗位组（GOV-01 / GOV-02 / GOV-03）
  ├── GOV-01：独立复核（只读证据，不操作生产）
  ├── GOV-02：独立授权审批（批准高风险，不执行）
  └── GOV-03：独立执行验证（验证执行结果，不批准不执行）
```

### 2.3 强制分离规则（已预填充，组织方确认即生效）

| # | 规则 | 依据 |
|---|---|---|
| R1 | 岗位定义 ≠ 人员任命 ≠ 系统权限授予（三级分离，不得合并） | Phase 3D.3C-A 批准机制 L1/L2/L3/L4 |
| R2 | 任何自我批准（Self-Approval）被禁止 | 3C / 3C-A No Self-Approval 硬规则 |
| R3 | 独立治理岗位不得被任何管理岗位的自我检查替代 | 3C GOV-01/02/03 独立性 |
| R4 | 总经理职位不自动获得系统超级管理员权限 | 3C-A Q6 强制规则 |
| R5 | GOV-02 独立授权人 ≠ 申请人 ≠ 执行人 ≠ 验证人 | 3C SoD 硬约束 |
| R6 | Secret 内容读取（SECRET.VALUE.READ）必须独立审批 + 时间绑定 + 全程审计 | 3C-A RBAC 收敛 C2 |
| R7 | 数据库高风险权限（MIGRATION / RESTORE / ROLE / ACL）必须独立审批 | 3C-A RBAC 收敛 C3 |

---

## 3. 本组织采纳的治理框架

本组织确认采纳以下文档作为治理框架的组成部分：

| # | 文档 | 路径 | 确认状态 |
|---|---|---|---|
| 1 | Phase 3D 系列治理记录（3B.5~3B.16 共 12 份） | `STAGE_17_T4_P3_PHASE_3D_3B_*` | ✅ 项目方已创建 / 待组织方确认 |
| 2 | Phase 3D.3C 岗位体系（16 岗位 + 38 权限编码 + SoD） | `STAGE_17_T4_P3_PHASE_3D_3C_*` | ✅ 项目方已创建 / 待组织方确认 |
| 3 | Phase 3D.3C-A 权限收敛设计 + 10 步路线图 | `*RBAC_PRIVILEGE_CONSOLIDATION_DESIGN*` 等 5 份 | ✅ 项目方已创建 / 待组织方确认 |
| 4 | 本文件 ORG-ART-001 | `governance/ORGANIZATION_ARTICLES.md` | ⏳ 待组织方确认 |

---

## 4. 待组织方确认的 7 处关键位置

| 位置 | 字段 | 如何填写 |
|---|---|---|
| 1 | 组织正式名称 | 替换 Brand AI Growth Engine 为正式名称 |
| 2 | 最高决策机构名称 | 替换 `[PENDING_ORG_APPROVAL]` 为实际机构 |
| 3 | 组织注册信息 | 填写注册日期/编号/类型 |
| 4 | 确认采纳的治理框架 | 逐条勾选或修改 |
| 5 | authority_source | 替换为确认本文件的机构名称 |
| 6 | effective_date | 替换为确认日期 |
| 7 | 强制分离规则 R1~R7 | 逐条确认或提出修改意见 |

---

## 5. 签字/确认区

| 角色 | 姓名 | 签字/确认 | 日期 |
|---|---|---|---|
| 最高决策机构代表 | | **PENDING_ORG_APPROVAL** | |
| 总经理（或代行人） | | **PENDING_ORG_APPROVAL** | |

> **确认方式**：书面签字扫描件上传仓库（PDF），或在本文件末尾添加确认声明并 Git 提交。

---

## 6. 生效条件

本文件满足以下条件后生效：
1. 所有 `PENDING_ORG_APPROVAL` 标记被替换为实际值
2. 最高决策机构代表签字/确认完成
3. Git 提交到 main/master 分支

生效后，`AUTHORITY_NOT_ESTABLISHED` 根因消除，L1 岗位体系制度批准可正式启动。
