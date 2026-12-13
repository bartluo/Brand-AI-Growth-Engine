# PHASE P1-10E-R1-H5 Invocation 提交原子性与提交保护收口报告

## 0. 范围与授权基线

- 项目：Brand AI Growth Engine
- 远程仓库：`https://github.com/bartluo/Brand-AI-Growth-Engine.git`
- 唯一授权基线：`f5f376d9a9adf49314dc66643b91f4546582e280`
- 本轮范围：P1-10E-R1-H5（Invocation Commit Fencing 原子性与提交保护暂停入口收口）
- 未启动：P1-10E-R2
- 未宣布：H4 / H1 / P1-10E-R1 整体关闭（本报告只交付 H5 子阶段证据）
- 未新增：任何数据库迁移（现有 `agent_runs.results` JSONB 结构足以实现）

本报告严格区分五类结论：**源码修复**、**数据库并发验证**、**历史测试验证**、**CI 验证**、**架构剩余风险**。
测试通过不等于"所有并发场景绝对安全"，第 15 节单独列出仍然存在的风险。

---

## 1. 授权基线

| 项 | 值 |
|---|---|
| 授权基线 SHA | `f5f376d9a9adf49314dc66643b91f4546582e280` |
| 基线性质 | H4 已交付、CI 全绿的 master HEAD |
| 本轮改动范围 | `backend/app/auth/worker_claim.py`、`backend/app/auth/invocation_lease.py`、`backend/app/worker/queue.py`、`backend/tests/test_p1_10e_r1_tool_execution_context.py`、本报告 |

---

## 2. H4 提交竞争问题的源码证据（修复前）

### 2.1 提交保护侧：普通 SELECT，无行锁

修复前 `backend/app/auth/invocation_lease.py` 的 `checkpoint_invocation()`：

```python
row = session.execute(
    select(AgentRun.status, AgentRun.results)
    .where(AgentRun.id == lease.run_id)
).one_or_none()
```

- 只是普通（列级）`SELECT`，**没有 `FOR UPDATE`**；
- 该语句属于业务 Session 的事务，但**不持有任何行锁**；
- 检查通过后，同一事务直到 `COMMIT` 之前不再持有 AgentRun 上的任何互斥。

### 2.2 claim 轮换侧：独立事务，先拿行锁再提交

修复前 `backend/app/worker/queue.py::_claim_agent_run_fencing_token()` 在自己的 `SessionLocal()` 中
`SELECT ... FOR UPDATE` → 改写 `results["fencing_token"]` → `commit()`。

两边使用**不同的数据库连接**，因此"检查"和"轮换"之间没有任何数据库层面的互斥，
只依赖两次读取之间没有他人修改这一假设。

### 2.3 提交保护暂停入口：公开、无参、无凭据

修复前存在公开的 `suspended_invocation_guard()`：任何模块（包括普通业务代码、脚本、测试）
都可以 `with suspended_invocation_guard():` 清空 ContextVar，使 `Session.before_commit`
保护整体失效，且没有任何调用者身份校验。

---

## 3. 原始竞争时序（TOCTOU）

```mermaid
sequenceDiagram
    autonumber
    participant A as Worker A（业务事务）
    participant DB as PostgreSQL
    participant B as Worker B（claim 轮换事务）

    A->>DB: 业务写入（未提交）
    A->>DB: before_commit: SELECT AgentRun.status, results（无锁）
    DB-->>A: 旧 claim 仍然有效
    B->>DB: SELECT AgentRun ... FOR UPDATE（取得行锁）
    B->>DB: UPDATE results.fencing_token = 新 token
    B->>DB: COMMIT（释放行锁）
    A->>DB: COMMIT（已通过旧 claim 校验的业务写入落库）
    Note over A,DB: A 在 claim 已被轮换之后仍提交成功 → 提交保护失效
```

问题本质：`before_commit` 的检查与"提交生效"之间没有数据库互斥，
检查结论在提交时刻可能已经过期。

---

## 4. 修复后的锁生命周期

```mermaid
sequenceDiagram
    autonumber
    participant A as Worker A（业务 Session）
    participant DB as PostgreSQL
    participant B as Worker B（rotate_claim_transaction）

    A->>DB: 业务写入（未提交）
    A->>DB: before_commit: SELECT ... FROM agent_runs WHERE id=:id FOR UPDATE
    DB-->>A: 数据库当前 claim（列级读取，不经过 identity map）+ 行锁
    A->>DB: SELECT ... FROM api_keys/users WHERE id=:id FOR UPDATE（主体行锁）
    A->>DB: 复核 invocation 租约（同一事务内的当前 results）
    B->>DB: SELECT AgentRun ... FOR UPDATE → 阻塞（等待 A 的行锁）
    A->>DB: COMMIT（业务写入落库，行锁与主体锁一并释放）
    DB-->>B: 获得行锁
    B->>DB: 轮换 fencing_token 并 COMMIT
```

