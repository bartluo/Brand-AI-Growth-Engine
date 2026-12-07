# 01 · P1-10 当前风险重新验证

**任务编号：** `PHASE-P1-10-PRE-AUDIT-AND-RISK-REVALIDATION-001`
**授权基线：** `3f352166cfd04bcebdc434cfc1c84dfd3cdc3709`
**复核口径：** 仅只读复核；未修改任何业务源码、测试、模型、迁移、AuthContext、中间件、RBAC、API Key、Worker、Agent 工具或前端。
**复核时间：** 2026-12-07（Asia/Shanghai）

---

## 0. 基线与方法

- `git fetch origin` 后 HEAD = `origin/master` = 授权基线，工作区干净。
- 每项风险均从当前 HEAD 源码重新追踪，不沿用历史审计结论。
- 对源码无法直接证明的路径，使用本地回环 PostgreSQL + `TestClient` 运行期探针验证；探针脚本位于系统临时目录，未进入仓库，执行后已物理清理全部探针数据（复核：`probe_orgs=0, probe_users=0`）。

### 状态总览

| 编号 | 风险 | 当前状态 |
|---|---|---|
| U4 | 组织列表空上下文全量返回 | **CONFIRMED**（生产可达路径）+ 匿名分支 `UNREACHABLE_IN_PRODUCTION` |
| U5 | 宽松模式匿名访问品牌 query 接口 | **UNREACHABLE_IN_PRODUCTION** |
| U6 | Agent 工具层按 ID 查库缺少品牌校验 | **DEFENSE_IN_DEPTH** |
| U7 | competitors `_check_brand` 跳过 API Key | **DEFENSE_IN_DEPTH** |
| U8 | `POST /content/m12/fact-verify` 桩接口 | **FUNCTIONAL_GAP** |
| U9 | `create_retest_for_task` 内部无品牌校验 | **NOT_REPRODUCIBLE**（外部路径已由 P1-02 修复） |
| U10 | API Key 创建 Brand 无 org 归属 | **CONFIRMED**（数据归属缺陷，非跨租户读取） |
| U11 | API Key 触发异步任务被 Worker 拒绝 | **CONFIRMED**（可用性缺陷，fail-closed，非越权） |

> 计数口径：真实安全漏洞 2（U4、U10）；防御纵深缺口 2（U6、U7）；生产不可达 1（U5）；功能缺口 1（U8）；历史风险不可复现 1（U9）；运行期验证确认的可用性缺陷 1（U11）。运行期待验证 0。

---

## U4 · 组织列表空上下文全量返回

1. **历史风险描述：** `GET /api/v1/rbac/organizations` 在 `ctx.is_super_admin == False` 且 `ctx.org_id is None` 时未附加组织过滤条件。
2. **当前源码位置：**
   - `backend/app/routers/rbac.py` L116-L124：`list_orgs`，过滤条件为 `if not ctx.is_super_admin and ctx.org_id is not None`。
   - `backend/app/auth/resolver.py`：JWT 的 `org_id` 仅来自 `UserOrgMember`；无组织成员关系时为 `None`。
   - `backend/app/routers/rbac.py` L61-L71、L305-L340：品牌成员授权 `_validate_tenant_role` 只拒绝 `super_admin`，**允许在品牌级授予 `org_admin`**。
   - `backend/app/auth/dependencies.py` L126-L149：`require_permission("org.view")`；strict 匿名 401，已认证按权限判断。
