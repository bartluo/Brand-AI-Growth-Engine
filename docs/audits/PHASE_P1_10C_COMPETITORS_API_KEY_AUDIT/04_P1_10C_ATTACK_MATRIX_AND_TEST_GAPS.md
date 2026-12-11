# 04 — P1-10C 攻击矩阵与测试缺口

- 阶段：`PHASE-P1-10C-COMPETITORS-API-KEY-DEFENSE-IN-DEPTH-AUDIT-001`
- 性质：只读审计
- 基线：`93953bcf692d7fbcb00ed3229ca376f36e3021ed`

## 1. 攻击矩阵 A1–A12

图例：**拒绝**=有代码证据证明被拦截；**通过**=合法访问；**不适用**=当前基线无该入口（附代码证据）。
“测试覆盖”列取值：`✅ 已有真实断言` / `⚠ 有同类断言但非 Competitors` / `❌ 无`。

| 场景 | 攻击方式 | 预期 | 实际结论 | 生效防线（文件:行） | 测试覆盖 |
|---|---|---|---|---|---|
| A1 | Brand A API Key（org1）读 org2 Brand B 的 Competitor | 拒绝 | **拒绝** | `middleware.py` L168–L169 → L194–L202（403 `RBAC_BRAND_ACCESS_DENIED`） | ⚠ `test_cross_org_brand_403` L120–L134（仅 `/brands/{id}`） |
| A2 | 同组织 Brand A API Key 读 Brand A2 的 Competitor | 拒绝 | **拒绝** | 同上；`ctx.brand_ids` 仅含 scoped 品牌（`api_key_service.py` L117–L118） | ⚠ `test_scope_brand_200_other_brand_403` L99–L117（仅 `/brands/{id}`） |
| A3 | Brand A API Key 修改 Brand A2 的 Competitor | 拒绝 | **拒绝** | `require_resource_brand` L86–L90（403），早于 `setattr`（`competitors.py` L85） | ❌ 无 Competitors 覆盖 |
| A4 | Brand A API Key 删除 Brand A2 的 Competitor | 拒绝 | **不适用** | `competitors.py` 无 `@router.delete`（仅 L30/L49/L71/L101/L109 五个装饰器） | ❌（无入口） |
| A5 | API Key scope 不匹配（缺 `competitor.view` / `competitor.edit`） | 拒绝 | **拒绝** | `require_permission` L142–L146（403）；权限=白名单∩角色（`api_key_service.py` L120–L125） | ⚠ `test_permission_codes_intersection_no_escalation` L184–L198（仅验证交集，不验证路由 403） |
| A6 | API Key 已撤销 | 拒绝 | **拒绝** | `authenticate_db_key` L149（`status != "active" or revoked_at is not None` → None）→ 匿名 → `require_permission` L136–L138 / 中间件 L181–L185（401） | ⚠ `test_revoked_key_401` L137–L150；`test_t12_revoked_after_enqueue_rejected` L693 |
| A7 | API Key 已过期 | 拒绝 | **拒绝** | `authenticate_db_key` L151–L158（`exp < now` → None） | ⚠ `test_expired_key_401` L153–L163；`test_t13_expired_after_enqueue_rejected` L706 |
| A8 | API Key `status` 非 active（如 disabled） | 拒绝 | **拒绝** | `authenticate_db_key` L149（`record.status != "active"`） | ❌ 无专门断言（仅覆盖 revoked/expired/deleted） |
| A9 | 通过子资源 ID 间接访问他品牌数据 | 拒绝 | **拒绝** | R5 `require_resource_brand(Competitor,"competitor_id")` L109–L111；快照无独立路由 | ❌ 无 |
| A10 | 后台任务执行时 API Key 已撤销 | 拒绝 | **拒绝** | `worker/queue.py` L445–L447 → `_verify_api_key_authorization` L349–L414（fail-closed） | ⚠ `test_t12` L693–L705（`content` 任务；`competitor_scan` 未覆盖） |
| A11 | 客户端伪造 `brand_id` / `org_id` | 拒绝 | **拒绝** | `org_id` 无任何 Competitors 入参；`brand_id` 由中间件 L168–L171 校验；PATCH schema 无 `brand_id`（`schemas/competitor.py` L23–L34） | ❌ 无 Competitors 覆盖 |
| A12 | 合法同品牌请求 | 正常工作 | **通过** | 中间件放行 → `require_permission` 放行 → 查询/写入正常 | ❌ 无 Competitors API Key 覆盖 |

### 1.1 逐项证据补充

**A1 / A2（读越权）**

`BrandAccessMiddleware.dispatch`（`auth/middleware.py` L156–L207）：

