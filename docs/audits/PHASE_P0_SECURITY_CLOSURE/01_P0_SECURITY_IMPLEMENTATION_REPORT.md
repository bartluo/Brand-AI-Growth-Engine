# P0 安全缺陷修复实施报告

**任务编号：** PHASE-P0-SECURITY-CLOSURE-001
**修复提交：** `8132c03b06fb63a6599e51604ecda0670764a8ff`
**审计基线：** `0041885fdbc130c8d782b4c58ef57ea8ae06c25d`
**修复前 HEAD：** `47d39446c6fd40c72453d0709804299eaffe1cd2`
**执行日期：** 2026-12-07

本阶段仅关闭四个已确认的 P0 多租户安全问题，未进行 RBAC 架构重构、未引入 RLS、未修改数据库结构、未新增业务功能。所有修复均在最新 HEAD 上以最小改动完成。

---

## P0-01 公开注册导致组织接管

### 原始缺陷

修复前 [auth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/auth.py) 的 `register`（原 L45-L98）逻辑为：

1. 先创建并 `flush()` 新 User；
2. 若请求携带 `org_name`，将其转成 slug 后查询 `organizations`；
3. **若该 slug 已存在，直接把新用户写入 `user_org_members`，角色 `org_admin`**；
4. 再写入默认团队的 `team_members`（同样 `org_admin`）。

因此任何外部人员只要提交一个已知/猜中的组织名或 slug，即可加入现有组织并取得组织管理员权限，属于典型的组织接管漏洞。

### 修复内容

文件：[backend/app/routers/auth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/auth.py)

- 新增 `_org_slug()`（L45-L46），统一 slug 归一化规则（与旧逻辑一致），避免大小写/空格绕过。
- `register`（L49-L109）改为：
  - L61-L69：在**任何数据库写入之前**检查 slug 是否已存在；存在则直接返回 `409`，不再创建 User/Org/成员/团队记录；
  - L82-L91：仅当 slug 不存在时创建**新** Organization，并将注册者设为其 `org_admin`；
  - 保留新组织注册、默认团队创建、登录与 token 签发能力。

### 安全语义

- 公开注册不再具备“加入已有组织”的能力。
- 未经验证的组织名/slug 不再成为组织授权凭证。
- 注册失败发生在写入前，不会产生残留 User / UserOrgMember / TeamMember。
- 仓库当前不存在经过安全验证的邀请令牌机制，因此本阶段按任务要求直接禁止公开加入已有组织，未擅自新增邀请系统。

---

## P0-02 租户角色字符串提权为平台超级管理员

### 原始缺陷（多入口）

1. 角色写入入口未区分平台级与租户级角色：
   - `add_org_member` 仅校验 role 存在于 `roles` 表，可写入 `super_admin`；
   - `add_team_member` **完全没有角色校验**，可写入任意字符串（含 `super_admin`）；
   - `grant_brand_access` 同样只校验 roles 表存在性；
   - [rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/rbac.py) 原 L163-L317。
2. [resolver.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/resolver.py) 将 org/team/brand 三处的 `role_code` 原样聚合进 `roles`，`primary_role()` 按优先级取最高值，租户级 `super_admin` 会成为主角色。
3. [dependencies.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/dependencies.py) 的 `require_role()` 仅判断 `ctx.role_code in allowed_roles`，只要主角色字符串是 `super_admin` 即放行，不检查 `ctx.is_super_admin`。
4. `POST /api/v1/rbac/users` 依赖 `require_role("super_admin")`，因此上述字符串角色可直接调用超级管理员接口。

### 修复内容

#### A. 角色写入入口 fail-closed

文件：[backend/app/routers/rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/rbac.py)

- 新增租户角色白名单 `TENANT_ROLE_CODES`（L53-L57）与统一校验函数 `_validate_tenant_role()`（L60-L70）：
  - `super_admin` → `403`（平台级角色，禁止经由租户接口授予）；
  - 未知角色 → `400`（fail-closed）；
  - roles 表中不存在的角色 → `400`。
- 三个写入入口全部接入校验：
  - `add_org_member`：L184 定义，L194 调用；
  - `add_team_member`：L260 定义，L268 调用（补上此前缺失的角色校验）；
  - `grant_brand_access`：L304 定义，L314 调用。
- `POST /rbac/users`（L386-L387）继续只允许平台超级管理员调用，且 `is_super_admin` 仅能由该入口写入；其他注册/成员授权入口均不接收该字段。

#### B. Resolver 身份解析 fail-closed

文件：[backend/app/auth/resolver.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/resolver.py)

- 新增 `TENANT_ROLE_CODES`（L42 起），org / team / brand 三条授权路径只接受五个租户角色：
  - org 路径：L91-L93；
  - team 路径：L110-L112；
  - UserBrandPermission 路径：L126-L128。
- 历史库中残留的租户级 `role_code=super_admin`（或任何未知角色）被**直接忽略**：不进入 `roles`、不进入 `org_roles`、不产生 `accessible_brand_ids`。
- `is_super_admin` 仍只来自 `users.is_super_admin`（`load()` L64 起早退分支）。
- `primary_role()`（L177-L189）增加防御：租户角色集合中的 `super_admin` 只有在 `is_super_admin=True` 时才可成为主角色，否则被过滤。

#### C. require_role 权限判定

文件：[backend/app/auth/dependencies.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/dependencies.py)

- `require_role()`（L89-L123）：
  - 当 `allowed_roles` 包含 `super_admin` 时，必须 `ctx.is_super_admin is True`，否则 `403`（L104-L113）；
  - 其他租户角色的判定语义保持不变（L114-L121）；
  - 匿名 + `rbac_strict=true` → `401`；已认证但无权 → `403`。

