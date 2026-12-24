# P4-M31 实验监控规则配置与策略版本治理交付报告

## 1. 基线

- 仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 分支：`master`
- 授权基线 HEAD：`8cb39852952197283f014a7d38534a9bbd97b36a`（P4-M30 及 R1/R2 已验收关闭）
- 阶段起点 Alembic 单 head：`0038`；阶段终点单 head：`0039`
- 前置：P4-M07～P4-M30（含 M30 R1/R2）已验收关闭。

## 2. 目标与边界

将 M30 固定的 `M30-R1` 监控阈值升级为品牌级、可审批、可版本化、可回滚的治理策略体系。监控策略只影响风险提示、健康度判定与异常检出；**不自动调整流量、不切换变体、不宣布实验胜出、不创建 GrowthDecision / GrowthExecutionPlan、不自动发布或调整预算、不绕过 M28/M29 人工流程**。

## 3. 功能范围与文件清单

### 3.1 新增文件

| 文件 | 作用 |
| --- | --- |
| [models/growth_experiment_monitoring_policy.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/growth_experiment_monitoring_policy.py) | 3 张表：`GrowthExperimentMonitoringPolicy`、`GrowthExperimentMonitoringPolicyVersion`、`GrowthExperimentMonitoringPolicyAudit`；状态/保护规则常量 |
| [alembic/versions/0039_monitoring_policy_governance.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/alembic/versions/0039_monitoring_policy_governance.py) | 迁移 `0039`（`down_revision="0038"`）：建表、品牌级单 active 部分唯一索引、M30 表策略字段、版本不可变/禁止删除触发器、审批权限播种；`downgrade()` 全逆 |
| [growth_experiment_monitoring/policy_rules.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/policy_rules.py) | 16 个数值字段的类型/范围/默认值、严重程度映射、默认配置 `DEFAULT_CONFIG`（与 M30-R1 逐项一致）、`validate_policy_config()`、关键保护校验与配置哈希 |
| [growth_experiment_monitoring/policy.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/policy.py) | 策略/版本服务：创建、加版本、草稿编辑、提交、审批/拒绝、事务与咨询锁保护的发布、回滚、差异对比、品牌 active 解析、幂等审计 |
| [growth_experiment_monitoring/policy_preview.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/policy_preview.py) | 只读模拟预览：对比 active 与待发布版本判定差异、受影响实验数、新增/消失/严重程度变化异常、数据范围与规则版本，明确标注模拟结果 |
| [routers/growth_experiment_monitoring_policies.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/growth_experiment_monitoring_policies.py) | 13 个 REST 端点，统一响应、品牌权限、幂等键与审计 |
| [schemas/growth_experiment_monitoring_policy.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/schemas/growth_experiment_monitoring_policy.py) | `PolicyConfigModel` 及全部请求/响应 Pydantic 模型（`extra="forbid"`） |
| [ExperimentPolicyPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentPolicyPanel.tsx) | 前端策略管理工作台 |
| [test_p4_m31_monitoring_policy_governance.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m31_monitoring_policy_governance.py) | 24 项真实 PostgreSQL + 真实 FastAPI 专项用例（含 12 个非法配置参数化用例） |
| [m31.policy.test.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/__tests__/m31.policy.test.tsx) | 9 项前端 Vitest 专项用例 |

### 3.2 修改文件（最小兼容改动）

