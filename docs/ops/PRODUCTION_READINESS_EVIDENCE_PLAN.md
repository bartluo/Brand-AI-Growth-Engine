# 生产准入证据收敛计划（Production Readiness Evidence Plan）

| 项 | 值 |
|---|---|
| 文档编号 | OPS-PROD-READINESS-PLAN-001 |
| 阶段 | P4 / M35 生产准入证据准备（R1-R5 工程准备已完成） |
| 基线 | 最新 master HEAD（见最终报告）；R5 代码验证 HEAD `13a1e4d`，R5 CI `52123180741` 四 Job success |
| 性质 | **证据收敛计划（可执行 / 可追踪 / 不可伪造）**，非生产部署授权，非 M36 启动授权 |
| 维护角色 | 项目负责人 + OPS / DBO / SO |

> **铁律**：本计划只记录**真实阻断项与证据要求**，不代填、不代签、不伪造。任何状态变更须附真实、可追溯、经验证的证据。测试密钥绝不成为生产信任根；环境变量状态绝不替代正式签名记录；任何单项通过绝不自动放行其他独立门禁。

---

## 一、当前真实状态（来自 `m35_preflight.sh --check authorization` 实际运行，非推测）

| 门禁 | 当前状态 | 实际依据 |
|---|---|---|
| OAR-4 / OAR-5 / OAR-6 | **BLOCKED** | 无证据记录 `docs/ops/evidence/OAR-{4,5,6}.json` |
| EV-EXT-01 ~ EV-EXT-07 | **BLOCKED** | 无证据记录 `docs/ops/evidence/EV-EXT-{01..07}.json` |
| PostgreSQL RLS | **BLOCKED** | 未启用（状态: BLOCKED）；不得擅自启用 |
| bage_ro_audit 只读审计角色 | **BLOCKED** | 未创建（状态: NOT_CREATED）；不得擅自创建 |
| n8n 真实部署与运行 | **NOT_VERIFIED** | 真实 n8n 实例未部署/未验证 |
| Compose 真实生产运行 | **NOT_VERIFIED** | 真实生产 Compose 未运行验证 |
| **总门禁（overall）** | **BLOCKED_AUTHORIZATION** | preflight exit=1 |

> 证据目录 `docs/ops/evidence/` 当前**不存在**（无任何证据文件）。本计划不创建任何真实审批记录。

---

## 二、阻断项清单（每项：编号 / 状态 / 证据要求 / 提供方 / 责任人 / 验证方式 / 是否生产变更 / 阻断原因 / 下一步）

### B-01 外部可信 Ed25519 公钥的取得、交付与验证

- **编号**：B-01
- **当前状态**：NOT_PROVIDED（无受信任公钥，preflight fail-closed）
- **证据要求**：生产验证公钥（Ed25519 公钥 PEM）由**外部可信渠道**提供，并附交付记录（来源渠道、交付时间、持有人、用途=OAR/EV 证据验证、完整性校验）。
- **证据提供方**：外部可信密钥管理方（负责人指定，仓库外）。
- **审批/确认责任人**：项目负责人（确认公钥真实性与用途）。
- **验证方式**：preflight `--trusted-pubkey-file` / `--trusted-pubkey` / `BAGE_AUTH_TRUSTED_PUBKEY*`；用该公钥验证一份测试签名（自检签名可被该公钥验证）→ 公钥可用。**不信任仓库内置公钥。**
- **是否需要生产变更**：否（只读验证配置）。
- **当前阻断原因**：无外部可信公钥 → preflight 对 OAR/EV 均 fail-closed BLOCKED。
- **下一步动作**：外部责任人按规范提供公钥及交付记录 → 负责人确认 → 配置 preflight 信任公钥。

### B-02 OAR-4（生产/副本/灾备实例与网络证据）正式审批

