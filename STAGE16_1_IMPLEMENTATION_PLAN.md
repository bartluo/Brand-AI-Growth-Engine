# 阶段 16.1 实施计划：RBAC 遗留问题修复与安全加固

> 依据：`STAGE16_ACCEPTANCE_REPORT.md` 遗留问题 L1–L6
> 原则：在现有 RBAC 数据模型与 31 权限码基础上补齐缺口，不重写 RBAC、不删除/弱化现有测试、不降低校验标准、所有 DB 变更走 Alembic、每项修复配自动化测试并记录真实结果。

---

## 0. 启动检查结论（2026-11-28 实测）

| 检查项 | 实测结果 | 影响 |
|---|---|---|
| Git 分支 | `master` | 在 master 工作区直接修改（不新建分支，除非另行要求） |
| 工作区 | 大量未提交改动；整个 `app/auth/`、`app/core/audit.py`、`app/routers/rbac.py`、迁移 0007–0011 均为**未跟踪** | 本阶段改动叠加在未提交工作区，交付时单独列清单；不执行 commit（除非用户要求） |
| Alembic 版本 | `alembic current = 0011 (head)`，单一 head，无分叉 | 可干净追加 `0012` |
| API Key 存储 | **无 API Key 数据表**，当前仅 `.env` 的 `API_KEYS` 静态字符串 | L3 需新建表 + 迁移 |
| AuditLog 表 | 已有 `user_id`(String(100))、`brand_id`，**缺** `org_id/api_key_id/auth_type/request_id/role_code` | L4 需加列迁移 |
| 权限体系 | 6 角色 / 31 权限码 / 82 映射，`0011` 迁移内含 seed | 优先复用 31 码；新增码须评估并补 seed + 角色映射 |
| 生产编排 | `docker-compose.prod.yml` 用 `env_file: .env`，未显式声明安全变量；healthcheck 打 `/ready`（公开） | L1 需显式传 `RBAC_STRICT/REQUIRE_API_KEY/APP_ENV/JWT_SECRET` |
| L6 前端 | `frontend/src/app/brands` 未引用 `org_id/team_id` | 默认仅后端 Schema 补只读字段，前端不强制改造 |

---

## 1. 总体架构：统一认证上下文（贯穿 L2/L3/L4/L5 的基础）

当前问题根因是认证信息分散（`request.state.current_user` / `state.brand_id` / `state.user_id` 字段名不一致，API Key 与 JWT 两套逻辑）。先建立**统一请求认证上下文**，再让中间件、依赖注入、审计、限流都从它读取。

### 1.1 新增 `app/auth/context.py`

定义 `AuthContext`（轻量、请求级），由认证中间件构造并挂到 `request.state.auth`：

```
auth_type:   "jwt" | "api_key" | "anonymous"
user_id:     uuid.UUID | None        # JWT 用户；纯 API Key 为 None
api_key_id:  uuid.UUID | None        # API Key 主键
org_id:      uuid.UUID | None        # 可信解析的组织
role_code:   str | None              # JWT 主角色 / API Key 绑定角色
brand_ids:   set[uuid.UUID]          # 可访问品牌范围（API Key 为显式授权子集）
permission_codes: set[str]           # 有效权限码集合
is_super_admin: bool
```

同时向后兼容写入旧字段 `state.current_user` / `state.brand_id` / `state.user_id`，保证未改造端点不崩。

### 1.2 中间件收敛（L5）

- 保留 `AuthMiddleware` 作为**唯一认证入口**，内部分流 JWT 与 API Key，构造 `AuthContext`。
- `app/core/security.py` 的 `APIKeyMiddleware`（未注册的旧实现）**删除**，其恒定时间比较等能力并入统一服务 `app/auth/api_key_service.py`，消除两套逻辑。
- `BrandAccessMiddleware` 改为从 `AuthContext` 取品牌范围与身份，不再各自读 header。
- 公开路径白名单显式集中常量（health/ready/live/metrics/openapi/docs、auth register/login/refresh、plans）。

### 1.3 依赖注入增强（L2 基础）

`app/auth/dependencies.py` 在现有 `get_current_user/require_permission/require_role` 上新增：

- `get_auth_context(request) -> AuthContext`
- `require_authenticated()`：任何非匿名（JWT 或 API Key）才可通过，否则 401
- 复用现有 `require_permission(*codes)`，使其同时识别 JWT 与 API Key 的 `permission_codes`
- 品牌/组织归属继续由 `BrandAccessMiddleware` + resolver 兜底，写操作在路由业务前被依赖拦截（权限失败不触达 DB 写）

