# P1-04 实施评审

**任务编号：** PHASE-P1-04-CONTENT-STRATEGY-TENANT-CLOSURE-001
**代码提交：** `0b0c3486db45ad583e1f236298a1300508b60286`
**修改文件：**
- `backend/app/routers/content_strategy.py`
- `backend/tests/test_p1_04_content_strategy_isolation.py`（新增）

---

## 1. 修改概览

| 接口 | 修复前 | 修复后 |
|---|---|---|
| `GET /strategies` | 仅中间件 query 守卫 | 路由内 `assert_brand_access` + 中间件 |
| `POST /strategies/analyze` | 仅中间件 + 权限码 | 分析引擎调用前显式授权 |
| `POST /strategies/generate` | 仅中间件 + 权限码 | 品牌查询与持久化前显式授权 |
| `GET /clusters/analyze` | 仅中间件 + 权限码 | 分析前显式授权 |
| `GET /clusters` | 仅中间件 + 权限码 | 查询前显式授权 |
| `POST /clusters/analyze-and-save` | 仅中间件 + 权限码 | 品牌查询与写入前显式授权 |
| `GET /gaps` | 仅中间件 + 权限码 | 分析前显式授权 |
| `POST /adapt` | **仅 `content.edit`，无品牌授权** | asset 真实品牌授权后才读取正文/来源、调用引擎、写库 |
| 其余 8 个路由 | — | 未修改 |

修改总计：7 个 brand_id 路由 + 1 个 asset_id body 路由；未触碰其他路由。

---

## 2. 代码实现

### 2.1 统一导入与守卫

复用 P1 已建立的 `backend/app/auth/resource_guard.py:26-48` 的 `assert_brand_access()`，未新增平行授权函数。

### 2.2 brand_id 接口

以 `POST /strategies/generate` 为例（`content_strategy.py:104-108`）：

```python
def generate_strategies(brand_id: uuid.UUID, db: Session = Depends(get_db),
                        ctx: AuthContext = Depends(get_auth_context)):
    assert_brand_access(ctx, brand_id, "POST /content/m12/strategies/generate")
    brand = db.get(Brand, brand_id)
    ...
```

其余 6 个接口采用同一模式，授权语句位于：

| 接口 | 位置 |
|---|---|
| `GET /strategies` | `content_strategy.py:84-86` |
| `POST /strategies/analyze` | `content_strategy.py:96-97` |
| `POST /strategies/generate` | `content_strategy.py:106-108` |
| `GET /clusters/analyze` | `content_strategy.py:121-122` |
| `GET /clusters` | `content_strategy.py:128-130` |
| `POST /clusters/analyze-and-save` | `content_strategy.py:140-142` |
| `GET /gaps` | `content_strategy.py:154-155` |

关键顺序：

1. `assert_brand_access`；
2. `db.get(Brand, ...)` 存在性判断（写入型接口原有 404）；
3. 业务引擎 / 数据库读写。

不存在“先分析/生成/写入、后鉴权”的路径。

### 2.3 `/adapt`（asset_id body）

`content_strategy.py:221-230`：

```python
def adapt_content(payload: AdaptRequest, db: Session = Depends(get_db),
                  ctx: AuthContext = Depends(get_auth_context)):
    asset = db.get(ContentAsset, payload.asset_id)
    if not asset:
        raise NotFoundError("内容资产", str(payload.asset_id))
    # P1-04：以 ContentAsset 数据库真实 brand_id 授权，先授权再读取正文/来源、
    # 调用适配引擎、写入 ContentPlatformVersion。禁止先适配后校验。
    assert_brand_access(ctx, asset.brand_id, "POST /content/m12/adapt")
    if payload.platform not in [p["platform"] for p in list_platforms()]:
        ...
```

顺序说明：

1. 仅按 ID 取资产，用于获得**数据库真实** `brand_id`；客户端无法提供品牌；
2. `asset` 不存在 → 既有 404 语义；
3. 统一品牌授权；失败 403；
4. 授权通过后才访问 `generation_meta`、`title/body/keywords/outline`；
5. 授权通过后才调用 `adapt_to_platform()`；
6. 授权通过后才写入 `ContentPlatformVersion`。

### 2.4 未改动项

- `require_resource_brand`（path asset_id 接口）保持原样；
- `adapt_to_platform`、`analyze_brand_strategy`、`persist_brand_strategy`、`analyze_clusters`、`persist_clusters`、`find_content_gaps` 算法与签名未改；
- `AuthContext`、Resolver、中间件、API Key 服务、数据库 Schema 未改。

---

## 3. 安全语义评审

| 身份 | 同品牌 | 跨品牌 | 说明 |
|---|---|---|---|
| JWT 普通用户 | 200 | 403 | `ctx.brand_ids` 判定 |
| 同组织未授权品牌成员 | 授权品牌 200 | 同组织其他品牌 403 | 不再以“同组织”代替品牌授权 |
| API Key（restricted） | 授权品牌 200 | 未授权品牌 403 | 使用 `ctx.can_access_brand()`，不按 org_id 放行 |
| API Key（空作用域） | 403 | 403 | 既有最小权限语义 |
| `super_admin` | 200 | 200 | 只认 `ctx.is_super_admin` |
| 匿名 + `rbac_strict=true` | 401 | 401 | 严格模式强制 |
| 匿名 + 宽松模式 | 保持既有开发兼容 | 同左 | 未削弱生产严格策略 |

写入型接口越权时，授权在引擎/写库之前返回，`ContentStrategy`、`ContentCluster`、`ContentPlatformVersion`、`ContentPerformance` 均无新增或修改。

---

## 4. 防御纵深说明

7 个 brand_id 接口在修复前已由全局 `BrandAccessMiddleware` 对 query `brand_id` 做校验，实际跨品牌请求为 403。本阶段新增显式守卫的目的：

1. 满足“资源级授权不得只依赖权限码/单一全局层”的要求；
2. 让模块安全边界自包含，测试可直接验证；
3. 与 P0-03、P1-01/02 的 `assert_brand_access` 语义一致。

该改动不改变合法请求行为，属于非回归加固；测试在修复前后均对合法场景断言 200。

---

## 5. 代码质量

- 最小改动：仅在 8 个函数签名增加 `ctx` 依赖并插入一行授权调用；
- 无重复实现：复用现有辅助函数；
- 无异常吞噬：403/404 使用项目既有 `HTTPException` / `NotFoundError`；
- 无日志泄露：未输出 token、明文 Key、连接串；
- 测试与源码分离，未在生产路径引入测试逻辑。

---

## 6. 评审结论

实施与审计清单一致，修复点覆盖 `POST /adapt` 确认漏洞与 7 个 brand_id 接口的显式授权缺口；未扩大修改范围，未修改业务算法与数据结构。建议进入最终验收。
