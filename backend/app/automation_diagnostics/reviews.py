"""P4-M21 优化建议审核生命周期服务。

边界（必须遵守）：
- 人工审核建议不自动修改规则：接受建议不代表系统自动修改规则配置；
- 状态转换必须合法且有历史记录；非法转换一律拒绝；
- 实施建议（implemented）必须记录人工操作人、操作时间与对应规则版本；
- 品牌隔离：跨品牌访问与操作一律拒绝；
- 只读角色无审核权限；审核权限由调用方（API 层）按 RBAC 控制。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.automation_diagnostics import (
    ALLOWED_RECOMMENDATION_TRANSITIONS,
    AutomationDiagnosticRecommendation,
    AutomationDiagnosticRecommendationReview,
)

# 审核动作 → 目标状态
REVIEW_ACTIONS: dict[str, str] = {
    "accept": "accepted",
    "reject": "rejected",
    "dismiss": "dismissed",
    "implement": "implemented",
    "reopen": "pending_review",
}

# 审核动作说明
ACTION_LABELS: dict[str, str] = {
    "accept": "接受建议",
    "reject": "拒绝建议",
    "dismiss": "忽略建议",
    "implement": "标记已实施",
    "reopen": "重新审核",
}


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def _resolve_brand(auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def review_recommendation(
    db: Session,
    auth: Any,
    recommendation_id: uuid.UUID,
    action: str,
    *,
    note: str = "",
    payload: dict[str, Any] | None = None,
    actor: str = "system",
) -> AutomationDiagnosticRecommendation:
    """执行一次建议审核状态转换（校验权限、品牌、合法转换并写入历史）。"""
    if action not in REVIEW_ACTIONS:
        _raise(422, "INVALID_REVIEW_ACTION", f"非法审核动作：{action}，允许：{', '.join(REVIEW_ACTIONS)}")

    rec = db.get(AutomationDiagnosticRecommendation, recommendation_id)
    if rec is None:
        _raise(404, "RECOMMENDATION_NOT_FOUND", "建议不存在")
    _resolve_brand(auth, rec.brand_id)

    to_status = REVIEW_ACTIONS[action]
    if to_status == rec.status:
        _raise(409, "INVALID_TRANSITION", f"建议已处于 {to_status} 状态，无需重复操作")
    allowed = ALLOWED_RECOMMENDATION_TRANSITIONS.get(rec.status, ())
    if to_status not in allowed:
        _raise(
            409,
            "INVALID_TRANSITION",
            f"非法状态转换：{rec.status} → {to_status}（允许：{', '.join(allowed) or '无'}）",
        )

    from_status = rec.status
    rec.status = to_status
    rec.updated_at = datetime.now(timezone.utc)

    extra_payload = dict(payload or {})
    if action == "implement":
        # 实施建议必须记录人工操作人、操作时间与对应规则版本
        extra_payload["implemented_by"] = actor
        extra_payload["implemented_at"] = datetime.now(timezone.utc).isoformat()
        extra_payload["rule_version"] = int(rec.rule_version or 0)

    review_row = AutomationDiagnosticRecommendationReview(
        recommendation_id=rec.id,
        brand_id=rec.brand_id,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        note=note,
        payload=extra_payload,
    )
    db.add(review_row)
    db.flush()
    return rec


def list_reviews(
    db: Session,
    auth: Any,
    recommendation_id: uuid.UUID,
) -> list[AutomationDiagnosticRecommendationReview]:
    """建议审核历史（追加式，只读）。"""
    rec = db.get(AutomationDiagnosticRecommendation, recommendation_id)
    if rec is None:
        _raise(404, "RECOMMENDATION_NOT_FOUND", "建议不存在")
    _resolve_brand(auth, rec.brand_id)
    rows = db.scalars(
        select(AutomationDiagnosticRecommendationReview)
        .where(AutomationDiagnosticRecommendationReview.recommendation_id == recommendation_id)
        .order_by(AutomationDiagnosticRecommendationReview.created_at.asc())
    ).all()
    return list(rows)
