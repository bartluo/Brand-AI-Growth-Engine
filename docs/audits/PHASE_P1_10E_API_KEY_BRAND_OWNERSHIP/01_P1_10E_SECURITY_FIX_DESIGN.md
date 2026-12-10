# P1-10E 安全修复设计（U10 + API Key 角色委派边界）

## 1. 任务与基线

- 任务编号：`PHASE-P1-10E-API-KEY-BRAND-OWNERSHIP-CLOSURE-001`
- 授权基线：`dad1c8bbc4099c6c663b911e304309f6137bc2b1`
- 代码提交：`6e2faeff3099fee0795255fbea17b08c68ac2056`
- 分支：`master`
- 前置阶段：P1-10 前置审计 `f46d689e046c17b953b4abdc10589218c7ab52d3`；P1-10A 正式验收 `dad1c8bbc4099c6c663b911e304309f6137bc2b1`

## 2. 修复目标

关闭 U10：API Key 创建品牌时产生 `Brand.org_id=NULL` 的归属缺陷；同时封闭与该缺陷直接关联的 API Key 角色委派越权：

```text
brand_manager JWT
  └─ POST /api/v1/api-keys role_code=org_admin
       └─ 新 Key 继承 org_admin 权限集合
            └─ 执行请求者本人无权执行的组织级操作
```

## 3. 攻击面确认（基于授权基线源码）

### 3.1 Brand 创建入口

仓库内 `Brand` 的实际创建入口只有一处：

- `backend/app/routers/brands.py::create_brand`（基线 L41-L66）

基线逻辑：

```python
user_id = ctx.user_id
if user_id is not None:
    resolved = ResolvedUser(user_id)
    resolved.load()
    if not resolved.is_super_admin and resolved.org_roles:
        brand.org_id = next(iter(resolved.org_roles))
    db.flush()
    db.add(UserBrandPermission(...))
db.commit()
```

缺陷：

1. API Key 的 `ctx.user_id is None`，整个归属分支被跳过，品牌以 `org_id=NULL` 落库并提交成功（201）。
2. 非 super_admin JWT 若没有任何 `UserOrgMember`，同样跳过归属，产生孤儿品牌。
3. 多组织用户使用 `next(iter(resolved.org_roles))` 随机/顺序取一个组织，归属不确定。

### 3.2 API Key 创建入口

仓库内 API Key 的实际创建入口只有一处：

- `backend/app/routers/api_keys.py::create_key` → `create_api_key()`（服务层）

基线 `_authorize_key_creation()` 只校验：

- 是否认证；
- 目标 `org_id` 归属；
- `brand_scope_mode=organization_all` 是否 org_admin；
- 请求品牌是否在请求者可访问集合内。

缺失：新 Key 的 `role_code` 与请求者在**本次委派目标范围**内真实角色的比较。因此 `brand_manager` 可以创建 `role_code=org_admin` 的 Key。该 Key 的 `permission_codes` 在鉴权时由 `org_admin` 角色权限解析而来，形成越权。

> 角色优先级唯一权威：`backend/app/auth/resolver.py::ROLE_PRIORITY` / `role_rank()`：
> `super_admin(6) > org_admin(5) > brand_manager(4) > content_editor(3) > analyst(2) > viewer(1)`。

## 4. 负责人决策与设计

### 决策 1：禁止非 JWT 主体创建 Brand

实现位置：`backend/app/routers/brands.py::_resolve_creator_org_id`（L44-L79），在 `create_brand`（L81）任何写库动作之前调用。

规则：

| 身份 | 行为 |
| --- | --- |
| `ctx.is_super_admin == True` | 允许，保持既有平台级语义（`org_id` 为空），能力不变 |
| `ctx.auth_type == "api_key"` | 403 拒绝，写库前返回 |
| 匿名 / `ctx.user_id is None` 且非 super_admin | 403 拒绝 |
| 非 super_admin JWT | 必须恰好一条可信 `UserOrgMember` |

- 不使用 API Key 的 `ctx.org_id` 冒充用户组织成员关系。
- 不以 `Brand.org_id=NULL` 作为降级成功路径。
- 拒绝发生在 `Brand` 与 `UserBrandPermission` 写入之前。
- 只统计 `role_code in TENANT_ROLE_CODES` 的成员关系；非法/平台级历史角色不产生可信归属（fail-closed）。

### 决策 2：非 super_admin JWT 必须有唯一、确定的组织归属

