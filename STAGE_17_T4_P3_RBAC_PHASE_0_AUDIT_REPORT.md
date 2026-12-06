# Stage 17 / T4 / P3 — RBAC 权限体系审查 Phase 0 只读调查报告

- 阶段：Stage 17 / T4 / P3 / Phase 0（只读调查 + 技术设计，**未实施任何修复**）
- 报告日期：2026-12-04
- 工作目录：`D:\Brand AI Growth Engine`
- 调查方式：纯静态代码审查 + 现有测试源码/历史结果工件核对。**未运行任何会修改数据库或外部状态的测试，未伪造 Token，未对生产系统发起攻击。**
- 证据等级图例（全文每条结论后标注）：
  - 【代码】＝由当前仓库源码直接证实
  -【测试】＝由现有测试源码或已落盘的测试结果工件证实
  -【推断】＝仅基于静态代码的合理推断，未经运行验证
  -【待验】＝需真实环境/运行时进一步验证

---

## 1. 项目基线与 Git 状态

### 1.1 Git 只读核查结果（任务开始后重新实测，未采用历史假设）

| 项 | 实测值 | 与任务书基线 |
|---|---|---|
| 分支 | `master` | 一致【代码】 |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | 一致【代码】 |
| 暂存区 | 空（`git diff --cached` 无输出） | 一致【代码】 |
| 工作区变更条目 | `git status --porcelain` 共 35 行（含历史未提交工作 + 既有未跟踪测试/报告） | 符合"存在历史未提交工作"【代码】 |

已跟踪文件的改动仍仅为历史工作，未被本阶段触碰：

- `frontend/package.json`、`frontend/package-lock.json`（P0+P1）
- `frontend/src/lib/api.ts`（BUG-1）
- `frontend/src/app/login/page.tsx`（RISK-1）

未跟踪项为 P0+P1 / BUG-1 / RISK-1 / P2 的测试与报告文件，以及本报告。**本阶段未执行任何 Git 写操作（无 add/commit/push/checkout/restore/reset/clean/stash/rebase/merge/tag），未覆盖、清理或重置任何历史工作。**

### 1.2 前端测试基线（沿用 P2 实测结论，本阶段未重跑以免产生状态变更）

| 测试集 | P2 实测结果 |
|---|---:|
| Vitest | 98/98 通过【测试】 |
| node:test（content-disposition） | 10/10 通过【测试】 |
| 生产 TypeScript `tsc --noEmit` | 0 错误【测试】 |
| 测试 TypeScript `tsc -p tsconfig.test.json` | 0 错误【测试】 |
| Next.js build | 22 routes 成功【测试】 |

当前前端 Vitest 测试文件实测为 9 个【代码】：`auth.jwt`、`auth.storage`、`auth.logout`、`side-nav`、`login.page`、`api.blob`、`api.refresh`、`api.fetch`、`api.content-disposition`（最后一个由 node:test 套件收集，Vitest 配置已 exclude）。

---

## 2. 调查范围与实际检查文件

### 2.1 前端（实际逐行读取）

- `frontend/src/lib/auth.ts`（JWT 存储/解码、`ROLE_MENUS`、`canAccess`、`ACTION_ROLES`、`hasAction`、`payloadCanAction`）
- `frontend/src/middleware.ts`（Edge 路由守卫）
- `frontend/src/components/side-nav.tsx`（菜单过滤）
- `frontend/src/app/audit-logs/page.tsx`（唯一带页面级拦截的页面）
- 其余 11 个业务页面（brands/products/facts/knowledge/questions/authority/competitors/audits/content/ai-tests/growth）的权限用法，经子代理逐页核对并由主审抽查
- `frontend/src/lib/api.ts`（统一 API Client，鉴权头注入与 401 处理）

### 2.2 后端（实际逐行读取的信任链核心）

- `backend/app/auth/jwt.py`（JWT 签发/验签）
- `backend/app/auth/middleware.py`（`AuthMiddleware` + `BrandAccessMiddleware`）
- `backend/app/auth/dependencies.py`（`require_authenticated/role/permission`、`get_current_user`）
- `backend/app/auth/resolver.py`（`ResolvedUser` 权限解析核心）
- `backend/app/auth/context.py`（`AuthContext` 统一身份对象）
- `backend/app/auth/resource_guard.py`（`require_resource_brand/org`）
- `backend/app/routers/auth.py`（register/login/refresh/me、Token 铸造）
- `backend/app/routers/rbac.py`（组织/团队/成员/角色管理、超管建号）
- `backend/app/routers/audit_logs.py`、`brands.py`、`products.py`、`commercial.py`（抽查端点级守卫与数据范围）
- `backend/app/core/config.py`（`rbac_strict` 默认值与生产 fail-closed）
- `backend/alembic/versions/0011_rbac_complete.py`、`0012_api_key_scoping_audit_context.py`（角色/权限种子）
- 全部 18 个业务路由文件的守卫分布（子代理逐端点核对，主审抽查 products/brands/audit_logs/commercial 取证）

### 2.3 测试与历史工件（实际读取）

- `backend/tests/conftest.py` 及 7 个 `test_stage16_1_*` 文件（经子代理逐文件核对）
- `backend/scripts/test_isolation_15.py` 与结果工件 `backend/scripts/_iso_attack_results.json`（16 场景，本阶段只读结果、未重跑）

---

## 3. 前端完整权限矩阵

### 3.1 角色清单（前端 `ROLE_LABELS`，共 6 个）【代码】

| role_code | 中文标签 |
|---|---|
| `super_admin` | 超级管理员 |
| `org_admin` | 组织管理员 |
| `brand_manager` | 品牌管理员 |
| `content_editor` | 内容编辑 |
| `analyst` | 数据分析师 |
| `viewer` | 只读访客 |

### 3.2 菜单/路径权限矩阵 `ROLE_MENUS`（完整，`auth.ts` L128-138）【代码】

路径 key 取 URL 首段（`path.replace(/^\//,"").split("/")[0]`，根页为 `""`）。✔＝菜单可见。

