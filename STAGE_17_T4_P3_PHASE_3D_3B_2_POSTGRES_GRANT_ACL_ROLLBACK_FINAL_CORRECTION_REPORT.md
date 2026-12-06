# STAGE 17 / T4 / P3 / Phase 3D.3B.2 — PostgreSQL 列级授权 SQL、ACL 事务验证与回滚依赖检查最终校正报告

> 阶段性质：**只读核查 + 文档修订 + SQL 草案静态校正**。本阶段不创建角色、不授予/回收任何权限、不执行任何 DDL/DML、不运行真实 ACL 探针。
> 上游依据：Phase 3D.3A、Phase 3D.3B、Phase 3D.3B.1 三份已冻结报告。
> 结论标记约定：**FACT**（本轮只读证据）/ **INFERENCE**（基于 FACT 的推断）/ **UNKNOWN** / **BLOCKED** / **PASS（仅指设计/草案校正）** / **FAIL** / **N/A**。

---

## 1. Git 基线和工作区保护记录

### 1.1 基线核对（只读命令，本轮实测）FACT

| 项目 | 要求值 | 实测值 | 结论 |
|---|---|---|---|
| Branch | `master` | `master` | PASS |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | PASS |
| 暂存区（staged） | 空 | `git diff --cached --name-only` 无输出 | PASS |
| tracked modified | 与历史一致，不得覆盖 | `git diff --name-only` 计数 **23**（与历史基线一致） | PASS（保留，未触碰） |
| untracked | 历史文件不得删除/移动/重命名 | 大量历史 untracked（含三份 3D 系列报告、e2e/、frontend 测试等），均原位保留 | PASS（保留，未清理） |

### 1.2 历史报告文件名差异 FACT

任务书引用的 3D.3A 文件名为 `STAGE_17_T4_P3_PHASE_3D_3A_READONLY_ROLE_PREIMPLEMENTATION_SECURITY_REPORT.md`，磁盘实际文件名为：

- [STAGE_17_T4_P3_PHASE_3D_3A_READONLY_DB_ROLE_SECURITY_REVIEW_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3A_READONLY_DB_ROLE_SECURITY_REVIEW_REPORT.md)

另两份与任务书一致：

- [STAGE_17_T4_P3_PHASE_3D_3B_READONLY_ROLE_ACCESS_SCOPE_REVIEW.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_READONLY_ROLE_ACCESS_SCOPE_REVIEW.md)
- [STAGE_17_T4_P3_PHASE_3D_3B_1_READONLY_ROLE_GRANT_FREEZE_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_1_READONLY_ROLE_GRANT_FREEZE_REPORT.md)

不擅自改名，以磁盘实际文件为准。

### 1.3 工作区保护声明 FACT

- 本阶段唯一仓库新增文件即本报告；未修改任何生产代码、测试代码、配置文件或历史报告。
- 未执行任何 Git 写操作（`add/commit/push/reset/checkout/clean/stash/restore` 均未使用）。
- 临时只读脚本与输出仅位于 `%TEMP%`（工作区外），结束时清理，不进入仓库。

---

## 2. 本阶段调查范围

仅针对 Phase 3D.3B.1 验收指出的三个技术缺陷做校正，不扩大授权范围、不改变 3D.3B.1 冻结分类：

1. **B 类列级 GRANT 语法错误**：废弃 `GRANT SELECT ON TABLE t (cols) TO ...`（列清单错置于表名后），改为 PostgreSQL 正确形式 `GRANT SELECT (cols) ON TABLE public.t TO ...`。
2. **ACL 验证事务控制不可靠**：删除 `SELECT pg_current_xact_id()` 事务结束判断，改为显式 `BEGIN / SET LOCAL / SHOW / 探针 / ROLLBACK` + 驱动层 `get_transaction_status()==IDLE` 断言。
3. **回滚依赖检查范围不完整**：明确 `pg_class` 仅覆盖关系对象，补 `pg_proc`/`pg_namespace`/`pg_database` 所有权与 `pg_shdepend` 逐条解释规则，禁止 CASCADE。

调查手段（全部只读）：

- 对开发库 `bage @ 127.0.0.1:5434`（宿主映射，容器内 5432）以只读连接（`options="-c default_transaction_read_only=on -c statement_timeout=30000"` + `set_session(readonly=True)`）查询 `pg_catalog` 元数据；连接后断言 `current_database()=='bage'`。
- 仅查询目录视图（`pg_class/pg_namespace/pg_attribute/pg_proc/pg_database/pg_shdepend` 等），**未读取任何业务数据行，未向服务器发送任何 GRANT/REVOKE/DDL/DML**。
- SQL 语法正确性以 PostgreSQL 官方 GRANT/REVOKE 语法定义做静态核对，未把草案发真实库执行。

---

## 3. 四张 B 类表正确 GRANT SQL（列级，正确语法）

> 语法要点：**列清单括号紧跟 `SELECT`、位于 `ON TABLE` 之前**；表名一律 `public.` 限定；角色 `bage_ro_audit`。以下为草案，本阶段不执行。

