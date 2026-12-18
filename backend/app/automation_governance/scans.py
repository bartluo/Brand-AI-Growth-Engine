"""P4-M23 治理扫描快照与风险 → 治理问题同步（只读检测，写入仅限治理表）。

约束：
- 扫描快照追加式写入，**不可覆盖**：同品牌 + 同扫描范围 + 同规则版本快照指纹
  只允许一行；重复请求返回既有扫描（`created=False`，幂等）；
- 规则版本变化后指纹变化，必须重新扫描，旧快照仍保留历史；
- 风险 → 治理问题同步只新增问题与历史；下一次扫描未发现的问题**不删除**，
  仅在问题明细中标记为未再出现；
- 扫描不修改任何自动化规则（不启停、不改条件、不改动作参数、不建版本）。
"""
from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.automation_governance import collector, conflicts
from app.automation_governance.config import (
    DETECTIONS,
    _raise,
    as_uuid,
    aware,
    load_rules,
    merge_thresholds,
    now,
    resolve_brand,
    resolve_window,
)
from app.models.automation_governance import (
    AutomationGovernanceIssue,
    AutomationGovernanceIssueHistory,
    AutomationGovernanceScan,
)


def ruleset_fingerprint(rules: list) -> str:
    """规则版本快照指纹：规则 ID + 当前版本 + 状态（稳定排序后哈希）。"""
    raw = "|".join(
        f"{rule.id}:{rule.current_version}:{rule.status}"
        for rule in sorted(rules, key=lambda r: str(r.id))
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]


def _distribution(versions: dict[str, int]) -> dict[str, int]:
    dist: dict[str, int] = {}
    for version in versions.values():
        key = f"v{version}"
        dist[key] = dist.get(key, 0) + 1
    return dict(sorted(dist.items(), key=lambda kv: int(kv[0][1:])))


def run_scan(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    payload: dict[str, Any],
    actor: str,
) -> tuple[AutomationGovernanceScan, bool]:
    """执行一次治理扫描（只读检测 + 幂等快照 + 问题同步）。"""
    resolve_brand(auth, brand_id)
    window_days = payload.get("window_days")
    offset_minutes = payload.get("timezone_offset_minutes", 480)
    if isinstance(offset_minutes, bool) or not isinstance(offset_minutes, int):
        _raise(422, "INVALID_TIMEZONE_OFFSET", "时区偏移必须为整数分钟")
    window_start, window_end = resolve_window(window_days, offset_minutes)
    overrides = payload.get("thresholds")
    if overrides is not None and not isinstance(overrides, dict):
        _raise(422, "INVALID_THRESHOLDS", "thresholds 必须为对象")
    thresholds = merge_thresholds(overrides)

    rule_ids_param = payload.get("rule_ids") or []
    if not isinstance(rule_ids_param, list):
        _raise(422, "INVALID_RULE_IDS", "rule_ids 必须为数组")
    scope_rule_ids: list[uuid.UUID] = []
    for raw in rule_ids_param:
        parsed = as_uuid(raw)
        if parsed is None:
            _raise(422, "INVALID_RULE_ID", "rule_ids 包含非法 UUID")
        scope_rule_ids.append(parsed)
    scan_scope = "rules" if scope_rule_ids else "brand"

    rules = load_rules(db, brand_id, scope_rule_ids or None)
    if scope_rule_ids:
        found = {rule.id for rule in rules}
        missing = [str(rid) for rid in scope_rule_ids if rid not in found]
        if missing:
            _raise(404, "RULE_NOT_FOUND", "扫描范围内的规则不存在或不属于该品牌：" + ",".join(missing))

    fp = ruleset_fingerprint(rules)
    existing = db.scalar(
        select(AutomationGovernanceScan).where(
            AutomationGovernanceScan.brand_id == brand_id,
            AutomationGovernanceScan.scan_scope == scan_scope,
            AutomationGovernanceScan.ruleset_fingerprint == fp,
        )
    )
    if existing is not None:
        # 幂等：同品牌 + 同范围 + 同规则版本快照返回既有扫描，不覆盖历史
        return existing, False

    ruleset_snapshot = {str(rule.id): int(rule.current_version) for rule in rules}
    status_counts: dict[str, int] = {}
    for rule in rules:
        status_counts[rule.status] = status_counts.get(rule.status, 0) + 1

    scan = AutomationGovernanceScan(
        brand_id=brand_id,
        scan_scope=scan_scope,
        scope_rule_ids=[str(r) for r in scope_rule_ids],
        ruleset_fingerprint=fp,
        ruleset_snapshot=ruleset_snapshot,
        detection_config={key: {"enabled": True, "label": label} for key, label in DETECTIONS.items()}
        | {"thresholds": thresholds},
        window_start=window_start,
        window_end=window_end,
        offset_minutes=offset_minutes,
        rule_count=len(rules),
        rule_status_counts=status_counts,
        rule_version_distribution=_distribution(ruleset_snapshot),
        executed_by=actor,
        scan_status="running",
    )
    db.add(scan)
    db.flush()

    try:
        runs = collector.runs_in_window(
            db, brand_id, window_start, window_end, [rule.id for rule in rules] or None
        )
        risks = conflicts.detect_all(
            db, brand_id, rules, runs, window_start, window_end, thresholds
        )
    except Exception as exc:  # noqa: BLE001 - 扫描失败必须留痕，不静默
        scan.scan_status = "failed"
        scan.failure_reason = f"{type(exc).__name__}: {exc}"
        scan.finished_at = now()
        db.flush()
        raise

    level_counts: dict[str, int] = {}
    for risk in risks:
        level_counts[risk["risk_level"]] = level_counts.get(risk["risk_level"], 0) + 1

    sample_total = len(runs)
    if not rules:
        sufficiency, reason = "insufficient", "品牌下没有自动化规则，无检测对象"
    elif not runs:
        sufficiency, reason = "partial", "统计窗口内没有运行实例，频率与动作类证据不足"
    elif sample_total < int(thresholds["min_runs"]):
        sufficiency, reason = (
            "partial",
            f"窗口内运行样本 {sample_total} 少于阈值 {thresholds['min_runs']}",
        )
    else:
        sufficiency, reason = "sufficient", None

    scan.risk_count = len(risks)
    scan.risk_level_counts = level_counts
    scan.risk_snapshot = risks
    scan.data_sufficiency = sufficiency
    scan.insufficiency_reason = reason
    scan.scan_status = "completed"
    scan.finished_at = now()
    db.flush()

    sync_issues(db, brand_id, scan, risks, actor)
    try:
        db.flush()
    except IntegrityError:
        # 并发同指纹扫描：回滚并返回既有记录（幂等）
        db.rollback()
        again = db.scalar(
            select(AutomationGovernanceScan).where(
                AutomationGovernanceScan.brand_id == brand_id,
                AutomationGovernanceScan.scan_scope == scan_scope,
                AutomationGovernanceScan.ruleset_fingerprint == fp,
            )
        )
        if again is None:
            raise
        return again, False
    return scan, True