| 路径 key | 页面 | super_admin | org_admin | brand_manager | content_editor | analyst | viewer |
|---|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `dashboard` | 仪表盘 | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `""` | 系统总览（根） | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ |
| `brands` | 品牌档案 | ✔ | ✔ | ✔ | – | – | – |
| `products` | 产品管理 | ✔ | ✔ | ✔ | – | – | – |
| `facts` | 品牌事实 | ✔ | ✔ | ✔ | ✔ | – | – |
| `knowledge` | 知识文档 | ✔ | ✔ | ✔ | ✔ | – | – |
| `search` | 检索测试 | ✔ | ✔ | ✔ | ✔ | – | – |
| `audits` | 官网诊断 | ✔ | ✔ | ✔ | – | – | – |
| `questions` | 问题库 | ✔ | ✔ | – | – | – | – |
| `ai-tests` | AI 测试 | ✔ | – | – | – | – | – |
| `ai-metrics` | 可见性指标 | ✔ | – | – | – | ✔ | – |
| `content` | GEO 内容 | ✔ | ✔ | ✔ | ✔ | – | – |
| `authority` | 权威信源 | ✔ | ✔ | ✔ | – | – | – |
| `competitors` | 竞品情报 | ✔ | ✔ | – | – | – | – |
| `growth` | 增长主控 | ✔ | – | – | – | – | – |
| `reports` | 报告中心 | ✔ | ✔ | ✔ | – | ✔ | – |
| `audit-logs` | 审计日志 | ✔ | – | – | – | – | – |

### 3.3 动作权限矩阵 `ACTION_ROLES`（23 个 ActionCode，完整）【代码】

| ActionCode | super_admin | org_admin | brand_manager | content_editor | analyst | viewer |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| create_brand | ✔ | ✔ | ✔ | – | – | – |
| create_product | ✔ | ✔ | ✔ | – | – | – |
| delete_brand | ✔ | ✔ | – | – | – | – |
| delete_product | ✔ | ✔ | ✔ | – | – | – |
| create_org | ✔ | ✔ | – | – | – | – |
| manage_team | ✔ | ✔ | – | – | – | – |
| create_fact | ✔ | ✔ | ✔ | ✔ | – | – |
| verify_fact | ✔ | ✔ | ✔ | – | – | – |
| upload_knowledge | ✔ | ✔ | ✔ | ✔ | – | – |
| delete_knowledge | ✔ | ✔ | – | – | – | – |
| create_question | ✔ | ✔ | ✔ | – | – | – |
| archive_question | ✔ | ✔ | ✔ | – | – | – |
| start_audit | ✔ | ✔ | ✔ | – | – | – |
| **start_ai_test** | ✔ | – | – | – | – | – |
| **review_ai_level** | ✔ | – | – | – | – | – |
| **start_growth** | ✔ | – | – | – | – | – |
| **execute_growth_task** | ✔ | – | – | – | – | – |
| create_competitor | ✔ | ✔ | ✔ | – | – | – |
| create_authority | ✔ | ✔ | ✔ | – | – | – |
| check_authority | ✔ | ✔ | ✔ | – | – | – |
| generate_content | ✔ | ✔ | ✔ | ✔ | – | – |
| audit_content | ✔ | ✔ | ✔ | – | – | – |
| publish_content | ✔ | ✔ | ✔ | – | – | – |
| run_report | ✔ | ✔ | ✔ | – | ✔ | – |
| all_writes | ✔ | ✔ | ✔ | ✔ | – | – |

注：`super_admin` 在两个函数中都因 `if (is_super_admin) return true` 而隐式全权，不依赖上表枚举。

---

## 4. 后端角色与权限机制

### 4.1 权威数据源：Alembic 迁移（无独立 seed 文件）【代码】

- `0011_rbac_complete.py`：建表 + 31 个权限码 + 6 角色首版映射（`_SEED_PERMISSIONS` L147-186，`_SEED_ROLES` L189-242）。
- `0012_...py`：追加 14 个权限码 + 增量角色映射（`_NEW_PERMISSIONS` L25-40，`_NEW_ROLE_PERMS` L43-67）。
- **迁移全部落地后，DB 实际为 45 个权限码、13 个 category、134 条 role_permissions。** 前端 `auth.ts` 注释所称"31 权限码"只对应 0011 首版，已落后于当前后端【代码】。
- 所有写入均 `ON CONFLICT DO NOTHING`，幂等【代码】。

### 4.2 后端角色 → 权限码最终映射（0011 + 0012 叠加）【代码】

| 角色 | 显式权限数 | 权限边界（摘要） |
|---|---:|---|
| `super_admin` | 0 条显式映射 | seed 中权限列表为 `None`（0011 L191-192），**运行时隐式全权**（resolver L69-77 取全部 Permission + 全部 Brand） |
| `org_admin` | 45（全部） | 拥有全部权限码，组织内全权 |
| `brand_manager` | 38 | 无 `brand.create`、无 org/team 管理类（org.view/org.edit/team.*/org.manage_users）、无 `knowledge.delete` |
| `content_editor` | 23 | 内容/事实/问题相关读写 + 多数 `.view`；无任何管理类 `*.edit`（product/competitor/authority 等仅 view） |
| `analyst` | 16 | 纯 `.view` + `report.export` + `cost.view` + `audit.view`，无任何写权限 |
| `viewer` | 13 | 纯 `.view`，最小权限 |

### 4.3 权限解析与请求信任链（运行时）【代码】

1. **身份入口 `AuthMiddleware`**（middleware.py L94-146）：仅识别 `Authorization: Bearer`（JWT）或 `X-API-Key`/`?api_key=`，归一为 `request.state.auth: AuthContext`。
2. **JWT 验签**（jwt.py L54-69）：PyJWT 用服务端 `jwt_secret` + 算法验签，过期抛 `ExpiredSignatureError`、签名错/格式错抛 `InvalidTokenError`，均转 `ValueError` → 中间件置 `rbac_auth_error` 并回退匿名上下文。**前端无验签能力，伪造 payload 无法通过后端验签。**
3. **权限实时查库 `_build_jwt_context`**（middleware.py L76-91）：每次请求用 JWT 的 `sub` 重新 `ResolvedUser(user_id).load()` 查库，`is_super_admin`、`brand_ids`、`permission_codes`、`org_id` **全部来自数据库当前状态，不直接采信 JWT 里的同名 claim**。这使得禁用用户、移权、收权在下次请求即生效（resolver L62-65：用户非 active 直接返回空权限）。
4. **`ResolvedUser.load`**（resolver.py L57-133）：超管短路（全权限+全品牌）；否则经 org 成员 → team 成员 → 品牌直接授权三条路径汇总可访问品牌，并按角色解析权限码并集。
5. **权限判定依赖**（dependencies.py）：
   - `require_authenticated` L69-86：strict 下匿名 → **401**。
   - `require_role` L89-109：匿名(strict)→401；超管放行；`role_code` 不在允许列表 → **403**。
   - `require_permission` L112-135：匿名(strict)→401；超管放行；缺权限码 → **403**。
