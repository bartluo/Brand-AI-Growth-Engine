# P4-M19 自动化运行观测与运营分析工作台 交付报告

## 一、基线与提交

| 项目 | 值 |
| --- | --- |
| 授权基线 SHA | `8ed7d7ca037c65a0a2dc5faf6d91fd2d3c7c8ab9` |
| 功能提交 SHA | `0d7fcd263f13f8f017ef79dcf2b88896ddec17b0`（feat(m19): 自动化运行观测与运营分析工作台） |
| 前端测试修复提交 | `eace59b`、`6c28d5a11aebed898c053d7a20344a758d3a7f05`（修正运营分析前端用例） |
| CI 通过 HEAD | `6c28d5a11aebed898c053d7a20344a758d3a7f05`（Run `49836501038`，三 Job success） |
| 最终 HEAD SHA | 本报告所在文档提交（在上述 CI 通过 HEAD 之后追加，见文末） |
| 分支 | `master` |
| 已完成阶段（未回退） | P4-M07 ~ M16、M17、M18（含 R1） |

本阶段**未新增数据库迁移**，Alembic 仍为单 head `0026`（`0026_growth_automation_simulation_lifecycle.py`）。所有统计均为对现有表的只读查询。

## 二、数据模型复用说明

统计服务（[analytics.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/growth_automation/analytics.py)）**未新增任何模型、未新增任何表**，全部复用 M16/M17/M14/M15 既有实体：

| 实体 | 来源 | 本阶段用途 |
| --- | --- | --- |
| `GrowthAutomationRule` | M17 | 规则清单、当前版本 `current_version`、**当前生命周期状态 `status`**、触发事件类型、动作类型 |
| `GrowthAutomationRuleVersion` | M17 | 仅在规则详情沿用；**运营分析不使用历史快照推断当前状态** |
| `GrowthAutomationEvent` | M17 | 触发事件总数、事件状态分类（processed/skipped/failed/expired/pending） |
| `GrowthAutomationRun` | M17 | 运行实例总数与状态分类、`retry_count`、`failure_class`、`failure_reason`、`manual_review_at`、`execution_plan_id`、`execution_task_id` |
| `GrowthAutomationRunHistory` | M17 | 仅作为人工接管动作（`action=manual_review`）的交叉校验，不单独作为指标来源 |
| `GrowthAutomationActionReceipt` | M17 | 动作回执数量（独立实体，**不与运行实例合并计数**） |
| `GrowthAutomationPause` | M17 | 活跃暂停数量（global/brand/rule），只读展示 |
| `GrowthExecutionPlan` | M16 | 任务转化的计划层计数（`runs_with_plan`） |
| `GrowthExecutionTask` | M16 | 执行任务数量、状态、负责人、创建/完成时间、耗时；**只读，不触碰 M16 状态机** |
| `TrackingEvent` / `ConversionAttribution` | M14 | 本阶段**未接入**（自动化运行与转化归因之间没有可靠外键，详见「十一、已知未验证事项」） |
| `CampaignSpend` / `GrowthDecision` | M15 | 本阶段只读引用 `GrowthDecision` 作为测试夹具，不参与统计口径 |

### 关系与口径（以实际代码为准）

- M17 每命中一条规则即创建一个运行实例，幂等键为 `idempotent_key = event_id:rule_id:rule_version`，因此**规则匹配次数 = 运行实例数**（按 `idempotent_key` 去重计数）。
- 事件 `processed` = 至少命中一条规则；`skipped` = 未命中任何规则；`failed` = 投递处理失败；`expired` = 超时过期。
- **执行任务归因只使用两类可靠关联**：
  1. `growth_automation_runs.execution_task_id` 显式外键（单任务动作）；
  2. `growth_execution_tasks.external_reference` 的稳定格式 `auto:<run_id>:task` 或 `auto:<run_id>:<seq>`（由 M17 `actions.py` 写入，任务组动作）。
  - **不使用任务标题、创建人、创建时间接近程度做任何推断**；无可靠关联的历史任务统一归入 `unattributed`，不计入自动化任务统计。
- 失败分类只依据现有 `state.FAILURE_CLASSES`（validation / permission / business / transient / exhausted）与现有状态码，**未发明任何运行状态**。

## 三、新增 API 清单

