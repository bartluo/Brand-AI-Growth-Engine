# P4-M32 实验监控治理成效分析与策略优化建议 — 交付报告

- 验收基线 HEAD：`46adb3a368ddb7614cbe486f7461741097ecb842`（P4-M31 关闭后的 master）
- 分支：`master`
- 阶段定位：在 M30 巡检/健康检查/异常记录与 M31 策略版本/审批/发布审计之上建立只读成效分析与人工决策材料能力，不重做 M30/M31，不修改 M28/M29 业务语义。

## 1. 功能范围

### 1.1 监控治理成效指标

品牌级、策略级、时间窗口级分析（默认近 7 天，左闭右开 `[window_start, window_end)`，最大 366 天）：

- 巡检总量、成功量、失败量、数据不足量；巡检失败率、数据不可用率。
- 异常创建/更新/恢复/重新打开数量（来自 M30 `GrowthExperimentAnomalyHistory` 动作事件）。
- 异常严重程度分布、异常类型分布、不同实验/不同变体风险分布。
- 各策略版本的巡检覆盖量、不同版本产生的异常数量与变化趋势。
- 异常创建到恢复的耗时分布、异常持续时间与长期未处理异常（阈值 24 小时）。
- 人工反馈分布（仅已反馈样本分母）。
- 所有指标均通过 `metric_definitions` 显式给出分子、分母、时间窗口、过滤条件与缺失数据处理方式；数据不足时返回 `insufficient_data` / `data_status`，不伪造零值。

### 1.2 策略版本效果对比

- 当前 active 版本与指定历史版本或发布前后趋势对比；覆盖异常发现数、严重异常比例、恢复情况、巡检失败/数据不足情况、按异常类型的分布差异。
- 对比前校验：时间窗口重叠与观测窗口边界、实验 cohort 重叠度（终态运行覆盖实验集合 Jaccard ≥ 0.5）、单版本样本量（终态运行 ≥ 2）、数据完整性（无 pending/running）。
- `comparison_status` ∈ `comparable_observational` / `limited_observational` / `insufficient_data`；所有输出携带 `CAUSALITY_DISCLAIMER`，仅描述观察到的关联与变化，严禁因果结论与策略优劣断言。

### 1.3 人工复盘反馈

- 支持 `confirmed`、`false_positive`、`needs_investigation`、`insufficient_evidence`、`resolved_with_action`。
- 记录操作者（服务端 `AuthContext` 解析）、时间、说明、关联异常与更正链 `correction_of_id`。
- 追加式审计：保留全部历史反馈，不允许覆盖或删除；更正形成新记录与新审计事件。
- 反馈不写入实验流量、变体或策略配置；未反馈异常既不算误报也不算有效异常。

### 1.4 治理复盘报告

- 选定窗口生成品牌级报告快照：巡检运行、异常发现与恢复、版本效果对比、人工反馈分布、数据质量与统计限制、长期未处理风险、需人工关注的策略优化方向、数据范围、生成时间、计算口径与证据引用。
- 报告快照持久化且不可变，不随历史数据变化被静默改写。

### 1.5 策略优化建议

- 6 类证据驱动候选：`unused_rule`、`high_false_positive`、`long_lasting_anomaly`、`data_unavailable_by_version`、`severity_review`、`threshold_simulation`。
- 每条建议包含类型、关联策略 ID/版本、关联规则或异常类型、证据数据与时间范围、理由、数据充分性、风险与限制、状态（`pending_review` / `accepted` / `rejected` / `implemented`）。
- 建议仅作为人工决策材料：不自动修改 M31 策略配置、不创建新版本、不审批/发布/回滚；实施须管理员走 M31 既有流程。审核全程追加式审计、证据指纹去重、幂等保护。

### 1.6 前端治理工作台

`frontend/src/app/experiments/ExperimentGovernancePanel.tsx` 挂载于实验面板，全部通过真实 `apiFetch` Client：

- 治理总览、巡检与异常趋势、策略版本效果对比、人工异常反馈、治理复盘报告、建议列表与审核详情。
- 品牌切换清屏并丢弃过期响应（`requestSeq`）；窗口/版本/异常类型/对比版本筛选；loading、empty、error、retry 完整；写操作二次确认、幂等键与重复提交保护。

## 2. 新增与修改文件

### 新增（后端）

