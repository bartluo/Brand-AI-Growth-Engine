# Stage 17 / RBAC P1 / Phase 2.9 — Final Report

**HEAD 基线**：b6e3bbd
**修订日期**：2026-12-06
**Phase 2.9 任务性质**：Phase 2.8 独立审查缺陷纠正

---

## 一、Phase 2.9 目标

Phase 2.8 审计结论：`GOVERNANCE_CORRECTED / BUSINESS_DECISIONS_PENDING`。但独立审查发现 8 项缺陷：
1. V-4 数学证明未覆盖所有输入形式
2. Phase 2.6 v7 版本标记不统一
3. RBAC-D1/D2/D3/D7 循环依赖
4. APIKEY-D1/D10 循环依赖
5. 交付文件缺失（3 份）
6. Scope 分类数量不一致（5 vs 6）
7. HEAD 基线过期
8. 交叉审计结论过度乐观

Phase 2.9 目标：**全部 8 项 P0/P1 修复**，保持整体状态不变（仍是 BUSINESS_DECISIONS_PENDING）。

---

## 二、Phase 2.9 修改清单

| # | 文件 | 操作 | 内容 |
|---|---|---|---|
| 1 | V4_REPROOF.md | **新建** | V-4 4 种输入形式完整数学证明 + APIKEY-D4 重新定义 + V-3 修复扩展 |
| 2 | BASELINE_AUDIT.md | **新建** | Git 基线 + 6 份设计文档 Phase 2.6 v7 内容核实 + 8 项缺陷审计 |
| 3 | DECISION_DEPENDENCY_MATRIX.md | **重写** | DAG 重建：7 级层次结构 + 消除所有循环 + D7 最核心独立 + APIKEY-D1/D10 解耦 |
| 4 | TEST_AUTHORIZATION_REVIEW.md | **新建** | 42 项测试覆盖 V-1~V-4 + KP-1~KP-2 + V-4 Reproof 补充 + 2 项建议测试 |
| 5 | AUTHORIZATION_GOVERNANCE_CORRECTION.md | **新建** | 8 项缺陷修复状态追踪 |
| 6 | Phase 2.9 FINAL_REPORT.md | **本文件** | Phase 2.9 汇总报告 |
| 7 | IMPLEMENTATION_AUTHORIZATION_CHECKLIST.md | **修订** | 第四部分前置条件补充 Phase 2.9 V-4 Reproof 完成 |

---

## 三、V-4 重新证明（Phase 2.9 核心）

Phase 2.8 附录 B 假设 `Key_perms = body.permission_codes ∩ role_perms` 对所有输入成立 — **错误**。空列表时 `if []:` falsy → 回退 `set(role_perms)`（Key 角色全量权限）。

Phase 2.9 V4_REPROOF.md 完整重建：

```text
安全不变量（对所有 4 种输入成立）：

对省略/None/[] 输入：
  Key_perms = _role_permissions(body.role_code)
  由 V-3 扩展显式子集检查：
    if not _role_permissions(body.role_code).issubset(_role_permissions(creator_brand_role)):
        raise HTTPException(400, "...")
  → V-3 修复扩展后自然成立

对非空列表输入：
  Key_perms = set(body.permission_codes) ∩ _role_permissions(body.role_code)
  由 V-4 显式白名单校验 body.permission_codes ⊆ _role_permissions(creator_brand_role)
  → Key_perms ⊆ body.permission_codes ⊆ creator_perms 成立

∴ 对所有 4 种输入：Key_perms ⊆ creator_brand_perms
安全不变量成立 ✅
```

**关键**：证明**独立于 RBAC-D7 等级包含假设**。即使等级高≠权限集合大，显式子集检查仍然有效。

---

## 四、决策依赖图 DAG（Phase 2.9 修复）

```
Level 0（无前置 — 7 项可先行）
  RBAC-D2, D4, D5, D8 + APIKEY-D2, D4, D7

Level 1（Level 0 后 + 独立）
  RBAC-D3（依赖 D2）+ APIKEY-D10（独立）

Level 2（⭐ 最核心 — 不被任何业务阻塞）
  RBAC-D7（三层分类）

Level 3（依赖 D7）
  RBAC-D1（org_admin 继承）+ RBAC-D6（api_key.manage）

Level 4（依赖 D1）
  APIKEY-D9（organization_all）

Level 5（独立）
  APIKEY-D1（创建者降级）
```

**已消除的循环**：
- ❌ D7→D1→D7 循环 → ✅ D7 不依赖 D1；D1 依赖 D7
- ❌ D1→D10→D1 循环 → ✅ D1 和 D10 独立
- ❌ D2/D3/D7 多层混乱 → ✅ D7 独立最核心

---

## 五、Scope 六类统一

