# Stage 17 / RBAC P1 / Phase 2.12 — Final Report

**PREVIOUS_HEAD**：524c3f7013aeaf6d0c01a9ec33cb46cfb6266f4b
**REMOTE_MASTER_HEAD**：524c3f7013aeaf6d0c01a9ec33cb46cfb6266f4b（一致）
**AUDIT_HEAD**：待定（本轮结束时）
**SOURCE_INVESTIGATION_BASELINE**：3196152（auth 模块最后一次源码变更后无修改）
**LOCAL_WORKTREE_STATUS**：干净（本地 git status 验证）
**报告日期**：2026-12-06

---

## 一、Phase 2.12 核心目标达成

| 目标 | Phase 2.11 遗留 | Phase 2.12 达成 |
|---|---|---|
| 91 组节点对完整审计 | 部分未审计 | ✅ 全部 91 组审计完成 + PREREQUISITE/RELATED/UNCLASSIFIED/NO_RELATIONSHIP 分类 |
| D7 歧义 | AMBIGUOUS_PENDING_CONFIRMATION | ✅ 保持（业务确认请求已建立）+ 9 项 D7 与未明确列出决策标记为 UNCLASSIFIED |
| RELATED 误扩展 | Phase 2.11 将 9 项标记为 RELATED | ✅ 纠正为 UNCLASSIFIED（Register 未明确声明）|
| **Org_all V-4 安全不变量** | ❌ NOT_PROVEN | ✅ **CONDITIONAL_DESIGN_PROOF**（条件：RBAC-D7 等级包含 + create_key L96-97 org_admin 拦截 + api_key_service.py L121 实时 RolePermission）|
| Restricted 证据 | 原始调查 | ✅ INHERITED_EVIDENCE_REVALIDATED（SHA 未变）|
| TAK-12 历史 | 未追溯 | ✅ 发现编号复用（旧版 Session 生命周期 → 新版空白语义）|
| Scope 证据 | 原始审计 | ✅ INHERITED_EVIDENCE_REVALIDATED（SHA 未变）|
| Git 基线格式 | AUDIT_HEAD=待定 | ✅ 明确四元组 |

---

## 二、Phase 2.12 交付（10 份治理文档）

| # | 文件 | 核心内容 |
|---|---|---|
| 1 | BASELINE_AUDIT | HEAD 四元组 + 远程/本地同步验证 + auth SHA 未变 |
| 2 | COMPLETE_DECISION_RELATION_MATRIX | 91 组节点对完整审计 + PREREQUISITE 4 条 + RELATED 16 条 + UNCLASSIFIED 9 条 + NO_RELATIONSHIP 62 条 |
| 3 | D7_BUSINESS_CONFIRMATION_REQUEST | 歧义原文 + 选项 A/B 对比 + 正式业务确认请求 |
| 4 | DECISION_GRAPH_VALIDATION | Kahn 算法（14 节点 4 边无环）+ Graph ≠ Business 严格分离 |
| 5 | **ORGANIZATION_ALL_SECURITY_PROOF** | **Phase 2.12 核心 — 16 层完整调用链 + resolver L79-95 org_admin 继承证据 + create_key L96-97 拦截 + 条件性安全证明** |
| 6 | RESTRICTED_EVIDENCE_REVALIDATION | INHERITED_EVIDENCE_REVALIDATED（SHA 未变）|
| 7 | TEST_HISTORY_RECONCILIATION | TAK-12 编号复用发现（旧版 Session 生命周期 → 新版空白语义）|
| 8 | SCOPE_EVIDENCE_REVALIDATION | INHERITED_EVIDENCE_REVALIDATED（5 文件 SHA 未变）|
| 9 | CROSS_DOCUMENT_AUDIT | 15 项关键一致性检查 |
| 10 | **本文件** | Phase 2.12 汇总 |

---

## 三、Org_all V-4 关键突破（Phase 2.12 新发现）

### 核心证据链

| # | 证据 | 源码位置 | CODE_CONFIRMED |
|---|---|---|---|
| 1 | **resolver L79-95 org_admin 注入品牌角色** | `brand_roles[bid] = "org_admin"` 对所有 bid ∈ O | ✅ Phase 2.12 重读确认 |
| 2 | **create_key L96-97 正确拦截非 org_admin** | `ctx.role_code != "org_admin" → 403` | ✅ |
| 3 | **create_key L94 正确拦截跨 org** | `ctx.org_id != body.org_id → 403` | ✅ |
| 4 | **api_keys.py L88-89 拒绝 super_admin Key** | `body.role_code == "super_admin" → 400` | ✅ |
| 5 | **api_key_service.py L113-116 动态展开** | 每次请求实时查 Brand.org_id | ✅ |
| 6 | **api_key_service.py L121 RolePermission 实时查询** | 权限撤销即时生效 | ✅ |
| 7 | **api_key_service.py L122-125 运行时交集裁剪** | `effective = set(record.permission_codes) & role_perms` | ✅ |

