# P1-10E-R1 FINAL — Trusted Tool Execution Context 集成安全审计

- 审计类型：只读安全审计（read-only）
- 审计范围：P1-10E-R1（H1–H6 全链路重新验证，不拼接历史结论）
- 审计执行日期：2026-12-13
- 结论：**PASS WITH FOLLOW-UP**

---

## 1. 授权基线与审计 HEAD

| 项目 | 值 |
|---|---|
| 授权基线 SHA | `8df9e953a3932e557d8456638bf2ec5475c482cd` |
| 远端 `origin/master`（`git fetch --prune` 后） | `8df9e953a3932e557d8456638bf2ec5475c482cd` |
| 本地 `HEAD` | `8df9e953a3932e557d8456638bf2ec5475c482cd` |
| 实际审计 HEAD（固定） | `8df9e953a3932e557d8456638bf2ec5475c482cd` |
| 工作区状态 | clean（无未提交改动） |
| 基线后新增提交 | 无（远端 HEAD 未变化） |
| 未授权修改 | 无 |

结论：远端 HEAD 与授权基线一致，本轮审计对象即授权基线本身，不存在"用过期本地工作区代替远端源码"的问题。

审计方法：直接读取仓库工作树源码（与远端同一 SHA）+ 全仓库 grep + 真实 PostgreSQL 测试执行 + GitHub Actions 证据核对。

---

## 2. H1–H6 阶段证据索引（复核用，非结论来源）

| 阶段 | 实现提交 | 报告 | 专项测试文件 | 本机复核结果 |
|---|---|---|---|---|
| H1 信任边界 | `e49b70a` | `07_P1_10E_R1_H1_TRUST_BOUNDARY_FIX_REPORT.md` | `test_p1_10e_r1_tool_execution_context.py::test_h1_*`（16 项） | 通过（含于 125 项） |
| H2 派生与 fencing 绑定 | `3790b98` | `08_..._H2_FENCING_BINDING_FIX_REPORT.md` | `test_h2_*`（12 项） | 通过 |
| H3 Worker Claim Provenance | `6e780ce` | `09_..._H3_WORKER_CLAIM_PROVENANCE_FIX_REPORT.md` | `test_h3_*`（24 项） | 通过 |
| H4 授权→执行原子性 / Invocation Lease | `01f35a2` | `10_..._H4_AUTHORIZATION_EXECUTION_ATOMICITY_REPORT.md` | `test_h4_*`（14 项） | 通过 |
| H5 提交 fencing 原子性 | `5bb9036` | `11_..._H5_INVOCATION_COMMIT_FENCING_REPORT.md` | `test_h5_*`（15 项） | 通过 |
| H6 Worker Run 生命周期 | `5316bfd` | `12_..._H6_WORKER_RUN_LIFECYCLE_FENCING_REPORT.md` | `test_p1_10e_r1_h6_worker_run_lifecycle.py`（20 项） | 通过 |

R1 前置基线（P1-10E 主体）：`03bfbc9`、`d6088bb`、`f9d22b0`、`84912ce`，对应 `01`–`06` 号报告与 `test_00`–`test_23`（24 项）。

本机独立复核（本轮重新执行，非引用历史结论）：

```
pytest tests/test_p1_10e_r1_tool_execution_context.py tests/test_p1_10e_r1_h6_worker_run_lifecycle.py
→ 125 passed, 0 failed, 0 error, 0 skipped
```

---

## 3. 信任根审计（A）

### 3.1 信任标记与签发令牌

`backend/app/auth/tool_context.py`

| 符号 | 行 | 作用 |
|---|---|---|
| `_PRODUCTION_TRUST` | 22 | 生产信任标记（模块私有哨兵对象） |
| `_ISSUER_TOKEN` | 23 | 生产签发令牌（模块私有哨兵对象） |
| `_UNTRUSTED_TRUST` | 25 | 默认信任值：任何未经工厂创建的上下文取此值 |
| `TEST_TRUST` | 27 | 测试信任标记（仅测试工厂使用） |
| `trust_level()` | 88 | 唯一信任判据，见下 |

`trust_level()` 判定：

- `production`：必须同时满足 `_trust is _PRODUCTION_TRUST` **且** `_issuer is _ISSUER_TOKEN`。两者均为模块级 `object()` 哨兵，外部无法"猜"出同一对象身份；伪造标记（例如复制 `ToolExecutionContext` 再赋 `_trust=_PRODUCTION_TRUST`）在跨模块边界不可行，因为哨兵不可导出为同身份对象（`_PRODUCTION_TRUST` 未出现在任何公开签名中）。
- `test`：仅 `TEST_TRUST`。
- 其他：`None`（一律拒绝）。

### 3.2 生产签发工厂（唯一三条）

| 工厂 | 行 | 身份来源 | 说明 |
|---|---|---|---|
| `context_for_http(auth_context)` | 222 | 仅采信已认证主体 ID（`user_id` / `api_key_id`），其余字段**重新查库** | 静态环境 Key（`is_static_env_key`）显式拒绝；anonymous 拒绝 |
| `context_for_worker(claim)` | 248 | 只接受 `WorkerClaimProof` 实例；先 `validate_worker_claim(claim)` 独立验证，再从 DB 重建主体 | 不接收裸 `job_id` / `fencing_token` 字符串；主体与 DB 当前主体不一致即拒绝 |
| `context_for_system()` | 280 | 无主体、无品牌、无权限码，`execution_source="worker_system"` | 当前**全仓库无调用点**（死代码）；且 `worker_system` 不在 `_PRODUCTION_SOURCES`，`authorize_tool` 一律拒绝 |

