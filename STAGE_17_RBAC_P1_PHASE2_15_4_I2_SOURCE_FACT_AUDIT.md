# Phase 2.15.4 — I-2 Source Fact Audit（只读）

**文档日期**：2026-12-07
**审计对象**：Register §零 不变量 I-2「organization_all Key 在 RBAC-D1 未决前 fail-closed」
**结论**：`I2_SOURCE_ENFORCEMENT_STATUS = NOT_ENFORCED`

---

## 1. §4.2 逐项验证

| # | 验证项 | 结果 | 证据 |
|---|---|---|---|
| 1 | I-2 是否实际读取 RBAC-D1 决策状态 | **否** | backend 全库检索 `RBAC-D1` / `RBAC_D1` / `decision_status` 零命中 |
| 2 | I-2 是否在 RBAC-D1 未决时拒绝 organization_all | **否** | 拒绝条件是角色（L92-97），与 D1 决策无关 |
| 3 | 是否存在其他代码路径绕过门禁 | 见 §3 | 组织级 Key 生效路径依赖 `brand_scope_mode=organization_all` 展开全组织品牌 |
| 4 | 是否存在相关后端测试 | 有 organization_all 正向测试 | `test_stage16_1_1_bidirectional_auth.py` L149-160 |
| 5 | 测试是否真正运行 | **未运行** | `BUSINESS_TEST_EXECUTED=NO` |

## 2. 实际门禁（真实代码）

[api_keys.py L91-97](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/api_keys.py#L91-L97)：
```python
if body.brand_scope_mode == "organization_all":
    if not ctx.is_super_admin:
        if ctx.org_id != body.org_id:
            raise HTTPException(403, "无权为其他组织创建全量授权 Key")
        if ctx.role_code != "org_admin":
            raise HTTPException(403, "仅组织管理员可创建全量授权 Key")
```
- 这是**角色门**（super_admin / 本组织 org_admin），不是**决策门**（RBAC-D1 是否已签署）；
- D1 未签署期间，本组织 org_admin 仍可通过 201 创建 organization_all Key；
- `_build_context_from_record`（api_key_service.py L107-134）对 organization_all 直接展开组织内全部品牌（L110-113），无 D1 前置判断。

## 3. 组织级 Key 生效事实

[api_key_service.py L107-125](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/api_key_service.py#L107-L125)：
- organization_all → `brand_ids = org 下全部品牌`；
- `effective = set(record.permission_codes) & role_perms`（L122-123）；
- 无任何「D1 未决 → 拒绝/降级」分支。

## 4. 结论

```
I2_SOURCE_ENFORCEMENT_STATUS = NOT_ENFORCED
```
不存在「RBAC-D1 未决 fail-closed」实现；现有 403 仅为角色/组织边界。Register §零 I-2 的「✅ 禁止创建（raise 403）」与源码事实不符。

## 5. 边界

- 本结论为源码层「未实施」判定，不等于已确认可利用漏洞（取决于 D1 业务答案）；
- 未运行后端构造请求验证，`BUSINESS_TEST_EXECUTED=NO`；
- 若 D1 最终选择「org_admin 天然继承组织内全部品牌权限」，当前行为可能符合预期；在签署前不能宣称已证明安全。
