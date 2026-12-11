# 05 — P1-10C 修复设计（仅设计，不实施）

- 阶段：`PHASE-P1-10C-COMPETITORS-API-KEY-DEFENSE-IN-DEPTH-AUDIT-001`
- 性质：只读审计的产出；本文件**不授权实施**，任何改动须由项目负责人另行授权 P1-10C 实施阶段。
- 基线：`93953bcf692d7fbcb00ed3229ca376f36e3021ed`

## 1. 风险清单与分级

| 风险编号 | 标题 | 严重程度 | 类型 | 是否已证实可利用 |
|---|---|---|---|---|
| RISK-P1-10C-01 | `competitors._check_brand` 跳过 API Key，端点层品牌校验对 API Key 失效 | **中** | 防御纵深缺口 | **否**（中间件仍拦截） |
| RISK-P1-10C-02 | `create_competitor` 未在写入前断言 `brand_id ∈ ctx.org_id` | **中** | 防御纵深缺口 | **否** |
| RISK-P1-10C-03 | 服务层 `compare_competitors` / `competitor_history` 无身份/归属参数 | **中** | 设计缺陷 | **否** |
| RISK-P1-10C-04 | 间接报告端点（`/reports`、`/reports/export`、`/dashboard/summary`、`/authority-sources/trend`）无端点级品牌断言 | **中** | 防御纵深缺口 | **否** |
| RISK-P1-10C-05 | Competitors 在 API Key 维度零安全回归测试（13 项覆盖 0/13） | **高** | 测试缺口 | **不适用**（非漏洞，但阻断回归信心） |
| RISK-P1-10C-06 | `CompetitorSnapshot.brand_id` 冗余且无 FK，可与父资源不一致 | **低** | 数据完整性 | **否** |
| RISK-P1-10C-07 | `competitor_scan` 工具内部无品牌断言 | **低** | 防御纵深建议 | **否** |
| RISK-P1-10C-08 | 静态 env 全量 Key 权限集为空 → 连 `competitor.view` 都无法通过 | **信息** | 功能一致性（fail-closed） | **否** |

**总判定：本轮未发现可证实的跨组织/同组织跨品牌越权漏洞。**
`RISK-P1-10C-01/02/03/04/07` 均为“当前被中间件兜住、但缺少第二道防线”的纵深缺口；
`RISK-P1-10C-05` 是真实且严重的测试缺口，不是漏洞本身。

## 2. RISK-P1-10C-01 修复设计

### 现状

`backend/app/routers/competitors.py` L22–L27：

```python
def _check_brand(ctx: AuthContext, brand_id: uuid.UUID, label: str) -> None:
    if ctx.user_id is not None and not ctx.is_super_admin:   # L24：API Key 被跳过
        if not ctx.can_access_brand(brand_id):
            raise HTTPException(403, ...)
```

### 设计

**方案 A（推荐）：改为复用统一守卫 `assert_brand_access`**

`backend/app/auth/resource_guard.py` L26–L48 的 `assert_brand_access(ctx, brand_id, label)`
已实现：未认证 strict→401 / 宽松放行；super_admin 放行；其余 `can_access_brand` 失败→403。
它**不判断 `user_id`**，因此对 JWT 与 API Key 行为一致，且与全仓库其他模块统一。

改法（设计，不实施）：删除本地 `_check_brand`，R1/R2/R4 三处调用点
（L40、L53、L105）替换为 `assert_brand_access(ctx, brand_id, label)`。

**方案 B（最小 diff）：修正条件**

把 L24 改为：

```python
if not ctx.is_super_admin and ctx.is_authenticated:
```

效果等价于方案 A（匿名在宽松模式放行，与现状一致；API Key 参与校验）。
但会与全仓库统一守卫形成两份实现，长期一致性差，故不推荐。

### 兼容性影响

- JWT 行为不变（仍双重校验）。
- API Key：新增端点级 403，与中间件 403 语义一致（不会出现“中间件放行但端点拒绝”的合法请求，
  因为两者判定函数都是 `can_access_brand`）。
- 匿名 + `rbac_strict=False`：`assert_brand_access` 放行，保持 dev 兼容。
- 匿名 + `rbac_strict=True`：由 401 变为 401（`assert_brand_access` 也返回 401），一致。

### 回归测试要求

见第 9 节 T-01/T-02/T-03/T-04。

## 3. RISK-P1-10C-02 修复设计

### 现状

`create_competitor`（L49–L68）在 L54–L55 仅 `db.get(Brand, payload.brand_id)` 校验品牌存在，
未断言品牌属于 `ctx.org_id`。API Key 的组织归属只由中间件保证。

