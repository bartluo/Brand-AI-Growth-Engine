---
document_id: ORG-GM-001
document_type: 总经理（ORG-00）任命决议
authority_source: PENDING_ORG_APPROVAL（必须与 ORG-ART-001 最高决策机构一致）
effective_date: PENDING_ORG_APPROVAL
scope: Brand AI Growth Engine 项目及本组织范围
supersedes: 无
approval_status: PENDING_ORG_APPROVAL
depends_on: ORG-ART-001
---

# 总经理（ORG-00）任命及授权

> **前置依赖**：本文件必须在 ORG-ART-001 生效后由 ORG-ART-001 声明的最高决策机构批准。
> **关键约束**：本文件只定义岗位授权规则，**不任命任何具体自然人**。自然人任命是本文件生效后独立执行的 L3 人员任命流程。

---

## 1. 岗位定义确认

本组织确认 Phase 3D.3C 定义的 ORG-00 总经理岗位：

| 字段 | 值 | 确认状态 |
|---|---|---|
| position_id | ORG-00 | ⏳ 待组织方确认 |
| position_name | 总经理（General Manager） | ⏳ 待组织方确认 |
| position_purpose | 组织级最高授权、制度批准和重大事项最终决策 | ⏳ 待组织方确认 |
| current_state | POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED | ⏳ 待组织方确认（此状态在自然人任命前保持不变） |

完整岗位说明书见 [Phase 3D.3C 岗位目录 ORG-00 条](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3C_ORGANIZATION_POSITION_CATALOG.md)。

---

## 2. 权限范围（预填充，组织方确认即生效）

### 2.1 总经理**有权**：

| # | 权限 | 依据 |
|---|---|---|
| P1 | 批准组织岗位体系制度（L1） | ORG-ART-001 权限层级图 |
| P2 | 批准每个岗位的岗位设置（L2，**每个岗位单独批准**，不得一次性批量批准） | Phase 3D.3C 岗位批准矩阵 |
| P3 | 批准常规系统权限授予（L4，高风险权限需 GOV-02 独立审批后总经理二次确认） | Phase 3D.3C-A L4 权限授予流程 |
| P4 | 审批重大例外事项（**必须有独立治理岗位 GOV-01 的前置审查**） | Phase 3D.3C-A |
| P5 | 发起独立治理岗位（GOV-01/GOV-02/GOV-03）的人员任命 | ORG-ART-001 权限层级图 |

### 2.2 总经理**不得**（强制禁止）：

| # | 禁止 | 依据 |
|---|---|---|
| B1 | 批准自己担任总经理的任命 | No Self-Approval + Phase 3D.3C-A Q5 |
| B2 | 批准自己申请的任何高风险权限 | No Self-Approval + Phase 3D.3C-A Q6 |
| B3 | 自动拥有数据库超级用户权限（DB superuser） | Phase 3D.3C-A Q6 强制规则 |
| B4 | 自动拥有 Secret 内容读取权限（SECRET.VALUE.READ） | Phase 3D.3C-A Q6 + RBAC 收敛 C2 |
| B5 | 绕过独立治理岗位（GOV-01/GOV-02/GOV-03）的独立性 | Phase 3D.3C-A Q7 |
| B6 | 代替独立治理岗位执行独立复核、独立授权或独立验证 | Phase 3D.3C SoD 硬约束 |
| B7 | 直接执行生产操作（迁移/权限变更/Secret 操作） | 这些操作必须由执行岗位执行 + GOV-02 独立审批 + GOV-03 独立验证 |

---

## 3. 与独立治理岗位的关系

### 3.1 汇报关系

```
独立治理岗位（GOV-01 / GOV-02 / GOV-03）
  行政汇报 → 总经理（ORG-00）
  但独立性 → 不被总经理的自我检查替代
  关键 → GOV-02 独立审批岗 不受总经理指令约束（否则 = 总经理自审自批）
```

### 3.2 强制 SoD 约束

| 场景 | 总经理可以做 | 总经理不得做 |
|---|---|---|
| GOV-01 独立复核发现问题 | 接收复核报告，安排整改 | 修改复核结论 / 阻止整改 |
| GOV-02 独立审批高风险操作 | 查看审批记录，作为流程一环 | 要求 GOV-02 批准自己申请的操作 / 代替 GOV-02 审批 |
| GOV-03 独立验证执行结果 | 查看验证报告 | 代替 GOV-03 验证自己批准的操作 |

---

## 4. 自然人任命流程

本文件只定义岗位授权规则。自然人任命必须经过以下独立流程：

```
① ORG-ART-001 声明的最高决策机构 → 提名总经理人选
② GOV-01 独立复核 → 确认被提名人与所有 SoD 冲突岗位无利益冲突
③ 最高决策机构 → 正式任命（不得由被任命人自己批准）
④ 任命文件签署 → 本文件 ORG-GM-001 附页
⑤ 系统权限授予 → 独立 L4 流程（不得因任命自动获得权限）
```

**当前状态**：`PERSON_NOT_ASSIGNED`。本文件未任命任何人。

---

## 5. 待组织方确认的 5 处关键位置

| 位置 | 字段 | 如何填写 |
|---|---|---|
| 1 | authority_source | 替换为最高决策机构名称（必须与 ORG-ART-001 一致） |
| 2 | effective_date | 替换为确认日期 |
| 3 | 岗位定义确认 | 逐条 ✅ / ⚠️ / ❌ 或提出修改 |
| 4 | 权限范围 P1~P5 + B1~B7 | 逐条 ✅ / ⚠️ / ❌ 或提出修改 |
| 5 | 独立治理岗位关系 + SoD 约束 | 逐条 ✅ / ⚠️ / ❌ 或提出修改 |

---

## 6. 签字/确认区

| 角色 | 姓名 | 签字/确认 | 日期 |
|---|---|---|---|
| 最高决策机构代表（必须与 ORG-ART-001 一致） | | **PENDING_ORG_APPROVAL** | |

---

## 7. 生效条件

1. ORG-ART-001 已生效
2. 所有 `PENDING_ORG_APPROVAL` 标记被替换
3. 最高决策机构代表签字/确认完成
4. Git 提交到 main/master 分支

生效后，ORG-00 岗位进入 `POSITION_APPROVAL_PENDING`（等待自然人任命）。自然人任命完成后进入 `POSITION_APPROVED → PERSON_ASSIGNMENT_PENDING`。

**当前状态**：本文件未生效。ORG-00 维持 `POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED`。
