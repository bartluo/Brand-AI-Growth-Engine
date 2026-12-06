# Stage 17 / T4 / P3 / Phase 3D.3A
# 开发数据库只读审计账号实施前安全核查与最小权限方案设计报告

> 阶段性质：**只读核查 + 实施设计**。本阶段未执行任何 `CREATE ROLE / ALTER ROLE / DROP ROLE / GRANT / REVOKE`，未修改任何对象权限或数据库配置，未运行 Alembic，未启停容器，未连接生产/`bage_e2e`/`bage_ci`。
> 唯一被连接的目标：开发库 `bage @ 127.0.0.1:5434`，且全程强制只读会话。
> 结论标签：**FACT**（有本轮实际查询/文件证据）、**INFERENCE**（由事实推导）、**UNKNOWN**（无法证明）、**BLOCKED**（本阶段被禁止或缺条件）、**PASS/FAIL/N/A**。
> 历史报告仅作背景，所有数据库结论均来自本轮实测，未把历史结论当作本轮证据。

---

## 1. Git 基线与工作区保护记录

### 1.1 基线核对（任务书第二节，实测）

| 项 | 期望 | 实测 | 标签 |
|---|---|---|---|
| Branch | `master` | `master` | FACT |
| HEAD | `45b773ba0f0733ca12df2576ddf35191796b83b6` | `45b773ba0f0733ca12df2576ddf35191796b83b6` | FACT |
| 暂存区 | 空 | `git diff --cached --name-only` 无输出 | FACT |
| tracked-modified | 保留 | 23 个历史 tracked-modified 文件原样存在 | FACT |
| untracked | 保留 | 历史 untracked（`e2e/`、各阶段报告、`.env.e2e.example` 等）原样存在 | FACT |

### 1.2 工作区保护声明（PASS）

- 本阶段**未执行任何 Git 写操作**（无 add/commit/push/reset/checkout/clean/stash/restore/cherry-pick）。FACT
- 未覆盖、删除、重命名、清理或恢复任何历史文件。FACT
- 本阶段新增的仓库文件仅本报告 1 个；只读审计脚本写在系统 TEMP（`%TEMP%\ro_audit_3d3a.py`、`ro_audit2_3d3a.py`），**不在仓库内**，不污染工作区。FACT
- 未修改 `.env`、`.env.e2e`、`.env.e2e.example`、Docker Compose、服务配置、`.gitignore`、backend/frontend、迁移文件。FACT

---

## 2. 数据库连接身份与目标确认

### 2.1 凭据来源（不输出密码）

