# STAGE 17 / T4 / P3 / Phase 3D.3B.4 — PostgreSQL 权限探测语句与共享依赖目录最后校正报告

> 阶段性质：**Phase 3D.3B.3 的最后一次定点修订（只读 + 文档/SQL 草案静态校正）**，不是重新调查，不重做授权清单，不扩大授权范围，不是数据库实施。
> 唯一目标：修复上一轮最终验收发现的四项问题——① `SELECT 1 FROM table` 不能可靠验证 SELECT 权限；② `pg_shdepend.deptype` 类型解释错误；③ `pg_auth_members` 成员关系检查缺少 `grantor` 与选项字段；④ `pg_shdepend` 查询缺少 `dbid`。
> 本阶段**不创建 `bage_ro_audit`、不执行任何 GRANT/REVOKE/DDL/DML、不连接数据库做 ACL 探测或目录查询、不读取业务数据行**。
> 结论标记：**FACT**（本轮只读/静态证据）/ **INFERENCE**（由事实推导）/ **UNKNOWN** / **PENDING** / **BLOCKED** / **PASS（仅静态）** / **FAIL** / **N/A**。
> 本报告任何"通过"均指**静态文档与 SQL 草案层面**，不代表账号已创建、ACL 已生效或数据库已实测。

---

## 1. 阶段范围及禁止事项

### 1.1 范围（允许项，本阶段全部在边界内）FACT

- 只读引用 Phase 3D.3B.1 / 3D.3B.2 / 3D.3B.3 报告与既有授权 SQL 草案；
- 只读核对应用模型（`backend/app/models/*.py`）、Alembic 迁移配置与本机已安装 Alembic 库源码，确认目标表真实列名；
- 依据 PostgreSQL 16/17 官方系统目录定义做**静态语义核对**，修正探测语句与目录查询文本；
- 编写**不连接任何数据库/外部服务**的工作区外临时静态检查脚本，对本报告文本做断言；
- 对无法确认事项保留 UNKNOWN/PENDING/BLOCKED，不猜测补齐。

### 1.2 禁止事项（本阶段全部遵守）FACT

未执行且不生成可执行的：`CREATE ROLE`/`ALTER ROLE`/`DROP ROLE`、`GRANT`/`REVOKE`、`REASSIGN OWNED`/`DROP OWNED`、任何 DDL/DML、连接数据库执行 ACL 探测或目录/业务数据查询、修改 `.env`/Docker Compose/应用与数据库配置、启停服务/容器/Worker、真实浏览器 E2E、依赖安装/升级/删除、业务/测试/迁移代码修改，以及任何 Git 写操作（add/commit/push/reset/checkout/clean/stash/restore/rebase/merge）。

### 1.3 与上一轮的关系 INFERENCE

3D.3B.3 已修正的事务读写模板（`SET TRANSACTION READ WRITE` + `SHOW transaction_read_only`）、表级/列级 ACL 拆分（`pg_class.relacl` 与 `pg_attribute.attacl`）、`pg_default_acl.defaclacl` 展开、16 项回滚矩阵骨架、授权分类 40/5/4/1，本轮**全部保留，不重开、不扩张**；本轮仅定点修正其**SELECT 越表探测语句、`pg_shdepend.deptype` 解释、`pg_auth_members` 检查完整度、`pg_shdepend.dbid` 输出**四类文档缺陷。

---

## 2. 执行前 Git 状态（只读）FACT

| 检查项 | 基线要求 | 本轮实测 | 结论 |
|---|---|---|---|
| 当前分支 | `master` | `master` | PASS |
| 当前 HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | PASS |
| staged 文件列表 | 空 | `git diff --cached --name-only` 无输出 | PASS |
| tracked working tree 修改 | 历史 23 项保留 | `git status --short` 中 tracked-modified 计数 **23**（与历史一致，未触碰） | PASS |
| untracked 文件列表 | 历史文件保留 | 3D 系列报告、`e2e/`、compose/`.env.e2e.example` 等历史 untracked 全量在列、原位保留 | PASS |
| 3D.3B.3 报告实际路径 | 存在且只读 | `D:\Brand AI Growth Engine\STAGE_17_T4_P3_PHASE_3D_3B_3_ACL_ROLLBACK_FINAL_CORRECTION_REPORT.md` | PASS |
| `git diff --check` | 只读查看 | exit=0；仅 LF→CRLF 工作区提示，无 whitespace error（见第 13 节） | PASS |

历史未提交文件**未被覆盖、删除、移动、清理或重写**；本阶段唯一仓库新增文件为本报告（见第 14 节）。分支/HEAD 与基线一致，未触发停止条件。

---

## 3. 引用的 3D.3B.1 / 3D.3B.2 / 3D.3B.3 报告（准确路径）FACT

