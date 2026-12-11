# P1-10B 攻击与回归测试报告（R1 同组织补齐）

- **测试文件**：`backend/tests/test_p1_10b_agent_tool_brand_isolation.py`（770+ 行）
- **环境**：本地回环 PostgreSQL（测试 DSN），拒绝 production
- **测试数据前缀**：`p1b10`
- **组织/品牌**：
  - Organization_X（org_id_OX）→ Brand_A（id_A） + Brand_A2（id_A2）  **同组织不同品牌**
  - Organization_Y（org_id_OY）→ Brand_B（id_B）
  - 关系验证：`Brand_A.org_id == Brand_A2.org_id`（真实 DB 查询），`Brand_A.id != Brand_A2.id`
- **Spy 覆盖**：`evaluate_asset`、`generate_strategies`、`executor.execute_task`（原函数包裹 + 调用计数）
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

**⚠️ 纠正**：T15 是同品牌正向测试（Brand A + Brand A diagnosis），**不是同组织跨品牌攻击**。原报告 §2.4 曾错误地将 T15 描述为同组织双品牌验证——这是不准确的。本任务新增 T22/T23/T24 才是真实同组织跨品牌攻击。

### 2.4 同组织跨品牌攻击（T22–T24，本任务补齐）

Organization_X 下的 Brand_A 与 Brand_A2：
```
Brand_A.org_id    == Brand_A2.org_id    ✅ 真实 DB 验证
Brand_A.id        != Brand_A2.id        ✅ 真实 DB 验证
```

| 用例 | 场景 | 结果 | 关键断言 |
|------|------|------|---------|
| **T22** | Brand A + Brand A2 ContentAsset（**同组织跨品牌**） | ✅ PASS | ok=False, data=None, evaluate_asset spy 不变, DB 快照不变 |
| **T23** | Brand A + Brand A2 GrowthTask（**同组织跨品牌**） | ✅ PASS | ok=False, data=None, executor spy 不变, DB 快照不变 |
| **T24** | Brand A + Brand A2 GrowthDiagnosis（**同组织跨品牌**） | ✅ PASS | ok=False, data=None, generate_strategies spy 不变, GrowthStrategy count 不变 |

每个测试通过辅助函数 `_assert_same_org_diff_brand(db, brand_a_id, brand_a2_id)` 执行真实 SQL 验证：
```python
rows = db.execute(select(Brand.id, Brand.org_id)
                  .where(Brand.id.in_([brand_a_id, brand_a2_id]))).all()
pair = {r[0]: r[1] for r in rows}
assert pair[brand_a_id] == pair[brand_a2_id]   # 同组织
assert brand_a_id != brand_a2_id               # 不同品牌
```

**同组织跨品牌攻击结果**：
- evaluate_asset / executor / generate_strategies **全部未被调用**（spy count == before）
- DB 快照 before == after（无副作用）
- 返回统一 `_fail` 结构，`data=None`，无敏感内容泄漏

## 3. 三类测试场景汇总

| 场景 | 覆盖用例 | 描述 | 结果 |
|------|---------|------|------|
| **同组织同品牌正向** | T1, T7, T15, T21 | payload.brand_id == 资源 brand_id | 正常执行，pipeline 被调用 |
| **跨组织跨品牌攻击** | T2, T8, T16（基线复现 + 修复后拒绝） | Organization_X → Organization_Y | evaluate_asset/executor/generate_strategies 全部拒绝 |
| **同组织跨品牌攻击** | T22, T23, T24（本任务补齐） | Organization_X 内 Brand_A → Brand_A2 | 同样被拒绝，pipeline 不调用 |
| **参数边界** | T3, T4, T9, T10, T17, T18 | 不存在 ID / 非法 ID | 结构化失败 |
| **副作用验证** | T5, T6, T11, T12, T13, T19, T20 | 拒绝路径无副作用 | DB 无变化，spy count 不变 |
| **审批保留** | T14 | requires_approval + 无批准记录 | blocked（审批机制未被削弱） |

## 4. 回归套件

| 套件 | 通过 | 失败 |
|------|------|------|
| **P1-10B 专项（T1–T24）** | **24** | 0 |
| P1-10F Worker API Key 身份 | 22 | 0 |
| P1-10E API Key 品牌归属 | ✅ | 0 |
| P1-10A Org List / Role Boundary | ✅ | 0 |
| P1-08 Growth Approval Tenant 隔离 | ✅ | 0 |
| P1-06 Content Generate Isolation | ✅ | 0 |
| P1-09 Indirect Reference Integrity | ✅ | 0 |
| Growth Orchestrator + Priority | ✅ | 0 |
| Tenant Isolation Baseline | ✅ | 0 |
| P1-04 Content Strategy / P1-07 RBAC | ✅ | 0 |
| **全量后端** | **461** | **0** |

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

**事后验证**（独立脚本扫描）：
```
p1b10 Brands=0, Topics=0, Assets=0, Users=0, Orgs=0
```
零残留。
