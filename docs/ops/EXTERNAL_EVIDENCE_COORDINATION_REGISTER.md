# 外部生产准入证据交付协调台账（External Evidence Coordination Register）

| 项 | 值 |
|---|---|
| 文档编号 | OPS-PROD-READINESS-COORDINATION-001 |
| 阶段 | P4 / M35 外部真实证据交付协调 |
| 依据文档 | `PRODUCTION_READINESS_EVIDENCE_PLAN.md`、`PRODUCTION_READINESS_EVIDENCE_MATRIX.md`、`P4_M35_PRODUCTION_READINESS_EVIDENCE_001_REPORT.md` |
| 性质 | **外部证据交付协调准备**，非生产部署授权，非生产准入取得 |
| 总门禁状态 | **BLOCKED_AUTHORIZATION**（未因本台账建立而改变） |

> **铁律**：本台账只记录**真实状态与协调动作**。不代填、不代签、不伪造。任何状态变更须附真实、可追溯、经验证的证据。
> `Named Owner` 在责任人真实确认接受任务前一律为 `UNASSIGNED`；不得编造姓名、不得假定责任人已接受任务。
>
> **角色分离铁律（R1）**：`Evidence Provider`（证据提供方）、`Independent Reviewer`（独立复核方）、`Approver`（正式批准方）
> 必须是**相互分离**的角色，且满足**两层独立性检查**：
> 1. **岗位层**：复核岗位不得与证据提供/提交岗位重叠；
> 2. **人员层**：实际复核人不得同时是该证据的提供人或提交人。
> 任一层无法确认，**不得**标记为独立复核通过（记为 `INDEPENDENCE_NOT_VERIFIED` / `REVIEWER_NOT_ASSIGNED` / `INDEPENDENCE_CONFLICT`）。
> 不得凭岗位名称不同就认定独立——岗位不同但人员兼任同一人时，仍视为不独立。

---

## 一、状态语义（与 MATRIX 一致，本台账扩展交付阶段状态）

| 状态 | 含义 |
|---|---|
| **NOT_PROVIDED** | 尚未收到材料（无任何提交） |
| **PENDING** | 已提出交付请求，等待处理 |
| **RECEIVED** | 已收到材料，尚未验证 |
| **UNDER_REVIEW** | 正在独立复核（复核人资格已确认） |
| **ACCEPTED** | 真实材料通过正式验收（仅此状态可参与 PASS 判定） |
| **BLOCKED** | 存在明确阻断条件（如未授权、签名无效、时间无效、scope 错误） |
| **NOT_VERIFIED** | 尚无足够证据证明真实环境状态（n8n/Compose/生产环境） |
| **REVIEWER_NOT_ASSIGNED** | 独立复核人尚未正式指定（不得进入 ACCEPTED / PASS） |
| **INDEPENDENCE_NOT_VERIFIED** | 岗位或人员独立性尚未验证（不得进入 ACCEPTED / PASS） |
| **INDEPENDENCE_CONFLICT** | 已确认存在提供方与复核方重叠（岗位层或人员层） |
| **INDEPENDENT_ACCEPTOR_NOT_ASSIGNED** | 独立接受/批准角色尚未指定，或当前接受方与证据提供方重叠（R2；不得进入 ACCEPTED / PASS） |
| **PASS** | 真实、可追溯、经验证的证据已就绪（仅证据充分时） |

> **独立性状态规则（R1）**：出现 `REVIEWER_NOT_ASSIGNED` / `INDEPENDENCE_NOT_VERIFIED` / `INDEPENDENCE_CONFLICT` 时：
> ①不允许进入 `ACCEPTED`；②不允许参与 `PASS` 判定；③不得以 CI 通过替代独立复核；④必须保留阻断原因和下一步动作。
>
> **独立接受角色规则（R2）**：出现 `INDEPENDENT_ACCEPTOR_NOT_ASSIGNED` 时：
> ①**阻止 `ACCEPTED`**；②**阻止 `PASS`**；③必须保留阻断原因和下一步动作；④**不得因 CI 通过而解除**；
> ⑤须由项目治理层正式指定独立接受角色后方可继续；不得以改文档方式扩大或转移现有审批权限。
> 台账建立**不改变**生产准入状态；当前 `overall = BLOCKED_AUTHORIZATION`。

---

## 二、外部交付协调台账（B-01 ~ B-10）

### B-01 外部可信 Ed25519 公钥

| 字段 | 内容 |
|---|---|
| Item ID | B-01 |
| Deliverable | 生产验证用 Ed25519 公钥（PEM）+ 交付记录（来源渠道、指纹、获取时间、用途、完整性校验） |
| Responsible Role | 外部可信密钥管理方 |
| Reviewer Role | INDEPENDENT_REVIEWER_NOT_ASSIGNED（R1：原"项目负责人"同时担任复核与批准，违反三角色分离；须另行指定独立复核方） |
| Approver Role | 项目负责人 |
| Named Owner | UNASSIGNED |
| Required Evidence | Ed25519 公钥 PEM；公钥指纹（SHA-256）；来源渠道说明；获取时间；用途声明（OAR/EV 证据验证）；一份可被该公钥验证的自检签名 |
| Acceptance Criteria | 公钥来自外部可信渠道；指纹可复核；自检签名验证通过；**不使用仓库测试公钥**；记录来源/时间/验证方式；**独立复核人已指定且独立性已确认** |
| Dependency | 无（其他项前置） |
| Current Status | NOT_PROVIDED |
| Blocking Reason | 无受信任公钥 → preflight 对 OAR/EV fail-closed BLOCKED；**独立复核人尚未指定（INDEPENDENT_REVIEWER_NOT_ASSIGNED，R1）** |
| Next Action | 由负责人指定外部可信密钥管理方 → 发出《外部可信公钥申请》模板 → 收到 PEM+交付记录 → **指定独立复核方并完成资格确认** → 独立复核 → 负责人确认 → 配置 preflight 信任公钥 |
| Evidence Location | `docs/ops/evidence/TRUSTED_PUBKEY.md`（交付记录）+ preflight 信任公钥配置（仓库外） |

