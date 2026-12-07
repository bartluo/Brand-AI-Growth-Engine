# 04 · P1-07 最终验收

**授权基线：** `da71b767b4f823a181e34a2c760d3dc7a37445e4`
**代码提交：** `df4cda82f4afff2eecc1684056a6499e32299e3d`
**CI（代码提交）：** run `47795365766`，head_sha `df4cda8...`，三 Job success

---

## 1. 验收问答

| # | 问题 | 结论 | 证据 |
|---|---|---|---|
| 1 | R2 是否关闭 | **是** | grant 以 path brand_id 执行 `assert_brand_access`；T2 403、T1 422 |
| 2 | R3 是否关闭 | **是** | revoke 以 path brand_id 执行 `assert_brand_access`；T4 403 |
| 3 | body/path 不一致是否拒绝 | **是** | T1 → 422；无权限记录；攻击者仍 403 |
| 4 | 跨品牌 grant 是否拒绝 | **是** | T2 → 403；B 品牌权限数 0 |
| 5 | 跨品牌 revoke 是否拒绝 | **是** | T4 → 403；受害者记录保留且仍可访问 B |
| 6 | 数据库是否无越权副作用 | **是** | T1/T2/T4/T8 均请求前后计数与访问结果双重断言 |
| 7 | 合法同品牌管理是否正常 | **是** | T3（grant 200）、T5（revoke 200），其他品牌记录不变 |
| 8 | org_admin 是否正常 | **是** | T6 grant 200 + revoke 200 |
| 9 | API Key scope 是否正常 | **是** | T7 scope 内 200/200，scope 外 403/403，B 记录保持 `viewer` |
| 10 | super_admin 是否正常 | **是** | T9 数据库 `is_super_admin=True` 跨品牌 200 |
| 11 | P0/P1/P1-04/P1-06 是否回归 | **是** | 组合回归 138 passed；P1-05 R1/R4 与 P1-06 用例全绿 |
| 12 | 全量测试是否通过 | **是** | **351 passed, 33 warnings in 127.74s** |
| 13 | collection 是否通过 | **是** | **351 tests collected in 0.71s**，0 error |
| 14 | CI 是否通过 | **是** | Backend Tests / Database Migrations / Frontend Checks 全 success |
| 15 | 未关闭事项 | **有，不在本阶段** | R4（Growth Approval）与 P3 观察项保持登记，按授权未处理 |

## 2. 修复前后对照

| 场景 | 修复前 | 修复后 |
|---|---|---|
| R2 body=A / path=B | 200，自我授权到 B | **422**，无授权 |
| R2 body=path=B（无 B 权限） | 200，授权到 B | **403**，无授权 |
| R3 跨品牌撤销 | 200，受害者权限被删 | **403**，权限保留 |
| 同品牌 grant / revoke | 200 | **200（不变）** |
| org_admin 管理本组织品牌 | 200 | **200（不变）** |
| API Key scope 内 / 外 | 内 200 / 外可直接越权 | 内 **200** / 外 **403** |
| super_admin 跨品牌 | 200 | **200（不变）** |
| 匿名 strict | 401 | **401（不变）** |
| 不存在品牌/用户 | 404 | **404（不变，无 500）** |

## 3. 验收结论

R2、R3 已闭环：品牌成员授权与撤销均以路径真实 `brand_id` 做资源级授权，
越权请求在 ACL 读写之前被拒绝，且不产生任何数据库副作用；合法品牌管理、
org_admin、API Key scope、super_admin 与 strict 匿名语义均未回归。

**本验收只覆盖 R2/R3，不代表 R4 或全系统租户隔离完成。**
