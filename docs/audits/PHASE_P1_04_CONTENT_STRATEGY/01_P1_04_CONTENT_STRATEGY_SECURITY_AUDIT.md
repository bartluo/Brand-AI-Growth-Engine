# P1-04 内容策略模块多租户安全审计

**任务编号：** PHASE-P1-04-CONTENT-STRATEGY-TENANT-CLOSURE-001
**授权基线 HEAD：** `dee0001c7db5d0f54eb88f9fcb08a47040bf8067`
**审计对象：** `backend/app/routers/content_strategy.py`
**审计日期：** 2026-12-07
**仓库：** `https://github.com/bartluo/Brand-AI-Growth-Engine.git`

---

## 1. 基线确认

| 检查项 | 结果 |
|---|---|
| 远程 `origin/master` | `dee0001c7db5d0f54eb88f9fcb08a47040bf8067` |
| 与授权基线关系 | 完全一致，无新增提交 |
| 本地 HEAD | 与远程一致 |
| 工作区 | 干净 |
| 前置 P0/P1 修复 | P0 `8132c03`、P1 `9233f6b` 均存在 |
| 模块路由前缀 | `/api/v1/content/m12`（`content_strategy.py:61`） |

未发现未经授权的其他安全修改，无需回滚。

---

## 2. 路由完整清单

以源码 `@router.get/post/put/patch/delete` 装饰器为准，共 **16** 个路由（本模块无 PUT/PATCH/DELETE）。

| # | 方法 | 路径 | 函数 | 资源标识 | 数据库访问 | 读取其他品牌数据风险 | 引擎/分析调用 | 数据库写入 | 修改已有记录 | 修复前资源级授权 | 结论 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | POST | `/intent` | `api_recognize_intent` | 无（body 文本字段） | 无 | 无 | 意图识别规则 | 无 | 无 | 无资源，`content.strategy` | 安全（无租户资源） |
| 2 | GET | `/strategies` | `list_strategies` | `brand_id` query | 读 `ContentStrategy` | **是**（未授权时可读） | 无 | 无 | 无 | 全局中间件 query 守卫 + `content.view` | 修复后安全 |
| 3 | POST | `/strategies/analyze` | `analyze_strategies` | `brand_id` query | 引擎读 `Brand/Product/ContentTopic` | **是** | `analyze_brand_strategy` | 无 | 无 | 中间件 + `content.strategy` | 修复后安全 |
| 4 | POST | `/strategies/generate` | `generate_strategies` | `brand_id` query | 读 `Brand` + 引擎读写 | **是** | `persist_brand_strategy` | 写 `ContentStrategy`（先删后插） | **是** | 中间件 + `content.strategy` | 修复后安全 |
| 5 | GET | `/clusters/analyze` | `get_cluster_analysis` | `brand_id` query | 引擎读 `ContentTopic/ContentAsset` | **是** | `analyze_clusters` | 无 | 无 | 中间件 + `content.view` | 修复后安全 |
| 6 | GET | `/clusters` | `list_clusters` | `brand_id` query | 读 `ContentCluster` | **是** | 无 | 无 | 无 | 中间件 + `content.view` | 修复后安全 |
| 7 | POST | `/clusters/analyze-and-save` | `save_clusters` | `brand_id` query | 引擎读写 `ContentCluster/ContentTopic` | **是** | `persist_clusters` | 写 `ContentCluster`，更新 `ContentTopic` | **是** | 中间件 + `content.strategy` | 修复后安全 |
| 8 | GET | `/gaps` | `get_gaps` | `brand_id` query | 引擎读 `ContentCluster/ContentTopic/ContentAsset` | **是** | `find_content_gaps` | 无 | 无 | 中间件 + `content.view` | 修复后安全 |
| 9 | POST | `/fact-verify` | `verify_facts` | 无（body 被忽略） | 无 | 无 | 无（固定返回空结果） | 无 | 无 | `content.edit` | 安全（桩实现，无副作用） |
| 10 | POST | `/fact-verify/{asset_id}` | `verify_asset_facts` | `asset_id` path | 读 `ContentAsset` | **是**（已有守卫） | `verify_statements` | 无 | 无 | `require_resource_brand(ContentAsset)` | 安全（回归保持） |
| 11 | GET | `/platforms` | `get_platforms` | 无 | 无 | 无 | 静态平台规则 | 无 | 无 | `content.view` | 安全（静态数据） |
| 12 | POST | `/adapt` | `adapt_content` | `asset_id` **body** | 读 `ContentAsset` | **是（确认漏洞）** | `adapt_to_platform` | 写 `ContentPlatformVersion` | 新增记录 | **仅 `content.edit`，无品牌授权** | **修复前不安全 → 修复后安全** |
| 13 | GET | `/assets/{asset_id}/platforms` | `list_platform_versions` | `asset_id` path | 读 `ContentPlatformVersion` | **是**（已有守卫） | 无 | 无 | 无 | `require_resource_brand(ContentAsset)` | 安全（回归保持） |
| 14 | POST | `/assets/{asset_id}/track` | `create_performance` | `asset_id` path | 读 `ContentAsset` | **是**（已有守卫） | 无 | 写 `ContentPerformance`，改 asset 状态 | **是** | `require_resource_brand(ContentAsset)` | 安全（回归保持） |
| 15 | GET | `/assets/{asset_id}/performance` | `list_performance` | `asset_id` path | 读 `ContentPerformance` | **是**（已有守卫） | 无 | 无 | 无 | `require_resource_brand(ContentAsset)` | 安全（回归保持） |
| 16 | GET | `/optimizations/{brand_id}` | `get_optimizations` | `brand_id` **path** | 引擎读多张品牌业务表 | **是**（P1-01） | `generate_optimizations` | 无 | 无 | `assert_brand_access`（P1-01） | 安全（P1 回归保持） |

