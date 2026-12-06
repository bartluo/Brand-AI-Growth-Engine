# OAR-4 / OAR-5 / OAR-6 Gate 1 统一证据提交总表（Evidence Intake Register）

| 项 | 值 |
|---|---|
| 登记表编号 | REG-GATE1-INTAKE |
| 阶段来源 | Stage 17 / T4 / P3 / Phase 3D.3B.10 |
| 关联门禁 | Gate 1（当前 **BLOCKED**） |
| EV 编号基线 | 与 Phase 3D.3B.9 报告第 7.2 节**完全一致**，不新增、不改义、不重排 |
| 基线 | branch `master` / HEAD `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 建立日期 | 2026-12-05 |

## 状态枚举（仅允许以下五值，不得自造）

`NOT_PROVIDED`（未提交） → `RECEIVED`（已收到，未审） → `UNDER_REVIEW`（审核中） → `ACCEPTED`（审核通过） / `REJECTED`（材料不合格退回）

> 铁律：**`RECEIVED` 不得自动转换为 `ACCEPTED`**；审核通过前一律不视为有效证据。当前所有外部证据初始状态均为 `NOT_PROVIDED`。

---

## 一、证据条目主登记（保留原始 EV 编号）

| EV ID | 内容 | 负责人 | 提交日期 | 证据版本 | 原始材料位置 | 脱敏确认 | 审核人 | 审核结果 | 关联决策编号 | 当前状态 |
|---|---|---|---|---|---|---|---|---|---|---|
| EV-EXT-01 | 生产/副本/灾备实例清单 | OPS | NOT_PROVIDED | NOT_PROVIDED | NOT_PROVIDED | PENDING | SO | PENDING | DEC-OAR4 | NOT_PROVIDED |
| EV-EXT-02 | 网络入口、安全组、白名单、隧道、跳板、VPN | OPS | NOT_PROVIDED | NOT_PROVIDED | NOT_PROVIDED | PENDING | SO | PENDING | DEC-OAR4 | NOT_PROVIDED |
| EV-EXT-03 | 配置覆盖链和完整性声明（7 问） | OPS | NOT_PROVIDED | NOT_PROVIDED | NOT_PROVIDED | PENDING | SO | PENDING | DEC-OAR4 | NOT_PROVIDED |
| EV-EXT-04 | Secret 存储、访问控制、审计元数据 | OPS + DBO | NOT_PROVIDED | NOT_PROVIDED | NOT_PROVIDED | PENDING | SO | PENDING | DEC-OAR5 | NOT_PROVIDED |
| EV-EXT-05 | 独立密码、轮换、紧急撤销流程与验证时间 | OPS + DBO | NOT_PROVIDED | NOT_PROVIDED | NOT_PROVIDED | PENDING | SO | PENDING | DEC-OAR5 | NOT_PROVIDED |
| EV-EXT-06 | 身份分离、Owner、DEFAULT PRIVILEGES 正式策略 | SO + DBO | NOT_PROVIDED | NOT_PROVIDED | NOT_PROVIDED | PENDING | SO | PENDING | DEC-OAR6 | NOT_PROVIDED |
| EV-EXT-07 | 两扩展在线版本、trusted、Owner 核验证据 | DBO（SO 批准核验方案） | NOT_PROVIDED | NOT_PROVIDED | NOT_PROVIDED | PENDING | SO | PENDING | DEC-OAR6 | NOT_PROVIDED |

字段填写约定：

- **提交日期 / 证据版本**：以实际提交为准，未提交保持 `NOT_PROVIDED`，不得预填。
- **原始材料位置**：受控文档库路径 / 工单编号 / IaC 版本号 / 云控制台导出件编号等可追溯标识；不得指向含真实 Secret 的明文文件。
- **脱敏确认**：提交方自检并由审核方复核，值为 `PENDING / PASS / FAIL`；FAIL 直接 REJECTED。
- **审核结果**：`PENDING / ACCEPTED / REJECTED`，须附 FACT/INFERENCE/UNKNOWN 判断与缺口说明。

---

## 二、证据分类与审核判断规则

每条证据在审核时必须标注其结论类型：

| 类型 | 定义 | 处置 |
|---|---|---|
| FACT | 由实际证据直接支持 | 可作为决策依据 |
| INFERENCE | 由已有事实推导，但尚未独立证实 | 不得单独支撑 APPROVED |
| UNKNOWN | 尚未取得证据或证据不足 | 保留 UNKNOWN，注明缺什么、责任角色 |
| REJECTED | 材料不完整、来源无法核实、脱敏不合格、或不能支持所声明事实 | 退回，状态置 REJECTED，记录原因 |

纪律：

- 证据不足时保留原始 UNKNOWN、说明缺口、指定责任角色；
- **不得用仓库搜索结果代替外部证据**；
- **不得由 Trae 补写负责人意见或代签**；
- 同一份仓库文档不得重复计为多个独立外部证据（仓库证据见 3B.9 EV-REPO/EV-DOC 系列，与本总表的外部 EV 分开管理）。

---

## 三、OAR 与 Gate 1 状态联动（当前快照）

| OAR | 依赖 EV | EV 当前状态 | OAR 状态机位置 | 负责人书面批准 | 对 Gate 1 影响 |
|---|---|---|---|---|---|
| OAR-4 | EV-EXT-01/02/03 | 全 NOT_PROVIDED | EVIDENCE_REQUIRED | 无 | 阻断 |
| OAR-5 | EV-EXT-04/05 | 全 NOT_PROVIDED | EVIDENCE_REQUIRED | 无 | 阻断 |
| OAR-6 | EV-EXT-06/07 | 全 NOT_PROVIDED | EVIDENCE_REQUIRED | 无 | 阻断 |

```
Gate 1 = BLOCKED
```

状态流转（不得跳级）：

- 正常路径：`EVIDENCE_REQUIRED → OWNER_REVIEW → APPROVED`；
- 证据不充分：保持 `EVIDENCE_REQUIRED` 或转 `BLOCKED`；
- 负责人拒绝：转 `REJECTED`；
- 仅当 OAR-4/5/6 **全部完成真实证据审核并取得对应负责人书面批准**后，才可申请 Gate 1 复核；本提交包的建立不代表 Gate 1 通过。

---

## 四、计数（建立时快照，基于实际状态）

| 指标 | 数量 |
|---|---:|
| 外部证据条目总数 | 7 |
| NOT_PROVIDED | 7 |
| RECEIVED | 0 |
| UNDER_REVIEW | 0 |
| ACCEPTED | 0 |
| REJECTED | 0 |
| 已取得负责人书面批准 | 0 |