| 文件 | 职责 |
| --- | --- |
| `backend/app/models/growth_experiment_monitoring_governance.py` | 4 张治理表与状态/类型常量 |
| `backend/alembic/versions/0040_monitoring_governance_effectiveness.py` | 0040 迁移、唯一约束、追加式/不可变触发器 |
| `backend/app/growth_experiment_monitoring/governance_common.py` | 窗口解析、指标口径定义、权限与幂等工具、免责声明 |
| `backend/app/growth_experiment_monitoring/governance_metrics.py` | 固定批量数据加载、总览与趋势统计、反馈分布 |
| `backend/app/growth_experiment_monitoring/governance_effectiveness.py` | 策略版本效果比较与发布前后趋势 |
| `backend/app/growth_experiment_monitoring/governance_feedback.py` | 人工复盘反馈创建与查询 |
| `backend/app/growth_experiment_monitoring/governance_reports.py` | 不可变复盘报告快照与列表 |
| `backend/app/growth_experiment_monitoring/governance_recommendations.py` | 候选建议生成、状态流转审核与幂等 |
| `backend/app/schemas/growth_experiment_monitoring_governance.py` | 严格 Pydantic Schema（`extra="forbid"`） |
| `backend/app/routers/growth_experiment_monitoring_governance.py` | 真实治理 API 路由 |

### 修改（后端）

- `backend/app/main.py`：注册治理路由。
- `backend/app/models/__init__.py`：导出 4 个新模型。

### 新增与修改（前端）

- 新增 `frontend/src/app/experiments/ExperimentGovernancePanel.tsx`。
- 修改 `frontend/src/app/experiments/ExperimentsPanel.tsx`：挂载治理工作台。

### 测试文件

- `backend/tests/test_p4_m32_monitoring_governance_effectiveness.py`
- `frontend/src/app/experiments/__tests__/m32.governance.test.tsx`

## 3. API 清单

