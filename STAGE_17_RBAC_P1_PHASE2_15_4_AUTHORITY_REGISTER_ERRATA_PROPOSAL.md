# Phase 2.15.4 — Authority Register Errata Proposal

**文档日期**：2026-12-07
**提案性质**：勘误建议，**不修改 Register 正文**；需业务审批后方可落地
**审批状态**：`AUTHORITY_REGISTER_ERRATA_STATUS = PENDING_APPROVAL`

---

## 1. 原始 Register 原文（§零）

文件：`STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（SHA256 `C64D2ABC…E375`，本轮未修改）
章节：`## 零、强制安全不变量（不交由业务决策）`

原文两行：

```
| I-1 | API Key 的有效权限不得超过创建者在目标组织、目标品牌和授权委托范围内有权授予的权限 | ✅ create_key 逐品牌校验 V-1~V-4 |
| I-2 | organization_all Key 在 RBAC-D1 未决前 fail-closed | ✅ 禁止创建（raise 403）|
```

## 2. 源码审计结论（Phase 2.15.3 / 2.15.4 一致）

| 不变量 | 审计结论 | 文档 |
|---|---|---|
| I-1 | `I1_SOURCE_ENFORCEMENT_STATUS = NOT_PROVEN` | I1_SOURCE_FACT_AUDIT |
| I-2 | `I2_SOURCE_ENFORCEMENT_STATUS = NOT_ENFORCED` | I2_SOURCE_FACT_AUDIT |

## 3. 对应源码证据（路径 / 函数 / 行）

| 事实 | 位置 |
|---|---|
| `create_api_key` 无 AuthContext 参数、无 grantable 计算 | api_key_service.py L47-59、L68-104 |
| 路由仅传 `created_by=ctx.user_id` | api_keys.py L115-126 |
| organization_all 仅按角色门拒绝 | api_keys.py L91-97 |
| organization_all 展开全组织品牌，无 D1 判断 | api_key_service.py L107-125 |
| `_resolve_requester_org` 未在 create 调用（仅 revoke L154） | api_keys.py L74-82、L154 |
| backend 全库无 RBAC-D1 / decision_status 引用 | grep 零命中 |

## 4. 证据缺口汇总

### I-1 缺口
1. 创建者 AuthContext 未注入 create 链路；
2. 未计算创建者逐品牌 grantable permissions；
3. 未执行 `P_key ⊆ P_creator_grantable` 子集校验；
4. V-1（_resolve_requester_org）在 create 未调用；
5. 无创建者可授予性后端测试。

### I-2 缺口
1. 无 RBAC-D1 决策状态读取；
2. 无「D1 未决 → 拒绝 organization_all」分支；
3. 现有 403 是角色门，与 D1 无关。

## 5. 附带发现：Phase 2.15.3 文档的 backend 哈希不可复现

Phase 2.15.3 `ORGANIZATION_ALL_SOURCE_FACT_AUDIT` 记录的 7 个 backend 文件 SHA256（如 `0ACF3659…`）与本轮对干净工作区的实测值（如 `CCC725D5…`）不一致。由于 backend 目录本轮及上轮均无改动（git status 可证），该记录**不可复现**，判定为上阶段文档缺陷。本轮以实测值为准，见 I1_SOURCE_FACT_AUDIT §1。

## 6. 建议修改的准确文字（提案，未实施）

### I-1 建议替换为
```
| I-1 | API Key 的有效权限不得超过创建者在目标组织、目标品牌和授权委托范围内有权授予的权限 | ⚠ 源码未实施：create_api_key 未接收创建者 AuthContext，无 grantable 子集校验（I1_SOURCE_ENFORCEMENT_STATUS=NOT_PROVEN）|
```

### I-2 建议替换为
```
| I-2 | organization_all Key 在 RBAC-D1 未决前 fail-closed | ⚠ 源码未实施：仅按 super_admin/org_admin 角色门校验，无 RBAC-D1 决策读取（I2_SOURCE_ENFORCEMENT_STATUS=NOT_ENFORCED）|
```

### 同步建议
- §五 中 V-1/V-2/V-3 的「修复」列由「加调用/加校验」改为「未修复（源码核实）」；
- 保留"业务决策未签署"表述不变。

## 7. 修改前后差异

| 项 | 修改前 | 修改后（提案） |
|---|---|---|
| I-1 执行列 | `✅ create_key 逐品牌校验 V-1~V-4` | `⚠ 源码未实施 … NOT_PROVEN` |
| I-2 执行列 | `✅ 禁止创建（raise 403）` | `⚠ 源码未实施 … NOT_ENFORCED` |
| V-1/V-2/V-3 | 标注"修复" | 标注"未修复（源码核实）" |
| 业务决策答案 | 未签署 | **保持不变** |

## 8. 业务审批要求

1. 由工程负责人确认上述源码事实；
2. 由业务方决定 I-1/I-2 的目标语义（属于 D1 业务决策范围）；
3. 审批通过后，才可修改 Register 正文，并在 §五 记录修复计划；
4. 本阶段**不修改** Register，不将任何状态改为 PASS/ENFORCED/SIGNED。

## 9. 状态

```
AUTHORITY_REGISTER_ERRATA_STATUS = PENDING_APPROVAL
REGISTER_BODY_MODIFIED           = NO
BUSINESS_DECISION_ALTERED        = NO
```