6. **品牌隔离 `BrandAccessMiddleware`**（middleware.py L149-203）：三层提取 brand_id（仅 `/api/v1/brands/` 路径 UUID、query `brand_id`、写请求 body `brand_id`）；strict 匿名→401（`RBAC_AUTH_REQUIRED`）；超管放行；`ctx.can_access_brand` 失败→403（`RBAC_BRAND_ACCESS_DENIED`）。
7. **资源归属守卫 `require_resource_brand`**（resource_guard.py L26-66）：资源不存在直接 return（交端点 404，不泄露存在性）；存在但品牌越权 → 403；超管放行。

### 4.5 严格模式与生产 fail-closed【代码】

- `config.py` L88：`rbac_strict` 默认 **False**（宽松模式，仅 dev/旧测试兼容；宽松下匿名请求被放行）。
- `config.py` L102-123 `validate_production()`：生产环境（`is_production`）下，JWT_SECRET 为默认值、`REQUIRE_API_KEY` 非 true、`RBAC_STRICT` 非 true、`ENV_API_KEY_FULL_ACCESS=true`、CORS 含通配/localhost，**任一不满足即拒绝启动**。
- 含义：宽松默认值不构成生产漏洞，因为生产启动闸门强制 `RBAC_STRICT=true`。但**非生产/本地环境若误暴露，宽松模式会匿名放行**——列入风险清单。

---

## 5. 前后端角色映射表

### 5.1 角色名称映射

前后端使用**完全相同的 6 个 role_code 字符串**（super_admin/org_admin/brand_manager/content_editor/analyst/viewer），无名称差异，无需翻译映射【代码】。后端另有 `org_role`、多角色（一个用户可在多 brand/org 持不同角色）概念；前端只取登录时铸造的单一 `main_role`（auth.py `_issue_tokens` L180-194，按优先级取最高角色，兜底 `viewer`）。

### 5.2 权限模型粒度差异（关键）

| 维度 | 前端 | 后端 |
|---|---|---|
| 判定依据 | 本地 JWT payload（**不验签**）的 `role_code`/`is_super_admin` | 服务端验签 + **每请求查库**的权限码集合 |
| 粒度 | 17 菜单 key + 23 ActionCode（硬编码字符串） | 45 个细粒度权限码（DB 驱动，可配置） |
| 动作语义 | ActionCode 与后端权限码**不是同一套标识** | `content.publish`、`product.edit` 等点分权限码 |
| 强制力 | 仅 UI（disabled/隐藏），可被绕过 | 真正的强制访问控制 |

前端 ActionCode（如 `start_ai_test`）与后端权限码（如 `ai_test.run`）之间**没有代码级映射/校验关系**，是两套并行的硬编码/DB 体系，靠人工保持一致【推断】。这是前后端权限漂移的结构性根因。

---

## 6. `canAccess` / `hasAction` 行为分析（RISK-7 核心）

### 6.1 `canAccess`（路径/菜单级，auth.ts L140-147）【代码】

```
if (is_super_admin) return true;
if (!role_code) return true;        // ← 空角色默认放行
const allowList = ROLE_MENUS[role_code];
if (!allowList) return true;        // ← 未知角色默认放行
return allowList.includes(key);
```

- 空 `role_code`（undefined/null/空串）→ **true（放行）**。
- 未知 role_code（不在 ROLE_MENUS）→ **true（放行）**。
- 源码行内注释自述为"开发期默认放行"。
- 该行为已被 P2 的 side-nav N4 测试**固化**（记录当前行为，非修复）【测试】。

### 6.2 `hasAction`（按钮/写操作级，auth.ts L220-226）【代码】

```
if (is_super_admin) return true;
if (!role_code) return false;       // ← 空角色默认拒绝
const allow = ACTION_ROLES[action];
if (!allow) return false;           // ← 未知动作默认拒绝
return allow.includes(role_code);
```

- 空角色 → **false（拒绝）**；未知 action → **false（拒绝）**；未知 role_code 落到 `includes` → **false（拒绝）**。
- 即 `hasAction` 是**默认拒绝（fail-closed）**，与 `canAccess` 的默认放行（fail-open）方向相反。

### 6.3 结论

同一文件内两个权限函数默认策略不一致：**路径级 fail-open、动作级 fail-closed**。`canAccess` 的 fail-open 是真实的前端缺陷（RISK-7），但其影响仅限"菜单/页面外壳可见"，因为后端有独立强制鉴权（见第 8、10 节），**不构成后端数据越权**【代码 + 推断】。

---

## 7. 未知角色与空角色处理结果

### 7.1 前端【代码】

| 输入 | `canAccess` | `hasAction` | SideNav 标签 |
|---|---|---|---|
| 无 token / payload 为 null | 菜单不渲染（SideNav 在 `mounted && !tokenPresent` 时显示"未登录"外壳） | false | "未登录" |
| 有 token 但 `role_code` 为空 | **true（全菜单可见）** | false（按钮全禁用） | `ROLE_LABELS[""]||role_code||"—"` → 显示 "—" |
| 未知 role_code（如 `"hacker"`） | **true（全菜单可见）** | false（按钮全禁用） | 回退显示原始字符串 `"hacker"` |
| `is_super_admin=true` | true（全权） | true（全权） | "超级管理员" |

### 7.2 后端【代码】

- **JWT 验签失败/过期** → 回退匿名上下文；strict 下任何受保护端点 → **401**。
- **验签通过但 DB 中用户非 active / 不存在**（resolver L62-65）→ 权限集为空、品牌集为空、`is_super_admin=False`；受权限码保护端点 → **403**，受品牌保护资源 → **403**。
- **未知 role_code**：后端权限来自 `RolePermission` 表 JOIN（resolver L121-131）。未知角色在 `roles` 表无记录 → 查不到任何权限码 → 空集 → `require_permission` 判 **403**。**后端对未知角色是 fail-closed。**
- **空角色**：`_issue_tokens` 在用户无任何 brand/org 角色时兜底 `main_role="viewer"`（auth.py L193-194），正常不会签发空角色；即便 JWT role_code 被改为空，权限仍以 DB 解析为准 → 空权限 → 403。
- 管理类写接口（rbac.py L174-176、L294-296）对传入的 `role_code` 显式查 `roles` 表，未知角色 → **400 "未知角色"**。

**前后端对比：前端对未知/空角色 fail-open（仅 UI），后端 fail-closed（强制）。真实安全性由后端保证。**

---

## 8. 超级管理员权限旁路分析

### 8.1 超管身份来源（关键结论）【代码】

