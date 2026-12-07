# 05 · P1-08 证据索引

**授权基线：** `501744deafd0a80251f50eb7734dcaf9ef8238f5`
**代码提交：** `29a3b4c51c62fe4aba525a4755b46e05623379fb`
**代码提交信息：** `fix(security): bind growth approvals to task tenant and action`
**报告提交：** `37673745a15ddef175a76094cd09f055b166f844`
**报告提交信息：** `docs(security): record P1-08 growth approval isolation closure`

---

## 1. 代码证据

| 文件 | 行号 | 内容 |
|---|---|---|
| `backend/app/routers/growth.py` | L12 | 引入 `assert_brand_access` |
| `backend/app/routers/growth.py` | L173-195 | `create_approval`：真实任务读取 → 品牌/动作一致性 → 品牌授权 → 落库 |
| `backend/app/routers/growth.py` | **L185** | 关联任务审批的 `assert_brand_access(ctx, task.brand_id, ...)` |
| `backend/app/routers/growth.py` | **L189-190** | 无任务审批的 `assert_brand_access(ctx, payload.brand_id, ...)` |
| `backend/app/routers/growth.py` | L213-233 | `review_approval`：关联任务一致性校验先于状态写入 |
| `backend/app/growth/executor.py` | L36-52 | 执行器最终审批门与 fail-closed 分支 |
| `backend/app/growth/executor.py` | **L41-44** | task_id / brand_id / action_type / status 四字段查询条件 |
| `backend/app/growth/executor.py` | L54 / L69 | running 状态写入与 `call_tool` 均位于审批门之后 |

## 2. 测试证据

| 文件 | 测试 | 结果 |
|---|---|---|
| `backend/tests/test_p1_08_growth_approval_tenant_isolation.py` | `test_t1_cross_brand_approval_creation_rejected` | PASS（422，无记录） |
| 同上 | `test_t2_same_brand_approval_created` | PASS（201，字段一致） |
| 同上 | `test_t3_missing_task_returns_404_without_side_effect` | PASS（404，无副作用） |
| 同上 | `test_t4_forged_action_type_rejected` | PASS（422） |
| 同上 | `test_t5_cross_brand_permission_denied` | PASS（403，无副作用） |
| 同上 | `test_t6_approval_without_task_keeps_brand_scope` | PASS（201 / 403） |
| 同上 | `test_t7_review_rejects_brand_mismatch` | PASS（422，仍 pending） |
| 同上 | `test_t8_executor_rejects_cross_brand_legacy_approval` | PASS（blocked，工具 0 次） |
| 同上 | `test_t9_executor_rejects_action_mismatch` | PASS（blocked，工具 0 次） |
| 同上 | `test_t10_valid_approval_executes_once` | PASS（done，工具 1 次） |
| 同上 | `test_t11_missing_approval_blocked` | PASS（blocked，工具 0 次） |
| 同上 | `test_t12_task_without_approval_executes` | PASS（done，工具 1 次） |
| `backend/tests/security_audit/test_p1_05_attack_surface.py` | `test_growth_approval_cross_brand_task_reference_bypasses_gate`（L389-475） | PASS（回归翻转） |
| `backend/tests/security_audit/test_p1_05_attack_surface.py` | R1 / R2 / R3 及其他测试 | PASS（未改动） |

## 3. 执行结果

| 命令 | 结果 |
|---|---|
| `pytest tests/test_p1_08_growth_approval_tenant_isolation.py` | **12 passed** |
| `pytest tests/security_audit/test_p1_05_attack_surface.py` | **6 passed** |
| `pytest tests/test_p0_security_closure.py tests/test_p1_tenant_isolation.py tests/test_p1_04_content_strategy_isolation.py tests/test_p1_06_content_generate_isolation.py tests/test_p1_07_rbac_brand_membership_isolation.py tests/security_audit/test_p1_05_attack_surface.py tests/test_p1_08_growth_approval_tenant_isolation.py tests/test_stage16_1_api_key_security.py tests/test_stage16_1_1_bidirectional_auth.py` | **150 passed in 111.89s** |
| `pytest tests/test_growth_priority.py tests/test_growth_orchestrator.py tests/test_m13_growth.py` | **27 passed in 0.64s** |
| `pytest`（全量） | **363 passed in 129.52s** |
| `pytest --collect-only -q` | **363 tests collected in 0.84s，0 error** |
| `pytest tests/security_audit/test_p1_05_attack_surface.py tests/test_p1_08_growth_approval_tenant_isolation.py`（复核） | **18 passed in 11.57s** |

## 4. CI 证据（双提交）

| 提交类型 | 完整 SHA | Run ID | head_sha | Backend Tests | Database Migrations | Frontend Checks |
|---|---|---|---|---|---|---|
| 代码提交 | `29a3b4c51c62fe4aba525a4755b46e05623379fb` | `47806351709` | `29a3b4c51c62fe4aba525a4755b46e05623379fb` | success | success | success |
| 报告提交 | `37673745a15ddef175a76094cd09f055b166f844` | `47807160817` | `37673745a15ddef175a76094cd09f055b166f844` | success | success | success |

两次 CI 的 `head_sha` 均与各自提交 SHA 完全一致；两次运行的
Backend Tests (pytest)、Database Migrations (Alembic + pgvector)、
Frontend Checks (tsc + Next build) 三个 Job 均为 success。

## 5. 报告交付物

| 交付物 | 路径 |
|---|---|
| 修复设计 | `docs/audits/PHASE_P1_08_GROWTH_APPROVAL_ISOLATION/01_P1_08_SECURITY_FIX_DESIGN.md` |
| 测试报告 | `docs/audits/PHASE_P1_08_GROWTH_APPROVAL_ISOLATION/02_P1_08_ATTACK_AND_REGRESSION_TEST_REPORT.md` |
| 实施审查 | `docs/audits/PHASE_P1_08_GROWTH_APPROVAL_ISOLATION/03_P1_08_IMPLEMENTATION_REVIEW.md` |
| 最终验收 | `docs/audits/PHASE_P1_08_GROWTH_APPROVAL_ISOLATION/04_P1_08_FINAL_ACCEPTANCE.md` |
| 证据索引 | `docs/audits/PHASE_P1_08_GROWTH_APPROVAL_ISOLATION/05_P1_08_EVIDENCE_INDEX.md` |
