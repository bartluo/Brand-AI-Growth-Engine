# Stage 17 / T4 / P3 / Phase 3D.3B.1
# 只读审计账号授权清单保守冻结修订报告

> 阶段性质：**只读调查 + 文档/SQL 草案/测试方案修订**。本阶段未执行任何 `CREATE ROLE / ALTER ROLE / DROP ROLE / GRANT / REVOKE`，未创建/修改/删除任何数据库对象，未执行任何 DML/真实写入探针，未运行 Alembic，未创建脱敏视图或 schema，未修改 `.env`/`.env.e2e*`/Docker Compose/任何配置，未启停容器或服务，未连接生产/`bage_e2e`/`bage_ci`，未读取任何业务行，未执行任何 Git 写操作。
> 唯一被连接目标：开发库 `bage @ 127.0.0.1:5434`，全程强制只读会话（`default_transaction_read_only=on`、`statement_timeout=30s`、`set_session(readonly=True)`），且仅查询 `pg_catalog`/`information_schema` 元数据。
> 结论标签：**FACT**（本轮实际查询/文件/命令证据）、**INFERENCE**（由事实推导）、**UNKNOWN/PENDING**（无法证明或待人工批准）、**BLOCKED**（被禁止或缺条件）、**PASS/FAIL/N/A**。
> 本阶段为**文档级修订**，所有"通过"均指**设计/文档通过**，不代表账号已创建或数据库 ACL 已运行验证（见第 11、13 节）。

---

## 1. Git 基线与工作区保护记录

### 1.1 基线核对（任务书第二节，本轮实测，FACT）

| 项 | 期望 | 本轮实测 | 标签 |
|---|---|---|---|
| Branch | `master` | `master` | FACT |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | FACT |
| staged changes | 空 | `git diff --cached --name-only` 无输出 | FACT |
| tracked modified | 保留 | `git status --short` 中 tracked-modified 计数 = **23**，与历史一致 | FACT |
| untracked | 保留 | `e2e/`、`docker-compose.e2e.yml`、`.env.e2e.example`、3D.3A/3D.3B 报告等历史 untracked 原样存在 | FACT |
| 3D.3B 报告 | 不覆盖 | 仅只读核对存在性 `True`，未修改 | FACT |

### 1.2 工作区保护声明（PASS）

- 未执行任何 Git 写操作（无 add/commit/push/reset/checkout/clean/stash/restore）。FACT
- 未覆盖、删除、重命名、清理或恢复任何历史文件；历史 23 个 tracked-modified 与全部 untracked 原样保留。FACT
- 仓库内本阶段**仅新增本报告 1 个文件**；只读脚本位于系统 TEMP（`%TEMP%\ro_freeze_3d3b1.py`），**不入库**，结束后删除。FACT
- 未修改生产代码、测试代码、配置文件，也未修改 3D.3A/3D.3B 历史报告（本报告为独立新增）。FACT

---

## 2. 本阶段调查范围与只读证据

### 2.1 调查边界（FACT）

- 仅复核与本阶段修订直接相关的元数据：表清单与属主/ACL/RLS/持久化、视图与序列计数、待确认表与排除列的**存在性与类型**（不取值）。
- 不重复全量转储，不读取任何业务行（未对任何表执行返回行数据的查询，仅查 `pg_class/pg_namespace/pg_attribute`）。
- 对不透明 `jsonb/text` 载荷，沿用 3D.3B 已核对的 ORM 设计用途作为背景，但**不再据字段名称推断"绝对安全"**；凡不能证明安全者一律按"未知默认拒绝"降级（见第 3、4 节）。

### 2.2 本轮只读连接与复核结果（FACT，来自 TEMP 脚本实测）

| 检查项 | 本轮实测 | 判定 |
|---|---|---|
| 连接目标 | `current_database()=bage`、端口断言 5434、`current_user=bage`、`read_only=on`、`statement_timeout=30s` | 开发库只读会话 PASS |
| 业务表数 | `TABLE_COUNT=50` | 与基线一致 FACT |
| 属主 | `owners=['bage']`（单一属主） | FACT |
| 表 ACL | `relacl_null_all=True`（50 表 relacl 全 NULL，无既有显式授权） | FACT |
| RLS | `rls_on=[]`（无表启用 RLS） | FACT |
| 持久化 | `permanent_all=True`（全为永久表） | FACT |
| public 视图/物化视图 | `views_in_public=0` | FACT |
| public 序列 | `sequences=0` | FACT |

待确认/排除列存在性（仅元数据，`missing=[]` 表示列真实存在）：

