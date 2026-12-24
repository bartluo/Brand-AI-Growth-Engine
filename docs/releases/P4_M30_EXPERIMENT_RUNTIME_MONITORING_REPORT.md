# P4-M30 增长实验运行监控与异常治理交付报告

## 1. 基线

- 仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 分支：`master`
- 授权基线 HEAD：`a24e0d206be2141d4715618178c1b72a5e1fad77`（P4-M29-R1 已验收关闭）
- 阶段终点功能/测试 HEAD：见第 11 节
- 阶段起点 Alembic 单 head：`0037`；阶段终点单 head：`0038`
- 前置：P4-M07～P4-M27、P4-M28（含 R1/R2/R3）、P4-M29（含 R1）已验收关闭。

## 2. 目标与闭环

建设「实验运行 → 数据采集 → 运行监控 → 异常识别 → 人工处理 → 恢复验证 → 结果分析」的完整运行监控与异常治理闭环：

```
实验运行/分配/事件  →  监控指标采集（只读 M28 源数据）
                    →  健康度评估与异常候选识别
                    →  自动巡检（幂等/并发/租约恢复）
                    →  异常去重落库 + 站内通知（复用 M24）
                    →  人工确认/调查/解决（权限 + 状态机 + 历史留痕）
                    →  下次巡检恢复验证（自动 resolved / reopened）
                    →  原始指标与结果分析（不修改 M28 不可变结果快照）
```

统计异常只作为风险提示与证据，**不自动调流、不切换变体、不宣布胜出、不修改预算、不自动发布或投放、不绕过 M28/M29 人工流程**。

## 3. 功能实现

### 3.1 新增文件

| 文件 | 作用 |
| --- | --- |
| [models/growth_experiment_monitoring.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/growth_experiment_monitoring.py) | 4 张表：`GrowthExperimentInspectionRun`、`GrowthExperimentHealthCheck`、`GrowthExperimentAnomaly`、`GrowthExperimentAnomalyHistory`；状态/类型常量、`ANOMALY_TRANSITIONS`、`MONITORING_RULE_VERSION="M30-R1"` |
| [alembic/versions/0038_experiment_runtime_monitoring.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/alembic/versions/0038_experiment_runtime_monitoring.py) | 迁移 `0038`（`down_revision="0037"`），创建 4 表、唯一约束与索引；`downgrade()` 可逆 |
| [growth_experiment_monitoring/rules.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/rules.py) | 规则版本、阈值常量、卡方上尾概率与 SRM 检验、`definitions()` 口径声明 |
| [growth_experiment_monitoring/metrics.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/metrics.py) | 只读采集实验分配、曝光/转化、访客去重、窗口事件、6 桶时间分布、延迟/新鲜度、变体明细与追溯字段 |
| [growth_experiment_monitoring/health.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/health.py) | 健康度状态判定、异常候选识别、局限性与口径输出、健康快照持久化 |
| [growth_experiment_monitoring/anomalies.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/anomalies.py) | 异常去重对账、恢复/复现状态流转、历史追加、M24 通知发送、人工处理动作与权限校验 |
| [growth_experiment_monitoring/inspection.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/inspection.py) | 巡检槽位生成、领取（`FOR UPDATE SKIP LOCKED`）、执行、租约恢复、失败隔离、幂等手动巡检 |
| [routers/growth_experiment_monitoring.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/growth_experiment_monitoring.py) | 11 个 REST 端点（只读 8 个、人工写操作 3 个 + 手动巡检） |
| [schemas/growth_experiment_monitoring.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/schemas/growth_experiment_monitoring.py) | `AnomalyActionRequest`、`ManualInspectionRequest`（`extra="forbid"`） |
| [tests/test_p4_m30_experiment_runtime_monitoring.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m30_experiment_runtime_monitoring.py) | 23 项真实 PostgreSQL + 真实 FastAPI 专项用例，覆盖 24 项验收要求 |
| [ExperimentMonitoringPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentMonitoringPanel.tsx) | 前端实验运行监控与异常治理面板 |
| [m30.monitoring.test.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/__tests__/m30.monitoring.test.tsx) | 9 项前端专项 Vitest 用例 |

