# P1-10F 攻击与回归测试报告

- 测试文件：`backend/tests/test_p1_10f_api_key_worker_authorization.py`（新增）
- 运行环境：Windows / Python 3.12 / 本地回环 PostgreSQL `127.0.0.1:5434`
- 隔离闸门：`settings.app_env != "production"`、`settings.is_production is False`、数据库主机必须为回环地址
- 测试数据前缀：`p1f10`
- Redis：`app.worker.queue.create_pool` 用 spy 替换（不连接任何真实/生产队列）
- 业务 pipeline：`app.knowledge.pipeline.process_document`、`app.audits.pipeline.run_audit`、
  `app.ai_visibility.pipeline.run_ai_test`、`app.content_factory.pipeline.generate_asset_for_topic`、
  `app.growth.orchestrator.run_agent` 全部 spy，拒绝路径断言计数不变

## 1. 修复前基线复现（未修改代码）

命令：`python -m pytest tests/test_p1_10f_api_key_worker_authorization.py -o addopts="" -q`

```text
FAILED test_t7_api_key_enqueue_carries_db_key_id      AssertionError: T7 入队 source 错误: user
FAILED test_t8_api_key_cannot_enqueue_system_source   Failed: DID NOT RAISE PermissionError
FAILED test_t9_unknown_source_rejected                Failed: DID NOT RAISE PermissionError
FAILED test_t10_restricted_key_worker_authorized      T10 合法 restricted Key 被拒:
                                                      {'status':'rejected',
                                                       'reason':'[generate_content_asset] 用户触发任务缺少 user_id'}
FAILED test_t11_organization_all_key_worker_authorized 同上（organization_all 路径同样被拒）
FAILED test_t20_jwt_revoked_brand_access_rejected     KeyError: 'org_id'（测试基座缺陷，修复后通过）
FAILED test_t22_knowledge_document_api_key_end_to_end assert 'user' == 'api_key'
FAILED test_t23_website_audit_api_key_end_to_end      422 域名无法解析（测试用 URL 依赖 DNS，改为字面量公网 IP）
FAILED test_t24_ai_visibility_test_api_key_end_to_end assert 'user' == 'api_key'
FAILED test_t25_content_generation_api_key_end_to_end assert 'user' == 'api_key'
FAILED test_t26_growth_agent_api_key_end_to_end       assert 'user' == 'api_key'
11 failed, 10 passed, 19 warnings in 16.00s
```

其中 T20/T23 的失败是测试基座自身问题（缺少 `org_id` 键、测试域名的 DNS 解析），
已在测试中修正（改用独立组织 + 公网 IP 字面量），不涉及产品代码。

**U11 的直接证据**：`test_t10` / `test_t11` 在修复前返回
`{"status":"rejected","reason":"[generate_content_asset] 用户触发任务缺少 user_id"}`，
即合法 API Key 的异步任务在 Worker 阶段被 `user_id=None` 错误拒绝。

## 2. 修复后专项测试结果

命令：`python -m pytest tests/test_p1_10f_api_key_worker_authorization.py -o addopts="" -q`

```text
.....................                                                    [100%]
21 passed, 41 warnings in 9.16s
```

### 2.1 用例清单与断言

| 编号 | 用例 | 关键断言 |
|---|---|---|
| T6 | `test_t6_jwt_enqueue_keeps_user_identity` | 真实上传路由 + JWT → `source=user`、`user_id` 正确、无 `api_key_id` |
| T7 | `test_t7_api_key_enqueue_carries_db_key_id` | 真实路由 + API Key → `source=api_key`、`api_key_id==DB.id`、参数不含明文/Hash/secret/password |
| T8 | `test_t8_api_key_cannot_enqueue_system_source` | API Key ctx + `source="system"` → `PermissionError` 且无入队；同 Key 正常路径只能得到 `api_key` |
| T9 | `test_t9_unknown_source_rejected` | 入队 `source="batch"` → `PermissionError`；Worker 收到未知 source → `rejected` |
| T10 | `test_t10_restricted_key_worker_authorized` | restricted Key 命中作用域 → Worker `ok`，pipeline 被调用一次 |
| T11 | `test_t11_organization_all_key_worker_authorized` | organization_all Key + 同组织 Brand → Worker `ok` |
| T12 | `test_t12_revoked_after_enqueue_rejected` | 先入队 → 撤销 → Worker `rejected`，pipeline 未被调用 |
| T13 | `test_t13_expired_after_enqueue_rejected` | 先入队 → 过期 → Worker `rejected`，pipeline 未被调用 |
| T14 | `test_t14_brand_out_of_scope_rejected` | 同组织非授权品牌 → `rejected` |
| T15 | `test_t15_org_mismatch_rejected` | organization_all Key 跨组织 Brand → `rejected` |
| T16 | `test_t16_entity_brand_mismatch_rejected` | 实体属 Brand B、参数 declaim Brand A → `rejected` |
| T17 | `test_t17_missing_api_key_id_rejected` | `source=api_key` 无 `api_key_id` → `rejected`（不降级 user/system） |
| T18 | `test_t18_nonexistent_api_key_id_rejected` | 不存在 UUID → `rejected` |
| T19 | `test_t19_unknown_scope_mode_rejected` | `brand_scope_mode="legacy_all"` → `rejected` |
| T20 | `test_t20_jwt_revoked_brand_access_rejected` | JWT 先可执行 → 删除品牌权限 → `rejected`（user 路径未被 api_key 分支绕过） |
| T21 | `test_t21_system_path_regression` | `ctx=None + system` 仍可入队并执行；实体 brand 不一致 → `rejected`；`source="cron"` → `rejected` |
| T22 | `test_t22_knowledge_document_api_key_end_to_end` | 知识文档处理：合法链路 + 撤销/过期/作用域外/实体不一致/缺 `api_key_id` 矩阵 |
| T23 | `test_t23_website_audit_api_key_end_to_end` | 官网审计：同上矩阵 |
| T24 | `test_t24_ai_visibility_test_api_key_end_to_end` | AI 可见性测试：同上矩阵 |
| T25 | `test_t25_content_generation_api_key_end_to_end` | 内容生成：同上矩阵 |
| T26 | `test_t26_growth_agent_api_key_end_to_end` | 增长 Agent 运行：同上矩阵 |