- 超管标志的**权威来源是 DB 列 `users.is_super_admin`**（model rbac.py；resolver L66 `self.is_super_admin = bool(user.is_super_admin)`）。
- 请求上下文 `AuthContext.is_super_admin` 在 `_build_jwt_context`（middleware.py L90）取自 **resolver 查库结果**，**不是** JWT payload 里的 `is_super_admin` claim。
- JWT 虽也携带 `is_super_admin` 字段（jwt.py L35，登录时由 resolver 写入），但鉴权链路并不信任该 claim 做权限判定。

### 8.2 能否通过伪造 JWT payload 提权？【代码 + 推断】

- 不能（在不知道服务端 `JWT_SECRET` 的前提下）。JWT 经 PyJWT 用服务端密钥验签（jwt.py L60-65），篡改 payload 会导致签名失效 → `InvalidTokenError` → 匿名 → strict 401。
- 即使持有合法登录态，本地把 payload 的 `is_super_admin` 改成 true：前端 `hasAction/canAccess` 会被欺骗（按钮解锁/菜单全显），但**后端 `_build_jwt_context` 重新查库，DB 列仍为 false → 后端依旧 403**。
- 唯一能授予超管的后端入口：`POST /api/v1/rbac/users`（rbac.py L368-387，受 `require_role("super_admin")` 保护），可在建号时设置 `is_super_admin`。该端点本身要求调用者已是超管，无垂直提权缺口【代码】。**但该端点缺少对"超管数量/自我提权"的额外约束，属设计层面待评估项（见风险清单 P2-3）。**

### 8.3 超管跨租户边界【代码】

- 超管在 `can_access_brand`（context.py L39-40）、`require_permission/role`、`require_resource_brand`、`BrandAccessMiddleware` 中**全部无条件放行**，可跨所有 org/brand 访问。
- 这是**显式设计的跨租户能力**（resolver L10-11 注释"跨越所有 Organization 的最高权限"），而非缺陷。超管无 org_id 边界，列表接口（如 brands.py L34）对超管不过滤、返回全量。
- 超管是否绕过资源状态检查：鉴权层只判"能否访问"，资源自身的业务状态校验（如 NotFound、状态机）仍在端点内执行，鉴权旁路不等于业务校验旁路【代码】。

### 8.4 前端超管与后端一致性

- 前端超管菜单全显、按钮全可用；后端超管隐式全权。**方向一致**。差异仅在强制力：前端可被本地篡改欺骗，后端不可绕过【代码】。

---

## 9. 页面访问与菜单权限一致性

### 9.1 菜单隐藏 vs 页面保护（12 个业务页面实测）【代码】

| 页面 | 菜单过滤（SideNav canAccess） | 页面级路由守卫 | 写按钮保护 |
|---|---|---|---|
| audit-logs | ✔ | **有（唯一）**：非超管整页替换为"仅超管可查看"，且不发请求（page.tsx L92-106） | – |
| brands/products/facts/knowledge/questions/authority/competitors/audits/content/ai-tests/growth（11 个） | ✔ | **无**：登录后直接输入 URL 均可进入页面并触发 GET 拉数 | 所有写按钮经 `payloadCanAction` 置 `disabled`，但处理函数内部无二次校验 |

### 9.2 关键发现

1. **11 个页面"只隐藏菜单、页面本身不保护"**。`middleware.ts` 只校验 token 有无与 `exp`，**不做任何角色判断**（middleware.ts 全文无 role 判定）【代码】。
2. 写按钮虽全部被 `disabled` 包裹（未发现裸奔写按钮），但这只是 DOM 属性：在 DevTools 移除 `disabled`、或控制台直接调 `apiFetch`，即可发起写请求。**前端无任何不可绕过的强制访问控制。**
3. 唯一的页面级拦截（audit-logs）同样基于**不验签的本地 JWT**，本地篡改 `is_super_admin=true` 即可绕过前端提示；但其后端 `GET /audit-logs` 受 `require_role("super_admin")` 保护，伪造者仍收到 403【代码】。
4. 因此前端 RBAC 的真实定位是 **UX 层（减少误操作/隐藏入口），强制访问控制 100% 依赖后端**。这是合理的纵深分工，但前端 `canAccess` fail-open 会让低权限用户看到本应隐藏的全部菜单（体验/信息架构问题，非数据泄露）。

---

## 10. 后端 API 权限覆盖情况

### 10.1 全量端点守卫分布（18 路由 / 120 端点，逐端点核对）【代码】

| 类别 | 数量 | 说明 |
|---|---:|---|
| A：显式 `require_permission`/`require_role` | 115 | 强制权限码/角色 |
| B：仅 `require_authenticated`（登录即可、无权限码） | 3 | 见下 |
| C：无任何 RBAC 依赖 | 2 | 均为公开健康探针 |

**B 类（仅认证）完整清单：**
1. `GET /api/v1/plans`（commercial.py L16）— 返回**全局套餐目录**（非租户数据），任何登录用户可读，无敏感归属信息【代码，主审已核实】。
2. `GET /api/v1/ai/health`（health.py L47）
3. `GET /api/v1/ai/health/snapshot`（health.py L71）

**C 类（零 RBAC，公开）：** `GET /health`、`GET /ready`（health.py L16、L21；`/ready` 含 PG/Redis 连通性，属基础设施探针，不含业务数据）。

### 10.2 资源归属守卫覆盖【代码】

- `require_resource_brand` 广泛用于 product/fact/document/question/ai_test/website_audit/authority/competitor/content/growth 等详情与写端点（products.py L50/60/74 等已抽查）。
- `require_resource_org` **全项目 0 次使用**；组织级隔离改由 rbac.py 内部 `_assert_org_access`（L33-50）手工实现（超管放行、org_id 不匹配 → 403）。
- `get_current_user` 在 brands.py 被 import 但未实际使用（死导入）；`get_resolved_user` 仅 auth.py 的 `/me` 使用。无路由用这两者构成"只认证不鉴权"的 B 类端点。

### 10.3 四类拒绝的区分（任务书重点，实测）【代码】

| 拒绝类型 | HTTP 状态 | 触发位置 | 错误标识 |
|---|---:|---|---|
| 认证失败（无凭证/验签失败/过期） | **401** | middleware.py L177-181；dependencies.py L53-56/80-82/97-98/122-124 | `RBAC_AUTH_REQUIRED` |
| 权限不足（有身份但缺权限码/角色） | **403** | dependencies.py L102-106（角色）、L128-132（权限码） | `缺少权限/角色...无权操作` |
| 租户/品牌范围不匹配 | **403** | middleware.py L190-198；resource_guard.py L61-65；rbac.py L46-50 | `RBAC_BRAND_ACCESS_DENIED` |
| 资源不存在 | **404** | 资源守卫先判不存在直接放行交端点；端点 `NotFoundError`/`get is None` | 防存在性枚举 |