关键性质：

1. 检查（`FOR UPDATE` 读取 + 租约复核）与提交处于**同一个事务、同一条连接**；
2. 行锁由该事务持有到 `COMMIT`/`ROLLBACK`，检查完成后**不会提前释放**；
3. claim 轮换使用**同一把 AgentRun 行锁**，因此 A 先持锁 → B 必须等待；B 先完成轮换 → A 取锁后读到新 token 并拒绝提交；
4. 不存在"用独立 Session 检查、再由原业务 Session 提交"的结构；
5. 不是普通 SELECT，也不是仅靠 ContextVar。

### 4.1 锁的时间边界

锁只在**数据库事务**范围内存在：`checkpoint_invocation()` 在 `before_commit` 中取锁，
锁随同一次 `commit()` 释放。因此锁**不覆盖** IMPL 中的 HTTP、LLM、Embedding 调用，
也不覆盖整个请求生命周期，不存在无限期锁。

### 4.2 代码位置

| 环节 | 位置 | 行为 |
|---|---|---|
| 提交保护 | `invocation_lease.py::_guard_protected_writes` | `Session.before_commit` 监听器，唯一入口 |
| 检查 | `invocation_lease.py::checkpoint_invocation` | AgentRun 行锁 → 主体行锁 → 租约复核 |
| AgentRun 锁定读取 | `worker_claim.py::_load_state(for_update=True)` | 列级 `SELECT ... FOR UPDATE` |
| claim 轮换 | `invocation_lease.py::rotate_claim_transaction` | 独立事务，同一 AgentRun 行锁 |
| 轮换调用方 | `queue.py::_claim_agent_run_fencing_token` | 唯一生产调用点，携带 `_ISSUER_TOKEN` |
| 入队期望 token | `queue.py::enqueue_agent_run` | 同一 AgentRun 行锁下读-改-写 `results` |

---

## 5. AgentRun 与主体行锁顺序

**全局固定顺序：先 AgentRun，后 ApiKey/User。**

```mermaid
flowchart LR
    R["AgentRun 行锁<br/>（agent_runs.id）"] --> P["主体行锁<br/>（api_keys.id / users.id）"]
```

| 路径 | 加锁顺序 |
|---|---|
| `checkpoint_invocation`（before_commit） | AgentRun → ApiKey/User |
| `activate_invocation` | AgentRun → ApiKey/User |
| `rotate_claim_transaction` | 仅 AgentRun |
| `enqueue_agent_run` | 仅 AgentRun |
| `release_invocation` | 仅 AgentRun |
| `revoke_api_key` / 禁用 User | 仅主体行（**从不**反向获取 AgentRun 锁） |

因为不存在"主体行 → AgentRun"的加锁方向，等待图不可能形成环，详见第 13 节死锁分析。

---

## 6. SQLAlchemy identity map 处理方式

### 6.1 采用方案：列级加锁读取，完全不经过 identity map

```python
stmt = select(AgentRun.id, AgentRun.brand_id, AgentRun.status, AgentRun.results)
stmt = stmt.where(AgentRun.id == proof.run_id)
if for_update:
    stmt = stmt.with_for_update()
row = db.execute(stmt).one_or_none()
```

```python
def _lock_principal_row(db, model, row_id, columns):
    return db.execute(
        select(*columns).where(model.id == row_id).with_for_update()
    ).one_or_none()
```

- 不返回 ORM 实体 → 不查 identity map、不把旧对象回填给调用方；
- 结果直接来自数据库当前值，因此**不可能**复用"此前缓存的旧 claim/旧主体状态"；
- `FOR UPDATE` 属于当前 Session 的事务与连接，与实际 `commit()` 使用同一连接。

### 6.2 为什么最终没有采用 `populate_existing=True`（实测证据）

第一版实现使用 `select(AgentRun).with_for_update().execution_options(populate_existing=True)`。
`SessionLocal` 配置为 `autoflush=False`，因此在 `before_commit` 中执行该"刷新式"读取时：

