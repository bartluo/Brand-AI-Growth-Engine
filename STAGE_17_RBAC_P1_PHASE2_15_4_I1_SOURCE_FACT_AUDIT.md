# Phase 2.15.4 — I-1 Source Fact Audit（只读）

**文档日期**：2026-12-07
**审计对象**：Register §零 不变量 I-1「创建者逐品牌权限校验已强制执行」
**审计方式**：只读源码复核，未修改 backend，未运行后端测试
**结论**：`I1_SOURCE_ENFORCEMENT_STATUS = NOT_PROVEN`

---

## 1. 审计文件与实测 SHA256

| # | 文件 | SHA256（本轮实测） |
|---|---|---|
| 1 | backend/app/routers/api_keys.py | `CCC725D52D41CD4D3D79EEFF119047563BA9ADEDBC3EA4749CFE5312610F372F` |
| 2 | backend/app/auth/api_key_service.py | `D980131F54FBB946CD3FE01F002169DBC019925CAE0360B56F578E7568225AF1` |
| 3 | backend/app/auth/dependencies.py | `97C05D0E72653F598BCB1B9058931B410304A139A5006D4EB95B35089F169A43` |
| 4 | backend/app/auth/resolver.py | `11B6922AAFCD097EF1D4E24D1F9CAD0F2EB7496B6E3B32587AF4EEDF4D0DE3DB` |
| 5 | backend/app/auth/context.py | `6FAE677F1FCC8FEBE49E14C1CA8489ED217D8F2B18846401687B5A7449FAC39F` |
| 6 | backend/app/auth/resource_guard.py | `EFBB0B97C4C734AA3FAF2988F7B470FA4A101EED7655AD9D3D84709BEA5DDB8C` |
| 7 | backend/app/auth/middleware.py | `3E4AFAD303215F93E499749FC6985B36F5E79668BB8F3CA138A8858D63DAD632` |

说明：以上为 `git status` 干净工作区的实测值。Phase 2.15.3 文档记录的 backend 哈希与实测不一致，属上阶段记录缺陷，本轮以实测为准（见 AUTHORITY_REGISTER_ERRATA_PROPOSAL §5）。

## 2. §4.2 逐项验证结果

| # | 验证项 | 结果 | 证据 |
|---|---|---|---|
| 1 | I-1 是否存在创建者完整 AuthContext 传入 | **否** | `create_api_key()` 签名（api_key_service.py L47-59）参数为 db/name/org_id/created_by(UUID)/role_code/…，无 AuthContext；路由调用（api_keys.py L115-126）仅传 `created_by=ctx.user_id` |
| 2 | I-1 是否实际计算创建者逐品牌 grantable permissions | **否** | backend 全库检索 `grantable` 无命中；resolver 未被 create 链路用于计算创建者可授予集 |
| 3 | I-1 是否对 Key 有效权限执行创建者授权上限子集校验 | **否** | 无 `P_key ⊆ P_creator_grantable` 任何断言；service 仅校验 brand 属于 org（L75-84） |
| 4 | 是否存在其他代码路径绕过上述门禁 | **不适用**（门禁本身不存在） | 全链路仅在路由层有角色/组织/码存在性校验 |
| 5 | 是否存在相关后端业务测试 | 有邻近测试，但无创建者可授予性测试 | `backend/tests/test_stage16_1_1_bidirectional_auth.py` L149 `test_legit_organization_all_key`；全库无 grantable/创建者权限交集测试 |
| 6 | 测试是否真正运行、是否有可信执行证据 | **未运行** | 本轮禁止运行后端业务测试；`BUSINESS_TEST_EXECUTED=NO` |

## 3. 源码事实细节

### 3.1 Service 层 [api_key_service.py L47-104](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/api_key_service.py#L47-L104)
```python
def create_api_key(db, *, name, org_id, created_by, role_code="viewer", ...):
    if role_code == "super_admin": raise ValueError(...)
    if brand_scope_mode == "organization_all" and scoped_brand_ids: raise ValueError(...)
    # 仅校验显式品牌属于该 org
    if scoped: ... if b not in org_brand_set: raise ValueError(...)
```
- `created_by` 只作为外键写入记录，未用于任何权限上限计算；
- 「逐品牌校验」实际含义是**品牌归属组织**校验，不是**创建者是否有权授予该品牌**。

### 3.2 路由层 [api_keys.py L85-126](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/api_keys.py#L85-L126)
- L86 `require_permission("api_key.manage")`：管理权限门；
- L88-89 禁止 role_code=super_admin；
- L92-97 organization_all 角色门（详见 I-2）；
- L102-112 角色存在性、权限码存在性；
- **无创建者品牌级 grantable 校验**；
- `_resolve_requester_org()`（L74-82）在 create 中**未被调用**，仅用于 revoke（L154）。因此 restricted 模式下 `body.org_id` 与请求者组织的一致性在 create 链路也无显式校验。

## 4. 与 Register 声明的矛盾

Register §零 I-1 标注「✅ create_key 逐品牌校验 V-1~V-4」。源码事实：
- V-1（调用 _resolve_requester_org）：create 未调用；
- V-2（创建者角色/品牌校验）：未实现；
- V-3（permission_codes ⊆ 创建者拥有）：未实现；
- V-4 无独立实现证据。

因此 I-1 的「已强制执行」结论无源码支撑。

## 5. 结论

```
I1_SOURCE_ENFORCEMENT_STATUS = NOT_PROVEN
```
仅存在「角色/组织/权限码存在性」基础门禁，缺少创建者可授予权限上限制约。最终是否构成安全缺陷需业务决策（D1）与后端测试，本轮不做结论。

**边界**：本审计为静态事实复核；治理脚本 95 项测试通过与本不变量无因果关系。