- **编号**：B-02
- **当前状态**：BLOCKED（无签名审批记录）
- **证据要求**：`OAR-4.json` + `OAR-4.json.sig`（Ed25519 签名，经 B-01 公钥验证）；字段：`type=OAR_APPROVAL`、`oar_id=OAR-4`、`decision=APPROVED`、`approver`（非空）、`evidence_ref`（指向 EV-EXT-01/02/03）、`approved_at`（严格 ISO 8601，过去）、`scope=production-deployment`；可选 `expires_at`。
- **证据提供方**：OPS（DBO 复核、SO 决策），基于 EV-EXT-01/02/03 审核 ACCEPTED。
- **审批/确认责任人**：SO（决策批准）；DBO（复核）。
- **验证方式**：preflight 验签 + 字段校验（decision/approver/evidence_ref/scope/时间/未过期）。
- **是否需要生产变更**：否（授权记录）。
- **当前阻断原因**：无 EV-EXT-01/02/03 提交、无 DEC-OAR4 批准、无签名记录。
- **下一步动作**：OPS 提交 EV-EXT-01/02/03 → 审核 ACCEPTED → SO 批准 DEC-OAR4 → 用外部私钥对 `OAR-4.json` 签名 → 交付 `OAR-4.json` + `.sig`。

### B-03 OAR-5（Secret 管理与独立密码证据）正式审批

- **编号**：B-03
- **当前状态**：BLOCKED
- **证据要求**：`OAR-5.json` + `.sig`（同 B-02 格式）；`evidence_ref` 指向 EV-EXT-04/05；`scope=production-deployment`。
- **证据提供方**：OPS + DBO（SO 批准），基于 EV-EXT-04/05 ACCEPTED。
- **审批/确认责任人**：SO（批准）；OPS + DBO（提供）。
- **验证方式**：同 B-02。
- **是否需要生产变更**：否。
- **当前阻断原因**：无 EV-EXT-04/05 提交、无 DEC-OAR5 批准、无签名记录。
- **下一步动作**：OPS + DBO 提交 EV-EXT-04/05 → 审核 ACCEPTED → SO 批准 DEC-OAR5 → 签名交付。

### B-04 OAR-6（身份分离 / Owner / DEFAULT PRIVILEGES 证据）正式审批

- **编号**：B-04
- **当前状态**：BLOCKED
- **证据要求**：`OAR-6.json` + `.sig`（同 B-02 格式）；`evidence_ref` 指向 EV-EXT-06/07；`scope=production-deployment`。
- **证据提供方**：SO + DBO，基于 EV-EXT-06/07 ACCEPTED。
- **审批/确认责任人**：SO + DBO（提供）；负责人（批准）。
- **验证方式**：同 B-02。
- **是否需要生产变更**：否。
- **当前阻断原因**：无 EV-EXT-06/07 提交、无 DEC-OAR6 批准、无签名记录。
- **下一步动作**：SO + DBO 提交 EV-EXT-06/07 → 审核 ACCEPTED → 批准 DEC-OAR6 → 签名交付。

### B-05 EV-EXT-01 ~ EV-EXT-07（外部证据及接受记录）

- **编号**：B-05（子项 EV-EXT-01 至 EV-EXT-07，各一项）
- **当前状态**：NOT_PROVIDED（全部 7 项）
- **证据要求**：`EV-EXT-{01..07}.json` + `.sig`（Ed25519 签名，经 B-01 公钥验证）；字段：`type=EVIDENCE_ACCEPTANCE`、`ev_id`（对应 EV-EXT-XX）、`decision=ACCEPTED`、`reviewer`（非空）、`evidence_ref`（指向外部证据源，非空）、`accepted_at`（严格 ISO 8601，过去）、`scope=production-deployment`；可选 `expires_at`。
- **证据提供方**：外部证据源（OPS/SO/DBO 提供原始外部证据），SO 审核接受。
- **审批/确认责任人**：SO（审核接受，reviewer）；负责人（确认）。
- **验证方式**：preflight 验签 + 字段校验；`evidence_ref` 须指向真实外部证据文件/来源。
- **是否需要生产变更**：否。
- **当前阻断原因**：未提交任何外部证据、未审核接受。
- **下一步动作**：OPS/SO/DBO 收集真实外部证据（生产/副本/灾备实例、网络、Secret、身份分离等）→ SO 审核 ACCEPTED → 用外部私钥对 `EV-EXT-XX.json` 签名 → 交付。