### 3.2 修改文件（最小兼容改动）

| 文件 | 改动 |
| --- | --- |
| [models/\_\_init\_\_.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/__init__.py) | 导出 4 张新表模型 |
| [main.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/main.py) | 注册 `growth_experiment_monitoring.router` 并整理路由导入顺序 |
| [worker/queue.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/worker/queue.py) | 新增 `run_experiment_monitoring`、`recover_stale_experiment_monitoring`，注册 ARQ `functions` 与 `cron_jobs` |
| [ExperimentsPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentsPanel.tsx) | 在实验详情区挂载 `ExperimentMonitoringPanel` |
| [experiments.page.test.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/__tests__/experiments.page.test.tsx) | mock 增加监控 API 空数据响应，避免影响既有 33 项用例 |

M28 分流/统计/快照语义、M29 决策执行闭环、M15 决策与 M16 计划/任务状态机、M24 通知与 M25-M27 执行基础设施均未改动；迁移 `0037` 未改动。

### 3.3 M30-1 健康度与运行指标

健康状态：`healthy` / `warning` / `critical` / `unavailable` / `insufficient_data`。判定顺序为采集链路缺失→`unavailable`、critical 异常→`critical`、high 异常→`warning`、全零事件→`unavailable`、样本不足→`insufficient_data`、存在候选→`warning`、否则 `healthy`。

所有指标返回 `brand_id`、`experiment_id`、`variant_id`（适用时）、`window_start`/`window_end`、`computed_at`、`data_source`、`rule_version`；数据缺失显式返回 `null` 与状态说明，不伪造零值。有效曝光/转化要求 assignment 与变体绑定一致，访客去重按 `visitor_id`；重复事件记入数据质量，不虚增访客数。

### 3.4 M30-2 流量分配与样本比例异常

- SRM：卡方拟合优度检验，`df = k - 1`，适用条件为总分配 `>= 200` 且各变体期望 `>= 5`；`alpha = 0.001`、`critical_alpha = 1e-6`。样本不足时不报 SRM，只给出不适用原因。
- 实际比例偏离预期超过 5 个百分点（warning）/ 15 个百分点（critical）记 `TRAFFIC_RATIO_DEVIATION`；样本不足（`total_assigned < 200`）时降级为 `low`，不把统计噪声放大为严重告警。
- 曝光率低于 50% 记 `EXPOSURE_MISSING` / `EXPOSURE_LOW`；单变体仅分配无有效曝光时显式区分转化未验证，不解释为真实零转化。
- 所有流量监控只读，不修改实验分流权重或变体状态。

### 3.5 M30-3 指标与数据质量监控

- 新鲜度：`> 60` 分钟 warning、`> 240` 分钟 critical（`FRESHNESS_STALE`）。
- 接收延迟：`effective_delay = max(ingestion_delay, max_ingestion_lag_minutes)`，`> 30` 分钟 warning、`> 120` 分钟 critical（`INGESTION_DELAY`）。
- 重复曝光占比 `> 30%`（`REPEAT_EXPOSURE_HIGH`）；窗口事件突增 `>= 5` 倍且 `>= 100` 条（`EXPOSURE_EVENT_SPIKE`）；曝光未绑定分配/变体不一致记 `EXPOSURE_NOT_BOUND_TO_ASSIGNMENT`。
- 变体有有效曝光但无有效转化记 `CONVERSION_ZERO_UNVERIFIED`（`medium`），状态为 `unverified`，明确不等同于零转化或采集失败。
- 实验运行中超过计划结束或观察窗口记 `EXPERIMENT_OVERDUE`（`low`），只提示人工评估。

### 3.6 M30-4 异常规则、去重与历史

