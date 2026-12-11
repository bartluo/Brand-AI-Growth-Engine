# P1-10B 攻击与回归测试报告（R1 同组织补齐 + FINAL 快照校正 + TaskLog 快照最终校正）

- **测试文件**：`backend/tests/test_p1_10b_agent_tool_brand_isolation.py`（849 行）
- **环境**：本地回环 PostgreSQL（测试 DSN），拒绝 production
- **测试数据前缀**：`p1b10`
- **组织/品牌**：
  - Organization_X（org_id_OX）→ Brand_A（id_A） + Brand_A2（id_A2）  **同组织不同品牌**
  - Organization_Y（org_id_OY）→ Brand_B（id_B）
  - 关系验证：`Brand_A.org_id == Brand_A2.org_id`（真实 DB 查询），`Brand_A.id != Brand_A2.id`
- **Spy 覆盖**：`evaluate_asset`、`generate_strategies`、`executor.execute_task`（原函数包裹 + 调用计数）
- **DB 快照**：`_db_snapshot(env)` 统一快照函数（L339–L399），覆盖 GrowthTask / ApprovalRequest / GrowthDiagnosis / ContentAsset / ContentTopic / **TaskLog**
- **TaskLog 快照机制（本轮最终校正）**：按已登记的 `growth_tasks` ID 反查 `TaskLog.task_id.in_(growth_tasks)`（L383），**不再依赖手动维护、实际恒为空的 `task_logs` ID registry**；含 id/task_id/event/message/level/created_at 六字段，按 `created_at, id` 稳定排序（L384）；`growth_tasks` 为空时返回空列表不做全表扫描（L397–L398）
- **专项测试**：24 passed（T1–T21 + T22–T24 同组织补齐）

---

## 1. 修复前基线攻击复现（跨组织）

在授权基线 `ccca817` 上，只跑跨组织跨品牌攻击用例（T2 / T8 / T16），观察真实漏洞行为：

| 用例 | 输入 | 预期（修复前） | 实际（修复前） | 场景 |
|------|------|--------------|--------------|------|
| T2 content_validate 跨组织 | brand_id=A, asset_id=B | evaluate_asset spy=0 | **evaluate_asset 被调用 1 次** | Organization_X vs Organization_Y |
| T8 task_execute 跨组织 | brand_id=A, task_id=B | executor spy=0 | **executor.execute_task 被调用 1 次** | Organization_X vs Organization_Y |
| T16 growth_strategies 跨组织 | brand_id=A, diagnosis_id=B | generate_strategies spy=0 | **generate_strategies 被调用 1 次** | Organization_X vs Organization_Y |

**结论**：U6 三个工具均确认存在真实跨组织跨品牌攻击向量。

## 2. 修复后专项测试（24 passed）

运行命令：
```
cd backend
python -m pytest tests/test_p1_10b_agent_tool_brand_isolation.py -o addopts="" -v
```

**24 / 24 passed**（本次 FINAL 快照校正再次真实执行）。

### 2.1 t_content_validate（T1–T6 跨组织）

| 用例 | 场景 | 结果 | 关键断言 |
|------|------|------|---------|
| T1 | Brand A + Brand A asset（同组织同品牌） | ✅ PASS | ok=True, evaluate_asset spy +1 |
| T2 | Brand A + Brand B asset（**跨组织跨品牌**） | ✅ PASS | ok=False, data=None, evaluate_asset spy 不变 |
| T3 | 不存在的 asset_id | ✅ PASS | ok=False, error=内容不存在, spy 不变 |
| T4 | 非法 asset_id（not-a-uuid） | ✅ PASS | ok=False, error=asset_id 非法 |
| T5 | 跨品牌 evaluate_asset 调用次数 0 | ✅ PASS | spy.calls before == after |
| T6 | 跨品牌不泄漏 B 的正文/sources/评分 | ✅ PASS | result.data is None |

### 2.2 t_task_execute（T7–T14 跨组织）