### B-02 OAR-4 正式审批（生产/副本/灾备实例与网络证据）

| 字段 | 内容 |
|---|---|
| Item ID | B-02 |
| Deliverable | `OAR-4.json` + `OAR-4.json.sig`（Ed25519 签名，经 B-01 公钥验证） |
| Responsible Role | 提交人：OPS；独立复核：DBO（岗位层不重叠）；批准：SO |
| Reviewer Role | DBO（岗位层不重叠；**人员层独立性待确认：实际复核人不得是提交人 OPS 同一人**，确认前记为 `INDEPENDENCE_NOT_VERIFIED`） |
| Approver Role | SO（决策批准） |
| Named Owner | UNASSIGNED |
| Required Evidence | `type=OAR_APPROVAL`、`oar_id=OAR-4`、`decision=APPROVED`、`approver`（非空）、`evidence_ref`（指向 EV-EXT-01/02/03 已 ACCEPTED 记录）、`approved_at`（严格 ISO 8601，带时区，过去，未过期）、`scope=production-deployment`；外部私钥签名 `.sig` |
| Acceptance Criteria | preflight 验签通过 + 字段完整（decision/approver/evidence_ref/scope/时间/未过期）；EV-EXT-01/02/03 均已 ACCEPTED；**人员层独立性已确认** |
| Dependency | B-01（公钥）、B-05 的 EV-EXT-01/02/03 |
| Current Status | BLOCKED |
| Blocking Reason | 无 EV-EXT-01/02/03 提交、无 DEC-OAR4 批准、无签名记录；**人员层独立性待确认（INDEPENDENCE_NOT_VERIFIED，R1）** |
| Next Action | OPS 提交 EV-EXT-01/02/03 → **确认复核人 DBO 非提交人 OPS 同一人（人员层资格确认）** → DBO 复核 → SO 审核 ACCEPTED → SO 批准 DEC-OAR4 → 外部私钥签名 `OAR-4.json` → 交付 `.json` + `.sig` |
| Evidence Location | `docs/ops/evidence/OAR-4.json` + `OAR-4.json.sig` |

### B-03 OAR-5 正式审批（Secret 管理与独立密码证据）

| 字段 | 内容 |
|---|---|
| Item ID | B-03 |
| Deliverable | `OAR-5.json` + `OAR-5.json.sig` |
| Responsible Role | 提交人：OPS + DBO；独立复核：INDEPENDENT_REVIEWER_NOT_ASSIGNED；批准：SO |
| Reviewer Role | INDEPENDENT_REVIEWER_NOT_ASSIGNED（R1：原 DBO 与提交人 DBO 岗位重叠，不得作独立复核方；须另行指定独立复核人） |
| Approver Role | SO |
| Named Owner | UNASSIGNED |
| Required Evidence | `type=OAR_APPROVAL`、`oar_id=OAR-5`、`decision=APPROVED`、`approver`（非空）、`evidence_ref`（指向 EV-EXT-04/05 已 ACCEPTED 记录）、`approved_at`（严格 ISO 8601，带时区，过去，未过期）、`scope=production-deployment`；外部私钥签名 `.sig` |
| Acceptance Criteria | preflight 验签通过 + 字段完整；EV-EXT-04/05 均已 ACCEPTED |
| Dependency | B-01（公钥）、B-05 的 EV-EXT-04/05 |
| Current Status | BLOCKED |
| Blocking Reason | 无 EV-EXT-04/05 提交、无 DEC-OAR5 批准、无签名记录；**独立复核人尚未指定（INDEPENDENT_REVIEWER_NOT_ASSIGNED，R1）** |
| Next Action | OPS + DBO 提交 EV-EXT-04/05 → **指定独立复核人（不得为提交人 OPS/DBO）并完成资格确认** → 独立复核 → SO 审核 ACCEPTED → SO 批准 DEC-OAR5 → 外部私钥签名 → 交付 |
| Evidence Location | `docs/ops/evidence/OAR-5.json` + `OAR-5.json.sig` |

### B-04 OAR-6 正式审批（身份分离 / Owner / DEFAULT PRIVILEGES 证据）

