# P4-M28 增长实验与 A/B 测试管理交付报告

## 1. 授权基线

- 仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 分支：`master`
- 授权基线：`efd505815cbbbdc7ad96220c2b3a86348af9b2f8`
- 前置阶段：P4-M11 至 P4-M27（均已验收关闭，本阶段未重做、未重构、未削弱其安全边界）
- 本阶段严格遵守：不修改 M17–M27 已关闭逻辑；不绕过内容审核/发布；不自动发布变体；不自动调整预算；不自动触发运营动作；不伪造曝光/转化/统计；不按标题/时间/创建人推断实验归属；不使用不稳定的随机分组；不发生跨品牌泄漏；不破坏 M14 consent/访客删除/留存规则；不重建既有 Tracking/Attribution/GrowthDecision。

## 2. 实际功能提交

功能实现基线与后续 CI 定点修复提交（均已在 `master`）：

| 提交 | 说明 |
| --- | --- |
| `4e8b55d` | `feat(P4-M28): growth experiment and A/B testing management` |
| `b63b765` | `fix(P4-M28): 修复实验测试与权限扫描 CI 失败` |
| `bfdd469` | `fix(P4-M28): 修复结果快照 UUID 序列化、变体权重测试与前端面板` |

功能代码最终 HEAD：`bfdd469`。未删除任何 M11–M27 历史字段、表、接口或测试。

## 3. 新增数据模型和迁移

新增 Alembic 迁移：[0036_growth_experiments.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/alembic/versions/0036_growth_experiments.py)，`revision = "0036"`，`down_revision = "0035"`，保持单一 head。

ORM 模型见 [growth_experiment.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/growth_experiment.py)。新增表：

- `growth_experiments`：实验主表，含状态机字段、目标/假设/目标指标/护栏指标、`salt`（64 字符 hex，`secrets.token_hex(16)`，保证分组稳定）、`current_version`、起止时间、流量占比、目标样本量、观测窗口、创建人。
- `growth_experiment_versions`：不可变配置快照，唯一 `(experiment_id, version)`，`config_snapshot` JSONB，运行中配置变更追加新版本。
- `growth_experiment_variants`：变体，唯一 `(experiment_id, name)`，`traffic_weight`、`is_control`；服务端校验至少 1 个对照组且权重总和 > 0。
- `growth_experiment_assignments`：分配记录，唯一 `(experiment_id, visitor_id)`，`assignment_key`（sha256 指纹前 32 位）、`source`。
- `growth_experiment_events`：曝光/转化/排除事件，唯一 `(experiment_id, event_type, event_id)` 保证幂等，记录 `config_version`、`consent_state`。
- `growth_experiment_result_snapshots`：不可变结果快照，唯一 `(experiment_id, version)`，`metric_results` JSONB、`review_decision`、`growth_decision_id`。
- `growth_experiment_reviews`：人工复核记录，含 `decision`、`note`、`actor`、`create_growth_decision`、`growth_decision_id`、`payload`。
- `growth_experiment_history`：变更审计历史，`action`、`from_status/to_status`、`actor`、`note`、`payload`。

迁移验证：全新库 upgrade、重复 upgrade、downgrade 到 base、再次 upgrade 均通过（Database Migrations Job）。

## 4. API 清单

统一前缀 `/api/v1/experiments`，读接口使用 `content.view`，写接口使用 `content.edit`，执行类接口使用 `content.publish`，见 [experiments.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/routers/experiments.py)：

- `GET /api/v1/experiments`
- `POST /api/v1/experiments`（EDIT）
- `GET /api/v1/experiments/{id}`
- `PUT /api/v1/experiments/{id}`（EDIT）
- `POST /api/v1/experiments/{id}/variants`（EDIT）
- `PUT /api/v1/experiments/{id}/variants/{vid}`（EDIT）
- `POST /api/v1/experiments/{id}/validate`（EXECUTE）
- `POST /api/v1/experiments/{id}/start`（EXECUTE）
- `POST /api/v1/experiments/{id}/pause`（EXECUTE）
- `POST /api/v1/experiments/{id}/resume`（EXECUTE）
- `POST /api/v1/experiments/{id}/complete`（EXECUTE）
- `POST /api/v1/experiments/{id}/cancel`（EXECUTE）
- `POST /api/v1/experiments/{id}/assign`（EXECUTE）
- `POST /api/v1/experiments/{id}/review`（EXECUTE）
- `GET /api/v1/experiments/{id}/assignments`（VIEW）
- `GET /api/v1/experiments/{id}/analytics`（VIEW）
- `GET /api/v1/experiments/{id}/results`（VIEW）
- `DELETE /api/v1/experiments/privacy/visitors/{visitor_id}`（EDIT，品牌隔离）
- `POST /api/v1/experiments/events`（公开 SDK 采集，无 RBAC，由公开 tracking key + M14 consent + 服务端实验/变体归属校验 + 事件幂等保护）

