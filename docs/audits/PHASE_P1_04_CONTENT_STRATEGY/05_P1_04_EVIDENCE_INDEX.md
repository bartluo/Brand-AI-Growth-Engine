# P1-04 证据索引

**任务编号：** PHASE-P1-04-CONTENT-STRATEGY-TENANT-CLOSURE-001
**仓库：** `https://github.com/bartluo/Brand-AI-Growth-Engine.git`
**授权基线 HEAD：** `dee0001c7db5d0f54eb88f9fcb08a47040bf8067`
**代码提交 SHA：** `0b0c3486db45ad583e1f236298a1300508b60286`
**CI Run ID：** `47764002271`
**CI head SHA：** `0b0c3486db45ad583e1f236298a1300508b60286`
**报告提交：** 本文件所在提交（`git log -1 -- docs/audits/PHASE_P1_04_CONTENT_STRATEGY/`）

所有路径均为仓库相对路径。

---

## 1. 代码修改证据

| 接口 | 文件与行号 | 修改 |
|---|---|---|
| `GET /strategies` | `backend/app/routers/content_strategy.py:84-86` | 新增 `ctx` 与 `assert_brand_access` |
| `POST /strategies/analyze` | `backend/app/routers/content_strategy.py:96-97` | 新增 `ctx` 与 `assert_brand_access` |
| `POST /strategies/generate` | `backend/app/routers/content_strategy.py:106-108` | 授权先于 `db.get(Brand)` 与持久化 |
| `GET /clusters/analyze` | `backend/app/routers/content_strategy.py:121-122` | 新增 `ctx` 与 `assert_brand_access` |
| `GET /clusters` | `backend/app/routers/content_strategy.py:128-130` | 新增 `ctx` 与 `assert_brand_access` |
| `POST /clusters/analyze-and-save` | `backend/app/routers/content_strategy.py:140-142` | 授权先于品牌查询与写入 |
| `GET /gaps` | `backend/app/routers/content_strategy.py:154-155` | 新增 `ctx` 与 `assert_brand_access` |
| `POST /adapt` | `backend/app/routers/content_strategy.py:223-230` | 读取 asset → 404 → `assert_brand_access(asset.brand_id)` → 平台校验/引擎/写库 |
| 统一守卫 | `backend/app/auth/resource_guard.py:26-48` | 复用 P1 `assert_brand_access`（未修改） |

### 测试文件与用例位置

`backend/tests/test_p1_04_content_strategy_isolation.py`

| 用例 | 行号 | 参数化数量 |
|---|---|---|
| `test_brand_endpoint_jwt_own_ok_cross_denied` | L246 | 7 |
| `test_brand_endpoint_super_admin_cross_ok` | L262 | 7 |
| `test_brand_endpoint_anonymous_strict_401` | L275 | 7 |
| `test_brand_endpoint_api_key_scope` | L286 | 7 |
| `test_brand_endpoint_same_org_unallocated_brand_denied` | L303 | 1 |
| `test_write_endpoints_cross_brand_no_side_effects` | L318 | 1 |
| `test_adapt_own_brand_ok` | L345 | 1 |
| `test_adapt_cross_brand_denied_no_side_effects` | L374 | 1 |
| `test_adapt_api_key_cross_brand_denied` | L399 | 1 |
| `test_adapt_super_admin_cross_brand_ok` | L417 | 1 |
| `test_adapt_missing_asset_404` | L430 | 1 |
| `test_asset_guard_cross_brand_denied` | L441 | 4 |
| `test_optimizations_cross_brand_regression` | L459 | 1 |
| **合计** | | **40** |

---

## 2. 审计引用

| 内容 | 位置 |
|---|---|
| 模块路由前缀 | `backend/app/routers/content_strategy.py:61` |
| 全局品牌中间件 query 提取 | `backend/app/auth/middleware.py:166-169, 227-235` |
| 全局品牌中间件 path 前缀 | `backend/app/auth/middleware.py:43, 210-225` |
| 统一品牌判定 | `backend/app/auth/context.py:35-45` |
| 资源守卫 | `backend/app/auth/resource_guard.py:26-48, 51-91` |
| 适配引擎 | `backend/app/content_factory/platform_adapter.py` |
| 策略引擎 | `backend/app/content_factory/strategy_engine.py` |
| 集群引擎 | `backend/app/content_factory/cluster_analyzer.py` |

---

## 3. 测试命令与结果

执行目录：`backend/`

| 命令 | 结果 |
|---|---|
| `python -m pytest tests/test_p1_04_content_strategy_isolation.py -q`（修复前） | **2 failed, 38 passed** |
| `python -m pytest tests/test_p1_04_content_strategy_isolation.py -q`（修复后） | **40 passed** |
| `python -m pytest tests/test_p1_tenant_isolation.py -q` | **22 passed** |
| `python -m pytest tests/test_p0_security_closure.py -q` | **24 passed** |
| `python -m pytest tests/test_stage16_1_api_key_security.py -q` | **13 passed** |
| `python -m pytest -q` | **327 passed**（基线 287 + 新增 40），退出码 0 |
| `python -m pytest --collect-only -q` | **327 项，无 collection error** |

修复前失败用例：

- `test_adapt_cross_brand_denied_no_side_effects`：跨品牌请求实际调用 `adapt_to_platform`；
- `test_adapt_api_key_cross_brand_denied`：受限 API Key 跨品牌实际调用适配引擎。

---

## 4. CI 运行记录

| 项目 | 值 |
|---|---|
| Workflow | `CI`（`.github/workflows/ci.yml`） |
| Run ID | `47764002271` |
| Head SHA | `0b0c3486db45ad583e1f236298a1300508b60286`（与代码提交一致） |
| 结论 | **success** |
| Backend Tests (pytest) | success |
| Database Migrations (Alembic + pgvector) | success |
| Frontend Checks (tsc + Next build) | success |

核对命令：

```
gh run view 47764002271 --json status,conclusion,headSha,jobs
```

---

## 5. 提交记录

| 用途 | SHA | 消息 |
|---|---|---|
| 授权基线 | `dee0001c7db5d0f54eb88f9fcb08a47040bf8067` | P1 报告提交 |
| 安全代码 + 测试 | `0b0c3486db45ad583e1f236298a1300508b60286` | `fix(security): close content strategy tenant isolation gaps` |
| 五份审计报告 | 本文件所在提交 | `docs(audit): record P1-04 content strategy isolation evidence` |

---

## 6. 未解决风险索引

| 风险 | 位置 | 状态 |
|---|---|---|
| 其他模块 body/间接资源 ID 未逐模块复核 | 全仓库（超出本阶段授权） | 未处理，仅限本模块审计 |
| `/fact-verify`（无 asset_id）为桩实现 | `backend/app/routers/content_strategy.py:162-183` | 无副作用，未改 |
| 宽松模式匿名兼容 | `backend/app/auth/resource_guard.py:38-41` | 保持现状，生产强制严格模式 |
| 生产环境未验证 | — | 按约束未触碰生产 |
