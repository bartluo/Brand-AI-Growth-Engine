# 01 · P1-07 安全修复设计（RBAC 品牌成员隔离）

**任务编号：** PHASE-P1-07-RBAC-BRAND-MEMBERSHIP-ISOLATION-001
**风险编号：** P1-05-R2（P1）、P1-05-R3（P2）
**授权基线：** `da71b767b4f823a181e34a2c760d3dc7a37445e4`
**修复文件：** `backend/app/routers/rbac.py`

---

## 1. 原始漏洞

### 1.1 R2 · 品牌成员授权（`grant_brand_access`）

原代码（修复前 `rbac.py` L303-335）：

```text
user = db.get(User, body.user_id)
brand = db.get(Brand, brand_id)
if user is None or brand is None: 404
_assert_org_access(ctx, brand.org_id, "管理品牌成员")   ← 只到组织粒度
_validate_tenant_role(...)
创建 / 更新 UserBrandPermission(brand_id=path brand_id)
```

攻击链：

1. 攻击者属于组织 A，只拥有品牌 A 的 `brand.manage_members`；
2. 请求 path `brand_id = 品牌 B`（同组织、攻击者无权限）；
3. body `brand_id = 品牌 A`（攻击者有权限）；
4. `BrandAccessMiddleware` 从 body 提取品牌 A 并放行；
5. 端点只校验“品牌 B 属于组织 A”，未校验攻击者对品牌 B 的品牌级权限；
6. 写入 `UserBrandPermission(attacker, 品牌 B)` → 立即取得品牌 B 访问能力。

### 1.2 R3 · 品牌成员撤销（`revoke_brand_access`）

原代码（修复前 `rbac.py` L338-355）只执行 `_assert_org_access(ctx, brand.org_id, ...)`，
随后直接查询并删除 `UserBrandPermission`。DELETE 无 body，路径 `/api/v1/rbac/brands/...`
也不在中间件品牌前缀 `/api/v1/brands/` 内，因此**完全没有品牌级校验**。
同组织、仅拥有品牌 A 管理权的攻击者可删除品牌 B 的成员授权。

---

## 2. 组织授权与品牌授权的差异

| 判定 | 回答的问题 | 原实现 | 缺口 |
|---|---|---|---|
| `_assert_org_access(ctx, brand.org_id)` | 你是否属于该品牌所在组织？ | 有 | 不能证明你可管理该品牌 |
| `assert_brand_access(ctx, brand_id)` | 你是否拥有该品牌访问权（含 API Key scope）？ | 缺失 | R2/R3 根因 |

**结论：组织成员身份 ≠ 该组织内所有品牌的管理权限。** 品牌级操作必须以路径真实
`brand_id` 执行资源级授权。

---

## 3. path / body 参数冲突

`UserBrandAccessAdd` 要求 body 携带 `brand_id`（`rbac.py` L99-102），而端点真正使用的是
path `brand_id`。全局中间件只解析 body 顶层 `brand_id`，两者不一致时形成
“中间件校验 A、业务操作 B”的错位。

修复策略：

- 以 **path `brand_id` 为唯一业务与授权依据**；
- body 与 path 不一致 → **422**（参数校验错误，复用项目 HTTPException 语义）；
- 一致性检查与品牌授权均位于任何 ACL 查询/写入之前。

---

## 4. 修复后的授权顺序

### 4.1 `grant_brand_access`（`rbac.py` L305-340）

```text
读取 path Brand（L311）
  ↓ 不存在 → 404 "用户或品牌不存在"
_assert_org_access(ctx, brand.org_id)            L313（组织前置）
  ↓
body.brand_id != path brand_id → 422             L315-316
  ↓
assert_brand_access(ctx, brand_id, ...)          L318（品牌级授权）
  ↓
读取目标 User；不存在 → 404                       L319-321
  ↓
_validate_tenant_role(db, body.role_code)        L322
  ↓
查询/创建/更新 UserBrandPermission（L323-338）
  ↓
db.commit()
```

### 4.2 `revoke_brand_access`（`rbac.py` L347-364）

```text
读取 path Brand
  ↓ 不存在 → 404 "品牌不存在"
_assert_org_access(ctx, brand.org_id)            L353（组织前置）
  ↓
assert_brand_access(ctx, brand_id, ...)          L355（品牌级授权）
  ↓
查询 UserBrandPermission
  ↓
db.delete + db.commit()
```

越权请求在 `assert_brand_access` 处返回 403，不会进入 ACL 查询或删除。

---

## 5. 复用的既有权限机制

- `assert_brand_access`（`backend/app/auth/resource_guard.py` L26-48），未修改：
  - 真实 `users.is_super_admin` → 放行；
  - 未认证：strict → 401；宽松模式保留历史匿名兼容；
  - JWT：必须命中 `ctx.can_access_brand(brand_id)`；
  - API Key：必须命中 Key 的 `scoped_brand_ids`，**不因 role_code=org_admin 放大 scope**；
  - 无权限 → 403，带 `X-RBAC-Error: RBAC_BRAND_ACCESS_DENIED`。
- org_admin 的合法能力来自 Resolver 给组织管理员授予的 `brand_ids`，因此新增品牌校验
  不会误伤（T6 验证）。
- 未修改 `AuthContext`、Resolver、中间件、API Key 解析、角色种子、`_assert_org_access`。

---

## 6. 不在本阶段范围

- 不修复 R4（Growth Approval）、不处理 P3；
- 不修改组织成员/团队成员接口、其他 RBAC 路由；
- 不修改模型、迁移、Worker、前端、RLS。
