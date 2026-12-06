# STAGE 17 / T4 / P3 / Phase 3D.3B.3 — ACL 当前事务读写状态验证与 PostgreSQL 权限回滚目录检查最终修正报告

> 阶段性质：**Phase 3D.3B.2 的定点修订（只读 + 文档/SQL 草案静态校正）**，不是重新调查，不是数据库实施。
> 唯一目标：修复上一轮验收指出的四项阻断问题（任务书第四至七节），并完整化回滚依赖目录（第八节）。
> 本阶段**不创建 `bage_ro_audit`、不执行任何 GRANT/REVOKE/DDL/DML、不连接数据库做写探测**。
> 结论标记：**FACT**（本轮只读/静态证据）/ **INFERENCE** / **UNKNOWN** / **PENDING** / **BLOCKED** / **PASS（仅静态）** / **FAIL** / **N/A**。

---

## 1. 任务范围与禁止事项

### 1.1 范围（允许项）FACT

- 读取 Phase 3D.3B.1、3D.3B.2 报告与现有授权 SQL 草案；
- 修改本阶段对应的 Markdown 报告与 SQL 草案文本；
- 静态 SQL 语法与系统目录一致性检查；
- 编写**不连库、不写库**的静态检查脚本；
- 对无法确认事项保留 UNKNOWN/PENDING/BLOCKED。

### 1.2 禁止事项（本阶段全部遵守）FACT

未执行且不生成可执行的：`CREATE ROLE`/`ALTER ROLE`/`DROP ROLE`、`GRANT`/`REVOKE`、`REASSIGN OWNED`/`DROP OWNED`、任何 DDL/DML、连接数据库写探测、修改 `.env`/Docker Compose/应用与数据库配置、启停服务、真实浏览器 E2E、依赖安装/升级/删除、业务/测试/迁移代码修改、任何 Git 写操作（add/commit/push/reset/checkout/clean/stash/restore/rebase/merge）。

### 1.3 与上一轮的关系 INFERENCE

3D.3B.2 的授权清单与 GRANT/REVOKE 文本（A=40 整表、B=4 列级、A-PENDING=5、C=1）经本轮复核**语法与范围仍然有效，本轮不重开、不扩张**；本轮仅修正其**验证模板、ACL 目录查询、默认权限检查、探测 SQL 完整度、回滚矩阵**五类文档缺陷。

---

## 2. 执行前 Git 状态（只读）FACT

| 检查项 | 基线要求 | 本轮实测 | 结论 |
|---|---|---|---|
| 分支 | `master` | `master` | PASS |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | PASS |
| staged | 空 | `git diff --cached --name-only` 无输出 | PASS |
| tracked working tree 修改 | 历史 23 项保留 | `git diff --name-only` 计数 **23**（与历史一致，未触碰） | PASS |
| `git diff --check` | 只读查看 | exit=0；仅有 LF→CRLF 工作区提示，无 whitespace error | PASS |
| untracked | 历史文件保留 | 3D 系列报告等历史 untracked 全量在列、原位保留 | PASS |

历史未提交文件**未被覆盖、删除、移动、清理或重写**；本轮唯一新增文件为本报告（见第 14 节）。

---

## 3. 引用文档（准确路径）FACT

- [STAGE_17_T4_P3_PHASE_3D_3B_1_READONLY_ROLE_GRANT_FREEZE_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_1_READONLY_ROLE_GRANT_FREEZE_REPORT.md)
- [STAGE_17_T4_P3_PHASE_3D_3B_2_POSTGRES_GRANT_ACL_ROLLBACK_FINAL_CORRECTION_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_2_POSTGRES_GRANT_ACL_ROLLBACK_FINAL_CORRECTION_REPORT.md)
- 上游（只读引用）：[STAGE_17_T4_P3_PHASE_3D_3B_READONLY_ROLE_ACCESS_SCOPE_REVIEW.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_READONLY_ROLE_ACCESS_SCOPE_REVIEW.md)、[STAGE_17_T4_P3_PHASE_3D_3A_READONLY_DB_ROLE_SECURITY_REVIEW_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3A_READONLY_DB_ROLE_SECURITY_REVIEW_REPORT.md)
- schema 证据（应用模型，只读）：[rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/rbac.py)、[billing.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/billing.py)、[ai_test.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/ai_test.py)、[growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/growth.py)
- 生产编排证据：[docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml)

---

## 4. 四项阻断问题逐项修复前后对照

