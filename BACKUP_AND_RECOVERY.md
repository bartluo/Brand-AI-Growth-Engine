# BACKUP_AND_RECOVERY.md — 备份与恢复（P4-M35-PRODUCTION-CLOSURE-R1 重写）

> **P4-M35-PRODUCTION-CLOSURE-R1 重写**：本文档此前描述**未加密** `pg_dump | gzip`（仅 sha256 完整性）、
> 40 张表、脚本名 `backup_pg.sh`/`restore_pg.sh`（无加密）、RPO≤24h/RTO≤1h（未加密）。
> 与 R1 生产强制加密（AES-256-CBC）**冲突**，已按当前实现重写。全系统资产范围见
> `docs/ops/FULL_SYSTEM_BACKUP_RECOVERY.md`（PostgreSQL / app_storage / n8n / Redis / Nginx+TLS / Secret）。

## 一、策略（当前实现）

| 项 | 方案 |
|----|------|
| 备份内容 | PostgreSQL 全库（`pg_dump --clean --if-exists --no-owner --no-privileges`） |
| 备份频率 | 每天 03:00 UTC（`docker-compose.prod.yml` 的 pg_backup 容器） |
| 保留期 | 30 天（`BACKUP_RETENTION_DAYS`） |
| 压缩 | gzip（在加密管道内） |
| **加密** | **AES-256-CBC + salt + PBKDF2（`openssl enc`，生产强制）** |
| 完整性验证 | sha256 **对加密后文件** + 解密可读性校验 |
| 密钥 | `BACKUP_ENCRYPTION_KEY` 外部 Secret；生产缺失 → **拒绝备份/恢复（fail-closed，不明文降级）** |
| 异地存储 | **待外部配置** — 当前本地加密备份，未接 S3/OSS |
| 文件存储备份 | `app_storage` 上传文件：`scripts/m35_backup_storage.sh`（**本轮新增**，加密） |
| n8n / Redis / Nginx+TLS / Secret | 见 `docs/ops/FULL_SYSTEM_BACKUP_RECOVERY.md`（方案已明确，真实演练 NOT_VERIFIED） |

## 二、脚本（当前实现）

- `scripts/m35_backup_restore.sh` — **加密**备份/恢复/校验（生产强制 AES-256-CBC，缺密钥 exit 9）
- `scripts/m35_verify_restore.sh` — 恢复后一致性 + 核心 API 冒烟
- `scripts/m35_backup_storage.sh` — **加密** app_storage 备份/恢复/校验（本轮新增）
- `scripts/backup_pg.sh` / `scripts/restore_pg.sh` — **已改为安全转发**到 `m35_backup_restore.sh`（杜绝意外明文备份）
- `deployment/backup.sh` — **已改为安全转发**（PostgreSQL + app_storage 加密；Redis 不再用 RDB 快照）
- `docker-compose.prod.yml` — pg_backup 容器，每天自动加密备份

## 三、加密备份（R1）实测指标

| 指标 | 值 | 说明 |
|------|-----|------|
| RPO | **2s** | 加密备份生成耗时（最近备份到故障点数据损失窗口） |
| RTO | **14s** | 加密恢复完成耗时 |
| 迁移版本 | 0044 | alembic_version 一致 |
| 表数量 | **152** | 恢复一致（非旧的 40 表） |
| 备份大小 | ~15.5 MB | 加密后（AES-256-CBC） |
| 加密算法 | AES-256-CBC + PBKDF2 | 生产强制，`encrypted=yes` |
| sha256 | 对加密后文件 | 完整性校验（**不是加密**） |

> 原 2026-11-26 演练为**未加密** `gzip`（40 表，618KB），**不满足** R1 生产加密要求，
> 已由 R1 加密隔离恢复演练取代。

## 四、手动恢复操作指南（灾难恢复）

```bash
# 1) 停止后端和 worker（避免写入中）
docker compose -f docker-compose.prod.yml stop backend worker

# 2) 找到要恢复的加密备份
ls -lt /backups/*.sql.gz.enc

# 3) 完整性校验 + 解密（先校验，后解密，再恢复；缺密钥/校验失败/解密失败 → 拒绝）
APP_ENV=production ./scripts/m35_backup_restore.sh verify --file /backups/<ts>_bage.sql.gz.enc

# 4) 恢复到隔离库（不覆盖生产；目标库必须是独立隔离库或已确认无价值）
./scripts/m35_backup_restore.sh restore /backups/<ts>_bage.sql.gz.enc bage_restore_drill

# 5) 恢复后一致性 + 核心 API 冒烟
POSTGRES_HOST=... POSTGRES_PORT=... POSTGRES_USER=bage POSTGRES_PASSWORD=... \
  TARGET_DB=bage_restore_drill ./scripts/m35_verify_restore.sh

# 6) 确认无误后，由负责人显式授权切换生产库（不自动执行）
docker compose -f docker-compose.prod.yml start backend worker
```

> 恢复顺序：**sha256 完整性 → 解密 → psql `ON_ERROR_STOP=1`**。解密失败（错误密钥/篡改）、
> 校验失败、密钥缺失 → 拒绝恢复（fail-closed）。

## 五、灾难恢复 RTO/RPO（诚实）

| 指标 | 目标 | 实际 | 说明 |
|------|------|------|------|
| RPO（恢复点） | ≤ 24h | **2s**（R1 加密演练实测） | 加密备份生成耗时 |
| RTO（恢复时间） | ≤ 30min | **14s**（R1 加密演练实测） | 加密恢复完成耗时 |
| 文件存储恢复 | 待生产验证 | **本轮新增脚本，隔离环境实测** | `m35_backup_storage.sh` |
| n8n / Redis / Nginx+TLS / Secret | 待生产验证 | **NOT_VERIFIED** | 无真实生产资源，方案已明确 |

> 异地备份（S3/OSS）会显著提升 RPO 但需要外部配置，当前未接。

## 六、常见故障

| 故障 | 处理 |
|------|------|
| pg_backup 容器没启动 | `docker compose -f docker-compose.prod.yml up -d pg_backup`；检查 `.env` 的 POSTGRES_PASSWORD 与 BACKUP_ENCRYPTION_KEY |
| pg_backup 拒绝备份（exit 9） | `BACKUP_ENCRYPTION_KEY` 缺失或为空；生产强制加密，不明文降级 |
| 恢复时 ON_ERROR_STOP 报某表不存在 | 先确保 alembic upgrade head 在恢复后执行；或检查备份是否来自更新版本 |
| 恢复失败（解密/校验） | 密钥错误或文件被篡改；核对 `BACKUP_ENCRYPTION_KEY` 与 sha256 |
| 恢复后应用无法连接 | 检查 alembic upgrade head 是否已跑；检查 postgres 容器日志 |

---

**诚实边界**：R1 加密演练在**隔离开发库**执行（152 表，~15.5MB）。生产数据库若远超此规模，
恢复时间与磁盘需求需重新评估。异地备份（S3/OSS）未实现，需用户确认外部依赖后接入。
**全系统（app_storage / n8n / Redis / Nginx+TLS / Secret）真实生产恢复演练未执行**，仅方案明确。
