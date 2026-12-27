# P4-M35-PRODUCTION-CLOSURE-R1：全系统数据资产备份与恢复方案

| 项 | 值 |
|---|---|
| 文档编号 | OPS-FULL-BACKUP |
| 阶段 | P4 / M35 生产准入收尾 |
| 范围 | PostgreSQL / app_storage / n8n_data / Redis AOF / Nginx+TLS / 部署配置与 Secret / 密钥轮换 |
| 关联 | `backup-restore.md`（PostgreSQL 加密备份，R1）、`m35_backup_restore.sh`、`m35_backup_storage.sh`、`secret-rotation.md` |
| 状态 | **工程准备完成；真实生产环境全系统恢复演练 NOT_VERIFIED**（本轮未具备真实生产资源，仅隔离环境验证） |

> 铁律：**PostgreSQL 加密备份 ≠ 全系统备份**。PostgreSQL 只是数据资产之一；
> app_storage 上传文件、n8n 工作流/凭证/加密密钥、Redis AOF、Nginx+TLS、部署配置与
> Secret、数据库/密钥轮换依赖必须分别纳入恢复方案。任何"只备份数据库"的方案都
> **不构成**灾难恢复能力。

---

## 一、数据资产清单（全系统）

| # | 资产 | 存储位置 | 重要程度 | 当前备份方式 | 加密方式 | 保留周期 | 恢复依赖 | 恢复验证方式 | 当前缺口 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | PostgreSQL 数据库 | `pgdata_prod` 卷（容器内 `/var/lib/postgresql/data`） | 核心 | `m35_backup_restore.sh backup`（生产强制 AES-256-CBC，每日 03:00 UTC 由 pg_backup 容器） | AES-256-CBC + salt + PBKDF2 | 30 天（`BACKUP_RETENTION_DAYS`） | 解密密钥 `BACKUP_ENCRYPTION_KEY` | 隔离恢复演练（R1 已实测 RPO=2s/RTO=14s，152 表一致，alembic 0044） | 无（R1 已完成） |
| 2 | app_storage 上传文件 | `app_storage` 卷（`/app/storage`，UPLOAD_DIR） | 高（用户上传的品牌/内容/媒体资产） | **本轮新增** `m35_backup_storage.sh backup`（AES-256-CBC 加密 tar.gz，`--encrypt`/`APP_ENV=production` 强制） | AES-256-CBC + salt + PBKDF2 | 30 天（`BACKUP_RETENTION_DAYS`） | `BACKUP_ENCRYPTION_KEY`（同一外部 Secret 或独立密钥） | `verify`（sha256+解密）+ 隔离目录恢复（本轮已实测：tamper/wrong-key 拒绝、无明文泄漏） | **R1 前无独立备份；本轮已补强** |
| 3 | n8n_data 工作流/凭证/运行配置 | `n8n_data` 卷（`/home/node/.n8n`） | 高（凭证含第三方 API 密钥，不可再生成） | **无**（n8n 自身 SQLite 持久化于卷；需卷级快照或 n8n 导出） | 卷加密或 n8n 导出加密 | 随备份策略 | **`N8N_ENCRYPTION_KEY`**（缺失则已存凭证**无法解密恢复**，不可逆） | n8n 恢复后凭证可用性验证 | **无独立备份；密钥外部保管流程需明确**（见 §3.3） |
| 4 | Redis AOF 持久化数据 | `redisdata_prod` 卷（`/data`，AOF `appendonly yes`） | 中（队列/缓存/限流；关键任务由 DB 幂等+outbox 兜底） | Redis AOF（`appendfsync everysec`）——**是持久化机制，不是完整备份机制** | 无（Redis 数据不落盘加密；Redis 密码保护访问） | 随 AOF 文件 | `REDIS_PASSWORD` | `redis-cli ping` + 关键键抽样 | **AOF 是崩溃恢复，非灾备快照；Redis 丢失应触发全量重放校验**（见 §3.4） |
| 5 | Nginx 配置与 TLS 证书 | `./deployment/nginx/nginx.conf`（Git）；`./deployment/certs/`（**非 Git**，部署时挂载） | 高（TLS 证书私钥泄漏即信任链失效） | 配置在 Git 可恢复；**证书需独立备份** | 证书私钥本身即敏感（不加密存储，但须受限权限 0600 + 独立保管） | 证书有效期（建议自动续期 Let's Encrypt） | 证书私钥 + 证书链 | 部署后 `openssl s_client` 握手验证 | **证书私钥备份流程需明确**（见 §3.5）；仓库无真实证书（仅占位） |
| 6 | 生产部署配置与 Secret | `.env.production`（**非 Git**）；`.env.example`（模板，Git） | 极高（Secret 泄漏 = 全系统失守） | Secret 由外部 Secret 管理器独立保管 | Secret 管理器静态加密 | 随轮换策略 | 外部 Secret 保管库访问 | 部署后环境变量注入验证 | **Secret 一律不入 Git**；恢复依赖外部保管库（见 §3.2） |
| 7 | 密钥轮换依赖 | `SYSTEM_IDENTITY_PRIVATE_KEY` / `JWT_SECRET` / `N8N_WEBHOOK_SECRET` / `BACKUP_ENCRYPTION_KEY` / `N8N_ENCRYPTION_KEY` | 极高 | 外部 Secret 管理器 + 轮换流程 | 见 `secret-rotation.md` | 按轮换周期 | 各密钥对应保管与轮换 | 轮换后服务健康 + 旧令牌失效验证 | **N8N_ENCRYPTION_KEY 与 BACKUP_ENCRYPTION_KEY 丢失不可逆**（见 §3.3、§3.6） |

