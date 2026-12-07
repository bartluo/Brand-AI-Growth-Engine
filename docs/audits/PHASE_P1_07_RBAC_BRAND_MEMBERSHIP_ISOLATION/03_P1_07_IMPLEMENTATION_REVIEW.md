# 03 · P1-07 实施审查

**授权基线：** `da71b767b4f823a181e34a2c760d3dc7a37445e4`
**代码提交：** `df4cda82f4afff2eecc1684056a6499e32299e3d`

---

## 1. 实际修改文件

| 文件 | 类型 | 变更 |
|---|---|---|
| `backend/app/routers/rbac.py` | 业务代码 | 导入 `assert_brand_access`；grant/revoke 增加品牌级授权与 body/path 一致性检查 |
| `backend/tests/test_p1_07_rbac_brand_membership_isolation.py` | 新增测试 | T1-T10 共 10 项 |
| `backend/tests/security_audit/test_p1_05_attack_surface.py` | 历史测试 | 仅 R2、R3 两个函数断言翻转 |
| `docs/audits/PHASE_P1_07_RBAC_BRAND_MEMBERSHIP_ISOLATION/` | 新增报告 | 本目录 5 份 |

未修改：`middleware.py`、`context.py`、`resource_guard.py`、API Key 解析/创建、RBAC 种子、
`_assert_org_access`、模型、迁移、其他 RBAC/组织/团队路由、Worker、前端。

## 2. 具体代码位置（`backend/app/routers/rbac.py`）

| 行 | 内容 |
|---|---|
| L24 | `from app.auth.resource_guard import assert_brand_access` |
| L311-312 | 读取 path `Brand`；不存在 → 404「用户或品牌不存在」 |
| L313 | `_assert_org_access(ctx, brand.org_id, "管理品牌成员")`（组织前置，保留） |
| L315-316 | `if body.brand_id != brand_id: raise HTTPException(422, "body.brand_id 与路径 brand_id 不一致")` |
| **L318** | `assert_brand_access(ctx, brand_id, "POST /rbac/brands/{brand_id}/members")` |
| L319-321 | 授权通过后才读取目标 User；不存在 → 404 |
| L322 | `_validate_tenant_role` |
| L323-338 | 查询/更新/创建 `UserBrandPermission` 并 `commit` |
| L350-352 | revoke：读取 Brand；不存在 → 404 |
| L353 | `_assert_org_access(...)`（保留） |
| **L355** | `assert_brand_access(ctx, brand_id, "DELETE /rbac/brands/{brand_id}/members/{user_id}")` |
| L356-363 | 授权通过后才查询/删除 ACL 并 `commit` |

## 3. 授权顺序核对

### grant

```text
path Brand → 404 → _assert_org_access → body/path 一致性(422) → assert_brand_access(403)
→ 目标 User 查询 → role 校验 → ACL 写入 → commit
```

### revoke

```text
path Brand → 404 → _assert_org_access → assert_brand_access(403)
→ ACL 查询 → 删除 → commit
```

## 4. 是否存在“先写入后授权”

**否。** 两个函数中所有 `db.add` / `db.delete` / `db.commit` 均位于 `assert_brand_access` 之后；
授权失败时不会查询或修改 `UserBrandPermission`。body/path 不一致检查位于授权之前，
不产生副作用。

## 5. 兼容性

| 身份 | 结果 | 验证 |
|---|---|---|
| org_admin（本组织品牌） | 合法 grant/revoke | T6 |
| 品牌级 `brand_manager`（自有品牌） | 合法 grant/revoke | T3 / T5 |
| 品牌级 `brand_manager`（同组织他品牌） | 403 / 422 | T1 / T2 / T4 |
| API Key scope 内 | 合法 | T7 |
| API Key scope 外 | 403（不因 role=org_admin 放大） | T7 |
| 真实 super_admin | 跨品牌合法 | T9 |
| 租户级 `role_code=super_admin` | 不构成平台身份（`assert_brand_access` 只认 `users.is_super_admin`） | P0 回归通过 |
| 匿名 strict | 401 | T8 |
| 不存在资源 | 404，无 500 | T10 |

## 6. P1-05 历史测试 diff 范围

`git diff -U0 -- backend/tests/security_audit/test_p1_05_attack_surface.py` 显示：
hunk 仅覆盖 L312-339 与 L360-383，即：

- `test_rbac_grant_brand_member_body_path_mismatch_escalates`
- `test_rbac_revoke_brand_member_cross_brand`

R1（P1-06）、R4（审批）、正向对照与其他用例未改动。

## 7. 变更范围核对

| 授权项 | 状态 |
|---|---|
| 仅修改 `rbac.py` | 是 |
| 新增 P1-07 测试 | 是 |
| 仅更新 P1-05 的 R2/R3 两个函数 | 是 |
| 未改中间件/AuthContext/Resolver/resource_guard | 是 |
| 未改 API Key 机制/RBAC 种子 | 是 |
| 未改 `_assert_org_access` | 是 |
| 未改模型/迁移/其他 RBAC 路由/组织/团队接口 | 是 |
| 未修复 R4、未处理 P3、未启 RLS、未改前端 | 是 |

**审查结论：** 以最小改动把品牌级授权前移到所有 ACL 读写之前，复用既有
`assert_brand_access`，未削弱任何既有安全语义。
