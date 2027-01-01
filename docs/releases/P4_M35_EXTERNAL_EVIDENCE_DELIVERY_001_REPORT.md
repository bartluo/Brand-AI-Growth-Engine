# P4-M35-EXTERNAL-EVIDENCE-DELIVERY-001 报告

## 一、基本信息

| 项 | 值 |
|---|---|
| 阶段 | P4 / M35 外部真实证据交付与接收 |
| 基线 HEAD | `e1bb42978f19b258db024479ceb7fdd413399766` |
| 最终 HEAD | `d0e4305`（最终代码提交；docs-only 等价见 §九） |
| Commit | `d0e4305 docs(ops): external evidence delivery tracker and delivery report (DELIVERY-001)` |
| CI Run | `53151598751`（在 `d0e4305` 上，4 Job 全部 success） |
| 本轮新增文件 | `docs/ops/EXTERNAL_EVIDENCE_DELIVERY_TRACKER.md`、`docs/releases/P4_M35_EXTERNAL_EVIDENCE_DELIVERY_001_REPORT.md` |
| 本轮修改文件 | 无（仅新增上述两份文档） |
| 生产准入最终状态 | **`BLOCKED_AUTHORIZATION`** |
| 实际收到真实证据 | **0（`NO_EXTERNAL_EVIDENCE_RECEIVED`）** |

> 本轮未修改任何已批准实现（R3/R4/R5、preflight、测试脚本、迁移、前端、生产配置）。未重做 R1/R2 台账。

---

## 二、B-01 ~ B-10 交付状态

| 项 | 请求状态 | 实际接收状态 | 阻断原因（摘要） |
|---|---|---|---|
| B-01 外部可信 Ed25519 公钥 | NOT_REQUESTED | NOT_PROVIDED | 无受信任公钥；独立复核人未指定 |
| B-02 OAR-4 | NOT_REQUESTED | BLOCKED | 无 EV-EXT-01/02/03；无批准；无签名；人员层独立性待确认 |
| B-03 OAR-5 | NOT_REQUESTED | BLOCKED | 无 EV-EXT-04/05；无批准；无签名；独立复核人未指定 |
| B-04 OAR-6 | NOT_REQUESTED | BLOCKED | 无 EV-EXT-06/07；无批准；无签名；独立复核人未指定 |
| B-05 EV-EXT-01~07 | NOT_REQUESTED | NOT_PROVIDED | 无任何原始外部证据；复核人/接受角色未指定 |
| B-06 PostgreSQL RLS | NOT_REQUESTED | BLOCKED | 未授权；无 OAR-4/6 证据；未创建 bage_ro_audit |
| B-07 bage_ro_audit | NOT_REQUESTED | BLOCKED | 未授权；无 OAR-6 证据 |
| B-08 n8n 真实部署 | NOT_REQUESTED | NOT_VERIFIED | 真实生产环境未部署；n8n 未真实运行；人员层独立性待确认 |
| B-09 Compose 真实运行 | NOT_REQUESTED | NOT_VERIFIED | 真实生产环境未部署验证；人员层独立性待确认 |
| B-10 生产环境/Secrets/域名/TLS/DB/Redis | NOT_REQUESTED | NOT_VERIFIED | 真实生产环境未部署验证；人员层独立性待确认 |

> **请求状态均为 `NOT_REQUESTED`**：本轮仅准备请求材料（请求包），**未向任何外部责任人实际发送**。不得据此声称已发送请求或已联系人员。

---

## 三、已准备的请求材料（WP-02，可直接发送的交付请求包）

> 占位符 `<...>` 必须由真实信息替换；**未向任何外部责任人发送**。

### 请求 1：B-01 外部可信 Ed25519 公钥及指纹

