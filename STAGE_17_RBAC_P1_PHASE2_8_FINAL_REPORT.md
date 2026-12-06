# Stage 17 / RBAC P1 / Phase 2.8 — Final Report

> **⚠️ Phase 2.9 修订声明（commit 23f88e8）**：本报告是 Phase 2.8 原始报告，HEAD 基线 733000c 是 Phase 2.8 真实历史。Phase 2.9 独立审查修复了 8 项缺陷（V-4 Reproof / DAG 重建 / Scope 统一 6 类 / HEAD 全量更新等），**最新完整报告请查看 `STAGE_17_RBAC_P1_PHASE2_9_FINAL_REPORT.md`**。本文件保留作为 Phase 2.8 历史证据。

**HEAD 基线**：733000c
**源码调查基线**：3196152（auth 模块最后一次源码变化）
**修订日期**：2026-12-06
**任务编号**：RBAC-P1-PHASE-2.8

---

## 一、Git 基线确认

| 项 | 值 |
|---|---|
| 当前分支 | master |
| 当前 HEAD | `733000c9f84cd180b9b3ad389a56b0bf2a641fca` |
| 工作树 | 干净 |
| Phase 2.8 新增文件 | 4 份治理文档（本报告 + 决策依赖矩阵 + 版本矩阵 + 修订清单）|
| Phase 2.8 修改文件 | 1 份（IMPLEMENTATION_AUTHORIZATION_CHECKLIST 重构为 5 部分）|

---

## 二、Phase 2.8 本轮修订范围

| # | 文件 | 操作 | 主要内容 |
|---|---|---|---|
| 1 | IMPLEMENTATION_AUTHORIZATION_CHECKLIST | **重构** | 从 4 部分扩展为 5 部分：强制安全修复 / 业务决策签署 / 技术设计批准 / 正式实施授权 / 测试执行授权；新增附录 A（强制安全不变量）+ 附录 B（V-3 权限子集数学证明）|
| 2 | DECISION_DEPENDENCY_MATRIX | **新建** | 14 项决策依赖建模 + 阻塞链 + 最优签署路径（组 0→组 1→组 2→组 3→组 4→组 5→组 6）|
| 3 | DESIGN_VERSION_MATRIX | **新建** | 9 份权威文件版本矩阵 + Phase 2.0→2.8 版本演进历史 + 12 项交叉审计结果 |
| 4 | FINAL_REPORT | **新建** | 本文件 |

---

## 三、V-1~V-4 源码事实 Phase 2.8 复核（基于 HEAD=733000c 实际源码）

### V-1：create_key 组织归属校验

| 项 | 值 | 证据 |
|---|---|---|
| 当前行为 | **restricted 类型无 org 归属校验**；organization_all 有（L92-97）| api_keys.py L87-128 |
| revoke_key 有 | ✅ L154 调用 `_resolve_requester_org(ctx, record.org_id)` | api_keys.py L74-83 |
| create_key 有 | ❌ 未调用（L92-97 仅 organization_all 有）| api_keys.py L87-128 |
| 修复设计 | create_key 加 `_resolve_requester_org(ctx, body.org_id)` | REMEDIATION_DESIGN v7 |
| 安全不变量 | 非 super_admin 不能为非本组织创建 Key | 强制（不依赖业务决策）|
| 证据等级 | CODE_CONFIRMED | api_keys.py L74-83 + L87-128 |

### V-2：创建者品牌归属 + 权限

| 项 | 值 | 证据 |
|---|---|---|
| 当前行为 | ✅ api_key_service.py L77-84 校验品牌在组织内 | api_key_service.py L77-84 |
| 缺失 | ❌ 无 `ResolvedUser.brand_role(bid)` 校验创建者品牌授权 | api_keys.py L87-128 |
| brand_role 方法 | ✅ 已存在 | resolver.py L148-153 |
| 修复设计 | 逐 bid：`resolved.brand_role(bid) is not None` | REMEDIATION_DESIGN v7 |
| 安全不变量 | 创建者必须有目标品牌 membership | 强制（不依赖业务决策）|
| 证据等级 | CODE_CONFIRMED（缺失）+ CODE_CONFIRMED（brand_role 存在）|

