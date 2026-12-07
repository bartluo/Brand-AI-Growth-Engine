# 01 · P1-10A 安全修复设计

**任务编号：** `PHASE-P1-10A-ORG-LIST-AND-ROLE-BOUNDARY-CLOSURE-001`
**授权基线：** `f46d689e046c17b953b4abdc10589218c7ab52d3`
**代码提交：** `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c`
**修复范围：** 仅 U4（组织列表空上下文 + 品牌级组织角色边界），并固化 U5 生产 strict 边界。

---

## 1. 漏洞链路（修复前）

1. `brand_manager`（持 `brand.manage_members`）调用 `POST /api/v1/rbac/brands/{brand_id}/members`。
2. `_validate_tenant_role` 仅拒绝 `super_admin`，允许 `org_admin`。
3. 目标用户获得 `UserBrandPermission(role_code="org_admin")`，但没有 `UserOrgMember`。
4. 目标用户登录后，Resolver 将其 `org_admin` 计入权限集（含 `org.view`），`AuthContext.org_id` 为 `None`。
5. `GET /api/v1/rbac/organizations` 的过滤条件为 `if not super_admin and ctx.org_id is not None`，空上下文下不加过滤。
6. 返回全部组织。

修复前真实复现（本地回环 PostgreSQL + FastAPI TestClient）：

| 用例 | 请求 | 修复前结果 |
|---|---|---|
| T1 | 同组织 brand_manager → 品牌级授予 `org_admin` | **200 `{"status":"ok","role_code":"org_admin"}`** |
| T2 | 同上并统计授权记录 | **200，记录被新增** |
| T7 | 无组织用户 + 历史品牌级 `org_admin` → 组织列表 | **200，返回全部组织** |
| T3 | 同组织 brand_manager → 授予 `brand_manager` | 200（正向对照） |
| T6 | 无组织、无角色用户 → 组织列表 | 403（缺少 `org.view`，系统既有行为） |

## 2. 修复设计

### 2.1 组织列表 fail-closed

`backend/app/routers/rbac.py` L132-L144：

```text
if not ctx.is_super_admin and ctx.org_id is None:
    raise HTTPException(403, "当前身份缺少组织归属，拒绝访问组织列表")
...
if not ctx.is_super_admin:
    stmt = stmt.where(Organization.id == ctx.org_id)
```

- 判断发生在组织查询之前。
- 非 super_admin 必然带组织过滤，不再存在“条件为空 → 全量”的回退路径。
- super_admin 行为不变。
- 历史品牌级 `org_admin` 记录即使保留，也无法通过该记录枚举组织。

### 2.2 品牌/团队级角色边界

`backend/app/routers/rbac.py` L74-L88 新增 `_validate_non_org_role`：

```text
_validate_tenant_role(db, role_code)       # 保留原有白名单与存在性校验
if role_code == "org_admin":
    raise HTTPException(422, "org_admin 是组织级角色，不能在{scope}级授权中授予")
```

应用点：

- L343：`grant_brand_access`（品牌级）→ 拒绝 `org_admin`。
- L289：`add_team_member`（团队级，属于同一类“非组织成员关系”的角色写入）→ 同样拒绝 `org_admin`，避免通过团队入口重复制造 `org.view + org_id=None` 组合。

保持不变：

- `POST /api/v1/rbac/organizations/{org_id}/members`（组织级成员管理）仍允许授予 `org_admin`。
- `super_admin` 管理组织成员不受影响。
- `brand_manager` / `content_editor` / `analyst` / `viewer` 等品牌角色授权保持正常。
- `super_admin` 写入仍被 `_validate_tenant_role` 拒绝（P0-02 语义不变）。

### 2.3 U5 strict 边界固化

- 不修改配置与启动策略；`backend/app/core/config.py` L99-L129 生产强制 `rbac_strict=True`、`require_api_key=True`。
- 新增 strict 回归：facts / knowledge / growth / content 匿名 `brand_id` query → 401；已认证跨品牌 → 403。

## 3. 副作用与顺序

- 角色拒绝发生在 `UserBrandPermission` / `TeamMember` 写入之前，拒绝后无新增记录。
- 组织列表拒绝发生在数据库查询之前，拒绝后不返回任何组织字段。
- `list_orgs` 判断先于 `SessionLocal()` 查询。

## 4. 修改文件

| 文件 | 变更 |
|---|---|
| `backend/app/routers/rbac.py` | 组织列表 fail-closed；品牌/团队级拒绝 `org_admin` |
| `backend/tests/test_p1_10a_org_list_and_role_boundary.py` | 新增 T1-T15 专项测试 |

## 5. 非目标

- 不处理 U10、U11、U6、U7、U8、U9。
- 不删除或迁移历史 `user_brand_permissions` 数据。
- 不修改 `/organizations/{org_id}/members` 的组织级授权语义。
- 不修改 Resolver、AuthContext、中间件、依赖、资源守卫、数据库模型、迁移、前端。
- 不启动 RLS。