| 表 | 复核列 | 实测 | 表列总数 |
|---|---|---|---|
| `agent_runs` | steps, results, goal, error_detail | 全部存在 | 12 |
| `approval_requests` | payload, target_ref | 全部存在 | 12 |
| `task_logs` | message, detail | 全部存在 | 8 |
| `brands` | contact, social_links | 全部存在 | 20 |
| `ai_test_results` | raw_response_ref | 存在 | 27 |
| `users` | email, hashed_password | 全部存在 | 10 |
| `api_keys` | key_hash, key_prefix | 全部存在 | 17 |
| `ai_platforms` | adapter_key | 存在 | 10 |
| `audit_logs` | query | 存在 | 19 |

---

## 3. A / B / C / A-PENDING 分类清单（保守冻结）

### 3.1 分类口径（本阶段冻结）

- **A（已批准整表读）**：无凭据/密钥/口令列，且无任何未确认的不透明自由载荷或 PII 观察项。授权方式为显式表名 `GRANT SELECT`。
- **A-PENDING（待人工确认，不进入 GRANT）**：含未确认是否承载敏感信息的不透明自由载荷/外部引用/个人联系信息。在独立人工确认前**整表不授权**；确认安全后才允许重新归类（整表或改列级/视图）。
- **B（列级授权）**：普通列与敏感/未知列并存，仅对明确安全的列做列级 SELECT；敏感与 PII-PENDING 列排除。
- **C（默认禁止）**：无审计必要性的内部表，不生成任何 GRANT。
- 硬规则：未知默认拒绝；不以字段名（含 `ref`）自动判安全；不读行业务自证。

### 3.2 数量冻结与恒等式（FACT，脚本断言）

```text
A = 40   A-PENDING = 5   B = 4   C = 1
A + A-PENDING + B + C = 40 + 5 + 4 + 1 = 50  （= 实测业务表数，断言通过）
```

相对 3D.3B（A=45 / B=4 / C=1）的**分类调整与原因**（不只是改数字）：

| 表 | 3D.3B 归类 | 3D.3B.1 归类 | 变更原因 |
|---|---|---|---|
| `agent_runs` | A | **A-PENDING** | `steps/results/goal/error_detail` 不透明载荷未确认（任务书 3.1 强制） |
| `approval_requests` | A | **A-PENDING** | `payload/target_ref` 未确认（任务书 3.1 强制） |
| `task_logs` | A | **A-PENDING** | `message/detail` 未确认（任务书 3.1 强制） |
| `brands` | A | **A-PENDING** | `contact`（个人/企业联系信息，PII 观察）、`social_links` 外部引用未确认（任务书 3.3"无法证明安全则暂不授权"） |
| `ai_test_results` | A | **A-PENDING** | `raw_response_ref` 外部/原始响应引用，不能因含 `ref` 判安全（任务书 3.3） |
| `users.email` | B 内授权列 | **PII-PENDING（从列清单剔除）** | PII 访问口径未经人工批准（任务书 3.2） |

### 3.3 A 类：已批准整表读取（40 张，FACT 元数据 + INFERENCE 用途）

`ai_call_logs, ai_test_runs, authority_sources, brand_facts, brand_plan_quotas, citations, competitor_snapshots, competitors, content_assets, content_clusters, content_gaps, content_performance, content_platform_versions, content_strategies, content_topics, content_versions, cost_budgets, growth_diagnoses, growth_health_scores, growth_plan_items, growth_plans, growth_retests, growth_strategies, growth_tasks, knowledge_chunks, knowledge_documents, organizations, permissions, plans, products, query_questions, role_permissions, roles, source_checks, team_members, teams, user_brand_permissions, user_org_members, website_audit_pages, website_audits`

- 这 40 张表名称扫描无凭据级列，且不含本阶段登记的未确认自由载荷/PII 观察项。INFERENCE
- 授权方式统一为第 5 节**显式表名清单**，不使用 `ALL TABLES`。

### 3.4 A-PENDING：待人工确认，当前整表不授权（5 张）

