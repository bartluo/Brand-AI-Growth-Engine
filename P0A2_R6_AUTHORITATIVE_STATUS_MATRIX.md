# P0A2_R6_AUTHORITATIVE_STATUS_MATRIX.md

**阶段**：P0-A.2-R6 Pre-Implementation Governance
**日期**：2026-12-05
**性质**：权威状态矩阵（单一可信来源）

---

## 一、Git 基线

```
HEAD = 45b773ba0f0733ca12df2576ddf35191796b83b6
branch = master
staged = 0
生产就绪状态 = PRODUCTION_NOT_READY
```

## 二、五份输入文件核实

| # | 文件 | 真实存在 | 路径 |
|---|---|---|---|
| 1 | SYSTEM_IDENTITY_INVENTORY.md | ✅ | `backend/app/worker/queue.py` 路径正确 |
| 2 | THREAT_MODEL.md | ✅ | 21 项威胁 |
| 3 | SYSTEM_IDENTITY_DESIGN.md | ✅ | R6 补充后 ~380 行 |
| 4 | FINAL_DESIGN_REVIEW.md (R5) | ✅ | 历史记录 |
| 5 | DESIGN_REVISION_CLOSEOUT.md | ✅ | R6 同步后 |
| — | FINAL_DESIGN_REVIEW_R6.md | ✅ | 本轮新增（R6 核心交付） |

### 未找到文件（NOT_FOUND）

| 文件 | 状态 |
|---|---|
| Implementation Plan | NOT_FOUND |
| Final Report | NOT_FOUND |
| 业务授权矩阵 | NOT_FOUND |
| Pipeline 设计文档 | NOT_FOUND（仅有源码） |
| DB 迁移授权记录 | NOT_FOUND |
| 安全审批记录 | NOT_FOUND |
| 既有决策记录 | NOT_FOUND |

## 三、FC-1 ~ FC-21 冻结状态（唯一可信来源）

| FC | 定义 | 状态 | 证据 |
|---|---|---|---|
| FC-1 | Ed25519 非对称签名方案 | ✅ | DESIGN C2 |
| FC-2 | 凭证字段和签名规范 | ✅ | 21 签名字段 + RFC 8785 JCS |
| FC-3 | Scope 默认拒绝规则 | ✅ | ScopeGrant 结构化 + None/空拒绝 |
| FC-4 | Operation 三者交集执行 | ✅ | cred_ops ∩ requested ∩ worker_ops |
| FC-5 | 8 状态状态机 | ✅ | DESIGN L251-265 完整转换表 |
| FC-6 | Nonce + 重放防护 | ⚠️ **DESIGN_GAP** | nonce SETNX 明确，但 Redis 丢失恢复未细化 |
| FC-7 | Fencing token | ⚠️ **DESIGN_GAP** | fencing_version 单调递增设计，但 Pipeline 下游接口未设计 |
| FC-8 | 密钥架构 | ⚠️ **NOT_AUTHORIZED** | A=实验 / B=生产目标(中期) / C=生产目标(长期) — 未审批 |
| FC-9 | 审计模型 | ⚠️ **部分满足** | 审计三级失败策略已设计，但 DB 模型未创建 |
| FC-10 | DESIGN_GAP 清单完整 | ✅ | DG-01~DG-15 共 15 项 |
| FC-11 | Pipeline 业务幂等 | **❌ UNKNOWN** | 源码调查：knowledge DB 幂等但外部 embedding 每次消耗；其余 4 个 Pipeline DB 非幂等 + 外部副作用；5 类业务需求全部未确认 |
| FC-12 | 原子领取事务细节 | **❌ DESIGN_GAP** | 事务隔离级别/锁粒度/索引未明确 |
| FC-13 | 五类任务业务需求 | **❌ UNKNOWN** | 全部业务需求待确认 |
| FC-14 | 密钥方案审批 | **❌ NOT_AUTHORIZED** | 安全审批未完成 |
| FC-15 | DB 迁移授权 | **❌ NOT_AUTHORIZED** | 部署审批未完成 |
| FC-16 | Canonical Serialization | ✅ | RFC 8785 JCS |
| FC-17 | ScopeGrant 结构化模型 | ✅ | mode/values/approval_id |
| FC-18 | fencing_version 单调递增 | ✅ | 否决 UUID，改为整数单调递增 |
| FC-19 | Pipeline 下游 fencing 接口 | **❌ DESIGN_GAP** | 需各 Pipeline 确认接口变更 |
| FC-20 | 密钥生命周期 | **❌ DESIGN_GAP** | key_id 轮换 + 审批生命周期 |
| FC-21 | Redis ↔ DB Outbox 模式 | **❌ DESIGN_GAP** | 跨系统一致性方案未细化 |

### FC 冻结条件统计

| 状态 | FC 编号 | 数量 |
|---|---|---|
| ✅ 满足 | FC-1/2/3/4/5/10/16/17/18 | 9 |
| ⚠️ DESIGN_GAP | FC-6/7/9/12/19/20/21 | 7 |
| ❌ NOT_AUTHORIZED | FC-8/14/15 | 3 |
| ❌ UNKNOWN | FC-11/13 | 2 |
| **总计** | **FC-1 ~ FC-21** | **21** |