3. **真实调用链：** `brand_manager`（持 `brand.manage_members`）→ `POST /api/v1/rbac/brands/{brand_A}/members` 把 `org_admin` 授予一个无组织成员关系的用户 → 该用户登录 → `GET /api/v1/rbac/organizations` → `require_permission("org.view")` 通过（`org_admin` 角色含 `org.view`）→ `ctx.org_id is None` → 无过滤 → 返回全部组织。
4. **攻击者身份与前置条件：** 任意组织的 `brand_manager`（或更高）；目标用户需无 `UserOrgMember`（如 super_admin 创建的用户、已移除组织成员但保留品牌权限的用户）。
5. **可控参数：** 无（GET，无查询参数）。
6. **品牌归属校验位置：** 该接口无品牌参数；仅有组织过滤，且空上下文时不生效。
7. **数据库 / 外部副作用：** 只读；泄露组织 `id/name/slug/status/created_at` 等元数据，可用于跨组织枚举。
8. **当前风险状态：** **CONFIRMED**。另有匿名宽松模式分支（`RBAC_STRICT=false`）可全量返回，但该分支生产不可达。
9. **复现证据：** 运行期探针（本地回环库）：无组织成员的 JWT 用户 + 品牌级 `org_admin` 授权，`GET /api/v1/rbac/organizations` → **HTTP 200，返回 4185 个组织**。证明空上下文分支真实返回全量，而非仅代码存在 if 分支。
10. **当前已有测试：** `backend/tests/test_stage16_1_1_bidirectional_auth.py` L68/L120/L135/L153/L171 覆盖普通组织成员的组织列表隔离；未覆盖“无组织成员 + 品牌级 org_admin”组合。
11. **缺失测试：** 需新增：品牌级 `org_admin` 授予后，无组织用户访问组织列表应为空/403；`brand_manager` 不得在品牌级授予 `org_admin`（若确认为设计禁止）；super_admin 全量列表正向对照。
12. **最小修复方案：**
    - `list_orgs`：`if not ctx.is_super_admin and ctx.org_id is None: return []`（或 403），保留 super_admin 全量。
    - 治理层：在 `grant_brand_access` 增加“品牌级不得授予 org_admin”或按角色层级限制（需产品确认）。
    - 修改文件：`backend/app/routers/rbac.py`；兼容性风险：正常组织成员与 super_admin 不受影响；品牌级 org_admin 若为既有依赖需评估。
    - 独立阶段：**P1-10A**。

---

## U5 · 宽松模式匿名访问品牌 query 接口

1. **历史风险描述：** 仅在 `RBAC_STRICT=false` 时匿名可通过 `brand_id` query 读取品牌数据。
2. **当前源码位置：**
   - `backend/app/auth/middleware.py` L166-L207：仅当提取到 `brand_id` 时校验；L181 strict 匿名 401；L194 已认证跨品牌 403；L188-L189 非 strict 匿名直接放行。
   - `backend/app/auth/dependencies.py` L134-L147：非 strict 匿名放行。
   - `backend/app/core/config.py` L102-L129：生产强制 `rbac_strict is True`、`require_api_key=True`；`backend/app/main.py` L43 启动即校验。
   - 示例缺少路由级品牌断言的只读接口：`facts.py` L21-L31、`knowledge.py` L121-L130、`growth.py` L102-L115、`ai_tests.py` L101、`content.py` L127。
3. **真实调用链：** 匿名 → `GET /api/v1/facts?brand_id=<B>` → 中间件提取 query `brand_id` → 非 strict 匿名放行 → `require_permission("fact.view")` 非 strict 放行 → 路由无 `_check_brand` → 返回品牌 B 事实。
4. **攻击者身份与前置条件：** 未认证请求者；**必须运行在 `RBAC_STRICT=false`**。
5. **可控参数：** `brand_id` query（任意品牌 UUID）。
6. **品牌归属校验位置：** 仅中间件；部分路由（facts/knowledge 列表）无路由级 `assert_brand_access`。
7. **数据库 / 外部副作用：** 只读跨品牌数据读取（仅在宽松模式）。
8. **当前风险状态：** **UNREACHABLE_IN_PRODUCTION**。生产配置校验与启动策略测试保证 strict 强制。
9. **复现证据：** 运行期探针：`rbac_strict=false` 匿名 `GET /facts?brand_id=...` → **200**；进程内切到 `rbac_strict=true` 后同一请求 → **401**。
10. **当前已有测试：** `backend/tests/test_stage16_1_startup_policy.py` L37 生产禁止 strict=false；`test_stage16_1_api_key_security.py` L217、`test_p1_04_content_strategy_isolation.py` L278、`test_p1_tenant_isolation.py` L302 在 strict=true 下验证隔离。
11. **缺失测试：** 匿名 + `brand_id` query 在 strict 下的 401 矩阵（facts/knowledge/growth/content 列表各一条）；非 strict 行为仅作开发兼容说明，不应作为生产门禁。
12. **最小修复方案：** 生产无需修复；建议为上述列表路由补充 `assert_brand_access`（防御纵深）并新增 strict 匿名回归测试。修改文件：可选多个路由 + 测试；兼容性风险：低。独立阶段：**P1-10A**（仅测试/纵深，不改变生产语义）。

