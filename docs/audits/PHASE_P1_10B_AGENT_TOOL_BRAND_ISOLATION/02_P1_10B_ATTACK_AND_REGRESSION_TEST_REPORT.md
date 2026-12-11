# P1-10B 攻击与回归测试报告

- **测试文件**：`backend/tests/test_p1_10b_agent_tool_brand_isolation.py`
- **环境**：本地回环 PostgreSQL（测试 DSN），拒绝 production
- **测试数据前缀**：`p1b10`
- **组织/品牌**：Organization_X → Brand_A / Brand_A2；Organization_Y → Brand_B（跨组织 + 同组织双场景）
- **Spy 覆盖**：`evaluate_asset`、`generate_strategies`、`executor.execute_task`（原函数包裹 + 调用计数）

---

## 1. 修复前基线攻击复现

在授权基线 `ccca817` 上，只跑跨品牌攻击用例（T2 / T8 / T16），观察真实漏洞行为：

| 用例 | 输入 | 预期（修复前） | 实际（修复前） |
|------|------|--------------|--------------|
| T2 content_validate 跨品牌 | brand_id=A, asset_id=B | evaluate_asset spy calls=0 | **evaluate_asset 被调用 1 次**（真实调用，返回 B 的内容） |
| T8 task_execute 跨品牌 | brand_id=A, task_id=B | executor spy calls=0 | **executor.execute_task 被调用 1 次**（执行 B 的任务） |
| T16 growth_strategies 跨品牌 | brand_id=A, diagnosis_id=B | generate_strategies spy calls=0 | **generate_strategies 被调用 1 次**（读取 B 的 problems，为 A 写新策略） |

**结论**：U6 三个工具均确认存在真实跨品牌攻击向量。

## 2. 修复后专项测试（21 passed）

运行命令：
```
cd backend
python -m pytest tests/test_p1_10b_agent_tool_brand_isolation.py -o addopts="" -v
```

### 2.1 t_content_validate（T1–T6）

| 用例 | 场景 | 结果 | 关键断言 |
|------|------|------|---------|
| T1 | Brand A + Brand A asset | ✅ PASS | ok=True, evaluate_asset spy +1 |
| T2 | Brand A + Brand B asset（跨组织） | ✅ PASS | ok=False, data=None, evaluate_asset spy calls 不变 |
| T3 | 不存在的 asset_id | ✅ PASS | ok=False, error=内容不存在, spy 不变 |
| T4 | 非法 asset_id（not-a-uuid） | ✅ PASS | ok=False, error=asset_id 非法 |
| T5 | 跨品牌 evaluate_asset 调用次数 0 | ✅ PASS | spy.calls before == after |
| T6 | 跨品牌不泄漏 B 的正文/sources/评分 | ✅ PASS | result.data is None |

### 2.2 t_task_execute（T7–T14）

| 用例 | 场景 | 结果 | 关键断言 |
|------|------|------|---------|
| T7 | Brand A + Brand A task（无审批） | ✅ PASS | ok=True/blocked, executor spy +1 |
| T8 | Brand A + Brand B task（跨组织） | ✅ PASS | ok=False, executor spy calls 不变 |
| T9 | 不存在的 task_id | ✅ PASS | ok=False, error=任务不存在 |
| T10 | 非法 task_id | ✅ PASS | ok=False, error=task_id 非法 |
| T11 | 跨品牌拒绝后 GrowthTask 状态不变 | ✅ PASS | before snapshot == after snapshot |
| T12 | 跨品牌拒绝后 ApprovalRequest 不变 | ✅ PASS | before snapshot == after snapshot |
| T13 | 跨品牌拒绝后 executor 未触发 | ✅ PASS | executor spy.calls before == after |
| T14 | 原有审批机制未被削弱 | ✅ PASS | requires_approval=True + 无批准记录 → blocked |

### 2.3 t_growth_strategies（T15–T21）

| 用例 | 场景 | 结果 | 关键断言 |
|------|------|------|---------|
| T15 | Brand A + Brand A diagnosis | ✅ PASS | ok=True, generate_strategies spy +1 |
| T16 | Brand A + Brand B diagnosis（跨组织） | ✅ PASS | ok=False, generate_strategies spy 不变 |
| T17 | 不存在的 diagnosis_id | ✅ PASS | ok=False, error=诊断不存在 |
| T18 | 非法 diagnosis_id | ✅ PASS | ok=False, error=diagnosis_id 非法 |
| T19 | 跨品牌 generate_strategies 调用次数 0 | ✅ PASS | spy.calls before == after |
| T20 | 跨品牌拒绝后 GrowthStrategy 不变 | ✅ PASS | DB 中 strategy count 不变 |
| T21 | 无 diagnosis_id 时内部 run_diagnosis 正常路径 | ✅ PASS | ok=True, generate_strategies spy +1 |

### 2.4 同组织双品牌验证

T2/T8/T16 攻击输入使用 `brand_a_org_x` / `brand_b_org_y`（跨组织），T15 用 `brand_a_org_x` + `brand_a2_org_x`（同组织双品牌）——覆盖"同组织不同品牌"租户边界场景。

## 3. 同品牌正向回归

三个工具在品牌一致的正常路径上：
- 返回结构 `_ok("tool", {"data": ...})` 不变
- `evaluate_asset` / `generate_strategies` / `executor.execute_task` 被正常调用
- 审批机制保持原状（T14 未批准任务 blocked）
- GrowthDiagnosis 无 diagnosis_id 分支走内部 run_diagnosis，正常生成诊断 → 生成策略

## 4. 回归套件

| 套件 | 文件数 | 通过 | 失败 |
|------|-------|------|------|
| **P1-10B 专项** | 1 | **21** | 0 |
| P1-10F Worker API Key 身份 | 1 | 22 | 0 |
| P1-10E API Key 品牌归属 | 1 | ✅ | 0 |
| P1-10A Org List / Role Boundary | 1 | ✅ | 0 |
| P1-08 Growth Approval Tenant 隔离 | 1 | ✅ | 0 |
| P1-06 Content Generate Isolation | 1 | ✅ | 0 |
| P1-09 Indirect Reference Integrity | 1 | ✅ | 0 |
| Growth Orchestrator + Priority | 2 | ✅ | 0 |
| Tenant Isolation Baseline | 1 | ✅ | 0 |
| P1-04 Content Strategy / P1-07 RBAC | 2 | ✅ | 0 |
| **全量后端** | — | **458** | **0** |

**无新增 skip/xfail/error**。

## 5. 数据清理证据

每轮专项测试运行后，fixture teardown 按 FK 依赖顺序清理：
```
GrowthStrategy (brand_id)
  → GrowthDiagnosis (brand_id)
  → ApprovalRequest → GrowthTask
  → AgentRun → ContentAsset → ContentTopic → UserBrandPermission → Brand
  → User
  → Organization
```

**事后验证**（独立脚本扫描）：
```
After: Brands=0, Topics=0, Users=0, Orgs=0
```
零残留。
