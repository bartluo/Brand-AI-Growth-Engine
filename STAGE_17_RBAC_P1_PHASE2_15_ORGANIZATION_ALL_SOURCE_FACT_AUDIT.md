# STAGE 17 — RBAC P1 — Phase 2.15 Organization_All Source Fact Audit

| Git 四元组 | 值 |
|---|---|
| PREVIOUS_PHASE_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| AUDIT_HEAD | `3e774b2553d4d977890a54213256dff663476524` |
| SOURCE_INVESTIGATION_BASELINE | `3196152` |
| 本轮工作树 | 初始干净 → 修改 `generate_pairs.py` + 新建 `test_generate_pairs.py` + 新建 10 份 md |

---

## 0. 审计目标

本审计只针对 `organization_all` 模式（组织级全量品牌授权）相关的**真实源码行为**，区分「实际做了什么」与「没有做什么」。审计基于以下两份文件：

- **路由层**：`backend/app/routers/api_keys.py` L85–L131
- **Service 层**：`backend/app/auth/api_key_service.py` L47–L104

所有结论均可通过上述路径的行号精确复现。

---

## 1. 路由层实际做了什么（api_keys.py L85–L131）

| 行号 | 操作 | 检查性质 |
|---|---|---|
| L85 | `@router.post("", dependencies=[Depends(require_permission("api_key.manage"))])` | 依赖注入：请求者 **必须** 能通过 `require_permission("api_key.manage")` —— 但只查权限码是否存在于 Permission 表，**不查请求者是否真正拥有该码** |
| L87 | `def create_key(body: ApiKeyCreate, ctx: AuthContext = Depends(get_auth_context))` | 依赖注入：必须带 `AuthContext`（登录态） |
| L88–L89 | `if body.role_code == "super_admin": raise HTTPException` | 硬拒绝：API Key **不能**绑定 super_admin 角色 |
| L92–L97 | `if body.brand_scope_mode == "organization_all":` → L93 super_admin 放行；L94 `ctx.org_id != body.org_id` 拒绝；L96 `ctx.role_code != "org_admin"` 拒绝 | **organization_all 专属分支**：仅 super_admin 或（同 org 的 org_admin）可创建 |
| L99–L104 | 查 Role 表 → `role is None` 拒绝 | 角色存在性检查 |
| L107–L112 | 查 Permission 表有效码集合 → bad 列表非空则拒绝 | **权限码存在性检查**（只查 DB 里有没有这些码，不查请求者是否拥有这些码） |
| L115–L126 | `create_api_key(..., created_by=ctx.user_id, ...)` | 把创建者 ID 传给 Service 层 |
| L127–L128 | `except ValueError` → 400 | Service 层抛错转 HTTP 响应 |

### 路由层缺失的检查（**不存在**）

| 编号 | 缺失检查 | 影响 |
|---|---|---|
| **V-3** | `permission_codes` 是否被创建者（`ctx.user_id`）真正拥有 | 请求者可以**任意**列出权限码，只要 DB 里存在这些码就能通过——不校验创建者自身权限是否包含这些码 |
| V-X | `body.org_id` 是否等于 `ctx.org_id`（非 super_admin 时） | 只在 `organization_all` 分支隐式覆盖（L94 只在 organization_all 模式触发），restricted 模式下无此检查 |
| V-Y | `scoped_brand_ids` 是否属于 `body.org_id` | 路由层不检查，交给 Service 层 L77–L84 |

---

## 2. Service 层实际做了什么（api_key_service.py L47–L104）

| 行号 | 操作 | 检查性质 |
|---|---|---|
| L47–L59 | 函数签名：`create_api_key(db, *, name, org_id, created_by: uuid.UUID \| None, role_code="viewer", scoped_brand_ids, permission_codes, expires_at, description, brand_scope_mode="restricted")` | `created_by` 类型为 `uuid.UUID | None`，接收**创建者 ID**（不是 AuthContext 对象） |
| L68–L69 | `if role_code == "super_admin": raise ValueError` | 重复硬拒绝（路由层已做一次） |
| L70–L71 | `brand_scope_mode not in ("restricted", "organization_all")` → 拒绝 | brand_scope_mode 枚举合法性检查 |
| L72–L73 | `brand_scope_mode == "organization_all" and scoped_brand_ids` → 拒绝 | organization_all 不允许同时指定显式品牌列表 |
| L77–L84 | 显式品牌列表模式下，每个 `scoped_brand_id` 必须属于该 `org_id` | 品牌归属 org 检查 |
| L86–L103 | 构造 `ApiKey` ORM 对象 → `db.add` → `db.commit` → `db.refresh` | 写库 |

### Service 层缺失的检查（**不存在**）

