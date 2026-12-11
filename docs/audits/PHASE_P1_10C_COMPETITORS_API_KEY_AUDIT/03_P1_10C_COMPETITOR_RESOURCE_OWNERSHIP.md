# 03 — P1-10C Competitor 资源归属链

- 阶段：`PHASE-P1-10C-COMPETITORS-API-KEY-DEFENSE-IN-DEPTH-AUDIT-001`
- 性质：只读审计
- 基线：`93953bcf692d7fbcb00ed3229ca376f36e3021ed`

## 1. 数据模型归属

文件：`backend/app/models/competitor.py`

### 1.1 `Competitor`（表 `competitors`）

| 字段 | 行号 | 约束 | 归属含义 |
|---|---|---|---|
| `id` | L17 | PK, `uuid4` | 竞品主键 |
| `brand_id` | L18–L20 | `ForeignKey("brands.id", ondelete="RESTRICT")`, `nullable=False`, `index=True` | **直接品牌归属**（NOT NULL + FK） |
| `name` | L21 | `String(200)`, NOT NULL | — |
| `status` | L31 | `String(20)`, default `"active"`, index | active/archived |
| `snapshots` | L37–L40 | `relationship(cascade="all, delete-orphan", passive_deletes=True)` | 子表 |

结论：主表有 `brand_id`，且为数据库级 NOT NULL + 外键，无法创建“无品牌”竞品。

### 1.2 `CompetitorSnapshot`（表 `competitor_snapshots`）

| 字段 | 行号 | 约束 | 归属含义 |
|---|---|---|---|
| `id` | L48 | PK | 快照主键 |
| `competitor_id` | L49–L52 | `ForeignKey("competitors.id", ondelete="CASCADE")`, NOT NULL, index | 父资源引用 |
| `brand_id` | L53 | `UUID`, NOT NULL, index，**无 FK** | 冗余品牌列 |
| `data` | L54 | JSONB | 快照内容 |
| `change_summary` | L55 | JSONB | 变更摘要 |
| `created_at` | L56–L58 | server_default now | — |

结论：

- 子表**同时**有 `competitor_id`（父引用）与 `brand_id`（冗余，无 FK）。
- 写入侧两处均取父资源的 `comp.brand_id`，不存在客户端可注入的快照 `brand_id`：
  - 创建：`competitors.py` L61–L66，`brand_id=comp.brand_id`（L63）。
  - 更新：`competitors.py` L90–L95，`brand_id=comp.brand_id`（L92）。
- 冗余 `brand_id` 无 FK → 理论上可与父资源不一致；当前代码路径不会造成不一致，属
  **数据完整性/审计可信度**层面的低风险（见 `05` R6），不是越权入口。

### 1.3 归属关系图

```
Brand(1) ──< Competitor(brand_id, NOT NULL, FK) ──< CompetitorSnapshot(competitor_id FK, brand_id 冗余无FK)
   │
   └── Organization(org_id)
```

## 2. 逐端点归属校验追踪

### 2.1 R1 `GET /api/v1/competitors`（`list_competitors`，L30–L46）

- L34：`brand_id: uuid.UUID` 必填 query。
- L40：`_check_brand(ctx, brand_id, "GET /competitors")` —— **对 API Key 空操作**（L24）。
- L41：`select(Competitor).where(Competitor.brand_id == brand_id)` —— 查询条件**只用请求传入的
  `brand_id`**，未与 `ctx.brand_ids` 做 SQL 层交集。
- 实际拦截点：`BrandAccessMiddleware` L168–L169（query 提取）→ L194–L202（403）。

判定：**存在单层防御**（中间件），端点内无二次校验，查询语句本身不携带身份约束。

### 2.2 R2 `POST /api/v1/competitors`（`create_competitor`，L49–L68）

- L53：`_check_brand(ctx, payload.brand_id, "POST /competitors")` —— API Key 空操作。
- L54–L55：`db.get(Brand, payload.brand_id)` 仅校验**品牌存在**，**不校验品牌属于 `ctx.org_id`**。
- L56：`Competitor(**payload.model_dump())` —— 直接使用请求体 `brand_id` 落库。
- L61–L66：写初始快照，`brand_id=comp.brand_id`。

实际拦截点：`BrandAccessMiddleware` L170–L171 → `_extract_from_body`（L237–L255）→ L194–L202。

判定：

- 对 API Key 而言，**写入目标品牌的唯一校验是中间件 body 提取**。
- 端点内缺少“`payload.brand_id` 属于 `ctx.org_id`”的显式断言 → 若中间件被绕过或未来被改动，
  存在跨组织写入的可能（当前不可利用，属防御纵深缺口，见 `05` R2）。

### 2.3 R3 `PATCH /api/v1/competitors/{competitor_id}`（`update_competitor`，L71–L98）

