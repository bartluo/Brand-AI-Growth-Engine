# P4-M18 自动化规则仿真与安全发布 交付报告

- 项目：Brand AI Growth Engine
- 阶段：P4-M18 Automation Rule Simulation & Safe Release
- 状态：**R1 定点修复已完成并推送，等待负责人基于远程仓库实际提交与 CI 结果进行阶段关闭**
- 授权基线 SHA：`60be0a903725a00700e65b608290ba07e1e3f43f`（P4-M17 最终报告提交，master HEAD）
- 功能提交 SHA：`a7e9d012baba9ac884d4a7f31783fb9b79ec273e`（提交 A，见第 10 节）
- 报告提交 SHA：`6e00b01887173da92fde15edbf6c8217cb536ee0`（提交 B，见第 10 节；其后仅有一次报告 SHA 回填提交，代码不变）
- R1 修复提交 SHA：`242f3c4c04d77553b47fcfb9328080f578d6ff42`（提交 F，见第 10 节）；R1 详细说明见第 6A 节，CI Run `49820889262` 三 Job 全绿；本报告 R1 回填提交 `5414f95`，CI Run `49822536048` 三 Job 全绿

---

## 1. 目标回顾

让运营人员在启用自动化规则之前，能够使用真实规则配置与真实业务数据执行只读仿真，了解规则是否匹配、会触发什么动作、预计产生什么影响，以及是否存在安全风险。仿真不得产生真实业务副作用。通过仿真、风险检查和人工确认，形成安全的规则启用流程。

本阶段重点解决：
1. 规则正式启用前无法充分验证。
2. 规则条件错误导致意外匹配。
3. 规则动作配置不合理。
4. 无法预估规则启用后可能创建多少任务。
5. 规则版本变更后缺乏上线前验证。
6. 规则启用过程缺少明确验证记录。

---

## 2. 复用 M17 既有机制（未重写）

直接复用 M17 的既有能力，未重新实现自动化规则引擎：
- 规则表 `growth_automation_rules`、追加式版本快照 `growth_automation_rule_versions`。
- 事件 Outbox `growth_automation_events`、运行实例 `growth_automation_runs`、动作回执 `growth_automation_action_receipts`。
- 暂停 `GrowthAutomationPause`（global / brand / rule 三级作用域 + scope_id）。
- 动作白名单（17 种事件类型、5 种动作、4 种前置条件）、品牌隔离、RBAC 权限体系。

M18 在 M17 之上**新增**仿真、风险检查、安全发布三层能力，未改动 M17 的规则生命周期（`draft/active/paused/disabled` 状态机保持不变）。

---

## 3. M18-01 规则只读仿真引擎

新增统一匹配口径模块 `backend/app/growth_automation/rulespec.py`（纯函数），作为**唯一**的匹配判定实现，仿真与真实执行共用，消除两套口径。

`backend/app/growth_automation/simulation.py` 提供只读仿真服务：
- 输入：`brand_id`、`rule_id`、`rule_version`、`window_start`、`window_end`、`samples`（事件样本数组）。
- 仿真必须使用**指定版本的规则快照**（`load_version_snapshot` 读取 `growth_automation_rule_versions` 固化的 `snapshot`），仿真期间绝不回退读取当前规则。
- 逐样本检查：事件类型 → 生效窗口 → 结构化 `trigger_conditions` → 规则生命周期状态（取数据库当前 `rule.status`，见第 6A 节 R1 修复）→ 暂停（global / brand / rule）→ 动作白名单 → 动作参数 schema → 前置条件。
- 产出：`matched` / `reason_code` / `reason` / `checks` / `planned_action` / `expected_task_count`，以及汇总 `matched_count` / `unmatched_count` / `expected_action_count` / `expected_task_count` / `risk_level` / `risk_reasons`。
- 未匹配给出明确原因码（`EVENT_TYPE_MISMATCH`、`PAYLOAD_EQUALS_MISMATCH`、`PRECONDITION_NOT_SATISFIED`、`ACTION_PARAMS_INVALID` 等）。
- 安全边界（模块级硬约束）：不创建 `GrowthExecutionTask`、不修改 `GrowthExecutionPlan`、不创建 `GrowthAutomationRun`、不写真实动作回执、不发外部消息、不发布内容、不改预算、不扣款、不投放广告；**不调用任何真实动作执行器**（不 import `actions.execute_action`）；仿真记录独立存储。

