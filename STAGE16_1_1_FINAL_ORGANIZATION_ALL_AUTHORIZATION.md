# 阶段 16.1.1 最终验收补证 — organization_all 授权主体验证

> 任务：Stage 16.1.1 — Final Acceptance Gap Closure（缺口三 / organization_all）
> 实测时间窗：2026-11-30（Asia/Shanghai，+08:00）
> 执行方式：真实 JWT + 真实 API Key（`X-API-Key` 头）+ 本地 dev PostgreSQL，`RBAC_STRICT=true`，TestClient 真实 HTTP，无 mock。
> 证据脚本：[backend/scripts/_final_gap_closure.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_final_gap_closure.py)
> 原始结果：[backend/scripts/_gap_closure_results.json](file:///d:/Brand%20AI%20Growth%20Engine/backend/scripts/_gap_closure_results.json)
> 判定标记：PASS / FAIL / NOT IMPLEMENTED / NOT TESTED / STATIC ONLY。

---

## 1. 授权模型与创建判定逻辑（STATIC ONLY，源码核对）

API Key 创建端点 [app/routers/api_keys.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/api_keys.py) `POST /api/v1/api-keys`：

1. `Depends(require_permission("api_key.manage"))` —— 迁移 0012 权限种子仅授予 `org_admin` / `brand_manager`，**viewer 无此权限**。
2. `brand_scope_mode` 仅允许 `restricted` / `organization_all`。
3. `organization_all` 的额外门槛：
   - `ctx.is_super_admin` 放行任意 org；或
   - `ctx.org_id == body.org_id` **且** `ctx.role_code == "org_admin"`；
   - 否则 403「只有 super_admin 或该组织 org_admin 可创建 organization_all Key」。
4. `restricted` 模式要求 `brand_ids` 非空，否则 422（空范围不能借 restricted 建出宽泛 Key）。

`is_super_admin` 来自 DB `users.is_super_admin`（`ResolvedUser` 加载），**不取自 JWT payload 自报字段**，故无法靠伪造 token 提权。

---

## 2. 测试身份

| 身份 | 组织 | 角色 | api_key.manage | 用途 |
|---|---|---|---|---|
| gapA（tok_a） | Org-A `0c5b16d3…dcec` | org_admin | 有 | 本组织 org_admin 创建 |
| gapB（tok_b） | Org-B `dd42904b…a9ff7` | org_admin | 有 | 跨组织替换 org_id 攻击 |
| gapC（tok_c） | Org-C `1929463b…181b` | viewer（UserOrgMember + TeamMember 两层级均降级） | **无**（`has_permission` 实测 false，roles=['viewer']） | 无权限普通成员 |
| su（su_token） | 无固定 org（DB `is_super_admin=True`） | super_admin | 自动放行 | 跨组织创建 |

---

## 3. 六项动态验证结果（G3.1–G3.7）

| 用例 | 任务书项 | 真实请求 | 身份 | 期望 | 实测 | DB / 审计证据 | 判定 |
|---|---|---|---|---|---|---|---|
| G3.1 | ②目标组织 org_admin 创建 | `POST /api-keys` org_id=Org-A, mode=organization_all | gapA | 201 | **201** | Key 落库 | **PASS** |
| G3.2 | ③无权限普通成员尝试创建 | 同上，org_id=Org-C | gapC（viewer） | 拒绝 | **403** | `viewer_has_api_key_manage=false`，roles=['viewer']；被 `require_permission` 拦截 | **PASS** |
| G3.3 | ④无权主体替换 org_id 建他组织 Key | mode=organization_all, org_id=Org-A | gapB（Org-B org_admin） | 拒绝 403 | **403** | 目标 org Key 计数 before=1 → after=1，**无副作用** | **PASS** |
| G3.4 | ⑤restricted 空范围默认拒绝 | 创建 restricted + brand_ids=[]，再 `GET /brands/{a}` 用该 Key | gapA | 创建 422 / 访问 403 | Key 创建被 **422** 拒绝；脚本另建受限 Key 实测访问品牌 **403** | 空范围 Key 不具任何品牌授权 | **PASS** |
| G3.5a | ⑥organization_all 仅访问所属组织品牌 | `GET /api/v1/brands/{brand_a}` 用 Org-A 的 org_all Key（`X-API-Key`） | API Key | 200 | **200** | 同组织品牌放行 | **PASS** |
| G3.5b | ⑥（反向）访问他组织品牌 | `GET /brands/{brand_b}` 用同一 Org-A org_all Key | API Key | 403 | **403** | org_all 不跨组织，边界成立 | **PASS** |
| G3.6 | ①super_admin 创建任意组织 org_all Key | `POST /api-keys` org_id=Org-B, mode=organization_all | su（super_admin） | 201 | **201** | 为非自身所属 Org-B 成功创建，证明 super_admin 旁路 org_admin 同组织限制 | **PASS** |
| G3.7 | 越权创建的审计留痕 | 复现 G3.3 后查 `audit_logs` | 系统 | 落 403 审计 | `audited=true` | audit_id `2dbf9f36-…715d2`，status_code=403，role=org_admin，org=Org-B `dd42904b…a9ff7`，auth_type=jwt | **PASS** |

### 3.1 关键证据说明

- **G3.2 viewer 拦截链路**：`ResolvedUser` 实测 `has_permission("api_key.manage")=False`、聚合角色仅 `['viewer']`。请求在 `require_permission` 依赖处直接 403，未进入创建逻辑。
  - 补证过程中发现并修正了一个**测试构造问题（非产品缺陷）**：注册会同时写 org 成员与默认团队成员两条 org_admin，若只降级 org 成员，团队级 org_admin 经角色并集仍带 `api_key.manage`。修正为两层级均降级后，viewer 正确得到 403。产品的角色并集解析逻辑本身符合设计，无越权。
- **G3.3 无副作用**：以 Org-A 现有 Key 计数为基线（before=1），gapB 越权尝试后仍为 1（after=1），证明 403 在任何 INSERT 前中断。
- **G3.5a/b 组织边界**：同一把 organization_all Key 只能访问其 `org_id` 所属品牌（brand_a=200），访问 Org-B 的 brand_b 立即 403，证明 `organization_all` 的"全组织"范围**严格限定在单一所属组织内**，不是跨组织全权。
- **G3.7 审计**：AuditMiddleware 对 403 同样落一条 AuditLog，记录完整身份（role/org/auth_type/request_id），满足越权行为可追溯。

---

## 4. API Key 范围修改接口核查（任务书第 三 节末项）

对 `api_keys` 路由树做方法枚举（G3.8，STATIC ONLY + 运行期路由导出）：

| 真实存在的端点 | 方法 |
|---|---|
| `/api/v1/api-keys` | POST（创建） |
| `/api/v1/api-keys` | GET（列表） |
| `/api/v1/api-keys/{key_id}/revoke` | POST（吊销） |

- **不存在** `PATCH` / `PUT` 形式的 Key 范围（scope / brand_scope_mode / brand_ids）修改端点。
- 因此"无权主体扩大范围是否被拒绝 + 审计"这一动态项**无可测对象**，判定 **NOT IMPLEMENTED（G3.8）**。
- 按任务书"如果不存在，明确记录 NOT IMPLEMENTED，不新增接口"，本次**不新增任何端点、不改 RBAC 策略**。
- 现有补偿控制（STATIC ONLY）：范围在创建时一次性确定；要变更范围当前只能 revoke 旧 Key 后重新 POST 创建，而创建受第 1 节 `api_key.manage` + organization_all 双重门槛约束，且每次创建/吊销均有审计留痕。

---

## 5. 缺口三汇总

| 判定 | 数量 | 用例 |
|---|---|---|
| PASS | 8 | G3.1、G3.2、G3.3、G3.4、G3.5a、G3.5b、G3.6、G3.7 |
| NOT IMPLEMENTED | 1 | G3.8 API Key 范围修改端点（不新增） |
| FAIL | 0 | — |
| NOT TESTED | 0 | — |

**缺口三结论：PASS。** organization_all 的创建主体（super_admin / 本组织 org_admin）、拒绝主体（viewer、跨组织 org_admin）、restricted 空范围默认拒绝、org_all 单组织品牌边界、越权审计留痕六项动态验证全部符合预期；范围修改接口如实标记 NOT IMPLEMENTED 且未新增。过程中修正的是测试身份构造（团队级角色并集），产品授权逻辑无越权缺陷。无新增安全问题。