| Scope | 定义 | 适用路由 | AuthContext.auth_scope | 缺失时处理 |
|---|---|---|---|---|
| SYSTEM | 平台级管理 | rbac, audit_logs | ✅ | — |
| ORGANIZATION | 组织级资源 | organizations, teams | ✅ | fail-closed 403 |
| BRAND | 品牌直接资源 | brands, content/*（带 brand_id path）| ✅ | fail-closed 403 |
| RESOURCE_BRAND | 资源 ID → DB 查品牌 | content/assets/{id}, growth/{id} | ✅ | fail-closed 403 |
| USER | 当前登录用户自身 | auth me, refresh | ✅（可选）| 不适用 |
| PUBLIC | 公开接口 | health, register, login | ✅（可选）| 不适用 |

**USER vs PUBLIC 区别**：USER 需认证但不需要 Scope 级权限；PUBLIC 无需认证。Scope 统一为 6 类。

---

## 六、版本矩阵（Phase 2.9 核实）

Phase 2.6 v7 修订**集中追加在 REMEDIATION_DESIGN 正文尾部**（§四~§七，commit b1bcaea）。其他 5 份文件只更新 HEAD 元数据。正文技术设计**全部包含 Phase 2.6 v7 核心内容**。

| 文件 | 实际内容 | 可作为实施依据 |
|---|---|---|
| REMEDIATION_DESIGN | Phase 2.6 v7 完整 | ✅ |
| FINAL_REPORT | Phase 2.6 | ✅（配套）|
| BUSINESS_DECISION_REGISTER | Phase 2.6 v7 | ✅ |
| PERMISSION_SCOPE_INVENTORY | Phase 2.6 v7 | ✅ |
| TEST_DESIGN | Phase 2.6 v7 | ✅ |
| API_KEY_AUTHORIZATION_DESIGN | Phase 2.6 v7 | ✅ |

---

## 七、交叉审计结果（Phase 2.9 执行）

| # | 审计项 | Phase 2.8 | Phase 2.9 |
|---|---|---|---|
| 1 | V-1~V-4 对应安全不变量 | ✅ | ✅（V-4 Reproof 重建）|
| 2 | APIKEY-D4 与 V-4 | ✅ | ✅（V4_REPROOF.md 完整关联）|
| 3 | V-3 权限集合证明 | ❌ 未覆盖空列表 | ✅（显式子集检查 + 独立于 RBAC-D7）|
| 4 | Phase 2.6 v7 文件版本 | ❌ 标题不一致 | ✅ BASELINE_AUDIT 核实正文完整 |
| 5 | RBAC-D1/D2/D3/D7 依赖 | ❌ 循环 | ✅ DAG 无环 |
| 6 | APIKEY-D1/D10 依赖 | ❌ 循环 | ✅ 独立 |
| 7 | 六种 Scope | ❌ 5 vs 6 | ✅ 统一 6 类 |
| 8 | AuthContext 字段 | ✅ | ✅ |
| 9 | Resource Guard | ✅ | ✅ |
| 10 | 多组织授权 | ✅ | ✅ |
| 11 | 42 项测试覆盖 | ✅ | ✅（V4 Reproof 补充）|
| 12 | 测试授权状态 | ✅ NOT_RUN | ✅ NOT_RUN |
| 13 | 实施授权条件 | ✅ NOT_AUTHORIZED | ✅ NOT_AUTHORIZED |
| 14 | Git HEAD 一致 | ❌ 过期 | ✅ 统一 b6e3bbd |

---

## 八、Phase 2.9 最终状态判定

| 维度 | 状态 |
|---|---|
| 技术设计 | ✅ **Phase 2.6 v7 闭环 + Phase 2.9 V-4 Reproof 完整** |
| 治理文件 | ✅ **Phase 2.9 七份文档 无 P0 缺陷** |
| 业务决策 | ❌ **14/14 PENDING（未签署）** |
| 实施授权 | ❌ **NOT_AUTHORIZED（8 项前置全部未满足）** |
| 测试执行 | ❌ **NOT_RUN（42 项）** |

**Phase 2.9 最终结论**：`GOVERNANCE_CORRECTED / BUSINESS_DECISIONS_PENDING`

**与 Phase 2.8 结论相同，但 Phase 2.9 修复了 8 项独立审查缺陷**。

---

## 九、下一阶段建议

```
立即（本周内）→ 3 项可并行启动：
  ├─ 强制安全修复 10 项三方签署同意（罗聪 + 架构 + 安全）
  ├─ 技术设计 7 项双负责人确认
  └─ 业务决策第 1 批 7 项 Level 0 签署

下周（串行）→
  ├─ Level 1 2 项（D3 + D10）
  ├─ Level 2 最核心 D7 签署（阻塞 D1/D6）
  ├─ Level 3 2 项（D1 + D6）
  ├─ Level 4+5 2 项（D9 + D1）
  └─ 14 项全部 APPROVED → 正式实施授权 5 方签署

实施前 →
  ├─ 安全负责人独立代码复核（V-1~V-4 + KP-1~KP-2）
  ├─ 架构负责人设计一致性最终确认
  ├─ 创建 feature/rbac-p1-per-brand-auth 分支
  └─ 42 项测试 seed 数据准备

实施后 →
  ├─ 42 项测试全部执行
  ├─ 独立测试复核
  └─ Phase 3 完成报告
```

---

## 十、停止声明

Phase 2.9 已完成全部 8 项 P0/P1 修复。

**不授权**：源码实施、测试执行、数据库操作、Alembic migration、生产部署、生产密钥生成、P0-A.3 System Identity。

**等待**：项目负责人审查 + 业务决策签署 + 强制修复签署同意 + 技术设计确认 + 正式实施授权 5 方签署。

---

**— Phase 2.9 报告结束 —**
