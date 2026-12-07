# P1 多租户隔离封口实施报告

**任务编号：** PHASE-P1-TENANT-ISOLATION-001
**审计/修复基线 HEAD：** `8ffaad33dda9198c2670df7db79aba38a7d02b22`
**P1 修复提交：** `9233f6bc1d0422e765c62e6baa50988ccafea4e5`
**前置阶段：** PHASE-P0-SECURITY-CLOSURE-001（P0 修复提交 `8132c03b06fb63a6599e51604ecda0670764a8ff`）
**执行日期：** 2026-12-07

本阶段只关闭三个已确认的 P1 多租户隔离问题，未做 RBAC 重构、未改数据库 Schema、未新增 Migration、未引入 RLS、未修改任何业务引擎算法。所有修改均在最新远程 HEAD 上以最小改动完成。

---

## 0. 基线确认

| 检查项 | 结果 |
|---|---|
| 远程 `origin/master` | `8ffaad33dda9198c2670df7db79aba38a7d02b22` |
| 本地 HEAD（修复前） | 与远程一致 |
| P0 修复提交 `8132c03` | 存在 |
| P0 五份报告 | `docs/audits/PHASE_P0_SECURITY_CLOSURE/` 下 01–05 齐全 |
| 统一身份上下文 | `backend/app/auth/context.py`（`AuthContext.can_access_brand`，L35–L45） |
| 身份解析 | `backend/app/auth/resolver.py`（`ResolvedUser`，org/team/brand 三路径） |
| 资源守卫 | `backend/app/auth/resource_guard.py`（`require_resource_brand` / `require_resource_org`） |
| 全局品牌中间件 | `backend/app/auth/middleware.py`（`_BRAND_PATH_PREFIX = "/api/v1/brands/"`，L43） |
| API Key 服务 | `backend/app/auth/api_key_service.py`（创建 L47、上下文 L107、认证 L140、撤销 L194） |
| pytest 基线 | 265 项通过（P0 报告口径一致） |

关键架构事实（决定了修复位置）：

1. `BrandAccessMiddleware` 只从 **`/api/v1/brands/{uuid}` 路径**、**`brand_id` query 参数**、**JSON body 的 `brand_id`** 三处提取品牌键（`backend/app/auth/middleware.py:166-172, 209-252`）。P1-01 的 `{brand_id}` 是 `/api/v1/content/m12/...` 下的路径参数，P1-02 的 `task_id` 是 query 参数，两者都不在中间件覆盖范围内。
2. `require_resource_brand(model, param_name)` 只读取 `request.path_params`（`backend/app/auth/resource_guard.py:51-91`），因此不能直接用于 query 参数 `task_id`。
3. `create_retest_for_task()` 同时被路由和后台执行器调用（`backend/app/growth/executor.py:73`）。授权必须放在路由层，服务层保持纯业务逻辑，避免破坏后台执行路径。

---

## 1. 统一授权辅助函数

文件：`backend/app/auth/resource_guard.py`（新增 L26–L48）

新增 `assert_brand_access(ctx, brand_id, label)`，语义与 P0-03 商业数据守卫、既有资源守卫保持一致：

- 未认证：`rbac_strict=true` → `401`；宽松模式保留历史匿名兼容；
- `super_admin` → 放行（只认 `AuthContext.is_super_admin`，不认角色字符串）；
- JWT / API Key → 必须命中 `ctx.can_access_brand(brand_id)`，否则 `403`，并带 `X-RBAC-Error: RBAC_BRAND_ACCESS_DENIED`；
- 越权判定发生在资源存在性判断之前，不因资源是否存在而改变拒绝语义。

选择理由：`require_resource_brand` 仅支持 path 参数且资源不存在时直接放行给端点，无法覆盖 P1-02 的 query `task_id`；`assert_brand_access` 可在路由内先按真实资源品牌授权，再决定 404/403，符合项目既有 P0 修复风格。

---

## 2. P1-01 内容优化建议跨品牌读取

漏洞接口：`GET /api/v1/content/m12/optimizations/{brand_id}`
（任务描述中的 `/api/v1/content/optimizations/{brand_id}` 为同一路由的简写；实际前缀由 `backend/app/routers/content_strategy.py:60` 的 `router = APIRouter(prefix="/api/v1/content/m12", ...)` 决定。）

### 修复前缺陷

`backend/app/routers/content_strategy.py`（原 L313–L316）只挂 `require_permission("content.view")`，直接把路径 `brand_id` 交给 `generate_optimizations(str(brand_id))`。权限码只回答“能否查看优化建议”，不回答“该品牌是否属于当前租户”。该路径不在 `/api/v1/brands/` 下，全局中间件不会拦截。

