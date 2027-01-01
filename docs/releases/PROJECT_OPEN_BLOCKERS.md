# 项目未完成事项与生产准入阻断清单（Project Open Blockers）

| 项 | 值 |
|---|---|
| 文档编号 | P4-PROJECT-CLOSURE-001-BLOCKERS |
| 阶段 | P4 工程开发阶段结项 |
| 冻结基线 HEAD | `24fe01b3b3538a39d8b84926396e5fb93be9cab4` |
| 总门禁状态 | **`BLOCKED_AUTHORIZATION`** |
| 实际外部证据 | **`NO_EXTERNAL_EVIDENCE_RECEIVED`**（0） |

> 本清单只记录**真实状态**。不编造责任人、交付时间或外部证据。责任人/责任角色以现有台账（`EXTERNAL_EVIDENCE_COORDINATION_REGISTER.md`）为准；`Named Owner` 均为 `UNASSIGNED`（未经真实治理确认）。

---

## 一、生产准入阻断清单（按现状）

| # | 阻断项 | 当前状态 | 阻断原因 | 解除条件 | 下一步责任角色 |
|---|---|---|---|---|---|
| 1 | 外部可信 Ed25519 公钥（B-01） | **NOT_PROVIDED** | 无受信任公钥；preflight 对 OAR/EV fail-closed BLOCKED | 外部可信渠道提供 PEM + 交付记录（来源/指纹/获取时间/自检签名）；不使用仓库测试公钥；独立复核人资格确认 | 外部密钥管理方 / 项目负责人 |
| 2 | OAR-4 正式审批（B-02） | **BLOCKED** | 无 EV-EXT-01/02/03 证据；无 DEC-OAR4 批准；无签名；人员层独立性待确认 | EV-EXT-01/02/03 ACCEPTED；OAR-4.json+.sig 经 B-01 公钥验签；decision=APPROVED、approver、evidence_ref、approved_at 严格 ISO 8601、scope=production-deployment、未过期 | 提交 OPS / 复核 DBO / 批准 SO |
| 3 | OAR-5 正式审批（B-03） | **BLOCKED** | 无 EV-EXT-04/05 证据；无批准；无签名；独立复核人未指定 | EV-EXT-04/05 ACCEPTED；OAR-5.json+.sig 验签通过；字段完整；独立复核人已指定并确认 | 提交 OPS+DBO / 批准 SO |
| 4 | OAR-6 正式审批（B-04） | **BLOCKED** | 无 EV-EXT-06/07 证据；无批准；无签名；独立复核人未指定 | EV-EXT-06/07 ACCEPTED；OAR-6.json+.sig 验签通过；字段完整；独立复核人已指定并确认 | 提交 SO+DBO / 批准 项目负责人 |
| 5 | EV-EXT-01 ~ 07 外部真实证据（B-05） | **NOT_PROVIDED**（7 项全部） | 无任何原始外部材料；EV-EXT-04/05/06/07 复核人未指定；EV-EXT-06/07 接受角色未指定；人员层独立性待确认 | 每项：原始外部材料 + 可追溯来源 + 独立复核 + 正式接受 + 签名及字段校验 | 提供 OPS/SO/DBO / 复核 逐项指定 / 接受 SO（01~05）或治理层指定（06/07） |
| 6 | Reviewer / Approver 人员层独立性 | **INDEPENDENCE_NOT_VERIFIED** | 岗位层不重叠但人员层独立性未确认（B-02、EV-EXT-01/02/03、B-06~B-10） | 人员层资格确认（实际复核人不得是提供人/提交人同一人） | 协调人 + 项目负责人 |
| 7 | EV-EXT-06/07 独立接受角色 | **INDEPENDENT_ACCEPTOR_NOT_ASSIGNED** | 原接受方 SO 与提供方 SO 重叠 | 项目治理层正式指定独立接受角色（不得为提供方 SO） | 项目治理层 |
| 8 | PostgreSQL RLS 启用（B-06） | **BLOCKED** | 未授权；未取得 OAR-4/6 证据；未创建 bage_ro_audit | 负责人单独批准启用；OAR-4/6 PASS；启用前备份成功；策略覆盖 tenant_id/brand_id 隔离；回滚方案可恢复 | 实施 DBO / 批准 项目负责人 |
| 9 | bage_ro_audit 创建（B-07） | **BLOCKED** | 未授权；未取得 OAR-6 证据 | 负责人单独批准创建；OAR-6 PASS；最小权限（CONNECT/USAGE/SELECT 审计表；无 DML/DDL/BYPASSRLS；不持 Owner；与应用角色隔离） | 实施 DBO / 批准 项目负责人 |
| 10 | n8n 真实生产部署与端到端验收（B-08） | **NOT_VERIFIED** | 真实生产环境未部署；n8n 未真实运行；人员层独立性待确认 | 负责人批准生产部署；真实实例运行；Encryption Key 持久化；Webhook Secret 验证；工作流导入；真实触发与执行；失败重试/幂等；回调安全；日志/执行记录；备份/恢复 | 部署 OPS / 验收 SO |
| 11 | docker-compose.prod.yml 真实生产运行（B-09） | **NOT_VERIFIED** | 真实生产环境未部署验证；人员层独立性待确认 | 负责人批准；Compose up 成功；各服务健康检查通过；Alembic 单 head 0044；回滚演练 | 部署 OPS / 验收 SO |
| 12 | 生产服务器/域名/TLS/Secrets/PostgreSQL/Redis 真实生产验收（B-10） | **NOT_VERIFIED** | 真实生产环境未部署验证；人员层独立性待确认 | 负责人批准；7 必填 Secrets 注入；域名解析正确；TLS 有效；PostgreSQL/Redis 连通 | 部署 OPS / 验收 SO |
| 13 | M36 启动 | **NOT_STARTED** | 生产准入未通过，未授权启动 | 仅当生产准入通过后，由项目负责人决定是否启动 M36 | 项目负责人 |