```python
org_ids = db.execute(
    select(UserOrgMember.org_id).where(
        UserOrgMember.user_id == ctx.user_id,
        UserOrgMember.role_code.in_(TENANT_ROLE_CODES),
    )
).scalars().all()
```

- `len == 0` → 403（无组织不得创建孤儿品牌）。
- `len > 1` → 403（请求无显式组织选择字段，fail-closed，禁止 `next(iter(...))`）。
- `len == 1` → 继承该组织。
- 不从请求体、品牌 ID、客户端任意字段推导组织。
- 本阶段不扩大 API 契约，不新增组织选择字段。

创建成功后：

- `Brand.org_id` 等于该唯一可信组织；
- 创建者 `UserBrandPermission(role_code="brand_manager")` 仍按既有设计写入；
- super_admin 的 `org_id=NULL` 行为保持兼容。

### 决策 3：API Key 角色委派上限

实现位置：`backend/app/routers/api_keys.py`

- `_jwt_delegation_ceiling`（L109-L145）：计算 JWT 请求者在本次目标范围内的最高可授予角色等级。
- `_assert_delegation_role_allowed`（L147-L163）：`role_rank(body.role_code) > ceiling` → 403。
- 调用点：API Key 路径 L186；JWT `organization_all` 路径 L201；JWT `restricted` 路径 L206。全部在 `create_api_key()` 之前。

上限计算规则：

1. super_admin：不设租户级上限（既有平台管理能力），仍由既有规则禁止 `role_code=super_admin`。
2. API Key 请求者：`ceiling = role_rank(ctx.role_code)`，新 Key 不得高于原 Key 自身有效角色。
3. JWT `organization_all`：已由 `_org_admin_membership` 证明目标组织真实 org_admin，`ceiling = org_admin`。
4. JWT `restricted` + 显式品牌列表：`ceiling = min(role_rank(请求者在每个目标品牌上的真实角色))`；任一目标品牌无角色则该品牌计 0。
5. JWT `restricted` + 空品牌列表：`ceiling = max(目标组织内 UserOrgMember 角色, 请求者在目标组织各品牌上的真实角色)`，只取目标组织范围。
6. `organization_all` 仍只允许目标组织真实 org_admin。
7. `restricted` 品牌范围仍必须来自请求者真实可访问品牌。
8. 权限白名单仍在鉴权时与角色实际权限取交集（`api_key_service._build_context_from_record`），不因白名单提权。
9. 所有拒绝都发生在 `ApiKey` 记录写入之前。

不使用 `ctx.permission_codes` 聚合结果作为角色上限来源，避免“品牌 A 的 viewer + 品牌 B 的 brand_manager”被聚合为高权限。

## 5. 修改文件清单

| 文件 | 类型 | 说明 |
| --- | --- | --- |
| `backend/app/routers/brands.py` | 业务修复 | 唯一组织归属判定 + 非 JWT 拒绝，写库前 fail-closed |
| `backend/app/routers/api_keys.py` | 业务修复 | 目标范围角色委派上限 |
| `backend/tests/test_p1_10e_api_key_brand_ownership.py` | 新增测试 | T1-T15 专项测试 |
| `backend/tests/test_fact_api.py` | 测试适配（范围外必要性） | U10 关闭后匿名建品牌不再允许，helper 改为真实 JWT 创建品牌，未降低任何断言 |

未修改任何禁止模块：`auth/context.py`、`auth/resolver.py`、`auth/middleware.py`、`auth/dependencies.py`、`auth/resource_guard.py`、`auth/api_key_service.py`、`worker/`、`models/`、`alembic/`、`frontend/`。

## 6. 兼容性说明

- 合法 JWT org_admin 创建品牌：201，组织归属正确，创建者授权写入（T2）。
- super_admin 创建品牌：201，`org_id` 保持为空（T5）。
- 合法 brand_manager 创建同级/低权 Key：201（T7、T12）。
- 合法 org_admin 创建组织级 Key：201（T8）。
- 既有 API Key 认证、撤销、过期、品牌范围：无回归（T14、既有测试）。
- 既有依赖匿名创建品牌的非安全测试 `test_fact_api.py` 已最小适配为真实 JWT 路径；未删除、跳过、xfail 或放宽断言。

## 7. 残余风险

- 历史 `Brand.org_id IS NULL` 数据仅做只读盘点，未回填、未删除。
- 本阶段不处理 U6、U7、U8、U9、U11，不启动 P1-10F/B/C/D/G，不启动 RLS。
- 多组织 JWT 目前没有组织选择 API；本阶段按负责人决策 fail-closed，是否新增显式组织选择属于后续设计变更，需单独授权。