后端**没有**把所有拒绝笼统归为 403：认证与授权分离（401 vs 403），且资源不存在优先返回 404 以避免跨租户探测资源存在性（bidirectional 测试 L284-290 已锁定此行为）【测试】。

### 10.4 是否存在"仅靠前端隐藏按钮"的高影响操作【代码】

未发现。所有高影响写操作（品牌/产品/内容/AI 测试/增长/审批/成员管理/超管建号）在后端均有对应 `require_permission`/`require_role` + 品牌/组织归属校验。前端 disabled 不是唯一防线。

---

## 11. 多租户隔离与 RBAC 组合分析

### 11.1 组织/品牌身份来源【代码】

- **org_id**：JWT 中虽有 `org_id` claim，但请求上下文的 `org_id` 由 `_build_jwt_context`（middleware.py L81）取 `next(iter(resolver.org_roles))`，即**查库得到的首个组织角色**，不直接信 JWT。
- **brand_ids**：`AuthContext.brand_ids` 来自 resolver 汇总的 `accessible_brand_ids`（org→team→brand、team→brand、直接授权三路径），同样查库。
- 列表接口的组织过滤：`list_brands`（brands.py L34-38）非超管强制 `Brand.org_id == ctx.org_id`，`ctx.org_id is None` 时 `where(False)`（返回空，防全量枚举）；rbac.py L99-101 组织列表同理。

### 11.2 请求参数能否覆盖可信身份/越租户【代码】

- 路径/query/body 里的 `brand_id` **只用于声明"想访问哪个品牌"，不会改变身份的可访问集合**；`BrandAccessMiddleware` 用 `ctx.can_access_brand(brand_id)` 比对，越权 → 403。
- `list_products`（products.py L22-33）强制要求 `brand_id` 查询参数，且该参数经中间件品牌校验，SQL 再 `where(Product.brand_id == brand_id)` —— 无法通过换参数读到他人品牌产品。
- 资源详情端点用 `require_resource_brand` 按"资源→品牌→组织"链校验，伪造他人资源 UUID → 403（存在）或 404（不存在）。
- 结论：**请求参数不能提升租户范围**，身份与范围均服务端查库决定。

### 11.3 超管跨租户【代码】

超管显式跨越全部 org/brand（见 8.3），是唯一的跨租户主体，且无品牌/组织过滤。普通角色（含 org_admin）被严格限制在本 org 内（`_assert_org_access`、品牌集合比对）。

### 11.4 现有租户隔离测试（重新核对当前代码，未直接采信历史结论）

- **pytest 套件**：`test_stage16_1_1_bidirectional_auth.py` 含 7 个非法攻击用例（跨组织品牌枚举、org 详情 403、事实 PATCH 403、空作用域 Key 403、未授权品牌 403、跨组织 revoke 403、伪 UUID → 404）【测试】；`test_stage16_1_api_key_security.py` 另含约 4 个越权/跨组织用例。
- **独立脚本工件**：`backend/scripts/_iso_attack_results.json` 实测记录 **16 个场景全部 `MATCH`**【测试】：匿名/伪造 Key→401（RBAC_AUTH_REQUIRED），跨品牌 path/query/body 三向量、事实/竞品/增长/内容/产品/网站审计越权→403（RBAC_BRAND_ACCESS_DENIED），合法→200，API Key 越权→403。
- **覆盖角色组合的缺口**：现有隔离测试主要用"两个不同 org 的普通注册用户（各自 org_admin）"对打，**缺少以 super_admin 跨租户访问的正向测试、以及 analyst/viewer 等低权限角色与品牌隔离组合的专项测试**【推断】。
- 历史"134/134 端点核查、16/16 隔离测试通过"经当前代码与工件重新核对：16/16 隔离结果工件属实【测试】；端点守卫当前实测为 120 端点（路由后续有增减），115 A + 3 B + 2 C，覆盖率 100%（除公开探针外全部有守卫）【代码】。

---

## 12. 已有测试覆盖与缺口

### 12.1 覆盖矩阵

| 测试类型 | 已覆盖 | 缺失 | 风险评级 |
|---|---|---|---|
| 前端角色矩阵 | P2 side-nav N1-N6 覆盖超管/已知角色菜单；N4 固化 canAccess fail-open | 未对 6 角色×17 菜单做全矩阵穷举；ACTION_ROLES 23 动作无独立单测 | 中 |
| 未知角色拒绝（前端） | N4 记录"未知角色 canAccess=true"（当前行为） | **缺"未知角色应拒绝"的目标态测试**（待修复后改） | 高（对应 RISK-7） |
| 空角色拒绝（前端） | N4 覆盖 canAccess 空角色放行 | hasAction 空角色拒绝无独立单测（仅逻辑可读） | 中 |
| 页面访问控制（前端） | side-nav 菜单可见性 | **11 个页面无页面级守卫，无对应测试**；audit-logs 页面拦截无组件测试 | 高 |
| API 权限拒绝（后端） | endpoint_permissions 静态守卫扫描 100% 覆盖；bidirectional/api_key 运行时 401/403 | **`require_role` 的 403 分支无端到端测试**（无普通用户打超管端点的用例） | 中 |
| 超级管理员旁路 | api_key_security 验证"API Key 不能授超管角色"；静态测试确认超管隐式全权 | **缺普通用户调 `/audit-logs`、`/rbac/users` 断言 403 的测试；缺超管跨租户正向测试** | 中 |
| 组织隔离 | bidirectional 7 攻击用例 + 隔离脚本 16 场景 | 未覆盖 super_admin 跨租户、低权限角色组合 | 中 |
| 品牌隔离 | path/query/body 三向量 + 多资源 403，伪 UUID 404 | analyst/viewer 品牌边界专项缺失 | 中 |
| 高影响操作授权 | 守卫静态扫描保证挂了依赖 | 缺 growth.approve、content.publish、超管建号等的运行时角色拒绝用例 | 中 |
| 未知/空角色（后端） | 无直接用例 | **完全没有"未知 role_code / 空 role_code → 拒绝"的后端测试**（服务层 create_api_key 对未知角色也不报错，落空权限集） | 中 |

### 12.2 后端测试基建要点【测试】

- `conftest.py` 直连真实 Postgres（非 mock），JWT 全部经真实 `/auth/register` 注册换取，角色由注册流程决定（注册者为自有 org 的 org_admin），**无法在测试中任意指定任意角色**——这是角色边界测试难写的根因之一。
- 7 个 stage16 文件共 48 个测试函数；启动策略测试（startup_policy 6 例）已锁定生产 fail-closed。
- 隔离脚本 `test_isolation_15.py` 不属 pytest 收集命名，是独立资产，结果落 JSON。