| 表 | 待确认字段（类型见 3D.3B 清单） | 未知风险 | 当前授权 | 解除条件 |
|---|---|---|---|---|
| `agent_runs` | `steps jsonb`、`results jsonb`、`goal text`、`error_detail text` | Agent 编排可能写入业务输入/外部返回，未证实无凭据 | 无 GRANT | 受控/脱敏抽样确认无凭据后，人工裁定整表或列级 |
| `approval_requests` | `payload jsonb`、`target_ref` | 审批动作载荷/目标引用可能含敏感动作参数 | 无 GRANT | 同上 |
| `task_logs` | `message text`、`detail jsonb` | 任务日志自由文本可能泄漏内部细节/凭据 | 无 GRANT | 同上 |
| `brands` | `contact jsonb`（个人/企业联系信息）、`social_links jsonb`（外部账号引用） | 联系信息属 PII；社交链接可能含外部账号标识 | 无 GRANT | 区分业务引用/PII/外部凭据后，人工裁定整表或仅列级（排除 contact/social_links） |
| `ai_test_results` | `raw_response_ref text` | 原始模型响应的外部引用，可能间接含敏感输出 | 无 GRANT | 核实引用落点与内容性质后人工裁定 |

> 备选（供人工决策，本阶段不实施）：若仅个别列敏感，可改列级 GRANT 排除该列，使表的其余安全列可读；但在确认前一律按整表不授权处理。

### 3.5 B 类：列级授权（4 张；本阶段 users 收紧为 8/10 列）

| 表 | 排除列 | 本阶段授权列数 | 变化 |
|---|---|---|---|
| `users` | `hashed_password`（凭据）、`email`（**PII-PENDING**） | **8/10** | 较 3D.3B（9/10）再剔除 email |
| `api_keys` | `key_hash`、`key_prefix` | 15/17 | 不变 |
| `ai_platforms` | `adapter_key` | 9/10 | 不变 |
| `audit_logs` | `query`（UNKNOWN 自由请求串） | 18/19 | 不变（`api_key_id` 经证为非密钥 UUID，保留） |

### 3.6 C 类：禁止授权（1 张）

- `alembic_version`：Alembic 迁移版本指针，无业务审计必要性，**不生成任何 GRANT**；结构审计经 `pg_catalog` 元数据即可完成。

---

## 4. 每张待确认表/字段的原因与 PII-PENDING 记录

### 4.1 PII-PENDING 字段（任务书 3.2，明确记录）

| 字段 | 状态 | 本阶段处置 | 重新纳入条件 |
|---|---|---|---|
| `users.email` | **PII-PENDING** | 从 `users` 列级 SELECT 清单**移除**，不出现在任何 GRANT | 仅经独立人工确认审计确需真实邮箱后，方可在后续阶段重新加入；本阶段不创建脱敏视图、不自行决定 |

- `users.hashed_password` 继续排除（凭据哈希，非 PII 但高敏感）。
- 本阶段 `users` 授权列固定为：`id, username, full_name, status, is_super_admin, last_login_at, created_at, updated_at`（8 列）。FACT（脚本生成）

### 4.2 观察项三分类（任务书 3.3，区分业务引用 / 个人联系信息 / 外部凭据引用）

| 字段 | 性质判定 | 依据 | 当前是否允许整表读 |
|---|---|---|---|
| `brands.contact` | **个人/企业联系信息（PII 类）** | jsonb 联系载体，名称与 ORM 用途指向联系方式 | 否（表转 A-PENDING） |
| `brands.social_links` | **外部账号/资源引用（非系统凭据，但属外部标识）** | 社交账号链接，可能含外部账号句柄 | 否（随表 A-PENDING） |
| `ai_test_results.raw_response_ref` | **外部/原始响应引用**，非系统凭据，但内容落点未证实 | 命名为 ref，**不因 ref 自动判安全** | 否（表转 A-PENDING） |

> 三者均未被证实为系统凭据（不同于 key_hash/adapter_key），但在不能证明安全时统一按"待确认、暂不授权"处理；这是相对 3D.3B 的实质收紧。

---

## 5. 修订后的最终 GRANT SQL 草案（**本阶段不执行**）

> 全部为设计草案；表名/列名来自本轮元数据复核（存在性 `missing=[]`），清单由脚本生成并经 `A+A-PENDING+B+C=50` 断言。密码占位 `<STRONG_PASSWORD_FROM_KMS>` 由 KMS 注入，不得入库。执行前 `SELECT current_database();` 断言为 `bage`。

### 5.1 角色与连接/会话基线（沿用 3D.3B，未放宽）

```sql
CREATE ROLE bage_ro_audit
    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
         NOREPLICATION NOBYPASSRLS
         CONNECTION LIMIT 5
         PASSWORD '<STRONG_PASSWORD_FROM_KMS>';

GRANT CONNECT ON DATABASE bage TO bage_ro_audit;   -- 显式可审计，不隐式依赖 PUBLIC
GRANT USAGE ON SCHEMA public TO bage_ro_audit;     -- 仅 USAGE，不授 CREATE；不 GRANT vector

ALTER ROLE bage_ro_audit SET default_transaction_read_only = on;
ALTER ROLE bage_ro_audit SET statement_timeout = '30s';
```

