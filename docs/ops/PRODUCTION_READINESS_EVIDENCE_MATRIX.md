# 生产准入决策矩阵（Production Readiness Evidence Matrix）

| 项 | 值 |
|---|---|
| 文档编号 | OPS-PROD-READINESS-MATRIX-001 |
| 基线 | 最新 master HEAD；R5 CI 四 Job success |
| 状态语义 | BLOCKED / NOT_PROVIDED / NOT_VERIFIED / PASS（见 §一） |
| 决策规则 | 只有真实、可追溯、经验证的证据才可判 PASS；单项通过不自动放行其他独立门禁 |

> 与 `m35_preflight.sh` 的验证契约保持一致：Ed25519 签名、scope=production-deployment、
> 严格 ISO 8601、外部可信公钥、env 状态不替代签名记录。

---

## 一、状态语义

| 状态 | 含义 | 判为 PASS 的必要条件 |
|---|---|---|
| **BLOCKED** | 已存在但被明确拒绝/不满足（如未授权、签名无效、时间无效、scope 错误） | 消除阻断原因并满足该行证据要求 |
| **NOT_PROVIDED** | 该证据/项尚未提供（无任何提交） | 提供真实证据并经验证 |
| **NOT_VERIFIED** | 已配置/存在但尚未经真实验收 | 完成真实端到端验收并留痕 |
| **PASS** | 真实、可追溯、经验证的证据已就绪 | ——（达到即 PASS） |

## 二、决策矩阵

### A. OAR 授权门禁（独立门禁，互不自动放行）

| 阻断项 | 当前状态 | 判 PASS 的必要条件（全部满足） | 责任人 |
|---|---|---|---|
| OAR-4 | BLOCKED | ①EV-EXT-01/02/03 均 PASS；②`OAR-4.json`+`.sig` 经 B-01 外部公钥验签；③decision=APPROVED；④approver 非空；⑤evidence_ref 指向 EV-EXT-01/02/03；⑥approved_at 严格 ISO 8601 且过去；⑦scope=production-deployment；⑧未过期 | SO / DBO |
| OAR-5 | BLOCKED | ①EV-EXT-04/05 均 PASS；②~⑧ 同 OAR-4（evidence_ref 指向 EV-EXT-04/05） | SO / OPS+DBO |
| OAR-6 | BLOCKED | ①EV-EXT-06/07 均 PASS；②~⑧ 同 OAR-4（evidence_ref 指向 EV-EXT-06/07） | 负责人 / SO+DBO |

### B. EV 外部证据门禁（独立门禁）

| 阻断项 | 当前状态 | 判 PASS 的必要条件 | 责任人 |
|---|---|---|---|
| EV-EXT-01 | BLOCKED | `EV-EXT-01.json`+`.sig` 经 B-01 外部公钥验签；decision=ACCEPTED；reviewer 非空；evidence_ref 指向真实外部证据源；accepted_at 严格 ISO 8601 且过去；scope=production-deployment；未过期 | SO |
| EV-EXT-02 | BLOCKED | 同上（EV-EXT-02） | SO |
| EV-EXT-03 | BLOCKED | 同上（EV-EXT-03） | SO |
| EV-EXT-04 | BLOCKED | 同上（EV-EXT-04） | SO |
| EV-EXT-05 | BLOCKED | 同上（EV-EXT-05） | SO |
| EV-EXT-06 | BLOCKED | 同上（EV-EXT-06） | SO |
| EV-EXT-07 | BLOCKED | 同上（EV-EXT-07） | SO |

### C. 独立技术门禁（不被 OAR/EV 通过自动放行）

| 阻断项 | 当前状态 | 判 PASS 的必要条件 | 责任人 |
|---|---|---|---|
| PostgreSQL RLS | BLOCKED | ①OAR-4/6 PASS；②负责人独立批准启用；③启用前备份成功；④策略覆盖 tenant_id/brand_id 隔离；⑤应用角色可读写、bage_ro_audit 只读；⑥回滚方案可恢复 | DBO / SO |
| bage_ro_audit | BLOCKED | ①OAR-6 PASS；②负责人独立批准；③最小权限（CONNECT/USAGE/SELECT 审计表）；④无 DML/DDL/BYPASSRLS；⑤不持 Owner；⑥与应用角色隔离 | DBO / SO |
| n8n 真实部署 | NOT_VERIFIED | ①负责人批准生产部署；②真实实例运行；③Encryption Key 持久化；④Webhook Secret 验证；⑤工作流导入；⑥真实触发与执行；⑦失败重试/幂等；⑧回调安全；⑨日志/执行记录；⑩备份/恢复 | OPS / SO |
| Compose 真实生产运行 | NOT_VERIFIED | ①负责人批准；②Compose up 成功；③各服务健康检查通过；④Alembic 单 head `0044`；⑤回滚演练 | OPS / SO |
| 生产环境/Secrets/域名/TLS/DB/Redis | NOT_VERIFIED | ①负责人批准；②7 必填 Secrets 注入；③域名解析；④TLS 有效；⑤PostgreSQL/Redis 连通 | OPS / SO |

### D. 外部可信公钥（B-01，前提）

| 阻断项 | 当前状态 | 判 PASS 的必要条件 | 责任人 |
|---|---|---|---|
| 外部可信 Ed25519 公钥 | NOT_PROVIDED | 外部可信渠道提供 PEM；附交付记录；可验证一份自检签名；不信任仓库内置公钥 | 外部密钥管理方 / 负责人 |

## 三、总门禁规则

`overall = BLOCKED_AUTHORIZATION` 当且仅当**任一** OAR/EV 门禁为 BLOCKED/NOT_PROVIDED/NOT_VERIFIED；
其余独立技术门禁（RLS / bage_ro_audit / n8n / Compose / 生产环境）各自独立判定，不因 OAR/EV PASS 自动 PASS。

- 当前 `overall = BLOCKED_AUTHORIZATION`（preflight exit=1）。
- 达到 `READY` 需：OAR-4/5/6 PASS、EV-EXT-01~07 PASS、RLS PASS、bage_ro_audit PASS、n8n PASS、Compose PASS、生产环境 PASS。

## 四、当前汇总（真实，非推测）

| 类别 | 项数 | 当前 |
|---|---|---|
| OAR 门禁 | 3（OAR-4/5/6） | 全部 BLOCKED |
| EV 门禁 | 7（EV-EXT-01~07） | 全部 BLOCKED |
| 独立技术门禁 | 5（RLS/audit/n8n/Compose/环境） | RLS+audit BLOCKED；n8n+Compose+环境 NOT_VERIFIED |
| 外部可信公钥 | 1 | NOT_PROVIDED |
| **总门禁** | 1 | **BLOCKED_AUTHORIZATION** |

> 本轮不创建任何真实 OAR/EV 审批记录，不创建 bage_ro_audit，不启用 RLS，不部署生产，不把任何 NOT_VERIFIED/NOT_PROVIDED/BLOCKED 改为 PASS。