| 字段 | 内容 |
|---|---|
| Item ID | B-04 |
| Deliverable | `OAR-6.json` + `OAR-6.json.sig` |
| Responsible Role | 提交人：SO + DBO；独立复核：INDEPENDENT_REVIEWER_NOT_ASSIGNED；批准：项目负责人 |
| Reviewer Role | INDEPENDENT_REVIEWER_NOT_ASSIGNED（R1：原 DBO 与提交人 DBO 岗位重叠，不得作独立复核方；须另行指定独立复核人） |
| Approver Role | 项目负责人 |
| Named Owner | UNASSIGNED |
| Required Evidence | `type=OAR_APPROVAL`、`oar_id=OAR-6`、`decision=APPROVED`、`approver`（非空）、`evidence_ref`（指向 EV-EXT-06/07 已 ACCEPTED 记录）、`approved_at`（严格 ISO 8601，带时区，过去，未过期）、`scope=production-deployment`；外部私钥签名 `.sig` |
| Acceptance Criteria | preflight 验签通过 + 字段完整；EV-EXT-06/07 均已 ACCEPTED |
| Dependency | B-01（公钥）、B-05 的 EV-EXT-06/07 |
| Current Status | BLOCKED |
| Blocking Reason | 无 EV-EXT-06/07 提交、无 DEC-OAR6 批准、无签名记录；**独立复核人尚未指定（INDEPENDENT_REVIEWER_NOT_ASSIGNED，R1）** |
| Next Action | SO + DBO 提交 EV-EXT-06/07 → **指定独立复核人（不得为提交人 SO/DBO）并完成资格确认** → 独立复核 → SO 审核 ACCEPTED → 负责人批准 DEC-OAR6 → 外部私钥签名 → 交付 |
| Evidence Location | `docs/ops/evidence/OAR-6.json` + `OAR-6.json.sig` |

### B-05 EV-EXT-01 ~ EV-EXT-07 外部证据及接受记录

> 按 EV-EXT-01 ~ EV-EXT-07 **分项跟踪**，每项独立状态；缺少原始材料时必须保持 `NOT_PROVIDED`。

| 字段 | 内容 |
|---|---|
| Item ID | B-05（子项 EV-EXT-01 ~ EV-EXT-07） |
| Deliverable | 每项：原始外部证据材料 + `EV-EXT-{01..07}.json` + `.sig`（Ed25519，经 B-01 公钥验证） |
| Responsible Role | 提供方：OPS / SO / DBO（按证据域）；审核接受：SO（仅限 EV-EXT-01~05）；**EV-EXT-06/07 提供方含 SO，SO 不得同时作独立接受人 → `INDEPENDENT_ACCEPTOR_NOT_ASSIGNED`**（R2） |
| Reviewer Role | 逐项指定（见分项跟踪表）：EV-EXT-01/02/03 = DBO（岗位层不重叠，人员层待确认）；**EV-EXT-04/05/06/07 = INDEPENDENT_REVIEWER_NOT_ASSIGNED**（R1：原复核 DBO 与提供方 DBO 重叠，不得作独立复核方） |
| Approver Role | 项目负责人（确认） |
| Named Owner | UNASSIGNED |
| Required Evidence | 原始外部证据材料（生产/副本/灾备实例、网络、Secret 管理、独立密码、身份分离、Owner、DEFAULT PRIVILEGES 等真实截图/日志/配置快照）；`EV-EXT-XX.json`：`type=EVIDENCE_ACCEPTANCE`、`ev_id`、`decision=ACCEPTED`、`reviewer`（非空）、`evidence_ref`（指向真实外部证据源）、`accepted_at`（严格 ISO 8601，带时区，过去，未过期）、`scope=production-deployment`；外部私钥签名 `.sig` |
| Acceptance Criteria | 原始材料真实可核验；preflight 验签通过 + 字段完整；`evidence_ref` 指向真实证据；缺原始材料保持 NOT_PROVIDED；**独立复核人已指定且独立性已确认** |
| Dependency | B-01（公钥） |
| Current Status | NOT_PROVIDED（全部 7 项） |
| Blocking Reason | 未提交任何外部证据、未审核接受；**EV-EXT-04/05/06/07 独立复核人尚未指定（INDEPENDENT_REVIEWER_NOT_ASSIGNED，R1）；EV-EXT-01/02/03 人员层独立性待确认（INDEPENDENCE_NOT_VERIFIED，R1）；EV-EXT-06/07 独立接受角色尚未指定（INDEPENDENT_ACCEPTOR_NOT_ASSIGNED，R2）** |
| Next Action | OPS/SO/DBO 收集真实外部证据 → **逐项指定独立复核人（不得与该项提供方岗位重叠、不得是同一人）并完成资格确认** → 独立复核 → **EV-EXT-06/07 须先由项目治理层正式指定独立接受角色（不得为提供方 SO）** → 正式接受 → 外部私钥签名 → 交付 `.json` + `.sig` |
| Evidence Location | `docs/ops/evidence/EV-EXT-{01..07}.json` + `.sig` + 原始材料引用 |

**分项跟踪表（初始状态）**