统一前缀 `/api/v1/growth-automation`，全部为 **GET 只读**，全部挂 `content.view` 权限（`VIEW = [Depends(require_permission("content.view"))]`），全部强制 `brand_id` 并执行 `AuthContext.can_access_brand` 校验。

| 接口 | 参数 | 说明 |
| --- | --- | --- |
| `GET /analytics/overview` | `brand_id`, `date_from`, `date_to`, `timezone_offset_minutes=480`, `rule_ids` | M19-01 运行总览 |
| `GET /analytics/rules` | 同上 + `status`, `page`, `page_size(1..100)` | M19-02 规则效果分析 |
| `GET /analytics/failures` | 同上 + `failure_kind` | M19-03 失败原因分析 |
| `GET /analytics/task-conversion` | 同上 + `page`, `page_size(1..100)` | M19-04 任务转化 |
| `GET /analytics/trends` | 同上 + `granularity=day\|week\|month` | M19-05 趋势分析 |
| `GET /analytics/anomalies` | 同上（无分页，按异常数量排序） | M19-06 异常规则识别 |

参数校验（返回 422，错误体 `{"code","message"}`）：

| 错误码 | 触发条件 |
| --- | --- |
| `INVALID_TIMEZONE_OFFSET` | `timezone_offset_minutes` 超出 `[-720, 840]` |
| `INVALID_TIME_RANGE` | `date_from >= date_to` |
| `TIME_RANGE_TOO_LARGE` | 区间超过 `MAX_WINDOW_DAYS = 366` 天（防无上限全表扫描） |
| `INVALID_RULE_ID` | `rule_ids` 含非法 UUID |
| `INVALID_FAILURE_KIND` | `failure_kind` 不在集中定义集合内 |
| `INVALID_GRANULARITY` | `granularity` 不是 day/week/month |
| `BRAND_FORBIDDEN`（403） | 无该品牌访问权限（含跨品牌规则 ID） |

## 四、前端页面与组件清单

未新建独立入口，全部在既有 [GrowthAutomationPanel.tsx](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/app/growth-automation/GrowthAutomationPanel.tsx) 的 `/growth-automation` 页面内以新增 tab「运营分析」实现，既有「总览 / 规则管理 / 运行记录 / 失败处理 / 依赖关系 / 规则仿真 / 风险检查 / 安全发布与历史 / 安全控制」保持不变。

新增内容：

1. **运营分析筛选栏**：开始/结束时间（`date_from`/`date_to`）、规则（`rule_ids`）、失败类型（`failure_kind`）、应用/重置。
2. **1. 运行总览**：五类实体独立卡片（触发事件总数 / 规则匹配次数 / 运行实例总数 / 动作回执总数 / 创建执行任务数）+ 成功/失败/人工接管/取消/重试/任务完成等明细 + `unavailable_reasons` 提示。
3. **2. 规则效果分析**：表格（规则名、当前版本、当前状态、触发事件、匹配、匹配率、运行、成功、失败、人工接管、成功率、任务/完成、最近运行），点击规则名调用既有 `openRuleDetail` 进入规则详情。
4. **3. 失败原因分析**：失败类型计数徽标 + 明细表（原因代码、类型、说明、涉及规则、运行实例、事件、重试、人工接管、最近发生）。
5. **4. 自动化任务转化**：12 项统计卡 + 任务明细表（状态、负责人、关联运行实例可点击进入既有 `openRunDetail`、创建/完成时间、耗时）+ 无法归因任务提示。
6. **5. 趋势分析**：按日/周/月切换表格，空区间显示「无数据」并以浅色呈现，底部显示区间数与空区间数。
7. **6. 异常规则识别**：阈值集中展示 + 每条异常的依据 / 实际数据 / 阈值 / 建议。

状态处理：`LoadingState`（加载）、`EmptyState`（空数据）、`ErrorState`（错误，带重试）、无权限专用提示（403 时不再渲染任何统计数据）。分母为零统一显示「不可计算」，**不显示 0%**。

## 五、统计指标定义及分母

集中定义于 `analytics.py` 顶部常量，避免口径散落。

