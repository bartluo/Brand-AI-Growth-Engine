# 05 · P1-06 证据索引

**授权基线：** `58f8ff12f43f6c7daf8dd77704a2ef0789764569`
**代码提交：** `2d584363d8fcc306230d3245cfae333cd4e4b9e7`
**提交信息：** `fix(security): close content generation cross-brand write`

---

## 1. 代码证据

| 文件 | 行号 | 内容 |
|---|---|---|
| `backend/app/routers/content.py` | L11 | `from app.auth.resource_guard import assert_brand_access, require_resource_brand` |
| `backend/app/routers/content.py` | L88-90 | 读取 `ContentTopic`；不存在 → 404 |
| `backend/app/routers/content.py` | **L93** | `assert_brand_access(ctx, topic.brand_id, "POST /content/assets/generate")` |
| `backend/app/routers/content.py` | L94-98 | 未完成资产冲突检查（只读） |
| `backend/app/routers/content.py` | L103-117 | 创建 `ContentAsset` 并提交 |
| `backend/app/routers/content.py` | L119-121 | 选题状态更新、提交、入队 |

## 2. 测试证据

| 测试文件 | 行号 | 测试名称 | 结果 |
|---|---|---|---|
| `backend/tests/test_p1_06_content_generate_isolation.py` | L53 | `_assert_isolated_test_db`（生产/非回环拒绝） | 生效 |
| 同上 | L213 | `test_t1_jwt_cross_brand_topic_denied_without_side_effects` | PASS |
| 同上 | L237 | `test_t2_api_key_cross_brand_topic_denied_without_side_effects` | PASS |
| 同上 | L259 | `test_t3_jwt_same_brand_generate_succeeds` | PASS |
| 同上 | L282 | `test_t3b_api_key_same_brand_generate_succeeds` | PASS |
| 同上 | L300 | `test_t4_super_admin_cross_brand_generate_allowed` | PASS |
| 同上 | L317 | `test_t4b_role_code_spoof_without_flag_denied` | PASS |
| 同上 | L346 | `test_t5_missing_topic_returns_404_without_side_effects` | PASS |
| 同上 | L364 | `test_t6_existing_asset_conflict_without_side_effects` | PASS |
| `backend/tests/security_audit/test_p1_05_attack_surface.py` | L257 | R1 JWT 回归（403 + 无副作用） | PASS |
| 同上 | L284 | R1 API Key 回归（403 + 无副作用） | PASS |

## 3. 执行结果证据

| 命令 | 结果 |
|---|---|
| `python -m pytest tests/test_p1_06_content_generate_isolation.py -q` | 8 passed |
| `python -m pytest tests/test_p1_06_content_generate_isolation.py tests/security_audit/test_p1_05_attack_surface.py tests/test_p0_security_closure.py tests/test_p1_tenant_isolation.py tests/test_p1_04_content_strategy_isolation.py tests/test_stage16_1_api_key_security.py -q` | 退出码 0 |
| `python -m pytest` | **341 passed, 28 warnings in 112.88s** |
| `python -m pytest --collect-only` | **341 tests collected in 0.69s** |

## 4. CI 证据（代码提交）

| 项 | 值 |
|---|---|
| Workflow | `master CI` |
| Run ID | **`47791025785`** |
| `head_sha` | `2d584363d8fcc306230d3245cfae333cd4e4b9e7`（与代码提交完全一致） |
| 总体 | **success** |
| Backend Tests (pytest) | **success** |
| Database Migrations (Alembic + pgvector) | **success** |
| Frontend Checks (tsc + Next build) | **success** |

## 5. 报告与提交

| 交付物 | 路径 |
|---|---|
| 修复设计 | `docs/audits/PHASE_P1_06_CONTENT_GENERATE_ISOLATION/01_P1_06_SECURITY_FIX_DESIGN.md` |
| 测试报告 | `docs/audits/PHASE_P1_06_CONTENT_GENERATE_ISOLATION/02_P1_06_ATTACK_AND_REGRESSION_TEST_REPORT.md` |
| 实施审查 | `docs/audits/PHASE_P1_06_CONTENT_GENERATE_ISOLATION/03_P1_06_IMPLEMENTATION_REVIEW.md` |
| 最终验收 | `docs/audits/PHASE_P1_06_CONTENT_GENERATE_ISOLATION/04_P1_06_FINAL_ACCEPTANCE.md` |
| 证据索引 | `docs/audits/PHASE_P1_06_CONTENT_GENERATE_ISOLATION/05_P1_06_EVIDENCE_INDEX.md` |

**报告提交：** `docs(security): record P1-06 content generation isolation closure`（本目录所在提交，
推送后为远程 master 最新 HEAD；纯文档提交，不改变测试与业务代码，其 CI 结果在交付说明中核对）。