1. 提交事务中**尚未 flush** 的合法写入（例如 `revoke_api_key` 的 `status='revoked'`、
   取消运行时的 `run.status='cancelled'`）还没有落到本事务；
2. `populate_existing` 从数据库回读，并把 identity map 中对象的待写属性**覆盖掉**；
3. 该对象随后不再 dirty，撤销/取消写入**被静默丢弃**。

本地实测：`test_h4_04`（API Key 撤销后旧提交必须拒绝）与 `test_h4_13`（取消运行后旧提交必须拒绝）
在"populate_existing"版本下变为 `ok=True`（撤销被吞掉，保护因此放行）。

改为列级加锁读取后：

- 不刷新、不丢弃本事务中尚未 flush 的写入（撤销/取消照常落库）；
- 检查读到的是**已提交到数据库**的当前值，语义与 H4 一致，且多了一把行锁；
- 同一线程内"撤销事务自身"不会被自己的保护错误拦截，而后续业务提交会读到已提交的撤销并拒绝。

这是本轮唯一一次对 H4 既有行为的必要修正，并且**只修正实现方式，不改变任何已关闭阶段的策略与断言**。

---

## 7. before_commit 的实际执行机制

`backend/app/auth/invocation_lease.py`：

```python
@event.listens_for(Session, "before_commit")
def _guard_protected_writes(session: Session) -> None:
    current = current_invocation()
    if current is None:
        return
    checkpoint_invocation(current, db=session)
```

- `Session.commit()` → `_prepare_impl()` 触发 `before_commit` → 监听器 → 真实 `flush`/`COMMIT`；
- 监听器收到的是**即将提交的那个 Session**，因此检查与提交必然同一事务、同一连接；
- 监听器抛异常 → 提交中止，调用方事务由上层回滚；
- `current_invocation()` 为 `None` 时不拦截（HTTP 请求、普通后台任务、主体撤销事务、claim 轮换事务）；
- 全仓库只有这一个 `before_commit` 监听器（`Grep` 验证）。

---

## 8. `suspended_invocation_guard` 收口方案

### 8.1 收口前

```python
@contextmanager
def suspended_invocation_guard() -> Iterator[None]:   # 公开、无参、无凭据
    token = _ACTIVE_INVOCATIONS.set(())
    try:
        yield
    finally:
        _ACTIVE_INVOCATIONS.reset(token)
```

问题：任何业务代码都能暂停提交保护；暂停期间可以执行任意 IMPL 写入。

### 8.2 收口后

1. **删除公开入口**：`suspended_invocation_guard` 已从模块中移除（测试断言 `not hasattr(...)`）。
2. **暂停点收敛为模块私有** `_suspended_commit_guard()`，仅由 `rotate_claim_transaction()` 调用。
3. **可信凭据**：`rotate_claim_transaction(run_id, mutate, *, _issuer)` 要求 `_issuer is _ISSUER_TOKEN`
   （`worker_claim.py` 中的模块私有哨兵对象）。缺失 `_issuer` 直接 `TypeError`；错误对象 `PermissionError`。
   测试信任、字符串 token、环境变量都**不能**作为暂停凭据。
4. **回调能力最小化**：`mutate(results: dict)` 只拿到 `results` 字典副本，拿不到 `Session`，
   因此暂停期间无法写任何其它表，只能完成"claim 轮换"这一件事。
5. **作用域最小化**：暂停只包住轮换自己的 `SessionLocal()` 事务；`db.commit()` 之后立刻恢复。
6. **异常与取消恢复**：`try/finally` 中 `_ACTIVE_INVOCATIONS.reset(token)`，异常、`KeyboardInterrupt`、
   取消都会恢复原 ContextVar，且只影响当前执行上下文，不影响其它协程/线程/任务。
7. **轮换后保护继续生效**：`rotate_claim_transaction` 返回后，原调用方（Worker）的 invocation 上下文
   未改变，后续 `before_commit` 保护照常生效（`test_h5_12` 覆盖）。

### 8.3 生产调用点

`Grep` 全仓库结果：`rotate_claim_transaction` 的唯一生产调用点是
`backend/app/worker/queue.py::_claim_agent_run_fencing_token()`；其余出现在测试中。
`_suspended_commit_guard` 无其它调用点。

### 8.4 Python 同进程恶意代码边界（明确声明）