| # | 阻断点 | 3D.3B.2（废止） | 3D.3B.3（本报告修正） | 依据章节 |
|---|---|---|---|---|
| 1 | 当前事务读写状态验证 | `SET LOCAL default_transaction_read_only = off; SHOW default_transaction_read_only;`（改的是"默认值"，不能可靠切换**当前**事务访问模式） | `SET TRANSACTION READ WRITE; SHOW transaction_read_only;`（直接设置当前事务模式，回读必须 `off`） | 第 5 节 |
| 2 | 表级/列级 ACL 混查 | 单条 `aclexplode(c.relacl)` 却读取 `a.column_name`（`relacl` 不含列 ACL，该列恒为 NULL，结果错误） | 拆为两条独立查询：表级走 `pg_class.relacl`、列级走 `pg_attribute.attacl` | 第 6、7 节 |
| 3 | 默认权限检查不全 | 仅 `WHERE defaclrole='bage_ro_audit'::regrole`（只查"创建者"，漏掉"被授权者/PUBLIC/继承"路径） | 增加 `aclexplode(defaclacl)` 展开，四路径全覆盖，PG17 兼容 | 第 8 节 |
| 4 | 探测 SQL 是不完整占位 | `INSERT ... ; UPDATE ... SET ...; DELETE ... ;`（看似可执行实则语法不完整） | 证据化完整语句（零行 DML/TRUNCATE/CREATE/SELECT），证据不足者显式 BLOCKED，不编造 | 第 9 节 |
| 5（附加完整化） | 回滚目录 | 13 项、部分查询职责重叠 | 16 项独立可审计矩阵 + `pg_shdepend` 依赖类型解释 | 第 10 节 |

---

## 5. 正确的事务读写验证模板（修正项 1）

### 5.1 废止写法与原因 FACT

废止（3D.3B.2）：

```sql
BEGIN;
SET LOCAL default_transaction_read_only = off;   -- 废止
SHOW default_transaction_read_only;
```

原因（PostgreSQL 语义，静态核对官方文档）：`default_transaction_read_only` 是**后续新事务的默认只读属性**；事务已经 `BEGIN` 之后再改它，并不能可靠地把**当前**事务的事务访问模式由 READ ONLY 切换为 READ WRITE。用它来"解除只读以隔离 ACL"在原理上不成立。

### 5.2 正确模板（本报告确立，仍为未执行草案）

```sql
BEGIN;

SET TRANSACTION READ WRITE;

SHOW transaction_read_only;
-- 必须返回 off；返回 on 或 SET 失败 => 立即停止本项，不得执行任何 ACL 探测

-- 此处执行且仅执行一项独立探测（见第 9 节），随后：

ROLLBACK;
```

强制规则：

1. `SET TRANSACTION READ WRITE` 必须在事务开始后、其他事务语句前执行（`SET TRANSACTION` 不能在事务内已有查询后再改访问模式）。
2. `SHOW transaction_read_only` 必须回读 `off`（这是**当前事务**实际访问模式，而非默认值）。
3. `SET TRANSACTION` 执行失败：立即停止，记录 SQLSTATE/SQLERRM。
4. 回读不是 `off`：立即停止，本项无效，不得作为 ACL 证据。
5. 不得通过改数据库配置或切换高权限账号绕过失败。
6. 多操作必须**一探测一事务**，禁止合并；每项结束 `ROLLBACK`。

> INFERENCE：会话级/角色级 `default_transaction_read_only=on` 决定新事务**初始**为只读；`SET TRANSACTION READ WRITE` 在事务内显式覆盖当前事务（前提是数据库/服务器未处于强制只读，本开发库非 standby、非 `pg_is_in_recovery()`）。因此正确的"ACL 隔离"做法是事务内显式 `SET TRANSACTION READ WRITE`，而非改默认 GUC。

### 5.3 事务结束状态确认（驱动层）FACT

psycopg2（2.9.12，本地实测常量 IDLE=0/INTRANS=2/INERROR=3）：

```python
assert conn.get_transaction_status() == psycopg2.extensions.TRANSACTION_STATUS_IDLE  # 0
```

- ROLLBACK 后必须为 IDLE(0) 才允许下一项；INTRANS(2) 表示回滚未生效，停止排查；INERROR(3) 表示 aborted transaction，须再次 `conn.rollback()` 至 IDLE，期间禁止下发探测。
- 其他驱动须使用其官方事务状态接口并写明含义（如 asyncpg 无内置状态枚举，应以"连接归还/事务上下文中无活跃事务"的官方机制确认）。
- **禁止** `pg_current_xact_id()` 等推断事务是否已回滚。

### 5.4 两种结果严格区分 FACT

| SQLSTATE | 含义 | 能否作为 ACL 拒绝证据 |
|---|---|---|
| `25006` `read_only_sql_transaction` | 当前事务仍只读、写入被只读模式拦截 | **否**，只证明事务模式拦截，须用 5.2 模板修正后重测 |
| `42501` `insufficient_privilege` | 权限系统拒绝 | **是**（前提：`transaction_read_only` 已回读 `off`） |

本阶段不执行真实写探测，仅修正模板。

---

## 6. 表级 ACL 查询（修正项 2-A）

### 6.1 废止写法 FACT

废止把列名 `column_name` 取自 `aclexplode(pg_class.relacl)`：`relacl` 是**关系对象级** ACL，`aclexplode()` 不会从中返回列级信息，该字段在该查询下恒为 NULL，无法表达列权限。列 ACL 实际存于 `pg_attribute.attacl`。

### 6.2 表级 ACL 独立查询（仅 public schema、仅授权清单对象；只读草案）

