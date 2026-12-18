# P4-M21 自动化规则效果诊断与优化建议 — 交付报告

- 模块：P4-M21 自动化规则效果诊断与优化建议
- 仓库：`bartluo/Brand-AI-Growth-Engine`
- 分支：`master`
- 授权基线：`9f7fe9f5e80c39885b199a1458750788893f50b7`
- 核心原则：**诊断必须基于真实证据，建议必须可解释，执行必须由人工控制**；不把相关性描述为因果，不把数据缺失描述为规则无效。

## 一、授权与基线

| 项 | 值 |
| --- | --- |
| 授权基线 | `9f7fe9f5e80c39885b199a1458750788893f50b7` |
| 开发前远程 HEAD | `9f7fe9f5e80c39885b199a1458750788893f50b7`（与本地一致，工作区干净） |
| 最终 HEAD | 见文末「交付摘要」 |
| 功能提交 SHA | 见文末「交付摘要」 |

## 二、数据模型与迁移

新增模型文件 `backend/app/models/automation_diagnostics.py`，三张表：

### 1. `automation_diagnostics`（诊断结果快照）

| 字段 | 说明 |
| --- | --- |
| `id` | 主键 UUID |
| `brand_id` / `rule_id` | 品牌与规则（`rule_id` 外键 `RESTRICT`，规则不得被误删） |
| `rule_version` | 诊断时的规则版本（版本隔离，不可跨版本混合） |
| `diagnosis_type` | `execution_reliability` / `task_performance` / `business_linkage` / `data_quality` |
| `severity` | `info` / `warning` / `critical` |
| `conclusion_status` | `normal` / `attention` / `critical` / `insufficient_data` / `not_computable` |
| `conclusion` | 诊断结论文本（显式声明口径与边界） |
| `evidence_summary` | JSONB 证据摘要（指标、分母、阈值、发现项） |
| `linked_record_ids` | JSONB 关联的真实记录 ID（运行、任务、关联、转化） |
| `data_sufficiency` / `insufficiency_reason` | 数据充分性与不足原因 |
| `window_start` / `window_end` / `offset_minutes` | 统计窗口快照与生成时的时区偏移 |
| `created_by` / `created_at` | 生成人（`user:<id>` / `apikey:<id>` / `system`）与时间 |

- 唯一约束 `uq_automation_diagnostics_rule_window`：`(rule_id, rule_version, diagnosis_type, window_start, window_end)` —— 同一规则版本同一窗口同一维度只能有一份诊断，保证**幂等**；不同窗口/不同版本生成**新记录**，历史诊断**不被覆盖**。
- 索引：`(brand_id, created_at)`、`(rule_id, created_at)`、`(brand_id, diagnosis_type, conclusion_status)`。

### 2. `automation_diagnostic_recommendations`（优化建议）

字段：`problem`（发现的问题）、`evidence`（真实证据 JSONB）、`impact`（影响范围）、`action`（建议措施）、`reason`（建议原因）、`risk_note`（风险提示）、`data_sufficiency`、`status`、`severity`、`title`、`rule_id`、`rule_version`、`diagnostic_id`（外键 `CASCADE`）、`brand_id`、`created_by`。

- 唯一约束 `uq_automation_diagnostic_recommendation_type`：`(diagnostic_id, recommendation_type)` —— 同一诊断同一建议类型不重复生成。

### 3. `automation_diagnostic_recommendation_reviews`（审核历史）

字段：`recommendation_id`、`from_status`、`to_status`、`actor`、`note`、`payload`（实施时记录 `implemented_by` / `implemented_at` / `rule_version`）、`created_at`。追加式写入，不更新历史行。

### 迁移 `0028_automation_diagnostics.py`

- `down_revision = "0027"`，`revision = "0028"`，单一 Alembic head。
- 未修改任何历史迁移。
- 本地验证：`upgrade head`（0027→0028）✓、`downgrade 0027` ✓、`upgrade head`（re-upgrade）✓、`alembic current` = `0028 (head)` ✓。

## 三、诊断算法与阈值

阈值集中定义于 `backend/app/automation_diagnostics/stats.py::DIAGNOSTIC_THRESHOLDS`，可被调用方通过 `thresholds` 覆盖（只允许已知键与数值类型，未知键 `422 UNKNOWN_THRESHOLD`，非数值 `422 INVALID_THRESHOLD_VALUE`）。

