# P1-10C-R1 测试执行报告

**任务编号：** `PHASE-P1-10C-R1-COMPETITORS-API-KEY-DEFENSE-IMPLEMENTATION-001`
**执行日期：** 2026-12-11（Asia/Shanghai）
**执行主机：** 本地开发机（Windows NT 10.0.26300.0），数据库仅本地回环

---

## 1. 测试环境信息

| 项目 | 值 |
|---|---|
| OS | Microsoft Windows NT 10.0.26300.0 |
| Python | 3.12.7（`d:\Brand AI Growth Engine\.venv`） |
| pytest | 8.3.3 |
| 应用环境 | `APP_ENV=dev`（`settings.app_env`），非 production |
| RBAC 模式 | 默认 `rbac_strict=False`；401 用例通过 `monkeypatch` 局部置为 `True` |
| 数据库 | 本地回环 PostgreSQL（测试内 `_assert_isolated_test_db()` 强制 127.0.0.1/localhost 且拒绝 production） |
| 测试数据前缀 | `p1c10`，模块结束物理清理 |
| 采集总数 | 479（全量，含本轮新增 18） |

> 说明：本机**未安装 Node.js**（`where.exe node` / `where.exe npm` 均无结果，仅存在第三方工具内置 node），
> 因此前端 `npx tsc --noEmit` 与 `npm run build` **无法在本地执行**。本轮未改动任何前端文件，
> 前端门禁由 CI `Frontend Checks (tsc + Next build)` Job 承担，报告中不将 CI 结果写成"本地结果"。

---

## 2. 执行顺序与结果

命令均在 `backend/` 目录下执行，解释器为 `..\.venv\Scripts\python.exe -m pytest`。

| # | 范围 | 命令（文件参数） | 退出码 | 通过 | 失败 | 跳过 |
|---|---|---|---|---|---|---|
| 1 | 本轮新增单文件 | `tests/test_p1_10c_competitor_api_key_isolation.py -q -p no:warnings` | 0 | 18 | 0 | 0 |
| 2 | Competitors 相关已有测试 | `tests/test_competitor_compare.py tests/test_m13_growth.py tests/test_growth_priority.py tests/test_metrics.py tests/test_analyzer.py -q` | 0 | 39 | 0 | 0 |
| 3 | API Key 生命周期安全测试 | `tests/test_stage16_1_api_key_security.py -q` | 0 | 13 | 0 | 0 |
| 4 | P1-10E API Key 品牌归属回归 | `tests/test_p1_10e_api_key_brand_ownership.py -q` | 0 | 15 | 0 | 0 |
| 5 | P1-10F Worker API Key 授权回归 | `tests/test_p1_10f_api_key_worker_authorization.py -q` | 0 | 21 | 0 | 0 |
| 6 | P1-10B Agent 工具品牌隔离回归 | `tests/test_p1_10b_agent_tool_brand_isolation.py -q` | 0 | 24 | 0 | 0 |
| 7 | 全量后端 pytest | `pytest -q -p no:warnings`（全 `tests/`） | 0 | 479 | 0 | 0 |
| 8 | 前端 TypeScript 检查 | `npx tsc --noEmit`（`frontend/`） | **无法执行** | — | — | — |
| 9 | 前端生产构建 | `npm run build`（`frontend/`） | **无法执行** | — | — | — |
| 10 | Alembic 单 head | `python -m alembic heads` | 0 | 输出 `0013 (head)`（单 head） | — | — |
| 11 | Alembic 当前版本 | `python -m alembic current` | 0 | `0013 (head)` | — | — |
| 12 | Alembic 幂等升级 | `python -m alembic upgrade head`（重复执行） | 0 | 无新迁移，无报错 | — | — |

第 2 步明细（各文件采集数，全部通过）：`test_competitor_compare.py` 2、`test_m13_growth.py` 19、
`test_growth_priority.py` 6、`test_metrics.py` 3、`test_analyzer.py` 9。

第 7 步全量：采集 479 项，进度输出 `[100%]` 且全部为通过标记，退出码 0，无失败、无错误、无跳过。

失败测试名称：**无**。

---

## 3. 本轮新增测试清单（18 项）