| 文件 | 改动 |
| --- | --- |
| [models/growth_experiment_monitoring.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/growth_experiment_monitoring.py) | `GrowthExperimentInspectionRun` 新增 `strategy_id / strategy_version / policy_version_id(FK SET NULL) / policy_source`；健康检查与异常表新增 `strategy_id / strategy_version` |
| [models/\_\_init\_\_.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/__init__.py) | 导出 3 张策略表模型 |
| [growth_experiment_monitoring/rules.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/rules.py) | `srm_check` 支持可配置参数（默认与 M30-R1 一致），`definitions()` 支持 `rule_version` / `config` |
| [growth_experiment_monitoring/health.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/health.py) | `evaluate_health()` 接受策略配置与策略标识，落库健康检查带策略版本 |
| [growth_experiment_monitoring/anomalies.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/anomalies.py) | 异常对账透传策略标识 |
| [growth_experiment_monitoring/inspection.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiment_monitoring/inspection.py) | `claim_runs` 领取时按品牌解析并固定 active 策略；`execute_run` 使用固定版本配置，fallback 标记 `fallback_default`；`serialize_run` 输出策略字段 |
| [routers/growth_experiment_monitoring.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/growth_experiment_monitoring.py) | health/traffic 接口解析 active 策略并输出 `active_strategy` |
| [main.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/main.py) | 注册策略治理路由 |
| [frontend/src/lib/auth.ts](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/lib/auth.ts) | 新增 `approve_monitoring_policy` 动作权限（super_admin / org_admin / brand_manager） |
| [ExperimentsPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentsPanel.tsx) | 挂载 `ExperimentPolicyPanel` |

M28 分组/流量/统计口径、M29 决策执行闭环、M24 通知与 M25-M27 Worker 基础设施未重构；M30 巡检幂等、租约、重试和并发安全逻辑保持原样。

## 4. 数据模型与迁移

- `growth_experiment_monitoring_policy`：`id, brand_id, strategy_id, name, description, created_by, created_at, updated_at`，`UQ (brand_id, strategy_id)`。
- `growth_experiment_monitoring_policy_version`：`status`（`draft / pending_review / active / archived`）、`config JSONB`、`config_hash`、`change_reason`、`review_decision / reviewer_id / reviewed_at / review_note`、`submitted_by / submitted_at`、`published_by / published_at / effective_from / archived_at`、`rollback_from_version_id / rollback_to_version_id`、`idempotency_key`、创建与更新时间；`UQ (policy_id, version)`、品牌级部分唯一索引 `uq_monitoring_policy_active_per_brand WHERE status='active'`。
- `growth_experiment_monitoring_policy_audit`：追加式审计，`UQ (brand_id, action, idempotency_key)`，支持 `Idempotency-Key` 幂等重放与异参冲突检测。
- 数据库触发器：`guard_monitoring_policy_version_immutable`（关键标识字段恒不可变；`config/config_hash/change_reason/submitted_*` 仅 `draft` 状态可修改）、`guard_monitoring_policy_version_no_delete`（禁止删除历史版本）。
- 项目未采用 PostgreSQL RLS；隔离由应用层 `brand_id` 强制范围约束 + 外键 + 品牌级唯一约束 + 角色权限校验共同保证，全部策略相关查询均带品牌范围条件。

## 5. 可配置规则与保护

默认配置 `DEFAULT_CONFIG` 与 M30-R1 行为逐项一致：SRM `min_assignments=200` / `min_expected_per_variant=5` / `alpha=0.001` / `critical_alpha=1e-6`；流量偏差 0.05/0.15；曝光率 0.5；新鲜度 60/240 分钟；延迟 30/120 分钟；重复曝光比 0.30；事件突增 5 倍且 >=100；样本不足、严重程度映射与数据完整性规则。每个字段具备类型、范围与默认值；非法类型、越界、相互矛盾（如 `critical_alpha > alpha`）均返回 `VALIDATION_ERROR`。关键完整性开关 `data_collection`/`data_integrity` 不可关闭，`COLLECTION_MISSING`/`EXPOSURE_NOT_BOUND_TO_ASSIGNMENT` 不可降级，`SRM_CHI_SQUARE`/`EXPOSURE_MISSING` 严重程度不低于 high；无曝光、零转化、未验证、样本不足仍保持独立状态语义。

## 6. API 清单

前缀 `/api/v1/growth-experiment-monitoring/policies`：