```python
brand_id = self._extract_from_path(path)                      # L166
if brand_id is None: brand_id = self._extract_from_query(...)  # L168-169
if brand_id is None and request.method in ("POST","PUT","PATCH"):
    brand_id, body = await self._extract_from_body(request)    # L170-171
...
if not ctx.can_access_brand(brand_id):                         # L194
    raise JSONResponse(403, {"code":"RBAC_BRAND_ACCESS_DENIED"}) # L199-202
```

`AuthContext.can_access_brand`（`auth/context.py` L35–L45）：`anonymous → False`；
`super_admin → True`；否则 `uuid.UUID(str(brand_id)) in self.brand_ids`。

因此 A1/A2 在中间件层被拒绝，与 `competitors._check_brand` 是否跳过 API Key 无关。

**A3（改越权）**

`require_resource_brand(Competitor, "competitor_id")`（`resource_guard.py` L51–L91）：
L73–L75 资源不存在 return；L86–L90 `not ctx.can_access_brand(resource.brand_id)` → 403。
该依赖在端点函数 `update_competitor`（L74）执行**之前**运行，故拒绝发生在任何写入前。
另 `CompetitorUpdate`（`schemas/competitor.py` L23–L34）无 `brand_id` 字段，
`payload.model_dump(exclude_unset=True)`（L79）不可能包含 `brand_id`，杜绝“改品牌归属”。

**A4（删越权，不适用）**

`routers/competitors.py` 全文仅 5 个路由装饰器（L30、L49、L71、L101、L109），
无 `delete` 方法。全仓库 `grep "@router.delete"` 在 competitors 相关文件无命中。
不存在删除入口 → 无法构造 A4 攻击面。**这不是“已修复”，而是“入口不存在”**；
若未来新增 DELETE，必须复用 `require_resource_brand`。

**A5（scope 不匹配）**

`require_permission`（`auth/dependencies.py` L126–L149）：
L128–L131 宽松模式且匿名 → 放行；L132–L133 已认证但无权限 → 403 `RBAC_PERMISSION_DENIED`；
L136–L138 strict 且未认证 → 401。
API Key 的 `permission_codes` 来自 `白名单 ∩ 角色权限`（`api_key_service.py` L120–L125）。
`competitor.edit` 仅 `org_admin`/`brand_manager` 拥有（0012 迁移 L44、L47）。

**A6 / A7 / A8（Key 生命周期）**

`authenticate_db_key`（`api_key_service.py` L140–L162）每次请求读库：

```python
record = db.execute(select(ApiKey).where(ApiKey.key_hash == digest)).scalar_one_or_none()  # L146-148
if record is None or record.status != "active" or record.revoked_at is not None:            # L149
    return None
if record.expires_at is not None:
    ...
    if exp < now: return None                                                               # L157-158
```

返回 None → `AuthMiddleware` L133–L136 降级为匿名并写 `rbac_auth_error` →
strict 模式下 `require_permission` L136–L138 或中间件 L181–L185 返回 401。
**不存在“禁用/撤销后仍可访问”的窗口**（无缓存、无登录快照）。

A8 与 A6 共用 L149 同一条件，逻辑已覆盖；但测试**没有**构造 `status="disabled"` 的 Key。

**A9（子资源间接访问）**

`competitor_history`（`competitor/compare.py` L108–L126）L113–L117 **只按
`CompetitorSnapshot.competitor_id == comp_uuid` 查询，无品牌过滤**；其安全完全依赖
路由 `history`（`competitors.py` L109–L113）的 `require_resource_brand`。
由于不存在“快照直读”路由，A9 的唯一入口即 R5，已被守卫覆盖。

**A10（后台任务）**

`run_growth_agent`（`worker/queue.py` L599–L633）：
L606–L607 取 `entity_id`/`expected_brand_id`；L612–L615 `db.get(AgentRun, entity_id)`；
L618–L625 调 `_verify_entity_and_authorize(run.brand_id, expected_brand_id, source, ...)`。
`_verify_entity_and_authorize`（L417–L452）：L426–L429 实体品牌必须等于任务品牌；
L445–L447 `source == "api_key"` → `_verify_api_key_authorization`。
`_verify_api_key_authorization`（L349–L414）读库校验 Key 存在/active/未撤销/未过期/
org 归属/品牌作用域，异常一律 fail-closed。

因此 A10 在 Worker 执行期被拒绝。**注意**：`competitor_scan` 工具本身
（`growth/tools.py` L268–L271）无内建品牌断言，安全性依赖上述 Worker 校验。

**A11（伪造 brand_id / org_id）**