---

## 2. 任务一：L1 生产强制严格模式

### 2.1 现状
`config.py` 已有 `validate_production()`，但仅在 `app_env in prod/production` 时触发，且依赖 `.env` 显式配置；`rbac_strict` 默认 `False`，变量缺失即宽松。

### 2.2 修复方案（fail-closed）
文件：`app/core/config.py`
1. `validate_production()` 增加并强化校验（任一不满足返回错误，`create_app()` 启动即 `RuntimeError` 拒绝启动）：
   - `APP_ENV=production/prod` 且 `rbac_strict is not True` → 报错（覆盖"变量缺失"和"显式 false"两种）
   - `require_api_key is not True` → 报错
   - `jwt_secret` 仍为默认占位值 → 报错
   - CORS 含通配符/localhost → 报错（已有，保留）
2. 新增"显式宽松"开关语义：开发环境必须**显式** `RBAC_STRICT=false` 才宽松；文档与 `.env.example` 注明，避免"忘记配置=静默宽松"。
3. 启动日志只打印模式标志（如 `rbac_strict=true auth_mode=strict`），**禁止**输出 JWT_SECRET/API_KEYS 原值；审计现有启动日志确保无密钥泄漏。
4. `docker-compose.prod.yml` backend/worker 的 `environment` 显式声明 `APP_ENV: production`、`RBAC_STRICT: "true"`、`REQUIRE_API_KEY: "true"`，并保留 `env_file` 注入密钥；`.env.example` 补 `RBAC_STRICT`、`JWT_SECRET`、`REQUIRE_API_KEY` 占位与注释。
5. 容器 healthcheck 仍打 `/ready`（公开、不经过 RBAC），但应用进程的启动校验在 uvicorn import `create_app()` 时已先执行——配置不合规进程根本无法启动，healthcheck 无法绕过。

### 2.3 测试计划（真实启动行为，非只读 .env）
新增 `tests/test_stage16_1_startup_policy.py`：
- 用 `monkeypatch` 设 `APP_ENV=production` 且不设 `RBAC_STRICT` → 断言 `validate_production()` 返回含 strict 的错误
- `APP_ENV=production + RBAC_STRICT=false` → 断言报错
- `APP_ENV=production + RBAC_STRICT=true + REQUIRE_API_KEY=true + 非默认 JWT_SECRET + 合规 CORS` → 断言错误列表为空
- `APP_ENV=dev + RBAC_STRICT=false`（显式宽松）→ 断言不报错、行为宽松
- 断言设置对象不含/不打印密钥（日志快照检查）

---

## 3. 任务二（最高优先级）：L2 端点细粒度权限覆盖

### 3.1 全量端点核查方法（不依赖单一 AST）
1. 用 `scripts/audit_endpoints.py` AST 扫描拿全量路由（当前 124）。
2. 结合每个 router 的真实依赖注入、`AuthMiddleware/BrandAccessMiddleware` 实际执行链，人工核对每个端点的：方法/路径/模块/认证/权限码/组织校验/品牌校验/资源归属/审计/匿名可达/写越权风险。
3. 产出 **`STAGE16_1_API_PERMISSION_MATRIX.md`**，逐行列全量端点（不只改动项）。

### 3.2 授权映射原则（基于现有 31 权限码，不擅自扩权）
- 读操作（GET 列表/详情）→ 对应 `*.view`（brand.view/content.view/knowledge.view/ai_test.view/growth.view/report.view/cost.view/audit.view）
- 创建/编辑 → `*.edit` / `*.upload` / `brand.create`
- 发布/审批 → `content.publish` / `growth.approve`
- 删除 → `*.delete`
- 报告导出 → `report.export`
- 组织/团队/成员/品牌授权 → org.*/team.*/brand.manage_members/org.manage_users
- 仪表盘/报告 → `report.view`（聚合数据，需登录 + 数据范围限定）
- 公开端点仅限：health/ready/live/metrics/openapi/docs、auth 三端点、plans 列表

### 3.3 无 brand_id 端点收口（报告点名项）
| 端点类 | 处理 |
|---|---|
| `dashboard/summary`、`reports`、`reports/export` | `require_authenticated` + `report.view`（导出再加 `report.export`）；数据按 `AuthContext.brand_ids` 过滤，无法确定范围则拒绝，不返回全量 |
| `growth/plan`、`growth_m13/*`、`content_strategy/*` | 对应 `growth.run/edit`、`content.strategy`；body 内 brand_id 仍经 BrandAccess 校验 |
| `rbac GET roles/permissions` | `require_authenticated`（登录用户可读权限字典，用于前端按钮态），但组织/成员列表加 `org.view` 且按所属 org 过滤 |
| `health/ai/*` | 含 provider 配置/配额信息，收紧为 `require_authenticated`；`/health`、`/ready` 保持公开（最小信息） |
| `authority-sources/trend` 等 | `brand.view`/对应 view 码 + brand_id 范围 |

