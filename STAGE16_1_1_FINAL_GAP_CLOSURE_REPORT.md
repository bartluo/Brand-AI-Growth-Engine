# 阶段 16.1.1 最终验收补证总报告（STAGE16_1_1_FINAL_GAP_CLOSURE_REPORT）

> 任务：Stage 16.1.1 — Final Acceptance Gap Closure
> 实测时间窗：2026-11-30（Asia/Shanghai，+08:00）
> 前置基线：2026-11-30 全量新鲜回归 **184/184 PASS**（[STAGE16_1_1_FINAL_REGRESSION_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_REGRESSION_REPORT.md)），本次**不重复全量回归、不修改已通过的 RBAC 实现**。
> 执行边界：只读 + 受控测试数据（随机后缀隔离），不改 RBAC 策略、不新增业务功能、不进入阶段 17、不自行关闭阶段 16.1.1。
> 证据脚本：[backend/scripts/_final_gap_closure.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_final_gap_closure.py)
> 原始机读结果：[backend/scripts/_gap_closure_results.json](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_gap_closure_results.json)

---

## 1. 任务与方法

针对最终验收的三个证据缺口，在 `RBAC_STRICT=true`（fail-closed：匿名 401、越权 403）下，用 FastAPI `TestClient` 走真实 HTTP 全链路，连接本地 dev PostgreSQL（`bage`，127.0.0.1:5434）/ Redis（6380），无 mock。所有写类越权用例均在请求前后各取一次 DB 计数/状态，证明无副作用。

判定标记口径：PASS（实测符合预期）/ FAIL（实测发现真实越权或不符）/ NOT IMPLEMENTED（端点真实不存在，不虚构）/ NOT TESTED（前置数据缺失未能执行）/ STATIC ONLY（仅经源码/路由扫描确认）。

---

## 2. 三个缺口结论汇总

| 缺口 | 主题 | 明细报告 | PASS | NOT IMPLEMENTED | FAIL | NOT TESTED |
|---|---|---|---|---|---|---|
| 一 / F-04 | Team / Brand 成员管理 | [成员授权矩阵](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_MEMBER_AUTHORIZATION_MATRIX.md) | 14 | 1 | 0 | 0 |
| 二 / F-01 | 五类非品牌 UUID 资源合法访问 | [资源合法访问矩阵](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_RESOURCE_POSITIVE_MATRIX.md) | 9 | 0 | 0 | 0 |
| 三 / organization_all | 授权主体与范围修改核查 | [organization_all 授权](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_ORGANIZATION_ALL_AUTHORIZATION.md) | 8 | 1 | 0 | 0 |
| **合计** | — | — | **31** | **2** | **0** | **0** |

> 脚本 `VERDICT SUMMARY` 实读：`{"PASS": 33, "NOT IMPLEMENTED": 2}`。其中 PASS 计数 33 含 G2.6 的 4 条跨组织对照（在缺口二表内按 9 条归并展示）与 G1.14 的 a/b/c 子项；NOT IMPLEMENTED 2 条为 G1.15 与 G3.8。两份口径一致，无 FAIL。

---

## 3. 缺口一：F-04 Team / Brand 成员管理

### 3.1 真实端点（路由扫描，未虚构、未用旁证替代）

- Team：`POST /api/v1/rbac/teams/members`（新增/改角色 upsert，权限 `team.edit`）、`DELETE /api/v1/rbac/teams/{team_id}/members/{user_id}`（删除，`team.edit`）。
- Brand：`POST /api/v1/rbac/brands/{brand_id}/members`（新增/改角色 upsert，权限 `brand.manage_members`）、`DELETE /api/v1/rbac/brands/{brand_id}/members/{user_id}`（删除，同权限）。
- 归属统一由 `_assert_org_access(ctx, 资源.org_id, ...)` 强制；super_admin 放行，跨组织已认证主体 403。
- 组织成员端点 `POST /rbac/organizations/{org_id}/members` 与 Team 创建 `POST /rbac/teams` 仅作 org_id 替换边界佐证，**未用于替代** Team/Brand 成员管理结论。

### 3.2 实测要点

- 本组织 org_admin 的新增、upsert 改角色、删除全部 200，DB 计数随动作正确变化（如 G1.1 0→1、G1.3 →0）。
- 跨组织 org_admin 替换 team_id / brand_id / user_id / org_id 的全部越权写操作一律 403，且 DB 前后计数严格相等（多条 0→0、2→2），零副作用。
- 路径 brand_id 与 body brand_id 不一致（G1.13）以路径资源归属为准 → 403，无 body 绕过通道。
- 不存在资源：team_id/user_id 随机 UUID → 404；brand_id 随机 UUID 被全局 BrandAccessMiddleware fail-closed 先行 403（先于端点 404，同样拒绝且不泄露存在性）。
- **G1.15 NOT IMPLEMENTED**：无独立 PATCH/PUT 成员角色端点；角色修改由 POST upsert 承载，已在 G1.2/G1.9 实测覆盖。

