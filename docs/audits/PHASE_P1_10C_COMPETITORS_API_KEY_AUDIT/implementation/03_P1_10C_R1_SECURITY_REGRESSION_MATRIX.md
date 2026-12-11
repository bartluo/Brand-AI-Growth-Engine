# P1-10C-R1 安全回归矩阵

**任务编号：** `PHASE-P1-10C-R1-COMPETITORS-API-KEY-DEFENSE-IMPLEMENTATION-001`
**测试文件：** `backend/tests/test_p1_10c_competitor_api_key_isolation.py`（18 项）

---

## 1. 测试数据模型（真实构造，非模拟）

每个用例通过 `_world()` 建立：

| 对象 | 归属 | 说明 |
|---|---|---|
| Organization O1 | — | `_make_org("o1")` |
| Organization O2 | — | `_make_org("o2")` |
| Brand A | O1 | `_make_brand(org1, "a")` |
| Brand A2 | O1 | `_make_brand(org1, "a2")` |
| Brand B | O2 | `_make_brand(org2, "b")` |
| Competitor CA | Brand A | `_make_competitor(brand_a, "ca")` |
| Competitor CA2 | Brand A2 | `_make_competitor(brand_a2, "ca2")` |
| Competitor CB | Brand B | `_make_competitor(brand_b, "cb")` |
| API Key | O1，`brand_scope_mode="restricted"`，`scoped_brand_ids=[A]`，`role_code="brand_manager"` | 真实 `create_api_key()` 落库，请求用 `X-API-Key` |

`_assert_world_shape()` 在每个隔离用例中显式证明：

```python
assert a.org_id == a2.org_id      # 同组织跨品牌：真实同 org
assert a.id != a2.id              # 不同品牌
assert b.org_id != a.org_id       # 跨组织
```

即：**同组织跨品牌攻击不是用两个不同组织的品牌冒充**。

---

## 2. 攻击矩阵 → 测试映射

| 场景 | 攻击方式 | 预期 | 覆盖测试 | 结果 |
|---|---|---|---|---|
| A1 | Brand A Key 读取 Brand B Competitor | 拒绝 | T-03 | 403 ✔ |
| A2 | 同组织 Brand A Key 读取 Brand A2 Competitor | 拒绝 | T-02 | 403 ✔ |
| A3 | Brand A Key 修改 Brand A2 Competitor | 拒绝 | T-07 | 403 ✔ |
| A4 | Brand A Key 删除 Brand A2 Competitor | 拒绝 | **无 DELETE 路由**（`competitors.py` 未定义 `@router.delete`），端点不存在 → 404，无删除攻击面 | 代码事实，非 N/A 免责 |
| A5 | API Key scope 不匹配 / 权限不足 | 拒绝 | T-11（仅 `competitor.view` 的 analyst Key 调 `POST`） | 403 ✔ |
| A6 | API Key 已撤销 | 拒绝 | T-12 | 401 ✔ |
| A7 | API Key 已过期 | 拒绝 | T-13 | 401 ✔ |
| A8 | API Key inactive | 拒绝 | T-14 | 401 ✔ |
| A9 | 通过子资源 ID 间接访问其他品牌数据 | 拒绝 | T-08（`{CA2}/history`）、T-07（`{CA2}` PATCH） | 403 ✔ |
| A10 | 后台任务执行时 API Key 已撤销 | 拒绝 | T-17（真实 `mode=AUDIT` 入队 → 撤销 → Worker） | rejected，零调用 ✔ |
| A11 | 客户端伪造 brand_id / org_id | 拒绝 | T-02 / T-03 / T-05 / T-06 / T-09 / T-10 / T-15 | 403 ✔ |
| A12 | 合法同品牌请求 | 正常工作 | T-01 / T-04 / T-16 / T-15（合法分支） | 200 / 201 ✔ |

---

## 3. 逐测试真实断言

### T-01 `test_t01_same_brand_list_allowed`
- `resp.status_code == 200`
- `body["total"] == 1`
- `str(CA) in ids`；`str(CA2) not in ids`；`str(CB) not in ids`
- 所有 `item["brand_id"] == str(A)`

