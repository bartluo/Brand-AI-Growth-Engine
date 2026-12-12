# PHASE P1-10E-R1-H3 Worker Claim Provenance 与 Fencing Token 可信签发修复报告

## 0. 结论摘要

| 项目 | 状态 |
| --- | --- |
| 源码已修复 | 是。`context_for_worker()` 不再接受裸字符串；Worker 上下文必须由真实领取后签发的 Worker Claim Provenance 创建。 |
| 测试已验证 | 是。专项文件 76 项通过，其中新增 H3 专项 24 项；历史安全回归 242 项通过；本地全量后端 568 项通过。 |
| CI 已通过 | 是。代码提交 `6e780ce3158615aa303b6c959f5561c895e421cc` 对应 GitHub Actions Run `48986453594`，Backend Tests / Frontend Checks / Database Migrations 三个 Job 均 success。 |
| 架构风险仍存在 | 是。Python 同进程任意代码执行无法被本模块完全隔离；授权检查释放行锁后至 IMPL 调用前存在理论抢占窗口；详见第 15 节。 |

本报告不宣布 H2、H1 或 P1-10E-R1 整体关闭，不启动 P1-10E-R2。

---

## 1. 授权基线

- 项目负责人授权基线：`84d62bf5db4bf896a1eb0b44bff6b39b760cb09c`
- 本轮代码提交：`6e780ce3158615aa303b6c959f5561c895e421cc`
- 远程仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 本轮范围：P1-10E-R1-H2 后续修复；未扩大到无关业务模块。

---

## 2. H2 报告中的矛盾及源码证据

### 2.1 矛盾

H2 报告描述了真实 Worker 领取后的 fencing token 轮换流程，但基线源码中的 `context_for_worker()` 仍允许普通调用方传入：

```python
def context_for_worker(auth_type: str, principal_id: uuid.UUID | str, *,
                       originating_run_id: uuid.UUID | str | None = None,
                       fencing_token: str | None = None,
                       job_id: str | None = None) -> ToolExecutionContext:
    ...
    return _build_context(
        ...,
        originating_run_id=originating_run_id,
        fencing_token=fencing_token,
        job_id=job_id,
    )
```

`_build_context()` 会写入生产信任标记 `_PRODUCTION_TRUST` 和签发令牌 `_ISSUER_TOKEN`。因此任何能调用该工厂的应用层代码都可以用任意 `fencing_token` 字符串制造生产 Worker 上下文。

### 2.2 错误合法路径证据

基线测试 `test_h2_07_worker_factory_still_binds_fencing_token` 直接调用：

```python
ctx = context_for_worker(
    "jwt", owner["user_id"],
    originating_run_id=run_id, fencing_token=job_id, job_id=job_id,
)
```

并断言 `call_tool()` 成功、`ctx.fencing_token == job_id`。这把“原始排队 job_id 直接作为领取后 token”的伪造路径测试成了合法路径，与 H2 报告中的真实领取流程矛盾。

### 2.3 修复方向

本轮不再让调用方传 token 字符串，而是把“任务确实被领取”这一事实编码为可独立验证的 Worker Claim Provenance；上下文工厂和统一授权服务都只采信该证明及重新查库得到的状态。

---

## 3. 原始 job_id 与 claim_token 的区别

| 项目 | 原始 `job_id` | 领取后 `claim_token` |
| --- | --- | --- |
| 生成时机 | `_build_job_params()` / `_sign_job_params()` 入队时生成 | Worker 通过签名、TTL、实体与授权校验后，在 `SELECT ... FOR UPDATE` 行锁内生成 |
| 形态 | `uuid4()` 字符串 | `f"{job_id}:{uuid4()}"` |
| 存储位置 | 任务签名参数；排队时写入 `AgentRun.results["fencing_token"]` | 覆盖写入 `AgentRun.results["fencing_token"]` |
| 含义 | 排队期望 token，只说明“该任务被签名并排队” | 真实领取结果，说明“某个 Worker 已原子消费该任务” |
| 是否可直接授权 | 否 | 仅在证明有效、DB 当前状态一致、未过期未撤销时可授权 |
| 重放行为 | 第二次领取时因 DB 中已不是 job_id 而拒绝 | 每次领取生成新 UUID；旧 token 立即失效 |

本轮明确禁止把 `job_id` 直接当作 `claim_token`。`worker_claim.is_rotated_claim_token()` 强制要求 `claim_token != job_id` 且以 `f"{job_id}:"` 开头。