### 仿真记录独立存储

- 仿真运行实例：`growth_automation_simulations`。
- 仿真结果明细：`growth_automation_simulation_results`。
- 仿真记录带 `is_simulation: true`、`side_effects: "none"` 标记，与真实运行实例和动作回执完全隔离，不会被误认为真实执行结果。

---

## 4. M18-02 仿真记录与结果明细

新增正式 Alembic 迁移 `0025_growth_automation_simulation_and_release.py`（revision `0025`，down_revision `0024`），仅新增三张表：

| 表 | 说明 |
| --- | --- |
| `growth_automation_simulations` | 仿真运行实例（`brand_id`、`rule_id`、`rule_version`、`rule_snapshot`、`input_snapshot`、`simulation_status`、`failure_reason`、`sample_count`、`matched_count`、`unmatched_count`、`expected_action_count`、`expected_task_count`、`risk_level`、`risk_reasons`、`started_at`、`finished_at`、`created_by`、`created_at`） |
| `growth_automation_simulation_results` | 仿真结果明细（`simulation_id`、`sample_index`、`event_snapshot`、`matched`、`reason_code`、`reason`、`checks`、`planned_action`、`expected_task_count`） |
| `growth_automation_rule_releases` | 安全发布记录（`rule_id`、`rule_version`、`simulation_id`、`simulation_rule_version`、`risk_level`、`risk_reasons`、`from_status`、`to_status`、`authorized`、`authorization_note`、`release_status`、`pause_snapshot`、`released_by`、`created_at`） |

约束满足：
1. 品牌隔离：所有查询均带 `brand_id` 过滤，跨品牌返回 403。
2. 仿真结果保留当时的规则版本快照（`rule_snapshot` JSONB 固化）。
3. 规则后续更新不改变历史仿真结果（历史快照独立存储）。
4. 仿真失败记录明确失败原因（`failure_reason`）。
5. 仿真结果带 `is_simulation` 标记，不被误认为真实执行结果。
6. 仿真过程不调用真实动作执行器（模块级硬约束）。

---

## 5. M18-03 规则风险检查

`backend/app/growth_automation/risk.py` 实现 `check_rule(db, rule, snapshot, pause, simulation_stats)`，返回 `rule_id` / `brand_id` / `rule_version` / `current_version` / `risk_level` / `blocking` / `findings[]` / `reasons[]` / `suggestions[]` / `pause` / `recent_failures` / `checked_at`。

风险检查项（每条给出 `code`、`level`、`reason`、`suggestion`、`scope`、`detail`）：

| 风险码 | 等级 | 说明 |
| --- | --- | --- |
| `INVALID_EVENT_TYPE` | critical | 规则事件类型非法 |
| `INVALID_ACTION_TYPE` | critical | 动作类型非法 |
| `ACTION_PARAMS_INVALID` | high | 动作参数不完整 / 不满足 schema |
| `EMPTY_CONDITIONS` | high | 空匹配条件 |
| `TOO_BROAD_CONDITIONS` | medium | 过宽匹配条件 |
| `HIGH_FREQUENCY_TRIGGER` | high/medium | 不合理的高频触发 |
| `NO_PRECONDITION_FOR_HIGH_IMPACT` | high | 缺少前置条件的高影响动作 |
| `DUPLICATE_TASK_RISK` | medium | 可能重复创建相同类型任务 |
| `TASK_GROUP_WITHOUT_PRECONDITION` | medium | 任务组动作缺少前置条件 |
| `VERSION_MISMATCH` | high | 检查版本与当前规则版本不一致 |
| `GLOBAL_PAUSE_ACTIVE` | critical | 全局暂停生效 |
| `BRAND_PAUSE_ACTIVE` | high | 品牌暂停生效 |
| `RULE_PAUSE_ACTIVE` | medium | 规则暂停生效 |
| `RECENT_RUN_FAILURES` | high | 近 24h 同规则 ≥3 次失败 |
| `RECENT_EVENT_FAILURES` | medium | 近 24h 品牌+事件 ≥5 次失败 |
| `LARGE_TASK_VOLUME` / `MEDIUM_TASK_VOLUME` | high/medium | 预计创建任务数过多 |
| `NO_RISK_FOUND` | low | 未发现风险项 |