| 方法 | 路径 | 权限 |
| --- | --- | --- |
| GET | `""` | 策略列表（`content.view`） |
| GET | `/{policy_id}` | 策略详情 |
| POST | `""` | 创建品牌策略及默认版本（`content.edit`） |
| POST | `/{policy_id}/versions` | 创建新版本 |
| PATCH | `/{policy_id}/versions/{version_id}` | 更新草稿 |
| POST | `/validate` | 配置校验 |
| POST | `/{policy_id}/versions/{version_id}/preview` | 只读模拟预览 |
| GET | `/{policy_id}/versions/{version_id}/diff` | 版本差异对比 |
| POST | `/{policy_id}/versions/{version_id}/submit` | 提交审批 |
| POST | `/{policy_id}/versions/{version_id}/approve` | 审批通过（`growth.monitoring_policy_approve`） |
| POST | `/{policy_id}/versions/{version_id}/reject` | 审批拒绝 |
| POST | `/{policy_id}/versions/{version_id}/publish` | 发布生效 |
| POST | `/{policy_id}/rollback` | 回滚到历史版本（创建新发布版本） |
| GET | `/{policy_id}/history` | 审批/发布/审计操作历史 |

所有写操作要求 `Idempotency-Key` Header 并写审计；审批人身份来自服务端 `AuthContext`，请求模型 `extra="forbid"` 禁止客户端伪造操作者 ID。

## 7. 权限与审计

- 读取 `content.view`，编辑 `content.edit`，审批/发布/回滚审批 `growth.monitoring_policy_approve`（仅 `org_admin` / `brand_manager`，`super_admin` 隐含，迁移 0039 播种）。
- 创建者不能审批自己提交的版本；跨品牌审批/发布拒绝；重复提交、审批、发布、回滚按审计表幂等处理，同键异参返回 `IDEMPOTENCY_KEY_CONFLICT`。
- 发布在单事务中使用 `pg_advisory_xact_lock` 串行化，先将旧 active 归档 `archived_at=effective_from` 并 `flush()`，再激活新版本，保证同一品牌同一时刻最多一个 active。
- 回滚不修改历史版本：创建新版本 `status=pending_review` 并引用 `rollback_from_version_id / rollback_to_version_id`，记录回滚原因与操作者，仍须人工审批后发布；历史策略与历史巡检证据均不删除或重写。

## 8. 策略预览与 M30 巡检集成

- 预览仅对已有巡检与实验数据做只读模拟，返回 `is_simulation=true`、`side_effects="none"`、模拟警示语、受影响实验数、新增/消失/严重程度变化异常、数据范围与对比规则版本；不创建巡检任务、异常、GrowthDecision 或 GrowthExecutionPlan，不修改流量/变体。
- 品牌定时巡检与实验级手动巡检共用 `claim_runs` 策略解析：领取时按 `brand_id` 解析 active 策略并将 `strategy_id / strategy_version / policy_version_id / policy_source` 固定到运行行；`execute_run` 全程使用固定版本 `config`，中途策略发布不会影响本次巡检。
- 无 active 策略时使用经确认的 M30 默认策略并明确标记 `policy_source="fallback_default"`；健康检查、异常行继承运行策略版本；历史巡检结果保留原版本，策略发布不改写历史异常。

## 9. 前端策略管理工作台

[ExperimentPolicyPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentPolicyPanel.tsx) 使用真实 `apiFetch`，展示「当前巡检使用策略版本」、当前生效策略、历史版本列表、JSON 编辑器、配置校验结果、只读预览、版本差异、提交审批、审批通过/拒绝、发布、回滚入口、审批/发布记录与操作审计；具备 loading / empty / error / retry、品牌切换清空旧品牌状态、`submittingRef` 防重复提交，并按 `payloadCanAction("approve_monitoring_policy")` 控制管理操作入口。

## 10. 真实测试结果

本地真实 PostgreSQL + 真实 FastAPI + 真实前端工具链：