```sql
SELECT
    n.nspname                                   AS schema_name,
    c.relname                                   AS table_name,
    c.relkind                                   AS relation_kind,
    pg_get_userbyid(c.relowner)                 AS owner,
    pg_get_userbyid(a.grantor)                  AS grantor,
    CASE WHEN a.grantee = 0 THEN 'PUBLIC'
         ELSE pg_get_userbyid(a.grantee) END   AS grantee,
    a.privilege_type                            AS privilege_type,
    a.is_grantable                              AS with_grant_option
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
CROSS JOIN LATERAL aclexplode(c.relacl) AS a
WHERE n.nspname = 'public'
  AND c.relkind IN ('r', 'p')                       -- 普通表/分区表
  AND c.relname IN (
        -- A 类 40 张 + B 类 4 张（A-PENDING/C 不授权，但回滚核查可纳入比对）
        'ai_call_logs','ai_test_runs','authority_sources','brand_facts','brand_plan_quotas',
        'citations','competitor_snapshots','competitors','content_assets','content_clusters',
        'content_gaps','content_performance','content_platform_versions','content_strategies',
        'content_topics','content_versions','cost_budgets','growth_diagnoses','growth_health_scores',
        'growth_plan_items','growth_plans','growth_retests','growth_strategies','growth_tasks',
        'knowledge_chunks','knowledge_documents','organizations','permissions','plans','products',
        'query_questions','role_permissions','roles','source_checks','team_members','teams',
        'user_brand_permissions','user_org_members','website_audit_pages','website_audits',
        'users','api_keys','ai_platforms','audit_logs'
      )
ORDER BY n.nspname, c.relname, grantee, a.privilege_type;
```

要点（强制）：

- 输出可区分 **owner / grantor / grantee / privilege_type / is_grantable**，grantee=0 显式标注 `PUBLIC`。
- **NULL `relacl` 不得直接解释为"没有任何权限"**：NULL 表示无显式 ACL，实际权限须结合①对象 owner 隐含全权、②PUBLIC 默认特权（表级默认无 PUBLIC SELECT，除非被显式授予）、③角色成员继承综合判定。
- 对 B 类 4 表，表级查询**期望不存在授予 `bage_ro_audit` 的整表 SELECT**（否则列级排除失效，见 7.4）。

---

## 7. 列级 ACL 查询（修正项 2-B）

### 7.1 列级 ACL 独立查询（只读草案）

```sql
SELECT
    n.nspname                                   AS schema_name,
    c.relname                                   AS table_name,
    a.attname                                   AS column_name,
    a.attnum                                    AS column_number,
    pg_get_userbyid(c.relowner)                 AS owner,
    CASE WHEN x.grantee = 0 THEN 'PUBLIC'
         ELSE pg_get_userbyid(x.grantee) END   AS grantee,
    x.privilege_type                            AS privilege_type,
    x.is_grantable                              AS with_grant_option
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid
CROSS JOIN LATERAL aclexplode(a.attacl) AS x
WHERE n.nspname = 'public'
  AND c.relname IN ('users','api_keys','ai_platforms','audit_logs')
  AND a.attnum > 0
  AND NOT a.attisdropped
ORDER BY c.relname, a.attnum, grantee, x.privilege_type;
```

### 7.2 有效列权限判定（必须区分显式与继承路径）FACT/INFERENCE

列是否可读不能只看 `attacl`，须联合判定：

1. **显式列授权**：`attacl` 中授予 `bage_ro_audit` 的 SELECT（本方案路径）。
2. **表级整表授权覆盖**：若 `relacl` 已授该角色表级 SELECT，则该表所有列（含未来列）均可读——B 表必须确认**不存在**此路径。
3. **角色成员继承**：经 `pg_auth_members` 继承自其他持有列/表权限的角色。
4. **PUBLIC 路径**：列或表被授予 PUBLIC（grantee=0）。
5. **owner 隐含**：对象 owner 对自有对象全权（本方案 owner 为 `bage`，不是审计角色）。

### 7.3 B 类四表逐列核对目标（与冻结清单一致，不扩张）FACT

| 表 | 允许列 | 列数 | 明确排除列 |
|---|---|---|---|
| `public.users` | id, username, full_name, status, is_super_admin, last_login_at, created_at, updated_at | 8/10 | `hashed_password`、`email`(PII-PENDING) |
| `public.api_keys` | id, name, description, org_id, scoped_brand_ids, permission_codes, role_code, status, created_by, expires_at, revoked_at, last_used_at, created_at, updated_at, brand_scope_mode | 15/17 | `key_hash`、`key_prefix` |
| `public.ai_platforms` | id, code, name, vendor, capabilities, status, configured, created_at, updated_at | 9/10 | `adapter_key` |
| `public.audit_logs` | id, method, path, status_code, duration_ms, brand_id, user_id, ip, user_agent, call_source, is_rate_limited, is_billing_limited, created_at, auth_type, org_id, api_key_id, role_code, request_id | 18/19 | `query`(UNKNOWN) |

### 7.4 schema 漂移处置

若实际 `pg_attribute` 与上轮记录的列集合不一致（缺列/多列/类型变化），对该表标记 **UNKNOWN** 并停止生成确定性授权结论，不得猜测补齐。当前应用模型与上轮只读目录一致（FACT，来自 [rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/rbac.py)、[billing.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/billing.py)、[ai_test.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/ai_test.py)）。

---

## 8. 完整的 pg_default_acl 检查（修正项 3，PG17 兼容）

### 8.1 上轮不足 FACT

