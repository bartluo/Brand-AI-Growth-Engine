# MONITORING.md — 监控与告警

## 一、健康检查端点

| 端点 | 说明 | 调用频率 |
|------|------|----------|
| `GET /health` | 基础存活检查（只检查 Postgres） | 每 30s |
| `GET /ready` | 深度就绪（Postgres + Redis + Worker 心跳） | 每 60s |
| `GET /live` | 进程存活（200 OK） | 每 10s（快速探活） |

实现见 `app/routers/health.py`。

## 二、日志

| 日志 | 位置 | 内容 |
|------|------|------|
| 应用日志 | stdout（docker compose logs backend） | INFO / WARNING / ERROR，结构化 logging 配置 |
| 审计日志 | audit_logs 表（PostgreSQL） | 每请求 method/path/status/duration/brand/ip |
| AI 成本日志 | ai_call_logs 表 | provider/model/tokens/latency/cost/brand |
| pg_backup 日志 | /var/log/pg_backup.log（容器内） | 备份开始/完成/文件大小/sha256 |

### 日志查询示例

```sql
-- 最近 1 小时的错误请求（status >= 400）
SELECT path, method, status_code, count(*) AS cnt
FROM audit_logs
WHERE status_code >= 400 AND created_at > now() - interval '1 hour'
GROUP BY path, method, status_code
ORDER BY cnt DESC
LIMIT 20;

-- 最慢的 API（最近 24h）
SELECT path, avg(duration_ms) AS avg_ms, p95.duration_ms
FROM audit_logs,
  (SELECT path, percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms) AS duration_ms
   FROM audit_logs WHERE created_at > now() - interval '1 day'
   GROUP BY path) p95
WHERE audit_logs.path = p95.path AND created_at > now() - interval '1 day'
GROUP BY path, p95.duration_ms
ORDER BY avg_ms DESC
LIMIT 15;

-- AI 调用失败率（最近 24h，按 provider/model）
SELECT provider, model,
  count(*) AS total,
  count(*) FILTER (WHERE success = false) AS failed,
  round(count(*) FILTER (WHERE success = false)::numeric / count(*) * 100, 2) AS fail_rate_pct
FROM ai_call_logs
WHERE created_at > now() - interval '1 day'
GROUP BY provider, model
ORDER BY total DESC;

-- 品牌 AI 成本排行（当月）
SELECT brand_id,
  round(sum(estimated_cost_usd)::numeric, 4) AS total_cost,
  count(*) AS calls
FROM ai_call_logs
WHERE created_at >= date_trunc('month', now()) AND estimated_cost_usd IS NOT NULL
GROUP BY brand_id
ORDER BY total_cost DESC
LIMIT 10;
```

## 三、Prometheus 指标（待实现占位）

当前**未实现** Prometheus exporter。以下指标应在后续版本暴露：

| 指标 | 类型 | 说明 |
|------|------|------|
| `bage_api_requests_total` | Counter | 每 brand / path / status 的请求数 |
| `bage_api_request_duration_seconds` | Histogram | 请求耗时 p50/p95/p99 |
| `bage_ai_calls_total` | Counter | AI 调用总数（provider/model/success） |
| `bage_ai_call_duration_seconds` | Histogram | AI 调用耗时 |
| `bage_ai_cost_estimated_usd_total` | Counter | 估算 AI 成本（美元） |
| `bage_rate_limited_requests_total` | Counter | 被限流的请求数 |
| `bage_worker_queue_depth` | Gauge | Worker 任务队列积压数 |
| `bage_postgres_connections` | Gauge | PostgreSQL 当前连接数 |

## 四、告警规则（诚实占位）

当前**未配置**自动化告警。建议告警条件：

| 条件 | 级别 | 动作 |
|------|------|------|
| /ready 返回非 200 > 3 分钟 | CRITICAL | 重启 backend 容器 / 通知值班人 |
| 磁盘使用率 > 85% | WARNING | 清理超期备份 / 扩容 |
| AI 调用失败率 > 10% 持续 10 分钟 | WARNING | 检查 provider 配额 / 密钥 |
| pg_backup 连续 2 天未生成 | CRITICAL | 检查 pg_backup 容器 cron |
| API 平均响应 > 3s 持续 5 分钟 | WARNING | 检查 Worker 积压 / DB 慢查询 |
| 审计日志中出现异常 4xx 模式（同一 IP > 100 次 / minute） | WARNING | 可能的暴力破解 |

## 五、实现状态

| 能力 | 实现 | 验证 |
|------|------|------|
| 健康检查端点（/health /ready /live） | ✅ `app/routers/health.py` | 已实现 |
| 审计日志 | ✅ audit_logs 表 + AuditMiddleware | 代码已埋点，每请求写入 |
| AI 成本日志 | ✅ ai_call_logs 表 + http_client 埋点 | 代码已埋点 |
| pg_backup 定时任务 | ✅ docker-compose.prod.yml pg_backup 容器 | 配置就绪 |
| Prometheus exporter | ❌ 未实现 | 待接入 prometheus-fastapi-instrumentator |
| 自动化告警 | ❌ 未实现 | 待配置 Alertmanager / 云监控 |
| Grafana 仪表盘 | ❌ 未实现 | 待配置 |

---

**诚实边界**：核心可观测性已通过 PostgreSQL 查询 + Docker 日志实现。Prometheus/Grafana 集成是推荐但非必需的，接入后提升运维效率。