主体重建函数：`reload_jwt_principal`（114，拒绝非 `active` 用户）、`reload_api_key_principal`（141，校验 `status`、`revoked_at`、`expires_at`、`brand_scope_mode`、`role_permissions ∩ permission_codes`）。

### 3.3 派生入口白名单

| 入口 | 行 | 允许变更字段 | 禁止 |
|---|---|---|---|
| `derive_context(base, **changes)` | 315 | 字段白名单 | 身份字段、`fencing_token`、`execution_source`、`expires_at`（不可延长） |
| `bind_execution_source(base, source, ...)` | 340 | 仅 `execution_source` 与 `originating_run_id`；来源转换矩阵受限 | HTTP→`worker_*` 不可行；`worker_*` 上下文携带的 `worker_claim` / `fencing_token` 保持不变 |

证据测试：`test_h1_06_08`（身份字段不可变，3 个参数化用例）、`test_h1_09`（不可延长过期）、`test_h1_10`（不可改 source）、`test_h1_11`（不可替换 fencing token）、`test_h2_01`–`test_h2_04`。

### 3.4 execution_source 与来源转换

- `_PRODUCTION_SOURCES = {http, orchestrator, executor, worker_user, worker_api_key}`（`tool_authorization.py:38`）
- `_TEST_SOURCES = {test}`（41）
- `system` / `worker_system` 均不在白名单 → **system 默认拒绝**（`test_13_system_identity_denied`）。

### 3.5 A 部分核心问题的回答

> 普通 HTTP 请求、普通业务函数或不可信 payload 能否构造生产 `ToolExecutionContext`？

**不能。** 三条独立证据：

1. 直接实例化 → `_trust=_UNTRUSTED_TRUST` → `trust_level()=None` → `authorize_tool` fail-closed（`test_h1_01`、`test_h1_02`、`test_h1_03`）。
2. HTTP 请求只能经 `context_for_http`，其权限/品牌字段**全部来自 DB 重新查询**，客户端 payload 中的 `brand_ids` / `permission_codes` / `is_super_admin` / `fencing_token` / `worker_claim` 等被 `_UNTRUSTED_PAYLOAD_KEYS`（`tool_authorization.py` 常量）显式剔除（`test_17`、`test_06`）。
3. 伪造生产标记无法绕过工厂（`test_h1_04`），测试信任在生产 source 下被拒（`test_h1_05`，且要求 `settings.app_env != "production"` 且 `execution_source == "test"`）。

**未发现任何公开、可伪造或可提升信任级别的入口。**

---

## 4. Worker Claim 全链路审计（B）

### 4.1 队列任务签名

`backend/app/worker/queue.py`

| 符号 | 行 | 说明 |
|---|---|---|
| `_JOB_SIGNED_FIELDS` | 52 | `job_id`、`expires_at`、`originating_run_id` 等纳入 HMAC |
| `_job_canonical` / `_sign_job_params` | 59 / 66 | HMAC-SHA256，`hmac.compare_digest` 校验 |
| `_verify_job_signature` | 80 | 签名不一致 → 拒绝 |
| `_validate_job_params` | 425 | 强制签名 + `expires_at` 过期拒绝 + 必填字段类型校验 |
| `_build_job_params` | 198 | 入队时写入签名 |

`job_id` 与 `run_id` 的绑定：`enqueue_agent_run`（374）在写入任务参数时，同时把 `job_id` 写入 `AgentRun.results["fencing_token"]` 作为"入队期望 token"，并把 `originating_run_id` 纳入签名域。因此签名覆盖 `job_id ↔ run_id` 关系。

### 4.2 真实领取（唯一发放点）

`_claim_agent_run_fencing_token`（104）→ `rotate_claim_transaction`（`invocation_lease.py:116`）：

1. `source != "system"`、`subject_type ∈ {jwt, api_key}` 校验；
2. 在**同一事务**内对 `AgentRun` 行加 `FOR UPDATE`；
3. 校验 `run.status ∈ {queued, running}`、`run.results["fencing_token"] == job_id`（入队期望一致）；
4. 原子轮换 `fencing_token`（新随机 token）、`claimed_job_id`、`claim_issued_at`、`claimed_subject`；
5. `mark_invocation_invalidated(...)` 使旧 invocation 立即失效；
6. 提交后签发 `WorkerClaimProof`。

### 4.3 Proof 签发、TTL 与数据库复核

`backend/app/auth/worker_claim.py`

| 符号 | 行 | 说明 |
|---|---|---|
| `WorkerClaimProof` | 44 | 冻结 dataclass，含 `run_id` / `job_id` / `claim_token` / `subject_type` / `subject_id` / `issued_at` / `expires_at` / `signature` |
| `_CLAIM_KEY_CONTEXT = b"worker-claim-provenance-v1"` | 35 | 域分隔 |
| `_sign` / `_verify_claim_fields` | 113 / 126 | 签名与字段一致性 |
| `WORKER_CLAIM_TTL_SECONDS = 1800` | 33 | TTL |
| `_ISSUER_TOKEN` | 40 | 私有签发哨兵；`new_worker_claim_receipt` / `seal_worker_claim` 必须传入 |
| `seal_worker_claim` | 259 | 未密封 receipt 不能签发 |
| `_load_state(db, proof, for_update=True, require_active=True)` | 149 | 列级 `SELECT ... FOR UPDATE`，比对 `fencing_token`、`claimed_job_id`、`claim_issued_at`、`claimed_subject` |
| `validate_worker_claim(proof, *, db=None, require_active=True)` | 211 | 生产默认路径：签名 + 字段 + DB 状态 + 过期 |
| `assert_claim_current` | 221 | 生命周期/租约专用强校验 |
| `is_rotated_claim_token` | 119 | 识别被轮换的旧 token |