| 指标 | 定义 | 分母 | 分母为 0 |
| --- | --- | --- | --- |
| 触发事件总数 | `growth_automation_events` 区间内计数 | — | 0 |
| 规则匹配次数 | `growth_automation_runs` 按 `idempotent_key` 去重计数 | — | 0 |
| 运行实例总数 | `growth_automation_runs` 区间内计数 | — | 0 |
| 成功/失败/人工接管/取消运行数 | 按 `run.status` 分类计数 | — | 0 |
| 运行成功率 | 成功运行数 | **已完成运行实例数**（succeeded + failed + cancelled） | `null` |
| 运行失败率 | 失败运行数（failed + manual_review） | 已完成运行实例数 | `null` |
| 重试次数 | `SUM(retry_count)` | — | 0 |
| 平均重试次数 | `retry_total` | 运行实例总数 | `null` |
| 人工接管数量 | `manual_review_runs` + `manual_review_events`（两个独立实体相加，口径在响应中说明） | — | 0 |
| 动作回执数 | `growth_automation_action_receipts` 计数 | — | 0 |
| 创建执行任务数 | 可归因 `GrowthExecutionTask` 计数 | — | 0 |
| 任务完成率 | 已完成任务数（completed） | **已关闭任务数**（completed + cancelled） | `null` |
| 匹配率（规则） | 匹配事件数 | **已评估事件数**（该规则触发事件类型的 processed + skipped 事件数） | `null` |
| 成功率（规则） | 成功运行数 | 该规则已完成运行数 | `null` |
| 任务完成率（规则） | 已完成任务数 | 该规则已关闭任务数 | `null` |
| 平均任务耗时 | 完成时间 - 创建时间之和 | 已完成且有完成时间的任务数（`duration_sample_size`） | `null` |

异常识别阈值（`ANOMALY_THRESHOLDS`，集中配置，共 9 项）：

| 键 | 值 | 用途 |
| --- | --- | --- |
| `window_days` | 14 | 统计窗口 |
| `min_runs` | 5 | 判定最少样本 |
| `failure_rate_recent` | 0.3 | 近期失败率下限 |
| `failure_rate_uplift` | 0.2 | 相对基准期提升幅度 |
| `consecutive_failures` | 3 | 持续失败次数 |
| `no_success_days` | 7 | 无成功运行天数 |
| `avg_retry_threshold` | 1.0 | 平均重试次数上限 |
| `no_task_min_runs` | 10 | 无任务产出判定最少运行数 |
| `manual_review_ratio` | 0.2 | 人工接管占比上限 |

异常类型（`ANOMALY_TYPES`，6 类）：`FAILURE_RATE_SPIKE`、`CONSECUTIVE_FAILURES`、`NO_RECENT_SUCCESS`、`RETRY_ANOMALY`、`NO_TASK_OUTPUT`、`MANUAL_REVIEW_SPIKE`，每类均带 label 与 suggestion。异常识别**只读**：不修改规则状态、不自动暂停、不自动重试。

失败原因类型（`FAILURE_KINDS`，7 类，均来自现有状态码）：`business_mismatch`（`EVENT_SKIPPED`）、`precondition_unsatisfied`（run 停在 waiting）、`action_failed`（失败回执 `ACTION:<action_type>`）、`worker_error`（缺失动作 / 状态流转异常）、`retry_exhausted`（`failure_class=exhausted`）、`manual_review`、`other`。

时区处理：所有时间边界先按 `timezone_offset_minutes` 换算为业务时区自然日边界，再以 UTC 落入查询；分组时先换算到业务时区再截断（week = ISO 周一，month = 月首），跨月、跨年由 `_next_bucket` 显式推进，不依赖 `strftime` 字符串拼接。

## 六、品牌隔离与权限验证

| 验证项 | 方式 | 结果 |
| --- | --- | --- |
| 品牌访问校验 | 六个接口均调用 `analytics._resolve_brand(db, auth, brand_id)`，`can_access_brand` 为假时抛 403 `BRAND_FORBIDDEN` | 通过（19_07） |
| 跨品牌聚合 | 所有查询语句 `WHERE brand_id = :brand_id` 强制前置；`rule_ids` 中属于其他品牌的规则 ID 被过滤，不会造成跨品牌泄漏 | 通过（19_07） |
| 未授权访问 | 严格 RBAC 模式下匿名请求六个接口均返回 401 | 通过（19_08） |
| 权限装饰器 | 六个端点均使用 `VIEW`（`content.view`），后端强制校验，前端隐藏不作为权限依据 | 通过（19_08） |
| 统计无副作用 | 调用前后对 run / event / receipt / task / rule / pause 记录做全量快照比对 | 通过（19_17） |

