# P1-10D 最终审计报告

**任务编号：** `PHASE-P1-10D-AGENT-CONTENT-GENERATE-BRAND-ISOLATION-AUDIT-001`
**审计基线 HEAD：** `41b295efe11152c1486ca297e3140b3248dc6240`
**事实校正基线（R1）：** `55db4737464d2d592ff34efb99e86aefdad3c9d9`
**审计性质：** 只读审计（未修改业务代码、测试、模型、迁移、前端）
**审计日期：** 2026-12-11（Asia/Shanghai）

> **R1 校正说明（`PHASE-P1-10D-R1-…-EVIDENCE-CORRECTION-001`）**
> 本轮只校正审计文档事实，不修改任何业务代码、测试、模型、迁移或前端。
> 已修正的错误：① 报告把 `POST /api/v1/content/assets/generate` 的合法生成响应写成 HTTP 200，
> 真实为 **202**（`content.py:84` 声明 `status_code=202`；测试 T3 L267、T3b L291、T4 L310 均断言 `== 202`）；
> ② 可达性表述未区分"已注册 / 可经 `call_tool` 内部调用 / 生产流程实际调用 / 外部可控入口"；
> ③ 风险等级只给标签未解释其"潜在"性质；④ 未登记 `_parse_uuid` 的 `logging` 未导入问题。

---

## 1. 结论摘要

1. `t_content_generate`（`backend/app/growth/tools.py:200-216`）**不读取 `payload["brand_id"]`**，
   也不比较 `topic.brand_id`，因此**没有资源级品牌授权**。
2. 该工具**已注册**（`TOOL_SPECS:55`、`IMPL:378`）且**可经 `call_tool` 在进程内调用**（`tools.py:394`），
   但在**已检查的仓库代码与当前提交 `55db473`** 中**没有生产业务流程实际调用它**：
   不在任何 Agent 模式计划（`orchestrator.py:50-77`）、不在 `ACTION_TO_TOOL`（`executor.py:105-111`）、
   无 HTTP 路由调用、无队列任务调用、无动态工具分发；也**未发现外部可控入口**。
   因此**未发现已证实可利用的跨品牌/跨组织越权路径**。
3. 风险性质为**工具层防御纵深缺失（潜在越权）**：一旦新增计划步骤、任务动作或通用工具执行入口，
   即可直接形成"受害者品牌下写入资产 + 读取其知识库 + 消耗其模型额度"。
   该判断只针对当前代码状态，不构成"未来或仓库外调用不存在"的断言。
4. 现有测试对 HTTP 路由（`test_p1_06`，8 项：合法生成 **202**、越权 **403**、不存在 **404**、冲突 **409**）
   与队列任务（`test_p1_10f` T25）覆盖充分，对 `t_content_generate` 工具本身**零覆盖**。
5. 本轮**未修改任何代码**，未重新打开 P1-10B / U6 与 P1-10C-R1。

---

## 2. 范围声明

| 项目 | 状态 |
|---|---|
| P1-10B / U6（Agent 工具品牌隔离） | 已关闭，本轮不重新打开、不修改其代码与测试 |
| P1-10C-R1（Competitors API Key 防御纵深） | 已通过独立验收，本轮不重新打开 |
| `t_authority_scan` | 不属于本轮审计对象 |
| `t_growth_retest` | 不属于本轮审计对象 |
| 修复实施 | **未授权**，本轮仅提交报告 |

---

## 3. 风险清单

### RISK-P1-10D-01 — `t_content_generate` 缺少 Topic 资源品牌断言