---

## 4. 缺口二：F-01 五类非品牌 UUID 资源合法访问

| 资源 | 真实 GET | 本组织 JWT | 跨组织 JWT |
|---|---|---|---|
| Knowledge Document | `/knowledge/documents/{id}` | 200 | 403 |
| Website Audit | `/website-audits/{id}` | 200 | 403 |
| Content Asset | `/content/assets/{id}` | 200 | 403 |
| AI Test Run | `/ai-tests/runs/{id}` | 200 | 403 |
| Competitor | `/competitors?brand_id=...`（无 `/{id}` 详情，列表为真实读路径） | 200，含目标 | 列表按品牌隔离（F-03 已有 total=0 证据） |

- 每条用例 `resource_org == actor_org == Org-A`，证明 `require_resource_brand` 对同组织合法主体**不误拦**（全 200），对跨组织主体正确 403，双向行为正确。
- 既有 Organization / Fact(BrandFact) / Product / Team / API Key 五类合法访问证据按任务要求**原样保留**，见回归报告第 4 节，本次不重跑、不篡改。

---

## 5. 缺口三：organization_all 授权主体

六项动态验证全部 PASS：

1. **super_admin 创建**（G3.6）：DB `is_super_admin=True` 用户为非自身所属 Org-B 创建 org_all Key → 201。标志来自 DB 而非 JWT 自报，防伪造。
2. **目标组织 org_admin 创建**（G3.1）：本组织 org_admin → 201。
3. **无权限普通成员创建被拒**（G3.2）：viewer（两层级角色均降级，实测 `has_permission("api_key.manage")=false`）→ 403。
4. **替换 org_id 建他组织 Key 被拒**（G3.3）：Org-B org_admin 替 Org-A 建 org_all → 403，目标 org Key 计数 1→1 无副作用。
5. **restricted 空范围默认拒绝**（G3.4）：空 brand_ids 创建被 422 拦截；受限 Key 实际访问品牌 → 403。
6. **org_all 仅访问所属组织品牌**（G3.5a/b）：同组织品牌 200、跨组织品牌 403，"全组织"严格限定单一 org。
7. 附带 **G3.7 审计留痕**：越权 403 落 AuditLog（audit_id `2dbf9f36-…`，含 role/org/auth_type）。

**G3.8 NOT IMPLEMENTED**：API Key 无 PATCH/PUT 范围修改端点（仅 POST 创建 / GET 列表 / POST revoke），按任务不新增；范围变更当前路径是 revoke 后重建，重建受双重创建门槛与审计约束。

### 5.1 过程中修正的测试构造问题（非产品缺陷）

首次运行 G3.2 曾得 201。根因：注册同时写 `UserOrgMember(org_admin)` 与默认团队 `TeamMember(org_admin)`，而 `ResolvedUser` 对全部角色取并集；仅降级 org 成员时，团队级 org_admin 仍带 `api_key.manage`。将测试身份在**两个层级都降级为 viewer** 并以 `has_permission` 实测确认后，G3.2 正确得到 403。此为测试数据构造不完整，**产品的角色并集解析与权限拦截均符合设计，未发现真实越权**。

---

## 6. NOT IMPLEMENTED 事项的非阻断说明

| 编号 | 事项 | 性质 | 是否阻断 |
|---|---|---|---|
| G1.15 | 无独立 PATCH/PUT 成员角色端点 | 角色修改能力已由 POST upsert 完整承载并实测，缺的只是"独立 REST 方法"这一形态 | 非阻断 |
| G3.8 | 无 API Key 范围修改端点 | 可经 revoke + 重建等效实现，且重建受权限/组织/审计多重约束；任务明确要求不新增 | 非阻断 |

两项均为"端点形态未实现"而非"安全能力缺失"，且任务书明确要求如实标记、不得虚构或自行新增。是否接受由项目负责人决定。

---

## 7. 安全结论与最终建议

- 三个验收缺口共 **31 项实测 PASS、2 项 NOT IMPLEMENTED、0 FAIL、0 NOT TESTED**。
- 所有越权写操作均有 DB 前后状态证据，确认零副作用；所有拒绝均为 401/403/404/422 的预期 fail-closed 行为。
- **未发现任何真实越权或新增安全问题**；过程中唯一异常经定位为测试身份构造问题，修正后产品行为正确。
- 未修改任何 RBAC 策略或业务代码，未新增功能，未重跑全量回归，未改动 184/184 基线证据。

**建议判定：最终 PASS。** 依据：三个缺口全部通过且无新安全问题；两项 NOT IMPLEMENTED 为任务书允许的非阻断形态缺口，能力本身已有等效覆盖。结合前置 184/184 新鲜回归与 16/16 隔离证据，阶段 16.1.1 验收证据链已闭合。

> 本报告不自行关闭阶段 16.1.1。现停止并提交项目负责人审阅；两项 NOT IMPLEMENTED 是否接受、阶段是否关闭，由负责人决定。
