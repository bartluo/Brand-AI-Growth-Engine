# Phase 2.15.3 — Organization-All 源码事实审计（只读）

**审计日期**：2026-12-07
**审计方式**：只读检索 + 代码阅读，未修改任何 backend 文件，未运行后端业务测试
**固定结论**：`ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN`

---

## 1. 审计范围（7 个 backend 文件 + SHA256 实测）

| # | 文件 | SHA256 |
|---|---|---|
| 1 | `backend/app/routers/api_keys.py` | `0ACF3659F97D2B238F2D05D678016B0B07246A9551681537466D53990F4877BA` |
| 2 | `backend/app/auth/api_key_service.py` | `9CC629E7438809B07D29BB19EE45E833D3E18A52F88F5A058F6D5A2F1B47F61D` |
| 3 | `backend/app/auth/dependencies.py` | `0333A10E26A9E3E4F8B99F6E290F7F04FC3963354E8553E5414927B43998B237` |
| 4 | `backend/app/auth/resolver.py` | `3F20282891D47F4292750A4100E7B89D56260F3C29E8309059F06E85A956FB28` |
| 5 | `backend/app/auth/context.py` | `D75416F553951C01B437E794F06AC57E49F535EFBE884730DF0F9743FD2E5132` |
| 6 | `backend/app/auth/resource_guard.py` | `50A22F4896B06E27B330E00B65710B17361EC86324D82C397F9B6139722C82D9` |
| 7 | `backend/app/auth/middleware.py` | `F4BE665291FE955DBB1D92755BA8F91C119EE1C355B025F979F72B4E9756D8AF` |

工作区 `git status` 证明上述文件零改动（仅两个治理脚本 modified）。

## 2. organization_all 的实际代码事实

### 2.1 路由层 [api_keys.py L91-97](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/api_keys.py#L91-L97)
```python
if body.key_scope == ApiKeyScope.ORGANIZATION_ALL:
    if requester.role_code not in (RoleCode.SUPER_ADMIN, RoleCode.ORG_ADMIN):
        raise HTTPException(status_code=403, detail="...organization_all requires super_admin/org_admin")
    if not requester.org_id or body.organization_id != requester.org_id:
        raise HTTPException(403, "...cross-organization organization_all key forbidden")
```
**事实**：这是基于**请求者角色码**（super_admin/org_admin）与**组织归属**的门禁，不是基于 RBAC-D1 决策状态的 fail-closed 门。

### 2.2 Service 层 [api_key_service.py L112-115](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/api_key_service.py#L112-L115)
`ORGANIZATION_ALL` 分支强制 `brand_ids=[]`、跳过逐品牌校验循环。仅做形态约束，无 D1 决策读取。

### 2.3 全文件检索事实
对 7 个文件检索 `RBAC-D1` / `RBAC_D1` / `decision` 关键字：
- resolver.py：无任何 RBAC-D1 / decision 匹配；
- context.py：仅 `class AuthContext`（L19），无决策门；
- resource_guard.py：无 RBAC-D1 / fail-closed 匹配；
- middleware.py：无 RBAC-D1 / fail-closed 匹配；
- dependencies.py：无 RBAC-D1 决策门；
- 全链路不存在「读取 RBAC-D1 业务决策状态并据此拒绝 organization_all」的代码路径。

## 3. RBAC-D1 仍未决（Register 权威状态）

Register §一 RBAC-D1 状态为 `UNKNOWN`：「org_admin 是否天然继承组织下全部品牌权限？」选项 A/B 未签署。
- 若答案为 B（否），则当前允许 org_admin 创建 organization_all Key 的 L92-93 路径可能越权；
- 若答案为 A（是），当前角色门方向一致；
- 在决策签署前，**安全性无法从源码事实推导为已证明**。

## 4. 与 Phase 2.15.2 结论连续性

2.15.2 已记录 `ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN`。本阶段未触碰 backend，代码事实未变，结论维持。治理脚本测试通过（70/70）仅验证离线分类工具，不构成对该业务机制的安全证明（规格明确禁止此类解释）。

## 5. 审计结论

```
ORGANIZATION_ALL_SECURITY_STATUS = NOT_PROVEN（维持）
```
存在角色级 403 门禁（部分防护事实），但无 RBAC-D1 决策门；D1 未签署前，organization_all 的安全边界不能被证明。需业务决策 + 独立后端安全测试（BUSINESS_TEST_EXECUTED=NO）后方可重新评估。