### V-3：角色上限

| 项 | 值 | 证据 |
|---|---|---|
| 当前行为 | ❌ 无 role_rank 比较 | create_key L87-128 |
| role_rank 定义 | ✅ ROLE_PRIORITY dict（6 级）| resolver.py L30-41 |
| **⚠️ 关键限制** | role_rank 等级 ≠ 权限集合包含关系 | ROLE_PRIORITY 是排序，不是包含 |
| 修复设计（Phase 2.6 v7）| role_rank 比较（等级）+ permission_codes 显式子集（集合） + api_key_service.py L123 交集（二次保证） | REMEDIATION_DESIGN §七 |
| 安全不变量 | Key_perms ⊆ creator_perms | 三重保护，独立于 RBAC-D7 |
| 证据等级 | CODE_CONFIRMED（当前缺失）+ DESIGN_PROPOSED（三重保护）|

### V-4：permission_codes 子集校验

| 项 | 值 | 证据 |
|---|---|---|
| 当前行为 | ❌ api_keys.py L107-112 只校验码**存在**，不校验创建者是否拥有 | api_keys.py L107-112 |
| 空白语义 | L95 `list(permission_codes or [])` → None 和 [] 都存为 [] | api_key_service.py L95 |
| 运行时 | L122-125 `if record.permission_codes:` → [] 是 falsy → 取全部 role_perms | api_key_service.py L122-125 |
| 修复设计 | create_key 加 `body.permission_codes ⊆ creator_brand_perms` | REMEDIATION_DESIGN v7 |
| 安全不变量 | 创建者不能授权自己不拥有的权限码 | 强制（不依赖业务决策）|
| 空白语义待签署 | APIKEY-D4 | BUSINESS_DECISION_REGISTER |
| 证据等级 | CODE_CONFIRMED（当前缺失）+ CODE_CONFIRMED（空白语义事实）+ DESIGN_PROPOSED（子集校验）|

---

## 四、Phase 2.6 v7 设计 vs Phase 2.5 残留虚构 — Phase 2.8 复核

| 虚构项 | Phase 2.5 初版 | Phase 2.6 v7 | 已清除？| 证据 |
|---|---|---|---|---|
| `request.state._body_cache` 不存在 | ✅ 虚构 | ✅ 删除 | ✅ | REMEDIATION_DESIGN §零 |
| `resolved.user_brand_permissions[bid].permission_codes` | ✅ 虚构 | ✅ 删除（UBP 只有 role_code）| ✅ | resolver.py L44-55 + rbac.py |
| require_permission 无 brand_id 回退全局权限 | ✅ 残留 | ✅ BRAND/RESOURCE_BRAND scope → fail-closed 403 | ✅ | REMEDIATION_DESIGN §二 Phase 2.6 v7 修正 |
| 未定义 db_session | ✅ 残留 | ✅ SessionLocal() 内部创建 | ✅ | REMEDIATION_DESIGN §六 |
| `require_role(min_role, scope, ...)` 虚构接口 | ✅ 残留 | ✅ 保留真实 `(*allowed_roles)` + require_org_role/require_brand_role 包装 | ✅ | REMEDIATION_DESIGN §二 |
| `_role_permissions(db, role_code)` 未定义签名 | ✅ 残留 | ✅ 用 SessionLocal() 独立 Session（方案 B）| ✅ | REMEDIATION_DESIGN §六 |

**结论**：Phase 2.5→Phase 2.6 v7 的 6 项虚构已**全部清除**。Phase 2.8 无新增虚构。

---

## 五、RBAC-D* 与 APIKEY-D* 14 项决策状态