- `org_id`：Competitors 5 个路由的参数签名（`competitors.py` L32–L39、L51–L52、L74–L75、
  L103–L104、L112）均无 `org_id`；`AuthContext.org_id` 仅来自 Key 记录（`api_key_service.py` L131）。
- `brand_id`：R1/R2/R4 由中间件提取并校验（L168–L171、L194–L202）；
  R3/R5 由 `require_resource_brand` 读库真实归属校验。
- PATCH body：`CompetitorUpdate` 无 `brand_id`（`schemas/competitor.py` L23–L34）。
- 中间件 body 提取不检查 Content-Type（L245–L248），比 FastAPI 更严格；
  若 body 不可 JSON 解析，FastAPI 会因 Content-Type 返回 422，无写入。

**A12（合法同品牌）**

JWT：中间件放行 + `_check_brand` L24–L27 放行 + `require_permission` 放行。
API Key：中间件放行（品牌命中 `ctx.brand_ids`）+ `require_permission` 放行
（角色含 `competitor.view`/`competitor.edit`）+ R3/R5 的 `require_resource_brand` 放行。
**当前无任何测试用 API Key 调用 Competitors 端点验证 200**。

## 2. 现有测试覆盖盘点（逐文件真实断言）

### 2.1 `backend/tests/test_competitor_compare.py`（14 行）

| 测试 | 行号 | 真实断言 | 覆盖对象 |
|---|---|---|---|
| `test_feature_diff_matrix` | L5–L10 | `diff["shared"] == ["a"]`、`diff["brand_only"] == ["b"]`、`diff["competitor_only"] == ["c"]`、`diff["coverage"] == 1/3` | 纯函数 `feature_diff` |
| `test_feature_diff_empty_brand` | L13–L14 | `diff["coverage"] is None` | 纯函数空品牌分支 |

结论：**无任何 HTTP/认证/品牌归属断言**。

### 2.2 `backend/tests/test_stage16_1_api_key_security.py`（13 个测试）

| 测试 | 行号 | 真实断言 | 涉及端点 |
|---|---|---|---|
| `test_plaintext_returned_once_and_hashed` | L57 | 明文仅返回一次 + 库存哈希 | 服务层 |
| `test_super_admin_role_forbidden` | L77 | `create_api_key(role_code="super_admin")` 抛错 | 服务层 |
| `test_cross_org_brand_scope_rejected` | L86 | 跨组织 scoped 品牌被拒绝 | 服务层 |
| `test_scope_brand_200_other_brand_403` | L99–L117 | 作用域内 `/brands/{id}` → **200**；同组织未授权品牌 → **403** | `/api/v1/brands/{id}` |
| `test_cross_org_brand_403` | L120–L134 | 跨组织 `/brands/{id}` → **403** | `/api/v1/brands/{id}` |
| `test_revoked_key_401` | L137–L150 | `record.status == "revoked"`；`authenticate_db_key(plaintext) is None` | 服务层 |
| `test_expired_key_401` | L153–L163 | `authenticate_db_key(plaintext) is None` | 服务层 |
| `test_static_env_key_default_converged` | L166–L181 | `len(ctx.brand_ids) == 0`；`/brands/{id}` → **403** | `/api/v1/brands/{id}` |
| `test_permission_codes_intersection_no_escalation` | L184–L198 | `"content.edit" not in ctx.permission_codes`；`"brand.view" in ctx.permission_codes` | 服务层 |
| `test_list_endpoint_hides_plaintext` | L201 | 列表响应不含明文 | `/api/v1/api-keys` |
| `test_fake_key_not_authenticated` | L215 | 伪造 Key → 匿名 | 服务层 |
| `test_deleted_db_key_rejected` | L224 | 删除记录后 `authenticate_db_key` 返回 None | 服务层 |
| `test_duplicate_plaintext_not_stored` | L239 | 库存无明文 | 服务层 |

结论：品牌隔离的 HTTP 断言**只针对 `/api/v1/brands/{id}`**，**未涉及 Competitors 任何端点**。

### 2.3 `backend/tests/test_p1_10f_api_key_worker_authorization.py`（21 个测试）

- T6–T9（L568–L662）：入队身份（JWT 保留用户身份 / API Key 携带 DB Key ID / 拒绝 system source / 未知 source）。
- T10–T21（L663–L848）：Worker 授权矩阵——restricted/organization_all 授权、撤销后拒绝
  （`test_t12` L693）、过期后拒绝（`test_t13` L706）、品牌越界（`test_t14` L719）、
  org 不匹配（`test_t15` L732）、实体品牌不匹配（`test_t16` L745）、缺 api_key_id（`test_t17` L758）、
  不存在的 api_key_id（`test_t18` L769）、未知 scope mode（`test_t19` L780）、JWT 撤销后拒绝（`test_t20` L793）。