---

## 3. 关键审计发现

### 3.1 确认漏洞：`POST /adapt` 跨品牌读取 + 写入

- 路由：`content_strategy.py:221-263`（修复前）。
- 资源标识来自 **JSON body** `asset_id`，全局 `BrandAccessMiddleware` 只提取 body 的 `brand_id` 字段，不会识别 `asset_id`。
- 端点只依赖 `require_permission("content.edit")`，随后直接：
  1. `db.get(ContentAsset, payload.asset_id)`；
  2. 读取 `asset.generation_meta`（来源信息）；
  3. 读取 `asset.title/body/keywords/outline` 调用 `adapt_to_platform()`；
  4. 写入 `ContentPlatformVersion`（`brand_id = asset.brand_id`）。
- 结论：任意拥有 `content.edit` 的用户/Key，可对任意租户的 `asset_id` 执行适配，造成跨租户读取与派生内容写入。**确认越权，需修复**。

### 3.2 brand_id 接口的实际防护状态

`/strategies`、`/clusters`、`/gaps` 及对应分析/生成/保存接口的 `brand_id` 均来自 **query 参数**。`BrandAccessMiddleware._extract_from_query()` 会提取并校验（`backend/app/auth/middleware.py:166-169, 227-235`），因此修复前跨品牌请求实际已返回 403。

但存在两点不足：

1. 授权完全依赖全局中间件，路由本身无显式资源级校验；若路由被以其他方式挂载、或中间件提取范围调整，接口将失去保护。
2. 任务书要求“不得只依赖权限码 / 必须有资源级授权”，显式守卫可让本模块的安全边界自包含、可测试。

因此本阶段为这 7 个 brand_id 接口补充显式 `assert_brand_access()`（防御纵深，不改变既有 403 结果）。

### 3.3 已有 asset_id 守卫

`/fact-verify/{asset_id}`、`/assets/{asset_id}/platforms`、`/assets/{asset_id}/track`、`/assets/{asset_id}/performance` 已使用 `require_resource_brand(ContentAsset, "asset_id")`，本次仅回归验证，未修改。

### 3.4 无租户资源接口

- `/intent`：只接收文本，不触库。
- `/fact-verify`（无路径参数）：桩实现，固定返回空结果，无读写。
- `/platforms`：静态规则列表。

---

## 4. 授权机制选择

| 场景 | 采用机制 | 理由 |
|---|---|---|
| 品牌 ID 已知（query/path brand_id） | `assert_brand_access(ctx, brand_id, label)` | 在查询/分析/生成/写入前直接判定，语义与 P0-03、P1-01 一致 |
| 路径资源 ID 已知（asset_id path） | 既有 `require_resource_brand(ContentAsset, "asset_id")` | 已实现资源→品牌→组织校验，保持不动 |
| body 资源 ID（asset_id body） | 先 `db.get` 取真实 `brand_id`，再 `assert_brand_access` | 中间件无法提取 body `asset_id`；授权依据必须来自数据库 |

所有判定最终落到 `AuthContext.can_access_brand()`；`super_admin` 只认 `ctx.is_super_admin`。

---

## 5. 审计结论

- 16 个路由中：**1 个确认越权（POST /adapt）**，**7 个 brand_id 接口缺少显式资源级守卫（由全局中间件兜底）**，**4 个 asset_id 接口已有守卫**，**3 个无租户资源接口安全**，**1 个 P1-01 已修复接口回归保持**。
- 本阶段修复范围为上述 1 + 7 个接口，未改动业务算法、未改 Schema、未改中间件/Resolver/API Key 机制。
- 未发现本模块之外需要立即处理的同类 P0 风险；其他模块不在本阶段授权范围，未修改。