### 实际修改

文件：`backend/app/routers/content_strategy.py`

- L314–L323：

```python
@router.get("/optimizations/{brand_id}", response_model=OptimizationOut,
            dependencies=[Depends(require_permission("content.view"))])
def get_optimizations(brand_id: uuid.UUID, db: Session = Depends(get_db),
                      ctx: AuthContext = Depends(get_auth_context)):
    # P1-01：path 品牌键不在 BrandAccessMiddleware 提取范围内，必须先做资源级品牌授权，
    # 不能仅凭 content.view 权限码放行。先授权，后判存在性，最后才调用优化引擎。
    assert_brand_access(ctx, brand_id, "GET /content/m12/optimizations/{brand_id}")
    if db.get(Brand, brand_id) is None:
        raise NotFoundError("品牌", str(brand_id))
    return generate_optimizations(str(brand_id))
```

- 新增导入：L13–L15（`AuthContext`、`get_auth_context`、`assert_brand_access`）。

### 安全语义

- 普通用户 / 受限 API Key 访问其他租户品牌 → `403`；
- 真正 `super_admin` 保持跨品牌能力；访问不存在的品牌 → `404`；
- 普通用户访问不存在的品牌 → 先授权失败 `403`，不泄露品牌存在性；
- `generate_optimizations()` 本体未做任何修改。

---

## 3. P1-02 Growth 复测跨品牌写入

漏洞接口：`POST /api/v1/growth/retests/create?task_id=...`

### 完整调用链还原（修复前）

1. 路由 `api_create_retest(task_id)`（`backend/app/routers/growth_m13.py` 原 L113–L116）只有 `require_permission("growth.run")`，直接把 `task_id` 传给服务。
2. `create_retest_for_task(task_id)`（`backend/app/growth/retest.py:45-91`）：
   - `db.get(GrowthTask, task_uuid)` 取任务；不存在抛 `FileNotFoundError`（未被业务异常处理器覆盖，实际落 500）；
   - `retest_type` 来自 `TASK_ACTION_TO_RETEST_TYPE[task.suggested_action]`；
   - `brand_uuid = task.brand_id` —— 品牌归属以数据库 task 记录为唯一来源；
   - `_fetch_before()` 读取该品牌最近的 `WebsiteAudit` / `AITestRun` 作为 before 快照；
   - 写入 `GrowthRetest`；
   - 反向关联 `task.retest_task_id = retest.id`；
   - `db.commit()`。
3. 同一函数还被任务执行器在任务完成后调用（`backend/app/growth/executor.py:71-79`），属于可信后台路径。

结论：越权 user 只要拿到其他租户的 `task_id`，即可读取该品牌 before 数据、创建 `GrowthRetest` 记录，并写原始 `GrowthTask`，属于跨租户业务写入。

### 实际修改

文件：`backend/app/routers/growth_m13.py`

- L120–L133：

```python
@router.post("/retests/create",
             dependencies=[Depends(require_permission("growth.run"))])
def api_create_retest(task_id: uuid.UUID, db: Session = Depends(get_db),
                      ctx: AuthContext = Depends(get_auth_context)):
    """P1-02：按 task 真实归属品牌做资源级授权，再创建复测。

    授权依据只取数据库中的 GrowthTask.brand_id，绝不采信客户端提交的品牌。
    顺序：task 存在性（404）→ 品牌授权（403）→ 业务写入。
    """
    task = db.get(GrowthTask, task_id)
    if task is None:
        raise NotFoundError("增长任务", str(task_id))
    assert_brand_access(ctx, task.brand_id, "POST /growth/retests/create")
    return create_retest_for_task(str(task_id))
```

- 模型导入补充 `GrowthTask`（L22–L29）。

### 安全语义

- 授权依据只有数据库 `GrowthTask.brand_id`，客户端无法通过任何 body/query 品牌字段绕过；
- 任务不存在 → `404`（符合任务书“不存在 task 遵循现有 404 语义”，修复前实际为 500）；
- 任务存在但无权 → `403`，**在** `create_retest_for_task()` 之前返回：
  - 不创建 `GrowthRetest`；
  - 不修改原始 `GrowthTask`；
  - 不读取 before 快照；
  - 不触发任何后台任务或外部服务（该服务本身无队列/外部调用，验证以数据库副作用为准）；
- 后台执行器直接调用服务层，不受路由鉴权影响，正常复测流程保持。

---

## 4. P1-03 API Key 创建权限边界

漏洞接口：`POST /api/v1/api-keys`
重点文件：`backend/app/routers/api_keys.py`、`backend/app/auth/api_key_service.py`、`backend/app/auth/context.py`、`backend/app/auth/resolver.py`

