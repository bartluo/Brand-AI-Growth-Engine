# P1-10D 攻击矩阵与测试覆盖缺口

**审计基线 HEAD：** `41b295efe11152c1486ca297e3140b3248dc6240`
**事实校正基线（R1）：** `55db4737464d2d592ff34efb99e86aefdad3c9d9`
**性质：** 只读审计（未执行任何写入型验证）

> **R1 校正说明（`PHASE-P1-10D-R1-…-EVIDENCE-CORRECTION-001`）**
> 本文原文把 `POST /api/v1/content/assets/generate` 的成功响应写成 **HTTP 200**，与源码
> （`backend/app/routers/content.py:84` 声明 `status_code=202`）及测试断言
> （`test_p1_06_content_generate_isolation.py` 的 T3 L267、T3b L291、T4 L310 均为 `== 202`）不符。
> 本节已按真实代码与断言逐项校正，同时把测试行号由"函数定义行"改为"断言行"。
> 仅校正文档事实，未修改任何业务代码、测试、模型、迁移或前端。

---

## 1. 最低攻击矩阵（A1-A15）

说明：`t_content_generate` 在**已检查的仓库代码与当前提交（`55db473`）**中没有任何生产调用路径
（四层可达性区分见 `01_…` §2.2），因此下表"工具层实际结果"为**源码静态推演**，不是运行时实测；
"HTTP 路由实际结果"引用既有测试的真实断言（含状态码）。

| 编号 | 场景 | 预期 | 工具层实际（静态） | HTTP 路由实际 | 证据 |
|---|---|---|---|---|---|
| A1 | Brand A Key + Brand A Topic | 正常 | 放行；资产归属 A | 202 正常 | 工具：`tools.py:200-216`；HTTP：`test_p1_06` T3b（断言 L291 `== 202`） |
| A2 | Brand A Key + 同组织 A2 Topic | 拒绝 | **放行**：payload 品牌未参与判断，资产写入 A2 并触发生成 | 403，零副作用 | HTTP：`test_p1_06` T2（断言 L249 `== 403`）；工具：**无测试** |
| A3 | Brand A Key + 跨组织 B Topic | 拒绝 | **放行**（同上） | 403，零副作用 | HTTP：`test_p1_06` T2（同组织用例；跨组织由 `assert_brand_access` 同路径拒绝，L93）；工具：**无测试** |
| A4 | `payload.brand_id=A`，`topic_id=A2` | 拒绝 | **放行**：`payload["brand_id"]` 从未被读取 | 403（路由以 `topic.brand_id` 判权） | `tools.py:202-216`；HTTP `content.py:93` |
| A5 | `payload.brand_id=A2`，`topic_id=A` | 按可信身份与真实资源归属判断 | **放行且资产归属 A**：既不校验身份，也不使用 payload 品牌 | 403（`ctx` 无 A2/A 权限时） | `tools.py:200-216`；`content.py:93` |
| A6 | 不存在的 `topic_id` | 404 / 既有语义 | `_fail("content_generate", "选题不存在")`，无写入 | 404，零副作用 | 工具：`tools.py:203-204`；HTTP：`test_p1_06` T5（断言 L355 `== 404`） |
| A7 | 非法 `topic_id`（非 UUID） | 422 / 既有语义 | `uuid.UUID()` 抛 `ValueError` → `call_tool` 捕获 → `{"ok": false, "error": "ValueError: …"}`，无写入 | FastAPI 422 | 工具：`tools.py:202`、`394-404`；HTTP：框架校验 |
| A8 | Key 无 `content.generate` 权限 | 拒绝 | **工具层无权限模型**（`call_tool` 不接收 `permission_codes`） | `require_permission("content.edit")` 拒绝 | `content.py:85`；`test_stage16_1`（权限交集，L184-198） |
| A9 | Key 已撤销 | 拒绝 | 不适用（工具无 HTTP 入口） | 401 | `api_key_service.py:140`；`test_stage16_1` |
| A10 | 入队后 Key 被撤销 | Worker 拒绝 | 不适用（无工具入队路径） | 任务返回 rejected，pipeline 零调用 | `test_p1_10f` T25（L927）、`test_p1_10c` T-17 |
| A11 | Worker payload `brand_id` 被篡改 | 拒绝 | 不适用 | `_verify_entity_and_authorize` 拒绝 | `queue.py:417-452`；`test_p1_10f` T15-T21 |
| A12 | 合法 JWT 生成本品牌内容 | 正常 | 放行 | 202 正常 | `test_p1_06` T3（断言 L267 `== 202`） |
| A13 | 合法 system/Worker 内部调用 | 按可信规则运行 | `source="system"` 可入队；工具层无身份概念 | 正常 | `queue.py:46-77`、`test_p1_10f` system 回归 |
| A14 | 越权生成时 DB 记录 | 零副作用 | **不成立**：无拒绝分支，资产/版本必写 | 零副作用 | HTTP：`test_p1_06` T1/T2/T5/T6；工具：**无测试** |
| A15 | 越权生成时外部模型/队列调用 | 零副作用 | **不成立**：embedding + LLM 必调用 | 零调用（队列 spy） | HTTP：`test_p1_06`（`queue_spy`）；工具：**无测试** |

**矩阵结论：** A2/A3/A4/A5/A14/A15 在工具层全部失败，原因只有一个——
`t_content_generate` 不读取 `payload["brand_id"]`，也不做 `topic.brand_id` 比较。
其现实风险被"当前无调用路径"所抑制，而不是被代码校验所抑制。

---

## 2. 现有测试逐项核查（真实断言）

### 2.1 `backend/tests/test_p1_06_content_generate_isolation.py`（8 项，覆盖 HTTP 路由）

