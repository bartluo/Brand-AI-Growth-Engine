# BACKUP_AND_RECOVERY.md — 备份与恢复

## 一、策略

| 项 | 方案 |
|----|------|
| 备份内容 | PostgreSQL 全库（pg_dump --clean --if-exists --no-owner --no-privileges） |
| 备份频率 | 每天 03:00 UTC（docker-compose.prod.yml 中 pg_backup cron） |
| 保留期 | 30 天 |
| 压缩 | gzip |
| 完整性验证 | 每次备份生成 sha256 校验，恢复前自动校验 |
| 异地存储 | **待外部配置** — 当前只本地备份，未接 S3/OSS |
| 文件存储备份 | 文档上传目录（storage/）当前未自动备份，需纳入文件级备份 |

## 二、脚本

- `scripts/backup_pg.sh` — pg_dump + gzip + 清理超期
- `scripts/restore_pg.sh` — 交互式恢复（先 sha256 校验 → DROP DB → CREATE DB → 导入）
- `docker-compose.prod.yml` — pg_backup 容器，每天自动备份

## 三、2026-11-26 恢复演练（真实验证）

**场景**: 在运行中的 bage-postgres（开发级 Postgres）上执行完整 pg_dump → restore 流程

### 步骤

```bash
# 1. 真实 pg_dump 从运行中数据库
docker exec bage-postgres pg_dump -U bage -d bage \
  --no-owner --no-privileges --clean --if-exists \
  > backups/restore_test.sql
# 结果：618062 字节

# 2. 创建独立恢复目标库
docker exec bage-postgres psql -U bage -d postgres \
  -c "CREATE DATABASE bage_restore_test;"

# 3. 恢复
Get-Content backups/restore_test.sql | docker exec -i bage-postgres psql -U bage -d bage_restore_test -v ON_ERROR_STOP=1
# 结果：无错误，导入成功

# 4. 验证
docker exec bage-postgres psql -U bage -d bage_restore_test -c \
  "SELECT count(*) FROM information_schema.tables WHERE table_schema='public';"
# 结果：40 张表（含 M14 新增 5 张）

docker exec bage-postgres psql -U bage -d bage_restore_test -c "SELECT count(*) FROM brands;"
# 结果：114 条品牌记录完整

# 5. 清理
docker exec bage-postgres psql -U bage -d postgres -c "DROP DATABASE bage_restore_test;"
```

### 演练结果

| 检查项 | 结果 |
|--------|------|
| 备份文件生成 | ✅ 618KB |
| 恢复到独立库无错误 | ✅ 0 个 error |
| 所有表存在（含 M14） | ✅ 40 表 |
| 业务数据完整性 | ✅ 114 品牌全在 |
| 清理 | ✅ |
| **结论** | ✅ **恢复流程验证通过** |

## 四、手动恢复操作指南（灾难恢复）

```bash
# 步骤 1：停止后端和 worker（避免写入中）
docker compose -f docker-compose.prod.yml stop backend worker

# 步骤 2：找到要恢复的备份文件
ls -lt /var/lib/docker/volumes/<volume>/_data/backups/*.sql.gz
# 或：docker compose -f docker-compose.prod.yml exec pg_backup ls /backups/

# 步骤 3：sha256 校验
cd /backups
sha256sum -c 20261126_030000_bage.sql.gz.sha256

# 步骤 4：确认要恢复的时间点（DROP 是破坏性的）
# 进入 postgres 容器
docker compose -f docker-compose.prod.yml exec postgres psql -U bage -d postgres
# SELECT count(*) FROM bage.audit_logs WHERE created_at > '2026-11-25'::date;
# 如果数据量巨大，请评估是否需要

# 步骤 5：执行恢复（scripts/restore_pg.sh 脚本或手动）
gunzip -c /backups/20261126_030000_bage.sql.gz | \
  docker compose -f docker-compose.prod.yml exec -T postgres psql -U bage -d bage -v ON_ERROR_STOP=1

# 步骤 6：启动应用 + 迁移
docker compose -f docker-compose.prod.yml start backend worker
docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head

# 步骤 7：健康检查
curl https://api.yourbrand.ai/ready
```

## 五、灾难恢复 RTO/RPO（诚实）

| 指标 | 目标 | 实际 | 说明 |
|------|------|------|------|
| RPO（恢复点） | ≤ 24h | **≤ 24h** | 每天一次备份，最坏丢 24h 数据 |
| RTO（恢复时间） | ≤ 4h | **≤ 1h**（演练 5 分钟） | 取决于备份文件大小 + 网络 |
| 文件存储恢复 | 待补充 | ❌ 无自动备份 | 需纳入文件级备份方案 |

> 异地备份（S3/OSS）会显著提升 RPO 但需要外部配置。

## 六、常见故障

| 故障 | 处理 |
|------|------|
| pg_backup 容器没启动 | `docker compose -f docker-compose.prod.yml up -d pg_backup`；检查 `.env` 里的 POSTGRES_PASSWORD 是否正确 |
| 备份文件越来越大 | 正常；30 天自动清理。如果磁盘紧张，把备份目录挂到独立 volume |
| 恢复时 ON_ERROR_STOP 报某表不存在 | 先确保 alembic upgrade head 在恢复后执行；或检查备份是否来自更新版本 |
| 恢复后应用无法连接 | 检查 alembic upgrade head 是否已跑；检查 postgres 容器日志 |

---

**诚实边界**：恢复演练用的是**开发级 Postgres + 618KB 备份文件**。生产数据库如果超过 10GB，恢复时间和磁盘需求需要重新评估。异地备份（S3/OSS）未实现，需用户确认外部依赖后接入。