```
主题：【外部可信公钥申请】Brand AI Growth Engine 生产准入证据验证（B-01）
致：<外部可信密钥管理方>
项目：Brand AI Growth Engine
交付内容：
  1. Ed25519 公钥（PEM 格式）——生产验证用，非仓库测试公钥
  2. 公钥 SHA-256 指纹
  3. 来源渠道说明、获取时间
  4. 用途声明（OAR/EV 证据验证）
  5. 可被该公钥验证的自检签名
验证要求：
  - 公钥必须来自仓库之外的可信来源；仓库内测试密钥不得作生产信任根
  - 交付记录含来源、指纹、获取时间、用途、完整性校验
  - preflight 以 --trusted-pubkey-file 或 BAGE_AUTH_TRUSTED_PUBKEY_FILE 注入（仓库外）
接收标准：独立复核方完成资格确认并独立复核 → 项目负责人确认 → 配置 preflight 信任公钥
```

### 请求 2：B-02 ~ B-04 OAR-4 / OAR-5 / OAR-6 正式审批材料

```
主题：【OAR 正式审批请求】<OAR-4 | OAR-5 | OAR-6> 生产准入
致：<提交人 / 独立复核人 / 批准人>
项目：Brand AI Growth Engine
交付内容（每个 OAR 独立一套）：
  1. <OAR-XX>.json（type=OAR_APPROVAL、oar_id=<OAR-4|5|6>、decision=APPROVED、
     approver=<审批人>、evidence_ref=<指向 EV-EXT-XX 已 ACCEPTED>、
     approved_at=<严格 ISO 8601 带时区>、scope=production-deployment）
  2. <OAR-XX>.json.sig（外部私钥 Ed25519 签名，base64）
验证要求：
  - 必须通过 B-01 外部可信公钥验签
  - 字段完整（decision/approver/evidence_ref/scope/时间/未过期）
  - 时间严格 ISO 8601 且带时区、非未来、未过期
  - 不得以环境变量或口头确认替代签名记录
接收标准：preflight 验签通过 + 字段完整 + 独立复核 + 正式接受
  OAR-4 关联 EV-EXT-01/02/03；OAR-5 关联 EV-EXT-04/05；OAR-6 关联 EV-EXT-06/07
```

### 请求 3：B-05 EV-EXT-01 ~ EV-EXT-07 原始外部证据材料

```
主题：【EV 外部证据请求】<EV-EXT-01 ... EV-EXT-07> 生产准入
致：<证据提供方 / 独立复核人 / 接受人>
项目：Brand AI Growth Engine
交付内容（每项独立）：
  1. 原始外部证据材料（真实截图/日志/配置快照，含可追溯来源）
  2. <EV-EXT-XX>.json（type=EVIDENCE_ACCEPTANCE、ev_id=<EV-EXT-XX>、decision=ACCEPTED、
     reviewer=<审核人>、evidence_ref=<真实外部证据源>、
     accepted_at=<严格 ISO 8601 带时区>、scope=production-deployment）
  3. <EV-EXT-XX>.json.sig（外部私钥 Ed25519 签名）
验证要求：
  - 必须有原始外部材料 + 可追溯来源
  - 必须通过签名及字段校验（preflight）
  - 独立复核人资格确认先于来源验证与独立复核
  - EV-EXT-06/07 接受角色须治理层指定（INDEPENDENT_ACCEPTOR_NOT_ASSIGNED）
接收标准：preflight 验签通过 + 字段完整 + 独立复核 + 正式接受
```

### 请求 4：B-06 PostgreSQL RLS 授权及验证证据

```
主题：【RLS 启用授权及验证前置条件】生产准入
致：<负责人 / 实施 DBO>
项目：Brand AI Growth Engine
交付内容：
  1. RLS 启用授权记录（负责人单独授权）
  2. OAR-4/6 证据 ACCEPTED + DEC-OAR4/6 APPROVED
  3. RLS 策略覆盖范围（tenant_id / brand_id 隔离）
  4. 应用角色与 bage_ro_audit 权限隔离说明
  5. 启用前备份、回滚与验证方案
接收标准：授权齐全；备份成功；策略覆盖所有业务表；隔离验证通过；回滚可恢复
（本轮不执行 RLS 启用）
```