| 编号 | 缺失检查 | 影响 |
|---|---|---|
| **V-1** | `created_by` 对应的用户在 DB 中是否存在 | 传入 None 或无效 UUID 均不报错 |
| **V-2** | `created_by` 的 AuthContext 是否存在、其角色/权限/品牌范围是什么 | Service 层不感知 AuthContext，`created_by` 只是一个裸 UUID |
| V-P | `permission_codes` 是否是 `role_code` 角色可用权限的**子集** | Role 可用权限集合已在 `_collect_role_permissions()`（L40–L44）实现，但 `create_api_key` **没有调用**它做校验 |
| V-Q | `permission_codes` 是否被 `created_by` 创建者自身拥有 | 完全缺失 |
| V-B | `scoped_brand_ids` 是否是 `created_by` 创建者可见品牌的子集 | 完全缺失（只检查品牌属于 org，不检查创建者是否有权访问这些品牌） |

---

## 3. super_admin vs org_admin 分支差异（L92–L97）

```
if body.brand_scope_mode == "organization_all":
    if not ctx.is_super_admin:                     # super_admin → 跳过全部检查
        if ctx.org_id != body.org_id:              # org_admin → 必须同 org
            raise HTTPException(403)
        if ctx.role_code != "org_admin":           # org_admin → 必须是 org_admin 角色
            raise HTTPException(403)
```

**差异清单**：

| 维度 | super_admin | org_admin |
|---|---|---|
| org_id 匹配 | 不需要 | **必须**等于 `body.org_id` |
| role_code | 不受限制（除了不能绑 super_admin Key） | **必须**是 `"org_admin"` |
| 绕过的检查 | `require_permission("api_key.manage")` 的**拥有权**也不检查（只查码存在性） | 同上 |
| 权限码子集校验 | 不做 | 不做 |
| 逐品牌可见校验 | 不做 | 不做 |

---

## 4. 安全不变量数学公式 + 当前可达性

### 4.1 不变式定义

**ORG_ALL-1**（请求者角色约束）: 若请求者 `R` 创建 `organization_all` Key 于组织 `O`，则 `(R.is_super_admin) ∨ (R.role_code = org_admin ∧ R.org_id = O)`。
- **当前可达性**: ✅ **已满足**（L92–L97 强制）

**ORG_ALL-2**（权限码合法性）: Key 的 `permission_codes` 全部存在于 DB Permission 表。
- **当前可达性**: ✅ **已满足**（路由层 L107–L112）

**ORG_ALL-3**（权限码包含关系）: Key 的 `permission_codes ⊆ R`（请求者自身拥有的权限集合）。
- **当前可达性**: ❌ **未满足** —— 路由层 V-3 缺失，Service 层 V-P/V-Q 均缺失

**ORG_ALL-4**（创建者有效性）: `created_by ≠ None` 且该 UUID 对应用户在 DB 中存在。
- **当前可达性**: ❌ **未满足** —— Service 层 V-1 缺失

**ORG_ALL-5**（品牌归属）: 显式品牌列表（restricted 模式）下每个品牌属于该 Key 的 org。
- **当前可达性**: ✅ **已满足**（Service 层 L77–L84）

### 4.2 综合安全状态

```
ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN
```

**原因**：ORG_ALL-3 和 ORG_ALL-4 两个关键安全不变式当前不可达。即使 super_admin 分支本身合理，org_admin 分支也未校验其权限码是否是其自身拥有权限的子集——理论上 org_admin 可创建比自己权限更宽的 Key。

---

## 5. Phase 2.14 残留事实澄清

Phase 2.14 的 `STAGE_17_RBAC_P1_PHASE2_14_ORGANIZATION_ALL_FACT_CORRECTION.md` 已正确记录：
- `create_api_key` 签名**确实**有 `created_by: uuid.UUID | None` 参数（Service 层 L52）。
- 路由层**确实**传了 `created_by=ctx.user_id`（L119）。

但 Phase 2.14 未明确的：
1. `created_by` 在 Service 层**仅被赋值给 ORM 字段**（L98），**不参与任何后续安全校验**。
2. 路由层 `require_permission("api_key.manage")` 是 FastAPI dependency，**只验证权限码存在于 Permission 表中**（由 `dependencies.py` 的 `require_permission` 实现，不含请求者拥有性检查）。
3. Service 层 `_collect_role_permissions()`（L40–L44）函数存在但**未被 `create_api_key` 调用**。

---

## 6. 结论

| 维度 | 状态 |
|---|---|
| 路由层已实现的安全检查 | 权限码存在性、org_all 角色/org 约束、role_code 合法性 |
| 路由层缺失的安全检查 | V-3（权限码拥有性） |
| Service 层已实现的安全检查 | super_admin 角色拒绝、brand_scope_mode 合法性、org_all 与 scoped_brand_ids 互斥、显式品牌归属 |
| Service 层缺失的安全检查 | V-1（created_by 有效性）、V-2（AuthContext 感知）、V-P（权限包含）、V-Q（逐品牌权限） |
| 综合安全状态 | **NOT_PROVEN** |

---

**执行声明**: 本审计由 `backend/app/routers/api_keys.py` L85–L131 和 `backend/app/auth/api_key_service.py` L47–L104 源码逐行分析驱动。所有行号可通过 `git show 3e774b2:backend/app/routers/api_keys.py` 精确还原。**未修改 backend/ 下任何文件。**

*报告生成时间：2026-12-06*
