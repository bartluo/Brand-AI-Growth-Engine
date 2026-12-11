# 06 — P1-10C 最终审计报告

- 阶段：`PHASE-P1-10C-COMPETITORS-API-KEY-DEFENSE-IN-DEPTH-AUDIT-001`
- 审计对象：风险 **U7 — Competitors API Key 防御纵深与多租户品牌隔离**
- 审计性质：**只读**（未修改业务代码 / 测试 / 模型 / 迁移 / API 契约 / 前端；未新增或删除依赖）
- 授权基线 HEAD：`93953bcf692d7fbcb00ed3229ca376f36e3021ed`
- 仓库：`bartluo/Brand-AI-Growth-Engine`
- 前置：P1-10B / U6 已正式关闭，本报告不回退、不覆盖、不重新解释 U6。
- 审计日期：2026-12-11

---

## 一、结论摘要

1. **U7 作为“已证实的可越权漏洞”不成立**。当前基线下，Competitors 的 5 个路由对 API Key
   均至少存在一道有效防线（`BrandAccessMiddleware` 或 `require_resource_brand`），
   未发现可通过请求参数、路径参数、查询参数或间接引用绕过品牌归属的路径。
2. **U7 作为“防御纵深缺陷 + 测试缺口”真实存在**。`competitors._check_brand`（L22–L27）
   因 `ctx.user_id is not None`（L24）对 API Key 完全跳过端点级品牌校验，
   使 R1/R2/R4 的品牌隔离**单点依赖中间件**；且 Competitors 在 API Key 维度
   **零安全回归测试**（13 项清单覆盖 0/13）。
3. API Key 身份链**真实可信、fail-closed**：每次请求按哈希读库校验 active/未撤销/未过期，
   品牌与权限均来自数据库，`is_super_admin` 恒 False。
4. 后台任务**未发现权限丢失**：入队前校验 + 执行期读库复核 + 使用 DB 真实 `brand_id`。
5. 无 DELETE 路由 → 删除越权无入口（A4 不适用，有代码证据）。

**风险等级：中（防御纵深）+ 高（测试缺口），无高危可利用漏洞。**

---

## 二、12 个必答问题

### Q1. U7 是否真实存在？

**部分存在。**

- 作为**可证实的跨品牌越权漏洞**：**不存在**。逐端点核验（见 `03`、`04`）显示
  R1/R2/R4 由中间件拦截、R3/R5 由 `require_resource_brand` 拦截，未找到绕过路径。
- 作为**防御纵深缺陷**：**存在**。`competitors.py` L24 使 API Key 跳过端点级品牌校验，
  与全仓库统一守卫 `assert_brand_access`（`resource_guard.py` L26–L48，不判断 `user_id`）不一致。
- 作为**测试缺口**：**存在且严重**。Competitors 无任何 API Key × HTTP 安全测试。

### Q2. 是否存在跨组织攻击？

**否（当前基线）。**

- 跨组织读取：中间件 L194–L202 返回 403。
- 跨组织写入：中间件 body 提取 L170–L171 + L194–L202 返回 403；
  `create_api_key` L77–L84 已在创建期禁止跨组织授权品牌。
- 无任何 Competitors 路由接受 `org_id` 入参（`competitors.py` L32–L39、L51–L52、L74–L75、L103–L104、L112）。

### Q3. 是否存在同组织不同品牌攻击？

**否（当前基线）。**

- `_build_context_from_record` L117–L118 对 `restricted` Key 只给 `scoped_brand_ids`，
  不因同组织扩大。
- 中间件 L194–L202 与 `require_resource_brand` L86–L90 均以 `can_access_brand` 判定。
- `organization_all` 模式的 Key 可访问组织内全部品牌，属**显式授权语义**，非越权。

### Q4. 是否存在读、写、删权限绕过？

| 操作 | 结论 | 证据 |
|---|---|---|
| 读（R1/R4/R5） | 未发现绕过 | 中间件 L194–L202；`require_resource_brand` L86–L90 |
| 写（R2 创建） | 未发现绕过 | 中间件 L170–L171 + L194–L202；端点 L54–L56 |
| 改（R3 更新） | 未发现绕过 | `require_resource_brand` L86–L90；`CompetitorUpdate` 无 `brand_id` |
| 删 | **无入口** | `competitors.py` 无 `@router.delete` |

