# P1 证据索引

**任务编号：** PHASE-P1-TENANT-ISOLATION-001
**仓库：** `https://github.com/bartluo/Brand-AI-Growth-Engine.git`
**基线 HEAD：** `8ffaad33dda9198c2670df7db79aba38a7d02b22`
**P1 代码+测试提交：** `9233f6bc1d0422e765c62e6baa50988ccafea4e5`
**CI 运行：** `47760636279`（head `9233f6b`，workflow `CI`）→ success
**报告提交：** 本文件所在提交（可用 `git log -1 -- docs/audits/PHASE_P1_TENANT_ISOLATION/` 复核）

本文件所有路径均为仓库相对路径。

---

## 1. 代码修改证据

| 编号 | 文件 | 关键位置 | 内容 |
|---|---|---|---|
| P1-01 | `backend/app/routers/content_strategy.py` | L314–L323 | `get_optimizations` 先 `assert_brand_access`，再判品牌存在性，最后调用 `generate_optimizations` |
| P1-01/02 | `backend/app/auth/resource_guard.py` | L26–L48 | 新增 `assert_brand_access(ctx, brand_id, label)` 统一品牌授权 |
| P1-02 | `backend/app/routers/growth_m13.py` | L120–L133 | `api_create_retest` 读取 `GrowthTask.brand_id`，授权通过后才调用服务 |
| P1-03 | `backend/app/routers/api_keys.py` | L86–L147 | `_org_admin_membership` / `_accessible_brands_in_org` / `_authorize_key_creation` |
| P1-03 | `backend/app/routers/api_keys.py` | L150–L158 | `create_key` 在创建前调用请求者授权校验 |
| 测试 | `backend/tests/test_p1_tenant_isolation.py` | L1–L519 | 22 项 P1 攻击/回归测试 |

### 测试用例位置

| 用例 | 行号 |
|---|---|
| `test_p1_01_same_brand_ok` | L252 |
| `test_p1_01_cross_brand_denied_both_directions` | L261 |
| `test_p1_01_api_key_scope_ok_and_cross_denied` | L274 |
| `test_p1_01_super_admin_cross_brand_ok` | L289 |
| `test_p1_01_anonymous_strict_401` | L299 |
| `test_p1_01_missing_brand_semantics` | L307 |
| `test_p1_02_same_brand_create_ok` | L323 |
| `test_p1_02_cross_brand_denied_without_side_effects` | L336 |
| `test_p1_02_api_key_scope_ok_and_cross_denied` | L352 |
| `test_p1_02_super_admin_cross_brand_ok` | L371 |
| `test_p1_02_missing_task_404` | L383 |
| `test_p1_03_org_admin_own_org_restricted_ok` | L393 |
| `test_p1_03_org_admin_other_org_403` | L401 |
| `test_p1_03_super_admin_other_org_restricted_ok` | L409 |
| `test_p1_03_brand_manager_authorized_brand_ok_unauthorized_brand_403` | L419 |
| `test_p1_03_brand_manager_unauthorized_org_403` | L432 |
| `test_p1_03_forged_org_id_403` | L442 |
| `test_p1_03_mixed_org_brand_403` | L451 |
| `test_p1_03_organization_all_boundaries` | L461 |
| `test_p1_03_restricted_empty_scope_denies_all` | L492 |
| `test_p1_03_api_key_cannot_be_super_admin` | L502 |
| `test_p1_03_create_use_revoke_no_regression` | L509 |

---

## 2. 既有架构引用

| 内容 | 位置 |
|---|---|
| 统一认证上下文 / 品牌判定 | `backend/app/auth/context.py:18-55` |
| 角色解析（org/team/brand 三路径） | `backend/app/auth/resolver.py:64-195` |
| 鉴权依赖（认证/权限/角色） | `backend/app/auth/dependencies.py:22-149` |
| 资源归属守卫 | `backend/app/auth/resource_guard.py:51-133` |
| 全局认证与品牌中间件 | `backend/app/auth/middleware.py:96-252` |
| API Key 创建/上下文/认证/撤销 | `backend/app/auth/api_key_service.py:47-201` |
| API Key 端点 | `backend/app/routers/api_keys.py:150-200` |
| 复测业务逻辑 | `backend/app/growth/retest.py:45-91` |
| 复测后台调用 | `backend/app/growth/executor.py:71-79` |
| API Key 权限种子 | `backend/alembic/versions/0012_api_key_scoping_audit_context.py:39-67` |
| 生产启动校验 | `backend/app/core/config.py:102-136` |

---

## 3. 测试命令与结果

执行目录：`backend/`

### 3.1 修复前攻击复现（仅新增测试，未改业务代码）

```
python -m pytest tests/test_p1_tenant_isolation.py -q
```

结果：**12 failed, 10 passed**。失败详情见 `02_P1_ATTACK_AND_REGRESSION_TEST_REPORT.md` 第 1 节。

### 3.2 修复后 P1 专项

```
python -m pytest tests/test_p1_tenant_isolation.py -q
```

结果：**22 passed**。

### 3.3 针对性既有回归

```
python -m pytest tests/test_p0_security_closure.py tests/test_stage16_1_api_key_security.py \
  tests/test_stage16_1_1_bidirectional_auth.py tests/test_stage16_1_endpoint_permissions.py \
  tests/test_m13_growth.py tests/test_risk_be1_primary_role_fix.py \
  tests/test_risk_be1_role_demotion.py -q
```

结果：**90 passed, 0 failed**。

### 3.4 全量后端测试

```
python -m pytest -q
```

| 时点 | 收集数 | 结果 |
|---|---|---|
| 修复前 | 265 | 全部通过（基线） |
| 修复后 | 287 | 全部通过，退出码 0 |

### 3.5 pytest 收集检查

```
python -m pytest --collect-only -q
```

结果：287 项，无 collection error。

---

## 4. CI 运行记录

| 项目 | 值 |
|---|---|
| Workflow | `CI`（`.github/workflows/ci.yml`） |
| Run ID | `47760636279` |
| Head SHA | `9233f6bc1d0422e765c62e6baa50988ccafea4e5` |
| 结论 | **success** |
| Backend Tests (pytest) | success |
| Database Migrations (Alembic + pgvector) | success |
| Frontend Checks (tsc + Next build) | success |

查询命令：

```
gh run view 47760636279 --json status,conclusion,jobs
```

---

## 5. 提交记录

| 用途 | SHA |
|---|---|
| 基线（P0 最终报告） | `8ffaad33dda9198c2670df7db79aba38a7d02b22` |
| P1 代码 + 测试 | `9233f6bc1d0422e765c62e6baa50988ccafea4e5` |
| P1 五份报告 | 本文件所在提交 |

提交消息：

```
fix(security): close P1 multi-tenant isolation gaps
```

---

## 6. 未修复项（需单独授权）

| 项目 | 位置 | 说明 |
|---|---|---|
| `POST /api/v1/content/m12/adapt` 缺少资源级品牌授权 | `backend/app/routers/content_strategy.py:210-252` | body `asset_id` 可指向其他租户内容资产并写入派生记录；本阶段未修改 |
| 复测反向关联恒为 `None`（非安全） | `backend/app/growth/retest.py:81` | `retest.id` 在 flush 前为 `None`；与授权无关，未修改 |
| 多组织用户 Key 列表/撤销使用单一 `org_id` | `backend/app/routers/api_keys.py:75-83, 196-217` | fail-closed，无越权放行；建议后续统一 |
