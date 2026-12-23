# P4-M29 实验结果采纳与增长执行闭环 · 交付报告

## 1. 基线

- 仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 分支：`master`
- 授权基线 HEAD：`b9f2ff0ec7b6ad036940bdc602f873829dbdb4dd`
- 开工前 `git fetch origin` 结果：远程 `master` 与授权基线一致（`b9f2ff0`），无他人新提交，未覆盖任何历史提交。
- 阶段起点 Alembic 单 head：`0036`；阶段终点单 head：`0037`。
- 前置：P4-M07～P4-M27 已验收；P4-M28（含 R1/R2/R3）已验收关闭。

## 2. 目标与链路

实现「实验结果采纳与增长执行闭环」，把**经过人工复核**的实验结果接入既有 GrowthDecision / GrowthExecutionPlan / GrowthExecutionTask 体系：

```
实验结果快照 → 人工复核 → 增长决策 → 待审批执行计划 → 执行任务 → 任务证据 → 执行效果复盘
```

统计显著性不直接等于业务决策：只有人工复核结论为 `adopt` **且** 快照证据充分，才允许进入待审批执行计划；计划仍需走 M16 原有审批（`submit` / `approve`）。本阶段**不**提供自动发布、自动投放、自动调整预算的任何入口。

## 3. 功能实现

### 3.1 新增文件

| 文件 | 作用 |
| --- | --- |
| [growth_experiment_effect/service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_effect/service.py) | 闭环领域服务：可创建性评估、决策转计划、任务证据绑定、执行效果复盘 |
| [growth_experiment_effect/__init__.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_effect/__init__.py) | 包入口 |
| [routers/growth_experiment_effect.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/growth_experiment_effect.py) | 闭环 API 路由 |
| [schemas/growth_experiment_effect.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/schemas/growth_experiment_effect.py) | 请求模型（`extra="forbid"`） |
| [models/growth_experiment_effect.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/growth_experiment_effect.py) | `GrowthExecutionEvidence`、`GrowthExecutionEffectReview` |
| [alembic/versions/0037_execution_closed_loop.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/alembic/versions/0037_execution_closed_loop.py) | 迁移 0037（down_revision = 0036） |
| [tests/test_p4_m29_experiment_decision_execution_loop.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m29_experiment_decision_execution_loop.py) | M29 专项测试 21 项 |

### 3.2 修改文件（最小兼容改动）

| 文件 | 改动 |
| --- | --- |
| [growth_experiments/service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/service.py) | `review_experiment` 增加快照归属/品牌校验、幂等、证据绑定写入 |
| [growth_performance/service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_performance/service.py) | `create_decision(..., commit=True)` 新增提交开关，允许与复核同事务 |
| [growth_execution/service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_execution/service.py) | `create_plan` 支持 `_commit=False`，供闭环组合事务使用 |
| [schemas/growth_experiment.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/schemas/growth_experiment.py) | `ReviewRequest.idempotency_key` |
| [models/\_\_init\_\_.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/__init__.py) | 导出两个新模型 |
| [main.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/main.py) | 注册闭环路由 |
| [ExperimentsPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentsPanel.tsx) | 品牌级「决策与执行闭环」区块 |
| [GrowthExecutionPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/growth-execution/GrowthExecutionPanel.tsx) | 关联页「任务证据与效果复盘」卡片 |

M15 的决策模型、M16 的计划/任务/历史模型、M28 的实验分组/统计/胜出门禁均未改动；迁移 `0036` 未改动。

### 3.3 M29-1 复核与决策证据绑定

`review_experiment` 在写入复核结论前，服务端重新校验：

- 快照存在且 `snapshot.experiment_id == experiment.id`，否则 404 `RESULT_NOT_FOUND`；
- 快照品牌与实验品牌一致，否则 403 `CROSS_BRAND_SNAPSHOT`；
- 实验状态允许复核。

复核通过后，`_review_evidence_binding` 把以下字段写入 GrowthDecision 的 `evidence_snapshot`（不可变快照来源，后续实验数据变化不改变历史决策依据）：

`experiment_id`、`result_snapshot_id`、`result_version`、`experiment_version`、`review_decision`、`reviewed_by`、`reviewed_at`、`idempotency_key`、`conversion_state`、`evidence_sufficient`。