### 3.4 业务前置校验
所有写操作（POST/PUT/PATCH/DELETE）的权限依赖在 FastAPI 依赖注入阶段执行，**先于函数体 DB 写**；为关键写路径补测试：viewer 调 POST→403、无 content 权限调 publish→403、非管理员改组织成员→403、非 brand_manager 改品牌→403、普通用户删除→403，并断言目标表无新增/变更。

### 3.5 新增权限码评估
若发现 31 码无法准确表达的动作（如 `dashboard.view`、`api_key.manage`、`question.*`、`authority.*`、`competitor.*`、`product.*` 等当前无专属码的模块），**不拿管理员码硬凑**，按以下流程：
1. 在 `0012` 迁移 seed 新权限码（`ON CONFLICT DO NOTHING`，幂等）
2. 明确授予哪些角色（遵循最小权限，默认只给 org_admin/brand_manager，viewer 不给写码）
3. 同步更新角色映射 seed 与矩阵文档
4. 为新码补测试
候选新增（最终以矩阵审查为准）：`api_key.manage`、`dashboard.view`、`product.view/edit`、`competitor.view/edit`、`authority.view/edit`、`question.view/edit`、`website_audit.view`、`fact.view/edit`。

### 3.6 测试计划
新增 `tests/test_stage16_1_endpoint_permissions.py`：基于 6 角色构造 JWT，对每类端点做"允许/拒绝"矩阵断言；匿名访问受保护端点→401；越权→403。

---

## 4. 任务三：L3 API Key 组织/品牌/权限范围限制

### 4.1 新数据模型（迁移 `0012_api_key_scoping`）
新表 `api_keys`：

| 列 | 类型 | 说明 |
|---|---|---|
| id | UUID PK | |
| name | String(120) | 用途名 |
| org_id | UUID FK organizations | 所属组织，隔离边界 |
| key_prefix | String(16) indexed | 明文前几位，仅用于展示识别（如 `bage_abcd…`） |
| key_hash | String(128) unique indexed | SHA-256 哈希，**不存明文** |
| scoped_brand_ids | JSONB default [] | 允许品牌；空数组=组织内全部（显式语义，非跨组织） |
| permission_codes | JSONB default [] | 允许权限码白名单 |
| role_code | String(60) | 绑定角色（默认 viewer，绝不 super_admin） |
| status | String(20) default active | active/revoked |
| created_by | UUID FK users SET NULL | 创建者 |
| expires_at | DateTime(tz) nullable | 过期时间 |
| revoked_at | DateTime(tz) nullable | 撤销时间 |
| last_used_at | DateTime(tz) nullable | 最后使用 |
| created_at/updated_at | DateTime(tz) | |

约束：`is_super_admin` 不落 API Key；服务层强制 `role_code != super_admin`。

### 4.2 安全机制（`app/auth/api_key_service.py`）
- 创建：生成 `secrets.token_urlsafe(32)`，加项目前缀 `bage_`；**明文仅创建响应返回一次**；库存 SHA-256 hash + prefix。
- 校验：恒定时间比较 hash；校验 status=active、未过期、未撤销；更新 last_used_at。
- 范围解析：`AuthContext.brand_ids` = Key 的 scoped_brand_ids（空则该 org 下全部品牌，**限定 org 内**）；`permission_codes` = Key 白名单 ∩ 该角色实际拥有码（取交集，防提权）。
- 兼容：保留 `.env API_KEYS` 作为**过渡期只读运维 Key**，在 strict 生产下默认视为组织无关、仅最小权限并在文档标注 deprecation；新业务一律走 DB Key。（是否保留 env key 作为可配置项，默认关闭，避免破坏阶段9部署）

### 4.3 管理端点（新 router `app/routers/api_keys.py`，挂 `/api/v1/api-keys`）
- POST 创建（`api_key.manage` + org_admin/brand_manager，仅能在自己 org 创建）
- GET 列表（只返回 prefix/元数据，永不返回 hash/明文）
- POST `/{id}/revoke` 撤销
- 全部经组织归属校验，跨 org 访问→403/404

