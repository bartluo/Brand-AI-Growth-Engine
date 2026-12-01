# 阶段 16.1.1 最终端点回归矩阵（STAGE16_1_1_FINAL_ENDPOINT_REGRESSION_MATRIX）

> 任务：Stage 16.1.1 Final Fresh Regression — 迁移与前端检查 + 端点守卫回归
> 新鲜实测时间：2026-11-30 10:00 — 10:02（+08:00）
> 数据来源：路由实际导出（【新鲜实测】）+ 守卫覆盖率扫描（【新鲜实测】）+ 代码静态核对（【静态检查】）
> 机器可读明细：[backend/scripts/_endpoint_guard_matrix.json](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_endpoint_guard_matrix.json)

---

## 1. 总量与覆盖率（【新鲜实测】）

| 指标 | 本次新鲜结果 | 2026-11-29 历史基线 |
|---|---|---|
| 业务端点（需保护） | **134** | 134 |
| 已挂载显式守卫 | **134** | 134 |
| 守卫覆盖率 | **134/134 = 100.0%** | 134/134 = 100% |
| 扫描器公开白名单 | 9（含 /health /ready /docs /redoc /openapi.json + auth 3） | 9 |
| 矩阵 JSON 导出 | guarded=134、public=5、total=139 | 同口径 |

口径说明：扫描器 `scan_endpoint_permissions_0012.py` 把 docs/openapi 等系统公开路径计入"公开白名单 9"；导出脚本 `export_endpoint_guard_matrix.py` 的 PUBLIC_PREFIXES 仅含 5 个运行时业务/系统公开端点（auth register/login/refresh + health/ready），docs 类归并口径不同，故矩阵 JSON 显示 public=5。两者对"134 个业务端点 100% 受保护"的结论一致，无未保护业务端点。

扫描器原始输出：

```
业务端点总数(需保护): 134
已挂载显式守卫: 134
公开白名单端点: 9
覆盖率: 134/134 = 100.0%
所有业务端点均已挂载显式认证/权限依赖 ✓
```

---

## 2. 守卫类型分布（【新鲜实测】）

| 守卫 kind | 数量 | 含义 |
|---|---|---|
| permission | 125 | `require_permission("<code>")` 细粒度权限码 |
| authenticated | 6 | `require_authenticated()` 仅要求登录 |
| role | 3 | `require_role(...)` 角色级限制 |
| 合计 | 134 | 另有资源归属守卫 `require_resource_brand/org` 在 52 个资源端点叠加（无 .guard 标记，不计入上表，见第 4 节） |

---

## 3. 按业务模块（tag）分布（【新鲜实测】）

| 模块 tag | 受保护端点数 |
|---|---:|
| M12 内容策略引擎 | 16 |
| M10 增长主控 | 15 |
| rbac（组织/团队/成员/角色） | 15 |
| M05 GEO 内容工厂 | 12 |
| M13 增长策略引擎 | 12 |
| M02/M08 AI 可见性测试 | 9 |
| M03 知识引擎 | 7 |
| M04 官网技术诊断 | 6 |
| M09 竞品情报 | 5 |
| M06 权威信源 | 5 |
| M01 产品 | 5 |
| M02 问题库 | 5 |
| M01 品牌 | 4 |
| 后台仪表盘与报告 | 4 |
| M01 品牌事实 | 3 |
| API Key 管理 | 3 |
| commercial | 3 |
| 系统 | 2 |
| audit-logs | 2 |
| auth | 1 |
| **合计** | **134** |

---

## 4. 关键端点守卫与本次回归映射

下表把任务书第四节 8 项专项涉及的端点，与守卫类型、新鲜实测结果对应。

