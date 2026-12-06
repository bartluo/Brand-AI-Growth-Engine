# Stage 17 / T4 / P3 / Phase 3D.1 — E2E 隔离阻塞项专项调查与闭环设计 报告

- 任务编号：Stage 17 / T4 / P3 / Phase 3D.1
- 前序阶段：Phase 3D（独立 E2E 基础设施与隔离门禁），结论 **PASS WITH BLOCKED ITEMS**
- 基线分支 / HEAD：`master` @ `45b773ba0f0733ca12df2576ddf35191796b83b6`
- 报告生成时间：2026-12-04（Asia/Shanghai）
- 本阶段性质：**纯调查 + 闭环设计，零环境变更、零 Git 写、零持久化数据库写**
- 标注图例：**FACT**（命令/查询直接观测）/ **INFERENCE**（基于事实的推断）/ **PASS** / **FAIL** / **BLOCKED** / **UNKNOWN**
- 脱敏约定：所有密码、JWT、API Key、Redis `requirepass` 一律以 `***REDACTED***` 表示，终端与本报告均不出现真实值。

> 说明：本报告全部数据库证据均通过**只读事务**（建连后、任何业务查询前置 `set_session(readonly=True)`）采集；写探针在 `SAVEPOINT` 内执行且预期被拒绝、随即回滚，未产生任何持久化变更。一次性审计脚本置于系统 TEMP 目录，取证后已永久删除，不进入工作区。

---

## 1. 执行摘要

本阶段对 Phase 3D 遗留的两个事项做了只读取证与可执行闭环设计，未实施任何环境变更。

- **BLOCKED-1（开发库缺少非管理员只读账号）— 根因已坐实（FACT）**：开发库 `127.0.0.1:5434/bage` 中 `pg_roles` 仅存在**一个**可登录角色 `bage`，且 `rolsuper/rolcreatedb/rolcreaterole/rolreplication/rolbypassrls` 全部为 `True`，对 public schema 与 6 张核心表持有全部 DML/DDL 权限。库内**不存在任何非管理员只读账号**。当前只读保障只来自"会话级只读事务"，并非"角色级不可写"，故 BLOCKED 状态成立。
- **UNKNOWN-1（生产 host 清单未知）— 边界已查明、结论收敛为受控 UNKNOWN（FACT）**：仓库**确实存在**生产编排 [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml)（修正 Phase 3D "仓库无生产配置" 的表述），但生产 PostgreSQL 服务**没有任何 `ports:` 映射**，仅在 Docker 内部网络以服务名 `postgres:5432` 可达；全仓库（含 nginx、部署/备份脚本、CI）均无外部生产 DB 的 IP/主机名/RDS 端点。因此"权威外部生产 host 清单"在当前仓库内**客观不存在**，无法在不接触真实生产环境的前提下枚举，UNKNOWN 不能仅靠仓库内工作转为 PASS。
- 本阶段产出两套**待授权实施**的闭环方案：① 开发库非管理员只读账号 `bage_ro_audit`（最小权限 + 默认权限 + 双层只读）的建立、验证、回滚 SQL 与步骤；② 生产 host 显式拒绝清单的 fail-closed 配置化设计（`E2E_DENY_DB_HOSTS`，默认拒绝优先、空集不削弱保护）及其验证/回滚。
- 合规：全程零 `CREATE/ALTER/DROP ROLE`、零 `GRANT/REVOKE`、零 DDL/DML 持久化、零容器启停、零 migration、零 Git 写、零真实浏览器 E2E。

**总体判定：调查与设计 PASS；两个阻塞项的"实际解除"仍 BLOCKED（需后续在明确授权窗口执行本报告方案并复跑验证）。** 本阶段不进入 Phase 3E。

---

## 2. 授权边界与方法

### 2.1 实际执行 vs 禁止项（合规自检）

