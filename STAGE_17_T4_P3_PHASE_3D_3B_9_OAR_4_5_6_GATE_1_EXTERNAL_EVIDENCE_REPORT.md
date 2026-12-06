# Stage 17 / T4 / P3 / Phase 3D.3B.9
# OAR-4 / OAR-5 / OAR-6 Gate 1 外部证据专项收集与核验报告

| 项 | 值 |
|---|---|
| 阶段编号 | Stage 17 / T4 / P3 / Phase 3D.3B.9 |
| 任务名称 | OAR-4、OAR-5、OAR-6 Gate 1 外部证据专项收集与核验 |
| 目标账号 | `bage_ro_audit`（尚未创建；无 GRANT/REVOKE/ALTER ROLE） |
| 报告日期 | 2026-12-05 |
| 执行性质 | 只读静态调查 + 官方文档核对 + 外部证据请求单 + 决策记录维护 |
| 基线 branch / HEAD | `master` / `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| 结论等级 | **PASS WITH FOLLOW-UP**（静态交付通过；Gate 1 仍 BLOCKED，外部证据待提供） |

> 本报告所有结论区分三类：**FACT**（仓库文件/官方文档可直接证实）、**INFERENCE**（基于 FACT 的合理推断，不等同事实）、**UNKNOWN**（仓库无法证实，须外部负责人提供）。外部材料一律 `NOT PROVIDED — 尚未提供`。本报告不代替任何负责人决策。

---

## 1. 执行范围和禁止事项

### 1.1 本阶段处理范围（仅三项）

| OAR | 主题 | 责任角色 | 关联门禁 |
|---|---|---|---|
| OAR-4 | 生产、只读副本、灾备 PostgreSQL 网络入口及连接路径 | OPS（SO 知情） | Gate 1 |
| OAR-5 | 独立密码 Secret 存储、访问控制、轮换、撤销、审计 | OPS + DBO（SO 批准） | Gate 1 |
| OAR-6 | 迁移身份、扩展安装权限、对象所有权、DEFAULT PRIVILEGES 职责 | SO + DBO | Gate 1 |

### 1.2 实际执行（全部为只读）

- 阅读仓库内 compose、config、session、alembic、迁移、Dockerfile、CI、备份/恢复脚本、部署/运维/备份文档、E2E 基础设施脚本；
- 对连接变量、Secret 机制、权限语句、扩展语句做全文 Grep（排除 `node_modules`）；
- 对 PostgreSQL 16 官方文档（`CREATE EXTENSION`、`uuid-ossp`）做版本/权限语义核对；
- 建立统一证据登记表、三份外部证据请求单、三份空白负责人决策记录；
- 重新评估 Gate 1。

### 1.3 禁止事项遵守声明（本阶段均未发生）

- 未连接任何生产/灾备/副本/开发数据库，未做目录查询或权限探测；
- 未创建/修改/删除任何角色，未执行 GRANT/REVOKE/ALTER ROLE/DROP ROLE/DDL/DML；
- 未读取、打印、复制真实 `.env`、真实密码、连接串、Token、私钥；
- 未创建/轮换/撤销任何 Secret，未引入 KMS/Vault/Secrets Manager；
- 未执行 Alembic、未安装扩展、未做真实写入拒绝测试、未跑 E2E；
- 未执行任何 Git 写操作（add/commit/push/reset/checkout/switch/clean/restore/stash 全部未触发）；
- 未进入 3D.3C / 3D.3D，未生成可执行授权 SQL。

### 1.4 关于 `.env` 的处理边界

本阶段仅阅读不含秘密的模板 `.env.example`、`.env.e2e.example` 与 `.gitignore`。**未读取根 `.env`、`.env.production`、`.env.e2e` 等任何含真实值文件**。`.gitignore` 证实这些文件被忽略（见 OAR-5），但文件实际内容、是否存在、值为何，本阶段不取证、不推断为存在或不存在。

---

## 2. Git 基线和工作区状态

### 2.1 基线（只读命令输出）

| 检查 | 结果 |
|---|---|
| `git branch --show-current` | `master` |
| `git rev-parse HEAD` | `45b773ba0f0733ca12df2576ddf35191796b83b6` |
| `git diff --cached --name-only` | 空（无 staged） |
| `git diff --name-only`（tracked modified） | **23 项**（历史未提交，本阶段未触碰） |
| `git ls-files --others --exclude-standard`（untracked） | **124 项**（含历史阶段报告，原位保留） |

基线与任务书给定 HEAD 完全一致。23 项 tracked modified 与 124 项 untracked 均为历史遗留，本阶段不修改、不清理、不格式化、不移动。

### 2.2 本阶段新增文件分类

| 分类 | 文件 |
|---|---|
| 本阶段唯一新增（untracked） | `STAGE_17_T4_P3_PHASE_3D_3B_9_OAR_4_5_6_GATE_1_EXTERNAL_EVIDENCE_REPORT.md`（本文件） |
| 历史 tracked modified（23） | 未改动 |
| 历史 untracked（含 3B.5/3B.6/3B.7/3B.8 报告等） | 未改动、未覆盖、未删除 |

---

## 3. OAR-4 仓库静态证据及外部证据请求单

### 3.1 仓库静态证据（FACT）

| 编号 | 证据（文件 + 行） | 证实内容 |
|---|---|---|
| O4-F1 | [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) postgres 服务 | 生产编排 PG 镜像 `pgvector/pgvector:pg16`；容器内监听 `5432`；`expose: ["5432"]` **无 `ports:` 主机映射**；`POSTGRES_USER/DB/PASSWORD` 经 `environment: ${...}` 从外部环境注入；backend/worker/pg_backup 经内部服务名 `postgres:5432` 连接 |
| O4-F2 | [docker-compose.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.yml) dev postgres | 开发库 `pgvector/pgvector:pg16`，主机映射 `127.0.0.1:5434→5432`（仅回环），容器名 `bage-postgres` |
| O4-F3 | [backend/app/core/config.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/core/config.py) `Settings` | `database_url` 默认 `postgresql+psycopg://bage:bage@localhost:5434/bage`，可被环境变量 `DATABASE_URL` 整体覆盖；`app_env` 默认 `local` |
| O4-F4 | [backend/app/db/session.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/app/db/session.py) | `engine = create_engine(settings.database_url, ...)`；应用连接串**唯一来源**是 `settings.database_url` |
| O4-F5 | [backend/alembic/env.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/alembic/env.py) | Alembic `config.set_main_option("sqlalchemy.url", settings.database_url)`；迁移与应用**读取同一配置变量、同一连接身份** |
| O4-F6 | [DEPLOYMENT.md](file:///d:/Brand%20AI%20Growth%20Engine/DEPLOYMENT.md) 第六节/诚实说明 | 文档声明 `5432（容器内部）不对外暴露`；同文档"诚实部署说明"明确：**云安全组/防火墙规则、真实域名/云服务器均"待用户提供"**，文档本身基于占位符 |
| O4-F7 | [scripts/backup_pg.sh](file:///d:/Brand%20AI%20Growth%20Engine/scripts/backup_pg.sh)、[restore_pg.sh](file:///d:/Brand%20AI%20Growth%20Engine/scripts/restore_pg.sh)、[deployment/backup.sh](file:///d:/Brand%20AI%20Growth%20Engine/deployment/backup.sh) | 备份/恢复经容器内部身份 `psql/pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"` 或 `docker exec ... psql -U bage`；目标均为同一 `bage` 库，**无独立灾备/副本主机变量** |
| O4-F8 | [.github/workflows/ci.yml](file:///d:/Brand%20AI%20Growth%20Engine/.github/workflows/ci.yml) | CI 使用 `pgvector/pgvector:pg16` service 容器，连接 `127.0.0.1:5432`，库/账号/密码由 workflow 内联环境变量给定；为**一次性 CI 临时库**，非生产 |
| O4-F9 | [.env.e2e.example](file:///d:/Brand%20AI%20Growth%20Engine/.env.e2e.example) L59-73 | `E2E_DENY_DB_HOSTS=` **当前为空**；注释自述"当前仓库尚无权威生产 host 清单；在权威清单确认前，UNKNOWN-1 仍然是 UNKNOWN"，并要求生产端点只能由运维从权威来源提供、禁止臆造 |
| O4-F10 | 全仓 Grep（排除 node_modules，关键词 `bastion/ssh tunnel/ssh -L/jump host/vpn/port forward/read replica/replica/disaster/灾备/跳板/隧道/副本`） | 命中仅为阶段报告与回环/容器内部地址；**无任何外部域名、固定公网 IP、云 RDS 标识、SSH 隧道、跳板机、VPN、只读副本、灾备实例的配置或文档** |

### 3.2 INFERENCE（基于 FACT 的推断，非事实）

- 仓库**设计意图**是把 PostgreSQL 限定在 Docker 内部网络、不对外暴露 5432（O4-F1/F6）；但"仓库如此配置"不能证明"真实部署环境不存在其他入口"。
- 应用与迁移共用单一 `DATABASE_URL`，意味着任何对该变量的部署期覆盖都会同时改变应用与迁移的连接目标——配置覆盖链是**单点**，缺少独立的迁移/审计连接配置。

### 3.3 UNKNOWN（仓库无法证实，须 OPS 提供）

```
UNKNOWN — 需要 OPS / DBO / SO 提供证据
```

1. 真实生产 PostgreSQL 实例清单（主库、只读副本、灾备库、备份恢复临时库）；
2. 每个实例的真实 DNS/主机标识、端口、网络区域、公网暴露情况；
3. SSH 隧道 / 跳板机 / VPN / 端口转发的实际存在性与路径（搜不到 ≠ 不存在）；
4. 云安全组、防火墙规则、来源地址白名单；
5. 部署平台是否注入 `POSTGRES_HOST`/`DATABASE_URL`、是否有 Helm/Terraform/Ansible 等 IaC 覆盖、是否有 Secret Manager 动态注入；
6. 独立灾备连接配置、运维手工覆盖连接地址的路径；
7. "是否不存在其他未登记入口"的完整性声明（须证据支持，不能答"未发现"）。

### 3.4 OAR-4 外部证据请求单（提交 OPS）

> 可使用稳定脱敏标识，但须能与受控环境真实实例一一对应；**不得提供 Secret 值**。

**A. 数据库实例清单**（逐实例）：环境名称 / 用途 / PG 主版本 / 逻辑库名 / 网络区域 / 主库-副本-灾备角色 / 唯一非敏感标识 / 责任团队。

**B. 网络入口清单**（逐实例）：脱敏 DNS 或主机标识 / 端口 / 网络区域 / 接入方式 / 是否公网 / 是否允许 SSH 隧道 / 是否经跳板机 / 是否经 VPN / 是否端口转发 / 安全组或防火墙规则摘要 / 来源白名单策略。

**C. 配置覆盖链**：部署平台是否注入 `POSTGRES_HOST`；是否经 `DATABASE_URL` 覆盖；是否有 Secret Manager 动态注入；是否有 Helm/Terraform/Ansible IaC 覆盖；是否有独立灾备连接配置；是否有运维手工覆盖路径。

**D. 完整性确认（须逐条明确回答并附证据）**：①是否枚举全部生产实例 ②是否含只读副本 ③是否含灾备 ④是否含备份恢复环境 ⑤是否含 SSH 隧道/跳板机 ⑥是否含 VPN/端口转发 ⑦是否确认无其他未登记入口（第 7 项须证据，不接受"未发现"）。

### 3.5 OAR-4 验收对照

任务书 3.4 九项条件（实例清单/副本/灾备/网络安全组/覆盖链/责任人/日期版本/完整性声明/无未解释 UNKNOWN）**当前无一具备外部证据** → OAR-4 维持 `EVIDENCE_REQUIRED`（关键入口 UNKNOWN，对生产实施构成 `BLOCKED`）。

---

## 4. OAR-5 Secret 静态证据及外部证据请求单

### 4.1 仓库静态证据（FACT）

| 编号 | 证据（文件 + 行） | 证实内容 |
|---|---|---|
| O5-F1 | [.env.example](file:///d:/Brand%20AI%20Growth%20Engine/.env.example) | 仅含占位/示例变量名（`POSTGRES_PASSWORD=ChangeMe_...`、`JWT_SECRET`、`LLM_API_KEY`、`API_KEYS` 等），无真实值；`.env.production` 由 `cp .env.example` 手工生成 |
| O5-F2 | [.gitignore](file:///d:/Brand%20AI%20Growth%20Engine/.gitignore) | 忽略规则覆盖 `.env`、`.env.*`、`!.env.example`、`!.env.e2e.example`、`*.pem`、`*.key`、`certs/`、`backups/` 等；含真实值的 env 文件被设计为不入库 |
| O5-F3 | [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) | 所有密码/密钥经 `environment: ${POSTGRES_PASSWORD}` 等**普通环境变量**注入；**无 Docker Secrets（无 `/run/secrets`、无 `secrets:` 段）** |
| O5-F4 | [backend/Dockerfile](file:///d:/Brand%20AI%20Growth%20Engine/backend/Dockerfile) | 仅 `COPY . .` + 启动命令；无 Secret 拉取、无 KMS/Vault 引导、无证书/密钥处理逻辑 |
| O5-F5 | 全仓 Grep（`vault/hashicorp/aws secrets/secret manager/secretsmanager/kms/google secret/azure key/docker secret`，排除 node_modules） | 命中仅为阶段报告文字与 env 变量名；**应用代码/配置/脚本中无任何 KMS、Vault、云 Secret Manager、Docker Secrets 集成** |
| O5-F6 | [DEPLOYMENT.md](file:///d:/Brand%20AI%20Growth%20Engine/DEPLOYMENT.md) 第二节 | 生产密钥指导为"服务器上手动创建 `.env.production`，`chmod 600`"；无受控 Secret 存储、无轮换/撤销/访问审计流程 |
| O5-F7 | [.env.e2e.example](file:///d:/Brand%20AI%20Growth%20Engine/.env.e2e.example) + [e2e/infrastructure/postgres-init/01_create_roles.sh](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/postgres-init/01_create_roles.sh) | **仅 E2E 测试设施**具备三角色各自独立密码（admin/owner/app 分离），经进程内环境变量注入、脚本不含真实凭据；该模式**不存在于生产编排** |
| O5-F8 | 全仓 Grep 轮换/撤销关键词 | 仓库无密码轮换（rotation）、凭据撤销（revocation）、Secret 访问审计（audit of secret access）相关脚本或流程 |

### 4.2 INFERENCE

- 仓库当前的 Secret 管理模型是**单机 `.env` 文件 + 文件系统权限（chmod 600）+ Git 忽略**，不具备集中式受控存储、最小权限访问控制、读取审计、自动轮换与紧急撤销能力。
- 生产 `POSTGRES_USER` 默认即超级用户 `bage`（见 OAR-6），未来 `bage_ro_audit` 若复用同一 `.env` 注入机制而无独立 Secret 边界，将无法满足"独立密码、可独立撤销"的要求。

### 4.3 UNKNOWN（须 OPS + DBO 提供）

```
UNKNOWN — 需要 OPS / DBO / SO 提供证据
```

1. 真实部署是否存在仓库之外的受控 Secret 存储（云 Secret Manager/Vault/KMS/加密配置中心）；
2. Secret 存储类型、所属环境、标识、区域、加密与备份恢复策略、是否与普通环境变量隔离；
3. 哪些角色可读取、是否最小权限、管理员/使用者是否分离、是否有访问审计及保留策略、能否按使用者撤销；
4. 是否每账号独立密码、密码生成规范、禁止入库/入日志的执行证据；
5. 轮换周期或触发条件、轮换负责人、泄露紧急撤销流程、替换后连接验证、历史凭据失效确认、最后轮换/机制验证时间；
6. Secret 管理责任人与 DBO 责任人、SO 书面批准。

> 上述项的真实值（密码/连接串）**不在取证范围**；只收集 OPS/DBO 在受控环境产出的**脱敏元数据**。

### 4.4 OAR-5 外部证据请求单（提交 OPS + DBO）

- **A. Secret 存储**：管理系统名称/类型、环境、Secret 标识（脱敏）、存储区域、是否加密、备份恢复策略、是否与普通环境变量隔离。
- **B. 访问控制**：可读取角色、最小权限、管理员/使用者分离、访问审计、按使用者撤销能力。
- **C. 密码管理**：是否每账号独立密码、是否禁止共享、生成方式合规、禁止入 Git/日志的证据。
- **D. 轮换与撤销**：周期/触发条件、负责人、泄露紧急撤销流程、替换后连接验证、历史凭据失效确认、最后轮换/验证时间。
- **E. 责任与审计**：Secret 管理责任人、DBO 责任人、访问审计保留策略、泄露事件处理流程、复核日期。

### 4.5 强制安全边界（持续有效）

未来 `bage_ro_audit` 必须：独立密码；不复用 `bage`/应用/迁移账号密码；不向 Trae 提供真实密码；不写入仓库；**不得把 `default_transaction_read_only=on` 当作密码安全或权限隔离方案**。若现有环境无受控存储与轮换机制：**不得擅自新建系统**，如实记录风险并等待 OPS/SO 决策。

### 4.6 OAR-5 验收对照

任务书 4.5 九项条件（独立密码方案/存储位置/访问控制/读取审计/轮换/紧急撤销/责任人/OPS+DBO 双证据/SO 书面批准）**当前无任何外部证据** → OAR-5 维持 `EVIDENCE_REQUIRED`，Gate 1 相关项 `BLOCKED`。

---

## 5. OAR-6 迁移身份 / Owner / DEFAULT PRIVILEGES / Extension 证据

### 5.1 仓库静态证据（FACT）

| 编号 | 证据（文件 + 行） | 证实内容 |
|---|---|---|
| O6-F1 | [backend/alembic/env.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/alembic/env.py) | Alembic 直接使用 `settings.database_url`；**迁移身份 = 应用身份**，无独立迁移账号配置 |
| O6-F2 | [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) | `POSTGRES_USER: ${POSTGRES_USER:-bage}`、`POSTGRES_DB: ${POSTGRES_DB:-bage}`；生产默认初始化账号为 `bage`（镜像超级用户形态） |
| O6-F3 | [backend/alembic/versions/0001_initial_m01_m03.py](file:///d:/Brand%20AI%20Growth%20Engine/backend/alembic/versions/0001_initial_m01_m03.py) L23-24 | 迁移首版执行 `CREATE EXTENSION IF NOT EXISTS vector` 与 `CREATE EXTENSION IF NOT EXISTS "uuid-ossp"`；由运行迁移的同一身份执行 |
| O6-F4 | 全仓 Grep `ALTER DEFAULT PRIVILEGES` / `ALTER ... OWNER` / `CREATE ROLE` / `GRANT` / `REVOKE`（排除 node_modules） | 生产迁移/应用代码中**没有** `ALTER DEFAULT PRIVILEGES`、`ALTER ... OWNER`、`CREATE ROLE`；GRANT/REVOKE/CREATE ROLE/DEFAULT PRIVILEGES **仅出现在 E2E 测试设施与阶段报告**，生产编排无角色分离/默认权限设计 |
| O6-F5 | [e2e/infrastructure/postgres-init/01_create_roles.sh](file:///d:/Brand%20AI%20Growth%20Engine/e2e/infrastructure/postgres-init/01_create_roles.sh) L28-69 | **E2E 参考实现（非生产）**：分离 bootstrap 超管 `bage_e2e_admin`、非超管迁移 owner `bage_e2e_owner`、最小权限应用账号 `bage_e2e_app`；含 `REVOKE ALL ... FROM PUBLIC`、`ALTER SCHEMA public OWNER TO owner`、`ALTER DEFAULT PRIVILEGES FOR ROLE owner ... GRANT ... TO app`（表 DML + 序列 USAGE/SELECT）；并由引导超管**预建**两个扩展 |
| O6-F6 | 同 O6-F5 L63-69 注释 | E2E 脚本工程判断："vector 为第三方非可信扩展（非 superuser 无法 CREATE EXTENSION），由引导超管在 bootstrap 阶段预建；迁移 0001 的 `CREATE EXTENSION IF NOT EXISTS` 对 owner 成为幂等空操作；扩展对象保持引导超管属主（`ALTER EXTENSION` 无 OWNER 子句）" |
| O6-F7 | [.github/workflows/ci.yml](file:///d:/Brand%20AI%20Growth%20Engine/.github/workflows/ci.yml) | CI 以单一超级用户身份从空白库跑 `alembic upgrade head`；迁移 0001 自带 `CREATE EXTENSION`，在超管下成功 |
| O6-F8 | [docker-compose.prod.yml](file:///d:/Brand%20AI%20Growth%20Engine/docker-compose.prod.yml) PG 镜像 | 生产/开发/CI 均声明 `pgvector/pgvector:pg16`，即目标 PostgreSQL 主版本为 **16**（容器内实际小版本与扩展版本仍须在线确认，本阶段不连库） |

### 5.2 INFERENCE

- 生产路径下，迁移、应用、（未来的）审计若不加改造，将共用 `bage` 超级用户身份；这与最小权限/职责分离目标冲突。仓库已在 **E2E 设施**验证了"bootstrap/owner/app 三身份 + DEFAULT PRIVILEGES"的可行模式，可作为生产身份分离方案的技术参考，但**参考实现不等于生产决策，更不等于已实施**。
- 由于生产迁移 0001 由超级用户 `bage` 执行，两个扩展的实际属主预计为 `bage`；该推断须在线核验后方可作为 FACT。

### 5.3 UNKNOWN（须 SO + DBO 提供 / 在线核验）

```
UNKNOWN — 需要数据库负责人提供版本与扩展证据
```

1. 生产是否继续由 `bage` 运行 Alembic，还是建立独立迁移身份；Bootstrap/DBA 身份归属；
2. 生产表/序列/视图/函数的 owner 策略、未来新增对象归属、所有权交接机制；
3. 生产 `ALTER DEFAULT PRIVILEGES` 的执行责任人（按迁移身份还是对象 owner）、未来表/序列/视图/函数的最小权限自动化；
4. 如何防止审计账号意外继承应用/迁移权限、如何保证审计账号仅获预期最小权限；
5. 容器内 PostgreSQL 实际小版本、`vector` 与 `uuid-ossp` 实际扩展版本、`pg_available_extensions` 中的 trusted 标记、扩展对象实际 owner、升级（`ALTER EXTENSION UPDATE`）所需权限——本阶段禁止连库，全部待只读核验阶段取证。

### 5.4 OAR-6 外部决策请求单（提交 SO + DBO）

- **身份分离**：是否继续由 `bage` 跑 Alembic；是否建立独立 Migration 身份；Bootstrap 谁管；Application 是否独立；Audit 是否严格只读且独立。
- **对象所有权**：迁移创建的表/序列/视图/函数归属；未来对象归属；交接机制。
- **DEFAULT PRIVILEGES**：谁执行、按谁的身份设置、未来表/序列是否自动获得最小权限、视图/函数如何处理、如何防止审计账号越权继承。
- **扩展管理**：vector/uuid-ossp 安装与升级责任人；是否允许普通迁移账号装扩展；哪些操作必须 DBA 执行。

### 5.5 OAR-6 验收对照

任务书 5.5 八项条件（身份分离/Bootstrap 责任/Owner 策略/DEFAULT PRIVILEGES 职责/未来对象策略/vector 证据/uuid-ossp 证据/SO+DBO 书面决策）**当前无外部书面决策**，扩展在线版本证据缺失 → OAR-6 维持 `EVIDENCE_REQUIRED`，Gate 1 相关项 `BLOCKED`。

---

## 6. PostgreSQL 扩展权限官方文档核对

> 本节仅核对**官方通用语义**，不连库、不臆断本项目实例的实际安装状态。

### 6.1 官方文档 FACT（PostgreSQL 16）

**来源 1：[PostgreSQL 16 — CREATE EXTENSION](https://www.postgresql.org/docs/16/sql-createextension.html)**

- 原文语义：安装扩展通常需要与其组成对象相同的权限，对许多扩展意味着需要超级用户；**但如果扩展在其 control 文件中被标记为 `trusted`，则任何对当前数据库拥有 `CREATE` 权限的用户都可以安装**。
- trusted 扩展安装后：扩展对象本身归调用用户所有（调用者有权 DROP），但其中包含的对象归 bootstrap superuser 所有，调用者不能单独修改内部对象。
- 运行 `CREATE EXTENSION` 的用户成为该扩展的 owner，并通常成为脚本所建对象的 owner。

**来源 2：[PostgreSQL 16 — Appendix F.49 uuid-ossp](https://www.postgresql.org/docs/16/uuid-ossp.html)**

- 原文："This module is considered **'trusted'**, that is, it can be installed by non-superusers who have `CREATE` privilege on the current database."
- 即 **`uuid-ossp` 在 PG16 官方为 trusted 扩展：非超级用户持库级 CREATE 即可安装，不必超级用户**。

### 6.2 对本项目两个扩展的逐项结论

| 扩展 | 官方/仓库证据 | trusted 属性 | 安装所需权限（通用语义） | 本项目实例实际状态 |
|---|---|---|---|---|
| `uuid-ossp` | PG16 官方文档明确 trusted（来源 2） | **trusted（官方 FACT）** | 持库级 `CREATE` 的非超级用户可安装 | 实际扩展版本/owner 仍 **UNKNOWN**（须在线核验） |
| `vector`（pgvector） | 非 PostgreSQL 官方 contrib 模块；官方 trusted 清单不含它；本项目仅 E2E 脚本（O6-F6）将其作为"第三方非可信扩展"由引导超管预建 | **无官方 trusted 认定；仓库工程判断为非 trusted** | 通用语义下非 trusted 扩展通常需超级用户；**最终须以实例 `pg_available_extensions.trusted`/control 文件为准** | 实际 trusted 标记/版本/owner 全部 **UNKNOWN**（须 DBO 提供 control 证据或只读核验） |

### 6.3 纪律约束（落实任务书 5.3）

- **不得笼统声称"所有扩展都需要超级用户"**：`uuid-ossp` 已被官方文档证伪该说法（trusted，非超管可装）。
- 也不得据 E2E 脚本注释把 "vector 必须超管" 当作已在线证实的 FACT；该结论在本项目实例上仍待 `pg_available_extensions` 核验。
- 在线确认实际 PG 小版本、两扩展版本、trusted 标记、安装权限、对象 owner，并形成**单独证据记录**，是后续只读核验阶段（须独立批准）的任务，本阶段不执行任何 SQL。

---

## 7. 统一证据登记表

> 字段遵循任务书第六节 15 列。`Status` 仅对外部证据使用 NOT PROVIDED；仓库静态证据经本阶段静态核验标 RECEIVED（其性质是仓库技术证据，**不计入外部证据数**）。同一份仓库文档不重复计为多个独立外部证据。

### 7.1 仓库技术证据（FACT，已静态核验；非外部证据）

| Evidence ID | OAR | Evidence Name | Type | Source | Owner | Reviewer | Date | Version | Redaction | Verification | Result | Decision Ref | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EV-REPO-01 | OAR-4 | compose 三环境 PG 网络与变量注入 | FACT | docker-compose*.yml | 仓库 | Trae 静态 | 2026-12-05 | HEAD 45b773b | 无秘密 | 全文阅读 | PASS | — | RECEIVED |
| EV-REPO-02 | OAR-4 | 连接串唯一来源与覆盖关系 | FACT | config.py / session.py / env.py | 仓库 | Trae 静态 | 2026-12-05 | HEAD 45b773b | 无秘密 | 全文阅读 | PASS | — | RECEIVED |
| EV-REPO-03 | OAR-4 | 备份/恢复/CI 连接路径 | FACT | scripts/、deployment/backup.sh、ci.yml | 仓库 | Trae 静态 | 2026-12-05 | HEAD 45b773b | 无秘密 | 全文阅读+Grep | PASS | — | RECEIVED |
| EV-REPO-04 | OAR-4 | 外部入口/隧道/副本/灾备检索为空 | FACT（仅证"仓库内无"） | 全仓 Grep | 仓库 | Trae 静态 | 2026-12-05 | HEAD 45b773b | 无秘密 | 关键词检索 | UNKNOWN（外部是否存在不可证） | — | RECEIVED |
| EV-REPO-05 | OAR-5 | env 模板与 gitignore 边界 | FACT | .env.example / .env.e2e.example / .gitignore | 仓库 | Trae 静态 | 2026-12-05 | HEAD 45b773b | 仅占位值 | 全文阅读 | PASS | — | RECEIVED |
| EV-REPO-06 | OAR-5 | 无 KMS/Vault/Secret Manager/Docker Secrets | FACT（仅证"仓库内无集成"） | 全仓 Grep + Dockerfile + compose | 仓库 | Trae 静态 | 2026-12-05 | HEAD 45b773b | 无秘密 | 关键词检索 | PASS（对"无集成"命题） | — | RECEIVED |
| EV-REPO-07 | OAR-6 | 迁移与应用共用同一身份 | FACT | alembic/env.py、config.py | 仓库 | Trae 静态 | 2026-12-05 | HEAD 45b773b | 无秘密 | 全文阅读 | PASS | — | RECEIVED |
| EV-REPO-08 | OAR-6 | 生产无角色分离/DEFAULT PRIVILEGES；E2E 有参考实现 | FACT | 全仓 Grep + 01_create_roles.sh | 仓库 | Trae 静态 | 2026-12-05 | HEAD 45b773b | 无秘密 | 全文阅读+Grep | PASS | — | RECEIVED |
| EV-REPO-09 | OAR-6 | 扩展安装语句与 PG16 镜像 | FACT | 迁移 0001 L23-24、compose 镜像 | 仓库 | Trae 静态 | 2026-12-05 | HEAD 45b773b | 无秘密 | 全文阅读 | PASS | — | RECEIVED |
| EV-DOC-01 | OAR-6 | PG16 trusted 扩展通用语义 | FACT | postgresql.org/docs/16/sql-createextension | 官方 | Trae 静态 | 2026-12-05 | PG16 文档 | 公开 | 官方文档核对 | PASS | — | RECEIVED |
| EV-DOC-02 | OAR-6 | uuid-ossp 官方 trusted 认定 | FACT | postgresql.org/docs/16/uuid-ossp | 官方 | Trae 静态 | 2026-12-05 | PG16 文档 | 公开 | 官方文档核对 | PASS | — | RECEIVED |

### 7.2 外部证据（OPS/DBO/SO/DO 待提供，本阶段全部 NOT PROVIDED）

| Evidence ID | OAR | Evidence Name | Type | Source | Owner | Reviewer | Date | Version | Redaction | Verification | Result | Decision Ref | Status |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EV-EXT-01 | OAR-4 | 生产/副本/灾备实例清单 | UNKNOWN | 待 OPS 提交 | OPS | SO | NOT PROVIDED | — | 须脱敏 | 待核验 | UNKNOWN | DEC-OAR4 | NOT_PROVIDED |
| EV-EXT-02 | OAR-4 | 网络入口/安全组/白名单/隧道/跳板/VPN | UNKNOWN | 待 OPS 提交 | OPS | SO | NOT PROVIDED | — | 须脱敏 | 待核验 | UNKNOWN | DEC-OAR4 | NOT_PROVIDED |
| EV-EXT-03 | OAR-4 | 配置覆盖链 + 完整性声明（7 问） | UNKNOWN | 待 OPS 提交 | OPS | SO | NOT PROVIDED | — | 须脱敏 | 待核验 | UNKNOWN | DEC-OAR4 | NOT_PROVIDED |
| EV-EXT-04 | OAR-5 | Secret 存储/访问控制/审计元数据 | UNKNOWN | 待 OPS+DBO 提交 | OPS+DBO | SO | NOT PROVIDED | — | 仅脱敏元数据 | 待核验 | UNKNOWN | DEC-OAR5 | NOT_PROVIDED |
| EV-EXT-05 | OAR-5 | 独立密码/轮换/紧急撤销流程与验证时间 | UNKNOWN | 待 OPS+DBO 提交 | OPS+DBO | SO | NOT PROVIDED | — | 仅脱敏元数据 | 待核验 | UNKNOWN | DEC-OAR5 | NOT_PROVIDED |
| EV-EXT-06 | OAR-6 | 身份分离/Owner/DEFAULT PRIVILEGES 书面策略 | UNKNOWN | 待 SO+DBO 决策 | SO+DBO | SO | NOT PROVIDED | — | 无秘密 | 待评审 | UNKNOWN | DEC-OAR6 | NOT_PROVIDED |
| EV-EXT-07 | OAR-6 | 两扩展在线版本/trusted/owner 实测证据 | UNKNOWN | 待只读核验（须独立批准） | DBO | SO | NOT PROVIDED | — | 无秘密 | 待在线核验 | UNKNOWN | DEC-OAR6 | NOT_PROVIDED |

### 7.3 证据计数（基于实际文件，不估算）

| 指标 | 数量 | 说明 |
|---|---:|---|
| 仓库/官方静态证据条目（RECEIVED，非外部证据） | 11 | EV-REPO-01~09 + EV-DOC-01~02 |
| **本阶段新取得的外部证据（RECEIVED/ACCEPTED）** | **0** | 无任何 OPS/DBO/SO 外部材料输入 |
| 外部证据 NOT_PROVIDED | **7** | EV-EXT-01~07 |
| 正式负责人批准（APPROVED） | **0** | 无签署件 |
| 拒绝（REJECTED） | **0** | — |

---

## 8. 三份负责人决策记录（空白模板，Trae 不代签）

> 以下三份仅建立结构并预填**仓库 FACT/INFERENCE/UNKNOWN 摘要**；所有负责人意见、最终决定、批准范围、签署人/日期全部 `PENDING`，不得由 Trae 代填。

### 8.1 DEC-OAR4（责任角色 OPS，SO 知情）

```text
Decision ID：DEC-OAR4
关联 OAR：OAR-4 生产/只读副本/灾备数据库网络入口
决策主题：确认全部 PG 实例清单、网络入口、安全组、隧道/跳板、配置覆盖链与完整性声明

事实 FACT：
- 仓库 compose 仅证容器内部名 postgres:5432、dev 回环 127.0.0.1:5434、CI 临时库（EV-REPO-01/03）
- 应用与迁移共用单一 DATABASE_URL（EV-REPO-02）
- DEPLOYMENT.md 自述云安全组/真实云资源待外部提供；E2E_DENY_DB_HOSTS 当前为空（O4-F6/F9）
推断 INFERENCE：设计意图为 5432 不对外，但不能证明真实部署无其他入口
未知 UNKNOWN：真实实例/主机/安全组/隧道/跳板/VPN/副本/灾备/IaC 覆盖/完整性声明（EV-EXT-01~03 全 NOT PROVIDED）

证据清单：EV-REPO-01/02/03/04（仓库）；EV-EXT-01/02/03（待 OPS）
证据来源：见第 7 节登记表
证据日期：仓库 2026-12-05（HEAD 45b773b）；外部 NOT PROVIDED
证据版本：Git HEAD 45b773b

风险评估：入口清单不完整即放行，可能使审计账号经未登记通道触达生产/灾备，越权面不可控
默认安全决策：完整生产及灾备入口清单确认前，禁止将 bage_ro_audit 用于任何生产数据库

OPS 意见：PENDING
DBO 意见：PENDING（如涉及库侧连接）
DO 意见：不适用
SO 意见：PENDING

最终决定：PENDING
批准范围：PENDING
批准环境：PENDING
批准条件：PENDING
持续控制条件：PENDING
复核周期：PENDING
重新评估触发条件：PENDING
签署人：PENDING
签署日期：PENDING
```

### 8.2 DEC-OAR5（责任角色 OPS + DBO，SO 批准）

```text
Decision ID：DEC-OAR5
关联 OAR：OAR-5 独立密码 Secret 存储/访问控制/轮换/撤销/审计
决策主题：bage_ro_audit 独立密码的受控存储、最小权限访问、轮换与紧急撤销机制

事实 FACT：
- 仓库仅 .env + chmod 600 + .gitignore 模型，无 KMS/Vault/Secret Manager/Docker Secrets（O5-F1~F6）
- 独立三密码模式仅存在于 E2E 设施，未进入生产（O5-F7）
- 无轮换/撤销/Secret 访问审计流程（O5-F8）
推断 INFERENCE：现状不具备集中受控存储与可独立撤销能力，复用 .env 将无法满足独立密码要求
未知 UNKNOWN：真实部署是否有仓库外受控存储、访问控制、审计、轮换/撤销流程与责任人（EV-EXT-04/05 NOT PROVIDED）

证据清单：EV-REPO-05/06（仓库）；EV-EXT-04/05（待 OPS+DBO）
证据日期：仓库 2026-12-05；外部 NOT PROVIDED
证据版本：Git HEAD 45b773b

风险评估：无受控存储/轮换/撤销时，审计账号密码泄露无法快速吊销，且可能与高权限账号共用边界
默认安全决策：无受控 Secret 存储与轮换机制前保持 BLOCKED；不得擅自新建 KMS/Vault；不得复用 bage 密码；
             default_transaction_read_only=on 不构成 Secret 或权限隔离方案

OPS 意见：PENDING
DBO 意见：PENDING
DO 意见：不适用
SO 意见：PENDING（最终方案须 SO 书面批准）

最终决定：PENDING
批准范围：PENDING
批准环境：PENDING
批准条件：PENDING
持续控制条件：PENDING
复核周期：PENDING
重新评估触发条件：PENDING
签署人：PENDING
签署日期：PENDING
```

### 8.3 DEC-OAR6（责任角色 SO + DBO）

```text
Decision ID：DEC-OAR6
关联 OAR：OAR-6 迁移身份/对象所有权/DEFAULT PRIVILEGES/扩展权限
决策主题：Bootstrap/Migration/Application/Worker/Audit 身份分离与对象权限责任划分

事实 FACT：
- 生产迁移与应用共用 bage 超管身份，无独立迁移账号（O6-F1/F2）
- 迁移 0001 由同一身份执行 CREATE EXTENSION vector/uuid-ossp（O6-F3）
- 生产无 CREATE ROLE/ALTER OWNER/ALTER DEFAULT PRIVILEGES；E2E 有三角色+默认权限参考实现（O6-F4/F5）
- 官方：uuid-ossp trusted（非超管持 CREATE 可装）；vector 非官方 contrib，trusted 待实例核验（第 6 节）
推断 INFERENCE：E2E 模式可作生产身份分离技术参考，但非生产决策、非已实施；扩展实际 owner 待在线核验
未知 UNKNOWN：生产身份分离决策、owner 策略、DEFAULT PRIVILEGES 责任人、扩展在线版本/trusted/owner（EV-EXT-06/07）

证据清单：EV-REPO-07/08/09、EV-DOC-01/02（仓库+官方）；EV-EXT-06/07（待 SO+DBO/只读核验）
证据日期：仓库/官方 2026-12-05；外部 NOT PROVIDED
证据版本：Git HEAD 45b773b；PostgreSQL 16 官方文档

风险评估：身份不分离将使审计账号可能继承超管/迁移权限；扩展安装权限不清会造成 bootstrap 职责悬空
默认安全决策：bage_ro_audit 不承担迁移职责、不并入 bage 高权限角色成员关系；扩展权限以实例可信证据为准，
             不得笼统断言所有扩展需超管

OPS 意见：PENDING（如涉及部署身份）
DBO 意见：PENDING
DO 意见：不适用
SO 意见：PENDING

最终决定：PENDING
批准范围：PENDING
批准环境：PENDING
批准条件：PENDING
持续控制条件：PENDING
复核周期：PENDING
重新评估触发条件：PENDING
签署人：PENDING
签署日期：PENDING
```

---

## 9. Gate 1 重新评估结果

### 9.1 逐项判定

| OAR | Gate 1 通过条件（任务书第八节） | 当前证据 | 判定 |
|---|---|---|---|
| OAR-4 | 所有生产/副本/灾备入口已确认，网络与配置覆盖链完整 | 仅仓库内部名/回环/CI；外部 3 项证据全 NOT PROVIDED，存在未解释 UNKNOWN 入口 | **不通过 / BLOCKED** |
| OAR-5 | 独立密码、受控存储、访问控制、轮换、撤销、审计均有证据 | 仓库证"无集中机制"；外部机制 2 项证据全 NOT PROVIDED，无 SO 批准 | **不通过 / BLOCKED** |
| OAR-6 | 身份分离、Owner、DEFAULT PRIVILEGES、扩展权限均有正式策略 | 仅 E2E 参考实现 + 官方语义；无生产书面策略，扩展在线证据缺失 | **不通过 / BLOCKED** |

### 9.2 Gate 1 总体状态

```
Gate 1 = BLOCKED
```

三项 OAR 全部不满足通过条件，且各含关键 UNKNOWN。依据任务书第八节，**不允许进入"待系统负责人批准"状态**，更不宣布数据库实施 READY。

### 9.3 证据推进链纪律（本阶段严格遵守）

- 证据收到 ≠ 证据通过；证据通过 ≠ 负责人批准；负责人批准 ≠ 数据库实施授权；Gate 1 通过 ≠ Gate 2/Gate 3 通过。
- 本阶段连"外部证据收到"都尚未发生（外部输入 = 0），故三项 OAR 状态均停留在 `EVIDENCE_REQUIRED`，对生产实施表现为 `BLOCKED`，无任何跳级。

### 9.4 对其他门禁与阶段的影响

- Gate 2（OAR-1/2/3 数据授权）与 Gate 3（OAR-7 在线只读核验）本阶段不处理，维持 3B.8 结论：均 BLOCKED。
- 本阶段**不自动进入 3D.3C**（须单独取得只读在线核验批准），**不进入 3D.3D**（须另行取得写入实施批准）。

---

## 10. FACT / INFERENCE / UNKNOWN 分类汇总

### 10.1 FACT（仓库/官方可直接证实）

1. 应用、worker、Alembic、备份脚本统一经 `settings.database_url` / 容器内部名 `postgres:5432` 连接，迁移与应用同身份（O4-F4/F5、O6-F1）。
2. 生产 compose 的 PG 无主机端口映射，5432 仅容器内部；dev 为回环 5434；CI 为一次性临时库（O4-F1/F2/F8）。
3. 仓库内无外部 DB 域名/公网 IP/RDS/隧道/跳板/VPN/副本/灾备配置（O4-F10，仅证"仓库内无"）。
4. Secret 现状为 `.env` + `chmod 600` + `.gitignore`；无 KMS/Vault/云 Secret Manager/Docker Secrets；无轮换/撤销/访问审计（O5-F1~F8）。
5. 生产默认 `POSTGRES_USER=bage`（镜像超管）；生产无 CREATE ROLE/ALTER OWNER/ALTER DEFAULT PRIVILEGES（O6-F2/F4）。
6. E2E 设施存在 bootstrap/owner/app 三身份分离 + DEFAULT PRIVILEGES + 引导超管预建扩展的参考实现，仅限 E2E（O6-F5/F6）。
7. 迁移 0001 含 `CREATE EXTENSION vector` 与 `uuid-ossp`；目标 PG 主版本为 16（O6-F3/F8）。
8. PG16 官方：trusted 扩展可由持库级 CREATE 的非超管安装；`uuid-ossp` 官方明确 trusted（第 6 节来源 1/2）。

### 10.2 INFERENCE（推断，非事实）

1. 仓库设计意图为 DB 不外露，但不能证明真实部署无其他入口。
2. 单一 `DATABASE_URL` 是应用/迁移连接的单点覆盖，缺独立迁移/审计连接配置。
3. 现状 Secret 模型不满足审计账号独立密码与可独立撤销要求。
4. E2E 三身份模式可作生产改造技术参考，但既非生产决策也非已实施。
5. 生产扩展对象预计属主为 `bage`，须在线核验才能升级为 FACT。

### 10.3 UNKNOWN（须外部提供，禁止臆造）

- OAR-4：真实实例/副本/灾备/网络/安全组/隧道/覆盖链/完整性声明（EV-EXT-01~03）。
- OAR-5：仓库外受控 Secret 存储/访问控制/审计/轮换/撤销/责任人/SO 批准（EV-EXT-04~05）。
- OAR-6：生产身份分离书面策略、owner 与 DEFAULT PRIVILEGES 责任、两扩展在线版本/trusted/owner（EV-EXT-06~07）。

---

## 11. 未解决事项及责任人

| # | 未解决事项 | 责任角色 | 关联 OAR/证据 | 阻塞对象 |
|---|---|---|---|---|
| 1 | 提交生产/副本/灾备实例清单与唯一标识 | OPS | OAR-4 / EV-EXT-01 | Gate 1 |
| 2 | 提交网络入口、安全组、白名单、隧道/跳板/VPN 证据 | OPS | OAR-4 / EV-EXT-02 | Gate 1 |
| 3 | 提交配置覆盖链与 7 项完整性声明（须证据，非"未发现"） | OPS | OAR-4 / EV-EXT-03 | Gate 1 |
| 4 | 提交受控 Secret 存储/访问控制/访问审计脱敏元数据 | OPS+DBO | OAR-5 / EV-EXT-04 | Gate 1 |
| 5 | 提交独立密码、轮换、紧急撤销流程与最后验证时间 | OPS+DBO | OAR-5 / EV-EXT-05 | Gate 1 |
| 6 | 出具身份分离/Owner/DEFAULT PRIVILEGES 正式策略并 SO+DBO 签署 | SO+DBO | OAR-6 / EV-EXT-06 | Gate 1 |
| 7 | 经独立批准的只读核验，取得两扩展版本/trusted/owner 实测证据 | DBO（SO 批准方案） | OAR-6 / EV-EXT-07 | Gate 1 / Gate 3 |

> 上述均为外部负责人职责，**非 Trae 可自行完成**；Trae 不连接数据库、不读取真实 Secret、不代签任何意见。

---

## 12. 最终验收结论

### 12.1 计数（基于实际文件，不估算）

| 指标 | 数量 |
|---|---:|
| 仓库/官方静态证据条目（RECEIVED，非外部证据） | 11 |
| 本阶段新取得**外部证据** | **0** |
| 外部证据 **NOT PROVIDED** | **7** |
| 正式负责人**批准 APPROVED** | **0** |
| 正式**拒绝 REJECTED** | **0** |
| 处于 **PENDING / BLOCKED** 的 OAR | **3**（OAR-4/5/6 全部门禁相关项 BLOCKED） |

### 12.2 验收等级

```
PASS WITH FOLLOW-UP
```

依据任务书第十节：静态调查完整、三份外部证据请求单完整、统一证据登记表完整、三份决策模板完整、所有结论均有仓库/官方依据且未虚构外部材料；外部证据尚未提供，Gate 1 仍 BLOCKED，需 OPS/DBO/SO 后续补充。满足 PASS WITH FOLLOW-UP 条件。

### 12.3 准入条件（进入下一状态前必须满足）

1. OPS 提交 OAR-4 三组证据并回答完整性 7 问，消除全部未解释入口 UNKNOWN；
2. OPS+DBO 提交 OAR-5 脱敏 Secret 机制证据，SO 书面批准独立密码方案；
3. SO+DBO 就 OAR-6 身份分离/Owner/DEFAULT PRIVILEGES 签署正式策略，并在独立批准的只读核验中确认两扩展 trusted/版本/owner；
4. 三项 OAR 各自经 `EVIDENCE_REQUIRED → OWNER_REVIEW → APPROVED` 完整转换后，Gate 1 才进入待 SO 批准状态；
5. Gate 1 即便通过，仍须 Gate 2、Gate 3 分别满足，且 3D.3C/3D.3D 另行取得独立授权。

### 12.4 停止条件确认

报告生成即停止。未创建 `bage_ro_audit`；未 GRANT/REVOKE/ALTER ROLE；未连接任何数据库或做在线目录查询；未运行真实权限测试；未修改 `.env`/compose/生产配置/Migration；未创建或轮换 Secret；未执行 Alembic/E2E；未进入 3D.3C/3D.3D；未生成可执行授权 SQL；未执行任何 Git 写操作。等待系统负责人审核及 OPS/DBO/SO 外部证据输入。