| 子项 | 证据域（依据 PLAN §五） | 提供方 | 独立复核 | 接受 | 当前状态 |
|---|---|---|---|---|---|
| EV-EXT-01 | 生产/副本/灾备实例与网络（一） | OPS | DBO（岗位不重叠；人员层待确认） | SO | NOT_PROVIDED |
| EV-EXT-02 | 生产/副本/灾备实例与网络（二） | OPS | DBO（岗位不重叠；人员层待确认） | SO | NOT_PROVIDED |
| EV-EXT-03 | 生产/副本/灾备实例与网络（三） | OPS | DBO（岗位不重叠；人员层待确认） | SO | NOT_PROVIDED |
| EV-EXT-04 | Secret 管理 | OPS + DBO | **INDEPENDENT_REVIEWER_NOT_ASSIGNED**（R1：原 DBO 与提供方 DBO 重叠） | SO | NOT_PROVIDED |
| EV-EXT-05 | 独立密码 | OPS + DBO | **INDEPENDENT_REVIEWER_NOT_ASSIGNED**（R1：原 DBO 与提供方 DBO 重叠） | SO | NOT_PROVIDED |
| EV-EXT-06 | 身份分离 | SO + DBO | **INDEPENDENT_REVIEWER_NOT_ASSIGNED**（R1：原 DBO 与提供方 DBO 重叠） | **INDEPENDENT_ACCEPTOR_NOT_ASSIGNED**（R2：原接受方 SO 与提供方 SO 重叠） | NOT_PROVIDED |
| EV-EXT-07 | Owner / DEFAULT PRIVILEGES | SO + DBO | **INDEPENDENT_REVIEWER_NOT_ASSIGNED**（R1：原 DBO 与提供方 DBO 重叠） | **INDEPENDENT_ACCEPTOR_NOT_ASSIGNED**（R2：原接受方 SO 与提供方 SO 重叠） | NOT_PROVIDED |

> **R1/R2 角色独立性说明**：
> - 岗位层重叠项（EV-EXT-04/05/06/07 的复核 DBO 与提供方 DBO 重叠）已改为 `INDEPENDENT_REVIEWER_NOT_ASSIGNED`，**不得**再以 DBO 作为这些项的独立复核方。
> - EV-EXT-01/02/03 岗位层不重叠（OPS 提供 / DBO 复核），但**人员层独立性待确认**（实际复核人不得是提供人 OPS 同一人）；确认前记为 `INDEPENDENCE_NOT_VERIFIED`。
> - **R2：EV-EXT-06/07 提供方含 SO，原接受方 SO 与提供方重叠 → 接受角色改为 `INDEPENDENT_ACCEPTOR_NOT_ASSIGNED`**；须由项目治理层正式指定独立接受角色后方可继续，不得以改文档扩大或转移权限。
> - 上述任一状态出现时，不得进入 `ACCEPTED`、不得参与 `PASS` 判定、不得以 CI 通过替代独立复核。

### B-06 PostgreSQL RLS 启用授权及验证前置条件

| 字段 | 内容 |
|---|---|
| Item ID | B-06 |
| Deliverable | RLS 启用授权记录 + 启用前验证清单（**本轮不执行启用**） |
| Responsible Role | 实施：DBO；批准：SO |
| Reviewer Role | SO（岗位层不重叠；**人员层独立性待确认**：实际复核人不得是实施人 DBO 同一人，确认前记为 `INDEPENDENCE_NOT_VERIFIED`） |
| Approver Role | 项目负责人（独立批准 RLS 启用） |
| Named Owner | UNASSIGNED |
| Required Evidence | OAR-4/6 证据 ACCEPTED + DEC-OAR4/6 APPROVED；负责人独立批准；RLS 策略覆盖范围（tenant_id/brand_id 隔离）；应用角色与 `bage_ro_audit` 权限隔离；启用前备份、回滚与验证方案 |
| Acceptance Criteria | 授权齐全；备份成功；策略覆盖所有业务表；tenant_id/brand_id 隔离验证通过；回滚方案可恢复 |
| Dependency | B-01、B-02、B-04、B-05（OAR-4/6 与 EV） |
| Current Status | BLOCKED |
| Blocking Reason | 未授权；未取得 OAR 证据；未创建 bage_ro_audit |
| Next Action | 先完成 B-01/B-02/B-04/B-05 → 负责人单独授权 RLS 启用 → DBO 实施（**本轮仅记录准备，不执行变更**） |
| Evidence Location | 授权记录 + 验证清单归档（`docs/ops/evidence/` 或授权台账） |

### B-07 bage_ro_audit 创建授权及验证前置条件

| 字段 | 内容 |
|---|---|
| Item ID | B-07 |
| Deliverable | 审计只读角色创建授权记录 + 权限边界清单（**本轮不执行创建**） |
| Responsible Role | 实施：DBO；批准：SO |
| Reviewer Role | SO（岗位层不重叠；**人员层独立性待确认**：实际复核人不得是实施人 DBO 同一人，确认前记为 `INDEPENDENCE_NOT_VERIFIED`） |
| Approver Role | 项目负责人（独立批准创建） |
| Named Owner | UNASSIGNED |
| Required Evidence | OAR-6 证据 ACCEPTED + DEC-OAR6 APPROVED；负责人独立批准；最小权限边界（CONNECT/USAGE/审计表 SELECT；无 DML/DDL/BYPASSRLS；不持 Owner；与应用角色隔离） |
| Acceptance Criteria | 授权齐全；`\du`/`\dp` 权限确认；DML/DDL 被拒；只读审计查询成功 |
| Dependency | B-01、B-04、B-05（OAR-6 与 EV-EXT-06/07） |
| Current Status | BLOCKED |
| Blocking Reason | 未授权；未取得 OAR-6 证据 |
| Next Action | 先完成 B-01/B-04/B-05 → 负责人单独授权 → DBO 创建（**本轮仅记录准备，不执行变更**） |
| Evidence Location | 授权记录 + 权限边界清单归档 |

