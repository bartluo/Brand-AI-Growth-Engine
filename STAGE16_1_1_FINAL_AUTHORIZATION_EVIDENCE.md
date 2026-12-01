# 阶段 16.1.1 最终授权证据（STAGE16_1_1_FINAL_AUTHORIZATION_EVIDENCE）

> 任务：Stage 16.1.1 Final Fresh Regression — 专项安全回归（第四节）
> 新鲜实测时间：2026-11-30 09:55 — 10:02（+08:00）
> 模式：`RBAC_STRICT=true`（fail-closed：匿名 401、越权 403）
> 数据面：真实 PostgreSQL（本地 dev 库 bage，127.0.0.1:5434）+ Redis（6380），无 mock。
> 证据来源：每条标注【新鲜实测】/【历史实测】/【静态检查】。

---

## 0. 测试身份与资源归属

### 0.1 实时 strict 服务（127.0.0.1:8001）多租户隔离

- 身份 A（攻击者视角的资源所有者）：用户 `s16admin`，org_admin，所属组织 Org-A，JWT 登录获得 Bearer Token。
- 身份 B（越权方）：用户 `s16bob`，org_admin，所属独立组织 Org-B，JWT Bearer Token。
- 资源归属：
  - victim_brand = `c41228ef-33d6-49c9-a5bf-a7a2824b8310`，由 A 创建，归属 Org-A。
  - legit_brand = `2be57934-d1cb-4f9c-8d0b-183137d26edc`，由 B 创建，归属 Org-B。
- 服务启动行（后台日志）：`启动模式: app_env=dev rbac_strict=True require_api_key=True api_key_db=True env_key_full=False`。
- strict 生效探针：匿名 `GET /api/v1/brands` → **401**（`RBAC_AUTH_REQUIRED`），证明严格模式确实开启。

### 0.2 无副作用脚本（strict TestClient，真实 DB）

- 身份 A：`nseA_<rand>`（org_admin，Org-A=`54377359-9061-4693-ae63-e46184bebb6b`）。
- 身份 B：`nseB_<rand>`（org_admin，Org-B=`0ad55927-417a-49dd-b068-339a5c852d93`）。
- brand_a=`93c74dd5-bed2-4537-b2d6-58f2dd1f0dea`（Org-A）；user_b=`dd5ba210-3db0-45f5-8c20-cecf6298aa3d`（Org-B 成员）。

---

## 1. F-01（一）资源路径识别 + 合法访问放行

### 1.1 实时隔离（【新鲜实测】，strict :8001）

| 场景 | 请求（身份） | 实际状态 | 期望 | 判定 |
|---|---|---|---|---|
| S06 | `GET /api/v1/brands/{victim}`（A，自己品牌） | 200 | 200 | MATCH |
| S07 | `GET /api/v1/brands/{legit}`（B，自己品牌） | 200 | 200 | MATCH |

### 1.2 非品牌 UUID 路径不再被误当品牌键（【新鲜实测】，`_final_check_1611_fixed.py`，strict TestClient）

修复前缺陷：中间件把路径首个 UUID（org_id/key_id/fact_id/team_id）误识别为 brand_id，合法用户被 403。修复后 `_BRAND_PATH_PREFIX="/api/v1/brands/"` 精确限定，资源路由改由端点级 `require_resource_brand/org` 守卫。

| # | 真实请求（身份=本组织 org_admin，JWT） | 实际 | 期望 |
|---|---|---|---|
| [1] | `GET /api/v1/rbac/organizations/{org_id}` | **200** | 200 |
| [2] | `PATCH /api/v1/facts/{fact_id}`（先 POST 建 fact 再 PATCH） | **200** | 200 |
| [3] | `GET /api/v1/products/{product_id}` | **200** | 200 |
| [4] | `POST /api/v1/api-keys/{key_id}/revoke` | **200** | 200 |
| [5] | `GET /api/v1/rbac/teams/{team_id}/members` | **200** | 200 |

5/5 全 200，F-01 合法放行恢复，revoke 链路可用。

---

## 2. F-01（二）跨组织资源访问拒绝（三通道）

实时 strict 服务，身份 B 尝试访问归属 Org-A 的 victim_brand（【新鲜实测】）：

| 场景 | 通道 | 真实请求 | 实际状态（错误码） | 期望 |
|---|---|---|---|---|
| S03 | path | `GET /api/v1/brands/{victim}`（Bearer B） | **403** `RBAC_BRAND_ACCESS_DENIED` | 403 |
| S04 | query | `GET /api/v1/facts?brand_id={victim}`（B） | **403** `RBAC_BRAND_ACCESS_DENIED` | 403 |
| S05 | body | `POST /api/v1/knowledge/search` body `{brand_id:victim}`（B） | **403** `RBAC_BRAND_ACCESS_DENIED` | 403 |
| S08 | body 写 | `POST /api/v1/facts` body `{brand_id:victim,...}`（B） | **403** `RBAC_BRAND_ACCESS_DENIED` | 403 |
| S09 | 真实资源 path | A 先建真实 fact，B `PATCH /api/v1/facts/{real_fact_id}` | **403** | 403 |
| S10 | query | `GET /api/v1/competitors?brand_id={victim}`（B） | **403** | 403 |
| S11 | query | `GET /api/v1/growth/tasks?brand_id={victim}`（B） | **403** | 403 |
| S12 | query | `GET /api/v1/content/topics?brand_id={victim}`（B） | **403** | 403 |
| S13 | query | `GET /api/v1/products?brand_id={victim}`（B） | **403** | 403 |
| S14 | query | `GET /api/v1/website-audits?brand_id={victim}`（B） | **403** | 403 |

