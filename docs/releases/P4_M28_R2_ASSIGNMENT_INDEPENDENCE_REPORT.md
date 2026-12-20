# P4-M28-R2 实验分流独立性、变体指定与转化数据状态定点修复交付报告

## 1. 授权基线

- 仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 分支：`master`
- 授权基线：`9804781848669bd547e6b03b8afffb7af027e790`（`docs(P4-M28-R1): 回填功能提交与报告提交的 CI 三 Job 结果`）
- 任务性质：**定点修复**。只修三个问题，不重做 M28，不重复审计 M07–M27，不扩模块。

严格遵守的范围限制：

- 未修改 M11–M27 的任何业务逻辑。
- 未修改 M28 状态机（`draft/scheduled/running/paused/completed/cancelled` 流转未动）。
- 未修改既有事件分配绑定规则（R1 的 `assignment_not_found` / `variant_mismatch` 校验保持原样）。
- 未修改迁移 0036，未新增迁移（R2 所需信息均可由既有字段推导，无需 schema 变更）。
- 未删除任何既有测试，未降低断言强度，未新增 `skip`。
- 未自动发布、未自动投放、未自动调预算。
- API 响应结构保持兼容（仅新增字段，未改名、未删字段）。

## 2. 实际功能提交

| 提交 | 说明 |
| --- | --- |
| `04f4d2f` | `fix(m28-r2): 实验分流哈希域分离、禁止指定变体与转化数据状态诚实化` |

功能代码最终 HEAD：`04f4d2fc7052d0ba52ff2cc349b3736000a049f9`。本报告单独提交，HEAD 见第 10 节。

## 3. 三项根因与修复

### 3.1 R2-1 准入与变体分组共享哈希域

**根因**：R1 引入的 `traffic_admitted()` 使用 `sha256(f"{salt}|{visitor_id}")`，而 `pick_variant()` 也使用同一 `salt|visitor_id` 派生的哈希（同一摘要的不同切片）。准入分桶与变体分桶因此**强相关**：被准入的访客会集中在摘要的某个区间，变体选择退化为该区间的截断映射，导致低流量场景下变体分布明显偏斜。

**修复**：[assignment.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/assignment.py)

```python
ADMISSION_DOMAIN = "admission"
VARIANT_DOMAIN = "variant"


def _digest(salt: str, domain: str, visitor_id: str) -> bytes:
    return hashlib.sha256(f"{salt}|{domain}|{visitor_id}".encode("utf-8")).digest()
```

- `traffic_admitted()` → `_digest(salt, ADMISSION_DOMAIN, visitor_id)`
- `pick_variant()` → `_digest(salt, VARIANT_DOMAIN, visitor_id)`

语义保持不变：

| 条件 | 行为 |
| --- | --- |
| `fraction is None` | 视为 `1.0`，全部准入 |
| `fraction >= 1.0` | 全部准入 |
| `fraction <= 0.0` | 全部不进入 |
| 其余 | `bucket < fraction` |

不变性：

- 同一实验同一访客的准入结果与变体结果**稳定**，不使用时间、随机数、请求顺序或数据库自增序列。
- 不同实验使用各自 `salt`（`growth_experiments.salt`），哈希域相互独立。
- **既有分配优先幂等返回**（`assign_visitor()` 第一步即查询既有记录），算法升级或比例调整都不会改变已分组访客。
- `traffic_fraction` 现有准入语义未被改变，仅摘要输入增加域分隔。

### 3.2 R2-2 调用方可以指定变体

**根因**：`AssignmentRequest` 含可选 `variant_id` 字段，`service.assign_visitor()` 透传 `payload.get("variant_id")`，`assignment.assign_visitor()` 存在 `if variant_id is not None: variant = _variant_or_404(...)` 分支，客户端可绕过服务端算法直接决定实验组，破坏 A/B 实验的随机性与有效性。

**修复**：

| 位置 | 改动 |
| --- | --- |
| [growth_experiment.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/schemas/growth_experiment.py) | `AssignmentRequest` 删除 `variant_id` 字段，保留 `extra="forbid"` |
| [service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/service.py) | 不再传递 `variant_id=payload.get("variant_id")` |
| [assignment.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/assignment.py) | `assign_visitor()` 签名删除 `variant_id` 参数，删除手工指定分支 |
| [ExperimentsPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentsPanel.tsx) | 删除"目标变体"下拉框，改为说明文案 |

**拒绝行为**：由于 `extra="forbid"`，携带 `variant_id` 的请求在请求校验层直接返回 **422**，错误体明确给出 `variant_id Extra inputs are not permitted`，**不静默接受后忽略**：

