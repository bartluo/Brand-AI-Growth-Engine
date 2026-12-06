# Stage 17 / T4 / P3 / Phase 3D.3B.10
# OAR-4 / OAR-5 / OAR-6 外部证据正式提交包与负责人协作报告

| 项 | 值 |
|---|---|
| 阶段编号 | Stage 17 / T4 / P3 / Phase 3D.3B.10 |
| 任务名称 | OAR-4/5/6 外部证据正式提交包与负责人协作 |
| 前序阶段 | Phase 3D.3B.9（PASS WITH FOLLOW-UP） |
| 目标账号 | `bage_ro_audit`（尚未创建；无 GRANT/REVOKE/ALTER ROLE） |
| 报告日期 | 2026-12-05 |
| 执行性质 | 把 3B.9 证据请求转化为可交付责任人的正式材料（纯文档，只读） |
| 基线 branch / HEAD | `master` / `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 结论等级 | **PASS WITH FOLLOW-UP**（提交包完整；外部负责人尚未提交证据，Gate 1 仍 BLOCKED） |

---

## 1. 阶段执行范围

### 1.1 本阶段做了什么

不重复全仓扫描，而是基于 3B.9 已固定的静态证据与 7 项外部证据编号（EV-EXT-01~07），生成可直接交给 OPS/DBO/SO 的**正式证据提交与决策材料**，统一填写格式、审核标准、脱敏红线与状态流转。

### 1.2 本阶段交付的 6 份文件（均为新增，未覆盖任何历史文件）

| # | 文件名 | 提交对象 | 关联 EV |
|---|---|---|---|
| 1 | `OAR_4_OPS_PRODUCTION_DATABASE_NETWORK_EVIDENCE_REQUEST.md` | OPS | EV-EXT-01/02/03 |
| 2 | `OAR_5_OPS_DBO_SECRET_MANAGEMENT_EVIDENCE_REQUEST.md` | OPS + DBO | EV-EXT-04/05 |
| 3 | `OAR_6_SO_DBO_MIGRATION_IDENTITY_OWNERSHIP_DECISION_REQUEST.md` | SO + DBO | EV-EXT-06/07 |
| 4 | `OAR_4_5_6_GATE_1_EVIDENCE_INTAKE_REGISTER.md` | 审核方/全体 | EV-EXT-01~07 总表 |
| 5 | `OAR_4_5_6_OWNER_SUBMISSION_GUIDE.md` | OPS/DBO/SO | 协作规则 |
| 6 | 本报告 | 系统负责人审核 | — |

### 1.3 禁止事项遵守声明（本阶段均未发生）

- 未连接任何 PostgreSQL，未执行任何 SQL / 在线目录查询 / 权限测试 / E2E；
- 未创建 `bage_ro_audit`，未 GRANT/REVOKE/ALTER ROLE；
- 未修改 Alembic、应用代码、Docker Compose、`.env` 或任何生产配置；
- 未创建/轮换 Secret，未读取真实 Secret；
- 未自动批准任何 OAR，未进入 3D.3C / 3D.3D；
- 未执行任何 Git 写操作（add/commit/push/reset/checkout/switch/clean/restore/stash 全部未触发）。

---

## 2. Git 基线和工作区状态

### 2.1 执行前只读检查

| 检查 | 结果 |
|---|---|
| `git branch --show-current` | `master` |
| `git rev-parse HEAD` | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| staged（`git diff --cached --name-only`） | 空 |
| tracked modified | **23 项**（历史遗留，本阶段未触碰） |
| untracked（执行前） | 125 项 |

基线与任务书给定 HEAD 一致，与 3B.9 终检完全相同。

### 2.2 文件变更分类

- 本阶段**仅新增**第 1.2 节列出的 6 份文档；
- 3B.8、3B.9 及其余历史报告、23 项 tracked modified、历史 untracked 全部原样保留，未覆盖、未删除、未移动、未格式化；
- 终检见第 8 节。

---

## 3. 任务 A：OAR-4 OPS 提交通知要点

文件：`OAR_4_OPS_PRODUCTION_DATABASE_NETWORK_EVIDENCE_REQUEST.md`

- 关联 EV-EXT-01/02/03、决策 DEC-OAR4，初始状态 NOT_PROVIDED / EVIDENCE_REQUIRED。
- A1 实例清单（唯一标识/环境/PG 主版本/逻辑库名/主-副本-灾备角色/网络区域/责任团队/来源/核验日期）；
- A2 逐实例网络入口（脱敏 DNS、端口、公网暴露、安全组/防火墙摘要、白名单、SSH 隧道、跳板、VPN、端口转发、其他路径）；
- A3 配置覆盖链（POSTGRES_HOST 注入、DATABASE_URL 覆盖、Secret Manager 动态注入、Helm/Terraform/Ansible、独立灾备配置、手工覆盖流程）；
- A4 完整性 7 问，第 7 项强制可核验证据、不接受"未发现"；
- A5 OPS 签署区（提交人/团队/复核人/日期/版本/完整性声明/OPS 意见/SO 审核意见/最终状态），未填项全 PENDING。
- 保密红线：禁止在普通文档提交真实密码/私钥/连接串 Secret；主机名可脱敏但须可一一对应。

## 4. 任务 B：OAR-5 OPS/DBO 提交通知要点

文件：`OAR_5_OPS_DBO_SECRET_MANAGEMENT_EVIDENCE_REQUEST.md`

- 关联 EV-EXT-04/05、决策 DEC-OAR5。
- B1 存储机制、B2 访问控制（含读取审计与按使用者撤销）、B3 七项密码管理强制确认（独立密码、禁止复用 bage/应用/Migration 密码、禁止入 Git/日志）、B4 轮换与紧急撤销（周期/负责人/泄露流程/连接验证/历史凭据失效/最后验证时间）；
- B5 OPS 与 DBO **分别**提意见、SO 书面批准；
- 明确"不得以 `chmod 600` 代替完整独立凭据管理方案"；无集中机制须如实报现状/风险/建议，不得擅自引入 KMS/Vault，不得虚构系统；
- 仅收脱敏元数据，严禁真实秘密，含秘密提交判 REJECTED。

## 5. 任务 C：OAR-6 SO/DBO 决策通知要点

文件：`OAR_6_SO_DBO_MIGRATION_IDENTITY_OWNERSHIP_DECISION_REQUEST.md`

- 关联 EV-EXT-06/07、决策 DEC-OAR6。
- C1 五类身份（Bootstrap-DBA/Migration/Application/Worker/Audit）七项决策，含"Audit 严格只读、禁止并入高权限角色成员关系"强制约束；
- C2 表/序列/视图/函数/未来对象 Owner 与交接机制；
- C3 DEFAULT PRIVILEGES 执行责任、按谁设置、未来表/序列/视图/函数权限、防 Audit 越权继承；
- C4 扩展分治：**uuid-ossp 官方 trusted（PG16，非超管持库级 CREATE 可装）**，但实例版本/owner 待核验；**vector 不得仅凭 E2E 注释认定 trusted**，须提供 control 文件或 `pg_available_extensions` trusted 证据、版本、owner、安装/升级责任；EV-EXT-07 在线证据须待独立只读核验授权，本阶段不连库；
- C5 SO/DBO 签署区，无真实签署一律 PENDING，Trae 不代签、不决定生产账号设计。

## 6. 任务 D/E：统一总表与提交说明要点

### 6.1 统一证据提交总表（`OAR_4_5_6_GATE_1_EVIDENCE_INTAKE_REGISTER.md`）

- 完整保留 3B.9 的 7 个 EV 编号与责任分工，不新增、不改义；
- 每条含 10 个登记字段（EV ID/负责人/提交日期/版本/原始材料位置/脱敏确认/审核人/审核结果/关联决策/当前状态）；
- 状态仅允许 `NOT_PROVIDED / RECEIVED / UNDER_REVIEW / ACCEPTED / REJECTED`，并明示 **RECEIVED 不得自动转 ACCEPTED**；
- 建立时快照：7 条全部 NOT_PROVIDED，ACCEPTED/REJECTED 均为 0，负责人书面批准 0。

### 6.2 负责人提交说明（`OAR_4_5_6_OWNER_SUBMISSION_GUIDE.md`）

- 用简明中文覆盖任务书 10 项：OPS/DBO/SO 各提交什么、必须脱敏项、严禁提交项、证据保存位置、版本日期标注、异议提出、无法提供证据的处理、正式决策提交方式；
- 全程使用角色名，**未编造任何人员姓名、邮箱、联系方式或部门账号**；
- 重申 FACT/INFERENCE/UNKNOWN/REJECTED 审核判断、"未发现≠确认不存在"、不得用仓库搜索代替外部证据、Trae 不代签。

---

## 7. 证据审核规则与 Gate 1 状态

### 7.1 审核判断（已写入总表与指南）

- FACT：实际证据直接支持，可作决策依据；
- INFERENCE：事实推导但未独立证实，不得单独支撑 APPROVED；
- UNKNOWN：证据不足，保留并注明缺口与责任角色；
- REJECTED：材料不完整/来源不可核实/脱敏不合格/不能支撑所声明事实。

### 7.2 OAR 与 Gate 1 当前快照

| OAR | 依赖 EV | EV 状态 | OAR 状态机 | 书面批准 | Gate 1 影响 |
|---|---|---|---|---|---|
| OAR-4 | EV-EXT-01/02/03 | 全 NOT_PROVIDED | EVIDENCE_REQUIRED | 无 | 阻断 |
| OAR-5 | EV-EXT-04/05 | 全 NOT_PROVIDED | EVIDENCE_REQUIRED | 无 | 阻断 |
| OAR-6 | EV-EXT-06/07 | 全 NOT_PROVIDED | EVIDENCE_REQUIRED | 无 | 阻断 |

```
Gate 1 = BLOCKED
```

状态流转（不得跳级）：`EVIDENCE_REQUIRED → OWNER_REVIEW → APPROVED`；证据不足保持 EVIDENCE_REQUIRED 或 BLOCKED；负责人拒绝转 REJECTED。**本提交包的建立不代表 Gate 1 通过**，也不自动推进任何 OAR 状态。

### 7.3 计数（基于实际文件与登记状态，不估算）

| 指标 | 数量 |
|---|---:|
| 本阶段新增责任人材料/报告 | 6 |
| EV 编号与 3B.9 一致性 | 7/7 完全一致 |
| 外部证据 RECEIVED 及以上 | **0** |
| 外部证据 NOT_PROVIDED | **7** |
| 负责人书面批准 APPROVED | **0** |
| 拒绝 REJECTED | **0** |
| 虚构人员/证据/批准 | **0**（全程角色名，未代签） |

---

## 8. 终检（只读）

执行 `git diff --check`、branch/HEAD、staged、modified 计数、untracked 计数与本阶段文件名核对，确认：

- 基线仍为 `master` / `45b773ba0f0733ca12df2576ddf35191796b83b6`；
- staged 为空；tracked modified 仍为 23；
- untracked 增量恰为本阶段 6 份新文档；
- 无 Git 写操作、无历史文件覆盖。

（终检命令输出见会话记录；本报告结论与之一致。）

---

## 9. 未解决事项及责任角色

| # | 事项 | 责任角色 | 对应通知/EV |
|---|---|---|---|
| 1 | 提交实例清单、网络入口、覆盖链与完整性声明 | OPS | REQ-OAR4 / EV-EXT-01~03 |
| 2 | 提交 Secret 存储/访问控制/审计/轮换/撤销脱敏证据 | OPS + DBO | REQ-OAR5 / EV-EXT-04~05 |
| 3 | 出具身份分离/Owner/DEFAULT PRIVILEGES 正式策略并签署 | SO + DBO | REQ-OAR6 / EV-EXT-06 |
| 4 | 取得独立只读核验授权后提交两扩展在线 trusted/版本/owner 证据 | DBO（SO 批准方案） | REQ-OAR6 / EV-EXT-07 |
| 5 | 全部 EV 审核 ACCEPTED 且负责人书面批准后发起 Gate 1 复核 | SO | 总表 REG-GATE1-INTAKE |

---

## 10. 后续准入条件

1. OPS/DBO/SO 按三份通知与提交指南备齐材料，在总表登记并走完 `RECEIVED → UNDER_REVIEW → ACCEPTED`；
2. 所有材料通过脱敏复核与 FACT/INFERENCE/UNKNOWN 判断，关键 UNKNOWN 清零；
3. DEC-OAR4/5/6 取得对应负责人真实签署，批准范围精确到账号/对象/动作/环境；
4. 三项 OAR 各自经完整状态转换到 APPROVED 后，方可申请 Gate 1 复核；
5. Gate 1 通过后，Gate 2（OAR-1/2/3）、Gate 3（OAR-7）仍须分别满足；进入 3D.3C（只读在线核验）、3D.3D（写入实施）须另行取得独立授权。

---

## 11. 最终验收结论

```
PASS WITH FOLLOW-UP
```

依据任务书第十一节：五份责任人提交材料完整、EV 编号与 3B.9 完全一致（7/7）、每项证据均有负责人/提交要求/审核标准、无虚构人员或证据或批准、安全边界（脱敏红线、禁连库、禁 Secret、禁 Git 写、禁自动批准）完整；外部负责人尚未提交证据，故为 PASS WITH FOLLOW-UP 而非 PASS。生产实施继续 BLOCKED，Gate 1 维持 BLOCKED。

### 停止条件确认

六份文件生成后即停止：未创建 `bage_ro_audit`；未 GRANT/REVOKE/ALTER ROLE；未连库或执行 SQL；未改 Alembic/应用代码/compose/`.env`/生产配置；未创建或轮换 Secret；未跑权限测试/E2E；未自动批准任何 OAR；未进入 3D.3C/3D.3D；未执行任何 Git 写操作。等待系统负责人审核并组织 OPS/DBO/SO 按正式材料提交真实证据与决策。