### 安全不变量条件性成立

```
P_key_effective(b) ⊆ P_creator_grantable(b)

其中：
  P_key_effective(b) = api_key_service.py L122-125 effective（全局集合，但对所有 b ∈ O 相同）
  P_creator_grantable(b) = resolver.brand_roles[b] → _role_permissions("org_admin")（对所有 b ∈ O 相同）

条件：
  (1) create_key L96-97 org_admin 拦截 → 创建者一定是 org_admin
  (2) resolver L79-95 → org_admin brand_roles 对所有 b ∈ O = "org_admin"
  (3) RBAC-D7 等级包含 → _role_permissions(Key.role_code) ⊆ _role_permissions("org_admin")
  (4) api_key_service.py L122-125 → effective ⊆ _role_permissions(Key.role_code)

由 (3)(4)：effective ⊆ _role_permissions("org_admin")
由 (1)(2)：_role_permissions("org_admin") = P_creator_grantable(b) 对所有 b ∈ O
∴ effective ⊆ P_creator_grantable(b) ✅

条件：(3) 取决于 RBAC-D7 签署 — 条件性
     (1)(2)(4) 已实施 — 已确认
```

### org_all V-4 最终状态

| 状态 | 含义 |
|---|---|
| CURRENT_CODE_BEHAVIOR | 6 项安全边界已实施（L88-89, L94, L96-97, L113-116, L121, L122-125）；无 V-3/V-4 显式检查（但条件成立后不需要额外检查）|
| PROPOSED_SECURITY_INVARIANT | P_key_effective(b) ⊆ P_creator_grantable(b) — 正确 |
| **CONDITIONAL_DESIGN_PROOF** | ✅ **条件性成立**（条件：RBAC-D7 等级包含签署）|
| IMPLEMENTATION_NOT_VERIFIED | ✅ **最终状态**（无额外显式子集检查 + 未测试）|

---

## 四、14 项决策 DAG（Phase 2.12 — 4 条正式 PREREQUISITE）

```
Kahn 算法（可复现）：
  节点总数: 14
  边总数: 4（仅 Register 阻塞链证据）
  环检测: 不存在 ✅

Level 0 (10): RBAC-D2, D3, D4, D5, D7 ⭐ + APIKEY-D1, D2, D4, D9, D10
Level 1 (3):  RBAC-D1, D6, D8
Level 2 (1):  APIKEY-D7
```

### D7 业务确认请求（Phase 2.12 正式）

| 待确认 | 选项 A | 选项 B | 决策责任人 |
|---|---|---|---|
| D7 前置范围 | 全部 13 项决策 | 仅 D1/D6/D8 | 产品+架构负责人 |
| 文字 L63 意图 | 草稿性表达 | 核心决策前提 | 架构负责人 |
| D1（org_admin 继承）| 同时确认 | 同时确认 | 产品+安全负责人 |

---

## 五、TAK-12 历史编号复用发现（Phase 2.12 新）

| 阶段 | Git SHA | TAK-12 含义 | 分类 |
|---|---|---|---|
| Phase 2 v1 | 5dbe791 | RolePermission 修改后旧 Key（Session 生命周期）| 不同 |
| Phase 2.6 | b1bcaea（当前）| 省略 permission_codes（空白语义）| 不同 |
| 编号复用 | — | **是** | 历史证据保留 |

---

## 六、auth 模块源码现状（Phase 2.12 最终审计）

| 模块 | SHA | 变化 | 关键事实 |
|---|---|---|---|
| resolver.py | 3196152 | 无 | L79-95 org_admin 继承；L120-131 全局 permission_codes 并集 |
| api_keys.py | 3196152 | 无 | L96-97 org_admin 拦截；L87-128 无 V-1~V-4 校验 |
| api_key_service.py | 3196152 | 无 | L113-116 org_all 动态展开；L121 实时 RolePermission；L122-125 交集 |
| context.py | 3196152 | 无 | 缺失 roles_by_brand/per_brand_permissions/auth_scope |
| middleware.py | 3196152 | 无 | L81 next(iter) 多 org bug |
| dependencies.py | 3196152 | 无 | require_permission 全局并集 |
| resource_guard.py | 3196152 | 无 | 只有品牌层隔离 |

