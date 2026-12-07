# 05 · P1-07 证据索引

**授权基线：** `da71b767b4f823a181e34a2c760d3dc7a37445e4`
**代码提交：** `df4cda82f4afff2eecc1684056a6499e32299e3d`
**提交信息：** `fix(security): enforce brand-level authorization for membership management`

---

## 1. 代码证据

| 文件 | 行号 | 内容 |
|---|---|---|
| `backend/app/routers/rbac.py` | L24 | `from app.auth.resource_guard import assert_brand_access` |
| `backend/app/routers/rbac.py` | L311-313 | 读取 Brand → 404 → `_assert_org_access` |
| `backend/app/routers/rbac.py` | L315-316 | body/path brand_id 不一致 → 422 |
| `backend/app/routers/rbac.py` | **L318** | grant 的 `assert_brand_access(ctx, brand_id, ...)` |
| `backend/app/routers/rbac.py` | L319-338 | 用户查询、角色校验、ACL 写入、commit（均在授权之后） |
| `backend/app/routers/rbac.py` | L350-353 | revoke：读取 Brand → 404 → `_assert_org_access` |
| `backend/app/routers/rbac.py` | **L355** | revoke 的 `assert_brand_access(ctx, brand_id, ...)` |
| `backend/app/routers/rbac.py` | L356-363 | ACL 查询/删除/commit（均在授权之后） |

## 2. 测试证据

| 文件 | 测试 | 结果 |
|---|---|---|
| `backend/tests/test_p1_07_rbac_brand_membership_isolation.py` | `test_t1_body_path_mismatch_rejected` | PASS（422 + 无授权） |
| 同上 | `test_t2_cross_brand_grant_denied` | PASS（403 + 无授权） |
| 同上 | `test_t3_same_brand_grant_succeeds` | PASS（200） |
| 同上 | `test_t4_cross_brand_revoke_denied` | PASS（403 + 记录保留） |
| 同上 | `test_t5_same_brand_revoke_succeeds` | PASS（200 + 精确删除） |
| 同上 | `test_t6_org_admin_manages_own_brand` | PASS（200/200） |
| 同上 | `test_t7_api_key_scope_enforced` | PASS（200/403/403/200） |
| 同上 | `test_t8_strict_anonymous_denied` | PASS（401/401） |
| 同上 | `test_t9_real_super_admin_cross_brand_allowed` | PASS（200） |
| 同上 | `test_t10_not_found_semantics` | PASS（404/404/404） |
| `backend/tests/security_audit/test_p1_05_attack_surface.py` | R2 回归（L312-339） | PASS（422 + 无副作用） |
| 同上 | R3 回归（L360-383） | PASS（403 + 权限保留） |

## 3. 执行结果

| 命令 | 结果 |
|---|---|
| `pytest tests/test_p1_07_rbac_brand_membership_isolation.py` | **10 passed** |
| `pytest tests/test_p1_07_... tests/security_audit/test_p1_05_attack_surface.py tests/test_p1_06_... tests/test_stage16_1_1_bidirectional_auth.py tests/test_stage16_1_api_key_security.py tests/test_p0_security_closure.py tests/test_p1_tenant_isolation.py tests/test_p1_04_...` | **138 passed** |
| `pytest`（全量） | **351 passed, 33 warnings in 127.74s** |
| `pytest --collect-only` | **351 tests collected in 0.71s** |

## 4. CI 证据（代码提交）

| 项 | 值 |
|---|---|
| Workflow | `master CI` |
| Run ID | **`47795365766`** |
| `head_sha` | `df4cda82f4afff2eecc1684056a6499e32299e3d`（与代码提交一致） |
| 总体 | **success** |
| Backend Tests (pytest) | **success** |
| Database Migrations (Alembic + pgvector) | **success** |
| Frontend Checks (tsc + Next build) | **success** |

## 5. 报告与提交

| 交付物 | 路径 |
|---|---|
| 修复设计 | `docs/audits/PHASE_P1_07_RBAC_BRAND_MEMBERSHIP_ISOLATION/01_P1_07_SECURITY_FIX_DESIGN.md` |
| 测试报告 | `docs/audits/PHASE_P1_07_RBAC_BRAND_MEMBERSHIP_ISOLATION/02_P1_07_ATTACK_AND_REGRESSION_TEST_REPORT.md` |
| 实施审查 | `docs/audits/PHASE_P1_07_RBAC_BRAND_MEMBERSHIP_ISOLATION/03_P1_07_IMPLEMENTATION_REVIEW.md` |
| 最终验收 | `docs/audits/PHASE_P1_07_RBAC_BRAND_MEMBERSHIP_ISOLATION/04_P1_07_FINAL_ACCEPTANCE.md` |
| 证据索引 | `docs/audits/PHASE_P1_07_RBAC_BRAND_MEMBERSHIP_ISOLATION/05_P1_07_EVIDENCE_INDEX.md` |

**报告提交：** `docs(security): record P1-07 RBAC membership isolation closure`（本目录所在提交，
推送后为远程 master 最新 HEAD；纯文档提交，CI 结果在交付说明中核对）。
