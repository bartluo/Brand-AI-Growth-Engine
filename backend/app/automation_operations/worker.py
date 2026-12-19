"""P4-M25 Worker 心跳与运行状态。

设计要点：
- 每次 Worker 进程启动生成唯一 `instance_id`（host:pid:boot_uuid），重启即新实例，
  不复用旧记录，避免把残留的旧 Worker 记录误判为在线。
- 心跳与状态判定一律使用服务端时间（数据库 `now()`），不依赖浏览器或客户端时钟。
- 上报幂等：按 `instance_id` upsert，同一实例多次上报只更新不重复插入。
- 多进程 / 多实例：每个进程独立记录，支持并发部署。

本模块只写 `worker_heartbeats`，不触碰任何业务实体。
"""
from __future__ import annotations

import logging
import os
import socket
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.automation_operations import (
    WORKER_STATUS_RUNNING,
    WORKER_STATUS_STOPPED,
    WorkerHeartbeat,
)

logger = logging.getLogger("automation_operations.worker")

# 心跳过期阈值：超过该时长未上报即判定疑似失联（秒）
HEARTBEAT_STALE_SECONDS = 120

# Worker 运行状态（服务端判定结果）
STATE_RUNNING = "running"
STATE_STALE = "stale"
STATE_STOPPED = "stopped"
# 停止后允许的时间漂移（秒），避免时钟微小偏差
_STOP_GRACE_SECONDS = 5

_BOOT_TOKEN = uuid.uuid4().hex


def new_instance_id() -> str:
    """生成进程级唯一实例标识：host:pid:boot_uuid。"""
    return f"{socket.gethostname()}:{os.getpid()}:{_BOOT_TOKEN}"


class WorkerHeartbeatTracker:
    """单进程内的心跳与任务计数追踪器。

    `register()` 在进程启动时调用一次，生成新实例并写入初始心跳；
    `beat()` 由周期任务或任务结束回调调用；`mark_stopped()` 在进程关闭时调用。
    """

    def __init__(
        self, instance_id: str | None = None, queue_name: str = "", max_concurrency: int = 0
    ) -> None:
        self.instance_id = instance_id or new_instance_id()
        self.queue_name = queue_name
        # P4-M27: Worker 申报的真实执行能力；0 表示未申报，不伪造容量
        self.max_concurrency = max(0, int(max_concurrency))
        self.hostname = socket.gethostname()
        self.pid = os.getpid()
        self.jobs_started = 0
        self.jobs_succeeded = 0
        self.jobs_failed = 0
        self.last_error: str | None = None

    # ---- 写入 -------------------------------------------------------------

    def register(self, db: Session) -> WorkerHeartbeat:
        """登记实例（幂等 upsert）。重复调用只刷新心跳，不产生重复记录。"""
        stmt = pg_insert(WorkerHeartbeat).values(
            id=uuid.uuid4(),
            instance_id=self.instance_id,
            hostname=self.hostname,
            pid=self.pid,
            queue_name=self.queue_name,
            status=WORKER_STATUS_RUNNING,
            max_concurrency=self.max_concurrency,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[WorkerHeartbeat.instance_id],
            set_={
                "status": WORKER_STATUS_RUNNING,
                "last_heartbeat_at": func.now(),
                "stopped_at": None,
                "updated_at": func.now(),
                "max_concurrency": self.max_concurrency,
            },
        )
        db.execute(stmt)
        db.commit()
        return self._load(db)

    def beat(self, db: Session, *, touch_activity: bool = False) -> WorkerHeartbeat:
        """上报心跳。只更新本实例，使用数据库时间。"""
        values: dict = {
            "status": WORKER_STATUS_RUNNING,
            "last_heartbeat_at": func.now(),
            "updated_at": func.now(),
            "jobs_started": self.jobs_started,
            "jobs_succeeded": self.jobs_succeeded,
            "jobs_failed": self.jobs_failed,
        }
        if touch_activity:
            values["last_activity_at"] = func.now()
        if self.last_error is not None:
            values["last_error"] = self.last_error
        db.execute(
            update(WorkerHeartbeat)
            .where(WorkerHeartbeat.instance_id == self.instance_id)
            .values(**values)
        )
        db.commit()
        return self._load(db)

    def record_job(
        self,
        db: Session,
        *,
        succeeded: bool,
        error: str | None = None,
        duration_seconds: float | None = None,
    ) -> None:
        """记录一次任务结果并立即刷新心跳、活动时间与容量统计。"""
        self.jobs_started += 1
        if succeeded:
            self.jobs_succeeded += 1
        else:
            self.jobs_failed += 1
            if error:
                self.last_error = error[:2000]
        values: dict = {
            "window_succeeded": WorkerHeartbeat.window_succeeded + (1 if succeeded else 0),
            "window_failed": WorkerHeartbeat.window_failed + (0 if succeeded else 1),
        }
        if duration_seconds is not None:
            values["last_job_duration_seconds"] = max(0.0, float(duration_seconds))
        db.execute(
            update(WorkerHeartbeat)
            .where(WorkerHeartbeat.instance_id == self.instance_id)
            .values(**values)
        )
        db.commit()
        self.beat(db, touch_activity=True)

    def set_concurrency(self, db: Session, *, delta: int) -> None:
        """原子增减当前并发使用量；下限为 0，避免异常回调把容量减成负数。"""
        db.execute(
            update(WorkerHeartbeat)
            .where(WorkerHeartbeat.instance_id == self.instance_id)
            .values(
                current_concurrency=func.greatest(
                    0, WorkerHeartbeat.current_concurrency + int(delta)
                ),
                updated_at=func.now(),
            )
        )
        db.commit()

    def mark_stopped(self, db: Session) -> None:
        """标记本实例已停止（只影响本实例记录）。"""
        db.execute(
            update(WorkerHeartbeat)
            .where(
                WorkerHeartbeat.instance_id == self.instance_id,
                WorkerHeartbeat.status == WORKER_STATUS_RUNNING,
            )
            .values(status=WORKER_STATUS_STOPPED, stopped_at=func.now(), updated_at=func.now())
        )
        db.commit()

    def _load(self, db: Session) -> WorkerHeartbeat:
        return db.execute(
            select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == self.instance_id)
        ).scalar_one()


