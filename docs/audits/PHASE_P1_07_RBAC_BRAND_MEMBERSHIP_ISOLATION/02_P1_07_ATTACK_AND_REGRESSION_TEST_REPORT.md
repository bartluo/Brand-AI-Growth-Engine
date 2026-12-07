# 02 · P1-07 攻击与回归测试报告

**测试文件：** `backend/tests/test_p1_07_rbac_brand_membership_isolation.py`（新增 10 项，全部通过）
**历史测试更新：** `backend/tests/security_audit/test_p1_05_attack_surface.py`（仅 R2、R3 两个函数）
**环境：** 本地回环隔离 PostgreSQL、`APP_ENV=dev`、身份前缀 `p1a7`
**隔离闸门：** `APP_ENV=production` / `is_production=True` 直接失败；结束后物理清理

---

## 1. 修复前行为（P1-05 证据，基线 `58f8ff1`/`da71b76`）

| 攻击 | 修复前结果 |
|---|---|
| R2：path=B、body=A 自我授权 | HTTP **200**，`UserBrandPermission(attacker, B)` 新增 1 条，随后 `GET /brands/B` 由 403 变 200 |
| R3：同组织跨品牌撤销 | HTTP **200**，受害用户 `UserBrandPermission(B)` 1→0，其 `GET /brands/B` 变 403 |

---

## 2. 修复后专项用例（T1-T10）

| 编号 | 测试 | 攻击者身份 | 品牌归属 | 请求 | 修复后 | 数据库副作用验证 |
|---|---|---|---|---|---|---|
| T1 | `test_t1_body_path_mismatch_rejected` | 组织内仅品牌 A `brand_manager` | path=B，body=A | `POST /rbac/brands/B/members` | **422** | 目标用户在 B 的权限 0 条；仅攻击者自身 A 记录；攻击者 `GET /brands/B` 仍 403 |
| T2 | `test_t2_cross_brand_grant_denied` | 同上 | body=path=B | `POST /rbac/brands/B/members` | **403** | B 品牌权限数不变（0）；攻击者仍不能访问 B |
| T3 | `test_t3_same_brand_grant_succeeds` | 品牌 A `brand_manager` | A | `POST /rbac/brands/A/members` | **200** | 创建 `content_editor` 记录；其他品牌（B）权限数不变 |
| T4 | `test_t4_cross_brand_revoke_denied` | 品牌 A `brand_manager` | path=B | `DELETE /rbac/brands/B/members/{victim}` | **403** | 受害者 B 记录保留；受害者 `GET /brands/B` 仍 200 |
| T5 | `test_t5_same_brand_revoke_succeeds` | 品牌 A `brand_manager` | A | `DELETE /rbac/brands/A/members/{victim}` | **200** | 目标 A 记录删除；受害者 B 记录保留；操作者自身 A 记录保留 |
| T6 | `test_t6_org_admin_manages_own_brand` | 注册即 org_admin | 本组织品牌 | grant + revoke | **200 / 200** | 授予后可访问；撤销后记录删除 |
| T7 | `test_t7_api_key_scope_enforced` | API Key（role=org_admin，scope=[A]） | A / B | grant A、grant B、revoke B、revoke A | **200 / 403 / 403 / 200** | scope 外 B 记录保持 `viewer` 不变；scope 内 A 记录按预期创建/删除 |
| T8 | `test_t8_strict_anonymous_denied` | 匿名（`rbac_strict=True`） | A | grant + revoke | **401 / 401** | 品牌 A 权限数前后均为 0 |
| T9 | `test_t9_real_super_admin_cross_brand_allowed` | 数据库 `users.is_super_admin=True` | 其他组织品牌 B | `POST /rbac/brands/B/members` | **200** | 记录创建；目标用户可访问 B |
| T10 | `test_t10_not_found_semantics` | 真实 super_admin | 不存在品牌 / 不存在用户 | grant / revoke | **404 / 404 / 404** | 无异常 500、无权限记录变化 |

**验收口径：** 所有拒绝类用例均同时断言 HTTP 状态码 + 数据库记录数/内容 + 攻击前后品牌访问结果，
未以单一 403 作为通过条件。

---

## 3. P1-05 历史攻击用例翻转（仅 R2/R3）

`git diff -U0` 证明改动仅落在：

- `test_rbac_grant_brand_member_body_path_mismatch_escalates`（L312-339）
- `test_rbac_revoke_brand_member_cross_brand`（L360-383）

| 测试 | 原断言 | 现断言 |
|---|---|---|
| R2 | 200、B 品牌授权 +1、攻击者可访问 B | **422**、B 品牌授权 0、攻击者仍 403 |
| R3 | 200、受害者 B 记录被删、受害者 403 | **403**、受害者记录保留、受害者仍 200 |

未修改 R1（P1-06 已闭环）、R4（审批）、正向对照或其他历史测试；未新增 skip、未删除用例。

---

## 4. 执行命令与实际结果

| 命令 | 结果 |
|---|---|
| `pytest tests/test_p1_07_rbac_brand_membership_isolation.py` | **10 passed** |
| `pytest tests/test_p1_07_... tests/security_audit/test_p1_05_attack_surface.py tests/test_p1_06_... tests/test_stage16_1_1_bidirectional_auth.py tests/test_stage16_1_api_key_security.py tests/test_p0_security_closure.py tests/test_p1_tenant_isolation.py tests/test_p1_04_...` | **138 passed** |
| `pytest`（全量） | 见报告 04/05（当前结果：**351 passed**） |
| `pytest --collect-only` | 见报告 05（**351 collected，0 error**） |