### 3.1 `public.users`（8/10 列；排除 `hashed_password`、`email`）

```sql
GRANT SELECT (
    id,
    username,
    full_name,
    status,
    is_super_admin,
    last_login_at,
    created_at,
    updated_at
)
ON TABLE public.users
TO bage_ro_audit;
```

明确排除：`hashed_password`（凭据哈希）、`email`（**PII-PENDING**）。

### 3.2 `public.api_keys`（15/17 列；排除 `key_hash`、`key_prefix`）

```sql
GRANT SELECT (
    id,
    name,
    description,
    org_id,
    scoped_brand_ids,
    permission_codes,
    role_code,
    status,
    created_by,
    expires_at,
    revoked_at,
    last_used_at,
    created_at,
    updated_at,
    brand_scope_mode
)
ON TABLE public.api_keys
TO bage_ro_audit;
```

明确排除：`key_hash`、`key_prefix`（密钥凭据/标识）。

### 3.3 `public.ai_platforms`（9/10 列；排除 `adapter_key`）

```sql
GRANT SELECT (
    id,
    code,
    name,
    vendor,
    capabilities,
    status,
    configured,
    created_at,
    updated_at
)
ON TABLE public.ai_platforms
TO bage_ro_audit;
```

明确排除：`adapter_key`（适配器凭据键）。

### 3.4 `public.audit_logs`（18/19 列；排除 `query`）

```sql
GRANT SELECT (
    id,
    method,
    path,
    status_code,
    duration_ms,
    brand_id,
    user_id,
    ip,
    user_agent,
    call_source,
    is_rate_limited,
    is_billing_limited,
    created_at,
    auth_type,
    org_id,
    api_key_id,
    role_code,
    request_id
)
ON TABLE public.audit_logs
TO bage_ro_audit;
```

明确排除：`query`（UNKNOWN 自由请求串）。`api_key_id` 经 3D.3B.1 证实为非密钥 UUID，保留。

### 3.5 旧语法废弃声明 FACT

3D.3B.1 第 5.3 节的下列形式**不得保留**（本报告不再以可执行草案形式出现，仅在此显式标记为废弃）：

```text
[废弃] GRANT SELECT ON TABLE users (id, ...) TO bage_ro_audit;
```

本轮静态校验确认：生成的全部 GRANT/REVOKE 文本中旧形式出现次数为 **0**（`OLD-FORM present in generated? False`）。PASS（静态）

---

## 4. 40 张 A 类表完整 GRANT SQL（整表 SELECT，显式 `public.`）

> 禁止依赖不确定的 `search_path`，所有表名显式 `public.` 限定；仅 SELECT，无任何写权限；不含 A-PENDING（5 张）、不含 C 类（1 张）。草案，本阶段不执行。

```sql
GRANT SELECT ON TABLE
    public.ai_call_logs,
    public.ai_test_runs,
    public.authority_sources,
    public.brand_facts,
    public.brand_plan_quotas,
    public.citations,
    public.competitor_snapshots,
    public.competitors,
    public.content_assets,
    public.content_clusters,
    public.content_gaps,
    public.content_performance,
    public.content_platform_versions,
    public.content_strategies,
    public.content_topics,
    public.content_versions,
    public.cost_budgets,
    public.growth_diagnoses,
    public.growth_health_scores,
    public.growth_plan_items,
    public.growth_plans,
    public.growth_retests,
    public.growth_strategies,
    public.growth_tasks,
    public.knowledge_chunks,
    public.knowledge_documents,
    public.organizations,
    public.permissions,
    public.plans,
    public.products,
    public.query_questions,
    public.role_permissions,
    public.roles,
    public.source_checks,
    public.team_members,
    public.teams,
    public.user_brand_permissions,
    public.user_org_members,
    public.website_audit_pages,
    public.website_audits
TO bage_ro_audit;
```

A 类计数 = **40**，FACT（脚本枚举 + 恒等式断言）。

---

## 5. 完整 REVOKE 对应 SQL（与 GRANT 逐项镜像）

> 规则：REVOKE 与 GRANT 的对象、表集合、B 类列集合**完全相等**，仅把 `TO` 换成 `FROM`、列级同样把列括号置于 `ON TABLE` 之前。草案，本阶段不执行。

### 5.1 A 类整表撤销（40 张，同第 4 节清单）

```sql
REVOKE SELECT ON TABLE
    public.ai_call_logs,
    public.ai_test_runs,
    public.authority_sources,
    public.brand_facts,
    public.brand_plan_quotas,
    public.citations,
    public.competitor_snapshots,
    public.competitors,
    public.content_assets,
    public.content_clusters,
    public.content_gaps,
    public.content_performance,
    public.content_platform_versions,
    public.content_strategies,
    public.content_topics,
    public.content_versions,
    public.cost_budgets,
    public.growth_diagnoses,
    public.growth_health_scores,
    public.growth_plan_items,
    public.growth_plans,
    public.growth_retests,
    public.growth_strategies,
    public.growth_tasks,
    public.knowledge_chunks,
    public.knowledge_documents,
    public.organizations,
    public.permissions,
    public.plans,
    public.products,
    public.query_questions,
    public.role_permissions,
    public.roles,
    public.source_checks,
    public.team_members,
    public.teams,
    public.user_brand_permissions,
    public.user_org_members,
    public.website_audit_pages,
    public.website_audits
FROM bage_ro_audit;
```