异常按 `(brand_id, dedup_key)` 唯一约束去重；每个候选在 `reconcile_anomalies` 中先获取 `pg_advisory_xact_lock(hashtext(key))` 跨进程串行，创建分支用 `begin_nested()` 捕获 `IntegrityError`（savepoint 自动回滚，不回滚外层事务）。连续检出更新 `last_detected_at` 与 `occurrence_count`；异常恢复自动 `resolved`；已恢复异常再次检出转 `reopened`。

状态机 `ANOMALY_TRANSITIONS`（当前状态 → 允许动作）：

| 当前状态 | 允许动作 |
| --- | --- |
| `open` | `acknowledge` / `investigate` / `resolve` |
| `acknowledged` | `investigate` / `resolve` |
| `investigating` | `acknowledge` / `resolve` |
| `resolved` | 无 |
| `reopened` | `acknowledge` / `investigate` / `resolve` |

每次创建、状态变更、恢复、复现及被拒绝动作均追加 `GrowthExperimentAnomalyHistory`，只追加不可覆盖。

### 3.7 M30-5 自动巡检与并发恢复

- ARQ cron：`run_experiment_monitoring` 每 30 秒（`second={0,30}`）；`recover_stale_experiment_monitoring` 每分钟第 45 秒（`second=45`）。
- 巡检槽位以 `(brand_id, idempotency_key)` 去重；领取使用 `SELECT ... FOR UPDATE SKIP LOCKED` 加 `lease_token` 与 900 秒租约，支持多 Worker 并发与失败回收。
- 巡检状态区分 `succeeded` / `succeeded_with_anomalies` / `insufficient_data` / `failed`。Worker 执行异常只写运行记录并回滚健康写入，不污染健康结论；失败槽位被回收后可由下一次巡检接续。

### 3.8 M30-6 人工处理与通知

- 复用 M24 站内通知（`brand_recipients` / `effective_subscription` / `create_notification` / `deliver_pending`），按 `(brand_id, dedup_key)` 与订阅等级去重，通知失败不回滚异常记录；默认订阅不包含 `low`，`critical`/`high`/`medium` 风险按等级触达。
- 人工动作 `acknowledge` / `investigate` / `resolve` 需 `content.edit` 且通过 `auth.can_access_brand`；只读或跨品牌请求返回 403；非法状态转换追加 `rejected_<action>` 历史并返回 409。

### 3.9 M30-7 权限隔离与人工决策边界

- 查询端点需 `content.view`，写操作端点需 `content.edit`，全部经 `AuthContext.can_access_brand` 品牌隔离；`BrandAccessMiddleware` 与 `AuditMiddleware` 保持不变。
- 监控结论仅供人工研判；不提供任何自动调流/切变体/宣布胜出/改预算/自动发布/自动投放入口，不替代 M28 人工复核与 M29 决策审批。

## 4. REST API

