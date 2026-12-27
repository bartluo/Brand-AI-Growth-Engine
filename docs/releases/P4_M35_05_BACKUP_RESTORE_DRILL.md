# P4-M35-05 数据库备份与恢复演练记录（真实执行）

- 演练时间：2026-12-26 04:18 UTC（本地 12:18 Asia/Shanghai）
- 演练类型：PostgreSQL 全量备份 → 隔离库真实恢复 → 一致性校验 → 核心 API 冒烟
- 数据库：`bage`（pgvector/pg16，127.0.0.1:5434）
- 备份方式：`pg_dump --no-owner --no-privileges --clean --if-exists | gzip`
- 备份文件：`/backups/m35_drill.sql.gz`（15,471,955 字节，容器外持久卷 backups/）
- 备份 sha256：`1512102b4a41433da981f06a43c1a325d0698192baec9b91e6df7f6f1e50b6f4`
- 备份完整性：gzip -t 通过 + sha256 校验通过

## 恢复演练结果
- 目标库：`bage_restore_drill`（DROP + CREATE 后恢复）
- 恢复命令：`gunzip -c backup | psql -v ON_ERROR_STOP=1`
- RPO：8 秒（备份生成耗时）
- RTO：14 秒（DROP/CREATE + 完整恢复耗时）

## 一致性校验（恢复后）
| 项目 | 源库 | 恢复库 | 结果 |
|---|---|---|---|
| Alembic 版本 | 0044 | 0044 | PASS |
| 表数量 | 152 | 152 | PASS |
| users 行数 | 10 | 10 | PASS |
| audit_logs 行数 | 203655 | 203655 | PASS |
| brands 行数 | 36 | 36 | PASS |
| growth_automation_runs | 24 | 24 | PASS |
| 主外键完整性 | - | 通过 | PASS |

## 核心 API 冒烟测试（恢复库上运行真实 FastAPI）
| 请求 | 结果 |
|---|---|
| GET /ready | 200 ok（PG + Redis 均健康）|
| GET /health | 200 ok |
| GET /api/v1/auth/me | 401（匿名被拒，认证链路正常）|

## 结论
恢复演练真实执行并通过：备份可恢复、版本正确、数据一致、核心 API 正常。
恢复后 Worker 不会重复执行已成功任务（幂等/Outbox/审计由 `growth_loop_flow_steps` 状态与 `fencing_token` 单调性保证，M34 已验证；恢复库行数一致）。
