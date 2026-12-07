# 02 · P1-10 认证与授权链路

**授权基线：** `3f352166cfd04bcebdc434cfc1c84dfd3cdc3709`

---

## 1. 认证入口（AuthMiddleware）

`backend/app/auth/middleware.py` L96-L150：

| 分支 | 触发条件 | 结果 AuthContext |
|---|---|---|
| JWT | `Authorization: Bearer <token>` | `auth_type="jwt"`，`user_id` 有值，`org_id = next(iter(org_roles), None)`，`brand_ids/permission_codes` 来自实时 Resolver |
| 数据库 API Key | `X-API-Key` 或 `?api_key=` | `auth_type="api_key"`，**`user_id=None`**，`api_key_id` 有值，`org_id` 来自 Key 记录，`brand_ids` 来自作用域模式 |
| 静态环境 Key | env Key 命中 | `auth_type="api_key"`，`user_id=None`，`brand_ids` 为全部品牌，`permission_codes` 为空 |
| 无效 Key | Key 解析失败/撤销/过期 | 回退匿名上下文 + `rbac_auth_error` |
| 匿名 | 无凭证 | `auth_type="anonymous"`，`org_id=None` |

关键点：

- JWT 的 `org_id` 仅在存在 `UserOrgMember` 时才有值（`middleware.py` L81）；无组织成员关系即 `org_id=None`，这是 U4 的直接成因。
- API Key 的 `user_id` 恒为 `None`（`backend/app/auth/api_key_service.py` L127-L134），这是 U10/U11 的直接成因。

## 2. 品牌访问拦截（BrandAccessMiddleware）

`backend/app/auth/middleware.py` L153-L207：

1. `_is_public` 公共路径跳过。
2. 严格 CORS 预检（OPTIONS + Origin + Access-Control-Request-Method）透传。
3. 三层 `brand_id` 提取（L166-L171）：
   - path：仅 `/api/v1/brands/{uuid}` 前缀（L40-L43）；
   - query：`brand_id`（L228-L236）；
   - JSON body：`POST/PUT/PATCH`，仅 `application/json` 可解析（L238 起）。
4. 未提取到 `brand_id` → 交给端点级依赖（L173-L175）。
5. strict + 未认证 → **401**（L181-L185）。
6. 非 strict + 未认证 → 放行（L187-L189，仅开发兼容）。
7. super_admin → 放行（L191-L192）。
8. 已认证但 `can_access_brand` 失败 → **403**（L194-L202）。
9. 通过后将 `brand_id` 回写 body 缓存（L204-L206）。

> 注意：multipart/form-data 的 `brand_id` 不会被中间件解析，知识文档上传依赖路由内 `_check_brand`（`knowledge.py` L25-L33、L56）。

## 3. 端点级授权

### 3.1 `require_permission`

`backend/app/auth/dependencies.py` L126-L149：

- 匿名 + strict → 401；
- 匿名 + 非 strict → 放行；
- super_admin → 放行；
- 已认证 → 检查 `ctx.has_any_permission(required)`，失败 403。

### 3.2 资源级授权

`backend/app/auth/resource_guard.py`：

- `assert_brand_access`（L26）：`ctx.can_access_brand(resource.brand_id)`，失败 403；
- `require_resource_brand(Model, param)`（L51）：从路径参数加载资源，再做品牌断言；资源不存在 404。

### 3.3 执行顺序

```text
AuthMiddleware（识别 JWT/API Key → AuthContext）
  → BrandAccessMiddleware（path/query/JSON body brand_id → 401/403）
    → 路由依赖 require_permission(...)（401/403）
      → 路由依赖 require_resource_brand(...) / 路由内 assert_brand_access(...)
        → 路由业务逻辑（部分列表接口仅依赖中间件）
```

## 4. strict / 非 strict 行为矩阵

| 场景 | `RBAC_STRICT=true`（生产） | `RBAC_STRICT=false`（开发/旧测试） |
|---|---|---|
| 匿名 + `brand_id` query/path/JSON body | 401 | 放行到端点；权限依赖放行；无路由级断言的列表接口可读任意品牌 |
| 匿名 + 无 `brand_id` | 由 `require_permission` 返回 401 | 放行到端点 |
| JWT 跨品牌 + `brand_id` | 403（中间件） | 403（中间件，已认证身份仍校验） |
| JWT 跨品牌 + 资源 ID（asset/task/…） | 依赖 `require_resource_brand`/路由断言 | 同左 |
| API Key 跨品牌 | 403（中间件，`type=api_key` 日志） | 403（中间件） |
| API Key 无 `brand_id` 的接口 | 仅 `require_permission` 校验权限码 | 同左 |

## 5. 生产配置强制

- `backend/app/core/config.py` L99-L129：`is_production` 为真时，要求 `rbac_strict is True`、`require_api_key=True`，否则启动失败。
- `backend/app/main.py` L43：启动时调用 `settings.validate_production()`。
- 回归测试：`backend/tests/test_stage16_1_startup_policy.py` L37 `test_production_rbac_strict_false_rejected`。

因此 U5 的匿名跨品牌读取路径在生产不可达；但仍建议保留 strict 回归测试，避免配置回退。

## 6. 授权模型中的两个结构性缺口

1. **组织角色可由品牌级授权获得：** `rbac.py` L61-L71 仅拒绝 `super_admin`，`grant_brand_access`（L305-L340）允许 `org_admin`；Resolver 会把品牌级 `org_admin` 计入全局 `permission_codes`，但不产生 `org_id` → U4。
2. **API Key 无用户主体：** `api_key_service.py` L127-L134 固定 `user_id=None`；`create_brand` 依赖 `user_id` 写组织归属（`brands.py` L57-L61），Worker 依赖 `user_id` 做执行期授权（`worker/queue.py` L283-L295）→ U10 / U11。

以上两项是后续修复阶段（P1-10A / P1-10E / P1-10F）需要共同遵守的边界：**不能通过放宽 Worker fail-closed 或移除组织过滤来换取出队成功**。
