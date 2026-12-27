# 生产授权阻断清单与退出标准（Production Blockers & Exit Criteria）

| 项 | 值 |
|---|---|
| 文档编号 | OPS-PROD-BLOCKERS |
| 阶段 | P4 / M35 生产准入收尾（R1 关闭后） |
| 基线 | branch `master` / HEAD（见最终报告） |
| 维护角色 | 项目负责人 + OPS / DBO / SO |
| 更新纪律 | 本表只记录**真实阻断项与状态**，不代填、不越级、不代签；任何状态变更须附真实记录 |

> 铁律：**六个状态不可混为一谈**——代码已完成、工程准备已完成、外部证据已收到、独立授权已批准、生产环境已部署、生产运行已验收。后一个状态绝不隐含前一个已达成，前一个也绝不代表后一个已满足。

---

## 一、六状态定义（强制区分）

| 状态 | 定义 | 判定依据 |
|---|---|---|
| S1 代码已完成 | 业务/安全代码已实现并提交 master，CI 通过 | Git 提交 + CI Job 结果 |
| S2 工程准备已完成 | 生产部署配置、运维文档、preflight 工具、备份/恢复、n8n 部署流程已在仓库内工程化并可重复执行 | 仓库内配置 + 脚本 + dry-run 结果 |
| S3 外部证据已收到 | OAR-4/5/6 所需外部证据（EV-EXT-01~07）已通过真实渠道提交并经审核 | 证据登记表状态 = ACCEPTED |
| S4 独立授权已批准 | 对应 OAR 取得负责人书面批准（DEC-OAR4/5/6 = APPROVED） | 决策记录签署 |
| S5 生产环境已部署 | 真实生产服务器上完成部署并健康检查通过 | 生产环境部署记录 + 健康检查结果 |
| S6 生产运行已验收 | 生产运行达到验收标准（含 n8n 真实运行） | 生产运行验收报告 |

> 当前：S1 = PASS（代码已提交，CI 通过）；S2 = 本轮完成后 PASS_WITH_LIMITATIONS；S3/S4 = BLOCKED；S5/S6 = NOT_VERIFIED。

---

## 二、真实阻断项总表（当前状态，不得篡改）

| 阻断项 | 当前状态 | 阻断影响 | 责任角色 | 解除条件 |
|---|---|---|---|---|
| OAR-4（生产/副本/灾备实例与网络证据） | **PENDING** | Gate 1 阻断 | OPS（DBO 复核、SO 决策） | 提交 EV-EXT-01/02/03 并经审核 ACCEPTED，DEC-OAR4 = APPROVED |
| OAR-5（Secret 管理与独立密码证据） | **PENDING** | Gate 1 阻断 | OPS + DBO（SO 批准） | 提交 EV-EXT-04/05 并经审核 ACCEPTED，DEC-OAR5 = APPROVED |
| OAR-6（身份分离 / Owner / DEFAULT PRIVILEGES 证据） | **PENDING** | Gate 1 阻断 | SO + DBO | 提交 EV-EXT-06/07 并经审核 ACCEPTED，DEC-OAR6 = APPROVED |
| EV-EXT-01~07 | **NOT_PROVIDED**（全部 7 项） | 外部证据未提交 | 见登记表 | 真实提交 + 审核 ACCEPTED |
| PostgreSQL RLS | **BLOCKED** | 生产安全特性未启用 | DBO / SO | 取得 OAR 授权 + 独立批准后按授权流程启用（本轮禁止擅自启用） |
| bage_ro_audit 只读审计角色 | **NOT_CREATED** | 生产数据库角色未建立 | DBO / SO | 取得授权后按 OAR-4/6 证据要求创建（本轮禁止擅自创建） |
| n8n 真实部署与运行 | **NOT_VERIFIED** | 工作流未真实部署运行 | OPS | 生产环境部署后执行真实导入/运行验收（本轮仅工程化部署流程） |
| Compose 真实生产运行 | **NOT_VERIFIED** | 未在真实生产服务器验证 | OPS | 生产环境部署 + 健康检查 + 回滚演练通过 |

> **RLS / bage_ro_audit / n8n / Compose 真实生产运行在本轮一律不得擅自变更或伪造通过**。本轮只完成"工程准备"（S2），不触及 S3-S6。

---

## 三、OAR-4/5/6 证据交付状态（引用登记表，只读）