### B-06 PostgreSQL RLS 启用前的授权与验证准备

- **编号**：B-06
- **当前状态**：BLOCKED（未启用；**本轮禁止擅自启用**）
- **授权条件**：OAR-4/6 证据 ACCEPTED + DEC-OAR4/6 APPROVED + 负责人独立批准 RLS 启用。
- **证据要求**：RLS 策略覆盖范围（tenant_id / brand_id 隔离）；普通应用角色与 `bage_ro_audit` 只读角色权限隔离；启用前备份、回滚与验证方案。
- **提供方/责任人**：DBO（实施）；SO（批准）。
- **验证方式**：启用前备份成功；策略覆盖所有业务表；`tenant_id`/`brand_id` 隔离验证（不同租户不可见）；应用角色可正常读写，`bage_ro_audit` 只读；回滚方案可恢复。
- **是否需要生产变更**：**是**（需单独授权后执行；本轮不执行）。
- **当前阻断原因**：未授权；未取得 OAR 证据；未创建 bage_ro_audit。
- **下一步动作**：先完成 B-01/B-02/B-04/B-05 → 负责人授权 RLS 启用 → DBO 实施（本轮仅记录准备，不执行变更）。

### B-07 bage_ro_audit 只读审计角色的创建前授权与权限边界准备

- **编号**：B-07
- **当前状态**：BLOCKED（NOT_CREATED；**本轮禁止擅自创建**）
- **授权条件**：OAR-6 证据 ACCEPTED + DEC-OAR6 APPROVED + 负责人独立批准。
- **证据要求**：最小权限边界——仅 `CONNECT`、`USAGE`、对审计相关表的 `SELECT`；无 DML/DDL/`BY`PASSRLS；不持有 Owner 角色；与普通应用角色完全隔离。
- **提供方/责任人**：DBO（实施）；SO（批准）。
- **验证方式**：`\du`/`\dp` 确认角色权限；尝试 DML/DDL 应被拒绝；只读审计查询成功。
- **是否需要生产变更**：**是**（需单独授权后执行；本轮不执行）。
- **当前阻断原因**：未授权；未取得 OAR-6 证据。
- **下一步动作**：先完成 B-01/B-04/B-05 → 负责人授权 → DBO 创建（本轮仅记录准备）。

### B-08 n8n 生产实例真实部署与工作流端到端验收

- **编号**：B-08
- **当前状态**：NOT_VERIFIED
- **授权条件**：B-01~B-07 相关授权完成 + 负责人批准生产部署。
- **证据要求**：n8n 真实实例部署；Encryption Key 持久化；Webhook Secret 验证；工作流导入；真实触发与执行；失败重试与幂等；回调安全；日志与执行记录；备份与恢复。
- **提供方/责任人**：OPS（部署）；SO（验收）。
- **验证方式**：区分**配置存在 / 服务运行 / 端到端验收通过**三档，分别记录；端到端验收须真实触发工作流并核验执行结果/日志。
- **是否需要生产变更**：**是**（需单独授权后执行；本轮不执行，仅工程化部署流程已在 R1-R5 完成）。
- **当前阻断原因**：真实生产环境未部署；n8n 未真实运行。
- **下一步动作**：负责人授权生产部署 → OPS 部署 → SO 端到端验收（本轮仅记录验收清单）。

### B-09 docker-compose.prod.yml 真实生产环境部署验收

