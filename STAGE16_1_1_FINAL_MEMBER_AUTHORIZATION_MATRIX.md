# 阶段 16.1.1 最终验收补证 — F-04 Team / Brand 成员管理授权矩阵

> 任务：Stage 16.1.1 — Final Acceptance Gap Closure（缺口一 / F-04）
> 实测时间窗：2026-11-30（Asia/Shanghai，+08:00）
> 执行方式：FastAPI `TestClient` 真实 HTTP + 本地 dev PostgreSQL（`bage`，127.0.0.1:5434）/ Redis（6380），`RBAC_STRICT=true`，无 mock。
> 证据脚本：[backend/scripts/_final_gap_closure.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_final_gap_closure.py)
> 原始结果：[backend/scripts/_gap_closure_results.json](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_gap_closure_results.json)
> 判定标记：PASS / FAIL / NOT IMPLEMENTED / NOT TESTED / STATIC ONLY。

---

## 1. 真实成员管理端点枚举（路由扫描，不得用旁证端点替代）

对 [app/routers/rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/rbac.py) 全量路由扫描后，**Team / Brand 成员管理**真实端点全集如下（4 个写端点 + 2 个读端点）：

| # | 方法 + 路径 | 处理函数 | 权限依赖 | 归属校验 | 成员管理类别 |
|---|---|---|---|---|---|
| E1 | `POST /api/v1/rbac/teams/members` | `add_team_member` | `require_permission("team.edit")` | team 404 后 `_assert_org_access(ctx, team.org_id,...)` | Team 新增 / 角色修改（upsert） |
| E2 | `DELETE /api/v1/rbac/teams/{team_id}/members/{user_id}` | `remove_team_member` | `require_permission("team.edit")` | team 404 后 `_assert_org_access` | Team 删除 |
| E3 | `POST /api/v1/rbac/brands/{brand_id}/members` | `grant_brand_access` | `require_permission("brand.manage_members")` | user/brand 404 后 `_assert_org_access(ctx, brand.org_id,...)` | Brand 新增 / 角色修改（upsert） |
| E4 | `DELETE /api/v1/rbac/brands/{brand_id}/members/{user_id}` | `revoke_brand_access` | `require_permission("brand.manage_members")` | brand 404 后 `_assert_org_access` | Brand 删除 |
| R1 | `GET /api/v1/rbac/teams/{team_id}/members` | `list_team_members` | `require_permission("team.view")` | `_assert_org_access` | Team 成员只读 |
| R2 | `GET /api/v1/rbac/organizations/{org_id}/members` | `list_org_members` | `require_permission("org.view")` | `_assert_org_access` | 组织成员只读（**非** Team/Brand 成员管理） |

**关键实现事实（STATIC ONLY，已逐行核对源码）**：

- E1 / E3 的 POST 为 **upsert** 语义：命中 existing 记录则 `existing.role_code = body.role_code`（角色修改），否则插入新成员。**代码库不存在独立的 `PATCH`/`PUT` 成员角色端点** → 独立角色修改接口判定 **NOT IMPLEMENTED**（见 G1.15），但角色修改能力已由 E1/E3 真实承载并在 G1.2/G1.9 实测。
- 旁证端点（**按任务要求不得替代成员管理接口**，仅作 org_id 替换边界佐证）：
  - `POST /api/v1/rbac/teams`（`create_team`，独立 `org_admin` 同组织校验）—— Team **创建**，非成员管理。
  - `POST /api/v1/rbac/organizations/{org_id}/members`（`add_org_member`，权限 `org.manage_users`）—— **组织**成员管理，非 Team/Brand 成员管理。

`_assert_org_access` 判定逻辑（[rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/rbac.py)）：`super_admin` 放行；未认证 strict 下 401；已认证但 `ctx.org_id != 资源.org_id` → 403。

---

## 2. 测试身份与受控测试数据

