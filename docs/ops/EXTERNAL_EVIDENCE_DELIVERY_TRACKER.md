# 外部证据交付追踪登记表（External Evidence Delivery Tracker）

| 项 | 值 |
|---|---|
| 文档编号 | OPS-PROD-READINESS-DELIVERY-001 |
| 阶段 | P4 / M35 外部真实证据交付与接收 |
| 基线 HEAD | `e1bb42978f19b258db024479ceb7fdd413399766` |
| 依据文档 | `EXTERNAL_EVIDENCE_COORDINATION_REGISTER.md`、`PRODUCTION_READINESS_EVIDENCE_PLAN.md`、`PRODUCTION_READINESS_EVIDENCE_MATRIX.md`、`P4_M35_PRODUCTION_READINESS_EVIDENCE_001_REPORT.md` |
| 验证契约 | `scripts/m35_preflight.sh`（R3/R4/R5） |
| 性质 | **真实交付与接收登记**，非生产部署授权，非生产准入取得 |
| 总门禁状态 | **BLOCKED_AUTHORIZATION** |
| 当前真实证据数量 | **0**（`NO_EXTERNAL_EVIDENCE_RECEIVED`） |

> **铁律**：本表只登记**真实状态**。不代填、不代签、不伪造。**不得把缺少材料的记录标成 `RECEIVED`**。
> 不得生成伪造的 OAR、EV JSON、签名、公钥或外部运行记录。没有真实材料时保持 `NOT_PROVIDED`。
> 本表不改变生产准入状态（`BLOCKED_AUTHORIZATION`），不因 CI 通过而解除任何独立性状态。

---

## 一、状态语义（与 R1/R2 台账一致）

| 状态 | 含义 |
|---|---|
| **NOT_REQUESTED** | 尚未提出交付请求 |
| **REQUESTED** | 已提出交付请求（已发送/已列入请求包），等待处理 |
| **NOT_PROVIDED** | 尚未收到任何材料（无任何提交） |
| **RECEIVED** | 已收到材料，尚未验证 |
| **UNDER_REVIEW** | 正在独立复核（复核人资格已确认） |
| **ACCEPTED** | 真实材料通过正式验收（仅此状态可参与 PASS 判定） |
| **BLOCKED** | 存在明确阻断条件（未授权、签名无效、时间无效、scope 错误等） |
| **NOT_VERIFIED** | 尚无足够证据证明真实环境状态（n8n/Compose/生产环境） |
| **INDEPENDENCE_NOT_VERIFIED** | 岗位或人员独立性尚未验证（不得进入 ACCEPTED / PASS） |
| **INDEPENDENT_ACCEPTOR_NOT_ASSIGNED** | 独立接受/批准角色尚未指定，或接受方与提供方重叠（不得进入 ACCEPTED / PASS） |

---

## 二、交付状态总览（B-01 ~ B-10）

> 当前**未向任何外部责任人发送请求**（仅准备请求包），故请求状态为 `NOT_REQUESTED`；
> 真实材料状态为 `NOT_PROVIDED` / `BLOCKED` / `NOT_VERIFIED`（见各项）。

