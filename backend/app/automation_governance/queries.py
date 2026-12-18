"""P4-M23 治理只读查询（概览 / 规则 / 冲突 / 扫描 / 问题）。

所有接口无写入副作用；所有指标来自真实数据库记录。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.automation_governance import collector
from app.automation_governance.config import (
    ACTION_LABELS,
    DEFAULT_WINDOW_DAYS,
    DETECTIONS,
    _raise,
    as_uuid,
    load_rules,
    now,
    ratio,
    resolve_brand,
    resolve_window,
)
from app.automation_governance.issues import issue_related_evidence
from app.models.automation_governance import (
    ISSUE_STATUS_LABELS,
    RISK_CATEGORY_LABELS,
    RISK_LEVEL_LABELS,
    RISK_LEVELS,
    RISK_TYPES,
    AutomationGovernanceIssue,
    AutomationGovernanceScan,
)
from app.models.growth_automation import GrowthAutomationRule

OPEN_ISSUE_STATUSES = ("open", "acknowledged", "investigating", "reopened")


def _labels() -> dict[str, Any]:
    return {
        "risk_level": RISK_LEVEL_LABELS,
        "risk_type": RISK_TYPES,
        "risk_category": RISK_CATEGORY_LABELS,
        "issue_status": ISSUE_STATUS_LABELS,
        "action_type": ACTION_LABELS,
        "detection": DETECTIONS,
    }


def _issue_to_dict(row: AutomationGovernanceIssue) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "fingerprint": row.fingerprint,
        "risk_type": row.risk_type,
        "risk_type_label": RISK_TYPES.get(row.risk_type),
        "risk_category": row.risk_category,
        "risk_category_label": RISK_CATEGORY_LABELS.get(row.risk_category),
        "risk_level": row.risk_level,
        "risk_level_label": RISK_LEVEL_LABELS.get(row.risk_level),
        "title": row.title,
        "description": row.description,
        "impact_scope": row.impact_scope,
        "judgment_basis": row.judgment_basis,
        "suggested_action": row.suggested_action,
        "rule_ids": row.rule_ids or [],
        "rule_versions": row.rule_versions or {},
        "evidence_ids": row.evidence_ids or {},
        "data_sufficiency": row.data_sufficiency,
        "confidence": row.confidence,
        "statistics": row.statistics or {},
        "status": row.status,
        "status_label": ISSUE_STATUS_LABELS.get(row.status),
        "first_scan_id": str(row.first_scan_id) if row.first_scan_id else None,
        "last_scan_id": str(row.last_scan_id) if row.last_scan_id else None,
        "occurrence_count": int(row.occurrence_count or 0),
        "first_detected_at": row.first_detected_at.isoformat() if row.first_detected_at else None,
        "last_detected_at": row.last_detected_at.isoformat() if row.last_detected_at else None,
        "remediation_task_id": str(row.remediation_task_id) if row.remediation_task_id else None,
        "linked_recommendation_ids": row.linked_recommendation_ids or [],
        "linked_implementation_ids": row.linked_implementation_ids or [],
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _scan_to_dict(row: AutomationGovernanceScan, include_risks: bool = False) -> dict[str, Any]:
    data = {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "scan_scope": row.scan_scope,
        "scope_rule_ids": row.scope_rule_ids or [],
        "ruleset_fingerprint": row.ruleset_fingerprint,
        "ruleset_snapshot": row.ruleset_snapshot or {},
        "detection_config": row.detection_config or {},
        "window_start": row.window_start.isoformat() if row.window_start else None,
        "window_end": row.window_end.isoformat() if row.window_end else None,
        "offset_minutes": row.offset_minutes,
        "rule_count": row.rule_count,
        "rule_status_counts": row.rule_status_counts or {},
        "rule_version_distribution": row.rule_version_distribution or {},
        "risk_count": row.risk_count,
        "risk_level_counts": row.risk_level_counts or {},
        "data_sufficiency": row.data_sufficiency,
        "insufficiency_reason": row.insufficiency_reason,
        "executed_by": row.executed_by,
        "scan_status": row.scan_status,
        "failure_reason": row.failure_reason,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
    if include_risks:
        data["risk_snapshot"] = row.risk_snapshot or []
    return data


# ============================================================
# GET /overview
# ============================================================

def overview(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    window_days: int | None = None,
    offset_minutes: int = 480,
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    window_start, window_end = resolve_window(window_days, offset_minutes)
    rules = load_rules(db, brand_id)
    rule_ids = [rule.id for rule in rules]
    runs = collector.runs_in_window(db, brand_id, window_start, window_end, rule_ids or None)
    issues = db.scalars(
        select(AutomationGovernanceIssue).where(AutomationGovernanceIssue.brand_id == brand_id)
    ).all()
    scans = db.scalars(
        select(AutomationGovernanceScan)
        .where(AutomationGovernanceScan.brand_id == brand_id)
        .order_by(AutomationGovernanceScan.created_at.desc())
        .limit(1)
    ).all()
    latest_scan = scans[0] if scans else None

    status_counts: dict[str, int] = {}
    version_counts: dict[str, int] = {}
    for rule in rules:
        status_counts[rule.status] = status_counts.get(rule.status, 0) + 1
        key = f"v{rule.current_version}"
        version_counts[key] = version_counts.get(key, 0) + 1

    completed = [r for r in runs if r.status in collector.COMPLETED_RUN_STATUSES]
    failed = [r for r in runs if r.status in collector.FAILED_RUN_STATUSES]
    manual = [r for r in runs if r.status == "manual_review"]
    retried = [r for r in runs if int(r.retry_count or 0) > 0]
    event_rules: dict[uuid.UUID, set[uuid.UUID]] = {}
    for run in runs:
        if run.event_id is not None:
            event_rules.setdefault(run.event_id, set()).add(run.rule_id)
    duplicate_trigger_events = sum(1 for rids in event_rules.values() if len(rids) >= 2)

    def count_type(risk_type: str, categories: tuple[str, ...] | None = None) -> int:
        return sum(
            1
            for issue in issues
            if issue.risk_type == risk_type
            and (categories is None or issue.risk_category in categories)
        )

    open_issues = [issue for issue in issues if issue.status in OPEN_ISSUE_STATUSES]
    level_counts = {level: 0 for level in RISK_LEVELS}
    for issue in open_issues:
        level_counts[issue.risk_level] = level_counts.get(issue.risk_level, 0) + 1
    category_counts: dict[str, int] = {}
    for issue in open_issues:
        category_counts[issue.risk_category] = category_counts.get(issue.risk_category, 0) + 1

    return {
        "brand_id": str(brand_id),
        "generated_at": now().isoformat(),
        "window": {
            "from": window_start.isoformat(),
            "to": window_end.isoformat(),
            "window_days": window_days or DEFAULT_WINDOW_DAYS,
            "timezone_offset_minutes": offset_minutes,
        },
        "rules": {
            "rule_count": len(rules),
            "status_counts": status_counts,
            "active": status_counts.get("active", 0),
            "paused": status_counts.get("paused", 0),
            "disabled": status_counts.get("disabled", 0),
            "draft": status_counts.get("draft", 0),
            "version_distribution": dict(sorted(version_counts.items())),
        },
        "runs": {
            "run_count": len(runs),
            "succeeded": sum(1 for r in runs if r.status == "succeeded"),
            "failed": len(failed),
            "cancelled": sum(1 for r in runs if r.status == "cancelled"),
            "manual_review": len(manual),
            "retried": len(retried),
            "failure_rate": ratio(len(failed), len(completed)),
            "failure_rate_denominator": len(completed),
            "retry_rate": ratio(len(retried), len(runs)),
            "retry_rate_denominator": len(runs),
            "manual_review_rate": ratio(len(manual), len(runs)),
        },
        "risks": {
            "duplicate_trigger_events": duplicate_trigger_events,
            "duplicate_trigger_issue_count": count_type("DUPLICATE_TRIGGER"),
            "trigger_overlap_issue_count": count_type("TRIGGER_OVERLAP"),
            "duplicate_task_issue_count": count_type("DUPLICATE_TASK_CREATION"),
            "dependency_risk_count": count_type("DEPENDENCY_RISK"),
            "action_conflict_count": count_type("ACTION_CONFLICT", ("confirmed",)),
            "stale_evidence_count": count_type("EVIDENCE_STALE"),
            "version_risk_count": count_type("VERSION_EVIDENCE"),
            "frequency_risk_count": count_type("EXECUTION_FREQUENCY"),
            "conversion_anomaly_count": count_type("CONVERSION_ANOMALY"),
        },
        "issues": {
            "total": len(issues),
            "open": len(open_issues),
            "status_counts": _status_counts(issues),
            "level_counts": level_counts,
            "category_counts": category_counts,
        },
        "latest_scan": _scan_to_dict(latest_scan) if latest_scan else None,
        "scan_count": collector.scan_count(db, brand_id),
        "labels": _labels(),
        "notes": [
            "所有指标来自真实规则、运行、任务、仿真、诊断与实施记录，未使用任何 Mock 数据。",
            "确认冲突必须有真实关联证据；数据不足时标记为潜在冲突并降低置信程度。",
            "本工作台为只读治理与预警系统，不提供自动修改规则、自动启停或自动发布能力。",
        ],
    }


def _status_counts(issues: list[AutomationGovernanceIssue]) -> dict[str, int]:
    counts = {status: 0 for status in ISSUE_STATUS_LABELS}
    for issue in issues:
        counts[issue.status] = counts.get(issue.status, 0) + 1
    return counts


# ============================================================
# GET /rules
# ============================================================

def list_rules(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    status: str | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    stmt = select(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == brand_id)
    if status:
        stmt = stmt.where(GrowthAutomationRule.status == status)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(GrowthAutomationRule.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    rule_ids = [row.id for row in rows]
    versions = collector.versions_by_rule(db, brand_id, rule_ids)
    simulations = collector.latest_successful_simulations(db, brand_id, rule_ids)
    diagnostics = collector.latest_diagnostics(db, brand_id, rule_ids)
    issues = db.scalars(
        select(AutomationGovernanceIssue).where(
            AutomationGovernanceIssue.brand_id == brand_id
        )
    ).all()
    items = []
    for row in rows:
        related = [
            issue
            for issue in issues
            if str(row.id) in {str(r) for r in (issue.rule_ids or [])}
            and issue.status in OPEN_ISSUE_STATUSES
        ]
        sim = simulations.get(row.id)
        diag = diagnostics.get(row.id)
        items.append({
            "id": str(row.id),
            "brand_id": str(row.brand_id),
            "name": row.name,
            "description": row.description,
            "trigger_event_type": row.trigger_event_type,
            "trigger_conditions": row.trigger_conditions or {},
            "action_type": row.action_type,
            "action_type_label": ACTION_LABELS.get(row.action_type),
            "action_params": row.action_params or {},
            "status": row.status,
            "priority": row.priority,
            "current_version": row.current_version,
            "version_snapshot_available": int(row.current_version) in versions.get(row.id, {}),
            "version_snapshot_versions": sorted(versions.get(row.id, {}).keys()),
            "latest_simulation": (
                {
                    "simulation_id": str(sim.id),
                    "rule_version": int(sim.rule_version),
                    "current_version": int(row.current_version),
                    "stale": int(sim.rule_version) != int(row.current_version),
                    "created_at": sim.created_at.isoformat() if sim.created_at else None,
                }
                if sim
                else None
            ),
            "latest_diagnostic": (
                {
                    "diagnostic_id": str(diag.id),
                    "rule_version": int(diag.rule_version),
                    "current_version": int(row.current_version),
                    "stale": int(diag.rule_version) != int(row.current_version),
                    "diagnosis_type": diag.diagnosis_type,
                    "created_at": diag.created_at.isoformat() if diag.created_at else None,
                }
                if diag
                else None
            ),
            "open_issue_count": len(related),
            "highest_open_risk_level": _highest_level(related),
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size,
            "labels": _labels()}


_LEVEL_WEIGHT = {level: idx for idx, level in enumerate(RISK_LEVELS)}


def _highest_level(issues: list[AutomationGovernanceIssue]) -> str | None:
    if not issues:
        return None
    return max((issue.risk_level for issue in issues), key=lambda lv: _LEVEL_WEIGHT.get(lv, 0))


# ============================================================
# GET /conflicts（当前规则版本快照下运行只读检测，不落库）
# ============================================================

def conflicts(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    risk_type: str | None,
    risk_level: str | None,
    category: str | None,
    rule_ids: list[uuid.UUID] | None,
    window_days: int | None,
    offset_minutes: int,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    from app.automation_governance import conflicts as engine

    resolve_brand(auth, brand_id)
    if risk_type and risk_type not in RISK_TYPES:
        _raise(422, "INVALID_RISK_TYPE", "不支持的风险类型")
    if risk_level and risk_level not in RISK_LEVELS:
        _raise(422, "INVALID_RISK_LEVEL", "不支持的风险等级")
    if category and category not in RISK_CATEGORY_LABELS:
        _raise(422, "INVALID_RISK_CATEGORY", "不支持的风险分类")
    window_start, window_end = resolve_window(window_days, offset_minutes)
    rules = load_rules(db, brand_id, rule_ids or None)
    ids = [rule.id for rule in rules]
    runs = collector.runs_in_window(db, brand_id, window_start, window_end, ids or None)
    from app.automation_governance.config import GOVERNANCE_THRESHOLDS

    risks = engine.detect_all(
        db, brand_id, rules, runs, window_start, window_end, dict(GOVERNANCE_THRESHOLDS)
    )
    if risk_type:
        risks = [r for r in risks if r["risk_type"] == risk_type]
    if risk_level:
        risks = [r for r in risks if r["risk_level"] == risk_level]
    if category:
        risks = [r for r in risks if r["risk_category"] == category]
    for risk in risks:
        risk["conflict_id"] = risk["fingerprint"]
        risk["risk_type_label"] = RISK_TYPES.get(risk["risk_type"])
        risk["risk_level_label"] = RISK_LEVEL_LABELS.get(risk["risk_level"])
        risk["risk_category_label"] = RISK_CATEGORY_LABELS.get(risk["risk_category"])
    total = len(risks)
    start = (page - 1) * page_size
    return {
        "items": risks[start:start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "window": {"from": window_start.isoformat(), "to": window_end.isoformat()},
        "labels": _labels(),
    }


def conflict_detail(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    conflict_id: str,
    window_days: int | None,
    offset_minutes: int,
) -> dict[str, Any]:
    data = conflicts(
        db, auth, brand_id, None, None, None, None, window_days, offset_minutes, 1, 500
    )
    for item in data["items"]:
        if item["conflict_id"] == conflict_id:
            issue = db.scalar(
                select(AutomationGovernanceIssue).where(
                    AutomationGovernanceIssue.brand_id == brand_id,
                    AutomationGovernanceIssue.fingerprint == conflict_id,
                )
            )
            item["issue"] = _issue_to_dict(issue) if issue else None
            return item
    _raise(404, "CONFLICT_NOT_FOUND", "冲突记录不存在或已不再命中")


# ============================================================
# GET /scans
# ============================================================

def list_scans(
    db: Session, auth: Any, brand_id: uuid.UUID, page: int, page_size: int
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    base = select(AutomationGovernanceScan).where(AutomationGovernanceScan.brand_id == brand_id)
    total = int(db.scalar(select(func.count()).select_from(base.subquery())) or 0)
    rows = db.scalars(
        base.order_by(AutomationGovernanceScan.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_scan_to_dict(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def scan_detail(db: Session, auth: Any, scan_id: uuid.UUID) -> dict[str, Any]:
    row = db.get(AutomationGovernanceScan, scan_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        _raise(404, "GOVERNANCE_SCAN_NOT_FOUND", "治理扫描记录不存在")
    data = _scan_to_dict(row, include_risks=True)
    data["labels"] = _labels()
    return data


# ============================================================
# GET /issues
# ============================================================

def list_issues(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    status: str | None,
    risk_level: str | None,
    risk_type: str | None,
    risk_category: str | None,
    rule_id: uuid.UUID | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    resolve_brand(auth, brand_id)
    if status and status not in ISSUE_STATUS_LABELS:
        _raise(422, "INVALID_ISSUE_STATUS", "不支持的治理问题状态")
    if risk_level and risk_level not in RISK_LEVELS:
        _raise(422, "INVALID_RISK_LEVEL", "不支持的风险等级")
    if risk_type and risk_type not in RISK_TYPES:
        _raise(422, "INVALID_RISK_TYPE", "不支持的风险类型")
    stmt = select(AutomationGovernanceIssue).where(
        AutomationGovernanceIssue.brand_id == brand_id
    )
    if status:
        stmt = stmt.where(AutomationGovernanceIssue.status == status)
    if risk_level:
        stmt = stmt.where(AutomationGovernanceIssue.risk_level == risk_level)
    if risk_type:
        stmt = stmt.where(AutomationGovernanceIssue.risk_type == risk_type)
    if risk_category:
        stmt = stmt.where(AutomationGovernanceIssue.risk_category == risk_category)
    if rule_id:
        stmt = stmt.where(AutomationGovernanceIssue.rule_ids.contains([str(rule_id)]))
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(
            AutomationGovernanceIssue.last_detected_at.desc(),
            AutomationGovernanceIssue.created_at.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_issue_to_dict(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "labels": _labels(),
    }


def issue_detail(db: Session, auth: Any, issue_id: uuid.UUID) -> dict[str, Any]:
    from app.automation_governance.issues import load_issue

    row = load_issue(db, auth, issue_id)
    data = _issue_to_dict(row)
    data["related"] = issue_related_evidence(db, row)
    scan = db.get(AutomationGovernanceScan, row.last_scan_id) if row.last_scan_id else None
    data["last_scan"] = _scan_to_dict(scan) if scan else None
    data["labels"] = _labels()
    return data


def _utc(value: datetime | None) -> str | None:
    return aware(value).isoformat() if value else None
