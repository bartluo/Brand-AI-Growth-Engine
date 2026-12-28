# P4-M35-PRODUCTION-READINESS-EVIDENCE-001：生产准入证据准备最终报告

| 项 | 值 |
|---|---|
| 报告编号 | P4-M35-PRODUCTION-READINESS-EVIDENCE-001 |
| 阶段 | P4 / M35 生产准入证据准备（R1-R5 工程准备已认可） |
| 执行前 HEAD | `ab34e0b`（R5 最终，R5 CI `52124537179` 四 Job success） |
| 最终 HEAD | `3007832`（本轮新增 3 份证据计划文档并更新报告引用最终 HEAD/CI；CI 在最终 HEAD 验证） |
| 任务性质 | 生产准入证据收敛计划（可执行 / 可追踪 / 不可伪造），**非生产部署授权** |
| 状态 | **PASS**（证据收敛计划与决策矩阵已建立，与 preflight 契约一致，CI 全绿；生产准入仍 BLOCKED） |

> 本轮结论：**PASS**。已建立统一、可追踪、不可伪造的生产准入证据收敛计划与决策矩阵，
> 与现有 preflight 验证契约（Ed25519 签名、scope=production-deployment、严格 ISO 8601、外部可信公钥）一致。
> **生产准入仍为 BLOCKED**（无真实外部审批证据；OAR/EV/RLS/审计角色/n8n/Compose/生产环境均未满足）。
> 本轮未执行任何生产变更，未创建真实 OAR/EV，未启用 RLS，未创建 bage_ro_audit，未部署生产，未启动 M36。

---

## 一、本轮实际完成内容

1. **读取最新 master**（远端 HEAD `ab34e0b`），确认 R5 已认可的基线。
2. **核对真实阻断状态**：实际运行 `m35_preflight.sh --check authorization`，确认 `overall=BLOCKED_AUTHORIZATION`（exit 1），并列出各门禁真实状态（非推测）。
3. **新建统一阻断项清单**：`docs/ops/PRODUCTION_READINESS_EVIDENCE_PLAN.md`（10 个阻断项 B-01~B-10，每项含编号/状态/证据要求/提供方/责任人/验证方式/是否生产变更/阻断原因/下一步动作）。
4. **新建 OAR/EV 证据交付规范**（PLAN §二之二）：明确 OAR/EV JSON 字段、Ed25519 签名方式、规范化规则、字段完整性约束、交付流程与禁止事项。
5. **新建 RLS / bage_ro_audit 准备**（PLAN B-06/B-07）：授权条件、策略覆盖、tenant_id/brand_id 隔离、最小权限、备份/回滚/验证要求。
6. **新建 n8n / 生产部署验收清单**（PLAN §二之三）：区分"配置存在 / 服务运行 / 端到端验收通过"三档，含可执行验收项与通过标准。
7. **新建准入决策矩阵**：`docs/ops/PRODUCTION_READINESS_EVIDENCE_MATRIX.md`（BLOCKED/NOT_PROVIDED/NOT_VERIFIED/PASS 状态语义 + 各门禁判 PASS 必要条件 + 总门禁规则 + 当前汇总）。
8. **确认证据目录现状**：`docs/ops/evidence/` 不存在（无任何证据文件），未创建任何真实审批记录。

## 二、尚未提供的外部证据

| 证据 | 当前状态 | 提供方 | 责任人 |
|---|---|---|---|
| 外部可信 Ed25519 公钥（B-01） | NOT_PROVIDED | 外部可信密钥管理方 | 负责人确认 |
| OAR-4 正式审批记录 | BLOCKED（无记录） | OPS（DBO 复核/SO 决策） | SO |
| OAR-5 正式审批记录 | BLOCKED（无记录） | OPS + DBO | SO |
| OAR-6 正式审批记录 | BLOCKED（无记录） | SO + DBO | 负责人 |
| EV-EXT-01/02/03 外部证据及接受 | BLOCKED（无记录） | OPS（DBO 复核） | SO |
| EV-EXT-04/05 外部证据及接受 | BLOCKED（无记录） | OPS + DBO | SO |
| EV-EXT-06/07 外部证据及接受 | BLOCKED（无记录） | SO + DBO | SO |

> 上述均**未提供**：仓库 `docs/ops/evidence/` 不存在，无任何 `.json`/`.sig` 证据文件。本轮未生成、未伪造任何审批记录或签名。

## 三、仍然 BLOCKED 的生产准入项目

| 门禁 | 当前状态 |
|---|---|
| OAR-4 / OAR-5 / OAR-6 | BLOCKED（无签名证据记录） |
| EV-EXT-01 ~ EV-EXT-07 | BLOCKED（无签名证据记录） |
| PostgreSQL RLS | BLOCKED（未启用；不得擅自启用） |
| bage_ro_audit | BLOCKED（未创建；不得擅自创建） |
| n8n 真实部署与运行 | NOT_VERIFIED |
| Compose 真实生产运行 | NOT_VERIFIED |
| 生产环境/Secrets/域名/TLS/DB/Redis | NOT_VERIFIED |
| **总门禁（overall）** | **BLOCKED_AUTHORIZATION** |

> 本轮未把任何 NOT_VERIFIED / NOT_PROVIDED / BLOCKED 改为 PASS；未改变真实生产阻断状态。

## 四、本轮遵守的安全边界

1. 未伪造 OAR/EV 审批或外部证据。
2. 未使用仓库测试密钥作为生产可信公钥（测试密钥仅在 R1-R5 临时测试目录，结束清理）。
3. 未将环境变量 APPROVED/ACCEPTED 当作正式授权（preflight 只作诊断）。
4. 未授权启用 RLS。
5. 未授权创建 bage_ro_audit。
6. 未授权部署或修改真实生产服务。
7. 未将 NOT_VERIFIED/NOT_PROVIDED/BLOCKED 改为 PASS。
8. 未启动 M36。
9. 未重复重构 R1-R5 已通过实现。

## 五、与现有代码/门禁的一致性

- 本计划/矩阵与 `m35_preflight.sh` 验证契约一致（Ed25519 签名、scope=production-deployment、严格 ISO 8601、外部可信公钥、env 不替代签名记录、单项不自动放行其他门禁）。
- OAR、EV、RLS、bage_ro_audit、n8n、Compose 门禁**相互独立**。
- R1-R5 已批准成果（R3 恢复持久性、R3/R4 授权证据真实性、R5 严格 ISO 8601、110/110 测试、四 CI Job）**未被修改或削弱**。

## 六、最新 HEAD 与 CI

| 项 | 值 |
|---|---|
| 最终 HEAD | `3007832` |
| 最终 CI Run ID | `52129148153`（在最终 HEAD `3007832` 上） |
| Backend Tests (pytest) | `success` |
| Database Migrations (Alembic + pgvector) | `success` |
| Frontend Checks (tsc + Vitest + Next build) | `success` |
| Shell/Operations Tests | `success` |

> 本轮仅新增 3 份文档（PLAN/MATRIX/REPORT），未改代码/脚本/迁移/前端，CI 应在最新 HEAD 上四 Job success。

*报告状态：PASS。生产准入证据收敛计划与决策矩阵已建立（与 preflight 契约一致），最终 CI Run `52129148153`（最终 HEAD `3007832`）全部 4 个 Job success，生产准入仍 BLOCKED_AUTHORIZATION（真实依据见 §二/§三）。*
