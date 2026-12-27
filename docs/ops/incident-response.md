# P4-M35 故障处理手册

本手册描述非安全类故障（服务/数据库/Redis/n8n/外部连接器）的检测、降级与恢复。
覆盖 M35-04 监控指标与告警规则。

## 1. 告警规则（可读取，/api/v1/ops/alerts + Worker cron 每 2 分钟）

| 规则码 | 严重级 | 触发条件 | 处置 |
|--------|--------|----------|------|
| `db_unavailable` | critical | PG 不可用 | 见 §2 |
| `redis_unavailable` | critical | Redis 不可用 | 见 §3 |
| `worker_stale` | warning/critical | Worker 心跳陈旧 | 见 §4 |
| `queue_backlog` | warning | ARQ 积压 >100 | 扩容 Worker |
| `job_failures` | warning | 1h 失败 >0 | 见 §4 |
| `outbox_backlog` | warning | Outbox 积压/失败 | 检查 outbox 消费 |
| `dead_letter` | warning | 死信>0 | 人工复核 |
| `auth_failures` | warning | 1h 认证失败>30 | 见 security-incident.md |
| `backup_missing` | critical | 无备份记录 | 立即备份 |
| `backup_stale` | warning | 备份>24h | 立即备份 |
| `slow_queries` | warning | 慢查询>5 | 索引/查询优化 |

## 2. PostgreSQL 故障

```bash
# 1) 检测
curl -fsS http://127.0.0.1/metrics   # postgres.available=false
# 2) 排查连接
docker compose --env-file .env.production -f docker-compose.prod.yml logs db | tail -50
# 3) 确认容器状态
docker compose ps db
# 4) 恢复（幂等）：重启 + 等待健康
docker compose restart db
# 5) 验证 /ready /health
```

## 3. Redis 故障

```bash
# 1) 检测：redis.available=false
# 2) 恢复：重启（AOF/RDB 持久化自动加载）
docker compose restart redis
# 3) 验证队列可消费（Worker 重新连接）
```

> Redis 不可用期间：FastAPI 仍可服务（缓存降级），Worker 任务入队可能阻塞；
> 关键业务由 DB 幂等/outbox 兜底，不因监控不可用阻断业务事务（fail-open）。

## 4. Worker 故障

见 `worker-recovery.md`（崩溃恢复、队列积压、死信、fencing 防重放）。

## 5. n8n 故障

- n8n 仅承担编排职责（M35-03），不实现业务权限/状态机（状态机由 M34 Worker 驱动）
- 恢复：`docker compose restart n8n` + 重放失败执行（`/api/v1/ops/alerts` 可见）
- n8n 停机不阻断核心事务（M34 Worker cron 驱动状态机，不依赖 n8n 在线）

## 6. 外部平台连接器故障

- 连接器异常：`/metrics` 反映（若暴露）；重试策略/降级
- 生产不预置测试凭证；连接器凭证经 Secret，失败不泄密
- 处置：停用连接器 → 确认无部分写入 → 重连 → 校验幂等（不重复发布）

## 7. 降级原则（监控不可用不阻断业务）

- 监控/告警引擎 `run_alert_evaluation` fail-open：异常不抛，仅记录
- 业务事务不依赖监控；监控不可用不影响核心链路

## 8. 故障处理记录

- 通过 `/api/v1/ops/alerts/{id}/acknowledge` 确认告警（写审计）
- 处理完成后 `run_alert_evaluation` 自动 resolve（状态 resolved）
- 保留故障时间线、处置、验证结果至 `docs/ops/` 或审计