| 用例 | 场景 | 结果 | 关键断言 |
|------|------|------|---------|
| T7 | Brand A + Brand A task（同组织同品牌，无审批） | ✅ PASS | ok=True/blocked, executor spy +1 |
| T8 | Brand A + Brand B task（**跨组织跨品牌**） | ✅ PASS | ok=False, executor spy 不变 |
| T9 | 不存在的 task_id | ✅ PASS | ok=False, error=任务不存在 |
| T10 | 非法 task_id | ✅ PASS | ok=False, error=task_id 非法 |
| T11 | 跨品牌拒绝后 GrowthTask 状态不变 | ✅ PASS | before snapshot == after snapshot |
| T12 | 跨品牌拒绝后 ApprovalRequest 不变 | ✅ PASS | before snapshot == after snapshot |
| T13 | 跨品牌拒绝后 executor 未触发 | ✅ PASS | executor spy.calls before == after |
| T14 | 原有审批机制未被削弱 | ✅ PASS | requires_approval=True + 无批准记录 → blocked |

### 2.3 t_growth_strategies（T15–T21 跨组织）

| 用例 | 场景 | 结果 | 关键断言 |
|------|------|------|---------|
| T15 | Brand A + Brand A diagnosis（同组织同品牌正向） | ✅ PASS | ok=True, generate_strategies spy +1 |
| T16 | Brand A + Brand B diagnosis（**跨组织跨品牌**） | ✅ PASS | ok=False, generate_strategies spy 不变 |
| T17 | 不存在的 diagnosis_id | ✅ PASS | ok=False, error=诊断不存在 |
| T18 | 非法 diagnosis_id | ✅ PASS | ok=False, error=diagnosis_id 非法 |
| T19 | 跨品牌 generate_strategies 调用次数 0 | ✅ PASS | spy.calls before == after |
| T20 | 跨品牌拒绝后 GrowthStrategy 不变 | ✅ PASS | DB strategy count 不变 |
| T21 | 无 diagnosis_id 时内部 run_diagnosis 正常路径 | ✅ PASS | ok=True, generate_strategies spy +1 |

**⚠️ 纠正**：T15 是同品牌正向测试（Brand A + Brand A diagnosis），**不是同组织跨品牌攻击**。T22/T23/T24 才是真实同组织跨品牌攻击。

### 2.4 同组织跨品牌攻击（T22–T24，FINAL 快照校正）

Organization_X 下的 Brand_A 与 Brand_A2：
```
Brand_A.org_id    == Brand_A2.org_id    ✅ 真实 DB 验证（每次测试独立执行 _assert_same_org_diff_brand）
Brand_A.id        != Brand_A2.id        ✅ 真实 DB 验证
```

#### 关键修正点

| 修正项 | 原版本问题 | 本版本 |
|--------|----------|-------|
| **T22 快照时机** | 先执行攻击、再建快照、再执行第二次攻击比较——无法证明**第一次**攻击前后的副作用 | **一次攻击**：snap_before → attack → snap_after → 比较 before == after |
| **ContentTopic 快照** | `_db_snapshot` 只覆盖 ContentAsset，不覆盖 ContentTopic | **新增 ContentTopic 快照**（`topics` 键：id + title） |
| **TaskLog 快照（查询集合缺陷 → 最终校正）** | 初版用 `TaskLog.id.in_(g["task_logs"])`，但 `task_logs` registry 只有初始化、从不登记 ID，查询集合恒为空，无法可靠捕获日志变化；仅有独立 count 断言 | **改为按 `TaskLog.task_id.in_(g["growth_tasks"])` 反查**（L383），覆盖该批 GrowthTask 的全部日志，六字段 + 稳定排序；T23 同时保留独立 count 断言作为额外防御 |
| **T24 GrowthStrategy** | 只检查 Brand A 的 GrowthStrategy 数量 | **检查双品牌**：Brand A + Brand A2 GrowthStrategy 数量均不变 |

#### 测试结果