| 阈值键 | 默认值 | 含义 |
| --- | --- | --- |
| `min_runs` | 5 | 运行样本下限，不足输出 `insufficient_data` |
| `failure_rate_high` | 0.3 | 失败率 ≥ 该值判定异常（分母：已完成运行） |
| `failure_rate_uplift` | 0.2 | 近期失败率比上一等长基准期高出 ≥ 该值判定恶化 |
| `retry_rate_high` | 0.3 | 重试率 ≥ 该值判定异常（分母：窗口运行总数） |
| `consecutive_failures` | 3 | 窗口失败数 ≥ 该值且零成功判定持续失败 |
| `failure_class_top1_ratio` | 0.7 | 单一失败原因占比 ≥ 该值判定失败原因集中 |
| `no_task_min_runs` | 10 | 运行数 ≥ 该值且任务产出为 0 时提示无任务产出 |
| `task_completion_low` | 0.3 | 任务完成率 < 该值判定完成偏低（分母：已完成+已取消） |
| `task_long_unfinished_days` | 7 | 未关闭且创建超过该天数判定长期未完成 |
| `linkage_coverage_low` | 0.3 | 运行关联覆盖率 < 该值判定覆盖率低 |
| `no_conversion_min_runs` | 10 | 运行数 ≥ 该值且可归因转化为 0 时提示缺转化证据 |
| `min_conversion_sample` | 3 | 转化侧样本下限 |

默认诊断窗口 `DEFAULT_DIAGNOSIS_WINDOW_DAYS = 14`，窗口上限复用 M19 `MAX_WINDOW_DAYS = 366`。

### 统计口径（明确分母）

- 成功率 / 失败率分母 = **已完成运行实例**（`succeeded + failed + cancelled`），分母为零返回 `null` 并标记不可计算。
- 重试率分母 = **窗口内运行总数**。
- 任务完成率分母 = **已完成 + 已取消**任务。
- 运行关联覆盖率分母 = **窗口内该规则该版本运行数**（按 `run.created_at` cohort）；分子 = 该 cohort 中至少有一条 M20 有效显式关联的运行数。
- 长期未完成（积压）口径 = **全部未关闭任务**（不受统计窗口起点限制），结论中显式说明。
- 不同规则、不同规则版本、不同归因模型（`first_touch` / `last_non_direct` / `last_touch` / `direct`）**一律隔离**。
- 同一转化（`conversion_event_id`）在单一归因模型内**去重**，关联记录条数 ≠ 转化数量。
- 任务完成数量 **≠** 业务转化数量；关联覆盖率 **≠** 转化率；关联存在 **≠** 因果关系。

### 四类诊断

| 维度 | 数据来源 | 主要判断 |
| --- | --- | --- |
| 执行可靠性 | M17 `GrowthAutomationRun`（按 `rule_id + rule_version + 窗口`） | 成功率、失败率、重试率、持续失败、失败原因集中度、较上一等长基准期的恶化 |
| 任务执行表现 | M16 `GrowthExecutionTask`（经 `run.execution_task_id` 外键或 `auto:<run_id>:%` 稳定外部引用归因） | 任务创建数、完成/取消/积压、长期未完成 |
| 业务关联表现 | M20 `AutomationConversionLink` + M14 归因 | 各归因模型独立计算运行关联覆盖率、可归因/不可归因转化、证据完整性 |
| 数据质量 | 上述全部 | 样本不足、窗口无数据、转化证据缺失、版本不明确、关联证据失效、口径不可计算 |

## 四、优化建议生成依据

9 类建议（`RECOMMENDATION_TYPES`）：`check_trigger_conditions`、`check_execution_frequency`、`check_action_config`、`check_failure_reasons`、`check_task_assignment`、`check_content_or_campaign_linkage`、`check_rule_revalidation`、`suggest_manual_pause`、`suggest_manual_adjustment`。

生成规则（`backend/app/automation_diagnostics/diagnose.py`）：

- 仅由**已判定为 attention / critical** 的诊断生成；`insufficient_data` 与 `not_computable` **不产生结论式建议**。
- 每条建议携带：问题、真实证据（引用具体 run / task / link ID 与指标）、影响范围、措施、原因、风险提示、数据充分性、对应规则与版本。
- 风险提示固定声明「本建议只描述统计关联，不代表已证明因果关系」「接受建议不会改变规则配置」「不得把无转化证据描述成规则无效」「关联覆盖率 ≠ 转化率」等边界。
- 版本重仿真建议（`check_rule_revalidation`）依据 M18 `GrowthAutomationSimulation` 是否覆盖当前版本生成。
- 所有建议初始状态 `pending_review`。

## 五、建议审核生命周期

```
pending_review → accepted | rejected | dismissed
accepted       → implemented | rejected | dismissed
implemented    → （终态）
rejected       → pending_review
dismissed      → pending_review
```

- 每次转换写一条 `automation_diagnostic_recommendation_reviews`（from/to、actor、note、payload、时间）。
- `implemented` 转换时 `payload` 记录 `implemented_by`、`implemented_at`、`rule_version`。
- 非法转换返回 `409 INVALID_TRANSITION`（含允许动作列表）；非法动作 `422 INVALID_REVIEW_ACTION`。
- 权限：查看需 `content.view`，审核需 `content.edit`，`implement` 额外要求 `content.publish`（否则 `403`）。
- **人工接受建议不修改规则配置**：审核服务不触碰 `GrowthAutomationRule`、规则版本、仿真或发布表。