---

## 13. 风险清单及优先级

> 优先级定义：P0＝未授权访问/跨租户泄露/高影响越权；P1＝权限模型不一致/默认放行/角色边界不清；P2＝重复实现/可维护性/覆盖不足；P3＝代码整理/非安全优化。
> 每项均结合调用链与后端实际授权判定，不仅凭函数名/注释。

### RISK-7（P1）— 前端 `canAccess` 默认放行（fail-open）

- **文件/位置**：`frontend/src/lib/auth.ts` L140-147（`if(!role_code) return true`、`if(!allowList) return true`）
- **当前行为**：空角色或未知角色 → 所有菜单/路径判定为可访问。
- **触发条件**：登录态但 role_code 缺失/为空，或 JWT 含 ROLE_MENUS 之外的角色码。
- **影响范围**：SideNav 全菜单可见、可进入 11 个无页面守卫的业务页并触发其 GET 请求。
- **真实利用路径**：仅前端 UI 层。进入页面后的数据请求仍受后端权限码/品牌隔离拦截（后端 fail-closed），**拿不到越权数据，写操作按钮仍被 hasAction 禁用且后端二次拦截**。
- **是否已有测试**：P2 side-nav N4 固化当前（放行）行为【测试】。
- **推荐修复（下一阶段，不在本阶段实施）**：将两处 `return true` 改为 `return false`（fail-closed），并同步把 N4 测试从"固化放行"改为"断言拒绝"；回归全量菜单可见性。
- **兼容性影响**：若线上存在依赖"未知角色也能看到菜单"的临时账号，修复后菜单会被隐藏（但本就不应依赖此行为）；需全角色回归。
- **证据等级**：行为【代码】；无越权数据结论【代码 + 推断】。

### RISK-FE-1（P1）— 11 个业务页面缺少页面级访问控制

- **文件/位置**：`frontend/src/app/{brands,products,facts,knowledge,questions,authority,competitors,audits,content,ai-tests,growth}/page.tsx`；对照 `middleware.ts`（无角色判定）。
- **当前行为**：仅靠 SideNav `canAccess` 隐藏菜单，页面组件本身不拦截，登录后直输 URL 可进入。
- **触发条件**：低权限用户手动输入无权限页面 URL。
- **影响范围**：页面外壳/布局可见，页面内 GET 会发出；受后端保护时返回 403，页面多进入错误态而非干净的"无权限"提示。
- **真实利用路径**：无数据越权（后端兜底），属体验与信息架构缺陷。
- **是否已有测试**：无。
- **推荐修复**：引入统一页面级守卫（基于 `getCurrentPayload` + 角色矩阵，无权限渲染"无权限"占位或重定向），或在 middleware 增加角色层（需权衡 Edge 端不验签问题）。
- **兼容性影响**：需为每个页面补权限映射，配置错误可能误伤合法用户；建议可配置+回归。
- **证据等级**：【代码】。

### RISK-BE-1（P2）— JWT `role_code` 与后端 DB 权限存在时效/一致性窗口

- **文件/位置**：`backend/app/auth/middleware.py` L87（`role_code=payload.get("role_code")` 直接取 JWT）对照 L88-90（权限/品牌/超管查库）。
- **当前行为**：`require_role` 用的 `ctx.role_code` 来自 **JWT claim（登录时刻快照，60 分钟有效）**，而 `require_permission` 用的 `permission_codes` 来自**每请求查库**。
- **触发条件**：用户登录后被降级/改角色，access token 未过期（最长 60 分钟）。
- **影响范围**：`require_role` 保护的端点（仅 audit_logs 2 个 + rbac `/users` 1 个）在窗口期可能按旧角色放行；权限码类端点不受影响（实时查库）。
- **真实利用路径**：被撤销超管的用户，在其旧 token 有效期内仍可通过 `require_role("super_admin")`（因为 role_code 仍是 super_admin）。**但注意**：`ctx.is_super_admin` 已查库为 false，而 `require_role` L100 的超管短路只看 `ctx.is_super_admin`（已为 false），随后 L102 用 JWT 的 `role_code=="super_admin"` 比对仍命中 allowed_roles → 放行。这是真实的、有时间窗的角色残留风险。
- **是否已有测试**：无（无角色降级后旧 token 的测试）。
- **推荐修复**：让 `require_role` 也基于 resolver 查库的角色集合（如把 `ctx.role_code` 改为查库主角色，或在依赖内用 `ResolvedUser` 判定），与权限码口径统一。
- **兼容性影响**：每请求多一次角色解析（resolver 已在中间件 load，可复用，成本低）；可能影响依赖 JWT 快照的旧测试。
- **证据等级**：调用链【代码】；可利用性【推断，需运行时构造降级场景验证】。

### RISK-BE-2（P2）— 宽松模式（rbac_strict=false）匿名放行

- **文件/位置**：`config.py` L88（默认 False）；dependencies.py L78/99/125、resource_guard.py L56、middleware.py L184 的宽松分支。
- **当前行为**：非 strict 下匿名请求被放行（dev/旧测试兼容）。
- **触发条件**：服务以非生产环境配置且可被外部访问，或生产误设 `RBAC_STRICT=false`。
- **影响范围**：所有业务端点匿名可达。
- **真实利用路径**：生产已被 `validate_production` fail-closed 阻断（strict 非 true 拒绝启动）【代码】；仅在非生产误暴露时成立。
- **是否已有测试**：startup_policy 6 例锁定生产必须 strict【测试】。
- **推荐修复**：保留现状但强化部署文档；可考虑让宽松模式仅在 `ENVIRONMENT=local` 且绑定回环时生效。
- **兼容性影响**：可能影响本地/CI 旧测试（它们依赖宽松模式）。
- **证据等级**：【代码】+【测试】。

### RISK-BE-3（P2）— 超管授予端点缺少二次约束

- **文件/位置**：`backend/app/routers/rbac.py` L368-387（`POST /rbac/users` 可直接设 `is_super_admin`）。
- **当前行为**：任何已认证超管可无限创建新超管，无审批、无数量上限、无审计专门标记（通用审计除外）。
- **触发条件**：超管账号被滥用或被盗。
- **影响范围**：超管规模失控，爆炸半径大。
- **真实利用路径**：需先有超管身份，非垂直提权；属治理/护栏不足。
- **是否已有测试**：无。
- **推荐修复**：增加超管创建审批流/二次确认/专用审计事件/禁止自降权保护。
- **兼容性影响**：现有超管自动化建号脚本需适配。
- **证据等级**：【代码】；风险严重性【推断】。

