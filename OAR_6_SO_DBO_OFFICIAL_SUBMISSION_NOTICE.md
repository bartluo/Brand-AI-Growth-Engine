# 正式通知：OAR-6 迁移身份、对象 Owner 与默认权限决策提交（SO + DBO）

| 项 | 内容 |
|---|---|
| 通知编号 | NOTICE-OAR6 |
| 收件角色 | **SO 负责人（系统负责人）**、**DBO 负责人（数据库负责人）**；数据库迁移及平台架构负责人（如职责分离） |
| 发件/发起 | 系统负责人侧流程（Stage 17 / T4 / P3 / Phase 3D.3B.12） |
| 关联 OAR | OAR-6 数据库身份分离 / 对象所有权 / DEFAULT PRIVILEGES / 扩展安装权限 |
| 关联证据 | EV-EXT-06、EV-EXT-07 |
| 关联决策 | DEC-OAR6 |
| 关联门禁 | Gate 1（当前 **BLOCKED**） |
| 正式附件 | `OAR_6_SO_DBO_MIGRATION_IDENTITY_OWNERSHIP_DECISION_REQUEST.md` |
| 提交模板 | `OAR_6_SO_DBO_DECISION_SUBMISSION_TEMPLATE.md` |
| 登记入口 | `OAR_4_5_6_GATE_1_EVIDENCE_INTAKE_REGISTER.md`（唯一登记入口） |
| 基线 | branch `master` / HEAD `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 通知日期 | 2026-12-05 |
| 期望提交日期 | **由项目负责人确认**（本通知不臆造截止日期） |
| 发送状态 | **本文件为待分发材料；当前无真实发送记录，不得视为已发送或已签收** |

---

## 一、任务背景

当前生产路径中，Alembic 迁移与应用共用超级用户 `bage`，无独立迁移账号，生产编排没有 `CREATE ROLE / ALTER ... OWNER / ALTER DEFAULT PRIVILEGES`。E2E 测试设施虽已验证 bootstrap/owner/app 三身份分离与 DEFAULT PRIVILEGES 模式，但**仅限测试，不是生产决策、也未在生产实施**。在引入只读审计账号 `bage_ro_audit` 前，必须由 SO/DBO 对生产身份分离、对象所有权、默认权限与扩展管理责任作出正式、可追溯的决策。3B.11 确认相关外部证据仍为 0，Gate 1 处于 BLOCKED。

## 二、为什么需要这些证据与决策

- 身份不分离会使审计账号可能继承超管/迁移权限，违背最小权限与职责分离；
- 对象 Owner 与 DEFAULT PRIVILEGES 责任不清，会导致未来新增表/序列的权限失控，审计账号可能意外获得写权限或越权读取；
- 扩展安装权限不明确会造成 bootstrap 职责悬空；扩展真实 trusted 状态须以实例证据为准，不能凭测试环境注释推断。

## 三、正式附件

- 主附件：`OAR_6_SO_DBO_MIGRATION_IDENTITY_OWNERSHIP_DECISION_REQUEST.md`（含 C1~C5 决策表与签署区）；
- 填写载体：`OAR_6_SO_DBO_DECISION_SUBMISSION_TEMPLATE.md`（请在副本上填写，勿改原始请求文件）。

## 四、必须提交的材料清单

### DBO 须提交正式技术方案（对应 EV-EXT-06）

1. Bootstrap 身份的职责与权限边界；
2. Migration 身份的职责与权限边界；
3. Application 身份的职责与权限边界；
4. Worker 身份的职责与权限边界（如独立使用数据库身份）；
5. Audit 身份（`bage_ro_audit`）的职责与权限边界；
6. 五类身份是否独立及账号设计；
7. 数据库对象 Owner 分配原则（表/序列/视图/函数/未来对象）；
8. 新建表、序列及其他对象的默认权限管理责任；
9. `ALTER DEFAULT PRIVILEGES` 的执行身份与责任人；
10. Audit 身份如何避免继承 Migration、Bootstrap 等高权限（含禁止加入高权限角色成员关系的控制）；
11. 扩展安装、升级及对象所有权的管理责任。

### SO 须作正式决定（对应 EV-EXT-06）

- 是否批准五类身份分离方案；
- 是否批准独立 Migration 身份；
- 是否批准独立 Application / Worker 身份；
- 是否批准 Audit 身份的严格只读权限边界；
- 是否批准对象 Owner 与 DEFAULT PRIVILEGES 管理规则；
- 是否批准后续独立的扩展目录只读核验方案。

### EV-EXT-07 扩展在线核验（独立授权，对应单独申请材料）

- `uuid-ossp`：PostgreSQL 16 官方文档已明确为 **trusted**（非超管持库级 CREATE 可装），但实际安装版本与对象 Owner 仍须核验；
- `vector / pgvector`：非官方 contrib，**不得根据 E2E 脚本注释直接推断 trusted 状态**，须提供实际版本、control 文件或 `pg_available_extensions` 的 trusted 证据、对象 Owner、安装/升级权限责任；
- 不得笼统声称所有扩展都必须超级用户安装；
- **本阶段不连接数据库、不执行任何 SQL**；EV-EXT-07 的在线核验必须先取得单独、明确、可追溯的只读授权，且严格限定数据库、实例、账号、查询范围与有效期；
- 即使 SO 批准身份分离方案，也**不自动等于批准连接生产数据库执行查询**；如未获授权，EV-EXT-07 继续保持 UNKNOWN / NOT_PROVIDED。

## 五、不得提交的敏感信息

- 真实密码、连接串凭据、私钥、Token、真实 `.env` 内容；
- 决策材料只描述身份、权限、责任与策略，不包含任何可登录凭据；
- 实例标识如敏感可脱敏，但须可在受控环境对应。

## 六、提交格式要求

- 使用 `OAR_6_SO_DBO_DECISION_SUBMISSION_TEMPLATE.md` 的副本，DBO 填技术意见、SO 填正式决定；
- 每条结论标注 FACT / INFERENCE / UNKNOWN，不适用项写明理由；
- 批准范围精确到账号、对象、动作、环境；附加条件、复核周期、重新评估触发条件须完整；
- 决策须有签署角色与实际签署日期，不得倒签、不得由他人代填。

## 七、审核与签署要求

- 必须有真实 SO 决策与 DBO 技术意见，二者缺一不可；
- 八项验收（身份分离/Bootstrap 责任/Owner 策略/DEFAULT PRIVILEGES 职责/未来对象策略/vector 证据/uuid-ossp 证据/SO+DBO 书面决策）全部满足，OAR-6 才可申请进入 OWNER_REVIEW；
- EV-EXT-07 未取得独立只读核验授权前，扩展项保持 UNKNOWN，OAR-6 不得转 APPROVED。

## 八、提交后如何登记 EV 状态

- 送达 `RECEIVED` → 审核中 `UNDER_REVIEW` → 通过 `ACCEPTED` / 不合格 `REJECTED`；
- `RECEIVED` 不自动转 `ACCEPTED`；仅在唯一登记入口更新，技术建议不等于负责人批准，负责人批准也不等于数据库实施授权。

## 九、未提交时对 Gate 1 的影响

- EV-EXT-06/07 未全部 ACCEPTED 或 DEC-OAR6 无 SO+DBO 正式签署，OAR-6 保持 `EVIDENCE_REQUIRED`/`BLOCKED`；
- Gate 1 维持 **BLOCKED**；即使 OAR-4/5 通过，OAR-6 不满足则 Gate 1 仍不通过。

## 十、需要负责人回复确认的事项

1. SO 负责人、DBO 负责人分别确认收到并理解本通知及附件；
2. DBO 确认承担 EV-EXT-06 技术方案与 EV-EXT-07 只读核验执行（待授权）责任；
3. SO 确认承担 DEC-OAR6 正式决策与扩展只读核验授权审批责任；
4. 反馈材料预计提交日期，以及是否就 EV-EXT-07 提出独立只读核验授权申请（正式截止日期由项目负责人确认）。

---

> 本通知可直接复制到企业微信、邮件或项目管理系统。无真实人员姓名/邮箱/工单地址/截止日期前使用角色称谓。Trae 不自行决定生产账号设计、不代签决策、不连接数据库、不批准权限。
