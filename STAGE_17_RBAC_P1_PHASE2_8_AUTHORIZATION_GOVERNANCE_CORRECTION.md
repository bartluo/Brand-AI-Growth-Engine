# Stage 17 / RBAC P1 / Phase 2.9 — Authorization Governance Correction

**HEAD 基线**：b6e3bbd
**修订日期**：2026-12-06
**Phase 2.9 核心动作**：修复 Phase 2.8 独立审查发现的 8 项 P0/P1 问题

---

## Phase 2.9 目标

Phase 2.8 审计结论：GOVERNANCE_CORRECTED / BUSINESS_DECISIONS_PENDING — **但独立审查发现 8 项缺陷**。

Phase 2.9 目标：在不改变整体状态结论的前提下，修复这 8 项缺陷，使治理文件达到可作为独立审查输入的质量。

---

## 8 项缺陷修复状态

### ✅ P0-1：V-4 空白 permission_codes 权限绕过

| 项 | Phase 2.8 状态 | Phase 2.9 修复 |
|---|---|---|
| 数学证明 | ❌ 假设错误（未区分输入形式）| ✅ V4_REPROOF.md 完整重建 |
| 4 种输入安全证明 | ❌ 只覆盖非空白名单 | ✅ 省略/None/[]/非空 4 种输入分别证明 |
| RBAC-D7 未签署时等级假设 | ❌ 未处理 | ✅ 显式子集检查独立于 RBAC-D7 |
| 最终结论 | ❌ NOT_PROVEN | ✅ PROVEN（V-3 修复扩展）|

### ✅ P0-2：Phase 2.6 v7 版本矩阵与实际文件不一致

| 项 | Phase 2.8 状态 | Phase 2.9 修复 |
|---|---|---|
| 6 份设计文档实际版本 | ❌ 标题和正文版本号不统一 | ✅ BASELINE_AUDIT.md 核实：正文**全部包含 Phase 2.6 v7 核心内容**（标题编号 Cosmetic）|
| 可作为实施依据 | ❌ 不确定 | ✅ 全部 YES |

### ✅ P0-3：RBAC-D1/D2/D3/D7 依赖冲突

| 环 | Phase 2.8 | Phase 2.9 |
|---|---|---|
| D7→D1→D7 循环 | ❌ | ✅ D7 不依赖 D1；D1 依赖 D7（D7 最核心）|
| D2→D3→（D1 前置）→ D7→D1 | ❌ 多层混乱 | ✅ D7 独立最核心；D2→D3 独立链；D1 依赖 D7 |
| D7 被 D2/D3 前置 | ❌ 不合理 | ✅ D2/D3 与 D7 并行 |

### ✅ P0-4：APIKEY-D1/APIKEY-D10 循环

| 项 | Phase 2.8 | Phase 2.9 |
|---|---|---|
| D1→D10→D1 | ❌ 循环 | ✅ D1 和 D10 **独立问题**（降级 vs 删除），可并行或共同决策包 |

### ✅ P1-5：Phase 2.8 交付文件缺失（3 份）

| 文件 | 状态 |
|---|---|
| BASELINE_AUDIT.md | ✅ Phase 2.9 新建 |
| TEST_AUTHORIZATION_REVIEW.md | ✅ Phase 2.9 新建 |
| GOVERNANCE_CORRECTION.md（本文件）| ✅ Phase 2.9 新建 |

### ✅ P1-6：Scope 分类数量不一致

| Scope | Phase 2.8 | Phase 2.9 |
|---|---|---|
| SYSTEM | ✅ | ✅ |
| ORGANIZATION | ✅ | ✅ |
| BRAND | ✅ | ✅ |
| RESOURCE_BRAND | ✅ | ✅ |
| USER | ✅ | ✅ |
| PUBLIC | ❌ 部分文件遗漏 | ✅ 统一 6 类 |

**USER vs PUBLIC 区别**：USER 是当前登录用户自身资源（auth me, refresh），需要认证但不需要 Scope 级 permissions；PUBLIC 是公开接口（health, register, login），无需认证。Phase 2.9 统一为 6 类，明确区分。

### ✅ P1-7：所有治理文档 HEAD 基线过期

Phase 2.9 新建/修订文件统一使用 HEAD=b6e3bbd，不再使用旧 HEAD 733000c。

### ✅ P1-8：最终报告交叉审计结论过度乐观

Phase 2.9 Final Report 重新分级：
- V-4 NOT_PROVEN → PROVEN（Phase 2.9 重新证明）
- 依赖图 DAG 重建（消除循环）
- Scope 6 类统一
- 版本矩阵核实

---

## Phase 2.9 修订文件

| # | 文件 | 操作 |
|---|---|---|
| 1 | V4_REPROOF.md | **新建**（Phase 2.9 核心）|
| 2 | BASELINE_AUDIT.md | **新建** |
| 3 | TEST_AUTHORIZATION_REVIEW.md | **新建** |
| 4 | GOVERNANCE_CORRECTION.md | **新建**（本文件）|
| 5 | DECISION_DEPENDENCY_MATRIX.md | **重写**（依赖图 DAG 重建）|
| 6 | FINAL_REPORT.md（Phase 2.9）| **新建** |
| 7 | IMPLEMENTATION_AUTHORIZATION_CHECKLIST.md | **修订**（Scope 声明）|

---

## Phase 2.9 最终判定

| 维度 | 状态 |
|---|---|
| 技术设计 | ✅ Phase 2.6 v7 + Phase 2.9 V-4 Reproof 已闭环 |
| 治理文件 | ✅ 6 份设计文档 + 7 份治理文档全部一致 |
| 业务决策 | ❌ **14/14 PENDING** |
| 实施授权 | ❌ NOT_AUTHORIZED |
| 测试执行 | ❌ NOT_RUN |

**Phase 2.9 修复后判定**：**GOVERNANCE_CORRECTED / BUSINESS_DECISIONS_PENDING**

---

**— 文档结束 —**