## 5. 前端功能清单

新增独立工作台 `/experiments`，见 [ExperimentsPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentsPanel.tsx) 与 [page.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/page.tsx)：

- 实验列表与筛选（状态/品牌）、详情、创建、编辑、变体管理（含权重校验与单一对照组校验）。
- 状态机操作：validate、start、pause、resume、complete、cancel。
- 分配记录查看、手动分配、曝光/转化事件采集状态。
- 效果分析：各组转化率、样本量、提升幅度、显著性（z 检验）、置信区间、数据质量、异常检测。
- 结果快照查看、人工复核（adopt/reject/continue/inconclusive）与增长决策联动。
- 全部数据来自真实 API；包含加载、空状态、错误状态、权限不足（只读）与数据不足状态。
- 新增 22 项前端测试，覆盖列表/筛选/创建/编辑/变体/校验/启停/完成/分配/分析/异常/结果/复核/空态/错误/只读。

## 6. 实验状态机

见 [growth_experiment.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/models/growth_experiment.py) 中 `EXPERIMENT_TRANSITIONS`：

- `draft → scheduled | running | cancelled`
- `scheduled → running | paused | cancelled`
- `running → paused | completed | cancelled`
- `paused → running | completed | cancelled`
- `completed →`（终态）
- `cancelled →`（终态）

仅运行中实验分配流量（否则 `EXPERIMENT_NOT_RUNNING` 409）。启动前重新执行校验，存在阻塞项则拒绝（`EXPERIMENT_VALIDATION_FAILED` 409）。完成时生成不可变结果快照（幂等：已存在最新版本则不重复生成）。

## 7. 稳定分组与幂等分配

见 [assignment.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/assignment.py)：

- 每个实验拥有独立 `salt`；`assignment_key(salt, visitor_id) = sha256(f"{salt}|{visitor_id}").hexdigest()[:32]`。
- 分组采用确定性哈希分桶：`int.from_bytes(digest[:8], "big") % weight_total` 落入某变体，同一访客在相同 salt 下永远落在同一变体，不使用不稳定随机分组。
- `assign_visitor` 仅 `running` 状态分配；唯一约束 `(experiment_id, visitor_id)` 配合 `begin_nested()` 捕获 `IntegrityError` 返回既有分配，保证并发下幂等（`created=False`）。
- 支持显式指定变体（`variant_id`）与自动分流（`variant_id=None`）。

## 8. 曝光/转化追踪与统计口径

见 [analytics.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/analytics.py) 与 [service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/service.py)：

- 事件采集复用 M14 `resolve_property` + `property_config` consent 规则；未授权 consent / `require_consent` 未授予的访客事件被忽略，不产生曝光。
- 事件幂等：唯一 `(experiment_id, event_type, event_id)`，同一事件不会重复计数。
- 统计：以曝光访客去重后的曝光数为分母，以观测窗口内转化数为分子；观测窗口 = `start_at/started_at + observation_window_minutes`，且不晚于 `end_at`。
- 显著性：双比例 z 检验，`Z_95 = 1.96`；样本低于 `MIN_EXPOSED_FOR_TEST(30)` 或转化低于 `MIN_CONVERSIONS_FOR_TEST(5)` 时返回 `insufficient` 并附原因，不伪造结论。
- 数据质量：重复曝光、跨会话转化、缺失数据、因果可解释性（是否随机分组、是否仅运行中分配）逐项标注。
- 结果快照不可变：完成时固化 `metric_results`，后续复核不修改已固化指标，仅记录复核结论与增长决策。

## 9. 安全与校验

见 [safety.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/safety.py)：

- `validate_experiment` 阻塞项：变体数 ≥ 2、恰好 1 个对照组、目标/假设/目标指标存在、时间窗口合法、样本量 ≥ 10、权重总和 > 0。
- `detect_anomalies`：变体曝光占比偏离、转化率极端波动等异常检测，使用 `RATIO_DEVIATION_THRESHOLD`、`EXPOSURE_RATIO_THRESHOLD`。
- 不自动发布变体、不自动调整预算、不自动触发运营动作；实验仅记录与产出结论，联动由人工复核显式创建 `GrowthDecision`。

## 10. 结果复核与增长决策联动

见 [service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/service.py) `review_experiment`：