> `app_storage` 与 `n8n_data` 的备份均为**新增**（R1 前只有 PostgreSQL 有加密备份）。
> PostgreSQL 加密备份（R1）已实测通过；其余资产本轮完成方案与补强，**真实生产恢复演练未执行**。

---

## 二、app_storage 备份补强（本轮新增）

### 2.1 脚本

`scripts/m35_backup_storage.sh`：可重复、幂等、支持校验和、加密存储、隔离目录恢复、不覆盖生产文件。

```bash
# 备份（生产强制加密，缺 BACKUP_ENCRYPTION_KEY 则 exit 9 fail-closed）
APP_ENV=production ./scripts/m35_backup_storage.sh backup --src /app/storage/uploads --out /backups/storage

# 完整性校验（sha256 + 解密）
./scripts/m35_backup_storage.sh verify --file /backups/storage/<ts>_app_storage.tar.gz.enc

# 恢复到隔离目录（不覆盖生产；--target-dir 指定，默认 mktemp -d）
./scripts/m35_backup_storage.sh restore --file /backups/storage/<ts>_app_storage.tar.gz.enc --target-dir /tmp/restore_drill
```

### 2.2 行为（本轮隔离环境实测）

| 断言 | 结果 |
|---|---|
| 备份生成加密 `.enc` + sha256 | PASS |
| `verify` sha256 + 解密 | PASS |
| 加密后无明文泄漏（不含明文文件内容） | PASS |
| 篡改（修改加密文件）拒绝 | PASS（非零退出） |
| 错误密钥解密拒绝 | PASS（非零退出） |
| 恢复到隔离目录内容正确（2 文件，内容一致） | PASS |
| 缺 `BACKUP_ENCRYPTION_KEY`（生产）fail-closed | PASS（exit 9） |

> 以上为**隔离测试环境**（容器内）实测；真实生产存储卷备份/恢复需在生产环境部署后执行。

### 2.3 生产接入

`docker-compose.prod.yml` 的 pg_backup 容器可扩展为同时备份 app_storage（挂载
`app_storage` 卷 + 调用 `m35_backup_storage.sh`），或由独立 cron 任务执行。**本轮未修改
Compose 的生产备份任务**（避免未授权变更）；仅提供脚本与文档，接入由生产部署时按授权执行。