| 编号 | 问题 | 状态 | 推荐 | 阻塞级别 | 负责 | 证据等级 |
|---|---|---|---|---|---|---|
| **RBAC-D7** | 权限码三层分类 | PENDING | 严格按业务层级（SYSTEM/ORG/BRAND 各一份）| 🔴 **最核心** | 产品+架构+安全 | BUSINESS_DECISION_REQUIRED |
| **RBAC-D6** | api_key.manage 作用域 | PENDING | D) 分层（super_admin 全局 + org_admin 组织内 + brand_manager 品牌内）| 🔴 核心 | 产品+安全+架构 | BUSINESS_DECISION_REQUIRED |
| **RBAC-D1** | org_admin 继承规则 | PENDING | C) 混合（有组织入口但不继承具体操作）| 🔴 核心 | 产品+安全 | BUSINESS_DECISION_REQUIRED |
| **RBAC-D8** | 无 brand_id fail-closed | PENDING | A) 拒绝 403（Phase 2.6 v7 已选定）| 🔴 高 | 安全 | BUSINESS_DECISION_REQUIRED |
| RBAC-D2 | TeamMember 传递 | PENDING | A) 是 | 🟡 中 | 产品 | BUSINESS_DECISION_REQUIRED |
| RBAC-D3 | 角色冲突优先级 | PENDING | B) UBP 优先 | 🟡 中 | 产品 | BUSINESS_DECISION_REQUIRED |
| RBAC-D4 | Team 跨组织 | PENDING | A) 不允许 | 🟢 低 | 产品 | BUSINESS_DECISION_REQUIRED |
| RBAC-D5 | 多组织默认 org | PENDING | D) 不设默认 | 🟡 中 | 产品+安全 | BUSINESS_DECISION_REQUIRED |
| APIKEY-D1 | 创建者降级 Key 跟随收缩 | PENDING | C) 可选 mode | 🟡 中 | 产品+安全 | BUSINESS_DECISION_REQUIRED |
| APIKEY-D2 | super_admin API Key | PENDING | B) 不需要 | 🟢 低 | 安全 | BUSINESS_DECISION_REQUIRED |
| APIKEY-D4 | 空白 permission_codes 语义 | PENDING | A) 保持当前 + 文档明确 | 🟢 低 | 产品 | BUSINESS_DECISION_REQUIRED |
| APIKEY-D7 | 委托授权机制 | PENDING | A) 不允许 | 🟢 低 | 安全+产品 | BUSINESS_DECISION_REQUIRED |
| APIKEY-D9 | organization_all 无品牌请求 | PENDING | C) 不允许无上下文 | 🟡 中 | 安全 | BUSINESS_DECISION_REQUIRED |
| APIKEY-D10 | 创建者删除 Key 行为 | PENDING | A) 自动 revoke | 🟡 中 | 产品+安全 | BUSINESS_DECISION_REQUIRED |

**全部 14 项 = PENDING（未签署）** = **阻塞实施**。

---

## 六、交叉审计结果（12 项 Phase 2.8 执行）

| # | 审计项 | 结果 | 证据 |
|---|---|---|---|
| 1 | AUTH 清单与技术设计一致性 | ✅ | 第一部分 10 项 ↔ REMEDIATION_DESIGN v7 |
| 2 | AUTH 清单与业务决策注册表一致性 | ✅ | 14 项编号完全匹配 |
| 3 | V-1~V-4 有对应安全不变量 I-1~I-4 | ✅ | 附录 A |
| 4 | D1~D8 决策无内部冲突 | ✅ | DECISION_DEPENDENCY_MATRIX |
| 5 | AuthContext 字段在所有文档一致 | ✅ | roles_by_brand + per_brand_permissions + auth_scope 三份文档统一 |
| 6 | Scope 六类定义一致 | ✅ | PERMISSION_SCOPE_INVENTORY + REMEDIATION_DESIGN |
| 7 | Resource Guard 分离双检查一致 | ✅ | REMEDIATION_DESIGN §五 |
| 8 | 42 项测试全部 NOT_RUN | ✅ | TEST_DESIGN 无 PASS |
| 9 | Git HEAD 在所有文档统一 | ✅ | Phase 2.6 v7 文档：9dcafe8/b1bcaea；Phase 2.8：733000c |
| 10 | 无 NOT_IMPLEMENTED 写成 IMPLEMENTED | ✅ | 所有设计 = DESIGN_PROPOSED；测试 = NOT_RUN |
| 11 | 业务决策无自行选择 | ✅ | 全部 PENDING；推荐选项已给出但未签署 |
| 12 | 实施授权 NOT_AUTHORIZED 边界清晰 | ✅ | 第四部分明确 8 项前置条件全部未满足 |