风险等级：`low` / `medium` / `high` / `critical`。风险检查只提供建议，不修改规则。

---

## 6. M18-04 规则安全发布流程

`backend/app/growth_automation/release.py` 实现：
- `evaluate_release(db, auth, rule_id)`：返回 `can_release` / `blocking[]` / `risk_level` / `risk_findings` / `pause` / `latest_valid_simulation` / `authorized` / `checked_at`。
- `publish_rule(db, auth, rule_id, payload)`：强制人工授权（`authorized=true` + `authorization_note` 至少 2 字），执行发布闸门。

发布闸门（全部在后端强制，禁止绕过）：
- 无 `content.publish` 权限 → 403 `RELEASE_FORBIDDEN`。
- 未授权（`authorized` 非真）→ 403 `RELEASE_NOT_AUTHORIZED`。
- 授权说明缺失 → 422 `AUTHORIZATION_NOTE_REQUIRED`。
- 规则当前版本变化 → 409 `RULE_VERSION_CHANGED`。
- 仿真记录不存在 / 未完成 → 404 `SIMULATION_NOT_FOUND` / 409 `SIMULATION_REQUIRED` / `SIMULATION_NOT_COMPLETED`。
- 仿真版本与当前规则版本不一致 → 409 `SIMULATION_VERSION_MISMATCH`。
- 仿真快照与规则快照不一致（仿真过期）→ 409 `SIMULATION_STALE`。
- 仿真风险或当前风险 ≥ high → 409 `RELEASE_RISK_BLOCKED`。

发布行为：
- 已暂停规则 → 发布后仍保持 paused（不自动解除暂停）。
- 已禁用规则 → 保持 disabled。
- 已启用规则 → 保持 active（记录状态转换用于审计）。
- 发布记录保留规则版本、仿真记录（`simulation_id` / `simulation_rule_version`）、操作者（`released_by`）、暂停快照（`pause_snapshot`）、授权说明（`authorization_note`）。
- 旧版本仿真不能作为新版本发布凭据（`latest_valid_simulation` 只取当前版本且 completed）。
- 全局 / 品牌暂停优先级最高，任何发布都无法解除。

未破坏 M17 规则生命周期（状态机保持 `draft/active/paused/disabled`，无新增状态），旧数据完全兼容（0025 迁移只新增表，不改既有表）。

---

## 6A. P4-M18-R1 规则仿真生命周期状态判断修复

### 6A.1 问题

`simulation.simulate_sample()` 曾使用 `active_status = str(snapshot.get("status") or rule_status or "")`，使**历史规则版本快照中的 `status`** 优先于数据库当前 `rule.status`。规则状态属于当前生命周期状态，不应由历史快照决定；同时原实现要求 `status == "active"` 才继续判定，导致 `draft` 规则无法完成「draft → 仿真 → 风险检查 → 人工发布」链路。

### 6A.2 修复