### B-08 n8n 真实部署和端到端验收

| 字段 | 内容 |
|---|---|
| Item ID | B-08 |
| Deliverable | n8n 真实部署与端到端验收证据（区分：配置存在 / 服务运行 / 端到端验收通过） |
| Responsible Role | 部署：OPS；验收：SO |
| Reviewer Role | SO（岗位层不重叠；**人员层独立性待确认**：实际验收人不得是部署人 OPS 同一人，确认前记为 `INDEPENDENCE_NOT_VERIFIED`） |
| Approver Role | 项目负责人（批准生产部署） |
| Named Owner | UNASSIGNED |
| Required Evidence | 真实实例运行；Encryption Key 持久化；Webhook Secret 验证；工作流导入；真实触发与执行；失败重试与幂等；回调安全；日志与执行记录；备份与恢复 |
| Acceptance Criteria | **端到端验收通过**（真实触发 + 执行结果核验），非仅静态配置；三档分别留痕 |
| Dependency | B-01~B-07 相关授权 + 负责人批准生产部署 |
| Current Status | NOT_VERIFIED |
| Blocking Reason | 真实生产环境未部署；n8n 未真实运行；**人员层独立性待确认（INDEPENDENCE_NOT_VERIFIED，R1）** |
| Next Action | 负责人授权生产部署 → OPS 部署 → **确认验收人 SO 非部署人 OPS 同一人（人员层资格确认）** → SO 端到端验收（**本轮仅记录验收清单，不部署**） |
| Evidence Location | `docs/ops/evidence/` 下 n8n 验收记录 + 外部日志/执行记录引用 |

### B-09 docker-compose.prod.yml 真实生产运行验收

| 字段 | 内容 |
|---|---|
| Item ID | B-09 |
| Deliverable | Compose 真实生产运行验收证据（配置存在 / 服务运行 / 端到端验收） |
| Responsible Role | 部署：OPS；验收：SO |
| Reviewer Role | SO（岗位层不重叠；**人员层独立性待确认**：实际验收人不得是部署人 OPS 同一人，确认前记为 `INDEPENDENCE_NOT_VERIFIED`） |
| Approver Role | 项目负责人（批准生产部署） |
| Named Owner | UNASSIGNED |
| Required Evidence | Compose up 成功；各服务健康检查；Alembic 单 head `0044`；回滚演练 |
| Acceptance Criteria | Compose up 成功且无重启循环；健康检查通过；迁移单 head；回滚演练成功 |
| Dependency | 负责人批准生产部署 |
| Current Status | NOT_VERIFIED |
| Blocking Reason | 真实生产环境未部署验证；**人员层独立性待确认（INDEPENDENCE_NOT_VERIFIED，R1）** |
| Next Action | 负责人授权 → OPS 部署 → **确认验收人 SO 非部署人 OPS 同一人（人员层资格确认）** → SO 验收（**本轮仅记录验收清单，不部署**） |
| Evidence Location | `docs/ops/evidence/` 下 Compose 验收记录 + 外部运行日志引用 |

### B-10 生产环境、Secrets、域名、TLS、DB、Redis 验收

| 字段 | 内容 |
|---|---|
| Item ID | B-10 |
| Deliverable | 生产环境验收证据（Secrets/域名/TLS/PostgreSQL/Redis） |
| Responsible Role | 部署：OPS；验收：SO |
| Reviewer Role | SO（岗位层不重叠；**人员层独立性待确认**：实际验收人不得是部署人 OPS 同一人，确认前记为 `INDEPENDENCE_NOT_VERIFIED`） |
| Approver Role | 项目负责人（批准生产部署） |
| Named Owner | UNASSIGNED |
| Required Evidence | 7 必填 Secrets（BACKUP_ENCRYPTION_KEY、N8N_ENCRYPTION_KEY、N8N_WEBHOOK_SECRET、POSTGRES_PASSWORD、REDIS_PASSWORD、REDIS_URL、SYSTEM_IDENTITY_PRIVATE_KEY）；域名解析；TLS 证书；PostgreSQL 连接；Redis 连接 |
| Acceptance Criteria | compose config 7 必填齐全；域名解析正确；TLS 有效；DB/Redis 连通 |
| Dependency | 负责人批准生产部署 |
| Current Status | NOT_VERIFIED |
| Blocking Reason | 真实生产环境未部署验证；**人员层独立性待确认（INDEPENDENCE_NOT_VERIFIED，R1）** |
| Next Action | 负责人授权 → OPS 部署 → **确认验收人 SO 非部署人 OPS 同一人（人员层资格确认）** → SO 验收（**本轮仅记录验收清单，不部署**） |
| Evidence Location | `docs/ops/evidence/` 下生产环境验收记录 + 外部证据引用 |

---

## 三、交付验收流程（WP-04）

```
请求交付 → 外部责任人提供材料 → 独立复核人资格确认 → 来源验证 → 独立复核 → 正式批准/接受 → 证据归档 → 门禁重新评估
```

> **R1/R2 顺序修正**：**独立复核人资格确认必须先于来源验证与正式复核**；
> 资格未确认，不得进入正式来源验证和独立复核；独立性未验证，不得进入 `ACCEPTED`；
> 独立接受角色未指定，不得进入 `ACCEPTED`。**不得将资格确认与正式复核合并为同一步骤。**