### 设计

在 L54 之前增加组织归属断言（设计示意）：

```python
brand = db.get(Brand, payload.brand_id)
if not brand:
    raise NotFoundError("品牌", str(payload.brand_id))
if ctx.org_id is not None and brand.org_id != ctx.org_id and not ctx.is_super_admin:
    raise HTTPException(403, "无权限在该品牌下创建竞品")
```

要点：

- 仅在 `ctx.org_id` 存在时校验（匿名/静态 Key 无 org 时不引入新分支）。
- `super_admin` 放行（与 `assert_brand_access` 语义一致）。
- 复用已查出的 `brand` 对象，避免二次查询。

### 影响

- 正常同组织创建：无变化。
- 跨组织创建：中间件已 403；新增端点级 403 作为第二道防线。
- 不改变 API 契约（仍是 403，无新字段）。

## 4. RISK-P1-10C-03 修复设计

### 现状

- `compare_competitors(brand_id: str)`（`competitor/compare.py` L63–L105）无身份参数。
- `competitor_history(competitor_id: str)`（L108–L126）无品牌过滤、无身份参数。

### 设计

**推荐：增加显式归属参数，由调用方传入已验证的 brand_id。**

```python
def compare_competitors(brand_id: str, *, expected_brand_id: str | None = None) -> dict:
    if expected_brand_id is not None and str(uuid.UUID(brand_id)) != str(uuid.UUID(expected_brand_id)):
        raise PermissionError("brand mismatch")
```

`competitor_history` 同理：先 `db.get(Competitor, comp_uuid)` 取 `brand_id`，
与 `expected_brand_id` 比对后再查快照。

调用方改造（设计）：

- `routers/competitors.py` L106：`compare_competitors(str(brand_id), expected_brand_id=str(brand_id))`
  （同值，作为契约锚点；真正价值在未来调用方）。
- `dashboard/reports.py` L47–L48：传入请求的 `brand_id`。
- `growth/tools.py` L269：传入 `payload["brand_id"]`。

**替代方案**：保持签名不变，仅在路由/工具层加断言。实现成本低，但无法约束未来新调用方，
故推荐前者。

### 影响

- 纯增量可选参数，向后兼容（`expected_brand_id=None` 时行为不变）。
- 不改变返回值结构。

## 5. RISK-P1-10C-04 修复设计

### 现状

`routers/dashboard.py` L20–L73 的 4 个端点均无 `assert_brand_access`，
品牌隔离完全依赖 `BrandAccessMiddleware` query 提取。

### 设计

在 4 个端点函数体首行（或在 `dependencies=[...]`）增加
`assert_brand_access(ctx, brand_id, "<label>")`。该函数已存在于
`auth/resource_guard.py` L26–L48，无需新写。

注意：`/api/v1/reports` 的 `report_type=competitor` 会读取 Competitor 数据，
故该端点属于 P1-10C 范围的间接访问面。

### 影响

- 与中间件判定一致，不产生新的合法请求拒绝。
- 匿名 + 宽松模式保持放行。

## 6. RISK-P1-10C-05 测试补齐设计

新增测试文件（设计）：`backend/tests/test_p1_10c_competitor_api_key_isolation.py`

约束（沿用仓库既有安全测试范式）：

- 隔离闸门：`_assert_isolated_test_db()`（拒绝 production、仅回环 DB）。
- 前缀：`p1c10`；模块结束物理清理（Brand / Competitor / CompetitorSnapshot / ApiKey / User / Org / Team）。
- 仅用本地回环 PostgreSQL。

用例设计见第 9 节。

## 7. RISK-P1-10C-06 修复设计（低优先级）

`CompetitorSnapshot.brand_id` 冗余且无 FK。

选项：

- **保持现状**（推荐本轮不动）：当前两处写入均取 `comp.brand_id`，无不一致路径；
  加 FK 需要迁移，且 `competitor_snapshots` 可能已有历史数据，超出“最小修复范围”。
- 长期：新增迁移，为 `brand_id` 增加 `ForeignKey("brands.id")` 或改为通过
  `competitor_id` 派生（删除冗余列）。**本轮不授权迁移，仅记录建议。**

## 8. RISK-P1-10C-07 / 08 建议（防御纵深 / 信息）

- **R7**：`growth/tools.py` L268–L271 的 `t_competitor_scan` 可增加
  `ctx`/`allowed_brand_ids` 入参，在工具内断言 `payload["brand_id"] ∈ allowed`。
  当前由 Worker `_verify_api_key_authorization` 兜底，故为建议级。