## 四、DESIGN_GAP 编号矩阵（唯一可信来源）

| # | 缺口 | 对应 FC | 状态 | 类别 |
|---|---|---|---|---|
| DG-01 | Pipeline 业务幂等性 | FC-11 | **UNKNOWN** | 业务责任 |
| DG-02 | 原子领取事务隔离级别/锁粒度 | FC-12 | DESIGN_GAP | 技术设计 |
| DG-03 | Redis → DB Outbox 模式 | FC-21 | DESIGN_GAP | 技术设计 |
| DG-04 | Redis 丢失 nonce 后 DB 恢复 | FC-6 | DESIGN_GAP | 技术设计 |
| DG-05 | 审计写入失败策略 | — | ✅ **已解决**（R6 补充三级） | 技术设计 |
| DG-06 | 任务状态不一致 DB 修复 | FC-21 | DESIGN_GAP | 技术设计 |
| DG-07 | fencing token 下游接口变更 | FC-19 | DESIGN_GAP | 技术设计 |
| DG-08 | 5 类任务 system 身份需求 | FC-13 | **UNKNOWN** | 业务 |
| DG-09 | 密钥管理方案 B 或 C | FC-14 | **NOT_AUTHORIZED** | 审批 |
| DG-10 | DB 迁移授权 | FC-15 | **NOT_AUTHORIZED** | 审批 |
| DG-11 | arq 0.26.1 重试时 arq_job_id 稳定性 | — | **UNKNOWN**（技术验证） | 技术验证 |
| DG-12 | canonical_fields 严格一致性 + 未知字段拒绝 | FC-2 | ✅ **已设计**（RFC 8785） | 技术设计 |
| DG-13 | ScopeGrant 结构化模型 | FC-3 | ✅ **已设计** | 技术设计 |
| DG-14 | fencing_version 单调递增 + 下游 DB 条件写入 | FC-7 | ✅ **已设计** | 技术设计 |
| DG-15 | 密钥注册 + 公钥版本 + 审批生命周期 | FC-20 | DESIGN_GAP | 技术设计 |

## 五、Threat Model 风险统计（四处一致）

| 等级 | 数量 |
|---|---|
| Critical | 3 |
| High | 4 |
| Medium | 8 |
| Low | 6 |
| **Total** | **21** |

### 四处一致性确认

| 文档 | Medium | Total | 一致 |
|---|---|---|---|
| Threat Model 正文 | 8 | 21 | ✅ |
| DESIGN_GAP 矩阵（本文件） | 8 | 21 | ✅ |
| Final Design Review R6 | 8 | 21 | ✅ |
| Closeout | 8 | 21 | ✅ |

### 六项 NOT_VERIFIED 威胁（保持正确）

TH-04 / TH-06 / TH-07 / TH-08 / TH-10 / TH-15 — 源码级防护存在但未真实 Worker 端到端执行。

## 六、Pipeline 业务幂等性（FC-11）

| Pipeline | DB 幂等 | 外部副作用 | 重试风险 | 证据等级 |
|---|---|---|---|---|
| knowledge | ✅ delete+rebuild | embedding API 每次消耗配额 | 配额重复消耗 | FACT |
| audits | ❌ 直接 add WebsitePage | HTTP 抓取目标网站多次 | 重复 WebsitePage + 目标网站多次被抓 | FACT |
| content_factory | ❌ 直接覆盖 + snapshot 每次 add | LLM API 每次消耗配额 | LLM 配额重复消耗 | FACT |
| ai_visibility | ❌ 循环 add AITestResult/Citation | LLM API + 文件写 | 重复 Result + Citation + 配额 + 文件 | FACT |
| growth | ❌ 直接 add TaskLog | 工具调用（待确认） | 重复 TaskLog | FACT |

**统一结论**：Pipeline 业务幂等性 **UNKNOWN**（业务模块责任，Worker 层不覆盖）。

## 七、密钥架构与 DB 迁移审批

| 审批项 | 状态 |
|---|---|
| Ed25519 密钥方案（B 或 C） | **SECURITY_APPROVAL_REQUIRED** |
| DB 迁移授权（4 张 system_identity 表） | **DB_MIGRATION_AUTHORIZATION_NOT_GRANTED** |
| PostgreSQL 密码恢复 | **UNKNOWN**（未尝试） |

## 八、最终权威状态

| 事项 | 状态 |
|---|---|
| SYSTEM_IDENTITY_NOT_ESTABLISHED | ✅ 保持 |
| OAR_GATE_1_BLOCKED | ✅ 保持 |
| PRODUCTION_NOT_READY | ✅ 保持 |
| P0_A3_NOT_AUTHORIZED | ✅ 保持 |
| DESIGN_NOT_FROZEN | ✅ 保持（FC-6~15/19~21 未满足） |
| Pipeline 幂等性 | UNKNOWN |
| 五类任务需求 | UNKNOWN × 5 |
| 密钥审批 | NOT_AUTHORIZED |
| DB 迁移 | NOT_AUTHORIZED |
| 安全关键 DESIGN_GAP | 7 项待细化 |

---

**本文件为 FC-1~FC-21 和 DESIGN_GAP 01~15 的唯一可信来源。任何不一致以本文件为准。**
