# 02 · P1-10A 攻击与回归测试报告

**授权基线：** `f46d689e046c17b953b4abdc10589218c7ab52d3`
**代码提交：** `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c`
**专项文件：** `backend/tests/test_p1_10a_org_list_and_role_boundary.py`

---

## 1. 测试环境与安全闸门

- 真实 FastAPI API（`TestClient`）+ 本地回环 PostgreSQL。
- `settings.app_env != "production"` 且 `is_production is False`；数据库主机必须为 `127.0.0.1` / `localhost`。
- 数据统一前缀 `p1a10`；模块结束按依赖顺序物理清理（`TeamMember → UserOrgMember → UserBrandPermission → Brand → Team → Organization → User`）。
- 不使用真实组织/用户；不触发外部业务动作。

## 2. 修复前攻击证据

在未修改业务代码的基线上运行专项用例：

| 用例 | 修复前结果 | 结论 |
|---|---|---|
| T1 品牌级授予 `org_admin` | **200**，返回 `{"status":"ok","role_code":"org_admin"}` | U4 角色边界漏洞复现 |
| T2 拒绝后无新记录 | **200**，品牌级 `org_admin` 记录被新增 | U4 副作用复现 |
| T7 历史品牌级 `org_admin` 枚举组织 | **200**，返回全量组织（包含其他测试组织） | U4 组织枚举复现 |
| T3 合法品牌角色授权 | 200 | 正向对照，修复前正常 |
| T6 无组织无角色用户组织列表 | 403 | 既有权限行为，无 `org.view` |

## 3. 修复后专项结果

执行：`pytest tests/test_p1_10a_org_list_and_role_boundary.py -o addopts="" -q`
结果：**15 passed, 6 warnings in 12.12s**

| 用例 | 断言 | 结果 |
|---|---|---|
| T1 品牌级 org_admin 拒绝 | 同组织 brand_manager 授予 `org_admin` → 422 | PASS |
| T2 拒绝后无记录 | 授权记录数不变；按 user+brand+role 精确查询为空 | PASS |
| T3 正常品牌角色 | 授予 `brand_manager` → 200，记录 1 条 | PASS |
| T4 组织级 org_admin 管理成员 | 添加 `viewer` → 200，`UserOrgMember` 落库 | PASS |
| T5 super_admin 管理组织管理员 | 添加 `org_admin` → 200，`UserOrgMember` 落库 | PASS |
| T6 无组织用户组织列表 | 403 且不含组织数据 | PASS |
| T7 历史品牌级 org_admin | 403，响应不含任何组织 id/name/slug | PASS |
| T8 正常 org_admin 仅见本组织 | 返回列表严格等于 `[orgA]` | PASS |
| T9 组织 A 不见组织 B | `orgB` 不在返回列表 | PASS |
| T10 super_admin 全量 | 同时包含 orgA、orgB | PASS |
| T11 strict 匿名 facts | 401 | PASS |
| T12 strict 匿名 knowledge | 401 | PASS |
| T13 strict 匿名 growth | 401 | PASS |
| T14 strict 匿名 content | 401 | PASS |
| T15 strict 已认证跨品牌 | 403 | PASS |

## 4. 无副作用验证

- T1/T2：拒绝后未新增 `UserBrandPermission`；未修改其他用户或品牌权限。
- T7：历史品牌级 `org_admin` 记录保留不动，但组织列表请求返回 403，响应正文不含任何组织 `id/name/slug`。
- 组织列表在查询前拒绝，不存在“先查后过滤”的泄露窗口。

## 5. 历史回归

执行（P0、P1-01~P1-09、Stage 16.1 / 16.1.1、RISK-BE-1 角色解析）：

```text
pytest tests/test_p0_security_closure.py \
       tests/test_p1_tenant_isolation.py \
       tests/test_p1_04_content_strategy_isolation.py \
       tests/security_audit/test_p1_05_attack_surface.py \
       tests/test_p1_06_content_generate_isolation.py \
       tests/test_p1_07_rbac_brand_membership_isolation.py \
       tests/test_p1_08_growth_approval_tenant_isolation.py \
       tests/test_p1_09_indirect_reference_integrity.py \
       tests/test_stage16_1_api_key_security.py \
       tests/test_stage16_1_1_bidirectional_auth.py \
       tests/test_stage16_1_startup_policy.py \
       tests/test_risk_be1_primary_role_fix.py \
       tests/test_risk_be1_role_demotion.py -o addopts="" -q
```

结果：**193 passed, 22 warnings in 99.99s**。

RBAC 业务回归（组织成员、团队、品牌成员管理）：

```text
pytest tests/test_stage17_wave2_2_cors_preflight.py \
       tests/test_stage17_wave2_3_cors_exposed_headers.py -o addopts="" -q
```

结果：**43 passed, 10 warnings in 17.59s**。

## 6. 全量测试

| 命令 | 结果 |
|---|---|
| `pytest`（全量） | **401 passed, 0 failed, 0 error, 0 skipped, 38 warnings in 130.86s** |
| `pytest --collect-only -q` | **401 tests collected in 0.87s，0 collection error** |

未删除测试、未跳过测试、未放宽断言、未修改测试配置。

## 7. 历史 org_admin 数据盘点（只读）

在本地隔离数据库执行只读统计：

| 指标 | 数值 |
|---|---|
| `user_brand_permissions.role_code='org_admin'` 总记录数 | 0 |
| 涉及用户数 | 0 |
| 涉及品牌数 | 0 |
| 无对应 `UserOrgMember` 的用户数 | 0 |
| `brands.org_id IS NULL` 记录数 | 140 |
| 上述 `org_admin` 记录中引用 `org_id IS NULL` 品牌的数量 | 0 |

说明：

- 本地库不存在历史品牌级 `org_admin` 记录；生产/其他环境需在执行环境单独运行同一只读盘点。
- 140 条 `org_id IS NULL` 品牌属于既有数据（与 U10 相关），本阶段不清理、不迁移。
- 即便未来出现历史品牌级 `org_admin` 记录，`list_orgs` 的 fail-closed 也已保证其无法枚举组织（T7）。