### 4.4 中间件流程
请求 → 识别 `X-API-Key` → 查 hash → 校验状态/有效期 → 解析 org → 限定品牌集合 → 交集权限 → 构造 `AuthContext(auth_type=api_key)` → BrandAccess 用该上下文校验（**不再匿名全量放行**）→ 审计记录 api_key_id。

### 4.5 攻击测试（重设计 S15）
新增 `tests/test_stage16_1_api_key_security.py`，12 项：伪造 Key、已撤销、已过期、跨 org、未授权品牌、未授权模块、未授权写、篡改 brand_id、篡改 organization_id、访问管理员接口、绕过限流（仍受限）、批量接口读其他品牌。原 S15 期望由"200 放行"改为"仅授权品牌 200、越权 403"。

---

## 5. 任务四：L4 审计日志身份关联

### 5.1 表结构（迁移 `0012` 内同一迁移，加列）
`audit_logs` 新增可空列：`org_id UUID`、`api_key_id UUID`、`auth_type String(20)`、`role_code String(60)`、`request_id String(64)`；保留现有 `user_id`(String)、`brand_id`。
- JWT 请求：`user_id`=用户 UUID、`auth_type=jwt`
- API Key 请求：`user_id=NULL`（不伪造）、`api_key_id`=Key 主键、`auth_type=api_key`
- 匿名：两者皆空、`auth_type=anonymous`

### 5.2 中间件改造
`AuditMiddleware` 改从 `request.state.auth`（AuthContext）读取身份，替换当前读不存在的 `state.user_id` 的逻辑；`request_id` 用中间件生成的 UUID（也用于响应头 `X-Request-ID`，便于串联）。

### 5.3 安全与防篡改
- 审计表只增不改：不提供更新/删除审计的业务端点；现有 `audit_logs` 查询端点已限 super_admin（`audit.view`），复核权限。
- 写入前对敏感字段脱敏：记录 path/query 时剔除 `password/token/refresh_token/api_key/secret` 等参数；绝不记录 Authorization 头与完整 Key。
- 不回写历史 NULL 数据（历史 user_id 为 NULL 保持原样，只保证新请求正确）。

### 5.4 测试
`tests/test_stage16_1_audit_identity.py`：分别用 JWT(管理员/普通)、API Key、匿名发请求，查最新 audit_logs，断言 user_id/api_key_id/auth_type/org_id/brand_id/request_id 关联正确，且不含明文凭证。

---

## 6. 任务五：L5 统一 API Key 认证实现
并入第 1、4 节统一落地，验收点：
- 全代码库仅一处 API Key 校验入口（`api_key_service` + `AuthMiddleware` 分流），删除未注册的 `APIKeyMiddleware`。
- JWT 与 API Key 不互相覆盖：Bearer 走 JWT 分支，X-API-Key 走 Key 分支，同时存在时以 Bearer 为准并记审计。
- 健康检查/公开端点不引入认证回归。
- 双路径回归：同一受保护端点分别用 JWT、API Key、匿名请求，断言 200/200(范围内)/401。

---

## 7. 任务六：L6 BrandOut 归属字段
- 前端品牌页当前未用 org_id/team_id，**无强制前端需求**。
- 后端 `BrandOut` 增加**只读可信字段** `org_id`、`team_id`（值来自 DB 关系，不接受客户端传入覆盖；create/update schema 不开放这两个字段的任意赋值，org_id 仍由服务端按 resolver 推导）。
- 不新增"创建者/当前用户角色"字段，除非矩阵阶段确认前端需要（保持最小）。
- 测试：schema 序列化包含 org_id/team_id；客户端 body 传 org_id 不影响服务端归属。

---

## 8. 数据库迁移计划（仅 Alembic，不直连生产改数）

单一新迁移 `backend/alembic/versions/0012_api_key_scoping_audit_context.py`（down_revision=`0011`）：
1. `create_table api_keys`（含上述列与索引、FK）
2. `audit_logs` 加 5 列（均可空，向后兼容）
3. 幂等 seed 新增权限码（`ON CONFLICT DO NOTHING`）+ 对应角色映射
4. `downgrade()` 完整回滚（删列、删表）
本地开发库执行 `alembic upgrade head` 验证；生产仅提供迁移文件，由部署流程执行，不手工改库。

---

## 9. 风险与兼容性

