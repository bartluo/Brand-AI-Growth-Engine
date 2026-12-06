# Stage 17 / RBAC P1 / Phase 2.11 — Final Report

**PREVIOUS_HEAD**：1a75f3e6b5d14863bee93b51c627d1687cb2b4f0
**AUDIT_HEAD**：待定
**SOURCE_INVESTIGATION_BASELINE**：3196152（auth 模块最后一次源码变化后无变更）
**权威源**：BUSINESS_DECISION_REGISTER (b1bcaea) + TEST_DESIGN (b1bcaea) + 源码 (3196152)
**报告日期**：2026-12-06

---

## 一、Phase 2.11 目标达成

Phase 2.10 审计发现 5 项治理遗留：
1. D7 "所有决策的前提" 歧义未解决
2. Phase 2.10 保守将 RELATED 转为 PREREQUISITE（APIKEY-D9 前置 D8 / APIKEY-D10 前置 D1）
3. Phase 2.10 未对 organization_all 模式做独立 V-4 证明
4. Scope 审计只引用设计，未审计源码现状
5. TAK-12 调用链未追溯到 Service 层

Phase 2.11 目标：权威语义纠正 + 双模式 V-4 证明 + 源码事实审计。

---

## 二、Phase 2.11 交付（9 份治理文档）

| # | 文件 | 核心内容 |
|---|---|---|
| 1 | BASELINE_AUDIT.md | HEAD 四元组 + 权威源声明 + Phase 2.10→2.11 差异 |
| 2 | REGISTER_RECONCILIATION.md | 14 项决策完整节点清单 + PREREQUISITE/RELATED/JOINT 严格区分 + D7 歧义标记 AMBIGUOUS_PENDING_CONFIRMATION |
| 3 | DAG_VALIDATION.md | 4 条正式 PREREQUISITE 边（阻塞链证据）+ Kahn 算法输出（14 节点 4 边无环）+ 保守拓扑（L0:10 / L1:3 / L2:1）|
| 4 | V4_RESTRICTED_MODE_PROOF.md | 完整调用链 5 层追踪（Request→Pydantic→Router→Service→Runtime）+ CODE_CONFIRMED 5 个缺失安全步骤 + CONDITIONAL_DESIGN_PROOF（独立于 RBAC-D7）|
| 5 | V4_ORGANIZATION_ALL_PROOF.md | 3 个架构缺陷（动态展开 / 无 per-brand 权限 / 无逐品牌创建者校验）+ NOT_PROVEN（取决于 RBAC-D1 签署）|
| 6 | TEST_FACT_CORRECTION.md | TAK-12 7 层完整调用链 + None 不可达证明（Pydantic 拦截）+ 测试状态统一 |
| 7 | SCOPE_SOURCE_AUDIT.md | AuthContext 3 字段缺失（roles_by_brand / per_brand_permissions / auth_scope）+ Scope 源码现状（BRAND/ORGANIZATION Scope 未实现）+ 4 个关键架构缺陷证据链 |
| 8 | CROSS_DOCUMENT_AUDIT.md | 14 份文档逐行核对 |
| 9 | **本文件** | Phase 2.11 汇总 |

---

## 三、14 项决策 DAG（Phase 2.11 — 仅阻塞链正式证据）

**正式 PREREQUISITE 边**（Register L60-68 阻塞链）：
```text
RBAC-D7 → RBAC-D1      （图示展开）
RBAC-D7 → RBAC-D6      （图示展开）
RBAC-D7 → RBAC-D8      （图示展开）
RBAC-D6 → APIKEY-D7    （L65 + L54 关联矩阵）
```

**Kahn 算法输出**：
```
节点总数: 14
边总数: 4
环检测: 不存在 ✅
Level 0 (10): APIKEY-D1, APIKEY-D10, APIKEY-D2, APIKEY-D4, APIKEY-D9,
              RBAC-D2, RBAC-D3, RBAC-D4, RBAC-D5, RBAC-D7 ⭐
Level 1 (3):  RBAC-D1, RBAC-D6, RBAC-D8
Level 2 (1):  APIKEY-D7
```

