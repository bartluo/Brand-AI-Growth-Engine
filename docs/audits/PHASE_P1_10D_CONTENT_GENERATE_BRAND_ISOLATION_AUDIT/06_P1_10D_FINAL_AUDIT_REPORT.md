# P1-10D 最终审计报告

**任务编号：** `PHASE-P1-10D-AGENT-CONTENT-GENERATE-BRAND-ISOLATION-AUDIT-001`
**审计基线 HEAD：** `41b295efe11152c1486ca297e3140b3248dc6240`
**审计性质：** 只读审计（未修改业务代码、测试、模型、迁移、前端）
**审计日期：** 2026-12-11（Asia/Shanghai）

---

## 1. 结论摘要

1. `t_content_generate`（`backend/app/growth/tools.py:200-216`）**不读取 `payload["brand_id"]`**，
   也不比较 `topic.brand_id`，因此**没有资源级品牌授权**。
2. 该工具**当前不可达**：不在任何 Agent 模式计划（`orchestrator.py:50-77`）、不在
   `ACTION_TO_TOOL`（`executor.py:105-111`）、无 HTTP 路由调用、无后台任务调用。
   因此**未发现已证实可利用的跨品牌/跨组织越权路径**。
3. 风险性质为**工具层防御纵深缺失（潜在越权）**：一旦新增计划步骤、任务动作或通用工具执行入口，
   即可直接形成"受害者品牌下写入资产 + 读取其知识库 + 消耗其模型额度"。
4. 现有测试对 HTTP 路由（`test_p1_06`，8 项）与队列任务（`test_p1_10f` T25）覆盖充分，
   对 `t_content_generate` 工具本身**零覆盖**。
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
| **严重性** | **High（潜在）**：防御纵深缺陷；当前不可达，故不构成已证实漏洞 |
| **位置** | `backend/app/growth/tools.py:200-216`（函数体）；`tools.py:55`（声明）；`tools.py:86-91`（仅校验存在性） |
| **调用链** | 无生产调用方。设计链：`call_tool`（`tools.py:394`）→ `t_content_generate` → `db.get(ContentTopic, topic_id)`（L202）→ `ContentAsset(brand_id=topic.brand_id)`（L205-213）→ `commit`（L215）→ `generate_asset_for_topic`（L216）→ embedding（`pipeline.py:69-74`）→ LLM（`pipeline.py:85`）→ 回写资产 + `ContentVersion`（`pipeline.py:97-109`） |
| **攻击前提** | 存在任一可传入任意 `topic_id` 的调用方（当前不存在）；调用方身份对目标品牌无权限 |
| **攻击步骤** | ① 取得 Brand A 的合法 Key/JWT；② 以 `{"brand_id": A, "topic_id": <A2 或 B 的 topic>}` 调用工具；③ 工具按 Topic 真实品牌写入资产并触发生成 |
| **可观察结果** | 受害者品牌下新增 `ContentAsset`（`generation_meta.triggered_by="agent"`）、新增 `ContentVersion`、外部 LLM 与 embedding 调用各 1 次 |
| **现有防线** | HTTP 路由 `content.py:93` 的 `assert_brand_access`；Worker 三层再授权（`queue.py:349-452`）；`BrandAccessMiddleware` |
| **防线为何不足** | 上述防线只作用于 HTTP/队列路径，`call_tool` 直接调用时全部绕过；工具内部无任何品牌比较 |
| **测试证据** | 工具层无测试；HTTP 层由 `test_p1_06` T1/T2（L213/L237）证明路由已拒绝 |
| **修复建议** | 见 `05_…REMEDIATION_DESIGN.md` R1：写入前 `_verify_resource_brand("content_generate", topic.brand_id, payload.get("brand_id"))` |
| **修复是否需改 Worker/模型/迁移/契约** | **均不需要**；仅改 `tools.py` 单函数 + 新增测试 |
| **不确定性/证据缺口** | 无法通过运行时验证"跨品牌生成"（会写业务数据，本轮禁止）；结论基于静态数据流 + 现有测试对照；若存在未检索到的动态调用（如反射/插件加载），可达性判断需修正 |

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
| **位置** | `backend/tests/`（全仓 `content_generate` 仅 3 个文件出现：`tools.py` 7 次、`security_audit/test_p1_05_attack_surface.py` 2 次、`test_growth_priority.py` 1 次） |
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
| **测试证据** | 无工具级测试；`test_p1_06` T6（L364）仅证明路由 409 |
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

## 4. 攻击矩阵结论

完整矩阵见 `04_…ATTACK_MATRIX_AND_TEST_GAPS.md` §1。

- 工具层：A2/A3/A4/A5/A14/A15 **静态推演全部失败**（放行且产生副作用）。
- HTTP 层：A1-A12 均有既有测试证明符合预期。
- 可达性：**A2-A5、A14-A15 目前无触发入口**，故不升级为"已证实漏洞"。

---

## 5. 审计过程与自检

| 项 | 结果 |
|---|---|
| 基线 HEAD | `41b295efe11152c1486ca297e3140b3248dc6240`（= 授权基线） |
| 基线父提交 | `d77043475e9445fd932bcc41731447206ba21bca` |
| 工作区 | clean（审计开始与结束时均无业务改动） |
| 基线 CI | Run `48814748933`（completed / success，三 Job success） |
| P1-10C-R1 验收报告 | 存在：`docs/audits/PHASE_P1_10C_COMPETITORS_API_KEY_AUDIT/implementation/04_P1_10C_R1_FINAL_ACCEPTANCE_REPORT.md` |
| 修改业务代码/测试/模型/迁移/前端 | **无** |
| 运行写入型验证 | **无**（仅源码静态分析与既有测试阅读） |
| 报告提交 | 仅 7 份报告（见 `07_…EVIDENCE_INDEX.md`） |

---

## 6. 审计结论

`t_content_generate` **不能**严格依据可信身份与 Topic 真实品牌归属执行内容生成：

- 它确实按 Topic 的真实品牌写资产（不会写错品牌），
- 但它**完全不校验调用方是否有权操作该品牌**，且授权缺失发生在所有写入与外部调用之前（即"根本没有授权步骤"）。

当前风险被"无调用路径"抑制，属**潜在高危缺陷**，而非已发生的数据泄露。
在未修复前，任何新增 `content_generate` 调用入口都必须视为高危变更。

**本轮到此停止，等待项目负责人独立复核与另行授权。**