- **R8**：静态 env 全量 Key 的 `permission_codes=set()`（`api_key_service.py` L186）导致
  所有 `require_permission` 端点 403，包括 `competitor.view`。这是 fail-closed 的功能不一致，
  不是漏洞。若需要静态 Key 可用，应由负责人决定是否在 `env_api_key_full_access` 模式下
  显式授予权限集；**本轮不改权限设计**。

## 9. 回归测试清单（修复后必须新增/通过）

| 编号 | 用例 | 断言 | 对应风险 |
|---|---|---|---|
| T-01 | Brand A API Key `GET /competitors?brand_id=A` | 200，`total` 只含 A 品牌竞品 | R1/A12 |
| T-02 | Brand A API Key `GET /competitors?brand_id=A2`（同组织） | 403 `RBAC_BRAND_ACCESS_DENIED` | R1/A2 |
| T-03 | Brand A API Key `GET /competitors?brand_id=B`（跨组织） | 403 | R1/A1 |
| T-04 | Brand A API Key `POST /competitors` body `brand_id=A2` | 403，且 DB 无新增 | R1/R2/A11 |
| T-05 | Brand A API Key `PATCH /competitors/{A2_comp}` | 403，且 A2 竞品字段未变 | R3/A3 |
| T-06 | Brand A API Key `GET /competitors/{A2_comp}/history` | 403，无快照返回 | R3/A9 |
| T-07 | Brand A API Key `GET /competitors/compare?brand_id=A2` | 403 | R1/A2 |
| T-08 | viewer Key `POST /competitors`（同品牌） | 403 `RBAC_PERMISSION_DENIED` | A5/读写边界 |
| T-09 | 已撤销 Key 调用上述任一端点 | 401 | A6 |
| T-10 | 已过期 Key 调用上述任一端点 | 401 | A7 |
| T-11 | `status="disabled"` Key 调用 | 401 | A8 |
| T-12 | 不存在的 `competitor_id`（PATCH/history） | 404 | 清单 4 |
| T-13 | 非法 UUID `competitor_id` | 422 | 清单 5 |
| T-14 | Brand A Key `GET /reports?report_type=competitor&brand_id=A2` | 403 | R4 |
| T-15 | `mode=AUDIT` Agent 入队 → 撤销 Key → Worker 执行 | 拒绝，`competitor_scan` 未执行 | A10/R7 |
| T-16 | Brand A Key 同品牌完整 CRUD（除删除） | 200/201 | A12 |

## 10. 最小修复范围建议

**必须修复（阻断回归信心）**

1. `RISK-P1-10C-01`：`_check_brand` 改为 `assert_brand_access`（1 个文件，约 5 行）。
2. `RISK-P1-10C-05`：新增 `test_p1_10c_competitor_api_key_isolation.py`（T-01～T-16）。

**强烈建议同批修复（同为防御纵深，成本低）**

3. `RISK-P1-10C-02`：`create_competitor` 组织归属断言（约 4 行）。
4. `RISK-P1-10C-04`：4 个报告/仪表盘端点补 `assert_brand_access`（4 处各 1 行）。

**建议但可独立批次**

5. `RISK-P1-10C-03`：服务层可选 `expected_brand_id` 参数（跨 3 个文件，向后兼容）。
6. `RISK-P1-10C-07`：`competitor_scan` 工具内断言。

**本轮明确不做**

7. `RISK-P1-10C-06`：快照 `brand_id` FK 迁移（需数据库迁移，超出本轮授权）。
8. `RISK-P1-10C-08`：静态 Key 权限设计变更（属权限模型变更，需负责人决策）。

## 11. 对 P1-10B / U6 的影响评估

- 本设计不触碰 `worker/queue.py` 的 `_verify_api_key_authorization`、
  `_verify_entity_and_authorize`、`enqueue_agent_run` 与 Agent 工具权限模型。
- 不修改 `AuthContext`、`BrandAccessMiddleware`、`require_resource_brand`。
- 不修改 API Key 创建/撤销/作用域语义。
- 因此**不会影响 P1-10B 已关闭的 U6 结论**；T-15 为新增覆盖，不改变既有断言。

## 12. 不确定性与证据缺口

- 未验证目标环境 `competitor_snapshots` 是否存在历史 `brand_id` 与父资源不一致的数据
  （需数据库只读查询，本轮未执行）。
- 未验证 Redis 队列在“入队后撤销 Key”的时序下是否存在竞态；代码为执行期读库校验，
  理论无窗口，但未做并发压测。
- `RISK-P1-10C-05` 的新增测试需真实 PostgreSQL；本环境是否有可用回环 DB 未在本轮验证。