- 仅 `completed` 实验可复核（否则 `EXPERIMENT_NOT_COMPLETED` 409）。
- 复用 M15 `growth_performance.create_decision`，`target_type="experiment"`，`confidence` 按样本/转化是否达标分为 sufficient/insufficient，`evidence_snapshot` 包含 experiment_id/result_version/conclusion/recommendation/review_decision/metric_results。
- 复核结论写入结果快照（`review_decision`、`decided_by`、`decided_at`、`growth_decision_id`）与复核记录、历史。
- `growth_decision_id` 在 JSON payload 中转为字符串存储，避免 UUID 无法 JSON 序列化。

## 11. 隐私与品牌隔离

- 访客数据删除：`DELETE /experiments/privacy/visitors/{visitor_id}`（EDIT）物理删除分配与事件记录，复用 M14 访客删除语义；未命中返回 `VISITOR_NOT_FOUND` 404。
- 品牌隔离：端点级解析品牌归属；跨品牌访问返回 403 `RBAC_BRAND_ACCESS_DENIED`，不跨品牌泄漏。
- 权限扫描：新增公开实验事件端点在 `PUBLIC_PREFIXES` 白名单中，业务端点 100% 显式守卫。

## 12. 专项测试结果

专项测试见 [test_p4_m28_growth_experiments.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m28_growth_experiments.py)，共 **50 项**，全部使用真实 PostgreSQL，0 失败、0 跳过。

覆盖：创建/编辑/变体管理/单一对照组/权重校验、状态机合法与非法转换、启动校验阻塞、稳定分组（同一 salt 同一访客同变体）、幂等分配、并发唯一约束、曝光/转化采集、consent 拒绝、事件幂等、分析显著性/置信区间/数据质量/异常、结果快照不可变、复核与增长决策联动、访客数据删除、品牌隔离、RBAC（只读/无品牌/跨品牌）、权限扫描、M11/M14/M15/M20/M21/M22 回归。

前端专项见 [experiments.page.test.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/__tests__/experiments.page.test.tsx)，共 **22 项**。

满足“后端 ≥35 项、前端 ≥15 项有效专项测试”。

## 13. 后端全量测试结果

CI Job `Backend Tests (pytest)`（Job ID `155815066304`）成功：

```text
1456 passed, 3 skipped, 61 warnings in 295.49s (0:04:55)
```

真实 PostgreSQL/Redis 容器 + Alembic 测试库；原有测试未删除、未跳过新增项。

## 14. 前端测试结果

CI Job `Frontend Checks (tsc + Vitest + Next build)`（Job ID `155815066073`）成功：

```text
Test Files  25 passed (25)
      Tests  597 passed (597)
```

包含新增 22 项实验工作台测试。

## 15. TypeScript 检查结果

同一 Job 的 `TypeScript type check` 步骤成功，无 TS 错误。

## 16. Next.js 生产构建结果

同一 Job 的 `Next.js production build` 步骤成功，产出 `/experiments` 路由。

## 17. Alembic 迁移结果

CI Job `Database Migrations (Alembic + pgvector)`（Job ID `155815066287`）成功，步骤包括：

- Assert single Alembic head（`0036`）
- Upgrade head（fresh database）
- Re-run upgrade head（幂等）
- Downgrade to base
- Upgrade head again（downgrade 后重新升级）
- Show final revision

## 18. CI Run 编号及每个 Job 的真实状态

功能提交 `bfdd469` 对应 CI Run：`50498080356`

| Job | 状态 |
| --- | --- |
| Backend Tests (pytest) | success（`155815066304`） |
| Frontend Checks (tsc + Vitest + Next build) | success（`155815066073`） |
| Database Migrations (Alembic + pgvector) | success（`155815066287`） |

三个 Job 全部 success，Run 结论 success。

## 19. 未验证项及其边界

- 本地开发机没有 PostgreSQL/Redis/Docker 与 `node_modules`，完整测试与构建以 CI 容器环境为准；本地仅完成 `python -m py_compile` 静态编译检查。
- 实验效果分析基于真实采集的曝光/转化数据，统计显著性采用经典双比例 z 检验，未引入贝叶斯或序贯检验；长期实验的样本量、多重比较与辛普森悖论需在人工复核时结合业务判断。
- 本阶段未验证生产环境灰度放量、真实广告投放链路与跨地域访客分配；这些不属于 M28 授权范围。

## 20. 最终 HEAD

- M28 功能代码最终 HEAD：`bfdd469`（`fix(P4-M28): 修复结果快照 UUID 序列化、变体权重测试与前端面板`）
- 本报告提交后，仓库 `master` HEAD 为报告文档提交；报告提交仅更新本文档，不改变功能代码。