---

## U6 · Agent 工具层按 ID 查库缺少品牌校验

1. **历史风险描述：** Agent 工具按 `asset_id/task_id/diagnosis_id` 等 ID 查库，未验证资源 `brand_id`。
2. **当前源码位置：**
   - `backend/app/growth/tools.py` L190-L201 `t_content_validate`：按 `asset_id` 读取资产，未与 `payload["brand_id"]` 比较。
   - `backend/app/growth/tools.py` L238-L242 `t_task_execute`：按 `task_id` 执行任务，未校验任务品牌与调用方品牌。
   - `backend/app/growth/tools.py` L259-L280 `t_growth_strategies`：传入 `diagnosis_id` 时只检查存在，不检查 `GrowthDiagnosis.brand_id`。
   - `backend/app/growth/orchestrator.py` L20-L25、L48-L84：工具调用 payload 的 `brand_id` 全部来自 `AgentRun.brand_id`。
   - `backend/app/growth/executor.py` L59-L69：工具 payload 的 `brand_id` 来自真实 `GrowthTask.brand_id`。
   - `backend/app/routers/growth.py` L35-L38：仅提供工具清单 `GET /growth/tools`，不存在直接调用工具的 API。
3. **真实调用链：** 外部 → `POST /growth/runs`（body `brand_id` 由中间件校验）→ Worker `run_agent(run_id)` → `run.brand_id` → `call_tool`；审批执行流 → `execute_task(task_id)` → `task.brand_id` → `call_tool`。
4. **攻击者身份与前置条件：** 需先能创建/触发属于某品牌的 AgentRun 或 GrowthTask；当前无外部任意工具调用入口。
5. **可控参数：** `mode`、`goal`、`target_url` 等；工具名与 payload 结构由服务端固定计划生成。
6. **品牌归属校验位置：** 入队前中间件 + `enqueue_agent_run`；Worker `_verify_entity_and_authorize` 校验 `AgentRun.brand_id == 入队 brand_id`；工具内部无资源级断言。
7. **数据库 / 外部副作用：** 若未来出现用户可控工具 payload，`content_validate` 可跨品牌读取正文；`growth_strategies` 可跨品牌读取诊断并写入策略。当前无此外部路径。
8. **当前风险状态：** **DEFENSE_IN_DEPTH**。
9. **复现证据：** 源码调用链表明工具输入品牌来自数据库实体；未发现外部可控 `diagnosis_id/asset_id/task_id` 进入工具的路径，因此无法构造外部攻击复现。
10. **当前已有测试：** P1-09 覆盖 HTTP 层 `diagnosis_id` 跨品牌；无工具层专项测试。
11. **缺失测试：** 构造内部调用（直接 `call_tool`）验证跨品牌 `asset_id/diagnosis_id/task_id` 被拒绝；验证同品牌正向。
12. **最小修复方案：** 在 `t_content_validate`、`t_task_execute`、`t_growth_strategies` 内比较 `资源.brand_id == payload["brand_id"]`，不一致返回 `_fail`/抛错；不改变现有工具签名。修改文件：`backend/app/growth/tools.py`；兼容性风险：低（正常内部调用品牌一致）。独立阶段：**P1-10B**。