- [docker-compose.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.yml#L6-L13)：开发容器 `bage-postgres`，镜像 `pgvector/pgvector:pg16`，回环映射 `127.0.0.1:5434:5432`。FACT
- [.env](file:///d:/Brand%20AI%20Growth%20Engine/.env#L2-L6)：`POSTGRES_USER=bage`、`POSTGRES_DB=bage`、`POSTGRES_PORT=5434`（密码值本报告不记录，脚本运行期从 `.env` 读入内存，未打印、未入命令行、未落盘）。FACT

### 2.2 连接期安全控制（任务书第四节，逐条满足）

审计脚本通过 libpq `options` 与 psycopg2 双层强制只读：

```python
options="-c default_transaction_read_only=on -c statement_timeout=30000"
conn.set_session(readonly=True, autocommit=False)
```

并在执行任何审计查询**之前**断言连接目标，断言失败即中止。实测回显（FACT）：

| 检查项 | 实测值 | 判定 |
|---|---|---|
| 客户端连接端点 | `127.0.0.1:5434`（脚本 `conn.info`） | 等于任务书指定开发端点 PASS |
| `current_database()` | `bage` | 是开发库，非 `bage_e2e`/`bage_ci` PASS |
| `current_user` / `session_user` | `bage` / `bage` | FACT |
| `server_version` | `PostgreSQL 16.16 ... (Debian)` | FACT |
| `inet_server_addr()` / `inet_server_port()` | `172.27.0.3` / `5432` | 容器内网地址+容器内端口，经宿主 5434 NAT 到达（INFERENCE：与 compose 桥接映射一致） |
| `inet_client_addr()` | `172.27.0.1` | Docker 网桥网关，符合本机回环转发 FACT |
| `pg_is_in_recovery()` | `False` | 非备库/只读副本 FACT |
| `default_transaction_read_only` | `on` | 只读会话生效 PASS |
| `statement_timeout` | `30s` | 超时生效 PASS |

**目标确认结论（FACT）**：可证明本次连接经开发映射口 5434 到达数据库 `bage`；未连接 `bage_e2e`（5435）、`bage_ci` 或任何生产目标。脚本内置 `assert current_database()=='bage'` 与端口断言，目标不可证明时会立即停止（本次未触发）。

### 2.3 全程只读保证

- 本阶段对数据库执行的语句**全部为 catalog/系统视图 SELECT**（`pg_roles`、`pg_database`、`pg_namespace`、`pg_class`、`aclexplode`、`pg_default_acl`、`pg_policies`、`information_schema` 等）。FACT
- 会话级 `read_only=on` 下任何写语句会被引擎拒绝；本阶段也未尝试任何 DDL/DML/探针。FACT
- 审计脚本两次运行均正常 `conn.close()`，未留下会话副作用。FACT

---

## 3. 现有角色属性矩阵（任务书 5.1）

### 3.1 全实例角色清单（`pg_roles` 实测，FACT）

| rolname | rolsuper | rolcanlogin | rolcreatedb | rolcreaterole | rolreplication | rolbypassrls | connlimit | valid until |
|---|---|---|---|---|---|---|---|---|
| `bage` | **true** | true | **true** | **true** | **true** | **true** | -1（无限制） | 永不过期 |
| `pg_database_owner` | false | false | false | false | false | false | -1 | - |
| `pg_read_all_data` | false | false | false | false | false | false | -1 | - |
| `pg_read_all_settings` | false | false | false | false | false | false | -1 | - |
| `pg_read_all_stats` | false | false | false | false | false | false | -1 | - |
| `pg_stat_scan_tables` | false | false | false | false | false | false | -1 | - |
| `pg_signal_backend` | false | false | false | false | false | false | -1 | - |
| 其余 `pg_*` 预置角色 | false | false | false | false | false | false | -1 | - |

### 3.2 关键结论

- **FACT**：实例内**唯一可登录的业务角色是 `bage`**，且它是 **SUPERUSER**，同时具备 CREATEDB、CREATEROLE、REPLICATION、BYPASSRLS。这是容器镜像用 `POSTGRES_USER=bage` 初始化的默认超级用户形态。
- **FACT**：`pg_auth_members` 成员关系查询 `membership_count=0` —— **当前不存在任何用户自定义角色继承/成员关系**（仅有内置预置角色，无业务 GRANT ROLE）。
- **INFERENCE（风险）**：应用以超级用户身份运行，违反最小权限；任一应用层 SQL 注入或误操作都具备绕过 RLS、改全局配置、建库建角色的能力。这正是引入独立最小权限只读账号的动机，但本阶段不改动 `bage`。
- **FACT**：当前**不存在** `bage_ro_audit`（角色清单无此项），下一阶段为全新创建，无同名冲突。
- **UNKNOWN**：生产环境角色形态未在本阶段授权范围内，无法核对（见第 12 节 UNKNOWN-1）。

---

## 4. 数据库 / Schema / 表 / 序列有效权限矩阵（任务书 5.2–5.5）

> 方法说明：PostgreSQL 的 `has_*_privilege()` 系列不接受伪角色 `PUBLIC` 作为入参（本轮实测报 `role "public" does not exist`）。因此：
> - 具体角色 `bage` 的**有效权限**用 `has_*_privilege('bage', ...)` 实测；
> - **PUBLIC 权限**改用两类证据：① 系统目录 ACL 串（`datacl`/`nspacl`/`relacl`，空 grantee 即 PUBLIC）+ `aclexplode` 展开（grantee=0）；② PG16 内置默认权限规则。
> - 有效权限 = 显式授权 ∪ PUBLIC 继承 ∪ 角色成员继承，三者在下文显式区分。

### 4.1 数据库级权限（5.2，FACT）

`pg_database` 实测：

| datname | owner | datallowconn | datacl |
|---|---|---|---|
| `bage` | `bage` | true | **NULL（无显式 ACL，走内置默认）** |
| `postgres` | `bage` | true | NULL |
| `template1` | `bage` | true | NULL |
| `template0` | `bage` | false | NULL |

- `aclexplode(datacl)` 对 `bage` 库返回 **0 行显式 ACL**（无任何显式 GRANT 记录）。FACT
- `bage` 有效数据库权限（`has_database_privilege` 实测）：`CONNECT=true`、`CREATE=true`、`TEMP=true`。
  - 来源拆解（INFERENCE）：`bage` 是该库 owner，且为超级用户，三者实际全部成立；**并非来自显式 GRANT，也不依赖 PUBLIC**。
- PUBLIC 侧（INFERENCE，依据 PG 内置默认，因 datacl=NULL）：默认 `CONNECT` 授予 PUBLIC、`TEMP`（TEMPORARY）默认授予 PUBLIC；数据库级 `CREATE` **不**默认授予 PUBLIC。
  - 对未来 `bage_ro_audit` 的含义：它作为普通可登录角色，默认即可**继承 PUBLIC 的 CONNECT/TEMP**；设计中仍会**显式 `GRANT CONNECT`** 以做到权限可审计、不隐式依赖 PUBLIC（见第 7 节）。
- 区分小结：本库**无显式授权记录**；当前能观察到的有效权限来自「owner/superuser 身份」与「PUBLIC 内置默认」，**无角色成员继承**（成员数为 0）。

### 4.2 Schema 权限（5.3，FACT）

`pg_namespace` 实测（已过滤 pg_temp/pg_toast）：

| schema | owner | nspacl | 展开后的 ACL 条目 |
|---|---|---|---|
| `public` | `pg_database_owner` | `{=U/pg_database_owner}` | **grantee=PUBLIC，USAGE**（无 CREATE 条目） |
| `vector` | `bage` | `{=U/bage}` | PUBLIC：USAGE |
| `pg_catalog` 等系统 schema | 系统 | 系统默认 | 不纳入业务审计 |

- **FACT（重要）**：`public` schema 的 ACL 仅含 `=U`（PUBLIC=USAGE），**不含 `=C`（PUBLIC 无 CREATE）**。这是 **PostgreSQL 15+ 的新默认行为**（PG15 起撤销了 public schema 的 PUBLIC CREATE）。本实例为 PG16.16，与之一致。
- `has_schema_privilege('bage','public',...)` 实测：`USAGE=true`、`CREATE=true`。
  - 来源拆解（INFERENCE）：`bage` 的 CREATE 来自其超级用户/owner 级能力，**不是**来自 PUBLIC（PUBLIC 在 public schema 已无 CREATE）。
- **对只读账号的含义（INFERENCE）**：新建普通角色默认经 PUBLIC 获得 public schema 的 **USAGE（可见/可进入）**，但**天然没有 schema CREATE**；这与设计目标「禁止业务 Schema CREATE」天然吻合，无需 REVOKE PUBLIC。

### 4.3 表权限（5.4，FACT）

- 业务表总数：**50 张**（`relkind in ('r','p')`，全部在 `public`，全部 `relpersistence='p'` 永久表，无分区子表/无临时表/无 unlogged）。
- **owner 分布：50 张表 100% owner = `bage`，无第二 owner。** FACT
- 每张表 `relacl` 均为 NULL（`aclexplode(relacl)` 显式表 ACL 条目 = 0 行）。FACT
- 逐表有效权限实测（`has_table_privilege('bage', tbl, ...)`，50 张结果一致）：

| 权限 | bage（owner+super） | PUBLIC（依据 relacl=NULL 与内置默认） |
|---|---|---|
| SELECT | 1（true） | **0（无）** |
| INSERT | 1（true） | **0（无）** |
| UPDATE | 1（true） | **0（无）** |
| DELETE | 1（true） | **0（无）** |
| TRUNCATE | 1（true） | **0（无）** |
| REFERENCES | 1（true） | **0（无）** |
| TRIGGER | 1（true） | **0（无）** |

- **FACT（关键安全前提）**：所有业务表 `relacl IS NULL`，意味着**不存在任何授予 PUBLIC 的表级权限，尤其不存在 PUBLIC 的 INSERT/UPDATE/DELETE/TRUNCATE**。普通新建角色在被显式 GRANT 前，对业务表**没有任何表权限**（连 SELECT 都没有）。这使只读账号可以做到「白名单式只给 SELECT」，无需撤销任何 PUBLIC 写权限。
- RLS：`pg_policies` 策略数 = **0**；所有表 `relrowsecurity=false`、`relforcerowsecurity=false`。FACT（当前无行级安全，见第 6.4 敏感数据风险）。
- 50 张表清单（owner 均为 bage，节选核心，完整列表已在审计原始输出）：`users`、`organizations`、`teams`、`brands`、`team_members`、`user_org_members`、`user_brand_permissions`、`audit_logs`、`api_keys`、`ai_platforms`、`ai_call_logs`、`ai_test_results`、`knowledge_documents`、`knowledge_chunks`、`content_strategies`、`content_topics`、`content_clusters`、`content_assets`、`website_audit_pages`、`alembic_version` 等共 50。

### 4.4 序列权限（5.5，FACT）

- `relkind='S'` 序列计数 = **0**。
- 补充核查：`pg_attribute.attidentity IN ('a','d')` 的 identity 列 = **0**，普通列 662 个；identity 表计数 = 0。
- **INFERENCE**：本库主键为应用层生成的 UUID（与 backend 模型使用 `uuid.uuid4`/`uuid-ossp` 一致，扩展见 5.6），**不使用数据库 sequence/identity**。因此当前不存在「只读账号能否修改序列」的实际攻击面，序列授权在当前对象集上为 **N/A**；但方案仍保留未来序列的 SELECT 授权与禁改设计（第 7 节），以防后续引入 serial/identity。

### 4.5 函数与扩展（补充实测，FACT）

- `public` schema 函数 128 个，`prosecdef`（SECURITY DEFINER）计数 = **0**；全部 `proacl IS NULL`（128/128），即走内置默认「PUBLIC 可 EXECUTE」。
- 扩展：`vector 0.8.7`、`uuid-ossp 1.1`、`plpgsql 1.0`，owner 均为 `bage`。
- 非表对象：`relkind='i'`（索引）218 个；无 view/matview（业务侧）。

---

## 5. PUBLIC 权限继承分析（任务书第六节专项）

### 5.1 PUBLIC 在各层级的实际权限（FACT + 规则推导）

| 层级 | PUBLIC 实测/默认权限 | 证据 |
|---|---|---|
| 数据库 `bage` | CONNECT、TEMP（内置默认，datacl=NULL）；无数据库 CREATE | 4.1 |
| Schema `public` | **仅 USAGE，无 CREATE** | nspacl `=U`，PG15+ 默认 |
| Schema `vector` | USAGE | nspacl `=U/bage` |
| 业务表 | **无任何权限**（relacl 全 NULL） | 4.3 |
| 序列 | 无对象（N/A） | 4.4 |
| 函数 | EXECUTE（内置默认，proacl 全 NULL） | 4.5 |

### 5.2 对只读账号的六项专项检查（任务书第六节）

1. **PUBLIC 是否有 INSERT/UPDATE/DELETE 等写权限？**
   - **FACT：没有。** 所有业务表 relacl=NULL，无任何 PUBLIC 表级 ACL；PUBLIC 在 public schema 也无 CREATE。只读账号不会经 PUBLIC 继承到任何写权限。PASS
2. **是否存在角色继承导致的写权限？**
   - **FACT：不存在。** `pg_auth_members` 用户自定义成员关系为 0；设计中 `bage_ro_audit` 也不会被 `GRANT` 任何父角色（尤其不授予 `bage`、`pg_write_*` 类角色）。PASS
3. **是否有 SECURITY DEFINER 函数可间接写库？**
   - **FACT：业务/public schema 下 SECURITY DEFINER = 0。** 无可被借用提权执行写操作的 definer 函数。系统目录函数不提供业务表写路径。PASS（残余说明见第 12 节 R3）
4. **是否有不应暴露给审计账号的敏感 schema？**
   - **FACT：** 业务对象集中在 `public`；`vector` 为扩展 schema（仅类型/函数）；`pg_catalog`/`information_schema` 对任何角色天然可见（系统元数据，非业务数据）。方案只对 `public` 业务表授 SELECT，不另授其他 schema 的对象权限。
5. **是否存在 RLS 策略或数据可见性限制？**
   - **FACT：RLS 策略数 = 0，无任何表启用 RLS。** 因此一旦授予某表 SELECT，只读账号将看到该表**全部行**，无法靠 RLS 做行级脱敏。这是本方案最重要的残余风险（敏感列见 6.4），需在验收时由人工确认可接受，或后续以独立视图/列级 GRANT 收敛（不在本阶段实施）。
6. **TEMP 是否存在 PUBLIC 继承？**
   - **FACT/INFERENCE：** 数据库级 TEMP 默认属 PUBLIC（datacl=NULL 走默认）。`bage_ro_audit` 将能在该库创建**临时表/临时序列**（会话结束自动销毁）。
   - **边界澄清（INFERENCE）**：TEMP 权限只允许在**私有临时 schema `pg_temp_n`** 中创建会话级对象，**不赋予对永久业务表的任何写权限**。临时表写入与永久业务数据写入是两条独立路径；只读账号即使能建 TEMP 表，也不能 INSERT/UPDATE/DELETE 永久业务表（ACL 拒绝，见第 8 节）。若验收要求连 TEMP 都禁止，可在下一阶段显式 `REVOKE TEMP ON DATABASE bage FROM PUBLIC` 后单独评估，但**本阶段被明确禁止 REVOKE PUBLIC，故不实施**，仅登记。

### 5.3 结论（PASS）

**当前 PUBLIC 继承面不包含任何业务写权限**，构建只读账号**不需要、也不会撤销任何 PUBLIC 权限**，满足任务书「不得通过撤销 PUBLIC 权限解决问题」「特别禁止 REVOKE ALL ... FROM PUBLIC」的硬约束。

---

## 6. 默认权限分析（任务书 5.6）

### 6.1 `pg_default_acl` 实测（FACT）

- `SELECT count(*) FROM pg_default_acl` = **0 行**；`aclexplode(defaclacl)` 展开为空。
- **结论（FACT）**：当前实例**没有配置任何 `ALTER DEFAULT PRIVILEGES` 规则**。未来新建对象的权限完全由「创建者角色的内置默认 + PG 版本默认」决定。

### 6.2 对象 owner 分布（未来对象 `FOR ROLE` 候选，FACT）

| relkind | owner | 数量 |
|---|---|---|
| `r`（普通表） | `bage` | 50 |
| `i`（索引） | `bage` | 218 |
| `S`（序列） | — | 0 |

- **FACT**：当前所有关系对象 owner 单一 = `bage`，无多 owner。

### 6.3 未来对象创建者的真实来源（FACT + INFERENCE）

- [deployment/migrate.sh](file:///d:/Brand%20AI%20Growth%20Engine/deployment/migrate.sh#L4-L5)：迁移在 **backend 容器内**执行 `python -m alembic upgrade head`。
- [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml#L9) 与 backend 注入：`POSTGRES_USER` 默认 `bage`；backend 连接串即 `bage`（见 [backend/app/core/config.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py#L52-L57) 运行时拼装）。
- 开发库 13 个 Alembic 版本（`backend/alembic/versions/0001..0013`）建表均由 `bage` 执行 → 与「50 表 owner 全为 bage」互相印证。FACT
- **INFERENCE（生效条件，任务书明确不得假设）**：在「迁移继续以 `bage` 运行」的前提下，未来新增表/序列 owner 仍为 `bage`，此时 `ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public ...` 足以覆盖未来对象。
- **UNKNOWN/条件项**：若未来改用**另一个迁移角色**（例如降权后的 `bage_migrator`）建表，则新对象 owner 变更，针对 `bage` 的默认权限规则**不会**自动作用于新 owner 的对象，必须为**每个实际 owner 各配一条** `ALTER DEFAULT PRIVILEGES FOR ROLE <owner>`。方案在第 7.3 节给出多 owner 模板与生效条件清单，不把 `FOR ROLE bage` 当成万能解。

### 6.4 敏感数据列（仅列名，无行数据，FACT）

`information_schema.columns` 名称匹配（password/secret/token/key/hash）命中 20 列，关键包括：

- `users.hashed_password`（口令哈希）
- `api_keys.key_hash`、`api_keys.key_prefix`、`audit_logs.api_key_id`
- `ai_platforms.adapter_key`（模型平台适配器密钥）
- `ai_test_results.answer_hash/token_usage`、`ai_call_logs.*_tokens`
- 各 `*_hash`（knowledge/website_audit 内容哈希）、`keywords` 类业务列

**INFERENCE（风险 R2）**：因无 RLS、无列级 GRANT，授予整表 SELECT 后只读账号可读取 `hashed_password`、`key_hash`、`adapter_key` 等敏感列。只读账号本身不泄明文口令（存的是哈希），但密钥哈希/适配器密钥属高敏感。本阶段仅设计不实施；第 7.5 节给出可选的列级/视图收敛增强项，列为后续决策，不阻塞基础只读能力。

---

## 7. `bage_ro_audit` 最小权限设计（任务书第六节）

### 7.1 目标属性（与任务书属性表逐项对齐）

| 属性 | 设计值 | 如何保证 |
|---|---|---|
| LOGIN | 是 | `CREATE ROLE ... LOGIN` |
| SUPERUSER | **否** | 不写 SUPERUSER（默认 NOSUPERUSER） |
| CREATEDB | **否** | 默认 NOCREATEDB |
| CREATEROLE | **否** | 默认 NOCREATEROLE |
| REPLICATION | **否** | 默认 NOREPLICATION |
| BYPASSRLS | **否** | 默认 NOBYPASSRLS（当前虽无 RLS，仍显式不留缺口） |
| 表 SELECT | 允许 | 显式 GRANT SELECT（现有 + 默认权限） |
| 表 INSERT/UPDATE/DELETE/TRUNCATE | **禁止** | 不授予；且无 PUBLIC/继承写权限（第 5 章已证） |
| 业务 Schema CREATE | **禁止** | 不授予；PUBLIC 在 public 无 CREATE（PG15+） |
| 序列修改（USAGE/UPDATE） | **禁止** | 仅未来序列授 SELECT，不授 USAGE/UPDATE；当前无序列 |
| 角色继承 | 不继承任何父角色 | 不 GRANT 其它角色给它，独立账号 |
| 连接数 | 受限 | `CONNECTION LIMIT 5`（审计用途，防滥用） |

### 7.2 防护分层（核心原则：ACL 为真实边界，只读参数为辅助）

- **第一性边界 = 对象 ACL**：只读账号对业务表只有 SELECT，缺 INSERT/UPDATE/DELETE/TRUNCATE 权限，即使会话把 `default_transaction_read_only` 关掉，写永久表仍被 PostgreSQL 以 `permission denied` 拒绝。这是不可被会话参数绕过的强制边界。INFERENCE（基于 PG 权限模型 + 第 4/5 章实测的零 PUBLIC 写权限）
- **第二道辅助 = 会话默认只读**：`ALTER ROLE ... SET default_transaction_read_only=on` 让默认事务只读，降低误操作/工具自动写风险；`statement_timeout='30s'` 防长查询拖库。
- 二者关系（任务书 6.1 要求明确）：只读 GUC **不能单独作为只读证明**，真正证明来自 ACL；GUC 提供纵深防御与默认安全姿态。

### 7.3 完整但**未执行**的 SQL 草案（下一阶段 3D.3B 人工授权后执行）

> 以下全部为**设计草案，本阶段未执行**。密码占位符 `<STRONG_PASSWORD_FROM_KMS>` 必须由密钥管理系统生成注入，不得写入仓库；建议同步 `VALID UNTIL` 或纳入轮换策略。执行角色需为具备 CREATEROLE/SUPERUSER 的现有管理员（当前即 `bage`），执行前再次核对 `current_database()='bage'`。

```sql
-- =====================================================================
-- Stage 17 / T4 / P3 / Phase 3D.3B（待授权）— bage_ro_audit 最小只读账号
-- 目标库：bage（执行前 SELECT current_database(); 必须返回 bage）
-- 本文件在 3D.3A 仅为草案，禁止在 3D.3A 执行。
-- =====================================================================

-- 0. 执行前守卫（人工确认，只读查询）
-- SELECT current_database(), current_user, inet_server_addr(), inet_server_port();

-- 1. 创建独立登录角色：全部危险属性显式关闭，限制连接数
CREATE ROLE bage_ro_audit
    WITH LOGIN
         NOSUPERUSER
         NOCREATEDB
         NOCREATEROLE
         NOREPLICATION
         NOBYPASSRLS
         CONNECTION LIMIT 5
         PASSWORD '<STRONG_PASSWORD_FROM_KMS>';

-- 2. 数据库级：仅显式授予 CONNECT（不依赖 PUBLIC 隐式继承，做到可审计）
GRANT CONNECT ON DATABASE bage TO bage_ro_audit;
-- 说明：不 GRANT CREATE/TEMP。TEMP 仍可能经 PUBLIC 默认获得（仅临时 schema，
-- 见报告 5.2-6）；如需彻底禁止 TEMP，需另行评估 REVOKE，本方案不默认 REVOKE PUBLIC。

-- 3. Schema 级：仅 USAGE（进入/可见 schema），不授 CREATE
GRANT USAGE ON SCHEMA public TO bage_ro_audit;
-- vector 为扩展 schema，审计如无需访问向量类型可不对其授权；保持最小化，默认不 GRANT。

-- 4. 现有对象：所有业务表只读 SELECT（50 张，owner=bage）
GRANT SELECT ON ALL TABLES IN SCHEMA public TO bage_ro_audit;
-- 仅 SELECT；不出现 INSERT/UPDATE/DELETE/TRUNCATE/REFERENCES/TRIGGER 任一写/约束权限。

-- 5. 现有序列：当前为 0 个，语句保留为幂等前向兼容（只给 SELECT，不给 USAGE/UPDATE）
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO bage_ro_audit;
-- 注：SELECT ON SEQUENCE 仅允许 currval/读元数据；USAGE（nextval）与 UPDATE（setval）不授予，
-- 因而只读账号不能推进或重置序列。当前无序列，此条在现网为 no-op。

-- 6. 未来对象默认权限：仅对「实际对象 owner」生效。当前 owner=bage，故 FOR ROLE bage。
ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public
    GRANT SELECT ON TABLES TO bage_ro_audit;
ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public
    GRANT SELECT ON SEQUENCES TO bage_ro_audit;
-- 【多 owner 生效条件】若未来迁移改用其他角色 <new_owner> 建表，必须再各加一条：
--   ALTER DEFAULT PRIVILEGES FOR ROLE <new_owner> IN SCHEMA public
--       GRANT SELECT ON TABLES TO bage_ro_audit;
-- 否则 <new_owner> 新建的表不会自动授予只读账号（默认权限按“创建者角色”分别存储）。

-- 7. 会话级纵深防御（默认只读 + 30s 语句超时）；可被会话主动 SET 覆盖，故非唯一边界
ALTER ROLE bage_ro_audit SET default_transaction_read_only = on;
ALTER ROLE bage_ro_audit SET statement_timeout = '30s';

-- 8. 显式不做的事（安全断言，勿执行）：
--   * 不 GRANT bage 或任何 pg_read_all_data/pg_write_* 角色给 bage_ro_audit（避免继承提权）
--   * 不 GRANT CREATE ON SCHEMA public
--   * 不 GRANT INSERT/UPDATE/DELETE/TRUNCATE
--   * 不 REVOKE 任何 PUBLIC 权限（本阶段硬约束；未来如要收紧 TEMP 需单独立项评估）
```

### 7.4 未来对象权限生效条件清单（任务书 6.2-B 要求显式列出）

1. 默认权限规则按「**创建者角色（FOR ROLE）+ schema**」分别存储，只对**该角色之后创建**的对象生效，不回溯已有对象（已有对象靠第 4/5 步 `GRANT ... ALL TABLES`）。
2. 规则必须由 `FOR ROLE bage` 这个角色自身（或其成员/超级用户）建立才有效；当前执行方 `bage` 即对象 owner，满足。
3. 仅当新表由 `bage` 在 `public` 创建时，自动授予 `bage_ro_audit` SELECT；换 owner、换 schema 都需补对应规则。
4. 默认权限**只授 SELECT**，不会带来任何写权限；未来表的写权限仍对只读账号默认拒绝。
5. 每次新增迁移角色/新 schema 后，下一阶段验证（第 9 节）需复查 `pg_default_acl` 与新表实际 ACL，确认覆盖未断。

### 7.5 可选增强（不在本阶段实施，供验收决策）

- **列级收敛**：对 `users.hashed_password`、`api_keys.key_hash`、`ai_platforms.adapter_key` 等改授列级 SELECT 或经脱敏视图授权，撤销整表 SELECT。代价是视图维护与应用查询兼容，需单独立项（对应风险 R2）。
- **禁 TEMP**：`REVOKE TEMP ON DATABASE bage FROM PUBLIC` 后再按需授予特定角色——因触碰 PUBLIC，本阶段禁止，仅登记。
- **行级可见性**：未来若引入多租户隔离诉求，启用 RLS 并对只读账号设计策略（当前无 RLS）。

---

## 8. `default_transaction_read_only` 保护边界（任务书 6.1）

| 问题 | 结论 | 标签 |
|---|---|---|
| 该设置是否允许会话主动覆盖？ | **允许。** 拥有相应权限的会话可 `SET default_transaction_read_only=off`（或 `SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE`）；角色级 `ALTER ROLE ... SET` 只是登录默认值，不是强制锁。超级用户亦可覆盖。 | FACT（PG 语义） |
| 关闭只读后 ACL 是否仍阻止永久表写入？ | **是。** `bage_ro_audit` 无 INSERT/UPDATE/DELETE/TRUNCATE 表权限，即便事务切回 read write，写永久业务表仍报 `permission denied for relation ...`，语句失败、无数据变更。真实边界是 ACL。 | INFERENCE（基于权限模型 + 第 4/5 章零 PUBLIC 写权限实测），待 3D.3B 探针实证（BLOCKED 本阶段） |
| TEMP 对象与永久表写入区别？ | TEMP 写作用于会话私有 `pg_temp_n`，受数据库 TEMP 权限控制（当前经 PUBLIC 默认拥有）；永久业务表写受表 ACL 控制。两者独立，能建 TEMP ≠ 能写业务表。 | FACT/INFERENCE，见 5.2-6 |
| 如何验证只读账号改不了业务数据？ | 第 9.3 节写入探针：在独立事务中尝试各写操作，断言全部 `permission denied`/只读错误并 `ROLLBACK`；再做一次「关掉只读 GUC 后仍被 ACL 拒绝」的对照实验。 | 设计完成，执行 BLOCKED |
| 只读 GUC 能否单独证明只读？ | **不能。** 必须以对象 ACL 为准，GUC 仅纵深防御。 | FACT（任务书与 PG 模型一致要求） |

---

## 9. 只读验证测试方案（任务书第七节，**本阶段不执行**，供 3D.3B）

> 全部探针以 `bage_ro_audit` 连接；写探针在 `BEGIN ... ROLLBACK` 独立事务内执行，失败即回滚，绝不留数据。连接仍先核对 `current_database()='bage'`。

### 9.1 账号属性验证（只读目录查询）

```sql
SELECT rolname, rolsuper, rolcanlogin, rolcreatedb, rolcreaterole,
       rolreplication, rolbypassrls, rolconnlimit
FROM pg_roles WHERE rolname='bage_ro_audit';
-- 期望：login=t，其余 super/createdb/createrole/repl/bypassrls 全 f，connlimit=5
SELECT member, role FROM pg_auth_members  -- 期望：bage_ro_audit 无任何父角色
  JOIN pg_roles r1 ON r1.oid=member JOIN pg_roles r2 ON r2.oid=roleid
 WHERE r1.rolname='bage_ro_audit';
```

### 9.2 读取验证（不输出敏感行明细，只取计数/元数据）

```sql
SELECT count(*) FROM organizations;
SELECT count(*) FROM users;        -- 仅计数，不 SELECT 敏感列
SELECT count(*) FROM brands;
SELECT count(*) FROM audit_logs;
SELECT to_regclass('public.alembic_version');            -- 核心表可见性
SELECT column_name FROM information_schema.columns
 WHERE table_schema='public' AND table_name='users';     -- 元数据可读
-- 期望：以上 SELECT 成功；序列在当前库 N/A（无序列）。
```

### 9.3 写入拒绝验证（每个独立事务，断言失败 + ROLLBACK）

```sql
-- 对一张可丢弃影响小的表做探针（建议在事务内，最终 ROLLBACK）
BEGIN;
INSERT INTO organizations (id) VALUES ('00000000-0000-0000-0000-000000000000');
-- 期望错误：permission denied for table organizations
ROLLBACK;

BEGIN; UPDATE users SET username=username WHERE false; ROLLBACK;  -- 期望 permission denied
BEGIN; DELETE FROM brands WHERE false;                  ROLLBACK;  -- 期望 permission denied
BEGIN; TRUNCATE TABLE audit_logs;                       ROLLBACK;  -- 期望 permission denied
BEGIN; CREATE TABLE public._ro_probe(id int);           ROLLBACK;  -- 期望 schema CREATE permission denied
-- 序列探针（当前无序列，N/A；若未来有序列 seq_x）：
BEGIN; SELECT setval('public.seq_x', 1);                ROLLBACK;  -- 期望 permission denied
BEGIN; SELECT nextval('public.seq_x');                  ROLLBACK;  -- 期望 permission denied（未授 USAGE）
```
通过判据：每条均返回权限类错误（SQLSTATE `42501` 或只读事务 `25006`），且 `ROLLBACK` 后表行数/内容与探针前一致（用 9.2 计数前后对比）。

### 9.4 事务只读验证（任务书 7.4 三项）

1. 新建连接后 `SHOW default_transaction_read_only;` 期望 `on`；`SHOW statement_timeout;` 期望 `30s`。
2. 对照实验：`SET default_transaction_read_only=off;` 后再尝试 9.3 的 INSERT —— **期望仍被 ACL 拒绝（42501）**，证明 ACL 独立生效、不依赖 GUC。
3. TEMP 区分：`CREATE TEMP TABLE t_probe(x int);` 期望成功（私有临时 schema）；随后 `INSERT INTO public.organizations ...` 仍期望失败——证明 TEMP 可用不等于永久表可写。结束会话确认临时表自动消失。

### 9.5 应用回归验证（任务书 7.5，3D.3B 执行）

- 以原 `bage` 连接跑应用健康检查/关键 API（组织、品牌、AI 任务只读+写入冒烟），确认**未改动 `bage` 角色本身**（本方案只新建角色 + 对新角色 GRANT，不动 `bage` 权限）。
- 确认 Alembic 迁移权限不变：迁移仍以 `bage` 运行（[migrate.sh](file:///d:/Brand%20AI%20Growth%20Engine/deployment/migrate.sh#L4-L5)），新角色不参与迁移、不持有任何对象所有权。
- 确认测试库配置不受影响：`.env`/CI 的 `bage`、`bage_ci`、`bage_e2e` 账号均未被修改；本方案 GRANT 仅作用于开发库 `bage` 内的新角色。
- 回归前后对比 `pg_roles`/`pg_class` owner，确认无对象 owner 漂移、无 `bage` 属性变化。

---

## 10. 应用回归方案（任务书 7.5 的落点汇总）

| 回归对象 | 为何不受影响 | 验证方式 | 标签 |
|---|---|---|---|
| 原 `bage` 应用连接 | 方案只 `CREATE ROLE bage_ro_audit` 并对**该新角色** GRANT，不 ALTER/REVOKE `bage` | 对比执行前后 `pg_roles WHERE rolname='bage'` 行完全一致 | INFERENCE，待 3D.3B |
| API 功能 | 应用仍用 `bage`，新角色不被应用引用 | 关键接口冒烟 | BLOCKED 本阶段 |
| 测试数据库配置 | 不修改 `.env*`/CI/compose；变更仅限库内 ACL | 配置文件 diff 为空（本阶段已确保零改动） | FACT（本阶段零改动） |
| Alembic 迁移权限 | 新角色无 CREATE/无所有权，迁移仍走 `bage` | `alembic current/heads` 以 `bage` 正常 | BLOCKED 本阶段 |
| 对象所有权 | 不 REASSIGN、不 DROP，50 表 owner 保持 bage | 复查 `pg_class.relowner` | INFERENCE |

---

## 11. 回滚方案（任务书第八节，**未执行**，可审计、不止 DROP ROLE）

> 原则：先撤销默认权限与对象授权（解除依赖），再删登录角色；提供「保留角色仅禁用登录」的温和回滚与「彻底删除」两级方案。所有语句先做存在性/依赖检查。

### 11.1 执行前依赖检查（只读）

```sql
-- 1) 该角色是否拥有对象（期望 0；若有则不能直接 DROP，需先 REASSIGN）
SELECT relkind, count(*) FROM pg_class c JOIN pg_roles r ON r.oid=c.relowner
 WHERE r.rolname='bage_ro_audit' GROUP BY 1;
-- 2) 是否被其它角色继承（期望 0）
SELECT r1.rolname AS member FROM pg_auth_members m
 JOIN pg_roles r1 ON r1.oid=m.member JOIN pg_roles r2 ON r2.oid=m.roleid
 WHERE r2.rolname='bage_ro_audit';
-- 3) 当前是否有活跃连接（有则先终止，仅在确认无业务使用后）
SELECT pid, usename, application_name FROM pg_stat_activity WHERE usename='bage_ro_audit';
-- 4) 现存默认权限规则
SELECT pg_get_userbyid(defaclrole), defaclobjtype, defaclacl
  FROM pg_default_acl
 WHERE pg_get_userbyid(defaclrole)='bage';
```

### 11.2 一级回滚（保留角色、立即封禁，可逆，推荐首选）

```sql
-- 撤销默认权限（未来对象不再自动授权）
ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public REVOKE SELECT ON TABLES    FROM bage_ro_audit;
ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public REVOKE SELECT ON SEQUENCES FROM bage_ro_audit;
-- 撤销现有对象授权
REVOKE SELECT ON ALL TABLES    IN SCHEMA public FROM bage_ro_audit;
REVOKE SELECT ON ALL SEQUENCES IN SCHEMA public FROM bage_ro_audit;
REVOKE USAGE   ON SCHEMA public                  FROM bage_ro_audit;
REVOKE CONNECT ON DATABASE bage                  FROM bage_ro_audit;
-- 禁用登录并关闭会话默认设置（角色仍在，便于排查/再启用）
ALTER ROLE bage_ro_audit NOLOGIN;
ALTER ROLE bage_ro_audit RESET default_transaction_read_only;
ALTER ROLE bage_ro_audit RESET statement_timeout;
```

### 11.3 二级回滚（彻底删除，仅在 11.1 确认无依赖后）

```sql
-- 前置：先完成 11.2 全部 REVOKE；确认 11.1-1) 对象数=0、11.1-2) 成员数=0
-- 若仍持有对象（理论上不会，因从未授其建对象权限）：先 REASSIGN OWNED BY bage_ro_audit TO bage;
-- 若有残留归属：DROP OWNED BY bage_ro_audit;  -- 仅清理其名下权限/对象，需人工复核
-- 终止残留连接（确认无业务后）：
-- SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename='bage_ro_audit';
DROP ROLE IF EXISTS bage_ro_audit;
```

### 11.4 回滚安全性说明

- **FACT/INFERENCE**：本方案从不向 `bage_ro_audit` 授予建对象/建角色能力，故它不会拥有任何对象、不会成为其它角色父角色，正常路径下 11.1 依赖检查应为 0，可安全 DROP。
- 回滚**完全不触碰 PUBLIC**，不改变既有公共继承关系，满足任务书特别禁令。
- 回滚不影响 `bage` 与应用：所有 REVOKE 的 grantee 都是 `bage_ro_audit`。
- 每级回滚后用第 9.1/9.2 节只读查询复核权限确实收回。

---

## 12. UNKNOWN 与 BLOCKED 清单

### 12.1 UNKNOWN

| 编号 | 内容 | 现状与所需外部条件 |
|---|---|---|
| **UNKNOWN-1** | 生产数据库 Host/端点**无权威来源** | 本轮专项复查（仓库只读）结论维持 UNKNOWN：全仓仅有回环 `127.0.0.1:5434/5435`、CI `localhost`、容器内服务名 `postgres:5432`（[docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml#L5-L18) 无 ports 发布）；无任何云 RDS 域名、真实公网/私网 IP 或可解析生产主机名；无 terraform/ansible/k8s/helm 等 IaC；`yourbrand.ai`、`prod-db.internal`、`10.0.8.11` 均为显式标注的占位/测试值。需从**仓库外**取得：云控制台（ECS/RDS/VPC/安全组）、KMS 中的生产环境变量、外部 IaC 仓库、运维交接确认。未据域名猜测、未改 `E2E_DENY_DB_HOSTS`、未把服务名当完整端点。 |
| **UNKNOWN-2** | 真实机器端到端环境注入未实证 | 承接前序阶段，本阶段未做真实部署/E2E，只读账号在真实运行链路中的连接串注入方式（密钥下发）待 3D.3B 及后续阶段验证。 |
| **R2（敏感列暴露面）** | 无 RLS、无列级权限下整表 SELECT 可读敏感列 | 见 6.4；本阶段只设计列级/视图收敛增强项，是否实施需人工决策。 |
| **多 owner 假设** | 未来迁移角色若变更，默认权限覆盖会断 | 见 6.3/7.4；当前 owner 单一为 bage（FACT），但无法保证未来不变，方案给了多 owner 模板与复查要求。 |

### 12.2 BLOCKED（本阶段被任务书禁止，未执行）

- 所有写/DDL 类：`CREATE/ALTER/DROP ROLE`、`GRANT/REVOKE`、对象权限与数据库配置修改、Alembic migration —— 均**未执行**，仅产出第 7/11 节草案。BLOCKED
- 第 9 节全部验证探针（写入拒绝、只读 GUC 对照、TEMP 区分、应用回归）—— 设计完成，**执行留待 3D.3B 授权**。BLOCKED
- 连接生产库、`bage_e2e`、`bage_ci` —— 未连接。BLOCKED
- 容器/服务启停、真实浏览器 E2E、F1–F5 —— 未执行。BLOCKED
- 任何 Git 写操作 —— 未执行。BLOCKED

### 12.3 残余风险登记

- **R1（既有事实，本阶段不动）**：应用账号 `bage` 为 SUPERUSER 且全危险属性开启，最小权限不足。引入只读账号不解决应用自身降权问题，需另行立项（超出本阶段范围，不得顺手改 `bage`）。
- **R3（低）**：128 个 public 函数默认 PUBLIC EXECUTE，但 SECURITY DEFINER=0、无业务写路径，当前不构成提权；若未来新增 SECURITY DEFINER 函数需重新评估对只读账号的影响。
- **R4（低）**：只读账号默认经 PUBLIC 拥有 TEMP（仅临时 schema）；不影响永久表，但若验收要求零 TEMP 需触碰 PUBLIC REVOKE，已登记未实施。

---

## 13. 下一阶段实施建议（Phase 3D.3B 输入）

1. **人工授权后**，在开发库 `bage` 由具备 CREATEROLE 的管理员按第 7.3 节顺序执行；密码由 KMS 生成，禁止入库。
2. 执行前后均跑第 11.1 节依赖检查与第 9.1 节属性核对，留存对比证据。
3. 严格按第 9 节做读/写/只读 GUC 对照/TEMP 四类验证，写入探针全部 `ROLLBACK`，并做表行数前后对比证明零数据变更。
4. 按第 10 节做 `bage` 应用与 Alembic 回归，确认零 owner 漂移、零 `bage` 属性变化。
5. 将「未来迁移角色/新 schema 变更 → 必须补 `ALTER DEFAULT PRIVILEGES FOR ROLE <new_owner>`」写入迁移评审检查项，防止默认权限覆盖断裂（对应多 owner 条件）。
6. 敏感列收敛（R2）、禁 TEMP（R4）、应用账号降权（R1）单独立项，不与只读账号创建捆绑，避免一次变更过大。
7. UNKNOWN-1/UNKNOWN-2 不在 3D.3B 范围内闭环，需运维/云平台外部输入；在此之前不得宣称生产端点清单已确认。

---

## 14. 验收标准对照（任务书第十一节）

| 验收项 | 结论 | 证据 |
|---|---|---|
| 开发数据库连接目标得到确认 | **PASS** | 第 2 节，db=bage@5434，断言守卫 |
| 所有数据库查询均为只读 | **PASS** | read_only 会话 + 仅 catalog SELECT，第 2.3 节 |
| PUBLIC 权限继承分析完整 | **PASS** | 第 5 章，六层逐项 + 六项专项，确认零 PUBLIC 写权限 |
| 当前表与未来表默认权限分析完整 | **PASS** | 第 4.3/6 章，relacl 全 NULL、pg_default_acl=0、owner 单一、多 owner 条件 |
| 只读账号设计不依赖撤销 PUBLIC | **PASS** | 第 7 章无任何 REVOKE PUBLIC；第 5.3 节论证 |
| 事务只读与 ACL 保护边界解释准确 | **PASS** | 第 8 章四问，ACL 为真边界、GUC 可覆盖 |
| SQL 草案完整且可回滚 | **PASS** | 第 7.3 创建/授权草案 + 第 11 章两级回滚 + 依赖检查 |
| 不影响现有 `bage` 应用账号 | **PASS（设计层面）** | 只新建角色并对新角色 GRANT，不动 `bage`；运行时回归留 3D.3B（BLOCKED） |
| 未执行任何数据库写操作 | **PASS** | 全程零 DDL/DML/GRANT/REVOKE |
| 未操作容器和服务 | **PASS** | 仅连接已运行实例，未启停 |
| 未运行真实 E2E | **PASS** | 未执行 |
| 未执行 Git 写操作 | **PASS** | 第 1.2 节，暂存区始终为空 |
| 历史工作区完整保留 | **PASS** | 23 tracked-modified + 全部 untracked 原样，仅新增本报告 |

**总体结论：PASS（设计与只读调查维度）。** 本阶段交付了一份基于本轮真实只读权限调查、不依赖撤销 PUBLIC、不改动现有 `bage` 账号、附带完整 SQL/验证/回滚草案、可在下一阶段安全实施的只读审计账号方案。所有运行时探针与实际授权动作按任务书 BLOCKED，留待 Phase 3D.3B 人工授权。

> 结论边界：本报告的 PASS 仅证明「调查真实、设计最小且可回滚、不动现有账号与 PUBLIC」；**不**证明只读账号已创建、写入拒绝已运行时实证（待 3D.3B）、UNKNOWN-1/UNKNOWN-2 已解除、应用账号已降权或任何真实 E2E/F1–F5 通过。