前缀：`/api/v1/growth-experiment-monitoring`

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/experiments/{experiment_id}/health` | `content.view` | 健康度、异常候选、SRM、局限性、上次巡检时间与未解决异常数 |
| GET | `/experiments/{experiment_id}/metrics` | `content.view` | 完整监控指标、口径定义与追溯字段 |
| GET | `/experiments/{experiment_id}/traffic` | `content.view` | 流量分配、变体比例与 SRM 检验结果 |
| GET | `/anomalies` | `content.view` | 异常列表（品牌/实验/类型/等级/状态筛选 + 分页） |
| GET | `/anomalies/{anomaly_id}` | `content.view` | 异常详情 |
| GET | `/anomalies/{anomaly_id}/history` | `content.view` | 异常完整处理历史 |
| POST | `/anomalies/{anomaly_id}/acknowledge` | `content.edit` | 人工确认 |
| POST | `/anomalies/{anomaly_id}/investigate` | `content.edit` | 标记调查中（可填写备注/负责人） |
| POST | `/anomalies/{anomaly_id}/resolve` | `content.edit` | 人工解决（需填写处理说明） |
| GET | `/inspection-runs` | `content.view` | 巡检运行记录列表 |
| POST | `/inspections` | `content.edit` | 授权范围内手动触发一次巡检（只监控，不改变实验状态） |

## 5. 前端工作台

[ExperimentMonitoringPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentMonitoringPanel.tsx) 挂载在 `/experiments` 实验详情的 analytics 与结果快照区块之间，统一使用 `apiFetch` 与 `useBrands`：

- 展示健康状态、曝光/转化/数据质量卡片、SRM 与流量分布、变体明细、异常列表及筛选、处理历史、巡检运行记录；
- 支持手动巡检与确认/调查/解决动作，提交中禁用防重复；
- 完整覆盖加载态、空态、错误重试、403 无权限、数据不可用、样本不足；
- 品牌与实验切换时清理旧数据并重新请求，只读用户隐藏写操作入口。

## 6. 数据库迁移

- `0038_experiment_runtime_monitoring.py`：`down_revision = "0037"`，创建 4 张表；
  - `growth_experiment_inspection_run`：UQ `(brand_id, idempotency_key)`，含 `lease_token`、`lease_expires_at`、`status`、`trigger`、`summary`、`error_code`；
  - `growth_experiment_health_check`：健康状态、指标快照、异常候选、口径与规则版本；
  - `growth_experiment_anomaly`：UQ `(brand_id, dedup_key)`，含类型/等级/状态/首次与最近检出时间/出现次数/证据；
  - `growth_experiment_anomaly_history`：只追加的动作审计记录。
- `alembic heads` 单 head `0038`；本地已验证 `0037 → 0038 → 0037 → 0038` 可逆，CI 全新库执行 upgrade head / 重复 upgrade / downgrade base / 再 upgrade head。

## 7. 统计规则与口径版本

`MONITORING_RULE_VERSION = "M30-R1"`。核心阈值集中声明在 [rules.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/rules.py)：SRM `alpha=0.001`、`critical_alpha=1e-6`、总分配 `>= 200` 且各变体期望 `>= 5`；比例偏差 0.05/0.15；曝光率 0.5；新鲜度 60/240 分钟；延迟 30/120 分钟；重复曝光比 0.30；事件突增 5 倍且 >=100。默认观测窗口 60 分钟，事件时间分布 6 桶。

## 8. 真实测试结果

本地真实 PostgreSQL + 真实 FastAPI + 真实前端工具链：

| 项 | 结果 |
| --- | --- |
| M30 专项 `pytest tests/test_p4_m30_experiment_runtime_monitoring.py -q` | **23 passed**（覆盖 24 项要求，其中 11/12 合并于同一用例） |
| 后端全量 `pytest -q` | **1546 项收集，退出码 0，仅既有 3 skipped** |
| 前端专项 `vitest run src/app/experiments/__tests__/m30.monitoring.test.tsx` | **9 passed** |
| 前端全量 `tsc --noEmit` / `vitest run` / `npm run build` | **26 文件 624 passed；tsc 无错误；Next.js production build 成功** |
| Alembic 单 head `0038` + `0037↔0038` 降级/升级 | **通过** |
| Ruff（`E4,E7,E9,F`，本次新增源码文件） | **0 告警** |
| Mypy（`--follow-imports=silent`，本次新增源码文件） | **0 错误** |

### 8.1 M30 24 项要求与用例映射

| 要求 | 用例 |
| --- | --- |
| M30-01 健康实验 | `test_m30_01_healthy_experiment` |
| M30-02 无曝光数据不可用 | `test_m30_02_no_exposure_unavailable` |
| M30-03 零转化与缺失区分 | `test_m30_03_zero_conversion_distinguished_from_missing` |
| M30-04 小样本不报 SRM | `test_m30_04_srm_insufficient_sample_not_reported` |
| M30-05 正常比例无异常 | `test_m30_05_normal_ratio_no_anomaly` |
| M30-06 异常比例检出 | `test_m30_06_abnormal_ratio_detected` |
| M30-07 重复事件不去重访客虚增 | `test_m30_07_duplicate_events_no_visitor_inflation` |
| M30-08 接收延迟检出 | `test_m30_08_ingestion_delay_detected` |
| M30-09 跨品牌拒绝 | `test_m30_09_cross_brand_access_denied` |
| M30-10 无权限处理异常 | `test_m30_10_unauthorized_user_cannot_handle_anomaly` |
| M30-11 / 12 重复巡检去重与更新 | `test_m30_11_12_repeated_inspection_dedup_and_update` |
| M30-13 恢复自动解决 | `test_m30_13_recovery_resolves_anomaly` |
| M30-14 复现重新打开 | `test_m30_14_reappearance_reopens` |
| M30-15 并发巡检不重复 | `test_m30_15_concurrent_inspection_no_duplicate` |
| M30-16 通知幂等 | `test_m30_16_notification_idempotent` |
| M30-17 Worker 失败可恢复 | `test_m30_17_worker_failure_recoverable` |
| M30-18 多 Worker 状态一致 | `test_m30_18_multi_worker_state_consistent` |
| M30-19 非法状态转换拒绝 | `test_m30_19_illegal_transition_rejected` |
| M30-20 全动作审计历史 | `test_m30_20_audit_history_all_actions` |
| M30-21 手动巡检权限 | `test_m30_21_manual_inspection_permission` |
| M30-22 不绕过 M28/M29 人工流程 | `test_m30_22_monitoring_does_not_bypass_human_flow` |
| M30-23 M28 语义不变 | `test_m30_23_m28_semantics_intact` |
| M30-24 SRM 数学与 M29 语义 | `test_m30_24_srm_math_and_m29_semantics` |

## 9. 实施边界自查

- 未修改 M28 分流/统计/快照语义；未修改 M29 决策执行闭环；未修改 M15/M16 状态机；
- 未重新实现 M24 通知或 M25-M27 执行基础设施，采用只读复用；
- 未新增自动调流/切变体/宣布胜出/改预算/自动发布/自动投放能力；
- 未绕过 M28/M29 人工流程；未启动 M31。

## 10. 已知限制

- 异常判定基于当前规则版本 `M30-R1` 的显式阈值，仅作运行风险提示，不构成因果证明或实验有效性裁决；
- M24 默认订阅不含 `low` 等级，`low` 风险仅入库与前端展示，不触发站内通知；
- 巡检为每 30 秒一次的定时轮询，非事件级实时流；业务高峰下延迟上限由 ARQ 队列与 Worker 容量决定。

## 11. 提交与 CI

- 分阶段提交（功能与报告分离）：
  1. `324c704` `feat(m30): 增长实验运行监控模型、迁移与核心健康度/异常服务`
  2. `7ca05a2` `feat(m30): 自动巡检 Worker 与并发幂等租约保护`
  3. `6ef72a7` `feat(m30): 监控 REST API 与前端实验运行监控/异常治理工作台`
  4. `258f69a` `test(m30): 真实 PostgreSQL 专项测试与前端监控面板测试`
  5. `dfa3980` `docs(m30): 交付实验运行监控与异常治理报告`
  6. 本报告最终回填提交（验收终态 HEAD，功能与报告分离）
- CI Run `51558812296`（功能/测试 HEAD `258f69ae71f4cf96aff73466be6341c9e64a3a71`）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- CI Run `51560335354`（报告提交 HEAD `dfa39805c00c264eee2f3b5213ec150a346916de`）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- 验收基线：`a24e0d206be2141d4715618178c1b72a5e1fad77` → 本次回填提交为最终 HEAD；功能提交、测试提交、报告提交与回填提交的 CI Run 均为 Backend / Frontend / Database Migrations 三 Job success。未启动 M31，等待验收。