- **编号**：B-09
- **当前状态**：NOT_VERIFIED
- **授权条件**：负责人批准生产部署。
- **证据要求**：真实生产服务器 Compose 启动；健康检查；数据库迁移（Alembic upgrade head）；回滚演练。
- **提供方/责任人**：OPS（部署）；SO（验收）。
- **验证方式**：`docker compose -f docker-compose.prod.yml up -d` 成功；各服务健康检查通过；Alembic 单 head `0044`；回滚演练记录。
- **是否需要生产变更**：**是**（需单独授权后执行；本轮不执行）。
- **当前阻断原因**：真实生产环境未部署验证。
- **下一步动作**：负责人授权生产部署 → OPS 部署 → SO 验收（本轮仅记录验收清单）。

### B-10 生产环境、Secrets、域名、TLS、数据库、Redis 部署验收

- **编号**：B-10
- **当前状态**：NOT_VERIFIED
- **授权条件**：负责人批准生产部署。
- **证据要求**：生产 Secrets 注入（7 个必填变量：BACKUP_ENCRYPTION_KEY、N8N_ENCRYPTION_KEY、N8N_WEBHOOK_SECRET、POSTGRES_PASSWORD、REDIS_PASSWORD、REDIS_URL、SYSTEM_IDENTITY_PRIVATE_KEY）；域名解析；TLS 证书有效；PostgreSQL 连接；Redis 连接。
- **提供方/责任人**：OPS（部署）；SO（验收）。
- **验证方式**：compose config 7 必填变量齐全；域名/TLS 验证；DB/Redis 连通性。
- **是否需要生产变更**：**是**（需单独授权后执行；本轮不执行）。
- **当前阻断原因**：真实生产环境未部署验证。
- **下一步动作**：负责人授权 → OPS 部署 → SO 验收（本轮仅记录验收清单）。

---

## 二之二、证据文件格式规范（WP-02，与 preflight 验证契约一致）

### 1. OAR 审批记录 `OAR-{4,5,6}.json`

```json
{
  "type": "OAR_APPROVAL",
  "oar_id": "OAR-4",
  "decision": "APPROVED",
  "approver": "<非空审批人身份>",
  "evidence_ref": "docs/ops/evidence/EV-EXT-01.md",   // 非空，指向已 ACCEPTED 的外部证据
  "approved_at": "2026-12-27T12:00:00Z",              // 严格 ISO 8601，带时区，过去，未过期
  "expires_at": "2027-12-31T23:59:59Z",               // 可选；若提供须严格 ISO 8601、晚于 approved_at、未过期
  "scope": "production-deployment"                     // 固定，不可为空/其他值
}
```

### 2. EV 审核接受记录 `EV-EXT-{01..07}.json`

```json
{
  "type": "EVIDENCE_ACCEPTANCE",
  "ev_id": "EV-EXT-01",
  "decision": "ACCEPTED",
  "reviewer": "<非空审核人身份>",
  "evidence_ref": "<非空，指向真实外部证据源/文件>",
  "accepted_at": "2026-12-27T12:00:00Z",              // 严格 ISO 8601，带时区，过去，未过期
  "expires_at": "2027-12-31T23:59:59Z",               // 可选；若提供须严格 ISO 8601、晚于 accepted_at、未过期
  "scope": "production-deployment"                     // 固定
}
```

### 3. 签名方式

- **算法**：Ed25519 签名，对记录 JSON 的**规范化形式**（`sort_keys=True` + 紧凑分隔符 `,` `:`，无空格）签名。
- **签名文件**：`<记录名>.json.sig`，内容为 **base64 编码**的 Ed25519 签名（单行，无换行）。
- **验证**：preflight 用 B-01 外部可信公钥，`openssl pkeyutl -verify -rawin -pubin` 验证规范化 JSON 的签名。
- **私钥**：仅外部责任人持有，仓库之外；绝不入库、绝不进 CI、绝不作生产信任根。