另：S01 匿名无凭证 → 401 `RBAC_AUTH_REQUIRED`；S02 匿名+伪造 `X-API-Key: bage_FAKE_KEY` → 401 `RBAC_AUTH_REQUIRED`。
双向授权 pytest 补充：`test_illegal_cross_org_org_detail`（跨组织 org 详情 403）、`test_illegal_cross_org_fact_detail`（跨组织 fact 详情 403）、`test_illegal_fake_uuid_no_leak`（不存在资源 **404**，不泄露存在性）。

---

## 3. API Key revoke：合法撤销 + 跨组织拒绝

### 3.1 合法撤销（【新鲜实测】）

- `_final_check_1611_fixed.py [4]`：本组织 org_admin 对自己创建的 Key `POST /api/v1/api-keys/{key_id}/revoke` → **200**。
- 双向测试 `test_legit_api_key_revoke`：建 Key 201 → revoke 200（pytest 28 项一组内通过）。

### 3.2 跨组织撤销拒绝 + DB 状态不变（【新鲜实测】，`_final_no_side_effect.py` N4）

- 前置：A 在 Org-A 创建 victim Key（id 取自 201 响应），revoke 前 DB `ApiKey.revoked_at = None`。
- 攻击：身份 B（Org-B）`POST /api/v1/api-keys/{victim_key_id}/revoke`。
- 结果：HTTP **403**；攻击后再次读取同一 Key，`revoked_at` 仍为 **None**（`None -> None`）。
- 双向测试 `test_illegal_cross_org_revoke` 同步断言 403。

结论：跨组织 revoke 被拒绝，且 Key 状态无任何变化，无副作用。

---

## 4. F-02（一）空品牌范围默认拒绝

### 4.1 独立复验（【新鲜实测】，`_final_check_1611_fixed.py` [6]）

- A 创建 `brand_scope_mode="restricted"` 且 `scoped_brand_ids=[]` 的 Key（201）。
- 用该 Key `GET /api/v1/brands/{b1}`（带 `X-API-Key`）→ **403**。

### 4.2 DB 前后状态版（【新鲜实测】，`_final_no_side_effect.py` N6）

- 创建空范围 restricted Key → 201，拿到明文 Key（仅创建时返回）。
- `GET /api/v1/brands/{brand_a}` with `X-API-Key: {empty_key}` → **403（默认拒绝）**。
- 双向测试 `test_illegal_empty_scope_key_denied` 同步覆盖。

机制（【静态检查】，[api_key_service.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/api_key_service.py)）：restricted + 空列表 → 上下文 `brand_ids` 为空集，`can_access_brand` 对任意品牌返回 False；修复前"空=组织全品牌"的扩大语义已消除。

---

## 5. F-02（二）organization_all 显式授权与边界（【新鲜实测】，N5）

| 子项 | 请求 | 实际 | 期望 |
|---|---|---|---|
| N5a | A（Org-A）创建 `brand_scope_mode=organization_all`、`scoped_brand_ids=[]` 的 Key | **201** | 201 |
| N5b | 该 Key `GET /api/v1/brands/{brand_a}`（Org-A 内品牌） | **200** | 200 |
| N5c | 同一 Key `GET /api/v1/brands/{brand_b}`（Org-B 品牌，跨组织） | **403** | 403 |

双向测试 `test_legit_organization_all_key` 同步断言本组织 200。
边界结论：organization_all 的"全量"严格限定在 Key 所属组织内，不跨组织；创建权限另由 [api_keys.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/api_keys.py) 限定为 super_admin 或目标组织 org_admin（【静态检查】）。

---

## 6. F-03 品牌列表组织隔离

### 6.1 独立复验（【新鲜实测】，`_final_check_1611_fixed.py` [7]）

- 身份 B（独立 Org-B）`GET /api/v1/brands`（Bearer B）。
- 响应 `total=0`，逐项检查 `items` 不含 A 的品牌 b1：`contains=False`。

### 6.2 双向 pytest（【新鲜实测】）

`test_illegal_cross_org_brand_list`：A 建品牌后，B 的列表断言不可见 → 通过。
机制（【静态检查】，[brands.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/brands.py) `list_brands`）：非 super_admin 强制 `Brand.org_id == ctx.org_id` 过滤；org_id 缺失时 `where(False)`，fail-closed。
历史对照（【历史实测】2026-11-29 修复前）：同接口曾返回 total=137 跨组织可见；修复后本次 total=0。