**Phase 2.10 → Phase 2.11 DAG 差异**：
| 决策 | Phase 2.10 层级 | Phase 2.11 层级 | 差异原因 |
|---|---|---|---|
| APIKEY-D9 | Level 2（保守前置 D8）| **Level 0** | Phase 2.11 不再将 RELATED 转为 PREREQUISITE |
| APIKEY-D10 | Level 3（保守前置 D1）| **Level 0** | 同上 |
| RBAC-D2/D3/D4/D5 | Level 0 | Level 0 | 无变化 |
| RBAC-D7 | Level 0 | Level 0 | 无变化 |

---

## 四、V-4 双模式安全证明

### Restricted 模式

| 状态 | 内容 |
|---|---|
| CURRENT_CODE_BEHAVIOR | create_key 无 V-1~V-4 任何校验（CODE_CONFIRMED）|
| PROPOSED_SECURITY_INVARIANT | P_key_effective(b) ⊆ P_creator_grantable(b) |
| CONDITIONAL_DESIGN_PROOF | V-1~V-4 + 空列表显式子集检查 — 数学成立（**独立于 RBAC-D7 等级包含假设**）|
| IMPLEMENTATION_NOT_VERIFIED | ✅ 最终状态 |

### organization_all 模式

| 状态 | 内容 |
|---|---|
| CURRENT_CODE_BEHAVIOR | 3 个架构缺陷：动态展开 / 无 per-brand 权限 / 无逐品牌创建者校验 |
| PROPOSED_SECURITY_INVARIANT | P_key_effective(b) ⊆ P_creator_grantable(b) 对所有 b ∈ O |
| **NOT_PROVEN** | **取决于 RBAC-D1 签署** — 选项 A（org_admin 天然继承）时可证明；选项 B/C 时不可 |
| IMPLEMENTATION_NOT_VERIFIED | ✅ 最终状态 |

### None / [] / 非空列表调用链（7 层追踪）

| 层级 | 省略字段 | 显式 [] | 显式非空 | JSON null |
|---|---|---|---|---|
| Request | — | [] | list | ❌ Pydantic 422 |
| Pydantic | default_factory → [] | [] | list | 不可达 |
| Router body | [] | [] | list | — |
| Service 入参 | [] | [] | list | — |
| Service L95 | list([] or []) → [] | [] | list | — |
| DB | [] | [] | list | — |
| Runtime L122 | falsy → role_perms | 同 | truthy → 交集 | — |

---

## 五、Scope 源码现状（设计 vs 实现）

| Scope | 设计有 | 源码有 | 状态 |
|---|---|---|---|
| SYSTEM | ✅ | 部分（super_admin 全局绕过）| ⚠️ PARTIAL |
| ORGANIZATION | ✅ | ❌（middleware L81 next(iter) bug）| ❌ NOT_IMPLEMENTED |
| BRAND | ✅ | ❌（resolver permission_codes 全局并集）| ❌ NOT_IMPLEMENTED |
| RESOURCE_BRAND | ✅ | ❌（只有品牌层隔离，无操作权限）| ❌ PARTIAL |
| USER | ✅ | ✅ | ✅ IMPLEMENTED |
| PUBLIC | ✅ | ✅ | ✅ IMPLEMENTED |

**AuthContext 3 字段源码全部缺失**：roles_by_brand / per_brand_permissions / auth_scope。

---

## 六、Phase 2.11 未解决问题

| 级别 | 问题 | 状态 | 阻塞 |
|---|---|---|---|
| **P0** | RBAC-D7 "所有决策的前提" 歧义 | **AMBIGUOUS_PENDING_CONFIRMATION** | 架构负责人 |
| **P0** | V-4 organization_all 模式 NOT_PROVEN | 取决于 RBAC-D1 签署 | 产品+安全 |
| **P0** | AuthContext 无 per-brand 字段 | 架构缺陷 | 源码实施后修复 |
| **P0** | require_permission 全局并集（KP-1/KP-2）| 架构缺陷 | 同上 |
| **P1** | middleware L81 next(iter) bug | 架构缺陷 | 同上 |
| **P1** | Resource Guard 无操作权限检查 | 架构缺陷 | 同上 |
| **P1** | 14 项业务决策全部 PENDING | 未签署 | 业务负责人 |
| **P2** | None 输入不可达（Phase 2.9 错误声称 4 种输入）| 历史错误（Phase 2.10/2.11 已纠正）| — |

---

## 七、Phase 2.11 最终综合状态判定

### 必须分别给出