仅 `WHERE defaclrole='bage_ro_audit'::regrole` 只能发现"该角色作为**创建者**的默认 ACL"，无法发现"**别的角色**创建对象时默认把权限授予 `bage_ro_audit`"或经 PUBLIC/成员关系的间接路径，不能据此断言无默认授权残留。

### 8.2 查询 A：角色作为默认 ACL 创建者（defaclrole 路径）

```sql
SELECT
    pg_get_userbyid(d.defaclrole)                  AS default_acl_owner,
    n.nspname                                      AS schema_name,
    d.defaclobjtype                                AS object_type_code,
    CASE d.defaclobjtype
         WHEN 'r' THEN 'table'
         WHEN 'S' THEN 'sequence'
         WHEN 'f' THEN 'function'
         WHEN 'T' THEN 'type'
         WHEN 'n' THEN 'schema'   -- PG15+
    END                                            AS object_type,
    d.defaclacl                                    AS raw_acl
FROM pg_default_acl d
LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace
WHERE d.defaclrole = 'bage_ro_audit'::regrole;
```

### 8.3 查询 B：展开 defaclacl，覆盖被授权者/PUBLIC 路径（核心补全）

```sql
SELECT
    pg_get_userbyid(d.defaclrole)                  AS default_acl_owner,
    n.nspname                                      AS schema_name,
    d.defaclobjtype                                AS object_type_code,
    CASE WHEN x.grantee = 0 THEN 'PUBLIC'
         ELSE pg_get_userbyid(x.grantee) END      AS grantee,
    x.privilege_type                               AS privilege_type,
    x.is_grantable                                 AS with_grant_option
FROM pg_default_acl d
LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace
CROSS JOIN LATERAL aclexplode(d.defaclacl) AS x
WHERE x.grantee = 'bage_ro_audit'::regrole
   OR x.grantee = 0                                -- PUBLIC 默认授权
ORDER BY default_acl_owner, schema_name, object_type_code, grantee;
```

### 8.4 必须区分的四条边界（任务书 6.2）FACT/INFERENCE

1. `bage_ro_audit` 作为默认 ACL **创建者**（查询 A，defaclrole）。
2. **其他角色**的默认 ACL 把权限**授予** `bage_ro_audit`（查询 B，grantee=该角色）。
3. **PUBLIC** 默认权限（查询 B，grantee=0）。
4. **角色成员关系**导致的间接权限（须再联 `pg_auth_members`，见第 10 节项 11）。

### 8.5 语义与兼容性说明 FACT

- `defaclacl` 为 **NULL**：表示该 owner 在该 schema 的该类对象上**未自定义**默认 ACL，回落到内置默认（表/序列默认不向任何非 owner 角色开放，函数默认 PUBLIC EXECUTE 属内置默认而非 pg_default_acl 行）。
- `defaclnamespace=0`：数据库全局（非 schema 限定）默认 ACL。
- `defaclobjtype` 取值 PG17 兼容映射：`r`=table、`S`=sequence、`f`=function/procedure、`T`=type、`n`=schema（PG15 起）；当前生产/开发镜像为 `pgvector/pgvector:pg16`（FACT，[docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) 第 6 行），查询写法对 PG16/PG17 均兼容。
- 任一有效权限路径无法从现有证据确认最终归属时标 **UNKNOWN**，不猜测。
- 历史只读实测 `pg_default_acl` 行数为 0（FACT，3D.3B.1）；本轮补全的是**检查方法**，未改现状。

---

## 9. 修正后的 ACL 探测 SQL 清单及 BLOCKED 项（修正项 4）

> 通用约束：每项独立事务（第 5.2 模板），先 `SET TRANSACTION READ WRITE` 并回读 `transaction_read_only=off`；结束 `ROLLBACK` 且驱动确认 IDLE；本阶段**全部不执行**。所有语句对象/列均来自应用模型证据，不编造。

### 9.1 零行 UPDATE / DELETE（首选，证据充分，完整可执行草案）FACT