| 项 | 内容 |
|---|---|
| **严重性（三维定性）** | **① 当前实际可利用性：无已知路径（Not currently exploitable）**——在已检查的仓库代码与当前提交 `55db473` 中，没有任何生产业务流程、HTTP 路由、队列任务或外部可控入口会把外部输入映射到 `t_content_generate`。<br>**② 条件满足后的潜在影响：High**——若未来接入任何可传入任意 `topic_id` 的调用方，可在受害者品牌下写入 `ContentAsset`/`ContentVersion`、读取其品牌知识库（embedding）、并消耗其 LLM 额度，即"跨品牌写入 + 跨品牌数据读取 + 外部模型调用"。<br>**③ 测试覆盖缺口：High**——工具层零测试，该缺陷不会被任何现有测试拦截。<br>**综合标签：High（潜在）**，其"High"来自 ②③，而非 ①；不得脱离"当前不可利用"单独引用 High。 |
| **位置** | `backend/app/growth/tools.py:200-216`（函数体）；`tools.py:55`（声明）；`tools.py:86-91`（仅校验存在性） |
| **调用链** | 无生产调用方。设计链：`call_tool`（`tools.py:394`）→ `t_content_generate` → `db.get(ContentTopic, …)`（L202）→ `ContentAsset(brand_id=topic.brand_id, …)`（L205-211）→ `db.add`（L212）→ `commit`（L213）→ `asyncio.run(generate_asset_for_topic)`（L215）→ embedding（`pipeline.py:69-74`）→ LLM（`pipeline.py:85`）→ 回写资产 + `ContentVersion`（`pipeline.py:97-109`） |
| **攻击前提** | 存在任一可传入任意 `topic_id` 的调用方（当前仓库代码中不存在）；且调用方身份对目标品牌无权限 |
| **攻击步骤** | ① 取得 Brand A 的合法 Key/JWT；② 以 `{"brand_id": A, "topic_id": <A2 或 B 的 topic>}` 调用工具；③ 工具按 Topic 真实品牌写入资产并触发生成 |
| **可观察结果** | 受害者品牌下新增 `ContentAsset`（`generation_meta.triggered_by="agent"`）、新增 `ContentVersion`、外部 LLM 与 embedding 调用各 1 次 |
| **现有防线** | HTTP 路由 `content.py:93` 的 `assert_brand_access`；Worker 三层再授权（`queue.py:349-452`）；`BrandAccessMiddleware` |
| **防线为何不足** | 上述防线只作用于 HTTP/队列路径，`call_tool` 直接调用时全部绕过；工具内部无任何品牌比较 |
| **测试证据** | 工具层无测试；HTTP 层由 `test_p1_06` T1（断言 L226 `== 403`）/ T2（断言 L249 `== 403`）证明路由已拒绝，T3/T3b/T4（L267/L291/L310 `== 202`）证明合法路径成功 |
| **修复建议** | 见 `05_…REMEDIATION_DESIGN.md` R1：写入前 `_verify_resource_brand(topic.brand_id, brand_uuid, "ContentTopic", "content_generate")` |
| **修复是否需改 Worker/模型/迁移/契约** | **均不需要**；仅改 `tools.py` 单函数 + 新增测试 |
| **不确定性/证据缺口** | 无法通过运行时验证"跨品牌生成"（会写业务数据，本轮禁止）；结论基于静态数据流 + 现有测试对照；若存在未检索到的动态调用（如反射/插件加载）或仓库外脚本，可达性判断需修正 |

### RISK-P1-10D-02 — 工具层无可信身份上下文（授权语义不明确）

| 项 | 内容 |
|---|---|
| **严重性** | **Medium**（架构/授权语义） |
| **位置** | `tools.py:394` `call_tool(name, payload)`；`orchestrator.py:25`；`executor.py:81` |
| **调用链** | `AuthContext` 在 `enqueue_*` 后被序列化为 `user_id/api_key_id/role_code/scoped_brand_ids`（`queue.py:79-106`），Worker 用其再授权（`queue.py:349-452`），但 `run_agent(run_id)` / `call_tool(name, payload)` 均**不接收**该上下文 |
| **攻击前提** | 任意内部模块或未来新增入口直接调用 `call_tool` |
| **攻击步骤** | 内部调用者构造任意 `payload`，工具无法判断调用者身份与权限 |
| **可观察结果** | 工具执行结果只取决于 `payload` 与资源记录，与调用者权限无关 |
| **现有防线** | 调用链上游（HTTP 路由、Worker）的授权 |
| **防线为何不足** | 工具是独立可调用函数，上游授权不随函数调用传递；同文件三个已加固工具靠"资源品牌比较"兜底，`content_generate` 连兜底都没有 |
| **测试证据** | `test_p1_10b` 证明三个工具的资源比较有效；`content_generate` 无对应测试 |
| **修复建议** | 中期方案 R3：`call_tool(..., ctx: AuthContext \| None)`；短期以 R1 资源比较兜底 |
| **修复是否需改 Worker/模型/迁移/契约** | R3 需改编排器/执行器/全部工具签名（架构级）；R1 不需要 |
| **不确定性/证据缺口** | 是否存在未在本仓库内的工具调用方（外部服务、脚本）无法确认 |