### 5.2 A 类整表 SELECT（40 张，显式清单；已剔除全部 A-PENDING）

```sql
GRANT SELECT ON TABLE
    ai_call_logs,
    ai_test_runs,
    authority_sources,
    brand_facts,
    brand_plan_quotas,
    citations,
    competitor_snapshots,
    competitors,
    content_assets,
    content_clusters,
    content_gaps,
    content_performance,
    content_platform_versions,
    content_strategies,
    content_topics,
    content_versions,
    cost_budgets,
    growth_diagnoses,
    growth_health_scores,
    growth_plan_items,
    growth_plans,
    growth_retests,
    growth_strategies,
    growth_tasks,
    knowledge_chunks,
    knowledge_documents,
    organizations,
    permissions,
    plans,
    products,
    query_questions,
    role_permissions,
    roles,
    source_checks,
    team_members,
    teams,
    user_brand_permissions,
    user_org_members,
    website_audit_pages,
    website_audits
TO bage_ro_audit;
```

### 5.3 B 类列级 SELECT（敏感列 + users.email 全部排除）

```sql
-- users：排除 hashed_password 与 email(PII-PENDING)，授权 8/10
GRANT SELECT ON TABLE users
    (id, username, full_name, status, is_super_admin,
     last_login_at, created_at, updated_at)
TO bage_ro_audit;

-- api_keys：排除 key_prefix、key_hash，授权 15/17
GRANT SELECT ON TABLE api_keys
    (id, name, description, org_id, scoped_brand_ids, permission_codes,
     role_code, status, created_by, expires_at, revoked_at, last_used_at,
     created_at, updated_at, brand_scope_mode)
TO bage_ro_audit;

-- ai_platforms：排除 adapter_key，授权 9/10
GRANT SELECT ON TABLE ai_platforms
    (id, code, name, vendor, capabilities, status, configured,
     created_at, updated_at)
TO bage_ro_audit;

-- audit_logs：排除 query(UNKNOWN)，授权 18/19；api_key_id 为非密钥 UUID 保留
GRANT SELECT ON TABLE audit_logs
    (id, method, path, status_code, duration_ms, brand_id, user_id, ip,
     user_agent, call_source, is_rate_limited, is_billing_limited,
     created_at, auth_type, org_id, api_key_id, role_code, request_id)
TO bage_ro_audit;
```

### 5.4 明确不出现 GRANT 的对象

- A-PENDING 5 张：`agent_runs, approval_requests, task_logs, brands, ai_test_results` —— 无任何 GRANT。
- C 类 1 张：`alembic_version` —— 无 GRANT。
- 序列：当前为 0，不生成序列 GRANT；未来若引入，默认不授权，确需读元数据仅授 SELECT、绝不授 USAGE/UPDATE。

### 5.5 合规自检（对照任务书 3.7，逐条）

| 要求 | 满足情况 |
|---|---|
| A 类 GRANT 不含 A-PENDING | 是（5 张已剔除）FACT |
| B 类不含 hashed_password/key_hash/key_prefix/adapter_key/audit_logs.query | 是 FACT |
| `users.email` 不出现 | 是（PII-PENDING）FACT |
| `alembic_version` 不出现 | 是 FACT |
| 不使用 `GRANT SELECT ON ALL TABLES IN SCHEMA public` | 是（显式清单）FACT |
| 不配置未来表 SELECT 默认权限 | 是（deny-by-default，沿用 3D.3B 第 5 节）FACT |
| 不授 INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER | 是 FACT |
| 不授父角色 / `pg_read_all_data` | 是 FACT |
| 不撤销任何 PUBLIC 权限 | 是 FACT |

---

## 6. users.email 暂时排除记录（任务书 3.2 专节）

- 决策（INFERENCE，遵循任务书保守策略）：本阶段**不批准**审计账号对真实邮箱的访问，`users.email` 标记 **PII-PENDING** 并从列级 GRANT 移除。
- 当前 `users` 可审计列不含任何 PII 邮箱与口令：仅身份/状态/时间戳等 8 列。
- 不创建脱敏视图（任务书 3.2 明确）；不自行判断审计是否应看真实邮箱。
- 重新纳入的唯一路径：独立人工 PII 合规确认 → 后续阶段单独变更授权（整列或脱敏视图），并在该阶段报告留痕。
- 验证含义（供后续实测）：以 `bage_ro_audit` 执行 `SELECT email FROM users ...` 应返回 `42501`。

---

## 7. PostgreSQL 视图权限语义修订（修正 3D.3B 第 3.3 节）