### RISK-BE-4（P2）— 后端未知角色 API Key 不报错，落空权限集

- **文件/位置**：`backend/app/auth/api_key_service.py`（create_api_key 仅拦 super_admin 与非法 scope_mode，L68-73 经子代理核对）；无未知 role_code 拒绝。
- **当前行为**：给 API Key 传未知 role_code 不抛错，最终权限为空 → 实际调用 403（fail-closed，安全方向正确），但创建期不提示，易误配置。
- **是否已有测试**：无未知角色用例。
- **推荐修复**：创建期校验 role_code 存在于 roles 表，未知 → 400（与 rbac.py 成员管理 L174-176 对齐）。
- **兼容性影响**：依赖传非法角色的旧调用会从"静默成功"变为 400（本就是错误用法）。
- **证据等级**：【代码 + 推断】。

### RISK-6 关联（P2）— 前端与 middleware 重复 JWT 解码

- **文件/位置**：`frontend/src/lib/auth.ts` `decodeJwt`（不验签）与 `frontend/src/middleware.ts` `decodeJwtPayload`（Edge 版，仅取 exp）。
- **当前行为**：两套 base64 解码逻辑；middleware 只看 exp，且 `payload.exp` 缺失时不过期（与 RISK-5 口径差异相关）。
- **影响**：可维护性 + 过期判断口径不一致；非越权。
- **推荐修复**：抽公共解码 util、统一 exp 缺失按"无效/过期"处理。
- **证据等级**：【代码】。本阶段仅评估，不顺手修改。

### RISK-4 / RISK-5 与 RBAC 的关系（仅评估）

- **RISK-4（客户端登出不吊销 JWT）**：登出仅清本地存储（auth.ts `clearAuth`），服务端 access token 在 exp 前仍有效。结合 RISK-BE-1，被盗 token 在有效期内权限以查库为准（权限码实时），但角色快照残留窗口存在。与 RBAC 相关但属令牌生命周期问题，本阶段不修改。
- **RISK-5（过期判断口径差异）**：前端 `getCurrentPayload` 提前 30s 判过期、middleware 仅在 exp 存在时判断、exp 缺失则不过期。影响的是会话时长判定，不改变授权矩阵。

### 未发现 P0 风险

基于当前代码与测试证据，**未发现可被未授权用户实际利用导致跨租户数据泄露或高影响越权的 P0 漏洞**：后端 JWT 验签、每请求查库、strict fail-closed、品牌/组织三层隔离、资源 404 防枚举构成完整强制链。最高优先级问题为前端 fail-open（RISK-7）与页面守卫缺失（RISK-FE-1），均因后端兜底而不构成真实数据越权，定 P1。RISK-BE-1 是唯一具有真实（受限时间窗）后端角色残留可能的问题，因利用前提苛刻（需先登录且恰被降级）定 P2 偏上，建议优先验证。

---

## 14. P3 实施阶段建议（仅建议，不在本阶段执行）

按"先堵默认放行、再补页面守卫、随后后端口径统一、最后补测试网"的顺序：

1. **第一步（P1，前端）**：修复 `canAccess` fail-open（RISK-7），空/未知角色统一 `return false`；同步改写 P2 side-nav N4 测试为目标态。
2. **第二步（P1，前端）**：为 11 个无守卫页面增加统一页面级权限守卫组件（无权限渲染占位，不依赖隐藏菜单）；middleware 是否加角色层需单独评审（Edge 不验签，建议保持只认证）。
3. **第三步（P2，后端）**：统一 `require_role` 的角色口径为查库（RISK-BE-1），消除 JWT 角色快照窗口；复用中间件已 load 的 resolver，避免额外查询。
4. **第四步（P2）**：API Key 创建期校验未知角色（RISK-BE-4）；评估超管建号护栏（RISK-BE-3）。
5. **第五步（P2/P3）**：补齐第 15 节测试；抽公共 JWT 解码 util（RISK-6）。
6. 每步独立提交、独立回归，前端保持 98+ 测试全绿、0 TS 错误、build 通过；后端在真实 Postgres 测试库运行（不得对生产/共享库执行）。

---

## 15. P3 测试用例设计（仅设计，不实施）

严格分三层，不互相替代。

### 15.1 前端单元测试（Vitest，纯函数 auth.ts）

- UT-FE-01：`canAccess` 空 role_code → 修复后应 **false**（目标态；当前为 true，先红后绿）。
- UT-FE-02：`canAccess` 未知 role_code（如 `"ghost"`）→ false。
- UT-FE-03：6 合法角色 × 17 路径 key 全矩阵穷举，断言与 ROLE_MENUS 完全一致。
- UT-FE-04：`hasAction` 空角色 → false；未知 action → false；未知角色 → false。
- UT-FE-05：普通角色（viewer/analyst）对 `start_ai_test/start_growth/execute_growth_task` 等 → false，证明普通角色得不到超管动作。
- UT-FE-06：`is_super_admin=true` 时 canAccess/hasAction 恒 true（超管语义）。
- UT-FE-07：`canAccess` 与 `hasAction` 默认策略一致性断言（fail-closed 对齐后）。
- UT-FE-08：`payloadCanAction` 在 token 过期/缺失/角色切换后返回值正确刷新。

### 15.2 前端组件测试（RTL + happy-dom）

- CT-FE-01：viewer 渲染 SideNav 仅见 dashboard/系统总览，无写操作入口。
- CT-FE-02：analyst 仅见 dashboard/系统总览/reports/ai-metrics。
- CT-FE-03：org_admin 不见 audit-logs/ai-tests/growth 等超管/受限菜单。
- CT-FE-04：未知角色用户 SideNav 不显示受保护菜单（修复后目标态）。
- CT-FE-05：直接渲染无权限页面（如 viewer 渲染 growth/page）→ 出现"无权限"占位且不发起业务 apiFetch（需配合页面守卫落地）。
- CT-FE-06：audit-logs 非超管显示"仅超管可查看"、超管正常加载（含不验签 payload 模拟）。
- CT-FE-07：权限状态变化（storage/focus 事件）后菜单与按钮 UI 更新。

### 15.3 后端权限测试（pytest，真实测试库，三层分开）

