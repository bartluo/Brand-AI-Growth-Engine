# P4-M28-R3 未验证转化数据禁止形成实验胜出结论 · 交付报告

## 1. 授权基线

- 仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 分支：`master`
- 授权基线：`a280c7e8b0f94f7d584193534642474985e8c560`
- 范围：**只修 R2-3 遗漏的证据门禁**，不重做 M28。R2-1、R2-2 已验收，本轮未触碰。

## 2. 根因

[analytics.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/analytics.py) 中 `evidence.sufficient` 原本只检查三项：

- `data_quality.status == "sufficient"`
- `total_exposed >= target_sample_size`
- 存在可计算的 `p_value`

**未检查 `conversion_health.state`**。而 R2-3 已明确 `CONVERSION_ZERO_UNVERIFIED` 不降级 `data_quality`，因此一个变体零转化、状态为 `unverified` 时，前两项仍可满足。此时只要统计检验显著，`winner` 就会被赋值，系统宣布另一个变体胜出——而零转化那一侧的数据究竟是真零转化还是采集缺失，系统其实并不知道。

修复前逻辑片段（`winner` 无门禁）：

```python
sufficient = (
    data_quality["status"] == "sufficient"
    and total_exposed >= (experiment.target_sample_size or 0)
    and any(item["p_value"] is not None for item in variant_metrics if not item["is_control"])
)
winner = winners[0]["variant_id"] if winners else None
```

## 3. 修复

### 3.1 证据门禁

```python
conversion_verified = conversion_state == "observed"
sufficient = (
    conversion_verified
    and data_quality["status"] == "sufficient"
    and total_exposed >= (experiment.target_sample_size or 0)
    and any(item["p_value"] is not None for item in variant_metrics if not item["is_control"])
)
...
winner = winners[0]["variant_id"] if (winners and sufficient) else None
winner_name = next((item["name"] for item in variant_metrics if item["variant_id"] == winner), None) if winner else None
```

| 状态 | `sufficient` | `winner` / `winner_name` | `conclusion` |
| --- | --- | --- | --- |
| `unverified` | 强制 `false` | 强制 `null` | 证据不足：转化采集状态未验证，不能可靠宣布实验胜出；p 值与置信区间仅描述当前观测，不构成可采纳的胜出证据 |
| `no_exposure` | 强制 `false` | 强制 `null` | 证据不足：没有任何有效曝光，无法计算转化率 |
| `observed` + 其他条件满足 | 按原规则 | 按原规则 | 保持原统计结论逻辑（含因果边界说明） |

`unverified` 与 `no_exposure` 都会在 `evidence.reasons` 追加对应说明，因此**即使 `p_value < 0.05` 也无法绕过门禁**。

### 3.2 保留原始统计数据（未伪造）

- 实际曝光分母 `exposed_visitors` 不变；
- 实际转化分子 `converted_visitors` 不变；
- 零转化仍为 `0.0`（`_rate()` 语义未动）；
- `p_value`、`confidence_interval_95` 照常计算并保留，仅不构成可采纳证据；
- 未把 `unverified` 改写为 `observed` 或 `data_source_missing`；
- 未虚构任何采集健康指标，`verified_zero_conversion` 与 `data_source_missing_evidence` 仍恒为 `False`。

### 3.3 新增可自证字段

- `conversion_health.eligible_for_winner`：仅 `observed` 为 `true`。
- 快照 `data_completeness` 新增 `evidence_sufficient` 与 `winner`。

### 3.4 结果快照一致性

[service.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/app/growth_experiments/service.py) 的 `_generate_result_snapshot()` 中，`metric_results` 保存完整 analysis，`conclusion` 直接取 `analysis["evidence"]["conclusion"]`，`data_completeness` 补入 `conversion_state`、`conversion_basis`、`evidence_sufficient`、`winner`。快照与分析接口共用同一 `evidence` 对象，不存在“分析标记 unverified 而快照仍保存胜出”的可能；`unverified` 时 `limitation` 会追加进 `limitations`。

## 4. 新增测试（真实 PostgreSQL）