# ---- 状态判定 --------------------------------------------------------------


def evaluate_worker_state(
    *,
    status: str,
    last_heartbeat_at: datetime | None,
    stopped_at: datetime | None,
    now: datetime,
    stale_seconds: int = HEARTBEAT_STALE_SECONDS,
) -> str:
    """基于服务端时间判定 Worker 状态：running / stale / stopped。

    - 已显式停止 → stopped；
    - 未停止但心跳超过阈值 → stale（疑似失联）；
    - 其余 → running（在线）。
    """
    if status == WORKER_STATUS_STOPPED:
        return "stopped"
    if stopped_at is not None and (now - stopped_at).total_seconds() > _STOP_GRACE_SECONDS:
        return "stopped"
    if last_heartbeat_at is None:
        return "stale"
    if (now - last_heartbeat_at).total_seconds() > stale_seconds:
        return "stale"
    return "running"


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def server_now(db: Session) -> datetime:
    """读取数据库当前时间，作为状态判定的唯一时间源。"""
    return _as_utc(db.execute(select(func.now())).scalar_one())


def serialize_worker(
    row: WorkerHeartbeat, *, now: datetime, stale_seconds: int = HEARTBEAT_STALE_SECONDS
) -> dict:
    last_beat = _as_utc(row.last_heartbeat_at) if row.last_heartbeat_at else None
    state = evaluate_worker_state(
        status=row.status,
        last_heartbeat_at=last_beat,
        stopped_at=_as_utc(row.stopped_at) if row.stopped_at else None,
        now=now,
        stale_seconds=stale_seconds,
    )
    heartbeat_age = int((now - last_beat).total_seconds()) if last_beat else None
    return {
        "instance_id": row.instance_id,
        "hostname": row.hostname,
        "pid": row.pid,
        "queue_name": row.queue_name,
        "state": state,
        "status": row.status,
        "started_at": _as_utc(row.started_at) if row.started_at else None,
        "last_heartbeat_at": last_beat,
        "last_activity_at": _as_utc(row.last_activity_at) if row.last_activity_at else None,
        "stopped_at": _as_utc(row.stopped_at) if row.stopped_at else None,
        "heartbeat_age_seconds": heartbeat_age,
        "stale_threshold_seconds": stale_seconds,
        "jobs_started": row.jobs_started,
        "jobs_succeeded": row.jobs_succeeded,
        "jobs_failed": row.jobs_failed,
        "last_error": row.last_error,
    }