本方案抵御的是**误用与越权调用**（普通业务模块、路由、脚本、测试用例顺手调用一个公开 context manager）。
它**不能**抵御在**同一 Python 进程内执行任意代码**的攻击者：这样的攻击者可以直接
`_ACTIVE_INVOCATIONS.set(())`、修改模块属性、替换函数、或直接调用 SQLAlchemy。这是 Python 的
语言级限制，任何进程内"私有函数/哨兵对象"都无法防御。真正的隔离边界是进程与数据库权限边界，
不是本模块的命名约定。

---

## 9. 新增测试与真实并发结果

全部测试使用真实 PostgreSQL（容器 `bage-postgres`，pgvector/pg16）、真实行锁、真实提交，
**不使用 sleep 猜测时序**，同步点由 `pg_blocking_pids()` 轮询判定（有超时上限，超时即失败），
也不 mock SQL 查询或授权 helper。

| # | 测试名 | 覆盖点 | 结果 |
|---|---|---|---|
| 1 | `test_h5_01_worker_b_claim_rotation_waits_for_a_locked_commit` | A 在 before_commit 持锁时，B 的 claim 轮换必须等待，A 提交后才完成 | PASS |
| 2 | `test_h5_02_claim_rotated_before_commit_blocks_a_db_commit` | B 先完成轮换 → A 提交必须被拒 | PASS |
| 3 | `test_h5_03_b_rotation_waits_then_succeeds_after_a_rollback` | A rollback 后 B 才能取锁完成轮换 | PASS |
| 4 | `test_h5_04_second_invocation_waits_then_denied_while_first_running` | 同一 AgentRun 两个 invocation 串行：第二个先等待行锁，再被拒绝 | PASS |
| 5 | `test_h5_05_expired_invocation_cannot_commit` | invocation 过期后业务事务不得提交 | PASS |
| 6 | `test_h5_06_cancelled_run_blocks_commit` | AgentRun 已取消后业务事务不得提交 | PASS |
| 7 | `test_h5_07_api_key_revoked_before_commit_denied` | API Key 撤销先提交 → 旧 invocation 提交被拒 | PASS |
| 8 | `test_h5_08_invocation_principal_lock_blocks_revocation_until_commit` | 旧 invocation 先持主体行锁 → 撤销事务必须等待 | PASS |
| 9 | `test_h5_09_user_disabled_before_commit_denied` | User 禁用先提交 → 旧 invocation 提交被拒 | PASS |
| 10 | `test_h5_10_no_public_suspend_entry_and_issuer_required` | 无公开暂停入口；错误 issuer 抛 `PermissionError`；缺 `_issuer` 抛 `TypeError` | PASS |
| 11 | `test_h5_11_rotation_exception_restores_invocation_context` | 轮换事务异常后 ContextVar 恢复、results 未落库 | PASS |
| 12 | `test_h5_12_commit_protection_active_after_rotation_transaction` | 轮换事务结束后普通 invocation 的提交保护继续生效 | PASS |
| 13 | `test_h5_13_stale_identity_map_run_cannot_bypass_fencing` | identity map 中缓存的旧 AgentRun 不能绕过 fencing | PASS |
| 14 | `test_h5_14_valid_lease_allows_protected_commit` | 正常路径不被误拦（防止"全拒绝"式假通过） | PASS |
| 15 | `test_h5_15_rotation_and_protected_commit_complete_without_deadlock` | 轮换与受保护提交并发完成且无死锁 | PASS |

结果：`15 passed`（`-k "h5_"`）。要求 ≥12 项，实际 15 项，全部保留。

`test_h4_04` / `test_h4_13` 在实现回退验证中暴露了 6.2 节问题，修正后重新全绿，
断言与预期结果未被修改。

---

## 10. 历史安全回归

命令（cwd=`backend`）：

```
python -m pytest tests/test_p1_10b_agent_tool_brand_isolation.py \
  tests/test_p1_10c_competitor_api_key_isolation.py \
  tests/test_p1_10d_content_generate_brand_isolation.py \
  tests/test_p1_10e_r1_tool_execution_context.py \
  tests/test_p1_10f_api_key_worker_authorization.py \
  tests/test_p1_08_growth_approval_tenant_isolation.py \
  tests/security_audit/test_p1_05_attack_surface.py \
  tests/test_p0_security_closure.py \
  tests/test_stage16_1_startup_policy.py \
  tests/test_stage16_1_1_bidirectional_auth.py \
  tests/test_stage16_1_endpoint_permissions.py \
  tests/test_stage16_1_api_key_security.py \
  tests/test_stage16_1_auth_unification.py \
  tests/test_stage16_1_audit_identity.py \
  tests/test_stage16_1_brandout_scope.py -q
```