拒绝矩阵（全部有真实测试）：重放（`test_h3_13`、`test_h3_20`）、伪造（`test_h3_05`–`test_h3_09`）、过期（`test_h3_10`、`test_h3_24`）、轮换后旧 claim（`test_h3_11`、`test_h3_21`）、终态 run（`test_h3_12`）、并发领取仅一个成功（`test_h3_19`）、执行期吊销（`test_h3_22`、`test_h3_23`）。

### 4.4 B 部分核心问题的回答

> 是否存在绕过真实领取流程直接获得有效 `WorkerClaimProof` 的路径？

**不存在。** 证据：`seal_worker_claim` 只接受 `new_worker_claim_receipt` 产出的密封 receipt，而后者必须传 `_ISSUER_TOKEN` 且仅 `queue._claim_agent_run_fencing_token` 调用；proof 的签名覆盖全部关键字段，任何字段篡改（含 `run_id`/`job_id`/`subject`/`claim_token`）都会验签失败。HTTP 上下文无法获得 proof（`test_h3_14`），测试上下文无法升级为 worker（`test_h3_15`）。

---

## 5. 全部工具授权矩阵（C）

### 5.1 注册表口径

- 工具规格注册表：`tools.py:55` `TOOL_SPECS`（17 个）
- 权限策略注册表：`tool_authorization.py:113` `TOOL_POLICIES`（17 个）
- 实现注册表：`tools.py:414` `IMPL`（17 个，值均为 guarded wrapper）
- 强制一致性测试：`test_00_all_17_tools_have_policy_and_guarded_impl`

三张表在源码中一一对应，无"注册但未授权"或"实现但无策略"的工具。

### 5.2 直接调用保护机制

| 机制 | 位置 | 行为 |
|---|---|---|
| `_IN_AUTHORIZED_DISPATCH` ContextVar | `tools.py:395` | 只有 `call_tool` 内部置 True |
| `_guarded_impl(name, fn)` | `tools.py:400` | 无授权标记直接调用 → 拒绝 |
| 模块级重绑定 | `tools.py:436` `globals()[f"t_{name}"] = _guarded` | **`t_*` 全局符号指向 wrapper**，直接 `from app.growth.tools import t_brand_init` 也受保护 |
| `call_tool` | `tools.py:439` | 唯一合法入口：payload 身份字段剔除 → `authorize_tool` → `activate_invocation` → IMPL → `release_invocation` |

`test_14_direct_t_impl_or_impl_calls_cannot_bypass_gate`、`test_h1_16_direct_impl_and_t_star_calls_still_blocked`、`test_05_call_tool_without_execution_context_fails_closed` 为真实测试。

### 5.3 授权矩阵（17 项）

"身份"= 必须有 `trust_level()=="production"` 的 `ToolExecutionContext`；"权限"= `TOOL_PERMISSIONS[tool]` 且 `context.has_permission`；"品牌"= `context.can_access_brand(target_brand)`；"资源"= `resource_loader` 校验资源真实 `brand_id`；"直接调用"= guarded wrapper。

| # | 工具 | 身份 | 权限码 | 验证品牌 | 验证资源（loader） | 保护直接调用 | 源码证据 |
|---|---|---|---|---|---|---|---|
| 1 | `brand_init` | 必需 | `brand.edit` | 是（payload `brand_id`） | 无（新建） | 是 | `tools.py:127` |
| 2 | `brand_scan` | 必需 | `brand.view` | 是 | 无 | 是 | `tools.py:143` |
| 3 | `website_audit` | 必需 | `website_audit.run` | 是 | 无（新建 run） | 是 | `tools.py:168` |
| 4 | `knowledge_search` | 必需 | `knowledge.view` | 是 | `knowledge_search`（跨品牌 chunk/doc 一致性） | 是 | `tools.py:185`、`tool_authorization.py:291` |
| 5 | `content_generate` | 必需 | `content.edit` | 是 | `content_topic` | 是 | `tools.py:205` |
| 6 | `content_validate` | 必需 | `content.edit` | 是 | `content_asset` | 是 | `tools.py:238` |
| 7 | `authority_scan` | 必需 | `authority.edit` | 是 | `authority_source` + **强制审批**（`approval_action="authority_scan"`） | 是 | `tools.py:265`、`tool_authorization.py:45` |
| 8 | `ai_test_run` | 必需 | `ai_test.run` | 是 | 无（新建 run） | 是 | `tools.py:269` |
| 9 | `competitor_scan` | 必需 | `competitor.view` | 是 | 无 | 是 | `tools.py:287` |
| 10 | `growth_plan` | 必需 | `growth.run` | 是 | 无（写入派生任务） | 是 | `tools.py:293` |
| 11 | `task_execute` | 必需 | `growth.run` | 是 | `growth_task` + 审批（按任务外部影响） | 是 | `tools.py:299` |
| 12 | `growth_report` | 必需 | `report.view` | 是 | 无 | 是 | `tools.py:328` |
| 13 | `growth_diagnose` | 必需 | `growth.run` | 是 | 无 | 是 | `tools.py:336` |
| 14 | `growth_strategies` | 必需 | `growth.run` | 是 | 无 | 是 | `tools.py:342` |
| 15 | `growth_plan_create` | 必需 | `growth.edit` | 是 | 无 | 是 | `tools.py:379` |
| 16 | `growth_retest` | 必需 | `growth.run` | 是（**brand 由资源反查**，`brand_source="resource"`） | `growth_retest` | 是 | `tools.py:384`、`tool_authorization.py:113` |
| 17 | `growth_cockpit` | 必需 | `dashboard.view` | 是 | 无 | 是 | `tools.py:389` |