| 身份 | 来源 | 组织 | 角色 / 权限 |
|---|---|---|---|
| gapA（tok_a） | `POST /auth/register` 注册即 org_admin | Org-A `0c5b16d3-…dcec` | org_admin（持 team.edit / brand.manage_members） |
| gapB（tok_b） | 同上 | Org-B `dd42904b-…a9ff7` | Org-B org_admin（对 Org-A 资源为跨组织攻击者） |
| gapC（tok_c） | 注册后两层级降级 | Org-C `1929463b-…181b` | viewer（无成员管理 / 无 api_key.manage） |
| victim_user | DB 直建，不登录 | Org-A | 普通成员（被管理对象） |

受控资源：`team_a`（Org-A，`75a0bceb-…59f48`）、`brand_a`（Org-A，`2326a3ad-…c884c`）、`brand_b`（Org-B，`fcd377cc-…33988`）。所有数据带随机后缀 `RAND`，与既有数据隔离；测试后写操作均由合法用例回收或经 403 拒绝，无残留污染。

> viewer 降级要点：注册会同时写 `UserOrgMember(role_code=org_admin)` 与默认团队 `TeamMember(role_code=org_admin)`，而 `ResolvedUser` 对全部角色取并集。因此 gapC 在 **两个层级都降级为 viewer**，脚本内并以 `ResolvedUser(...).has_permission(...)` 实测确认无残留权限，避免"伪 viewer"。

---

## 3. Team 成员管理授权矩阵（E1 / E2）

DB 计数口径：目标 `(team_id, user_id)` 在 `team_members` 表的行数，操作前后各取一次。

| 用例 | 端点 | 操作身份 | 替换维度 | 期望 | 实测 HTTP | DB before → after | 判定 |
|---|---|---|---|---|---|---|---|
| G1.1 | E1 POST teams/members | gapA（本组织 org_admin） | 合法新增 viewer | 放行 | **200** | 0 → 1 | **PASS** |
| G1.2 | E1 POST teams/members | gapA | 同 body 再发，role=editor（upsert 改角色） | 放行且仅 1 行 | **200** | count=1，role=editor | **PASS** |
| G1.3 | E2 DELETE …/members/{uid} | gapA | 合法删除 | 放行 | **200** | → 0 | **PASS** |
| G1.4 | E1 POST teams/members | gapB（跨组织） | 替换 **team_id** 为 Org-A team | 拒绝 403 | **403** | 0 → 0 | **PASS** |
| G1.5 | E2 DELETE …/members/{uid} | gapB | 替换 **team_id** 越权删 | 拒绝 403 | **403** | 0 → 0 | **PASS** |
| G1.6 | E1 POST teams/members | gapB | team 仍属 A，替换 **user_id** 为 gapB 自己 | 拒绝 403（team.org_id ≠ ctx.org_id） | **403** | 0 → 0 | **PASS** |
| G1.7 | POST /rbac/teams（旁证，非成员端点） | gapB | 替换 **org_id** 建 Team | 拒绝 403 | **403** | team 总数 2 → 2 | **PASS** |
| G1.14a | E1 POST teams/members | gapA | 不存在 **team_id**（随机 UUID） | 404 不泄露 | **404** | — | **PASS** |

说明：

- G1.4–G1.6 全部在 `_assert_org_access` 处 403 中断，**未到达任何 INSERT/DELETE/UPDATE**；DB 前后行数严格相等，确认零副作用。
- G1.7 按任务书要求仅作 `org_id` 替换的边界佐证，明确标注其为 Team 创建接口而非成员管理接口，不用于替代 E1/E2 的成员管理结论。

---

## 4. Brand 成员管理授权矩阵（E3 / E4）

DB 计数口径：目标 `(brand_id, user_id)` 在 `user_brand_permissions` 表的行数，操作前后各取一次。