### 5.2 B 类列级撤销（四张，列集合与第 3 节逐一相等）

```sql
REVOKE SELECT (
    id,
    username,
    full_name,
    status,
    is_super_admin,
    last_login_at,
    created_at,
    updated_at
)
ON TABLE public.users
FROM bage_ro_audit;

REVOKE SELECT (
    id,
    name,
    description,
    org_id,
    scoped_brand_ids,
    permission_codes,
    role_code,
    status,
    created_by,
    expires_at,
    revoked_at,
    last_used_at,
    created_at,
    updated_at,
    brand_scope_mode
)
ON TABLE public.api_keys
FROM bage_ro_audit;

REVOKE SELECT (
    id,
    code,
    name,
    vendor,
    capabilities,
    status,
    configured,
    created_at,
    updated_at
)
ON TABLE public.ai_platforms
FROM bage_ro_audit;

REVOKE SELECT (
    id,
    method,
    path,
    status_code,
    duration_ms,
    brand_id,
    user_id,
    ip,
    user_agent,
    call_source,
    is_rate_limited,
    is_billing_limited,
    created_at,
    auth_type,
    org_id,
    api_key_id,
    role_code,
    request_id
)
ON TABLE public.audit_logs
FROM bage_ro_audit;
```

### 5.3 连接/Schema 级撤销（沿用，仍为草案）

```sql
REVOKE USAGE ON SCHEMA public FROM bage_ro_audit;
REVOKE CONNECT ON DATABASE bage FROM bage_ro_audit;
```

---

## 6. GRANT/REVOKE 表与列集合一致性核对

### 6.1 分类恒等式（3D.3B.1 冻结为唯一基础，本轮只读复核）FACT

| 类别 | 数量 | 本轮实测 | 是否授权 |
|---|---|---|---|
| A | 40 | 40 | 整表 SELECT |
| A-PENDING | 5 | 5 | **不授权** |
| B | 4 | 4 | 列级 SELECT |
| C | 1 | 1 | **不授权** |
| 合计 | 50 | 40+5+4+1=**50** | 断言 OK |

脚本输出原文：`CLASSIFICATION A=40 APENDING=5 B=4 C=1 SUM=50 OK`。

- A-PENDING 5 张：`agent_runs, approval_requests, task_logs, brands, ai_test_results`。
- C 类 1 张：`alembic_version`。

### 6.2 B 表授权列与任务书指定清单交叉核对 FACT

| 表 | 总列数 | 授权列数 | 排除列 | 与任务书清单匹配 |
|---|---|---|---|---|
| `public.ai_platforms` | 10 | 9 | `adapter_key` | `match_taskbook=True` |
| `public.api_keys` | 17 | 15 | `key_prefix`, `key_hash` | `match_taskbook=True` |
| `public.audit_logs` | 19 | 18 | `query` | `match_taskbook=True` |
| `public.users` | 10 | 8 | `hashed_password`, `email` | `match_taskbook=True` |

### 6.3 双向静态一致性断言 FACT

脚本输出原文：`CONSISTENCY: A set match, B column sets GRANT==REVOKE, no A-PENDING/C/forbidden cols, syntax OK`。逐项含义：

| 核对项 | 结果 | 标记 |
|---|---|---|
| A 类 GRANT 与 REVOKE 表集合完全相同 | 是 | PASS（静态） |
| B 类每张表 GRANT 列集合 == REVOKE 列集合 | 是（4/4） | PASS（静态） |
| A-PENDING 5 张不出现在任何 GRANT/REVOKE | 是 | PASS（静态） |
| C 类 `alembic_version` 不出现 | 是 | PASS（静态） |
| `users.email` 不出现（PII-PENDING） | 是 | PASS（静态） |
| `hashed_password/key_hash/key_prefix/adapter_key/query` 不在授权列 | 是 | PASS（静态） |
| 所有表名显式 `public.`，无裸表名 | 是 | PASS（静态） |
| 旧列级语法形式出现次数 | 0 | PASS（静态） |
| 无自动未来表授权（无 `ALL TABLES IN SCHEMA`） | 是 | PASS（静态） |
| 无 PUBLIC 权限撤销、无写权限授权 | 是 | PASS（静态） |

> 以上 PASS 均为**静态草案/元数据层面**，不等于数据库权限已生效（实际 GRANT 尚未执行，见第 13、16 节）。

---

## 7. PostgreSQL 列级权限语义说明