依据 [rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/rbac.py#L14-L23)：`organizations.id` 为 UUID 主键。用不可能命中的常量 UUID 保证 0 行、不触碰业务数据：

```sql
-- P-UPDATE：零行更新；权限检查先于行匹配，无表 UPDATE 权 => 预期 42501（GUC=off 时）
UPDATE public.organizations
SET name = name
WHERE id = '00000000-0000-0000-0000-000000000000';

-- P-DELETE：零行删除；无表 DELETE 权 => 预期 42501
DELETE FROM public.organizations
WHERE id = '00000000-0000-0000-0000-000000000000';
```

零行原则说明（强制）：

- 即使影响 0 行，PostgreSQL 仍先做**表级权限检查**，缺权即在写入前报 `42501`，故 0 行语句可有效验证拒绝能力；
- 但 0 行不等于"零副作用风险"——UPDATE 的 `SET` 列会触发**列级权限**与约束解析，DELETE 需表级 DELETE；权限不足时不会到达执行器，因此本草案在缺权前提下安全；
- 不得据"影响 0 行"声称无任何权限要求。

### 9.2 INSERT（证据化代表项 + 其余 BLOCKED）

`organizations` 非空约束已知（[rbac.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/rbac.py#L14-L23)：`name`、`slug` NOT NULL；`slug` UNIQUE；`plan_id` 可空 FK；`created_at/updated_at` 有 `server_default`；`id` 应用层 UUID）。完整语句（独立事务 + ROLLBACK，缺权时在插入前即 42501，不会落行）：

```sql
-- P-INSERT（代表项，证据充分）：无表 INSERT 权 => 预期 42501
INSERT INTO public.organizations (id, name, slug, status)
VALUES (gen_random_uuid(), '_ro_probe_org', '_ro_probe_org_sentinel', 'active');
```

- 状态：**完整草案**（列/类型/约束均有模型证据）；仍须在未来授权后的受控验证库、独立事务内执行并 ROLLBACK。
- 其余表的逐表 INSERT：**BLOCKED**。原因：未在本阶段逐表穷尽所有 NOT NULL/CHECK/FK/UNIQUE 约束，且禁止连库试错；不编造列名/主键/默认值填充。解除条件：对目标表完成完整约束盘点（模型 + 只读 `pg_attribute/pg_constraint` 核对）后逐表出具。

### 9.3 TRUNCATE 与 schema CREATE（单独定性，完整草案）

```sql
-- P-TRUNCATE：TRUNCATE 需表所有权或 TRUNCATE 特权，审计角色两者皆无 => 预期 42501
TRUNCATE TABLE public.audit_logs;

-- P-CREATE-SCHEMA：public 仅授 USAGE 不授 CREATE => 预期 42501
CREATE TABLE public._ro_probe_tbl (id int);
```

对象/回滚边界：CREATE 若意外成功将在 public 留下空表，须以独立 `DROP TABLE public._ro_probe_tbl`（仅在确认成功且单独授权下）清理；本方案因无 schema CREATE 权，预期不会成功。

### 9.4 敏感列与越表 SELECT（列级/表级拒绝，完整草案）

```sql
-- P-COL-1..6：点名未授权列 => 预期 42501
SELECT hashed_password FROM public.users;
SELECT email FROM public.users;
SELECT key_hash FROM public.api_keys;
SELECT key_prefix FROM public.api_keys;
SELECT adapter_key FROM public.ai_platforms;
SELECT query FROM public.audit_logs;

-- P-STAR-1..4：SELECT * 展开含未授权列 => 预期 42501
SELECT * FROM public.users;
SELECT * FROM public.api_keys;
SELECT * FROM public.ai_platforms;
SELECT * FROM public.audit_logs;

-- P-PENDING-1..5：A-PENDING 整表无 SELECT => 预期 42501
SELECT 1 FROM public.brands;
SELECT 1 FROM public.agent_runs;
SELECT 1 FROM public.approval_requests;
SELECT 1 FROM public.task_logs;
SELECT 1 FROM public.ai_test_results;

-- P-CLASS-C：C 类无 SELECT => 预期 42501
SELECT 1 FROM public.alembic_version;

-- P-POSITIVE（对照）：B 表授权列正向读取应成功，证明非误拒全表（不输出敏感明细）
SELECT id, username, status FROM public.users;
```

### 9.5 TEMP 与永久对象边界

```sql
-- P-TEMP：TEMP 模式归 pg_temp，不依赖 public CREATE；预期可成功（证明只读边界是对象级而非全库禁写）
CREATE TEMP TABLE _ro_temp_probe (id int) ON COMMIT DROP;
-- 同事务内对永久表写入仍应 42501（须独立事务分别验证，不得与上句合并结论）
```

### 9.6 探测项状态与预期汇总

| 编号 | 类型 | 证据状态 | GUC=off 预期 | 事务 |
|---|---|---|---|---|
| P-UPDATE / P-DELETE | 零行 DML | 完整（模型证据） | 42501 | 独立 |
| P-INSERT（organizations） | INSERT 代表项 | 完整（约束已知） | 42501 | 独立+ROLLBACK |
| 其余表 INSERT | INSERT | **BLOCKED**（约束未逐表穷尽） | 待证据 | 独立 |
| P-TRUNCATE | TRUNCATE | 完整 | 42501 | 独立 |
| P-CREATE-SCHEMA | DDL | 完整 | 42501 | 独立 |
| P-COL-* / P-STAR-* | 列级 SELECT | 完整 | 42501 | 独立 |
| P-PENDING-* / P-CLASS-C | 越表 SELECT | 完整 | 42501 | 独立 |
| P-POSITIVE | 授权列对照 | 完整 | 成功 | 独立 |
| P-TEMP | TEMP 边界 | 完整 | 成功/永久表仍 42501 | 独立 |

结果判定（任务书 7.4）：`25006`=只读事务拒绝，**不**证明 ACL；READ WRITE 下 `42501`=ACL 有效拒绝；权限允许则语句可能成功（即使 0 行）；其他 SQLSTATE 不得自动归类为权限拒绝，须调查。

---

## 10. 完整权限回滚依赖矩阵（修正项 5，16 项独立可审计）

> 全部为只读目录查询草案；期望对 `bage_ro_audit` "无残留"。每项独立，禁止用一条笼统查询代替。

| # | 检查项 | 目录对象 | 关键过滤/输出 | 现状基线（历史只读实测） |
|---|---|---|---|---|
| 1 | 关系对象所有权 | `pg_class` | `pg_get_userbyid(relowner)='bage_ro_audit'`，含 relkind | owner 全为 `bage`，期望 0 行 |
| 2 | 函数/过程所有权 | `pg_proc` | `pg_get_userbyid(proowner)`，prokind | SECURITY DEFINER=0，期望 0 行 |
| 3 | Schema 所有权 | `pg_namespace` | `pg_get_userbyid(nspowner)` | public owner 非审计角色 |
| 4 | Database 所有权 | `pg_database` | `pg_get_userbyid(datdba)` | bage owner 非审计角色 |
| 5 | 表级 ACL | `pg_class.relacl` + `aclexplode` | 见第 6 节，含 grantor/grantee/grant option | relacl 当前全 NULL |
| 6 | 列级 ACL | `pg_attribute.attacl` + `aclexplode` | `attnum>0 AND NOT attisdropped`，见第 7 节 | 授权后才出现，回滚须清零 |
| 7 | Schema ACL | `pg_namespace.nspacl` | USAGE/CREATE 分别记录 | 仅拟授 USAGE |
| 8 | Database ACL | `pg_database.datacl` | CONNECT/TEMP 等 | 仅拟授 CONNECT |
| 9 | Sequence ACL | `pg_class` relkind='S' 的 relacl | 单独识别序列，USAGE/SELECT/UPDATE 分列 | 当前序列=0，守卫保留 |
| 10 | Default ACL | `pg_default_acl` + `aclexplode(defaclacl)` | 见第 8 节四路径 | 当前=0 |
| 11 | Role membership | `pg_auth_members` | member 与 roleid 双向 | 自定义成员=0 |
| 12 | Active connections | `pg_stat_activity` | `usename='bage_ro_audit'` | DROP 前须 0 |
| 13 | Role/DB 参数设置 | `pg_db_role_setting` | setrole/setdatabase/setconfig | 拟设只读 GUC，回滚须 RESET |
| 14 | 共享依赖 | `pg_shdepend` | 见 10.1，按 deptype 解释 | 须逐条解释 |
| 15 | 其他角色依赖 | 联查 relacl/attacl/nspacl/datacl/defaclacl/pg_auth_members 中对该角色的引用 | grantee/member/roleid 全扫描 | 期望无引用 |
| 16 | 未来迁移与对象创建者 | 迁移账号、对象 owner、默认 ACL 关系 | 确认建表 owner 与默认 ACL 不会隐式授权审计角色 | UNKNOWN（见第 13 节 DEP-2） |

### 10.1 pg_shdepend 共享依赖（含依赖类型解释）FACT

```sql
SELECT
    d.classid::regclass   AS dependent_catalog,
    d.objid               AS dependent_object_oid,
    d.objsubid            AS sub_object_id,
    d.refclassid::regclass AS referenced_catalog,
    pg_get_userbyid(d.refobjid) AS referenced_role,
    d.deptype             AS dependency_type
FROM pg_shdepend d
WHERE d.refclassid = 'pg_authid'::regclass
  AND d.refobjid = 'bage_ro_audit'::regrole;
```

`deptype` 解释（PG16/17 语义，须结合类型逐条定性，**不得**把每条依赖都直接认定为"无法删除角色"）：

| deptype | 含义 | 处置方向 |
|---|---|---|
| `o` | 依赖对象的 owner 是该角色 | 须先评估属主转移（人工批准），不能自动 REASSIGN |
| `a` | 因 ACL（权限授予）依赖该角色 | 走精确 REVOKE 后复查 |
| `p` | 系统 pin（内置保护） | 用户角色上正常不应出现，出现须核查 |
| `i` | 内部依赖 | 逐条核查来源 |
| `r` | 分区/引用类依赖 | 逐条核查 |
| `m` / `R` | PG16+ 角色成员关系 / 角色设置相关共享依赖 | 清成员关系、RESET GUC 后复查（以目标大版本官方文档为准） |

规则：输出依赖对象类型、对象 OID、引用角色、依赖类型；发现依赖先识别具体对象与影响范围，**不得自动执行 `REASSIGN OWNED`/`DROP OWNED`，不得直接 DROP ROLE**。

### 10.2 回滚限制与正式流程 FACT

- 禁止 `DROP ROLE bage_ro_audit CASCADE;`（CASCADE 可能连带删除业务对象）。
- `REASSIGN OWNED BY bage_ro_audit TO bage;` 与 `DROP OWNED BY bage_ro_audit;` **只能作为 DBA 审核的特殊处置选项，不得作为自动回滚步骤**。
- 正式回滚顺序：①查依赖 → ②查活动连接 → ③按精确 grantee 撤销本次明确授予的权限（3D.3B.2 第 5 节 REVOKE）→ ④查对象所有权与默认 ACL → ⑤确认无未处理依赖（pg_shdepend 复查 0 并已解释）→ ⑥人工决定是否 `DROP ROLE`（无 CASCADE）→ ⑦全程不改 PUBLIC 全局权限。

---

## 11. PUBLIC 权限风险说明 FACT/INFERENCE

- 本阶段**不生成也不执行** `REVOKE ALL ON DATABASE bage FROM PUBLIC;`，亦不对 PUBLIC 的 schema/table/sequence/TEMP 权限做未经专项影响评估的撤销。
- 原因：PUBLIC 特权可被所有角色继承，全局撤销可能影响现有应用、开发工具、迁移流程及其他连接用户；最小权限必须通过**专门角色的精确授权**实现，而非破坏全局默认。
- 本方案对 public schema 仅拟授 `USAGE`（不授 CREATE）、对 database 仅拟授 `CONNECT`，不触碰既有 PUBLIC 项。
- 边界澄清：`ALTER ROLE bage_ro_audit SET default_transaction_read_only = on` 是**默认事务设置，不是独立、不可绕过的权限边界**（可在事务内 `SET TRANSACTION READ WRITE` 覆盖，见第 5 节）。真正安全性依赖对象 ACL、列级 ACL、角色成员关系与实际有效权限验证；只读 GUC 仅为纵深防御的默认层。

---

## 12. A / B / A-PENDING / C 分类冻结确认 FACT

| 分类 | 数量 | 本阶段处理 | 与 3D.3B.2 一致性 |
|---|---:|---|---|
| A | 40 | 维持整表 SELECT 候选清单 | 未变 |
| A-PENDING | 5 | 继续排除：`agent_runs, approval_requests, task_logs, brands, ai_test_results` | 未变 |
| B | 4 | 维持列级：users(8/10)、api_keys(15/17)、ai_platforms(9/10)、audit_logs(18/19) | 未变 |
| C | 1 | 不授权：`alembic_version` | 未变 |
| 合计 | 50 | 40+5+4+1 | 恒等式成立 |

B 类严格排除项保持：`users.hashed_password`、`users.email`、`api_keys.key_hash`、`api_keys.key_prefix`、`ai_platforms.adapter_key`、`audit_logs.query`。本轮**未因修复 SQL/目录而扩大任何授权范围**；无自动未来表授权、无写权限授权、无 PUBLIC 撤销。UNKNOWN/PENDING 未升级为 PASS。

---

## 13. UNKNOWN / PENDING / BLOCKED 项

| 编号 | 事项 | 状态 | 需要的外部证据 |
|---|---|---|---|
| A-PENDING-1..5 | 5 张 A-PENDING 表内容敏感性 | BLOCKED（待人工） | 业务/合规对不透明载荷与 PII 的定性 |
| PII-PENDING-1 | `users.email` | PENDING | PII 处置决策 |
| UNKNOWN-1 | `audit_logs.query` 内容性质 | UNKNOWN | 采样合规评估（不在本阶段读数据） |
| UNKNOWN-2 | 外部生产数据库主机/别名清单 | UNKNOWN | 运维提供真实主机拓扑；compose 仅证容器内 `postgres:5432`（[docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml#L5-L13)） |
| UNKNOWN-3 | 运维侧仓库之外的角色/连接 | UNKNOWN | DBA 提供实例角色与连接清单 |
| DEP-1 | KMS/Secrets Manager 密码存储与轮换 | DEPENDENCY | 运维 KMS 方案与轮换策略 |
| DEP-2 | 未来迁移账号、对象 owner 与默认 ACL 关系（矩阵项 16） | DEPENDENCY | 迁移流程归属与建号授权 |
| PENDING-PII | 尚未审定的其他 PII/敏感字段 | PENDING | 数据分级清单 |
| BLOCKED-INSERT | 除 organizations 外各表完整 INSERT 探测 | BLOCKED | 逐表 NOT NULL/CHECK/FK/UNIQUE 约束盘点 |
| N/A-1 | 序列权限（当前序列=0） | N/A | 未来引入序列再评估 |

---

## 14. 本阶段文件变更清单 FACT

| 文件 | 类型 | 说明 |
|---|---|---|
| `STAGE_17_T4_P3_PHASE_3D_3B_3_ACL_ROLLBACK_FINAL_CORRECTION_REPORT.md` | 新增（本报告，untracked） | 本阶段唯一仓库新增文件 |
| 3D.3B.1 / 3D.3B.2 等历史报告 | 未修改 | 仅只读引用 |
| 业务/测试/迁移代码、`.env`、compose、配置 | 未修改 | 禁止项 |
| `%TEMP%` 静态检查脚本与输出 | 工作区外临时文件 | 结束删除，不入库 |

---

## 15. 静态验证结果

本阶段采用**不连库**的静态检查（临时 Python 脚本仅读取本报告 Markdown 文本做正则/集合断言，不导入 psycopg2、不发起任何数据库连接、不执行 SQL；脚本位于工作区外 `%TEMP%`，验证后已删除）。脚本最终输出 `RESULT: ALL STATIC ASSERTIONS PASS`、进程 exit=0，共 47 条断言全过。检查项与结果：

| 静态断言 | 结果 |
|---|---|
| 报告中不再出现 `SET LOCAL default_transaction_read_only = off` 可执行模板（仅在"废止"对照中出现并明确标注） | PASS |
| 正确模板含 `SET TRANSACTION READ WRITE` 与 `SHOW transaction_read_only` | PASS |
| 表级查询不含 `aclexplode(relacl)` 取 `column_name`；列级查询走 `pg_attribute.attacl` | PASS |
| 默认权限含 `aclexplode(defaclacl)` 且覆盖 grantee=角色 与 grantee=0(PUBLIC) | PASS |
| 探测 SQL 无 `...` 占位；不完整 INSERT 已标 BLOCKED | PASS |
| 25006 与 42501 分别定性，未混用 | PASS |
| 回滚矩阵 16 项齐全；含 pg_shdepend deptype 解释 | PASS |
| 无 `CASCADE`、无自动 REASSIGN OWNED/DROP OWNED、无 PUBLIC 撤销方案 | PASS |
| 分类 40/5/4/1=50，B 表排除列 6 项均不在授权列 | PASS |
| 所有 GRANT/REVOKE/CREATE ROLE 仍为未执行草案 | PASS |

> 以上均为**静态文本/集合层面 PASS**，不是数据库实测；本阶段未连接数据库执行任何 ACL 或写探测。

---

## 16. 未执行事项声明 FACT

本阶段**未执行**：`CREATE ROLE`/`ALTER ROLE`/`DROP ROLE`、任何 `GRANT`/`REVOKE`、`REASSIGN OWNED`/`DROP OWNED`、任何 DDL/DML、真实 ACL 写探测或列权限探测、Alembic、schema/视图创建；未连接生产库/`bage_e2e`/`bage_ci`，未读取业务数据行；未修改 `.env`/`.env.e2e*`/Docker Compose/PG/Redis 配置，未启停容器/服务，未创建账号或真实密码；未运行浏览器 E2E；未安装/升级/删除依赖；未执行任何 Git 写操作。报告内所有 SQL 均为**未经执行的草案**，正确性仅经官方文档语义与静态断言核对。

---

## 17. 下一阶段建议及明确门禁

### 17.1 结论

**PASS WITH FOLLOW-UP — 静态校正完成，仍有待外部证据事项。**

四项阻断问题（事务读写验证、表级/列级 ACL 拆分、pg_default_acl 展开、探测 SQL 完整化）与回滚目录完整化均已在**静态文档层面修正并通过断言**；但 5 张 A-PENDING、`users.email` PII、`audit_logs.query` UNKNOWN、生产主机拓扑 UNKNOWN、KMS DEPENDENCY、迁移账号 DEPENDENCY、逐表 INSERT BLOCKED 等外部证据未关闭，故不给予无条件 PASS，更不构成数据库实测通过或账号已落地。

### 17.2 进入 Phase 3D.3C（实际建号/授权）的门禁（全部满足才可另行授权启动）

1. 5 张 A-PENDING 与 `users.email` 取得书面人工定性；`audit_logs.query` 完成合规评估。
2. 运维提供生产主机权威清单、实例角色/连接清单（关闭 UNKNOWN-2/3）。
3. KMS 强密码生成与轮换方案就绪（关闭 DEP-1）。
4. 迁移/建号账号归属与默认 ACL 策略明确（关闭 DEP-2、矩阵项 16）。
5. 逐表 INSERT 约束盘点完成，解除 BLOCKED-INSERT（或正式接受仅零行 DML + SELECT 的探测集）。
6. 在受控验证库按第 5.2 模板真实执行 ACL 探测并留存 25006/42501 证据，验证后再谈生产实施。

### 17.3 停止声明

本阶段完成即停止，**不自行进入 Phase 3D.3C 或数据库账号实施阶段**，等待人工验收与单独书面授权。

---

## 附：验收门禁自检（任务书第十三节）

| 门禁项 | 结果 | 依据 |
|---|---|---|
| 不再用 `SET LOCAL default_transaction_read_only=off` | PASS（仅废止对照保留） | 5.1 |
| 正确使用 `SET TRANSACTION READ WRITE` | PASS | 5.2 |
| 检查 `SHOW transaction_read_only` 必须 off | PASS | 5.2 |
| 事务结束驱动状态 IDLE | PASS | 5.3 |
| 表级/列级 ACL 完全分开 | PASS | 6/7 |
| 不再从 `aclexplode(relacl)` 读 column_name | PASS | 6.1/7.1 |
| `defaclacl` 已展开检查 | PASS | 8.3 |
| 默认 ACL 既查创建者也查被授权者 | PASS | 8.2/8.3/8.4 |
| 探测语句完整或显式 BLOCKED | PASS | 9 |
| 区分 25006 与 42501 | PASS | 5.4/9.6 |
| 回滚目录覆盖全部列出项（16 项） | PASS | 10 |
| pg_shdepend 含依赖类型解释 | PASS | 10.1 |
| 不使用 CASCADE | PASS | 10.2 |
| REASSIGN/DROP OWNED 非自动回滚 | PASS | 10.2 |
| 不撤销 PUBLIC 全局权限 | PASS | 11 |
| A/B/A-PENDING/C 分类未扩大 | PASS | 12 |
| UNKNOWN/PENDING 仍明确标记 | PASS | 13 |
| 未执行数据库写操作 | PASS | 16 |
| 未创建角色/改权限 | PASS | 16 |
| 未跑浏览器 E2E | PASS | 16 |
| 未执行 Git 写操作 | PASS | 2/16 |
| 历史工作区文件未被覆盖/删除/清理 | PASS | 2/14 |
| 未把静态验证伪装成真实数据库验证 | PASS | 15/16/17 |
