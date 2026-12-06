# OAR-4 / OAR-5 / OAR-6 负责人材料交付跟踪表（Owner Delivery Tracker）

| 项 | 值 |
|---|---|
| 跟踪表编号 | TRACKER-GATE1-DELIVERY |
| 阶段来源 | Stage 17 / T4 / P3 / Phase 3D.3B.12 → 3D.3B.13（受控修订） |
| 交付版本 | **v2 — 经 Phase 3D.3B.13 修订、冻结**；前序 v1（3D.3B.12 原始产出）已被替换，冻结后生产实施前不再改动 |
| 与登记表关系 | **证据状态唯一登记入口仍是 `OAR_4_5_6_GATE_1_EVIDENCE_INTAKE_REGISTER.md`**；本表仅跟踪"通知分发与回收"过程，不承载证据五态审核结论，不替代登记表 |
| 基线 | branch `master` / HEAD `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 建立日期 | 2026-12-05（v1）；2026-12-05 修订并冻结（v2） |

## 一（补充）：v2 修订摘要（供人工分发与填写方知晓）

> 3D.3B.13 对三份提交模板做了受控最小修改，目的是提高 CURRENT_FACT / TARGET_DESIGN 分离度、增强每个 EV 子项的独立追溯性、补全 PostgreSQL 权限语义易错点。**通知文件未改写，模板文件名未变，EV 编号与登记入口保持不变**；分发时直接使用本版本跟踪表引用的模板即可。

| 模板 | v1（3B.12） | v2（3B.13 冻结版） |
|---|---|---|
| OAR-4 OPS 模板 | 实例清单 8 列、入口 12 列、覆盖链 6 项、单一公共元信息、无责任边界声明 | 实例清单加"事实性质"列、入口加"云控制平面入口/临时访问路径"、覆盖链扩到 10 项（含防火墙/临时路径/备份恢复）、**每个 EV 子项独立元信息**、增加三层责任边界（OPS→DBO→SO）及"三层不等价"声明 |
| OAR-5 OPS/DBO 模板 | FACT/INFERENCE/UNKNOWN 分类、单一公共元信息、无 CURRENT/TARGET 分离 | 顶部强制 CURRENT_FACT / TARGET_DESIGN / NOT_CREATED / NOT_IN_PRODUCTION 分离说明、**五类身份矩阵（当前 vs 目标）**、两个 EV 子项独立元信息、核验点增加 CURRENT_FACT vs TARGET_DESIGN 双栏、**生产实施授权边界声明（DEC-OAR5 批准≠账号创建/密码生成/改角色等）** |
| OAR-6 SO/DBO 模板 | FACT/INFERENCE/UNKNOWN、单一 FACT 表、DEFAULT PRIVILEGES 7 问、EV-EXT-07 单一 trusted 说明 | CURRENT_FACT / TARGET_DESIGN 分离说明、**五类身份矩阵加直接/间接角色成员 / INHERIT / SET ROLE / PUBLIC 权限检查**、Owner 表加"对象创建身份 / 创建者是否即 Owner / 所有权交接流程"、**DEFAULT PRIVILEGES 创建者适用范围矩阵**（纠正"一次 ALTER 覆盖所有"错误假设）、EV-EXT-07 修正为 `pg_available_extension_versions.trusted`（非 extensions）、**独立授权五态 NOT_REQUESTED→VERIFIED** + 授权细节 13 字段、**四层授权分离（L1 技术方案批准 ≠ L2 只读核验授权 ≠ L3 变更申请 ≠ L4 实施批准）** |

## 一、状态语义与防伪造纪律

- `Notice prepared`：通知/模板文件已在仓库真实生成（仅此项当前为 YES）。
- `Notice delivered`：材料已通过真实渠道（企业微信/邮件/工单）发出，须有发送记录佐证。
- `Recipient confirmed`：负责角色回复确认收到，须有确认记录。
- `Evidence received date`：实际收到外部证据的日期；无材料则 NO / PENDING。
- 严格区分四个动作，不得逐级夸大：
  - **生成通知 ≠ 已发送；已发送 ≠ 已签收；已签收 ≠ 证据已提交；证据已提交 ≠ 证据已通过审核。**
- 无真实记录时，delivered / confirmed 一律 NO，日期一律 PENDING；不得由 Trae 代填。
- 证据审核状态（RECEIVED/UNDER_REVIEW/ACCEPTED/REJECTED）只在登记表更新；本表 `Review status` 仅作过程引用。

## 二、交付跟踪主表

| 交付组 | 收件角色 | 通知文件 | 提交模板 | Notice prepared | Notice delivered | Delivery date | Recipient confirmed | Evidence expected date | Evidence received date | Reviewer | Review status | Decision status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A 组 / OAR-4 | OPS 负责人（DBO 复核、SO 决策） | OAR_4_OPS_OFFICIAL_SUBMISSION_NOTICE.md | OAR_4_OPS_EVIDENCE_SUBMISSION_TEMPLATE.md | YES | NO | PENDING | NO | 由项目负责人确认 | NO（PENDING） | SO | PENDING | DEC-OAR4：PENDING |
| B 组 / OAR-5 | OPS 负责人 + DBO 负责人（SO 批准） | OAR_5_OPS_DBO_OFFICIAL_SUBMISSION_NOTICE.md | OAR_5_OPS_DBO_EVIDENCE_SUBMISSION_TEMPLATE.md | YES | NO | PENDING | NO | 由项目负责人确认 | NO（PENDING） | SO | PENDING | DEC-OAR5：PENDING |
| C 组 / OAR-6 | SO 负责人 + DBO 负责人 | OAR_6_SO_DBO_OFFICIAL_SUBMISSION_NOTICE.md | OAR_6_SO_DBO_DECISION_SUBMISSION_TEMPLATE.md | YES | NO | PENDING | NO | 由项目负责人确认 | NO（PENDING） | SO | PENDING | DEC-OAR6：PENDING |

> `Notice prepared = YES` 的唯一依据是上述 6 份通知/模板文件已在本阶段真实生成；除此之外的任何交付动作均无真实记录，故全部为 NO / PENDING。

## 三、关联 EV 回收对照（状态以登记表为准，本表只跟踪回收）

| EV ID | 责任角色 | 所属交付组 | 当前证据状态（登记表） | 关联决策 |
|---|---|---|---|---|
| EV-EXT-01 | OPS | A / OAR-4 | NOT_PROVIDED | DEC-OAR4 |
| EV-EXT-02 | OPS | A / OAR-4 | NOT_PROVIDED | DEC-OAR4 |
| EV-EXT-03 | OPS | A / OAR-4 | NOT_PROVIDED | DEC-OAR4 |
| EV-EXT-04 | OPS + DBO | B / OAR-5 | NOT_PROVIDED | DEC-OAR5 |
| EV-EXT-05 | OPS + DBO | B / OAR-5 | NOT_PROVIDED | DEC-OAR5 |
| EV-EXT-06 | SO + DBO | C / OAR-6 | NOT_PROVIDED | DEC-OAR6 |
| EV-EXT-07 | DBO（SO 批准核验方案） | C / OAR-6 | NOT_PROVIDED | DEC-OAR6 |

## 四、人工分发后的更新规则（供实际执行人使用，Trae 不预填）

1. 真实发送后，凭发送记录将对应组 `Notice delivered` 改 YES、填 `Delivery date`；
2. 收到负责角色确认后，将 `Recipient confirmed` 改 YES；
3. 与负责角色确认回收时间后填 `Evidence expected date`（正式截止日期由项目负责人确认）；
4. 实际收到证据时填 `Evidence received date`，并在登记表将对应 EV 置 `RECEIVED`；
5. 审核在登记表推进 `UNDER_REVIEW → ACCEPTED/REJECTED`，本表 `Review status` 同步引用结果；
6. 负责人在 DEC 记录签署后，更新 `Decision status`；未签署保持 PENDING。

## 五、当前快照计数（基于实际状态）

| 指标 | 数量 |
|---|---:|
| 通知/模板已准备（prepared）组数 | 3 |
| 已真实发送（delivered） | 0 |
| 已签收确认（confirmed） | 0 |
| 已收到外部证据（received） | 0 |
| 决策已签署（APPROVED） | 0 |