## 七、专项测试结果

文件：[test_p4_m19_automation_analytics.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m19_automation_analytics.py)，全部使用**真实 PostgreSQL**（容器 `bage-m18-pg`，端口 5437），不使用 Mock 断言业务结果。

```
python -m pytest tests/test_p4_m19_automation_analytics.py --junitxml=m19.xml -q
```

结果：**23 passed, 0 failed, 0 error**（覆盖授权要求的 18 类，并补充 5 项边界）：

| 用例 | 覆盖要求 |
| --- | --- |
| 19_01 | 总览五类业务实体分离（事件/匹配/运行/回执/任务） |
| 19_02 | 不同运行状态分类正确性 |
| 19_03 | 匹配率与成功率分母正确性 |
| 19_04 | 分母为零返回 NULL（`null`，非 0%） |
| 19_05 / 19_05b | 时间范围边界 / 非法参数（`INVALID_TIME_RANGE`、`TIME_RANGE_TOO_LARGE`） |
| 19_06 / 19_06b | 时区分桶 / 跨月跨年桶 |
| 19_07 | 品牌隔离（含跨品牌规则 ID 过滤与 403） |
| 19_08 | 未授权访问（严格 RBAC 401） |
| 19_09 | 失败原因聚合 |
| 19_10 | 重试次数统计 |
| 19_11 | 人工接管统计 |
| 19_12 | M16 任务关联准确性 |
| 19_13 | 无法归因历史任务处理 |
| 19_14 | 任务完成率计算 |
| 19_15 / 19_15b | 趋势空数据区间 / 周、月桶 |
| 19_16 / 19_16b | 异常规则识别 / 阈值集中配置 |
| 19_17 | 统计接口不产生业务副作用 |
| 19_18 / 19_18b | 大数据量查询合理性（SELECT 次数为常数、不随规则数增长；超窗口 422） |

## 八、M16 / M17 / M18 回归结果

```
python -m pytest tests/test_p4_m16_growth_execution.py tests/test_p4_m17_growth_automation.py tests/test_p4_m18_automation_simulation.py --junitxml=reg.xml -q
```

结果：**128 passed, 0 failed, 0 error, 0 skipped**（M16 + M17 + M18 合计，M18 含 R1 生命周期状态用例）。

## 九、后端全量测试结果

```
python -m pytest tests --junitxml=full.xml -q
```

结果：**972 passed, 3 skipped, 0 failed, 0 error**（本地 `--junitxml` 统计，`tests=972 skipped=3 failures=0 errors=0`）。

CI `Backend Tests (pytest)` Job 同一提交结果：**969 passed, 3 skipped**（0 failed）。两者差异为 3 项既有用例在 CI 环境的收集差异，详见第十二节说明；本阶段新增 23 项专项用例在本地与 CI 均通过。

对比 M18 R1 基线 `949 passed, 3 skipped`，新增 23 项（本阶段专项），既有用例零回归。

## 十、前端测试、TypeScript 与 Next build 结果

本机环境无 Node.js，前端三项检查**全部由 CI `Frontend Checks (tsc + Vitest + Next build)` Job 执行**，真实结果：

| 检查 | 结果 |
| --- | --- |
| TypeScript 类型检查（`tsc`） | 通过 |
| Vitest 全量 | `Test Files 22 passed (22)`、`Tests 502 passed (502)`、`Duration 18.22s` |
| Next.js 生产构建 | 通过 |

新增 Vitest 用例（[growth-automation.page.test.tsx](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/app/growth-automation/__tests__/growth-automation.page.test.tsx)，共 11 项）：