审批绑定证据：`_reviewer_matches` / `approval_reviewer_matches`（`tool_authorization.py:195/206`）要求 reviewer 与当前主体绑定；`test_15`（reviewer 不匹配 + `approved` 标志伪造被拒）、`test_19`（`authority_scan` 外部调用前必须有真实审批）、`test_20`（`website_audit` / `ai_test_run` 在写库或外部调用前被拒）。

### 5.4 各执行入口复核

| 入口 | 位置 | 是否经过统一授权 | 证据 |
|---|---|---|---|
| HTTP Router → 工具 | `routers/growth.py:162-180`（`context_for_http` → `execute_task` → `call_tool`） | 是 | `test_01`–`test_07` |
| Worker 任务入口 | `queue.py:748 run_growth_agent`（签名/过期/实体品牌/API Key 执行期复核 → `seal_worker_claim` → `context_for_worker` → `run_agent`） | 是 | `test_10`、`test_h3_16` |
| orchestrator | `orchestrator.py:48` `run_agent`（固定 plan → `call_tool`） | 是 | `test_h6_18` |
| executor | `executor.py` → `call_tool`（透传同一 `execution_context`） | 是 | 源码复核 |
| 直接 `t_*` / `IMPL` | 模块级重绑定 + ContextVar | 拒绝 | `test_14`、`test_h1_16` |

递归调用：`orchestrator` 不递归调用 `run_agent`；`executor` 通过 `call_tool` 进入统一授权（嵌套行为见 §14 风险 R-01）。

### 5.5 执行期主体复核

- `_revalidate`（`tool_authorization.py:184`）每次工具调用重新查库（JWT → `reload_jwt_principal`，API Key → `reload_api_key_principal`）。
- Worker 入口额外做 API Key 执行期复核：`_verify_api_key_authorization`（`queue.py:498`）。
- `test_08`、`test_09`、`test_12`、`test_23` 覆盖吊销/过期/角色撤销在**下一次调用**生效。

---

## 6. Invocation Lease 审计（D）

`backend/app/auth/invocation_lease.py`

| 组件 | 行 | 说明 |
|---|---|---|
| `InvocationLease` | 55 | `invocation_id`、`run_id`、`context`、`tool`、`expires_at` |
| `_ACTIVE_INVOCATIONS` ContextVar | 49 | 仅作为"当前进程内当前 invocation"定位器，**不作为信任判据** |
| `activate_invocation` | 255 | 仅对 `trust_level=="production"` 且 `worker_claim` 存在的上下文生效；HTTP 上下文返回 `None`（不启用提交保护，符合其无 claim 语义） |
| `invocation_scope` | 152 | 压栈/出栈，异常与取消均恢复 |
| `checkpoint_invocation` | 339 | AgentRun `FOR UPDATE` → 主体行锁 → 复核租约（token/状态/过期/invocation_id） |
| `release_invocation` | 380 | 以 `invocation_id` 等值收尾，写入 history |
| `mark_invocation_invalidated` | 189 | claim 轮换时立即失效 |
| `_guard_protected_writes`（`Session.before_commit` 单监听器） | 409 | 任何受保护 Session 提交前执行 checkpoint |

关键性质：

1. 活跃租约记录存放在 `AgentRun.results`（JSONB）中，**不是内存态**，因此跨进程/多副本可见。
2. `claim` 轮换 → `mark_invocation_invalidated` → 旧租约记录被移除 → 旧 Worker 后续提交在 `before_commit` 被拒。
3. Invocation ID 重放：`test_h4_11_same_invocation_id_replay_denied`；同一 Worker 并发只有一胜（`test_h4_09`）；重试生成新 invocation（`test_h4_12`）。
4. TTL：`test_h4_08`（崩溃后过期租约被回收）、`test_h5_05`。
5. 暂停提交保护的入口：`_suspended_commit_guard()`（103）为模块私有，**唯一调用点是 `rotate_claim_transaction`（116）内部**，且要求传入 `_ISSUER_TOKEN`；`test_h5_10_no_public_suspend_entry_and_issuer_required` 验证无公开入口；`test_h5_11` 验证异常时上下文恢复；`test_h5_12` 验证轮换事务结束后保护重新生效。

> D 部分核心问题：是否存在通过普通业务调用方暂停提交保护的公开入口？**不存在**（`_suspended_commit_guard` 私有 + issuer 必需 + 无外部调用点，已 grep 全仓库确认）。

---

## 7. Invocation Commit Fencing 审计（E）

`checkpoint_invocation`（`invocation_lease.py:339`）的原子性：

```
BEGIN
  SELECT ... FROM agent_runs WHERE id = :run_id FOR UPDATE     -- 锁 1：AgentRun
  SELECT ... FROM api_keys|users WHERE id = :principal FOR UPDATE -- 锁 2：主体
  -- 复核：fencing_token / claimed_job_id / claim_issued_at / claimed_subject
  -- 复核：invocation_id / 状态 / 过期
  -- 复核：ApiKey.status/revoked_at/expires_at 或 User.status
业务写入（flush/commit）
```

要点复核：