### T-02 `test_t02_same_org_cross_brand_list_denied`
- `resp.status_code == 403`
- 拒绝语义：`payload["error"] == "RBAC_BRAND_ACCESS_DENIED"` 或 detail 含 `无权限`
- 响应体 JSON 中不含 `str(CA2)`（无竞品数据泄露）

### T-03 `test_t03_cross_org_list_denied`
- `resp.status_code == 403`

### T-04 `test_t04_same_brand_create_allowed_with_snapshot`
- `resp.status_code == 201`；`resp.json()["brand_id"] == str(A)`
- DB：`Competitor.brand_id == A`
- DB：该竞品 `CompetitorSnapshot` **恰好 1 条**
- `snaps[0].brand_id == comp.brand_id`（快照品牌归属与父资源一致）

### T-05 `test_t05_same_org_cross_brand_create_denied_without_side_effects`
- 攻击前记录：三品牌竞品总数、A2 竞品数、全局快照数、CA2 的 `name` 与 `updated_at`
- `resp.status_code == 403`
- 攻击后：三品牌竞品总数不变、A2 竞品数不变、全局快照数不变
- CA2 `name` 不变、`updated_at` 不变（证明拒绝发生在写入之前）

### T-06 `test_t06_cross_org_create_denied_without_side_effects`
- `resp.status_code == 403`
- 攻击前后：三品牌竞品总数不变、全局快照数不变

### T-07 `test_t07_same_org_cross_brand_patch_denied`
- `resp.status_code == 403`
- CA2 `name` / `notes` 不变；`updated_at` 不变
- CA2 快照数不变

### T-08 `test_t08_same_org_cross_brand_history_denied`
- 先向 CA2 插入带唯一 marker 的快照
- `resp.status_code == 403`
- 响应体文本中不含该 marker（无快照内容泄露）

### T-09 / T-10
- `resp.status_code == 403`
- T-09 额外断言响应文本不含 `str(CA2)`

### T-11 `test_t11_view_only_key_cannot_create`
- 使用 `role_code="analyst"`（含 `competitor.view`，不含 `competitor.edit`）的 restricted Key
- `resp.status_code == 403`
- 攻击前后竞品总数、快照总数均不变

### T-12 `test_t12_revoked_key_rejected`（`rbac_strict=True`）
- 调用 `revoke_api_key()` 后 `resp.status_code == 401`
- 响应文本不含 `str(CA)`

### T-13 `test_t13_expired_key_rejected`（strict）
- 将 `expires_at` 置为 1 小时前 → `resp.status_code == 401`

### T-14 `test_t14_inactive_key_rejected_without_side_effects`（strict）
- `status="inactive"` → `resp.status_code == 401`
- 竞品总数、快照总数不变

### T-15 `test_t15_reports_brand_isolation`
- `GET /api/v1/reports?brand_id=A2&report_type=competitor` → 403，响应不含 `str(CA2)`
- `GET /api/v1/reports/export?brand_id=A2&report_type=competitor` → 403
- 合法：`brand_id=A` → 200，`comparison["brand_id"] == str(A)`，
  `competitors` 名称集合含 CA 名称、不含 CA2 名称

### T-16 `test_t16_same_brand_operations_not_overblocked`
- `GET /competitors?brand_id=A` → 200
- `GET /competitors/compare?brand_id=A` → 200 且 `brand_id` 正确
- `GET /competitors/{CA}/history` → 200 且至少 1 条
- `PATCH /competitors/{CA}`（`notes`）→ 200，响应与 DB 的 `notes` 均为新值，`brand_id` 未变
- CA 快照数 == 攻击前 + 1（更新确实留痕）

### T-17 `test_t17_audit_mode_revoked_key_worker_rejects`
- `POST /api/v1/growth/runs`（`mode=AUDIT`）→ `202`，`queue_sink.jobs` 长度 1
- 队列参数：`job_name == "run_growth_agent"`、`source == "api_key"`、
  `api_key_id == str(key_id)`、`brand_id == str(A)`、`entity_id == run_id`；
  **明文 Key 不出现在参数中**