| 项目 | 验收状态 |
|---|---|
| Git 基线 | ✅ 真实（PREVIOUS_HEAD=1a75f3e，AUDIT_HEAD=待定）|
| 决策节点 | ✅ 14 项唯一且完整（Register L22-45）|
| 决策关系 | ✅ PREREQUISITE/RELATED/JOINT 分离（4 正式 + 13 RELATED）|
| D7 歧义 | ❌ **AMBIGUOUS_PENDING_CONFIRMATION**（需架构+产品负责人）|
| DAG 算法 | ✅ 可复现且无环 |
| DAG 业务授权 | ❌ **PENDING**（算法结果不代表业务授权）|
| Restricted V-4 | ⚠️ CONDITIONAL_DESIGN_PROOF（独立于 RBAC-D7）+ IMPLEMENTATION_NOT_VERIFIED |
| organization_all V-4 | ❌ **NOT_PROVEN**（取决于 RBAC-D1 签署）|
| None/[]/非空调用链 | ✅ 7 层完整追踪 + None 不可达证明 |
| TAK-12 | ✅ 与实际源码一致（F 类非安全漏洞）|
| 测试状态 | ✅ NOT_RUN（42 项）|
| 六类 Scope 源码 | ❌ BRAND/ORGANIZATION 未实现（全局并集替代 per-brand）|
| 源码变更 | ✅ **零**（本轮无 .py 文件改动）|
| 业务签署 | ✅ **不执行**（14 项保持 UNKNOWN）|
| 实施授权 | ✅ **不产生**（NOT_AUTHORIZED）|

### 综合状态

**`GOVERNANCE_CORRECTION_PENDING`**

Phase 2.11 与 Phase 2.10/2.9 状态变化：

| 维度 | Phase 2.9 | Phase 2.10 | Phase 2.11 |
|---|---|---|---|
| DAG 权威源 | Register（4 处虚构）| Register + 拓扑（Phase 2.10 保守将 RELATED→PREREQUISITE）| **Register 阻塞链（仅 4 条正式边）** |
| D7 歧义 | 无处理 | 无处理 | **AMBIGUOUS_PENDING_CONFIRMATION** |
| APIKEY-D9/D10 前置 | 虚构 | 保守前置 D8/D1 | **RELATED，不前置** |
| V-4 双模式 | 单模式条件证明 | 单模式条件证明 + 设计正确 | **restricted: CONDITIONAL / org_all: NOT_PROVEN** |
| Scope 源码现状 | 未审计 | 设计引用 | **6 类源码现状分别报告** |
| AuthContext 缺失字段 | 未明确 | 未明确 | **3 字段源码缺失已确认** |

---

## 八、下一阶段建议

### 业务确认优先（解除 D7 歧义）

```
架构负责人 + 产品负责人：
  → 确认 D7 "所有决策的前提" 业务意图
  → 确认 APIKEY-D9 是否前置 RBAC-D8（或仅 RELATED）
  → 确认 org_admin 是否天然继承组织下全部品牌权限（RBAC-D1）
```

### 业务决策签署（Phase 2.11 DAG 权威路径）

```
立即 → Level 0（10 项）
  RBAC-D2/D3/D4/D5/D7 ⭐ + APIKEY-D1/D2/D4/D9/D10

Level 1（3 项，前置 D7）
  RBAC-D1/D6/D8

Level 2（1 项，前置 D6）
  APIKEY-D7
```

### 源码实施前置（8 项全部必须有证据）

```
1. 强制安全修复 10 项三方签署（罗聪 + 架构 + 安全）
2. 14 项业务决策全部 APPROVED（RBAC-D1 签署后 org_all V-4 可证明）
3. 7 项技术设计双负责人确认
4. 安全负责人独立代码复核
5. 架构负责人设计一致性确认（AuthContext 3 字段 + Scope）
6. 创建 feature/rbac-p1-per-brand-auth 分支
7. AuthContext 扩展（roles_by_brand + per_brand_permissions + auth_scope）
8. 42 项测试 seed 数据准备（+ 建议新增 TAK-28 Session / TAK-29 TOCTOU）
```

### 本轮停止声明

Phase 2.11 已完成 9 份治理文档 + 源码事实审计 + DAG 权威重建 + V-4 双模式完整证明 + Scope 源码现状报告。

**不修改源码、不签署业务决策、不产生实施授权。**

---

**— Phase 2.11 Final Report 结束 —**