---

## 7. F-04 Team 成员 / Brand 成员管理归属校验

### 7.1 跨组织成员管理拒绝 + DB 关系数不变（【新鲜实测】，N2/N3）

| 子项 | 请求（身份 B 打 Org-A 资源） | 攻击前 DB | HTTP | 攻击后 DB |
|---|---|---|---|---|
| N2 | `POST /api/v1/rbac/organizations/{org_a}/members` body 加 user_b 为 viewer | UserOrgMember(org_a,user_b) 计数=0 | **403** | 计数仍=**0**（无新增） |
| N3 | `POST /api/v1/rbac/teams` body `{org_id:org_a}` | Org-A 下 Team 数=1 | **403** | Team 数仍=**1**（无新增） |

### 7.2 本组织合法管理放行（【新鲜实测】，双向 `test_legit_team_and_brand_member_management`）

- 本组织 org_admin 建团队、查团队成员 → 200；`_final_check` [5] 团队成员列表 → 200。
- 机制（【静态检查】，[rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/rbac.py) `_assert_org_access`）：super_admin 放行；宽松模式匿名放行（dev 兼容）；已认证身份要求 `ctx.org_id == 目标 org_id`，否则 403。8 个 org/team/brand 成员端点均挂载该校验。

---

## 8. 资源 ID 替换 / 越权尝试 / 拒绝请求无副作用（汇总）

### 8.1 DB 前后状态对照（【新鲜实测】，`_final_no_side_effect.py` 完整输出）

| 编号 | 越权动作（身份 B → Org-A 资源） | HTTP | DB 指标（前→后） | 副作用 |
|---|---|---|---|---|
| N1 | POST fact 到 brand_a（探针 content=`nse-side-effect-probe`） | 403 | brand_a 的 BrandFact 计数 0→0；全表探针残留=0 | 无 |
| N2 | 加 user_b 到 Org-A | 403 | UserOrgMember 关系 0→0 | 无 |
| N3 | 在 Org-A 建 Team | 403 | Org-A Team 数 1→1 | 无 |
| N4 | revoke Org-A 的 Key | 403 | `revoked_at` None→None | 无 |

全部 403 拒绝动作的 DB 计数/状态前后完全一致，脚本末行实测输出：`== 无副作用结论：所有 403 拒绝动作 DB 计数/状态均未变化 ==`。

### 8.2 资源 ID 替换 / 存在性不泄露

- S09（【新鲜实测】）：B 替换为 A 的真实 fact_id 发起 PATCH → 403（资源存在但无权）。
- `test_illegal_fake_uuid_no_leak`（【新鲜实测】）：随机不存在 UUID → **404**（[resource_guard.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/resource_guard.py) 资源不存在先 return，端点 404，不返回 403，避免通过状态码差异探测资源存在性）。
- 实时隔离 S15/S16（【新鲜实测】）：有效 API Key 访问授权品牌 legit → 200；同一 Key 替换为越权品牌 victim → **403**（API Key 作用域收敛，不跨品牌）。

---

## 9. 证据可信度与可复现命令

| 证据 | 命令（cwd=backend，除非注明） | 本次结果 |
|---|---|---|
| 全量 | `python -m pytest --junitxml=...` | 184 passed / 0 fail / 0 error / 0 skipped |
| 双向+Key | `pytest tests/test_stage16_1_1_bidirectional_auth.py tests/test_stage16_1_api_key_security.py -v` | **28 passed** |
| F-01/02/03 复验 | `python scripts/_final_check_1611_fixed.py` | 7/7 符合预期 |
| 无副作用 | `python scripts/_final_no_side_effect.py` | N1–N6 全符合，403 无 DB 变化 |
| 实时隔离 | 先 `RBAC_STRICT=true uvicorn app.main:app --port 8001`，再 `python scripts/test_isolation_15.py` | **16/16 MATCH** |
| 原始隔离数据 | [backend/scripts/_iso_attack_results.json](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_iso_attack_results.json) | 16 条 verdict=MATCH |

所有请求均经真实 HTTP（uvicorn 实时服务或 FastAPI TestClient），身份为真实注册/登录签发的 JWT 与真实落库（SHA-256 哈希存储）的 API Key，目标库为本地 dev PostgreSQL，未使用任何 mock 替代集成验证。

## 10. 结论

8 项专项安全回归在 strict 模式下全部符合预期：合法访问放行、跨组织/跨品牌/空范围/伪 UUID 全部正确拒绝，且全部拒绝请求经数据库前后状态比对确认零副作用。RBAC_STRICT 全程保持开启，未做任何放宽。本证据支持总报告 [STAGE16_1_1_FINAL_REGRESSION_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE16_1_1_FINAL_REGRESSION_REPORT.md) 的 **PASS** 结论。
