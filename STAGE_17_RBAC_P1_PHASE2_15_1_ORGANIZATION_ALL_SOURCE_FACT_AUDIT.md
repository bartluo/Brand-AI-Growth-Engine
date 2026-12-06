# Stage 17 / RBAC P1 / Phase 2.15.1 — Organization_All Source Fact Audit

> **Phase 2.15.1 源码审计文档** — 纠正 Phase 2.15 对 `require_permission` 的错误描述，完整呈现 organization_all 创建链路的安全事实

---

## Git 四元组

| 锚点 | 值 |
|---|---|
| BASELINE_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（Phase 2.15 推送点） |
| AUDIT_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855` |
| LOCAL_HEAD | `cd4df0ddb36554c030a455c3a7cc10be9863f855`（未 commit） |
| REMOTE_MASTER_HEAD | 未知（本轮不推） |

---

## 0. 执行摘要

Phase 2.15 错误声称路由层 `require_permission("api_key.manage")` **只查权限码存在性**，不检查请求者是否拥有该权限。Phase 2.15.1 通过重新逐行审计 `dependencies.py` L112-135 发现：**L128 实际执行了 `ctx.has_any_permission(list(required_perms))`**，这是对请求者 AuthContext 的真实权限检查。

但 Service 层 `api_key_service.py` **完全未接收 AuthContext 参数**，也不检查创建者权限子集。安全不变式 `P_key_effective(b) ⊆ P_creator_grantable(b)` 仍然 **NOT IMPLEMENTED**。

**结论**：
- **路由层**：比 Phase 2.15 声称的更严格（有请求者权限检查）
- **Service 层**：比路由层声称的更松（无创建者权限验证）
- **整体安全状态**：`ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN`（不变）

---

## 1. Phase 2.15 错误纠正（SOURCE_FACT）

### 1.1 Phase 2.15 的错误声称

> *"路由层 `require_permission("api_key.manage")` — 权限码存在性（不查请求者是否拥有）"*
> — Phase 2.15 ORGANIZATION_ALL_SOURCE_FACT_AUDIT

### 1.2 Phase 2.15.1 纠正：require_permission 实际逻辑

源码路径：`backend/app/auth/dependencies.py` L112-135

```python
def require_permission(required_perms: Union[str, List[str]]):
    # ...
    def _check(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
        # L126-127: super_admin 自动通过
        if ctx.is_super_admin:
            return True
        # L128: 实际检查请求者是否拥有所需权限
        if not ctx.has_any_permission(list(required_perms)):
            raise HTTPException(status_code=403, detail=f"Missing required permission")
        return ctx
```

**关键发现**（SOURCE_FACT）：
- L128 的 `ctx.has_any_permission(list(required_perms))` 是**真实的请求者权限检查**
- 它检查 `api_key.manage` 是否存在于请求者 AuthContext 的有效权限集合中
- **Phase 2.15 关于 "只查权限码存在性" 的声称是错误的**

### 1.3 Phase 2.15 错误来源推测（DERIVED_RISK）

Phase 2.15 可能只看到了 `api_keys.py` L107-112 对 Permission 表的存在性验证，而未仔细阅读 `dependencies.py` L128 的 `ctx.has_any_permission` 调用。路由层有两处检查，Phase 2.15 遗漏了后者。

---

## 2. 路由层完整事实清单（SOURCE_FACT）

源码路径：`backend/app/routers/api_keys.py`

| 行号 | 代码段 | 功能 | 安全性质 |
|---|---|---|---|
| L85-86 | `require_permission("api_key.manage")` | FastAPI Depends 依赖 | ✓ **请求者权限检查**（纠正 Phase 2.15 错误） |
| L88-89 | `role_code == "super_admin"` 拒绝 | 硬拒绝 super_admin 角色创建 API Key | ✓ 硬安全边界 |
| L92-97 | `organization_all` 校验 | super_admin 放行；否则同 org + role_code == "org_admin" | ✓ 组织边界检查 |
| L107-112 | Permission 表查询 | permission_codes **只做数据库存在性验证** | ⚠️ 只验证权限码在表中存在，不验证创建者能否分配 |
| L119 | `created_by=ctx.user_id` 传给 Service | 传递创建者 ID | ✓ 记录创建者身份 |
| — | **无创建者权限子集检查** | — | ❌ 路由层不检查 "Key 的权限 ⊆ 创建者的权限" |

### 2.1 require_permission 调用链

```
api_keys.py L85-86: require_permission("api_key.manage")
  → dependencies.py L112: require_permission 工厂
    → dependencies.py L126: ctx.is_super_admin → return True
    → dependencies.py L128: ctx.has_any_permission(["api_key.manage"]) → 实际检查请求者权限
```

---

## 3. Service 层完整事实清单（SOURCE_FACT）

源码路径：`backend/app/auth/api_key_service.py`

### 3.1 create_api_key() 方法（L47-104）

| 行号 | 代码段 | 功能 | 安全性质 |
|---|---|---|---|
| L52 | `created_by: uuid.UUID \| None` | 存储创建者 ID 到 DB 记录 | ✓ 身份记录 |
| L68-73 | role_code != super_admin 硬拒绝 | 再次拒绝 super_admin 创建 | ✓ 重复防护 |
| L70-71 | `brand_scope_mode` 枚举合法性 | 验证 scope 字段 | ✓ 输入验证 |
| L72-73 | `organization_all` 不允许 `scoped_brand_ids` | 模式一致性检查 | ✓ 输入验证 |
| L77-84 | 显式品牌归属 org 校验 | 确保品牌属于请求者组织 | ✓ 租户隔离 |
| — | **无 AuthContext 参数** | Service 层不接收请求者 AuthContext | ❌ 关键缺失 |
| — | **无逐品牌权限集合验证** | 不检查 Key 的 permission_codes 是否在创建者的 grantable 范围内 | ❌ 关键缺失 |
| — | **无 P_key_effective ⊆ P_creator_grantable 检查** | — | ❌ 安全不变式 **NOT IMPLEMENTED** |

### 3.2 _build_context_from_record() 方法（L107-137）

| 行号 | 代码段 | 功能 | 安全性质 |
|---|---|---|---|
| L113-116 | organization_all → 组织内全部品牌 | 构建 organization_all Key 的品牌范围 | ✓ 正确 |
| L123 | `effective = record.permission_codes ∩ _role_permissions(db, record.role_code)` | **Key 自身角色的权限交集** | ⚠️ 这是 Key 自己 role 的权限，与创建者权限完全无关 |

**关键问题**（SOURCE_FACT）：L123 的交集只检查 Key 自身角色有哪些权限，完全不考虑"创建者是否有权授予这些权限"。一个只有 `api_key.view` 权限的 org_admin 理论上可以创建带 `api_key.manage` 权限的 Key（如果 Permission 表中有 `api_key.manage` 且 role_code 合法）。

---

## 4. 安全不变式状态（SOURCE_FACT → DERIVED_RISK）

### 4.1 不变式定义

```
P_key_effective(b) ⊆ P_creator_grantable(b)
对所有品牌 b
```

### 4.2 实现状态

| 组件 | 检查点 | 实现 |
|---|---|---|
| 路由层 | require_permission 检查创建者有 `api_key.manage` | ✓ 已实现 |
| 路由层 | 检查 Key 的 permission_codes ⊆ 创建者可授予集合 | ❌ **未实现** |
| Service 层 | 接收 AuthContext | ❌ **未实现**（无此参数） |
| Service 层 | 权限子集验证 | ❌ **未实现** |
| **整体** | 安全不变式 | ❌ **NOT IMPLEMENTED** |

### 4.3 Phase 2.15 vs Phase 2.15.1 修正项

| 维度 | Phase 2.15（错误） | Phase 2.15.1（正确） |
|---|---|---|
| require_permission 是否检查请求者 | 否（只查权限码存在性） | **是**（L128 ctx.has_any_permission） |
| Service 层 AuthContext 接收 | 未提及 | **未实现** |
| 安全不变式状态 | NOT_PROVEN | **NOT_PROVEN**（但原因不同） |

---

## 5. 固定治理状态（原样保留）

```
RBAC_D7_SCOPE=AMBIGUOUS_PENDING_CONFIRMATION
D7_BUSINESS_DECISION=NOT_SIGNED
ORGANIZATION_ALL_SECURITY_STATUS=NOT_PROVEN
I2_FAIL_CLOSED_STATUS=NOT_ENFORCED
IMPLEMENTATION_AUTHORIZATION=NOT_AUTHORIZED
```

---

## 6. 执行声明

- **Git HEAD**: `cd4df0ddb36554c030a455c3a7cc10be9863f855`
- **审计方法**: 逐行阅读 `backend/app/routers/api_keys.py` + `backend/app/auth/dependencies.py` + `backend/app/auth/api_key_service.py`
- **backend/ 下变更**: **0**（只读审计，未修改任何业务源码）
- **Python 版本**: 3.12.7
- **文档生成时间戳**: 2026-12-06