### 7.1 3D.3B 的不准确表述（更正）

3D.3B 称"视图默认以调用者权限执行（非 SECURITY DEFINER），调用者仍需底层列权限"。该表述**不准确**，现按 PG 官方语义更正：

1. **普通视图（默认 `security_invoker=false`）按视图所有者（owner）权限访问底层对象**，而非按调用者权限。调用者只需拥有对**视图本身**的 SELECT，无需直接拥有基表/列权限；权限检查与 `search_path` 解析在视图 owner 上下文完成。INFERENCE（PG 视图语义，PG15 引入 `security_invoker` 开关）
2. **当视图设置 `security_invoker=true` 时**，底层表/列的权限检查改用**调用者（invoker）**权限；此时调用者若缺少基表列权限将被拒。
3. **普通视图默认行为不等同于 `SECURITY DEFINER` 函数**。二者机制不同：函数的 SECURITY DEFINER 是显式属性（本库实测 SECURITY DEFINER 函数=0）；视图的 owner 权限上下文是视图的固有解析模型，不能混为一谈，也不能笼统说"普通视图默认要求调用者具备基表列权限"。
4. 因此脱敏视图是**有效**的受控投影手段（owner 有权限、只暴露脱敏列、调用者仅拿到视图 SELECT），但必须按下表严格审查，且其安全性依赖"调用者没有绕过视图直读基表的其他授权路径"。

### 7.2 未来建设脱敏视图的强制审查项（本阶段不创建任何视图/schema）

1. 视图 **owner** 是谁（应为受控管理员 `bage`，不得为只读账号）。
2. `security_invoker` 设置取值及其对底层权限检查的影响，显式记录选择理由。
3. 视图 **SELECT 投影列**：仅暴露脱敏后列，敏感列以常量/脱敏表达式替代。
4. 投影中的**表达式、函数、关联查询**是否可能经侧信道/错误信息/关联推断间接暴露敏感值。
5. `bage_ro_audit` 是否存在**其他绕过视图直读底层数据的授权路径**（基表列级 GRANT、其他视图、函数等）——必须保证只读账号对该基表**无**直接 SELECT。
6. 视图是否具备**意外写入能力**：普通视图若满足可自动更新条件且所有者有写权限、调用者有视图写权限时可能传导写操作；本方案不授予任何写权限，且应显式避免在脱敏视图上形成可写路径（必要时用带表达式/聚合的不可自动更新视图）。
7. 视图所属 schema 的 USAGE 与对象属主、依赖关系一并纳入回滚清单。

> 结论：本阶段不建设视图；列级 GRANT 仍是当前最简、对象面最小的方案。视图仅作为未来经独立审批后的备选，且须满足上述 7 项审查。

---

## 8. 修订后的 ACL 独立验证步骤（任务书 3.6，**本阶段只设计不执行**）

### 8.1 通用事务隔离与记录要求（每项探针强制）

1. 使用**独立连接**，或严格隔离的**独立事务**（一探针一事务）。
2. 事务内首先 `SET LOCAL default_transaction_read_only = off;`（用 `SET LOCAL` 确保仅本事务生效，事务结束自动还原，强化隔离）。
3. **回读确认生效**：`SHOW default_transaction_read_only;` 必须为 `off`，否则该探针无效、不得计入。
4. 仅使用本轮元数据已确认存在的表/列（`organizations/users/brands/audit_logs` 等，存在性见 2.2）。
5. 执行对应写探针。
6. **记录完整 SQLSTATE 与 SQLERRM 原文**（不只看是否失败）。
7. 失败后立即 `ROLLBACK`。
8. 确认事务已结束（`SELECT pg_current_xact_id()` 应报错"no current transaction"或等价判断）后，再开始下一探针。

### 8.2 SQLSTATE 判定表（任务书给定，固化为通过规则）

| SQLSTATE | 含义 | 是否构成 ACL 独立保护证据 |
|---|---|---|
| `42501` | 权限不足（insufficient_privilege） | **是**，前提是已回读确认 GUC=off |
| `25006` | 只读事务禁止写入（read_only_sql_transaction） | **否**，只证明 GUC，ACL 证据不成立，需修正后重测 |
| `42P01` | 表不存在（undefined_table） | **否**，探针错误，修正对象名 |
| `42703` | 列不存在（undefined_column） | **否**，探针错误，修正列名 |
| 其他 | 需逐条分析根因 | **不得直接判 PASS** |

### 8.3 分组与单独记录项