| 要求 | 结论 | 证据 |
|---|---|---|
| 锁由业务 Session 持有至 commit/rollback | 是（`before_commit` 内取锁，锁随事务结束释放） | `test_h5_01`、`test_h5_03` |
| 检查后提前释放锁 | 否 | `test_h5_02` |
| 独立 Session 检查后再让业务 Session 提交 | 否（同 Session 同事务） | 源码 + `test_h5_02` |
| identity map 旧对象绕过 | 否（列级 `SELECT ... FOR UPDATE`，不经 ORM identity map） | `test_h5_13_stale_identity_map_run_cannot_bypass_fencing` |
| 锁顺序固定 AgentRun → 主体 | 是，全仓库唯一实现，无反向加锁点 | `test_h5_08`、`test_h5_15`（无死锁） |
| claim 轮换竞争 | 轮换同样先锁 AgentRun → 与 checkpoint 串行 | `test_h5_01`、`test_h5_02` |
| API Key 撤销竞争 | 撤销需锁主体行 → 与 checkpoint 串行 | `test_h5_07`、`test_h5_08` |
| User 禁用竞争 | 同上 | `test_h5_09` |
| 异常与回滚 | 无部分状态残留 | `test_h5_03`、`test_h6_11` |

H5 是否被 H6 削弱：**没有**。H6 新增的 `run_lifecycle` 走**独立**的 AgentRun 行锁，不与 invocation 活跃记录耦合，也没有移除 `before_commit` 监听器；`test_h5_12`、`test_h6_18` 同时验证两条保护共存。

---

## 8. Worker Run Lifecycle 审计（F）

`backend/app/auth/run_lifecycle.py`

| 组件 | 行 | 说明 |
|---|---|---|
| `RunLifecycleDenied(PermissionError)` | 55 | 拒绝信号 |
| `_proof_for(context)` | 63 | 上下文 ↔ proof ↔ `run_id`/`job_id`/`fencing_token` 绑定校验；无 proof 直接拒绝 |
| `_locked_run(db, run_id)` | 81 | ORM `with_for_update()` + `populate_existing=True` |
| `_apply(context, action, db=None)` | 99 | 锁行 → `validate_worker_claim(require_active=True)` → action → commit（锁持续到提交） |
| `begin_run` | 127 | `queued/running → running`；终态拒绝 |
| `append_step` | 144 | 仅 `running` |
| `complete_run` | 160 | `running → succeeded/partial`；`results.update()` 合并 |
| `fail_run` | 185 | 仅 `running → failed`；claim 失效时仅 WARNING 返回 `False`，**不覆盖状态** |

状态转换矩阵（源码语义）：

| 当前 | 目标 | 允许 | 说明 |
|---|---|---|---|
| `queued` | `running` | ✅ | `begin_run` |
| `running` | `running` | ✅ | 新 Worker 接管后的重新开始 |
| `running` | `succeeded` / `partial` | ✅ | `complete_run` |
| `running` | `failed` | ✅ | `fail_run` |
| `queued` | `succeeded/partial/failed` | ❌ | 必须先 begin |
| `succeeded/partial/failed/cancelled` | `running` | ❌ | 终态不可复活（`test_h6_12`） |
| `cancelled` | 任意 | ❌ | 不可被复活（`test_h6_09`、`test_h6_17`） |

测试覆盖：T01–T20 共 20 项（`test_h6_01` … `test_h6_20`），全部使用真实 PostgreSQL + `pg_blocking_pids()` 确定性同步，断言数据库最终状态。

orchestrator 写入路径：`orchestrator.py:68 begin_run` → `:34 append_step`（`_step`）→ `:115 complete_run`；异常分支 `:126 fail_run`。`_step` 内 `TaskLog` 写入使用独立短 Session（`orchestrator.py:27/38`），与 AgentRun 生命周期无耦合。

---

## 9. AgentRun 全仓库写入清单

搜索口径：`AgentRun`、`run.status`、`run.results`、`run.steps`、`run.error_detail`、`run.started_at`、`run.finished_at`、`flag_modified`、`UPDATE agent_runs`、`update(AgentRun)`、`insert(AgentRun)`、`text("agent_runs")`。

| # | 写入点 | 调用者 | Session | AgentRun 行锁 | 校验当前 Claim | 可被旧 Worker 执行 | 覆盖风险 | 判定 |
|---|---|---|---|---|---|---|---|---|
| 1 | `routers/growth.py:46-58` INSERT（`queued`） | HTTP `POST /growth/runs` | 请求 Session | 否 | 不适用（创建） | 否 | 无（新行） | 合法创建入口；品牌访问由 `BrandAccessMiddleware` + `enqueue_agent_run` 双重校验 |
| 2 | `queue.py:374 enqueue_agent_run` 写 `results["fencing_token"]`（入队期望 token） | 入队方 | 入队 Session | 是 | 否（入队权威） | 否 | 会替换旧期望 token（即"重新入队即接管"的重试语义） | 受保护：后续 claim 必须匹配该 token |
| 3 | `invocation_lease.py` 活跃/历史记录（`results` 内 `active_invocation` / `invocation_history`） | `activate/checkpoint/release/mark_invalidated` | 各自事务 | 是（checkpoint/release/rotate） | 是 | 否（失败即拒绝） | 无 | 受保护 |
| 4 | `run_lifecycle.py:99 _apply` → `begin_run`（`status`/`started_at`） | orchestrator | 自开 Session | 是 | 是（`require_active=True`） | 否 | 无 | 受保护 |
| 5 | `run_lifecycle.py:99 _apply` → `append_step`（`steps`） | orchestrator `_step` | 自开 Session | 是 | 是 | 否 | 无 | 受保护 |
| 6 | `run_lifecycle.py:99 _apply` → `complete_run`（`results`/`steps_detail`/`goal`/`status`/`finished_at`） | orchestrator | 自开 Session | 是 | 是 | 否 | 无 | 受保护 |
| 7 | `run_lifecycle.py:99 _apply` → `fail_run`（`status`/`error_detail`/`finished_at`） | orchestrator 异常分支 | 自开 Session | 是 | 是（失效则仅告警） | 否 | 无 | 受保护 |