| 编号 | 测试函数 | 目标端点 | 期望 |
|---|---|---|---|
| T-01 | `test_t01_same_brand_list_allowed` | `GET /api/v1/competitors?brand_id=A` | 200，仅返回 Brand A 竞品 |
| T-02 | `test_t02_same_org_cross_brand_list_denied` | 同上，`brand_id=A2` | 403，无竞品数据 |
| T-03 | `test_t03_cross_org_list_denied` | 同上，`brand_id=B` | 403 |
| T-04 | `test_t04_same_brand_create_allowed_with_snapshot` | `POST /api/v1/competitors`（brand_id=A） | 201，初始快照 1 条且 brand_id 一致 |
| T-05 | `test_t05_same_org_cross_brand_create_denied_without_side_effects` | 同上，`brand_id=A2` | 403，零写入 |
| T-06 | `test_t06_cross_org_create_denied_without_side_effects` | 同上，`brand_id=B` | 403，零写入 |
| T-07 | `test_t07_same_org_cross_brand_patch_denied` | `PATCH /competitors/{CA2}` | 403，字段/更新时间/快照不变 |
| T-08 | `test_t08_same_org_cross_brand_history_denied` | `GET /competitors/{CA2}/history` | 403，无快照内容 |
| T-09 | `test_t09_same_org_cross_brand_compare_denied` | `GET /competitors/compare?brand_id=A2` | 403 |
| T-10 | `test_t10_cross_org_compare_denied` | 同上，`brand_id=B` | 403 |
| T-11 | `test_t11_view_only_key_cannot_create` | `POST /competitors`（analyst Key，仅 `competitor.view`） | 403，零写入 |
| T-12 | `test_t12_revoked_key_rejected` | `GET /competitors`（已撤销 Key，strict） | 401 |
| T-13 | `test_t13_expired_key_rejected` | `GET /competitors`（已过期 Key，strict） | 401 |
| T-14 | `test_t14_inactive_key_rejected_without_side_effects` | `POST /competitors`（inactive Key，strict） | 401，零写入 |
| T-15 | `test_t15_reports_brand_isolation` | `GET /api/v1/reports[/export]?brand_id=A2&report_type=competitor` | 403；同品牌 `brand_id=A` 仍 200 |
| T-16 | `test_t16_same_brand_operations_not_overblocked` | 同品牌 list / compare / history / PATCH | 全部正常（200），更新产生 1 条快照 |
| T-17 | `test_t17_audit_mode_revoked_key_worker_rejects` | `POST /api/v1/growth/runs`（mode=AUDIT）→ 撤销 → Worker | Worker 返回 rejected，`run_agent`/`call_tool` 零调用 |
| T-18 | `test_t18_endpoint_guard_denies_api_key_context` | `assert_brand_access` 直调（真实 API Key 解析出的 ctx） | 本品牌放行；A2/B 抛 403 |

每个测试的真实断言逐条列在 `03_P1_10C_R1_SECURITY_REGRESSION_MATRIX.md`。

---

## 4. 本轮变更对应的 CI 结果

| 项目 | 值 |
|---|---|
| 代码提交 SHA | `d77043475e9445fd932bcc41731447206ba21bca` |
| CI Run ID | `48813594232`（status=completed，conclusion=success） |
| Backend Tests (pytest) | success（2026-12-11T15:26:46Z → 15:30:12Z） |
| Database Migrations (Alembic + pgvector) | success（2026-12-11T15:26:47Z → 15:27:48Z） |
| Frontend Checks (tsc + Next build) | success（2026-12-11T15:26:47Z → 15:27:43Z） |

以上为 GitHub Actions 真实结果，不是本地结果；本地前端检查因缺少 Node.js 未执行（见 §1）。

**变更前**基线 CI（仅作基线证据，不代表本轮修改后的结果）：

| Run ID | headSha | 结论 | Job 结果 |
|---|---|---|---|
| `48808082494` | `ccc9c9400201f31903189abc8ec0020dc3d22fc9` | success | Frontend success / Backend success / Database success |

---

## 5. 首次执行中的失败与修正记录（如实登记）

首次运行新增测试文件时 1 项失败：

- 失败测试：`test_t02_same_org_cross_brand_list_denied`
- 失败原因：测试自身断言过强 —— 额外要求 403 响应体不包含被攻击品牌 `brand_id` 字符串。
  而拒绝语义 `无权限访问品牌 {brand_id}` 会回显**攻击者自己传入的** brand_id，这不构成信息泄露。
- 修正方式：删除该条断言（保留"响应体不得包含目标竞品 id"的断言），未降低对授权行为的断言强度。
- 修正后结果：18/18 通过。

---

## 6. 结论

- 第 1～7、10～12 项全部通过，退出码均为 0；
- 第 8～9 项因本机缺少 Node.js 未执行，属于**环境限制**，不是测试失败，且本轮无前端改动；
- 未发现无法解释的测试冲突，未出现 P1-10B / U6 回归。