def list_workers(db: Session, *, limit: int = 200) -> list[dict]:
    """列出 Worker 实例（最近心跳优先），状态基于服务端时间计算。"""
    now = server_now(db)
    rows = (
        db.execute(
            select(WorkerHeartbeat)
            .order_by(WorkerHeartbeat.last_heartbeat_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [serialize_worker(row, now=now) for row in rows]


def get_worker(db: Session, instance_id: str) -> dict | None:
    row = db.execute(
        select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == instance_id)
    ).scalar_one_or_none()
    if row is None:
        return None
    return serialize_worker(row, now=server_now(db))


def worker_summary(db: Session) -> dict:
    """Worker 在线情况汇总（基于服务端时间）。"""
    now = server_now(db)
    rows = db.execute(select(WorkerHeartbeat)).scalars().all()
    states = {"running": 0, "stale": 0, "stopped": 0}
    for row in rows:
        state = evaluate_worker_state(
            status=row.status,
            last_heartbeat_at=_as_utc(row.last_heartbeat_at) if row.last_heartbeat_at else None,
            stopped_at=_as_utc(row.stopped_at) if row.stopped_at else None,
            now=now,
        )
        states[state] = states.get(state, 0) + 1
    return {
        "total": len(rows),
        "running": states["running"],
        "stale": states["stale"],
        "stopped": states["stopped"],
        "checked_at": now,
        "stale_threshold_seconds": HEARTBEAT_STALE_SECONDS,
    }


# ---- ARQ 生命周期钩子 --------------------------------------------------------

# 进程内单例：一个 Worker 进程只有一个实例标识
_tracker: WorkerHeartbeatTracker | None = None


def get_tracker() -> WorkerHeartbeatTracker:
    global _tracker
    if _tracker is None:
        _tracker = WorkerHeartbeatTracker(queue_name="arq:queue")
    return _tracker


def current_instance_id() -> str | None:
    """当前进程已登记的 Worker 实例标识；未登记返回 None（不伪造实例名）。"""
    if _tracker is None:
        return None
    return _tracker.instance_id


async def on_worker_startup(ctx: dict) -> None:
    """ARQ 启动钩子：登记新实例（重启即新实例）。"""
    from app.db.session import SessionLocal

    tracker = get_tracker()
    # P4-M27: 从 ARQ WorkerSettings 读取申报的真实并发能力
    settings = ctx.get("settings")
    max_jobs = int(getattr(settings, "max_jobs", 0) or 0)
    if max_jobs > 0:
        tracker.max_concurrency = max_jobs
    db = SessionLocal()
    try:
        tracker.register(db)
        logger.info("worker heartbeat registered: %s", tracker.instance_id)
    except Exception:  # noqa: BLE001 - 观测失败不得阻断 Worker 启动
        logger.exception("worker heartbeat registration failed")
        db.rollback()
    finally:
        db.close()


async def on_worker_shutdown(ctx: dict) -> None:
    from app.db.session import SessionLocal

    tracker = get_tracker()
    db = SessionLocal()
    try:
        tracker.mark_stopped(db)
    except Exception:  # noqa: BLE001
        logger.exception("worker heartbeat stop failed")
        db.rollback()
    finally:
        db.close()


async def heartbeat_tick(ctx: dict) -> dict:
    """周期心跳任务：刷新本实例心跳。"""
    from app.db.session import SessionLocal

    tracker = get_tracker()
    db = SessionLocal()
    try:
        tracker.beat(db)
        return {"instance_id": tracker.instance_id, "status": "ok"}
    except Exception as exc:  # noqa: BLE001
        logger.exception("worker heartbeat tick failed")
        db.rollback()
        return {"instance_id": tracker.instance_id, "status": "failed", "error": str(exc)}
    finally:
        db.close()


async def record_job_outcome(ctx: dict) -> None:
    """ARQ after_job_end 钩子：刷新心跳并回收真实并发占用。

    arq 0.28 的 `after_job_end(ctx)` 不携带执行结果；成功/失败由任务函数按真实
    返回值回写 `automation_job_records`，这里按 ARQ Job ID 反查真实终态，查不到
    时不判定成功或失败，绝不伪造结果。
    """
    from app.db.session import SessionLocal
    from app.models.automation_operations import JOB_STATE_SUCCEEDED, AutomationJobRecord
    from sqlalchemy import select
    from time import monotonic

    tracker = get_tracker()
    db = SessionLocal()
    try:
        tracker.set_concurrency(db, delta=-1)
        duration: float | None = None
        started = ctx.get("_m27_started_at")
        if isinstance(started, (int, float)):
            duration = max(0.0, monotonic() - float(started))

        succeeded: bool | None = None
        job_id = ctx.get("job_id")
        if job_id:
            state = db.scalar(
                select(AutomationJobRecord.state).where(
                    AutomationJobRecord.arq_job_id == str(job_id)
                )
            )
            if state == JOB_STATE_SUCCEEDED:
                succeeded = True
            elif state is not None:
                succeeded = False

        if succeeded is None:
            tracker.beat(db, touch_activity=True)
        else:
            tracker.record_job(db, succeeded=succeeded, duration_seconds=duration)
    except Exception:  # noqa: BLE001
        logger.exception("worker job outcome record failed")
        db.rollback()
    finally:
        db.close()


def reset_tracker_for_tests() -> None:
    global _tracker
    _tracker = None


__all__ = [
    "HEARTBEAT_STALE_SECONDS",
    "WorkerHeartbeatTracker",
    "evaluate_worker_state",
    "get_tracker",
    "get_worker",
    "heartbeat_tick",
    "list_workers",
    "mark_stopped",
    "new_instance_id",
    "on_worker_shutdown",
    "on_worker_startup",
    "record_job_outcome",
    "reset_tracker_for_tests",
    "server_now",
    "serialize_worker",
    "worker_summary",
]


def mark_stopped(db: Session, instance_id: str) -> bool:
    """把指定实例标记为已停止（用于运维确认失联实例）。返回是否命中。"""
    result = db.execute(
        update(WorkerHeartbeat)
        .where(
            WorkerHeartbeat.instance_id == instance_id,
            WorkerHeartbeat.status == WORKER_STATUS_RUNNING,
        )
        .values(status=WORKER_STATUS_STOPPED, stopped_at=func.now(), updated_at=func.now())
    )
    db.commit()
    return result.rowcount > 0


# ---- 指定实例的操作（多实例/测试可直接调用，不依赖进程内单例）----------------


def register_worker(db: Session, instance_id: str, queue_name: str = "arq:queue") -> WorkerHeartbeat:
    """登记指定实例（幂等 upsert，重复调用不产生重复记录）。"""
    hostname, pid = _parse_instance(instance_id)
    stmt = pg_insert(WorkerHeartbeat).values(
        id=uuid.uuid4(),
        instance_id=instance_id,
        hostname=hostname,
        pid=pid,
        queue_name=queue_name,
        status=WORKER_STATUS_RUNNING,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[WorkerHeartbeat.instance_id],
        set_={
            "status": WORKER_STATUS_RUNNING,
            "last_heartbeat_at": func.now(),
            "stopped_at": None,
            "updated_at": func.now(),
        },
    )
    db.execute(stmt)
    db.commit()
    return _load_heartbeat(db, instance_id)


def beat(db: Session, instance_id: str) -> WorkerHeartbeat:
    """刷新指定实例心跳（使用数据库时间）。"""
    db.execute(
        update(WorkerHeartbeat)
        .where(WorkerHeartbeat.instance_id == instance_id)
        .values(
            status=WORKER_STATUS_RUNNING,
            last_heartbeat_at=func.now(),
            updated_at=func.now(),
        )
    )
    db.commit()
    return _load_heartbeat(db, instance_id)


def record_job(
    db: Session, instance_id: str, *, succeeded: bool, error: str | None = None
) -> None:
    """为指定实例累加任务计数并刷新心跳。"""
    values: dict = {
        "jobs_started": WorkerHeartbeat.jobs_started + 1,
        "last_heartbeat_at": func.now(),
        "last_activity_at": func.now(),
        "updated_at": func.now(),
    }
    if succeeded:
        values["jobs_succeeded"] = WorkerHeartbeat.jobs_succeeded + 1
    else:
        values["jobs_failed"] = WorkerHeartbeat.jobs_failed + 1
        if error:
            values["last_error"] = error[:2000]
    db.execute(
        update(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == instance_id).values(**values)
    )
    db.commit()


def _load_heartbeat(db: Session, instance_id: str) -> WorkerHeartbeat:
    return db.execute(
        select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == instance_id)
    ).scalar_one()


def _parse_instance(instance_id: str) -> tuple[str, int]:
    parts = instance_id.split(":")
    hostname = parts[0] if parts else ""
    pid = 0
    if len(parts) > 1:
        try:
            pid = int(parts[1])
        except ValueError:
            pid = 0
    return hostname, pid