### 4. 字段完整性约束（任一不满足即 BLOCKED）

| 约束 | 说明 |
|---|---|
| decision | OAR 必须 `APPROVED`；EV 必须 `ACCEPTED` |
| approver / reviewer | 非空 |
| evidence_ref | 非空，指向真实证据 |
| approved_at / accepted_at | 严格 ISO 8601 且带时区、过去（非未来）、未过期 |
| expires_at（若提供） | 严格 ISO 8601、带时区、晚于审批/审核时间、未过期 |
| scope | 必须等于 `production-deployment`（缺失/空/未知/其他 → BLOCKED） |
| 签名 | 必须经 B-01 外部公钥验证通过；scope/时间修改后签名失效 |

### 5. 交付流程（与 §三 一致）

1. 外部证据收集（OPS/SO/DBO）。
2. SO 审核接受 → 生成 `EV-EXT-XX.json`（ACCEPTED）→ 外部私钥签名。
3. 决策人批准 → 生成 `OAR-XX.json`（APPROVED）→ 外部私钥签名。
4. 交付 `*.json` + `*.sig` 到 `docs/ops/evidence/` → preflight 用 B-01 公钥验证。

### 6. 交付禁止

- 不伪造任何 OAR/EV 记录；不生成虚假签名；不把测试密钥/测试记录带入生产。
- 环境变量 APPROVED/ACCEPTED 只作诊断，不构成正式授权。
- 记录缺失/签名无效/审批人缺失/证据引用缺失/时间无效/过期/scope 错误 → 一律 BLOCKED。

---

## 二之三、n8n 与生产部署验收清单（WP-04，区分三档：配置存在 / 服务运行 / 端到端验收通过）

> **三档不得混为一谈**：配置存在 ≠ 服务运行 ≠ 端到端验收通过。只有端到端验收通过（真实触发+结果核验）才可判 PASS。

### n8n 生产实例验收（B-08）

| # | 验收项 | 档位 | 通过标准 |
|---|---|---|---|
| 1 | n8n 实例真实部署 | 服务运行 | 真实服务器上容器/进程运行，`/healthz` 或等价健康检查 200 |
| 2 | Encryption Key 持久化 | 配置存在 + 运行 | `N8N_ENCRYPTION_KEY` 已配置并持久化（非临时），重启后工作流凭据可解密 |
| 3 | Webhook Secret 验证 | 配置存在 + 运行 | `N8N_WEBHOOK_SECRET` 已配置，回调签名校验生效 |
| 4 | 工作流导入 | 端到端 | 目标工作流真实导入，`/workflows` 可见 |
| 5 | 工作流真实触发与执行 | 端到端 | 真实触发事件，执行记录显示 success，产出真实副作用 |
| 6 | 失败重试与幂等验证 | 端到端 | 人为制造失败 → 重试成功；重复触发不产生重复副作用（幂等） |
| 7 | 回调安全验证 | 端到端 | 未签名/错误签名回调被拒绝；合法回调接受 |
| 8 | 日志与执行记录验证 | 端到端 | 执行日志/执行记录含输入输出、耗时、状态，可追溯 |
| 9 | 备份与恢复验证 | 端到端 | 备份归档可生成；恢复后工作流/凭据可用 |

### Compose 真实生产运行验收（B-09）

| # | 验收项 | 档位 | 通过标准 |
|---|---|---|---|
| 1 | Compose up 成功 | 服务运行 | `docker compose -f docker-compose.prod.yml up -d` 成功，无退出/重启循环 |
| 2 | 服务健康检查 | 服务运行 | 各服务 healthcheck 通过（app / db / redis / n8n / worker 等） |
| 3 | 数据库迁移 | 配置存在 + 运行 | Alembic 单 head `0044`，`upgrade head` 成功 |
| 4 | 回滚演练 | 端到端 | 记录回滚步骤并成功回退到可验证基线 |

