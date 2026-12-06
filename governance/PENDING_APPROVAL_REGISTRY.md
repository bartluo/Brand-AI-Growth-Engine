# 待组织方确认事项注册清单

> **目的**：汇总 `governance/` 目录下 5 份治理文件中所有需要组织方确认的位置，组织方对照本清单逐项完成后，所有治理文件即正式生效。

---

## 清单总览

| # | 文件 | 待确认位置数 | 关键确认项 |
|---|---|---:|---|
| 1 | `governance/ORGANIZATION_ARTICLES.md` | 7 | 组织名称、最高决策机构、治理框架采纳、强制分离规则 |
| 2 | `governance/GM_APPOINTMENT.md` | 5 | 总经理岗位确认、权限范围 P1~P5、禁止事项 B1~B7、SoD 约束 |
| 3 | `governance/POSITION_MANAGEMENT_POLICY.md` | 4 | 16 岗位体系采纳、L1/L2/L3/L4 四级分离 |
| 4 | `governance/SYSTEM_PERMISSION_POLICY.md` | 4 | 38 权限分类、4 项 RBAC 收敛方案、Secret 四层 + DB 八层 |
| 5 | `governance/HIGH_RISK_OPERATION_POLICY.md` | 4 | 四阶段状态机、五岗位职责分离、紧急处理 |
| **合计** | **5 份** | **24 处** | — |

---

## 逐项清单

### ORG-ART-001 — 组织章程摘要（7 处）

| # | 字段 | 内容说明 | 填写要求 |
|---:|---|---|---|
| A1-1 | 组织正式名称 | 替换 "Brand AI Growth Engine" 为正式名称 | 全名 |
| A1-2 | 最高决策机构名称 | 替换 `[PENDING_ORG_APPROVAL]` | 例如"XX 有限公司股东会" |
| A1-3 | 组织注册信息 | 日期/编号/类型 | 如实填写 |
| A1-4 | authority_source | 替换为最高决策机构名称 | 与 A1-2 一致 |
| A1-5 | effective_date | 替换为确认日期 | YYYY-MM-DD |
| A1-6 | 强制分离规则 R1~R7 | 逐条 ✅ / ⚠️ / ❌ | 有修改意见标注 |
| A1-7 | 最高决策机构代表签字 | 书面签字 / 等价确认 | 必须 |

### ORG-GM-001 — 总经理任命（5 处）

| # | 字段 | 内容说明 | 填写要求 |
|---:|---|---|---|
| A2-1 | authority_source | 最高决策机构名称 | 必须与 A1-2 一致 |
| A2-2 | effective_date | 确认日期 | YYYY-MM-DD |
| A2-3 | 岗位定义确认 | ORG-00 岗位说明书 | ✅ / ⚠️ / ❌ |
| A2-4 | 权限范围 P1~P5 + 禁止 B1~B7 | 逐条确认 | ✅ / ⚠️ / ❌ |
| A2-5 | 最高决策机构代表签字 | 书面签字 | 必须 |

### ORG-POS-001 — 岗位管理制度（4 处）

| # | 字段 | 内容说明 | 填写要求 |
|---:|---|---|---|
| A3-1 | authority_source | 最高决策机构名称 | 必须与 A1-2 一致 |
| A3-2 | effective_date | 确认日期 | YYYY-MM-DD |
| A3-3 | 16 岗位体系采纳 | 逐条确认 | ✅ / ⚠️ / ❌ |
| A3-4 | L1/L2/L3/L4 四级分离 | 逐条确认 | ✅ / ⚠️ / ❌ |

### ORG-PERM-001 — 系统权限管理制度（4 处）

| # | 字段 | 内容说明 | 填写要求 |
|---:|---|---|---|
| A4-1 | authority_source | 最高决策机构名称 | 必须与 A1-2 一致 |
| A4-2 | effective_date | 确认日期 | YYYY-MM-DD |
| A4-3 | 38 权限分类 + 4 项 RBAC 收敛 | 逐条确认 | ✅ / ⚠️ / ❌ |
| A4-4 | Secret 四层 + DB 八层 + 三身份分离 | 逐条确认 | ✅ / ⚠️ / ❌ |

### ORG-HR-001 — 高风险操作审批流程（4 处）

| # | 字段 | 内容说明 | 填写要求 |
|---:|---|---|---|
| A5-1 | authority_source | 最高决策机构名称 | 必须与 A1-2 一致 |
| A5-2 | effective_date | 确认日期 | YYYY-MM-DD |
| A5-3 | 四阶段状态机 + 五岗位职责分离 | 逐条确认 | ✅ / ⚠️ / ❌ |
| A5-4 | 紧急情况处理流程 | 逐条确认 | ✅ / ⚠️ / ❌ |

---

## 生效门禁（全部勾选 ✅ 后才能推进）

```
✅ A1-1~A1-7 全部完成 → ORG-ART-001 生效 → AUTHORITY_NOT_ESTABLISHED 消除
✅ A2-1~A2-5 全部完成 → ORG-GM-001 生效 → ORG-00 总经理岗位定义生效
✅ A3-1~A3-4 全部完成 → ORG-POS-001 生效 → 岗位体系制度批准
✅ A4-1~A4-4 全部完成 → ORG-PERM-001 生效 → 权限管理制度批准
✅ A5-1~A5-4 全部完成 → ORG-HR-001 生效 → 高风险流程批准
```

所有 5 份生效后 → L2 岗位设置批准流程正式启动（每个 16 岗位单独走 L2）。

---

## 完成后后续动作（组织方 + 项目方）

| 阶段 | 动作 | 谁做 |
|---|---|---|
| ✅ 本阶段 | 24 处确认全部完成 → 5 份文件 Git 提交 | 组织方 |
| L1→L2 | 每个岗位单独走 POSITION_APPROVAL_PENDING → POSITION_APPROVED | ORG-00（自然人任命后） |
| L2→L3 | 每个独立治理岗位（GOV-01/02/03）单独走人员任命流程 | 最高决策机构 |
| L3→L4 | 每个已任命人员的权限申请 → 审批 → 授予 | GOV-02 独立审批 + SYS-01 执行 |
| RBAC 收敛 | 按 Phase 3D.3C-A 10 步路线图分 7 波次实施 | SYS-01 + GOV-02 + GOV-03 |
| Gate 1 推进 | OAR-4/5/6 外部证据补齐 + DEC 批准 | 项目负责人 |

---

## 当前统一状态（未变）

```
所有 16 岗位：POSITION_DEFINED / PERSON_NOT_ASSIGNED / AUTHORIZATION_NOT_GRANTED
所有 38 权限：NOT_GRANTED
Gate 1：BLOCKED
所有 PENDING_ORG_APPROVAL：24 处未确认
```