| 步骤 | 责任岗位 | 记录的状态 | 说明 |
|---|---|---|---|
| 1. 请求交付 | 项目负责人 / 协调人 | PENDING | 发出交付请求模板，记录请求时间 |
| 2. 外部责任人提供材料 | 对应 Responsible Role（Evidence Provider） | RECEIVED | 提交真实材料（原始来源） |
| 3. **独立复核人资格确认** | 协调人 + 项目负责人 | 若未确认 → `REVIEWER_NOT_ASSIGNED` / `INDEPENDENCE_NOT_VERIFIED`；若重叠 → `INDEPENDENCE_CONFLICT` | **两层检查**：①岗位层（复核岗不得与提供岗重叠）；②人员层（复核人不得是提供人/提交人同一人）。**必须先于来源验证与正式复核** |
| 4. 来源验证 | 独立复核岗位（资格已确认） | UNDER_REVIEW | 核验材料真实性与可追溯性 |
| 5. 独立复核 | Reviewer Role（资格已确认） | UNDER_REVIEW | 独立复核；禁止同一角色/同一人伪装独立复核 |
| 6. 正式批准/接受 | Approver Role（若与提供方重叠 → `INDEPENDENT_ACCEPTOR_NOT_ASSIGNED`） | ACCEPTED | 正式接受并记录接受人/时间 |
| 7. 证据归档 | 协调人 | ACCEPTED | 归档至 `Evidence Location` |
| 8. 门禁重新评估 | 项目负责人 | 重新运行 preflight | 仅此步可改变门禁状态；须真实证据支撑 |

**规则**：
- 不得自动批准；不得由同一角色伪装独立复核；**不得凭岗位名称不同就认定独立（人员兼任同一人仍不独立）**。
- 独立复核人资格确认**先于**来源验证与正式复核；资格未确认不得进入正式来源验证和 `UNDER_REVIEW`（正式复核）。
- 出现 `REVIEWER_NOT_ASSIGNED` / `INDEPENDENCE_NOT_VERIFIED` / `INDEPENDENCE_CONFLICT` / `INDEPENDENT_ACCEPTOR_NOT_ASSIGNED` 时：不得进入 `ACCEPTED`、不得参与 `PASS` 判定、不得以 CI 通过替代独立复核、必须保留阻断原因和下一步动作。
- **不得将资格确认和正式复核合并为同一步骤**。
- 每一步必须记录真实状态与责任岗位（`Named Owner` 未确认前为 `UNASSIGNED`）。
- 任一项通过**不自动放行**其他独立门禁。

---

## 四、交付请求模板（WP-05，可直接使用）

> 占位符：`<...>` 必须由真实信息替换；**不得编造姓名、日期、签名、证据或交付结果**。

### 模板 1：外部可信公钥申请（B-01）

```
主题：【外部可信公钥申请】Brand AI Growth Engine 生产准入证据验证（B-01）

致：<外部可信密钥管理方>
项目：Brand AI Growth Engine
用途：生产准入 OAR/EV 证据验证的公钥（Ed25519）
请求内容：
  1. 提供生产验证用 Ed25519 公钥（PEM 格式）。
  2. 提供公钥指纹（SHA-256）。
  3. 提供来源渠道说明与获取时间。
  4. 提供一份可被该公钥验证的自检签名（用于验证公钥可用）。
要求：
  - 公钥必须来自外部可信渠道，不得使用仓库内测试公钥。
  - 交付记录须包含来源、指纹、获取时间、用途、完整性校验。
交付期限：<由负责人填写>
联系人：<负责人填写>
```

### 模板 2：OAR 正式审批请求（B-02 / B-03 / B-04）

```
主题：【OAR 正式审批请求】<OAR-4 | OAR-5 | OAR-6> 生产准入

致：<提交人 / 独立复核人 / 批准人>
项目：Brand AI Growth Engine
OAR 编号：<OAR-4 | OAR-5 | OAR-6>
关联证据：<EV-EXT-XX（须已 ACCEPTED）>
请求内容：
  1. 提交人：<岗位/姓名> 提供审批所需真实材料。
  2. 独立复核人：<岗位/姓名> 完成独立复核（不得与提交人同一角色）。
  3. 批准人：<岗位/姓名> 出具 APPROVED 决策。
  4. 审批记录字段：type=OAR_APPROVAL、oar_id、decision=APPROVED、approver、evidence_ref、
     approved_at（严格 ISO 8601，带时区，过去，未过期）、scope=production-deployment。
  5. 由外部私钥对记录 JSON 签名，交付 <OAR-XX>.json + <OAR-XX>.json.sig。
要求：
  - 不得以环境变量或口头确认替代正式签名记录。
  - 记录必须经 B-01 外部公钥验证通过。
交付期限：<由负责人填写>
```

### 模板 3：EV 外部证据请求（B-05，EV-EXT-01 ~ 07）

