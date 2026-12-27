# P4-M35 Worker 故障恢复手册

本手册描述 ARQ Worker 崩溃后的恢复（M35-03）。核心机制：Worker 心跳 + 队列租约 +
系统身份 fencing 单调递增（旧执行者不覆盖新执行者）+ 超时/重试/死信/人工恢复。

## 1. 故障检测（/api/v1/ops/status → workers）

| 指标 | 含义 | 告警规则 |
|------|------|----------|
| `active_workers` | 心跳 2 分钟内存活 | 0 且 stale>0 → critical `worker_stale` |
| `stale_workers` | 心跳超 2 分钟 | >0 → warning |
| `recent_job_failures` | 1h 失败 Job 数 | >0 → warning `job_failures` |
| `dead_letter_runs/steps` | 人工复核/死信 | >0 → warning `dead_letter` |

## 2. 崩溃恢复流程

```bash
# 1) 确认 Worker 崩溃（stale_workers>0 或 active_workers=0）
# 2) 重启 Worker（自动恢复心跳）
docker compose --env-file .env.production -f docker-compose.prod.yml up -d worker
# 3) 验证新实例登记
curl -fsS http://127.0.0.1/metrics | grep workers
# 4) 观察队列排空
curl -fsS http://127.0.0.1/metrics | grep arq
```

崩溃期间的 in-progress 任务：
- ARQ `job_id` 作为 `fencing_token`；重试按 `_track_job_outcome` 幂等保护
- 系统身份任务：`claim_task` 原子领取 + 5 分钟租约；崩溃后租约过期由
  `recover_expired_leases()` 置 RETRYABLE，新执行者 `fencing_version` 单调 +1
- **旧执行者返回不覆盖**：`complete_task(fencing_version)` 条件 UPDATE，
  低于当前 fencing 的旧结果被丢弃（fencing/downstream 防重放）

## 3. 队列积压 / 死信处理

```bash
# 查看积压
curl -fsS http://127.0.0.1/api/v1/ops/status
# 死信（人工复核 run / dead_letter step）在 /api/v1/ops/system-tasks 与
# growth-automation/operations 工作台可见，可人工重试/确认。
# 手动触发告警评估：
curl -X POST -H "Authorization: Bearer $TOKEN" http://127.0.0.1/api/v1/ops/alerts/evaluate
```

## 4. 超时 / 重试策略

- 任务超时：ARQ `job_timeout`（默认 300s）
- 失败重试：`_track_job_outcome` 依据 M25 分类（retryable/not_retryable/manual_review）
- 系统身份任务：`RETRYABLE` 状态可重新领取（租约过期后）

## 5. 重复触发防护

- 队列签名绑定 `job_id`/参数（`_sign_job_params`），重复入队产生不同 job_id
- 系统身份 nonce 单次消费：同 jti 凭证重放被 `consume_nonce`/`claim_task` 拒绝
- 幂等：已完成任务重试按 M25 `already_succeeded` 分类，禁止重复执行

## 6. 恢复验证清单

- [ ] `active_workers` ≥ 1
- [ ] `arq:queue` 积压下降
- [ ] 死信无新增（或已人工确认）
- [ ] 系统任务 `system_task_executions` 无重复 SUCCEEDED（同 jti）
- [ ] `/api/v1/ops/status` 无 firing critical（Worker 相关）