**结论：不存在绕过生命周期保护的 AgentRun 状态/结果写入路径。** `orchestrator.py` 已完全改走 `run_lifecycle`，未发现 `run.status = ...`、`flag_modified(run, "results")`、`update(AgentRun)`、`UPDATE agent_runs` 等直写。

非 AgentRun 写入（不在本保护范围，已确认不影响）：`orchestrator.py:27/38` `TaskLog`；`ai_visibility/pipeline.py` 的 `AITestRun`。

---

## 10. 跨阶段组合攻击矩阵（G）

图例：**✅源码** = 源码防护；**✅测试** = 已有真实 PostgreSQL 测试；**⚠未测** = 有源码防护但缺专项真实测试；**❌** = 存在漏洞。

| # | 攻击 | 源码防护 | 真实测试 | 结论 | 风险 |
|---|---|---|---|---|---|
| 1 | 测试上下文升级为生产上下文 | `trust_level` 双哨兵；`app_env != production` 强制 | `test_h1_01`–`05`、`test_h2_05`、`test_h3_15` | ✅源码 ✅测试 | — |
| 2 | HTTP 冒充 Worker | `_check_run_binding` 拒绝 HTTP 携带 proof；无 proof 不能带 fencing token | `test_h2_01`、`test_h3_14`、`test_h6_16` | ✅源码 ✅测试 | — |
| 3 | 旧 Worker 重放任务 | 签名 + `expires_at` + `claimed_job_id` + 轮换后 token 失效 | `test_11`、`test_h3_11/13/20/21` | ✅源码 ✅测试 | — |
| 4 | 伪造 `job_id` | 签名域覆盖 `job_id`；`job_id` 必须等于 `results["fencing_token"]` | `test_h3_01`、`test_h3_07`、`test_11` | ✅源码 ✅测试 | — |
| 5 | 伪造 `fencing_token` | 只能来自签名 proof + DB 比对 | `test_h3_02`、`test_h3_09`、`test_h1_11`、`test_h2_11` | ✅源码 ✅测试 | — |
| 6 | 旧 Worker 在工具执行前后被接管 | 执行前 `authorize_tool` 复核；执行中 `before_commit` 拒绝 | `test_h4_01`、`test_h4_03`、`test_h5_02` | ✅源码 ✅测试 | — |
| 7 | 旧 Worker 在业务提交前被接管 | AgentRun 行锁 + claim 复核 | `test_h5_01/02/03` | ✅源码 ✅测试 | — |
| 8 | 旧 Worker 正常结束时覆盖新结果 | `complete_run` 锁行 + `require_active` | `test_h6_04`、`test_h6_06`、`test_h6_10` | ✅源码 ✅测试 | — |
| 9 | 旧 Worker 异常结束时覆盖新状态 | `fail_run` 失效 claim 仅告警 | `test_h6_05`、`test_h6_14`、`test_h6_20` | ✅源码 ✅测试 | — |
| 10 | API Key 撤销与业务提交竞争 | 主体行锁（锁序 AgentRun→主体） | `test_h5_07`、`test_h5_08`、`test_h4_04` | ✅源码 ✅测试 | — |
| 11 | User 禁用与业务提交竞争 | 同上 | `test_h5_09` | ✅源码 ✅测试 | — |
| 12 | 两个 Worker 同时领取或结束 | `FOR UPDATE` 串行 + 单 claim | `test_h3_19`、`test_h5_04`、`test_h6_10`、`test_h6_15` | ✅源码 ✅测试 | — |
| 13 | 直接调用 `t_*` 绕过 `call_tool` | 全局符号重绑定 + ContextVar | `test_14`、`test_h1_16` | ✅源码 ✅测试 | — |
| 14 | 直接调用 `IMPL` 绕过统一授权 | 同上 | `test_14` | ✅源码 ✅测试 | — |
| 15 | 嵌套工具调用切换身份 | `activate_invocation` 对同一上下文返回既有租约；不同上下文 / 不同 run 直接拒绝（身份无法切换） | 无嵌套专项测试；同 `invocation_id` 竞争见 `test_h4_10` | ✅源码 ⚠未测（身份切换已被源码阻断；副作用见 R-01） | 见 R-01（副作用，非越权） |
| 16 | 终态 AgentRun 被旧 Worker 复活 | `begin_run` 终态拒绝；`cancelled` 拒绝 | `test_h6_12`、`test_h6_09`、`test_h6_17` | ✅源码 ✅测试 | — |
| 17 | 工具执行过程中发生 claim 轮换 | 轮换锁 AgentRun；提交时复核 | `test_h4_03`、`test_h5_02` | ✅源码 ✅测试 | 见 R-02（错误形态，非越权） |
| 18 | Invocation Lease 被重放或替换 | `invocation_id` 等值 + token 复核 | `test_h4_11`、`test_h4_09`、`test_h4_12` | ✅源码 ✅测试 | — |

补充攻击面（非 18 项，但本轮主动检查）：

| 攻击 | 结论 | 证据 |
|---|---|---|
| system 身份执行工具 | 默认拒绝（`worker_system` 不在白名单；工厂无调用点） | `test_13` |
| payload 注入身份字段 | `_UNTRUSTED_PAYLOAD_KEYS` 剔除 | `test_17`、`test_06` |
| 审批 reviewer 伪造 / `approved=true` 绕过 | 主体绑定校验 | `test_15`、`test_19` |
| 跨品牌资源引用（`authority_scan` / `growth_retest` / `knowledge_search`） | 资源真实 brand 校验 / 资源反查 brand | `test_16`、`test_21`、`test_22` |
| 跨租户读取 AgentRun | `BrandAccessMiddleware` 对 `brand_id`（query/body/path）强制品牌作用域；`GET /runs/{id}` 另有 `require_resource_brand` | `app/auth/middleware.py:153-207`、`routers/growth.py:77-79` |

