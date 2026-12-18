"""P4-M22 自动化优化建议实施验证与效果复盘 API 路由。

前缀：/api/v1/growth-automation/diagnostics
RBAC（最小必要权限，不扩大权限）：
- 读接口（GET）：content.view；
- 记录实施（POST /recommendations/{id}/implementations）：content.publish ——
  人工必须已通过原有规则管理与版本发布流程完成规则调整；
- 开始观察 / 生成复盘（POST .../start-review、.../comparisons）：content.edit；
- 人工复盘决策（POST .../reviews）：content.edit。
品牌隔离：AuthContext.can_access_brand，跨品牌查询与操作一律 403。

安全边界（硬约束）：
- 本路由绝不修改规则、触发条件、动作参数，不启用/暂停/禁用规则，不创建规则版本，
  不发布规则，不绕过 M18 仿真，不自动回退，不投放广告、不扣款、不调整预算；
- 人工记录实施完成不代表系统已执行规则变更；复盘恶化也不自动暂停规则；
- GET 无写入副作用；实施与复盘快照均幂等（重复请求返回既有记录）。
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.automation_optimization import comparisons, implementations, queries, review_decisions

router = APIRouter(
    prefix="/api/v1/growth-automation/diagnostics",
    tags=["P4-M22 优化建议实施验证与效果复盘"],
)

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
PUBLISH = [Depends(require_permission("content.publish"))]


def _actor(auth: AuthContext) -> str:
    if auth.user_id:
        return f"user:{auth.user_id}"
    if auth.api_key_id:
        return f"apikey:{auth.api_key_id}"
    return "system"


# ============================================================
# 只读查询（GET 无写入副作用）
# ============================================================


@router.get("/implementations", dependencies=VIEW)
def list_implementations(
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(None),
    rule_ids: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """实施记录列表（分页，支持状态与规则筛选）。"""
    return queries.list_implementations(db, auth, brand_id, status, rule_ids, page, page_size)


@router.get("/implementations/{implementation_id}", dependencies=VIEW)
def get_implementation(
    implementation_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """实施记录详情（含建议、规则版本、复盘快照与人工决策历史）。"""
    row = implementations.load_implementation(db, auth, implementation_id)
    return queries.implementation_detail(db, auth, row)


@router.get("/implementations/{implementation_id}/comparisons", dependencies=VIEW)
def list_implementation_comparisons(
    implementation_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """实施前后效果复盘快照列表（追加历史，只读）。"""
    row = implementations.load_implementation(db, auth, implementation_id)
    return queries.list_comparisons(db, row)


@router.get("/implementations/{implementation_id}/history", dependencies=VIEW)
def get_implementation_history(
    implementation_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """完整实施及复盘历史（按时间升序）。"""
    row = implementations.load_implementation(db, auth, implementation_id)
    return queries.implementation_history(db, row)


# ============================================================
# 写接口（人工操作；不修改规则）
# ============================================================


@router.post("/recommendations/{recommendation_id}/implementations", dependencies=PUBLISH)
def create_implementation(
    recommendation_id: uuid.UUID,
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """记录建议的人工实施（需 content.publish）。

    仅记录人工实施事实与可信版本证据；绝不修改规则。同一建议重复创建返回既有记录
    （幂等）。无可信版本变更证据时实施状态为 pending_verification（待核实）。
    """
    row, created = implementations.create_implementation(
        db, auth, recommendation_id, payload or {}, _actor(auth)
    )
    db.commit()
    db.refresh(row)
    result = queries.implementation_detail(db, auth, row)
    result["created"] = created
    return result


@router.post("/implementations/{implementation_id}/start-review", dependencies=EDIT)
def start_review(
    implementation_id: uuid.UUID,
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """开始实施后观察（需 content.edit）。

    只允许 verified → observing 的人工状态推进；待核实（缺少可信版本证据）的实施
    不允许进入观察。不修改任何规则。
    """
    row = implementations.load_implementation(db, auth, implementation_id)
    p = payload or {}
    note = str(p.get("note", "") or "").strip()
    implementations.advance_status(db, row, "observing")
    row.review_plan = {
        **(row.review_plan or {}),
        "started_review_at": implementations._now().isoformat(),
        "started_review_by": _actor(auth),
        "start_note": note,
    }
    db.commit()
    db.refresh(row)
    return queries.implementation_detail(db, auth, row)


@router.post("/implementations/{implementation_id}/comparisons", dependencies=EDIT)
def create_comparison(
    implementation_id: uuid.UUID,
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """生成实施前后效果复盘快照（需 content.edit；幂等，不覆盖历史）。

    只读 M17-M20 真实数据并按规则版本隔离统计；样本不足返回 insufficient_data，
    无法计算返回 not_computable 并给出原因；结论为客观观察，不是因果结论。
    """
    row = implementations.load_implementation(db, auth, implementation_id)
    p = payload or {}
    thresholds_override = p.get("thresholds") if isinstance(p.get("thresholds"), dict) else None
    snapshot, created = comparisons.build_comparison(
        db,
        row.brand_id,
        row,
        thresholds_override=thresholds_override,
        created_by=_actor(auth),
        window_override={
            key: p[key]
            for key in (
                "baseline_window_start",
                "baseline_window_end",
                "after_window_start",
                "after_window_end",
            )
            if p.get(key)
        }
        or None,
    )
    # 只有已核实的实施才推进到"已有复盘快照"；待核实实施保持原状态（不伪装完成）
    if row.implementation_status in ("verified", "observing"):
        implementations.advance_status(db, row, "reviewed")
    db.commit()
    db.refresh(snapshot)
    db.refresh(row)
    return {
        "created": created,
        "comparison": queries._serialize_comparison(snapshot),
        "implementation_status": row.implementation_status,
        "implementation_status_label": implementations.IMPLEMENTATION_STATUS_LABELS.get(
            row.implementation_status
        ),
    }


@router.post("/implementations/{implementation_id}/reviews", dependencies=EDIT)
def submit_review_decision(
    implementation_id: uuid.UUID,
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """提交人工复盘决策（需 content.edit）。

    decision：keep / observe / rollback / reject；可选 target_status 人工确认客观
    复盘状态。系统只记录决定，**不执行**规则修改或回退；rollback 需人工通过原有
    规则管理与版本发布流程完成。
    """
    row = implementations.load_implementation(db, auth, implementation_id)
    review_decisions.submit_review(db, row, payload or {}, _actor(auth))
    db.commit()
    db.refresh(row)
    return queries.implementation_detail(db, auth, row)
