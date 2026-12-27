# P4-M35-R1 数据库备份与恢复手册（生产加密加固）

本手册描述 PostgreSQL 全量备份/恢复（M35-05 + M35-R1 生产加密加固）。
可重复脚本：`scripts/m35_backup_restore.sh`（backup/restore/verify）与
`scripts/m35_verify_restore.sh`。

**R1 关键变化**：生产（`APP_ENV=production`）备份**必须加密**后才能落盘；
加密密钥由外部 Secret 管理（`BACKUP_ENCRYPTION_KEY`），缺失时**拒绝备份/恢复**
（fail-closed，禁止明文降级）。sha256 仅用于**完整性校验**，**不是加密**。

真实加密隔离恢复演练结果见 `docs/releases/P4_M35_05_BACKUP_RESTORE_DRILL.md`
（R1 加密版）。

## 1. 前置：加密密钥（外部 Secret）

```bash
# 生成 32 字节 hex 密钥（外部 Secret 管理，绝不写入仓库/镜像/备份文件）
openssl rand -hex 32
# 注入环境变量（生产 compose 通过 ${BACKUP_ENCRYPTION_KEY:?} 强制）
export BACKUP_ENCRYPTION_KEY="<生成的 hex 值>"
```

生产（`APP_ENV=production` 或 `--encrypt`）缺失 `BACKUP_ENCRYPTION_KEY` →
`exit 9` 拒绝备份/恢复，**不明文降级**。

## 2. 备份

```bash
# 生产加密全量备份（AES-256-CBC + salt + PBKDF2，写入容器外 BACKUP_DIR 持久卷）
APP_ENV=production ./scripts/m35_backup_restore.sh backup
# 开发本地模式（显式加密亦可）：--encrypt 强制加密
./scripts/m35_backup_restore.sh backup --encrypt
```

产物（生产）：
- `<ts>_<db>.sql.gz.enc`（`pg_dump ... | gzip | openssl enc -aes-256-cbc -salt -pbkdf2`）
- `<ts>_<db>.sql.gz.enc.sha256`（**对加密后文件**的完整性校验）
- `set -o pipefail`：`pg_dump` 失败**不被** gzip/openssl 成功掩盖
- 记录写 `ops_backup_records`（alembic 版本、RPO、RTO、sha256、状态、是否加密）

**权限**：备份文件与校验文件 `chmod 0600`；保留 `BACKUP_RETENTION_DAYS`（默认 30 天）。

## 3. 备份完整性 / 校验（恢复前置）

```bash
# sha256 比对 + 解密可读性（AES-256-CBC）——先校验，后解密，再恢复
./scripts/m35_backup_restore.sh verify --file backups/<ts>_bage.sql.gz.enc
```

`verify` 顺序：sha256 完整性 → 解密校验（openssl `-d` + `gzip -t`）。
缺 `.sha256`、哈希不符、解密失败（错误密钥/损坏）→ 拒绝。

## 4. 恢复（隔离环境演练）

```bash
# 恢复到独立目标库（隔离，不覆盖生产）
./scripts/m35_backup_restore.sh restore backups/<ts>_bage.sql.gz.enc bage_restore_drill
# 恢复后一致性 + 核心 API 冒烟
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5434 POSTGRES_USER=bage \
  POSTGRES_PASSWORD=... TARGET_DB=bage_restore_drill \
  ./scripts/m35_verify_restore.sh
```

`restore` 顺序：**sha256 完整性校验 → 解密 → psql 恢复（ON_ERROR_STOP=1）**。
解密失败（错误密钥/篡改）、校验失败、密钥缺失 → 拒绝恢复（fail-closed）。

`m35_verify_restore.sh` 校验（真实断言）：
- [x] alembic_version 与备份一致（0044）
- [x] 表数量一致（152）
- [x] 关键表行数一致（users / audit_logs / brands / growth_automation_runs）
- [x] 系统身份表（system_identities）一致
- [x] 核心 API 冒烟：`/ready` 200、`/health` 200、`/auth/me` 401

## 5. 关键指标（R1 加密演练实测）

| 指标 | 值 | 说明 |
|------|-----|------|
| RPO | **2s** | 加密备份生成耗时（最近备份到故障点数据损失窗口） |
| RTO | **14s** | 加密恢复完成耗时 |
| 迁移版本 | 0044 | alembic_version 一致 |
| 表数量 | 152 | 恢复一致 |
| 备份大小 | ~15.5 MB | 加密后（AES-256-CBC） |
| 加密算法 | AES-256-CBC + PBKDF2 | 生产强制，`encrypted=yes` |
| sha256 | `8c6edabf...1eb336` | 对加密后文件的完整性校验 |

> 注：原 M35-05 演练（2026-12-26）为**未加密** `gzip` 备份（仅 sha256 完整性），
> **不满足** R1 生产加密要求；R1 已用**加密备份**重新执行隔离恢复演练并通过。

## 6. 恢复后 Worker 不重复执行

- 恢复库沿用原 `automation_job_records` 幂等记录；已 SUCCEEDED 任务按 M25
  `already_succeeded` 分类，禁止重复执行
- 系统身份任务 `system_task_executions` 终态（SUCCEEDED）不可重放
  （`consume_nonce`/`claim_task` 拒绝）
- Outbox `growth_automation_events` 已发送记录保持一致，不重复发布

## 7. Redis 持久化与恢复

- `docker-compose.prod.yml` 的 redis 配置：AOF/RDB 持久化 + `--requirepass`
- 恢复：`docker compose restart redis`；持久化数据自动加载
- 注意：Redis 是队列/缓存，可接受丢失的是**非关键**队列（关键任务由 DB
  幂等/outbox 兜底）；生产建议 Redis 丢失后触发全量重放校验

## 8. 文件 / 附件存储备份

- `UPLOAD_DIR` 挂载持久卷；用 `tar` 增量/全量备份到对象存储或异地
- 附件不含数据库凭证（凭证为应用层加密存储，转储不含明文）

## 9. Secret / 加密密钥独立保管

- `SYSTEM_IDENTITY_PRIVATE_KEY`（仅签发端 backend 持有）、`JWT_SECRET`、
  `N8N_WEBHOOK_SECRET`、`BACKUP_ENCRYPTION_KEY` 经 Secret 管理器独立保管，
  **不随数据库备份转储**（脚本仅转储结构+数据，不含这些环境变量）
- 备份文件加密（AES-256-CBC）与数据库凭证加密（应用层 AES-256-GCM）**不同**：
  前者加密整个转储文件，后者加密字段级凭证，不可混为一谈
- 恢复后若 Secret 丢失：轮换（见 `secret-rotation.md`）

## 10. 保留策略 / RPO-RTO

- 保留 `BACKUP_RETENTION_DAYS`（默认 30 天），过期 `.sql.gz.enc` 与 `.sha256` 自动删除
- RPO 目标 ≤ 24h（生产每日全量 + 建议 WAL 归档增量）；实测加密演练 2s
- RTO 目标 ≤ 30min（实测加密演练 14s）

## 11. 定期演练

建议每季度在隔离库执行一次**加密**完整恢复演练，更新
`P4_M35_05_BACKUP_RESTORE_DRILL.md`，并验证 RPO/RTO 不劣化、加密密钥轮换有效。