---

## 三、关键资产恢复依赖说明

### 3.1 PostgreSQL 恢复（已由 R1 覆盖）

顺序：sha256 完整性 → 解密（AES-256-CBC）→ psql `ON_ERROR_STOP=1` → `m35_verify_restore.sh`
（alembic 0044、152 表、关键表行数、`/ready` `/health` `/auth/me` 冒烟）。
**恢复前必须确认目标库为隔离库，绝不覆盖生产。**

### 3.2 部署配置与 Secret 恢复

- `.env.production` **不在 Git**；由外部 Secret 管理器（Vault / KMS / 企业密钥库）独立保管。
- 恢复 = 从 Secret 管理器拉取 `.env.production` → 校验必填变量 → `docker compose config` 通过。
- **生产 Secret 绝不写入 Git、绝不写入备份日志**（preflight `no_secret_leak` 校验）。

### 3.3 n8n 恢复（凭证不可逆风险）

- n8n 工作流/凭证存于 `n8n_data` 卷（n8n 内部 SQLite）。恢复方式：
  1. **卷级快照/备份**（推荐）：备份 `n8n_data` 卷 → 恢复时还原卷；
  2. n8n 导出（Workflow/credential export）→ 导入（需在 n8n UI 或 CLI 执行）。
- **`N8N_ENCRYPTION_KEY` 丢失 ⇒ 已存凭证（第三方 API 密钥）无法解密恢复，属不可逆数据损失**。
  必须：外部 Secret 保管 + 定期验证可恢复 + 双人保管/密钥分片（如可用）。
- Compose 已 fail-closed：`N8N_ENCRYPTION_KEY: ${N8N_ENCRYPTION_KEY:?必须设置...}`，缺失拒绝启动。
- 工作流 JSON 本身不含真实 Secret（凭证在 n8n UI 单独配置，不写入 JSON）——已核查。

### 3.4 Redis 恢复（持久化 ≠ 灾备）

- Redis AOF（`appendonly yes` / `appendfsync everysec`）**只提供崩溃恢复**，不是灾备快照。
- AOF 随 `redisdata_prod` 卷持久化；恢复 = 重启 redis（自动加载 AOF）。
- **Redis 丢失**：关键任务由 DB 幂等记录（`automation_job_records`）+ outbox
  （`growth_automation_events`）兜底，可接受的是非关键队列；生产建议 Redis 重建后触发
  **全量重放校验**（对账 DB 幂等态，补齐未完成队列）。
- 备份脚本 `deployment/backup.sh` 曾用 `BGSAVE` 导出 RDB——**RDB 是持久化机制，不是加密灾备**；
  本轮将旧脚本收口（见 §5），避免误用。

### 3.5 Nginx 配置与 TLS 证书恢复

- `nginx.conf` 在 Git，可从仓库恢复；部署时挂载。
- `deployment/certs/` **不在 Git**（仓库为占位，无真实证书）；生产证书（含私钥）须独立备份 +
  受限权限（0600）+ 建议 Let's Encrypt 自动续期。
- 恢复验证：`openssl s_client -connect <host>:443` 握手成功 + 证书有效期检查。

### 3.6 密钥轮换与恢复依赖

| 密钥 | 用途 | 丢失后果 | 恢复方式 |
|---|---|---|---|
| `BACKUP_ENCRYPTION_KEY` | 备份加密 | 已存备份无法解密 | 外部保管 + 轮换后重做备份 |
| `N8N_ENCRYPTION_KEY` | n8n 凭证加密 | **已存凭证不可恢复（不可逆）** | 外部保管 + 定期验证可恢复 |
| `SYSTEM_IDENTITY_PRIVATE_KEY` | 系统身份签发 | 信任链失效 | 轮换 + 重新签发 |
| `JWT_SECRET` | 访问令牌签名 | 令牌失效/可伪造 | 轮换 + 强制重登 |
| `N8N_WEBHOOK_SECRET` | n8n 回调 HMAC | 回调校验失败 | 轮换 + 同步 backend/n8n |
| `REDIS_PASSWORD` | Redis 访问 | Redis 暴露 | 轮换 + 重启 |

