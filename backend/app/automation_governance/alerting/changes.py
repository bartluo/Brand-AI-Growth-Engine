"""P4-M24 治理风险变化识别（基于 M23 稳定风险指纹与扫描快照）。

变化类型：new / escalated / persistent / resolved / reopened / dismissed / scan_failed。

硬约束：
- 只按**稳定风险指纹**关联问题，绝不按标题猜测；
- 一次扫描没有发现风险**不得**直接关闭治理问题：resolved 必须同时满足
  「扫描成功」「扫描范围完整（brand 级全量）」「数据充分」「存在上一次有效扫描」
  「规则版本快照一致或规则版本变化已在证据中体现」；
- 扫描失败不生成任何风险消失事件，只生成 scan_failed 变化；
- 同一扫描 + 同一问题 + 同一变化类型只生成一条变化（dedup_key 唯一，幂等）；
- 变化证据保留变化前后的风险等级、规则版本、扫描 ID 与证据摘要。
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.automation_governance.config import aware, now
from app.models.automation_governance import (
    RISK_LEVELS,
    AutomationGovernanceIssue,
    AutomationGovernanceIssueHistory,
    AutomationGovernanceScan,
)
from app.models.automation_governance_alerting import AutomationGovernanceChange

_LEVEL_WEIGHT = {level: idx for idx, level in enumerate(RISK_LEVELS)}

# 被视为「待处理」的问题状态（只有这些状态允许被自动识别为 resolved）
_OPEN_ISSUE_STATUSES = ("open", "acknowledged", "investigating", "reopened")


def level_of(value: str | None) -> int:
    return _LEVEL_WEIGHT.get(value or "informational", 0)


def _dedup(brand_id: uuid.UUID, scan_id: uuid.UUID, change_type: str, key: str) -> str:
    # 风险指纹较长，直接截断会让不同风险碰撞；固定用哈希
    raw = f"{brand_id}:{scan_id}:{change_type}:{key}"
    return f"{change_type}:{hashlib.sha256(raw.encode()).hexdigest()}"[:120]


def _add_change(
    db: Session,
    *,
    brand_id: uuid.UUID,
    run_id: uuid.UUID | None,
    schedule_id: uuid.UUID | None,
    scan: AutomationGovernanceScan | None,
    previous_scan: AutomationGovernanceScan | None,
    issue: AutomationGovernanceIssue | None,
    change_type: str,
    previous_level: str | None,
    current_level: str | None,
    previous_versions: dict[str, Any],
    current_versions: dict[str, Any],
    evidence: dict[str, Any],
    data_sufficiency: str | None,
    key: str,
) -> AutomationGovernanceChange | None:
    scan_id = scan.id if scan is not None else None
    # 扫描失败没有 scan_id：用稳定的 key（含 run_id + error_code）保证幂等，不得用随机值
    dedup_key = _dedup(brand_id, scan_id or f"run:{key}", change_type, key)
    exists = db.scalar(
        select(AutomationGovernanceChange).where(
            AutomationGovernanceChange.brand_id == brand_id,
            AutomationGovernanceChange.dedup_key == dedup_key,
        )
    )
    if exists is not None:
        return None
    change = AutomationGovernanceChange(
        brand_id=brand_id,
        schedule_id=schedule_id,
        run_id=run_id,
        scan_id=scan_id,
        previous_scan_id=previous_scan.id if previous_scan is not None else None,
        issue_id=issue.id if issue is not None else None,
        fingerprint=issue.fingerprint if issue is not None else "",
        risk_type=(issue.risk_type if issue is not None else evidence.get("risk_type")),
        change_type=change_type,
        previous_level=previous_level,
        current_level=current_level,
        previous_rule_versions=previous_versions or {},
        current_rule_versions=current_versions or {},
        evidence=evidence,
        data_sufficiency=data_sufficiency,
        dedup_key=dedup_key,
        detected_at=(aware(scan.finished_at) if scan and scan.finished_at else now()),
    )
    db.add(change)
    try:
        # 用 savepoint 隔离并发冲突：失败只丢弃本条变化，不得回滚整个巡检事务
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        return None
    return change


def previous_effective_scan(
    db: Session, schedule, scan: AutomationGovernanceScan
) -> AutomationGovernanceScan | None:
    """上一次有效扫描：同品牌、成功、范围一致、且早于本次扫描。"""
    stmt = (
        select(AutomationGovernanceScan)
        .where(
            AutomationGovernanceScan.brand_id == scan.brand_id,
            AutomationGovernanceScan.scan_status == "completed",
            AutomationGovernanceScan.scan_scope == scan.scan_scope,
            AutomationGovernanceScan.id != scan.id,
        )
        .order_by(AutomationGovernanceScan.created_at.desc())
        .limit(1)
    )
    if schedule is not None and schedule.last_success_scan_id:
        prev = db.get(AutomationGovernanceScan, schedule.last_success_scan_id)
        if prev is not None and prev.scan_status == "completed":
            return prev
    rows = db.scalars(stmt).all()
    for row in rows:
        if aware(row.created_at) and aware(scan.created_at) and row.created_at < scan.created_at:
            return row
    return None


def detect_changes(
    db: Session,
    *,
    schedule,
    run_id: uuid.UUID | None,
    scan: AutomationGovernanceScan,
) -> list[AutomationGovernanceChange]:
    """对比上一次有效扫描，生成风险变化事件。"""
    brand_id = scan.brand_id
    previous = previous_effective_scan(db, schedule, scan)
    current_versions = dict(scan.ruleset_snapshot or {})
    previous_versions = dict(previous.ruleset_snapshot or {}) if previous else {}
    current_risks = {risk["fingerprint"]: risk for risk in (scan.risk_snapshot or [])}
    previous_risks = (
        {risk["fingerprint"]: risk for risk in (previous.risk_snapshot or [])} if previous else {}
    )

    issues = {
        issue.fingerprint: issue
        for issue in db.scalars(
            select(AutomationGovernanceIssue).where(
                AutomationGovernanceIssue.brand_id == brand_id
            )
        ).all()
    }

    changes: list[AutomationGovernanceChange] = []
    ruleset_changed = bool(previous) and previous.ruleset_fingerprint != scan.ruleset_fingerprint

    for fp, risk in current_risks.items():
        issue = issues.get(fp)
        prev_risk = previous_risks.get(fp)
        if prev_risk is None:
            change_type = "reopened" if issue is not None and issue.status == "reopened" else "new"
        else:
            prev_weight = level_of(prev_risk.get("risk_level"))
            curr_weight = level_of(risk.get("risk_level"))
            change_type = "escalated" if curr_weight > prev_weight else "persistent"
        evidence = {
            "scan_id": str(scan.id),
            "previous_scan_id": str(previous.id) if previous else None,
            "ruleset_fingerprint": scan.ruleset_fingerprint,
            "previous_ruleset_fingerprint": previous.ruleset_fingerprint if previous else None,
            "ruleset_changed": ruleset_changed,
            "rule_versions": dict(risk.get("rule_versions") or {}),
            "previous_rule_versions": dict(prev_risk.get("rule_versions") or {}) if prev_risk else {},
            "risk_type": risk.get("risk_type"),
            "risk_category": risk.get("risk_category"),
            "statistics": risk.get("statistics") or {},
            "evidence_ids": risk.get("evidence_ids") or {},
            "title": risk.get("title"),
            "suggested_action": risk.get("suggested_action"),
            "data_sufficiency": risk.get("data_sufficiency"),
            "confidence": risk.get("confidence"),
            "issue_status": issue.status if issue is not None else None,
            "previous_detected_at": issue.last_detected_at.isoformat() if issue else None,
        }
        change = _add_change(
            db,
            brand_id=brand_id,
            run_id=run_id,
            schedule_id=getattr(schedule, "id", None),
            scan=scan,
            previous_scan=previous,
            issue=issue,
            change_type=change_type,
            previous_level=(prev_risk or {}).get("risk_level"),
            current_level=risk.get("risk_level"),
            previous_versions=prev_risk.get("rule_versions") if prev_risk else {},
            current_versions=risk.get("rule_versions") or {},
            evidence=evidence,
            data_sufficiency=risk.get("data_sufficiency"),
            key=fp,
        )
        if change is not None:
            changes.append(change)

    # ---- 风险消失：只有扫描成功 + 范围完整 + 数据充分 + 存在上次有效扫描才允许 ----
    scope_complete = scan.scan_scope == "brand"
    sufficient = scan.data_sufficiency == "sufficient"
    if scan.scan_status == "completed" and previous is not None and scope_complete and sufficient:
        for fp, issue in issues.items():
            if fp in current_risks:
                continue
            if issue.status not in _OPEN_ISSUE_STATUSES:
                continue
            change = _add_change(
                db,
                brand_id=brand_id,
                run_id=run_id,
                schedule_id=getattr(schedule, "id", None),
                scan=scan,
                previous_scan=previous,
                issue=issue,
                change_type="resolved",
                previous_level=issue.risk_level,
                current_level=None,
                previous_versions=previous_versions,
                current_versions=current_versions,
                evidence={
                    "scan_id": str(scan.id),
                    "previous_scan_id": str(previous.id),
                    "ruleset_fingerprint": scan.ruleset_fingerprint,
                    "previous_ruleset_fingerprint": previous.ruleset_fingerprint,
                    "ruleset_changed": ruleset_changed,
                    "risk_type": issue.risk_type,
                    "previous_rule_versions": dict(issue.rule_versions or {}),
                    "current_rule_versions": current_versions,
                    "issue_status": issue.status,
                    "occurrence_count": issue.occurrence_count,
                    "reason": "扫描成功、范围完整、数据充分，且本次未再命中该风险指纹",
                },
                data_sufficiency=scan.data_sufficiency,
                key=fp,
            )
            if change is not None:
                db.add(
                    AutomationGovernanceIssueHistory(
                        issue_id=issue.id,
                        brand_id=brand_id,
                        action="risk_resolved",
                        from_status=issue.status,
                        to_status=issue.status,
                        decision=None,
                        actor="system",
                        note="治理巡检在充分证据下未再发现该风险（问题状态保持不变，等待人工关闭）",
                        evidence={
                            "scan_id": str(scan.id),
                            "previous_scan_id": str(previous.id),
                            "change_id": str(change.id),
                        },
                        scan_id=scan.id,
                    )
                )
                changes.append(change)
    db.flush()
    return changes


def record_scan_failure(
    db: Session,
    *,
    schedule,
    run_id: uuid.UUID | None,
    brand_id: uuid.UUID,
    error_code: str,
    message: str,
) -> AutomationGovernanceChange | None:
    """扫描失败事件（绝不生成风险消失事件）。"""
    change = _add_change(
        db,
        brand_id=brand_id,
        run_id=run_id,
        schedule_id=getattr(schedule, "id", None),
        scan=None,
        previous_scan=None,
        issue=None,
        change_type="scan_failed",
        previous_level=None,
        current_level=None,
        previous_versions={},
        current_versions={},
        evidence={"error_code": error_code, "message": message[:500]},
        data_sufficiency="insufficient",
        key=f"{run_id}:{error_code}",
    )
    db.flush()
    return change