- L72–L73：依赖 `require_permission("competitor.edit")` + `require_resource_brand(Competitor, "competitor_id")`。
- `require_resource_brand`（`resource_guard.py` L51–L91）：
  - L66–L72：从 path 取 `competitor_id` 并 `uuid.UUID()` 解析；非法 → return（交路由 422）。
  - L73–L75：`db.get(model, rid)` 不存在 → return（端点 404，不泄露存在性）。
  - L76–L78：资源 `brand_id is None` → return（本模型不会发生，NOT NULL）。
  - L80–L83：未认证 strict → 401。
  - L84–L85：super_admin → 放行。
  - L86–L90：`not ctx.can_access_brand(resource.brand_id)` → 403。
  - **该守卫不判断 `user_id`**，对 API Key 生效。
- L76–L78：端点内再次 `db.get(Competitor, competitor_id)` → 不存在 404。
- L79：`payload.model_dump(exclude_unset=True)`；`CompetitorUpdate` **无 `brand_id` 字段**
  （`schemas/competitor.py` L23–L34）→ 无法通过 PATCH 改品牌。
- L86–L95：有变更才写快照，`brand_id=comp.brand_id`。

判定：**双重防御**（守卫读库真实归属 + 请求体无 brand_id）。API Key 越权改他品牌竞品 →
守卫 L86–L90 返回 403。拒绝发生在任何写入（L85 `setattr`）之前。

### 2.4 R4 `GET /api/v1/competitors/compare`（`comparison`，L101–L106）

- L103：`brand_id: uuid.UUID` 必填 query。
- L105：`_check_brand(...)` —— API Key 空操作。
- L106：`compare_competitors(str(brand_id))`。

实际拦截点：中间件 query 提取（L168–L169、L228–L235）→ L194–L202。

服务层 `backend/app/competitor/compare.py` `compare_competitors`（L63–L105）：

- L64：`uuid.UUID(brand_id)`。
- L66–L71：`select(Competitor).where(Competitor.brand_id == brand_uuid, Competitor.status == "active")`。
- L72：`_brand_feature_matrix(db, brand_uuid)`（L22–L28，`Product.brand_id == brand_id, status=="active"`）。
- L73–L77：`ContentTopic.brand_id == brand_uuid`。
- L96：`_ai_cooccurrence(db, brand_uuid, comp.name)`（L42–L60，`AITestRun.brand_id == brand_id` 子查询）。
- **函数签名无身份参数**，完全信任调用方传入的 `brand_id`。

判定：服务层零身份校验，安全性完全外置（见 `05` R3）。

### 2.5 R5 `GET /api/v1/competitors/{competitor_id}/history`（`history`，L109–L113）

- L110–L111：`require_permission("competitor.view")` + `require_resource_brand(Competitor, "competitor_id")`。
- L113：`competitor_history(str(competitor_id))`。

服务层 `compare.py` `competitor_history`（L108–L126）：

- L113–L117：`select(CompetitorSnapshot).where(CompetitorSnapshot.competitor_id == comp_uuid)` ——
  **仅按 `competitor_id` 查询，不做任何品牌过滤**。
- 返回值 L118–L126 含 `snapshot_id`、`data` 等。

判定：服务层零品牌校验，安全性 100% 依赖路由层 `require_resource_brand`（对 API Key 有效）。
拒绝发生在读取快照之前（依赖先于端点函数执行）。

## 3. 间接路径归属追踪

### 3.1 报告路径（R6/R7）

- `routers/dashboard.py` L55–L62 `report(brand_id, report_type, period)`：
  无 `assert_brand_access`，`brand_id` 为 query。
- L65–L73 `export_report`：同上。
- `dashboard/reports.py` L30–L53 `build_report`：L47–L48 `report_type == "competitor"` →
  `compare_competitors(brand_id)`。
- 拦截点：中间件 query 提取 → L194–L202。

判定：存在**单层防御**（中间件）；端点内无二次断言。这是 Competitors 数据的第二访问路径，
属防御纵深缺口（见 `05` R4）。

### 3.2 Agent 路径（R10 → `competitor_scan`）

- `routers/growth.py` L41–L60 `create_run`：无 `assert_brand_access`；`brand_id` 在 body。
- L59：`enqueue_agent_run(str(run.id), brand_id=payload.brand_id, ctx=ctx)`。
- `worker/queue.py` L109–L121 `_verify_brand_access`：`ctx.can_access_brand(brand_id)` 失败 →
  `PermissionError`（入队前拒绝）。对 API Key 生效。
- 执行期：`worker/queue.py` L599–L633 `run_growth_agent`：
  - L606–L607：`entity_id`、`expected_brand_id` 来自任务参数。
  - L612–L615：`db.get(AgentRun, entity_id)`。
  - L618–L625：`_verify_entity_and_authorize(run.brand_id, expected_brand_id, source, user_id, ..., api_key_id)`。
  - `_verify_entity_and_authorize`（L417–L452）：L426–L429 实体 `brand_id` 必须等于任务 `brand_id`；
    L445–L447 `source == "api_key"` → `_verify_api_key_authorization`。
  - `_verify_api_key_authorization`（L349–L414）：读库校验 Key 存在/active/未撤销/未过期/org 归属/
    品牌作用域（`organization_all` 或 `restricted` 名单），任何异常 fail-closed。
