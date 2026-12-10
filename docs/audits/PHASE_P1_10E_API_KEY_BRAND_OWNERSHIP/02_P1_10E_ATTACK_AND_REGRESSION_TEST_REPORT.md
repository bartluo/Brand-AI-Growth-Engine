# P1-10E 攻击复现与回归测试报告

## 1. 测试环境

| 项 | 值 |
| --- | --- |
| 数据库 | 本地回环 PostgreSQL（pgvector/pg16，Docker 容器 `bage-postgres`，`127.0.0.1:5434`） |
| 应用 | 真实 FastAPI `TestClient`，真实中间件/认证/Resolver/数据库 |
| 隔离闸门 | `settings.app_env != "production"`、`settings.is_production is False`、数据库主机必须为 `127.0.0.1`/`localhost` |
| 测试数据前缀 | `p1e10` |
| 清理 | 模块级 fixture 结束物理删除本阶段 User/Organization/Team/TeamMember/UserOrgMember/UserBrandPermission/Brand/ApiKey |
| 生产数据 | 未连接生产库，未修改历史真实数据 |
| 外部服务 | 未调用真实外部业务服务 |

测试期间 Docker Desktop 需保持运行；本报告所有结果均在上述本地隔离环境执行。

## 2. 修复前攻击复现

在授权基线源码（未修改业务代码）上先运行专项测试：

```text
python -m pytest tests/test_p1_10e_api_key_brand_ownership.py -o addopts="" -q
```

结果：**7 failed, 8 passed**（修复前）。

失败的 7 项即攻击成功证据：

| 测试 | 修复前实际行为 | 结论 |
| --- | --- | --- |
| T1 | 使用 `role_code=org_admin` 的 API Key 调用 `POST /api/v1/brands` → **HTTP 201**，响应 `org_id=null` | U10 成立：API Key 创建孤儿品牌 |
| T3 | 无 `UserOrgMember`、仅有历史品牌级 `org_admin` 授权的 JWT 用户创建品牌 → **HTTP 201**，`org_id=null` | 无组织 JWT 可创建孤儿品牌 |
| T4 | 拥有两个组织成员关系的 JWT 用户连续创建品牌 → **201/409/409**，首次成功并按 `next(iter(...))` 任意落组织 | 多组织随机归属成立 |
| T6 | JWT `brand_manager` 创建 `role_code=org_admin`、品牌范围 A 的 API Key → **HTTP 201** | 品牌级管理者可铸造组织级 Key |
| T9 | 以 `brand_manager` API Key 再创建 `org_admin` API Key → **HTTP 201** | API Key 可提升自身角色 |
| T12 | 用户在品牌 A 为 `viewer`、品牌 B 为 `brand_manager`，为品牌 A 委派 `brand_manager` Key → **HTTP 201** | 借用无关品牌高权限提权 |
| T13 | 拒绝场景第一个用例（API Key 铸造 org_admin）→ **HTTP 201**，出现新 Key | 拒绝不成立且存在副作用 |

修复前通过的 8 项：T2、T5、T7、T8、T10、T11、T14、T15（这些是合法路径或既有保护，说明修复没有先验破坏它们）。

## 3. 修复后专项测试结果

```text
python -m pytest tests/test_p1_10e_api_key_brand_ownership.py -o addopts="" -q
```

结果：**15 passed**（T1-T15 全部通过）。

| 编号 | 场景 | 断言 | 结果 |
| --- | --- | --- | --- |
| T1 | API Key 创建品牌 | 403；`Brand` 数量不变；无新 slug | PASS |
| T2 | JWT org_admin 创建品牌 | 201；`org_id ==` 用户唯一组织；创建者 `brand_manager` 授权存在 | PASS |
| T3 | 无组织 JWT（含历史品牌级 org_admin）创建品牌 | 403；无新增 Brand | PASS |
| T4 | 多组织 JWT 创建品牌 | 连续 3 次均 403；无新增 Brand | PASS |
| T5 | super_admin 创建品牌 | 201；`org_id is null`；创建者授权存在 | PASS |
| T6 | brand_manager 创建 org_admin Key | 403；同名 Key 数 0 | PASS |
| T7 | brand_manager 创建 viewer Key（品牌 A） | 201；role viewer；scope=[A]；org 正确 | PASS |
| T8 | org_admin 创建 organization_all viewer Key | 201；组织内品牌 200；外组织品牌 403 | PASS |
| T9 | brand_manager API Key 创建 org_admin Key | 403；同名 Key 数 0 | PASS |
| T10 | 品牌 A Key 为品牌 B 创建 Key | 403；同名 Key 数 0 | PASS |
| T11 | 普通 API Key 创建 organization_all | 403；同名 Key 数 0 | PASS |
| T12 | 品牌 A viewer / 品牌 B brand_manager 为 A 委派 | brand_manager、org_admin 均 403；viewer 201 | PASS |
| T13 | 多种拒绝场景副作用 | ApiKey 总数不变；无半成品 Key | PASS |
| T14 | 既有生命周期回归 | 合法访问 200；越权 403；撤销后 401；过期 401 | PASS |
| T15 | 历史孤儿品牌只读盘点 | 盘点前后数量一致；未写入 | PASS |