| 风险 | 等级 | 缓解 |
|---|---|---|
| 严格模式下现有 136 测试大量 401 | 高 | 测试夹具显式构造 JWT/API Key 认证；conftest 提供认证 client；不删测试、不降低标准 |
| 124 端点批量加依赖引入回归 | 高 | 分模块小步提交式改造，每改一个 router 跑相关测试；矩阵先行 |
| API Key 由 env 迁 DB 破坏阶段9部署 | 中 | 保留 env key 可配置回退（默认收敛权限），文档标注迁移路径 |
| 新增权限码影响现有角色 | 中 | 仅增量 seed、最小授权，不改既有 82 条映射的语义 |
| 审计加列对历史数据影响 | 低 | 新列可空、不回填历史 |
| 中间件统一导致公开端点异常 | 中 | 白名单集中 + 健康检查专项回归 |
| 破坏性 API 变更 | 中 | 以"加依赖、收紧匿名"为主，响应结构保持兼容；S15 语义变更属安全修复，单独说明 |

---

## 10. 测试与交付物

### 10.1 自动化测试（新增，不删旧）
- `test_stage16_1_startup_policy.py`（L1）
- `test_stage16_1_endpoint_permissions.py`（L2，6 角色矩阵）
- `test_stage16_1_api_key_security.py`（L3，12 攻击）
- `test_stage16_1_audit_identity.py`（L4）
- `test_stage16_1_auth_unification.py`（L5 双轨回归）
- `test_stage16_1_brandout_scope.py`（L6）
- 保留并重跑：原 136 测试、`test_isolation_15.py`（S15 更新期望）、`audit_endpoints.py`

### 10.2 回归命令（记录真实输出）
`pytest tests/ -q`、隔离攻击脚本、API Key 攻击脚本、端点扫描、`alembic upgrade head`、前端 `npm run build` / `tsc`。

### 10.3 交付文档（7 份）
1. `STAGE16_1_IMPLEMENTATION_PLAN.md`（本文件）
2. `STAGE16_1_API_PERMISSION_MATRIX.md`（全量端点）
3. `STAGE16_1_API_KEY_SECURITY.md`
4. `STAGE16_1_AUDIT_LOG_VERIFICATION.md`
5. `STAGE16_1_SECURITY_TEST_REPORT.md`
6. `STAGE16_1_CHANGELOG.md`
7. `STAGE16_1_ACCEPTANCE_REPORT.md`（含 L1–L6 闭环表、权限统计、安全测试统计、PASS/CONDITIONAL/FAIL/BLOCKED 结论）

---

## 11. 实施顺序（依赖驱动）

1. L1 启动策略（独立、低耦合，先建安全基线）
2. 统一 AuthContext + 中间件收敛（L5 基础）
3. 迁移 0012（api_keys 表 + audit 列 + 新权限码 seed）
4. L3 API Key 服务/端点/范围校验
5. L4 审计身份关联
6. L2 全端点权限矩阵与逐模块依赖覆盖（最大工作量，靠前面上下文）
7. L6 BrandOut 字段
8. 全量回归 + 前端构建 + 7 份文档

> 范围边界：本阶段只做 RBAC 遗留闭环，不实现阶段17 的 Prompt Injection 防护、Agent 工具沙箱、任务重试等。

---

## 12. 执行结果（2026-11-29 实测）

| 任务 | 状态 | 关键结果 |
|---|---|---|
| L1 生产 fail-closed | ✅ 完成 | `validate_production()` 拦截 RBAC_STRICT 缺失/false、env 全量开关、默认 JWT；6 项专项测试通过 |
| 统一 AuthContext | ✅ 完成 | `request.state.auth` 单一来源，中间件/依赖/审计/品牌拦截全部收敛 |
| 迁移 0012 | ✅ 完成 | api_keys 16 列、audit_logs 5 列、45 权限码、133 映射、4 索引全部验证 |
| L3 API Key 作用域 | ✅ 完成 | 13 项攻击专项全过；隔离 S15/S16：授权品牌 200、越权 403 |
| L4 审计身份 | ✅ 完成 | JWT/Key/匿名/脱敏 4 项专项全过 |
| L5 统一实现 | ✅ 完成 | 删除 security.py；修复无效 Key 500 |
| L2 端点权限 | ✅ 完成 | **134/134 = 100%** 显式守卫；6 角色矩阵一致性通过 |
| L6 BrandOut | ✅ 完成 | org_id/team_id 只读字段，创建/GET 均正确返回 |
| 全量回归 | ✅ 完成 | pytest **169/169**、隔离攻击 **16/16**、`tsc` 0 错误、`next build` 成功 |
| 交付文档 | ✅ 完成 | 本文件 + 6 份（矩阵/Key/审计/测试报告/变更日志/验收报告） |

最终结论见 `STAGE16_1_ACCEPTANCE_REPORT.md`：**PASS**。
