# P1-10D 证据索引

**审计基线 HEAD：** `41b295efe11152c1486ca297e3140b3248dc6240`
**事实校正基线（R1）：** `55db4737464d2d592ff34efb99e86aefdad3c9d9`
**性质：** 只读审计（仅新增/校正本目录 7 份文档，无业务代码/测试/模型/迁移/前端改动）

> **R1 校正说明：** 本索引已补充 HTTP 状态码证据（合法生成 **202**，非 200）、
> `_parse_uuid` 的 `logging` 未导入证据，以及 `call_tool` 全部调用点清单。

---

## 1. 基线与提交

| 项目 | 值 |
|---|---|
| 审计基线 HEAD | `41b295efe11152c1486ca297e3140b3248dc6240` |
| 父提交 | `d77043475e9445fd932bcc41731447206ba21bca` |
| 基线 CI Run | `48814748933`（completed / success；Frontend / Database / Backend 三 Job success） |
| 事实校正基线 HEAD（R1） | `55db4737464d2d592ff34efb99e86aefdad3c9d9` |
| 事实校正基线 CI（R1） | `48818661195`（completed / success；对应 `55db473`，三 Job success） |
| 工作区状态 | clean（`git status --porcelain` 为空） |
| P1-10C-R1 验收报告 | `docs/audits/PHASE_P1_10C_COMPETITORS_API_KEY_AUDIT/implementation/04_P1_10C_R1_FINAL_ACCEPTANCE_REPORT.md`（存在） |
| 报告提交 SHA | 由推送后的交付回报记录（文件无法包含自身提交 SHA） |
| 报告提交 CI Run | 由推送后的交付回报记录 |

审计开始时间：2026-12-11（Asia/Shanghai）；R1 校正时间：2026-12-12（Asia/Shanghai）。

---

## 2. 只读检查命令

| 命令 | 用途 | 结果 |
|---|---|---|
| `git rev-parse HEAD` | 确认审计基线 | `41b295e…` |
| `git rev-parse HEAD`（R1） | 确认事实校正基线 | `55db4737464d2d592ff34efb99e86aefdad3c9d9` |
| `git status --porcelain` | 工作区干净 | 空（审计与 R1 开始时均为空） |
| `gh run list --limit 3 --json …` | 基线 CI | Run `48814748933` success（`41b295e`）；Run `48818661195` success（`55db473`） |
| `git diff --check`（R1） | 空白/冲突检查 | 无空白错误；仅 Git 的 LF→CRLF 提示 |
| `git diff --stat`（R1） | 变更范围 | 仅本目录 6 份 md：`271 insertions(+), 94 deletions(-)`；无业务代码/测试/模型/迁移/前端 |

R1 全文检索（只读）：`content_generate` / `t_content_generate` / `call_tool(` 于 `backend/`；
`200|202|403|404|409` 于本目录 7 份报告；`content_generate` 于 `backend/tests/`。

未执行任何会写入业务数据的验证（未调用生成接口、未运行写入型脚本）。

---

## 3. 源码证据索引