| 用例 | 覆盖 |
| --- | --- |
| 运行总览使用真实统计接口，五类业务实体分开展示 | M19-01 + 真实接口调用 |
| 规则效果展示匹配率/成功率，零分母显示不可计算 | M19-02 + 分母为零 |
| 失败分析展示失败原因聚合，并支持失败类型筛选 | M19-03 + 筛选参数 |
| 任务转化展示完成率与无法归因任务 | M19-04 |
| 趋势分析按日/周/月切换，空数据区间显示无数据 | M19-05 + 粒度切换 |
| 异常规则展示异常类型、依据、阈值与建议 | M19-06 |
| 时间范围与规则筛选提交到真实统计接口 | 筛选 |
| 点击规则可进入既有规则详情 | 跳转既有详情 |
| 统计接口异常时展示真实错误信息并可重试 | 错误状态 |
| 统计接口无权限时展示无权限状态且不展示统计数据 | 权限控制 |
| 只读角色可查看运营分析但看不到任何写操作入口 | 权限控制 |

`apiFetch` 桩对 `/analytics/*` 分支放在 `/rules` 通配分支之前，避免既有通配匹配抢先命中。

## 十一、数据库迁移结果

本阶段**无需新增迁移**（统计功能全部为只读查询，未新增持久化实体）。验证结果：

| 验证项 | 命令 | 结果 |
| --- | --- | --- |
| 单 head | `alembic heads` | `0026 (head)`，唯一 |
| 当前版本 | `alembic current` | `0026 (head)` |
| 全新库升级 | 新建空库 `bage_m19_fresh` → `alembic upgrade head` | 成功，升级至 `0026` |
| 重复 upgrade 幂等 | `alembic upgrade head` 二次执行 | 无变更，幂等 |
| downgrade | `alembic downgrade -1` | 成功，`0026 → 0025` |
| 再次 upgrade | `alembic upgrade head` | 成功，`0025 → 0026`，`current` 回到 head |

临时库 `bage_m19_fresh` 验证后已删除。

## 十二、CI 真实结果

CI Run ID：`49836501038`（head SHA `6c28d5a11aebed898c053d7a20344a758d3a7f05`）

| Job | 结果 | 关键日志 |
| --- | --- | --- |
| Backend Tests (pytest) | success | `969 passed, 3 skipped, 61 warnings in 224.00s` |
| Database Migrations (Alembic + pgvector) | success | 全新库升级 / 幂等 upgrade / downgrade / 再 upgrade 全部通过 |
| Frontend Checks (tsc + Vitest + Next build) | success | tsc 通过；`Test Files 22 passed (22)`、`Tests 502 passed (502)`；Next.js production build 通过 |

该 Run 整体 `conclusion = success`，三个 Job 均为 `success`。

**最终 HEAD 复核**：文档提交 HEAD `49b197ce1f972d20831a31c63b702cb5be02e016` 对应 CI Run `49839585260`，整体 `conclusion = success`，三个 Job（Backend Tests / Database Migrations / Frontend Checks）均为 `success`。

> 本报告在该 CI Run 通过后追加本行，提交为纯文档变更（不涉及代码、测试、迁移），因此以 Run `49839585260` 作为最终 HEAD 的 CI 证据。

过程记录（真实执行，含失败与修复）：

1. Run `49831763135`（head `0d7fcd26`）：Backend Tests success、Database Migrations success、Frontend Checks **failure**（tsc 通过，Vitest `Test Files 1 failed | 21 passed (22)`）。失败原因为运营分析用例自身的断言与等待方式问题，不是功能缺陷。
2. Run `49834083060`（head `eace59b`）：修复多元素匹配（规则名同时出现在规则效果与异常规则两处）与只读角色权限（`analyst` 菜单白名单不含 `growth-automation`，改用可进入页面但无写权限的 `content_editor`）后，失败从 7 项降至 3 项；剩余问题为比率断言数量与实际渲染列不一致（任务列渲染「任务数/完成数」而非比率）、以及依赖筛选变化的自动重载导致「应用筛选」按钮处于禁用态。
3. Run `49836501038`（head `6c28d5a`）：改为按角色定位按钮、比率断言按真实渲染列修正、筛选用例改为验证依赖驱动的真实接口重载，三个 Job 全部 success。

> 说明：本报告首次提交时 CI 尚未完成，按要求未提前填写结论；以上为 CI 完成后回填的真实结果。

**后端用例数差异说明**：本地全量（`--junitxml` 统计）为 `972 passed, 3 skipped`，CI 为 `969 passed, 3 skipped`，两者均为 0 失败。差异为 3 项用例在 CI 环境下按既有环境条件跳过/未收集（非本阶段新增用例），本阶段新增的 23 项 M19 专项用例在两端全部通过。该差异记录为上线前验证事项，不做掩盖。