### Q5. API Key 是否有真实可信身份链？

**是。**

创建期落库（`api_key_service.py` L47–L104）→ 请求期按 SHA-256 哈希查库（L146–L148）→
校验 `status=="active"`、`revoked_at is None`（L149）、`expires_at`（L151–L158）→
品牌集合（L113–L118）与权限集合（L120–L125）均来自数据库 → `is_super_admin=False`（L136）。
无任何客户端可控的信任字段。

### Q6. 后台任务是否存在权限丢失？

**否。**

- 入队：`enqueue_agent_run` → `_verify_brand_access`（`worker/queue.py` L109–L121）对 API Key 生效。
- 执行：`run_growth_agent` L618–L625 → `_verify_entity_and_authorize` L417–L452 →
  `_verify_api_key_authorization` L349–L414（读库校验，fail-closed）。
- 品牌来源：`orchestrator.py` L48 使用 DB 中的 `run.brand_id`，不采信任务参数。
- 缺口：`competitor_scan`（`growth/tools.py` L268–L271）无内建断言，且无 `mode=AUDIT` 端到端测试。

### Q7. 当前测试覆盖是否充分？

**不充分（Competitors 维度）。**

- `test_competitor_compare.py` 仅 2 个纯函数测试（L5–L10、L13–L14），无 HTTP/认证断言。
- 品牌隔离的 HTTP 断言只针对 `/api/v1/brands/{id}`
  （`test_stage16_1_api_key_security.py` L99–L134；`test_p1_10e` T14 L573–L612）。
- `test_p1_10f` 覆盖 Worker 授权矩阵，但 `agent` 端到端用 `mode="GROWTH"`（L524），
  不触发 `competitor_scan`（仅 `mode=AUDIT`，`orchestrator.py` L61）。
- 13 项清单：0/13 直接覆盖，4 项仅同类逻辑覆盖，2 项仅代码无测试，7 项完全未实现。

### Q8. 哪些风险必须修复？

| 编号 | 风险 | 级别 | 是否必须 |
|---|---|---|---|
| RISK-P1-10C-01 | `_check_brand` 跳过 API Key | 中 | **必须**（纵深一致性） |
| RISK-P1-10C-05 | Competitors API Key 测试为零 | 高 | **必须**（回归保障） |
| RISK-P1-10C-02 | `create_competitor` 缺组织归属断言 | 中 | 强烈建议 |
| RISK-P1-10C-04 | 报告端点缺端点级品牌断言 | 中 | 强烈建议 |

### Q9. 哪些问题属于防御纵深建议而非已证实漏洞？

- RISK-P1-10C-01 / 02 / 03 / 04 / 07：当前均被中间件或 Worker 兜住，**未证实可利用**。
- RISK-P1-10C-06：数据完整性（冗余 `brand_id` 无 FK），非越权。
- RISK-P1-10C-08：静态 Key 权限集为空导致的 fail-closed 功能不一致，非漏洞。

### Q10. 最小修复范围是什么？

1. `backend/app/routers/competitors.py`：删除本地 `_check_brand`，3 处调用点
   （L40、L53、L105）改用 `assert_brand_access`（约 5 行 diff）。
2. 新增 `backend/tests/test_p1_10c_competitor_api_key_isolation.py`，覆盖 T-01～T-16
   （见 `05` 第 9 节）。
3. （强烈建议同批）`create_competitor` L54 前增加组织归属断言（约 4 行）。
4. （强烈建议同批）`routers/dashboard.py` 4 个端点各补 1 行 `assert_brand_access`。

**不包含**：数据库迁移、权限模型变更、服务层签名重构、前端改动。

### Q11. 修复后需要哪些回归测试？

T-01～T-16，完整清单见 `05` 第 9 节。核心是：