幂等：同一 `experiment + result_snapshot_id + 相同结论` 重复提交，返回既有结果并标记 `idempotent: true`，不新建决策；同快照但结论不同返回 409 `REVIEW_ALREADY_DECIDED`。

### 3.4 M29-2 决策转执行计划

`GET /decisions/{id}/eligibility` 为只读评估，按复核结论分流：

| 复核结论 | eligibility | 允许创建计划 |
| --- | --- | --- |
| `adopt` + 证据充分（`conversion_state=observed` 且 `evidence.sufficient`） | `eligible` | 是（还需决策 `approved`） |
| `adopt` + 证据不充分（`unverified` / `no_exposure` / `insufficient`） | `evidence_insufficient` | 否 |
| `reject` | `not_adopted` | 否 |
| `continue` | `observe` | 否 |
| `inconclusive` | `investigate` | 否 |

`POST /decisions/{id}/plan` 的门禁顺序（全部服务端判定）：

1. `not_adopted` → 409 `DECISION_NOT_ADOPTED`
2. `observe` / `investigate` → 409 `DECISION_NEEDS_MORE_OBSERVATION`
3. `evidence_insufficient` → 409 `EVIDENCE_INSUFFICIENT`
4. 决策非 `approved` → 409 `DECISION_NOT_APPROVED`
5. 必填校验：`PLAN_NAME_REQUIRED` / `OBJECTIVE_REQUIRED` / `SCOPE_REQUIRED`（422）

通过后复用 M16 `create_plan`（同品牌、同名去重 `DUPLICATE_PLAN`、模板任务、计划历史），创建的计划状态为 `draft`，**必须**再走 M16 `submit` 审批。计划写入 `decision_snapshot["closed_loop"]`（实验、快照、版本、复核结论、证据状态）并追加计划历史 `linked_experiment`。

`reject` 不生成计划，自然不生成任何任务。

### 3.5 M29-3 执行任务与证据追踪

- `POST /tasks/{id}/evidence`：把执行任务绑定到实验快照证据。校验任务/决策/快照三者同品牌（403 `CROSS_BRAND_*`）且快照属于该决策（409 `SNAPSHOT_DECISION_MISMATCH`）；关联关系由服务端解析，不接受前端自造的关联 ID。
- 幂等与并发：唯一约束 `uq_execution_evidence_task_snapshot(task_id, result_snapshot_id)`；已存在直接返回既有记录；并发插入触发 `IntegrityError` 时回滚后重查返回，不产生重复行。
- 任务状态变更沿用 M16 状态机与 `GrowthExecutionTaskHistory`，非法转换被拒绝（409/422）；历史只追加，普通更新无法覆盖。
- `GET /tasks/{id}/evidence` 返回该任务的全部证据记录。

### 3.6 M29-4 执行效果复盘

`POST /tasks/{id}/effect-review`（仅 `completed` 任务，否则 409 `TASK_NOT_COMPLETED`；必须已绑定证据，否则 409 `EVIDENCE_NOT_LINKED`）：

- 基线：取**不可变快照**的 `overall` 指标（执行前冻结区间），不重新计算或修改快照。
- 观测窗口：自**任务实际完成时间** `task.completed_at` 起 `window_days`（1–90），
  即 `[task.completed_at, task.completed_at + window_days)`；快照创建到任务完成之间的事件不计入执行后观测。
  任务状态为 `completed` 但缺少 `completed_at` 时返回 409 `TASK_COMPLETED_AT_MISSING`，
  不允许退回 `snapshot.created_at` 或当前时间。
- 转化口径：分母为窗口内 `experiment_exposure` 去重访客，分子为**同一批访客**在窗口内的 `experiment_conversion` 去重数；
  事件边界为 `event_time >= task.completed_at` 且 `event_time < window_end`。
- 状态与结论：

| 条件 | status | outcome |
| --- | --- | --- |
| 窗口内无有效曝光 | `unavailable` | `insufficient_evidence` |
| 有曝光但零转化 | `insufficient` | `insufficient_evidence` |
| 可计算且提升超过最小可辨别差异 | `computed` | `success` |
| 可计算且下降超过阈值 | `computed` | `failure` |
| 可计算但变化在阈值内 | `computed` | `no_significant_change` |

