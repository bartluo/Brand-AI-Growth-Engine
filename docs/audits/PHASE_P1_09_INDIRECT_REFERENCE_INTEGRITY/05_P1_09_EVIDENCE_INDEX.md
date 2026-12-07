# 05 · P1-09 证据索引

**授权基线：** `abd6fdf287a0fba0b0cb77a9327e87a8278f6927`
**代码提交：** `1064766c868cbaa6de392891ea02a26aab67acc8`
**代码提交信息：** `fix(security): enforce tenant integrity for indirect references`
**报告提交：** 本次报告提交的 SHA 与 CI 由提交后的独立记录给出（不伪造自引用 SHA）

---

## 1. 代码证据

| 文件 | 行号 | 内容 |
|---|---|---|
| `backend/app/routers/facts.py` | L48-L54 | `create_fact` 读取 Product、保留 404、验证 `Product.brand_id == payload.brand_id` |
| `backend/app/routers/knowledge.py` | L17 | 引入 `Product` |
| `backend/app/routers/knowledge.py` | L59-L66 | `upload_document` 产品归属校验（位于全部副作用之前） |
| `backend/app/routers/growth_m13.py` | L13 | 引入 `ValidationError` |
| `backend/app/routers/growth_m13.py` | L75-L84 | `api_generate_strategies` 真实读取诊断并校验品牌，先于诊断/策略生成 |
| `backend/tests/test_p1_09_indirect_reference_integrity.py` | L343-L793 | T1-T23 专项测试 |

## 2. 测试证据（专项）

| 测试 | 行号 | 结果 |
|---|---|---|
| `test_t1_same_brand_product_fact_created` | L343 | PASS（201） |
| `test_t2_cross_brand_product_fact_rejected` | L366 | PASS（422，无写入） |
| `test_t3_missing_product_fact_returns_404` | L390 | PASS（404） |
| `test_t4_fact_without_product_created` | L407 | PASS（201） |
| `test_t5_cross_brand_rejection_creates_no_fact` | L423 | PASS（422，无记录） |
| `test_t6_verified_source_url_rule_preserved` | L447 | PASS（规则保持） |
| `test_t7_same_brand_product_upload_succeeds` | L493 | PASS（202，入队 1） |
| `test_t8_cross_brand_product_upload_rejected` | L510 | PASS（422，无副作用） |
| `test_t9_missing_product_upload_returns_404` | L526 | PASS（404） |
| `test_t10_upload_without_product_succeeds` | L540 | PASS（202） |
| `test_t11_cross_brand_rejection_creates_no_document` | L554 | PASS（422，无文档） |
| `test_t12_cross_brand_rejection_does_not_archive_legacy_document` | L570 | PASS（旧文档 ready 不变） |
| `test_t13_cross_brand_rejection_writes_no_file` | L588 | PASS（无目录/文件） |
| `test_t14_cross_brand_rejection_does_not_enqueue` | L604 | PASS（入队 0） |
| `test_t15_legal_upload_still_enqueues` | L617 | PASS（入队 1） |
| `test_t16_same_brand_diagnosis_generate_succeeds` | L636 | PASS（200，策略落库） |
| `test_t17_cross_brand_diagnosis_rejected` | L658 | PASS（422，快照不变） |
| `test_t18_missing_diagnosis_returns_404` | L678 | PASS（404） |
| `test_t19_no_diagnosis_auto_generate_still_works` | L696 | PASS（200） |
| `test_t20_cross_brand_rejection_does_not_call_run_diagnosis` | L717 | PASS（调用 0） |
| `test_t21_cross_brand_rejection_does_not_call_generate_strategies` | L734 | PASS（调用 0） |
| `test_t22_cross_brand_rejection_keeps_existing_strategies` | L753 | PASS（既有策略不变） |
| `test_t23_same_brand_strategy_links_requested_diagnosis` | L775 | PASS（diagnosis_id 一致） |

修复前基线复现：**9 passed, 14 failed**（T2=201、T8=202、T17=200；T9 触发外键 IntegrityError）。
修复后：**23 passed**。

## 3. 执行结果汇总

| 命令 | 结果 |
|---|---|
| `pytest tests/test_p1_09_indirect_reference_integrity.py -q` | **23 passed** |
| P0/P1/P1-04/P1-05/P1-06/P1-07/P1-08/API Key/Stage16.1.1 组合回归 | **150 passed** |
| `pytest tests/test_growth_priority.py tests/test_growth_orchestrator.py tests/test_m13_growth.py tests/test_fact_api.py tests/test_chunker.py tests/test_embedding.py tests/test_m12_fact_granular.py -q` | **42 passed** |
| `pytest`（全量） | **386 passed, 0 failed, 0 error, 0 skipped, 32 warnings in 146.08s** |
| `pytest --collect-only -q` | **386 tests collected in 0.91s，0 collection error** |
| JUnit 复核 | `tests=386, failures=0, errors=0, skipped=0` |

## 4. 提交前审查

| 检查 | 结果 |
|---|---|
| `git diff --check` | 无空白错误 |
| `git status --short` | 仅 3 个授权路由修改 + 新增测试文件 |
| `git diff --stat` | facts +9/-2；growth_m13 +13/-2；knowledge +10/-1 |
| 提交体积 | 4 files changed, 821 insertions(+), 5 deletions(-) |
| 临时文件 / 上传文件 / 密钥 | 未进入提交 |

## 5. CI 证据（代码提交）

| 提交类型 | 完整 SHA | Run ID | head_sha | Backend Tests | Database Migrations | Frontend Checks |
|---|---|---|---|---|---|---|
| 代码提交 | `1064766c868cbaa6de392891ea02a26aab67acc8` | `47826721582` | `1064766c868cbaa6de392891ea02a26aab67acc8` | success | success | success |

代码提交 `head_sha` 与提交 SHA 完全一致，三 Job 全部 success。
报告提交的 SHA 与 CI 结果由提交后的独立记录给出，不在本文件伪造自引用 SHA。

## 6. 报告交付物

| 交付物 | 路径 |
|---|---|
| 修复设计 | `docs/audits/PHASE_P1_09_INDIRECT_REFERENCE_INTEGRITY/01_P1_09_SECURITY_FIX_DESIGN.md` |
| 测试报告 | `docs/audits/PHASE_P1_09_INDIRECT_REFERENCE_INTEGRITY/02_P1_09_ATTACK_AND_REGRESSION_TEST_REPORT.md` |
| 实施审查 | `docs/audits/PHASE_P1_09_INDIRECT_REFERENCE_INTEGRITY/03_P1_09_IMPLEMENTATION_REVIEW.md` |
| 最终验收 | `docs/audits/PHASE_P1_09_INDIRECT_REFERENCE_INTEGRITY/04_P1_09_FINAL_ACCEPTANCE.md` |
| 证据索引 | `docs/audits/PHASE_P1_09_INDIRECT_REFERENCE_INTEGRITY/05_P1_09_EVIDENCE_INDEX.md` |

## 7. 边界声明

本索引只证明 P1-05-U1 / U2 / U3 已关闭；U4-U11、P1-10、RLS 与全系统租户隔离均未在本阶段完成。
