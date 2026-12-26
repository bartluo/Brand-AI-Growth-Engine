"""P4-M34 增长闭环统一编排服务。

- 流程/步骤状态机与租约、fencing、并发领取、退避重试、死信与人工恢复集中在此；
- 人工关口全部要求服务端 AuthContext 权限；
- 所有步骤独立记录、审计与 Outbox 事件同事务提交。
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, exists, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.db.session import SessionLocal
from app.core.exceptions import AppError
from app.growth_automation.outbox import emit_business_event
from app.publishing.service import PublishDenied
from app.growth_performance import service as performance_service
from app.models.growth_loop import (
    FLOW_STEP_DEFINITIONS,
    GrowthLoopFlow,
    GrowthLoopFlowAudit,
    GrowthLoopFlowStep,
    GrowthLoopN8nExecution,
    GrowthLoopRetest,
    GrowthLoopSignal,
)
from app.schemas.growth_loop import (
    FlowControlRequest,
    FlowCreateRequest,
    HumanContentApprovalRequest,
    HumanDecisionRequest,
    HumanRetestReviewRequest,
    N8nCallbackRequest,
    SignalIngestRequest,
)

from . import integration
from .state import (
    LEASE_SECONDS,
    MAX_ATTEMPTS,
    STEP_OWNERSHIP,
    GrowthLoopStateError,
    assert_flow_transition,
    assert_step_transition,
    backoff_seconds,
    stable_hash,
    utcnow,
)


def _actor(auth: AuthContext) -> str:
    return f"user:{auth.user_id}" if auth.user_id else "api_key"


def _brand_guard(auth: AuthContext, brand_id: uuid.UUID) -> None:
    if not auth.can_access_brand(brand_id):
        raise GrowthLoopStateError("BRAND_FORBIDDEN", "无权访问该品牌数据", 403)


def _require(auth: AuthContext, permission: str) -> None:
    if not auth.has_permission(permission):
        raise GrowthLoopStateError("PERMISSION_DENIED", f"缺少权限 {permission}", 403)


def write_audit(
    db: Session,
    *,
    flow: GrowthLoopFlow,
    action: str,
    actor: str,
    from_status: str | None,
    to_status: str | None,
    note: str = "",
    payload: dict[str, Any] | None = None,
    step_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> GrowthLoopFlowAudit:
    """追加式审计；与业务写入同事务，失败必然回滚。"""
    row = GrowthLoopFlowAudit(
        brand_id=flow.brand_id,
        flow_id=flow.id,
        step_id=step_id,
        action=action,
        actor=actor,
        from_status=from_status,
        to_status=to_status,
        note=(note or "")[:2000],
        payload=payload or {},
        trace_id=flow.trace_id,
        idempotency_key=idempotency_key or f"{flow.trace_id}:{action}:{uuid.uuid4()}",
    )
    db.add(row)
    db.flush()
    return row


def _emit_step_event(
    db: Session, flow: GrowthLoopFlow, step: GrowthLoopFlowStep, event_suffix: str, payload: dict[str, Any]
) -> None:
    emit_business_event(
        db,
        event_type=f"growth_loop.{event_suffix}",
        brand_id=flow.brand_id,
        object_type="growth_loop_flow",
        object_id=flow.id,
        dedup_key=f"m34:{flow.trace_id}:{step.step_key}:{step.attempt}:{event_suffix}",
        payload={
            "flow_id": str(flow.id),
            "step_id": str(step.id),
            "step_key": step.step_key,
            "status": step.status,
            **payload,
        },
    )


def serialize_flow(db: Session, flow: GrowthLoopFlow) -> dict[str, Any]:
    steps = db.scalars(
        select(GrowthLoopFlowStep)
        .where(GrowthLoopFlowStep.flow_id == flow.id)
        .order_by(GrowthLoopFlowStep.step_order.asc())
    ).all()
    retest = db.scalar(select(GrowthLoopRetest).where(GrowthLoopRetest.flow_id == flow.id))
    signals = db.get(GrowthLoopSignal, flow.signal_id) if flow.signal_id else None
    return {
        "id": str(flow.id),
        "brand_id": str(flow.brand_id),
        "flow_code": flow.flow_code,
        "trace_id": flow.trace_id,
        "status": flow.status,
        "current_step_key": flow.current_step_key,
        "signal": serialize_signal(signals) if signals else None,
        "decision_id": str(flow.decision_id) if flow.decision_id else None,
        "plan_id": str(flow.plan_id) if flow.plan_id else None,
        "task_id": str(flow.task_id) if flow.task_id else None,
        "content_asset_id": str(flow.content_asset_id) if flow.content_asset_id else None,
        "content_version": flow.content_version,
        "publishing_record_id": str(flow.publishing_record_id) if flow.publishing_record_id else None,
        "created_by": flow.created_by,
        "note": flow.note,
        "pause_reason": flow.pause_reason,
        "error_code": flow.error_code,
        "error_message": flow.error_message,
        "retry_count": flow.retry_count,
        "payload": flow.payload or {},
        "steps": [serialize_step(s) for s in steps],
        "retest": serialize_retest(retest) if retest else None,
        "created_at": flow.created_at.isoformat() if flow.created_at else None,
        "started_at": flow.started_at.isoformat() if flow.started_at else None,
        "updated_at": flow.updated_at.isoformat() if flow.updated_at else None,
        "finished_at": flow.finished_at.isoformat() if flow.finished_at else None,
    }


def serialize_step(step: GrowthLoopFlowStep) -> dict[str, Any]:
    return {
        "id": str(step.id),
        "step_key": step.step_key,
        "step_order": step.step_order,
        "step_name": step.step_name,
        "executor_kind": step.executor_kind,
        "status": step.status,
        "correlation_id": step.correlation_id,
        "causation_id": step.causation_id,
        "attempt": step.attempt,
        "max_attempts": step.max_attempts,
        "next_retry_at": step.next_retry_at.isoformat() if step.next_retry_at else None,
        "lease_expires_at": step.lease_expires_at.isoformat() if step.lease_expires_at else None,
        "fencing_token": step.fencing_token,
        "worker_instance_id": step.worker_instance_id,
        "input_ref": step.input_ref or {},
        "output_ref": step.output_ref or {},
        "error_code": step.error_code,
        "error_message": step.error_message,
        "started_at": step.started_at.isoformat() if step.started_at else None,
        "finished_at": step.finished_at.isoformat() if step.finished_at else None,
    }


def serialize_signal(signal: GrowthLoopSignal) -> dict[str, Any]:
    return {
        "id": str(signal.id),
        "brand_id": str(signal.brand_id),
        "source_type": signal.source_type,
        "source_ref": signal.source_ref,
        "title": signal.title,
        "summary": signal.summary,
        "observed_at": signal.observed_at.isoformat(),
        "window_start": signal.window_start.isoformat() if signal.window_start else None,
        "window_end": signal.window_end.isoformat() if signal.window_end else None,
        "evidence_refs": signal.evidence_refs or [],
        "raw_payload": signal.raw_payload or {},
        "data_state": signal.data_state,
        "dedup_key": signal.dedup_key,
        "actor": signal.actor,
        "created_at": signal.created_at.isoformat() if signal.created_at else None,
    }


def serialize_retest(retest: GrowthLoopRetest | None) -> dict[str, Any] | None:
    if retest is None:
        return None
    return {
        "id": str(retest.id),
        "flow_id": str(retest.flow_id),
        "signal_id": str(retest.signal_id) if retest.signal_id else None,
        "decision_id": str(retest.decision_id) if retest.decision_id else None,
        "plan_id": str(retest.plan_id) if retest.plan_id else None,
        "task_id": str(retest.task_id) if retest.task_id else None,
        "content_asset_id": str(retest.content_asset_id) if retest.content_asset_id else None,
        "content_version": retest.content_version,
        "publishing_record_id": str(retest.publishing_record_id) if retest.publishing_record_id else None,
        "before_window_start": retest.before_window_start.isoformat(),
        "before_window_end": retest.before_window_end.isoformat(),
        "after_window_start": retest.after_window_start.isoformat(),
        "after_window_end": retest.after_window_end.isoformat(),
        "metric_definitions": retest.metric_definitions or {},
        "comparison_meta": retest.comparison_meta or {},
        "before_metrics": retest.before_metrics or {},
        "after_metrics": retest.after_metrics or {},
        "sample_sizes": retest.sample_sizes or {},
        "data_sources": retest.data_sources or [],
        "missing_data": retest.missing_data or [],
        "data_sufficiency": retest.data_sufficiency,
        "outcome": retest.outcome,
        "conclusion": retest.conclusion,
        "limitations": retest.limitations or [],
        "causality_boundary": retest.causality_boundary,
        "evidence_hash": retest.evidence_hash,
        "executed_by": retest.executed_by,
        "human_review_status": retest.human_review_status,
        "reviewer": retest.reviewer,
        "reviewed_at": retest.reviewed_at.isoformat() if retest.reviewed_at else None,
        "review_note": retest.review_note,
        "created_at": retest.created_at.isoformat() if retest.created_at else None,
    }


def _flow_config(req: SignalIngestRequest | FlowCreateRequest) -> dict[str, Any]:
    return {
        "decision_type": req.decision_type,
        "target_type": req.target_type,
        "target_id": req.target_id,
        "target_label": req.target_label,
        "content_title": req.content_title,
        "content_type": req.content_type,
        "platform": req.platform,
        "plan_name": req.plan_name,
        "task_title": req.task_title,
        "owner_user_id": str(req.owner_user_id) if req.owner_user_id else None,
        "before_window_start": req.before_window_start.isoformat() if req.before_window_start else None,
        "before_window_end": req.before_window_end.isoformat() if req.before_window_end else None,
        "after_window_start": req.after_window_start.isoformat() if req.after_window_start else None,
        "after_window_end": req.after_window_end.isoformat() if req.after_window_end else None,
        "metric_definitions": req.metric_definitions,
    }


def ingest_signal(
    db: Session, auth: AuthContext, req: SignalIngestRequest, *, idempotency_key: str
) -> dict[str, Any]:
    _brand_guard(auth, req.brand_id)
    _require(auth, "growth.edit")
    dedup_key = req.dedup_key or stable_hash(
        {
            "brand_id": str(req.brand_id),
            "source_type": req.source_type,
            "source_ref": req.source_ref,
            "observed_at": req.observed_at.isoformat(),
            "raw_payload": req.raw_payload,
        }
    )
    existing = db.scalar(
        select(GrowthLoopSignal).where(
            GrowthLoopSignal.brand_id == req.brand_id,
            or_(
                GrowthLoopSignal.idempotency_key == idempotency_key,
                GrowthLoopSignal.dedup_key == dedup_key,
            ),
        )
    )
    if existing is not None:
        flow = db.scalar(
            select(GrowthLoopFlow).where(GrowthLoopFlow.signal_id == existing.id)
            .order_by(GrowthLoopFlow.created_at.desc())
        )
        return {"signal": serialize_signal(existing), "flow": serialize_flow(db, flow) if flow else None, "idempotent": True}
    signal = GrowthLoopSignal(
        brand_id=req.brand_id,
        source_type=req.source_type,
        source_ref=req.source_ref,
        title=req.title,
        summary=req.summary,
        observed_at=req.observed_at,
        window_start=req.window_start,
        window_end=req.window_end,
        evidence_refs=req.evidence_refs,
        raw_payload=req.raw_payload,
        data_state=req.data_state,
        dedup_key=dedup_key,
        actor=_actor(auth),
        idempotency_key=idempotency_key,
    )
    db.add(signal)
    db.flush()
    flow = None
    if req.start_flow and req.data_state != "unavailable":
        create_req = FlowCreateRequest(
            brand_id=req.brand_id,
            signal_id=signal.id,
            decision_type=req.decision_type,
            target_type=req.target_type,
            target_id=req.target_id,
            target_label=req.target_label,
            content_title=req.content_title,
            content_type=req.content_type,
            platform=req.platform,
            plan_name=req.plan_name,
            task_title=req.task_title,
            owner_user_id=req.owner_user_id,
            before_window_start=req.before_window_start,
            before_window_end=req.before_window_end,
            after_window_start=req.after_window_start,
            after_window_end=req.after_window_end,
            metric_definitions=req.metric_definitions,
        )
        flow = create_flow(db, auth, create_req, idempotency_key=f"flow-for-signal:{signal.id}", signal=signal)
    db.commit()
    return {"signal": serialize_signal(signal), "flow": serialize_flow(db, flow) if flow else None, "idempotent": False}


def create_flow(
    db: Session,
    auth: AuthContext,
    req: FlowCreateRequest,
    *,
    idempotency_key: str,
    signal: GrowthLoopSignal | None = None,
) -> GrowthLoopFlow:
    _brand_guard(auth, req.brand_id)
    _require(auth, "growth.edit")
    sig = signal or db.get(GrowthLoopSignal, req.signal_id)
    if sig is None or sig.brand_id != req.brand_id:
        raise GrowthLoopStateError("SIGNAL_NOT_FOUND", "信号不存在或不属于当前品牌", 404)
    duplicate = db.scalar(
        select(GrowthLoopFlow).where(
            GrowthLoopFlow.brand_id == req.brand_id,
            or_(
                GrowthLoopFlow.idempotency_key == idempotency_key,
                and_(
                    GrowthLoopFlow.signal_id == sig.id,
                    GrowthLoopFlow.status != "cancelled",
                ),
            ),
        )
    )
    if duplicate is not None:
        return duplicate
    now = utcnow()
    flow_code = f"GL-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:10].upper()}"
    flow = GrowthLoopFlow(
        brand_id=req.brand_id,
        flow_code=flow_code,
        trace_id=f"m34-{uuid.uuid4().hex}",
        status="draft",
        current_step_key="signal_intake",
        signal_id=sig.id,
        created_user_id=auth.user_id,  # type: ignore[arg-type]
        created_by=_actor(auth),
        payload=_flow_config(req),
        idempotency_key=idempotency_key,
    )
    db.add(flow)
    db.flush()
    previous_correlation: str | None = None
    for key, order, name, kind in FLOW_STEP_DEFINITIONS:
        correlation_id = f"{flow.trace_id}:{key}:{uuid.uuid4().hex[:8]}"
        step = GrowthLoopFlowStep(
            brand_id=flow.brand_id,
            flow_id=flow.id,
            step_key=key,
            step_order=order,
            step_name=name,
            executor_kind=kind,
            status="pending" if order == 1 else "pending",
            correlation_id=correlation_id,
            causation_id=previous_correlation,
            max_attempts=MAX_ATTEMPTS if kind == "service" else 1,
            input_ref={"brand_id": str(flow.brand_id), "trace_id": flow.trace_id},
        )
        db.add(step)
        previous_correlation = correlation_id
    db.flush()
    assert_flow_transition("draft", "running")
    flow.status = "running"
    flow.started_at = now
    write_audit(
        db,
        flow=flow,
        action="flow.created",
        actor=_actor(auth),
        from_status="draft",
        to_status="running",
        payload={"signal_id": str(sig.id), "data_state": sig.data_state},
        idempotency_key=f"{flow.trace_id}:flow.created",
    )
    _emit_step_event(db, flow, db.scalar(select(GrowthLoopFlowStep).where(
        GrowthLoopFlowStep.flow_id == flow.id, GrowthLoopFlowStep.step_key == "signal_intake"
    )), "flow_created", {"signal_id": str(sig.id)})
    return flow


def _get_flow(db: Session, auth: AuthContext, flow_id: uuid.UUID) -> GrowthLoopFlow:
    flow = db.get(GrowthLoopFlow, flow_id)
    if flow is None or not auth.can_access_brand(flow.brand_id):
        raise GrowthLoopStateError("FLOW_NOT_FOUND", "流程不存在或无权访问", 404)
    return flow


def get_flow_detail(db: Session, auth: AuthContext, flow_id: uuid.UUID) -> dict[str, Any]:
    flow = _get_flow(db, auth, flow_id)
    audits = db.scalars(
        select(GrowthLoopFlowAudit)
        .where(GrowthLoopFlowAudit.flow_id == flow.id)
        .order_by(GrowthLoopFlowAudit.created_at.asc())
    ).all()
    result = serialize_flow(db, flow)
    result["audits"] = [
        {
            "id": str(a.id),
            "action": a.action,
            "actor": a.actor,
            "from_status": a.from_status,
            "to_status": a.to_status,
            "note": a.note,
            "payload": a.payload or {},
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in audits
    ]
    return result


def list_flows(db: Session, auth: AuthContext, brand_id: uuid.UUID, *, limit: int = 50) -> list[dict[str, Any]]:
    _brand_guard(auth, brand_id)
    _require(auth, "growth.view")
    flows = db.scalars(
        select(GrowthLoopFlow)
        .where(GrowthLoopFlow.brand_id == brand_id)
        .order_by(GrowthLoopFlow.created_at.desc())
        .limit(limit)
    ).all()
    return [serialize_flow(db, f) for f in flows]


def list_signals(db: Session, auth: AuthContext, brand_id: uuid.UUID, *, limit: int = 50) -> list[dict[str, Any]]:
    _brand_guard(auth, brand_id)
    _require(auth, "growth.view")
    rows = db.scalars(
        select(GrowthLoopSignal)
        .where(GrowthLoopSignal.brand_id == brand_id)
        .order_by(GrowthLoopSignal.observed_at.desc())
        .limit(limit)
    ).all()
    return [serialize_signal(r) for r in rows]


def _step(db: Session, flow: GrowthLoopFlow, key: str) -> GrowthLoopFlowStep:
    step = db.scalar(
        select(GrowthLoopFlowStep).where(
            GrowthLoopFlowStep.flow_id == flow.id, GrowthLoopFlowStep.step_key == key
        )
    )
    if step is None:
        raise GrowthLoopStateError("STEP_NOT_FOUND", f"步骤 {key} 不存在", 404)
    return step


def _advance_to(db: Session, flow: GrowthLoopFlow, key: str, *, flow_status: str = "running") -> None:
    step = _step(db, flow, key)
    if step.status != "pending":
        assert_step_transition(step.status, "pending")
        step.status = "pending"
    step.error_code = None
    step.error_message = None
    step.next_retry_at = utcnow()
    flow.current_step_key = key
    if flow_status != flow.status:
        assert_flow_transition(flow.status, flow_status)
        flow.status = flow_status


def apply_human_decision(
    db: Session, auth: AuthContext, flow_id: uuid.UUID, req: HumanDecisionRequest
) -> dict[str, Any]:
    _require(auth, "growth.approve")
    flow = _get_flow(db, auth, flow_id)
    step = _step(db, flow, "human_decision")
    if step.status != "awaiting_human" or flow.status != "awaiting_human":
        raise GrowthLoopStateError("NOT_AWAITING_DECISION", "流程当前不处于人工决策关口", 409)
    if flow.decision_id is None:
        raise GrowthLoopStateError("DECISION_MISSING", "缺少决策材料", 409)
    proxy = integration.TransactionalSessionProxy(db)
    before = step.status
    if req.decision == "approve":
        performance_service.approve_decision(proxy, auth, flow.decision_id, note=req.note)
        flow.approved_user_id = auth.user_id
        cfg = dict(flow.payload or {})
        if req.owner_user_id:
            cfg["owner_user_id"] = str(req.owner_user_id)
        if req.plan_name:
            cfg["plan_name"] = req.plan_name
        if req.task_title:
            cfg["task_title"] = req.task_title
        flow.payload = cfg
        step.status = "succeeded"
        step.finished_at = utcnow()
        step.output_ref = {"decision": "approve", "decision_id": str(flow.decision_id)}
        _advance_to(db, flow, "execution_plan", flow_status="running")
        write_audit(
            db, flow=flow, step_id=step.id, action="decision.approved",
            actor=_actor(auth), from_status=before, to_status="succeeded",
            note=req.note, payload={"decision_id": str(flow.decision_id)},
            idempotency_key=f"{flow.trace_id}:decision.approved",
        )
        _emit_step_event(db, flow, step, "decision_approved", {"decision_id": str(flow.decision_id)})
    else:
        if not req.note.strip():
            raise GrowthLoopStateError("REJECT_REASON_REQUIRED", "驳回决策必须填写理由", 422)
        performance_service.reject_decision(proxy, auth, flow.decision_id, note=req.note)
        step.status = "succeeded"
        step.finished_at = utcnow()
        step.output_ref = {"decision": "reject", "decision_id": str(flow.decision_id)}
        assert_flow_transition(flow.status, "cancelled")
        flow.status = "cancelled"
        flow.finished_at = utcnow()
        write_audit(
            db, flow=flow, step_id=step.id, action="decision.rejected",
            actor=_actor(auth), from_status=before, to_status="cancelled",
            note=req.note, payload={"decision_id": str(flow.decision_id)},
            idempotency_key=f"{flow.trace_id}:decision.rejected",
        )
        _emit_step_event(db, flow, step, "decision_rejected", {"decision_id": str(flow.decision_id)})
    db.commit()
    return get_flow_detail(db, auth, flow_id)


def apply_human_content_approval(
    db: Session, auth: AuthContext, flow_id: uuid.UUID, req: HumanContentApprovalRequest
) -> dict[str, Any]:
    _require(auth, "content.publish")
    flow = _get_flow(db, auth, flow_id)
    step = _step(db, flow, "human_content_approval")
    if step.status != "awaiting_human" or flow.status != "awaiting_human":
        raise GrowthLoopStateError("NOT_AWAITING_CONTENT_APPROVAL", "流程当前不处于内容审批关口", 409)
    result = integration.apply_human_content_approval(
        db,
        flow,
        decision=req.decision,
        note=req.note,
        auth=auth,
        scheduled_at=req.scheduled_at,
        publish_mode=req.publish_mode,
        publishing_connection_id=req.publishing_connection_id,
    )
    before = step.status
    step.status = "succeeded"
    step.finished_at = utcnow()
    step.output_ref = result
    if req.decision == "reject":
        assert_flow_transition(flow.status, "cancelled")
        flow.status = "cancelled"
        flow.finished_at = utcnow()
        action = "content.rejected"
    else:
        _advance_to(db, flow, "publish", flow_status="running")
        action = "content.approved"
    write_audit(
        db, flow=flow, step_id=step.id, action=action,
        actor=_actor(auth), from_status=before, to_status=flow.status,
        note=req.note, payload={"content_asset_id": str(flow.content_asset_id) if flow.content_asset_id else None},
        idempotency_key=f"{flow.trace_id}:{action}",
    )
    _emit_step_event(db, flow, step, action.replace(".", "_"), {"decision": req.decision})
    db.commit()
    return get_flow_detail(db, auth, flow_id)


def apply_human_retest_review(
    db: Session, auth: AuthContext, flow_id: uuid.UUID, req: HumanRetestReviewRequest
) -> dict[str, Any]:
    _require(auth, "growth.approve")
    flow = _get_flow(db, auth, flow_id)
    step = _step(db, flow, "human_retest_review")
    if step.status != "awaiting_human" or flow.status != "awaiting_human":
        raise GrowthLoopStateError("NOT_AWAITING_RETEST_REVIEW", "流程当前不处于复测复核关口", 409)
    retest = db.scalar(select(GrowthLoopRetest).where(GrowthLoopRetest.flow_id == flow.id))
    if retest is None:
        raise GrowthLoopStateError("RETEST_MISSING", "缺少复测快照", 409)
    retest.human_review_status = "confirmed" if req.decision == "confirm" else "rejected"
    retest.reviewer = _actor(auth)
    retest.reviewed_at = utcnow()
    retest.review_note = req.note
    before = step.status
    step.status = "succeeded"
    step.finished_at = utcnow()
    step.output_ref = {"retest_id": str(retest.id), "human_review_status": retest.human_review_status}
    assert_flow_transition(flow.status, "completed")
    flow.status = "completed"
    flow.finished_at = utcnow()
    write_audit(
        db, flow=flow, step_id=step.id, action="retest.reviewed",
        actor=_actor(auth), from_status=before, to_status="completed",
        note=req.note,
        payload={"retest_id": str(retest.id), "outcome": retest.outcome,
                 "human_review_status": retest.human_review_status},
        idempotency_key=f"{flow.trace_id}:retest.reviewed",
    )
    _emit_step_event(db, flow, step, "retest_reviewed", {"outcome": retest.outcome})
    db.commit()
    return get_flow_detail(db, auth, flow_id)


def control_flow(db: Session, auth: AuthContext, flow_id: uuid.UUID, req: FlowControlRequest) -> dict[str, Any]:
    _require(auth, "growth.edit")
    flow = _get_flow(db, auth, flow_id)
    actor = _actor(auth)
    before = flow.status
    if req.action == "pause":
        assert_flow_transition(flow.status, "paused")
        flow.status = "paused"
        flow.pause_reason = req.note or "人工暂停"
        write_audit(db, flow=flow, action="flow.paused", actor=actor,
                    from_status=before, to_status="paused", note=flow.pause_reason,
                    idempotency_key=f"{flow.trace_id}:paused:{uuid.uuid4().hex[:8]}")
    elif req.action == "resume":
        assert_flow_transition(flow.status, "running")
        target_status = "awaiting_human" if flow.current_step_key in (
            "human_decision", "human_content_approval", "human_retest_review"
        ) else "running"
        flow.status = target_status
        flow.pause_reason = None
        # 恢复时释放中断步骤租约，保证从原节点继续而不是重启全流程
        for row in db.scalars(
            select(GrowthLoopFlowStep).where(
                GrowthLoopFlowStep.flow_id == flow.id,
                GrowthLoopFlowStep.status == "running",
            )
        ).all():
            row.status = "pending"
            row.lease_token = None
            row.lease_expires_at = None
            row.next_retry_at = utcnow()
            row.fencing_token += 1
        write_audit(db, flow=flow, action="flow.resumed", actor=actor,
                    from_status=before, to_status=target_status, note=req.note,
                    idempotency_key=f"{flow.trace_id}:resumed:{uuid.uuid4().hex[:8]}")
    elif req.action == "cancel":
        assert_flow_transition(flow.status, "cancelled")
        flow.status = "cancelled"
        flow.finished_at = utcnow()
        for row in db.scalars(
            select(GrowthLoopFlowStep).where(
                GrowthLoopFlowStep.flow_id == flow.id,
                GrowthLoopFlowStep.status.in_(("pending", "running", "awaiting_human", "failed", "dead_letter")),
            )
        ).all():
            assert_step_transition(row.status, "cancelled")
            row.status = "cancelled"
            row.lease_token = None
            row.lease_expires_at = None
        write_audit(db, flow=flow, action="flow.cancelled", actor=actor,
                    from_status=before, to_status="cancelled", note=req.note,
                    idempotency_key=f"{flow.trace_id}:cancelled")
    elif req.action in ("retry", "recover"):
        step = _step(db, flow, req.step_key) if req.step_key else db.scalar(
            select(GrowthLoopFlowStep)
            .where(
                GrowthLoopFlowStep.flow_id == flow.id,
                GrowthLoopFlowStep.status.in_(("failed", "dead_letter")),
            )
            .order_by(GrowthLoopFlowStep.step_order.desc())
        )
        if step is None or step.status not in ("failed", "dead_letter"):
            raise GrowthLoopStateError("NO_RECOVERABLE_STEP", "没有可恢复的失败步骤", 409)
        if step.step_key == "publish" and req.action == "recover":
            integration.recover_publish_for_retry(db, flow, auth)
        original = step.status
        assert_step_transition(original, "pending")
        step.status = "pending"
        step.error_code = None
        step.error_message = None
        step.next_retry_at = utcnow()
        step.lease_token = None
        step.lease_expires_at = None
        step.fencing_token += 1
        if flow.status == "failed":
            assert_flow_transition(flow.status, "running")
            flow.status = "running"
        flow.current_step_key = step.step_key
        flow.error_code = None
        flow.error_message = None
        flow.retry_count += 1
        write_audit(db, flow=flow, step_id=step.id, action=f"flow.{req.action}",
                    actor=actor, from_status=original, to_status="pending", note=req.note,
                    payload={"step_key": step.step_key},
                    idempotency_key=f"{flow.trace_id}:{req.action}:{uuid.uuid4().hex[:8]}")
    else:
        raise GrowthLoopStateError("INVALID_CONTROL_ACTION", "不支持的流程控制动作", 422)
    db.commit()
    return get_flow_detail(db, auth, flow_id)


def claim_next_step(db: Session, *, worker_instance_id: str) -> GrowthLoopFlowStep | None:
    """并发领取保护：FOR UPDATE SKIP LOCKED + 单调递增 fencing_token。"""
    now = utcnow()
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('m34:growth_loop:claim', 0))"))
    prev = GrowthLoopFlowStep.__table__.alias("prev_step")
    running_flow_ids = select(GrowthLoopFlow.id).where(GrowthLoopFlow.status == "running")
    step = db.execute(
        select(GrowthLoopFlowStep)
        .where(
            GrowthLoopFlowStep.flow_id.in_(running_flow_ids),
            GrowthLoopFlowStep.status.in_(("pending", "failed")),
            GrowthLoopFlowStep.executor_kind == "service",
            or_(
                GrowthLoopFlowStep.step_order == 1,
                exists(select(1).where(
                    prev.c.flow_id == GrowthLoopFlowStep.flow_id,
                    prev.c.step_order == GrowthLoopFlowStep.step_order - 1,
                    prev.c.status == "succeeded",
                )),
            ),
            or_(
                GrowthLoopFlowStep.next_retry_at.is_(None),
                GrowthLoopFlowStep.next_retry_at <= now,
            ),
        )
        .order_by(GrowthLoopFlowStep.step_order.asc(), GrowthLoopFlowStep.created_at.asc())
        .with_for_update(of=GrowthLoopFlowStep, skip_locked=True)
    ).scalars().first()
    if step is None:
        return None
    assert_step_transition(step.status, "running")
    before_status = step.status
    step.status = "running"
    step.attempt += 1
    step.lease_token = uuid.uuid4().hex
    step.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
    step.fencing_token += 1
    step.worker_instance_id = worker_instance_id
    step.started_at = now
    step.error_code = None
    step.error_message = None
    flow = db.get(GrowthLoopFlow, step.flow_id)
    flow.current_step_key = step.step_key
    db.flush()
    write_audit(
        db,
        flow=flow,
        step_id=step.id,
        action="step.claimed",
        actor=f"worker:{worker_instance_id}",
        from_status=before_status,
        to_status="running",
        payload={"step_key": step.step_key, "attempt": step.attempt, "fencing_token": step.fencing_token},
        idempotency_key=f"{flow.trace_id}:{step.step_key}:claim:{step.attempt}",
    )
    return step


def verify_fencing_locked(db: Session, step: GrowthLoopFlowStep, lease_token: str, fencing_token: int) -> None:
    current = db.execute(
        select(GrowthLoopFlowStep)
        .where(GrowthLoopFlowStep.id == step.id)
        .with_for_update()
    ).scalars().first()
    if current is None or current.lease_token != lease_token or current.fencing_token != fencing_token:
        raise GrowthLoopStateError("FENCING_CONFLICT", "租约已失效或被更高 fencing token 接管，禁止写回", 409)


async def execute_service_step(db: Session, step: GrowthLoopFlowStep) -> integration.StepExecutionResult:
    flow = db.get(GrowthLoopFlow, step.flow_id)
    if flow is None:
        raise GrowthLoopStateError("FLOW_NOT_FOUND", "流程不存在", 404)
    key = step.step_key
    if key == "signal_intake":
        return integration._signal_intake(db, flow, step)
    if key == "decision_material":
        return integration._decision_material(db, flow, step)
    if key == "execution_plan":
        return integration._execution_plan(db, flow, step)
    if key == "content_production":
        return await integration._content_production(db, flow, step)
    if key == "publish":
        return await integration._publish(db, flow, step)
    if key == "retest":
        return integration._retest_step(db, flow, step)
    raise GrowthLoopStateError("UNSUPPORTED_STEP", f"步骤 {key} 不是自动执行步骤", 422)


async def dispatch_one_step(db: Session, *, worker_instance_id: str) -> bool:
    """领取并执行一个步骤；失败按退避策略重试，超过最大次数进入死信。

    领取租约先独立提交，确保 Worker 崩溃后租约真实存在可被恢复，同时使
    M07 发布等使用独立 SessionLocal 的子服务能看到已提交的业务记录。
    """
    step = claim_next_step(db, worker_instance_id=worker_instance_id)
    if step is None:
        return False
    step_id, flow_id = step.id, step.flow_id
    lease_token, fencing_token, attempt = step.lease_token, step.fencing_token, step.attempt
    db.commit()
    db.expire_all()
    flow = db.get(GrowthLoopFlow, flow_id)
    step = db.get(GrowthLoopFlowStep, step_id)
    try:
        result = await execute_service_step(db, step)
    except Exception as exc:  # noqa: BLE001 - 回滚本步骤未提交写入，再记录真实失败原因
        db.rollback()
        flow = db.get(GrowthLoopFlow, flow_id)
        step = db.get(GrowthLoopFlowStep, step_id)
        code = getattr(exc, "code", None) or type(exc).__name__
        message = str(exc)[:2000]
        retryable = not isinstance(exc, (AppError, PublishDenied)) or getattr(exc, "status_code", 400) >= 500
        _finalize_step_failure(db, flow, step, code, message, retryable=retryable,
                               lease_token=lease_token, fencing_token=fencing_token, attempt=attempt)
        db.commit()
        return True
    db.flush()
    if result.status == "failed" or result.error_code:
        _finalize_step_failure(db, flow, step, result.error_code or "STEP_FAILED",
                               result.error_message or "步骤执行失败", retryable=result.retryable,
                               lease_token=lease_token, fencing_token=fencing_token, attempt=attempt)
    else:
        verify_fencing_locked(db, step, lease_token, fencing_token)
        before = step.status
        assert_step_transition(before, result.status)
        step.status = result.status
        step.output_ref = result.output_ref
        step.finished_at = utcnow() if result.status in ("succeeded", "dead_letter") else None
        step.error_code = result.error_code
        step.error_message = result.error_message
        step.lease_token = None
        step.lease_expires_at = None
        next_key = {
            "signal_intake": "decision_material",
            "decision_material": "human_decision",
            "execution_plan": "content_production",
            "content_production": "human_content_approval",
            "publish": "retest",
            "retest": "human_retest_review",
        }.get(step.step_key)
        if result.status == "awaiting_human":
            assert_flow_transition(flow.status, "awaiting_human")
            flow.status = "awaiting_human"
            assert_step_transition(_step(db, flow, next_key).status, "awaiting_human")
            _step(db, flow, next_key).status = "awaiting_human"  # type: ignore[arg-type]
            flow.current_step_key = next_key
        elif next_key:
            _advance_to(db, flow, next_key)
        write_audit(
            db, flow=flow, step_id=step.id, action="step.succeeded",
            actor=f"worker:{worker_instance_id}", from_status=before, to_status=result.status,
            payload={"step_key": step.step_key, "attempt": attempt},
            idempotency_key=f"{flow.trace_id}:{step.step_key}:succeeded:{attempt}",
        )
        _emit_step_event(db, flow, step, "step_succeeded", {"attempt": attempt})
    db.commit()
    return True


def _finalize_step_failure(
    db: Session,
    flow: GrowthLoopFlow,
    step: GrowthLoopFlowStep,
    code: str,
    message: str,
    *,
    retryable: bool,
    lease_token: str,
    fencing_token: int,
    attempt: int,
    already_transitioned: bool = False,
) -> None:
    if not already_transitioned:
        verify_fencing_locked(db, step, lease_token, fencing_token)
    step.error_code = code
    step.error_message = message
    step.lease_token = None
    step.lease_expires_at = None
    exhausted = attempt >= step.max_attempts or not retryable
    target = "dead_letter" if exhausted else "failed"
    assert_step_transition(step.status, target)
    step.status = target
    step.finished_at = utcnow() if target == "dead_letter" else None
    step.next_retry_at = None if target == "dead_letter" else utcnow() + timedelta(seconds=backoff_seconds(attempt))
    step.error_code = code
    step.error_message = message[:2000]
    step.lease_token = None
    step.lease_expires_at = None
    flow.error_code = code
    flow.error_message = message[:2000]
    if exhausted:
        assert_flow_transition(flow.status, "failed")
        flow.status = "failed"
        flow.finished_at = utcnow()
    write_audit(
        db, flow=flow, step_id=step.id,
        action="step.dead_letter" if exhausted else "step.failed",
        actor="worker:m34", from_status="running", to_status=target,
        note=message[:2000], payload={"step_key": step.step_key, "attempt": attempt, "error_code": code},
        idempotency_key=f"{flow.trace_id}:{step.step_key}:{'dead_letter' if exhausted else 'failed'}:{attempt}",
    )
    _emit_step_event(db, flow, step, "step_dead_letter" if exhausted else "step_failed",
                     {"attempt": attempt, "error_code": code})


def recover_stale_steps(db: Session) -> int:
    """Worker 崩溃恢复：租约过期的 running 步骤退避重试或进入死信。"""
    now = utcnow()
    stale = db.execute(
        select(GrowthLoopFlowStep)
        .where(
            GrowthLoopFlowStep.status == "running",
            GrowthLoopFlowStep.lease_expires_at <= now,
        )
        .order_by(GrowthLoopFlowStep.step_order.asc())
        .with_for_update(skip_locked=True)
    ).scalars().all()
    recovered = 0
    for step in stale:
        flow = db.get(GrowthLoopFlow, step.flow_id)
        if flow is None or flow.status != "running":
            continue
        exhausted = step.attempt >= step.max_attempts
        target = "dead_letter" if exhausted else "pending"
        assert_step_transition(step.status, target)
        before = step.status
        step.status = target
        step.lease_token = None
        step.lease_expires_at = None
        step.fencing_token += 1
        step.next_retry_at = None if exhausted else now + timedelta(seconds=backoff_seconds(step.attempt))
        step.error_code = "WORKER_CRASH_EXHAUSTED" if exhausted else "WORKER_CRASH_RECOVERED"
        step.error_message = "Worker 租约过期，已从原节点恢复" if not exhausted else "Worker 多次中断，进入死信等待人工恢复"
        step.finished_at = now if exhausted else None
        if exhausted:
            assert_flow_transition(flow.status, "failed")
            flow.status = "failed"
            flow.finished_at = now
            flow.error_code = step.error_code
            flow.error_message = step.error_message
        write_audit(
            db, flow=flow, step_id=step.id, action="step.recovered",
            actor="worker:m34-recovery", from_status=before, to_status=target,
            note=step.error_message,
            payload={"step_key": step.step_key, "attempt": step.attempt},
            idempotency_key=f"{flow.trace_id}:{step.step_key}:recovered:{step.fencing_token}",
        )
        recovered += 1
    db.commit()
    return recovered


def trigger_due_retests(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> dict[str, Any]:
    """为已完成发布但尚未建立复测的流程触发复测步骤（幂等，不绕过发布/审批闸门）。"""
    _brand_guard(auth, brand_id)
    _require(auth, "growth.edit")
    flows = db.scalars(
        select(GrowthLoopFlow)
        .where(GrowthLoopFlow.brand_id == brand_id, GrowthLoopFlow.status == "running")
        .order_by(GrowthLoopFlow.created_at.asc())
        .limit(50)
    ).all()
    triggered: list[str] = []
    for flow in flows:
        publish_step = _step(db, flow, "publish")
        if publish_step.status != "succeeded":
            continue
        retest_step = _step(db, flow, "retest")
        if retest_step.status != "pending" or retest_step.attempt > 0:
            continue
        retest_step.next_retry_at = utcnow()
        triggered.append(str(flow.id))
        write_audit(
            db, flow=flow, step_id=retest_step.id, action="retest.triggered",
            actor=_actor(auth), from_status="pending", to_status="pending",
            note="n8n 定时触发复测步骤",
            idempotency_key=f"{flow.trace_id}:retest.triggered:{uuid.uuid4().hex[:8]}",
        )
    db.commit()
    return {"triggered": triggered, "count": len(triggered)}


def record_n8n_callback(db: Session, auth: AuthContext, req: N8nCallbackRequest) -> dict[str, Any]:
    """n8n 工作流执行结果回写（严格品牌隔离 + 幂等，不绕过后端权限）。"""
    _brand_guard(auth, req.brand_id)
    _require(auth, "growth.edit")
    existing = db.scalar(
        select(GrowthLoopN8nExecution).where(
            GrowthLoopN8nExecution.brand_id == req.brand_id,
            GrowthLoopN8nExecution.workflow_id == req.workflow_id,
            GrowthLoopN8nExecution.execution_id == req.execution_id,
        )
    )
    if existing is not None:
        return {"id": str(existing.id), "status": existing.status, "idempotent": True}
    flow = None
    if req.flow_id:
        flow = db.get(GrowthLoopFlow, req.flow_id)
        if flow is None or flow.brand_id != req.brand_id:
            raise GrowthLoopStateError("FLOW_NOT_FOUND", "流程不存在或跨品牌", 404)
    row = GrowthLoopN8nExecution(
        brand_id=req.brand_id,
        flow_id=flow.id if flow else None,
        step_id=req.step_id,
        workflow_id=req.workflow_id,
        execution_id=req.execution_id,
        status="processed" if req.status == "success" else "failed",
        payload=req.payload,
        error_message=req.error_message,
        idempotency_key=stable_hash(
            {"brand_id": str(req.brand_id), "workflow_id": req.workflow_id, "execution_id": req.execution_id}
        ),
    )
    db.add(row)
    db.flush()
    if req.status == "failed" and flow is not None:
        write_audit(
            db, flow=flow, action="n8n.execution_failed", actor="n8n:callback",
            from_status=flow.status, to_status=flow.status, note=req.error_message or "n8n 工作流失败",
            payload={"workflow_id": req.workflow_id, "execution_id": req.execution_id},
            idempotency_key=f"n8n-fail:{req.workflow_id}:{req.execution_id}",
        )
    db.commit()
    return {"id": str(row.id), "status": row.status, "idempotent": False}
