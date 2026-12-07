# Phase 2.15.2 — organization_all 源码事实审计（只读）

## 1. 审计范围

**只读文件**（禁止修改）：
- `backend/app/routers/api_keys.py`
- `backend/app/auth/api_key_service.py`
- `backend/app/auth/dependencies.py`
- `backend/app/auth/resolver.py`
- `backend/app/auth/resource_guard.py`
- `backend/app/auth/context.py`

## 2. organization_all 创建流程（逐层）

### 路由层（api_keys.py L91-97）

```python
# 阶段16.1.1 F-02：organization_all 仅限 super_admin 或目标 org 的 org_admin
if body.brand_scope_mode == "organization_all":
    if not ctx.is_super_admin:
        if ctx.org_id != body.org_id:
            raise HTTPException(status_code=403, detail="无权为其他组织创建全量授权 Key")
        if ctx.role_code != "org_admin":
            raise HTTPException(status_code=403, detail="仅组织管理员可创建全量授权 Key")
```

**路由层做了**：
- ✅ organization_all 模式下校验 super_admin / org_admin
- ✅ org_admin 只能给自己组织创建
- ✅ 所有 Key 创建都需要 `api_key.manage` 权限

**路由层没做**：
- ❌ **不校验请求者是否能授予目标 role_code 的全部权限**
- ❌ 只校验 role_code 存在于 Role 表，不校验请求者权限上限
- ❌ 不校验请求者的 `permission_codes` 是否在自己的 grantable 范围内

### Service 层（api_key_service.py L47-104）

```python
def create_api_key(db, *, created_by, role_code, ...) -> tuple[ApiKey, str]:
    if role_code == "super_admin":
        raise ValueError("API Key 不允许绑定 super_admin 角色")
    if brand_scope_mode == "organization_all" and scoped_brand_ids:
        raise ValueError("organization_all 不允许同时指定 scoped_brand_ids")
    # —— 品牌归属校验 ——
    for b in scoped:
        if b not in org_brand_set:
            raise ValueError(f"品牌 {b} 不属于组织 {org_id}")
    # —— 没有 AuthContext 检查 created_by 权限上限 ——
```

**Service 层做了**：
- ✅ role_code != super_admin
- ✅ 显式品牌归属该 org
- ✅ permission_codes 在 Permission 表存在

**Service 层没做**：
- ❌ **不接收 AuthContext → 不知道 created_by 实际拥有什么权限**
- ❌ 不校验 created_by 能否授予目标 role_code
- ❌ 不校验 created_by 能否授予目标 permission_codes

### Key 生效层（api_key_service.py L107-137 `_build_context_from_record`）

```python
def _build_context_from_record(db, record):
    # 品牌范围
    if record.brand_scope_mode == "organization_all":
        brand_ids = set(select(Brand.id).where(Brand.org_id == record.org_id))
    else:
        brand_ids = {uuid.UUID(b) for b in (record.scoped_brand_ids or [])}

    # 权限：白名单 ∩ 绑定角色实际权限
    role_perms = _role_permissions(db, record.role_code)
    if record.permission_codes:
        effective = set(record.permission_codes) & role_perms
    else:
        effective = set(role_perms)
```

**关键发现**：这个交集是 **Key 权限码 ∩ Key 绑定角色权限**，**不是** 创建者权限与 Key 权限的交集！

### 权限注入层（dependencies.py L112-135 `require_permission`）

```python
def require_permission(*required_perms: str):
    async def _check(request: Request):
        ctx = get_auth_context(request)   # 来自 request.state.auth
        if ctx.is_super_admin: return True
        if not ctx.has_any_permission(list(required_perms)):
            raise HTTPException(status_code=403)
```

API Key 的权限码来自 `_build_context_from_record` 的 `effective` 集合。创建者身份完全不参与 Key 生效时的权限判定。

## 3. 安全不变量验证

理论不变量：
$$\forall b \in Brands(O): \; P_{\text{key\_effective}}(b) \subseteq P_{\text{creator\_grantable}}(b)$$

当前实现：
- Service 层不接收 creator 的 AuthContext
- Key 生效时权限 = permission_codes ∩ role_perms
- 创建者权限完全不参与 → **不变量未强制**

## 4. created_by 字段含义澄清

`ApiKey.created_by` 字段存在 = **审计用途**，不是授权校验。

代码路径：
1. 路由层把 `ctx.user_id` 作为 `created_by` 传入 Service
2. Service 存到 DB
3. 但 Service **不查询 created_by 的实际权限**

"created_by 存在" ≠ "创建者权限已校验"

## 5. 审计结论

```
ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN
I2_FAIL_CLOSED_STATUS            = NOT_ENFORCED
```

**不是说"可以利用"**，而是说：
- 路由层做了 org_admin 权限检查 → 基础门禁存在
- Service 层缺失创建者权限上限校验 → 不变量未强制
- 需要业务方确认：当前路由层门禁是否足以覆盖预期威胁模型

## 6. 禁止事项

- ❌ 不得在本轮修改 Service 层逻辑
- ❌ 不得宣称"organization_all 已安全"
- ❌ 不得为了"fail-closed"而降低功能可用性
- ❌ 不得基于猜测假设存在可利用漏洞