### 请求 5：B-07 bage_ro_audit 创建授权及权限边界证据

```
主题：【bage_ro_audit 创建授权及权限边界】生产准入
致：<负责人 / 实施 DBO>
项目：Brand AI Growth Engine
交付内容：
  1. bage_ro_audit 创建授权记录（负责人单独授权）
  2. OAR-6 证据 ACCEPTED + DEC-OAR6 APPROVED
  3. 最小权限边界（CONNECT/USAGE/审计表 SELECT；无 DML/DDL/BYPASSRLS；不持 Owner；与应用角色隔离）
  4. 权限验证记录（\du / \dp；DML/DDL 被拒；只读审计查询成功）
接收标准：授权齐全；权限边界验证通过
（本轮不创建 bage_ro_audit）
```

### 请求 6：B-08 n8n 真实部署及端到端验收证据

```
主题：【n8n 真实部署与端到端验收】生产准入
致：<负责人 / 部署 OPS / 验收 SO>
项目：Brand AI Growth Engine
交付内容（区分三档：配置存在 / 服务运行 / 端到端验收通过）：
  1. 真实实例运行证据
  2. Encryption Key 持久化证据
  3. Webhook Secret 验证证据
  4. 工作流导入证据
  5. 真实触发与执行证据
  6. 失败重试与幂等验证证据
  7. 回调安全验证证据
  8. 日志与执行记录
  9. 备份与恢复验证证据
接收标准：端到端验收通过（真实触发 + 执行结果核验），非仅静态配置；三档分别留痕
```

### 请求 7：B-09 docker-compose.prod.yml 真实运行验收证据

```
主题：【docker-compose.prod.yml 真实生产运行验收】生产准入
致：<负责人 / 部署 OPS / 验收 SO>
项目：Brand AI Growth Engine
交付内容：
  1. Compose up 成功证据（无重启循环）
  2. 各服务健康检查证据
  3. Alembic 单 head 0044 证据
  4. 回滚演练证据
接收标准：Compose up 成功且健康检查通过；迁移单 head；回滚演练成功
```

### 请求 8：B-10 生产环境、Secrets、域名、TLS、PostgreSQL、Redis 验收证据

```
主题：【生产环境验收】Secrets / 域名 / TLS / PostgreSQL / Redis
致：<负责人 / 部署 OPS / 验收 SO>
项目：Brand AI Growth Engine
交付内容：
  1. 7 必填 Secrets（BACKUP_ENCRYPTION_KEY、N8N_ENCRYPTION_KEY、N8N_WEBHOOK_SECRET、
     POSTGRES_PASSWORD、REDIS_PASSWORD、REDIS_URL、SYSTEM_IDENTITY_PRIVATE_KEY）
  2. 域名解析证据
  3. TLS 证书证据
  4. PostgreSQL 连接证据
  5. Redis 连接证据
接收标准：compose config 7 必填齐全；域名解析正确；TLS 有效；DB/Redis 连通
```

---

## 四、真实证据接收与验证规则（WP-04，与 preflight 契约一致）

| 材料 | 接收标准 |
|---|---|
| **B-01 外部可信公钥** | 来自仓库之外的可信来源；记录获取渠道/获取时间/SHA-256 指纹；能验证真实外部签名；仓库内测试密钥不得作生产信任根 |
| **OAR-4/5/6** | 真实审批人、正式决策（APPROVED）、严格 ISO 8601 带时区时间、固定 `scope=production-deployment`、真实外部证据引用、经外部可信公钥验签；不得以环境变量/口头确认替代 |
| **EV-EXT-01~07** | 原始外部材料 + 可追溯来源 + 独立复核 + 正式接受 + 签名及字段校验（`type=EVIDENCE_ACCEPTANCE`、`ev_id`、`decision=ACCEPTED`、`reviewer`、`evidence_ref`、`accepted_at`、`scope=production-deployment`） |
| **生产运行类证据** | 区分「配置存在 / 服务实际运行 / 端到端验收通过」；静态文件、CI 通过、截图说明不得冒充真实生产运行证据 |