**认证/授权层（401/403）：**
- UT-BE-01：无凭证访问受保护端点 → 401（strict）。
- UT-BE-02：验签失败/过期 token → 401。
- UT-BE-03：已登录但缺权限码 → 403（如 viewer 调 content.publish）。
- UT-BE-04：**普通用户调 `GET /audit-logs` 与 `POST /rbac/users` → 403**（补 require_role 端到端缺口）。
- UT-BE-05：未知 role_code 用户/API Key → 受保护端点 403；API Key 传未知角色创建期 → 400（配合 RISK-BE-4 修复）。
- UT-BE-06：空角色（无任何绑定）用户 → 权限端点 403。

**多租户数据隔离层（独立于 403 鉴权，验证 DB 范围）：**
- IT-BE-01：跨 org 品牌列表不返回他组织品牌（已有，补全断言）。
- IT-BE-02：跨 brand 资源 path/query/body 三向量 → 403（覆盖更多资源：authority/content_strategy/growth_m13）。
- IT-BE-03：伪 UUID → 404（防存在性枚举）。
- IT-BE-04：**super_admin 跨租户访问正向测试**（明确这是被允许的，并锁定边界）。
- IT-BE-05：**analyst/viewer 低权限角色 + 品牌隔离组合**（当前缺口）。
- IT-BE-06：请求参数篡改 brand_id 不能扩展可访问范围（身份集合不变）。
- IT-BE-07（配合 RISK-BE-1）：角色降级后，旧 token 在 `require_role` 端点的行为断言（修复后应即时按新角色拒绝）。

**高影响操作授权层：**
- E2E-BE-01：growth.approve、content.publish、ai_test.run、超管建号分别由无权限角色调用 → 403。
- E2E-BE-02：API Key 权限白名单 ∩ 角色权限防提权（已有，补 super_admin 角色拒绝断言）。

> 约束：后端测试需可在测试库构造多角色用户（当前 conftest 仅能注册出 org_admin）。建议在 P3 实施时先扩展测试基建（提供显式角色绑定 fixture/helper），否则 UT-BE-04/05、IT-BE-05 难以编写。此为实施前置条件。

---

## 16. 可能的兼容性风险

1. **修复 canAccess fail-open（RISK-7）**：依赖"未知角色可见菜单"的历史账号会丢失菜单入口；需全角色回归，确认无合法角色被误判为未知。
2. **新增页面守卫（RISK-FE-1）**：权限映射配置错误会误伤合法用户；建议守卫矩阵单一数据源、可测试。
3. **require_role 改查库（RISK-BE-1）**：可能改变依赖 JWT 角色快照的现有测试预期；需同步更新 stage16 测试。
4. **API Key 未知角色改 400（RISK-BE-4）**：历史若存在静默创建的非法角色 Key，升级后会暴露配置错误（预期内）。
5. **后端测试基建扩展**：引入显式角色 fixture 需保证不污染 conftest 的 autouse 限流重置与品牌种子。
6. 所有前端改动须维持 P2 基线（Vitest 98+ 全绿、两套 TS 0 错误、22 routes build 成功），不得回退 BUG-1/RISK-1 修复。

---

## 17. 未调查或无法确认的事项

1. **运行时行为未实测**：本阶段按任务书未运行任何改状态测试。RISK-BE-1（角色降级旧 token 窗口）的真实可利用性仅静态推断【待验】，需在隔离测试库构造"登录→降级→用旧 token 打 require_role 端点"验证。
2. **`api_key_service.py` 全文**：经子代理核对关键行（L68-73 等），主审未逐行通读其静态 env Key 收敛的全部边界；静态 Key 全量放行已被生产 fail-closed 与隔离脚本场景 16 部分覆盖，建议实施阶段补读。
3. **18 个路由的每个端点**：守卫分布由子代理逐端点统计、主审抽查 4 个路由取证；B/C 类清单已完整列出，但 A 类 115 个端点的具体权限码字符串未逐一在本报告展开（存于扫描资产 `backend/scripts/export_endpoint_guard_matrix.py` 等，可在实施阶段生成全量矩阵）。
4. **前端 11 页面处理函数内部**：确认写按钮均 disabled 包裹、未发现裸奔写按钮，但未逐一审计每个 onClick 的全部边界（如批量操作、二次确认弹窗内的按钮）。
5. **真实生产配置**：`ENVIRONMENT`、`RBAC_STRICT`、`JWT_SECRET` 等实际部署值未在本仓库环境内核实（fail-closed 代码保证缺失即拒启动，但实际密钥强度/轮转策略属运维范畴）【待验】。
6. **超管账号的实际数量与管理流程**：代码层无上限，实际治理情况需查运行库，本阶段不连库。

---

## 18. 最终结论

1. **后端 RBAC 强制链完整且方向正确（fail-closed）**：JWT 服务端验签、每请求查库解析权限/品牌/超管（不采信可被前端篡改的 claim）、生产 `RBAC_STRICT=true` fail-closed、品牌三层隔离 + 资源归属守卫 + 组织边界手工校验、401/403/404 语义清晰分离、16 场景隔离攻击结果全 MATCH。**未发现可实际利用的 P0 未授权/跨租户/高影响越权漏洞。**
2. **超管旁路不可通过伪造 JWT 获得**：超管权威来源是 DB 列且每请求查库；唯一授予入口本身要求超管身份。超管跨租户是显式设计能力，边界清晰。
3. **前端权限是 UX 层而非强制层**：`hasAction` 默认拒绝（正确），但 `canAccess` 对空/未知角色默认放行（RISK-7，P1），且 11 个页面仅有菜单隐藏、无页面级守卫（RISK-FE-1，P1）。这些问题因后端独立兜底而**不构成真实数据越权**，但应在 P3 修复以收敛默认策略、补齐纵深。
4. **最需优先验证的后端问题是 RISK-BE-1**：`require_role` 使用 JWT 角色快照而非查库角色，存在最长 access-token 生命周期内的角色降级残留窗口；建议实施阶段先以运行时测试证实/证伪，再统一口径。
5. **测试主要缺口**：后端缺 `require_role` 403 端到端、未知/空角色拒绝、超管跨租户正向、低权限角色隔离组合、角色降级窗口五类；前端缺全角色矩阵、目标态 fail-closed、页面守卫三类。后端需先扩展多角色测试 fixture 才能补齐。
6. **本阶段严格遵守只读约束**：未修改任何生产代码/测试/依赖/配置/数据库/JWT/RBAC 矩阵/middleware/认证逻辑/Router 依赖/租户隔离，未执行 Git 写操作，未运行改状态测试，未伪造 Token 或攻击生产。历史未提交工作（P0+P1/BUG-1/RISK-1/P2）原样保留。

**Phase 0 到此完成并停止，等待人工验收。未开始 P3 Phase 1，未提交 Git，未清理任何历史未提交文件。**