## 六、API

前缀 `/api/v1/growth-automation/diagnostics`（`backend/app/routers/growth_automation_diagnostics.py`）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/overview` | 诊断总数、结论分布、严重程度、建议状态分布、最近诊断 |
| GET | `/rules` | 规则维度各类型最新诊断结论与建议计数（分页） |
| GET | `/rules/{rule_id}` | 单规则诊断历史（含建议，支持 `diagnosis_type` 筛选、分页） |
| GET | `/recommendations` | 建议列表（`status` / `rule_ids` 筛选、分页） |
| GET | `/recommendations/{recommendation_id}` | 建议详情（含诊断快照与审核历史） |
| POST | `/recommendations/{recommendation_id}/review?action=` | 人工审核 |
| POST | `/rules/{rule_id}/diagnose` | 触发诊断（幂等） |

- 品牌隔离：所有查询与写入先 `_resolve_brand`，跨品牌一律 `403`。
- RBAC：读 `content.view`、写 `content.edit`、实施 `content.publish`。
- 查询限制：`page_size` 1~100，超限 `422`；时间跨度上限 366 天。
- **GET 无写入**：GET 全部走只读 `queries.py`，诊断写入只在显式 POST。
- 诊断幂等：已存在同 `(rule, version, type, window)` 时跳过，返回 `diagnostics_skipped_idempotent`。

## 七、前端工作台

`frontend/src/app/growth-automation/GrowthAutomationPanel.tsx` 新增「规则诊断与优化建议」页签：

- 规则效果总览（诊断数、规则数、建议数、待审数、结论分布）。
- 四类诊断维度矩阵（执行可靠性 / 任务表现 / 业务关联 / 数据质量），用不同样式区分**正常 / 需关注 / 严重 / 样本不足 / 不可计算**。
- 诊断结果详情：统计窗口、规则版本、严重程度、数据充分性、证据摘要与关联记录（可展开 JSON 快照）。
- 优化建议列表与证据详情（问题 / 证据 / 影响 / 措施 / 原因 / 风险 / 规则版本）。
- 人工审核操作（接受 / 拒绝 / 忽略 / 标记已实施 / 恢复待审核）+ 审核历史。
- 时间范围、规则、建议状态筛选；「立即诊断」调用 POST 端点。
- 全部数据来自真实 API，无静态 Mock 冒充业务结果。

## 八、RBAC 与品牌隔离

- 查看：`content.view`；审核：`content.edit`；实施：`content.publish`。
- 品牌权限由 `AuthContext.can_access_brand` 校验，跨品牌读写均 `403`。
- 测试覆盖跨品牌拒绝、未授权角色拒绝、只读角色可见但不可写。

## 九、真实数据库测试

`backend/tests/test_p4_m21_automation_rule_diagnostics.py`，全部使用真实 PostgreSQL 与真实 RBAC（无 Mock 结果作为验收依据）。

覆盖授权清单 26 项 + 2 项 API 结构/阈值校验（共 28 项）：

1. 正常规则诊断 ✓
2. 失败率异常 ✓
3. 重试率异常 ✓
4. 样本量不足 ✓
5. 无运行数据 ✓
6. 无任务产出 ✓
7. 任务长期未完成 ✓
8. 关联覆盖率低 ✓
9. 有任务但无转化证据 ✓
10. 不同归因模型隔离 ✓
11. 同一转化去重 ✓
12. 不同规则隔离 ✓
13. 不同规则版本隔离 ✓
14. 历史诊断不可被覆盖 ✓
15. 诊断重复执行幂等 ✓
16. 证据快照可追溯 ✓
17. 不可计算原因正确 ✓
18. 跨品牌访问拒绝 ✓
19. 未授权角色拒绝 ✓
20. 只读角色权限正确 ✓
21. 建议状态转换合法 ✓
22. 非法状态转换拒绝 ✓
23. 人工审核历史完整 ✓
24. GET 无写入副作用 ✓
25. 不修改 M17/M18 规则状态 ✓
26. M14-M20 关键回归 ✓
27. API 只读查询结构与分页限制 ✓
28. 未知/非法阈值拒绝 ✓

M21 结果：**28 passed**（本地真实库）。

## 十、M14-M20 回归

`test_p4_m14_tracking.py`、`test_p4_m15_growth_performance.py`、`test_p4_m16_growth_execution.py`、`test_p4_m17_growth_automation.py`、`test_p4_m18_automation_simulation.py`、`test_p4_m19_automation_analytics.py`、`test_p4_m20_automation_conversion_attribution.py` 全部通过（本地真实库）。

后端全量（`python -m pytest -q`，本地真实库）：**1039 tests，1036 passed，3 skipped，0 failed**（407s）。期间 `test_stage16_1_1_bidirectional_auth.py::test_illegal_cross_org_revoke` 曾出现一次失败，已复核：

1. 该文件单独运行通过；与 M21 测试同批运行通过；
2. 在授权基线 `9f7fe9f`（暂存 M21 全部改动）上全量通过；
3. 恢复 M21 改动后重跑全量通过。

结论：该失败为既有测试对执行顺序的偶发敏感，未被 M21 引入，未做任何修改。

## 十一、CI 三 Job

CI Run：`50240981452`，HEAD `063d7c494d17c36a1574f1428107e2996795a864`，Run 总体 `success`，三个 Job 逐一核实：

| Job | 结果 | 关键输出 |
| --- | --- | --- |
| Backend Tests (pytest) | success | `1036 passed, 3 skipped, 61 warnings in 277.18s` |
| Database Migrations (Alembic + pgvector) | success | 迁移 up / down / 单 head 校验通过 |
| Frontend Checks (tsc + Vitest + Next build) | success | `Test Files 22 passed (22)`，tsc 与 Next.js production build 均通过 |

过程记录：本次 M21 前端用例在前几轮 CI 中逐步修正（mock 路由前缀抢先匹配、详情接口查询串、审核后状态回填、多实例渲染清理），最终由上述 Run 全绿；以真实 Run ID 为准，未用本地结果冒充 CI。

## 十二、未验证事项

- 前端 `tsc --noEmit`、`vitest`、`next build` **未在本机执行**（本机无 Node.js），结论以上表 CI `Frontend Checks` 为准。
- 前端新增 8 个 vitest 用例仅在 CI 中执行，本地 `NOT_VERIFIED`。
- 大样本（十万级运行记录）下的诊断查询性能 `NOT_VERIFIED`。
- 阈值默认值基于工程经验，未做过历史数据回测调参 `NOT_VERIFIED`。

## 十三、非阻断记录（本轮不扩大范围）

- 诊断只对**当前规则版本**生成；历史版本需人工指定版本后才能回溯诊断（当前未开放版本参数）。
- `overview` 的 `recent_diagnostics` 固定取最近 10 条，未做分页。
- 建议标题与文案目前为固定模板，未做多语言。

## 十四、安全边界自检

| 红线 | 状态 |
| --- | --- |
| 自动修改规则 / 触发条件 / 动作参数 | 未实现（代码中无任何写规则表路径） |
| 自动启用 / 暂停 / 禁用规则 | 未实现 |
| 自动发布规则版本 / 绕过 M18 仿真 | 未实现 |
| 自动创建或执行任务 / 投放广告 / 扣款改预算 | 未实现 |
| 自动批准内容或增长决策 | 未实现 |
| 执行任意用户代码 | 未实现 |
| 人工接受建议改变规则配置 | 否（测试 25 断言规则快照与仿真记录不变） |

## 交付摘要

| 项 | 值 |
| --- | --- |
| 授权基线 | `9f7fe9f5e80c39885b199a1458750788893f50b7` |
| 功能提交 SHA | `c42804c`（feat(P4-M21)） |
| 功能提交前 HEAD | `c42804c4`（含全部功能代码、迁移、测试、前端与报告） |
| 验证通过的最终 HEAD | `063d7c494d17c36a1574f1428107e2996795a864` |
| 提交总数 | 7（1 个功能提交 + 6 个前端测试修正提交，均只改测试/渲染防御，不改业务逻辑） |
| 新增测试 | 后端 28 项（真实数据库）；前端 8 项 vitest 用例 |
| 后端全量 | 1039 tests / 1036 passed / 3 skipped / 0 failed（本地）；CI 一致 |
| 前端全量 | 22 个测试文件全部通过（CI） |
| 最终 HEAD | `9dba8651344ac611a3d46ae48f3dad8bdfd84c94`（已验证）；本报告的 CI 回填以文档提交追加，其后仅新增文档改动，不含代码变更 |
| 最终 HEAD CI Run | `50242250070`：Backend Tests / Database Migrations / Frontend Checks 均 success |
| CI Run ID（功能代码验证） | `50240981452` |
| Backend Tests | success |
| Database Migrations | success |
| Frontend Checks | success |
| 未验证事项 | 大样本诊断查询性能、阈值默认值回测调参 |

> 说明：报告文件随最终提交更新，因此最终 HEAD 会包含本报告的 CI 回填内容；功能代码自 `c42804c` 起未再变更业务逻辑，`7a09a3b`–`063d7c4` 仅调整前端测试与一处渲染可选链防御。