### RISK-P1-10D-03 — `content_generate` 工具测试零覆盖

| 项 | 内容 |
|---|---|
| **严重性** | **Medium**（测试覆盖缺口） |
| **位置** | `backend/tests/`（全仓 `content_generate` 仅 3 个文件出现：`tools.py` 5 行（L55 声明、L200 定义、L204 失败分支、L216 成功返回、L378 IMPL 映射）、`security_audit/test_p1_05_attack_surface.py` 2 处 HTTP 路由测试、`test_growth_priority.py` 1 处工具名断言） |
| **调用链** | 无测试调用 `call_tool("content_generate", …)` |
| **攻击前提** | 不适用（缺口本身不构成攻击） |
| **攻击步骤** | 不适用 |
| **可观察结果** | 未来修改 `t_content_generate` 不会被任何测试拦截 |
| **现有防线** | `test_p1_06`（HTTP 8 项）、`test_p1_10f` T25（队列任务）、`test_p1_10b`（其他三个工具） |
| **防线为何不足** | 三条防线均不经过工具函数 |
| **测试证据** | `test_p1_06` 全部走 `client.post("/api/v1/content/assets/generate")`；`test_p1_10b` 无 `content_generate` |
| **修复建议** | 新增 `tests/test_p1_10d_content_generate_tool_isolation.py`，覆盖 `04_…` §3 的 G1-G5 |
| **修复是否需改 Worker/模型/迁移/契约** | 不需要 |
| **不确定性/证据缺口** | 无 |

### RISK-P1-10D-04 — 工具直接写业务表且与 HTTP 路由行为不一致

| 项 | 内容 |
|---|---|
| **严重性** | **Low**（数据完整性） |
| **位置** | `tools.py:205-215`（直接写 `ContentAsset`）；对照 `content.py:94-101`（冲突检查）、`content.py:119-120`（`topic.status="generating"`） |
| **调用链** | 工具：查 Topic → 建资产 → commit → 同步生成；路由：权限/品牌/冲突检查 → 建资产 → 置 Topic 状态 → 异步入队 |
| **攻击前提** | 工具被调用且同一 Topic 已有未完成资产 |
| **攻击步骤** | 对同一 `topic_id` 重复调用工具 |
| **可观察结果** | 同一 Topic 下出现多个并发 `ContentAsset`；`topic.status` 未进入 `generating`，选题状态与资产状态不一致 |
| **现有防线** | 路由层冲突检查（工具不经过） |
| **防线为何不足** | 工具未复用路由的冲突检查与状态流转 |
| **测试证据** | 无工具级测试；`test_p1_06` T6（定义 L364，断言 L380 `== 409`）仅证明路由会以 409 拒绝，不覆盖工具 |
| **修复建议** | 复用路由的冲突检查；或统一由服务层承载（中期） |
| **修复是否需改 Worker/模型/迁移/契约** | 不需要（服务层内聚，无契约变化） |
| **不确定性/证据缺口** | 是否允许同 Topic 多资产属产品语义问题，需产品确认 |

### RISK-P1-10D-05 — 工具层无权限码绑定

| 项 | 内容 |
|---|---|
| **严重性** | **Low / Informational**（授权语义） |
| **位置** | `tools.py:55`（`requires_approval` 默认 `False`）；`tools.py:394`（`call_tool` 无权限参数） |
| **调用链** | 路由层 `require_permission("content.edit")`（`content.py:85`）→ 工具层无对应检查 |
| **攻击前提** | 内部调用者绕过路由直接调 `call_tool` |
| **攻击步骤** | 仅有 `content.view` 的角色/Key 通过内部调用触发生成 |
| **可观察结果** | 生成成功，无权限拒绝 |
| **现有防线** | 路由层权限码 + `test_stage16_1` 的权限交集测试 |
| **防线为何不足** | 工具层不接收 `permission_codes` |
| **测试证据** | `test_stage16_1_api_key_security.py:184-198`（权限交集）仅覆盖 HTTP |
| **修复建议** | 属架构决策（R4），本轮不建议单独实施 |
| **修复是否需改 Worker/模型/迁移/契约** | 需要扩展 `call_tool` 签名（架构级） |
| **不确定性/证据缺口** | 工具是否应承担权限判断，需架构层确认 |