| 项 | 结果 |
| --- | --- |
| M31 专项 [test_p4_m31_monitoring_policy_governance.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m31_monitoring_policy_governance.py) | **24 passed** |
| M30 全部专项（R1 + 原 23 项） | **33 passed** |
| M28 回归 / M29 专项 / M24 通知 / M25-M27 Worker 回归 | **全部通过（后端全量包含）** |
| 后端全量 `pytest -q` | **1580 项收集，退出码 0，仅既有 3 skipped** |
| 前端专项 [m31.policy.test.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/__tests__/m31.policy.test.tsx) | **9 passed** |
| 前端全量 `tsc --noEmit` / `vitest run` / `npm run build` | **27 文件 638 passed；tsc 无错误；Next.js production build 成功** |
| Alembic 单 head `0039` + `0038 ↔ 0039` upgrade/downgrade/upgrade | **通过** |
| Ruff（`F,I`，本次新增/修改源码） / Mypy（`--follow-imports=silent`） | **0 告警 / 0 错误** |

### 10.1 M31 验收要求与用例映射

| 要求 | 用例 |
| --- | --- |
| 默认品牌策略与 M30-R1 一致 | `test_create_brand_default_policy` |
| 非法配置拒绝 / 范围校验 | `test_invalid_config_rejected`（12 参数化）、`test_threshold_range_validation` |
| 草稿编辑与已发布不可修改 | `test_draft_edit_and_immutable_after_publish` |
| 提交审批 / 创建者不能自批 / 无权限拒绝 | `test_submit_self_approval_and_permission_gate` |
| 并发发布单 active | `test_concurrent_publish_single_active` |
| 回滚创建新版本 / 审批与审计 | `test_rollback_new_version_approval_and_audit` |
| 只读预览与版本差异 | `test_preview_and_diff_read_only_simulation` |
| 巡检固定策略版本 / 历史保真 / 新策略不改写历史异常 | `test_inspection_pins_strategy_and_preserves_history` |
| 定时与手动巡检策略解析 | `test_manual_and_scheduled_inspection_use_active_policy` |
| 无 active 策略 fallback | `test_fallback_without_active_policy` |
| 品牌隔离与跨品牌拒绝 | `test_brand_isolation_and_cross_brand_denial` |
| 幂等、审计与 M28/M29 边界 | `test_idempotency_audit_and_boundary_invariants` |

## 11. 提交与 CI

- 分阶段提交（功能、测试、报告分离）：
  1. `f7f9d16` `feat(m31): add experiment monitoring policy governance and version control`
  2. `b144c29d78ca214ac329d251d99fef2d78162fcf` `test(m31): cover policy governance, inspection pinning and frontend workbench`
  3. `a0784b36818e25b794f70673cf29bd2b18a11bfe` `docs(m31): deliver monitoring policy governance report`
  4. 本报告最终回填提交（验收终态 HEAD）
- CI Run `51612866403`（功能/测试 HEAD `b144c29d78ca214ac329d251d99fef2d78162fcf`）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- CI Run `51613420482`（报告提交 HEAD `a0784b36818e25b794f70673cf29bd2b18a11bfe`）：
  - `Backend Tests (pytest)`：**success**
  - `Frontend Checks (tsc + Vitest + Next build)`：**success**
  - `Database Migrations (Alembic + pgvector)`：**success**
- 验收基线：`8cb39852952197283f014a7d38534a9bbd97b36a` → 本次回填提交为最终 HEAD；功能提交、测试提交、报告提交与回填提交的 CI 三 Job 均为 success。未启动 M32，等待负责人验收。

## 12. 未完成事项与明确边界

- 无未完成功能项；本报告最终回填后等待负责人验收，未启动 M32。
- 明确边界：不自动调流/切变体/宣布胜出/创建 GrowthDecision 或 GrowthExecutionPlan/自动发布/调整预算；不修改 M28 分组、流量与统计口径；不修改 M29 决策执行闭环；不删除或重写 M30 历史巡检结果；不重新实现 M24 通知与 M25-M27 Worker 基础设施；未改动 M30 默认阈值行为。
