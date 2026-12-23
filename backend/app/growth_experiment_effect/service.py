"""P4-M29 实验结果采纳与增长执行闭环：决策 → 执行计划 → 任务证据 → 效果复盘。

设计边界（强制）：
- 复用既有 GrowthDecision / GrowthExecutionPlan / GrowthExecutionTask / 历史模型，
  本模块**不**新建第二套执行系统，也不改 M15/M16/M17 的状态机与审批流程；
- 品牌归属由授权上下文（AuthContext.can_access_brand）+ 数据库资源共同校验，
  绝不信任前端传入的关联 ID；
- 只有**人工复核通过**且**证据充分**（conversion_health.state == observed 且
  evidence.sufficient）的 adopt 决策允许创建待审批执行计划；
  reject / continue / inconclusive 分别进入不同处理分支，不产生胜出型任务；
- 幂等：同一决策重复转计划由 (decision_id, plan_name) 与幂等键双重保护；
  任务证据由 (task_id, result_snapshot_id) 唯一约束兜底；
- 执行效果复盘：基线是执行前冻结的实验结果快照（只读副本，不重算、不修改）；
  观测是任务实际完成时间之后的实验事件；观测窗口为任务完成时间至指定窗口结束时间，
  快照创建到任务完成之间的事件不计入执行后观测；基线与观测指标同口径
  （窗口内新曝光访客为分母、其中去重转化访客为分子）；
  复盘只描述观察窗口内的相关变化，不构成因果证明；缺数据显式 unavailable /
  insufficient，不伪造任何指标；
- 不自动发布、不自动投放、不自动调整预算，也不绕过审批。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.core.exceptions import AppError
from app.growth_execution import service as execution_service
from app.models import (
    Brand,
    GrowthDecision,
    GrowthExecutionEffectReview,
    GrowthExecutionEvidence,
    GrowthExecutionPlan,
    GrowthExecutionPlanHistory,
    GrowthExperiment,
    GrowthExperimentEvent,
    GrowthExperimentResultSnapshot,
)

REVIEW_DECISION_TO_ELIGIBILITY = {
    "adopt": "eligible",
    "reject": "not_adopted",
    "continue": "observe",
    "inconclusive": "investigate",
}

OUTCOME_LABELS = {
    "success": "成功",
    "failure": "失败",
    "no_significant_change": "无显著变化",
    "insufficient_evidence": "证据不足",
}

STATUS_LABELS = {
    "computed": "已计算",
    "insufficient": "数据不充分",
    "unavailable": "数据不可用",
}

ELIGIBILITY_LABELS = {
    "eligible": "可创建待审批执行计划",
    "observe": "继续观察 / 补充实验",
    "investigate": "数据调查",
    "not_adopted": "不采纳",
    "evidence_insufficient": "证据不足，不得创建胜出型计划",
}


class ClosedLoopError(AppError):
    """M29 闭环业务错误（带稳定错误码，便于前端区分状态）。"""


def _actor(auth: AuthContext) -> str:
    return str(auth.user_id or auth.api_key_id or "system")


def _brand_ok(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> None:
    if not auth.can_access_brand(brand_id):
        raise ClosedLoopError(code="BRAND_FORBIDDEN", message="无权访问该品牌资源", status_code=403)
    exists = db.scalar(select(Brand.id).where(Brand.id == brand_id))
    if exists is None:
        raise ClosedLoopError(code="BRAND_NOT_FOUND", message="品牌不存在", status_code=404)


def _snapshot_evidence_state(snapshot: GrowthExperimentResultSnapshot) -> str:
    analysis = snapshot.metric_results or {}
    completeness = snapshot.data_completeness or {}
    evidence = analysis.get("evidence") or {}
    conversion_state = (analysis.get("conversion_health") or {}).get("state") or completeness.get("conversion_state")
    if (
        conversion_state == "observed"
        and evidence.get("sufficient")
        and completeness.get("evidence_sufficient", True)
    ):
        return "sufficient"
    return "insufficient"


def _resolve_decision_snapshot(
    db: Session, auth: AuthContext, decision: GrowthDecision
) -> tuple[GrowthExperiment, GrowthExperimentResultSnapshot]:
    """从决策证据快照解析原始实验与结果快照；所有归属均在服务端校验。"""
    _brand_ok(db, auth, decision.brand_id)
    evidence = dict(decision.evidence_snapshot or {})
    snapshot_id = evidence.get("result_snapshot_id")
    experiment_id = evidence.get("experiment_id")
    if not snapshot_id or not experiment_id:
        raise ClosedLoopError(
            code="DECISION_NOT_FROM_EXPERIMENT",
            message="该决策未绑定实验结果快照，无法进入执行闭环",
            status_code=409,
        )
    experiment = db.get(GrowthExperiment, uuid.UUID(str(experiment_id)))
    if experiment is None:
        raise ClosedLoopError(code="EXPERIMENT_NOT_FOUND", message="关联的实验不存在", status_code=404)
    if experiment.brand_id != decision.brand_id:
        raise ClosedLoopError(
            code="CROSS_BRAND_EXPERIMENT", message="实验不属于决策所属品牌，禁止关联", status_code=403
        )
    snapshot = db.get(GrowthExperimentResultSnapshot, uuid.UUID(str(snapshot_id)))
    if snapshot is None:
        raise ClosedLoopError(code="RESULT_NOT_FOUND", message="结果快照不存在", status_code=404)
    if snapshot.brand_id != decision.brand_id or snapshot.experiment_id != experiment.id:
        raise ClosedLoopError(
            code="CROSS_BRAND_SNAPSHOT", message="结果快照不属于当前品牌或实验，禁止关联", status_code=403
        )
    return experiment, snapshot


def evaluate_plan_eligibility(
    db: Session, auth: AuthContext, decision_id: uuid.UUID
) -> dict[str, Any]:
    """只读评估：决策能否进入执行计划，以及该进入哪条处理分支。"""
    decision = execution_service._decision_or_404(db, auth, decision_id)
    _brand_ok(db, auth, decision.brand_id)
    experiment, snapshot = _resolve_decision_snapshot(db, auth, decision)
    evidence_state = _snapshot_evidence_state(snapshot)
    review_decision = snapshot.review_decision or ""
    eligibility = REVIEW_DECISION_TO_ELIGIBILITY.get(review_decision, "investigate")
    if eligibility == "eligible" and evidence_state != "sufficient":
        eligibility = "evidence_insufficient"

    reasons: list[str] = []
    if review_decision == "adopt":
        reasons.append("人工复核结论为采纳（adopt）")
    elif review_decision == "reject":
        reasons.append("人工复核结论为不采纳（reject），不生成执行任务")
    elif review_decision == "continue":
        reasons.append("人工复核结论为继续观察（continue），应进入补充实验或延长观察")
    else:
        reasons.append("人工复核结论为无结论（inconclusive），应进入数据调查，不得当作胜出")
    conversion_state = (snapshot.metric_results or {}).get("conversion_health", {}).get("state")
    if evidence_state != "sufficient":
        reasons.append(
            f"证据不足（转化采集状态：{conversion_state or 'unknown'}），"
            "unverified / no_exposure / insufficient 均不得创建胜出型执行计划"
        )
    return {
        "decision_id": str(decision.id),
        "decision_status": decision.status,
        "experiment_id": str(experiment.id),
        "result_snapshot_id": str(snapshot.id),
        "result_version": snapshot.version,
        "experiment_version": experiment.current_version,
        "review_decision": review_decision,
        "evidence_state": evidence_state,
        "conversion_state": conversion_state,
        "eligibility": eligibility,
        "eligibility_label": ELIGIBILITY_LABELS.get(eligibility, eligibility),
        "can_create_plan": eligibility == "eligible" and decision.status == "approved",
        "reasons": reasons,
    }


def create_plan_from_decision(
    db: Session, auth: AuthContext, decision_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    """把已批准 + 人工复核采纳 + 证据充分的实验决策转为待审批执行计划。

    复用 M16 create_plan 的全部约束（已批准、跨品牌阻断、同名去重、模板任务、
    审计历史），只额外加一层实验闭环门禁。
    """
    decision = execution_service._decision_or_404(db, auth, decision_id)
    eligibility = evaluate_plan_eligibility(db, auth, decision_id)
    if eligibility["eligibility"] == "not_adopted":
        raise ClosedLoopError(
            code="DECISION_NOT_ADOPTED",
            message="人工复核结论为不采纳，禁止创建执行计划",
            status_code=409,
        )
    if eligibility["eligibility"] in ("observe", "investigate"):
        raise ClosedLoopError(
            code="DECISION_NEEDS_MORE_OBSERVATION",
            message="该决策需继续观察或进入数据调查，不得直接创建执行计划",
            status_code=409,
        )
    if eligibility["eligibility"] == "evidence_insufficient":
        raise ClosedLoopError(
            code="EVIDENCE_INSUFFICIENT",
            message="证据不足（unverified / no_exposure / insufficient），不得创建胜出型执行计划",
            status_code=409,
        )
    if decision.status != "approved":
        raise ClosedLoopError(
            code="DECISION_NOT_APPROVED",
            message=f"只有已批准的决策可以创建执行计划，当前状态：{decision.status}",
            status_code=409,
        )
    plan_name = (payload.get("plan_name") or "").strip()
    if not plan_name:
        raise ClosedLoopError(code="PLAN_NAME_REQUIRED", message="计划名称不能为空", status_code=422)
    if not (payload.get("objective") or "").strip():
        raise ClosedLoopError(code="OBJECTIVE_REQUIRED", message="计划必须填写明确目标", status_code=422)
    if not (payload.get("execution_scope") or "").strip():
        raise ClosedLoopError(code="SCOPE_REQUIRED", message="计划必须填写执行范围", status_code=422)

    try:
        result = execution_service.create_plan(
            db,
            auth,
            {
                **payload,
                "brand_id": decision.brand_id,
                "decision_id": decision.id,
                "_commit": False,
            },
        )
    except AppError:
        raise

    plan_payload = result["plan"]
    plan = db.get(GrowthExecutionPlan, uuid.UUID(str(plan_payload["id"])))
    if plan is None:
        raise ClosedLoopError("PLAN_NOT_PERSISTED", "执行计划创建后未能读取", status_code=500)
    # 把实验证据写进计划决策快照（追加式），并记录闭环来源
    plan_snapshot = dict(plan.decision_snapshot or {})
    plan_snapshot["closed_loop"] = {
        "experiment_id": str(eligibility["experiment_id"]),
        "result_snapshot_id": str(eligibility["result_snapshot_id"]),
        "result_version": eligibility["result_version"],
        "experiment_version": eligibility["experiment_version"],
        "review_decision": eligibility["review_decision"],
        "evidence_state": eligibility["evidence_state"],
        "conversion_state": eligibility["conversion_state"],
    }
    plan.decision_snapshot = plan_snapshot
    db.add(
        GrowthExecutionPlanHistory(
            plan_id=plan.id,
            brand_id=plan.brand_id,
            action="linked_experiment",
            from_status=plan.status,
            to_status=plan.status,
            actor=_actor(auth),
            note="关联实验结果快照（M29 闭环）",
            payload={
                "experiment_id": str(eligibility["experiment_id"]),
                "result_snapshot_id": str(eligibility["result_snapshot_id"]),
                "result_version": eligibility["result_version"],
                "review_decision": eligibility["review_decision"],
                "evidence_state": eligibility["evidence_state"],
            },
        )
    )
    db.commit()
    db.refresh(plan)
    result["plan"] = execution_service._plan_rows_payload(db, auth, [plan])[0]
    result["eligibility"] = eligibility
    return result


def list_decision_candidates(
    db: Session, auth: AuthContext, brand_id: uuid.UUID, *, status: str | None = None
) -> dict[str, Any]:
    """列出该品牌来自实验复核的决策及其可创建性。"""
    _brand_ok(db, auth, brand_id)
    stmt = (
        select(GrowthDecision)
        .where(
            GrowthDecision.brand_id == brand_id,
            GrowthDecision.target_type == "experiment",
        )
        .order_by(GrowthDecision.created_at.desc())
    )
    if status:
        stmt = stmt.where(GrowthDecision.status == status)
    rows = list(db.scalars(stmt).all())
    items = []
    for row in rows:
        evidence = dict(row.evidence_snapshot or {})
        items.append(
            {
                "id": str(row.id),
                "decision_type": row.decision_type,
                "decision_status": row.status,
                "target_label": row.target_label,
                "recommendation": row.recommendation,
                "confidence": row.confidence,
                "priority": row.priority,
                "experiment_id": evidence.get("experiment_id"),
                "result_snapshot_id": evidence.get("result_snapshot_id"),
                "review_decision": evidence.get("review_decision"),
                "evidence_sufficient": evidence.get("evidence_sufficient"),
                "conversion_state": evidence.get("conversion_state"),
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
        )
    return {"items": items, "total": len(items)}


# ============================================================
# M29-3 任务证据追溯
# ============================================================

def link_task_evidence(
    db: Session, auth: AuthContext, task_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    """把执行任务与服务端校验过的实验/快照/决策固化关联（幂等）。"""
    task = execution_service._task_or_404(db, auth, task_id)
    _brand_ok(db, auth, task.brand_id)
    snapshot_id = payload.get("result_snapshot_id")
    if snapshot_id is None:
        raise ClosedLoopError(code="SNAPSHOT_REQUIRED", message="必须指定结果快照", status_code=422)
    snapshot = db.get(GrowthExperimentResultSnapshot, uuid.UUID(str(snapshot_id)))
    if snapshot is None:
        raise ClosedLoopError(code="RESULT_NOT_FOUND", message="结果快照不存在", status_code=404)
    if snapshot.brand_id != task.brand_id:
        raise ClosedLoopError(
            code="CROSS_BRAND_SNAPSHOT", message="结果快照不属于当前品牌，禁止关联", status_code=403
        )
    experiment = db.get(GrowthExperiment, snapshot.experiment_id)
    if experiment is None or experiment.brand_id != task.brand_id:
        raise ClosedLoopError(
            code="CROSS_BRAND_EXPERIMENT", message="实验不属于当前品牌，禁止关联", status_code=403
        )
    plan = db.get(GrowthExecutionPlan, task.execution_plan_id)
    if plan is None or plan.brand_id != task.brand_id:
        raise ClosedLoopError(
            code="CROSS_BRAND_PLAN", message="执行计划不属于当前品牌，禁止关联", status_code=403
        )
    decision = db.get(GrowthDecision, plan.decision_id)
    if decision is None or decision.brand_id != task.brand_id:
        raise ClosedLoopError(
            code="CROSS_BRAND_DECISION", message="决策不属于当前品牌，禁止关联", status_code=403
        )
    decision_evidence = dict(decision.evidence_snapshot or {})
    # 证据一致性：任务关联的快照必须就是决策依据的快照
    if str(decision_evidence.get("result_snapshot_id")) != str(snapshot.id):
        raise ClosedLoopError(
            code="SNAPSHOT_DECISION_MISMATCH",
            message="结果快照与执行计划所依据的决策证据不一致，禁止关联",
            status_code=409,
        )

    existing = db.scalar(
        select(GrowthExecutionEvidence).where(
            GrowthExecutionEvidence.task_id == task.id,
            GrowthExecutionEvidence.result_snapshot_id == snapshot.id,
        )
    )
    if existing is not None:
        return _serialize_evidence(existing, idempotent=True)

    row = GrowthExecutionEvidence(
        brand_id=task.brand_id,
        task_id=task.id,
        execution_plan_id=plan.id,
        growth_decision_id=decision.id,
        experiment_id=experiment.id,
        result_snapshot_id=snapshot.id,
        snapshot_version=snapshot.version,
        experiment_version=experiment.current_version,
        evidence_state=_snapshot_evidence_state(snapshot),
        review_decision=snapshot.review_decision or "",
        linked_by=_actor(auth),
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        # 并发下另一请求已抢先插入同一 (task, snapshot)：回滚后读取既有记录返回
        db.rollback()
        existing = db.scalar(
            select(GrowthExecutionEvidence).where(
                GrowthExecutionEvidence.task_id == task.id,
                GrowthExecutionEvidence.result_snapshot_id == snapshot.id,
            )
        )
        if existing is None:
            raise
        return _serialize_evidence(existing, idempotent=True)
    db.commit()
    db.refresh(row)
    return _serialize_evidence(row, idempotent=False)


def list_task_evidence(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    task = execution_service._task_or_404(db, auth, task_id)
    _brand_ok(db, auth, task.brand_id)
    rows = list(
        db.scalars(
            select(GrowthExecutionEvidence)
            .where(GrowthExecutionEvidence.task_id == task.id)
            .order_by(GrowthExecutionEvidence.created_at.desc())
        ).all()
    )
    return {"items": [_serialize_evidence(row) for row in rows], "total": len(rows)}


def _serialize_evidence(row: GrowthExecutionEvidence, *, idempotent: bool = False) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "task_id": str(row.task_id),
        "execution_plan_id": str(row.execution_plan_id),
        "growth_decision_id": str(row.growth_decision_id),
        "experiment_id": str(row.experiment_id),
        "result_snapshot_id": str(row.result_snapshot_id),
        "snapshot_version": row.snapshot_version,
        "experiment_version": row.experiment_version,
        "evidence_state": row.evidence_state,
        "review_decision": row.review_decision,
        "linked_by": row.linked_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "idempotent": idempotent,
    }


# ============================================================
# M29-4 执行效果复盘
# ============================================================

def _conversion_metrics(
    db: Session, experiment: GrowthExperiment, *, window_start: datetime, window_end: datetime
) -> dict[str, Any]:
    """与 M28 分析同口径重算：窗口内新曝光访客为分母，其中去重转化访客为分子。

    分母限定「窗口内首次曝光」的访客，分子限定同一批访客的转化，
    避免把基线期或快照创建到任务完成之间的事件混入执行后观测，
    保证前后两段口径一致且事件区间互不重复。
    事件边界为 event_time >= window_start 且 event_time < window_end。
    """
    exposed_ids = select(GrowthExperimentEvent.visitor_id).where(
        GrowthExperimentEvent.experiment_id == experiment.id,
        GrowthExperimentEvent.event_type == "experiment_exposure",
        GrowthExperimentEvent.brand_id == experiment.brand_id,
        GrowthExperimentEvent.event_time >= window_start,
        GrowthExperimentEvent.event_time < window_end,
    )
    exposed = int(
        db.scalar(select(func.count(func.distinct(exposed_ids.subquery().c.visitor_id)))) or 0
    )
    converted = int(
        db.scalar(
            select(func.count(func.distinct(GrowthExperimentEvent.visitor_id))).where(
                GrowthExperimentEvent.experiment_id == experiment.id,
                GrowthExperimentEvent.event_type == "experiment_conversion",
                GrowthExperimentEvent.brand_id == experiment.brand_id,
                GrowthExperimentEvent.event_time >= window_start,
                GrowthExperimentEvent.event_time < window_end,
                GrowthExperimentEvent.visitor_id.in_(exposed_ids),
            )
        )
        or 0
    )
    rate = round(converted / exposed, 6) if exposed > 0 else None
    return {
        "exposed_visitors": exposed,
        "converted_visitors": converted,
        "conversion_rate": rate,
        "window_start": window_start.isoformat(),
        "window_end": window_end.isoformat(),
    }


def create_effect_review(
    db: Session, auth: AuthContext, task_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    """执行完成后复盘：基线为执行前冻结的实验结果快照，观测为任务完成后的实验事件。

    观测窗口从任务实际完成时间开始（[task.completed_at, task.completed_at + window_days)），
    快照创建到任务完成之间的事件不计入执行后观测；复盘只描述相关变化，不构成因果证明。
    """
    task = execution_service._task_or_404(db, auth, task_id)
    _brand_ok(db, auth, task.brand_id)
    if task.status != "completed":
        raise ClosedLoopError(
            code="TASK_NOT_COMPLETED",
            message="只有已完成的任务才能生成效果复盘",
            status_code=409,
        )
    if task.completed_at is None:
        raise ClosedLoopError(
            code="TASK_COMPLETED_AT_MISSING",
            message="任务已完成但缺少实际完成时间，无法确定观测窗口起点",
            status_code=409,
        )
    existing = db.scalar(
        select(GrowthExecutionEffectReview).where(GrowthExecutionEffectReview.task_id == task.id)
    )
    if existing is not None:
        return _serialize_review(existing, idempotent=True)

    evidence = db.scalar(
        select(GrowthExecutionEvidence)
        .where(GrowthExecutionEvidence.task_id == task.id)
        .order_by(GrowthExecutionEvidence.created_at.asc())
    )
    if evidence is None:
        raise ClosedLoopError(
            code="EVIDENCE_NOT_LINKED",
            message="执行任务未关联实验结果证据，无法生成复盘",
            status_code=409,
        )
    snapshot = db.get(GrowthExperimentResultSnapshot, evidence.result_snapshot_id)
    experiment = db.get(GrowthExperiment, evidence.experiment_id)
    if snapshot is None or experiment is None:
        raise ClosedLoopError(code="EVIDENCE_BROKEN", message="关联的实验或快照已不可用", status_code=409)
    if snapshot.brand_id != task.brand_id or experiment.brand_id != task.brand_id:
        raise ClosedLoopError(
            code="CROSS_BRAND_SNAPSHOT", message="证据不属于当前品牌，禁止复盘", status_code=403
        )

    # 基线：直接取不可变快照（只读副本），不重新计算
    analysis = snapshot.metric_results or {}
    overall = analysis.get("overall") or {}
    baseline_metrics = {
        "exposed_visitors": overall.get("exposed_visitors"),
        "converted_visitors": overall.get("converted_visitors"),
        "conversion_rate": overall.get("conversion_rate"),
        "snapshot_version": snapshot.version,
        "snapshot_created_at": snapshot.created_at.isoformat() if snapshot.created_at else None,
    }
    definitions = dict(analysis.get("definitions") or {})

    # 观测窗口从任务实际完成时间起算：快照创建之后、任务完成之前仍可能发生
    # 人工复核、决策审批、计划审批与实际执行，这些事件不计入执行后观测。
    # 事件边界为 event_time >= task.completed_at 且 event_time < window_end；
    # 基线仍是执行前冻结的不可变快照，不重新计算或修改。
    window_start = task.completed_at
    window_days = int(payload.get("window_days") or 7)
    window_end = window_start + timedelta(days=window_days)

    # 数据可用性检查：事件缺失 → unavailable；曝光为 0 → insufficient
    observed = _conversion_metrics(db, experiment, window_start=window_start, window_end=window_end)
    observed["task_completed_at"] = window_start.isoformat()
    status = "computed"
    limitations: list[str] = [
        "复盘只描述观察窗口内的相关变化，不构成因果证明",
        "执行后观测仅覆盖该实验的事件流，不代表全渠道整体效果",
        "快照创建到任务完成之间的事件不计入执行后观测",
    ]
    if observed["exposed_visitors"] == 0:
        status = "unavailable"
        limitations.append("观察窗口内没有有效曝光事件，无法计算执行后转化率")
    elif observed["converted_visitors"] == 0:
        status = "insufficient"
        limitations.append("观察窗口内有曝光但零转化，无法区分真实零转化与采集缺失，标记为数据不充分")

    baseline_rate = _as_rate(baseline_metrics.get("conversion_rate"))
    observed_rate = _as_rate(observed.get("conversion_rate"))
    outcome = "insufficient_evidence"
    if status == "computed" and baseline_rate is not None and observed_rate is not None:
        delta = round(observed_rate - baseline_rate, 6)
        # 只有明确改善/恶化且幅度超过最小可辨别差异时才给结论；否则记为无显著变化
        threshold = max(abs(baseline_rate) * 0.1, 0.01)
        if delta >= threshold:
            outcome = "success"
        elif delta <= -threshold:
            outcome = "failure"
        else:
            outcome = "no_significant_change"
    elif status in ("unavailable", "insufficient"):
        outcome = "insufficient_evidence"

    conclusion = _review_conclusion(status, outcome, baseline_rate, observed_rate)

    row = GrowthExecutionEffectReview(
        brand_id=task.brand_id,
        task_id=task.id,
        execution_plan_id=task.execution_plan_id,
        growth_decision_id=evidence.growth_decision_id,
        experiment_id=evidence.experiment_id,
        result_snapshot_id=evidence.result_snapshot_id,
        status=status,
        outcome=outcome,
        outcome_label=OUTCOME_LABELS.get(outcome, outcome),
        baseline_metrics=baseline_metrics,
        observed_metrics=observed,
        metric_definitions=definitions,
        observation_window_start=window_start,
        observation_window_end=window_end,
        data_source="experiment_events",
        causality_boundary="观察窗口内的相关变化，不构成因果证明",
        limitations=limitations,
        conclusion=conclusion,
        reviewed_by=_actor(auth),
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(GrowthExecutionEffectReview).where(GrowthExecutionEffectReview.task_id == task.id)
        )
        if existing is None:
            raise
        return _serialize_review(existing, idempotent=True)
    db.commit()
    db.refresh(row)
    return _serialize_review(row, idempotent=False)


def _as_rate(value: Any) -> float | None:
    """把快照/观测 JSON 中的比率收敛为 float；非数值或布尔一律视为缺失。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _review_conclusion(status: str, outcome: str, baseline: float | None, observed: float | None) -> str:
    if status == "unavailable":
        return "数据不可用：观察窗口内没有有效曝光事件，无法计算执行后转化率，不给出效果结论"
    if status == "insufficient":
        return "数据不充分：观察窗口内有曝光但零转化，无法区分真实零转化与采集缺失，不给出效果结论"
    if baseline is None or observed is None:
        return "证据不足：执行前基线或执行后观测缺失，无法比较"
    if outcome == "success":
        return f"观察窗口内转化率由 {baseline:.4f} 上升至 {observed:.4f}，属于相关改善，需结合业务判断，不构成因果证明"
    if outcome == "failure":
        return f"观察窗口内转化率由 {baseline:.4f} 下降至 {observed:.4f}，属于相关恶化，需排查原因，不构成因果证明"
    return f"观察窗口内转化率变化（{baseline:.4f} → {observed:.4f}）未达到可辨别差异，判定为无显著变化"