| 主题 | 文件:行 | 内容 |
|---|---|---|
| 工具声明 | `backend/app/growth/tools.py:55` | `content_generate` 必填 `brand_id`/`topic_id`，`requires_approval=False` |
| 参数校验 | `backend/app/growth/tools.py:86-91` | 仅校验存在性，不校验关系 |
| UUID 归一 | `backend/app/growth/tools.py:94-101` | `_parse_uuid(value, label, entity_label)`；**L99 引用未导入的 `logging`**（导入区 L9-14 无 `import logging`）→ 非法 UUID 路径抛 `NameError`，被 `call_tool` 兜底 |
| 资源品牌断言 | `backend/app/growth/tools.py:104-117` | `_verify_resource_brand(resource_brand_id, expected_brand_id, entity_label, tool)`；任一为 `None` 时**不拒绝**（L111-113） |
| **目标函数** | `backend/app/growth/tools.py:200-216` | `t_content_generate`：无品牌断言、直接写资产（L206 取 `topic.brand_id`）、L213 commit、L215 同步生成 |
| 工具分发 | `backend/app/growth/tools.py:394-404` | `call_tool(name, payload)`，无身份参数；L401-404 统一异常兜底 |
| **`call_tool` 全部调用点** | `orchestrator.py:25`、`orchestrator.py:82`（固定 `brand_scan`）、`executor.py:81` | 3 处，均不传 `content_generate` |
| Agent 计划 | `backend/app/growth/orchestrator.py:50-77` | 四模式工具序列，均无 `content_generate` |
| Agent 入口 | `backend/app/growth/orchestrator.py:39-48` | 仅接收 `run_id`，品牌从 DB 读取 |
| 任务执行器映射 | `backend/app/growth/executor.py:105-111` | `ACTION_TO_TOOL`，无 `content_generate` |
| 任务 payload 构造 | `backend/app/growth/executor.py:80-81` | `{"brand_id": task.brand_id, **action_payload}` |
| 入队 source 推导 | `backend/app/worker/queue.py:46-77` | API Key 必须有 `api_key_id` |
| 入队参数 | `backend/app/worker/queue.py:79-106` | `brand_id/source/user_id/api_key_id/role_code/scoped_brand_ids` |
| 入队品牌授权 | `backend/app/worker/queue.py:109-121` | `ctx.can_access_brand` |
| 内容任务入队 | `backend/app/worker/queue.py:221-249` | `enqueue_content_generation` |
| Agent 入队 | `backend/app/worker/queue.py:252-283` | `enqueue_agent_run` |
| 参数校验 | `backend/app/worker/queue.py:285-338` | 字段/UUID/source 白名单 |
| **Worker Key 再授权** | `backend/app/worker/queue.py:349-414` | 重新查库校验 status/过期/scope |
| **实体品牌一致性** | `backend/app/worker/queue.py:417-452` | 实体品牌 ≠ 参数品牌 → 拒绝 |
| 内容任务执行 | `backend/app/worker/queue.py:563-596` | `generate_content_asset` |
| Agent 任务执行 | `backend/app/worker/queue.py:599-633` | `run_growth_agent` → `run_agent(run_id)` |
| HTTP 内容生成 | `backend/app/routers/content.py:84-122` | **`status_code=202`（L84）**、权限码 L85、品牌断言 L93、冲突检查 L94-101、状态 L119-120、入队 L121 |
| 生成管道 | `backend/app/content_factory/pipeline.py:56-110` | 上下文 L69-74、LLM L85、回写 L97-108、快照 L109 |
| 品牌上下文检索 | `backend/app/content_factory/context.py` | 以 `brand_id` 为作用域检索知识/事实/产品 |
| 模型 | `backend/app/models/content.py:14-49`（Topic）、`52-93`（Asset）、`96-…`（Version） | Topic/Asset `brand_id` NOT NULL FK；Version 仅 `asset_id` |
| 认证中间件 | `backend/app/auth/middleware.py` | JWT/API Key 归一 + 三层 `brand_id` 提取 |
| API Key 上下文 | `backend/app/auth/api_key_service.py:107-134`、`140` | `brand_ids`/`permission_codes` 来源 |
| 端点级品牌守卫 | `backend/app/auth/resource_guard.py:26-48` | `assert_brand_access` |

---

## 4. 测试证据索引