---

## 五、证据接收登记机制（WP-05）

- 新增 `docs/ops/EXTERNAL_EVIDENCE_DELIVERY_TRACKER.md`：记录每项的 Evidence ID / 关联编号 / 请求状态 / 实际接收状态 / 原始来源 / 接收时间 / 文件完整性校验 / 签名验证状态 / Reviewer 资格状态 / Approver 资格状态 / 阻断原因 / 下一步动作。
- 复用现有验证脚本 `scripts/m35_preflight.sh`（未修改）。
- **当前 `docs/ops/evidence/` 不存在** → 无任何真实证据可登记；全部为 `NOT_PROVIDED` / `BLOCKED` / `NOT_VERIFIED`。

---

## 六、角色独立性检查结果（WP-03，沿用 R1/R2 规则）

| 项 | 结果 |
|---|---|
| B-01 独立复核人 | `INDEPENDENT_REVIEWER_NOT_ASSIGNED`（原复核与批准同岗位） |
| B-03/B-04 独立复核人 | `INDEPENDENT_REVIEWER_NOT_ASSIGNED`（原复核 DBO 与提交人 DBO 重叠） |
| EV-EXT-04/05/06/07 独立复核人 | `INDEPENDENT_REVIEWER_NOT_ASSIGNED`（原复核 DBO 与提供方 DBO 重叠） |
| EV-EXT-06/07 独立接受角色 | `INDEPENDENT_ACCEPTOR_NOT_ASSIGNED`（原接受方 SO 与提供方 SO 重叠） |
| B-02 / EV-EXT-01/02/03 / B-06~B-10 | 岗位层不重叠，人员层待确认 → `INDEPENDENCE_NOT_VERIFIED` |
| Named Owner | 全部 `UNASSIGNED`（未经真实治理确认） |
| 是否擅自指定新批准岗位/人员 | **否** |

> 任何独立性未验证的材料不得标记 `ACCEPTED` 或 `PASS`；不得因岗位名称不同就默认人员独立。

---

## 七、实际收到的外部证据清单

**空。** 本轮未收到任何真实外部证据：`docs/ops/evidence/` 不存在；无任何 `.json` / `.sig` 文件。

**`NO_EXTERNAL_EVIDENCE_RECEIVED`**

---

## 八、验签结果

**无真实证据可验。** `scripts/m35_preflight.sh` 在无受信任公钥时对 OAR/EV fail-closed BLOCKED（未改变）。

---

## 九、CI 结果

| Job | 结果 |
|---|---|
| Backend Tests | success |
| Shell/Operations Tests | success |
| Frontend Checks | success |
| Database Migrations | success |

---

## 十、仍然存在的阻断项

- B-01 外部可信 Ed25519 公钥：`NOT_PROVIDED`（无受信任公钥）
- B-02/B-03/B-04 OAR-4/5/6 正式审批：`BLOCKED`（无签名记录、无批准、独立复核人未指定）
- B-05 EV-EXT-01~07 外部证据：`NOT_PROVIDED`（无原始材料；复核人/接受角色未指定）
- B-06 RLS：`BLOCKED`（未授权）
- B-07 bage_ro_audit：`BLOCKED`（未授权）
- B-08 n8n / B-09 Compose / B-10 生产环境：`NOT_VERIFIED`
- **总门禁：`BLOCKED_AUTHORIZATION`**

---

## 十一、是否满足下一阶段条件

**否。** 无真实外部证据、无受信任公钥、无正式审批、无独立复核、无端到端生产验收。

**工程准备完成不代表生产准入完成。** 本轮仅完成真实外部证据交付的准备与接收登记机制；生产准入保持 **`BLOCKED_AUTHORIZATION`**，未启动 M36。