- DB：`AgentRun.mode == "AUDIT"`、`brand_id == A`、`status == "queued"`（待执行状态）
- 撤销 Key 后 `asyncio.run(run_growth_agent({}, params))` → `status == "rejected"`
- `agent_spy.run_agent_calls == []`（未进入 Agent 执行主体）
- `agent_spy.tool_calls == []` 且 `competitor_scan_calls() == 0`（`competitor_scan` 零调用）

### T-18 `test_t18_endpoint_guard_denies_api_key_context`
- `authenticate_db_key(明文)` → `ctx.auth_type == "api_key"`、`ctx.user_id is None`
  （即原缺口触发条件在真实身份链上成立）
- `assert_brand_access(ctx, A)` 不抛异常（放行）
- `assert_brand_access(ctx, A2)` 抛 `HTTPException(403)`（同组织跨品牌）
- `assert_brand_access(ctx, B)` 抛 `HTTPException(403)`（跨组织）

---

## 4. 防线分层与证据强度（不得夸大）

| 防线 | 位置 | 本轮的端到端证据 | 局限 |
|---|---|---|---|
| 第一道：全局中间件 | `app/auth/middleware.py` `BrandAccessMiddleware`（提取 query / body `brand_id`） | T-01～T-03、T-05～T-06、T-09～T-10、T-15 的 403/200 | 中间件先于路由返回 403，端到端用例**无法区分**是中间件还是端点守卫拒绝 |
| 第二道：端点级守卫 | `competitors.py:32/45/97`、`dashboard.py:67/81` 的 `assert_brand_access` | T-18 直接验证该守卫对 api_key 身份（`user_id is None`）判定为 403 | 单点验证，不是端到端替代 |
| 资源级：`require_resource_brand` | `competitors.py` 的 PATCH / history 依赖 | T-07 / T-08 | 该依赖为既有实现，本轮未修改 |
| 执行期：Worker API Key 授权 | `app/worker/queue.py` | T-17 | 该逻辑为既有实现，本轮未修改 |

**结论表述边界：**

- 可以证明：越权请求在当前代码下得到 403/401，且越权写入零副作用；端点级守卫对 api_key 身份确实生效。
- 不能证明：中间件被移除或范围被缩小时的整体安全性（本轮未构造该故障注入，也不在授权范围）。

---

## 5. 与审计风险的对应

| 风险编号 | 审计定义 | 本轮状态 |
|---|---|---|
| RISK-P1-10C-01 | `competitors._check_brand` 跳过 API Key，端点层品牌校验对 API Key 失效 | **已修复**（三处统一 `assert_brand_access`，T-18 直接证明） |
| RISK-P1-10C-02 | `create_competitor` 未在写入前断言品牌归属 | **已修复**（写入前断言，T-05/T-06 零副作用证明） |
| RISK-P1-10C-03 | 服务层 `compare_competitors` / `competitor_history` 无身份/归属参数 | 按决定不实施（同源 `expected_brand_id` 不构成授权；见实施报告 §6） |
| RISK-P1-10C-04 | 间接报告端点无端点级品牌断言（`/reports`、`/reports/export`、`/dashboard/summary`、`/authority-sources/trend`） | **部分修复**：本轮按任务授权只补 `/reports` 与 `/reports/export`（T-15）；`/dashboard/summary`、`/authority-sources/trend` 明确排除，**仍无端点级断言** |
| RISK-P1-10C-05 | Competitors 在 API Key 维度零安全回归测试 | **已补齐**（18 项：T-01～T-18，真实同 org 不同 brand） |
| RISK-P1-10C-06 | `CompetitorSnapshot.brand_id` 冗余且无 FK | 保留，不迁移（T-04 断言写入一致） |
| RISK-P1-10C-07 | `competitor_scan` 工具内部无品牌断言 | 工具逻辑不改；补 `mode=AUDIT` 真实链路拒绝测试（T-17） |
| RISK-P1-10C-08 | 静态 env 全量 Key 权限集为空（fail-closed） | 不调整 |
