# 05 · P1-10A 证据索引

**授权基线：** `f46d689e046c17b953b4abdc10589218c7ab52d3`
**代码提交：** `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c`
**代码提交信息：** `fix(security): close org list and brand role escalation`
**报告提交：** 本次报告提交的 SHA 与 CI 由提交后的独立记录给出（不伪造自引用 SHA）

---

## 1. 代码证据

| 文件 | 行号 | 内容 |
|---|---|---|
| `backend/app/routers/rbac.py` | L74-L88 | `_validate_non_org_role`：品牌/团队级拒绝 `org_admin` |
| `backend/app/routers/rbac.py` | L132-L144 | `list_orgs`：空组织上下文 403，非 super_admin 强制按 `org_id` 过滤 |
| `backend/app/routers/rbac.py` | L289 | `add_team_member` 使用 `_validate_non_org_role(..., "团队")` |
| `backend/app/routers/rbac.py` | L343 | `grant_brand_access` 使用 `_validate_non_org_role(..., "品牌")` |
| `backend/tests/test_p1_10a_org_list_and_role_boundary.py` | L215-L436 | T1-T15 专项测试 |

## 2. 测试证据（专项）

| 测试 | 行号 | 结果 |
|---|---|---|
| `test_t1_brand_manager_cannot_grant_org_admin` | L215 | PASS（422） |
| `test_t2_rejected_org_admin_grant_creates_no_record` | L233 | PASS（无记录） |
| `test_t3_brand_manager_can_grant_normal_brand_role` | L260 | PASS（200） |
| `test_t4_org_admin_can_manage_org_members` | L277 | PASS（200） |
| `test_t5_super_admin_can_manage_org_admin` | L299 | PASS（200） |
| `test_t6_orgless_user_cannot_list_organizations` | L325 | PASS（403） |
| `test_t7_historical_brand_org_admin_cannot_enumerate` | L338 | PASS（403，无组织字段） |
| `test_t8_org_admin_sees_only_own_organization` | L354 | PASS（`[orgA]`） |
| `test_t9_org_admin_cannot_see_other_org` | L364 | PASS（无 orgB） |
| `test_t10_super_admin_sees_all_organizations` | L374 | PASS（含 orgA/orgB） |
| `test_t11_strict_anonymous_facts_returns_401` | L390 | PASS（401） |
| `test_t12_strict_anonymous_knowledge_returns_401` | L398 | PASS（401） |
| `test_t13_strict_anonymous_growth_returns_401` | L406 | PASS（401） |
| `test_t14_strict_anonymous_content_returns_401` | L414 | PASS（401） |
| `test_t15_strict_authenticated_cross_brand_returns_403` | L422 | PASS（403） |

修复前复现：T1=200、T2=200（记录写入）、T7=200（全量组织）；T3=200、T6=403。
修复后：**15 passed**。

## 3. 执行结果汇总

| 命令 | 结果 |
|---|---|
| `pytest tests/test_p1_10a_org_list_and_role_boundary.py -q` | **15 passed** |
| P0 + P1-01~P1-09 + Stage16.1/16.1.1 + RISK-BE-1 组合回归 | **193 passed** |
| CORS / RBAC 成员管理业务回归（wave2_2 + wave2_3） | **43 passed** |
| `pytest`（全量） | **401 passed, 0 failed, 0 error, 0 skipped, 38 warnings in 130.86s** |
| `pytest --collect-only -q` | **401 tests collected in 0.87s，0 collection error** |

## 4. 历史数据盘点（只读）

| 指标 | 数值 |
|---|---|
| 品牌级 `org_admin` 授权记录 | 0 |
| 涉及用户 / 品牌 | 0 / 0 |
| 无匹配组织成员关系的用户 | 0 |
| `brands.org_id IS NULL` | 140 |
| org_admin 记录引用空组织品牌 | 0 |

## 5. 提交前检查

| 检查 | 结果 |
|---|---|
| `git diff --check` | 无空白错误 |
| `git status --short` | 仅 `rbac.py` + 新增专项测试 |
| `git diff --stat` | `rbac.py` +24/-3；新增测试 431 行 |
| 提交内容 | 2 files changed, 455 insertions(+), 3 deletions(-) |
| 临时文件 / 探针脚本 / 密钥 | 未进入提交 |

## 6. CI 证据（代码提交）

| 提交类型 | 完整 SHA | Run ID | head_sha | Backend Tests | Database Migrations | Frontend Checks |
|---|---|---|---|---|---|---|
| 代码提交 | `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c` | `47838178599` | `2cdb4deb0ffb0fa04082009593d630d3b5d6c31c` | success | success | success |

报告提交的 SHA 与 CI 由提交后的独立记录给出，不在本文件伪造自引用 SHA。

## 7. 报告交付物

| 交付物 | 路径 |
|---|---|
| 修复设计 | `docs/audits/PHASE_P1_10A_ORG_LIST_AND_ROLE_BOUNDARY/01_P1_10A_SECURITY_FIX_DESIGN.md` |
| 测试报告 | `docs/audits/PHASE_P1_10A_ORG_LIST_AND_ROLE_BOUNDARY/02_P1_10A_ATTACK_AND_REGRESSION_TEST_REPORT.md` |
| 实施审查 | `docs/audits/PHASE_P1_10A_ORG_LIST_AND_ROLE_BOUNDARY/03_P1_10A_IMPLEMENTATION_REVIEW.md` |
| 最终验收 | `docs/audits/PHASE_P1_10A_ORG_LIST_AND_ROLE_BOUNDARY/04_P1_10A_FINAL_ACCEPTANCE.md` |
| 证据索引 | `docs/audits/PHASE_P1_10A_ORG_LIST_AND_ROLE_BOUNDARY/05_P1_10A_EVIDENCE_INDEX.md` |

## 8. 边界声明

本索引只证明 U4 关闭与 U5 边界固化。U6-U11、P1-10B/C/D/E/F/G、RLS 均未在本阶段完成。