| 用例 | 攻击路径 | 快照覆盖 | 结果 |
|------|---------|---------|------|
| **T22** | Brand_A → Brand_A2 ContentAsset | ContentAsset + ContentTopic | ✅ 一次攻击后 snap_before == snap_after |
| **T23** | Brand_A → Brand_A2 GrowthTask | GrowthTask 快照 + ApprovalRequest 快照 + **TaskLog 完整记录列表快照（按 GrowthTask ID 反查）** + **TaskLog count 独立断言** + executor spy 不调用 | ✅ 快照整体一致（含 `task_logs` 键存在性断言）+ tasklog_before == tasklog_after |
| **T24** | Brand_A → Brand_A2 GrowthDiagnosis | GrowthDiagnosis 快照 + **双品牌 GrowthStrategy 数量** | ✅ 快照不变 + strats_a_before==after + strats_a2_before==after |

每个测试通过辅助函数 `_assert_same_org_diff_brand(db, brand_a_id, brand_a2_id)` 执行真实 SQL 验证。

### 2.5 TaskLog 真实模型说明与快照最终校正（R3）

#### 2.5.1 TaskLog ORM 模型（业务代码，本阶段零改动）

源码位置：`backend/app/models/growth.py` L95–L111

```python
class TaskLog(Base):
    __tablename__ = "task_logs"
    id          = UUID pk
    task_id     = FK(growth_tasks.id, CASCADE)   # GrowthTask 外键
    run_id      = FK(agent_runs.id, CASCADE)
    level       = String(10)  # info / warning / error
    event       = String(80)  # start / success / failed / approval_required ...
    message     = Text
    detail      = JSONB
    created_at  = DateTime
```

#### 2.5.2 快照查询集合缺陷与最终校正

- **缺陷事实**：FINAL 校正第一版的 `_db_snapshot` 使用 `TaskLog.id.in_(g["task_logs"])`，而 env fixture 中的 `task_logs` 列表仅在 L71 初始化为 `[]`，整个测试过程从不登记任何 TaskLog ID。因此该分支查询集合恒为空，只能得到空列表，**无法可靠捕获目标 GrowthTask 的 TaskLog 新增/修改/删除**。
- **最终校正（本阶段唯一测试代码改动）**：`_db_snapshot`（L374–L398）改为按已登记的 GrowthTask ID 反查：
  - 查询条件 `TaskLog.task_id.in_(g["growth_tasks"])`（L383）；
  - 字段含 `id / task_id / event / message / level / created_at` 六列（L379–L382）；
  - `order_by(TaskLog.created_at.asc(), TaskLog.id.asc())` 稳定排序（L384），保证 before/after 比较可靠；
  - `growth_tasks` 为空时返回 `items["task_logs"] = []`，不执行无意义全表查询（L377、L397–L398）；
  - 不再读取手动 registry `g["task_logs"]`（该空 key 保留在 fixture 中但已不参与查询）。
- **探针实证（非提交脚本，验证后删除）**：构造一个 GrowthTask 并手动写入 2 条 TaskLog 后调用 `_db_snapshot`，确认：空任务时 `task_logs == []`；写入后捕获到 2 条、每条 6 字段、`task_id` 指向目标任务、`created_at` 非空、排序稳定、同状态两次快照完全一致；清理后回到空列表。证明新查询能**真实捕获**日志，而非空集恒等的假象。

#### 2.5.3 T23 的五重证据

T23（L758–L802）在攻击前后各调用一次 `_db_snapshot(env)` 并比较整个快照，且同时具备：
1. **GrowthTask 快照一致**（`items["tasks"]`）；
2. **ApprovalRequest 快照一致**（`items["approvals"]`）；
3. **TaskLog 完整记录列表快照一致**（`items["task_logs"]`，且 L773 / L793 显式断言 `task_logs` 键存在、类型为 list）；
4. **TaskLog count 独立断言保留**（L777 / L798，`count(TaskLog where task_id==task_a2)` before == after，作为额外防御，未被快照替代）；
5. **executor spy 不增加**（L789–L790）。

#### 2.5.4 拒绝路径为何不写 TaskLog

正常 TaskLog 写入路径（均在 `executor.execute_task` 内部）：
- **L61**：审批门拒 → `_log(event="approval_required", level="warning")` + commit
- **L67**：开始执行 → `_log(event="start")` + commit
- **L75**：人工挂起 → `_log(event="manual_required", level="warning")` + commit
- **L85**：工具成功 → `_log(event="success")` + 复测日志
- **L99**：工具失败 → `_log(event="failed", level="error")` + commit

