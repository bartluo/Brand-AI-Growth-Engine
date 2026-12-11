# P1-10C-R1 证据索引

**任务编号：** `PHASE-P1-10C-R1-COMPETITORS-API-KEY-DEFENSE-IMPLEMENTATION-001`
**索引日期：** 2026-12-11

---

## 1. 基线证据

| 证据 | 命令 | 结果 |
|---|---|---|
| HEAD | `git rev-parse HEAD` | `ccc9c9400201f31903189abc8ec0020dc3d22fc9` |
| 父提交 | `git rev-parse HEAD~1` | `93953bcf692d7fbcb00ed3229ca376f36e3021ed` |
| 远端 HEAD | `git fetch origin; git rev-parse origin/master` | `ccc9c9400201f31903189abc8ec0020dc3d22fc9`（无远端推进） |
| 工作区 | `git status --porcelain` | 空（clean） |
| 审计文档 | `Get-ChildItem docs\audits\PHASE_P1_10C_COMPETITORS_API_KEY_AUDIT` | 7 份 `.md` 存在 |
| 基线 CI | `gh run view 48808082494 --json headSha,status,conclusion,jobs` | completed / success；三 Job 均 success |

---

## 2. 代码证据（修改点与行号）

| 证据 | 文件:行 | 内容 |
|---|---|---|
| 统一守卫导入 | `backend/app/routers/competitors.py:11` | `from app.auth.resource_guard import assert_brand_access, require_resource_brand` |
| 列表端点守卫 | `backend/app/routers/competitors.py:32` | `assert_brand_access(ctx, brand_id, "GET /competitors")` |
| 创建端点守卫（写入前） | `backend/app/routers/competitors.py:45` | `assert_brand_access(ctx, payload.brand_id, "POST /competitors")` |
| compare 端点守卫 | `backend/app/routers/competitors.py:97` | `assert_brand_access(ctx, brand_id, "GET /competitors/compare")` |
| 本地 `_check_brand` | `backend/app/routers/competitors.py` | **已删除**（原 L22-L27） |
| 报告守卫 | `backend/app/routers/dashboard.py:67` | `assert_brand_access(ctx, brand_id, "GET /reports")` |
| 导出守卫 | `backend/app/routers/dashboard.py:81` | `assert_brand_access(ctx, brand_id, "GET /reports/export")` |
| 守卫实现 | `backend/app/auth/resource_guard.py:26-48` | `assert_brand_access`（未修改） |
| 中间件（未修改） | `backend/app/auth/middleware.py` | `BrandAccessMiddleware` |
| 资源守卫（未修改） | `backend/app/auth/resource_guard.py:51-91` | `require_resource_brand` |
| Worker 授权（未修改） | `backend/app/worker/queue.py` | `run_growth_agent` + `_verify_api_key_authorization` |
| 报告数据源（未修改） | `backend/app/dashboard/reports.py:45-46` | `report_type == "competitor"` → `compare_competitors(brand_id)` |

---

## 3. 测试证据

| 证据 | 路径 | 内容 |
|---|---|---|
| 新增测试文件 | `backend/tests/test_p1_10c_competitor_api_key_isolation.py` | 18 个测试（T-01～T-18），735 行 |
| 同组织跨品牌构造断言 | 同上 `_assert_world_shape()` | `a.org_id == a2.org_id`、`a.id != a2.id`、`b.org_id != a.org_id` |
| 副作用断言 | 同上 `_competitor_count` / `_snapshot_count` / `_competitor_row` | 越权前后计数、字段、`updated_at` 比对 |
| AUDIT 链路 spy | 同上 `AgentSpy` / `QueueSink` | `run_agent` / `call_tool` / `competitor_scan` 零调用 |
| 隔离闸门 | 同上 `_assert_isolated_test_db()` | 拒绝 production、要求回环 DB |
| 参考实现（未修改） | `backend/tests/test_p1_10f_api_key_worker_authorization.py` | `QueueSink` / `PipelineSpy` / 工厂函数范式 |
| 参考实现（未修改） | `backend/tests/test_p1_10e_api_key_brand_ownership.py` | 隔离与清理范式 |

---

## 4. 测试执行证据

| # | 命令 | 退出码 | 通过 |
|---|---|---|---|
| 1 | `python -m pytest tests/test_p1_10c_competitor_api_key_isolation.py -q` | 0 | 18 |
| 2 | `python -m pytest tests/test_competitor_compare.py tests/test_m13_growth.py tests/test_growth_priority.py tests/test_metrics.py tests/test_analyzer.py -q` | 0 | 39 |
| 3 | `python -m pytest tests/test_stage16_1_api_key_security.py -q` | 0 | 13 |
| 4 | `python -m pytest tests/test_p1_10e_api_key_brand_ownership.py -q` | 0 | 15 |
| 5 | `python -m pytest tests/test_p1_10f_api_key_worker_authorization.py -q` | 0 | 21 |
| 6 | `python -m pytest tests/test_p1_10b_agent_tool_brand_isolation.py -q` | 0 | 24 |
| 7 | `python -m pytest -q`（全量） | 0 | 479 |
| 8 | `npx tsc --noEmit` | 未执行 | 本机无 Node.js |
| 9 | `npm run build` | 未执行 | 本机无 Node.js |
| 10 | `python -m alembic heads` | 0 | `0013 (head)` 单 head |
| 11 | `python -m alembic current` | 0 | `0013 (head)` |
| 12 | `python -m alembic upgrade head`（重复） | 0 | 幂等，无报错 |

解释器：`..\.venv\Scripts\python.exe`（Python 3.12.7，pytest 8.3.3），工作目录 `backend/`。

---

## 5. CI 证据

| 项目 | 值 / 位置 |
|---|---|
| 基线 CI Run `48808082494`（变更前，success） | 本文件 §1；`01_P1_10C_R1_IMPLEMENTATION_REPORT.md` §1 |
| 代码提交 SHA | `d77043475e9445fd932bcc41731447206ba21bca` |
| 代码提交对应 CI Run | `48813594232`（completed / success） |
| Backend Tests (pytest) | success，15:26:46Z → 15:30:12Z |
| Database Migrations (Alembic + pgvector) | success，15:26:47Z → 15:27:48Z |
| Frontend Checks (tsc + Next build) | success，15:26:47Z → 15:27:43Z |
| 报告提交 SHA / 最终 HEAD | `04_P1_10C_R1_FINAL_ACCEPTANCE_REPORT.md` §2（SHA 由提交后交付回报记录） |

---

## 6. 交付文档索引

| 文件 | 作用 |
|---|---|
| `01_P1_10C_R1_IMPLEMENTATION_REPORT.md` | 基线、修改清单、逐项修改原因与前后逻辑、不实施项 |
| `02_P1_10C_R1_TEST_EXECUTION_REPORT.md` | 测试环境、执行顺序、命令与结果、失败修正记录 |
| `03_P1_10C_R1_SECURITY_REGRESSION_MATRIX.md` | 攻击矩阵映射、逐测试真实断言、防线分层与证据边界 |
| `04_P1_10C_R1_FINAL_ACCEPTANCE_REPORT.md` | 完成标准逐条核对、CI 终态、残留风险 |
| `05_P1_10C_R1_EVIDENCE_INDEX.md` | 本文件（证据定位） |
| 前置审计 7 份 | `docs/audits/PHASE_P1_10C_COMPETITORS_API_KEY_AUDIT/01…07_*.md` |