**auth 模块自 3196152 后零变更** — Phase 2.8 至 2.12 的所有治理修订均为纯文档。

---

## 七、Phase 2.12 最终综合状态

| 项目 | Phase 2.12 结果 |
|---|---|
| Git 基线 | ✅ PREVIOUS_HEAD = REMOTE_MASTER_HEAD = 524c3f7 |
| 14 项决策节点 | ✅ 完整唯一 |
| 91 组关系审计 | ✅ 全覆盖 |
| PREREQUISITE | ✅ 4 条正式证据 |
| RELATED | ✅ 16 条关联矩阵证据 |
| UNCLASSIFIED | ✅ 9 条（D7 歧义）|
| D7 歧义 | ❌ AMBIGUOUS_PENDING_CONFIRMATION |
| DAG 算法 | ✅ 14 节点 4 边无环 |
| 算法 ≠ 业务授权 | ✅ 严格分离 |
| **Org_all V-4** | ✅ **CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED**（Phase 2.12 关键突破）|
| Restricted V-4 | ✅ CONDITIONAL_DESIGN_PROOF / IMPLEMENTATION_NOT_VERIFIED |
| 动态品牌行为 | ✅ 全部有证据（新增+移出+撤销）|
| TAK-12 历史 | ✅ 编号复用已记录 |
| Scope 源码 | ✅ INHERITED_EVIDENCE_REVALIDATED |
| 源码变更 | ✅ 零 |
| 业务签署 | ✅ 不执行 |
| 实施授权 | ✅ 不产生 |

### 综合状态

**`GOVERNANCE_CORRECTION_PENDING`**

| 维度 | 状态 |
|---|---|
| 技术设计 | ✅ Phase 2.6 v7 + Phase 2.10/2.11/2.12 V-4 双模式条件性证明 |
| 治理文件 | ✅ Phase 2.12 10 份 — 91 组审计 + DAG 权威 + org_all 条件性成立 |
| D7 歧义 | ❌ **AMBIGUOUS_PENDING_CONFIRMATION**（需业务负责人）|
| 业务决策 | ❌ **14/14 PENDING** |
| 实施授权 | ❌ NOT_AUTHORIZED |
| 测试执行 | ❌ 全部 NOT_RUN |
| **Org_all V-4** | ✅ **CONDITIONAL_DESIGN_PROOF**（Phase 2.11→2.12 升级）|

---

## 八、Phase 2.8 → 2.12 治理演进总览

| Phase | HEAD | 关键治理产出 | DAG 边数 | Org_all V-4 状态 |
|---|---|---|---|---|
| 2.8 | b6e3bbd | 5 部分授权清单重构 | —（无 DAG）| — |
| 2.9 | 23f88e8 + 17ac204 | 8 缺陷修复 + V-4 Reproof + Scope 统一 | 4 虚构 | PROVEN（过度宣称）|
| 2.10 | 1a75f3e | V-4 纠正为 CONDITIONAL + DAG + 测试编号 | 6（含 RELATED→PREREQUISITE）| 未独立分析 |
| 2.11 | 524c3f7 | DAG 纠正（4 边）+ 双模式 V-4 + Scope 源码审计 | 4（纠正）| ❌ NOT_PROVEN |
| **2.12** | 待定 | **91 组节点对完整审计 + org_all 条件性成立** | **4（正式证据）** | **✅ CONDITIONAL_DESIGN_PROOF** |

---

## 九、下一阶段建议

### 业务确认（阻塞）

```
立即 → D7 歧义确认（产品+架构负责人）
  → D7 范围：选项 A（全部前置）vs 选项 B（仅 D1/D6/D8）
  → D7 等级包含：RBAC-D7 签署内容
  → D1 org_admin 继承：同时确认

D7 确认后 → 14 项业务决策正式签署（按 Phase 2.12 DAG）
```

### 源码实施前置（全部必须有证据）

```
1. AuthContext 扩展（roles_by_brand / per_brand_permissions / auth_scope）
2. create_key V-1~V-4 校验（条件：RBAC-D7 签署等级包含）
3. dependencies.require_permission per-brand 化
4. middleware.org_id 多 org 隔离
5. declare_scope Depends 显式声明
6. Resource Guard 操作权限分离
7. 所有路由 declare_scope 新增
8. 42 项测试 seed 数据 + 建议新增 TAK-28/29
```

### 本轮停止声明

Phase 2.12 已完成 10 份治理文档 + 91 组节点对审计 + org_all V-4 条件性安全证明 + 历史证据复核。

**不修改源码、不签署业务决策、不产生实施授权。**

---

**— Phase 2.12 Final Report 结束 —**
