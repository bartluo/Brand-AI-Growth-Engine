# P4-M35-05 数据库备份与恢复演练记录（真实执行）

## 版本说明

- **R1（2026-12-27）**：**生产加密**备份 → 隔离库真实恢复 → 一致性校验（PASS）。
  这是满足 R1 生产加密要求的真实演练。
- 原 M35-05（2026-12-26）：未加密 `gzip` 备份（仅 sha256 完整性），
  **不满足** R1 生产加密要求，保留仅供对照，不作为生产加密依据。

---

## R1 加密演练（2026-12-27，真实执行）

- 演练时间：2026-12-27 05:27 UTC（本地 13:27 Asia/Shanghai）
- 演练类型：PostgreSQL 全量**加密**备份 → 隔离库真实恢复 → 一致性校验
- 数据库：`bage`（pgvector/pg16，容器内 127.0.0.1:5432）
- 备份方式：`pg_dump --no-owner --no-privileges --clean --if-exists | gzip |
  openssl enc -aes-256-cbc -salt -pbkdf2 -pass env:BACKUP_ENCRYPTION_KEY`
- 备份文件：`/backups/r1_drill_prod/20261227_052713_bage.sql.gz.enc`
  （15,472,176 字节，**加密**，`encrypted=yes`）
- 备份 sha256：`8c6edabf78539b576364e38804c25c5561ce763f0745a4750a998680fb1eb336`
  （对**加密后**文件）
- 加密密钥：`BACKUP_ENCRYPTION_KEY`（外部 Secret，**不写入仓库/备份文件**）
- 备份完整性：sha256 通过 + openssl 解密可读性（`gzip -t`）通过

### R1 恢复演练结果

- 目标库：`bage_r1_drill_enc`（DROP + CREATE 后恢复）
- 恢复顺序：sha256 完整性校验 → 解密（AES-256-CBC）→ psql（ON_ERROR_STOP=1）
- RPO：**2 秒**（加密备份生成耗时）
- RTO：**14 秒**（DROP/CREATE + 解密 + 完整恢复耗时）

### R1 一致性校验（恢复后）

| 项目 | 源库 | 恢复库 | 结果 |
|---|---|---|---|
| Alembic 版本 | 0044 | 0044 | PASS |
| 表数量 | 152 | 152 | PASS |
| users 行数 | 10 | 10 | PASS |
| audit_logs 行数 | 203655 | 203655 | PASS |
| brands 行数 | 36 | 36 | PASS |
| growth_automation_runs | 24 | 24 | PASS |
| system_identities | 0 | 0 | PASS |
| 主外键完整性 | - | 152 表通过 | PASS |

### R1 结论

生产加密备份可恢复、版本正确、数据一致；加密算法 AES-256-CBC + PBKDF2，
sha256 仅作完整性校验（非加密）。恢复后 Worker 不会重复执行已成功任务。

---

## 原 M35-05 演练（2026-12-26，未加密，供对照）

- 演练时间：2026-12-26 04:18 UTC（本地 12:18 Asia/Shanghai）
- 备份方式：`pg_dump --no-owner --no-privileges --clean --if-exists | gzip`（**未加密**）
- 备份文件：`/backups/m35_drill.sql.gz`（15,471,955 字节）
- 备份 sha256：`1512102b4a41433da981f06a43c1a325d0698192baec9b91e6df7f6f1e50b6f4`
- RPO：8 秒；RTO：14 秒
- 一致性：alembic 0044、152 表、users 10、audit_logs 203655、brands 36 均 PASS
- 核心 API 冒烟：`/ready` 200、`/health` 200、`/auth/me` 401

> 该演练**未加密**，不满足 R1 生产加密要求；生产加密依据以 R1 演练为准。