---

## 二、门禁独立性与规则

- OAR、EV、RLS、bage_ro_audit、n8n、Compose、生产环境 **各自独立门禁**；**任一项通过不自动放行其他独立门禁**。
- 总门禁 `BLOCKED_AUTHORIZATION` 当且仅当**任一** OAR/EV 门禁为 `BLOCKED` / `NOT_PROVIDED` / `NOT_VERIFIED`。
- 达到 `READY` 需：OAR-4/5/6 PASS、EV-EXT-01~07 PASS、RLS PASS、bage_ro_audit PASS、n8n PASS、Compose PASS、生产环境 PASS。
- 不得将 `NOT_VERIFIED` / `NOT_PROVIDED` / `BLOCKED` 改为 `PASS`；不得以 CI 全绿解释为生产准入通过。
- 不得伪造 OAR/EV/公钥/签名/外部验收记录；不得以环境变量 APPROVED/ACCEPTED 替代签名记录。
- 不得启用 RLS、不得创建 bage_ro_audit、不得部署生产环境、不得启动 M36（未经明确授权）。

---

## 三、当前真实状态摘要

| 项 | 值 |
|---|---|
| 外部可信公钥 | NOT_PROVIDED |
| OAR-4/5/6 | BLOCKED |
| EV-EXT-01~07 | NOT_PROVIDED（全部 7 项） |
| 独立复核人（部分） | INDEPENDENT_REVIEWER_NOT_ASSIGNED（B-01、B-03、B-04、EV-EXT-04/05/06/07） |
| 独立接受角色（06/07） | INDEPENDENT_ACCEPTOR_NOT_ASSIGNED |
| 人员层独立性 | INDEPENDENCE_NOT_VERIFIED（B-02、EV-EXT-01/02/03、B-06~B-10） |
| PostgreSQL RLS | BLOCKED |
| bage_ro_audit | BLOCKED |
| n8n 真实部署 | NOT_VERIFIED |
| Compose 真实生产运行 | NOT_VERIFIED |
| 生产环境/Secrets/域名/TLS/DB/Redis | NOT_VERIFIED |
| M36 | NOT_STARTED |
| **总门禁** | **BLOCKED_AUTHORIZATION** |
| **实际外部证据** | **NO_EXTERNAL_EVIDENCE_RECEIVED（0）** |

---

## 四、边界声明

- 本清单仅登记阻断事实，不改变任何门禁状态。
- 未生成任何真实 OAR/EV/公钥/签名/外部验收记录。
- 生产准入保持 **`BLOCKED_AUTHORIZATION`**；M36 **NOT_STARTED**。