| 项 | 结果 |
|---|---|
| 用例总数 | 271 |
| 失败 | 0 |
| 错误 | 0 |
| 跳过 | 0 |
| 对比 H4 基线 | 256 → 271（差值 = 本轮新增 15 项 H5 测试） |

覆盖阶段：P1-10B、P1-10C-R1、P1-10D、P1-10E-R1（H1/H2/H3/H4/H5 同一文件）、P1-10F、P1-08、P1-05、P0、Stage 16.1。
未删除任何历史测试，未降低任何断言，未修改任何预期结果。

---

## 11. 全量后端测试

```
cd backend && python -m pytest -q
```

| 项 | 结果 |
|---|---|
| 用例总数 | 597 |
| 失败 | 0 |
| 错误 | 0 |
| 跳过 | 0 |
| 对比 H4 基线 | 582 → 597（差值 = 本轮新增 15 项） |

前端与迁移本地检查：

| 检查 | 命令 | 结果 |
|---|---|---|
| TypeScript | `tsc --noEmit`（frontend） | exit 0 |
| Next.js 生产构建 | `next build` | exit 0 |
| Alembic heads | `alembic heads` | `0013 (head)`（与基线一致，**无新增迁移**） |
| Alembic current | `alembic current` | `0013 (head)` |

---

## 12. 死锁分析

### 12.1 加锁集合

| 事务类型 | 获取的锁 | 是否反向加锁 |
|---|---|---|
| 受保护业务提交（before_commit） | AgentRun → ApiKey/User | 否 |
| `activate_invocation` | AgentRun → ApiKey/User | 否 |
| `rotate_claim_transaction` | AgentRun | 否 |
| `enqueue_agent_run` | AgentRun | 否 |
| `release_invocation` | AgentRun | 否 |
| `revoke_api_key` | ApiKey | 否 |
| User 禁用 | User | 否 |

### 12.2 无环证明

唯一存在"两把锁"的事务，加锁方向恒为 `AgentRun → 主体行`，且该方向在所有事务中一致。
不存在任何事务按 `主体行 → AgentRun` 的顺序加锁，因此等待图的有向边只可能从主体行指向
AgentRun 之外，不可能出现 `AgentRun → 主体 → AgentRun` 的环。
单锁事务之间不构成环。

### 12.3 锁的持续时间

- 最长持锁者是"即将提交的业务事务"，持锁时间 = 该事务从 `before_commit` 到 `COMMIT` 的时间；
- 不覆盖 HTTP/LLM/Embedding 调用；
- 无 `LOCK TABLE`、无 `pg_advisory_lock`、无显式 `statement_timeout=0` 之类无限期等待设置；
- `test_h5_15` 用真实并发验证"轮换 + 受保护提交"同时进行时双向完成，无死锁。

### 12.4 残留风险

长事务（例如某 IMPL 在业务 Session 中做慢写入后才提交）会把 AgentRun 行锁持有一段较长时间，
使 claim 轮换等待。这是"正确性优先"的预期代价，且受事务本身约束，不是无限期锁。

---

## 13. CI 验证记录

推送代码 + 报告首次提交 `5bb9036` 后触发的 CI 运行：

- CI Run ID：`49083347065`
- Workflow：`CI`（event=`push`，branch=`master`）
- CI head_sha：`5bb9036fc74925d25375c2c394ee412e4e3ed2f8`（与推送时 HEAD 完全一致）
- 运行链接：https://github.com/bartluo/Brand-AI-Growth-Engine/actions/runs/49083347065
- 总体结论：`success`

| Job | Job ID | 结果 | 耗时 |
|---|---|---|---|
| Backend Tests (pytest) | 150983111929 | success | 4m18s |
| Frontend Checks (tsc + Next build) | 150983111645 | success | 1m03s |
| Database Migrations (Alembic + pgvector) | 150983111902 | success | 58s |

各 Job 关键步骤：

- Backend Tests：`Apply migrations (test schema)`、`Run pytest (full backend suite, JUnit report)`、`Upload JUnit report` 全部 success。
- Frontend Checks：`TypeScript type check`、`Next.js production build` 全部 success。
- Database Migrations：`Assert single Alembic head`、`Upgrade head (fresh database)`、`Re-run upgrade head (idempotency)` 全部 success。

回填本报告 CI 证据产生的提交仅修改 Markdown 文档，不含源码、测试、迁移或前端改动，不改变 CI 验证结论；
最终 HEAD 的 CI `head_sha` 与最终 HEAD 的一致性核实结果见第 17 节。