```json
{
  "code": "VALIDATION_ERROR",
  "message": "参数校验失败: variant_id Extra inputs are not permitted",
  "details": [{ "type": "extra_forbidden", "loc": ["body", "variant_id"], "msg": "Extra inputs are not permitted" }]
}
```

`assign_visitor()` 正式路径的变体**只能**由服务端 `pick_variant()` 决定。保留的能力：幂等返回既有分配、并发唯一性（`begin_nested()` 捕获 `IntegrityError`）、`traffic_fraction` 准入闸门、`excluded` 不落库。未新增任何普通客户端可调用的手工分组入口；手工指定分组只通过测试中直接写库的辅助函数 `db_assign()` 完成，隔离在测试文件内。

### 3.3 R2-3 零转化与数据源缺失混为一谈

**根因**：`safety.py` 对"有曝光但转化数为 0"直接产出 `CONVERSION_DATA_MISSING`，名称断言了**数据源缺失**这一无法证明的结论；同时该异常把 `data_quality` 置为 `True`，使**零转化本身触发数据质量降级**，分析结论被标成"数据不足"。反过来也无法表达"确实没有转化"。

**修复**：

1. **保留 `_rate()` 语义**（[analytics.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/analytics.py)）：`exposed > 0` 且 `converted == 0` → `0.0`；`exposed <= 0` → `None`。未改动。
2. **异常重命名并改判**（[safety.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/safety.py)）：

```python
{
    "code": "CONVERSION_ZERO_UNVERIFIED",
    "severity": "warning",
    "data_quality": False,
    "conversion_state": "unverified",
    "basis": CONVERSION_ZERO_BASIS,
    "message": "...转化数据状态未验证（unverified），既不能确认为真实零转化，也不能确认为数据源缺失",
}
```

3. **新增 `conversion_health` 三态判定**（`analytics.py`），随分析结果返回：

| `state` | 判定条件 | 含义 |
| --- | --- | --- |
| `no_exposure` | `total_exposed == 0` | 无任何有效曝光，转化率无意义 |
| `unverified` | 存在 `conversion_state == "unverified"` 的异常 | 有曝光、零转化，但**无采集健康证据**，状态未验证 |
| `observed` | 其余 | 有可观测的转化数据 |

`conversion_health` 字段：`state`、`basis`（判定依据说明）、`zero_conversion_variants`、`verified_zero_conversion`、`data_source_missing_evidence`、`limitation`。

4. **判定依据（为什么不给 `verified` / `missing`）**：调查确认当前采集链路**不存在任何可验证的健康证据**——

   - M14 第一方追踪（`tracking_events`）与 M28 实验事件（`growth_experiment_events`）**均不持久化被拒 / 被忽略 / 被重复事件**；
   - 无接收日志表、无心跳、无 `last_error`；`tracking.ingest` logger 从未被调用；限流状态仅存于进程内内存；
   - `growth_performance/service.py:_tracking_state()` 与 `tracking/service.py:overview()` 只提供"收到多少"的事后计数，无法证明链路健康。

   因此 `verified_zero_conversion` 与 `data_source_missing_evidence` **均恒为 `False`**，既不把零转化伪装成真实零转化，也不武断认定为数据缺失。缺少的证据类型已在报告第 7 节列明。

5. **不降级数据质量**：`CONVERSION_ZERO_UNVERIFIED` 的 `data_quality = False`，不参与 `analyze_experiment()` 的降级判定。零转化不会把所有实验变成 `insufficient`，也不是伪造健康指标。

6. **快照保留状态**（[service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/service.py) `_generate_result_snapshot()`）：`data_completeness` 新增 `conversion_state` 与 `conversion_basis`；`unverified` 时把 `limitation` 追加进 `limitations`。对外通过 `analytics`（含 `conversion_health`）与 `data_quality` 字段暴露，保持响应结构兼容。

## 4. 前端改动

[ExperimentsPanel.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/ExperimentsPanel.tsx)：

- `assignForm` 由 `{ visitor_id, variant_id }` 简化为 `{ visitor_id }`，提交体仅含 `visitor_id`。
- 删除"目标变体"下拉框，替换为说明：实验分组由服务端按实验盐值、访客 ID 与变体权重稳定计算，不支持手工指定变体。

## 5. 测试结果

### 5.1 M28-R2 专项（真实 PostgreSQL）

文件：[test_p4_m28_r2_assignment_independence.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m28_r2_assignment_independence.py)，**15 项全部通过**。全部基于真实 PostgreSQL 与真实 FastAPI 应用，仅 `dependency_overrides` 注入认证上下文，未使用 Mock 数据库。