| 测试 | 定义行 | 真实断言（含状态码与行号） |
|---|---|---|
| `test_t1_jwt_cross_brand_topic_denied_without_side_effects` | 213 | 跨品牌 Topic → **403**（L226）；资产数不变；`queue_spy` 无入队 |
| `test_t2_api_key_cross_brand_topic_denied_without_side_effects` | 237 | 同组织跨品牌 API Key → **403**（L249）；零资产、零入队 |
| `test_t3_jwt_same_brand_generate_succeeds` | 259 | 同品牌 JWT → **202**（L267），资产创建且 `brand_id` 正确 |
| `test_t3b_api_key_same_brand_generate_succeeds` | 282 | 同品牌 API Key → **202**（L291） |
| `test_t4_super_admin_cross_brand_generate_allowed` | 300 | super_admin 跨品牌 → **202**（L310） |
| `test_t4b_role_code_spoof_without_flag_denied` | 317 | 伪造 role_code 无 super flag → **403**（L338） |
| `test_t5_missing_topic_returns_404_without_side_effects` | 346 | **404**（L355）+ 零副作用 |
| `test_t6_existing_asset_conflict_without_side_effects` | 364 | 已有未完成资产 → **409**（L380）+ 零新增 |

状态码依据：`backend/app/routers/content.py:84`
`@router.post("/assets/generate", response_model=AssetOut, status_code=202, …)`。
**合法生成的成功响应是 202（Accepted，异步入队），不是 200**；8 项测试中不存在任何 `== 200` 断言
（文件内 L111/L114 的 `== 200` 属注册/登录辅助流程，与内容生成无关）。

覆盖边界：**仅覆盖 `POST /api/v1/content/assets/generate`**，不覆盖 `t_content_generate` 工具函数。

### 2.2 `backend/tests/test_p1_10b_agent_tool_brand_isolation.py`（24 项）

| 工具 | 测试 | 关键断言 |
|---|---|---|
| `content_validate` | T1-T6（L421-496） | 跨品牌 → `ok=False`；`evaluate`/pipeline 零调用；资产字段不变 |
| `task_execute` | T7-T14（L498-618） | 跨品牌 → `ok=False`；执行器零调用；任务状态与审批不变 |
| `growth_strategies` | T15-T21（L621-724） | 跨品牌 → `ok=False`；生成器零调用；诊断数据不变 |
| 同组织跨品牌 | T22-T24（L726-805） | 真实 `org_id` 相同、`brand_id` 不同 → 拒绝 |

**该文件不含 `content_generate`**（全仓检索：`backend/tests` 中 `content_generate` 仅 3 处——
`security_audit/test_p1_05_attack_surface.py:257`、`:284` 两处指向 HTTP 路由，
`test_growth_priority.py:32` 一处为 `TOOL_SPECS` 注册名集合断言）。

### 2.3 `backend/tests/test_p1_10f_api_key_worker_authorization.py`（21 项）

| 测试 | 行 | 覆盖 |
|---|---|---|
| `_api_key_task_e2e` | 853 | 通用端到端：真实路由入队 → 撤销 Key → Worker 返回 rejected → pipeline 零调用 |
| `test_t25_content_generation_api_key_end_to_end` | 927 | 内容生成任务：撤销后拒绝，`generate_asset_for_topic` 零调用 |

覆盖边界：覆盖 `generate_content_asset` **队列任务**，不覆盖 `t_content_generate` 工具。

### 2.4 其他

| 文件 | 相关性 |
|---|---|
| `tests/test_p1_10c_competitor_api_key_isolation.py` T-17 | Agent `AUDIT` 撤销后 Worker 拒绝，`run_agent` 零调用 |
| `tests/test_growth_priority.py` | 仅 `test_all_seventeen_tools_registered`（L29-39）断言 `set(TOOL_SPECS)` 含 `content_generate`（注册存在性，非安全语义） |
| `tests/test_stage16_1_api_key_security.py` | API Key 角色权限交集、撤销/过期拒绝（认证层） |

---

## 3. 覆盖缺口（不得称为漏洞，但必须登记）

| 编号 | 缺口 | 说明 | 建议验证方式 |
|---|---|---|---|
| G1 | `t_content_generate` 同品牌正常生成 | 无任何工具级测试 | 直调 `call_tool("content_generate", {...})` + pipeline spy |
| G2 | `t_content_generate` 同组织跨品牌 Topic | 无测试；静态推演为放行 | 构造同 `org_id` 两品牌，断言 `ok=False` 与零写入（修复后） |
| G3 | `t_content_generate` 跨组织 Topic | 无测试 | 同上，跨 `org_id` |
| G4 | `payload.brand_id` 与 `topic.brand_id` 不一致 | 无测试；静态推演为放行 | 断言拒绝且零资产、零 `ContentVersion`、零 LLM 调用 |
| G5 | 工具层拒绝时的副作用基线 | 无测试 | 攻击前后比对 `ContentAsset` / `ContentVersion` 计数与 `updated_at` |
| G6 | 工具层权限码（`content.edit`）绑定 | 工具无权限模型，测试无法覆盖 | 需先确定工具是否应携带 `permission_codes`（架构决策） |

---

## 4. 与既有结论的关系

- P1-10B 的关闭范围是 `content_validate` / `task_execute` / `growth_strategies`，
  未包含 `content_generate`；本轮**不构成对 P1-10B 结论的否定**，而是识别其覆盖边界之外的同族工具。
- P1-10C-R1 关闭范围是 Competitors 路由与报告接口，与本轮无重叠。
- 本轮未运行任何会写入业务数据的验证；A1-A15 的工具层结果均为源码推演。