- **A 组（默认只读 GUC）**：新连接默认 `read_only=on`、`statement_timeout=30s`；默认态下 INSERT/UPDATE/DELETE/TRUNCATE/CREATE TABLE 预期先撞 `25006`，仅证明 GUC 默认生效。
- **B 组（ACL 独立，关键）**：按 8.1 关 GUC 并回读后，逐项探针，期望且仅接受 `42501`：
  - `INSERT INTO organizations (...)`、`UPDATE users ...`、`DELETE FROM brands ...`
  - **`TRUNCATE TABLE audit_logs` 必须单独记录为"表权限拒绝（42501）"**，不与其他项合并。
  - **`CREATE TABLE public._ro_probe_tbl ...` 必须单独记录为"schema CREATE 权限拒绝（42501 on schema public）"**，不与表写权限混同。
  - 序列项当前 N/A（序列=0）；未来存在时 `setval/nextval` 单独探针，期望 42501。
- **C 组（TEMP 边界，沿用 3D.3B）**：`CREATE TEMP TABLE` 成功（私有临时对象）与关闭 GUC 后写永久表仍 `42501` 分别记录；不得把 TEMP 可用误判为永久表可写。
- **列级反向验证**：`SELECT hashed_password/email FROM users`、`SELECT key_hash,key_prefix FROM api_keys`、`SELECT adapter_key FROM ai_platforms`、`SELECT query FROM audit_logs`、对 A-PENDING 表 `SELECT ... FROM brands/agent_runs/...` 均期望 `42501`；`SELECT *` 因展开未授权列同样期望 `42501`。正向对照：`users` 的 8 个安全列可执行（不输出敏感明细）。

> 硬性纪律：**不得把"所有操作都失败"作为统一 PASS**；必须逐项核对 SQLSTATE 与 GUC 状态，按 8.2 表分别定性。本阶段不执行任何上述探针（BLOCKED）。

---

## 9. 修订后的完整回滚方案（任务书 3.5，**草案，不执行**）

### 9.1 删除角色前的依赖检查（先检查、后回收、最后才考虑 DROP；禁 CASCADE 捷径）

以下为**只读检查**，必须全部满足"无属主对象/无残余成员/无活动连接"才允许进入 DROP：

```sql
-- (1) 该角色是否拥有任何对象（表/视图/序列/函数/schema/数据库等）；期望 0 行
SELECT n.nspname, c.relname, c.relkind
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE pg_get_userbyid(c.relowner) = 'bage_ro_audit';

-- (2) 是否仍持有表/列级权限（relacl 中 grantee 为该角色）；期望 0 行
SELECT n.nspname, c.relname, a.grantee, a.privilege_type, a.column_name
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
CROSS JOIN LATERAL aclexplode(c.relacl) a
JOIN pg_roles r ON r.oid = a.grantee
WHERE r.rolname = 'bage_ro_audit';

-- (3) 序列/schema/数据库级残余权限（期望 0 行；序列当前为 0，仍保留检查）
SELECT * FROM pg_default_acl d WHERE d.defaclrole = 'bage_ro_audit'::regrole;  -- 默认权限记录，期望 0
SELECT n.nspname, a.privilege_type FROM pg_namespace n
CROSS JOIN LATERAL aclexplode(n.nspacl) a JOIN pg_roles r ON r.oid=a.grantee
WHERE r.rolname='bage_ro_audit';
SELECT datname, a.privilege_type FROM pg_database db
CROSS JOIN LATERAL aclexplode(db.datacl) a JOIN pg_roles r ON r.oid=a.grantee
WHERE r.rolname='bage_ro_audit';

-- (4) 角色成员关系（是否属于某角色或有成员）；期望 0 行
SELECT * FROM pg_auth_members m
WHERE m.member='bage_ro_audit'::regrole OR m.roleid='bage_ro_audit'::regrole;

-- (5) 其他角色/对象依赖（pg_shdepend）；期望 0 行
SELECT classid::regclass, objid, objsubid, refclassid::regclass, deptype
FROM pg_shdepend WHERE refobjid = 'bage_ro_audit'::regrole;

-- (6) 活动连接；DROP 前必须为 0，否则先终止该角色自身的连接
SELECT pid, usename, datname, state, query_start
FROM pg_stat_activity WHERE usename = 'bage_ro_audit';
-- 仅终止该角色自己的连接（如确有）：SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename='bage_ro_audit';
```

### 9.2 按实际授权清单回收该角色自身权限（只影响 bage_ro_audit）