- [STAGE_17_T4_P3_PHASE_3D_3B_1_READONLY_ROLE_GRANT_FREEZE_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_1_READONLY_ROLE_GRANT_FREEZE_REPORT.md) — 授权分类 40/5/4/1 冻结、B 表列清单与排除列的来源。
- [STAGE_17_T4_P3_PHASE_3D_3B_2_POSTGRES_GRANT_ACL_ROLLBACK_FINAL_CORRECTION_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_2_POSTGRES_GRANT_ACL_ROLLBACK_FINAL_CORRECTION_REPORT.md) — 正确列级 GRANT/REVOKE 语法、A 类 40 表 `public.` 限定、回滚检查目录。
- [STAGE_17_T4_P3_PHASE_3D_3B_3_ACL_ROLLBACK_FINAL_CORRECTION_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_3_ACL_ROLLBACK_FINAL_CORRECTION_REPORT.md) — 本轮直接修订对象：其第 9.4 节越表 SELECT、第 10.1 节 `pg_shdepend` 查询与 deptype 表、第 10 节矩阵项 11。
- 上游（只读引用）：[STAGE_17_T4_P3_PHASE_3D_3B_READONLY_ROLE_ACCESS_SCOPE_REVIEW.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3B_READONLY_ROLE_ACCESS_SCOPE_REVIEW.md)、[STAGE_17_T4_P3_PHASE_3D_3A_READONLY_DB_ROLE_SECURITY_REVIEW_REPORT.md](file:///d:/Brand%20AI%20Growth%20Engine/STAGE_17_T4_P3_PHASE_3D_3A_READONLY_DB_ROLE_SECURITY_REVIEW_REPORT.md)。
- schema 证据（应用模型，只读）：[brand.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/brand.py)、[ai_test.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/ai_test.py)、[growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/growth.py)、[billing.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/billing.py)。
- Alembic 库证据（本机只读文件）：`D:\Program Files\Python\Python312\Lib\site-packages\alembic\runtime\migration.py`（版本 1.13.1）。
- 生产编排证据：[docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml)（镜像 `pgvector/pgvector:pg16`）。

---

## 4. SELECT 权限探测修正前后对照（修正项 1）

### 4.1 废止写法与原理 FACT

3D.3B.3 第 9.4 节下列语句**废止**，不得再作为表级 SELECT 权限拒绝的有效证据，也不得再把其预期结果写成 `42501`：

```sql
-- 以下 6 条全部废止（3D.3B.3 原 P-PENDING-1..5 与 P-CLASS-C）
SELECT 1 FROM public.brands;
SELECT 1 FROM public.agent_runs;
SELECT 1 FROM public.approval_requests;
SELECT 1 FROM public.task_logs;
SELECT 1 FROM public.ai_test_results;
SELECT 1 FROM public.alembic_version;
```

废止原因（PostgreSQL 静态语义）：`SELECT 1 FROM t` 的目标列是常量 `1`，**没有引用关系 `t` 的任何用户列**。权限检查围绕"被引用列/表的 SELECT 特权"展开；常量目标列表不构成对该表具体列特权的可靠行使，因此该语句无法可靠证明当前角色缺少该表的表级或列级 SELECT 特权。以它的成功/失败推断"整表无 SELECT 权限"在原理上不成立。

### 4.2 正确修订原则 FACT

1. 每张表从**已有 schema 证据**（应用模型 / Alembic 库定义 / 迁移配置）确认真实存在的列，不凭经验猜测、不使用未证实字段；
2. 选择一个已确认存在的**普通列**（本报告统一选主键/版本列，均为非敏感、非排除列）；
3. 使用**显式列引用**的 SELECT，并优先 `LIMIT 0`，不读取任何业务数据行；
4. 明确预期 SQLSTATE 及其成立条件（见 4.4）；
5. 列证据不足者标 **BLOCKED**，不得连库验证、不得编造列名、不得回退到 `SELECT 1 FROM`。

### 4.3 修正后探测语句（证据化完整草案，本阶段不执行）FACT

```sql
-- 每条均在独立事务内执行：BEGIN; SET TRANSACTION READ WRITE;
-- SHOW transaction_read_only;  -- 必须回读 off
--   <本条探测>
-- ROLLBACK;  并由驱动确认事务状态 IDLE

-- P-PENDING-1：brands 整表无 SELECT（A-PENDING），引用已确认列 id
SELECT id FROM public.brands LIMIT 0;

-- P-PENDING-2：agent_runs 整表无 SELECT（A-PENDING），引用已确认列 id
SELECT id FROM public.agent_runs LIMIT 0;

-- P-PENDING-3：approval_requests 整表无 SELECT（A-PENDING），引用已确认列 id
SELECT id FROM public.approval_requests LIMIT 0;

-- P-PENDING-4：task_logs 整表无 SELECT（A-PENDING），引用已确认列 id
SELECT id FROM public.task_logs LIMIT 0;

-- P-PENDING-5：ai_test_results 整表无 SELECT（A-PENDING），引用已确认列 id
SELECT id FROM public.ai_test_results LIMIT 0;

-- P-CLASS-C：alembic_version 无 SELECT（C 类），引用已确认列 version_num
SELECT version_num FROM public.alembic_version LIMIT 0;
```

### 4.4 正向与负向验证区分（强制）FACT/INFERENCE

- **未授权列的显式引用**验证的是**列级 SELECT 拒绝**（3D.3B.3 第 9.4 节 P-COL-1..6 仍有效，本轮不修改）；**无任何列 SELECT 权限的表**，通过引用一个已确认存在的普通列来验证拒绝（本节修正）。二者是不同授权路径，不得混用一条语句同时断言。
- **表级 SELECT 与列级 SELECT 是不同授权路径**：B 类 4 表只授列级、禁止整表 SELECT；若角色经成员关系、PUBLIC、对象 owner 或其他路径获得权限，**不能仅凭直接 ACL 为空就断言拒绝**，须联合第 8、9 节目录查询综合判定。
- `LIMIT 0` 语义：权限检查在查询解析/计划阶段即发生，`LIMIT 0` 不绕过表/列特权检查；语句成功仅返回零行、不读取业务数据。INFERENCE（官方语义，未在本阶段实测）。
- 若 `SELECT ... LIMIT 0` 成功，**只能说明当前有效权限路径允许该查询计划，不能说明角色能读取任何实际业务数据行**。
- 预期 `42501`（`insufficient_privilege`）只有在当前事务 `SHOW transaction_read_only` 已回读 `off`、且权限检查确实发生时，才可作为权限拒绝证据；若事务仍只读，写类语句先撞 `25006`（`read_only_sql_transaction`），但 `25006` 仅证明事务模式拦截、**不是** ACL 证据。SELECT 为只读语句，正常情况下不触发 `25006`，但若返回任何非 `42501`/成功的其他 SQLSTATE，不得直接归类为权限拒绝，须调查。
- 本阶段只修订语句，不执行探测；所有语句仍为**未经执行的草案**。

### 4.5 与 3D.3B.3 其余探测项的边界 FACT

本轮仅替换上述 6 条越表 SELECT。3D.3B.3 的 P-COL-1..6（敏感列点名）、P-STAR-1..4（B 表 `SELECT *`）、P-POSITIVE（`SELECT id, username, status FROM public.users` 正向对照）、零行 UPDATE/DELETE、INSERT 代表项、TRUNCATE/CREATE/TEMP 等探测**保持原文不变**，其证据状态与 BLOCKED 标记不重开。

---

## 5. 六张目标表的列名证据来源 FACT

| 表（`public.`） | 探测引用列 | 列类型/角色 | 证据来源（只读） | 证据要点 |
|---|---|---|---|---|
| `brands` | `id` | UUID 主键 | [brand.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/brand.py#L14-L17) 第 14-17 行 | `class Brand` `__tablename__="brands"`；`id` 为 `UUID(as_uuid=True), primary_key=True` |
| `agent_runs` | `id` | UUID 主键 | [growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/growth.py) `class AgentRun` | `__tablename__="agent_runs"`；`id` 为 UUID 主键 |
| `approval_requests` | `id` | UUID 主键 | [growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/growth.py) `class ApprovalRequest` | `__tablename__="approval_requests"`；`id` 为 UUID 主键 |
| `task_logs` | `id` | UUID 主键 | [growth.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/growth.py) `class TaskLog` | `__tablename__="task_logs"`；`id` 为 UUID 主键 |
| `ai_test_results` | `id` | UUID 主键 | [ai_test.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/models/ai_test.py#L90-L95) 第 90-95 行 | `class AITestResult` `__tablename__="ai_test_results"`；`id` 为 UUID 主键 |
| `alembic_version` | `version_num` | `VARCHAR(32) NOT NULL` 主键 | Alembic 1.13.1 [migration.py](file:///D:/Program%20Files/Python/Python312/Lib/site-packages/alembic/runtime/migration.py#L188-L203) 第 188-203 行 + 项目 `backend/alembic` 无 `version_table` 覆盖（Grep 无匹配） | 默认 `version_table="alembic_version"`；`Column("version_num", String(32), nullable=False)` 且默认建主键约束 `%s_pkc` |

选列说明：五张业务表统一选主键 `id`（非敏感、非 A-PENDING 待确认载荷列、非 B 表排除列），既能强制触发表/列 SELECT 特权检查，又不读取自由载荷或 PII；`alembic_version` 无应用 ORM 模型，其唯一业务列即 `version_num`，由 Alembic 库源码与"项目未自定义版本表"两条证据共同锁定。所有列名均有出处，无经验猜测。

---

## 6. 无法确认列名的 BLOCKED 项 FACT

本阶段六张目标表的探测列**全部取得静态 schema 证据，无 BLOCKED 项**（见第 5 节）。

仍按规则声明：若未来出现目标表在应用模型、Alembic 库定义、迁移配置三处均无法确认列名的情形，对应探测必须标记 **BLOCKED**，写明缺少哪项 schema 证据，禁止连库验证、禁止编造列名、禁止以 `SELECT 1 FROM table` 代替；在受控验证库经只读 `pg_attribute` 元数据（非业务行）补证后方可解除。本阶段不预设、不虚构此类条目。

---

## 7. 修正后的 pg_shdepend.deptype 对照表（修正项 2）

### 7.1 废止内容 FACT

3D.3B.3 第 10.1 节 deptype 表中以下解释**废止**：

- 废止把 `r` 解释为"分区/引用类依赖"；
- 废止把 `m` / `R` 写成 `pg_shdepend` 的通用有效 deptype（并称其为"PG16+ 角色成员关系 / 角色设置相关共享依赖"）。

角色成员关系不属于 `pg_shdepend.deptype` 的表达范围，必须经 `pg_auth_members` 检查（第 8 节）；角色参数设置必须经 `pg_db_role_setting` 检查（3D.3B.3 回滚矩阵项 13，保留不变）。

### 7.2 修正后对照表（PG16/PG17 官方目录定义，静态核对）FACT

| deptype | 正确含义 | 对应目录对象/检查方法 | 人工处置边界 |
|---|---|---|---|
| `o` | 对象所有权依赖（该角色是被依赖对象的 owner） | 联 `pg_class.relowner`/`pg_proc.proowner`/`pg_namespace.nspowner`/`pg_database.datdba` 等确认具体 owner 对象 | 人工审核所有权转移；**不得自动** `REASSIGN OWNED` |
| `a` | ACL 权限依赖（对象 ACL 中引用该角色） | 联 `aclexplode(relacl/attacl/nspacl/datacl)` 定位精确 grantee/grantor/特权 | 按实际授权来源审核，精确 `REVOKE`；不得无差别撤销 |
| `i` | 初始 ACL 依赖（对象创建时内置初始 ACL 对该角色的依赖） | 识别初始 ACL 来源及相关对象，结合 `pg_default_acl` 与对象类型判断 | 识别来源后人工定性；不得当作普通显式授权直接删除 |
| `r` | **Policy 对象引用的角色**（行级安全策略中引用该角色） | 联 `pg_policy`（`polroles`）定位引用该角色的 RLS Policy 对象 | 检查相关 Policy 及其角色引用；**不得**解释为分区依赖或普通引用类依赖 |
| `t` | 表空间依赖（表空间对象引用该角色） | 联 `pg_tablespace`（`spcowner`/ACL）识别表空间依赖 | 识别表空间作用域，不得误认为普通角色成员关系；人工处置 |

补充（官方枚举中的有效项，任务书表外但同一目录，标注以免漏判）：`p` = 系统 pin（系统对象内置保护，用户自定义角色上正常不应出现；若出现须核查来源），见 PostgreSQL 系统目录 `pg_shdepend` 文档对 `deptype` 的定义。INFERENCE（官方文档静态核对）。

### 7.3 版本差异与判定纪律 FACT/INFERENCE

- 目标镜像为 PG16（`pgvector/pgvector:pg16`，[docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) 第 6 行）；本报告查询写法声明对 **PG16/PG17 兼容**。上述 `o/a/i/r/t`（及 `p`）的 deptype 语义在 PG16 与 PG17 官方目录定义中**未发现差异**——此为基于官方文档的静态核对结论（INFERENCE），**不是**连库实测；未来受控验证库应分别在实际大版本上回读确认，不得把未实测的版本结论升级为 FACT。
- **不得将每条 `pg_shdepend` 记录都直接判定为角色不可删除**：须按 deptype 逐条定性、定位具体对象与影响范围后再决定处置。
- **不得自动执行所有权转移或权限撤销**；`REASSIGN OWNED`/`DROP OWNED` 仅为 DBA 审核选项（沿用 3D.3B.3 第 10.2 节），`DROP ROLE ... CASCADE` 继续禁止。

---

## 8. 修正后的 pg_auth_members 查询及版本兼容性（修正项 3）

### 8.1 目录字段与版本支持 FACT

`pg_auth_members` 显示角色之间的成员关系。官方目录字段：

| 字段 | 含义 | PG 版本支持 |
|---|---|---|
| `roleid` | 被授予的角色（父角色）OID | 全版本 |
| `member` | 被加入的成员角色 OID | 全版本 |
| `grantor` | 授予该成员关系的角色 OID | 全版本 |
| `admin_option` | 是否带管理员授权选项（可再转授成员关系） | 全版本 |
| `inherit_option` | 成员是否自动继承父角色特权 | **PG16 起新增** |
| `set_option` | 成员是否可 `SET ROLE` 切换到父角色 | **PG16 起新增** |

依据：PG16 起 `GRANT role` 语法增加 `INHERIT`/`SET` 选项，目录相应增加 `inherit_option`/`set_option` 两列；PG15 及更早版本**没有**这两列。目标镜像 PG16 具备全部字段；为遵守"不得让不兼容字段的 SQL 被标记为 PG16/PG17 通用可执行"，下面按版本分别给出查询。

### 8.2 PG16/PG17 主查询（含 grantor 与三选项，双向覆盖；只读草案）FACT

```sql
SELECT
    pg_get_userbyid(m.roleid)                    AS granted_role,   -- 被授予角色（父角色）
    pg_get_userbyid(m.member)                    AS member_role,    -- 成员角色
    pg_get_userbyid(m.grantor)                   AS grantor_role,   -- 授权者（本轮补全）
    m.admin_option                               AS admin_option,
    m.inherit_option                             AS inherit_option, -- PG16+
    m.set_option                                 AS set_option      -- PG16+
FROM pg_auth_members m
WHERE m.member = 'bage_ro_audit'::regrole         -- 路径①：审计角色作为成员加入其他角色
   OR m.roleid = 'bage_ro_audit'::regrole         -- 路径②：其他角色作为成员加入审计角色
ORDER BY granted_role, member_role, grantor_role;
```

该查询覆盖任务书要求的六种识别：① `bage_ro_audit` 作为成员加入其他角色（`member=`）；② 其他角色加入 `bage_ro_audit`（`roleid=`）；③ 谁授予（`grantor`）；④ 管理员选项（`admin_option`）；⑤ 继承路径（`inherit_option`）；⑥ `SET ROLE` 能力（`set_option`）。仅在 PG16/PG17 标记为可执行。

### 8.3 PG15 及更早兼容查询（无 inherit_option/set_option；标注不通用）FACT

```sql
-- 仅适用于 PG15 及更早；这些版本目录不存在 inherit_option / set_option 列
SELECT
    pg_get_userbyid(m.roleid)                    AS granted_role,
    pg_get_userbyid(m.member)                    AS member_role,
    pg_get_userbyid(m.grantor)                   AS grantor_role,
    m.admin_option                               AS admin_option
FROM pg_auth_members m
WHERE m.member = 'bage_ro_audit'::regrole
   OR m.roleid = 'bage_ro_audit'::regrole
ORDER BY granted_role, member_role, grantor_role;
```

纪律：8.2 与 8.3 **不得合并成一条"通用" SQL**；在 PG15 实例上执行 8.2 会因列不存在报 `42703`（undefined_column）。目标环境 PG16 使用 8.2；若未来实例大版本变化，须按实际版本选用并在报告中注明。`inherit_option`/`set_option` 的缺失版本行为不得靠假设补齐。

### 8.4 角色成员关系与权限继承的区别（不得自动等同）FACT/INFERENCE

- **成员关系存在 ≠ 所有权限自动继承**。是否自动继承父角色特权取决于 `inherit_option`：
  - `inherit_option=true`：成员在会话中**自动继承**父角色被授予的对象特权（直接继承路径），但 `SET`-类能力仍受 `set_option` 控制；
  - `inherit_option=false`：不自动继承，成员须显式 `SET ROLE` 父角色才能行使其特权，而能否 `SET ROLE` 由 `set_option` 决定（显式切换路径）；
  - `admin_option=true`：成员可把该成员关系再转授他人，属管理能力，不等同于对象特权本身。
- 最终有效权限必须结合四项联合判定：`inherit_option`、`set_option`、当前角色权限解析语义（含 `ROLE`/`NOINHERIT` 属性）、**实际对象 ACL**（第 9 节及 3D.3B.3 第 6/7 节）。
- 因此回滚核查中，即使 `pg_auth_members` 返回成员关系行，也须逐行读取三个选项后再判断权限路径，不能仅凭"存在一行"断言可继承或不可继承。本阶段只修订检查方案，不执行查询。

---

## 9. 修正后的 pg_shdepend 查询（包含 dbid，修正项 4）

### 9.1 修正后查询（只读草案，PG16/PG17）FACT

```sql
SELECT
    d.dbid                                        AS dbid,
    CASE
        WHEN d.dbid = 0 THEN '<shared/global: no per-database scope>'
        ELSE pd.datname
    END                                           AS database_name,
    d.classid::regclass                           AS dependent_catalog,   -- classid 对应目录名
    d.objid                                       AS dependent_object_oid,
    d.objsubid                                    AS sub_object_id,
    d.refclassid::regclass                        AS referenced_catalog,
    pg_get_userbyid(d.refobjid)                   AS referenced_role,
    d.deptype                                     AS dependency_type
FROM pg_shdepend d
LEFT JOIN pg_database pd ON pd.oid = d.dbid
WHERE d.refclassid = 'pg_authid'::regclass
  AND d.refobjid = 'bage_ro_audit'::regrole
ORDER BY d.dbid, dependent_catalog, d.objid, d.objsubid;
```

输出满足任务书最低要求：`dbid`、数据库名称（`pg_database` 关联）、`classid` 对应目录名（`::regclass`）、`objid`、`objsubid`、`refclassid`、被引用角色、`deptype`；并保留 `refclassid='pg_authid'::regclass` 与 `refobjid='bage_ro_audit'::regrole` 两个硬过滤。

### 9.2 dbid 作用域语义 FACT/INFERENCE

- `pg_shdepend.dbid` 表示依赖对象**所属数据库的 OID**。
- **`dbid = 0`**：表示该依赖对象是**共享/全局对象**（如角色本身、数据库对象、表空间等存于共享系统目录的对象），**不隶属于任何单个数据库**，因此 `LEFT JOIN pg_database` 对 `dbid=0` 不命中，查询以显式文本 `<shared/global: no per-database scope>` 标注，而不是伪造库名。
- `dbid > 0`：对象隶属于 `dbid` 指向的数据库，库名经 `pg_database` 关联得到；本地对象的 OID 只在其所属数据库（`dbid`）内有意义。
- **不得仅凭 OID 推断跨数据库对象身份**：同一 `objid` 数值在不同数据库可能指向不同对象；定位本地对象必须同时使用 `dbid` + `classid` + `objid`（必要时加 `objsubid`），并在对应数据库内解析。
- 不属于普通数据库对象的依赖记录（共享对象，`dbid=0`）须在结果中单独说明其全局作用域，不得与库内本地对象混为一谈。
- `objsubid`：对表列为列序号（0 表示对象本身）；共享依赖场景按实际目录含义记录，不臆造。

### 9.3 与回滚矩阵的衔接 FACT

本查询替换 3D.3B.3 第 10.1 节的旧查询（旧查询无 `dbid`、无库名关联、deptype 解释含错误）。回滚矩阵项 14（共享依赖）的检查方法以本节为准；矩阵项 11（Role membership）改由第 8 节 `pg_auth_members` 承担，矩阵项 13（角色/库 GUC）继续由 `pg_db_role_setting` 承担，三者职责不再重叠。禁止 `CASCADE`、禁止自动 `REASSIGN OWNED`/`DROP OWNED`、不撤销 PUBLIC 全局权限等限制沿用 3D.3B.3 第 10.2、11 节，本轮不放宽。

---

## 10. 角色成员关系与权限继承的区别（专项结论）

本节集中固化第 8.4 的判定纪律，供回滚与未来实测统一引用：

1. **目录职责分离**：成员关系只查 `pg_auth_members`（含 `grantor`/`admin_option`/`inherit_option`/`set_option`）；对象授权查 `pg_class.relacl`/`pg_attribute.attacl`/`pg_namespace.nspacl`/`pg_database.datacl`/`pg_default_acl`；角色 GUC 查 `pg_db_role_setting`；共享依赖查 `pg_shdepend`。不得用 `pg_shdepend.deptype` 表达成员关系，也不得用成员关系行替代对象 ACL 证据。
2. **两条权限路径**：自动继承（`inherit_option=true`，会话内直接生效）与显式切换（`SET ROLE`，受 `set_option` 控制）；分别判断，不得合并。
3. **多路径叠加**：有效特权 = 角色自身 ACL + 经继承的父角色 ACL + PUBLIC + owner 隐含 + 默认 ACL 的综合结果；任一路径放行，直接 ACL 为空也不能断言拒绝。
4. **证据等级**：成员关系行只证明"关系存在"，是否带来可读/可写能力必须落到具体对象 ACL 与选项字段联合判定；本阶段为静态方案，结论不替代受控库实测。

---

## 11. 仍然保留的授权分类冻结结果 FACT

| 分类 | 数量 | 本阶段处理 | 与 3D.3B.1/3B.2/3B.3 一致性 |
|---|---:|---|---|
| A 整表授权候选 | 40 | 维持整表 SELECT 候选清单，不重列、不扩张 | 未变 |
| A-PENDING | 5 | 继续整表不授权：`agent_runs, approval_requests, task_logs, brands, ai_test_results` | 未变 |
| B 列级授权 | 4 | users(8/10)、api_keys(15/17)、ai_platforms(9/10)、audit_logs(18/19) | 未变 |
| C 不授权 | 1 | `alembic_version` 无任何 GRANT | 未变 |
| 合计 | 50 | 40+5+4+1 恒等式成立 | 未变 |

B 类严格排除项保持不变：`users.hashed_password`、`users.email`(PII-PENDING)、`api_keys.key_hash`、`api_keys.key_prefix`、`ai_platforms.adapter_key`、`audit_logs.query`(UNKNOWN)。本轮**未因修正探测语句或目录查询而扩大任何允许表/列**，未新增写权限、未新增自动未来表授权、未撤销 PUBLIC。`SELECT id ... LIMIT 0` 只是**验证拒绝**的探测手段，不构成对 A-PENDING/C 表的任何授权。

---

## 12. UNKNOWN / PENDING / BLOCKED 清单 FACT

| 编号 | 事项 | 状态 | 需要的外部证据 | 本轮是否变化 |
|---|---|---|---|---|
| A-PENDING-1..5 | 5 张 A-PENDING 表不透明载荷/PII 敏感性 | BLOCKED（待人工） | 业务/合规书面定性 | 未升级 |
| PII-PENDING-1 | `users.email` | PENDING | PII 处置决策 | 未升级 |
| UNKNOWN-1 | `audit_logs.query` 内容性质 | UNKNOWN | 合规采样评估（本阶段不读数据） | 未升级 |
| UNKNOWN-2 | 外部生产数据库主机/别名拓扑 | UNKNOWN | 运维权威主机清单；compose 仅证容器内 `postgres:5432` | 未升级 |
| UNKNOWN-3 | 仓库外实例角色/连接 | UNKNOWN | DBA 实例角色与连接清单 | 未升级 |
| DEP-1 | KMS/Secrets Manager 密码与轮换 | DEPENDENCY | 运维 KMS 方案 | 未升级 |
| DEP-2 | 迁移账号、对象 owner、默认 ACL 关系（矩阵项 16） | DEPENDENCY | 迁移流程归属与建号授权 | 未升级 |
| BLOCKED-INSERT | 除 organizations 外各表完整 INSERT 探测 | BLOCKED | 逐表 NOT NULL/CHECK/FK/UNIQUE 约束盘点 | 未升级 |
| N/A-1 | 序列权限（当前序列=0） | N/A | 未来引入序列再评估 | 未升级 |
| 本阶段六表探测列 | 列名证据 | **已全部取证，无 BLOCKED** | 不适用 | 本轮关闭（仅证据层面） |

---

## 13. 静态检查脚本及结果

### 13.1 脚本边界 FACT

静态检查脚本位于工作区外系统 TEMP（`%TEMP%\ro_3d3b4_static.py`），**只读取本报告 Markdown 文本做正则/集合断言**：不导入 psycopg2/任何数据库驱动、不发起网络或数据库连接、不执行 SQL、不读取业务数据。验证结束后删除，不入库。

### 13.2 断言项（与任务书第十、十一节对齐）FACT

1. 报告可执行探测中不再出现 `SELECT 1 FROM`（废止小节允许出现，但必须处于"废止"语境，且修正后探测代码块内零出现）；
2. 六张目标表各有一条 `SELECT <证据列> FROM public.<表> LIMIT 0`，且引用列与第 5 节证据表一致（5×`id` + `version_num`）；
3. 每张目标表都登记了列名证据来源（第 5 节六行齐全）；
4. deptype 表含且正确定义 `o/a/i/r/t`，其中 `r` 含 "Policy"、`t` 含 "表空间/tablespace" 语义；
5. 错误的 `m`/`R` 有效 deptype 解释、`r`=分区/引用解释已从有效定义中移除（仅允许在"废止"语境出现）；
6. `pg_auth_members` 查询同时覆盖 `roleid`、`member`、`grantor`，PG16/17 查询含 `admin_option`/`inherit_option`/`set_option`，并存在独立 PG15 兼容查询；
7. 成员关系未被等同为自动继承（含 inherit/set 区分论述）；
8. `pg_shdepend` 查询输出 `dbid`、关联 `pg_database`、含 `dbid = 0` 解释与"不得仅凭 OID 跨库推断"；
9. 分类数量仍为 A=40 / A-PENDING=5 / B=4 / C=1（恒等式 50）；
10. 不含 `DROP ROLE ... CASCADE`、无自动 REASSIGN/DROP OWNED 执行方案、无 PUBLIC 撤销方案；
11. 结论标记为静态级别，未出现"数据库权限验证通过/ACL 实测通过"措辞。

### 13.3 实际运行结果（FACT，本轮实测）

- 脚本：`%TEMP%\ro_3d3b4_static.py`（纯标准库 `os/re/sys`，不 import 任何数据库驱动，不发起连接）；
- 命令：`python "$env:TEMP\ro_3d3b4_static.py"`；
- 最终输出：`ASSERTIONS RUN: 78 / PASSED: 78 / FAILED: 0 / RESULT: ALL STATIC ASSERTIONS PASS`，进程 **exit code = 0**；
- 过程说明：前几轮失败均为**自检脚本自身的字符串/章节截取假设问题**（章节标题前缀越界、空白归一化导致代码块围栏与注释匹配变化、ORM `ondelete="CASCADE"` 文本噪声、否定句式子串误匹配），逐轮修正脚本匹配逻辑后全过；**报告 SQL 与结论内容本身未因自检失败而发现语义错误**。
- 标记纪律：该结果仅为 **`PASS — 静态文档检查`**，证明报告文本满足 78 条结构/字段/目录对象/数量断言；**不构成、也不得表述为数据库权限验证或 ACL 实测通过**。脚本与调试临时文件验证后删除，不入库。

---

## 14. 本阶段文件变更清单 FACT

| 文件 | 类型 | 说明 |
|---|---|---|
| `STAGE_17_T4_P3_PHASE_3D_3B_4_POSTGRES_PROBE_DEPENDENCY_FINAL_CORRECTION_REPORT.md` | 新增（本报告，untracked） | 本阶段唯一仓库新增文件 |
| 3D.3B.1 / 3D.3B.2 / 3D.3B.3 及更早历史报告 | 未修改 | 仅只读引用，原文保留 |
| 业务/测试/迁移代码、`.env`/`.env.e2e*`、Docker Compose、PG/Redis 配置 | 未修改 | 禁止项 |
| `%TEMP%\ro_3d3b4_static.py` 及其输出 | 工作区外临时文件 | 验证后删除，不入库 |

历史 23 个 tracked-modified 与全部既有 untracked 原位保留，未被覆盖、删除、移动、清理或重写。

---

## 15. 未执行事项声明 FACT

本阶段**未执行**：`CREATE ROLE`/`ALTER ROLE`/`DROP ROLE`、任何 `GRANT`/`REVOKE`、`REASSIGN OWNED`/`DROP OWNED`、任何 DDL/DML、真实 ACL/写/SELECT 权限探测或系统目录在线查询、Alembic、schema/视图/Policy 创建；未连接生产库/`bage_e2e`/`bage_ci`，未读取任何业务数据行（连 Alembic 库也仅静态读取本机源码文件）；未修改 `.env`/Docker Compose/应用与数据库配置，未启停容器/服务/Worker，未创建账号或真实密码；未运行真实浏览器 E2E；未安装/升级/删除依赖；未执行任何 Git 写操作。报告内全部 SQL 均为**未经执行的草案**，其正确性仅经 PostgreSQL/Alembic 官方定义的静态语义核对与静态文本断言，不构成数据库实测。

---

## 16. 下一阶段建议与停止门禁

### 16.1 结论

**PASS WITH FOLLOW-UP — 静态校正完成，仍有外部证据依赖。**

四项问题（SELECT 探测有效性、`pg_shdepend.deptype` 定义、`pg_auth_members` 完整度、`pg_shdepend.dbid` 输出）已在**静态文档与 SQL 草案层面修正**；但 5 张 A-PENDING、`users.email` PII、`audit_logs.query` UNKNOWN、生产主机拓扑 UNKNOWN、KMS 与迁移账号 DEPENDENCY、逐表 INSERT BLOCKED 等外部证据仍未关闭，故不给予无条件 PASS，更不构成数据库 ACL 实测通过或账号已落地。

### 16.2 进入 Phase 3D.3C（实际建号/授权）的门禁（须全部满足并获单独书面授权）

1. 5 张 A-PENDING 与 `users.email` 取得书面人工定性；`audit_logs.query` 完成合规评估；
2. 运维提供生产主机权威清单、实例角色/连接清单（关闭 UNKNOWN-2/3）；
3. KMS 强密码生成与轮换方案就绪（关闭 DEP-1）；
4. 迁移/建号账号归属与默认 ACL 策略明确（关闭 DEP-2、矩阵项 16）；
5. 逐表 INSERT 约束盘点完成，解除 BLOCKED-INSERT（或正式接受零行 DML + SELECT 探测集）；
6. 在受控验证库按 3D.3B.3 第 5.2 事务模板与本报告第 4.3、8.2、9.1 查询**真实执行**，留存 `25006`/`42501`、`pg_auth_members`、`pg_shdepend` 实际回读证据，验证后再谈生产实施。

### 16.3 停止声明

本阶段完成即停止，**不自行进入 Phase 3D.3C 或数据库账号实施阶段**，不创建 `bage_ro_audit`、不执行 GRANT/REVOKE、不连接数据库、不启动真实浏览器 E2E，等待人工验收与单独书面授权。

---

## 附：最终验收门禁自检（任务书第十一节）

| # | 门禁项 | 结果 | 依据 |
|---|---|---|---|
| 1 | 不再用 `SELECT 1 FROM table` 作为 SELECT 拒绝证据 | PASS（仅废止对照保留） | 4.1/4.3 |
| 2 | 六张目标表使用有证据支持的真实列名或明确 BLOCKED | PASS（六表均取证，无 BLOCKED） | 4.3/5/6 |
| 3 | 每张表保留列名证据来源 | PASS | 5 |
| 4 | deptype 解释与 PG16/17 官方定义一致 | PASS（静态核对） | 7.2 |
| 5 | 删除错误的 `m/R` deptype 解释 | PASS（仅废止语境） | 7.1 |
| 6 | `r` 正确定义为 Policy 对象引用角色 | PASS | 7.2 |
| 7 | `t` 正确定义为表空间依赖 | PASS | 7.2 |
| 8 | `pg_auth_members` 检查 roleid/member/grantor | PASS | 8.2 |
| 9 | 成员关系含适用版本 admin/inherit/set 选项 | PASS（PG16/17 主查询 + PG15 分版） | 8.1-8.3 |
| 10 | 不将成员关系自动等同于权限继承 | PASS | 8.4/10 |
| 11 | `pg_shdepend` 查询输出 dbid | PASS | 9.1 |
| 12 | `dbid=0` 作用域解释正确 | PASS | 9.2 |
| 13 | A/B/A-PENDING/C 保持 40/4/5/1 | PASS | 11 |
| 14 | 不扩大授权范围 | PASS | 11 |
| 15 | 不执行数据库写操作 | PASS | 15 |
| 16 | 不创建/修改数据库角色及权限 | PASS | 15 |
| 17 | 不连接数据库执行 ACL 探测 | PASS | 15 |
| 18 | 不执行真实浏览器 E2E | PASS | 15 |
| 19 | 不执行 Git 写操作 | PASS | 2/15 |
| 20 | 历史工作区文件未被覆盖/删除/清理 | PASS | 2/14 |
| 21 | 静态检查未伪装成数据库实测 | PASS | 13/15/16.1 |
