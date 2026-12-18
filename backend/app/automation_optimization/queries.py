"""P4-M22 实施验证与效果复盘只读查询与序列化（GET 无写入副作用）。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.automation_optimization.comparisons import (
    COMPARISON_STATUS_LABELS,
    METRIC_DEFINITIONS,
)
from app.automation_optimization.implementations import (
    IMPLEMENTATION_STATUS_LABELS,
    resolve_brand,
)
from app.automation_optimization.review_decisions import DECISION_LABELS
from app.models.automation_diagnostics import AutomationDiagnosticRecommendation
from app.models.automation_optimization import (
    COMPARISON_STATUSES,
    REVIEW_DECISIONS,
    AutomationOptimizationComparison,
    AutomationOptimizationImplementation,
    AutomationOptimizationReviewDecision,
)
from app.models.growth_automation import GrowthAutomationRule


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _window(start: datetime, end: datetime, offset_minutes: int) -> dict[str, Any]:
    return {
        "start": _iso(start),
        "end": _iso(end),
        "timezone_offset_minutes": int(offset_minutes),
        "days": round((end - start).total_seconds() / 86400, 2),
    }


def _serialize_implementation(
    row: AutomationOptimizationImplementation,
    rule_name: str | None = None,
) -> dict[str, Any]:
    data = {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "recommendation_id": str(row.recommendation_id),
        "diagnostic_id": str(row.diagnostic_id),
        "rule_id": str(row.rule_id),
        "rule_name": rule_name,
        "diagnosis_type": row.diagnosis_type,
        "recommendation_type": row.recommendation_type,
        "original_rule_version": int(row.original_rule_version),
        "implemented_rule_version": int(row.implemented_rule_version),
        "version_changed": int(row.implemented_rule_version) != int(row.original_rule_version),
        "version_evidence": row.version_evidence or {},
        "implementation_status": row.implementation_status,
        "implementation_status_label": IMPLEMENTATION_STATUS_LABELS.get(
            row.implementation_status, row.implementation_status
        ),
        "implemented_by": row.implemented_by,
        "implemented_at": _iso(row.implemented_at),
        "implementation_note": row.implementation_note,
        "measures": row.measures,
        "implementation_evidence": row.implementation_evidence or {},
        "review_plan": row.review_plan or {},
        "observation_days": int(row.observation_days),
        "baseline_window": _window(
            row.baseline_window_start, row.baseline_window_end, row.offset_minutes
        ),
        "after_window": _window(
            row.after_window_start, row.after_window_end, row.offset_minutes
        ),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }
    return data


def _serialize_comparison(row: AutomationOptimizationComparison) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "implementation_id": str(row.implementation_id),
        "recommendation_id": str(row.recommendation_id),
        "diagnostic_id": str(row.diagnostic_id),
        "rule_id": str(row.rule_id),
        "diagnosis_type": row.diagnosis_type,
        "original_rule_version": int(row.original_rule_version),
        "implemented_rule_version": int(row.implemented_rule_version),
        "baseline_window": _window(
            row.baseline_window_start, row.baseline_window_end, row.offset_minutes
        ),
        "after_window": _window(
            row.after_window_start, row.after_window_end, row.offset_minutes
        ),
        "metric_definitions": row.metric_definitions or METRIC_DEFINITIONS,
        "metrics": row.metrics or {},
        "sample_sizes": row.sample_sizes or {},
        "data_sufficiency": row.data_sufficiency,
        "insufficiency_reason": row.insufficiency_reason,
        "linked_record_ids": row.linked_record_ids or {},
        "not_computable_reasons": row.not_computable_reasons or {},
        "comparison_status": row.comparison_status,
        "comparison_status_label": COMPARISON_STATUS_LABELS.get(
            row.comparison_status, row.comparison_status
        ),
        "conclusion": row.conclusion,
        "thresholds": row.thresholds or {},
        "created_by": row.created_by,
        "created_at": _iso(row.created_at),
    }


def _serialize_decision(row: AutomationOptimizationReviewDecision) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "implementation_id": str(row.implementation_id),
        "comparison_id": str(row.comparison_id) if row.comparison_id else None,
        "brand_id": str(row.brand_id),
        "from_status": row.from_status,
        "from_status_label": COMPARISON_STATUS_LABELS.get(row.from_status or "", row.from_status),
        "to_status": row.to_status,
        "to_status_label": COMPARISON_STATUS_LABELS.get(row.to_status, row.to_status),
        "decision": row.decision,
        "decision_label": DECISION_LABELS.get(row.decision, row.decision),
        "actor": row.actor,
        "note": row.note,
        "evidence": row.evidence or {},
        "created_at": _iso(row.created_at),
    }


def _rule_names(db: Session, rule_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not rule_ids:
        return {}
    rows = db.execute(
        select(GrowthAutomationRule.id, GrowthAutomationRule.name).where(
            GrowthAutomationRule.id.in_(rule_ids)
        )
    ).all()
    return {rid: name for rid, name in rows}


def list_implementations(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    status: str | None,
    rule_ids: str | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    if status is not None and status not in IMPLEMENTATION_STATUS_LABELS:
        _raise(422, "INVALID_IMPLEMENTATION_STATUS", f"非法实施状态：{status}")

    stmt = select(AutomationOptimizationImplementation).where(
        AutomationOptimizationImplementation.brand_id == brand_id
    )
    if status:
        stmt = stmt.where(AutomationOptimizationImplementation.implementation_status == status)
    if rule_ids:
        parsed: list[uuid.UUID] = []
        for chunk in rule_ids.split(","):
            text = chunk.strip()
            if not text:
                continue
            try:
                parsed.append(uuid.UUID(text))
            except ValueError:
                _raise(422, "INVALID_RULE_ID", f"规则 ID 非法：{text}")
        stmt = stmt.where(AutomationOptimizationImplementation.rule_id.in_(parsed))

    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list(
        db.scalars(
            stmt.order_by(
                AutomationOptimizationImplementation.created_at.desc(),
                AutomationOptimizationImplementation.id,
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    names = _rule_names(db, {r.rule_id for r in rows})
    return {
        "items": [_serialize_implementation(r, names.get(r.rule_id)) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "status_labels": IMPLEMENTATION_STATUS_LABELS,
        "decision_labels": DECISION_LABELS,
        "comparison_status_labels": COMPARISON_STATUS_LABELS,
    }


def implementation_detail(
    db: Session, auth: Any, implementation: AutomationOptimizationImplementation
) -> dict[str, Any]:
    rule = db.get(GrowthAutomationRule, implementation.rule_id)
    rec = db.get(AutomationDiagnosticRecommendation, implementation.recommendation_id)
    comparisons = list(
        db.scalars(
            select(AutomationOptimizationComparison)
            .where(AutomationOptimizationComparison.implementation_id == implementation.id)
            .order_by(
                AutomationOptimizationComparison.created_at.desc(),
                AutomationOptimizationComparison.id,
            )
        ).all()
    )
    decisions = list(
        db.scalars(
            select(AutomationOptimizationReviewDecision)
            .where(AutomationOptimizationReviewDecision.implementation_id == implementation.id)
            .order_by(
                AutomationOptimizationReviewDecision.created_at.desc(),
                AutomationOptimizationReviewDecision.id,
            )
        ).all()
    )
    return {
        "implementation": _serialize_implementation(
            implementation, rule.name if rule else None
        ),
        "recommendation": (
            {
                "id": str(rec.id),
                "title": rec.title,
                "recommendation_type": rec.recommendation_type,
                "status": rec.status,
                "problem": rec.problem,
                "evidence": rec.evidence,
                "action": rec.action,
                "risk_note": rec.risk_note,
                "rule_version": int(rec.rule_version),
            }
            if rec
            else None
        ),
        "rule": (
            {
                "id": str(rule.id),
                "name": rule.name,
                "status": rule.status,
                "current_version": int(rule.current_version),
            }
            if rule
            else None
        ),
        "comparisons": [_serialize_comparison(c) for c in comparisons],
        "latest_comparison": _serialize_comparison(comparisons[0]) if comparisons else None,
        "decisions": [_serialize_decision(d) for d in decisions],
        "latest_decision": _serialize_decision(decisions[0]) if decisions else None,
        "decision_labels": DECISION_LABELS,
        "status_labels": IMPLEMENTATION_STATUS_LABELS,
        "comparison_status_labels": COMPARISON_STATUS_LABELS,
        "allowed_decisions": list(REVIEW_DECISIONS),
        "comparison_statuses": list(COMPARISON_STATUSES),
    }


def list_comparisons(
    db: Session, implementation: AutomationOptimizationImplementation
) -> dict[str, Any]:
    rows = list(
        db.scalars(
            select(AutomationOptimizationComparison)
            .where(AutomationOptimizationComparison.implementation_id == implementation.id)
            .order_by(
                AutomationOptimizationComparison.created_at.desc(),
                AutomationOptimizationComparison.id,
            )
        ).all()
    )
    return {
        "items": [_serialize_comparison(r) for r in rows],
        "total": len(rows),
        "metric_definitions": METRIC_DEFINITIONS,
        "comparison_status_labels": COMPARISON_STATUS_LABELS,
    }


def implementation_history(
    db: Session, implementation: AutomationOptimizationImplementation
) -> dict[str, Any]:
    comparisons = list(
        db.scalars(
            select(AutomationOptimizationComparison)
            .where(AutomationOptimizationComparison.implementation_id == implementation.id)
            .order_by(AutomationOptimizationComparison.created_at.asc())
        ).all()
    )
    decisions = list(
        db.scalars(
            select(AutomationOptimizationReviewDecision)
            .where(AutomationOptimizationReviewDecision.implementation_id == implementation.id)
            .order_by(AutomationOptimizationReviewDecision.created_at.asc())
        ).all()
    )
    events: list[dict[str, Any]] = [
        {
            "event_type": "implementation_created",
            "occurred_at": _iso(implementation.created_at),
            "actor": implementation.implemented_by,
            "summary": (
                f"记录实施：v{implementation.original_rule_version} → "
                f"v{implementation.implemented_rule_version}"
                f"（{IMPLEMENTATION_STATUS_LABELS.get(implementation.implementation_status, '')}）"
            ),
            "status": implementation.implementation_status,
        }
    ]
    for row in comparisons:
        events.append(
            {
                "event_type": "comparison_created",
                "occurred_at": _iso(row.created_at),
                "actor": row.created_by,
                "summary": f"生成复盘快照（客观观察：{COMPARISON_STATUS_LABELS.get(row.comparison_status, row.comparison_status)}）",
                "status": row.comparison_status,
                "id": str(row.id),
            }
        )
    for row in decisions:
        events.append(
            {
                "event_type": "review_decision",
                "occurred_at": _iso(row.created_at),
                "actor": row.actor,
                "summary": f"人工决策：{DECISION_LABELS.get(row.decision, row.decision)}（{row.from_status} → {row.to_status}）",
                "status": row.to_status,
                "id": str(row.id),
            }
        )
    events.sort(key=lambda e: e["occurred_at"] or "")
    return {"items": events, "total": len(events)}