> 详见 `secret-rotation.md`。**N8N_ENCRYPTION_KEY 与 BACKUP_ENCRYPTION_KEY 丢失不可逆**，
> 必须外部保管 + 定期验证，且绝不写入 Git/镜像/备份日志。

---

## 四、全系统恢复演练计划（隔离环境）

> 本轮**未在真实生产资源执行**（不具真实生产服务器），以下为**可重复执行的演练方案**，
> 待生产部署后按授权执行，并记录真实 RPO/RTO。**不得伪造演练结果。**

### 4.1 演练前置条件

- 隔离环境（独立 Docker 网络 + 独立数据卷 + 独立测试库），不接触生产数据。
- 备份产物（PostgreSQL 加密备份、app_storage 加密备份、n8n 卷快照）与密钥已就位。

### 4.2 演练步骤与验收

| 步骤 | 操作 | 验收 |
|---|---|---|
| 1 | 模拟 PostgreSQL 故障，从加密备份恢复 | `m35_verify_restore.sh` 通过（alembic 0044 / 152 表 / 关键表行数 / `/ready` `/health` `/auth/me`） |
| 2 | 模拟 app_storage 丢失，从加密备份恢复 | 文件数一致、内容一致、sha256 匹配、无明文泄漏 |
| 3 | 模拟 n8n_data 丢失，恢复卷快照 | n8n `/healthz` 200，凭证可解密（用 N8N_ENCRYPTION_KEY），工作流可执行 |
| 4 | 模拟 Redis 丢失，重建 + 全量重放校验 | `redis-cli ping` OK；对账 DB 幂等态，补齐队列 |
| 5 | 模拟密钥丢失，执行轮换 | 新密钥生效、旧令牌失效、服务健康 |
| 6 | 服务重启（全部容器） | Compose `up` 成功、健康检查 `/health` `/ready`、前端访问、Worker Redis 连接 |
| 7 | 数据完整性核验 | 关键表行数、系统身份表、备份记录表一致 |
| 8 | 核心 API 冒烟 | `/ready` 200、`/health` 200、`/auth/me` 401、关键业务端点 200 |

### 4.3 状态声明

- **PostgreSQL 恢复**：R1 已在隔离库实测（RPO=2s / RTO=14s / 152 表 / 0044）→ PASS。
- **app_storage 恢复**：本轮在隔离容器实测（备份/verify/tamper/wrong-key/隔离恢复/无泄漏/fail-closed）→ PASS。
- **n8n / Redis / Nginx+TLS / 密钥轮换 / 服务重启 / 全链路**：**NOT_VERIFIED**（无真实生产资源，待生产部署后执行）。

---

## 五、旧备份脚本收口（与加密实现冲突，本轮修正）

以下旧脚本描述**未加密** `pg_dump | gzip`（仅 sha256 完整性）或 Redis `BGSAVE`，
与 R1 生产强制加密冲突，**误用会明文落盘**。本轮改为指向加密实现或加 fail-closed 弃用提示：

| 文件 | 问题 | 本轮处理 |
|---|---|---|
| `scripts/backup_pg.sh` | 未加密 `pg_dump\|gzip` | 改为调用 `m35_backup_restore.sh backup`（生产强制加密），或输出弃用提示 |
| `scripts/restore_pg.sh` | 无解密、交互 `read` | 改为调用 `m35_backup_restore.sh restore`（sha256+解密） |
| `deployment/backup.sh` | `pg_dump\|gzip` 无加密 + Redis `BGSAVE` | 改为调用加密备份脚本 + 明确 Redis 用 AOF 持久化而非 RDB 快照 |

> 本轮将以上旧脚本改为**安全转发**（指向加密实现）或**fail-closed 弃用**，杜绝意外明文备份。