| 项 | 请求状态 | 实际接收状态 | 材料提供方 | 独立复核岗位 | 独立接受/批准岗位 | 责任人已确认？ | 具备接收条件？ | 阻断原因 |
|---|---|---|---|---|---|---|---|---|
| B-01 外部可信公钥 | NOT_REQUESTED | NOT_PROVIDED | 外部可信密钥管理方 | INDEPENDENT_REVIEWER_NOT_ASSIGNED | 项目负责人 | 否（UNASSIGNED） | 否 | 无受信任公钥（fail-closed）；独立复核人未指定 |
| B-02 OAR-4 | NOT_REQUESTED | BLOCKED | OPS（提交） | DBO（人员层待确认） | SO | 否（UNASSIGNED） | 否 | 无 EV-EXT-01/02/03 证据；无批准；无签名；人员层独立性待确认 |
| B-03 OAR-5 | NOT_REQUESTED | BLOCKED | OPS + DBO（提交） | INDEPENDENT_REVIEWER_NOT_ASSIGNED | SO | 否（UNASSIGNED） | 否 | 无 EV-EXT-04/05 证据；无批准；无签名；独立复核人未指定 |
| B-04 OAR-6 | NOT_REQUESTED | BLOCKED | SO + DBO（提交） | INDEPENDENT_REVIEWER_NOT_ASSIGNED | 项目负责人 | 否（UNASSIGNED） | 否 | 无 EV-EXT-06/07 证据；无批准；无签名；独立复核人未指定 |
| B-05 EV-EXT-01~07 | NOT_REQUESTED | NOT_PROVIDED（全部 7 项） | OPS / SO / DBO | 逐项（见 §三） | SO（01~05）/ INDEPENDENT_ACCEPTOR_NOT_ASSIGNED（06/07） | 否（UNASSIGNED） | 否 | 无任何原始外部证据；复核人/接受角色未指定；人员层待确认 |
| B-06 PostgreSQL RLS | NOT_REQUESTED | BLOCKED | 实施 DBO | SO（人员层待确认） | 项目负责人（独立批准） | 否（UNASSIGNED） | 否 | 未授权；无 OAR-4/6 证据；未创建 bage_ro_audit |
| B-07 bage_ro_audit | NOT_REQUESTED | BLOCKED | 实施 DBO | SO（人员层待确认） | 项目负责人（独立批准） | 否（UNASSIGNED） | 否 | 未授权；无 OAR-6 证据 |
| B-08 n8n 真实部署 | NOT_REQUESTED | NOT_VERIFIED | 部署 OPS | SO（人员层待确认） | 项目负责人（批准部署） | 否（UNASSIGNED） | 否 | 真实生产环境未部署；n8n 未真实运行；人员层独立性待确认 |
| B-09 Compose 真实运行 | NOT_REQUESTED | NOT_VERIFIED | 部署 OPS | SO（人员层待确认） | 项目负责人（批准部署） | 否（UNASSIGNED） | 否 | 真实生产环境未部署验证；人员层独立性待确认 |
| B-10 生产环境/Secrets/域名/TLS/DB/Redis | NOT_REQUESTED | NOT_VERIFIED | 部署 OPS | SO（人员层待确认） | 项目负责人（批准部署） | 否（UNASSIGNED） | 否 | 真实生产环境未部署验证；人员层独立性待确认 |

**下一项可执行动作（当前无外部证据阶段）**

| 项 | 下一项可执行动作 |
|---|---|
| B-01 | 负责人指定外部可信密钥管理方并发出《外部可信公钥申请》；指定独立复核方并完成资格确认 |
| B-02 | OPS 提交 EV-EXT-01/02/03；确认 DBO 非提交人 OPS 同一人；SO 批准 DEC-OAR4 |
| B-03 | OPS+DBO 提交 EV-EXT-04/05；指定独立复核人；SO 批准 DEC-OAR5 |
| B-04 | SO+DBO 提交 EV-EXT-06/07；指定独立复核人；负责人批准 DEC-OAR6 |
| B-05 | 收集原始外部证据；逐项指定独立复核人；EV-EXT-06/07 需治理层指定独立接受角色 |
| B-06 | 先完成 B-01/B-02/B-04/B-05；负责人单独授权 RLS 启用（本轮不执行） |
| B-07 | 先完成 B-01/B-04/B-05；负责人单独授权创建（本轮不执行） |
| B-08/B-09/B-10 | 负责人授权生产部署；OPS 部署；确认验收人 SO 非部署人 OPS 同一人；SO 验收（本轮不执行） |

---

## 三、EV-EXT-01 ~ 07 分项登记