| 禁止项 | 本阶段是否触碰 | 证据 |
|---|---|---|
| CREATE/ALTER/DROP ROLE、GRANT、REVOKE、改密码/权限/配置 | 否 | 仅 `SELECT` 系统目录；写探针被只读事务拒绝 |
| 改生产环境变量 / 开发 `.env` / `.env.e2e` / Compose / 门禁代码 | 否 | 无任何受控文件写操作（见第 11 节 Git 状态） |
| 启动/停止容器、执行 migration | 否 | 仅 `docker ps` 只读查看；容器均为本阶段前已在运行 |
| INSERT/UPDATE/DELETE/TRUNCATE/DROP、清理历史数据 | 否 | 只读事务 + 写探针回滚；开发基线计数前后不变 |
| 真实浏览器 E2E | 否 | 未运行 |
| Git 写操作 | 否 | 仅 `rev-parse/status/diff` 只读 |

- **FACT** 数据库访问仅使用既有连接：开发库用既有 `bage` 账号、E2E 库用既有 `bage_e2e_owner` 账号，且全程只读事务。
- **FACT** 审计脚本 `%TEMP%\bage_ro_audit.py` 取证后已删除（删除工具确认 permanent delete，工作区无残留）。

### 2.2 采集方法（可复现）

1. 进程环境变量注入连接参数（密码不入命令行字面量、不回显）。
2. `psycopg2.connect(...)` 后**立即** `conn.set_session(readonly=True, autocommit=False)`，再执行查询。
3. 查询 `pg_roles` / `pg_auth_members` / `has_database_privilege` / `has_schema_privilege` / `has_table_privilege` / `pg_default_acl` / `information_schema` / `pg_extension`。
4. 写探针：`SAVEPOINT` 内尝试 `CREATE TEMP TABLE` 与 `INSERT ... DEFAULT VALUES`，捕获预期拒绝后 `ROLLBACK TO SAVEPOINT`。
5. 复核 `current_setting('transaction_read_only')` 探针前后均为 `on`。

---

## 3. Git 基线与工作区只读核验

命令（只读，退出码 0）：

```text
git rev-parse --abbrev-ref HEAD   -> master
git rev-parse HEAD                -> 45b773ba0f0733ca12df2576ddf35191796b83b6
git diff --cached --name-only     -> (empty=ok)
git status --porcelain --untracked-files=no
```

- **FACT** 分支 `master`、HEAD 与基线完全一致，暂存区为空，未执行任何 Git 写。
- **FACT** 工作区存在 22 个 tracked-modified 文件（`backend/app/auth/middleware.py`、`backend/app/auth/resolver.py`、`frontend/...` 等），均为**历史遗留改动、非本阶段产生**；本阶段未修改其中任何一个，也未修改任何 tracked 文件。
- **FACT** 本阶段唯一新增产物为本报告（新文件）；TEMP 审计脚本已删除，不在工作区。

---

## 4. 调查事项一：开发数据库角色与权限（BLOCKED-1 根因取证）

连接身份（只读事务，退出码 0）：

```text
session: ('bage', 'bage', 'bage', '172.27.0.3/32', 5432)
transaction_read_only = on
```

> 技术说明：经 `127.0.0.1:5434` 主机映射进入容器后，`inet_server_addr()/port()` 返回容器内网 `172.27.0.3/32` 与容器内端口 5432，属 Docker 端口映射预期语义；主机侧 5434 由连接参数保证。

### 4.1 全部可登录角色（是否已有只读账号）

```text
('bage', rolsuper=True, rolcreatedb=True, rolcreaterole=True, rolcanlogin=True)
```

- **FACT** 开发库**仅有一个**可登录角色 `bage`，且为 superuser。**不存在任何非管理员/只读登录账号** —— 这是 BLOCKED-1 的直接根因。

### 4.2 目标角色属性（pg_roles）

```text
('bage', rolsuper=True, rolcreaterole=True, rolcreatedb=True, rolcanlogin=True,
        rolreplication=True, rolbypassrls=True, rolconnlimit=-1)
```

- **FACT** `bage` 具备超管、建库、建角色、复制、绕过 RLS 的全部高危属性，无连接数限制。

### 4.3 角色成员关系

```text
pg_auth_members: (无任何角色成员关系)
```

- **FACT** 无角色嵌套/组继承，`bage` 的权限来自其自身 superuser 属性而非角色继承。

### 4.4 库/Schema/表权限

```text
database bage : CONNECT=True  CREATE=True  TEMPORARY=True
schema public : USAGE=True    CREATE=True
table DML (6 张核心表): SELECT/INSERT/UPDATE/DELETE 全部 True
  audit_logs, brands, organizations, teams, user_brand_permissions, users
pg_default_acl: (空)
public tables = 50 ; extensions = plpgsql, uuid-ossp, vector
```