- 同品牌 200 / 同组织跨品牌 403 / 跨组织 403（读、写、改、history、compare、报告）。
- revoked / expired / inactive → 401。
- scope 不匹配 → 403。
- 不存在资源 → 404；非法 UUID → 422。
- `mode=AUDIT` Agent 撤销后 Worker 拒绝。
- 既有 P1-10B Worker 授权矩阵（`test_p1_10f` T6–T26）保持全绿。

### Q12. 是否会影响 P1-10B 已关闭的 U6？

**不会。**

- 修复不触碰 `worker/queue.py` 的 `_verify_api_key_authorization` /
  `_verify_entity_and_authorize` / `enqueue_agent_run`，不触碰 Agent 工具权限模型。
- 不修改 `AuthContext`、`BrandAccessMiddleware`、`require_resource_brand`。
- 不修改 API Key 创建/撤销/作用域语义。
- 新增的 T-15 是**增量覆盖**，不改变 P1-10B 既有断言。

---

## 三、风险分级汇总

| 风险编号 | 严重程度 | 类型 | 可利用性 | 负责人建议 |
|---|---|---|---|---|
| RISK-P1-10C-01 | 中 | 防御纵深 | 未证实可利用 | 安全负责人批准，后端负责人在 P1-10C 实施阶段修复 |
| RISK-P1-10C-02 | 中 | 防御纵深 | 未证实可利用 | 同批修复 |
| RISK-P1-10C-03 | 中 | 设计缺陷 | 未证实可利用 | 可独立批次（可选参数，向后兼容） |
| RISK-P1-10C-04 | 中 | 防御纵深 | 未证实可利用 | 同批修复（成本极低） |
| RISK-P1-10C-05 | 高 | 测试缺口 | 不适用 | **必须**与 01 同批 |
| RISK-P1-10C-06 | 低 | 数据完整性 | 未证实可利用 | 延后，需迁移授权 |
| RISK-P1-10C-07 | 低 | 防御纵深建议 | 未证实可利用 | 可独立批次 |
| RISK-P1-10C-08 | 信息 | 功能一致性 | 未证实可利用 | 由负责人决定，本轮不动 |

---

## 四、攻击矩阵结论（摘要，详见 `04`）

| 场景 | 结论 |
|---|---|
| A1 跨组织读 | 拒绝（中间件 403） |
| A2 同组织跨品牌读 | 拒绝（中间件 403） |
| A3 同组织跨品牌改 | 拒绝（`require_resource_brand` 403） |
| A4 同组织跨品牌删 | **不适用**（无 DELETE 路由） |
| A5 scope 不匹配 | 拒绝（`require_permission` 403） |
| A6 已撤销 | 拒绝（401） |
| A7 已过期 | 拒绝（401） |
| A8 inactive | 拒绝（401，代码覆盖；测试缺失） |
| A9 子资源间接访问 | 拒绝（`require_resource_brand` 403） |
| A10 后台任务 Key 已撤销 | 拒绝（Worker fail-closed） |
| A11 伪造 brand_id/org_id | 拒绝（org_id 无入参；brand_id 中间件/守卫校验） |
| A12 合法同品牌 | 通过（但无测试） |

---

## 五、证据缺口与不确定性

1. 本轮为静态代码审计，**未执行测试、未连接数据库**；测试通过性以 CI Run `48803389650` 为基线。
2. 未核实目标环境 `Role`/`RolePermission` 实际数据是否与 0012 迁移种子一致。
3. 未核实 `competitor_snapshots` 是否存在历史 `brand_id` 与父资源不一致的数据。
4. 未对 Redis 队列做“入队后撤销”并发压测；代码层面为执行期读库校验。
5. 未审计前端拼装 `brand_id` 的行为（前端不构成后端授权边界）。

---

## 六、审计声明

- 本轮严格只读：未修改任何业务代码、测试、模型、迁移、API 契约、前端；未新增或删除依赖；
  未擅自改变 API Key 权限设计；未擅自关闭任何风险；未进入其他安全阶段。
- 本报告不构成修复授权。修复须由项目负责人独立审查本审计结果后，另行授权 P1-10C 实施阶段。
- 未发现需要“先记录完整证据并立即上报”的严重可利用漏洞。