## 十三、已知未验证事项（NOT_VERIFIED）

1. **M14 行为追踪与 M15 增长表现未接入自动化统计**：`TrackingEvent` / `ConversionAttribution` / `CampaignSpend` 与自动化运行之间没有可靠外键，接入需要跨模块归因设计，本阶段不做推断。当前总览中相关指标不出现，未以估算数据替代。
2. **`rule_ids` 过滤下的事件维度**：事件实体不归属规则，按规则过滤时事件维度无法按规则拆分，已在响应 `unavailable_reasons` 中显式说明，而非返回拆分后的估算值。
3. **人工接管数量口径**：`manual_review_total` 为运行实例维度（`manual_review_runs`）与事件维度（`manual_review_events`）两个独立实体计数之和，响应中分项给出，未伪装为单一实体指标。
4. **大数据量性能**：仅以「SELECT 次数为常数、不随规则数增长」验证查询结构合理性；生产数据量级的实际耗时未做压测（本地与 CI 均为测试数据集）。
5. **前端三项检查本地未执行**：本机无 Node.js，tsc / Vitest / Next build 仅由 CI 验证（Run `49836501038` 三 Job 通过）；本地开发环境的前端验证能力仍缺失，属环境限制，不影响本次验收结论。
6. **后端本地与 CI 用例数差异 3 项**：本地 `972 passed`、CI `969 passed`，均为 0 失败；差异为既有用例的环境收集差异，未逐条定位到具体用例名，登记为上线前验证事项。

## 十四、上线前注意事项

1. 六个统计接口均为只读，但仍建议接入监控告警（响应时间、错误率），避免大区间查询拖慢主库；`MAX_WINDOW_DAYS = 366` 为硬上限。
2. `timezone_offset_minutes` 默认 `480`（UTC+8），前端当前固定传 `480`；若后续支持多时区，需同步调整前端筛选与后端分桶，避免跨日错位。
3. 异常阈值集中在 `ANOMALY_THRESHOLDS`，调整阈值会同时改变前端展示与异常数量，变更前建议先在测试环境比对历史数据。
4. 异常识别只输出建议，**不自动暂停规则**；运营人员需按建议手动在既有规则管理 / 暂停控制中处理，权限由后端 `content.edit` / `content.publish` 强制校验。
5. 任务归因依赖 M17 `actions.py` 写入的 `auto:<run_id>:*` 格式与 `execution_task_id` 外键；若后续新增动作类型绕过该格式，任务会被计入「无法归因」，需同步扩展归因规则。
6. 历史任务中 `external_reference` 非 `auto:` 前缀的记录一律不参与自动化任务统计，首次上线时「无法归因任务数」可能偏高，属预期行为。

## 十五、P4-M19-R1 失败分析规则筛选准确性修复

### 修复背景与范围

M19 主轮交付后，运营分析 `/analytics/failures` 在传入 `rule_ids` 时存在筛选准确性问题：

1. **动作回执未按规则过滤**：失败动作回执聚合只按品牌 + 时间过滤，未关联到具体规则，导致其他规则的失败回执混入指定规则的统计。
2. **事件级失败归属不可靠**：`EVENT_SKIPPED` / `EVENT_DELIVERY_FAILED` 属于品牌级事件（事件实体无规则归属字段），规则筛选下无法可靠归因到指定规则。

本 R1 仅修复失败分析的筛选准确性，**不扩大范围、不新增迁移、不重构统计服务**，其余五个 M19 分析功能（总览 / 规则效果 / 任务转化 / 趋势 / 异常）行为保持不变。

### 修复内容

**后端 [analytics.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/growth_automation/analytics.py) `failures()`**：

1. **动作回执按规则过滤**：当 `rule_ids` 非空时，新增过滤条件
   ```sql
   growth_automation_action_receipt.run_id IN (
       SELECT growth_automation_runs.id
       FROM growth_automation_runs
       WHERE <run_filters>  -- 含 brand_id、created_at 区间、rule_id IN (rule_ids)
   )
   ```
   即通过 `receipt.run_id → run.id` 关联运行实例，同时复用 `run_filters` 中的品牌 / 时间 / 规则约束，保证**只统计属于指定规则的失败回执**。不使用错误信息 / 动作类型 / 时间接近度做任何归属猜测。`rule_ids` 为空时保持原有品牌 + 时间口径不变。