---

## 3.6 独立实施前置问题（非本轮风险项，不实施修复）：`_parse_uuid` 引用未导入的 `logging`

| 项 | 内容 |
|---|---|
| **代码位置** | `backend/app/growth/tools.py:94-101`（L99 `logger = logging.getLogger("agent.tools")`）；导入区 `tools.py:9-14` **无 `import logging`** |
| **触发条件** | 调用 `_parse_uuid()` 且入参无法解析为 UUID（`ValueError` / `TypeError` / `AttributeError`） |
| **当前错误表现** | `except` 分支抛 `NameError: name 'logging' is not defined`，被 `call_tool`（`tools.py:401-404`）兜底为 `{"ok": false, "error": "NameError: …"}`，覆盖了"非法 UUID"的真实语义 |
| **是否影响 `content_generate` 的非法 UUID 处理** | **当前不影响**：`t_content_generate` 未调用 `_parse_uuid`，直接用 `uuid.UUID(payload["topic_id"])`（`tools.py:202`），非法值抛 `ValueError` 并被 `call_tool` 转为 `{"ok": false, "error": "ValueError: …"}`，不产生写入。**若 R1 复用 `_parse_uuid`，该缺陷将立即影响 D-06 用例** |
| **影响面** | `content_validate` / `task_execute` / `growth_strategies` 的非法 UUID 路径同样被 `NameError` 覆盖 |
| **建议** | 实施 R1 时同步补 `import logging`（最小改动），或不依赖日志直接 `return None` 并由调用方统一错误消息 |
| **本轮处理** | **仅登记，不修复**（本轮禁止修改业务代码） |

---

## 4. 攻击矩阵结论

完整矩阵见 `04_…ATTACK_MATRIX_AND_TEST_GAPS.md` §1。

- 工具层：A2/A3/A4/A5/A14/A15 **静态推演全部失败**（放行且产生副作用）。
- HTTP 层：A1-A12 均有既有测试证明符合预期——合法生成 **202**（T3 L267、T3b L291、T4 L310）、
  越权拒绝 **403**（T1 L226、T2 L249、T4b L338）、选题不存在 **404**（T5 L355）、
  已有未完成资产冲突 **409**（T6 L380）。该路由**不存在** 200 成功响应。
- 可达性：**A2-A5、A14-A15 目前无生产触发入口**（限于已检查的仓库代码与当前提交 `55db473`），
  故不升级为"已证实漏洞"。

---

## 4.1 已证实事实（本轮可复现、可逐行定位）

1. 工具内部没有资源级品牌断言：`t_content_generate`（`tools.py:200-216`）全文无 `payload["brand_id"]` 引用，
   也无 `_verify_resource_brand` 调用。
2. 工具使用 Topic 真实品牌创建资产：`ContentAsset(brand_id=topic.brand_id, …)`（`tools.py:206`）。
3. 工具没有验证调用方是否有权操作 Topic 所属品牌：函数内无 `AuthContext`、无权限码、无身份参数。
4. 工具创建资产后会执行内容生成流水线：`tools.py:213` commit → `tools.py:215`
   `asyncio.run(generate_asset_for_topic(asset_id))` → `pipeline.py:69-74` embedding →
   `pipeline.py:85` LLM → `pipeline.py:97-109` 回写与快照。
5. 当前仓库已检查的生产调用路径没有接入该工具：生产代码（`backend/app/`）内 `call_tool` 仅 3 个调用点
   （`orchestrator.py:25`、`orchestrator.py:82` 固定 `brand_scan`、`executor.py:81`）均不会传入
   `content_generate`；Agent 四模式计划与 `ACTION_TO_TOOL` 均不含该工具。
   测试代码则大量直接调用 `call_tool`（如 `test_p1_10b` 24 处），反证工具可绕过 HTTP/Worker 授权
   在进程内被直接调用。