- **配置快照与生命周期状态分离**：`trigger_conditions`、`action_type`、`action_params`、`precondition`、生效窗口等配置继续取自指定版本固化快照；当前生命周期状态一律取数据库 `rule.status`，历史快照中的 `status` 仅作为历史记录随 `checks.rule_status.snapshot_status` 展示，不参与判定。未修改任何历史版本快照数据。
- **新增 `_lifecycle_state()`**：`active` → `mode=active`（当前可执行）；`draft` → `mode=candidate`（候选仿真，条件满足但当前不可执行，发布后预计触发）；`paused` / `disabled` → `mode=blocked`（不显示为正常可执行）。
- **draft 候选仿真语义**：使用指定版本配置评估事件条件、动作白名单、参数、前置条件与预计动作；样本判定为 `matched=false` + `reason_code=CANDIDATE_ONLY`，明确「条件匹配但当前不会执行」；`expected_task_count=0`、`projected_task_count` 给出发布后预计任务数；不创建运行实例、任务或回执。
- **结果字段区分**：每条样本 `checks.rule_status` 含 `status`（当前状态）、`snapshot_status`（历史快照值）、`status_source="rule.status"`、`mode`、`executable_now`、`expected_after_publish`；仿真汇总新增 `lifecycle_mode` / `lifecycle_status` / `candidate_matched_count` / `projected_task_count` / `executable_now` / `candidate_only` / `lifecycle_note`。明确区分「条件是否匹配」「当前是否允许执行」「发布后是否预计触发」。
- **M17 真实执行语义不变**：`matching.match_rules()` 仍以 SQL 过滤 `status == "active"`，`draft` 永不进入真实执行；未修改 `dispatcher.py`、事件匹配与动作执行安全边界；暂停优先级仍为 global > brand > rule。

### 6A.3 迁移

新增 `backend/alembic/versions/0026_growth_automation_simulation_lifecycle.py`（revision `0026`，down_revision `0025`），仅给 `growth_automation_simulations` 增加 `lifecycle_mode`、`lifecycle_status`、`candidate_matched_count`、`projected_task_count` 四列并按规则当前状态回填历史记录；`downgrade` 完整回滚。不改动 M17 任何既有表结构。

### 6A.4 前端

`GrowthAutomationPanel.tsx` 仿真列表新增「规则状态（候选）」「候选命中」列，仿真详情新增规则状态、当前可执行、候选命中、发布后预计任务、生命周期说明与候选仿真警示；仿真完成提示对候选模式给出「规则未发布，当前不会真实执行」说明；新增 `CANDIDATE_ONLY` 原因码中文标签。

### 6A.5 R1 专项测试

`backend/tests/test_p4_m18_automation_simulation.py::TestR1Lifecycle`，13 项，全部基于真实数据库读写：

| 编号 | 用例 | 覆盖点 |
| --- | --- | --- |
| r1_01 | draft 候选仿真 | 候选模式、`CANDIDATE_ONLY`、候选命中与发布后预计任务 |
| r1_02 | draft 不创建运行实例 | 真实 DB 计数前后一致（runs / receipts / events） |
| r1_03 | draft 不创建执行任务 | 真实 DB 任务数与 `external_reference` 校验 |
| r1_04 | draft 可通过发布前验证 | `evaluate_release.can_release=true` 并人工发布 draft→active |
| r1_05 | 版本变化后旧仿真失效 | `SIMULATION_REQUIRED`、旧仿真发布被拒 |
| r1_06 | active 仿真 | `mode=active`、当前可执行、预计任务 1 |
| r1_07 | active→paused | 反映暂停、`RULE_NOT_ACTIVE` |
| r1_08 | active→disabled | 反映禁用、`RULE_NOT_ACTIVE` |
| r1_09 | 旧快照 status 不覆盖当前状态 | v1 快照 `status=active` 而规则已 paused，仿真仍判暂停 |
| r1_10 | 全局暂停阻止执行 | 仿真 `GLOBALLY_PAUSED`，真实运行实例为 0 |
| r1_11 | draft 不能触发真实执行 | `match_rules` 不含 draft 规则，运行实例为 0 |
| r1_12 | draft + 规则暂停 | 暂停优先于候选仿真，`RULE_PAUSED` |
| r1_13 | M17 真实执行仅取 active | draft 被排除、active 被命中 |

前端新增 1 项 Vitest 用例（draft 候选仿真展示候选标记、候选命中、发布后预计任务与当前不可执行）。

### 6A.6 R1 验证结果

| 验证项 | 结果 |
| --- | --- |
| M18 专项（40 + 13） | 53 passed |
| M17 回归 | 54 passed |
| 后端全量 | 949 passed, 0 failed, 0 error, 3 skipped |
| Alembic 单 head | `0026` 唯一 |
| `downgrade 0025` → `upgrade head` 往返 | 成功 |
| 前端 tsc / Vitest / next build | 本地未执行（无 Node.js），由 CI `Frontend Checks` 验证 |