---

## U7 · competitors `_check_brand` 跳过 API Key

1. **历史风险描述：** `_check_brand` 在 `ctx.user_id is None`（API Key）时跳过品牌校验。
2. **当前源码位置：** `backend/app/routers/competitors.py` L22-L27；调用点 L40、L53、L105；`backend/app/auth/middleware.py` L166-L207。
3. **真实调用链：** API Key → `GET /competitors?brand_id=B` / `POST /competitors` / `GET /competitors/compare?brand_id=B` → 中间件提取 query/body `brand_id` → `ctx.can_access_brand` → 不在作用域则 403；路由内 `_check_brand` 因 `user_id=None` 跳过。
4. **攻击者身份与前置条件：** 持有某组织 API Key，尝试访问其他品牌。
5. **可控参数：** `brand_id` query / body。
6. **品牌归属校验位置：** 中间件（有效）；路由 `_check_brand`（对 API Key 无效）。
7. **数据库 / 外部副作用：** 当前无；跨品牌请求在中间件被拒绝。
8. **当前风险状态：** **DEFENSE_IN_DEPTH**。
9. **复现证据：** 运行期探针：作用域仅品牌 A 的 API Key 请求 `GET /competitors?brand_id=B` → **403**（日志 `brand_access_denied type=api_key`）。中间件已提供有效保护。
10. **当前已有测试：** `test_stage16_1_api_key_security.py` 覆盖 API Key 品牌作用域；无 competitors 专项。
11. **缺失测试：** API Key 跨品牌 competitors GET/POST/compare → 403；同品牌 → 200/201。
12. **最小修复方案：** 将 `_check_brand` 改为对所有已认证身份（含 API Key）执行 `ctx.can_access_brand`，匿名仅在非 strict 放行；不重复实现中间件逻辑。修改文件：`backend/app/routers/competitors.py`；兼容性风险：低。独立阶段：**P1-10C**。

---

## U8 · `POST /content/m12/fact-verify` 桩接口

1. **历史风险描述：** 该接口为桩实现。
2. **当前源码位置：** `backend/app/routers/content_strategy.py` L162-L182（无 `asset_id` 的 `/fact-verify`）；L185-L208 为真实实现 `/fact-verify/{asset_id}`（含 `require_resource_brand`）。
3. **真实调用链：** 客户端 → `/content/m12/fact-verify` → 返回固定空统计 `overall_passed=True`。无数据库读写、无外部服务调用。
4. **攻击者身份与前置条件：** 持 `content.edit` 权限的合法用户。
5. **可控参数：** 无实际使用的输入（`asset_id` 未从请求读取）。
6. **品牌归属校验位置：** 无（接口不访问任何资源）。
7. **数据库 / 外部副作用：** 无。
8. **当前风险状态：** **FUNCTIONAL_GAP**，不是租户隔离漏洞。
9. **复现证据：** 源码直接返回固定 `FactGranularOut`；P1-04 测试仅覆盖 `/fact-verify/{asset_id}` 的真实资源接口。
10. **当前已有测试：** `test_p1_04_content_strategy_isolation.py` L58 覆盖带 `asset_id` 的跨品牌隔离；无桩接口语义测试。
11. **缺失测试：** 桩接口返回契约测试；若下线/501，需要前端与 Agent 兼容测试。
12. **最小修复方案：** 产品决策三选一：返回 501、下线路由、或补全实现（输入 `asset_id`/正文、复用 `verify_statements`、接入 `ContentAsset` 与资源级授权）。**本轮不实现**。修改文件：`backend/app/routers/content_strategy.py`（决策后）；兼容性风险：中（前端/Agent 依赖）。独立阶段：**P1-10G**。

---

## U9 · `create_retest_for_task` 内部无品牌校验

