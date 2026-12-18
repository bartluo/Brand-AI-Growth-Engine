"""P4-M23 治理问题生命周期与人工治理决策。

约束：
- 状态转换严格按 `ALLOWED_ISSUE_TRANSITIONS`，非法转换 409 拒绝；
- 每次变更追加一条 `automation_governance_issue_history`（操作者 / 时间 / 原状态 /
  新状态 / 处理说明 / 证据 / 关联扫描），不覆盖历史；
- resolved / dismissed 必须提供处理说明与证据依据；
- 创建整改任务复用 M16 正式服务与状态机（`growth_execution.service.create_task`），
  不绕过 M16 直接写任务表；
- 系统**不修改规则**：不启停、不改触发条件、不改动作参数、不建版本、不发布。
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.automation_governance.config import (
    _raise,
    as_uuid,
)
from app.models.automation_governance import (
    ALLOWED_ISSUE_TRANSITIONS,
    GOVERNANCE_DECISIONS,
    AutomationGovernanceIssue,
    AutomationGovernanceIssueHistory,
)
from app.models.automation_optimization import (
    AutomationOptimizationComparison,
    AutomationOptimizationImplementation,
)
from app.models.automation_diagnostics import AutomationDiagnosticRecommendation


def load_issue(db: Session, auth: Any, issue_id: uuid.UUID) -> AutomationGovernanceIssue:
    issue = db.get(AutomationGovernanceIssue, issue_id)
    if issue is None or not auth.can_access_brand(issue.brand_id):
        _raise(404, "GOVERNANCE_ISSUE_NOT_FOUND", "治理问题不存在")
    return issue


def _append(
    db: Session,
    issue: AutomationGovernanceIssue,
    *,
    action: str,
    actor: str,
    note: str,
    decision: str | None = None,
    from_status: str | None = None,
    to_status: str | None = None,
    evidence: dict[str, Any] | None = None,
    scan_id: uuid.UUID | None = None,
) -> None:
    db.add(
        AutomationGovernanceIssueHistory(
            issue_id=issue.id,
            brand_id=issue.brand_id,
            action=action,
            from_status=from_status,
            to_status=to_status,
            decision=decision,
            actor=actor,
            note=note,
            evidence=evidence or {},
            scan_id=scan_id,
        )
    )


def transition(
    db: Session,
    issue: AutomationGovernanceIssue,
    to_status: str,
    *,
    actor: str,
    note: str,
    evidence: dict[str, Any] | None = None,
) -> AutomationGovernanceIssue:
    """状态转换（非法转换 409）。"""
    from_status = issue.status
    if to_status not in ALLOWED_ISSUE_TRANSITIONS.get(from_status, ()):
        _raise(
            409,
            "ILLEGAL_ISSUE_TRANSITION",
            f"治理问题状态不能从 {from_status} 转换到 {to_status}",
        )
    if to_status in ("resolved", "dismissed") and not note.strip():
        _raise(422, "RESOLUTION_NOTE_REQUIRED", "解决或忽略治理问题必须填写处理说明")
    if to_status in ("resolved", "dismissed") and not evidence:
        _raise(422, "RESOLUTION_EVIDENCE_REQUIRED", "解决或忽略治理问题必须提供依据")
    issue.status = to_status
    _append(
        db,
        issue,
        action="status_changed",
        actor=actor,
        note=note,
        from_status=from_status,
        to_status=to_status,
        evidence=evidence,
        scan_id=issue.last_scan_id,
    )
    return issue


def review(
    db: Session,
    auth: Any,
    issue_id: uuid.UUID,
    payload: dict[str, Any],
    actor: str,
) -> AutomationGovernanceIssue:
    """人工治理决策（只记录决定与证据，不改动任何自动化规则）。"""
    issue = load_issue(db, auth, issue_id)
    decision = str(payload.get("decision") or "").strip()
    if decision not in GOVERNANCE_DECISIONS:
        _raise(422, "INVALID_GOVERNANCE_DECISION", "不支持的治理决策")
    note = str(payload.get("note") or "").strip()
    evidence = payload.get("evidence") if isinstance(payload.get("evidence"), dict) else {}
    target_status = payload.get("target_status")
    if target_status is not None and target_status not in ALLOWED_ISSUE_TRANSITIONS:
        _raise(422, "INVALID_TARGET_STATUS", "不支持的目标状态")

    if decision == "create_remediation":
        _raise(422, "USE_CREATE_TASK_ENDPOINT", "创建整改任务请调用 /issues/{id}/create-task")
    if decision in ("link_recommendation", "link_implementation"):
        return _link_impl(db, issue, decision, payload, note, evidence, actor)
    if decision == "mark_false_positive":
        if not note:
            _raise(422, "FALSE_POSITIVE_NOTE_REQUIRED", "标记误报必须填写判定说明")
        if not evidence:
            _raise(422, "FALSE_POSITIVE_EVIDENCE_REQUIRED", "标记误报必须提供判定依据")
        transition(
            db,
            issue,
            "dismissed",
            actor=actor,
            note=note,
            evidence={**evidence, "false_positive": True},
        )
        _append(db, issue, action="decision", decision=decision, actor=actor, note=note,
                evidence=evidence, scan_id=issue.last_scan_id)
        return issue

    if decision == "accept_risk":
        target = target_status or "acknowledged"
        transition(db, issue, target, actor=actor, note=note or "人工接受该风险",
                   evidence={**evidence, "accepted": True})
        _append(db, issue, action="decision", decision=decision, actor=actor, note=note,
                evidence=evidence, scan_id=issue.last_scan_id)
        return issue
    if decision == "close":
        target = target_status or "resolved"
        transition(db, issue, target, actor=actor, note=note,
                   evidence={**evidence, "closed_by_decision": True})
        _append(db, issue, action="decision", decision=decision, actor=actor, note=note,
                evidence=evidence, scan_id=issue.last_scan_id)
        return issue
    if decision == "continue_observing":
        target = target_status or "investigating"
        transition(db, issue, target, actor=actor, note=note or "继续观察",
                   evidence={**evidence, "observing": True})
        _append(db, issue, action="decision", decision=decision, actor=actor, note=note,
                evidence=evidence, scan_id=issue.last_scan_id)
        return issue
    # request_simulation / request_diagnosis：只登记人工请求，由人工在 M18/M21 发起
    if not note:
        _raise(422, "REQUEST_NOTE_REQUIRED", "请求重新仿真/诊断必须填写请求说明")
    target = target_status or ("investigating" if issue.status == "open" else None)
    if target:
        transition(db, issue, target, actor=actor, note=note,
                   evidence={**evidence, "requested": decision})
    _append(db, issue, action="decision", decision=decision, actor=actor, note=note,
            evidence=evidence, scan_id=issue.last_scan_id)
    return issue


def _link_impl(
    db: Session,
    issue: AutomationGovernanceIssue,
    decision: str,
    payload: dict[str, Any],
    note: str,
    evidence: dict[str, Any],
    actor: str,
) -> AutomationGovernanceIssue:
    """关联 M21 建议 / M22 实施复盘（只登记关联，不改规则）。"""
    if decision == "link_recommendation":
        raw = payload.get("recommendation_id")
        rid = as_uuid(raw)
        reco = db.get(AutomationDiagnosticRecommendation, rid) if rid else None
        if reco is None or reco.brand_id != issue.brand_id:
            _raise(404, "RECOMMENDATION_NOT_FOUND", "优化建议不存在或不属于该品牌")
        if str(reco.rule_id) not in {str(r) for r in (issue.rule_ids or [])}:
            _raise(409, "RECOMMENDATION_RULE_MISMATCH", "优化建议关联的规则不属于该治理问题")
        if str(reco.id) in {str(r) for r in (issue.linked_recommendation_ids or [])}:
            return issue
        issue.linked_recommendation_ids = list(issue.linked_recommendation_ids or []) + [str(reco.id)]
        _append(db, issue, action="decision", decision=decision, actor=actor, note=note,
                evidence={**evidence, "recommendation_id": str(reco.id)},
                scan_id=issue.last_scan_id)
        return issue

    raw = payload.get("implementation_id")
    iid = as_uuid(raw)
    impl = db.get(AutomationOptimizationImplementation, iid) if iid else None
    if impl is None or impl.brand_id != issue.brand_id:
        _raise(404, "IMPLEMENTATION_NOT_FOUND", "实施记录不存在或不属于该品牌")
    if str(impl.rule_id) not in {str(r) for r in (issue.rule_ids or [])}:
        _raise(409, "IMPLEMENTATION_RULE_MISMATCH", "实施记录关联的规则不属于该治理问题")
    comparison_id = payload.get("comparison_id")
    evidence_payload = {**evidence, "implementation_id": str(impl.id)}
    if comparison_id:
        cid = as_uuid(comparison_id)
        cmp_row = db.get(AutomationOptimizationComparison, cid) if cid else None
        if cmp_row is None or cmp_row.implementation_id != impl.id:
            _raise(404, "COMPARISON_NOT_FOUND", "复盘快照不存在或不属于该实施记录")
        evidence_payload["comparison_id"] = str(cmp_row.id)
    if str(impl.id) in {str(i) for i in (issue.linked_implementation_ids or [])}:
        return issue
    issue.linked_implementation_ids = list(issue.linked_implementation_ids or []) + [str(impl.id)]
    _append(db, issue, action="decision", decision=decision, actor=actor, note=note,
            evidence=evidence_payload, scan_id=issue.last_scan_id)
    return issue


def create_remediation_task(
    db: Session,
    auth: Any,
    issue_id: uuid.UUID,
    payload: dict[str, Any],
    actor: str,
) -> dict[str, Any]:
    """创建 M16 人工整改任务（复用 M16 正式服务与状态机）。

    幂等：同一治理问题只允许一条整改任务（external_reference =
    `governance:<issue_id>`），重复请求返回既有任务。
    系统不会因此修改任何自动化规则。
    """
    from app.growth_execution import service as m16_service
    from app.models.growth_execution import GrowthExecutionTask

    issue = load_issue(db, auth, issue_id)
    note = str(payload.get("note") or "").strip()
    if not note:
        _raise(422, "REMEDIATION_NOTE_REQUIRED", "创建整改任务必须填写处理说明")
    if not payload.get("execution_plan_id"):
        _raise(422, "REMEDIATION_PLAN_REQUIRED", "创建整改任务必须指定执行计划")
    ref = f"governance:{issue.id}"
    existing = db.scalar(
        select(GrowthExecutionTask).where(
            GrowthExecutionTask.brand_id == issue.brand_id,
            GrowthExecutionTask.external_reference == ref,
        )
    )
    if existing is not None:
        return {"created": False, "task_id": str(existing.id), "status": existing.status}

    body = {
        "brand_id": issue.brand_id,
        "execution_plan_id": as_uuid(payload["execution_plan_id"]),
        "task_type": payload.get("task_type") or "other",
        "title": (payload.get("title") or f"治理整改：{issue.title}")[:300],
        "description": payload.get("description")
        or (
            f"治理问题 {issue.id}（{issue.risk_type} / {issue.risk_level}）："
            f"{issue.description}\n建议处理：{issue.suggested_action}\n处理说明：{note}"
        ),
        "priority": payload.get("priority") or "high",
        "owner_user_id": payload.get("owner_user_id"),
        "external_reference": ref,
    }
    task = m16_service.create_task(db, auth, body)
    task_id = str(task.get("id")) if task.get("id") else None
    issue.remediation_task_id = as_uuid(task_id) if task_id else None
    _append(
        db,
        issue,
        action="decision",
        decision="create_remediation",
        actor=actor,
        note=note,
        evidence={"task_id": task_id, "external_reference": ref},
        scan_id=issue.last_scan_id,
    )
    return {"created": True, "task": task, "task_id": task_id}


def issue_history(db: Session, issue: AutomationGovernanceIssue) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(AutomationGovernanceIssueHistory)
        .where(AutomationGovernanceIssueHistory.issue_id == issue.id)
        .order_by(AutomationGovernanceIssueHistory.created_at.asc())
    ).all()
    return [serialize_history(row) for row in rows]


def serialize_history(row: AutomationGovernanceIssueHistory) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "action": row.action,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "decision": row.decision,
        "actor": row.actor,
        "note": row.note,
        "evidence": row.evidence or {},
        "scan_id": str(row.scan_id) if row.scan_id else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def issue_related_evidence(
    db: Session, issue: AutomationGovernanceIssue
) -> dict[str, Any]:
    """治理问题关联的 M21 建议与 M22 实施复盘（只读）。"""
    rule_ids = [as_uuid(r) for r in (issue.rule_ids or [])]
    rule_ids = [r for r in rule_ids if r]
    recommendations = []
    if rule_ids:
        rows = db.scalars(
            select(AutomationDiagnosticRecommendation)
            .where(
                AutomationDiagnosticRecommendation.brand_id == issue.brand_id,
                AutomationDiagnosticRecommendation.rule_id.in_(rule_ids),
                AutomationDiagnosticRecommendation.status.in_(("accepted", "implemented")),
            )
            .order_by(AutomationDiagnosticRecommendation.created_at.desc())
            .limit(50)
        ).all()
        recommendations = [
            {
                "id": str(row.id),
                "rule_id": str(row.rule_id),
                "rule_version": int(row.rule_version),
                "diagnosis_type": row.diagnosis_type,
                "recommendation_type": row.recommendation_type,
                "status": row.status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    implementations = []
    if rule_ids:
        rows = db.scalars(
            select(AutomationOptimizationImplementation)
            .where(
                AutomationOptimizationImplementation.brand_id == issue.brand_id,
                AutomationOptimizationImplementation.rule_id.in_(rule_ids),
            )
            .order_by(AutomationOptimizationImplementation.created_at.desc())
            .limit(50)
        ).all()
        implementations = [
            {
                "id": str(row.id),
                "rule_id": str(row.rule_id),
                "recommendation_id": str(row.recommendation_id),
                "original_rule_version": int(row.original_rule_version),
                "implemented_rule_version": int(row.implemented_rule_version),
                "implementation_status": row.implementation_status,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    return {
        "recommendations": recommendations,
        "implementations": implementations,
        "linked_recommendation_ids": list(issue.linked_recommendation_ids or []),
        "linked_implementation_ids": list(issue.linked_implementation_ids or []),
        "remediation_task_id": str(issue.remediation_task_id) if issue.remediation_task_id else None,
    }