```
主题：【EV 外部证据请求】<EV-EXT-01 | ... | EV-EXT-07> 生产准入

致：<证据提供方 / 复核人 / 接受人>
项目：Brand AI Growth Engine
EV 编号：<EV-EXT-01 ~ EV-EXT-07>
证据域：<生产/副本/灾备实例与网络 | Secret 管理 | 独立密码 | 身份分离 | Owner/DEFAULT PRIVILEGES>
请求内容：
  1. 提供方：<岗位/姓名> 提供真实原始外部证据材料（截图/日志/配置快照）。
  2. 复核人：<岗位/姓名> 独立复核（不得与提供方同一角色）。
  3. 接受人：<岗位/姓名> 出具 ACCEPTED 决策。
  4. 接受记录字段：type=EVIDENCE_ACCEPTANCE、ev_id、decision=ACCEPTED、reviewer、
     evidence_ref（指向真实外部证据源）、accepted_at（严格 ISO 8601，带时区，过去，未过期）、
     scope=production-deployment。
  5. 由外部私钥签名，交付 <EV-EXT-XX>.json + <EV-EXT-XX>.json.sig。
要求：
  - 缺少原始材料时必须保持 NOT_PROVIDED，不得以文本说明替代。
  - 记录必须经 B-01 外部公钥验证通过。
交付期限：<由负责人填写>
```

### 模板 4：生产环境验收协调（B-06 / B-07 / B-08 / B-09 / B-10）

```
主题：【生产环境验收协调】<B-06 RLS | B-07 bage_ro_audit | B-08 n8n | B-09 Compose | B-10 环境/Secrets/域名/TLS/DB/Redis>

致：<负责人 / 部署方 / 验收方>
项目：Brand AI Growth Engine
协调项：<B-06 | B-07 | B-08 | B-09 | B-10>
请求内容：
  1. 负责人授权：<单独授权（本轮不执行）>
  2. 部署方：<岗位/姓名> 执行真实部署/变更（需授权后）。
  3. 验收方：<岗位/姓名> 端到端验收并留痕（区分 配置存在 / 服务运行 / 端到端验收通过）。
  4. 需提供的验收材料：<见 PLAN §二之三 对应清单>。
要求：
  - 不得把静态配置检查写成生产运行通过。
  - 真实环境未提供时保持 NOT_VERIFIED。
  - 不得自动批准，不得由同一角色伪装独立复核。
交付期限：<由负责人填写>
```

---

## 五、与现有 PLAN / MATRIX 的一致性

| 检查项 | 结论 |
|---|---|
| 台账 B-01 ~ B-10 与 PLAN 阻断项编号一致 | 一致 |
| 当前状态与 MATRIX 一致（OAR/EV/RLS/audit = BLOCKED；n8n/Compose/环境 = NOT_VERIFIED；公钥 = NOT_PROVIDED） | 一致 |
| 总门禁 `BLOCKED_AUTHORIZATION` 未变 | 一致 |
| 门禁相互独立（OAR、EV、RLS、bage_ro_audit、n8n、Compose） | 一致 |
| 不因 OAR/EV 通过自动放行其他技术门禁 | 一致 |
| 无虚构人员（Named Owner = UNASSIGNED） | 符合 |
| 无伪造签名/OAR/EV | 符合 |
| 未执行生产变更（RLS/audit/部署） | 符合 |
| **R1：角色分离（Provider / Independent Reviewer / Approver）** | 已检查（见 §二 各 B 项） |
| **R1：岗位层独立性（复核岗不与提供岗重叠）** | 重叠项已改为 `INDEPENDENT_REVIEWER_NOT_ASSIGNED` |
| **R1：人员层独立性（复核人 ≠ 提供人/提交人）** | 无法确认者标注 `INDEPENDENCE_NOT_VERIFIED` |
| **R1：独立性状态不得进入 ACCEPTED / PASS** | 已写入 §一 状态规则与 §三 流程 |
| **R2：独立接受角色（接受方不得与提供方重叠）** | EV-EXT-06/07 接受角色 → `INDEPENDENT_ACCEPTOR_NOT_ASSIGNED` |
| **R2：B-01~B-10 Approver 与 Provider 重叠检查** | 已检查（见 §五之三） |
| **R2：流程顺序（资格确认先于来源验证与正式复核）** | 已调整（见 §三） |

---

## 五之二、R1 角色独立性处理结果

| 项 | 原复核方 | 原问题 | R1 处理 |
|---|---|---|---|
| B-01 外部可信公钥 | 项目负责人 | 复核与批准同岗位（三角色不分离） | 复核方 → `INDEPENDENT_REVIEWER_NOT_ASSIGNED` |
| B-02 OAR-4 | DBO | 岗位层不重叠；人员层待确认 | 保留 DBO，标注 `INDEPENDENCE_NOT_VERIFIED` |
| B-03 OAR-5 | DBO | 提交方含 DBO → 岗位重叠 | 复核方 → `INDEPENDENT_REVIEWER_NOT_ASSIGNED` |
| B-04 OAR-6 | DBO | 提交方含 DBO → 岗位重叠 | 复核方 → `INDEPENDENT_REVIEWER_NOT_ASSIGNED` |
| B-05 EV-EXT-01/02/03 | DBO | 岗位层不重叠；人员层待确认 | 保留 DBO，标注 `INDEPENDENCE_NOT_VERIFIED` |
| B-05 EV-EXT-04/05 | DBO | 提供方含 DBO → 岗位重叠 | 复核方 → `INDEPENDENT_REVIEWER_NOT_ASSIGNED` |
| B-05 EV-EXT-06/07 | DBO | 提供方含 DBO → 岗位重叠 | 复核方 → `INDEPENDENT_REVIEWER_NOT_ASSIGNED` |
| B-06 RLS | SO | 实施 DBO / 复核 SO 岗位不重叠；人员层待确认 | 标注 `INDEPENDENCE_NOT_VERIFIED` |
| B-07 bage_ro_audit | SO | 实施 DBO / 复核 SO 岗位不重叠；人员层待确认 | 标注 `INDEPENDENCE_NOT_VERIFIED` |
| B-08 n8n | SO | 部署 OPS / 验收 SO 岗位不重叠；人员层待确认 | 标注 `INDEPENDENCE_NOT_VERIFIED` |
| B-09 Compose | SO | 部署 OPS / 验收 SO 岗位不重叠；人员层待确认 | 标注 `INDEPENDENCE_NOT_VERIFIED` |
| B-10 环境 | SO | 部署 OPS / 验收 SO 岗位不重叠；人员层待确认 | 标注 `INDEPENDENCE_NOT_VERIFIED` |