| # | 场景 | 覆盖授权项 |
| --- | --- | --- |
| 1 | 准入摘要与变体摘要不同域（摘要不相等） | 哈希域分离 |
| 2 | 同一访客准入结果重复稳定 | 重复稳定性 |
| 3 | 不同实验（不同 salt）准入互相独立 | 实验独立 |
| 4 | `traffic_fraction=0.1`：20000 访客准入比例偏差 ≤ 0.01，变体占比偏差 ≤ 0.03 | 低流量分布 |
| 5–7 | `traffic_fraction=0.2 / 0.5 / 1.0`：各 10000 访客按 50/50 权重分布，偏差 ≤ 0.03 | 分布正确性 |
| 8 | 比例调整后既有访客分组不变 | 既有分配不变 |
| 9 | 5 线程并发同一访客仅产生 1 条分配 | 并发唯一性 |
| 10 | 携带 `variant_id` 返回 422 且不落库 | 客户端 variant_id 被拒 |
| 11 | 拒绝后既有分组不受影响 | variant_id 拒绝不改既有组 |
| 12 | 重复请求返回原变体且 `created=false` | 幂等 |
| 13 | 不同访客按权重分组（400 访客，偏差 ≤ 0.06） | 服务端自动分组 |
| 14 | `excluded` 访客不创建分配记录 | 准入闸门 |
| 15 | 有曝光零转化：转化率 `0.0` + `CONVERSION_ZERO_UNVERIFIED` + `state=unverified`；无曝光 `None` + `no_exposure`；有转化 `observed`；快照与数据质量一致 | 转化数据三态 + 快照一致性 |

分布测试实测结论：修复前准入域与变体域共享摘要，低流量下变体占比偏离显著；修复后 `fraction=0.1` 的 20000 访客中准入比例与两组变体占比均落在容差内（准入容差 0.01、变体占比容差 0.03），`0.2 / 0.5 / 1.0` 三档 10000 访客亦全部通过。

### 5.2 既有测试的必要更新（未降低强度）