- 执行体：`orchestrator.py` L39–L102 `run_agent`，L48 `brand = str(run.brand_id)` ——
  **使用数据库中的 `run.brand_id`，不采信任务参数**；L61 在 `mode=AUDIT` 下
  `("竞品对比", "competitor_scan", {"brand_id": brand})`。
- 工具：`growth/tools.py` L268–L271 `t_competitor_scan` → `compare_competitors(payload["brand_id"])`，
  **工具内部无品牌断言**（依赖上游已校验）。

判定：Agent 路径具备“入队前校验 + 执行期读库复核 + 使用 DB 真实 brand_id”三层，
API Key 撤销后任务会被拒绝（A10）。工具本身无内建断言，属防御纵深建议（见 `05` R7）。

### 3.3 只读计数路径

- `growth/signals.py` L108、`growth/opportunity.py` L108、`growth/diagnoser.py` L72–L73、
  `growth/report.py` L87–L88：均以函数参数 `brand_uuid` 过滤 `Competitor.brand_id`。
  这些函数的调用方为 `routers/growth.py` / `routers/growth_m13.py`，后者使用
  `assert_brand_access`（`growth.py` L185/L190、`growth_m13.py` L141）或中间件 query 提取。

判定：无独立越权入口；风险同 R4（端点级缺二次断言时依赖中间件）。

## 4. 同组织不同品牌分析（重点）

攻击模型：同一 `Organization` 下存在 Brand A 与 Brand A2；持有 Brand A 作用域 API Key 的攻击者。

- `_build_context_from_record` 对 `restricted` Key 只给 `scoped_brand_ids`（L117–L118），
  不因“同组织”而扩大 → `ctx.brand_ids` 不含 A2。
- `AuthContext.can_access_brand(A2)` → `A2 in brand_ids` → False（`context.py` L45）。
- R1/R2/R4：中间件 L194–L202 → 403。
- R3/R5：`require_resource_brand` L86–L90 → 403。
- `organization_all` Key 按设计可访问组织内全部品牌（L113–L116），这是**显式授权语义**，
  不构成越权。

判定：**同组织不同品牌隔离成立**；不存在“只校验组织、不校验品牌”的查询/写入路径。
唯一例外是 `organization_all` 模式的 Key —— 其语义就是组织级授权，属设计预期。

## 5. IDOR / 间接引用分析

| 入口 | 可枚举资源 ID | 是否校验真实归属 | 结论 |
|---|---|---|---|
| R3 PATCH `/{competitor_id}` | `competitor_id` | ✅ `require_resource_brand` 读库 | 不可越权 |
| R5 GET `/{competitor_id}/history` | `competitor_id` | ✅ `require_resource_brand` 读库 | 不可越权 |
| R6/R7 报告 `?brand_id=` | `brand_id` | 仅中间件 | 依赖中间件 |
| 快照直读 | 无独立路由 | — | 无入口 |

- 资源不存在时：`require_resource_brand` L73–L75 直接 return，端点 L77–L78 抛 404 →
  **不泄露其他租户资源是否存在**（对存在但无权的资源返回 403，对不存在返回 404，
  该差异是行业常见取舍，未构成跨租户枚举泄露，因为 403 只对“存在且无权”触发）。
- 非法 UUID：守卫 L69–L71 return，FastAPI 422 → 无副作用。

## 6. 归属链结论

1. 主表 `Competitor.brand_id` 为 NOT NULL + FK，归属强约束。
2. 子表 `CompetitorSnapshot` 同时有 `competitor_id` 与冗余 `brand_id`（无 FK），写入取父值，
   当前无不一致路径。
3. R3/R5 归属校验在敏感读写之前完成，对 API Key 有效。
4. R1/R2/R4 及间接报告路径的归属校验**单点依赖中间件**，端点/服务层无二次断言。
5. 同组织跨品牌隔离成立；`organization_all` 为显式组织级授权，非漏洞。
6. 无 DELETE 路由 → 不存在删除越权入口。

## 7. 不确定性

- 未在真实数据库上验证是否存在历史遗留的 `competitor_snapshots.brand_id` 与父资源不一致的记录
  （只读审计未执行查询）。若存在，仅影响审计/报表展示可信度，不影响访问控制。
- 未审计 `growth` 模块内部是否还有未走路由的脚本/管理命令直接调用 `compare_competitors`；
  当前 `grep` 结果仅显示 `dashboard/reports.py` 与 `growth/tools.py` 两处外部调用。
