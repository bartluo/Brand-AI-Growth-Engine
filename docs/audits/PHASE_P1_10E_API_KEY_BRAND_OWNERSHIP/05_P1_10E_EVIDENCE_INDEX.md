# P1-10E 证据索引

## 1. 提交与基线

| 证据 | 值 |
| --- | --- |
| 授权基线 | `dad1c8bbc4099c6c663b911e304309f6137bc2b1` |
| 基线校验 | `git rev-parse HEAD` 与 `git rev-parse origin/master` 均为 `dad1c8bb...`，`git status --short` 为空 |
| 代码提交 | `6e2faeff3099fee0795255fbea17b08c68ac2056` |
| 代码提交信息 | `fix(security): enforce api key brand ownership and delegation limits` |
| 代码提交 CI Run ID | `48569262816` |
| 代码提交 CI head_sha | `6e2faeff3099fee0795255fbea17b08c68ac2056` |
| 报告提交 | 自引用限制：SHA 由最终执行报告与 GitHub Actions 记录提供，不写入自身内容 |
| 报告提交信息 | `docs(security): record P1-10E brand ownership closure` |
| 报告提交 CI Run ID | 报告推送后生成，由最终执行报告与 GitHub Actions 记录核实 |

## 2. 源码证据位置

### 2.1 brands.py

| 内容 | 位置 |
| --- | --- |
| 唯一组织归属判定 `_resolve_creator_org_id` | `backend/app/routers/brands.py` L44-L79 |
| 创建品牌入口（先授权判定后写库） | `backend/app/routers/brands.py` L81-L103 |
| 非 JWT 拒绝 | L56-L61 |
| 0 条组织成员拒绝 | L71-L72 |
| 多组织拒绝（移除 `next(iter(...))`） | L73-L77 |
| 唯一组织返回 | L78 |

### 2.2 api_keys.py

| 内容 | 位置 |
| --- | --- |
| JWT 目标范围角色上限 `_jwt_delegation_ceiling` | `backend/app/routers/api_keys.py` L109-L145 |
| 委派上限断言 `_assert_delegation_role_allowed` | L147-L163 |
| API Key 路径调用 | L186 |
| JWT organization_all 路径调用 | L201 |
| JWT restricted 路径调用 | L206 |

### 2.3 测试

| 内容 | 位置 |
| --- | --- |
| 专项测试文件 | `backend/tests/test_p1_10e_api_key_brand_ownership.py` |
| T1 API Key 建品牌拒绝 | 同文件 L252 |
| T6 brand_manager 铸造 org_admin 拒绝 | 同文件 L366 |
| T10 API Key 扩大品牌范围拒绝 | 同文件 L448 |
| T11 API Key 创建 organization_all 拒绝 | 同文件 L473 |
| T12 无关品牌高权限不可提权 | 同文件 L497 |
| T13 拒绝无副作用 | 同文件 L533 |
| T14 既有生命周期回归 | 同文件 L573 |
| T15 历史孤儿品牌只读盘点 | 同文件 L618 |
| 必要性测试适配 | `backend/tests/test_fact_api.py` L13 |

## 3. 修复前攻击复现证据

命令：

```text
python -m pytest tests/test_p1_10e_api_key_brand_ownership.py -o addopts="" -q
```

结果：**7 failed, 8 passed**。

| 用例 | 观测结果 |
| --- | --- |
| T1 | API Key（`role_code=org_admin`）`POST /api/v1/brands` → 201，`org_id=null` |
| T3 | 无 `UserOrgMember` 的 JWT（历史品牌级 org_admin）→ 201，`org_id=null` |
| T4 | 双组织 JWT → 201/409/409，首次按 `next(iter(...))` 任意落组织 |
| T6 | brand_manager JWT → `role_code=org_admin` Key 创建成功（201） |
| T9 | brand_manager API Key → org_admin Key 创建成功（201） |
| T12 | 品牌 A viewer / 品牌 B brand_manager → 为 A 委派 brand_manager 成功（201） |
| T13 | 上述拒绝场景产生新 Key，断言失败 |

## 4. 修复后专项证据

命令：

```text
python -m pytest tests/test_p1_10e_api_key_brand_ownership.py -o addopts="" -q
```

结果：**15 passed**（T1-T15）。

## 5. 回归证据

| 命令 | 结果 |
| --- | --- |
| `pytest tests/test_stage16_1_api_key_security.py tests/test_stage16_1_1_bidirectional_auth.py tests/test_stage16_1_startup_policy.py tests/test_p1_tenant_isolation.py tests/test_p1_10a_org_list_and_role_boundary.py -o addopts="" -q` | 71 passed |
| `pytest tests/test_p0_security_closure.py tests/test_p1_04_... tests/test_p1_06_... tests/test_p1_07_... tests/test_p1_08_... tests/test_p1_09_... tests/test_risk_be1_*.py tests/test_stage16_1_auth_unification.py tests/test_stage16_1_audit_identity.py tests/test_stage16_1_brandout_scope.py tests/test_stage16_1_endpoint_permissions.py -o addopts="" -q` | 145 passed |
| `pytest -o addopts="" -q` | 416 passed, 38 warnings, 170.09s |
| `pytest --collect-only -q -o addopts=""` | 416 collected, 0 errors |

## 6. 历史孤儿品牌盘点证据

命令：T15（只读）

```text
python -m pytest tests/test_p1_10e_api_key_brand_ownership.py -o addopts="" -q -s -k t15
```

输出：

```json
{
  "orphan_total": 142,
  "by_team_and_status": [
    {"team_id": null, "status": "active", "count": 142}
  ],
  "team_linked": 0,
  "team_resolvable_org": 0
}
```

盘点点前后 `Brand.org_id IS NULL` 数量一致，未写入、未回填、未删除。

## 7. 测试数据清理证据

```text
p1e10 brands / users / orgs / keys → 0 / 0 / 0 / 0
brands.org_id IS NULL 总数 → 142（历史数据未被触碰）
```

`test_fact_api.py` 适配产生的 `factapi_` 临时用户/组织/品牌已物理清理。

## 8. CI 证据

### 8.1 代码提交

Run ID：`48569262816`

| Job | 结论 |
| --- | --- |
| Backend Tests (pytest) | success |
| Database Migrations (Alembic + pgvector) | success |
| Frontend Checks (tsc + Next build) | success |

`head_sha` = `6e2faeff3099fee0795255fbea17b08c68ac2056`，与代码提交 SHA 一致。

### 8.2 报告提交

报告提交推送后生成独立 Run；其 Run ID、`head_sha` 与三个 Job 状态由 GitHub Actions 运行记录及最终执行报告提供。受自引用限制，不在报告内容中伪造报告提交自身的 SHA。

## 9. 差异与合规证据

```text
git status --short   → 仅业务修复 2 文件 + 测试 2 文件（报告提交前）
git diff --check     → 通过
```

- 未修改禁止模块；
- 未新增/修改迁移；
- 未修改模型；
- 未放宽 RBAC strict；
- 未关闭 API Key 认证；
- 未修改 Worker；
- 未启动 RLS 或后续阶段。

## 10. 结论

U10 与直接关联的角色委派越权已关闭，证据链包含修复前复现、修复后拒绝、合法路径兼容、全量回归与两次 CI（代码提交已核实，报告提交待推送后核实）。