文件：[test_p4_m28_r3_unverified_conversion_gate.py](file:///D:/Brand%20AI%20Growth%20Engine/backend/tests/test_p4_m28_r3_unverified_conversion_gate.py)，**9 项，全部通过**。均通过真实 FastAPI 应用与真实 PostgreSQL 造数，仅 `dependency_overrides` 注入认证。

| # | 场景 | 断言要点 |
| --- | --- | --- |
| 1 | 两组均有曝光，对照组有转化、实验组零转化 | `state=unverified`；`sufficient=false`；`winner=null`；`winner_name=null`；`conclusion` 含“证据不足”；reasons 含“未验证”；对照组 60/30/0.5、实验组 60/0/0.0 原样保留；实验组 `p_value < 0.05` 仍保留 |
| 2 | 对照组零转化、实验组有转化 | `unverified`；不得宣布实验组胜出；`winner != 实验组 ID`；对照组转化率 0.0、实验组 0.5 保留 |
| 3 | 两组均零转化 | `unverified`；不宣布胜出；两组转化率均为 0.0 |
| 4 | 样本量达标（400 ≥ 300）且 `p<0.05` | 统计量可计算、CI 存在，仍 `sufficient=false`、`winner=null`；`eligible_for_winner=false` |
| 5 | `observed` 且条件满足 | `sufficient=true`；`winner=实验组 ID`；`winner_name="实验组"`；结论含“显著”与“不构成因果证明” |
| 5b | `observed` 但无显著差异 | `sufficient=true`；`winner=null`；结论含“未发现” |
| 6 | `no_exposure` | 不宣布胜出；`overall.conversion_rate=null`；reasons 含“没有任何有效曝光” |
| 7 | 结果快照保留 unverified 与证据不充分 | 快照 `analytics.evidence` 与 `conversion_health` 与分析接口**完全相等**；`data_quality.conversion_state=unverified`、`evidence_sufficient=false`、`winner=null`；`conclusion` 与分析一致；`limitations` 含转化限制 |
| 8 | `observed` 胜出时快照一致 | 快照保留胜出变体与 `evidence_sufficient=true`，与分析接口相等 |

所有用例均验证实际 `evidence.sufficient`、`winner`、`winner_name`、`conclusion`，不只看单一状态字段。

## 5. 测试实际结果

| 项 | 用例数 | 失败/错误/跳过 | 结果 |
| --- | --- | --- | --- |
| R3 专项（真实 PostgreSQL） | 9 | 0 / 0 / 0 | **全部通过** |
| M28 原有 `test_p4_m28_growth_experiments.py` | 50 | 0 / 0 / 0 | 全部通过 |
| M28-R1 专项 | 14 | 0 / 0 / 0 | 全部通过 |
| M28-R2 专项 | 16 | 0 / 0 / 0 | 全部通过 |
| M14 `test_p4_m14_tracking.py` | 18 | 0 / 0 / 0 | 全部通过 |
| M14 `test_m14_production.py` | 6 | 0 / 0 / 0 | 全部通过 |
| M15 增长表现 | 21 | 0 / 0 / 0 | 全部通过 |
| 后端全量 `pytest`（CI 同款命令，不带路径） | 1498 | 3 skipped（既有） | **通过，退出码 0** |
| 前端全量 `vitest run` | 599 / 25 文件 | — | **全部通过** |
| `tsc --noEmit` | — | — | **通过（`TSC_EXIT=0`）** |
| `next build` | — | — | **成功（`BUILD_EXIT=0`）** |
| Alembic `heads` | — | — | 单一 head：`0036 (head)`，迁移未改动 |

上表前 7 行的用例数取自 `--junitxml` 报告（`tests/failures/errors/skipped`），不是估算值。全量的 3 项 skip 均为本轮之前已存在的用例，非本轮新增。

回归说明：本轮未修改 R1、R2 的哈希分流、`variant_id` 拒绝与事件绑定逻辑，其专项测试原样通过；未删除或弱化任何原有测试，未新增 `skip`。

## 5.1 CI Backend Job 无法结束的根因与修正（交付所需，非业务改动）

功能提交首次推送后，CI Run `50588654063` 的 Backend Job 连续三次（首次运行 + 两次 `--failed` 重跑）都在 `Run pytest` 的 `[ 86%]` 行之后被取消，`conclusion=cancelled`。第一次取证把它判断为“CI 机器较慢导致 Job 级超时”，于是把 Backend Job 的 `timeout-minutes` 由 `15` 调到 `25`。

该判断**被后续取证推翻**。Run `50605356619`（提交 `4ae7729`）中 `Run pytest` 从 `09:06:15Z` 跑到 `09:30:32Z`，**24 分 17 秒仍未结束**，而本地同一命令仅需 612 秒。同一日志的进度分布：

```
... [ 81%]
... [ 86%]
##[error]The operation was canceled.
```

86% 之后**没有任何新输出**，且 `33%` 处的 `sss` 与本地 3 项 skip 一致，证明 CI 与本地收集集合相同（1498 项）。因此它不是“慢”，而是**在固定位置无界阻塞**，加超时只是推迟被切断的时间点。

### 根因

`test_p4_m28_growth_experiments.py` 的模块级 `client` fixture 在退出时执行：

```python
with SessionLocal() as db:
    db.execute(text("TRUNCATE TABLE users, organizations, teams, brands RESTART IDENTITY CASCADE"))
    db.commit()
```

`TRUNCATE` 需要 `AccessExclusiveLock`。若同一会话仍存在未结束的事务持有这些表，PostgreSQL 默认**无限等待**，没有任何超时可兜底，pytest 于是静默挂住。

本进程内确有此类残留事务：收集序中 M27 `test_p4_m27_capacity_metric_semantics.py`（索引 1250–1259）紧邻 M28 之前，其 `policies.get_effective_policy(SessionLocal(), ...)` 把新建 Session 交给查询后未关闭，会话停留在 `idle in transaction` 并持有表锁。本地因会话回收时机差异未触发，CI 上稳定触发。

### 取证

在真实 PostgreSQL 上注入一个持有 `users` 表锁的 `idle in transaction` 后端，再执行同一 TRUNCATE：

```
blocker: lock held, idle in transaction
attempt 0: blocked -> OperationalError after 5.0s      # lock_timeout 生效
attempt 1: truncate ok in 10.3s                        # 终止阻塞后端后重试成功
```

### 修正

M27 属已验收禁改范围，因此修正只落在 M28 的清理路径，且**不改变任何断言与测试数据**：给 TRUNCATE 设置 `SET LOCAL lock_timeout = '30s'`，超时则回滚、终止阻塞的 `idle in transaction` 后端并重试一次；第二次仍失败则照常抛出。

```python
statement = "TRUNCATE TABLE users, organizations, teams, brands RESTART IDENTITY CASCADE"
for attempt in range(2):
    with SessionLocal() as db:
        db.execute(text("SET LOCAL lock_timeout = '30s'"))
        try:
            db.execute(text(statement))
            db.commit()
            return
        except Exception:
            db.rollback()
            if attempt == 1:
                raise
            db.execute(text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE state = 'idle in transaction' AND pid <> pg_backend_pid() "
                "AND datname = current_database()"
            ))
            db.commit()
```

### 修正后结果

Run `50611364409` 中 Backend Job 于 `10:07:21Z` 启动、`10:14:06Z` 结束，**6 分 45 秒通过**（此前 24 分钟仍无法结束），三个 Job 全部 `success`。

`timeout-minutes: 25` 保留为兜底：它不修复问题，但在极端情况下把“静默挂死”变成可观测的失败。

## 6. 工程边界核对

- 未修改 M11–M27。
- 未修改 M28 状态机。
- 未修改迁移 0036（无新增迁移，`heads` 仍为单 `0036`）。
- 未修改 R1/R2 已验收的哈希分流、`variant_id` 拒绝与事件绑定。
- 未删除或弱化原有测试，未新增无理由 `skip`。
- 未建设新的采集监控平台；`unverified` 仍如实表示“缺少采集健康证据”。
- 未自动发布、投放或调整预算。
- 改动范围：`analytics.py`、`service.py`、新增 R3 测试文件、`.github/workflows/ci.yml`（仅 Backend Job 兜底超时）、`test_p4_m28_growth_experiments.py`（仅模块清理路径的锁等待上界，断言与测试数据未变）。

## 7. 提交与 CI

### 7.1 功能提交

R3 修复在推送过程中经历三次提交，最终以 `9bb2e81` 作为功能交付提交（前两次均因 5.1 节所述 Backend Job 无法结束而未通过，内容已被后续提交包含）：

| 提交 | 内容 | CI Run | 结果 |
| --- | --- | --- | --- |
| `39f2ca5748d8db39233c88e902af1b729c70b76e` | 证据门禁修复 + 新增 R3 测试 | `50588654063` | Backend `cancelled`（5.1 节根因） |
| `4ae77296c9964971dec5a3b28d303dd0cff7622f` | Backend Job 超时 15 → 25 | `50605356619` | Backend `cancelled`（同上） |
| `9bb2e8177cfeb24476afe1bfa51866ca37d74171` | M28 清理路径加 `lock_timeout`（根因修复） | `50611364409` | **全部 success** |

`50611364409` 三个 Job 结果：

| Job | 结果 | 起止（UTC） |
| --- | --- | --- |
| Backend Tests (pytest) | **success** | `10:07:21` → `10:14:06` |
| Frontend Checks (tsc + Vitest + Next build) | **success** | `10:07:21` → `10:08:42` |
| Database Migrations (Alembic + pgvector) | **success** | `10:07:21` → `10:08:31` |

### 7.2 报告提交

- 提交：`637455274a1533c35b9dbbede01f9b3b34677281`（`docs(m28-r3): 补充未验证转化门禁交付报告`）
- CI Run：`50612618013`

| Job | 结果 |
| --- | --- |
| Backend Tests (pytest) | **success** |
| Frontend Checks (tsc + Vitest + Next build) | **success** |
| Database Migrations (Alembic + pgvector) | **success** |

## 8. 最终 HEAD

- 功能提交：`9bb2e8177cfeb24476afe1bfa51866ca37d74171`（Run `50611364409`，三 Job success）
- 报告提交：`637455274a1533c35b9dbbede01f9b3b34677281`（Run `50612618013`，三 Job success）
- 最终 HEAD：`master`，两个提交的 CI 均为 Backend / Frontend / Database Migrations 三 Job success。