---

## 11. 历史安全测试证据

| 测试集合 | 用例数 | 结果 |
|---|---|---|
| `test_p1_10e_r1_tool_execution_context.py`（P1-10E 基线 24 + H1 16 + H2 12 + H3 24 + H4 14 + H5 15） | 105 | 全部通过 |
| `test_p1_10e_r1_h6_worker_run_lifecycle.py` | 20 | 全部通过 |
| 历史租户 / RBAC / 安全回归（24 个文件：`p0_security_closure`、`p1_04`、`p1_06`、`p1_07`、`p1_08`、`p1_09`、`p1_10a`–`p1_10f`、`p1_tenant_isolation`、`stage16_1_*`（7）、`stage17_wave2_*`（2）、`risk_be1_*`（2）） | 350 | 全部通过 |
| 全量后端测试 | 617 | 全部通过 |

执行方式：`.venv\Scripts\python.exe -m pytest ... --junitxml=...`，JUnit 统计 `skipped=0`。

**未发现**：测试被删除、被 `@pytest.mark.skip` / `skipif` / `xfail` 标记、被改为 Mock、或断言被降级。全仓库 `tests/` 中 `pytest.mark.skip|skipif|xfail` 检索为空；H4/H5/H6 并发测试均使用真实 PostgreSQL 事务与 `pg_blocking_pids()` 确定性同步，未使用 `sleep` 或 SQLite。

---

## 12. 最新 CI 证据

| 项目 | 值 |
|---|---|
| 审计 HEAD | `8df9e953a3932e557d8456638bf2ec5475c482cd` |
| CI Run ID | `49111893342` |
| `head_sha` | `8df9e953a3932e557d8456638bf2ec5475c482cd`（与 HEAD 完全一致） |
| Job `Backend Tests` | success |
| Job `Frontend Checks` | success |
| Job `Database Migrations` | success |

（H6 报告回填的 Run `49111325920` 对应 H6 文档提交 `8df9e95` 之前的 `01a9a71`；最终 HEAD 的 CI 为 `49111893342`，本报告以最终 HEAD 的 CI 为准。）

---

## 13. 风险清单

### R-01（MEDIUM，非阻断）嵌套工具调用会提前释放外层 Invocation Lease

- 文件/函数：`backend/app/growth/tools.py:439 call_tool`（`finally` 无条件 `release_invocation`）、`backend/app/auth/invocation_lease.py:255 activate_invocation`（嵌套时返回既有租约）、`backend/app/growth/executor.py`（`task_execute` → `call_tool` 嵌套）。
- 攻击/触发前提：Worker 上下文中调用 `task_execute`，其内部 `execute_task` 再次 `call_tool`。
- 可能后果：内层 `call_tool` 退出时把外层活跃租约标记为已释放；外层随后 `db.commit()` 触发 `before_commit` → `checkpoint_invocation` 判定"租约已释放" → `PermissionError` → `task_execute` 返回失败，`GrowthTask` 停留在 `running`。
- 现有防护：**fail-closed**（不会越权，也不会写入未授权数据）；身份不可切换（`test_h4_10` 已证）。
- 当前可达性：`orchestrator.MODE_PLAN` 未包含 `task_execute`；Worker 只执行固定 plan，HTTP 路径无 Worker 租约（`lease=None`）不受影响。**当前生产路径不可达**。
- 证据等级：源码证明（未测试）。
- 是否阻断 R1：否（属功能缺陷，非授权绕过）。

### R-02（LOW，非阻断）claim 轮换发生在工具执行期间时，异常形态不友好

- 文件/函数：`tools.py:439` `call_tool` 的 `finally` 调用 `release_invocation`，其内部 `commit` 会触发 `before_commit` 复核。
- 后果：轮换后 `release_invocation` 抛 `PermissionError`，覆盖原本的工具返回值，异常直接冒泡（而非结构化 `_fail`）。
- 现有防护：仍是 fail-closed，无越权；`test_h4_03`/`test_h5_02` 已证明提交被拒。
- 证据等级：源码证明 + 相关测试覆盖底层行为。
- 阻断：否。

### R-03（LOW，非阻断）队列签名密钥为空时验签不 fail-closed

- 文件/函数：`backend/app/worker/queue.py:56 _JOB_SIGNING_SECRET`、`:80 _verify_job_signature`。
- 前提：`QUEUE_JOB_SIGNING_SECRET` 未配置（空字符串）。
- 后果：`_sign_job_params` 会拒绝签名（无法入队），但 `_verify_job_signature` 会用空密钥计算 HMAC，理论上可被伪造任务消费。
- 现有防护：无合法任务可入队；生产配置由部署保证。
- 证据等级：源码证明，未测试。
- 阻断：否；建议在 `_verify_job_signature` 首行对空密钥 fail-closed。

### R-04（LOW，非阻断）同进程任意代码执行边界

- 文件：`tool_context.py:27 TEST_TRUST`、`worker_claim.py:40 _ISSUER_TOKEN`、`tools.py:400 _guarded_impl` 闭包。
- 说明：Python 私有约定无法抵御同进程任意代码执行（可导入模块私有对象、可提取闭包中的原始实现）。本链条的威胁模型是"不可信 payload / 不可信网络请求 / 跨进程 Worker"，而非"已取得进程内代码执行的攻击者"。
- 证据等级：设计边界，已在本报告显式声明。
- 阻断：否。

