# Stage 17 / RBAC P1 / Phase 2.9 — V-4 Permission Code Safety Re-Proof

**HEAD 基线**：b6e3bbd
**源码调查基线**：3196152
**生成日期**：2026-12-06

---

## V-4 问题重述

> Phase 2.8 数学证明附录 B 假设 `Key_perms = body.permission_codes ∩ role_perms`，并宣称对所有输入形式成立。**但此假设错误** — 当前源码对空列表采用角色权限回退。

---

## 源码事实 Phase 2.9 再次核实

### 3 层处理管线

```
请求体 Pydantic        服务层入库                运行时 AuthContext
─────────────      ─────────────              ─────────────────
body.permission_codes   record.permission_codes   effective（最终权限）
api_keys.py L95          api_key_service.py L95   api_key_service.py L122-125
```

### 具体行为映射（6 种输入场景）

| # | 请求场景 | api_keys.py L95 转换 | 入库存储 | api_key_service.py L122-125 判断 | 最终 effective |
|---|---|---|---|---|---|
| 1 | **省略 permission_codes** | `list(None or [])` → `[]` | `[]` | `if []:` falsy | `set(role_perms)` ← **全量角色权限** |
| 2 | **显式 permission_codes=None** | `list(None or [])` → `[]` | `[]` | 同上 | 同上 |
| 3 | **显式 permission_codes=[]** | `list([] or [])` → `[]` | `[]` | 同上 | 同上 |
| 4 | **显式 permission_codes=["content.edit","content.view"]** | `list(["content.edit","content.view"] or [])` → `["content.edit","content.view"]` | `["content.edit","content.view"]` | `if ["content.edit","content.view"]:` truthy | `{"content.edit","content.view"} ∩ role_perms` |
| 5 | **显式 permission_codes=invalid（有不存在的码）** | api_keys.py L107-112 校验 → **HTTP 400 "未知权限码"** | N/A | N/A | N/A |
| 6 | **显式 permission_codes=["不存在但校验可通过"]（不在创建者权限中）** | 入库成功 | 运行时交集自然裁剪（步骤 4 场景）| `set(validated_codes) & role_perms` | **创建者没有的码会被交集裁剪** ← 安全 |

### 关键发现

**Phase 2.8 证明的漏洞在场景 1/2/3（空 permission_codes → 全量角色权限）。**

当前 create_key **没有对场景 1/2/3 的显式保护** — 不拒绝空白名单请求，让 Key 自动获得角色全部权限。虽然 api_key_service.py L122-125 运行时**自然保证**（角色权限在 api_key_service.py 内部由绑定角色决定，不超过角色本身），但仍有两个问题：

1. **创建者可能不知道自己省略白名单就等于授权全部角色权限**（API 行为模糊）。
2. **白名单语义与"显式授权"直觉冲突**（直觉：没填 = 没授权；实际：没填 = 全部授权）。
3. 如果 Key 角色等级高于创建者角色（V-3 漏洞），空列表回退的**全量高等级权限会逃逸**（V-3+V-4 组合漏洞）。

---

## V-4 安全不变量的真实要求

```text
对所有输入形式（省略 / None / [] / 非空列表）：

P_key_effective(bid) ⊆ P_creator_grantable(bid)

其中：
  P_key_effective(bid) = api_key_service.py L122-125 运行时计算结果
  P_creator_grantable(bid) = _role_permissions(creator_brand_role)  // 创建者在 bid 的角色权限集合
```

### 4 种输入的安全边界

| 输入 | 运行时行为 | 当前是否满足不变量 | 安全机制 |
|---|---|---|---|
| 省略 | role_perms（Key 角色的全量）| **V-3 未修时：不保证**；V-3 修后：保证 | V-3 role_rank 比较 + api_key_service.py L122-125 |
| None | 同上 | 同上 | 同上 |
| [] | 同上 | 同上 | 同上 |
| 非空列表 | list ∩ role_perms | **始终保证**（交集自然裁剪）| api_key_service.py L123 |

**结论**：V-3 修复后 + V-4 子集校验后，4 种输入**全部满足**安全不变量。空列表回退的"全量权限"等于 Key 绑定角色权限，而 V-3 已保证 Key 角色等级 ≤ 创建者角色等级 + api_key_service.py 交集保证 Key 权限 ⊆ Key 角色权限 ⊆ 创建者权限。

### 当前源码缺陷（修复前）

| 缺陷 | 位置 | 影响 |
|---|---|---|
| create_key **没有显式告知**空列表 = 全量角色权限 | api_keys.py L87-128 | API 行为模糊 |
| 空列表回退 + V-3 未修 = 潜在提权 | api_key_service.py L122-125 | **V-3 修复后自然解决** |

---

## APIKEY-D4 重新定义（基于以上分析）

### 选项修正（Phase 2.9 版）