---

## 7. M18-05 仿真与发布 API

统一前缀 `/api/v1/growth-automation`，在既有 router 上新增 7 个端点，无重复注册：

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/rules/{rule_id}/simulate` | EDIT | 执行只读仿真 |
| GET | `/simulations` | VIEW | 仿真记录列表（品牌隔离） |
| GET | `/simulations/{simulation_id}` | VIEW | 仿真详情（品牌隔离） |
| GET | `/rules/{rule_id}/risk-check` | VIEW | 静态风险检查 |
| POST | `/rules/{rule_id}/validate-release` | ADMIN | 发布前校验 |
| POST | `/rules/{rule_id}/publish` | ADMIN | 人工授权发布 |
| GET | `/rules/{rule_id}/release-history` | VIEW | 发布历史（品牌隔离） |

安全属性：
- 全部使用现有 `AuthContext` 与 RBAC 权限体系（`content.view` / `content.edit` / `content.publish`）。
- 全部执行品牌访问校验，跨品牌请求返回 403。
- 未认证请求返回 401（dev 环境 `rbac_strict=False` 时匿名放行为既有行为，测试通过临时置 True 验证 401）。
- 非法状态转换返回明确错误码（`SIMULATION_VERSION_MISMATCH`、`RELEASE_RISK_BLOCKED` 等）。
- 权限检查在后端强制执行，不依赖前端隐藏按钮。

---

## 8. M18-06 前端规则仿真与发布工作台

扩展既有 `/growth-automation` 页面（`frontend/src/app/growth-automation/GrowthAutomationPanel.tsx`），未新建重复入口。新增 3 个标签页（原 7 个 → 10 个）：

| 标签 | 功能区域 |
| --- | --- |
| 规则仿真 | 选择规则 / 版本、设置仿真时间范围、执行仿真、展示匹配与未匹配结果、仿真详情（事件样本、匹配条件、前置条件、预计动作、预计任务数、未匹配原因）、仿真历史 |
| 风险检查 | 风险等级、风险原因、影响范围、修复建议、暂停状态、近 24h 失败统计 |
| 安全发布与历史 | 当前规则版本、最近一次有效仿真版本、风险检查结果、发布条件（阻塞原因）、人工发布确认、历史发布记录 |

另在「规则详情与版本」页新增「仿真此规则」「风险检查」「安全发布」快捷入口。

所有数据来自真实 API（`simulate` / `simulations` / `simulations/{id}` / `risk-check` / `validate-release` / `publish` / `release-history`），无 Mock 数据。页面处理 loading / empty / error / 403 / 权限不足状态（只读角色 `analyst` 看不到发布操作，但仍由后端强制鉴权）。

---

## 9. 安全边界核查（本阶段未违反）

1. ✅ 不自动投放广告、不自动扣款、不自动修改预算。
2. ✅ 不自动批准 GrowthDecision、不自动批准内容。
3. ✅ 不绕过 M08 审核、M10 排期、M07 发布权限。
4. ✅ 不执行用户提供的 Python / SQL / Shell 或任意代码。
5. ✅ 仿真不调用真实动作执行器。
6. ✅ 不跨品牌读取仿真数据。
7. ✅ 仿真结果不写入真实业务回执。
8. ✅ 不通过仿真操作绕过全局暂停（仿真判定含全局暂停检查；发布无法解除暂停）。

仿真为只读能力，发布为人工授权能力。

---

## 10. 提交记录

| 提交 | 内容 |
| --- | --- |
| 授权基线 | `60be0a903725a00700e65b608290ba07e1e3f43f`（P4-M17 最终报告提交，master HEAD） |
| 功能提交（A） | `a7e9d012baba9ac884d4a7f31783fb9b79ec273e` `feat(P4-M18): automation rule simulation & safe release`：统一匹配口径 rulespec、只读仿真服务、仿真/结果/发布数据模型与迁移 0025、静态风险检查、人工授权安全发布流程、7 个 API 端点、前端仿真/风险/发布工作台、M18 专项测试 40 项 |
| 报告提交（B） | `6e00b01887173da92fde15edbf6c8217cb536ee0` `docs(P4-M18): 回填 CI Run 49812748327 三 Job 全绿与修复记录`：本交付报告，记录授权基线、功能提交、迁移版本、文件清单、API 清单、前端清单、测试结果与 CI 结果 |
| 前端修复（C） | `64c32dfc7ec66620856ac0d1202688ed1f3edc03` `fix(P4-M18): resolve TS2322 boolean-null on release button disabled`：修复发布按钮 `disabled` 条件返回 `null` 的 TS2322 |
| 前端修复（D） | `e049f5bf21ec3d2efee124612ba0bf2d663e2ae5` `fix(P4-M18): 修正前端 M18 测试 mock 路由顺序并对可选字段做空值保护`：修正测试 mock 中 `/rules` 通配分支抢先匹配 M18 子路由的问题；渲染区与列表赋值对可选字段做空数组兜底 |
| 前端修复（E） | `a24fabdb9121ca89f16fda23b91429bf6b37da4a` `fix(P4-M18): 发布成功后静默重校验，避免覆盖发布成功提示`：发布成功后重校验改为静默模式，成功提示不再被清空 |
| R1 修复（F） | `242f3c4c04d77553b47fcfb9328080f578d6ff42` `fix(P4-M18-R1): 规则生命周期状态改取当前 rule.status，draft 支持只读候选仿真`：分离配置快照与生命周期状态、draft 候选仿真语义、暂停/禁用准确反映、迁移 0026、13 项 R1 测试与 1 项前端用例 |

最终 master HEAD：`242f3c4c04d77553b47fcfb9328080f578d6ff42`（提交 F，R1 代码最终状态，CI Run `49820889262` 全绿）；其后仅有本报告的 R1 回填文档提交，代码与 `242f3c4` 一致。

CI 三个 Job：`Backend Tests (pytest)`、`Database Migrations (Alembic + pgvector)`、`Frontend Checks (tsc + Vitest + Next build)`。

---

## 11. 专项测试结果

### 后端 M18 专项（`backend/tests/test_p4_m18_automation_simulation.py`）

53 项（M18 原 40 项 + R1 生命周期 13 项），全部基于真实数据库读写，不使用 Mock 代替业务成功判定：

- **仿真（sim_01–sim_11）**：正常匹配 / 不匹配 / 事件类型不匹配 / 结构化条件不匹配 / 前置条件不满足 / 版本快照一致性 / 规则更新后旧仿真不变 / 仿真失败记录 / 不创建真实任务 / 不创建运行实例 / 不产生真实动作回执（真实 DB 计数前后对比验证零副作用）。
- **风险检查（risk_01–risk_10）**：非法动作类型 / 缺少必要参数 / 过宽匹配条件 / 高频触发 / 高风险与严重风险分级 / 暂停状态识别 / 近期失败识别。
- **安全发布（rel_01–rel_11）**：未仿真不得发布 / 版本不一致需重新仿真 / high-critical 不得发布 / 人工授权成功 / 未授权 403 / 跨品牌拒绝 / 暂停不得被解除 / 历史发布记录。
- **API（api_01–api_08）**：401 / 403 / 品牌隔离 / 非法状态转换错误码。

结果：**40 passed, 0 failed, 0 error, 0 skipped**。

### 后端全量（pytest，936 项）

**936 passed, 0 failed, 0 error, 3 skipped**（含 M18 40 项、M17 54 项回归，其余为既有历史套件）。

### 后端 Alembic 迁移（本机验证通过）

- 单 head：`alembic heads` → 仅 `0025`。
- 全新库升级：`alembic upgrade head`（0001 → 0025）成功。
- 降级：`alembic downgrade 0024`（0025 → 0024）成功。
- 再升级：`alembic upgrade head`（0024 → 0025）成功，`alembic current` = 0025。

### 前端测试（tsc + Vitest + Next build）

本机无 Node.js 运行环境，`tsc --noEmit`、Vitest、`next build` **未在本地执行**，由 CI 的 `Frontend Checks` Job 完成验证。前端 Vitest 已新增 M18 用例（仿真执行与结果、仿真详情、风险检查展示、发布前校验、人工授权发布、只读角色权限控制、API 403 与异常处理）。

CI 结果：Run `49812748327` 中 `Frontend Checks` 全绿，`growth-automation.page.test.tsx` 18 项全部通过，前端 Vitest 全量 490 项通过，Next.js 生产构建通过。M18 新增 7 项用例：仿真执行与展示、仿真详情明细、风险检查展示、发布前校验、人工授权发布、只读角色无发布入口、仿真接口 403 提示。

---

## 12. 新增 / 修改文件

**新增（6）**
- `backend/app/growth_automation/rulespec.py` — 统一匹配口径（纯函数）
- `backend/app/growth_automation/simulation.py` — 只读仿真服务
- `backend/app/growth_automation/risk.py` — 静态风险检查
- `backend/app/growth_automation/release.py` — 安全发布流程
- `backend/alembic/versions/0025_growth_automation_simulation_and_release.py` — 迁移 0025
- `backend/tests/test_p4_m18_automation_simulation.py` — M18 专项测试（40 项）

**修改（7）**
- `backend/app/growth_automation/schemas.py` — 条件匹配委托 `rulespec`
- `backend/app/growth_automation/dispatcher.py` — 前置条件与依赖委托 `rulespec`
- `backend/app/models/growth_automation.py` — 新增 Simulation / SimulationResult / RuleRelease 模型
- `backend/app/models/__init__.py` — 导出新模型
- `backend/app/routers/growth_automation.py` — 新增 7 个 API 端点
- `frontend/src/app/growth-automation/GrowthAutomationPanel.tsx` — 仿真 / 风险 / 发布工作台
- `frontend/src/app/growth-automation/__tests__/growth-automation.page.test.tsx` — M18 前端用例

**P4-M18-R1 新增 / 修改**
- 新增 `backend/alembic/versions/0026_growth_automation_simulation_lifecycle.py` — 迁移 0026（仿真生命周期四列 + 历史回填）
- 修改 `backend/app/growth_automation/simulation.py` — 生命周期状态改取数据库当前 `rule.status`，新增 `_lifecycle_state()` 与 draft 候选仿真分支
- 修改 `backend/app/growth_automation/rulespec.py` — 新增 `REASON_CANDIDATE_ONLY` 原因码与标签
- 修改 `backend/app/models/growth_automation.py` — `GrowthAutomationSimulation` 新增 `lifecycle_mode` / `lifecycle_status` / `candidate_matched_count` / `projected_task_count`
- 修改 `backend/tests/test_p4_m18_automation_simulation.py` — 新增 `TestR1Lifecycle` 13 项
- 修改 `frontend/src/app/growth-automation/GrowthAutomationPanel.tsx` — 仿真列表与详情展示生命周期状态、候选命中、发布后预计任务
- 修改 `frontend/src/app/growth-automation/__tests__/growth-automation.page.test.tsx` — 新增 draft 候选仿真用例

---

## 13. CI Run ID 与三个 Job 结果

> 推送 master 后由 GitHub Actions 自动触发。最终结果以仓库 Actions 页面为准。

- CI Run ID：`49812748327`（对应 master HEAD `a24fabdb9121ca89f16fda23b91429bf6b37da4a`，整体结论 `success`）
- 最终 master HEAD `5aa23cb6f56b19714a268769943e1ab7480bf47e` 的 Run `49814263237`：三 Job 同样全部 `success`（该提交仅文档回填，代码与 `a24fabd` 一致）
- `Backend Tests (pytest)`：✅ success（Job ID `153469553273` 对应本 Run；pytest 全量 `933 passed, 3 skipped`）
- `Database Migrations (Alembic + pgvector)`：✅ success（单 head 断言、全新库 upgrade head、重复 upgrade 幂等、downgrade base、再 upgrade head、最终 revision 全部通过）
- `Frontend Checks (tsc + Vitest + Next build)`：✅ success（TypeScript 类型检查、Vitest 490 项、Next.js 生产构建全部通过）

### R1 修复的 CI 结果

- CI Run ID：`49820889262`（对应 master HEAD `242f3c4c04d77553b47fcfb9328080f578d6ff42`，整体结论 `success`）
- `Backend Tests (pytest)`：✅ success（全量 pytest + JUnit 报告上传）
- `Database Migrations (Alembic + pgvector)`：✅ success（单 head 断言 `0026`、全新库 upgrade、重复 upgrade 幂等、downgrade base、再 upgrade、最终 revision 全部通过）
- `Frontend Checks (tsc + Vitest + Next build)`：✅ success（tsc 通过、Vitest 含新增「draft 候选仿真」用例通过、Next.js 生产构建通过）

### CI 修复过程（如实记录，不隐藏失败）

| Run ID | 提交 | 结果 | 失败原因与修复 |
| --- | --- | --- | --- |
| `49807431644` | `be9c7cd` | Frontend Checks 失败 | TS2322：发布按钮 `disabled` 表达式在 `releaseEval` 为 `null` 时返回 `null`。修复为 `releaseEval !== null && !releaseEval.can_release`（提交 C） |
| `49809008606` | `64c32df` | Frontend Checks 失败 | Vitest 4 项失败，`Cannot read properties of undefined (reading 'length')`。根因：测试 mock 中 `/rules` 通配分支排在 M18 子路由之前，`simulate`/`risk-check`/`validate-release`/`release-history` 被误匹配返回规则列表。修复 mock 路由顺序 + 渲染区可选字段空值兜底（提交 D） |
| `49811523674` | `e049f5b` | Frontend Checks 失败（1 项） | 仅剩「人工授权发布」用例：发布成功后调用 `runReleaseValidation()` 触发 `resetFeedback()` 清空消息，覆盖「发布成功」提示。修复为重校验静默模式（提交 E） |
| `49812748327` | `a24fabd` | **三 Job 全绿** | 最终通过 |
| `49820889262` | `242f3c4` | **三 Job 全绿** | R1 修复通过（含迁移 0026 与候选仿真前端用例） |

---

## 14. 已知未验证事项

1. **前端本地验证**：本机无 Node.js，`tsc`、Vitest、`next build` 未在本地执行。CI `Frontend Checks` 已在 Run `49812748327` 全绿（tsc 通过、Vitest 490 项通过、Next.js 生产构建通过），但「本地未执行」这一事实仍属 NOT_VERIFIED，不得写成「本地 PASS」。
2. **前端交互在真实浏览器端到端验证**：未做浏览器自动化验证，仅通过 Vitest 组件测试覆盖主要交互逻辑。
3. **仿真时间范围采集真实事件**：仿真支持从事件 Outbox 按品牌 + 事件类型 + 时间窗采集真实样本（上限 100 条），在无历史事件的新品牌上会返回 0 样本，属正常行为。
4. **发布后通知 / 审计日志外部渠道**：发布记录写入 `growth_automation_rule_releases` 表，未额外发送外部消息（符合安全边界，不自动发消息）。

---

## 15. 上线前注意事项

1. **执行 Alembic 迁移**：部署时先运行 `alembic upgrade head`（0025）。迁移只新增三张表，不改既有表，低风险。
2. **确认 CI 三 Job 全绿**：推送后以 GitHub Actions 页面为准；若 `Frontend Checks` 因 Node 环境问题失败，需定位并修复后重新推送。
3. **运营使用**：启用规则前先在「规则仿真」页用当前版本执行仿真，确认匹配与预计任务数；再在「风险检查」页确认无 high/critical 风险；最后在「安全发布与历史」页人工授权发布。
4. **发布权限**：仅 `content.publish` 权限角色可发布；只读角色（`analyst`）可查看仿真 / 风险 / 发布历史，但不可执行仿真或发布。
5. **全局 / 品牌暂停优先级**：任何发布都无法解除暂停；如需解除，走既有暂停控制流程。
6. **本报告为交付依据**：负责人应根据远程仓库实际提交与 CI 结果进行阶段关闭；本报告中的前端测试结果与 CI Run ID 以仓库 Actions 实际结果为准，不得把 NOT_VERIFIED 当作 PASS。