---

## 4. Worker Claim Provenance 设计

### 4.1 证明字段

`WorkerClaimProof` 是 frozen dataclass，绑定：

- `run_id`：AgentRun ID。
- `job_id`：原始排队任务 ID。
- `claim_token`：领取后轮换 token。
- `subject_type`：`jwt` 或 `api_key`。
- `subject_id`：用户 ID 或 API Key ID。
- `source`：`user` 或 `api_key`，表示任务来源。
- `claimed_at`：领取时间。
- `expires_at`：有效期，当前为领取后 1800 秒。
- `signature`：专用 HMAC-SHA256 签名。
- `_sealed`：模块私有签发标记，未签发实例一律拒绝。

### 4.2 最小签发设计

新增 `backend/app/auth/worker_claim.py`：

1. `WorkerClaimReceipt` 是领取回执，不是用户可构造的 DTO。
2. `new_worker_claim_receipt()` 要求模块私有对象 `_ISSUER_TOKEN`；普通业务调用方仅凭 run_id / job_id / claim_token 字符串无法构造。
3. `seal_worker_claim()` 只接受合法回执，并在签发前重新查库确认 AgentRun 当前 `fencing_token`、`claimed_job_id`、`claim_issued_at`、`claimed_subject` 与回执一致。
4. 签名密钥从 `settings.queue_job_signing_secret` 派生，派生域为 `worker-claim-provenance-v1`，与原队列签名做用途分离。
5. `validate_worker_claim()` 是统一验证入口；授权服务不信任对象字段本身。

### 4.3 无需数据库迁移

本轮没有新增表或列。领取元数据写在既有 `AgentRun.results` JSONB 中：

- `fencing_token`
- `claimed_job_id`
- `claim_issued_at`
- `claimed_subject.auth_type`
- `claimed_subject.subject_id`
- `claimed_subject.source`

当前数据模型足以安全实现该机制，因此未扩大迁移范围；Alembic 仍为单一 head `0013`。

---

## 5. 证明签发与验证流程

### 5.1 真实签发链

1. `_build_job_params()` 生成 `job_id`、`expires_at`，并由 `_sign_job_params()` 对 `entity_id / brand_id / source / user_id / api_key_id / job_id / originating_run_id / expires_at` 等字段计算 HMAC。
2. AgentRun 排队阶段把原始 `job_id` 写入 `results["fencing_token"]`，表示排队期望 token。
3. Worker 执行 `run_growth_agent()` 时先调用 `_verify_job_signature()`，校验签名和 TTL。
4. `_verify_entity_and_authorize()` 重新查库校验实体归属与主体状态。
5. `_claim_agent_run_fencing_token()` 使用 `SELECT ... FOR UPDATE` 锁定 AgentRun；仅当 `results["fencing_token"] == job_id` 时，轮换为 `f"{job_id}:{uuid4()}"`，并持久化 `claimed_job_id`、`claim_issued_at`、`claimed_subject`。
6. 领取路径用私有 `_ISSUER_TOKEN` 构造 `WorkerClaimReceipt`。
7. `seal_worker_claim()` 重新查库确认领取状态后，计算 HMAC 并签发 `WorkerClaimProof`。
8. `context_for_worker(claim)` 独立验证证明，重新查库确认 claim 有效，再从数据库重建用户或 API Key 主体；上下文中的 run_id / job_id / fencing_token 全部来自证明。
9. orchestrator / executor 通过 `bind_execution_source()` 仅切换白名单执行来源，不修改 claim 字段。
10. 每次 `call_tool()` 进入 `authorize_tool()`，由 `_check_run_binding()` 再次验证证明签名、有效期、数据库当前 claim、主体、品牌、run 状态、claimed_job_id 和 claimed_subject。

### 5.2 独立验证入口

`validate_worker_claim(proof, db=None)`：

- `None` 时打开独立 Session，供上下文工厂使用。
- 传入 `db` 时复用授权服务当前 Session，并用 `SELECT ... FOR UPDATE` 锁定 AgentRun 行，保证同一次授权检查内读取的是当前 claim。

验证失败一律抛 `PermissionError`，由 `authorize_tool()` 的 fail-closed 分支转换为拒绝结果，IMPL 不会执行。

---

## 6. 签名、过期、撤销和重放保护