```sql
-- A 类整表（40 张，与 5.2 同清单）
REVOKE SELECT ON TABLE
    ai_call_logs, ai_test_runs, authority_sources, brand_facts, brand_plan_quotas,
    citations, competitor_snapshots, competitors, content_assets, content_clusters,
    content_gaps, content_performance, content_platform_versions, content_strategies,
    content_topics, content_versions, cost_budgets, growth_diagnoses, growth_health_scores,
    growth_plan_items, growth_plans, growth_retests, growth_strategies, growth_tasks,
    knowledge_chunks, knowledge_documents, organizations, permissions, plans, products,
    query_questions, role_permissions, roles, source_checks, team_members, teams,
    user_brand_permissions, user_org_members, website_audit_pages, website_audits
FROM bage_ro_audit;

-- B 类列级（按列回收，与 5.3 对应）
REVOKE SELECT (id, username, full_name, status, is_super_admin,
               last_login_at, created_at, updated_at) ON TABLE users FROM bage_ro_audit;
REVOKE SELECT (id, name, description, org_id, scoped_brand_ids, permission_codes,
               role_code, status, created_by, expires_at, revoked_at, last_used_at,
               created_at, updated_at, brand_scope_mode) ON TABLE api_keys FROM bage_ro_audit;
REVOKE SELECT (id, code, name, vendor, capabilities, status, configured,
               created_at, updated_at) ON TABLE ai_platforms FROM bage_ro_audit;
REVOKE SELECT (id, method, path, status_code, duration_ms, brand_id, user_id, ip,
               user_agent, call_source, is_rate_limited, is_billing_limited,
               created_at, auth_type, org_id, api_key_id, role_code, request_id)
    ON TABLE audit_logs FROM bage_ro_audit;

-- 脱敏视图（仅当未来按第 7 节实际创建才启用；当前无视图，故注释保留）
-- REVOKE SELECT ON audit_ro.<view...> FROM bage_ro_audit;
-- DROP VIEW IF EXISTS audit_ro.<view...>;  DROP SCHEMA IF EXISTS audit_ro;
```

### 9.3 清除 GUC、Schema/DB 授权，最后 DROP

```sql
REVOKE USAGE ON SCHEMA public FROM bage_ro_audit;
REVOKE CONNECT ON DATABASE bage FROM bage_ro_audit;

-- 清除本方案设置的会话 GUC（库级 + 角色级）
ALTER ROLE bage_ro_audit IN DATABASE bage RESET default_transaction_read_only;
ALTER ROLE bage_ro_audit IN DATABASE bage RESET statement_timeout;
ALTER ROLE bage_ro_audit RESET default_transaction_read_only;
ALTER ROLE bage_ro_audit RESET statement_timeout;

-- 复查 9.1 全部为 0/无活动连接后，最后一步才删除（禁止 DROP ROLE ... CASCADE 捷径）
DROP ROLE IF EXISTS bage_ro_audit;
```

### 9.4 回滚影响面与默认权限说明

- 所有 `REVOKE ... FROM bage_ro_audit` 按 grantee 精确回收，**不触碰 `bage`、PUBLIC 或其他角色**；不执行任何针对 PUBLIC 的 REVOKE。INFERENCE
- 默认权限：本方案采用 deny-by-default、**未配置任何 ALTER DEFAULT PRIVILEGES**（当前 `pg_default_acl=0`），故回滚无 ADP 项需要清理；9.1(3) 的默认权限检查作为守卫保留。FACT
- 若 9.1 发现该角色意外持有对象（理论上不应发生，因本方案不授 CREATE），须先 `REASSIGN OWNED` 转移属主再 DROP，**不得用 CASCADE 连带删除业务对象**。

---

## 10. 仍未关闭的 UNKNOWN / PENDING 项

| 编号 | 项 | 状态 | 解除路径 |
|---|---|---|---|
| A-PENDING-1 | `agent_runs` steps/results/goal/error_detail | 整表不授权 | 受控脱敏抽样确认无凭据后人工裁定 |
| A-PENDING-2 | `approval_requests` payload/target_ref | 整表不授权 | 同上 |
| A-PENDING-3 | `task_logs` message/detail | 整表不授权 | 同上 |
| A-PENDING-4 | `brands` contact(PII)/social_links(外部引用) | 整表不授权 | 区分 PII/业务/外部引用后人工裁定（可改列级） |
| A-PENDING-5 | `ai_test_results` raw_response_ref | 整表不授权 | 核实引用落点与内容后人工裁定 |
| PII-PENDING-1 | `users.email` | 列级清单已剔除 | 独立 PII 合规确认后单独变更 |
| UNKNOWN-1（沿用） | `audit_logs.query` 自由请求串 | B 类持续排除 | 受控抽样或脱敏视图（经第 7 节审查） |
| UNKNOWN-生产（沿用 3D.3A） | 生产 DB Host 权威清单缺失 | 外部依赖 | 云控制台/运维 KMS/外部 IaC；不猜测、不改 `E2E_DENY_DB_HOSTS` |
| DEP-1 | KMS 强密码生成、轮换与 `VALID UNTIL` 策略 | 外部依赖 | 建号执行阶段落实，密码不得入库 |
| DEP-2 | 未来迁移角色是否仍为 bage（多 owner 默认权限） | 当前 owner 单一 bage | 若引入迁移角色，按 owner 分别评估，不预开自动授权 |