---

## 七、最终状态判定

### A. 强制安全修复确认

| 条件 | 状态 |
|---|---|
| 10 项源码事实已核实 | ✅ CODE_CONFIRMED |
| 10 项 Phase 2.6 v7 设计已完成 | ✅ DESIGN_PROPOSED |
| 10 项三方签署同意 | ❌ 未开始 |

### B. 业务决策签署

| 条件 | 状态 |
|---|---|
| 14 项决策已建模 + 依赖链明确 | ✅ 全部 PENDING |
| 最佳签署路径已提出（7 批并行） | ✅ |
| 14 项全部 APPROVED | ❌ 未开始 |

### C. 技术设计批准

| 条件 | 状态 |
|---|---|
| Phase 2.6 v7 设计已闭环 | ✅ 无虚构 + 无设计矛盾 |
| 7 项技术设计双负责人确认 | ❌ 未开始 |

### D. 实施授权

| 条件 | 状态 |
|---|---|
| 全部 8 项前置条件满足 | ❌ 全部未满足 |
| 项目负责人正式批准 | ❌ |

### E. 测试执行

| 条件 | 状态 |
|---|---|
| 测试范围已定义 | ✅ 42 项（T1~T15 + TAK-1~TAK-27）|
| 测试数据已准备 | ❌ 未创建 seed |
| 42 项执行 = NOT_RUN | ✅ |

---

## 八、Phase 2.8 最终结论

### 判定：**GOVERNANCE_CORRECTED / BUSINESS_DECISIONS_PENDING**

**Phase 2.8 已完成**：
- 授权治理清单重构为 5 部分（强制修复 / 业务决策 / 技术设计 / 实施授权 / 测试授权）
- 决策依赖链建模完成（14 项）+ 最优签署路径（7 批并行）
- 版本矩阵 + 12 项交叉审计完成
- V-1~V-4 源码事实 Phase 2.8 再次复核（CODE_CONFIRMED）
- 技术设计无虚构（Phase 2.5→2.6 v7 全部清除）

**未完成**：
- 14 项业务决策未签署（**全部阻塞实施**）
- 10 项强制安全修复三方未签署同意
- 7 项技术设计双负责人未确认
- 实施授权 = **NOT_AUTHORIZED**
- 测试执行 = **NOT_AUTHORIZED**

### 下一步建议

```
立即（本周内）  → 第 1 批 8 项业务决策签署（RBAC-D2/D3/D4/D5/D8 + APIKEY-D2/D4/D10）
                  + 强制安全修复三方签署同意
                  + 技术设计双负责人确认
                  （这三项可以并行，无需串行）
                  
下周            → 核心 1 项 RBAC-D7 签署（最核心）
                  → RBAC-D6 + RBAC-D1 签署（依赖 D7/D2/D3）
                  → 剩余 5 项（APIKEY-D7/D9/D1/D10）
                  → 全部签署完成后 → 正式实施授权 5 方签署

实施前          → 安全负责人独立代码复核
                  → 架构负责人设计一致性最终确认
                  → 开发创建 feature/rbac-p1-per-brand-auth 分支
                  → 42 项测试 seed 数据准备

实施后          → 42 项测试全部执行
                  → 独立测试复核
                  → Phase 3 完成
```

---

## 九、停止声明

**Phase 2.8 已完成**，治理文件无技术矛盾，版本矩阵一致，决策依赖明确。

**当前状态**：GOVERNANCE_CORRECTED / BUSINESS_DECISIONS_PENDING / NOT_AUTHORIZED / NOT_READY_FOR_IMPLEMENTATION

**不授权**：源码实施、测试执行、数据库操作、Alembic migration、生产部署、生产密钥生成、P0-A.3 System Identity。

**等待**：项目负责人审查 + 14 项业务决策签署 + 强制修复签署同意 + 技术设计确认 + 正式实施授权 5 方签署。

---

**— Phase 2.8 报告结束 —**