- T22–T26（L912–L935）：五类任务端到端，经 `_api_key_task_e2e`（L853–L910）断言
  入队参数含 `source=api_key`、`api_key_id`、`brand_id`、`entity_id`，明文不入队；
  Worker 合法执行 `status=="ok"`；撤销后拒绝；过期后拒绝。

**关键缺口**：`agent` 类端到端（`test_t26` L932）入队时 `mode="GROWTH"`
（`_enqueue_via_route` L521–L525），只触发 `growth_plan` + `growth_report`；
`competitor_scan` 仅在 `mode=AUDIT` 下触发（`growth/orchestrator.py` L61）。
**因此 `competitor_scan` 的后台授权路径没有任何端到端测试。**

### 2.4 其他测试文件

- `backend/tests/test_p1_10e_api_key_brand_ownership.py` T14（L573–L612）：
  断言合法 `/api/v1/brands/{id}` → 200、越权品牌 → 403、撤销后 → 401、过期后 → 401。
  **只覆盖 `/brands/{id}`，不涉及 Competitors。**
- `backend/tests/security_audit/test_p1_05_attack_surface.py`：`grep -i competitor` **无命中**。
- `backend/tests/test_p1_07_rbac_brand_membership_isolation.py`、`test_p1_tenant_isolation.py`：
  `grep -i competitor` 无命中。

## 3. 13 项测试清单覆盖判定

| # | 清单项 | 判定 | 证据 |
|---|---|---|---|
| 1 | 同品牌合法访问 | **完全未实现（Competitors）** | 无 API Key × Competitors 200 断言 |
| 2 | 跨组织跨品牌拒绝 | **仅同类逻辑覆盖，非 Competitors** | `test_cross_org_brand_403` L120–L134（`/brands`） |
| 3 | 同组织不同品牌拒绝 | **仅同类逻辑覆盖，非 Competitors** | `test_scope_brand_200_other_brand_403` L99–L117（`/brands`） |
| 4 | 不存在资源 ID | **完全未实现（Competitors）** | 无 `404` 断言 |
| 5 | 非法资源 ID | **完全未实现（Competitors）** | 无 `422` 断言 |
| 6 | API Key revoked | **仅服务层/`/brands`/Worker 覆盖** | `test_revoked_key_401` L137；`test_t12` L693 |
| 7 | API Key expired | **仅服务层/`/brands`/Worker 覆盖** | `test_expired_key_401` L153；`test_t13` L706 |
| 8 | API Key inactive | **完全未实现** | 无 `status="disabled"` 断言 |
| 9 | scope 不匹配 | **仅有代码逻辑，无路由级断言** | `require_permission` L142–L146；交集测试 L184 |
| 10 | 只读/写入权限边界 | **完全未实现（Competitors）** | 无 viewer Key POST/PATCH → 403 断言 |
| 11 | 更新、删除的品牌隔离 | **完全未实现**（删除入口不存在） | 无 PATCH 越权断言 |
| 12 | 间接引用的品牌隔离 | **完全未实现** | 无 history/compare/报告间接越权断言 |
| 13 | 后台任务身份与归属校验 | **仅代码逻辑，无 `competitor_scan` 断言** | `_verify_api_key_authorization` L349–L414；T26 用 GROWTH 模式 |

统计（Competitors 维度）：已有真实覆盖 **0/13**；仅同类逻辑覆盖 4 项（2/3/6/7）；
仅代码无测试 2 项（9/13）；完全未实现 7 项（1/4/5/8/10/11/12）。

## 4. 测试缺口结论

1. Competitors 在 API Key 维度**零安全回归测试**。任何后续对中间件、`_check_brand`、
   `require_resource_brand` 的改动都不会被现有测试发现。
2. 现有“跨品牌 403”断言集中在 `/api/v1/brands/{id}`，其防线是
   `BrandAccessMiddleware` 的 **path 提取**分支（L166、L210–L225）；
   Competitors 依赖的是 **query/body 提取**分支（L168–L171、L228–L255）。
   **两者是不同代码路径，前者通过不代表后者通过。**
3. `competitor_scan` 的 Worker 授权链无端到端测试。
4. A8（inactive）与 A11（伪造 brand_id）完全无测试。

## 5. 不确定性

- 本报告未运行测试，断言内容来自源码阅读；测试是否在目标环境全部通过以 CI Run `48803389650` 为基线证据。
- `test_p1_10f` 的 `pipeline_spy` 是否覆盖全部五类任务分支未逐行核验（仅核验 `agent` 使用 GROWTH 模式）。