| 文件 | 数量 | 覆盖对象 | 与 `content_generate` 关系 |
|---|---|---|---|
| `backend/tests/test_p1_06_content_generate_isolation.py` | 8（L213-380） | HTTP `POST /content/assets/generate` | 不覆盖工具函数。真实断言：**202**（T3 L267、T3b L291、T4 L310）、**403**（T1 L226、T2 L249、T4b L338）、**404**（T5 L355）、**409**（T6 L380）；文件内无 `== 200` 生成断言 |
| `backend/tests/test_p1_10b_agent_tool_brand_isolation.py` | 24（L421-805） | `content_validate` / `task_execute` / `growth_strategies` | **不含** `content_generate` |
| `backend/tests/test_p1_10f_api_key_worker_authorization.py` | 21（含 L853 `_api_key_task_e2e`、L927 T25） | 队列任务撤销/篡改/scope | 覆盖 `generate_content_asset`，不覆盖工具 |
| `backend/tests/test_p1_10c_competitor_api_key_isolation.py` | 18（T-17） | Agent `AUDIT` 撤销后 Worker 拒绝 | 间接：Agent 链路身份 |
| `backend/tests/test_stage16_1_api_key_security.py` | 13（L184-198 权限交集） | API Key 认证/权限 | 仅 HTTP |
| `backend/tests/test_growth_priority.py` | — | 工具注册名断言 | 仅存在性 |

---

## 5. 风险到证据映射

| 风险 | 关键证据 |
|---|---|
| RISK-P1-10D-01（无资源品牌断言；当前生产调用路径不可达） | 缺失证据：`tools.py:200-216`（全文无 `payload["brand_id"]` 引用、无 `_verify_resource_brand` 调用）；对照模式：`tools.py:104-117`；不可达证据：`call_tool` 仅 3 个调用点（`orchestrator.py:25`、`orchestrator.py:82`、`executor.py:81`）且均不传该工具；HTTP 层已拒绝：`test_p1_06` T1 L226 / T2 L249（`== 403`），合法路径 202：T3 L267 / T3b L291 / T4 L310 |
| RISK-P1-10D-02（工具无身份上下文） | `tools.py:394`；`orchestrator.py:39-48`；`executor.py:80-81`；`queue.py:79-106`、`349-452` |
| RISK-P1-10D-03（测试零覆盖） | 全仓检索：`content_generate` 仅出现于 `tools.py`（5 行：L55/200/204/216/378）、`security_audit/test_p1_05_attack_surface.py`（2）、`test_growth_priority.py`（1） |
| RISK-P1-10D-04（直接写业务表/行为不一致） | `tools.py:205-215` vs `content.py:94-101`、`119-120`；冲突语义由 `test_p1_06` T6（断言 L380 `== 409`）覆盖，仅限 HTTP |
| RISK-P1-10D-05（无权限码绑定） | `tools.py:55`、`tools.py:394` vs `content.py:85`（`require_permission("content.edit")`） |
| 实施前置问题（非风险项） | `tools.py:94-101`：L99 引用未导入的 `logging`（导入区 L9-14），非法 UUID 路径抛 `NameError`；不影响当前 `t_content_generate`（L202 直接用 `uuid.UUID()`） |

---

## 6. 报告清单

| 文件 | 内容 |
|---|---|
| `01_P1_10D_CONTENT_GENERATE_ATTACK_SURFACE.md` | 入口清单、可达性、副作用 |
| `02_P1_10D_IDENTITY_AND_EXECUTION_CHAIN.md` | 三类身份、四层授权、参数传递 |
| `03_P1_10D_TOPIC_RESOURCE_OWNERSHIP.md` | Topic 归属逐项核查、副作用顺序 |
| `04_P1_10D_ATTACK_MATRIX_AND_TEST_GAPS.md` | A1-A15、现有测试断言、缺口 G1-G6 |
| `05_P1_10D_REMEDIATION_DESIGN.md` | 修复设计（未实施） |
| `06_P1_10D_FINAL_AUDIT_REPORT.md` | 风险清单与结论 |
| `07_P1_10D_EVIDENCE_INDEX.md` | 本文件 |

**R1 校正范围：** `01`（可达性四层区分）、`03`（HTTP 路由 202 与冲突条件）、`04`（状态码 200→202、
断言行号）、`05`（`_verify_resource_brand` 真实签名、授权原则、`_parse_uuid` 前置问题）、
`06`（风险三维定性、已证实/尚未证实、最终风险定位）、`07`（本文件）。
`02_P1_10D_IDENTITY_AND_EXECUTION_CHAIN.md` 经逐项复核事实无误，**未改动**。
