# Stage 17 / RBAC P1 / Phase 2.14 — Baseline Audit

---

## Git 四元组（所有治理文档的唯一基线锚点）

| 锚点 | 值 | 性质 |
|---|---|---|
| **PREVIOUS_HEAD** | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` | Phase 2.13 提交，本轮工作起点 |
| **AUDIT_HEAD** | `bba76ed7b8d9943100b54a83efa0ef31fcdba397` | Phase 2.14 审计时 HEAD 与 PREVIOUS_HEAD 一致 |
| **REMOTE_MASTER_HEAD** | `bba76ed`（短哈希） | 本地与远程一致，无未推送提交 |
| **SOURCE_INVESTIGATION_BASELINE** | `3196152` | auth 模块最后变更 commit |

---

## 本地工作树状态

**验证方式**：`git status --short`

**验证结果**：干净——Phase 2.14 只修改了 `generate_pairs.py`（修正 Phase 2.13 的硬编码 RELATED 错误）+ 新建 5 份 Phase 2.14 治理文档。本轮操作不触碰 `backend/` 下任何 Python 源码。

**本轮变更清单**：
- 修改：`generate_pairs.py`（Phase 2.14 修正版，清除 5 组 Register 未声明的硬编码 RELATED）
- 新建：本文档 + 文档 2~5（共 5 份治理文档）

---

## Auth 模块源码未变确认

**事实来源**：auth 模块最后变更 commit = `3196152`，早于 PREVIOUS_HEAD（`bba76ed`）。自 Phase 2.6 创建 `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md`（85 行）后，auth 模块源码**没有任何修改**。

**影响**：业务决策 Register 的权威源码位置（§三 关联矩阵、§四 阻塞链）在本轮审计时仍指向同一组代码文件，源码行号引用有效。

---

## 权威源文件

| 文件 | 行数 | 状态 |
|---|---|---|
| `STAGE_17_RBAC_P1_PHASE2_BUSINESS_DECISION_REGISTER.md` | 85 行 | Phase 2.6 创建后无变更 |

Register 关键结构：
- §三 关联矩阵（L46~56）—— 实际只有 **7 行**数据
- §四 阻塞链（L60~68）—— 只有 **4 条边**（ASCII 图）
- 没有 RBAC-D2, D3, D4, D5, APIKEY-D2, APIKEY-D10 的独立关联声明行

---

## Phase 2.13 vs 2.14 核心差异一览

| 维度 | Phase 2.13（错误版本） | Phase 2.14（修正版本） |
|---|---|---|
| RELATED 对数 | 声称 7 组 | 实际 Register 只声明 2 组 |
| 硬编码来源 | 5 组 RELATED 由 generate_pairs.py 自行硬编码，Register 无对应行 | 所有 RELATED 从 Register §三 关联矩阵提取，有行号可追溯 |
| RBAC-D5 标记 | 错误标记为 RELATED（D5 与谁的 RELATED？Phase 2.13 声称 D5↔D7） | Register 没有 D5 的关联矩阵行 → RBAC-D5 与 D7 为 UNCLASSIFIED_PENDING_CONFIRMATION |
| 证据行号 | 引用 Register 不存在的行（如 "L47: RBAC-D2 \| RBAC-D1, RBAC-D3" — Register §三表格从 L46 开始只有 7 行数据） | 严格引用 Register 实际存在的 L50~L56（关联矩阵）和 L63~L67（阻塞链） |
| ORGANIZATION_ALL_SOURCE_SECURITY_AUDIT 错误 | 声称 "Service 层无 creator 参数" | 实际 `api_key_service.py` L52 有 `created_by: uuid.UUID \| None`，但确实没有 AuthContext 和逐品牌权限校验 |
| 统计基础 | RELATED=7, UNCLASSIFIED=? | PREREQUISITE=4, RELATED=2, UNCLASSIFIED_PENDING_CONFIRMATION=9, NO_DECLARED_RELATIONSHIP=76, 覆盖 91/91 |

---

## 本轮治理范围

**事实类型标注**：
- `SOURCE_FACT`：从权威 Register 原文直接摘录，有行号可追溯
- `DERIVED_RESULT`：由 Phase 2.14 generate_pairs.py 分类逻辑产生
- `BUSINESS_DECISION_PENDING`：需业务负责人签署确认，当前保持默认值

### 固定最终状态（本轮不修改）

| 状态项 | 值 | 性质 |
|---|---|---|
| RBAC_D7_SCOPE | AMBIGUOUS_PENDING_CONFIRMATION | BUSINESS_DECISION_PENDING |
| D7_BUSINESS_DECISION | NOT_SIGNED | BUSINESS_DECISION_PENDING |
| ORGANIZATION_ALL_SECURITY_STATUS | NOT_PROVEN | SOURCE_FACT（api_key_service.py L52 有 created_by 但无 AuthContext） |
| I2_FAIL_CLOSED_STATUS | NOT_ENFORCED | SOURCE_FACT |
| TEST_EXECUTED | NOT_RUN | SOURCE_FACT（本轮未执行任何 backend 测试） |
| IMPLEMENTATION_AUTHORIZATION | NOT_AUTHORIZED | BUSINESS_DECISION_PENDING |

---

## 执行声明

- **Git HEAD**: `bba76ed7b8d9943100b54a83efa0ef31fcdba397`
- **源码变更数**: 0（未修改 backend/ 下任何 Python 源码；仅修改 generate_pairs.py 治理辅助脚本）
- **测试执行**: NOT_RUN
- **业务签署**: 不执行（所有 BUSINESS_DECISION_PENDING 项保持未决）
- **文档生成时间戳**: 2026-12-06