| Evidence ID | 关联编号 | 请求状态 | 实际接收状态 | 原始来源 | 接收时间 | 文件完整性校验 | 签名验证状态 | Reviewer 资格状态 | Approver 资格状态 | 阻断原因 |
|---|---|---|---|---|---|---|---|---|---|---|
| EV-EXT-01 | B-05 | NOT_REQUESTED | NOT_PROVIDED | 无 | 无 | 无 | 未验证 | DBO（人员层待确认 / INDEPENDENCE_NOT_VERIFIED） | SO（接受方，待资格确认） | 无原始材料；独立性待确认 |
| EV-EXT-02 | B-05 | NOT_REQUESTED | NOT_PROVIDED | 无 | 无 | 无 | 未验证 | DBO（人员层待确认 / INDEPENDENCE_NOT_VERIFIED） | SO | 无原始材料；独立性待确认 |
| EV-EXT-03 | B-05 | NOT_REQUESTED | NOT_PROVIDED | 无 | 无 | 无 | 未验证 | DBO（人员层待确认 / INDEPENDENCE_NOT_VERIFIED） | SO | 无原始材料；独立性待确认 |
| EV-EXT-04 | B-05 | NOT_REQUESTED | NOT_PROVIDED | 无 | 无 | 无 | 未验证 | INDEPENDENT_REVIEWER_NOT_ASSIGNED（R1） | SO | 无原始材料；独立复核人未指定 |
| EV-EXT-05 | B-05 | NOT_REQUESTED | NOT_PROVIDED | 无 | 无 | 无 | 未验证 | INDEPENDENT_REVIEWER_NOT_ASSIGNED（R1） | SO | 无原始材料；独立复核人未指定 |
| EV-EXT-06 | B-05 | NOT_REQUESTED | NOT_PROVIDED | 无 | 无 | 无 | 未验证 | INDEPENDENT_REVIEWER_NOT_ASSIGNED（R1） | INDEPENDENT_ACCEPTOR_NOT_ASSIGNED（R2） | 无原始材料；复核人未指定；独立接受角色未指定 |
| EV-EXT-07 | B-05 | NOT_REQUESTED | NOT_PROVIDED | 无 | 无 | 无 | 未验证 | INDEPENDENT_REVIEWER_NOT_ASSIGNED（R1） | INDEPENDENT_ACCEPTOR_NOT_ASSIGNED（R2） | 无原始材料；复核人未指定；独立接受角色未指定 |

> 每项的「下一项可执行动作」：收集真实原始外部证据 → 指定独立复核人（不得与提供方岗位重叠、不得同一人）并完成资格确认 → 独立复核 → 正式接受（06/07 需治理层指定独立接受角色）→ 外部私钥签名 → 交付 `.json` + `.sig`。

---

## 四、登记规则

1. **无材料不登记为 RECEIVED**：只有真实收到材料（有原始来源、可追溯）才可改为 `RECEIVED`。
2. **接收时间**：仅在真实收到材料时填写（UTC ISO 8601）；未收到时留 `无`。
3. **文件完整性校验**：仅在真实收到材料后填写（SHA-256 等）；未收到时留 `无`。
4. **签名验证状态**：由 `scripts/m35_preflight.sh` 的真实验签结果决定；未收到材料时为 `未验证`。
5. **Reviewer / Approver 资格状态**：按 R1/R2 规则判定；未指定/未验证/冲突时不得进入 ACCEPTED 或 PASS。
6. **阻断原因**：必须保留；下一步动作必须明确。
7. **门禁重新评估**：仅在真实证据齐全并经独立复核+正式接受后，由项目负责人重新运行 preflight。

---

## 五、当前结论

| 项 | 值 |
|---|---|
| 已准备请求材料 | 是（见 `docs/releases/P4_M35_EXTERNAL_EVIDENCE_DELIVERY_001_REPORT.md` 请求包） |
| 实际收到真实证据数量 | **0** |
| 验签结果 | 无真实证据可验（`docs/ops/evidence/` 不存在） |
| 角色独立性结果 | 未指定/未验证（INDEPENDENT_REVIEWER_NOT_ASSIGNED / INDEPENDENCE_NOT_VERIFIED / INDEPENDENT_ACCEPTOR_NOT_ASSIGNED） |
| 生产准入状态 | **BLOCKED_AUTHORIZATION** |
| 是否满足下一阶段条件 | **否**（无真实外部证据、无受信任公钥、无正式审批） |

**`NO_EXTERNAL_EVIDENCE_RECEIVED`** —— 本轮未收到任何真实外部证据，工程准备完成不代表生产准入完成。
