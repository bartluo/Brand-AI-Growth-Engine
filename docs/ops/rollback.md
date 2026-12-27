# P4-M35 回滚手册

本手册描述功能/数据/依赖三类回滚。核心：**先回滚代码，再回滚数据库迁移（如需），
最后回滚依赖**，并验证系统身份/监控/备份一致性。

## 1. 回滚决策（触发条件）

- 新版本启动校验失败（`validate_production` 拒绝启动）
- 新版本引入关键 API 回归 / 数据损坏
- 迁移升级后无法满足业务预期
- 安全门禁检测到未授权行为

## 2. 代码回滚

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

## 3. 数据库迁移回滚

仅当新迁移引入不可接受变更时。Alembic 迁移基线为 0044（P4-M35）。

```bash
# 查看当前版本
docker compose exec backend sh -c "cd /app && python -m alembic current"
# 回退一步（示例 0044 → 0043）
docker compose exec backend sh -c "cd /app && python -m alembic downgrade -1"
# 如需回退到基线（谨慎，会丢 0044 新增表）
docker compose exec backend sh -c "cd /app && python -m alembic downgrade base"
# 再次升级（验证往返）
docker compose exec backend sh -c "cd /app && python -m alembic upgrade head"
```

> 回滚迁移前必须：备份（`scripts/m35_backup_restore.sh`）+ 确认单 head。

## 4. 依赖回滚（外部平台 / n8n / Redis）

- **n8n**：恢复 M34 工作流的上一版本导出；回调签名保持不变（N8N_WEBHOOK_SECRET 未轮换时）
- **Redis**：`docker compose restart redis`（持久化 AOF/RDB，见 backup-restore.md）
- **外部连接器**：停用对应平台凭证，回退到上一连接器配置

## 5. 回滚后验证

- [ ] `/ready`、`/health` 正常
- [ ] 系统身份 `verify_credential` 对已签发任务仍验签（若回滚系统身份功能，旧凭证按 TTL 过期）
- [ ] 备份记录存在（`/api/v1/ops/backups`）
- [ ] Alembic 单 head，`upgrade head` 成功
- [ ] 监控 /metrics 正常，无 firing critical

## 6. 回滚记录

回滚完成后写审计（`/api/v1/ops/status` 或 audit_logs），记录：回滚 SHA、时间、
原因、验证结果、操作人。