每条复盘写入 `data_source`、`metric_definitions`、`observation_window_start/end`（起点为实际任务完成时间）、
`observed_metrics.task_completed_at`、`causality_boundary`（明确「相关变化，不构成因果证明」）与 `limitations`；结果可追溯 `result_snapshot_id` / `experiment_id` / `task_id` / `growth_decision_id` / `execution_plan_id`。缺数据不伪造指标。

### 3.7 M29-5 前端工作台

在既有页面内完善，未新建重复页面，全部经真实 API Client（`apiFetch`）：

- 实验工作台：品牌级「决策与执行闭环」区块，展示复核结论、决策状态、证据状态、服务端可创建性评估与原因；`eligible` 时展开计划表单（计划名、目标、执行范围、优先级、预期结果、验证指标）提交创建；覆盖加载、空态、错误重试、审批待处理、证据不足提示。提交时禁用按钮且不传 `decision_id` / `brand_id`。
- 执行计划工作台：关联页新增「任务证据与效果复盘」卡片，展示证据来源（快照/实验/决策）、观测窗口天数输入、复盘结果（状态、结论、因果边界、限制）；切换品牌清理证据与复盘。

## 4. API 与状态流转

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/growth-experiment-effect/candidates?brand_id&status` | `content.view` | 来自实验复核的决策候选 |
| GET | `/api/v1/growth-experiment-effect/decisions/{id}/eligibility` | `content.view` | 只读可创建性评估 |
| POST | `/api/v1/growth-experiment-effect/decisions/{id}/plan` | `content.edit` | adopt + 已批准 → 待审批计划 |
| POST | `/api/v1/growth-experiment-effect/tasks/{id}/evidence` | `content.edit` | 绑定任务证据（幂等） |
| GET | `/api/v1/growth-experiment-effect/tasks/{id}/evidence` | `content.view` | 查询任务证据 |
| POST | `/api/v1/growth-experiment-effect/tasks/{id}/effect-review` | `content.edit` | 生成执行效果复盘（幂等） |
| GET | `/api/v1/growth-experiment-effect/effect-reviews?brand_id&task_id` | `content.view` | 查询复盘记录 |

状态流转（未新增任何状态，全部复用既有枚举）：

- 决策：`draft → submitted → approved`（M15），闭环只在 `approved` 且 `adopt` + 证据充分时允许转计划；
- 计划：`draft → pending_approval → ...`（M16），闭环创建固定为 `draft`，不绕过审批；
- 任务：`pending → in_progress → completed` 等（M16），每次变更写历史；
- 证据：新建或幂等返回，不提供更新/删除接口，保证关联不可被悄悄改写；
- 复盘：同一任务唯一（`uq_execution_effect_review_task`），重复请求幂等返回既有记录。

## 5. 数据库迁移

- 新增 `0037_execution_closed_loop`，`down_revision = 0036`。
- 新表：
  - `growth_execution_evidence`：`uq_execution_evidence_task_snapshot (task_id, result_snapshot_id)`；
  - `growth_execution_effect_reviews`：`uq_execution_effect_review_task (task_id)`。
- 两张表均含 `brand_id` 外键与 `created_at`，用于品牌隔离与审计追溯。

本地真实 PostgreSQL 验证：

| 步骤 | 结果 |
| --- | --- |
| `alembic heads` | 单一 head `0037 (head)` |
| `alembic upgrade head` | `Running upgrade 0036 -> 0037` |
| `alembic downgrade 0036` | `Running downgrade 0037 -> 0036`，两张新表数量为 0 |
| 再次 `alembic upgrade head` | `Running upgrade 0036 -> 0037`，两张新表数量为 2 |
| `alembic current` | `0037 (head)` |

## 6. 安全与品牌隔离验证

| 约束 | 实现 | 测试证据 |
| --- | --- | --- |
| 品牌归属双重校验 | `AuthContext.can_access_brand` + 数据库资源品牌比对（`_brand_ok`） | 跨品牌任务访问 404/403 用例 |
| 禁止跨品牌快照 | 复核与闭环解析均比对快照品牌 | `test_cross_brand_snapshot_rejected` |
| 不信任前端关联 ID | 计划/证据/复盘均从服务端决策证据解析快照，请求体不接受 `decision_id` / `brand_id` | 前端用例断言 body 不含这两个字段 |
| 审计 | 决策 `reviewed_by/reviewed_at/idempotency_key`；计划历史 `linked_experiment`；任务历史；证据 `linked_by`；复盘 `reviewed_by` | 历史完整性与不可覆盖用例 |
| 并发去重 | 唯一约束 + `IntegrityError` 回滚重查 | `test_concurrent_evidence_link_is_idempotent`、`test_duplicate_plan_request_not_duplicated` |
| 状态转换校验 | 复用 M16 状态机 | `test_invalid_task_state_transition_rejected` |
| 不绕过审批 | 闭环计划固定 `draft` | `test_review_creates_decision_bound_to_snapshot` |
| 证据不得降级为胜出 | `unverified` / `no_exposure` / `insufficient` → `evidence_insufficient` | 对应用例 |
| 后端授权不依赖前端 | 所有写接口 `require_permission("content.edit")` | `test_viewer_cannot_write` |

## 7. 测试实际结果

| 项 | 用例数 | 失败/错误/跳过 | 结果 |
| --- | --- | --- | --- |
| M29 专项（真实 PostgreSQL + 真实 FastAPI，含 R1 新增 4 项） | 25 | 0 / 0 / 0 | **全部通过** |
| M13 SEO 优化 | 15 | 0 / 0 / 0 | 全部通过 |
| M14 追踪 | 18 | 0 / 0 / 0 | 全部通过 |
| M15 增长表现 | 21 | 0 / 0 / 0 | 全部通过 |
| M16 增长执行 | 21 | 0 / 0 / 0 | 全部通过 |
| M17 增长自动化 | 54 | 0 / 0 / 0 | 全部通过 |
| M20 转化归因 | 32 | 0 / 0 / 0 | 全部通过 |
| M22 优化复盘 | 33 | 0 / 0 / 0 | 全部通过 |
| M28 实验 | 50 | 0 / 0 / 0 | 全部通过 |
| M28-R1 分流统计 | 14 | 0 / 0 / 0 | 全部通过 |
| M28-R2 分组独立 | 16 | 0 / 0 / 0 | 全部通过 |
| M28-R3 未验证转化门禁 | 9 | 0 / 0 / 0 | 全部通过 |
| 后端全量 `pytest tests`（含 R1 新增 4 项） | 1523 | 0 / 0 / 3 skipped（既有） | **通过，退出码 0** |
| 前端全量 `npm run test:unit` | 615 / 25 文件 | 0 失败 | **全部通过** |
| `tsc --noEmit` | — | — | **通过** |
| `next build` | — | — | **成功** |
| Alembic upgrade/downgrade/再 upgrade | — | — | **全部通过，单 head `0037`** |
| Ruff（默认规则 E4/E7/E9/F，M29 新增/修改文件） | — | — | **无告警** |
| Mypy（M29 新增模块） | — | — | **无错误** |

用例数取自 `--junitxml` 的 `tests/failures/errors/skipped`，不是估算。3 项 skip 均为本阶段之前已存在用例；本阶段未删除测试、未新增 `skip`、未放宽断言。

M29 专项覆盖授权书要求的 18 类场景：

1. 正常复核并创建 GrowthDecision（`test_review_creates_decision_bound_to_snapshot`）
2. 同复核请求重复提交不重复创建决策（`test_review_idempotent_same_snapshot`）
3. 跨品牌快照被拒绝（`test_cross_brand_snapshot_rejected`）
4. 已复核快照不被后续数据修改（`test_reviewed_snapshot_not_mutated_by_later_data`）
5. `unverified` 不能创建胜出型计划（`test_unverified_cannot_create_winning_plan`）
6. `no_exposure` 不能创建胜出型计划（`test_no_exposure_cannot_create_winning_plan`）
7. `inconclusive` / `continue` 只能进入调查或补充观察（`test_inconclusive_and_continue_cannot_create_plan`）
8. `reject` 不生成执行任务（`test_reject_creates_no_plan_or_task`）
9. `adopt` 计划正确关联决策与快照（场景 1 / 9 合并）
10. 重复创建计划不产生重复计划（`test_duplicate_plan_request_not_duplicated`）
11. 并发请求不产生重复任务证据（`test_concurrent_evidence_link_is_idempotent`）
12. 非法状态转换被拒绝（`test_invalid_task_state_transition_rejected`）
13. 跨品牌执行任务访问被拒绝（`test_cross_brand_task_access_denied`）
14. 任务历史完整且不可覆盖（`test_task_history_complete_and_immutable`）
15. 缺数据返回不可计算状态（`test_effect_review_unavailable_without_data`）
16. 前后指标一致口径（`test_effect_review_same_basis_and_outcome`）
17. 快照/决策/计划/任务关联完整（同上多条用例）
18. 前端主要操作与异常状态（Vitest 用例 25–33 + 执行计划页 7 项）

补充用例：`test_effect_review_requires_completed_task`、`test_effect_review_insufficient_when_exposure_without_conversion`、`test_viewer_cannot_write`、`test_candidates_only_return_brand_experiment_decisions`、`test_eligibility_unknown_decision_404`。

Ruff / Mypy 说明：仓库未纳入 Ruff/Mypy 配置与 CI Job，默认规则扫描全仓会命中 M07–M28 的既有问题（含 `growth_performance/service.py` 中早已存在的 `_safe_normalize` 未定义）。按「不改已关闭模块语义」的约束，本阶段只对 M29 新增/修改文件执行检查，并清理了自身引入的问题（未使用变量、JSON 比率类型收敛）。

## 8. 提交与 CI

### 8.1 功能提交

| 提交 | 内容 | CI Run | 结果 |
| --- | --- | --- | --- |
| `cbcfe20dba3771757391996fbf7ef1f1514e9f57` | M29 闭环功能实现 + 专项测试 | `51338782051` | **三 Job 全部 success** |

`51338782051` 三个 Job：

| Job | 结果 | 起止（UTC） |
| --- | --- | --- |
| Backend Tests (pytest) | **success** | `13:02:33` → `13:08:37` |
| Frontend Checks (tsc + Vitest + Next build) | **success** | `13:02:45` → `13:03:50` |
| Database Migrations (Alembic + pgvector) | **success** | `13:02:34` → `13:03:39` |

### 8.2 测试补强提交

- 提交：`test(m29): 补充执行效果复盘重复请求幂等用例`
- 内容：`test_effect_review_repeated_request_is_idempotent` —— 同一任务重复提交复盘返回同一记录，列表仅 1 条。
- 本地结果：M29 专项 21 项全部通过（0 失败 / 0 错误 / 0 跳过），Ruff 对 M29 文件无告警。
- CI：Run `51343461936`，三 Job 全部 success（Backend `13:26:11`→`13:33:03`，Frontend `13:26:10`→`13:27:10`，Migrations `13:26:12`→`13:27:18`）。

### 8.3 报告提交

- 提交：`cfa0e4f`（`docs(m29): 补充实验决策执行闭环交付报告`）
- CI Run：`51345272679`

| Job | 结果 | 起止（UTC） |
| --- | --- | --- |
| Backend Tests (pytest) | **success** | `13:35:13` → `13:43:46` |
| Frontend Checks (tsc + Vitest + Next build) | **success** | `13:35:13` → `13:36:28` |
| Database Migrations (Alembic + pgvector) | **success** | `13:35:14` → `13:36:12` |

### 8.4 P4-M29-R1 功能修复与测试补强提交

| 提交 | 内容 | CI Run | 结果 |
| --- | --- | --- | --- |
| `57d0107`（`fix(m29-r1): 执行效果复盘观测窗口起点改为任务实际完成时间`） | R1-1 窗口起点修复 + R1-2 注释/API/模型口径更新 | `51366507400` | **三 Job 全部 success** |
| `36970e6`（`test(m29-r1): 补充观测窗口时间边界真实 PostgreSQL 回归测试`） | R1-3 新增 4 项时间边界回归用例并加固既有用例 | 同上 `51366507400` | **三 Job 全部 success** |

`51366507400` 三个 Job：

| Job | 结果 | 起止（UTC） |
| --- | --- | --- |
| Backend Tests (pytest) | **success** | `15:17:01` → `15:24:40` |
| Frontend Checks (tsc + Vitest + Next build) | **success** | `15:17:01` → `15:18:09` |
| Database Migrations (Alembic + pgvector) | **success** | `15:17:17` → `15:18:19` |

### 8.5 P4-M29-R1 报告提交

报告提交 `c2140c1`（`docs(m29-r1): 更新 P4-M29-R1 交付报告`）对应 CI Run `51369385680`，三个 Job：

| Job | 结果 | 起止（UTC） |
| --- | --- | --- |
| Backend Tests (pytest) | **success** | `15:30:21` → `15:37:17` |
| Frontend Checks (tsc + Vitest + Next build) | **success** | `15:30:25` → `15:31:31` |
| Database Migrations (Alembic + pgvector) | **success** | `15:30:21` → `15:31:18` |

回填提交记录最终 HEAD 与上述 CI 结果；其自身 CI 亦须三 Job success。

## 9. 已知限制与遗留事项

1. **M15/M16 既有 Ruff/Mypy 债**：`growth_performance/service.py` 中 `_safe_normalize` 未定义、多处宽泛 `except` 等为历史遗留，属已关闭模块，本阶段未改动；建议后续阶段单独立项清理。
2. **复盘口径仅基于实验事件流**：观测指标取自 `growth_experiment_event`，不代表全渠道整体效果；这一点已写入每条复盘的 `limitations`。
3. **复盘结论不构成因果证明**：无对照组时只能描述相关变化，系统不提供因果推断。
4. **计划创建依赖 M16 审批**：闭环不提供审批捷径，决策必须先在增长决策工作台完成 `submit` / `approve`。
5. **前端品牌来源**：实验工作台的品牌来自 `useBrands` 默认品牌，页面未提供品牌切换控件（沿用既有设计）；切换品牌时闭环数据会先清空再按新品牌重新拉取。

## 10. 工程边界核对

- 未修改 M07–M28 既有业务语义；未修改 M28 分组、统计与胜出门禁。
- 未修改迁移 `0036`；新增 `0037`，单 head。
- 未重复建设 GrowthDecision / GrowthExecutionPlan / GrowthExecutionTask。
- 未新增自动投放、自动发布、预算调整能力。
- 未做全仓库重构；未以文档审计替代代码交付。
- 未启动 M30。

## 11. 最终 HEAD

- M29 功能提交：`cbcfe20dba3771757391996fbf7ef1f1514e9f57`（Run `51338782051`，三 Job success）
- M29 测试补强提交：`5b5ce8e`（Run `51343461936`，三 Job success）
- M29 报告提交：`cfa0e4f`（Run `51345272679`，三 Job success）
- M29 回填提交：`0227e65a21ba558829c35319b328d9928e68489e`（Run `51348190475`，三 Job success）
- R1 功能修复提交：`57d0107`（Run `51366507400`，三 Job success）
- R1 测试补强提交：`36970e6`（Run `51366507400`，三 Job success）
- R1 报告提交：`c2140c1`（Run `51369385680`，三 Job success）
- R1 回填提交：以 `master` 上本次回填提交为最新终态；R1 功能修复、测试补强、报告、回填各次 CI Run 均为 Backend / Frontend / Database Migrations 三 Job success。
- 验收基线：`0227e65a21ba558829c35319b328d9928e68489e` → R1 终态（仅变更执行效果复盘观测窗口起点、相关注释/API/模型/报告说明及回归测试，未触碰 M28 分组统计与胜出门禁、M29 复核/决策/计划/任务状态机、迁移 `0037` 与 M15/M16 语义）。

## 12. P4-M29-R1 定点修复：执行效果复盘观测窗口起点

授权基线 HEAD：`0227e65a21ba558829c35319b328d9928e68489e`。

### 12.1 修复前的时间窗口错误

[service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_effect/service.py) 中 `create_effect_review()` 原实现为：

```python
window_start = snapshot.created_at or task.completed_at or _now()
```

以实验结果快照创建时间作为执行后观测窗口起点。但快照创建之后仍可能经过人工复核、增长决策审批、执行计划审批与实际任务执行，
快照创建时间不等于执行完成时间。因此快照创建后、任务完成前产生的曝光/转化事件会被计入执行后观测指标，导致复盘结果失真。

### 12.2 修复后的时间窗口定义

- 观测窗口起点：`window_start = task.completed_at`（任务实际完成时间），必须存在；
  任务状态为 `completed` 但 `completed_at` 为空时返回 409 `TASK_COMPLETED_AT_MISSING`，
  不允许退回 `snapshot.created_at` 或 `_now()`。
- 窗口结束：`window_end = window_start + timedelta(days=window_days)`（`window_days` 1–90）。
- 事件边界：`event_time >= task.completed_at` 且 `event_time < window_end`；
  快照创建到任务完成之间的事件不计入执行后观测。
- 基线：执行前冻结的不可变实验结果快照，只读复制，不重算、不修改。
- 归因边界：复盘只描述观察窗口内的相关变化，不构成因果证明。
- 追溯信息：`observation_window_start` / `observation_window_end` 写入任务完成时间及其窗口终点，
  `observed_metrics.task_completed_at` 显式记录实际任务完成时间；`limitations` 增加时间边界说明。
- 口径一致：基线（`baseline_metrics`）与执行后观测（`observed_metrics`）均为窗口内新曝光去重访客为分母、
  同一批访客中的去重转化访客为分子。

同步更新了服务注释、[schemas/growth_experiment_effect.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/schemas/growth_experiment_effect.py)、
[routers/growth_experiment_effect.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/growth_experiment_effect.py) 的 API 说明、
[models/growth_experiment_effect.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/growth_experiment_effect.py) 的模型说明及本报告，
删除了「从快照固化时间开始观察执行后效果」的错误表述。

### 12.3 新增测试及真实测试结果

在 [test_p4_m29_experiment_decision_execution_loop.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m29_experiment_decision_execution_loop.py)
新增 4 项真实 PostgreSQL + 真实 FastAPI 回归用例，并强化既有复盘用例的窗口断言（未删除测试、未新增 skip、未放宽断言）：

| 用例 | 覆盖要求 |
| --- | --- |
| `test_r1_effect_review_excludes_events_before_task_completion` | R1-3-1 执行前事件排除：快照创建后、任务完成前 50 曝光/25 转化必须全部排除；任务完成后 100 曝光/20 转化（含重复事件）计入并验证访客去重；基线仍取快照 |
| `test_r1_effect_review_task_completion_boundary` | R1-3-2 任务完成边界：`event_time == completed_at` 计入，`completed_at - 1us` 排除 |
| `test_r1_effect_review_window_end_boundary` | R1-3-3 窗口结束边界：`event_time == window_end` 排除，`window_end - 1us` 计入 |
| `test_r1_effect_review_rejects_missing_completed_at` | R1-3-4 缺少完成时间：`completed` 任务清空 `completed_at` 后复盘返回 409 `TASK_COMPLETED_AT_MISSING`，不落库、不兜底 |
| `test_effect_review_repeated_request_is_idempotent`（加固） | R1-3-5 原有幂等：重复复盘返回同一记录，数据库计数为 1 |
| `test_effect_review_same_basis_and_outcome` / `test_effect_review_insufficient_when_exposure_without_conversion`（适配） | R1-3-6 原有口径：事件改为任务完成后写入，继续验证访客去重、曝光分母、转化分子、零转化 `insufficient` 与 baseline/observed 口径一致 |

本地真实 PostgreSQL（pgvector/pgvector:pg16）+ 真实 FastAPI 执行结果（取自 `--junitxml`）：

| 项 | 用例数 | 失败/错误/跳过 | 结果 |
| --- | --- | --- | --- |
| M29 专项及 R1 新增 | 25 | 0 / 0 / 0 | **全部通过** |
| M16 增长执行 + M28 原有/R1/R2/R3 回归 | 110 | 0 / 0 / 0 | **全部通过** |
| 后端全量 `pytest tests` | 1523 | 0 / 0 / 3 skipped（既有） | **通过，退出码 0** |
| 前端 `tsc --noEmit` / `npm run test:unit`（615 / 25 文件） / `npm run build` | — | 0 失败 | **全部通过** |
| Alembic 单 head `0037` + 独立库 upgrade/downgrade base/再 upgrade head | — | — | **全部通过** |
| Ruff（`E4,E7,E9,F`，本次新增/修改 5 文件） | — | — | **无告警** |
| Mypy（`--follow-imports=silent`，本次修改 4 个源码文件） | — | — | **无错误** |

### 12.4 R1 提交与 CI

见第 8.4 节。