- **FACT** `bage` 对库、schema、表均持有写权限；无 `pg_default_acl` 条目（默认权限未做收敛）。

### 4.5 开发基线计数（只读，前后不变佐证零写入）

```text
organizations = 2387
brands        = 1951
users         = 1766
```

- **FACT** 与 Phase 3D 历史基线（org=2387、brand=1951）一致；本阶段未改变任何数据。

### 4.6 写探针（证明当前仅"会话级"只读）

```text
CREATE_TEMP_BLOCKED: cannot execute CREATE TABLE in a read-only transaction
INSERT_BLOCKED     : cannot execute INSERT in a read-only transaction
post_probe_transaction_read_only = on
```

- **FACT** 在只读事务内，DDL/DML 被 PostgreSQL 拒绝。
- **INFERENCE（关键边界）** 该拒绝由**会话/事务状态 `transaction_read_only=on`** 强制，一旦同一 `bage` 账号以普通读写事务连接，因其 superuser + 全 DML/DDL 权限，写入不会被角色层阻止。因此现状是"连接方式只读"，不是"账号本身只读"，不足以解除 BLOCKED-1。

---

## 5. 调查事项二：E2E 数据库角色复核（对照基准）

以 `bage_e2e_owner` 经 `127.0.0.1:5435/bage_e2e` 只读连接（退出码 0）：

```text
session: ('bage_e2e', 'bage_e2e_owner', 'bage_e2e_owner', '172.28.0.3/32', 5432)
transaction_read_only = on
```

### 5.1 三角色属性（pg_roles）

```text
bage_e2e_admin : super=True,  createdb=True,  createrole=True,  login=True,  replication=True,  bypassrls=True
bage_e2e_owner : super=False, createdb=True,  createrole=False, login=True,  replication=False, bypassrls=False
bage_e2e_app   : super=False, createdb=False, createrole=False, login=True,  replication=False, bypassrls=False
```

### 5.2 库/Schema/默认权限

```text
database bage_e2e:
  admin CONNECT/CREATE/TEMP = T/T/T
  owner CONNECT=T CREATE=F TEMP=F
  app   CONNECT=T CREATE=F TEMP=F
schema public:
  admin USAGE=T CREATE=T ; owner USAGE=T CREATE=T ; app USAGE=T CREATE=F
pg_default_acl(public):
  (owner, S) bage_e2e_app=rU/owner   # 序列：USAGE+SELECT
  (owner, r) bage_e2e_app=arwd/owner  # 表：SELECT/INSERT/UPDATE/DELETE，无 DDL
```

### 5.3 表 DML 与写探针

- **FACT** 三角色对 6 张核心表的 `SELECT/INSERT/UPDATE/DELETE` 均为 True（admin/owner 全权；app 经默认权限获 DML），但 app 的 schema `CREATE=False` 且角色三无，无法 DDL。
- **FACT** 写探针在只读事务下同样被拒（`CREATE TABLE`/`INSERT` blocked），探针后 `transaction_read_only=on`。
- **FACT** public 表 50 张，扩展 `plpgsql/uuid-ossp/vector`，与 Phase 3D 一致。
- **INFERENCE** E2E 已实现"bootstrap 超管 / 迁移 owner / 最小权限 app"三权分立，是开发库只读账号设计可直接参照的成熟范式（见第 7 节）。

---

## 6. 调查事项三：生产配置来源与管理边界（UNKNOWN-1 收敛）

### 6.1 生产编排事实（修正前序表述）