| 风险 | 保护机制 |
| --- | --- |
| 伪造证明 | HMAC-SHA256 覆盖所有绑定字段；`_sealed` 私有标记；签名失败拒绝。 |
| 篡改 run_id/job_id/主体/token | 字段进入 HMAC canonical payload；篡改后签名不匹配。 |
| 原始 job_id 冒充 claim_token | `is_rotated_claim_token()` 强制 token 为领取后轮换值。 |
| 未领取任务签发证明 | `seal_worker_claim()` 重新查库要求当前 DB 已完成同一次领取。 |
| 重复领取 / 重复投递 | 行锁内比较 `fencing_token == job_id`，领取后 token 变化，第二次必然失败。 |
| 过期证明 | `expires_at` 进入签名；验证时再次检查当前时间。 |
| token 轮换 / 撤销 | DB 当前 `fencing_token` 必须等于证明和上下文 token；旧 token 立即失效。 |
| 证明重放 | 同一证明只能在同一 claim 仍有效时通过；token 轮换、run 结束、主体失效、API Key 撤销都会拒绝。 |
| HTTP 上下文携带证明 | `_check_run_binding()` 显式拒绝 `execution_source == "http"` 携带 Worker Claim。 |
| 测试信任升级 | `trusted == "test"` 与生产来源不兼容；测试上下文不能获得 Worker 授权。 |

密钥生命周期：当前复用 `queue_job_signing_secret` 根密钥并做 HMAC 派生。密钥必须由部署环境配置，缺失时签发和验证均 fail-closed。该密钥轮换会使既有排队任务和未完成证明失效，需要与队列任务一起规划，不在本轮代码内自动轮换。

---

## 7. `context_for_worker()` API 变化

### 修复前

```python
context_for_worker(auth_type, principal_id, *,
                   originating_run_id=None,
                   fencing_token=None,
                   job_id=None)
```

普通调用方可传任意 `fencing_token` 字符串。

### 修复后

```python
context_for_worker(claim: WorkerClaimProof) -> ToolExecutionContext
```

变化：

- 删除 `auth_type`、`principal_id`、`originating_run_id`、`fencing_token`、`job_id` 字符串入口。
- 只接受已签发 `WorkerClaimProof`。
- 工厂先独立验证证明，再重新查询主体。
- run_id / job_id / claim_token / 主体 / 来源全部来自证明，不采信调用方附加字段。
- 上下文中新增 `worker_claim` 字段，供授权服务每次调用复核。
- `derive_context()` allowlist 未加入 `worker_claim`，普通派生不能创建或修改证明。
- `with_run_binding()` 仍保持删除状态，未恢复。

---

## 8. 统一授权服务变化

`backend/app/auth/tool_authorization.py` 的 `_check_run_binding()` 现在对生产 Worker 执行强制检查：

1. 有 fencing token 但没有 run 绑定：拒绝。
2. 有 fencing token 但没有 Worker Claim Provenance：拒绝。
3. 委托执行没有证明：拒绝。
4. HTTP 上下文携带证明：拒绝。
5. 证明签名、有效期、私有签发标记无效：拒绝。
6. 证明 run_id / job_id / claim_token / 主体与上下文不一致：拒绝。
7. 数据库当前 claim_token 与上下文、证明不一致：拒绝。
8. `claimed_job_id` 与当前 job 不一致：拒绝。
9. `claimed_subject` 与上下文主体不一致：拒绝。
10. AgentRun 状态不是 `queued` 或 `running`：拒绝。
11. AgentRun 品牌与目标资源品牌不一致：拒绝。
12. API Key 撤销、过期、权限下降仍由 `_revalidate()` 在执行期拒绝。

`_UNTRUSTED_PAYLOAD_KEYS` 增加 `worker_claim` 和 `_issuer`，避免 payload 注入上下文字段。

---

## 9. Worker 生命周期与并发分析

### 9.1 已覆盖行为