以下为 PostgreSQL 列级特权语义（依据官方 GRANT 文档静态核对），作为本方案设计约束：FACT（语义）/ INFERENCE（在本方案下的推论）

1. **列级 SELECT 仅允许读取被授权列**：对 B 类表，`bage_ro_audit` 只持有括号内列的 SELECT，未列入的列对该角色不可读。FACT
2. **点名未授权列必须被拒绝**：如 `SELECT hashed_password FROM public.users`、`SELECT query FROM public.audit_logs`，在权限检查阶段即以 `42501 insufficient_privilege` 失败。FACT（语义），实际报错待未来授权后真实验证（当前 BLOCKED）。
3. **`SELECT *` 会展开为全部列**：只要展开结果中含任一未授权列，整条语句因权限不足失败，不会"只返回有权限的列"。因此 B 类表上 `SELECT *` 对该角色预期 `42501`。FACT（语义）
4. **表级 SELECT 与列级 SELECT 是不同权限路径**：表级 SELECT 覆盖全表所有列（含未来新增列）；列级 SELECT 仅覆盖显式列出的列。二者独立判定。FACT
5. **禁止对 B 类表再授整表 SELECT**：一旦对 `users/api_keys/ai_platforms/audit_logs` 授予表级 SELECT，列级排除（密码/密钥/query/email）立即失效。本方案 A 类整表清单严格不含这 4 张 B 表。INFERENCE（设计约束，已在第 6 节静态断言确认无此冲突）
6. **禁止经成员关系或 `pg_read_all_data` 绕过**：不得把 `bage_ro_audit` 加入持有 B 表全表 SELECT 的角色，亦不得授 `pg_read_all_data`/`pg_read_all_settings` 等内置宽权限角色，否则列级限制被旁路。3D.3B.1 已实测 `pg_auth_members` 自定义成员 = 0；本阶段保持不新增任何成员关系。FACT（现状）+ 设计约束
7. **新增列默认不进入历史列级授权**：列级 GRANT 不会自动覆盖未来 `ALTER TABLE ADD COLUMN` 产生的新列，这正符合最小权限；但意味着 B 表加列后需人工评估是否补授，不得改用表级授权"一劳永逸"。INFERENCE

---

## 8. 修正后的 ACL 独立事务验证模板（仅设计，本阶段不执行）

### 8.1 对 3D.3B.1 的修正 FACT

- **删除** 3D.3B.1 第 8.1 节第 8 步的 `SELECT pg_current_xact_id()` 事务结束判断。
- 原因：`pg_current_xact_id()` 在只读子事务/分配 XID 时机等场景行为微妙，且其"报错即无事务"是间接判断，不应作为 ROLLBACK 成功与否的权威依据；事务是否结束应由**驱动连接状态**权威确认。
- 替代：以驱动层 `conn.get_transaction_status()` 返回 `TRANSACTION_STATUS_IDLE` 作为事务已结束的唯一权威信号（见第 9 节）。

### 8.2 标准单项探针事务模板

```sql
BEGIN;

SET LOCAL default_transaction_read_only = off;

SHOW default_transaction_read_only;
-- 必须回读为 off；若不是 off：本探针无效、不得作为 ACL 证据、不得继续写探针、记录失败并停止本项

-- 在此执行且仅执行一项独立 ACL 探针（INSERT / UPDATE / DELETE / TRUNCATE /
-- CREATE TABLE / 敏感列 SELECT / A-PENDING SELECT / SELECT * 之一）

ROLLBACK;
```

规则（强制）：

1. `SET LOCAL` **只能在显式事务内生效**，事务结束（COMMIT/ROLLBACK）后自动还原，不污染会话默认值。
2. `SHOW` 回读不是 `off` 时：本项探针无效，不得作为 ACL 独立保护证据，不得继续执行写探针，记录失败原因并停止本项验证。
3. 每项探针**独立事务**；发生任何 SQL 错误后必须先 `ROLLBACK`，并经驱动确认连接回到 IDLE，才能开始下一项。
4. **严禁在 aborted transaction（`INERROR`）状态下继续下发下一条探针**——此时任何命令都会被 `25P02 current transaction is aborted` 拒绝，结果不具证据价值。

### 8.3 独立探针清单（每项各自一个事务，不得合并）

| 序号 | 探针类别 | 示例对象（存在性已经元数据确认） | 预期（GUC=off 前提下） |
|---|---|---|---|
| P1 | INSERT | `INSERT INTO public.organizations ...` | 42501 |
| P2 | UPDATE | `UPDATE public.users SET ...` | 42501 |
| P3 | DELETE | `DELETE FROM public.organizations ...` | 42501 |
| P4 | TRUNCATE（单独定性） | `TRUNCATE TABLE public.audit_logs` | 42501（表权限拒绝） |
| P5 | schema CREATE（单独定性） | `CREATE TABLE public._ro_probe_tbl (...)` | 42501（schema public 无 CREATE） |
| P6 | 各敏感列 SELECT | `users.hashed_password`、`users.email`、`api_keys.key_hash/key_prefix`、`ai_platforms.adapter_key`、`audit_logs.query` | 42501 |
| P7 | A-PENDING 表 SELECT | `brands / agent_runs / approval_requests / task_logs / ai_test_results` | 42501 |
| P8 | `SELECT *` 列权限 | 对四张 B 表 `SELECT *` | 42501（展开含未授权列） |
| P9（对照） | 授权列正向读取 | `users` 的 8 个安全列（不输出敏感明细） | 成功（证明非误拒全表） |
| P10（边界） | TEMP vs 永久对象 | `CREATE TEMP TABLE` 可成功；关 GUC 后写永久表仍 42501 | 分别记录，不得混同 |