- **FACT** 仓库存在 [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml)：postgres 服务 `image: pgvector/pgvector:pg16`，**无 `ports:` 段**，卷 `pgdata_prod`；backend/worker 通过 `POSTGRES_HOST: postgres`、`POSTGRES_PORT: "5432"` 经 Docker 内部网络连接。
- **FACT** [DEPLOYMENT.md](file:///d:/Brand%20AI%20Growth%20Engine/DEPLOYMENT.md) 第 96–103 行明确：`5432（容器内部）PostgreSQL 不对外暴露`、`6379 Redis 不对外暴露`；云安全组仅开放 80/443。
- **FACT** [deployment/nginx/nginx.conf](file:///d:/Brand%20AI%20Growth%20Engine/deployment/nginx/nginx.conf) 仅 `proxy_pass http://bage_api` / `bage_web`（HTTP 反代），无任何 5432/数据库上游。
- **FACT** [deployment/backup.sh](file:///d:/Brand%20AI%20Growth%20Engine/deployment/backup.sh) 与 [deployment/migrate.sh](file:///d:/Brand%20AI%20Growth%20Engine/deployment/migrate.sh) 均在生产容器网络内执行，`PG_HOST` 默认服务名 `postgres`，不出现外部主机。
- **FACT** 全仓库主机名/IP 检索：仅命中 `127.0.0.1`/`localhost`/`host.docker.internal` 等回环或 Docker 内部名，**无任何公网 IP、云 RDS/内网域名端点**。

### 6.2 三套环境的连接身份矩阵（FACT）

| 环境 | 主机端口 | 库名 | 账号 | 来源文件 |
|---|---|---|---|---|
| 开发 dev | 127.0.0.1:**5434** | `bage` | `bage`（superuser） | [docker-compose.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.yml)、[.env.example](file:///d:/Brand%20AI%20Growth%20Engine/.env.example) |
| CI | localhost:**5432** | `bage_ci` | `bage_ci` | [.github/workflows/ci.yml](file:///d:/Brand%20AI%20Growth%20Engine/.github/workflows/ci.yml) |
| E2E | 127.0.0.1:**5435** | `bage_e2e` | `bage_e2e_admin/owner/app` | [docker-compose.e2e.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.e2e.yml) |
| 生产 prod | **无主机端口**（容器内网 `postgres:5432`） | `bage`（默认，可被 env 覆盖） | `bage`（默认） | docker-compose.prod.yml |

另：主机上还运行多个**无关** PG 实例（`english-word` 占 0.0.0.0:5432、`lobe` 占 5433、`one-company-os` 等，FACT 来自 `docker ps`），进一步证明端口/库白名单是防止 E2E 误连的必要控制。

### 6.3 现有门禁的生产防护现状

模块 [database_guard.py](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/database_guard.py)，常量为硬编码单一事实来源：

```text
ALLOWED_DB="bage_e2e"  DENIED_DB={"bage","bage_ci"}
ALLOWED_HOSTS={127.0.0.1,localhost,::1}  ALLOWED_PORTS={5435}
ALLOWED_USER_PREFIX="bage_e2e_"  DENIED_APP_ENV={production,prod}
DEV_PORTS={5434,5432}  ALLOWED_REDIS_PORTS={6381}  DENIED_REDIS_PORTS={6380,6379}
```

- **FACT（已有补偿控制）** ① 非回环 host 一律 fail-closed 拒绝（`_is_loopback` + 白名单）；② `APP_ENV in {production,prod}` 直接拒绝；③ 端口白名单仅 5435，dev 5434/默认 5432 在 `DEV_PORTS` 显式拒绝；④ 库名白名单唯一 `bage_e2e`，拒绝 `bage/bage_ci/空/未知`；⑤ Redis 仅允许回环 6381。
- **INFERENCE（残留缺口）** 生产 DB 若未来以**回环形式的隧道/端口转发**或某个**尚未知的命名主机**出现在 E2E 可达范围内，当前门禁没有一张"显式生产 host 黑名单"可做定向拦截，只能依赖回环白名单与 `APP_ENV` 兜底。因真实生产端点未知，无法验证黑名单是否完备 —— 这正是 UNKNOWN-1 的本质。

---

## 7. 闭环设计一：开发库非管理员只读账号（解除 BLOCKED-1 的方案，待授权）

> 以下为**设计草案**，本阶段未执行。须在独立授权窗口、由具备 `CREATEROLE` 权限的管理员（开发库现仅 `bage` superuser 可担任）执行；执行前后按第 9 节验证、按第 10 节回滚。

### 7.1 设计目标与原则

- 新建**非 superuser、无 CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS** 的登录角色 `bage_ro_audit`，专职 E2E 隔离的开发库**只读对账**。
- 仅 `CONNECT` + schema `USAGE` + 现有表/序列 `SELECT`，**无任何 INSERT/UPDATE/DELETE/TRUNCATE/DDL**。
- 通过 `ALTER DEFAULT PRIVILEGES` 覆盖未来新建表，避免权限漂移。
- 叠加 `default_transaction_read_only=on` 做**账号级**只读兜底，与连接串/客户端 `set_session` 形成双保险。
- 不改动现有 `bage` 应用账号、不动任何业务数据与表结构。

### 7.2 建立脚本（草案，管理员事务执行）

```sql
-- 仅在开发库 bage 内执行；生产库禁止执行
BEGIN;

-- 1) 非管理员只读登录角色（三无 + 无复制/绕过RLS）
CREATE ROLE bage_ro_audit
  LOGIN
  NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOREPLICATION
  PASSWORD '***REDACTED***';          -- 实施时以强随机值注入，禁止入库/入日志

-- 2) 账号级只读兜底（即使客户端忘记只读事务也无法写）
ALTER ROLE bage_ro_audit SET default_transaction_read_only = on;
ALTER ROLE bage_ro_audit SET statement_timeout = '30s';   -- 对账查询防长事务

-- 3) 收回 PUBLIC，最小授权
REVOKE ALL ON DATABASE bage FROM PUBLIC;
GRANT CONNECT ON DATABASE bage TO bage_ro_audit;

GRANT USAGE ON SCHEMA public TO bage_ro_audit;
-- 仅 SELECT，不含任何写权限
GRANT SELECT ON ALL TABLES IN SCHEMA public TO bage_ro_audit;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO bage_ro_audit;

-- 4) 未来新建对象自动只读（对当前表 owner 角色设置默认权限）
ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public
  GRANT SELECT ON TABLES TO bage_ro_audit;
ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public
  GRANT SELECT ON SEQUENCES TO bage_ro_audit;

COMMIT;
```

> 注：`ALTER DEFAULT PRIVILEGES FOR ROLE bage` 仅对**以 `bage` 身份未来创建**的对象生效；若开发库存在其他 owner，需对每个 owner 重复该语句（实施前用第 9 节查询枚举 owner）。

### 7.3 预期权限态（设计目标）

| 检查项 | 期望值 |
|---|---|
| `rolsuper/rolcreatedb/rolcreaterole/rolreplication/rolbypassrls` | 全 `False` |
| database `CREATE/TEMPORARY` | `False`，仅 `CONNECT=True` |
| schema public `CREATE` | `False`，仅 `USAGE=True` |
| 每张表 `INSERT/UPDATE/DELETE/TRUNCATE` | 全 `False`，仅 `SELECT=True` |
| `default_transaction_read_only` | `on`（账号级） |
| 普通读写事务下写探针 | 被拒（角色级 + 账号级双重） |

### 7.4 与 E2E 门禁的衔接（仅说明，不在本阶段改代码）

- 该账号用于 Phase 3D 跨库对账时连接**开发库**一侧；E2E 侧连接仍由 `database_guard` 强制为 `bage_e2e@127.0.0.1:5435/bage_e2e`，二者库名/端口/账号前缀互不相同，门禁不会放行该账号进入 E2E 流程。
- 对账脚本应继续 `set_session(readonly=True)`，形成"账号默认只读 + 会话只读"双层保障。

---

## 8. 闭环设计二：生产 host 显式拒绝清单（收敛 UNKNOWN-1 的方案，待授权）

### 8.1 设计原则：默认拒绝优先，配置只增不减

- 维持现有"非回环即拒绝 + `APP_ENV` 拒绝 + 端口/库白名单"的 fail-closed 基线**不被削弱**。
- 新增**显式拒绝清单** `E2E_DENY_DB_HOSTS`，作为在白名单判定**之前**的硬性拦截层；该变量**只能让拒绝变多，不能让拒绝变少**。
- 关键安全语义：**未配置/为空时，行为必须与现状完全一致（仍 fail-closed），绝不能把空集合解释成"无黑名单=全放行"**。
- 因真实生产端点未知，提供"占位 + 已知形态 + 显式 TODO"的可演进清单，待运维提供权威端点后填充即生效。

### 8.2 配置形态（草案，加入 `.env.e2e.example`，真实值不入库）

```dotenv
# 可选：生产/外部数据库 host 显式拒绝清单（逗号分隔，主机名或 IP）。
# 留空 = 不削弱既有 fail-closed（仍仅允许 127.0.0.1/localhost/::1:5435/bage_e2e）。
# 一旦填入，任何命中项在白名单判定前即被 GuardError 拦截。
E2E_DENY_DB_HOSTS=
# 取得权威生产端点后示例（实施时替换为真实值，禁止提交真实生产地址到公开仓库）：
# E2E_DENY_DB_HOSTS=prod-db.internal,pg-prod.example.local,10.0.8.11
```

### 8.3 门禁增强逻辑（草案，未来在独立授权下修改 database_guard.py）

```python
# 新增解析：空/未配置 -> 空集合（语义：不放宽任何东西）
def _deny_hosts_from_env(env: dict) -> set[str]:
    raw = (env.get("E2E_DENY_DB_HOSTS") or "").strip()
    return {h.strip().lower() for h in raw.split(",") if h.strip()} if raw else set()

# 在 assert_identity() 最前面、所有白名单判定之前执行
def _assert_not_denied_host(identity, deny_hosts: set[str]) -> None:
    if not deny_hosts:
        return  # 空集合不改变现状（fail-closed 基线保持）
    host = (identity.host or "").lower()
    if host in deny_hosts:
        raise GuardError(f"数据库 host {host!r} 命中生产/外部 host 显式拒绝清单，禁止 E2E 连接")
```

- **INFERENCE** 该设计满足：① 向后兼容（不配置时零行为变化）；② 单向收紧（配置后只增拦截）；③ 可测试（注入内存 `env` dict 即可单测，无需触达真实生产）；④ 不依赖未知生产端点即可先落地机制，端点补齐后仅改环境变量。

### 8.4 配套纵深控制（已存在/建议保留，FACT + 建议）

- **FACT（已具备）** 生产 compose 不发布 5432、安全组仅 80/443、`APP_ENV=production` 被门禁拒绝、回环白名单与 5435 端口白名单。
- 建议（后续授权）：将 `E2E_DENY_DB_HOSTS` 纳入 `test_database_guard.py` 负向用例（命中即 `GuardError`、空集合不放宽、与白名单顺序无关），并在 README 记录运维填充流程与权威来源（云控制台/terraform/密钥管理）。

---

## 9. 实施前/后验证方案（待授权执行时使用）

### 9.1 只读账号（方案一）验证矩阵

| # | 验证（以 `bage_ro_audit` 连接） | 期望 |
|---|---|---|
| V1 | `SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname='bage_ro_audit'` | 全 False |
| V2 | `current_setting('default_transaction_read_only')` | `on` |
| V3 | `has_schema_privilege('bage_ro_audit','public','CREATE')` | False |
| V4 | 对每张表 `has_table_privilege(...,'INSERT'/'UPDATE'/'DELETE'/'TRUNCATE')` | 全 False，SELECT True |
| V5 | 普通事务 `INSERT INTO organizations DEFAULT VALUES` | 拒绝（read-only/permission denied） |
| V6 | `CREATE TEMP TABLE t(id int)` | 拒绝 |
| V7 | `SELECT count(*) FROM organizations` | 成功且计数与基线 2387 一致 |
| V8 | 新建一张测试表后以该账号查 `SELECT` | 经默认权限可读（验证 ALTER DEFAULT PRIVILEGES），验证后由管理员删测试表 |

### 9.2 host 黑名单（方案二）验证（纯单测，不触生产）

| # | 用例 | 期望 |
|---|---|---|
| H1 | `E2E_DENY_DB_HOSTS` 为空 + 现有 16 用例 | 全过，行为与现状一致 |
| H2 | host 命中黑名单（即使是回环名） | `GuardError`，且在连接前抛出 |
| H3 | host 不在黑名单但非白名单 | 仍 `GuardError`（基线未削弱） |
| H4 | 合法 `bage_e2e@127.0.0.1:5435` 且未命中黑名单 | PASS |
| H5 | 黑名单含大小写/空格变体 | 归一化后正确命中 |

### 9.3 回归与零影响验证

- 复跑 Phase 3D 的 37 项测试（guard 16 + manifest 8 + cleanup 集成 13），确认门禁改动零回归。
- 开发库基线计数（org 2387 / brand 1951 / user 1766）实施前后不变。
- `git diff` 确认除授权变更文件外无额外改动；不触碰 22 个历史 modified 文件。

---

## 10. 回滚方案

### 10.1 只读账号回滚（草案，管理员执行）

```sql
-- 仅在确认无进程使用后执行；先查连接：
-- SELECT pid, usename, application_name FROM pg_stat_activity WHERE usename='bage_ro_audit';
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM bage_ro_audit;
REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM bage_ro_audit;
REVOKE USAGE ON SCHEMA public FROM bage_ro_audit;
REVOKE CONNECT ON DATABASE bage FROM bage_ro_audit;
-- 移除默认权限授予（FOR ROLE bage，与建立时对称）
ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public REVOKE SELECT ON TABLES FROM bage_ro_audit;
ALTER DEFAULT PRIVILEGES FOR ROLE bage IN SCHEMA public REVOKE SELECT ON SEQUENCES FROM bage_ro_audit;
DROP ROLE IF EXISTS bage_ro_audit;   -- 该角色不拥有任何对象，可直接 DROP
```

- 回滚影响面：仅删除新增只读角色，不影响 `bage` 应用账号与任何业务数据；因角色无对象属主，`DROP ROLE` 无 REASSIGN 负担。

### 10.2 host 黑名单回滚

- 机制层：还原 `database_guard.py` 至改动前版本（版本控制回退），或清空 `E2E_DENY_DB_HOSTS`（空集合即恢复现状语义）。
- 配置层：从 `.env.e2e(.example)` 移除该变量；复跑 H1–H5 与 37 项测试确认回到基线。
- 因设计为"只增拒绝"，回滚不会引入任何新的放行路径。

---

## 11. 本阶段 Git 与文件变更状态

- **FACT** 未执行任何 Git 写；HEAD 仍为 `master@45b773b`，暂存区空。
- **FACT** 未修改任何 tracked 文件（含门禁代码、compose、`.env*`、config.py、22 个历史 modified 文件）。
- **FACT** 新增文件仅本报告；TEMP 审计脚本 `bage_ro_audit.py` 已永久删除（`Test-Path=False`）。
- **FACT** 未启动/停止容器，未跑 migration，未运行浏览器 E2E，未清理任何数据。

---

## 12. 阻塞项解除门槛（Definition of Done）

| 事项 | 当前状态 | 解除为 PASS 的必要条件（均需后续授权） |
|---|---|---|
| BLOCKED-1 开发库非管理员只读账号 | **BLOCKED（根因已坐实）** | 在授权窗口执行第 7 节 SQL → 第 9.1 节 V1–V8 全 PASS → 以该账号重跑 Phase 3D 跨库只读对账并留证 → 第 10.1 节回滚预案就绪 |
| UNKNOWN-1 生产 host 黑名单 | **受控 UNKNOWN（边界已查明）** | 运维提供**权威**生产端点清单（云控制台/IaC/密钥管理为来源）→ 填充 `E2E_DENY_DB_HOSTS` → 落地第 8.3 节门禁并通过 H1–H5 → 证明清单覆盖全部真实生产端点后方可转 PASS；在此之前不得宣称已完备 |

---

## 13. 最终结论

- **FACT** 两个事项的调查已完成、证据闭环：BLOCKED-1 根因（唯一 `bage` superuser、无只读角色、仅会话级只读）被直接坐实；UNKNOWN-1 边界（生产 DB 不外露、仓库无外部端点、现有 fail-closed 补偿控制有效但缺显式黑名单）被完整刻画，并修正了"仓库无生产配置"的旧表述。
- **PASS（设计维度）** 两套闭环方案均可执行、可验证、可回滚，且默认拒绝、最小权限、向后兼容、不削弱现有门禁。
- **BLOCKED / UNKNOWN（解除维度）** 受本阶段"零环境变更"授权约束，两个事项的**实际解除**必须留待后续明确授权窗口；本报告不预先宣称 PASS。
- **总体判定：调查与闭环设计 PASS；阻塞项解除仍 BLOCKED（受控），无 FAIL。** 本阶段到此停止，不进入 Phase 3E，不运行 F1–F5，等待人工评审与授权。