**关键**：executor.execute_task 的品牌断言（L39）在任何 TaskLog 写入之前。而 `t_task_execute`（tools.py L290–L298）在调用 executor 之前已经做了资源级品牌断言并返回 `_fail`。所以跨品牌拒绝路径**完全不会调用 executor**，自然也不会写入 TaskLog。

T23 中：
- `tasklog_before = db.execute(count TaskLog where task_id==task_a2)` → 0（task 刚创建未执行）
- 跨品牌攻击 → `t_task_execute` 断言失败 → `return _fail`（不调 executor）
- `tasklog_after = ...` → 仍为 0；同时统一快照的 `task_logs` 列表 before == after

`before == after` 成立，拒绝路径不产生 TaskLog。

### 2.6 GrowthStrategy 真实模型说明（R4）

源码位置：`backend/app/models/growth_strategy.py`

GrowthStrategy 有 `brand_id` 外键（直接关联 Brand），所以 GrowthStrategy 归属是**品牌级**的。T24 现在同时检查：
- Brand_A 下 GrowthStrategy 数量不变（攻击方）
- Brand_A2 下 GrowthStrategy 数量不变（资源归属方）

防止任何一方被写入新策略记录。

## 3. 三类测试场景汇总

| 场景 | 覆盖用例 | 描述 | 结果 |
|------|---------|------|------|
| **同组织同品牌正向** | T1, T7, T15, T21 | payload.brand_id == 资源 brand_id | 正常执行，pipeline 被调用 |
| **跨组织跨品牌攻击** | T2, T8, T16 | Organization_X → Organization_Y | evaluate_asset/executor/generate_strategies 全部拒绝 |
| **同组织跨品牌攻击** | T22, T23, T24 | Organization_X 内 Brand_A → Brand_A2 | **同样被拒绝，三类实体快照不变** |
| **参数边界** | T3, T4, T9, T10, T17, T18 | 不存在 ID / 非法 ID | 结构化失败 |
| **副作用验证** | T5, T6, T11, T12, T13, T19, T20, **T22, T23, T24** | 拒绝路径无副作用 | DB 无变化 + spy count 不变 |
| **审批保留** | T14 | requires_approval + 无批准记录 | blocked（审批机制未被削弱） |

## 4. 回归套件（本轮真实执行）

本轮（TaskLog 快照最终校正）执行口径：专项单独跑、6 个安全回归文件合并跑、全量后端跑。

| 套件（本轮执行方式） | 通过 | 失败 | 耗时 |
|------|------|------|------|
| **P1-10B 专项（T1–T24，单独运行）** | **24** | 0 | 1.87s |
| **6 个安全回归文件（合并运行）**：P1-10F / 10E / 10A / P1-08 / 06 / 09 | **94** | 0 | 55.74s |
| **全量后端 `pytest tests/`（重新真实执行）** | **461** | **0** | 140.42s |

6 个安全回归文件的逐文件计数（在上一阶段 132df2a 已逐文件单独验证，本轮文件未改、合并结果同为 94，引用如下，非本轮单独重跑）：P1-10F=21、P1-10E=15、P1-10A=15、P1-08=12、P1-06=8、P1-09=23，合计 94。

说明：
- 本轮专项 24、合并回归 94、全量 461 均为**当前测试文件真实执行**结果，未沿用历史 461 充数；全量数字与上一阶段一致，因本阶段仅改动测试内部查询逻辑，无新增/删除用例。
- Growth Orchestrator / Growth Priority / Tenant Isolation Baseline / P1-04 / P1-07 等其余历史回归套件，本轮未逐文件单独执行，**其覆盖已包含在全量后端 461 passed 内**，不重复宣称单独结果。
- 无 skip/xfail/error。

**无新增 skip/xfail/error**。

## 5. 数据清理证据

