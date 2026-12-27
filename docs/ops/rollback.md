# P4-M35 回滚手册（P4-M35-PRODUCTION-CLOSURE-R1 更新）

本手册描述**三类回滚**：应用版本回滚、数据库结构回滚、数据恢复。核心纪律：
**必须先区分三者，绝不混淆；回滚脚本不得自动删除数据；不得默认所有数据库迁移都可安全 downgrade。**

> 铁律（P4-M35-PRODUCTION-CLOSURE-R1）：
> - **应用版本回滚 ≠ 数据库结构回滚 ≠ 数据恢复**。三者触发条件、操作与风险不同。
> - 数据库结构回滚（`alembic downgrade`）**可能破坏数据**（如删表/改列），
>   仅对**可逆迁移**执行；不可逆迁移必须先确认备份与恢复方案，否则只能前进修复。
> - 回滚脚本**不得自动删除数据**；删除数据属数据恢复的显式、已授权动作。

## 1. 回滚决策（触发条件）

- 新版本启动校验失败（`validate_production` 拒绝启动）
- 新版本引入关键 API 回归 / 数据损坏
- 迁移升级后无法满足业务预期
- 安全门禁检测到未授权行为

先判断属于哪一类回滚（见 §2/§3/§4），再执行对应流程。

## 2. 应用版本回滚（代码/镜像，不动数据库）

```bash
# 1) 找到上一候选版本（功能提交之前的 HEAD）
git log --oneline -5
# 2) 回滚到该版本（示例：上一候选）
git checkout <上一候选SHA> -- .
# 3) 重建并重启（保持同一 .env.production）
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build backend frontend worker nginx
# 4) 验证就绪
curl -fsS http://127.0.0.1/ready
```

> 禁止 `git reset --hard` 破坏历史；用 `git checkout <SHA>` 检出旧版本。
> 应用版本回滚**不改数据库结构**；若新版本依赖新迁移字段，则需同时回滚数据库结构（§3）。

## 3. 数据库结构回滚（仅可逆迁移，先备份）

仅当新迁移引入不可接受变更且**该迁移可逆**时执行。Alembic 迁移基线为 0044（P4-M35）。

```bash
# 回滚前必须：备份（加密）+ 确认单 head + 确认该迁移有 downgrade()
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm backend \
  sh -c "cd /app && python -m alembic current"
# 查看可回退到的版本
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm backend \
  sh -c "cd /app && python -m alembic history"
# 回退一步（示例 0044 → 0043，仅当 0044.downgrade() 存在且已确认备份）
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm backend \
  sh -c "cd /app && python -m alembic downgrade -1"
# 再次升级（验证往返）
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm backend \
  sh -c "cd /app && python -m alembic upgrade head"
```

> **不可逆迁移**（无 `downgrade()` / 删表 / 改列丢数据）：**不得 `alembic downgrade`**。
> 只能：前进修复（新迁移补偿）或从加密备份恢复（§4）。回滚前必须备份并确认恢复方案。

## 4. 数据恢复（从加密备份恢复，显式动作）

数据损坏/误删时，从加密备份恢复，**绝不自动删除数据**，且目标库必须是隔离库或已确认无价值。

```bash
# 1) 加密备份（生产强制 AES-256-CBC）
APP_ENV=production ./scripts/m35_backup_restore.sh backup
# 2) 完整性校验 + 解密 + 恢复到隔离库（不覆盖生产）
./scripts/m35_backup_restore.sh restore backups/<ts>_bage.sql.gz.enc bage_restore_drill
# 3) 恢复后一致性 + 核心 API 冒烟
POSTGRES_HOST=... POSTGRES_PORT=... POSTGRES_USER=bage POSTGRES_PASSWORD=... \
  TARGET_DB=bage_restore_drill ./scripts/m35_verify_restore.sh
# 4) 确认无误后，由负责人显式授权切换生产库（不自动执行）
```

> 恢复顺序：sha256 完整性 → 解密 → psql `ON_ERROR_STOP=1`。解密失败（错误密钥/篡改）、
> 校验失败、密钥缺失 → 拒绝恢复（fail-closed）。详见 `backup-restore.md`、`FULL_SYSTEM_BACKUP_RECOVERY.md`。

## 5. 依赖回滚（外部平台 / n8n / Redis）

- **n8n**：恢复工作流的上一版本导出（`scripts/m35_n8n_import.sh --update`）；回调签名保持不变
  （`N8N_WEBHOOK_SECRET` 未轮换时）
- **Redis**：`docker compose restart redis`（持久化 AOF 自动加载；Redis 是队列/缓存，关键任务由 DB 幂等/outbox 兜底）
- **外部连接器**：停用对应平台凭证，回退到上一连接器配置

## 6. 回滚后验证

- [ ] `/ready`、`/health` 正常
- [ ] 系统身份 `verify_credential` 对已签发任务仍验签（若回滚系统身份功能，旧凭证按 TTL 过期）
- [ ] 备份记录存在（`/api/v1/ops/backups`）
- [ ] Alembic 单 head，`upgrade head` 成功（结构回滚后）
- [ ] 监控 /metrics 正常，无 firing critical
- [ ] preflight 复跑：工程检查通过（授权门禁按状态）

## 7. 回滚记录

回滚完成后写审计（`/api/v1/ops/status` 或 audit_logs），记录：回滚类型（应用/结构/数据）、
回滚 SHA、时间、原因、验证结果、操作人、是否涉及数据删除。
