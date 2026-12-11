# P1-10F 证据索引

## 1. 版本与流水线证据

| 证据 | 值 |
|---|---|
| 授权基线 SHA | `8642081684b483fded70d5b6df62977e64290578` |
| 代码提交 SHA | `2b00a53cef70d6276d6d452aa468139d3bde1939` |
| 代码提交信息 | `fix(security): support trusted api key worker authorization` |
| 代码提交 CI Run ID | `48734317135` |
| 代码提交 CI head_sha | `2b00a53cef70d6276d6d452aa468139d3bde1939`（与提交一致） |
| 代码提交 CI 结论 | Backend Tests / Database Migrations / Frontend Checks 三个 Job 全部 `success` |
| 报告提交信息 | `docs(security): record P1-10F worker identity closure` |
| 报告提交 SHA / Run ID | 自引用限制，由最终执行报告与 GitHub Actions 记录提供 |

## 2. 代码与测试证据

| 证据 | 位置 |
|---|---|
| 入队 source 推导 | [queue.py](../../../backend/app/worker/queue.py) `_resolve_source()` |
| 入队参数构建 | 同上 `_build_job_params()` |
| Worker 参数解析 | 同上 `_validate_job_params()` |
| API Key 执行期复核 | 同上 `_verify_api_key_authorization()` |
| 实体归属 + 主体授权 | 同上 `_verify_entity_and_authorize()` |
| 五类 Worker 入口 | 同上 `process_document` / `run_website_audit` / `run_ai_test_task` / `generate_content_asset` / `run_growth_agent` |
| 专项测试 | [test_p1_10f_api_key_worker_authorization.py](../../../backend/tests/test_p1_10f_api_key_worker_authorization.py) |

## 3. 需求 → 用例映射

| 需求 | 用例 |
|---|---|
| 新增 `source="api_key"` | T7、T10、T11、T22-T26 |
| `api_key_id` 只来自 `ctx.api_key_id` | T7（与数据库记录一致）、T8（正常路径只能得到 api_key） |
| 队列不含明文/Hash/Secret | T7、T22-T26（`json.dumps(params)` 断言） |
| API Key 不得伪装 system | T8 |
| 未知 source 拒绝 | T9、T21 |
| JWT 不得伪造 api_key | 代码 `_resolve_source()` 显式拒绝；T6 反向确认 |
| Worker 从数据库重新加载 Key | T10（合法）、T12（撤销）、T13（过期）、T18（不存在）、T19（未知 scope） |
| 撤销/过期即时生效 | T12、T13、T22-T26 |
| 组织边界 | T15 |
| 品牌作用域 | T14 |
| 实体 brand 一致性 | T16、T21 |
| 缺少 api_key_id 不降级 | T17 |
| JWT 权限撤销回归 | T20 |
| system 回归 | T21 |
| 五类任务端到端 | T22（Knowledge）、T23（Audit）、T24（AI Test）、T25（Content）、T26（Agent） |

## 4. 命令与实测输出

```text
# 基线核验
$ git rev-parse HEAD                → 8642081684b483fded70d5b6df62977e64290578
$ git rev-parse origin/master       → 8642081684b483fded70d5b6df62977e64290578
$ git status --short                → （空）

# 修复前复现
$ python -m pytest tests/test_p1_10f_api_key_worker_authorization.py -o addopts="" -q
11 failed, 10 passed, 19 warnings in 16.00s

# 修复后专项
$ python -m pytest tests/test_p1_10f_api_key_worker_authorization.py -o addopts="" -q
21 passed, 41 warnings in 9.16s

# 既有 API Key / P1 安全回归
$ python -m pytest tests/test_stage16_1_api_key_security.py \
                   tests/test_stage16_1_1_bidirectional_auth.py \
                   tests/test_p1_06_content_generate_isolation.py \
                   tests/test_p1_09_indirect_reference_integrity.py \
                   tests/test_p1_10e_api_key_brand_ownership.py \
                   tests/test_p1_10a_org_list_and_role_boundary.py -o addopts="" -q
89 passed, 18 warnings in 48.11s

# collection
$ python -m pytest --collect-only -q -o addopts=""
437 tests collected in 0.93s

# 全量
$ python -m pytest -o addopts="" -q
437 passed, 79 warnings in 159.02s (0:02:39)

# 静态检查
$ git diff --check    → 无输出
$ git status --short  → M backend/app/worker/queue.py
                        ?? backend/tests/test_p1_10f_api_key_worker_authorization.py
```

## 5. 清理证据

```text
organizations 0
brands 0
users 0
api_keys 0
ai_platforms 0
knowledge_documents 0
content_topics 0
content_assets 0
agent_runs 0
website_audits 0
leftover_total 0
```

## 6. 文档索引

| 文档 | 内容 |
|---|---|
| [01_P1_10F_SECURITY_FIX_DESIGN.md](01_P1_10F_SECURITY_FIX_DESIGN.md) | 问题定义、三种 source 模型、入队/Worker 设计、兼容性分析 |
| [02_P1_10F_ATTACK_AND_REGRESSION_TEST_REPORT.md](02_P1_10F_ATTACK_AND_REGRESSION_TEST_REPORT.md) | 修复前复现、T6-T26 用例清单、回归与全量数字、清理证据 |
| [03_P1_10F_IMPLEMENTATION_REVIEW.md](03_P1_10F_IMPLEMENTATION_REVIEW.md) | 代码走查矩阵、关键片段、行为兼容性、残余风险 |
| [04_P1_10F_FINAL_ACCEPTANCE.md](04_P1_10F_FINAL_ACCEPTANCE.md) | 20 项验收门槛结论、五类任务明细、CI 证据 |
| [05_P1_10F_EVIDENCE_INDEX.md](05_P1_10F_EVIDENCE_INDEX.md) | 本文件：版本、命令、输出与需求映射 |

## 7. 关联前置文档

- `docs/audits/PHASE_P1_10_PRE_AUDIT/03_P1_10_AGENT_AND_WORKER_TRUST_BOUNDARY.md`（U11 定义）
- `docs/audits/PHASE_P1_10_PRE_AUDIT/05_P1_10_REMEDIATION_PHASE_PLAN.md`（阶段划分）
- `docs/audits/PHASE_P1_10E_API_KEY_BRAND_OWNERSHIP/04_P1_10E_FINAL_ACCEPTANCE.md`（前置验收）
