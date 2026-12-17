"""P4-M21 诊断与建议查询服务（只读，绝不触发任何写入）。

边界（必须遵守）：
- 本模块只读：不创建/修改任何诊断记录、建议、审核历史、规则状态；
- 所有查询强制带 `brand_id` 过滤与品牌访问校验，跨品牌查询一律拒绝；
- GET 无写入副作用：查询只从 `automation_diagnostics` /
  `automation_diagnostic_recommendations` / 审核历史读取已持久化的结果；
- 分页、时间范围、规则筛选、状态筛选均由查询参数控制并有合理上限。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.automation_diagnostics.diagnose import (
    CONCLUSION_LABELS,
    DIAGNOSIS_TYPE_LABELS,
)
from app.automation_diagnostics.reviews import ACTION_LABELS
from app.automation_diagnostics.stats import resolve_diagnosis_window
from app.models.automation_diagnostics import (
    AutomationDiagnostic,
    AutomationDiagnosticRecommendation,
    AutomationDiagnosticRecommendationReview,
)
from app.models.growth_automation import GrowthAutomationRule

# 建议状态与动作标签（前端展示用）
RECOMMENDATION_STATUS_LABELS: dict[str, str] = {
    "pending_review": "待审核",
    "accepted": "已接受（不代表自动修改规则）",
    "rejected": "已拒绝",
    "implemented": "已实施",
    "dismissed": "已忽略",
}


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def _resolve_brand(auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def _parse_rule_ids(raw: str | None) -> list[uuid.UUID] | None:
    if not raw:
        return None
    ids: list[uuid.UUID] = []
    for chunk in str(raw).split(","):
        text = chunk.strip()
        if not text:
            continue
        try:
            ids.append(uuid.UUID(text))
        except ValueError:
            _raise(422, "INVALID_RULE_ID", f"规则 ID 非法：{text}")
    return ids or None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _serialize_diagnostic(
    row: AutomationDiagnostic, offset_minutes: int
) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "rule_id": str(row.rule_id),
        "rule_version": row.rule_version,
        "diagnosis_type": row.diagnosis_type,
        "diagnosis_type_label": DIAGNOSIS_TYPE_LABELS.get(row.diagnosis_type, row.diagnosis_type),
        "severity": row.severity,
        "conclusion_status": row.conclusion_status,
        "conclusion_status_label": CONCLUSION_LABELS.get(
            row.conclusion_status, row.conclusion_status
        ),
        "conclusion": row.conclusion,
        "evidence_summary": row.evidence_summary,
        "linked_record_ids": row.linked_record_ids,
        "data_sufficiency": row.data_sufficiency,
        "insufficiency_reason": row.insufficiency_reason,
        "window": {
            "start": _iso(row.window_start),
            "end": _iso(row.window_end),
            "timezone_offset_minutes": row.offset_minutes or offset_minutes,
        },
        "created_by": row.created_by,
        "created_at": _iso(row.created_at),
    }


def _serialize_recommendation(
    row: AutomationDiagnosticRecommendation,
    offset_minutes: int = 480,
) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "diagnostic_id": str(row.diagnostic_id),
        "rule_id": str(row.rule_id),
        "rule_version": row.rule_version,
        "recommendation_type": row.recommendation_type,
        "title": row.title,
        "severity": row.severity,
        "problem": row.problem,
        "evidence": row.evidence,
        "impact": row.impact,
        "action": row.action,
        "reason": row.reason,
        "risk_note": row.risk_note,
        "data_sufficiency": row.data_sufficiency,
        "status": row.status,
        "status_label": RECOMMENDATION_STATUS_LABELS.get(row.status, row.status),
        "created_by": row.created_by,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def overview(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    timezone_offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
) -> dict[str, Any]:
    """诊断与建议总览：诊断数量、结论分布、严重程度、建议状态分布。"""
    _resolve_brand(auth, brand_id)
    start, end, offset = resolve_diagnosis_window(
        date_from, date_to, timezone_offset_minutes, None
    )
    rule_ids = _parse_rule_ids(rule_ids_raw)

    diag_filters = [
        AutomationDiagnostic.brand_id == brand_id,
        AutomationDiagnostic.created_at >= start,
        AutomationDiagnostic.created_at < end,
    ]
    if rule_ids:
        diag_filters.append(AutomationDiagnostic.rule_id.in_(rule_ids))

    diagnostics_total = int(db.scalar(select(func.count()).select_from(AutomationDiagnostic).where(*diag_filters)) or 0)
    conclusion_rows = db.execute(
        select(AutomationDiagnostic.conclusion_status, func.count())
        .where(*diag_filters)
        .group_by(AutomationDiagnostic.conclusion_status)
    ).all()
    by_conclusion = {str(s): int(c) for s, c in conclusion_rows}
    severity_rows = db.execute(
        select(AutomationDiagnostic.severity, func.count())
        .where(*diag_filters)
        .group_by(AutomationDiagnostic.severity)
    ).all()
    by_severity = {str(s): int(c) for s, c in severity_rows}
    type_rows = db.execute(
        select(AutomationDiagnostic.diagnosis_type, func.count())
        .where(*diag_filters)
        .group_by(AutomationDiagnostic.diagnosis_type)
    ).all()
    by_type = {str(s): int(c) for s, c in type_rows}

    rules_diagnosed = int(
        db.scalar(
            select(func.count(func.distinct(AutomationDiagnostic.rule_id)))
            .where(*diag_filters)
        )
        or 0
    )

    # 建议（按建议创建时间过滤，与诊断窗口对齐）
    reco_filters = [
        AutomationDiagnosticRecommendation.brand_id == brand_id,
        AutomationDiagnosticRecommendation.created_at >= start,
        AutomationDiagnosticRecommendation.created_at < end,
    ]
    if rule_ids:
        reco_filters.append(AutomationDiagnosticRecommendation.rule_id.in_(rule_ids))
    recommendations_total = int(
        db.scalar(select(func.count()).select_from(AutomationDiagnosticRecommendation).where(*reco_filters)) or 0
    )
    reco_status_rows = db.execute(
        select(AutomationDiagnosticRecommendation.status, func.count())
        .where(*reco_filters)
        .group_by(AutomationDiagnosticRecommendation.status)
    ).all()
    recommendations_by_status = {str(s): int(c) for s, c in reco_status_rows}

    # 最近诊断（供总览快速下钻）
    recent_rows = db.execute(
        select(AutomationDiagnostic)
        .where(*diag_filters)
        .order_by(AutomationDiagnostic.created_at.desc())
        .limit(10)
    ).scalars().all()

    return {
        "brand_id": str(brand_id),
        "window": {"start": _iso(start), "end": _iso(end), "timezone_offset_minutes": offset},
        "diagnostics": {
            "total": diagnostics_total,
            "rules_diagnosed": rules_diagnosed,
            "by_conclusion_status": by_conclusion,
            "by_severity": by_severity,
            "by_type": by_type,
            "conclusion_labels": CONCLUSION_LABELS,
            "type_labels": DIAGNOSIS_TYPE_LABELS,
        },
        "recommendations": {
            "total": recommendations_total,
            "by_status": recommendations_by_status,
            "status_labels": RECOMMENDATION_STATUS_LABELS,
        },
        "recent_diagnostics": [
            _serialize_diagnostic(row, offset) for row in recent_rows
        ],
        "notes": [
            "总览只读已持久化的诊断与建议记录，不触发任何写入",
            "统计窗口按诊断记录创建时间过滤；诊断结论本身携带当时的统计窗口与证据快照",
        ],
    }


def rules(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    timezone_offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """规则维度诊断列表：每个规则的最新诊断结论与待审核建议数。"""
    _resolve_brand(auth, brand_id)
    if page < 1:
        _raise(422, "INVALID_PAGE", "页码必须大于等于 1")
    if page_size < 1 or page_size > 100:
        _raise(422, "INVALID_PAGE_SIZE", "每页数量必须在 1 ~ 100 之间")
    start, end, offset = resolve_diagnosis_window(
        date_from, date_to, timezone_offset_minutes, None
    )
    rule_ids = _parse_rule_ids(rule_ids_raw)

    rule_stmt = select(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == brand_id)
    if rule_ids:
        rule_stmt = rule_stmt.where(GrowthAutomationRule.id.in_(rule_ids))
    all_rules = list(db.scalars(rule_stmt.order_by(GrowthAutomationRule.created_at.asc())).all())
    total = len(all_rules)
    page_rules = all_rules[(page - 1) * page_size : (page - 1) * page_size + page_size]
    if not page_rules:
        return {"items": [], "total": total, "page": page, "page_size": page_size,
                "window": {"start": _iso(start), "end": _iso(end)}}

    rule_ids_list = [rule.id for rule in page_rules]
    diag_rows = db.execute(
        select(AutomationDiagnostic)
        .where(
            AutomationDiagnostic.brand_id == brand_id,
            AutomationDiagnostic.rule_id.in_(rule_ids_list),
            AutomationDiagnostic.created_at >= start,
            AutomationDiagnostic.created_at < end,
        )
        .order_by(AutomationDiagnostic.rule_id.asc(), AutomationDiagnostic.created_at.desc())
    ).scalars().all()
    reco_rows = db.execute(
        select(AutomationDiagnosticRecommendation)
        .where(
            AutomationDiagnosticRecommendation.brand_id == brand_id,
            AutomationDiagnosticRecommendation.rule_id.in_(rule_ids_list),
        )
    ).scalars().all()

    # 每个规则按诊断类型保留最新一条
    latest_by_rule: dict[str, dict[str, AutomationDiagnostic]] = {}
    for row in diag_rows:
        rid = str(row.rule_id)
        by_type = latest_by_rule.setdefault(rid, {})
        if row.diagnosis_type not in by_type:
            by_type[row.diagnosis_type] = row
    reco_by_rule: dict[str, dict[str, Any]] = {}
    for row in reco_rows:
        rid = str(row.rule_id)
        agg = reco_by_rule.setdefault(rid, {"total": 0, "pending": 0})
        agg["total"] += 1
        if row.status == "pending_review":
            agg["pending"] += 1

    items: list[dict[str, Any]] = []
    for rule in page_rules:
        rid = str(rule.id)
        by_type = latest_by_rule.get(rid, {})
        latest_overall = None
        for t in ("execution_reliability", "task_performance", "business_linkage", "data_quality"):
            if t in by_type:
                latest_overall = by_type[t]
                break
        items.append(
            {
                "rule_id": rid,
                "rule_name": rule.name,
                "current_version": int(rule.current_version or 0),
                "status": str(rule.status or ""),
                "diagnostics_count": len(by_type),
                "latest_conclusion_status": latest_overall.conclusion_status if latest_overall else None,
                "latest_conclusion_status_label": (
                    CONCLUSION_LABELS.get(latest_overall.conclusion_status)
                    if latest_overall else None
                ),
                "latest_severity": latest_overall.severity if latest_overall else None,
                "latest_diagnosed_at": _iso(latest_overall.created_at) if latest_overall else None,
                "latest_by_type": {
                    t: {
                        "id": str(by_type[t].id),
                        "conclusion_status": by_type[t].conclusion_status,
                        "conclusion_status_label": CONCLUSION_LABELS.get(
                            by_type[t].conclusion_status
                        ),
                        "severity": by_type[t].severity,
                        "conclusion": by_type[t].conclusion,
                        "data_sufficiency": by_type[t].data_sufficiency,
                        "created_at": _iso(by_type[t].created_at),
                    }
                    for t in ("execution_reliability", "task_performance", "business_linkage", "data_quality")
                    if t in by_type
                },
                "recommendations": reco_by_rule.get(rid, {"total": 0, "pending": 0}),
            }
        )

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "window": {"start": _iso(start), "end": _iso(end), "timezone_offset_minutes": offset},
    }


def rule_detail(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    timezone_offset_minutes: int = 480,
    diagnosis_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """单个规则的诊断历史（含每条诊断的优化建议），分页。"""
    _resolve_brand(auth, brand_id)
    rule = db.get(GrowthAutomationRule, rule_id)
    if rule is None:
        _raise(404, "RULE_NOT_FOUND", "规则不存在")
    if rule.brand_id != brand_id:
        _raise(403, "BRAND_FORBIDDEN", "规则不属于该品牌")
    if page < 1:
        _raise(422, "INVALID_PAGE", "页码必须大于等于 1")
    if page_size < 1 or page_size > 100:
        _raise(422, "INVALID_PAGE_SIZE", "每页数量必须在 1 ~ 100 之间")
    start, end, offset = resolve_diagnosis_window(
        date_from, date_to, timezone_offset_minutes, None
    )
    if diagnosis_type not in (None,) + tuple(
        ("execution_reliability", "task_performance", "business_linkage", "data_quality")
    ):
        _raise(422, "INVALID_DIAGNOSIS_TYPE", "诊断类型非法")

    filters = [
        AutomationDiagnostic.brand_id == brand_id,
        AutomationDiagnostic.rule_id == rule_id,
        AutomationDiagnostic.created_at >= start,
        AutomationDiagnostic.created_at < end,
    ]
    if diagnosis_type:
        filters.append(AutomationDiagnostic.diagnosis_type == diagnosis_type)
    total = int(db.scalar(select(func.count()).select_from(AutomationDiagnostic).where(*filters)) or 0)
    rows = db.execute(
        select(AutomationDiagnostic)
        .where(*filters)
        .order_by(AutomationDiagnostic.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    diag_ids = [row.id for row in rows]
    reco_rows = (
        db.execute(
            select(AutomationDiagnosticRecommendation)
            .where(AutomationDiagnosticRecommendation.diagnostic_id.in_(diag_ids))
            .order_by(AutomationDiagnosticRecommendation.created_at.asc())
        ).scalars().all()
        if diag_ids else []
    )
    reco_by_diag: dict[str, list[dict[str, Any]]] = {}
    for row in reco_rows:
        item = _serialize_recommendation(row, offset)
        item["rule_name"] = rule.name
        reco_by_diag.setdefault(str(row.diagnostic_id), []).append(item)

    items = [
        {
            **_serialize_diagnostic(row, offset),
            "recommendations": reco_by_diag.get(str(row.id), []),
        }
        for row in rows
    ]
    return {
        "rule_id": str(rule_id),
        "rule_name": rule.name,
        "current_version": int(rule.current_version or 0),
        "status": str(rule.status or ""),
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "window": {"start": _iso(start), "end": _iso(end), "timezone_offset_minutes": offset},
        "diagnosis_type_labels": DIAGNOSIS_TYPE_LABELS,
        "conclusion_labels": CONCLUSION_LABELS,
    }


def recommendations(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    timezone_offset_minutes: int = 480,
    rule_ids_raw: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """建议列表（分页，支持规则与状态筛选）。"""
    _resolve_brand(auth, brand_id)
    if page < 1:
        _raise(422, "INVALID_PAGE", "页码必须大于等于 1")
    if page_size < 1 or page_size > 100:
        _raise(422, "INVALID_PAGE_SIZE", "每页数量必须在 1 ~ 100 之间")
    start, end, offset = resolve_diagnosis_window(
        date_from, date_to, timezone_offset_minutes, None
    )
    rule_ids = _parse_rule_ids(rule_ids_raw)
    if status not in (None,) + tuple(
        ("pending_review", "accepted", "rejected", "implemented", "dismissed")
    ):
        _raise(422, "INVALID_RECOMMENDATION_STATUS", "建议状态非法")

    filters = [
        AutomationDiagnosticRecommendation.brand_id == brand_id,
        AutomationDiagnosticRecommendation.created_at >= start,
        AutomationDiagnosticRecommendation.created_at < end,
    ]
    if rule_ids:
        filters.append(AutomationDiagnosticRecommendation.rule_id.in_(rule_ids))
    if status:
        filters.append(AutomationDiagnosticRecommendation.status == status)

    total = int(
        db.scalar(select(func.count()).select_from(AutomationDiagnosticRecommendation).where(*filters)) or 0
    )
    rows = db.execute(
        select(AutomationDiagnosticRecommendation)
        .where(*filters)
        .order_by(AutomationDiagnosticRecommendation.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    # 规则名称
    rule_cache: dict[str, str | None] = {}
    rule_ids_needed = {row.rule_id for row in rows}
    for rid in rule_ids_needed:
        rule = db.get(GrowthAutomationRule, rid)
        rule_cache[str(rid)] = rule.name if rule else "(已删除规则)"

    items = []
    for row in rows:
        item = _serialize_recommendation(row, offset)
        item["rule_name"] = rule_cache.get(str(row.rule_id))
        items.append(item)

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "window": {"start": _iso(start), "end": _iso(end), "timezone_offset_minutes": offset},
        "status_labels": RECOMMENDATION_STATUS_LABELS,
        "action_labels": ACTION_LABELS,
    }


def recommendation_detail(
    db: Session,
    auth: Any,
    recommendation_id: uuid.UUID,
) -> dict[str, Any]:
    """建议详情（含证据、影响、措施、原因、风险、审核历史）。"""
    row = db.get(AutomationDiagnosticRecommendation, recommendation_id)
    if row is None:
        _raise(404, "RECOMMENDATION_NOT_FOUND", "建议不存在")
    _resolve_brand(auth, row.brand_id)

    rule = db.get(GrowthAutomationRule, row.rule_id)
    diagnostic = db.get(AutomationDiagnostic, row.diagnostic_id)

    reviews = db.scalars(
        select(AutomationDiagnosticRecommendationReview)
        .where(
            AutomationDiagnosticRecommendationReview.recommendation_id == recommendation_id
        )
        .order_by(AutomationDiagnosticRecommendationReview.created_at.asc())
    ).all()

    item = _serialize_recommendation(row, 480)
    item["rule_name"] = rule.name if rule else "(已删除规则)"
    item["diagnostic"] = (
        _serialize_diagnostic(diagnostic, diagnostic.offset_minutes or 480)
        if diagnostic else None
    )
    item["reviews"] = [
        {
            "id": str(r.id),
            "from_status": r.from_status,
            "to_status": r.to_status,
            "to_status_label": RECOMMENDATION_STATUS_LABELS.get(r.to_status, r.to_status),
            "actor": r.actor,
            "note": r.note,
            "payload": r.payload,
            "created_at": _iso(r.created_at),
        }
        for r in reviews
    ]
    item["action_labels"] = ACTION_LABELS
    item["status_labels"] = RECOMMENDATION_STATUS_LABELS
    return item
