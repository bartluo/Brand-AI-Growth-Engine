# 正式通知：OAR-5 Secret 管理与凭据控制证据提交（OPS + DBO）

| 项 | 内容 |
|---|---|
| 通知编号 | NOTICE-OAR5 |
| 收件角色 | **OPS 负责人**、**DBO 负责人**；Secret 管理平台/云平台安全负责人（如职责分离） |
| 发件/发起 | 系统负责人侧流程（Stage 17 / T4 / P3 / Phase 3D.3B.12） |
| 关联 OAR | OAR-5 独立密码 Secret 存储 / 访问控制 / 轮换 / 撤销 / 审计 |
| 关联证据 | EV-EXT-04、EV-EXT-05 |
| 关联决策 | DEC-OAR5 |
| 关联门禁 | Gate 1（当前 **BLOCKED**） |
| 正式附件 | `OAR_5_OPS_DBO_SECRET_MANAGEMENT_EVIDENCE_REQUEST.md` |
| 提交模板 | `OAR_5_OPS_DBO_EVIDENCE_SUBMISSION_TEMPLATE.md` |
| 登记入口 | `OAR_4_5_6_GATE_1_EVIDENCE_INTAKE_REGISTER.md`（唯一登记入口） |
| 基线 | branch `master` / HEAD `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 通知日期 | 2026-12-05 |
| 期望提交日期 | **由项目负责人确认**（本通知不臆造截止日期） |
| 发送状态 | **本文件为待分发材料；当前无真实发送记录，不得视为已发送或已签收** |

---

## 一、任务背景

只读审计账号 `bage_ro_audit` 需要独立、可追溯、可轮换、可撤销的密码管理机制。前序静态调查（3B.9）确认：仓库现状仅为 `.env` 文件 + `chmod 600` + `.gitignore`，**没有 KMS/Vault/云 Secret Manager/Docker Secrets 集成，也没有轮换、撤销与 Secret 访问审计流程**；独立三密码模式目前只存在于 E2E 测试设施，未进入生产。3B.11 确认外部证据仍为 0，结论 `BLOCKED — WAITING FOR EXTERNAL EVIDENCE`。

## 二、为什么需要这些证据

- 没有受控 Secret 存储与独立撤销能力时，审计账号密码一旦泄露无法快速吊销，且可能与高权限账号共用边界；
- Gate 1 的 OAR-5 项要求独立密码、受控存储、访问控制、轮换、撤销、读取审计均有证据，并经 SO 书面批准；
- 仅有文件系统权限不构成完整的集中式凭据管理方案，不能据此通过本 OAR。

## 三、正式附件

- 主附件：`OAR_5_OPS_DBO_SECRET_MANAGEMENT_EVIDENCE_REQUEST.md`（含 B1~B5 全部填写表与 OPS/DBO/SO 签署区）；
- 填写载体：`OAR_5_OPS_DBO_EVIDENCE_SUBMISSION_TEMPLATE.md`（请在副本上填写，勿改原始请求文件）。

## 四、必须提交的证据清单

### OPS 须提交（对应 EV-EXT-04 为主，并支撑 EV-EXT-05）

1. 实际使用的 Secret 存储系统类型（如无集中系统，明确写"仅本地 .env 文件"，不得虚构）；
2. Secret 所在区域及管理边界；
3. 静态加密、密钥管理、备份及恢复策略；
4. 哪些角色可以创建、读取、修改、轮换、撤销 Secret；
5. Secret 读取审计是否开启；
6. 审计记录保留期限及查询责任人；
7. 是否具备按使用者、账号或环境独立撤销的能力；
8. 紧急撤销及泄露应急处置流程。

### DBO 须提交（对应 EV-EXT-05 为主，并支撑 EV-EXT-04）

1. Bootstrap / Migration / Application / Worker / Audit 身份是否独立；
2. 各身份是否使用独立凭据；
3. 是否存在共享数据库密码；
4. 密码轮换周期及实际责任人；
5. 密码轮换后的连接验证流程；
6. 历史凭据失效验证方式；
7. 紧急撤销是否能独立执行；
8. 最近一次轮换或撤销流程验证的日期及证据。

### 双方共同确认

- 不同身份不得默认共享同一数据库密码；`bage_ro_audit` 使用独立密码，禁止复用 `bage`/应用/Migration 密码；
- Audit 身份不得获得不必要的高权限；
- 仅有 `.env` + `chmod 600` 不得描述为完整集中式 Secret 管理系统；
- 如当前无集中机制，如实提交现状、风险与建议，不得擅自引入新系统。

## 五、不得提交的敏感信息

- 真实密码、Secret 值、Token、API Key、私钥、证书私钥、完整连接串、真实 `.env` 内容；
- 只允许提交**脱敏元数据**：系统类型、Secret 名称/不敏感标识、所属环境、策略摘要、轮换/验证日期；
- 含真实秘密的提交按安全事件处理并判 REJECTED，同时启动该凭据轮换/撤销。

## 六、提交格式要求

- 使用 `OAR_5_OPS_DBO_EVIDENCE_SUBMISSION_TEMPLATE.md` 的副本，OPS 与 DBO 分别填写各自意见区；
- 每条证据标注编号、来源、生成日期、版本、脱敏情况、受控存放位置与真实性核验方法；
- 材料保存于受控系统，登记表只填可追溯引用，不在仓库粘贴秘密。

## 七、审核与签署要求

- OPS 出具 Secret 管理系统及访问控制意见；DBO 出具数据库凭据与身份分离技术意见；
- SO 对最终 Secret 管理方案作**书面批准（DEC-OAR5）**，批准范围明确到账号、环境、Secret 标识与持续控制条件；
- 九项验收（独立密码/存储/访问控制/读取审计/轮换/紧急撤销/责任人/OPS+DBO 双证据/SO 批准）缺一即保持 EVIDENCE_REQUIRED/BLOCKED。

## 八、提交后如何登记 EV 状态

- 送达登记 `RECEIVED` → 审核中 `UNDER_REVIEW` → 通过 `ACCEPTED` / 不合格 `REJECTED`；
- `RECEIVED` 不自动转 `ACCEPTED`；仅在唯一登记入口 `OAR_4_5_6_GATE_1_EVIDENCE_INTAKE_REGISTER.md` 更新。

## 九、未提交时对 Gate 1 的影响

- EV-EXT-04/05 未全部 ACCEPTED 或 DEC-OAR5 无 SO 书面批准，OAR-5 保持 `EVIDENCE_REQUIRED`/`BLOCKED`；
- Gate 1 维持 **BLOCKED**，`bage_ro_audit` 不得进入生产实施。

## 十、需要负责人回复确认的事项

1. OPS 负责人、DBO 负责人分别确认收到并理解本通知及附件；
2. 分别确认承担 EV-EXT-04（OPS 主责）与 EV-EXT-05（DBO 主责，双方协同）的提交责任；
3. 反馈各自证据预计提交日期（正式截止日期由项目负责人确认）；
4. 如当前确无集中式 Secret 机制，明确回复现状并提交风险与建设建议，不得虚构系统或证据。

---

> 本通知可直接复制到企业微信、邮件或项目管理系统。无真实人员姓名/邮箱/工单地址/截止日期前使用角色称谓。Trae 不代替 OPS/DBO 提交证据、不代签、不读取真实 Secret、不批准方案。