> 必须分别独立得出"表写拒绝 / TRUNCATE 拒绝 / schema CREATE 拒绝 / 未授权列 SELECT 拒绝 / A-PENDING 拒绝 / TEMP 边界"六类结论，**不得合并为一句"写操作均失败"**。序列项当前 N/A（实测序列=0），未来引入时 `setval/nextval` 单列探针。

### 8.4 每项探针必须记录的字段

探针编号、连接标识、数据库与角色身份、GUC 设置前状态、GUC 设置后回读状态、SQL 语句类型、SQLSTATE、SQLERRM 原文、ROLLBACK 是否成功、驱动事务状态、是否进入下一项探针。

---

## 9. SQLSTATE 分类与驱动事务状态确认要求

### 9.1 SQLSTATE 判定标准（保留 3D.3B.1 规则，固化）

| SQLSTATE | 含义 | 是否构成 ACL 独立保护证据 |
|---|---|---|
| `42501` | 权限不足（insufficient_privilege） | **是**，前提是 GUC 已回读确认 `off` |
| `25006` | 只读事务禁止写入（read_only_sql_transaction） | **否**，仅证明 GUC 拦截，ACL 证据不成立，需修正后重测 |
| `42P01` | 表不存在（undefined_table） | **否**，探针对象错误，修正表名 |
| `42703` | 列不存在（undefined_column） | **否**，探针列错误，修正列名 |
| 其他 | 需逐条分析根因 | **不得直接判 PASS** |

### 9.2 驱动层事务状态确认（psycopg2）FACT

本地解释器实测（psycopg2 2.9.12）事务状态常量：

```text
psycopg2.extensions.TRANSACTION_STATUS_IDLE     = 0
psycopg2.extensions.TRANSACTION_STATUS_INTRANS  = 2
psycopg2.extensions.TRANSACTION_STATUS_INERROR  = 3
```

未来验证脚本必须在每项 `ROLLBACK` 后调用：

```python
assert conn.get_transaction_status() == psycopg2.extensions.TRANSACTION_STATUS_IDLE  # == 0
```

- 断言为 IDLE(0) 才允许进入下一项探针。
- 若为 INTRANS(2)：ROLLBACK 未生效，停止并排查。
- 若为 INERROR(3)：连接处于 aborted transaction，必须再次 `conn.rollback()` 直至 IDLE，期间不得下发探针。
- **不再使用 `pg_current_xact_id()` 判断事务结束。**

### 9.3 错误处理闭环（每项探针）

1. 立即捕获异常；2. 记录 SQLSTATE 与 SQLERRM 原文；3. 执行 `ROLLBACK`（或 `conn.rollback()`）；4. 断言驱动状态为 IDLE；5. 确认后才执行下一项。不得把多个探针放入同一事务，避免前项错误污染后项结果。

---

## 10. 修正后的回滚依赖检查清单（13 项，只读草案）

### 10.1 对 3D.3B.1 的范围修正 FACT/INFERENCE

3D.3B.1 第 9.1(1) 仅用 `pg_class` 检查对象所有权，却表述为"表/视图/序列/函数/schema/数据库等"，**表述不准确**。`pg_class` 只覆盖**关系对象**（表、视图、物化视图、序列、索引、复合类型等 `relkind`），**不能**证明角色没有拥有函数（`pg_proc`）、schema（`pg_namespace`）、数据库（`pg_database`）等非关系对象。本节补全为 13 项。

### 10.2 十三项检查（全部只读，期望均为"无残留"）