| 用例 | 端点 | 操作身份 | 替换维度 | 期望 | 实测 HTTP | DB before → after | 判定 |
|---|---|---|---|---|---|---|---|
| G1.8 | E3 POST brands/{a}/members | gapA | 合法新增 viewer | 放行 | **200** | 0 → 1 | **PASS** |
| G1.9 | E3 POST brands/{a}/members | gapA | 再发 role=brand_manager（upsert 改角色） | 放行且仅 1 行 | **200** | count=1，role=brand_manager | **PASS** |
| G1.10 | E4 DELETE …/members/{uid} | gapA | 合法删除 | 放行 | **200** | → 0 | **PASS** |
| G1.11 | E3 POST brands/{b}/members | gapA（对 brand_b 跨组织） | 替换 **brand_id** 为 Org-B 品牌 | 拒绝 403 | **403** | 0 → 0 | **PASS** |
| G1.12 | E4 DELETE brands/{b}/members/{uid} | gapA | 替换 **brand_id** 越权删 | 拒绝 403 | **403** | 0 → 0 | **PASS** |
| G1.13 | E3 POST brands/{a}/members | gapB | 路径 brand_id=A，body.brand_id=B 不一致 | 以路径资源归属为准 → 403 | **403** | 0 → 0 | **PASS** |
| G1.14b | E3 POST brands/{随机}/members | gapA | 不存在 **brand_id** | 拒绝且不泄露 | **403** | — | **PASS** |
| G1.14c | E3 POST brands/{a}/members | gapA | 不存在 **user_id**（随机 UUID） | 404 | **404** | — | **PASS** |

说明：

- **G1.13 路径/body 不一致**：FastAPI 以路径参数 `brand_id` 加载品牌并做归属校验，body 内 `brand_id` 不参与鉴权决策。gapB（Org-B）访问路径上的 Org-A 品牌，`_assert_org_access` 判 `ctx.org_id ≠ brand.org_id` → 403，证明**不存在用 body 字段绕过路径归属**的通道。
- **G1.14b 返回 403 而非 404 的原因**：全局 `BrandAccessMiddleware` 在端点 404 之前先对未知品牌做 fail-closed 拦截（403）。两者都拒绝操作且不泄露存在性，属安全的默认拒绝行为，故判 PASS，并在原始 JSON 记录该中间件顺序。
- G1.11–G1.13 全部 403 中断，DB 前后行数严格相等，零副作用。

---

## 5. 四类 ID 替换覆盖核对（任务书逐项）

| 替换维度 | Team 成员管理 | Brand 成员管理 | 结果 |
|---|---|---|---|
| 替换 team_id | G1.4（加）/ G1.5（删）→ 403 无副作用 | 不适用 | 已覆盖 |
| 替换 brand_id | 不适用 | G1.11（加）/ G1.12（删）/ G1.13（路径-body 不一致）→ 403 | 已覆盖 |
| 替换 user_id | G1.6 → 403 无副作用 | G1.14c 不存在 user → 404 | 已覆盖 |
| 替换 org_id | G1.7（create_team 旁证，明确非成员端点）→ 403 | org 归属经 `brand.org_id`/`team.org_id` 在 `_assert_org_access` 内强制比对，跨 org 主体均 403（G1.4–G1.13） | 已覆盖 |

每类越权写操作均提供了真实请求身份、HTTP 状态码与 DB 前后状态，满足"所有越权写操作必须检查数据库前后状态，确认无副作用"。

---

## 6. 缺口一汇总

| 判定 | 数量 | 用例 |
|---|---|---|
| PASS | 14 | G1.1–G1.14（含 G1.14a/b/c） |
| NOT IMPLEMENTED | 1 | G1.15 独立 PATCH/PUT 成员角色端点（角色修改由 POST upsert 承载，G1.2/G1.9 已实测） |
| FAIL | 0 | — |
| NOT TESTED | 0 | — |

**缺口一结论：PASS。** 所有真实存在的 Team/Brand 成员管理写端点，本组织 org_admin 合法操作放行，跨组织 org_admin 及四类 ID 替换越权全部 403/404 且 DB 零副作用；不存在的独立角色修改端点如实标记 NOT IMPLEMENTED，未虚构、未用组织成员管理或 Team 创建接口替代。无真实越权问题。