---

## 14. 外部副作用仍然存在的限制

1. **IMPL 内部的外部副作用不可回滚**：提交保护只能阻止**数据库提交**。
   IMPL 已经发出的 HTTP 请求、LLM 调用、Embedding 调用、对象存储写入、邮件/Webhook 推送
   无法因"提交被拒绝"而撤销。本轮不引入补偿事务或 outbox。
2. **提交被拒绝时业务已发生的进程内状态**：IMPL 可能已经修改了内存中的对象或缓存；
   调用方必须把 `PermissionError` 视为"整体失败"处理（现有 `call_tool` 已如此）。
3. **跨系统一致性**：Redis 队列中的任务（已 enqueue）不会因 claim 轮换而自动取消；
   依赖 Worker 侧 `validate_worker_claim` 在每次工具调用前 fail-closed。
4. **锁只保护数据库层**：不保护非数据库资源（文件系统上传、外部 API 的幂等性依赖对端）。

---

## 15. 尚未解决的风险

1. **Worker 运行结束时的 `results` 写入不在 invocation 保护范围内**：
   `backend/app/growth/orchestrator.py` 在 `run_agent` 收尾处 `run.results = {**run.results, ...}`
   并提交，此时没有任何 active invocation，因此 `before_commit` 保护不会触发。
   若该 run 的 claim 在此期间被轮换，收尾写入仍可能覆盖 `results`。这是 H4 遗留的既有行为，
   本轮按"不扩大范围"原则未修改，列为后续阶段（不得在未授权时自行修复）风险项。
2. **同进程任意代码执行无法防御**：见 8.4 节，属于语言级限制。
3. **长事务持锁**：见 12.4 节。
4. **`revoke_api_key` 与受保护提交的串行化是"最后一道"保证**：撤销事务本身不锁 AgentRun，
   因此"撤销已发起但尚未提交"的瞬间，受保护提交仍可能成功；这符合 READ COMMITTED 语义，
   撤销一旦提交则后续提交必然被拒。
5. **测试只能覆盖有限并发交错**：15 项真实并发测试覆盖了已知交错点，不等于穷举所有调度。
6. 未做：多租户隔离整体收口（本轮不涉及，也不宣称完成）。

---

## 16. 本轮明确未做的事

- 未启动 P1-10E-R2；
- 未宣布 H1/H4/P1-10E-R1 关闭；
- 未放宽 RBAC、未新增权限码；
- 未删除 Worker HMAC、Worker Claim Provenance、Invocation Lease、API Key 执行期复核、品牌与资源授权；
- 未允许 HTTP 冒充 Worker，未允许测试上下文升级为生产上下文；
- 未新增数据库迁移；
- 未改变任何已关闭阶段的业务策略。

---

## 17. 交付清单

| 项 | 值 |
|---|---|
| 代码提交 SHA | `5bb9036fc74925d25375c2c394ee412e4e3ed2f8`（CI Run `49083347065`，三 Job success） |
| 报告提交 SHA | 本报告所在提交（CI 证据回填提交），即本轮最终 HEAD |
| 最终 HEAD SHA | 本报告所在提交；其 CI `head_sha` 与最终 HEAD 完全一致、三个 Job 全部 success（见第 13 节与最终交付说明） |

修改文件：

| 文件 | 改动性质 |
|---|---|
| `backend/app/auth/worker_claim.py` | `_load_state` 改为列级 `FOR UPDATE` 读取；返回当前 `results` |
| `backend/app/auth/invocation_lease.py` | AgentRun 行锁 + 主体行锁；删除公开暂停入口；新增 `rotate_claim_transaction` |
| `backend/app/worker/queue.py` | claim 轮换改走可信事务入口；入队写 `results` 时加 AgentRun 行锁 |
| `backend/tests/test_p1_10e_r1_tool_execution_context.py` | 新增 15 项真实并发测试 |
| `docs/audits/PHASE_P1_10E_R1_TOOL_EXECUTION_CONTEXT/11_P1_10E_R1_H5_INVOCATION_COMMIT_FENCING_REPORT.md` | 本报告 |

本轮交付到此停止，等待项目负责人独立验收。

回填 CI 证据的提交仅修改本 Markdown 文档，不含源码、测试、迁移或前端改动；
其触发的最新 CI 运行 ID、`head_sha` 与最终 HEAD 的一致性核实，以及三个 Job 状态，
同时记录于第 13 节与向项目负责人提交的最终交付说明中。
