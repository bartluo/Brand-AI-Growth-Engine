"""P4-M22 复盘人工决策状态机与历史（追加式）。

边界（必须遵守）：
- 人工决策只记录"人做了什么决定"，**系统绝不执行**规则修改、规则回退、规则启停
  或发布；`rollback` 只代表人工决定回退，实际回退必须由人通过原有规则管理与版本
  发布流程（含 M18 仿真）人工完成；
- 复盘状态是客观指标观察结果（不是因果结论），人工复核可将 pending_review 调整为
  improved / unchanged / degraded / insufficient_data / not_computable，
  已复核状态可被再次复核（追加历史，不覆盖旧快照）；
- 所有状态变化追加到 `automation_optimization_review_decisions`，不覆盖旧记录；
- 非法状态转换与非法决策拒绝。
"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.automation_optimization import (
    COMPARISON_STATUSES,
    REVIEW_DECISIONS,
    AutomationOptimizationComparison,
    AutomationOptimizationImplementation,
    AutomationOptimizationReviewDecision,
)

DECISION_LABELS: dict[str, str] = {
    "keep": "保留当前调整（人工决定，系统不执行规则变更）",
    "observe": "继续观察（重新设定观察窗口后再复盘）",
    "rollback": "人工决定回退（需通过原有规则管理与版本发布流程人工完成，系统不自动回退）",
    "reject": "不接受本次实施结果",
}

# 复盘状态允许的人工复核目标（客观状态）
ALLOWED_REVIEW_TARGET_STATUSES = set(COMPARISON_STATUSES)


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def submit_review(
    db: Session,
    implementation: AutomationOptimizationImplementation,
    payload: dict[str, Any],
    actor: str,
) -> AutomationOptimizationReviewDecision:
    """提交人工复盘决策（追加历史；绝不修改规则或自动回退）。"""
    decision = payload.get("decision")
    if decision not in REVIEW_DECISIONS:
        _raise(
            422,
            "INVALID_REVIEW_DECISION",
            f"决策必须为以下之一：{', '.join(REVIEW_DECISIONS)}",
        )
    note = str(payload.get("note", "") or "").strip()
    if len(note) < 5:
        _raise(422, "NOTE_REQUIRED", "决策说明不能为空（至少 5 个字符）")

    evidence = payload.get("evidence")
    if evidence is not None and not isinstance(evidence, dict):
        _raise(422, "INVALID_EVIDENCE", "决策证据必须为结构化对象")
    evidence = dict(evidence or {})

    if implementation.implementation_status == "pending_verification":
        _raise(
            409,
            "IMPLEMENTATION_NOT_VERIFIED",
            "实施尚未获得可信版本变更证据（待核实），暂不能复核复盘结论",
        )

    comparison: AutomationOptimizationComparison | None = None
    comparison_id = payload.get("comparison_id")
    if comparison_id is not None:
        try:
            comparison_uuid = uuid.UUID(str(comparison_id))
        except (ValueError, TypeError):
            _raise(422, "INVALID_COMPARISON_ID", "复盘快照 ID 格式非法")
        comparison = db.get(AutomationOptimizationComparison, comparison_uuid)
        if comparison is None or comparison.implementation_id != implementation.id:
            _raise(404, "COMPARISON_NOT_FOUND", "复盘快照不存在或不属于该实施记录")
    else:
        comparison = db.scalar(
            select(AutomationOptimizationComparison)
            .where(AutomationOptimizationComparison.implementation_id == implementation.id)
            .order_by(AutomationOptimizationComparison.created_at.desc())
            .limit(1)
        )

    target_status = payload.get("target_status")
    from_status = comparison.comparison_status if comparison else None
    if target_status is not None:
        if target_status not in ALLOWED_REVIEW_TARGET_STATUSES:
            _raise(
                422,
                "INVALID_COMPARISON_STATUS",
                f"复盘状态必须为以下之一：{', '.join(COMPARISON_STATUSES)}",
            )
        if comparison is None:
            _raise(409, "COMPARISON_MISSING", "尚未生成复盘快照，不能调整复盘状态")
        if target_status == from_status:
            _raise(
                409,
                "NO_STATUS_CHANGE",
                f"复盘状态已为 {target_status}，无需重复调整",
            )
        comparison.comparison_status = target_status
        comparison.conclusion = (
            f"人工复核（{actor}）确认：{target_status}。"
            f"客观观察不等于因果结论，决策：{decision}。"
        )
    to_status = comparison.comparison_status if comparison else implementation.implementation_status

    row = AutomationOptimizationReviewDecision(
        implementation_id=implementation.id,
        comparison_id=comparison.id if comparison else None,
        brand_id=implementation.brand_id,
        from_status=from_status,
        to_status=to_status,
        decision=decision,
        actor=actor,
        note=note,
        evidence=evidence,
    )
    db.add(row)
    db.flush()
    return row
