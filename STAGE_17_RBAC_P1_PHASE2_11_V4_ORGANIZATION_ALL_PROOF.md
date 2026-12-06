# Stage 17 / RBAC P1 / Phase 2.11 — V-4 Organization_All Mode Proof

**PREVIOUS_HEAD**：1a75f3e
**SOURCE_INVESTIGATION_BASELINE**：3196152
**独立于 restricted 模式 — 单独追踪**
**调查日期**：2026-12-06
**结论状态**：**NOT_PROVEN / IMPLEMENTATION_NOT_VERIFIED**

---

## organization_all 模式的特殊性质

restricted 模式：Key 绑定固定品牌列表，创建者创建时已知目标品牌范围。
organization_all 模式：Key **绑定组织全部品牌**，运行时动态展开（api_key_service.py L113-116）。

### 关键设计问题

| 问题 | 当前源码 | 安全含义 |
|---|---|---|
| 品牌范围 | `db.query(Brand.id).filter(Brand.org_id == record.org_id)` | 组织新增品牌后 Key 自动获得新品牌权限 — **动态扩大** |
| per-brand 创建者权限 | 无 | 创建者只是 org_admin — org_admin 对组织内全部品牌的权限是否等于每个品牌上的 brand_manager？**取决于 RBAC-D1 签署** |
| per-brand Key 权限 | 无（AuthContext 只有全局 permission_codes）| Key 在组织内所有品牌上拥有相同权限集 — 无法实现"品牌 A 有 edit、品牌 B 只有 view"|
| 创建者权限校验 | create_key 仅检查 `ctx.org_id == body.org_id` + `ctx.role_code == "org_admin"` | **不检查创建者在各品牌上的角色**（但 org_admin 根据 D1 未签署状态是否天然继承品牌权限？）|

---

## 统一安全不变量（organization_all 模式）

```text
对每个 brand b ∈ 组织 O 内：

P_key_effective(b) ⊆ P_creator_grantable(b)

其中：
  P_key_effective(b)     = api_key_service.py L122-125 计算的 effective（⚠️ 全局一个集合）
  P_creator_grantable(b) = ResolvedUser 在品牌 b 上的 brand_role(b) 对应的 _role_permissions
  
关键：如果 org_admin 天然继承组织下全部品牌权限（RBAC-D1 选项 A）：
  P_creator_grantable(b) = _role_permissions("org_admin") 对所有 b ∈ O
  则 Key_perms 只要 ⊆ org_admin_perms，不变量成立

但如果 org_admin **不**天然继承（RBAC-D1 选项 B/C）：
  Key_perms 必须 ⊆ _role_permissions(creator 在每个 b 上的实际角色)
  而 Key_perms 是全局集合，无法逐品牌变化
  → **不可证明**
```

---

## 完整调用链（organization_all 模式）

### 1. create_key 路由层（api_keys.py L91-97）

| 步骤 | 行号 | 实际行为 | CODE_CONFIRMED |
|---|---|---|---|
| brand_scope_mode 检查 | L92 | `"organization_all"` | ✅ |
| 创建者必须属于目标 org | L94 | `ctx.org_id != body.org_id → 403` | ✅ 基础 org 归属 |
| 创建者必须是 org_admin | L96-97 | `ctx.role_code != "org_admin" → 403` | ✅ 角色限制 |
| create_api_key 调用 | L114-128 | `scoped_brand_ids=[]`（空列表，Service 知道是 org_all）| ✅ |

**⚠️ 关键发现**：L96-97 检查 `ctx.role_code == "org_admin"` — 但**没有逐品牌检查**创建者权限。这意味着：
- 如果一个 org_admin 在品牌 A 只有 analyst 角色（虽然 org_admin 通常应该对所有品牌有最高角色，但 D1 未确认）
- 创建的 Key 会获得组织全部品牌 + role_code 对应的全部权限
- 如果 role_code = "org_admin" 则 Key 在所有品牌都有 org_admin 权限 — **比创建者在某些品牌的权限更高**

### 2. Service 层（api_key_service.py L70-73）

| 行号 | 实际行为 |
|---|---|
| L70-71 | 校验 brand_scope_mode ∈ {restricted, organization_all} |
| L72-73 | **organization_all 模式禁止同时指定 scoped_brand_ids** |
| L95 | `permission_codes=list(permission_codes or [])`（同上）|

### 3. 运行时解析（api_key_service.py L113-116）

```python
if record.brand_scope_mode == "organization_all":
    brand_ids = set(
        db.execute(select(Brand.id).where(Brand.org_id == record.org_id)).scalars().all()
    )
```

**⚠️ 3 个关键架构缺陷**：

| # | 缺陷 | 安全含义 |
|---|---|---|
| 1 | **brand_ids 动态展开** | 组织新增品牌后 Key 自动获得新品牌访问权 — 权限范围扩大，与创建时意图不符 |
| 2 | **删除/转移品牌后 Key 行为** | 品牌转移 org 后 Key 自动丢失该品牌访问权 — 但没有撤销通知 |
| 3 | **无 per-brand 权限** | `permission_codes=effective`（L134）是全局一个集合 — 组织内所有品牌权限相同 |

---

## organization_all V-4 证明状态

### 能否证明不变量成立？

**取决于 RBAC-D1**：

| RBAC-D1 选项 | organization_all V-4 可证明？ |
|---|---|
| **A. org_admin 天然继承组织下全部品牌权限** | ✅ 可证明 — org_admin 对所有品牌权限相同，Key_perms 只要 ⊆ org_admin_perms 就满足不变量 |
| **B. org_admin 不继承，需显式逐品牌授权** | ❌ **不可证明** — org_admin 可能在某些品牌只有 viewer，但 Key 用 role_code=org_admin 获得全部 org_admin 权限 |
| **C. 混合（有组织入口不继承操作）** | ⚠️ 部分可证明 — 需要明确哪些权限继承、哪些不继承 |

### 当前源码组织_all 模式的安全缺口

| 缺口 | 位置 | 影响 |
|---|---|---|
| 无逐品牌创建者权限校验 | api_keys.py L91-97 | 取决于 RBAC-D1 签署 |
| role_code 可设为 org_admin | api_keys.py L88-89 仅拒绝 super_admin | org_admin Key 在所有品牌有相同权限集 |
| permission_codes 全局一个集合 | api_key_service.py L134 | 无法逐品牌区分权限 |
| brand_ids 动态展开 | api_key_service.py L113-116 | 新品牌自动授权 |
| 无创建者降级后 Key 行为 | Service 层 | APIKEY-D1 业务决策 |

---

## organization_all V-4 最终状态

| 状态 | 含义 |
|---|---|
| **CURRENT_CODE_BEHAVIOR** | 3 个架构缺陷（动态展开 + 无 per-brand 权限 + 无逐品牌创建者校验）|
| **PROPOSED_SECURITY_INVARIANT** | P_key_effective(b) ⊆ P_creator_grantable(b) — 对所有 b ∈ O |
| **CONDITIONAL_DESIGN_PROOF** | **取决于 RBAC-D1 签署** — 选项 A 时可证明，选项 B 时不可 |
| **IMPLEMENTATION_NOT_VERIFIED** | ✅ **最终状态** — 修复未实施 + RBAC-D1 未签署 |

**Phase 2.11 结论**：organization_all 模式的 V-4 安全证明 **NOT_PROVEN**。原因：
1. 运行时架构不支持 per-brand 权限（AuthContext 无 per-brand 字段）
2. 创建者权限校验未实现
3. 取决于未签署的业务决策 RBAC-D1

---

**— 文档结束 —**