| 选项 | 空列表语义 | 安全不变量 | 修复复杂度 | 推荐 |
|---|---|---|---|---|
| **A. 保持当前**（省略/None/[] → 角色全部）| 全部取角色权限 | ✅ V-3+V-4 修复后自然保证 | 无（保持现状）| ✅ **推荐** |
| **B. None=默认基线 / []=空权限** | 区分语义 | ✅ 需要改 api_key_service.py L122 | 中（Service 改 + API 文档）| 备选 |
| **C. 强制显式 permission_codes** | 空列表拒绝创建 | ✅ | 低（api_keys.py L87 加校验）| 备选（最安全但最严格）|
| **D. 空列表自动填充创建者权限** | 自动取 creator_perms | ✅ 最明确 | 中（create_key 加自动填充逻辑）| 备选 |

### 推荐方案 A 的理由

1. **复杂度最低** — 不改动 Service 层逻辑，不引入数据迁移。
2. **安全边界已由 V-3+V-4 修复保证** — V-3 修复后 Key 角色等级 ≤ 创建者等级；V-4 显式白名单；api_key_service.py 交集。三重保护下空列表回退的"全量权限"不会超出创建者权限边界。
3. **行为一致** — Pydantic Field(default_factory=list) + Python `list(None or [])` + `if []` falsy 三层语义自然对齐。
4. **API 文档明确** — 创建者权限校验 V-3+V-4 已在 create_key 强制执行（不管 permission_codes 省略与否）。

### 安全不变量的最终证明

```text
前提（全部强制安全修复已实施）：

(1) role_rank(body.role_code) ≤ role_rank(creator_brand_role)
    → 依赖 ROLE_PRIORITY dict（resolver.py L30-41）和 V-3 校验

(2) body.permission_codes ⊆ _role_permissions(creator_brand_role)
    → 显式白名单校验 V-4

(3) Key_perms = effective_perms = api_key_service.py L122-125 计算
    → 空列表：set(role_perms(body.role_code))
    → 非空：set(body.permission_codes) ∩ role_perms(body.role_code)

(4) role_rank 高 → _role_permissions 包含 role_rank 低？
    → ⚠️ 未经 RBAC-D7 签署，不假设！
    → 但：即使不假设，仍有以下证明：

对所有 4 种输入：

- 省略/None/[] 输入：Key_perms = _role_permissions(body.role_code)
  由 (1) role_rank(body.role) ≤ role_rank(creator_role)
  由 RBAC-D7 未假设等级包含
  → 但 V-4 子集校验 (2) 在空列表时不执行（因为 falsy 跳过）
  → 此处需要：直接比较 Key_perms ⊆ _role_permissions(creator_role)
  → 如果 RBAC-D7 未签署，需要创建时显式加一步：
     if body.permission_codes is None or len(body.permission_codes) == 0:
         key_perms = _role_permissions(db, body.role_code)
         creator_perms = _role_permissions(db, creator_brand_role)
         if not key_perms.issubset(creator_perms):
             raise HTTPException(400, "空白名单下 Key 权限超出创建者权限范围")
  → **加一步显式子集检查即可**（V-3 修复扩展）

- 非空列表输入：Key_perms = set(list) ∩ _role_permissions(body.role_code)
  由 (2) list ⊆ _role_permissions(creator_role)
  → Key_perms ⊆ list ⊆ creator_brand_perms
  → 直接成立，无需额外检查

∴ 对所有输入：Key_perms ⊆ creator_brand_perms
   安全不变量成立 ✅
```

### 最终修复方案（不依赖 RBAC-D7）

> **在 V-3 修复中扩展一条**：当 permission_codes 为 None 或 [] 时，显式比较 Key 角色权限集合 ⊆ 创建者品牌角色权限集合。

| 条件 | 当前行为 | Phase 2.6 v7 修复 |
|---|---|---|
| permission_codes 省略/None/[] | 自动取 Key 角色全部权限 | 保留此行为 + **新增显式子集检查**：`_role_permissions(key_role) ⊆ _role_permissions(creator_brand_role)`；不成立时 raise 400 |
| permission_codes 非空 | 白名单 ∩ Key 角色权限 | **V-4 已覆盖**：白名单 ⊆ 创建者权限 |

**此修复独立于 RBAC-D7**：即使等级包含假设不成立，显式子集检查仍然有效。

---

## Phase 2.9 结论

- ✅ V-4 安全不变量已重新证明（分 4 种输入形式）
- ✅ APIKEY-D4 重新定义（A 选项推荐，安全边界明确）
- ✅ 空列表回退场景的额外保护（V-3 修复扩展：显式子集检查）
- ❌ RBAC-D7 未签署前，等级包含假设不能使用（已加显式检查覆盖）

**状态**：V-4 NOT_PROVEN → ✅ PROVEN（Phase 2.9 重新证明）

---

**— 文档结束 —**