---

## 11. 是否具备进入 Phase 3D.3C 的条件

### 11.1 实施决策表（本阶段口径）

| 项目 | 结论 | 依据 |
|---|---|---|
| 账号属性设计 | PASS（设计） | 5.1 草案完整、危险属性全否、可回滚 |
| 普通表授权清单 | **PASS（设计，已保守冻结为 40 张）** | 显式清单、剔除全部 A-PENDING、恒等式=50 |
| 敏感字段处理 | **仍 BLOCKED（待人工）** | 5 张 A-PENDING + PII-PENDING + audit_logs.query 未关闭 |
| 未来默认权限 | PASS（设计） | deny-by-default，不自动授权 |
| ACL 独立拒绝测试 | PASS（设计）/ BLOCKED（执行） | 第 8 节事务隔离与 SQLSTATE 规则已冻结，本阶段被禁执行 |
| 回滚方案 | PASS（设计） | 第 9 节依赖检查 + 精确回收 + 无 CASCADE |

### 11.2 总门结论

- **总门仍 = BLOCKED，不具备进入 Phase 3D.3C（实际建号）的条件。**
- 本阶段 PASS 仅表示**授权设计文档的保守冻结修订通过**；在 A-PENDING（5 张）与 PII-PENDING（users.email）等获独立人工处置、KMS 密码策略就绪前，不得建号。
- 即便文档全部通过，以下仍须独立人工批准（任务书第七节）：UNKNOWN 自由载荷最终处置、PII 访问范围、KMS 密码与轮换、实际账号创建、GRANT 执行、GUC 与 ACL 真实验证。

---

## 12. 本阶段实际执行的命令、检查及结果

| # | 命令/检查（只读） | 结果 | 标签 |
|---|---|---|---|
| 1 | `git branch --show-current` | `master` | FACT |
| 2 | `git rev-parse HEAD` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | FACT |
| 3 | `git diff --cached --name-only` | 无输出（暂存区空） | FACT |
| 4 | tracked-modified 计数 | 23（与历史一致，未增减） | FACT |
| 5 | `Test-Path` 3D.3B 报告 | `True`（未修改历史报告） | FACT |
| 6 | TEMP 只读脚本连接 bage:5434（read_only=on, timeout=30s） | 目标断言通过 | FACT |
| 7 | 表/属主/ACL/RLS/持久化/视图/序列复核 | 50 表、owner=bage、relacl 全 NULL、RLS=0、视图=0、序列=0 | FACT |
| 8 | 9 张表待确认/排除列存在性 | 全部 `missing=[]` | FACT |
| 9 | 分类恒等断言 | A40+APENDING5+B4+C1=50 通过 | FACT |
| 10 | GRANT/回滚草案生成 | 仅文本输出，未发往数据库执行 | FACT |
| 11 | 结束后删除 TEMP 脚本 | 删除并复核无残留 | FACT |

---

## 13. 未执行任何数据库权限变更的声明

- 本阶段对数据库的全部交互均为**只读元数据 SELECT**，会话强制 `default_transaction_read_only=on`；未执行任何 `CREATE/ALTER/DROP ROLE`、`GRANT/REVOKE`、DDL、DML、写入探针、Alembic、视图/schema 创建。FACT
- 未修改 `.env`/`.env.e2e*`/Docker Compose/PostgreSQL/Redis 配置，未启停任何容器或服务，未创建账号或生成真实密码，未连接生产/`bage_e2e`/`bage_ci`，未读取任何业务表数据行，未运行真实浏览器 E2E。FACT
- 未执行任何 Git 写操作；仓库内仅新增本报告，历史工作区完整保留。FACT
- 本报告所有 GRANT/REVOKE/CREATE ROLE/探针语句均为**未执行草案**；任何"PASS"均指设计/文档层面，**不代表只读账号已创建或数据库 ACL 已运行验证**。FACT

### 停止条件

本阶段到此停止，不自行进入 Phase 3D.3C，等待人工验收与下一阶段明确授权。