### 2.2 T1-T5 五类任务矩阵的落点

任务书第六节以 T1-T5 描述五类异步任务（Knowledge / Audit / AI Test / Content / Agent），
第七节 C 以 T22-T26 描述同五类任务的端到端验证。两者编号重叠，本实现按如下方式落实：

| 任务 | 矩阵编号 | 端到端编号 | 完整矩阵断言 |
|---|---|---|---|
| Knowledge Document Processing | T1 | T22 | 合法 / 撤销 / 过期 / 作用域外 / 实体不一致 / 缺 `api_key_id` |
| Website Audit | T2 | T23 | 同上 |
| AI Visibility Test | T3 | T24 | 同上 |
| Content Generation | T4 | T25 | 同上 |
| Growth Agent Run | T5 | T26 | 同上 |

即 T1-T5 的六项验证全部由 T22-T26 的共享执行路径 `_api_key_task_e2e()` 覆盖，
且每类任务都走「真实 API 路由 + 真实 API Key 认证 + 真实 `_build_job_params` + 真实 Worker 授权」。

### 2.3 端到端用例的实际断言（以 T25 为例）

```python
entity_id = _enqueue_via_route("content", plaintext, env, brand)   # 真实路由 → 202
job_name, params = queue_sink.jobs[0]
assert params["source"] == "api_key"
assert params["api_key_id"] == str(key_id)
assert plaintext not in json.dumps(params)

result = _run_worker("content", params)                            # 真实 Worker 入口
assert result["status"] == "ok"
assert pipeline_spy.calls == [("content", entity_id)]              # pipeline 真被调用

_revoke(key_id)
_assert_rejected(...)          # 撤销后 rejected 且 pipeline 计数不变
_expire(key2); _assert_rejected(...)   # 过期后 rejected
_assert_rejected(作用域外品牌) / (实体 brand 不一致) / (缺 api_key_id)
```

## 3. 回归测试

### 3.1 API Key 与 P1 安全回归

命令：

```text
python -m pytest tests/test_stage16_1_api_key_security.py \
                 tests/test_stage16_1_1_bidirectional_auth.py \
                 tests/test_p1_06_content_generate_isolation.py \
                 tests/test_p1_09_indirect_reference_integrity.py \
                 tests/test_p1_10e_api_key_brand_ownership.py \
                 tests/test_p1_10a_org_list_and_role_boundary.py \
                 -o addopts="" -q
```

结果：`89 passed, 18 warnings in 48.11s`

### 3.2 全量后端测试

```text
python -m pytest --collect-only -q -o addopts=""
437 tests collected in 0.93s

python -m pytest -o addopts="" -q
437 passed, 79 warnings in 159.02s (0:02:39)
```

无 failed / error / skipped / xfail；未删除或弱化任何既有断言。

### 3.3 静态检查

```text
git diff --check        → 无输出（通过）
git status --short      → 仅 M backend/app/worker/queue.py
                                 ?? backend/tests/test_p1_10f_api_key_worker_authorization.py
```

## 4. 无副作用与清理验证

所有拒绝路径均断言：

- 业务 pipeline spy 调用计数不变（未进入 pipeline）；
- 拒绝返回结构化 `{"status": "rejected"}`，未吞异常继续执行；
- 未产生跨品牌写入（拒绝用例不创建/不修改业务实体）。

测试结束后按前缀 `p1f10` 复查全部相关表：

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

未清理任何既有真实业务数据（清理严格限定在本阶段登记的 id / `p1f10` 前缀）。