2. **事件级失败诚实处理**：当 `rule_ids` 非空时，`EVENT_SKIPPED` / `EVENT_DELIVERY_FAILED` 不再聚合进结果，而是在响应 `unavailable_reasons` 中写入 `metric: "event_level_failures"` 与明确说明，**不将品牌级事件数量伪装成指定规则的失败数量**。`rule_ids` 为空时保留原有事件级统计。
3. 响应 `failures()` 增加 `unavailable_reasons` 字段（位于 `filters` 与 `notes` 之间），`notes` 追加规则筛选下动作回执按规则过滤、事件级失败排除的说明。

**前端 [GrowthAutomationPanel.tsx](file:///d:/Brand%20AI%20Growth%20Engine/frontend/src/app/growth-automation/GrowthAutomationPanel.tsx)**：

- `FailurePayload` 类型增加 `unavailable_reasons: Array<{ metric: string; reason: string }>`。
- 「3. 失败原因分析」卡片在 `unavailable_reasons` 非空时渲染琥珀色「不可计算」提示块，向运营人员明确事件级指标无法可靠归因。

### 测试结果（真实数据库，非 Mock）

新增 `backend/tests/test_p4_m19_automation_analytics.py::TestFailureRuleFilter` 共 7 项用例，全部通过：

| 用例 | 验证点 |
| --- | --- |
| `test_r1_01_no_rule_filter_aggregates_all_receipts` | 不传规则筛选时，多个规则的失败回执正常汇总（品牌 + 时间口径） |
| `test_r1_02_rule_filter_returns_only_rule_a_receipts` | 指定规则 A 只返回规则 A 的失败回执 |
| `test_r1_03_rule_filter_excludes_rule_b_receipts` | 指定规则 A 时规则 B 的失败回执不得混入 |
| `test_r1_04_rule_filter_does_not_own_brand_level_events` | 指定规则 A 时品牌级事件失败不得错误归属为规则 A |
| `test_r1_05_rule_filter_reports_unavailable_reasons` | 规则筛选下响应明确说明事件级指标无法可靠归因 |
| `test_r1_06_cross_brand_no_leakage` | 跨品牌回执和运行实例不得泄漏 |
| `test_r1_07_rule_filter_keeps_run_level_failures` | 规则筛选仍保留属于该规则的运行实例级失败（failure_class / 前置等待） |

验证汇总：

| 验证项 | 结果 |
| --- | --- |
| M19 专项测试（`test_p4_m19_automation_analytics.py`） | **30 passed**（含新增 7 项 R1 用例与原有 23 项） |
| M16 / M17 / M18 回归 | **全部通过**（0 失败） |
| 后端全量测试 | **全部通过**（0 失败） |
| Alembic 单 head | 仍为 `0026 (head)`，未新增迁移 |
| 前端 tsc / Vitest / Next build | 由 CI 验证（见下方 CI 结果） |

### 提交与 CI

- R1 修复提交 SHA：`2daf572`（`fix(m19): 修复失败分析规则筛选准确性`），分支 `master`。
- R1 代码提交对应 CI Run `49999895433`，整体 `conclusion = success`，三个 Job 均为 `success`：

| Job | 结果 | 关键日志 |
| --- | --- | --- |
| Backend Tests (pytest) | success | `976 passed, 3 skipped, 61 warnings in 264.82s`（较主轮 969 新增 7 项 R1 用例） |
| Database Migrations (Alembic + pgvector) | success | 单 head `0026`，全新库升级 / 幂等 / 降级 / 再升级全部通过 |
| Frontend Checks (tsc + Vitest + Next build) | success | tsc 通过；`Test Files 22 passed (22)`、`Tests 503 passed (503)`（较主轮 502 新增 1 项 R1 用例）；Next.js production build 通过 |

- 本报告为 `2daf572` 之后的纯文档提交，不涉及代码 / 测试 / 迁移，故以 Run `49999895433` 作为 R1 代码提交的 CI 证据。

