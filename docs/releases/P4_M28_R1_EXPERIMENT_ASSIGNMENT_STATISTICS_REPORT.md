# P4-M28-R1 实验分流与统计口径定点修复交付报告

## 1. 授权基线

- 仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 分支：`master`
- 授权基线：`81cee88332cfb321b1d485c597f6d38d1500b4ff`
- 任务性质：**定点修复**。不重做 M28，不扩模块，不重复审计已通过功能。

严格遵守的范围限制：

- 未修改 M11–M27 的任何业务逻辑。
- 未修改 M28 状态机（`draft/scheduled/running/paused/completed/cancelled` 流转未动）。
- 未重建实验数据模型，未新增或修改迁移 0036。
- 未自动发布变体、未自动调整预算、未自动触发运营动作。
- 未降低任何既有断言强度，未删除任何既有测试，未新增无理由 `skip`。

## 2. 实际功能提交

| 提交 | 说明 |
| --- | --- |
| `9d3292c` | `fix(m28-r1): 实验分流与统计口径定点修复` |

功能代码最终 HEAD：`9d3292c`。本报告单独提交，HEAD 见第 8 节。

## 3. 修复内容

### 3.1 曝光/转化绑定真实实验分配

文件：[service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/service.py#L786-L906)，`ingest_events()`。

单个事件的校验顺序（任一不满足即拒绝并返回明确原因，不静默计入）：

| 顺序 | 校验 | 拒绝原因 |
| --- | --- | --- |
| 1 | M14 consent：`denied` 忽略；属性要求同意但未 `granted` 也忽略 | `consent_denied` / `consent_required`（ignored，不计入） |
| 2 | 实验必须属于该 tracking key 的品牌 | `experiment_not_found` |
| 3 | 状态：曝光仅 `running`；转化允许 `running/paused/completed` | `experiment_not_running` |
| 4 | 变体：曝光/转化必填且须属于该实验与品牌；排除可选 | `variant_required` / `variant_not_found` |
| 5 | 访客必须有该实验、该品牌下的**真实分配记录** | `visitor_required` / `assignment_not_found` |
| 6 | 提交的 `variant_id` 必须与真实分配一致 | `variant_mismatch` |

关键点：

- **禁止客户端改写实验组身份**：变体归属由 `growth_experiment_assignments` 决定，客户端提交的 `variant_id` 只用于一致性比对，不一致直接拒绝（第 6 条）。
- **排除事件同样受约束**：`experiment_exclusion` 与曝光/转化共用第 5、6 条校验，且实验查找限定 `brand_id`，杜绝跨实验、跨品牌污染。
- **保留既有能力**：`(experiment_id, event_type, event_id)` 唯一约束带来的幂等未变；M14 consent 前置规则未变。

### 3.2 traffic_fraction 真正控流

文件：[assignment.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/assignment.py)，新增 `traffic_admitted()`，重排 `assign_visitor()`。

准入算法：

```python
digest = hashlib.sha256(f"{salt}|{visitor_id}".encode("utf-8")).digest()
bucket = int.from_bytes(digest[:8], "big") / 2**64   # 稳定映射到 [0, 1)
return bucket < fraction
```

- 使用**实验独立 salt**（`growth_experiments.salt`，`secrets.token_hex(16)`），因此不同实验对同一访客的准入互相独立。
- **确定性**：同一 `(salt, visitor_id)` 永远得到同一结果，重复请求准入一致；不使用时间、随机数或数据库自增序列。
- 边界：`fraction is None` 视为 1.0；`>= 1.0` 全部准入；`<= 0.0` 全部不进入。

分配流程顺序（这是本次修复的核心）：

1. **先幂等返回既有分配**——调整 `traffic_fraction` 不会让已分组访客重随机或被踢出。
2. **再走准入闸门**——未进入返回 `excluded` + `reason: not_in_experiment`，**不写入任何分配记录**。
3. **最后按权重选变体**——权重校验、`pick_variant`，`begin_nested()` 捕获 `IntegrityError` 保证并发幂等。

三种结果被明确区分：

| 场景 | `status` | `variant_id` | `created` | 是否落库 |
| --- | --- | --- | --- | --- |
| 未进入实验流量 | `excluded` | `null` | `false` | 否 |
| 首次进入并完成分组 | `assigned` | 实际变体 | `true` | 是 |
| 重复请求返回历史分配 | `assigned` | 原变体 | `false` | 否（沿用原记录） |

### 3.3 零转化率统计口径

文件：[analytics.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/analytics.py)。

`_rate()` 口径：

- `exposed <= 0`（无有效曝光）→ `None`，表示数据缺失。
- `exposed > 0` 且 `converted == 0` → **`0.0`**，表示真实零转化。
- 其余 → `round(converted / exposed, 6)`。

异常检测区分（[safety.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/safety.py)）：

- `CONVERSION_DATA_MISSING` 显式标记 `data_quality: False`，不参与数据质量降级判定。
- `analyze_experiment()` 仅把 `data_quality=True` 的异常计入 `degrading`，因此**真实零转化不会被误判为数据源缺失**，而"有曝光却查不到转化数据"仍会被标记为数据不足。

口径一致性：变体转化率、总体转化率、置信区间与最终结论均基于同一分母（有效曝光访客数），`relative_lift` 仅在对照组转化率非零时计算（对照组为 0 时保持 `None`，不伪造）。

### 3.4 样本归属

- **转化分子**只统计同时满足以下条件的访客：在该实验有真实分配、被分配变体与实际曝光变体一致、且该访客出现在对应变体的有效曝光集合中。
- 转化事件的变体必须与真实分配一致（服务端第 6 条校验），前端无法通过事件参数把转化塞进别的组。
- **无曝光访客不计入分子**（有分配但未曝光 → 不进分子）。
- **跨会话转化保留**：分子按 `visitor_id` 去重，不同 `session_id` 的转化仍归属同一分配访客。
- 总体指标去重口径：`total_exposed` 为各变体曝光访客并集，`total_assigned` 为分配访客数。
- 结果快照保留实际分母（`exposed_visitors`）、分子（`converted_visitors`）、转化率与 `data_quality` 状态及原因。

## 4. 前端改动

文件：[ExperimentsPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentsPanel.tsx)。

- 分配提交按响应 `status` 区分提示：`excluded` 时提示"该访客未进入实验流量（not_in_experiment），未创建实验分组"，不再一律显示"访客已分配"。
- 新增 `ASSIGNMENT_STATUS_LABELS`：`assigned → 已分配`、`excluded → 未进入实验流量`，分配记录表按真实状态展示。
- 变体对比表的转化率列区分"真实零转化"与"无有效曝光"：`0.0` 显示 `0.0%`，`null` 显示"未采集"，与总体指标卡口径一致。

## 5. 测试结果

### 5.1 M28-R1 专项（真实 PostgreSQL）

文件：[test_p4_m28_r1_experiment_assignment_statistics.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m28_r1_experiment_assignment_statistics.py)，**14 项全部通过**（`14 passed in 880.55s`）。

覆盖授权要求的 12 个场景（1–12）及额外 2 项（13–14）：

| # | 场景 |
| --- | --- |
| 1 | 无分配访客的曝光被拒绝（`assignment_not_found`） |
| 2 | 无分配访客的转化被拒绝（`assignment_not_found`） |
| 3 | 变体与真实分配不一致被拒绝（`variant_mismatch`） |
| 4 | 客户端无法通过事件改写实验组身份 |
| 5 | 已分配访客的曝光被接受 |
| 6 | 已分配访客的跨会话转化被接受，且归属同一访客 |
| 7 | 跨品牌事件被拒绝 |
| 8 | `traffic_fraction=0.5` 的稳定准入与排除（重复请求结果一致、排除不落库） |
| 9 | 同一访客重复请求准入结果一致 |
| 10 | 不同实验的准入互相独立（salt 独立） |
| 11 | 调整比例不改变已有访客的分组 |
| 12 | 零转化率返回 `0.0`、无曝光返回 `None` |
| 13 | 转化分子要求"有分配且有曝光" |
| 14 | 异常检测区分真实零转化与数据源缺失 |

### 5.2 前端测试

文件：[experiments.page.test.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/__tests__/experiments.page.test.tsx)，**24 项全部通过**，其中本次新增：

- 第 23 项：访客未进入实验流量时提示包含"未进入实验流量"，且不误报"访客已分配"。
- 第 24 项：零转化率展示 `0.0%`（非数据缺失），无有效曝光展示"未采集"且不显示 `0.0%`。

### 5.3 回归与全量

| 项 | 结果 |
| --- | --- |
| M28 原有测试（`test_p4_m28_growth_experiments.py`） | 全部通过 |
| M14（`test_p4_m14_tracking.py` + `test_m14_production.py`） | 全部通过 |
| M15（`test_p4_m15_growth_performance.py`） | 全部通过 |
| 后端全量 `pytest tests` | **1473 项收集，全部通过**，3 项 skip 均为 M07 WordPress 既有条件跳过（需 `WP_TEST_ALLOW_PUBLISH=1`），非本次引入 |
| 前端全量 `vitest run` | **599 项通过 / 25 个测试文件** |
| `tsc --noEmit` | 通过，无类型错误 |
| `next build`（生产构建） | 成功 |
| Alembic `heads` | 单一 head：`0036 (head)` |

### 5.4 回归过程中发现并修复的测试隔离缺陷

M28 原有测试模块在自身 teardown 中 `TRUNCATE brands`，而 `conftest.py` 的固定测试品牌 seed 原为 **session 级**、整个会话只执行一次。当 M28 与 M14/M15 在同一次运行中时，M28 teardown 清表后 M14 依赖的固定品牌（`9c17ffa4-...`）消失，导致：

- `GET /api/v1/usage/{brand_id}` 返回 404
- `brand_plan_quotas.brand_id` 外键违规

这是**既有测试隔离缺陷**，与 R1 产品逻辑无关。修复方式：[conftest.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/conftest.py#L35-L57) 的 `_seed_test_brand` 由 session 级改为**函数级幂等补种**（每条测试前检查一次），使各测试文件真正自包含、与执行顺序无关。该改动只影响测试基础设施，不改业务代码、不降断言。

## 6. 统计口径对照（修复前 vs 修复后）

| 维度 | 修复前 | 修复后 |
| --- | --- | --- |
| 曝光/转化归属 | 客户端可提交任意 `variant_id` 计入统计 | 必须有真实分配且变体一致，否则拒绝 |
| 无分配访客 | 事件被静默计入 | 返回 `assignment_not_found`，不计入 |
| `traffic_fraction` | 仅作为配置存储，未实际控流 | 按 salt + visitor_id 稳定准入，未进入不建记录 |
| 比例调整 | 可能影响已有分组 | 已有分配优先幂等返回，不重随机 |
| 零转化率 | 返回 `None`，与数据缺失混淆 | 有曝光返回 `0.0`；仅无曝光返回 `None` |
| 转化分子 | 可能包含未曝光或无分配访客 | 仅"有效分配 + 有效曝光 + 变体一致"的访客 |
| 数据质量判定 | 零转化可能被误判为数据缺失 | `CONVERSION_DATA_MISSING` 不参与降级判定 |

## 7. 未做的事

- 未新增数据库迁移（R1 所需信息均已存在于 0036 表中）。
- 未修改 API 路由契约（拒绝原因通过既有 `results[].reason` 字段表达）。
- 未改动 M11–M27、未改动 M28 状态机。
- 未自动发布变体、未调整预算。

## 8. CI 验证

### 8.1 功能提交 CI

- 提交：`9d3292ca688486184b16268a222b3f0cd854e285`
- Run：`50564901260`（workflow `CI`）

| Job | 结果 |
| --- | --- |
| Backend Tests (pytest) | success |
| Frontend Checks (tsc + Vitest + Next build) | success |
| Database Migrations (Alembic + pgvector) | success |

### 8.2 报告提交 CI

- 提交：`d0612be5089114320ce5e7b5c4fb876dcc64dbc9`（`docs(P4-M28-R1): 交付报告（实验分流与统计口径定点修复）`）
- Run：`50565781358`（workflow `CI`）

| Job | 结果 |
| --- | --- |
| Backend Tests (pytest) | success |
| Frontend Checks (tsc + Vitest + Next build) | success |
| Database Migrations (Alembic + pgvector) | success |

## 9. 最终 HEAD

- 功能提交：`9d3292c`（`fix(m28-r1): 实验分流与统计口径定点修复`）
- 报告提交：`d0612be`（`docs(P4-M28-R1): 交付报告（实验分流与统计口径定点修复）`）
- 功能提交与报告提交均已推送到 `origin/master`，两次 Run 的三个 Job 均为 success。