### 安全语义

- 平台超级管理员身份边界收口为唯一权威字段 `users.is_super_admin`。
- 租户授权（org/team/brand）不能产生平台级权限，历史非法记录也不会被解析为超管。
- 真实超级管理员的管理能力不受影响（回归测试覆盖 `/api/v1/audit-logs` 与 `POST /rbac/users`）。

---

## P0-03 商业用量与 AI 成本跨租户读取

### 原始缺陷

修复前 [commercial.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/commercial.py)：

- `GET /api/v1/usage/{brand_id}`（原 L37-L40）只挂 `require_permission("report.view")`，直接 `get_brand_usage(brand_id)`；
- `GET /api/v1/ai-costs/{brand_id}`（原 L43-L62）只挂 `require_permission("cost.view")`，直接按路径 brand_id 查询 `AICallLog`。

权限码只回答“能否查看该类数据”，不回答“该品牌是否属于当前租户”。同时 [middleware.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/auth/middleware.py) 的品牌提取只覆盖 `/api/v1/brands/` 路径、query 参数与 JSON body，`/usage/{id}` 路径不在其中，导致资源级校验缺失。任意拥有 `report.view` / `cost.view` 的用户可读取其他品牌的用量与成本。

### 修复内容

文件：[backend/app/routers/commercial.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/commercial.py)

- 新增 `_assert_brand_access()`（L18-L36）：复用统一 `AuthContext.can_access_brand()`：
  - 未认证 + strict → `401`；宽松模式保留历史匿名兼容；
  - `super_admin` 放行；
  - JWT 必须命中授权品牌集合；API Key 必须命中其品牌作用域；否则 `403`（携带 `X-RBAC-Error`）。
- 新增 `_assert_brand_exists()`（L38-L41）：授权通过后再判断品牌是否存在，不存在返回 `404`。
- `get_usage`（L68-L73）与 `get_ai_costs`（L78 起）均改为**先授权、后读取**：
  - usage：L71 授权 → L72 存在性 → L73 读取配额；
  - ai-costs：L84 授权 → L86-L88 存在性 → 再查询 `AICallLog`。

### 安全语义

- permission_code 不再替代 brand_id 归属校验。
- 普通用户与受限 API Key 无法读取其他品牌商业数据；真实 super_admin 保持跨品牌能力。
- 不存在品牌：普通用户 `403`（不泄露存在性），super_admin `404`。

---

## P0-04 知识库上传跨租户写入

### 原始缺陷

修复前 [knowledge.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/knowledge.py) 的 `upload_document`（原 L33-L91）：

- brand_id 来自 `multipart/form-data`，全局 `BrandAccessMiddleware` 只解析 JSON body，无法提取该字段；
- 端点内仅做 `db.get(Brand, brand_id)` 存在性检查（原 L43-L44）；
- 随后直接归档旧版本、创建目录、`write_bytes()` 落盘、插入 `KnowledgeDocument` 并 `commit()`、再入队 Worker。

因此任何拥有 `knowledge.upload` 权限的用户都可向任意品牌目录写文件并创建文档记录。

### 修复内容

文件：[backend/app/routers/knowledge.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/routers/knowledge.py)

- `_check_brand()`（L25-L41）改为覆盖**所有已认证身份**：
  - JWT 与 API Key 都通过 `ctx.can_access_brand(brand_id)` 判定；
  - `super_admin` 放行；
  - 越权 → `403`（`X-RBAC-Error`）。
- `upload_document`（L44-L107）在任何文件读取/落盘/数据库写入**之前**执行 `_check_brand()`（L54-L56），随后才做品牌存在性检查（L57-L58）。
- 文件与数据库一致性（L100-L106）：`db.commit()` 放入 try/except，提交异常时删除已写入文件后再抛出，避免孤儿文件。
- 越权请求在授权阶段即被拦截，不会读取文件内容、不会创建目录/文件、不会产生数据库记录、不会触发 Worker 入队。

### 安全语义

- multipart 上传的品牌隔离由端点显式完成，不再依赖全局中间件。
- 越权上传无磁盘、无数据库、无队列副作用。
- 合法上传仍进入原有 202 + 异步处理流程（回归测试验证状态 `pending` 且入队函数被调用一次）。

---

## 修改文件清单

| 文件 | 修改类型 |
|---|---|
| `backend/app/routers/auth.py` | P0-01 注册收紧 |
| `backend/app/routers/rbac.py` | P0-02 租户角色写入校验 |
| `backend/app/auth/resolver.py` | P0-02 身份解析 fail-closed |
| `backend/app/auth/dependencies.py` | P0-02 require_role 平台身份判定 |
| `backend/app/routers/commercial.py` | P0-03 品牌资源级授权 |
| `backend/app/routers/knowledge.py` | P0-04 上传品牌授权与文件一致性 |
| `backend/tests/test_p0_security_closure.py` | 新增 24 个安全回归测试 |
| `backend/tests/test_stage16_1_startup_policy.py` | 测试环境隔离（postgres_password 与本地 .env 解耦） |
| `backend/tests/test_p0a1_v1_asgi.py` 等 4 个文件 | 迁移至 `backend/scripts/`，避免 pytest 收集期执行 |
| `.github/workflows/ci.yml` | 更新 pytest 步骤说明（收集已恢复正常） |

## 明确未做

- 未修改数据库 schema、未新增/修改 migration。
- 未引入 RLS、未重构 AuthContext、未替换 RBAC 架构。
- 未清理生产/本地历史数据中的非法角色记录（按要求仅保证解析 fail-closed）。
- 未进入 P1 / RLS 实施阶段。