6. HTTP 内容生成路由有独立品牌授权：`content.py:85` 权限码 + `content.py:93`
   `assert_brand_access(ctx, topic.brand_id, …)`，成功响应 **202**。
7. 工具函数没有专门的品牌隔离测试：`backend/tests` 中 `content_generate` 仅出现于
   `security_audit/test_p1_05_attack_surface.py`（HTTP 路由）与 `test_growth_priority.py`（工具名断言）。

## 4.2 尚未证实事项（本轮无法证实，也不作否定断言）

1. 仓库外部是否有脚本/服务直接调用 `call_tool("content_generate", …)`——静态检索无法覆盖仓库外代码。
2. 未来是否会新增通用工具执行入口（HTTP 端点、MCP/插件式分发、动态 `IMPL` 路由）。
3. 当前生产环境是否存在未纳入仓库的动态调用（运维脚本、临时任务、控制台操作）。
4. 实际攻击是否已经发生——本轮为只读审计，未检查生产日志/审计表，也未执行任何写入型验证。

---

## 5. 审计过程与自检

| 项 | 结果 |
|---|---|
| 审计基线 HEAD | `41b295efe11152c1486ca297e3140b3248dc6240`（= 上一轮授权基线） |
| 基线父提交 | `d77043475e9445fd932bcc41731447206ba21bca` |
| 基线 CI | Run `48814748933`（completed / success，三 Job success） |
| 事实校正基线 HEAD（R1） | `55db4737464d2d592ff34efb99e86aefdad3c9d9`（= 本轮授权基线，含 P1-10D 七份报告） |
| 事实校正基线 CI（R1） | Run `48818661195`（completed / success，三 Job success；对应 `55db473`） |
| 工作区 | clean（R1 开始与结束时除本目录报告外无改动） |
| P1-10C-R1 验收报告 | 存在：`docs/audits/PHASE_P1_10C_COMPETITORS_API_KEY_AUDIT/implementation/04_P1_10C_R1_FINAL_ACCEPTANCE_REPORT.md` |
| 本轮修改业务代码/测试/模型/迁移/前端 | **无**（`git diff --stat` 仅本目录 md） |
| 运行写入型验证 | **无**（仅源码静态分析与既有测试阅读） |
| R1 修改的报告文件 | `01`、`03`、`04`、`05`、`06`、`07`（`02` 经复核事实无误，未改动） |
| 本轮修正的确定事实错误 | HTTP 200 → **202**（T3/T3b/T4 及攻击矩阵 A1/A12） |
| 报告提交 | 仅审计报告（见 `07_…EVIDENCE_INDEX.md`） |

---

## 6. 审计结论

`t_content_generate` **不能**严格依据可信身份与 Topic 真实品牌归属执行内容生成：

- 它确实按 Topic 的真实品牌写资产（不会写错品牌），
- 但它**完全不校验调用方是否有权操作该品牌**，且授权缺失发生在所有写入与外部调用之前（即"根本没有授权步骤"）。

当前风险被"生产调用路径不可达"抑制，属**潜在越权缺陷**，而非已发生的数据泄露；
"不可达"仅指已检查的仓库代码与当前提交，不代表工具不可被调用。
在未修复前，任何新增 `content_generate` 调用入口都必须视为高危变更。

### 6.1 最终风险定位（供下一阶段修复授权使用）

| 编号 | 定位 | 等级与性质 |
|---|---|---|
| RISK-P1-10D-01 | 工具层资源品牌校验缺失，当前仓库生产调用路径不可达 | **潜在越权风险**（当前不可利用；接入不可信调用方后 High） |
| RISK-P1-10D-02 | 工具层缺少可信身份上下文 | **中期架构风险**（Medium） |
| RISK-P1-10D-03 | 工具级安全测试缺失 | **测试覆盖缺口**（Medium） |
| RISK-P1-10D-04 | 工具直接写入业务表，与 HTTP 路由的冲突检查（409）和状态流转（`topic.status="generating"`）不同 | **数据完整性风险**（Low） |
| RISK-P1-10D-05 | 工具层没有独立权限码绑定 | **架构授权语义问题**（Low / Informational） |

**本轮到此停止**：仅完成审计报告事实校正，不实施任何修复，等待项目负责人独立复核与另行授权。