- 两个 Worker 同时领取同一任务：`SELECT ... FOR UPDATE` 保证只有一个领取成功，另一个因 `fencing_token` 已轮换而拒绝。
- 任务重复投递：首次领取后，第二次投递被拒绝，不进入 orchestrator。
- 旧 Worker 在新 Worker 领取后继续执行：旧证明与 DB 当前 token 不一致，`call_tool()` 在 IMPL 前拒绝。
- token 轮换：旧证明立即失效。
- claim 元数据失效：`claimed_job_id` 或 `claimed_subject` 被改写后授权拒绝。
- run 结束：状态非 `queued` / `running` 时拒绝。
- Worker 重试：重试必须重新经过签名、TTL、job_id 与 DB fencing 比对；旧 token 不可复用。
- Worker 超时：队列层 TTL 校验保留；证明 TTL 为 1800 秒，过期证明拒绝。
- 执行中权限撤销：API Key 权限下降或撤销后，`_revalidate()` 拒绝。
- claim 失效：统一授权入口拒绝，IMPL 未调用，无业务 DB 写入、外部 HTTP、LLM/Embedding 或队列副作用。

### 9.2 事务一致性

领取使用数据库行锁和单一事务写入 claim_token 与元数据；授权验证在传入的 Session 中使用 `SELECT ... FOR UPDATE` 读取当前 claim。这样同一工具授权检查内不会读到并发半更新状态。

### 9.3 未完全消除的并发窗口

`authorize_tool()` 返回后到 IMPL 实际执行之间存在短暂窗口：授权 Session 关闭、行锁释放后，另一个进程理论上可以完成新领取。当前设计会在下一次 `call_tool()` 入口重新验证并拒绝旧 worker，但不能把锁持续持有到 IMPL 内部所有副作用完成。

该风险已在第 15 节保留，未通过 mock 掩盖。

---

## 10. 新增测试名称及结果

### 10.1 错误合法路径重写

- `test_h2_07_worker_factory_still_binds_fencing_token`
  - 现在验证旧字符串工厂接口已不存在。
  - 验证把原始 job_id 塞入生产 HTTP 上下文不能授权。
  - 验证合法领取后 token 为轮换值且能正常执行。

### 10.2 H3 专项 24 项

1. `test_h3_01_raw_job_id_cannot_create_worker_authorization`
2. `test_h3_02_arbitrary_fencing_string_cannot_authorize`
3. `test_h3_03_unclaimed_run_cannot_issue_proof`
4. `test_h3_04_no_provenance_cannot_create_or_authorize`
5. `test_h3_05_forged_proof_rejected`
6. `test_h3_06_tampered_run_id_rejected`
7. `test_h3_07_tampered_job_id_rejected`
8. `test_h3_08_tampered_subject_id_rejected`
9. `test_h3_09_tampered_claim_token_rejected`
10. `test_h3_10_expired_proof_rejected`
11. `test_h3_11_rotated_claim_old_proof_rejected`
12. `test_h3_12_finished_agent_run_rejected`
13. `test_h3_13_replaying_same_job_cannot_claim_twice`
14. `test_h3_14_http_context_cannot_obtain_worker_claim`
15. `test_h3_15_test_context_cannot_upgrade_to_worker`
16. `test_h3_16_legal_claim_signs_proof_and_executes`
17. `test_h3_17_revoked_api_key_worker_execution_rejected`
18. `test_h3_18_claim_metadata_invalidation_prevents_impl`
19. `test_h3_19_concurrent_claims_only_one_wins`
20. `test_h3_20_duplicate_delivery_rejected_after_first_claim`
21. `test_h3_21_old_worker_denied_after_new_claim`
22. `test_h3_22_authorization_revoked_during_worker_execution`
23. `test_h3_23_api_key_revoked_during_worker_execution`
24. `test_h3_24_expired_queued_job_does_not_issue_claim`

所有拒绝场景均通过真实 `call_tool()` 与 `authorize_tool()`，并断言：

- IMPL 未调用。
- 无业务数据库写入。
- 无外部 HTTP 请求。
- 无 LLM / Embedding 请求。
- 无新增队列任务。

本地结果：

```text
tests/test_p1_10e_r1_tool_execution_context.py: 76 passed
```

---

## 11. 历史安全回归测试结果

执行文件：

- `tests/test_p1_10b_agent_tool_brand_isolation.py`
- `tests/test_p1_10c_competitor_api_key_isolation.py`
- `tests/test_p1_10d_content_generate_brand_isolation.py`
- `tests/test_p1_10e_r1_tool_execution_context.py`
- `tests/test_p1_10f_api_key_worker_authorization.py`
- `tests/test_p1_08_growth_approval_tenant_isolation.py`
- `tests/security_audit/test_p1_05_attack_surface.py`
- `tests/test_p0_security_closure.py`
- `tests/test_stage16_1_*.py`

结果：

```text
242 passed in 63.36s
```