def list_effect_reviews(
    db: Session, auth: AuthContext, *, brand_id: uuid.UUID, task_id: uuid.UUID | None = None
) -> dict[str, Any]:
    _brand_ok(db, auth, brand_id)
    stmt = select(GrowthExecutionEffectReview).where(GrowthExecutionEffectReview.brand_id == brand_id)
    if task_id is not None:
        stmt = stmt.where(GrowthExecutionEffectReview.task_id == task_id)
    rows = list(db.scalars(stmt.order_by(GrowthExecutionEffectReview.created_at.desc())).all())
    return {"items": [_serialize_review(row) for row in rows], "total": len(rows)}


def _serialize_review(row: GrowthExecutionEffectReview, *, idempotent: bool = False) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "task_id": str(row.task_id),
        "execution_plan_id": str(row.execution_plan_id),
        "growth_decision_id": str(row.growth_decision_id),
        "experiment_id": str(row.experiment_id),
        "result_snapshot_id": str(row.result_snapshot_id),
        "status": row.status,
        "status_label": STATUS_LABELS.get(row.status, row.status),
        "outcome": row.outcome,
        "outcome_label": row.outcome_label,
        "baseline_metrics": dict(row.baseline_metrics or {}),
        "observed_metrics": dict(row.observed_metrics or {}),
        "metric_definitions": dict(row.metric_definitions or {}),
        "observation_window_start": row.observation_window_start.isoformat()
        if row.observation_window_start
        else None,
        "observation_window_end": row.observation_window_end.isoformat()
        if row.observation_window_end
        else None,
        "data_source": row.data_source,
        "causality_boundary": row.causality_boundary,
        "limitations": list(row.limitations or []),
        "conclusion": row.conclusion,
        "reviewed_by": row.reviewed_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "idempotent": idempotent,
    }