> 处理原则：**岗位层重叠者不得继续标记为独立复核方**（改为 `INDEPENDENT_REVIEWER_NOT_ASSIGNED`）；
> **无法确认人员层独立者**标注 `INDEPENDENCE_NOT_VERIFIED`；`Named Owner` 保持 `UNASSIGNED`；
> 未编造新岗位、人员或批准关系，未改变现有审批权限。

---

## 五之三、R2 独立接受角色与 Approver 重叠检查

**EV-EXT-06/07 接受角色冲突（已阻断）**

| 项 | 原接受方 | 冲突 | R2 处理 |
|---|---|---|---|
| EV-EXT-06 身份分离 | SO | 提供方含 SO（SO + DBO），SO 同时提供与接受 → 违反角色独立 | 接受角色 → `INDEPENDENT_ACCEPTOR_NOT_ASSIGNED` |
| EV-EXT-07 Owner / DEFAULT PRIVILEGES | SO | 同上 | 接受角色 → `INDEPENDENT_ACCEPTOR_NOT_ASSIGNED` |

> 须由**项目治理层正式指定独立接受角色**后方可继续（不得为提供方 SO）；不得以改文档扩大或转移现有审批权限；`Named Owner` 仍为 `UNASSIGNED`。

**B-01 ~ B-10 Approver 与 Provider / Responsible Role 重叠检查**

| 项 | Provider / Responsible | Approver | 岗位层重叠？ | 人员层 |
|---|---|---|---|---|
| B-01 | 外部可信密钥管理方 | 项目负责人 | 否 | 待确认（`INDEPENDENCE_NOT_VERIFIED`） |
| B-02 | OPS（提交） | SO | 否 | 待确认 |
| B-03 | OPS + DBO（提交） | SO | 否 | 待确认 |
| B-04 | SO + DBO（提交） | 项目负责人 | 否 | 待确认 |
| B-05 | OPS / SO / DBO（提供） | 项目负责人（确认） | 否 | 待确认；**EV-EXT-06/07 接受方 SO 与提供 SO 重叠 → 已阻断（`INDEPENDENT_ACCEPTOR_NOT_ASSIGNED`）** |
| B-06 | DBO（实施） | 项目负责人 | 否 | 待确认 |
| B-07 | DBO（实施） | 项目负责人 | 否 | 待确认 |
| B-08 | OPS（部署） | 项目负责人 | 否 | 待确认 |
| B-09 | OPS（部署） | 项目负责人 | 否 | 待确认 |
| B-10 | OPS（部署） | 项目负责人 | 否 | 待确认 |

> 岗位名称不同但**实际人员相同**，也必须标记独立性未验证（`INDEPENDENCE_NOT_VERIFIED`），不得仅凭岗位名称不同就认定独立。

---

## 六、变更记录

| 日期 | 变更 | 责任岗位 | 说明 |
|---|---|---|---|
| <YYYY-MM-DD> | 建立本台账 | 协调人 | 初始状态与 PLAN/MATRIX 一致；所有 Named Owner = UNASSIGNED |
| <YYYY-MM-DD> | R1：角色独立性定点修正 | 协调人 | 见 §五之二；重叠项复核方 → INDEPENDENT_REVIEWER_NOT_ASSIGNED；人员层待确认 → INDEPENDENCE_NOT_VERIFIED；新增三状态与资格确认步骤；生产准入仍 BLOCKED_AUTHORIZATION |
| <YYYY-MM-DD> | R2：接受角色冲突修正 + 流程顺序调整 | 协调人 | 见 §五之三；EV-EXT-06/07 接受方 → INDEPENDENT_ACCEPTOR_NOT_ASSIGNED；新增状态与门禁规则；流程改为资格确认先于来源验证/正式复核；生产准入仍 BLOCKED_AUTHORIZATION |

---

## 七、边界声明

1. 本轮**只完成外部证据协调准备**，**不代表生产授权取得**。
2. 生产准入状态保持 `BLOCKED_AUTHORIZATION`，未因台账建立而改变。
3. 未生成任何真实 OAR/EV 审批、未伪造签名、未编造人员或证据。
4. 未启用 RLS、未创建 bage_ro_audit、未部署生产环境、未启动 M36。
5. 未修改已批准的 R3/R4/R5 实现与 EVIDENCE-001/002 成果。