| 端点（方法+路径） | 主守卫 | 资源归属守卫 | 本次新鲜实测 |
|---|---|---|---|
| `GET /api/v1/rbac/organizations/{org_id}` | permission `org.view` | `_assert_org_access` | 合法 200 / 跨组织 403 |
| `GET /api/v1/rbac/organizations`（list） | permission `org.view` | 按 `ctx.org_id` 过滤 | B 列表 total=0（隔离） |
| `POST /api/v1/rbac/organizations/{org_id}/members` | permission `org.manage_users` | `_assert_org_access` | 跨组织 403，关系数 0→0 |
| `POST /api/v1/rbac/teams` | permission `team.edit` | org_admin 归属校验 | 跨组织 403，Team 数不变 |
| `GET /api/v1/rbac/teams/{team_id}/members` | permission `team.view` | `_assert_org_access` | 合法 200 / 跨组织 403 |
| `GET /api/v1/brands`（list） | authenticated | 非 super_admin 按 org 过滤 | B total=0，不含 A 品牌 |
| `GET /api/v1/brands/{brand_id}` | authenticated | BrandAccessMiddleware + can_access_brand | 本人 200 / 越权 403 / 伪 UUID 404 |
| `POST /api/v1/facts` | permission | BrandAccessMiddleware（body brand_id） | 越权写 403，fact 计数 0→0 |
| `PATCH /api/v1/facts/{fact_id}` | permission | `require_resource_brand` | 本人 200 / 跨组织真实资源 403 |
| `GET /api/v1/products/{product_id}` | permission | `require_resource_brand` | 本人 200（F-01 不再误拦） |
| `POST /api/v1/api-keys` | permission + 角色约束 | org_admin/super_admin 创建校验 | restricted/org_all 201 |
| `POST /api/v1/api-keys/{key_id}/revoke` | authenticated | 资源归属 | 本组织 200 / 跨组织 403 且 revoked_at 不变 |
| `GET /api/v1/competitors?brand_id=` | permission | query brand_id 中间件 | 越权 403（S10） |
| `GET /api/v1/growth/tasks?brand_id=` | permission | query brand_id 中间件 | 越权 403（S11） |
| `GET /api/v1/content/topics?brand_id=` | permission | query brand_id 中间件 | 越权 403（S12） |
| `GET /api/v1/website-audits?brand_id=` | permission | query brand_id 中间件 | 越权 403（S14） |
| `POST /api/v1/knowledge/search` | permission | body brand_id 中间件 | 越权 403（S05） |

完整 134 行逐端点（methods/path/tags/guards）以机器可读 JSON 为准：[_endpoint_guard_matrix.json](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_endpoint_guard_matrix.json)。

---

## 5. 资源归属守卫覆盖（【静态检查】，阶段 16.1.1 引入）

[resource_guard.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/resource_guard.py) 提供 `require_resource_brand` / `require_resource_org`，在 12 个 router、52 个按资源 ID 操作的端点叠加：

- 覆盖 router：products、facts、questions、knowledge、website_audits、ai_tests、competitors、authority、content、content_strategy、growth、growth_m13。
- 判定顺序：资源不存在 → 直接 return（端点返回 404，不泄露存在性）；宽松模式匿名放行；strict 匿名 401；super_admin 放行；其余 `ctx.can_access_brand(resource.brand_id)` 否则 403。
- 该守卫无 `.guard` 属性，因此不计入第 2 节 134 的 kind 统计，属于第二道资源级防线，与第一道路由级权限守卫正交叠加。

---

## 6. 公开（无守卫）端点白名单（【新鲜实测】，5 个运行时端点）

| 方法 | 路径 | 公开理由 |
|---|---|---|
| POST | /api/v1/auth/register | 自助注册 |
| POST | /api/v1/auth/login | 登录签发令牌 |
| POST | /api/v1/auth/refresh | 令牌刷新 |
| GET | /health | 存活探针 |
| GET | /ready | 就绪探针 |

另（扫描器口径）：/docs、/redoc、/openapi.json 为文档类公开路径。除上述外无其它无守卫业务端点。

---

## 7. 迁移与前端回归（【新鲜实测】，详见总报告第 5 节）

| 项 | 命令 | 结果 |
|---|---|---|
| Alembic head | `alembic heads` | `0013 (head)` 单头 |
| DB 当前版本 | `alembic current` | `0013 (head)` 一致 |
| 历史链 | `alembic history` | base→0001→…→0012→0013 线性，无分叉 |
| 生产库迁移/回滚实验 | — | 【未执行】任务禁止，未做 |
| 前端类型 | `npx tsc --noEmit`（cwd=frontend） | 退出码 0，0 错误 |
| 前端构建 | `npm run build` | 退出码 0，成功产出 |

---

## 8. 证据来源与未执行/阻塞标注

- 【新鲜实测】：第 1 节覆盖率、第 2/3 节分布、第 4 节状态码、第 7 节迁移与前端，均为 2026-11-30 本次真实执行。
- 【静态检查】：第 5 节资源守卫挂载范围、第 4 节守卫类型与代码位置，经路由树与源码核对。
- 【历史实测】：2026-11-29 基线 134/134、184 passed（作为对照列，本次已复现）。
- 【未执行】：生产数据库迁移/回滚；浏览器级前端 UI 授权行为验证。
- 【环境阻塞】：本次无未解除阻塞；2026-11-30 早些时候 Docker 不可用的历史阻塞已在环境恢复后解除（见总报告第 1 节）。

## 9. 结论

134 个业务端点守卫覆盖率维持 **100%**，与 2026-11-29 基线一致且本次新鲜复现；资源级归属守卫在 52 个资源端点正交叠加；公开面收敛到 5 个运行时端点 + 文档路径；迁移链 0013 单头线性，前端 tsc/build 全绿。本矩阵支持总报告的 **PASS** 结论。