未删除历史测试，未弱化现有断言，未修改历史测试预期来掩盖问题；仅因 API 契约变化把旧的字符串工厂调用改为真实领取后证明路径，并加强了 token 断言。

---

## 12. 全量后端测试结果

本地执行：

```text
python -m pytest -q --maxfail=5
568 passed in 154.47s
```

CI 执行：

```text
568 passed, 60 warnings in 147.55s (0:02:27)
```

静态检查：

```text
python -m compileall -q app tests
python -m pytest --collect-only -q tests/test_p1_10e_r1_tool_execution_context.py
tests/test_p1_10e_r1_tool_execution_context.py: 76
```

Alembic：

```text
0013 (head)
```

前端工具链本地不可用（`node` / `npm` 未安装），由 GitHub Actions 的 Frontend Checks Job 完成验证并通过。

---

## 13. CI Run ID、head_sha 和 Job 结果

本报告中的 CI 证据对应代码提交 `6e780ce3158615aa303b6c959f5561c895e421cc`。

- CI Run ID：`48986453594`
- Run URL：`https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/48986453594`
- head_sha：`6e780ce3158615aa303b6c959f5561c895e421cc`
- 结论：`success`

| Job | Job ID | 结论 |
| --- | --- | --- |
| Frontend Checks (tsc + Next build) | `150670941297` | `success` |
| Database Migrations (Alembic + pgvector) | `150670941459` | `success` |
| Backend Tests (pytest) | `150670941486` | `success` |

Backend Tests 关键日志：

```text
568 passed, 60 warnings in 147.55s (0:02:27)
```

报告提交后的最终 CI 将在交付说明中单独列出；报告本身无法自引用其提交后生成的 run ID。

---

## 14. Python 同进程安全边界

本轮机制不声称能防御同进程任意恶意代码执行：

- Python 进程内代码可以读取 `settings.queue_job_signing_secret`。
- Python 进程内代码可以 import 模块私有对象 `_ISSUER_TOKEN`、`_SEALED`、`_sign()`。
- `dataclasses.replace()` 可以复制不可变对象；HMAC 会检测绑定字段篡改，但不能阻止持有密钥的代码重新签发。
- 因此安全边界是“普通应用层调用方 / HTTP 请求 / 队列参数 / payload 不能伪造证明”，不是“同进程恶意代码完全隔离”。

若未来需要更强的进程隔离，应把签发密钥放入独立服务或 KMS/HSM，并让 Worker 执行路径通过受控 RPC 获取短期证明。

---

## 15. 尚未解决的风险

1. **授权到 IMPL 的并发窗口**：授权验证使用行锁，但 Session 在 `authorize_tool()` 返回后关闭；另一个 Worker 在该窗口内完成新领取时，当前 IMPL 调用可能仍会启动。下一次工具调用会拒绝旧 worker，但单次调用内没有把锁持续到 IMPL 结束。
2. **同进程任意代码执行**：见第 14 节，不由本轮关闭。
3. **证明复制与短期重放**：在证明有效期内，若同进程代码窃取完整 proof 对象并构造一致上下文，可通过当前验证；需要独立签发服务或更细粒度执行绑定才能进一步收紧。
4. **密钥轮换协调**：`queue_job_signing_secret` 轮换会同时影响排队任务与未完成证明，部署流程需协调，不属于本轮代码范围。
5. **ARQ 原生 retry/timeout 的真实 Broker 行为**：本轮通过 duplicate delivery、expired queue params、claim rotation 和旧 worker 拒绝测试覆盖安全语义；未在本轮引入真实 Redis ARQ 集成故障注入。
6. **多租户隔离**：本轮只封闭 Worker Claim / fencing token 伪造路径，不宣称系统整体多租户隔离已完成。

---

## 16. 修改文件清单

代码提交 `6e780ce3158615aa303b6c959f5561c895e421cc` 包含：

1. `backend/app/auth/worker_claim.py`（新增）
2. `backend/app/auth/tool_context.py`
3. `backend/app/auth/tool_authorization.py`
4. `backend/app/worker/queue.py`
5. `backend/tests/test_p1_10e_r1_tool_execution_context.py`

报告文件：

- `docs/audits/PHASE_P1_10E_R1_TOOL_EXECUTION_CONTEXT/09_P1_10E_R1_H3_WORKER_CLAIM_PROVENANCE_FIX_REPORT.md`

无数据库迁移文件修改，无无关业务模块修改。