1. **历史风险描述：** 内部函数无品牌校验。
2. **当前源码位置：** `backend/app/growth/retest.py` L45-L63（按 `task_id` 读取真实 `GrowthTask`，使用 `task.brand_id`）；API 调用点 `backend/app/routers/growth_m13.py` L129-L142（L141 `assert_brand_access(ctx, task.brand_id, ...)`）；内部调用点 `backend/app/growth/executor.py` L77。
3. **真实调用链（外部）：** `POST /growth/retests/create?task_id=` → 读取 Task → 404 或 `assert_brand_access` → `create_retest_for_task`；**内部：** Worker/executor 执行完成后对同一 Task 自动创建复测。
4. **攻击者身份与前置条件：** 若无路由授权，任意可访问 growth 的用户；但当前路由已做资源级授权。
5. **可控参数：** `task_id`（外部）。
6. **品牌归属校验位置：** 路由层 L141（有效）；函数内部无。
7. **数据库 / 外部副作用：** 创建 `GrowthRetest`，品牌取自真实 Task，不会跨品牌写入。
8. **当前风险状态：** **NOT_REPRODUCIBLE**。P1-02 已修复的路由授权不能被重复登记为漏洞。
9. **复现证据：** 源码显示跨品牌外部请求在 `assert_brand_access` 处 403；`test_p1_tenant_isolation.py` L44/L5 已有 P1-02 回归。内部调用使用数据库真实 Task，无用户可控品牌。
10. **当前已有测试：** `backend/tests/test_p1_tenant_isolation.py`（P1-02 跨品牌复测创建）。
11. **缺失测试：** 内部函数被传入其他品牌 Task 时的防御性断言测试（若增加 ctx 参数）。
12. **最小修复方案（可选）：** 为 `create_retest_for_task` 增加可选 `ctx`/`expected_brand_id` 参数并 `assert_brand_access`；内部调用传可信上下文。修改文件：`retest.py`、`growth_m13.py`、`executor.py`；兼容性风险：中低。独立阶段：**P1-10D**（低优先级纵深）。

---

## U10 · API Key 创建 Brand 无 org 归属

1. **历史风险描述：** API Key 创建 Brand 时无组织归属。
2. **当前源码位置：** `backend/app/routers/brands.py` L44-L72（L57-L61：仅 `ctx.user_id is not None` 时写 `org_id`）；`backend/app/auth/api_key_service.py` L107-L134（API Key 上下文 `user_id=None`）；`backend/app/routers/api_keys.py` L109-L147（品牌管理者可创建 `org_admin` 角色 Key）。
3. **真实调用链：** API Key（`role_code=org_admin`，含 `brand.create`）→ `POST /api/v1/brands` → 中间件无 `brand_id` 放行 → `require_permission("brand.create")` 通过 → `create_brand` 因 `ctx.user_id is None` 不写 `org_id` → 创建 `org_id=NULL` 的品牌。
4. **攻击者身份与前置条件：** 持有 `brand.create` 权限的 API Key。品牌级 `brand_manager` 可在自己品牌范围创建 `org_admin` Key（`api_keys.py` L133-L147 未限制 `role_code`），从而获得 `brand.create`。
5. **可控参数：** `name`、`slug`（无 `org_id` 字段）。
6. **品牌归属校验位置：** 无；`org_id` 依赖 `ctx.user_id` 反查。
7. **数据库 / 外部副作用：** 写入 `Brand(org_id=NULL)`，无创建者品牌权限；品牌成为无组织归属记录，仅 super_admin 可见/可治理。
8. **当前风险状态：** **CONFIRMED**（数据归属/治理缺陷；不构成跨租户读取）。
9. **复现证据：** 运行期探针：`org_admin` API Key 调用 `POST /api/v1/brands` → **201**，响应 `org_id = None`。
10. **当前已有测试：** P1-03 覆盖 API Key 组织/品牌授权范围；无“API Key 创建品牌”测试。
11. **缺失测试：** API Key 创建品牌应 403 或自动继承 Key 的 `org_id`；JWT org_admin 创建品牌 org_id 正确；brand_manager 不得铸造 org_admin Key。
12. **最小修复方案：** 二选一：禁止非 JWT 创建品牌（推荐，`ctx.user_id is None` → 403），或在 `create_brand` 使用 `ctx.org_id` 写入归属并校验 `brand.create`；同时限制 `create_api_key` 的 `role_code` 不得高于请求者角色。修改文件：`brands.py`（+ `api_keys.py` 如采纳第二项）；兼容性风险：中（需确认是否有 API Key 建品牌依赖）。是否需数据清理：需先审计历史 `brands.org_id IS NULL` 记录，再决定数据修复；**本阶段不做迁移**。独立阶段：**P1-10E**。