def sync_issues(
    db: Session,
    brand_id: uuid.UUID,
    scan: AutomationGovernanceScan,
    risks: list[dict[str, Any]],
    actor: str,
) -> dict[str, int]:
    """把本次扫描的风险同步到治理问题（不删除历史问题）。"""
    detected_at = aware(scan.finished_at) or now()
    seen: set[str] = set()
    created = updated = reopened = 0
    for risk in risks:
        fp = risk["fingerprint"]
        seen.add(fp)
        issue = db.scalar(
            select(AutomationGovernanceIssue).where(
                AutomationGovernanceIssue.brand_id == brand_id,
                AutomationGovernanceIssue.fingerprint == fp,
            )
        )
        if issue is None:
            issue = AutomationGovernanceIssue(
                brand_id=brand_id,
                fingerprint=fp,
                risk_type=risk["risk_type"],
                risk_category=risk["risk_category"],
                risk_level=risk["risk_level"],
                title=risk["title"],
                description=risk["description"],
                impact_scope=risk["impact_scope"],
                judgment_basis=risk["judgment_basis"],
                suggested_action=risk["suggested_action"],
                rule_ids=risk["rule_ids"],
                rule_versions=risk["rule_versions"],
                evidence_ids=risk["evidence_ids"],
                data_sufficiency=risk["data_sufficiency"],
                confidence=risk["confidence"],
                statistics=risk["statistics"],
                status="open",
                first_scan_id=scan.id,
                last_scan_id=scan.id,
                occurrence_count=1,
                first_detected_at=detected_at,
                last_detected_at=detected_at,
            )
            db.add(issue)
            db.flush()
            db.add(
                AutomationGovernanceIssueHistory(
                    issue_id=issue.id,
                    brand_id=brand_id,
                    action="detected",
                    from_status=None,
                    to_status="open",
                    decision=None,
                    actor=actor,
                    note="治理扫描首次发现该风险",
                    evidence={"scan_id": str(scan.id), "risk_level": risk["risk_level"]},
                    scan_id=scan.id,
                )
            )
            created += 1
            continue

        # 已存在的问题：更新最新证据快照，历史状态保留
        from_status = issue.status
        issue.last_scan_id = scan.id
        issue.occurrence_count = int(issue.occurrence_count or 0) + 1
        issue.last_detected_at = detected_at
        issue.risk_category = risk["risk_category"]
        issue.risk_level = risk["risk_level"]
        issue.title = risk["title"]
        issue.description = risk["description"]
        issue.impact_scope = risk["impact_scope"]
        issue.judgment_basis = risk["judgment_basis"]
        issue.suggested_action = risk["suggested_action"]
        issue.rule_versions = risk["rule_versions"]
        issue.evidence_ids = risk["evidence_ids"]
        issue.data_sufficiency = risk["data_sufficiency"]
        issue.confidence = risk["confidence"]
        issue.statistics = risk["statistics"]
        if from_status in ("resolved", "dismissed"):
            issue.status = "reopened"
            reopened += 1
        db.add(
            AutomationGovernanceIssueHistory(
                issue_id=issue.id,
                brand_id=brand_id,
                action="rescanned",
                from_status=from_status,
                to_status=issue.status,
                decision=None,
                actor=actor,
                note="治理扫描再次发现该风险",
                evidence={"scan_id": str(scan.id), "risk_level": risk["risk_level"]},
                scan_id=scan.id,
            )
        )
        updated += 1
    db.flush()
    return {"created": created, "updated": updated, "reopened": reopened}
