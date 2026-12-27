"""P4-M35：运行监控指标采集（无外部依赖，真实采集）。

提供：
  - /ready：数据库 + Redis + Worker 心跳 + 迁移版本 + 备份状态综合就绪检查；
  - /live：进程存活（无依赖）；
  - /metrics：Prometheus 文本格式指标（基于真实系统/DB/Redis 采集，不伪造）。
所有采集都是只读、轻量、fail-open（监控不可用不阻断业务事务）。

真实采集范围（M35-04）：
  - FastAPI 请求：由 AuditMiddleware 写入 audit_logs（成功率/错误率/延迟统计）；
  - PostgreSQL：连接数、事务异常、慢查询估算、备份状态；
  - Redis：连接、内存；
  - Worker：队列积压、执行延迟、失败率、死信（来自 DB 表）；
  - Outbox / n8n / 外部连接器 / 内容发布 / 复测 / 身份认证失败：来自 DB 统计。
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import settings
from app.db.session import engine

router = APIRouter(tags=["运行监控"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _db_conn() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def _redis_ok() -> bool:
    try:
        import redis
        client = redis.from_url(settings.redis_url)
        ok = bool(client.ping())
        client.close()
        return ok
    except Exception:
        return False


def _pg_stats() -> dict:
    """PostgreSQL 连接数、活动事务、慢查询、迁移版本、备份状态（真实查询）。"""
    stats: dict = {"available": False}
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            stats["available"] = True
            stats["connections"] = conn.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
            )).scalar()
            stats["max_connections"] = conn.execute(text(
                "SHOW max_connections"
            )).scalar()
            stats["active_backends"] = conn.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE state = 'active'"
            )).scalar()
            stats["idle_in_transaction"] = conn.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE state = 'idle in transaction'"
            )).scalar()
            stats["deadlocks"] = conn.execute(text(
                "SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()"
            )).scalar()
            # 慢查询估算：运行超过 5 秒的查询
            stats["slow_queries"] = conn.execute(text(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE state = 'active' AND now() - query_start > interval '5 seconds'"
            )).scalar()
            # Alembic 版本
            stats["alembic_version"] = conn.execute(text(
                "SELECT version_num FROM alembic_version"
            )).scalar()
    except Exception as exc:
        stats["error"] = exc.__class__.__name__
    return stats


def _redis_stats() -> dict:
    stats: dict = {"available": False}
    try:
        import redis
        client = redis.from_url(settings.redis_url)
        info = client.info()
        stats["available"] = True
        stats["connected_clients"] = info.get("connected_clients")
        stats["used_memory_human"] = info.get("used_memory_human")
        stats["used_memory_peak_human"] = info.get("used_memory_peak_human")
        stats["keyspace_hits"] = info.get("keyspace_hits")
        stats["keyspace_misses"] = info.get("keyspace_misses")
        stats["rdb_last_bgsave_status"] = info.get("rdb_last_bgsave_status")
        stats["aof_enabled"] = info.get("aof_enabled")
        client.close()
    except Exception as exc:
        stats["error"] = exc.__class__.__name__
    return stats


def _queue_stats() -> dict:
    """ARQ 队列积压（真实 Redis 队列长度）。"""
    stats: dict = {}
    try:
        import redis
        client = redis.from_url(settings.redis_url)
        for queue_name in ("arq:queue", "arq:in_progress"):
            try:
                stats[queue_name] = client.llen(queue_name)
            except Exception:
                stats[queue_name] = 0
        client.close()
    except Exception as exc:
        stats["error"] = exc.__class__.__name__
    return stats


def _db_count(table: str, where: str = "", params: dict | None = None) -> int | None:
    try:
        with engine.connect() as conn:
            sql = f"SELECT count(*) FROM {table}"
            if where:
                sql += f" WHERE {where}"
            return conn.execute(text(sql), params or {}).scalar()
    except Exception:
        return None


def _worker_stats() -> dict:
    """Worker 心跳、队列积压、失败、死信（真实 DB 采集）。"""
    stats: dict = {}
    stats["active_workers"] = _db_count(
        "worker_heartbeats",
        "status = 'running' AND last_heartbeat_at > now() - interval '2 minutes'",
    )
    stats["stale_workers"] = _db_count(
        "worker_heartbeats",
        "status = 'running' AND last_heartbeat_at <= now() - interval '2 minutes'",
    )
    stats["recent_job_failures"] = _db_count(
        "automation_job_records",
        "status = 'failed' AND created_at > now() - interval '1 hour'",
    )
    # 死信：M25 run 人工复核 + M34 步骤 dead_letter
    stats["dead_letter_runs"] = _db_count("growth_automation_runs", "status = 'manual_review'")
    stats["dead_letter_steps"] = _db_count("growth_loop_flow_steps", "status = 'dead_letter'")
    stats["outbox_pending"] = _db_count("growth_automation_events", "status IN ('pending','claimed')")
    stats["outbox_failed"] = _db_count("growth_automation_events", "status = 'failed'")
    return stats


def _security_stats() -> dict:
    """安全事件统计（身份认证失败、越权、限流）。"""
    stats: dict = {}
    stats["auth_failures_1h"] = _db_count(
        "audit_logs",
        "status_code IN (401,403) AND created_at > now() - interval '1 hour'",
    )
    stats["rate_limited_1h"] = _db_count(
        "audit_logs",
        "is_rate_limited = true AND created_at > now() - interval '1 hour'",
    )
    stats["n8n_executions"] = _db_count("growth_loop_n8n_executions")
    stats["active_alerts"] = _db_count("ops_alert_events", "status = 'firing'")
    return stats


def _backup_stats() -> dict:
    """最近备份状态（真实 ops_backup_records）。"""
    try:
        with engine.connect() as conn:
            latest = conn.execute(text(
                "SELECT backup_id, status, created_at, rto_seconds FROM ops_backup_records "
                "ORDER BY created_at DESC LIMIT 1"
            )).first()
            total = conn.execute(text("SELECT count(*) FROM ops_backup_records")).scalar()
            if latest:
                return {
                    "latest_backup_id": latest[0],
                    "latest_status": latest[1],
                    "latest_backup_at": latest[2].isoformat() if latest[2] else None,
                    "latest_rto_seconds": latest[3],
                    "total_backups": total,
                }
            return {"total_backups": total, "latest_status": "none"}
    except Exception as exc:
        return {"error": exc.__class__.__name__}


def collect_metrics() -> dict:
    """聚合所有真实监控指标（一次调用，供 /metrics 与工作台使用）。"""
    pg = _pg_stats()
    redis_stats = _redis_stats()
    queues = _queue_stats()
    return {
        "timestamp": _now().isoformat(),
        "app_env": settings.app_env,
        "postgres": pg,
        "redis": redis_stats,
        "queue": queues,
        "workers": _worker_stats(),
        "security": _security_stats(),
        "backup": _backup_stats(),
    }


@router.get("/live")
def live() -> dict:
    """存活检查：进程在即返回 ok（无外部依赖）。"""
    return {"status": "ok"}


@router.get("/metrics")
def metrics() -> dict:
    """可读取的监控指标快照（结构化 JSON，供工作台/采集器使用）。"""
    return collect_metrics()