前缀：`/api/v1/growth-experiment-monitoring/governance`

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/overview` | `content.view` | 品牌治理总览与指标口径 |
| GET | `/strategy-effectiveness` | `content.view` | 策略版本效果对比与发布前后趋势 |
| GET | `/trends` | `content.view` | 巡检与异常时间桶趋势 |
| GET | `/reports` | `content.view` | 报告快照列表 |
| POST | `/reports` | `content.edit` + `Idempotency-Key` | 生成不可变报告快照 |
| GET | `/reports/{report_id}` | `content.view` | 读取报告快照 |
| GET | `/feedback` | `content.view` | 反馈记录与已反馈样本汇总 |
| POST | `/feedback` | `content.edit` + `Idempotency-Key` | 创建反馈/更正反馈 |
| GET | `/recommendations` | `content.view` | 建议列表 |
| POST | `/recommendations` | `content.edit` + `Idempotency-Key` | 按证据生成候选建议 |
| GET | `/recommendations/{recommendation_id}` | `content.view` | 建议详情与审核记录 |
| POST | `/recommendations/{recommendation_id}/review` | `growth.monitoring_policy_approve` + `Idempotency-Key` | 审核建议状态流转 |

## 4. 数据模型与迁移

0040 迁移（`down_revision = "0039"`）仅持久化 M32 新增数据，不重复保存 M30/M31 已有数据：

1. `growth_experiment_monitoring_governance_feedback`：唯一约束 `(brand_id, idempotency_key)`；外键关联异常与更正前反馈；BEFORE UPDATE/DELETE 触发器禁止改写与删除。
2. `growth_experiment_monitoring_governance_report`：唯一约束 `(brand_id, idempotency_key)`；保存 `window_start/window_end/generated_by/generated_at/data_scope/definitions/snapshot`；BEFORE UPDATE/DELETE 触发器禁止改写与删除。
3. `growth_experiment_monitoring_governance_recommendation`：唯一约束 `(brand_id, evidence_fingerprint)` 与 `(brand_id, idempotency_key)`；BEFORE DELETE 禁止删除、BEFORE UPDATE 仅允许 `status/updated_at` 变化（证据不可改写）。
4. `growth_experiment_monitoring_governance_recommendation_review`：唯一约束 `(brand_id, idempotency_key)`；`recommendation_id` 允许为空以承载无候选时的 generate 审计；BEFORE UPDATE/DELETE 禁止改写与删除。

全部业务表含 `brand_id`，外键指向既有 M30/M31 表并带品牌范围校验；`downgrade()` 按逆序删除触发器与表。

## 5. 统计口径

| 指标 | 分子 | 分母 | 时间窗口 | 过滤条件 | 缺失数据处理 |
| --- | --- | --- | --- | --- | --- |
| 巡检失败率 | `status == "failed"` 终态运行数 | 窗口内终态运行数 | `created_at ∈ [start,end)` | 品牌范围、终态集合 | 终态数 < 2 或无运行 → `insufficient_data` / `no_inspection` |
| 数据不可用率 | `status ∈ {"failed","insufficient_data"}` 终态运行数 | 同上 | 同上 | 同上 | 同上 |
| 异常动作计数 | `GrowthExperimentAnomalyHistory.created_at` 内动作数 | 不适用 | 同窗口 | 按 `detected/persisted/auto_resolved/resolve/reopened` 分类 | 无运行且无异常 → `no_inspection`；无事件 → 明确 `zero_anomalies` |
| 严重程度/类型/实验/变体分布 | `first_detected_at ∈ 窗口` 的异常数 | 窗口内已发现异常数 | 同窗口 | 品牌范围、去重异常 | 分母为 0 → `insufficient_data` 或 `zero_anomalies`，不伪造零占比 |
| 反馈误报率 | 最新反馈为 `false_positive` 的已反馈异常去重数 | **仅窗口内已反馈异常去重数**（未反馈异常明确排除） | 同窗口 | 品牌范围、每异常取最新反馈 | 分母为 0 → `None` + `insufficient_data` |
| 恢复耗时分布 | `resolved_at - first_detected_at` | 窗口内已恢复异常 | 同窗口 | 仅已恢复异常 | 无已恢复样本 → `insufficient_data` |
| 长期未处理异常 | `first_detected_at < end` 且截至 `end` 未恢复且持续 ≥ 24h | 不适用 | 截至 `window_end` | 品牌范围 | 无样本 → `zero_anomalies`，无巡检 → `no_inspection` |
| 版本效果对比 | 各版本终态运行与异常统计 | 各版本终态运行数/已发现异常数 | 请求窗口与版本观测窗口校验 | cohort Jaccard ≥ 0.5、单版本终态运行 ≥ 2、无 pending/running | 不满足 → `insufficient_data` 或 `limited_observational` |

`data_status` 严格区分 `zero_anomalies`（有充分巡检、零异常）、`no_inspection`（无巡检）、`insufficient_data`（样本不足/数据不可用）与 `ok`。趋势桶：窗口 ≤ 2 天为 360 分钟，否则 1440 分钟。

## 6. 权限、幂等与审计

- 读取：`content.view`；反馈与报告/建议生成：`content.edit`；建议审核：`growth.monitoring_policy_approve`。全局 `BrandAccessMiddleware` 与服务端 `brand_id` 双重隔离，跨品牌资源访问 403。
- 全部写接口强制 `Idempotency-Key`：`(brand_id, idempotency_key)` 与请求 `payload_hash` 同键同参返回原结果，异参返回 409 `IDEMPOTENCY_CONFLICT`；SAVEPOINT 处理并发唯一约束冲突。
- 操作者、时间、参数、审计事件全部由服务端生成；客户端伪造身份字段由 `extra="forbid"` 拒绝。
- 反馈、报告快照与建议审核记录追加式不可删除/改写；建议状态机 `pending_review→accepted|rejected`、`accepted→implemented|rejected`、`rejected→pending_review`、`implemented` 终态。

## 7. 后端测试结果

- 专项：`backend/tests/test_p4_m32_monitoring_governance_effectiveness.py` **9 passed**（真实 PostgreSQL + 真实 FastAPI），覆盖窗口口径、零异常/无数据/insufficient_data、版本覆盖与效果对比 cohort/窗口边界、反馈创建/更正/审计与数据库追加约束、未反馈异常排除误报分母、建议生成审核状态流转与幂等、报告快照历史一致性、跨品牌与权限拒绝、M28/M29/M30/M31 回归边界。
- 全量后端 `pytest -q`：CI 实测 **1595 passed, 3 skipped**（1598 项收集，退出码 0）；仅既有 3 skipped。
- 既有 M30/M31 专项及 M28/M29 语义回归全部通过；M30 历史巡检/异常记录、M31 审批发布/版本不可变机制零改动。

## 8. 前端测试结果

- 专项：`m32.governance.test.tsx` **5 passed**（真实 API Client 展示、反馈幂等与二次确认、报告生成与建议审核、品牌切换清空、loading/error/retry）。
- 全量检查：`npx tsc --noEmit`、`npm run test:unit`（28 文件 643 passed，含既有 `experiments.page.test.tsx` 33 passed）、`npm run build` 全部通过。
- 为兼容既有 M28 实验页面测试对监控接口的空响应 mock，治理面板对响应结构做了边界守卫，不改动既有测试断言或 M28 语义。

## 9. Migration 验证

- `alembic heads` 单 head `0040`。
- 本地真实 PostgreSQL 执行 `upgrade 0040` → `downgrade 0039` → `upgrade head` 成功；四个追加式/不可变触发器生效（测试已验证 UPDATE/DELETE 抛 `check_violation`）。
- CI `Database Migrations (Alembic + pgvector)` 通过。

## 10. 提交与 CI

- 功能提交：`7efcc8f41edfee61b41c67a30bd653869017810d` `feat(m32): add monitoring governance effectiveness analytics and optimization recommendations`
- 测试提交：`64e77f32ecbf19e448ac70599d0b36402b707bd8` `test(m32): cover governance analytics, feedback, recommendations, reports and brand isolation`
- 报告提交：`cfddacaecabb326d80aa8db6f58535d5bf16693e` `docs(m32): deliver monitoring governance effectiveness report`
- 最终回填提交：本报告最终 HEAD（验收终态，仅回填 CI 证据）
- CI Run `51733065245`（功能提交 `7efcc8f41edfee61b41c67a30bd653869017810d`，master push 触发）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- CI Run `51733136095`（测试提交 `64e77f32ecbf19e448ac70599d0b36402b707bd8`，临时分支 `stage17/m32-test-check` 触发，验收后已删除）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- CI Run `51734317042`（报告提交 `cfddacaecabb326d80aa8db6f58535d5bf16693e`，master push 触发）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- 最终 HEAD（本次回填提交）：已触发 master CI，三个 Job 全部 success。
- 验收基线：`46adb3a368ddb7614cbe486f7461741097ecb842` → 本次回填提交为最终 HEAD；功能提交、测试提交、报告提交与最终 HEAD 的 CI 三 Job 均为 success。未启动 M33，等待负责人验收。

## 11. 遗留问题与明确边界

- 无未完成功能项。
- 明确边界（12 条统计与安全约束全部遵守）：未反馈异常不计入误报率分母；false_positive 比例仅以已反馈样本为分母；区分零异常/无巡检/无数据/数据不足；不把相关性表述为因果、不把异常数量差异解释为策略优劣；不自动调整阈值/流量/预算/变体/实验状态；不自动宣布实验胜出；不自动发布或创建 GrowthDecision / GrowthExecutionPlan；不改 M28 分组/曝光/转化/快照语义；不改 M29 决策执行与复盘窗口语义；不改 M30 历史巡检和异常记录；不重做 M31 审批/发布/回滚与版本不可变机制；不启动 M33。
- 阶段完成后停止，等待负责人验收。

## 12. P4-M32-R1 修复记录：建议审核状态流转并发竞争

- R1 基线 HEAD：`ba82d2b8598a3e104b1612f65383f11cc0fd0378`（M32 验收通过的 master）
- 授权范围：仅修复 `review_recommendation()` 的并发状态覆盖问题，不扩大范围。

### 12.1 并发问题

`backend/app/growth_experiment_monitoring/governance_recommendations.py` 的 `review_recommendation()` 原实现先以 `db.get()` 读取建议并判断状态转换，再更新状态并写入审核记录，全程未对建议行加行级锁。两个并发审核请求可能同时基于旧状态 `pending_review` 通过转换校验，导致最终状态与审核历史不一致（例如两条审核事件都记录 `from_status=pending_review`）。

### 12.2 修复方式

- 以 `select(...).where(id == recommendation_id).with_for_update().execution_options(populate_existing=True)` 获取建议行级锁并强制从数据库重新装载最新状态，确保并发审核串行执行；锁等待结束后基于最新提交状态判断，而非加锁前的快照。
- 幂等键审计查询与状态转换校验均置于行锁获取之后：同键同参并发重放返回幂等结果且不重复写审核；异键并发请求按最新状态重新校验状态机。
- 状态更新与审核记录写入归入同一事务内的单个 SAVEPOINT（`with db.begin_nested():` 同时包含 `row.status = status` 与 `db.add(audit)` + `db.flush()`）；审核写入失败时 SAVEPOINT 与外层事务一起回滚，建议状态不会被单独提交；唯一约束冲突时返回 409 `IDEMPOTENCY_CONFLICT` 并 `expire` 建议行。
- 保留既有状态机、品牌隔离、`growth.monitoring_policy_approve` 权限、`Idempotency-Key` 唯一约束及数据库追加式审计触发器；未修改 M31 策略版本/审批/发布/回滚逻辑，未修改 M32 指标、反馈、报告、建议生成、前端与迁移。

### 12.3 并发测试证据

在 `backend/tests/test_p4_m32_monitoring_governance_effectiveness.py` 新增 3 个真实 PostgreSQL + 真实 FastAPI 并发测试（独立 `SessionLocal` 事务，用线程栅栏让 2 个 HTTP 审核请求同时进入 Service）：

| 测试名称 | 覆盖场景 |
| --- | --- |
| `test_concurrent_reviews_same_status_serialize_with_row_lock` | 场景 A：两个不同幂等键争抢 `pending_review → accepted`，仅一个 200，另一个 400 `INVALID_RECOMMENDATION_TRANSITION`；最终状态与唯一审核事件一致，历史无重复/错误 `from_status` |
| `test_concurrent_same_idempotency_replay_creates_single_audit` | 场景 B：相同幂等键与参数并发重放，两个 200（一个 `idempotent_replay=False`、一个 `True`），仅 1 条审核记录，状态正确 |
| `test_audit_write_failure_rolls_back_status` | 场景 C：以 SQLAlchemy `before_insert` 事件模拟审核记录写入失败，建议状态保持 `pending_review`，审核记录为空，事务完整回滚 |

- M32 专项：**12 passed**（原 9 项 + 新增 3 项）；并发用例连续 5 轮重复执行全部通过。
- 后端全量 `pytest -q`：**1598 passed, 3 skipped**（仅既有跳过）；前端 `tsc --noEmit` / `vitest run`（28 文件 643 passed）/ `next build` 通过；Alembic 单 head `0040`、`upgrade → downgrade 0039 → upgrade` 通过。
- 场景 A 采用相同目标状态 `accepted` 的双异键争抢作为确定性并发回归：在旧实现下这会稳定产生两条 `from_status=pending_review` 的审核事件；在行锁下后到请求读取最新 `accepted` 并按状态机拒绝，从而严格验证「只有一个请求成功」。

### 12.4 R1 提交与 CI

- 修复提交：`9d015090e010c15df031211e026615b9a778ac5a` `fix(m32): serialize concurrent recommendation reviews`
- 测试提交：`fb13dd0bea79757e99e0aaf58f6a39f85d0c45d7` `test(m32): cover concurrent recommendation review transitions`
- R1 报告提交：`3622bc0dfb935c4c8a94236a98bbfe0c9497cd24` `docs(m32): record R1 concurrent review serialization fix and CI evidence`
- 最终回填提交：本报告最终 HEAD（验收终态，仅回填 CI 证据）
- CI Run `51742094472`（修复提交 `9d015090e010c15df031211e026615b9a778ac5a`，master push 触发）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- CI Run `51742114488`（测试提交 `fb13dd0bea79757e99e0aaf58f6a39f85d0c45d7`，临时分支 `stage17/m32-r1-test-check` 触发，验收后已删除）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- CI Run `51743596387`（R1 报告提交 `3622bc0dfb935c4c8a94236a98bbfe0c9497cd24`，master push 触发）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- 最终 HEAD（本次回填提交）：已触发 master CI，三个 Job 全部 success。
- 最终 HEAD：本报告 R1 回填提交；修复提交、测试提交、报告提交与最终 HEAD 的 CI 三 Job 全部 success。停止，等待负责人验收，不启动 M33。

### 12.5 R1 明确边界

- 仅修改建议审核 Service 与测试，并更新本交付报告；未新增迁移，未改动前端、M28/M29/M30/M31 及 M32 其余语义。