每轮专项测试运行后，fixture teardown 按 FK 依赖顺序清理：
```
GrowthStrategy (brand_id)
  → GrowthDiagnosis (brand_id)
  → ApprovalRequest → GrowthTask
  → AgentRun → ContentAsset → ContentTopic → UserBrandPermission → Brand
  → User → Organization
```
TaskLog 通过 GrowthTask 的 CASCADE ON DELETE 自动清理（模型见 `backend/app/models/growth.py` L101–L103）。

**事后验证**（本轮独立脚本，通过应用 `SessionLocal` 连本地回环测试库，三层扫描，非生产库）：
```
== 1) 根/前缀实体 ==
brands(p1b10)                      = 0
organizations(p1b10)               = 0
users(p1b10)                       = 0
content_topics(p1b10 title)        = 0
content_assets(p1b10 title)        = 0
growth_tasks(p1b10 title)          = 0
growth_diagnoses(trigger p1b10)    = 0
approval_requests(p1b10 reason)    = 0
agent_runs(goal p1b10)             = 0
== 2) brand_id 孤儿子表（应全为 0）==
orphan_content_topics             = 0
orphan_content_assets             = 0
orphan_growth_tasks               = 0
orphan_growth_diagnoses           = 0
orphan_growth_strategies          = 0
orphan_approval_requests          = 0
orphan_agent_runs                 = 0
orphan_user_brand_permissions     = 0
== 3) TaskLog 孤儿 ==
orphan_task_logs                  = 0
==========================================
ZERO_RESIDUE
```
- 第 1 层按 p1b10 前缀/标记确认根实体零残留；
- 第 2 层对全部 8 张含 brand_id 外键的子表做孤儿扫描（不依赖生成标题是否带前缀，覆盖 GrowthStrategy 等无 p1b10 前缀的实体）；
- 第 3 层确认无悬空 TaskLog（验证 CASCADE 生效）。

结论：本阶段测试数据零残留。

## 6. 本轮提交与 CI 证据

| 项 | 值 |
|----|-----|
| 授权基线 | `132df2adf8a385510c9e5f7c27478ef883da6c09` |
| 本轮代码提交（证据截止 SHA） | `9943cd62cc82da4302df674838ff537403830e5e` — `test(security): query task logs by growth task ids` |
| 本轮代码提交 CI Run | `48785212737`，headSha = `9943cd62cc82da4302df674838ff537403830e5e`（完全匹配） |
| Backend Tests (pytest) | ✅ success（Job `149983689007`） |
| Database Migrations (Alembic + pgvector) | ✅ success（Job `149983689527`） |
| Frontend Checks (tsc + Next build) | ✅ success（Job `149983689192`） |
| 本轮报告提交（文档修订前） | `7943569b633f4832c097a3f1bf9838b23ef7ef7a` — `docs(security): finalize P1-10B task log snapshot evidence` |
| 本轮报告提交 CI Run | `48799890470`，headSha = `7943569b633f4832c097a3f1bf9838b23ef7ef7a`（完全匹配） |
| 该 Run 三 Job | Backend Tests ✅ `150034790418` / Database Migrations ✅ `150034789682` / Frontend Checks ✅ `150034790100` |
| 本轮文档修订提交 | `docs(security): finalize P1-10B acceptance CI evidence`；其 SHA 提交前无法预知，由提交后 GitHub Actions 确认 |
| 累计 CI | **10 次 Run / 30 个 Job 全部 success**（P1-10B 原始 3 + R1 3 + FINAL 2 + TaskLog 2） |
| 改动范围 | 仅 `backend/tests/test_p1_10b_agent_tool_brand_isolation.py`（+29/-8，两处 hunk：`_db_snapshot` TaskLog 分支、T23 断言），**业务代码零改动** |

说明：`9943cd6` 是本轮**测试代码证据截止 SHA**，本文全部测试数字（专项 24 / 回归 94 / 全量 461）均基于该 SHA 真实执行；报告提交 `7943569` 与本次文档修订提交仅追加文档，不改动任何代码或测试。两个报告提交对应的 Backend Tests CI Job 结论为 success，但本轮未读取其 JUnit 报告，因此不声称已独立核实 CI 中具体通过用例数量。