### 修复前缺陷

- `create_key()`（原 L85–L131）只在 `brand_scope_mode == "organization_all"` 时做组织判断，且判断依赖 `ctx.org_id` 与 `ctx.role_code` 字符串；
- restricted 模式完全没有请求者授权校验；
- 服务层 `create_api_key()`（`backend/app/auth/api_key_service.py:47-104`）只校验 `scoped_brand_ids` 属于**请求体传入的 org**，不校验该 org/品牌是否属于请求者；
- `api_key.manage` 同时授予 `org_admin` 与 `brand_manager`（`backend/alembic/versions/0012_api_key_scoping_audit_context.py:43-67`），因此：
  - 仅管理品牌 A 的 brand_manager 可为同组织品牌 B 创建 Key；
  - 知道其他组织/品牌 UUID 即可为其他租户创建 Key。

### 实际修改

文件：`backend/app/routers/api_keys.py`

新增三个辅助函数（L86–L147）：

- `_org_admin_membership(db, user_id, org_id)`：只认 `user_org_members` 真实关系，且角色必须在租户白名单内、优先级 ≥ `org_admin`；多组织逐组织判定，不依赖单一 `ctx.org_id`。
- `_accessible_brands_in_org(db, brand_ids, org_id)`：请求者授权品牌集合 ∩ 目标组织品牌。
- `_authorize_key_creation(ctx, body, db)`：
  - 未认证 → `401`（Key 创建是授权委派写操作，fail-closed）；
  - `super_admin` → 放行（只认 `ctx.is_super_admin`）；
  - API Key 请求者：目标 org 必须等于自身 `org_id`，品牌必须在其 Key 作用域内，且禁止创建 `organization_all` 全量 Key；
  - JWT 请求者：`org_admin` 真实成员关系 **或** 目标组织内存在可管理品牌，才视为可代表该组织；`organization_all` 仅限 org_admin；restricted 的每个品牌都必须通过 `ctx.can_access_brand()`。

`create_key()`（L150–L158）改为在创建前调用统一校验：

```python
with SessionLocal() as db:
    # P1-03：先确认请求者授权范围（组织归属 + 品牌子集），再创建 Key
    _authorize_key_creation(ctx, body, db)
    ...
```

删除旧的 organization_all 局部判断（依赖 `ctx.org_id` / `ctx.role_code` 字符串）。

新增导入：L18–L22（`TENANT_ROLE_CODES`、`role_rank`、`UserOrgMember`）。

### 路由层 / 服务层边界

- 路由层：确认请求者能否代表目标组织授权（组织归属 + 品牌子集 + 是否允许全量模式）。
- 服务层：继续只保证 Key 自身配置合法（`role_code != super_admin`、品牌属于 org、restricted 空列表 = 拒绝所有品牌、organization_all 不带品牌列表）。未让服务层依赖客户端 `org_id` 证明授权资格。
- `AuthContext.can_access_brand()`（`backend/app/auth/context.py:35-45`）仍是唯一品牌判定入口；未新增平行判定规则。

### 安全语义

- 非 super_admin 无法为其他组织创建 Key；
- brand_manager 无法取得组织级全量授权，也无法授权自己未获得的品牌；
- `organization_all` 保持显式授权，且改为真实组织成员关系判定；
- restricted 空 `scoped_brand_ids` 仍保持“拒绝所有品牌”的最小权限语义；
- API Key 仍不能绑定 `super_admin`（原 400 校验保留）。

---

## 5. 修改文件清单

| 文件 | 修改类型 |
|---|---|
| `backend/app/auth/resource_guard.py` | 新增统一品牌授权辅助函数 `assert_brand_access` |
| `backend/app/routers/content_strategy.py` | P1-01 优化建议资源级品牌授权 |
| `backend/app/routers/growth_m13.py` | P1-02 复测创建按 task 真实品牌授权 + 404 语义 |
| `backend/app/routers/api_keys.py` | P1-03 请求者组织/品牌授权范围校验 |
| `backend/tests/test_p1_tenant_isolation.py` | 新增 22 项 P1 攻击/回归测试 |
| `docs/audits/PHASE_P1_TENANT_ISOLATION/` | 本阶段五份报告 |

## 6. 明确未做

- 未修改数据库 Schema、未新增/修改 Migration。
- 未引入 RLS。
- 未重构 AuthContext / Resolver / BrandAccessMiddleware。
- 未修改优化引擎、复测引擎、API Key 哈希与认证算法。
- 未修复本阶段范围外的既有业务缺陷（见 04 报告“遗留风险”）。