| 文件 | 改动 |
| --- | --- |
| [test_p4_m28_growth_experiments.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m28_growth_experiments.py) | `test_assign_manual_variant_pinned_and_idempotent` → `test_assign_server_side_variant_and_idempotent`：断言由"指定变体生效"改为"指定变体被 422 拒绝 + 服务端分组 + 重复请求幂等 + 再指定仍被拒"；`test_anomaly_conversion_missing` 改为两组各 5 人分配并曝光、目标样本量 10，排除与零转化无关的降级因素，断言 `CONVERSION_ZERO_UNVERIFIED` 与 `data_quality.status == "sufficient"` |
| [test_p4_m28_r1_experiment_assignment_statistics.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m28_r1_experiment_assignment_statistics.py) | 零转化断言更新为 `CONVERSION_ZERO_UNVERIFIED` + `data_quality.status == "sufficient"` + `conversion_health.state == "unverified"`（原因：R2-3 改变了零转化的异常语义） |
| [experiments.page.test.tsx](file:///D:/Brand%20AI%20Growth%20Engine/frontend/src/app/experiments/__tests__/experiments.page.test.tsx) | 第 13 项改为断言"无目标变体控件 + 请求体不含 `variant_id`" |

新增测试数量：**后端 15 项**（R2 专项），前端 0 项新增（更新既有 1 项断言）。

### 5.3 回归与全量

| 项 | 结果 |
| --- | --- |
| M28-R2 专项（15 项） | 全部通过 |
| M28 原有（`test_p4_m28_growth_experiments.py`） | 全部通过 |
| M28-R1 专项（14 项） | 全部通过 |
| M14（`test_p4_m14_tracking.py` + `test_m14_production.py`） | 全部通过 |
| M15（`test_p4_m15_growth_performance.py`） | 全部通过 |
| 后端全量 `pytest tests` | **通过**（退出码 0） |
| 前端全量 `vitest run` | **599 项通过 / 25 个测试文件** |
| `tsc --noEmit` | 通过，`TSC_EXIT=0` |
| `next build`（生产构建） | 成功 |
| Alembic `heads` | 单一 head：`0036 (head)` |

回归过程中的环境说明（不影响结论）：本机 Docker Desktop WSL2 引擎不稳定，测试需在同一长生命周期进程内完成"启动引擎 → 等待 PostgreSQL → `alembic upgrade head` → pytest"。一次全量运行中残留 `idle in transaction` 连接导致 `TRUNCATE` 等锁，终止该连接后测试继续并全部通过。

## 6. 修复前 vs 修复后

| 维度 | 修复前（R1） | 修复后（R2） |
| --- | --- | --- |
| 准入哈希域 | `salt\|visitor_id` | `salt\|admission\|visitor_id` |
| 变体哈希域 | `salt\|visitor_id`（与准入同域） | `salt\|variant\|visitor_id` |
| 低流量分布 | 准入与变体分桶相关，分布偏斜 | 独立分桶，20000 访客分布落在容差内 |
| 客户端指定变体 | 接受 `variant_id` 并按指定分组 | **422 明确拒绝**，仅服务端 `pick_variant()` 决定 |
| 前端手工分组 | 有"目标变体"下拉框 | 已移除，仅展示服务端分组说明 |
| 零转化异常名 | `CONVERSION_DATA_MISSING` | `CONVERSION_ZERO_UNVERIFIED` |
| 零转化对数据质量 | 降级为 `insufficient` | **不降级**（`data_quality=False`），状态标记 `unverified` |
| 转化健康状态 | 无 | `conversion_health.state` ∈ {`observed`, `no_exposure`, `unverified`} |
| 真实零转化 / 数据缺失 | 无法区分，且默认断言为"缺失" | 明确标记为**未验证**，`verified_zero_conversion` / `data_source_missing_evidence` 均为 `False` |
| 快照留痕 | 无转化状态 | `data_completeness.conversion_state` + `conversion_basis`，`limitations` 记录限制 |

## 7. 已知限制与后续所需证据

当前架构无法提供转化采集健康证据，因此零转化只能标记为 `unverified`。要支持 `verified_zero_conversion` 或 `data_source_missing_evidence`，需要补充以下任一项（**本次未实施**，需单独授权）：

- 新增采集结果表，持久化每次 ingest 的接受 / 拒绝原因（含 `assignment_not_found`、`variant_mismatch`、`consent_denied`）；
- 或在 `TrackingProperty` 上增加 `last_ingest_at`、`last_error_at`、拒收计数，形成可验证的心跳与拒收率信号；
- 或在 `growth_experiment_events` 上记录被忽略事件的原因。

## 8. 未做的事

- 未新增数据库迁移，未改动迁移 0036。
- 未改动 M11–M27、未改动 M28 状态机、未改动 R1 的事件分配绑定规则。
- 未新增普通客户端可调用的手工分组入口。
- 未伪造任何健康指标，未为通过测试把零转化设为 `data_quality=False`（该字段依据语义设定，非为测试放宽）。
- 未自动发布变体、未自动投放、未调整预算。

## 9. 验证命令

```bash
# 后端（需真实 PostgreSQL）
cd backend && python -m alembic upgrade head && python -m pytest tests -q

# 前端
cd frontend && npx vitest run && npx tsc --noEmit && npx next build
```

## 10. CI 验证

### 10.1 功能提交 CI

- 提交：`04f4d2fc7052d0ba52ff2cc349b3736000a049f9`
- Run：`50580624143`（workflow `CI`）

| Job | 结果 |
| --- | --- |
| Backend Tests (pytest) | success |
| Frontend Checks (tsc + Vitest + Next build) | success |
| Database Migrations (Alembic + pgvector) | success |

### 10.2 报告提交 CI

- 提交：`f6e356533984f8888495f99d01b846d2290eed69`（`docs(P4-M28-R2): 交付报告（实验分流独立性、变体指定与转化数据状态定点修复）`）
- Run：`50581418524`（workflow `CI`）

| Job | 结果 |
| --- | --- |
| Backend Tests (pytest) | success |
| Frontend Checks (tsc + Vitest + Next build) | success |
| Database Migrations (Alembic + pgvector) | success |

说明：该 Run 首次执行时 Backend Tests 在 pytest 步骤触发 Job 级 `timeout-minutes: 15` 被取消（同一提交的代码与功能提交完全一致，功能提交 Run `50580624143` 的同名 Job 已 success）；对该 Run 执行 `--failed` 重跑后三个 Job 全部 success，上表为重跑后的结论。

## 11. 最终 HEAD

- 功能提交：`04f4d2f`（`fix(m28-r2): 实验分流哈希域分离、禁止指定变体与转化数据状态诚实化`）
- 报告提交：`f6e3565`（`docs(P4-M28-R2): 交付报告（实验分流独立性、变体指定与转化数据状态定点修复）`）
- 功能提交与报告提交均已推送到 `origin/master`，两次 Run 的三个 Job 均为 success。