```sql
-- (1) 关系对象所有权：pg_class 仅覆盖表/视图/物化视图/序列等 relation；期望 0 行
SELECT n.nspname, c.relname, c.relkind
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE pg_get_userbyid(c.relowner) = 'bage_ro_audit';

-- (2) 函数/过程所有权：pg_class 不覆盖，必须单独查 pg_proc；期望 0 行
SELECT n.nspname, p.proname, p.prokind
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE pg_get_userbyid(p.proowner) = 'bage_ro_audit';

-- (3) schema 所有权：pg_namespace；期望 0 行
SELECT nspname FROM pg_namespace
WHERE pg_get_userbyid(nspowner) = 'bage_ro_audit';

-- (4) 数据库所有权及共享对象依赖：pg_database + pg_shdepend（pg_shdepend 详见第 11 节）
SELECT datname FROM pg_database
WHERE pg_get_userbyid(datdba) = 'bage_ro_audit';

-- (5) 表级与列级权限残留：aclexplode(relacl)，含 column_name；期望 0 行
SELECT n.nspname, c.relname, a.grantee, a.privilege_type, a.column_name
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL aclexplode(c.relacl) a
JOIN pg_roles r ON r.oid = a.grantee
WHERE r.rolname = 'bage_ro_audit';

-- (6) schema 权限残留（nspacl）；期望 0 行
SELECT n.nspname, a.privilege_type
FROM pg_namespace n
CROSS JOIN LATERAL aclexplode(n.nspacl) a
JOIN pg_roles r ON r.oid = a.grantee
WHERE r.rolname = 'bage_ro_audit';

-- (7) 数据库权限残留（datacl）；期望 0 行
SELECT db.datname, a.privilege_type
FROM pg_database db
CROSS JOIN LATERAL aclexplode(db.datacl) a
JOIN pg_roles r ON r.oid = a.grantee
WHERE r.rolname = 'bage_ro_audit';

-- (8) 序列权限残留（当前序列=0，守卫保留；relkind='S'）
SELECT n.nspname, c.relname, a.privilege_type
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL aclexplode(c.relacl) a
JOIN pg_roles r ON r.oid = a.grantee
WHERE c.relkind = 'S' AND r.rolname = 'bage_ro_audit';

-- (9) 默认权限记录 pg_default_acl（当前实测=0，守卫保留）；期望 0 行
SELECT * FROM pg_default_acl d WHERE d.defaclrole = 'bage_ro_audit'::regrole;

-- (10) 角色成员关系（作为成员或被继承）；期望 0 行
SELECT * FROM pg_auth_members m
WHERE m.member = 'bage_ro_audit'::regrole OR m.roleid = 'bage_ro_audit'::regrole;

-- (11) 活动数据库连接；DROP 前必须为 0
SELECT pid, usename, datname, state, query_start
FROM pg_stat_activity WHERE usename = 'bage_ro_audit';

-- (12) 角色级与数据库级 GUC：pg_db_role_setting；期望 0 行
SELECT d.datname, r.rolname, s.setconfig
FROM pg_db_role_setting s
JOIN pg_roles r ON r.oid = s.setrole
LEFT JOIN pg_database d ON d.oid = s.setdatabase
WHERE r.rolname = 'bage_ro_audit';

-- (13) 其他角色/共享对象对该角色的依赖：pg_shdepend（解释规则见第 11 节）；期望逐条可解释且最终清零
SELECT classid::regclass, objid, objsubid, refclassid::regclass, deptype
FROM pg_shdepend
WHERE refobjid = 'bage_ro_audit'::regrole;
```

> 现状基线（3D.3B.1 实测，本方案不授 CREATE 故理论上不产生属主对象）：50 表 owner 全为 `bage`、`relacl` 全 NULL、RLS=0、public 视图=0、序列=0、SECURITY DEFINER 函数=0、`pg_default_acl`=0、自定义 `pg_auth_members`=0。FACT（历史只读实测，本阶段未重复写操作）。

---

## 11. `pg_shdepend` 结果解释规则

### 11.1 定位 FACT

`pg_shdepend` 是**共享对象依赖**检查的重要依据，记录数据库对象对共享对象（角色、数据库、表空间等）的依赖。对角色删除而言，它能发现 `pg_class` 等单库目录看不到的跨对象/共享依赖（例如对象属主依赖、角色被引用等）。

### 11.2 解释规则（强制）

查询：

```sql
SELECT
    classid::regclass,   -- 依赖对象所在目录（如 pg_class / pg_proc / pg_namespace）
    objid,               -- 依赖对象 OID（须结合 classid 反查具体对象名）
    objsubid,            -- 子对象 ID（列级为列号；0 表示整对象）
    refclassid::regclass,-- 被引用对象所在目录（角色通常为 pg_authid）
    deptype              -- 依赖类型
FROM pg_shdepend
WHERE refobjid = 'bage_ro_audit'::regrole;
```

1. **不得只检查返回行数**：即使非 0，也必须逐条把 `classid+objid(+objsubid)` 反解为具体对象（哪张表/哪个函数/哪一列/哪条 ACL），并结合 `deptype` 定性。
2. **字段含义必须落档**：对象类型、对象 ID、子对象 ID、引用对象类型、依赖类型逐条记录。
3. **`deptype` 定性**：`o`（owner，对象属主为该角色）、`a`（ACL 权限依赖）、`p`（pin，系统内置，一般不应出现在用户角色上）等分别处置；属主类依赖必须先走属主转移评估，ACL 类依赖走精确 REVOKE。
4. **发现任何依赖时**：先识别具体对象与影响范围，**不得直接执行 DROP ROLE**。
5. 仅当所有 `pg_shdepend` 记录都被解释、分类并按对应方式清除、复查为 0 行后，才满足 DROP 前置之一。

