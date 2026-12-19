"""P4-M25 自动化执行基础设施可观测性与故障恢复 API。

前缀：/api/v1/growth-automation/operations
RBAC：
- 读接口（GET）：content.view；
- 人工重试 / 人工处理（POST）：content.edit（服务端二次校验，不依赖前端隐藏按钮）。
品牌隔离：AuthContext.can_access_brand，跨品牌一律 403。

安全边界（硬约束）：
- 不修改/启停/发布规则，不批准内容，不调整预算，不投放广告，不扣款；
- 不绕过 M18 仿真、M23 治理状态机、M24 巡检暂停；
- 不无条件重放 Outbox，不删除事件清理积压；
- 不重复创建 M16 任务 / 重复产生 M17 动作（复用既有幂等回执与状态机）。
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.automation_governance.config import resolve_brand
from app.automation_operations import health, job_records, links, recovery, traces, worker
from app.db.session import get_db
from app.growth_execution.service import ApiException

router = APIRouter(
    prefix="/api/v1/growth-automation/operations",
    tags=["P4-M25 自动化执行基础设施可观测性与故障恢复"],
)

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]


def _actor(auth: AuthContext) -> str:
    if auth.user_id:
        return f"user:{auth.user_id}"
    if auth.api_key_id:
        return f"apikey:{auth.api_key_id}"
    return "system"


def _handle(exc: recovery.RecoveryError) -> None:
    raise ApiException(exc.status_code, exc.code, exc.message)


# ============================================================
# 健康概览
# ============================================================


@router.get("/overview", dependencies=VIEW)
def get_overview(
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """基础设施健康概览（等级 + 证据 + 数据采集完整性）。"""
    resolve_brand(auth, brand_id)
    return health.health_overview(db)


# ============================================================
# Worker
# ============================================================


@router.get("/workers", dependencies=VIEW)
def list_workers(
    brand_id: uuid.UUID = Query(...),
    limit: int = Query(200, ge=1, le=500),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """Worker 状态与心跳列表（服务端时间判定在线/疑似失联/已停止）。"""
    resolve_brand(auth, brand_id)
    return {
        "summary": worker.worker_summary(db),
        "items": worker.list_workers(db, limit=limit),
        "stale_seconds": worker.HEARTBEAT_STALE_SECONDS,
    }


@router.get("/workers/{worker_id}", dependencies=VIEW)
def get_worker(
    worker_id: str,
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """单个 Worker 详情。"""
    resolve_brand(auth, brand_id)
    row = worker.get_worker(db, worker_id)
    if row is None:
        raise ApiException(404, "WORKER_NOT_FOUND", "Worker 实例不存在")
    return row


# ============================================================
# 队列 / Outbox
# ============================================================


@router.get("/queues", dependencies=VIEW)
def get_queues(
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """队列健康：各实体口径独立统计，不相加为"任务总量"。"""
    resolve_brand(auth, brand_id)
    queue = health.collect_queue_health(db)
    stale = health.collect_stale_runs(db)
    workers = worker.worker_summary(db)
    return {
        "entities": {
            "arq_queue": queue,
            "outbox_events": health.collect_outbox_health(db),
            "automation_runs": _run_counts(db),
            "governance_runs": _governance_counts(db),
        },
        "workers": workers,
        "timeouts": stale,
        "note": "ARQ 队列任务 / Outbox 事件 / M17 运行实例 / M16 执行任务 / M24 巡检执行"
                "属于不同实体，分别统计，不做总量相加。",
    }


def _run_counts(db: Session) -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.models import GrowthAutomationRun

    rows = db.execute(
        select(GrowthAutomationRun.status, func.count()).group_by(GrowthAutomationRun.status)
    ).all()
    counts = {status: int(n) for status, n in rows}
    return {
        "status": "ok",
        "by_status": counts,
        "waiting": counts.get("pending", 0) + counts.get("waiting", 0),
        "running": counts.get("evaluating", 0) + counts.get("running", 0),
        "succeeded": counts.get("succeeded", 0),
        "failed": counts.get("failed", 0),
        "manual_review": counts.get("manual_review", 0),
    }


def _governance_counts(db: Session) -> dict[str, Any]:
    from sqlalchemy import func, select

    from app.models.automation_governance_alerting import AutomationGovernanceScheduleRun

    rows = db.execute(
        select(
            AutomationGovernanceScheduleRun.status, func.count()
        ).group_by(AutomationGovernanceScheduleRun.status)
    ).all()
    counts = {status: int(n) for status, n in rows}
    return {"status": "ok", "by_status": counts}


@router.get("/outbox", dependencies=VIEW)
def get_outbox(
    brand_id: uuid.UUID = Query(...),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """Outbox 投递监控（待投递/已投递/失败/重试分布/超上限/最近失败）。"""
    resolve_brand(auth, brand_id)
    return {
        "summary": health.collect_outbox_health(db),
        "recent_failures": health.collect_outbox_failures(db, limit=limit),
    }


@router.get("/outbox/{event_id}", dependencies=VIEW)
def get_outbox_event(
    event_id: uuid.UUID,
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """Outbox 事件详情 + 链路。"""
    resolve_brand(auth, brand_id)
    try:
        trace = traces_build(db, str(event_id), brand_id=brand_id)
    except ValueError as exc:
        raise ApiException(400, "INVALID_TRACE_ID", str(exc))
    if trace.get("root_kind") != "outbox_event":
        raise ApiException(404, "OUTBOX_EVENT_NOT_FOUND", "Outbox 事件不存在")
    return trace


# ============================================================
# 失败任务 / 死信
# ============================================================


def _attach_recovery(db: Session, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for item in items:
        state = recovery.recovery_state_for(db, item["entity_type"], uuid.UUID(item["entity_id"]))
        item["recovery_state"] = state["recovery_state"] if state else None
        item["last_recovery"] = state
    return items


@router.get("/failures", dependencies=VIEW)
def list_failures(
    brand_id: uuid.UUID = Query(...),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """统一失败任务列表（含可重试性判断与人工处理记录）。"""
    resolve_brand(auth, brand_id)
    items = health.list_failures(db, limit=limit, include_dead=True)
    items = [i for i in items if i["brand_id"] == str(brand_id)]
    return {
        "items": _attach_recovery(db, items),
        "total": len(items),
        "permissions": _permissions(auth),
    }


@router.get("/failures/{failure_id}", dependencies=VIEW)
def get_failure(
    failure_id: uuid.UUID,
    brand_id: uuid.UUID = Query(...),
    entity_type: str | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """失败任务详情（含链路与恢复历史）。"""
    resolve_brand(auth, brand_id)
    items = _attach_recovery(db, health.list_failures(db, limit=500, include_dead=True))
    item = next(
        (i for i in items if i["entity_id"] == str(failure_id)
         and (entity_type is None or i["entity_type"] == entity_type)),
        None,
    )
    if item is None or item["brand_id"] != str(brand_id):
        raise ApiException(404, "FAILURE_NOT_FOUND", "失败任务不存在")
    try:
        item["trace"] = traces_build(db, str(failure_id), brand_id=brand_id)
    except ValueError:
        item["trace"] = {"linked": False, "unlinked_reason": "trace 构建失败"}
    return item


@router.get("/dead-letters", dependencies=VIEW)
def list_dead_letters(
    brand_id: uuid.UUID = Query(...),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """死信任务列表（需人工介入）。"""
    resolve_brand(auth, brand_id)
    items = [i for i in health.list_dead_letters(db, limit=limit) if i["brand_id"] == str(brand_id)]
    return {
        "items": _attach_recovery(db, items),
        "total": len(items),
        "permissions": _permissions(auth),
    }


@router.get("/dead-letters/{failure_id}", dependencies=VIEW)
def get_dead_letter(
    failure_id: uuid.UUID,
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return get_failure(failure_id=failure_id, brand_id=brand_id, entity_type=None, db=db, auth=auth)


# ============================================================
# 写操作：安全重试 / 人工处理（服务端二次校验）
# ============================================================


@router.post("/failures/{failure_id}/retry", dependencies=EDIT)
def retry_failure(
    failure_id: uuid.UUID,
    payload: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """安全重试。原因必填；全部校验在服务端执行。"""
    brand_id = _brand_from_payload(auth, payload)
    try:
        result = recovery.retry_failure(
            db,
            failure_id=failure_id,
            entity_type=payload.get("entity_type"),
            brand_id=brand_id,
            actor=_actor(auth),
            reason=str(payload.get("reason") or ""),
        )
    except recovery.RecoveryError as exc:
        _handle(exc)
    return {"permissions": _permissions(auth), "result": result}


@router.post("/failures/{failure_id}/resolve", dependencies=EDIT)
def resolve_failure(
    failure_id: uuid.UUID,
    payload: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """人工处理：mark_recovered / mark_permanently_failed / ignore。"""
    brand_id = _brand_from_payload(auth, payload)
    try:
        result = recovery.resolve_failure(
            db,
            failure_id=failure_id,
            entity_type=payload.get("entity_type"),
            brand_id=brand_id,
            action=str(payload.get("action") or ""),
            actor=_actor(auth),
            reason=str(payload.get("reason") or ""),
        )
    except recovery.RecoveryError as exc:
        _handle(exc)
    return {"permissions": _permissions(auth), "result": result}


def _brand_from_payload(auth: AuthContext, payload: dict[str, Any]) -> uuid.UUID:
    raw = payload.get("brand_id")
    if not raw:
        raise ApiException(400, "BRAND_REQUIRED", "必须指定 brand_id")
    try:
        brand_id = uuid.UUID(str(raw))
    except ValueError:
        raise ApiException(400, "INVALID_BRAND_ID", "brand_id 格式非法")
    resolve_brand(auth, brand_id)
    return brand_id


def _permissions(auth: AuthContext) -> dict[str, Any]:
    """返回当前身份可执行的动作（供前端按钮展示，实际授权仍在服务端）。"""
    allowed = auth.has_permission("content.edit")
    return {
        "can_retry": allowed,
        "can_resolve": allowed,
        "can_view": auth.has_permission("content.view"),
    }


# ============================================================
# 链路 / 恢复历史
# ============================================================


def traces_build(db: Session, trace_id: str, *, brand_id: uuid.UUID | None = None):
    return traces.build_trace(db, trace_id=trace_id, brand_id=brand_id)


@router.get("/traces/{trace_id}", dependencies=VIEW)
def get_trace(
    trace_id: str,
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """执行链路详情（缺失关联明确标记）。"""
    resolve_brand(auth, brand_id)
    try:
        return traces_build(db, trace_id, brand_id=brand_id)
    except ValueError as exc:
        raise ApiException(400, "INVALID_TRACE_ID", str(exc))


@router.get("/links/search", dependencies=VIEW)
def search_links(
    brand_id: uuid.UUID = Query(...),
    trace_id: str | None = Query(None, max_length=120),
    arq_job_id: str | None = Query(None, max_length=120),
    outbox_event_id: uuid.UUID | None = Query(None),
    business_entity_id: uuid.UUID | None = Query(None),
    worker_instance_id: str | None = Query(None, max_length=200),
    uncertain_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=links.MAX_LIMIT),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """P4-M26 链路检索：Trace / ARQ Job / Outbox Event / 业务实体 / Worker 实例。"""
    resolve_brand(auth, brand_id)
    return links.search_links(
        db,
        brand_id=brand_id,
        trace_id=trace_id,
        arq_job_id=arq_job_id,
        outbox_event_id=outbox_event_id,
        business_entity_id=business_entity_id,
        worker_instance_id=worker_instance_id,
        uncertain_only=uncertain_only,
        limit=limit,
    )


@router.get("/job-records/{record_id}", dependencies=VIEW)
def get_job_record(
    record_id: uuid.UUID,
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """单条 ARQ 入队记录（含重试关系与不确定标记）。"""
    resolve_brand(auth, brand_id)
    row = links.get_job_record(db, brand_id=brand_id, record_id=record_id)
    if row is None:
        raise ApiException(404, "JOB_RECORD_NOT_FOUND", "入队记录不存在或不属于该品牌")
    return links.job_row(row)


@router.post("/job-records/{record_id}/reconcile", dependencies=EDIT)
def reconcile_job_record(
    record_id: uuid.UUID,
    payload: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """核对入队结果不确定的记录（只接受可验证 ARQ Job ID，不自动重投）。"""
    brand_id = uuid.UUID(str(payload.get("brand_id")))
    resolve_brand(auth, brand_id)
    arq_job_id = payload.get("arq_job_id")
    try:
        return links.reconcile(
            db, brand_id=brand_id, record_id=record_id, arq_job_id=arq_job_id
        )
    except job_records.JobRecordError as exc:
        raise ApiException(409, "JOB_RECORD_ERROR", str(exc))


@router.post("/job-records/{record_id}/confirm", dependencies=EDIT)
def confirm_job_record(
    record_id: uuid.UUID,
    payload: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """人工确认不确定入队记录：仅“确认已入队”或“确认放弃”，不触发重投。"""
    brand_id = uuid.UUID(str(payload.get("brand_id")))
    resolve_brand(auth, brand_id)
    action = str(payload.get("action") or "")
    reason = str(payload.get("reason") or "")
    if not reason:
        raise ApiException(422, "REASON_REQUIRED", "人工确认必须填写原因")
    try:
        return links.confirm(
            db,
            brand_id=brand_id,
            record_id=record_id,
            action=action,
            reason=reason,
            actor=_actor(auth),
        )
    except job_records.JobRecordError as exc:
        raise ApiException(409, "JOB_RECORD_ERROR", str(exc))


@router.get("/recovery-history", dependencies=VIEW)
def get_recovery_history(
    brand_id: uuid.UUID = Query(...),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """恢复操作历史（每次独立审计）。"""
    resolve_brand(auth, brand_id)
    return {"items": recovery.recovery_history(db, brand_id=brand_id, limit=limit)}
