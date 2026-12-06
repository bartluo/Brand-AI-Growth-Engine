# OAR-4 OPS 正式证据提交通知 — 生产数据库网络入口与连接路径

| 项 | 值 |
|---|---|
| 通知编号 | REQ-OAR4 |
| 阶段来源 | Stage 17 / T4 / P3 / Phase 3D.3B.10（前序 3D.3B.9） |
| 提交对象 | **OPS（运维责任角色）**；SO 知情并审核 |
| 关联 OAR | OAR-4 生产 / 只读副本 / 灾备 PostgreSQL 网络入口 |
| 关联证据 | EV-EXT-01、EV-EXT-02、EV-EXT-03 |
| 关联决策 | DEC-OAR4 |
| 关联门禁 | Gate 1（当前 **BLOCKED**） |
| 当前 OAR 状态 | EVIDENCE_REQUIRED |
| 基线 | branch `master` / HEAD `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 通知日期 | 2026-12-05 |

> 本通知是正式证据请求，不是技术建议。OPS 提交的材料须真实、可追溯、可核验。仓库静态调查已穷尽（见 3B.9 报告 EV-REPO-01~04），但仓库证据**不能代替实际部署环境与云平台证据**。搜不到不等于不存在。

---

## 0. 保密红线（提交前必读）

- 本通知**不要求、也禁止**在普通文档中填写真实密码、连接串中的 Secret 部分、私钥、证书私钥、Token。
- 主机名如属敏感信息，可使用**稳定脱敏标识**（如 `PG-PROD-PRIMARY-01`），但须能在受控环境中与真实实例一一对应，并保留足以判断入口唯一性与网络范围的信息。
- 证据中如必须引用 Secret，只写 Secret 的**名称/标识与管理系统位置**，不写值。
- 脱敏不合格的材料将按审核规则判 **REJECTED**，退回重做。

---

## A1. PostgreSQL 实例清单（对应 EV-EXT-01）

请逐实例填写，至少覆盖：Production 主库、Production Read Replica、DR（灾备）、Backup/Restore 临时库；如实际无某类实例，须显式写"无"并说明核验依据，不得留空。

| 字段 | 实例 1 | 实例 2 | 实例 3 | 实例 … |
|---|---|---|---|---|
| 实例唯一标识（脱敏） | PENDING | PENDING | PENDING | PENDING |
| 环境（Production / Read Replica / DR / Backup Restore） | PENDING | PENDING | PENDING | PENDING |
| PostgreSQL 主版本 | PENDING | PENDING | PENDING | PENDING |
| 逻辑数据库名称 | PENDING | PENDING | PENDING | PENDING |
| 角色（主库 / 只读副本 / 灾备） | PENDING | PENDING | PENDING | PENDING |
| 所属网络区域 | PENDING | PENDING | PENDING | PENDING |
| 责任团队 | PENDING | PENDING | PENDING | PENDING |
| 证据来源（云控制台/IaC/配置项编号） | PENDING | PENDING | PENDING | PENDING |
| 最后核验日期 | PENDING | PENDING | PENDING | PENDING |

---

## A2. 网络入口（对应 EV-EXT-02）

逐实例说明全部可达路径，包括但不限于表内各项。任何一项如不存在，须写"无（已核验，依据：___）"，不得仅写"未发现"。

| 字段 | 实例 1 | 实例 2 | 实例 … |
|---|---|---|---|
| DNS 或脱敏主机标识 | PENDING | PENDING | PENDING |
| 端口 | PENDING | PENDING | PENDING |
| 网络区域 | PENDING | PENDING | PENDING |
| 是否公网暴露（是/否 + 依据） | PENDING | PENDING | PENDING |
| 安全组规则摘要（入站来源/端口/动作） | PENDING | PENDING | PENDING |
| 防火墙规则摘要 | PENDING | PENDING | PENDING |
| 来源地址白名单策略 | PENDING | PENDING | PENDING |
| SSH 隧道（是否允许 + 路径） | PENDING | PENDING | PENDING |
| 跳板机 / Bastion（标识 + 路径） | PENDING | PENDING | PENDING |
| VPN（类型 + 接入范围） | PENDING | PENDING | PENDING |
| 端口转发（本地/远程，标识） | PENDING | PENDING | PENDING |
| 其他可访问路径 | PENDING | PENDING | PENDING |

---

## A3. 配置覆盖链（对应 EV-EXT-03）

请说明应用与迁移连接参数在真实部署中的完整来源与覆盖关系。仓库已证应用与 Alembic 共用单一 `DATABASE_URL`（3B.9 EV-REPO-02），故任何部署期覆盖都会同时影响二者，须重点说明。

| # | 问题 | OPS 答复 |
|---|---|---|
| 1 | `POSTGRES_HOST` 是否由部署平台注入？来源是？ | PENDING |
| 2 | `DATABASE_URL` 是否存在覆盖？由谁/在何层覆盖？ | PENDING |
| 3 | 是否有 Secret Manager 动态注入连接参数？（系统类型，不含值） | PENDING |
| 4 | 是否存在 Helm / Terraform / Ansible 等 IaC 覆盖？给出配置项/版本标识 | PENDING |
| 5 | 是否有独立灾备连接配置？ | PENDING |
| 6 | 是否存在运维人员手工覆盖连接地址的流程？如何留痕？ | PENDING |

---

## A4. 完整性声明（对应 EV-EXT-03，逐项必答）

请逐项回答 **是 / 否 + 可核验证据标识**。第 7 项不得仅回答"未发现"，必须给出支持"无其他入口"结论的证据（如安全组全量导出编号、网络资产清单版本、IaC 全量资源清单等）。

| # | 完整性问题 | 答复 | 证据标识 |
|---|---|---|---|
| 1 | 是否枚举全部生产 PostgreSQL 实例？ | PENDING | PENDING |
| 2 | 是否包含所有只读副本？ | PENDING | PENDING |
| 3 | 是否包含所有灾备实例？ | PENDING | PENDING |
| 4 | 是否包含备份恢复环境？ | PENDING | PENDING |
| 5 | 是否包含 SSH 隧道和跳板机接入？ | PENDING | PENDING |
| 6 | 是否包含 VPN 和端口转发？ | PENDING | PENDING |
| 7 | 是否确认不存在其他未登记入口？（须证据，不接受"未发现"） | PENDING | PENDING |

---

## A5. OPS 签署区

> 未填写内容一律保持 `PENDING`。Trae 不得代填、代签。

| 字段 | 内容 |
|---|---|
| 提交人（角色/内部责任标识，勿填无关个人隐私） | PENDING |
| 责任团队 | PENDING |
| 复核人 | PENDING |
| 证据日期 | PENDING |
| 证据版本 | PENDING |
| 完整性声明（对应 A4 第 7 项的正式确认） | PENDING |
| OPS 意见 | PENDING |
| SO 审核意见 | PENDING |
| 最终状态（NOT_PROVIDED / RECEIVED / UNDER_REVIEW / ACCEPTED / REJECTED） | NOT_PROVIDED |

---

## 审核标准（提交后由 SO/审核方执行）

- 材料完整、来源可核实、脱敏合格、能支持所声明事实 → 进入 `UNDER_REVIEW`，通过后 `ACCEPTED`。
- 材料不完整、来源无法核实、脱敏不合格、或不能支持所声明事实 → `REJECTED`，退回并注明缺口。
- `RECEIVED` 仅表示收到，**不得自动视为 ACCEPTED**。
- 任一关键入口仍 UNKNOWN，OAR-4 保持 EVIDENCE_REQUIRED / BLOCKED，Gate 1 不通过。
