"""P4-M21 自动化规则效果诊断与优化建议 API 路由。

前缀：/api/v1/growth-automation/diagnostics
RBAC：
- 读接口（GET）：content.view（只读角色可用）；
- 触发诊断（POST /rules/{id}/diagnose）：content.edit；
- 建议审核（POST /recommendations/{id}/review）：accept/reject/dismiss/reopen 需
  content.edit，implement（标记已实施）需 content.publish（人工已执行规则调整）。
品牌隔离：AuthContext.can_access_brand，跨品牌查询与操作一律 403。
边界：
- GET 只读已持久化结果，绝不触发写入；
- 诊断幂等：同一 (rule_id, rule_version, diagnosis_type, window_start, window_end)
  重复诊断返回既有记录，历史诊断不覆盖；
- 诊断与建议绝不修改 M17/M18 规则配置或状态；人工接受建议不代表自动修改规则。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.automation_diagnostics import diagnose, queries, reviews
from app.growth_execution.service import ApiException

router = APIRouter(
    prefix="/api/v1/growth-automation/diagnostics",
    tags=["P4-M21 自动化规则效果诊断与优化建议"],
)

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
ADMIN = [Depends(require_permission("content.publish"))]


def _actor(auth: AuthContext) -> str:
    if auth.user_id:
        return f"user:{auth.user_id}"
    if auth.api_key_id:
        return f"apikey:{auth.api_key_id}"
    return "system"


def _raise(status: int, code: str, message: str) -> None:
    raise ApiException(status, code, message)


def _resolve_brand(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def _validate_rule_ids(raw: str | None) -> None:
    if not raw:
        return
    for chunk in str(raw).split(","):
        text = chunk.strip()
        if not text:
            continue
        try:
            uuid.UUID(text)
        except ValueError:
            _raise(422, "INVALID_RULE_ID", f"规则 ID 非法：{text}")


# ============================================================
# 只读查询（GET 无写入副作用）
# ============================================================


@router.get("/overview", dependencies=VIEW)
def diagnostics_overview(
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    rule_ids: str | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """诊断与建议总览（只读已持久化结果）。"""
    _resolve_brand(db, auth, brand_id)
    _validate_rule_ids(rule_ids)
    return queries.overview(
        db, auth, brand_id, date_from, date_to, timezone_offset_minutes, rule_ids
    )


@router.get("/rules", dependencies=VIEW)
def diagnostics_rules(
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    rule_ids: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """规则维度诊断列表（每个规则的最新诊断结论）。"""
    _resolve_brand(db, auth, brand_id)
    _validate_rule_ids(rule_ids)
    return queries.rules(
        db, auth, brand_id, date_from, date_to, timezone_offset_minutes,
        rule_ids, page, page_size,
    )


@router.get("/rules/{rule_id}", dependencies=VIEW)
def diagnostics_rule_detail(
    rule_id: uuid.UUID,
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    diagnosis_type: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """单个规则的诊断历史（含每条诊断的建议）。"""
    _resolve_brand(db, auth, brand_id)
    return queries.rule_detail(
        db, auth, brand_id, rule_id, date_from, date_to, timezone_offset_minutes,
        diagnosis_type, page, page_size,
    )


@router.get("/recommendations", dependencies=VIEW)
def diagnostics_recommendations(
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    rule_ids: str | None = Query(None),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """建议列表（分页，支持规则与状态筛选）。"""
    _resolve_brand(db, auth, brand_id)
    _validate_rule_ids(rule_ids)
    return queries.recommendations(
        db, auth, brand_id, date_from, date_to, timezone_offset_minutes,
        rule_ids, status, page, page_size,
    )


@router.get("/recommendations/{recommendation_id}", dependencies=VIEW)
def diagnostics_recommendation_detail(
    recommendation_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """建议详情（含证据链与审核历史）。"""
    return queries.recommendation_detail(db, auth, recommendation_id)


# ============================================================
# 建议审核（人工操作，不自动修改规则）
# ============================================================


@router.post("/recommendations/{recommendation_id}/review", dependencies=EDIT)
def review_recommendation(
    recommendation_id: uuid.UUID,
    action: str = Query(...),
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """人工审核建议：accept / reject / dismiss / reopen 需 content.edit。

    implement（标记已实施）需 content.publish：实施必须由具备发布权限的人工
    完成并通过 M17/M18 生命周期，本接口只记录操作人与对应规则版本。
    """
    if action == "implement":
        # 动态权限：implement 需要 content.publish
        if not auth.has_any_permission(["content.publish"]) and not auth.is_super_admin:
            _raise(403, "FORBIDDEN", "标记已实施需要 content.publish 权限（人工已执行规则调整）")
    p = payload or {}
    note = p.get("note", "")
    extra = p.get("payload", {}) if isinstance(p.get("payload"), dict) else {}
    rec = reviews.review_recommendation(
        db, auth, recommendation_id, action, note=note, payload=extra, actor=_actor(auth)
    )
    db.commit()
    db.refresh(rec)
    detail = queries.recommendation_detail(db, auth, recommendation_id)
    return detail


# ============================================================
# 触发诊断（写诊断记录，幂等；不修改规则）
# ============================================================


@router.post("/rules/{rule_id}/diagnose", dependencies=EDIT)
def diagnose_rule(
    rule_id: uuid.UUID,
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    window_days: int | None = Query(None),
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """触发一次规则效果诊断（幂等；同一窗口/版本重复诊断返回既有记录）。

    只读 M17-M20 数据生成诊断记录与建议，绝不修改规则配置或状态；
    阈值可通过 body 的 `thresholds` 覆盖（仅接受已知阈值键）。
    """
    _resolve_brand(db, auth, brand_id)
    p = payload or {}
    thresholds_override = p.get("thresholds") if isinstance(p.get("thresholds"), dict) else None
    result = diagnose.run_rule_diagnosis(
        db, auth, brand_id, rule_id,
        date_from=date_from,
        date_to=date_to,
        timezone_offset_minutes=timezone_offset_minutes,
        window_days=window_days,
        thresholds_override=thresholds_override,
        created_by=_actor(auth),
    )
    db.commit()
    return result