状态码均使用精确断言，未使用 `status_code in (...)` 形式的宽松断言。

## 4. 历史孤儿品牌只读盘点（T15）

在隔离测试库执行只读统计：

```json
{
  "orphan_total": 142,
  "by_team_and_status": [
    {"team_id": null, "status": "active", "count": 142}
  ],
  "team_linked": 0,
  "team_resolvable_org": 0
}
```

结论：

- `brands.org_id IS NULL` 共 142 条，全部为 `active`；
- `team_id` 全部为空，无法通过 `Team.org_id` 找到候选组织；
- 本阶段未修改任何历史品牌记录，未自动补组织归属，未删除历史品牌；
- 修复后这些历史孤儿品牌既不能作为新建品牌的成功降级路径，也不能被 API Key/无组织 JWT 继续复制。

## 5. 既有 API Key 与 P1-10A 安全回归

```text
python -m pytest tests/test_stage16_1_api_key_security.py \
  tests/test_stage16_1_1_bidirectional_auth.py \
  tests/test_stage16_1_startup_policy.py \
  tests/test_p1_tenant_isolation.py \
  tests/test_p1_10a_org_list_and_role_boundary.py -o addopts="" -q
```

结果：**71 passed**。

覆盖：

- Stage 16.1 API Key 安全（创建/撤销/作用域/组织隔离）；
- Stage 16.1.1 双向认证与品牌访问；
- Stage 16.1 启动策略（生产 strict）；
- P1 租户隔离与 API Key 作用域；
- P1-10A 组织列表 fail-closed 与品牌级角色边界。

## 6. P0/P1 历史安全回归

```text
python -m pytest tests/test_p0_security_closure.py \
  tests/test_p1_04_content_strategy_isolation.py \
  tests/test_p1_06_content_generate_isolation.py \
  tests/test_p1_07_rbac_brand_membership_isolation.py \
  tests/test_p1_08_growth_approval_tenant_isolation.py \
  tests/test_p1_09_indirect_reference_integrity.py \
  tests/test_risk_be1_primary_role_fix.py \
  tests/test_risk_be1_role_demotion.py \
  tests/test_stage16_1_auth_unification.py \
  tests/test_stage16_1_audit_identity.py \
  tests/test_stage16_1_brandout_scope.py \
  tests/test_stage16_1_endpoint_permissions.py -o addopts="" -q
```

结果：**145 passed**。

## 7. 完整后端测试与 collection

```text
python -m pytest -o addopts="" -q
```

结果：**416 passed, 38 warnings in 170.09s**（0 failed / 0 skipped / 0 errors）。

```text
python -m pytest --collect-only -q -o addopts=""
```

结果：**416 tests collected, 0 errors**。

说明：首次完整运行出现 2 个失败（`tests/test_fact_api.py`），原因是该测试 helper 依赖“匿名创建品牌”的旧行为，而该行为已被 U10 决策明确关闭。已将 helper 最小适配为真实 JWT 注册 + 创建品牌，未删除、跳过、xfail 或降低任何断言；适配后全量 416 passed。该文件属于授权范围外的必要性测试适配，已在 `03_P1_10E_IMPLEMENTATION_REVIEW.md` 单独记录。

## 8. 测试数据清理

专项测试模块结束自动清理；验证结果：

```text
p1e10 brands 0 / users 0 / orgs 0 / keys 0
```

测试适配产生的 `factapi_` 临时用户/组织/品牌也已物理清理；清理后 `brands.org_id IS NULL` 总数恢复为 142，未触碰历史数据。

## 9. 结论

- U10 的原始攻击路径已被真实 API + 真实 PostgreSQL 测试证明关闭；
- API Key 角色委派上限已生效，brand_manager 无法铸造 org_admin Key；
- API Key 不能提升自身角色、扩大品牌范围或创建 organization_all；
- 合法 JWT / super_admin / 品牌级合法委派保持兼容；
- 既有 API Key 生命周期与 P0/P1 安全回归无失败。