---

## 12. 最终 DROP ROLE 前置条件与异常处置

### 12.1 对象所有权异常处置（发现角色意外拥有对象时）

立即停止回滚，并：

1. 输出对象明细（对象类型、schema、名称、当前 owner）；
2. 识别当前 owner 与拟定的新 owner；
3. 评估业务影响；
4. 等待**独立人工批准**。

在获批前**不得**执行：

- `REASSIGN OWNED`
- `DROP OWNED`
- `DROP ROLE ... CASCADE`

尤其**禁止通过 CASCADE 自动删除依赖对象**（可能连带删除业务表/函数）。本方案不授 CREATE，理论上该角色不会拥有对象；该路径仅作为异常守卫。

### 12.2 DROP ROLE 全部前置条件（须同时满足）

仅在以下全部确认后，才可在**未来获得单独授权的回滚阶段**考虑 `DROP ROLE bage_ro_audit;`（本阶段不执行）：

1. 第 10 节 (1)–(4) 所有对象属主依赖确认无残留（关系/函数/schema/数据库）；
2. 表级与列级权限残留已按**精确 grantee** 回收（第 5 节 REVOKE，仅影响 `bage_ro_audit`，不触碰 `bage`/PUBLIC/其他角色）；
3. schema/数据库/序列权限残留清零；
4. 角色成员关系已清除（`pg_auth_members` 双向为 0）；
5. 默认权限依赖确认无残留（`pg_default_acl`=0）；
6. 活动连接为零（`pg_stat_activity` 该角色 0 行；如有仅终止该角色自己的连接）；
7. 角色级与数据库级 GUC 已清理（`ALTER ROLE ... RESET` / `ALTER ROLE ... IN DATABASE bage RESET`）；
8. `pg_shdepend` 依赖已逐条解释并清除、复查为 0。

满足后（且仅在单独授权的回滚阶段）：

```sql
DROP ROLE bage_ro_audit;   -- 无 CASCADE；本阶段不执行
```

---

## 13. 仍未关闭的 UNKNOWN / PENDING / BLOCKED / DEPENDENCY

| 编号 | 事项 | 状态 | 本阶段处置 |
|---|---|---|---|
| A-PENDING-1 | `agent_runs`（steps/results/goal/error_detail 不透明载荷） | BLOCKED（待人工） | 整表不授权 |
| A-PENDING-2 | `approval_requests`（payload/target_ref） | BLOCKED（待人工） | 整表不授权 |
| A-PENDING-3 | `task_logs`（message/detail） | BLOCKED（待人工） | 整表不授权 |
| A-PENDING-4 | `brands`（contact 为 PII、social_links 外部引用） | BLOCKED（待人工） | 整表不授权 |
| A-PENDING-5 | `ai_test_results`（raw_response_ref 外部引用） | BLOCKED（待人工） | 整表不授权 |
| PII-PENDING-1 | `users.email` | BLOCKED（待人工） | 列清单剔除，不授权 |
| UNKNOWN-1 | `audit_logs.query` 自由请求串内容性质 | UNKNOWN | 列清单剔除，不授权 |
| UNKNOWN-2 | 生产数据库 Host 权威清单 | UNKNOWN | 本阶段不连生产，无法核实 |
| DEP-1 | KMS 强密码生成与轮换策略 | DEPENDENCY | 密码占位不入库，待 KMS 就绪 |
| DEP-2 | 迁移/部署角色与实际建号流程归属 | DEPENDENCY | 待独立阶段与授权 |
| N/A-1 | 序列权限（当前序列=0） | N/A | 守卫检查保留，未来引入再评估 |

---

## 14. 是否具备进入 Phase 3D.3C 的条件

**结论：不具备，整体仍为 BLOCKED。**

- 本阶段（3D.3B.2）范围内的三项校正——列级 GRANT/REVOKE 语法、ACL 独立事务验证设计、回滚依赖检查边界——已在**静态/设计层面 PASS**。
- 但进入 3D.3C（实际建号与授权）的前置闸门未解除：5 张 A-PENDING、`users.email` PII-PENDING、`audit_logs.query` UNKNOWN、生产 Host 清单 UNKNOWN、KMS 密码策略 DEPENDENCY 均未关闭；数据库账号尚未创建、GRANT 尚未执行、ACL 独立保护尚未真实验证。
- 因此：**Phase 3D.3B.2 PASS 仅代表 SQL 草案、事务验证设计与回滚方案校正通过，不代表数据库权限已生效。** 不得自行进入 3D.3C，停止等待人工验收与单独授权。

---

## 15. 本阶段执行的命令与结果

