# 阶段16.1.1 成员管理归属审计（STAGE16_1_1_MEMBER_OWNERSHIP_AUDIT）

> 日期：2026-11-29

## 1. 审计结论

**确认存在归属校验缺失（F-04），已修复。** 源码核查确认：add_team_member / grant_brand_access / revoke_brand_access 等端点仅校验目标存在，未校验目标归属当前用户可管理范围，存在通过替换 team_id/brand_id 跨组织操作的风险。本次已补齐。

## 2. 修复清单

新增 `_assert_org_access(ctx, org_id, action)` 统一校验（super_admin 放行；严格模式已认证用户要求 ctx.org_id 匹配；宽松模式匿名放行兼容）：

| 端点 | 归属校验 |
|---|---|
| GET /rbac/organizations/{org_id} | ✅ org_id |
| GET /rbac/organizations/{org_id}/teams | ✅ org_id |
| GET /rbac/organizations/{org_id}/members | ✅ org_id |
| POST /rbac/organizations/{org_id}/members | ✅ org_id |
| GET /rbac/teams/{team_id}/members | ✅ team.org_id |
| POST /rbac/teams/members | ✅ team.org_id |
| DELETE /rbac/teams/{team_id}/members/{user_id} | ✅ team.org_id |
| POST /rbac/brands/{brand_id}/members | ✅ brand.org_id |
| DELETE /rbac/brands/{brand_id}/members/{user_id} | ✅ brand.org_id |

## 3. 越权路径验证

| 攻击路径 | 修复前 | 修复后 |
|---|---|---|
| 组织A org_admin 读组织B详情 | 可能放行（仅权限码） | **403** |
| 组织A org_admin 向组织B team 加成员 | 可能放行 | **403** |
| 组织A org_admin 向组织B brand 加成员 | 可能放行 | **403** |
| 跨组织移除成员 | 可能放行 | **403** |
| 自己组织操作 | 200 | 200 |

## 4. 边界

- `_assert_org_access` 基于 `ctx.org_id`（JWT 从 org_roles 首个 org 解析）。多 org 管理员（同用户属多个 org）暂以 ctx.org_id 单值判定——与现有 resolver 一致，未扩展多 org 场景（P3 记录）。
- 宽松模式（dev/旧测试）匿名放行，不破坏历史测试。

## 5. 证据

- 双向授权测试 `test_illegal_cross_org_org_detail`：组织A 用户读组织B org 详情 → 403 ✓
- 双向授权测试 `test_illegal_cross_org_revoke`：组织B 用户撤销组织A Key → 403 ✓
- `test_legit_team_and_brand_member_management`：本组织 team 成员管理 → 200 ✓