登记表：`OAR_4_5_6_GATE_1_EVIDENCE_INTAKE_REGISTER.md`（证据状态唯一登记入口）
跟踪表：`OAR_4_5_6_OWNER_DELIVERY_TRACKER.md`（通知分发与回收，不承载审核结论）

| 交付组 | 收件角色 | Notice prepared | Notice delivered | Recipient confirmed | Evidence received | Review status | Decision status |
|---|---|---|---|---|---|---|---|
| A / OAR-4 | OPS 负责人 | YES | NO | NO | NO（PENDING） | PENDING | DEC-OAR4：PENDING |
| B / OAR-5 | OPS + DBO | YES | NO | NO | NO（PENDING） | PENDING | DEC-OAR5：PENDING |
| C / OAR-6 | SO + DBO | YES | NO | NO | NO（PENDING） | PENDING | DEC-OAR6：PENDING |

> `Notice prepared = YES` 仅表示通知/模板文件已在仓库真实生成；**生成 ≠ 发送、发送 ≠ 签收、签收 ≠ 证据提交、证据提交 ≠ 审核通过**。除 prepared 外全部为 NO / PENDING。

---

## 四、Gate 1 阻断的依赖链

```
Gate 1（生产准入）= BLOCKED
  ├─ OAR-4 需要 EV-EXT-01/02/03（OPS 提供，DBO 复核，SO 决策）
  ├─ OAR-5 需要 EV-EXT-04/05（OPS + DBO 提供，SO 批准）
  └─ OAR-6 需要 EV-EXT-06/07（SO + DBO 提供）
        └─ 以上全部 ACCEPTED 且 DEC-OAR4/5/6 = APPROVED
           才能申请 Gate 1 复核；否则保持 EVIDENCE_REQUIRED / BLOCKED
```

- 本轮**未取得**任何外部证据、未取得任何负责人书面批准，Gate 1 保持 BLOCKED。
- 本轮不得将任何"已准备材料"改为"已发送/已确认/已批准"。

---

## 五、退出标准（Exit Criteria）——满足才可申请关闭本轮

| 退出标准 | 状态 |
|---|---|
| 生产配置与运维文档一致 | 本轮完成后 PASS |
| 全系统数据资产备份范围明确 | 本轮完成后 PASS |
| 缺失备份能力已完成合理补强或明确外部依赖 | 本轮完成后 PASS_WITH_LIMITATIONS |
| n8n 部署与运行验收流程已工程化 | 本轮完成后 PASS_WITH_LIMITATIONS（真实运行 NOT_VERIFIED） |
| 生产 preflight 工具已实现并测试 | 本轮完成后 PASS |
| 部署/健康检查/回滚说明完整 | 本轮完成后 PASS |
| 外部授权阻断项状态未被篡改 | 本轮完成后 PASS |
| 新增测试通过、修改已推送远端、CI 三 Job success | 本轮完成后 PASS |
| **生产准入（Gate 1）通过** | **BLOCKED（不得由本轮宣布）** |

> 工程准备完成（S2）**不等于**生产准入通过。生产准入通过需 S3+S4 达成（外部证据 + 独立授权），属后续独立流程。

---

## 六、下一步真实生产部署执行清单（供负责人决策，非本轮执行）

1. **OAR 授权流程**：OPS/DBO/SO 按提交模板准备并提交 EV-EXT-01~07 真实外部证据，经审核 ACCEPTED，取得 DEC-OAR4/5/6 负责人书面批准。
2. **数据库安全**：授权后创建 `bage_ro_audit` 角色、配置 DEFAULT PRIVILEGES、启用 RLS（按 OAR-6 证据要求，本轮禁止）。
3. **生产环境部署**：在真实生产服务器执行 Compose 启动、健康检查、数据库迁移（Alembic upgrade head）。
4. **n8n 真实部署**：初始化 n8n、配置凭证、导入工作流（`scripts/m35_n8n_import.sh`）、绑定参数、验证 Webhook 签名、手动/定时执行、检查日志。
5. **全系统恢复演练**：在隔离环境执行 PostgreSQL / app_storage / n8n / Redis / 密钥恢复演练，记录 RPO/RTO 与完整性核验。
6. **生产运行验收**：核心 API 冒烟、前端访问、Worker Redis 连接、健康检查 `/health` `/ready`、回滚演练。

> 本清单为**决策参考**，任何一项都需按授权流程执行；本轮不执行其中任何生产变更。