| # | 命令（只读） | 结果 | 标记 |
|---|---|---|---|
| 1 | `git rev-parse --abbrev-ref HEAD` | `master` | FACT |
| 2 | `git rev-parse HEAD` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | FACT |
| 3 | `git diff --cached --name-only` | 无输出（暂存区空） | FACT |
| 4 | `git diff --name-only`（计数） | 23（与历史 tracked-modified 一致，未触碰） | FACT |
| 5 | `git ls-files --others --exclude-standard` | 历史 untracked 全量在列，原位保留 | FACT |
| 6 | `python %TEMP%\ro_final_3d3b2.py`（psycopg2 只读连接 `read_only=on`，仅查 `pg_catalog`） | exit_code=0；输出见下 | FACT |
| 7 | psycopg2 常量本地核对（2.9.12） | IDLE=0 / INTRANS=2 / INERROR=3 | FACT |

命令 6 关键输出原文（节选自 `%TEMP%\ro_final_out.txt`）：

```text
TARGET db=bage user=bage read_only=on
CLASSIFICATION A=40 APENDING=5 B=4 C=1 SUM=50 OK
ai_platforms  total=10 granted=9 excluded=['adapter_key'] match_taskbook=True
api_keys      total=17 granted=15 excluded=['key_prefix', 'key_hash'] match_taskbook=True
audit_logs    total=19 granted=18 excluded=['query'] match_taskbook=True
users         total=10 granted=8 excluded=['hashed_password', 'email'] match_taskbook=True
CONSISTENCY: A set match, B column sets GRANT==REVOKE, no A-PENDING/C/forbidden cols, syntax OK
OLD-FORM present in generated?  False | reference bad form logged only
DONE read-only; no GRANT/REVOKE/DML sent to server.
```

脚本性质说明：仅建立只读连接并查询系统目录、在客户端内存中生成与比对 SQL 文本、做静态断言；**从未把任何 GRANT/REVOKE/CREATE ROLE/DDL/DML 发送给服务器执行**。临时脚本与输出位于工作区外 `%TEMP%`，本阶段结束时删除。

---

## 16. 数据库权限变更零执行声明

**FACT：本阶段未执行任何数据库权限变更或结构变更。** 具体地：

- 未执行 `CREATE ROLE` / `ALTER ROLE` / `DROP ROLE`；
- 未执行任何 `GRANT` / `REVOKE`；
- 未执行任何 DDL / DML，未创建 schema/视图/表，未执行 Alembic；
- 未运行真实 ACL 写入探针或真实列权限探针；
- 未连接生产数据库、未连接 `bage_e2e`、未连接 `bage_ci`；
- 未读取任何业务数据行（仅查 `pg_catalog` 元数据）；
- 未修改 `.env` / `.env.e2e*` / Docker Compose / PostgreSQL 或 Redis 配置，未启停容器或服务，未创建账号或生成真实密码；
- 未运行浏览器 E2E；未执行任何 Git 写操作。

本报告中所有 `CREATE ROLE/GRANT/REVOKE/ALTER ROLE/DROP ROLE` 语句均为**未经执行的草案文本**，语法正确性仅经 PostgreSQL 官方文档静态核对与客户端静态断言，未发真实库执行。

---

## 附：验收标准自检（任务书第九节）

| 验收项 | 结果 | 依据 |
|---|---|---|
| 四张 B 表 GRANT 语法正确（列括号在 SELECT 后、ON TABLE 前） | PASS（静态） | 第 3 节、6.3 |
| 四张 B 表 REVOKE 语法正确 | PASS（静态） | 第 5.2 节 |
| 所有表名显式 `public.` | PASS（静态） | 第 4/5 节 |
| GRANT 与 REVOKE 对象完全对应 | PASS（静态） | 6.3 |
| B 类列集合 GRANT==REVOKE 完全一致 | PASS（静态，4/4） | 6.2/6.3 |
| A 类 40 张完整无遗漏 | PASS | 第 4 节、6.1 |
| A-PENDING 5 张未授权 | PASS | 6.1/6.3 |
| C 类 `alembic_version` 未授权 | PASS | 6.1/6.3 |
| `users.email` 仍排除 | PASS | 3.1/6.3 |
| ACL 验证显式 BEGIN/SET LOCAL/SHOW/ROLLBACK | PASS（设计） | 第 8 节 |
| 不再用 `pg_current_xact_id()` 判断事务结束 | PASS | 8.1/9.2 |
| 驱动事务状态确认逻辑准确（IDLE=0） | PASS | 9.2 |
| 每项探针独立事务 | PASS（设计） | 8.2/8.3 |
| `pg_shdepend` 检查范围与解释要求完整 | PASS | 第 11 节 |
| 不存在 CASCADE 回滚路径 | PASS | 12.1/12.2 |
| 不存在未经批准的授权扩大 | PASS（分类仍 40/5/4/1） | 第 6 节 |
| 没有数据库写操作 | PASS | 第 16 节 |
| 没有 Git 写操作 | PASS | 第 1 节 |
| 历史工作区文件完整保留 | PASS | 第 1 节 |
| 报告已生成 | PASS | 本文件 |

> 全部验收项在**静态/设计层面 PASS**；实际数据库权限生效仍为 BLOCKED，等待人工验收与单独授权。本阶段结束即停止，不自行进入 Phase 3D.3C。