---

## U11 · API Key 触发异步任务被 Worker 拒绝

1. **历史风险描述：** API Key 触发异步任务入队成功但 Worker 拒绝。
2. **当前源码位置：** `backend/app/worker/queue.py` L35-L53 `_build_job_params`（`user_id` 为 `None`）；L56-L68 `_verify_brand_access`（API Key 可通过）；L269-L300 `_verify_entity_and_authorize`（`source="user"` 且无 `user_id` → `PermissionError`）；L71-L100 等 enqueue 默认 `source="user"`；`backend/app/auth/api_key_service.py` L127-L134（`user_id=None`）。
3. **真实调用链：** API Key → 异步接口（知识文档上传 / 增长 Agent / 内容生成 / 官网审计 / AI 测试）→ `enqueue_*` 成功 → Redis → Worker → `_validate_job_params` → `_verify_entity_and_authorize` → `source=user` 但 `user_id=None` → 拒绝。
4. **攻击者身份与前置条件：** 合法 API Key（具备对应业务权限）；无越权收益。
5. **可控参数：** 同正常业务请求。
6. **品牌归属校验位置：** 入队 `_verify_brand_access`（通过）；Worker 实体归属校验（通过）；用户授权校验（因无 `user_id` 失败）。
7. **数据库 / 外部副作用：** 入队记录/任务不执行；业务表现为异步任务永久失败或被标记 rejected。无越权副作用。
8. **当前风险状态：** **CONFIRMED**（可用性缺陷，fail-closed；非安全越权）。**禁止**通过关闭 Worker fail-closed 来“修复”。
9. **复现证据：** 运行期探针：API Key 上传知识文档 → **202** 且入队调用 1 次；`_build_job_params` 得到 `source=user, user_id=None`；`_verify_entity_and_authorize` → `PermissionError: 用户触发任务缺少 user_id`。
10. **当前已有测试：** `test_stage16_1_1_bidirectional_auth.py` L180-L191 的合法知识文档上传使用 JWT，不是 API Key；无 API Key 异步端到端测试。
11. **缺失测试：** API Key 触发知识处理 / Agent 运行 / 内容生成 / 官网审计 / AI 测试的入队 + Worker 执行端到端；撤销/越权品牌的反向用例。
12. **最小修复方案：** 在 Worker 增加受信 `api_key` 主体类型：`_build_job_params` 记录 `api_key_id` 与品牌作用域；Worker 对 `source="api_key"` 重新加载 Key 记录并校验 `status/scoped_brand_ids/brand_scope_mode/expiry`，同时保留实体品牌一致性校验；缺失字段仍 fail-closed。修改文件：`backend/app/worker/queue.py`（可能含 `auth/api_key_service.py` 只读复用）；兼容性风险：中；必须新增端到端测试。独立阶段：**P1-10F**。

---

## 本阶段边界

- 本报告只做复核与方案设计，未实施 U4-U11 修复。
- 未启动 RLS，未修改任何业务代码、测试、迁移或配置。
- 修复需等待项目负责人独立审查后另行授权。