### R-05（LOW，非阻断）AgentRun `cancelled` 无生产入口

- 说明：`_ACTIVE_RUN_STATUSES` 与生命周期拒绝 `cancelled`，测试 `test_h6_09`/`test_h6_17` 通过直接改库构造。生产代码中不存在取消 AgentRun 的 HTTP/Worker 入口，取消语义只经测试验证。
- 阻断：否；建议后续补充取消入口与端到端测试。

### R-06（LOW，非阻断）外部工具副作用不可回滚

- 说明：`authority_scan`、`ai_test_run`、`website_audit` 等外部调用在提交保护之外产生真实副作用；claim 轮换只能阻止后续数据库提交，不能撤销已发出的外部请求。
- 现有防护：审批绑定（`APPROVAL_REQUIRED_ACTIONS`）+ 执行前授权复核。
- 阻断：否。

### R-07（LOW，非阻断）多进程/多副本并发未做专项验证

- 说明：本轮全部并发测试在单进程（真实 PostgreSQL 行锁）下执行。锁本身是数据库级、跨进程有效，但"多副本 Worker 同时领取"未做真实多进程压测。
- 证据等级：未验证。
- 阻断：否。

### 已排除的疑点（审计中一度怀疑，已证伪）

- `GET /growth/runs?brand_id=` 无端点级品牌依赖 → 实际由 `BrandAccessMiddleware`（`app/auth/middleware.py:153`）在 query 参数上强制品牌作用域，跨租户读取被 403 拦截。
- `POST /growth/runs` 在品牌校验前先提交 AgentRun → middleware 在进入端点前已按 body `brand_id` 拦截，且 `enqueue_agent_run` 再做一次 `_verify_brand_access`。

---

## 14. 未验证事项

1. 多进程 / 多副本 Worker 并发（R-07）。
2. 生产环境 `QUEUE_JOB_SIGNING_SECRET`、`AGENT_RUN_FENCING_SECRET` 的配置强度与轮换流程。
3. AgentRun `cancelled` 的真实生产入口（R-05）。
4. 前端 UI 层的工具执行入口审计（本轮限定后端信任链；前端仅通过 CI 构建验证）。
5. 外部工具副作用的一致性补偿（R-06）。
6. 嵌套工具调用在 Worker 上下文下的端到端行为（R-01，当前不可达）。
7. 未做真实网络攻击 / 渗透测试；本轮为源码 + 事务 + 并发测试 + CI 证据的综合判定。

---

## 15. 可信链闭环判定

```mermaid
flowchart LR
    A["HTTP / API Key / JWT 身份"] --> B["context_for_http<br/>重新查库"]
    W["Redis 任务（HMAC + TTL）"] --> C["_claim_agent_run_fencing_token<br/>AgentRun FOR UPDATE 轮换"]
    C --> D["WorkerClaimProof<br/>签名 + 状态复核"]
    D --> E["context_for_worker"]
    B --> F["authorize_tool<br/>身份/权限/品牌/资源/审批"]
    E --> F
    F --> G["activate_invocation<br/>租约 + before_commit 保护"]
    G --> H["IMPL 执行"]
    H --> I["checkpoint_invocation<br/>AgentRun 锁 → 主体锁"]
    I --> J["业务提交"]
    E --> K["run_lifecycle<br/>begin/append/complete/fail"]
    K --> L["AgentRun 行锁 + claim 复核"]
```

链条上每一环均有源码防护与真实测试，**未发现可绕过的公开入口**。

---

## 16. 是否满足 R1 关闭条件

满足关闭条件，结论为 **PASS WITH FOLLOW-UP**。

判定依据：

- 信任根：生产上下文只能由三条服务端工厂创建，标记与令牌私有，测试信任在生产被拒；HTTP/payload 无法提权。
- Worker Claim：proof 只能由真实领取后签发，签名覆盖 run/job/subject/token，DB 状态复核与 TTL 齐全；重放/伪造/过期/轮换均拒绝。
- 工具授权：17 个工具全部有策略 + guarded 实现，`t_*` 与 `IMPL` 直接调用被拒；品牌与资源校验覆盖资源引用型工具；审批绑定主体。
- 执行期保护：`before_commit` + AgentRun 行锁 + 主体行锁，锁序固定且无死锁；无公开暂停入口。
- 生命周期收尾：正常/异常/取消/接管全部经 `run_lifecycle`，终态不可复活，旧 Worker 无法覆盖新结果；全仓库无绕过写入路径。
- 证据：R1 专项 125 passed、历史安全回归 350 passed、全量 617 passed、0 skipped；最终 HEAD 的 CI 三 Job 全部 success 且 `head_sha` 完全一致。

非阻断遗留：R-01～R-07（无 CRITICAL、无 HIGH）。

---

## 17. 下一阶段建议（不在本轮实施）

1. 修复 R-01：`call_tool` 仅对"本次新建"的租约调用 `release_invocation`（嵌套时按嵌套深度计数或比较 `current_invocation()` 身份），并补一项真实 PostgreSQL 嵌套调用测试。
2. 加固 R-03：`_verify_job_signature` 在密钥为空时 fail-closed。
3. 补充 R-05：为 AgentRun 提供显式取消入口与端到端取消/接管测试。
4. 补充 R-07：增加多进程 Worker 并发领取/结束的集成测试（真实 PostgreSQL + 多进程）。
5. 将 R-02 的异常形态收敛为结构化 `_fail`，避免"轮换期间调用工具"抛出非业务异常。
6. 以上均属 P1-10E-R1 后续强化项，建议在下一阶段（R2 或专项 hardening）中排期；不得以修复为名放宽任何已关闭阶段的策略。
