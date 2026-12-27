"""P4-M35：运行告警规则引擎。

基于 monitoring.collect_metrics 的真实采集数据评估告警规则，并把 firing 事件持久化到
ops_alert_events（notification_channel = "database_event"），保证告警不只是写日志，
而是可读取、可确认、可追踪的可验证事件。

规则覆盖（M35-04）：
  - DB / Redis 不可用（critical）
  - Worker 心跳陈旧（warning）
  - 队列积压超阈值（warning）
  - Job 失败 / Outbox 积压 / 死信（warning）
  - 身份认证失败与越权（warning）
  - 备份缺失或最近备份失败（critical）
  - 慢查询（warning）

幂等：同一 fingerprint 已 firing 不重复建；恢复后自动 resolve。fail-open：告警引擎
异常不阻断调用方（监控不可用不阻断业务事务）。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.db.session import SessionLocal
from app.models import OpsAlertEvent

# 阈值（可通过环境变量覆盖，见 collect_metrics 侧；此处为默认值）
QUEUE_BACKLOG_WARN = 100
OUTBOX_PENDING_WARN = 200
AUTH_FAILURES_WARN = 30
SLOW_QUERIES_WARN = 5
BACKUP_STALE_HOURS = 24


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _eval_rule(rule_code: str, metrics: dict[str, Any]) -> dict | None:
    """评估单条规则，返回 alert dict（None = 不触发）。"""
    pg = metrics.get("postgres", {})
    redis_stats = metrics.get("redis", {})
    workers = metrics.get("workers", {})
    queues = metrics.get("queue", {})
    security = metrics.get("security", {})
    backup = metrics.get("backup", {})

    if rule_code == "db_unavailable":
        if pg.get("available") is False:
            return {
                "severity": "critical",
                "title": "PostgreSQL 不可用",
                "detail": {"error": pg.get("error")},
            }
        return None

    if rule_code == "redis_unavailable":
        if redis_stats.get("available") is False:
            return {
                "severity": "critical",
                "title": "Redis 不可用",
                "detail": {"error": redis_stats.get("error")},
            }
        return None

    if rule_code == "worker_stale":
        stale = workers.get("stale_workers") or 0
        active = workers.get("active_workers") or 0
        if stale > 0 and active == 0:
            return {
                "severity": "critical",
                "title": "Worker 无存活实例（心跳陈旧）",
                "detail": {"stale_workers": stale, "active_workers": active},
            }
        if stale > 0:
            return {
                "severity": "warning",
                "title": f"{stale} 个 Worker 实例心跳陈旧",
                "detail": {"stale_workers": stale, "active_workers": active},
            }
        return None

    if rule_code == "queue_backlog":
        backlog = int(queues.get("arq:queue") or 0)
        if backlog > QUEUE_BACKLOG_WARN:
            return {
                "severity": "warning",
                "title": f"ARQ 队列积压 {backlog}",
                "detail": {"queue_length": backlog, "threshold": QUEUE_BACKLOG_WARN},
            }
        return None

    if rule_code == "job_failures":
        failures = workers.get("recent_job_failures") or 0
        if failures > 0:
            return {
                "severity": "warning",
                "title": f"最近 1 小时 {failures} 个 Job 失败",
                "detail": {"recent_job_failures": failures},
            }
        return None

    if rule_code == "outbox_backlog":
        pending = workers.get("outbox_pending") or 0
        failed = workers.get("outbox_failed") or 0
        if pending > OUTBOX_PENDING_WARN or failed > 0:
            return {
                "severity": "warning",
                "title": f"Outbox 积压 {pending} / 失败 {failed}",
                "detail": {"outbox_pending": pending, "outbox_failed": failed},
            }
        return None

    if rule_code == "dead_letter":
        dead_runs = workers.get("dead_letter_runs") or 0
        dead_steps = workers.get("dead_letter_steps") or 0
        if dead_runs > 0 or dead_steps > 0:
            return {
                "severity": "warning",
                "title": f"死信任务：run={dead_runs} step={dead_steps}",
                "detail": {"dead_letter_runs": dead_runs, "dead_letter_steps": dead_steps},
            }
        return None

    if rule_code == "auth_failures":
        failures = security.get("auth_failures_1h") or 0
        if failures > AUTH_FAILURES_WARN:
            return {
                "severity": "warning",
                "title": f"最近 1 小时 {failures} 次认证失败/越权",
                "detail": {"auth_failures_1h": failures, "threshold": AUTH_FAILURES_WARN},
            }
        return None

    if rule_code == "backup_missing":
        status = backup.get("latest_status")
        if status in (None, "none"):
            return {
                "severity": "critical",
                "title": "尚无数据库备份记录",
                "detail": {"total_backups": backup.get("total_backups", 0)},
            }
        if status == "failed":
            return {
                "severity": "critical",
                "title": "最近数据库备份失败",
                "detail": {"latest_status": status},
            }
        return None

    if rule_code == "backup_stale":
        latest_at = backup.get("latest_backup_at")
        if latest_at:
            try:
                latest_dt = datetime.fromisoformat(latest_at)
                if latest_dt.tzinfo is None:
                    latest_dt = latest_dt.replace(tzinfo=timezone.utc)
                if (_now() - latest_dt).total_seconds() > BACKUP_STALE_HOURS * 3600:
                    return {
                        "severity": "warning",
                        "title": "最近备份已超过 24 小时",
                        "detail": {"latest_backup_at": latest_at},
                    }
            except (ValueError, TypeError):
                return None
        return None

    if rule_code == "slow_queries":
        slow = pg.get("slow_queries") or 0
        if slow > SLOW_QUERIES_WARN:
            return {
                "severity": "warning",
                "title": f"{slow} 条慢查询（>5s）",
                "detail": {"slow_queries": slow, "threshold": SLOW_QUERIES_WARN},
            }
        return None

    return None


# 全部规则清单（稳定顺序，用于评估与文档）
RULES: list[str] = [
    "db_unavailable",
    "redis_unavailable",
    "worker_stale",
    "queue_backlog",
    "job_failures",
    "outbox_backlog",
    "dead_letter",
    "auth_failures",
    "backup_missing",
    "backup_stale",
    "slow_queries",
]


def evaluate_alerts(metrics: dict[str, Any]) -> list[dict]:
    """评估所有规则，返回触发的告警 dict 列表（含 rule_code / fingerprint）。"""
    results: list[dict] = []
    for rule in RULES:
        fired = _eval_rule(rule, metrics)
        if fired is None:
            continue
        results.append({
            "rule_code": rule,
            "fingerprint": f"{rule}:{fired.get('severity', 'warning')}",
            "severity": fired["severity"],
            "title": fired["title"],
            "detail": fired["detail"],
        })
    return results


def persist_alerts(results: list[dict]) -> int:
    """持久化 firing 告警事件（幂等去重），并自动 resolve 恢复的规则。

    返回本次新建的 firing 事件数。同一 fingerprint 已 firing 不重复建。
    """
    created = 0
    with SessionLocal() as db:
        active_fingerprints = {r["fingerprint"] for r in results}
        for r in results:
            existing = db.query(OpsAlertEvent).filter(
                OpsAlertEvent.fingerprint == r["fingerprint"],
                OpsAlertEvent.status == "firing",
            ).first()
            if existing is not None:
                continue
            db.add(OpsAlertEvent(
                rule_code=r["rule_code"],
                fingerprint=r["fingerprint"],
                severity=r["severity"],
                title=r["title"],
                detail=r["detail"],
                status="firing",
                notification_channel="database_event",
                notification_status="recorded",
                notified_at=_now(),
            ))
            created += 1
        # 自动 resolve：之前 firing 但本次未触发的规则
        db.query(OpsAlertEvent).filter(
            OpsAlertEvent.status == "firing",
            OpsAlertEvent.fingerprint.notin_(active_fingerprints),
        ).update({"status": "resolved", "resolved_at": _now()}, synchronize_session=False)
        db.commit()
    return created


def run_alert_evaluation(metrics: dict[str, Any] | None = None) -> dict:
    """评估 + 持久化告警。fail-open：异常返回错误信息，不向调用方抛。

    供监控巡检定时任务或管理命令调用。
    """
    try:
        if metrics is None:
            from app.routers.monitoring import collect_metrics
            metrics = collect_metrics()
        results = evaluate_alerts(metrics)
        created = persist_alerts(results)
        return {"evaluated": len(RULES), "firing": len(results), "created": created}
    except Exception as exc:  # noqa: BLE001 - fail-open
        return {"error": f"{type(exc).__name__}: {exc}"}
