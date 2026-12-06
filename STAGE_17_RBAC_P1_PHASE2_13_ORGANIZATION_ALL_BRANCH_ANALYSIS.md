# Stage 17 / RBAC P1 / Phase 2.13 — Organization_All Branch Analysis

**PREVIOUS_HEAD**：868b619
**源码**：api_keys.py L85-128（完整追踪）
**日期**：2026-12-06
**Phase 2.12 遗漏**：super_admin 分支（L92-93 `if not ctx.is_super_admin`）

---

## 三个创建分支（CODE_CONFIRMED）

```python
# api_keys.py L92-97
if body.brand_scope_mode == "organization_all":
    if not ctx.is_super_admin:          # ← Phase 2.13 新发现
        if ctx.org_id != body.org_id:
            raise HTTPException(status_code=403, ...)
        if ctx.role_code != "org_admin":
            raise HTTPException(status_code=403, ...)
# L88-89
if body.role_code == "super_admin":
    raise HTTPException(status_code=400, ...)
```

---

## 分支 A：super_admin（ctx.is_super_admin=True）

| 检查项 | 实际行为 | 安全评估 |
|---|---|---|
| role_code ≠ super_admin | ✅ L88-89 正确拒绝 | 只有非 super_admin 角色 |
| org_id 匹配 | ❌ **跳过**（L93 `if not ctx.is_super_admin`）| 可为任意 org 创建 |
| role_code == org_admin | ❌ **跳过** | 可为任意 role_code（非 super_admin）|
| api_key.manage 权限 | ✅ L85-86 require_permission | super_admin 全局通过 |
| 创建者逐品牌权限集合校验 | ❌ **完全缺失** | 依赖隐含假设 |

**不变量分析**：Key_perms ⊆ Creator_perms(super_admin)
- Key.permission_codes 被 api_key_service.py L122-125 交集裁剪
- Key.role_code ∈ {org_admin, brand_manager, content_editor, analyst, viewer}
- 创建者 super_admin 权限 = 全系统权限（resolver L69-76）
- **理论上 Key_perms ⊆ 全系统权限 ✅**
- **但无显式 create_key 层面校验，完全依赖隐含等级包含**

---

## 分支 B：org_admin（ctx.is_super_admin=False, ctx.role_code="org_admin"）

| 检查项 | 实际行为 | 安全评估 |
|---|---|---|
| role_code ≠ super_admin | ✅ | ✅ |
| org_id 匹配 | ✅ L94 `ctx.org_id == body.org_id` | ✅ |
| role_code == org_admin | ✅ L96-97 | ✅ |
| 创建者逐品牌权限集合校验 | ❌ **缺失** | 依赖隐含假设 |

**不变量分析**：Key_perms ⊆ Creator_perms(org_admin)
- resolver L79-95：org_admin brand_roles[bid] = "org_admin" 对所有 bid ∈ O
- 创建者逐品牌权限 = _role_permissions("org_admin")（对所有 b ∈ O 相同）
- Key_perms = _role_permissions(Key.role_code) ∩ permission_codes
- **如果等级包含成立（RBAC-D7 签署）→ ✅ 条件性成立**
- **如果等级不成立 → ❌ 不成立**

---

## 分支 C：非 super_admin + 非 org_admin

api_keys.py L96-97：`ctx.role_code != "org_admin" → 403` — 正确拒绝。✅

---

## Phase 2.13 结论

| 分支 | 安全不变量 | 状态 |
|---|---|---|
| A (super_admin) | 理论上成立（依赖 role_code 限制 + 运行时裁剪）| ✅ 条件成立但无显式校验 |
| B (org_admin) | 条件性成立（依赖 RBAC-D7 等级包含）| ✅ 条件成立 |
| C | 被拒绝 | ✅ |
| **ORGANIZATION_ALL_SECURITY_STATUS** | | **NOT_PROVEN** |

---

**— 文档结束 —**
