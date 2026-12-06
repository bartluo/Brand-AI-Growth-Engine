# OAR-5 OPS / DBO 正式证据提交通知 — 数据库密码 Secret 管理

| 项 | 值 |
|---|---|
| 通知编号 | REQ-OAR5 |
| 阶段来源 | Stage 17 / T4 / P3 / Phase 3D.3B.10（前序 3D.3B.9） |
| 提交对象 | **OPS（运维）+ DBO（数据库负责人）**；SO 书面批准最终方案 |
| 关联 OAR | OAR-5 独立密码 Secret 存储 / 访问控制 / 轮换 / 撤销 / 审计 |
| 关联证据 | EV-EXT-04、EV-EXT-05 |
| 关联决策 | DEC-OAR5 |
| 关联门禁 | Gate 1（当前 **BLOCKED**） |
| 当前 OAR 状态 | EVIDENCE_REQUIRED |
| 基线 | branch `master` / HEAD `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 通知日期 | 2026-12-05 |

> 仓库现状（3B.9 已固定 FACT）：仅 `.env` + `chmod 600` + `.gitignore`，无 KMS/Vault/云 Secret Manager/Docker Secrets，无轮换/撤销/访问审计流程；独立三密码模式仅存在于 E2E 设施。**任何人不得以"目前使用 chmod 600"代替完整的独立凭据管理方案。**

---

## 0. 保密红线（提交前必读）

- **严禁提交真实密码、完整连接串、Token、API Key、私钥、证书私钥、真实 `.env` 内容。**
- 只允许提交**脱敏元数据**：管理系统类型、Secret 名称/不敏感标识、所属环境、策略摘要、轮换/验证日期。
- 不得为"证明 Secret 存在"而粘贴 Secret 值；不得把真实 Secret 写入本文件、报告、日志、工单或外部服务。
- 如当前无集中式 Secret 管理机制，应**如实提交现状、风险与建议**，不得擅自引入新系统，也不得虚构一个系统。
- 含真实秘密的提交将按安全事件处理并判 **REJECTED**。

---

## B1. Secret 存储机制（对应 EV-EXT-04）

| # | 字段 | OPS / DBO 答复 |
|---|---|---|
| 1 | Secret 管理系统名称或类型（如无集中系统，明确写"仅本地 .env 文件"） | PENDING |
| 2 | 所属环境（Production / DR / 其他） | PENDING |
| 3 | 脱敏 Secret 标识（仅名称/ID，不含值） | PENDING |
| 4 | 存储区域 / 地域 | PENDING |
| 5 | 加密方式说明（静态加密、密钥层级，不含密钥值） | PENDING |
| 6 | 备份与恢复策略 | PENDING |
| 7 | 是否与普通应用环境变量隔离 | PENDING |
| 8 | 是否具备独立数据库账号凭据管理（区别于应用账号） | PENDING |

---

## B2. 访问控制（对应 EV-EXT-04）

| # | 字段 | 答复 |
|---|---|---|
| 1 | 哪些责任角色（SO/DBO/OPS/应用运行身份）可以读取该 Secret | PENDING |
| 2 | 是否遵循最小权限 | PENDING |
| 3 | 管理员与使用者是否职责分离 | PENDING |
| 4 | 是否记录 Secret 读取审计（是/否 + 审计系统类型） | PENDING |
| 5 | 审计记录保留期限 | PENDING |
| 6 | 是否能够单独撤销某个使用者的访问权限（流程摘要） | PENDING |

---

## B3. 密码管理（对应 EV-EXT-05，逐项确认是/否 + 说明）

> 本节只确认策略与机制，**不收集任何真实密码**。

| # | 强制要求 | 确认（是/否） | 说明 / 证据标识 |
|---|---|---|---|
| 1 | `bage_ro_audit` 使用**独立密码** | PENDING | PENDING |
| 2 | 禁止复用 `bage`（超管/应用）密码 | PENDING | PENDING |
| 3 | 禁止复用应用数据库密码 | PENDING | PENDING |
| 4 | 禁止复用 Migration 账号密码 | PENDING | PENDING |
| 5 | 禁止密码进入 Git | PENDING | PENDING |
| 6 | 禁止密码进入日志 / 工单 / 报告 | PENDING | PENDING |
| 7 | 密码生成方式符合组织安全规范（机制说明，不含值） | PENDING | PENDING |

补充边界（持续有效，无需回答但须遵守）：不得把 `default_transaction_read_only=on` 当作密码安全或权限隔离方案；不得向 Trae 提供真实密码。

---

## B4. 轮换和紧急撤销（对应 EV-EXT-05）

| # | 字段 | 答复 |
|---|---|---|
| 1 | 轮换周期或触发条件 | PENDING |
| 2 | 轮换负责人（角色） | PENDING |
| 3 | 密码泄露后的紧急撤销流程（步骤摘要，不含秘密） | PENDING |
| 4 | 密码替换后的连接验证方式 | PENDING |
| 5 | 历史凭据失效确认方式 | PENDING |
| 6 | 最后一次轮换日期，或当前机制的最后验证日期 | PENDING |
| 7 | 泄露事件处理流程与责任人 | PENDING |

---

## B5. OPS / DBO / SO 决策签署区

> OPS 与 DBO 须**分别**提交意见；SO 对最终 Secret 管理方案作书面批准。未填写项保持 `PENDING`，Trae 不得代签。

| 角色 | 意见 / 决定 | 签署（角色/责任标识） | 日期 |
|---|---|---|---|
| OPS 意见（存储、访问控制、轮换、撤销的运维侧） | PENDING | PENDING | PENDING |
| DBO 意见（独立账号、数据库侧凭据与连接验证） | PENDING | PENDING | PENDING |
| SO 最终书面批准 | PENDING（APPROVED / REJECTED / PENDING） | PENDING | PENDING |

| 决策字段 | 内容 |
|---|---|
| 最终决定 | PENDING |
| 批准范围（精确到账号/环境/Secret 标识） | PENDING |
| 批准环境 | PENDING |
| 批准条件 / 持续控制条件 | PENDING |
| 复核周期 / 重新评估触发条件 | PENDING |
| 证据状态（NOT_PROVIDED / RECEIVED / UNDER_REVIEW / ACCEPTED / REJECTED） | NOT_PROVIDED |

---

## 审核标准

- 九项验收条件（独立密码方案 / 存储位置 / 访问控制 / 读取审计 / 轮换 / 紧急撤销 / 责任人 / OPS+DBO 双证据 / SO 书面批准）全部满足，方可申请 OAR-5 进入 OWNER_REVIEW。
- 缺任一项，或仅以 `chmod 600` 作答，OAR-5 保持 EVIDENCE_REQUIRED / BLOCKED，Gate 1 不通过。
- 收到材料 ≠ 通过；`RECEIVED` 不自动转 `ACCEPTED`；含真实秘密或脱敏不合格判 `REJECTED`。