### 生产环境 / Secrets / 域名 / TLS / DB / Redis 验收（B-10）

| # | 验收项 | 档位 | 通过标准 |
|---|---|---|---|
| 1 | 生产 Secrets 注入 | 配置存在 | 7 必填变量齐全：BACKUP_ENCRYPTION_KEY、N8N_ENCRYPTION_KEY、N8N_WEBHOOK_SECRET、POSTGRES_PASSWORD、REDIS_PASSWORD、REDIS_URL、SYSTEM_IDENTITY_PRIVATE_KEY（compose config 验证） |
| 2 | 域名解析 | 运行 | 生产域名解析到正确服务器 |
| 3 | TLS 证书 | 配置存在 + 运行 | 证书有效、链完整、HTTPS 握手成功 |
| 4 | PostgreSQL 连接 | 运行 | 应用可连库，迁移状态正确 |
| 5 | Redis 连接 | 运行 | 应用可连 Redis，健康检查通过 |

> **本轮不执行任何上述生产部署/变更**。本清单仅供授权后执行与验收留痕。

---

## 三、证据交付流程（通用）

1. **外部证据收集**：OPS/SO/DBO 收集真实外部证据（生产实例、网络、Secret、身份分离等），写入 `docs/ops/evidence/EV-EXT-XX.md`（或外部来源引用）。
2. **审核接受**：SO 审核外部证据，满足要求后生成 `EV-EXT-XX.json`（`decision=ACCEPTED`，reviewer 非空，accepted_at 过去，scope=production-deployment），用**外部私钥**签名生成 `.sig`。
3. **OAR 批准**：对应 OAR 的 evidence_ref 指向已 ACCEPTED 的 EV-EXT-XX；决策人批准 `OAR-XX.json`（decision=APPROVED），用外部私钥签名。
4. **交付验证**：把 `*.json` + `*.sig` 放入 `docs/ops/evidence/`，preflight 用 B-01 公钥验证。

## 四、不可伪造保证

- 记录必须经**外部可信私钥**签名（私钥在仓库之外，只有外部责任人持有）。
- preflight 只接受 B-01 外部公钥可验证的签名；仓库内测试密钥不可用作生产信任根。
- 环境变量 APPROVED/ACCEPTED 只作诊断，不构成有效证明。
- 时间必须严格 ISO 8601、过去、未过期；scope 固定 `production-deployment`。
- 任何一项通过不自动放行其他独立门禁。

## 五、需外部责任人完成的工作

| 工作 | 外部责任人 |
|---|---|
| 提供生产验证 Ed25519 公钥及交付记录 | 外部可信密钥管理方 |
| 提供 EV-EXT-01/02/03（生产/副本/灾备实例与网络） | OPS（DBO 复核） |
| 提供 EV-EXT-04/05（Secret 管理与独立密码） | OPS + DBO |
| 提供 EV-EXT-06/07（身份分离/Owner/DEFAULT PRIVILEGES） | SO + DBO |
| 审核接受 EV-EXT-01~07 | SO |
| 批准 DEC-OAR4/5/6 | SO / 负责人 |
| 用外部私钥签署 OAR/EV 记录 | 外部私钥持有人 |

## 六、需负责人单独授权的工作（本轮不执行）

| 工作 | 授权前提 |
|---|---|
| 启用 PostgreSQL RLS | OAR-4/6 证据 ACCEPTED + DEC APPROVED + 负责人批准 |
| 创建 bage_ro_audit 只读审计角色 | OAR-6 证据 ACCEPTED + DEC-OAR6 APPROVED + 负责人批准 |
| 真实生产部署（Compose / n8n / Secrets / 域名 / TLS / DB / Redis） | 相关 OAR 授权完成 + 负责人批准 |

> **本轮不执行上述任何生产变更**。本计划只建立证据收敛路径与验收清单。
