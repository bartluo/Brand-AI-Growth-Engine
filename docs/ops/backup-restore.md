# P4-M35 数据库备份与恢复手册

本手册描述 PostgreSQL 全量备份/恢复（M35-05）。可重复脚本：
`scripts/m35_backup_restore.sh`（backup/restore/verify）与 `scripts/m35_verify_restore.sh`。
**已做真实隔离恢复演练**，结果见 `docs/releases/P4_M35_05_BACKUP_RESTORE_DRILL.md`。

## 1. 备份

```bash
# 全量备份（写入容器外 BACKUP_DIR 持久卷，含 sha256）
./scripts/m35_backup_restore.sh backup
# 自定义库/输出目录/保留天数
./scripts/m35_backup_restore.sh backup --db bage --out /var/backups --retention 30
```

产物：
- `<ts>_<db>.sql.gz`（`pg_dump --no-owner --no-privileges --clean --if-exists | gzip`）
- `<ts>_<db>.sql.gz.sha256`（完整性校验）
- 记录写 `ops_backup_records`（alembic 版本、RPO、RTO、sha256、状态）

## 2. 备份完整性 / 校验

```bash
# gzip 测试 + sha256 比对
./scripts/m35_backup_restore.sh verify --file backups/<ts>_bage.sql.gz
```

## 3. 恢复（隔离环境演练）

```bash
# 恢复到独立目标库（隔离，不覆盖生产）
./scripts/m35_backup_restore.sh restore --file backups/<ts>_bage.sql.gz --target bage_restore_drill
# 恢复后一致性 + 核心 API 冒烟
./scripts/m35_verify_restore.sh --target bage_restore_drill
```

`m35_verify_restore.sh` 校验（真实断言，非仅退出码）：
- [ ] alembic_version 与备份一致
- [ ] 表数量与备份一致
- [ ] 关键表行数一致（users / audit_logs / brands / growth_automation_runs）
- [ ] Outbox、幂等、审计记录一致（无重复执行风险）
- [ ] 核心 API 冒烟：`/ready` 200、`/health` 200、`/auth/me` 401

## 4. 关键指标（实测）

| 指标 | 值 | 说明 |
|------|-----|------|
| RPO | **8s** | 最近备份到故障点的数据损失窗口 |
| RTO | **14s** | 恢复完成耗时 |
| 迁移版本 | 0044 | alembic_version 一致 |
| 表数量 | 152 | 恢复一致 |
| 备份大小 | ~15.5 MB | 压缩后 |
| sha256 | `1512102b...50b6f4` | 演练产物校验 |

## 5. 恢复后 Worker 不重复执行

- 恢复库沿用原 `automation_job_records` 幂等记录；已 SUCCEEDED 任务按 M25
  `already_succeeded` 分类，禁止重复执行
- 系统身份任务 `system_task_executions` 终态（SUCCEEDED）不可重放
  （`consume_nonce`/`claim_task` 拒绝）
- Outbox `growth_automation_events` 已发送记录保持一致，不重复发布

## 6. Redis 持久化与恢复

- `docker-compose.prod.yml` 的 redis 配置：AOF/RDB 持久化到 `redis_data` 卷
- 恢复：`docker compose restart redis`；持久化数据自动加载
- 注意：Redis 是队列/缓存，可接受丢失的是**非关键**队列（关键任务由 DB
  幂等/outbox 兜底）；生产建议 Redis 丢失后触发全量重放校验

## 7. 文件 / 附件存储备份

- `UPLOAD_DIR` 挂载持久卷；用 `tar` 增量/全量备份到对象存储或异地
- 附件不含数据库凭证（凭证为应用层加密存储，转储不含明文）

## 8. Secret / 加密密钥独立保管

- `SYSTEM_IDENTITY_PRIVATE_KEY`、`JWT_SECRET`、`N8N_WEBHOOK_SECRET` 经 Secret 管理器
  独立保管，**不随数据库备份转储**（脚本仅转储结构+数据，不含这些环境变量）
- 恢复后若 Secret 丢失：轮换（见 `secret-rotation.md`）

## 9. 保留策略 / RPO-RTO

- 保留 `BACKUP_RETENTION_DAYS`（默认 30 天）
- RPO 目标 ≤ 24h（生产每日全量 + 建议 WAL 归档增量）；实测演练 8s
- RTO 目标 ≤ 30min（实测演练 14s）

## 10. 定期演练

建议每季度在隔离库执行一次完整恢复演练，更新 `P4_M35_05_BACKUP_RESTORE_DRILL.md`，
并验证 RPO/RTO 不劣化。
