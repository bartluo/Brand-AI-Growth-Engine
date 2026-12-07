# 02 · P1-08 攻击与回归测试报告

**授权基线：** `501744deafd0a80251f50eb7734dcaf9ef8238f5`
**代码提交：** `29a3b4c51c62fe4aba525a4755b46e05623379fb`

测试文件：`backend/tests/test_p1_08_growth_approval_tenant_isolation.py`
（真实 FastAPI + 真实隔离 PostgreSQL + 真实 GrowthTask / ApprovalRequest / JWT；
未 mock `assert_brand_access` 等授权函数；仅执行器最终门测试替换 `call_tool` 以统计调用次数）

---

## 1. T1-T12 结果

| # | 测试名称 | 攻击 / 场景条件 | HTTP / 执行结果 | 数据库副作用检查 | 工具调用 | 结果 |
|---|---|---|---|---|---|---|
| T1 | `test_t1_cross_brand_approval_creation_rejected` | 攻击者拥有品牌 A，body brand_id=A，task_id=品牌 B（他组织）真实任务 | **422**（品牌与任务归属不一致） | ApprovalRequest 总数不变；目标任务审批数 0；任务仍 `open`；无 TaskLog | 不涉及 | PASS |
| T2 | `test_t2_same_brand_approval_created` | 品牌 A 管理者，body brand_id=A，task_id=品牌 A 真实任务 | **201** | 落库 brand_id/task_id/action_type 与真实任务三者一致；status=pending | 不涉及 | PASS |
| T3 | `test_t3_missing_task_returns_404_without_side_effect` | task_id 为随机不存在 UUID | **404** | ApprovalRequest 总数不变；该 task_id 审批数 0 | 不涉及 | PASS |
| T4 | `test_t4_forged_action_type_rejected` | 真实任务 `manual_website_fix`，请求 action_type=`external_publish` | **422** | 不创建审批；任务仍 `open` | 不涉及 | PASS |
| T5 | `test_t5_cross_brand_permission_denied` | 同组织；攻击者仅品牌 A 权限，body brand_id=品牌 B，task_id=品牌 B 任务 | **403** | ApprovalRequest 总数不变；目标任务审批数 0；任务仍 `open` | 不涉及 | PASS |
| T6 | `test_t6_approval_without_task_keeps_brand_scope` | 无 task_id：有品牌 A 权限 → 合法；无品牌 B 权限 → 拒 | **201 / 403** | 合法记录 brand_id=A、task_id=NULL；越权请求总数不变、品牌 B 审批数 0 | 不涉及 | PASS |
| T7 | `test_t7_review_rejects_brand_mismatch` | 直接构造历史异常审批：approval.brand_id=A，task_id 指向品牌 B 任务；尝试 approved | **422** | 审批仍 `pending`，reviewer/reviewed_at 仍空；任务仍 `open` | 不涉及 | PASS |
| T8 | `test_t8_executor_rejects_cross_brand_legacy_approval` | 任务属于品牌 B；已批准审批属于品牌 A；action_type 与任务一致；`execute_task(task, approved=True)` | 返回 **blocked** | 任务 `blocked`；无复测；无 start/success 日志；审批记录未被篡改 | **0** | PASS |
| T9 | `test_t9_executor_rejects_action_mismatch` | 审批 task_id/brand_id 正确、status=approved，action_type 与任务不一致 | 返回 **blocked** | 任务 `blocked`；无复测；无 start 日志 | **0** | PASS |
| T10 | `test_t10_valid_approval_executes_once` | 品牌、任务、动作全部一致的 approved 审批，`approved=True` | 返回 **done** | 任务 `done`；start/success 日志存在；自动复测记录 1 条；审批保持 approved | **1**（`website_audit`） | PASS |
| T11 | `test_t11_missing_approval_blocked` | 需要审批的任务，无任何 approved 审批 | 返回 **blocked** | 任务 `blocked`；无复测；无 start 日志 | **0** | PASS |
| T12 | `test_t12_task_without_approval_executes` | 不需要审批的普通任务（`generate_geo_content`） | 返回 **done** | 任务 `done`；start/success 日志；复测记录 1 条 | **1**（`growth_plan`） | PASS |

所有拒绝类用例均同时断言：审批记录数量/状态、任务状态、TaskLog 事件、复测记录、
工具调用次数；不存在仅凭 HTTP 状态码判定的用例。

## 2. 测试自检修正说明

首轮执行 T10/T12 时断言 `GrowthTask.retest_task_id` 非空失败。定位为既有
`create_retest_for_task()` 在 `GrowthRetest` 主键 flush 前读取 `retest.id`，反向关联字段
恒为 `None`（既有代码行为，与本阶段修复无关，且 `retest.py` 不在授权修改范围）。
测试改为断言 `growth_retests` 表中存在对应 `task_id` 的真实记录，并在 T10 断言
`retest_scheduled` 日志，覆盖「自动复测流程未被破坏」。修正后 T10/T12 通过。

## 3. P1-05 历史 R4 测试更新

文件：`backend/tests/security_audit/test_p1_05_attack_surface.py`
仅修改 `test_growth_approval_cross_brand_task_reference_bypasses_gate`（L389-475），
R1/R2/R3 及其他测试未改动。

| 原断言（复现漏洞） | 修复后断言（回归） |
|---|---|
| 跨品牌审批创建 `201` | **`422` 拒绝**，且 `approval_requests` 无新增 |
| 审批审核 `200` | 历史异常审批审核 **`422` 拒绝**，状态仍 `pending` |
| `execute_task` 非 blocked（采信跨品牌审批） | **`blocked`**，`call_tool` 调用 0 次，任务不进入 running/done |
| 未检查副作用 | 无复测记录、无 `start` 日志 |

未使用 skip / xfail，未删除攻击步骤。

## 4. 回归执行结果

| 命令范围 | 结果 |
|---|---|
| `pytest tests/test_p1_08_growth_approval_tenant_isolation.py` | **12 passed** |
| `pytest tests/security_audit/test_p1_05_attack_surface.py` | **6 passed** |
| P0 + P1 Tenant + P1-04 + P1-06 + P1-07 + P1-05 + P1-08 + API Key Security + stage16_1_1 组合回归 | **150 passed in 111.89s** |
| `pytest tests/test_growth_priority.py tests/test_growth_orchestrator.py tests/test_m13_growth.py` | **27 passed in 0.64s** |
| `pytest`（全量后端） | **363 passed in 129.52s** |
| `pytest --collect-only -q` | **363 tests collected in 0.84s，0 error** |
| P1-05 + P1-08 复核（测试自检修正后） | **18 passed in 11.57s** |

P1-08 新增 12 项后，全量用例数由基线 351 增至 363，无新增失败、无新增 skip/xfail。
