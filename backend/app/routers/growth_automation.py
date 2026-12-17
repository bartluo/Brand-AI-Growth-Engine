"""P4-M17 增长执行自动化 API 路由。

前缀：/api/v1/growth-automation
RBAC：读取 content.view / 编辑 content.edit / 全局暂停 content.publish
品牌隔离：AuthContext.can_access_brand
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.growth_automation import (
    actions,
    analytics,
    matching,
    outbox,
    release,
    risk,
    rulespec,
    schemas,
    simulation,
)
from app.growth_execution.service import ApiException
from app.models import (
    GrowthAutomationEvent,
    GrowthAutomationPause,
    GrowthAutomationRun,
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
)

router = APIRouter(prefix="/api/v1/growth-automation", tags=["P4-M17 增长执行自动化"])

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


# ============================================================
# 规则管理
# ============================================================

@router.post("/rules", status_code=201, dependencies=EDIT)
def create_rule(
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    payload: dict[str, Any] | None = None,
):
    return schemas.create_rule(db, auth, payload or {})


@router.get("/rules", dependencies=VIEW)
def list_rules(
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return {"items": schemas.list_rules(db, auth, _resolve_brand(db, auth, brand_id), status)}


@router.get("/rules/{rule_id}", dependencies=VIEW)
def rule_detail(
    rule_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return schemas.rule_detail(db, auth, rule_id)


@router.patch("/rules/{rule_id}", dependencies=EDIT)
def update_rule(
    rule_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return schemas.update_rule(db, auth, rule_id, payload or {})


@router.get("/rules/{rule_id}/versions", dependencies=VIEW)
def rule_versions(
    rule_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    from sqlalchemy import select as sa_select

    from app.models import GrowthAutomationRule
    rule = db.get(GrowthAutomationRule, rule_id)
    if rule is None:
        _raise(404, "RULE_NOT_FOUND", "规则不存在")
    _resolve_brand(db, auth, rule.brand_id)
    rows = db.scalars(
        sa_select(GrowthAutomationRuleVersion)
        .where(GrowthAutomationRuleVersion.rule_id == rule_id)
        .order_by(GrowthAutomationRuleVersion.version.asc())
    ).all()
    return [
        {
            "version": r.version,
            "snapshot": r.snapshot,
            "created_by": r.created_by,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


# ============================================================
# P4-M18 规则只读仿真与安全发布
# ============================================================

@router.post("/rules/{rule_id}/simulate", status_code=201, dependencies=EDIT)
def simulate_rule(
    rule_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """执行规则只读仿真（不产生任何真实业务副作用）。"""
    return simulation.run_simulation(db, auth, rule_id, payload or {})


@router.get("/simulations", dependencies=VIEW)
def list_simulations(
    brand_id: uuid.UUID = Query(...),
    rule_id: uuid.UUID | None = Query(None),
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return {
        "items": simulation.list_simulations(
            db, auth, _resolve_brand(db, auth, brand_id), rule_id, status, limit
        )
    }


@router.get("/simulations/{simulation_id}", dependencies=VIEW)
def simulation_detail(
    simulation_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return simulation.get_simulation(db, auth, simulation_id)


@router.get("/rules/{rule_id}/risk-check", dependencies=VIEW)
def rule_risk_check(
    rule_id: uuid.UUID,
    rule_version: int | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    rule = simulation.load_rule(db, auth, rule_id)
    version, snapshot = simulation.load_version_snapshot(db, rule, rule_version)
    pause = rulespec.pause_flags(db, rule.brand_id, rule.id)
    result = risk.check_rule(db, rule, snapshot, pause=pause)
    result["rule_version"] = version
    return result


@router.post("/rules/{rule_id}/validate-release", dependencies=ADMIN)
def validate_release(
    rule_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """发布前校验：返回是否满足发布条件与阻塞原因。"""
    return release.evaluate_release(db, auth, rule_id)


@router.post("/rules/{rule_id}/publish", dependencies=ADMIN)
def publish_rule(
    rule_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """人工授权发布规则（必须提供有效仿真凭据与授权说明）。"""
    return release.publish_rule(db, auth, rule_id, payload or {})


@router.get("/rules/{rule_id}/release-history", dependencies=VIEW)
def release_history(
    rule_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return {"items": release.list_releases(db, auth, rule_id)}


# ============================================================
# 事件查询
# ============================================================

@router.get("/events", dependencies=VIEW)
def list_events(
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    from sqlalchemy import func, select
    _resolve_brand(db, auth, brand_id)
    stmt = select(GrowthAutomationEvent).where(GrowthAutomationEvent.brand_id == brand_id)
    if status:
        stmt = stmt.where(GrowthAutomationEvent.status == status)
    total = db.scalar(
        select(func.count())
        .select_from(GrowthAutomationEvent)
        .where(GrowthAutomationEvent.brand_id == brand_id)
    ) or 0
    rows = db.scalars(
        stmt.offset((page - 1) * page_size).limit(page_size).order_by(GrowthAutomationEvent.created_at.desc())
    ).all()
    return {
        "items": [
            {
                "id": str(r.id),
                "event_type": r.event_type,
                "brand_id": str(r.brand_id),
                "object_type": r.object_type,
                "object_id": str(r.object_id),
                "status": r.status,
                "retry_count": r.retry_count,
                "dedup_key": r.dedup_key,
                "occurred_at": r.occurred_at.isoformat() if r.occurred_at else None,
                "processed_at": r.processed_at.isoformat() if r.processed_at else None,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


# ============================================================
# 运行实例
# ============================================================

@router.get("/runs", dependencies=VIEW)
def list_runs(
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return schemas.list_runs(db, auth, _resolve_brand(db, auth, brand_id), status, page, page_size)


@router.get("/runs/{run_id}", dependencies=VIEW)
def run_detail(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return schemas.run_detail(db, auth, run_id)


@router.post("/runs/{run_id}/retry", dependencies=EDIT)
def retry_run(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """人工授权重试 failed / manual_review 实例（保留完整历史）。"""
    from app.growth_automation import dispatcher

    run = db.get(GrowthAutomationRun, run_id)
    if run is None:
        _raise(404, "RUN_NOT_FOUND", "运行实例不存在")
    _resolve_brand(db, auth, run.brand_id)
    try:
        return dispatcher.manual_retry(
            db, run_id, _actor(auth), "人工重执行（明确授权）"
        )
    except Exception as exc:
        _raise(409, "INVALID_RUN_STATUS", str(exc))


@router.post("/runs/{run_id}/cancel", dependencies=EDIT)
def cancel_run(
    run_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """取消运行实例。"""
    from app.growth_automation import dispatcher
    from app.growth_automation.state import InvalidTransition

    run = db.get(GrowthAutomationRun, run_id)
    if run is None:
        _raise(404, "RUN_NOT_FOUND", "运行实例不存在")
    _resolve_brand(db, auth, run.brand_id)

    actor = _actor(auth)
    reason = (payload or {}).get("reason", "")
    try:
        dispatcher.transition(
            db, run, "cancelled", action="cancel",
            actor=actor, note=reason,
        )
        run.finished_at = datetime.now(timezone.utc)
    except InvalidTransition as exc:
        db.rollback()
        _raise(409, "INVALID_RUN_STATUS", str(exc))
    db.commit()
    db.refresh(run)
    return schemas.serialize_run(run)


@router.post("/runs/{run_id}/manual-review", dependencies=ADMIN)
def assign_manual_review(
    run_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """人工接管：将运行实例标记为 manual_review（状态机校验 + 审计历史）。"""
    from app.growth_automation import dispatcher

    run = db.get(GrowthAutomationRun, run_id)
    if run is None:
        _raise(404, "RUN_NOT_FOUND", "运行实例不存在")
    _resolve_brand(db, auth, run.brand_id)

    actor = _actor(auth)
    run.manual_review_reason = (payload or {}).get("reason", "人工接管")
    run.manual_review_by = actor
    run.manual_review_at = datetime.now(timezone.utc)
    try:
        dispatcher.transition(
            db, run, "manual_review", action="manual_review",
            actor=actor, note=run.manual_review_reason,
        )
    except Exception as exc:
        db.rollback()
        _raise(409, "INVALID_RUN_STATUS", str(exc))
    db.commit()
    db.refresh(run)
    return schemas.serialize_run(run)


# ============================================================
# 依赖关系
# ============================================================

@router.post("/dependencies", status_code=201, dependencies=EDIT)
def add_dependency(
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """添加依赖关系（跨品牌拒绝由业务层保证）。"""
    from app.models import GrowthAutomationRun

    p = payload or {}
    run_id = uuid.UUID(str(p["run_id"]))
    depends_on_run_id = uuid.UUID(str(p["depends_on_run_id"]))
    run = db.get(GrowthAutomationRun, run_id)
    dep_run = db.get(GrowthAutomationRun, depends_on_run_id)
    if run is None:
        _raise(404, "RUN_NOT_FOUND", "运行实例不存在")
    if dep_run is None:
        _raise(404, "DEPENDENCY_TARGET_NOT_FOUND", "依赖目标不存在")
    if run.brand_id != dep_run.brand_id:
        _raise(403, "CROSS_BRAND_DEPENDENCY", "不允许跨品牌依赖")
    _resolve_brand(db, auth, run.brand_id)

    actions.add_dependency(
        db,
        run_id,
        depends_on_run_id,
        run.brand_id,
        p.get("dependency_type", "all_completed"),
    )
    return {"run_id": str(run_id), "depends_on_run_id": str(depends_on_run_id)}


@router.get("/dependencies", dependencies=VIEW)
def list_dependencies(
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return {"items": actions.list_dependencies(db, _resolve_brand(db, auth, brand_id))}


# ============================================================
# 暂停控制（全局/品牌/规则级）
# ============================================================

@router.get("/pauses", dependencies=VIEW)
def list_pauses(
    brand_id: uuid.UUID | None = Query(None),
    scope: str | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    from sqlalchemy import select
    stmt = select(GrowthAutomationPause)
    if brand_id:
        _resolve_brand(db, auth, brand_id)
        stmt = stmt.where(GrowthAutomationPause.brand_id == brand_id)
    if scope:
        stmt = stmt.where(GrowthAutomationPause.scope == scope)
    rows = db.scalars(stmt.order_by(GrowthAutomationPause.created_at.desc())).all()
    return {
        "items": [
            {
                "id": str(r.id),
                "scope": r.scope,
                "scope_id": str(r.scope_id) if r.scope_id else None,
                "brand_id": str(r.brand_id) if r.brand_id else None,
                "reason": r.reason,
                "paused_by": r.paused_by,
                "paused_at": r.paused_at.isoformat() if r.paused_at else None,
                "resumed_by": r.resumed_by,
                "resumed_at": r.resumed_at.isoformat() if r.resumed_at else None,
                "active": r.resumed_at is None,
            }
            for r in rows
        ],
    }


@router.post("/pauses", status_code=201, dependencies=ADMIN)
def create_pause(
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """创建暂停控制（全局需 content.publish 权限）。"""
    p = payload or {}
    scope = p.get("scope", "global")
    if scope not in ("global", "brand", "rule"):
        _raise(422, "INVALID_PAUSE_SCOPE", f"无效暂停范围：{scope}")

    brand_id = None
    scope_id = None
    if scope == "brand":
        brand_id = uuid.UUID(str(p["brand_id"]))
        _resolve_brand(db, auth, brand_id)
        scope_id = brand_id
    elif scope == "rule":
        rule_id = uuid.UUID(str(p["rule_id"]))
        rule = db.get(GrowthAutomationRule, rule_id)
        if rule is None:
            _raise(404, "RULE_NOT_FOUND", "规则不存在")
        _resolve_brand(db, auth, rule.brand_id)
        brand_id = rule.brand_id
        scope_id = rule_id

    # 检查是否已有活跃暂停（幂等）
    from sqlalchemy import select
    existing = db.scalar(
        select(GrowthAutomationPause).where(
            GrowthAutomationPause.scope == scope,
            GrowthAutomationPause.scope_id == scope_id,
            GrowthAutomationPause.resumed_at.is_(None),
        )
    )
    if existing is not None:
        return {"id": str(existing.id), "message": "该范围已有活跃暂停"}

    row = GrowthAutomationPause(
        scope=scope,
        scope_id=scope_id,
        brand_id=brand_id,
        reason=p.get("reason", ""),
        paused_by=_actor(auth),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": str(row.id), "message": "暂停已创建"}


@router.post("/pauses/{pause_id}/resume", dependencies=ADMIN)
def resume_pause(
    pause_id: uuid.UUID,
    payload: dict[str, Any] | None = None,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """恢复暂停控制。"""
    from datetime import datetime, timezone
    from app.models import GrowthAutomationPause as PauseModel

    row = db.get(PauseModel, pause_id)
    if row is None:
        _raise(404, "PAUSE_NOT_FOUND", "暂停记录不存在")
    if row.resumed_at is not None:
        _raise(409, "PAUSE_ALREADY_RESUMED", "该暂停已恢复")
    if row.brand_id:
        _resolve_brand(db, auth, row.brand_id)

    actor = _actor(auth)
    row.resumed_by = actor
    row.resumed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return {"id": str(row.id), "resumed_by": actor}


# ============================================================
# 总览
# ============================================================

@router.get("/overview", dependencies=VIEW)
def overview(
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """总览：品牌下规则/运行实例/事件/暂停的真实统计。"""
    from datetime import datetime, timezone

    from sqlalchemy import func, select

    _resolve_brand(db, auth, brand_id)

    def _count(model, *conditions) -> int:
        return db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0

    rule_count = _count(GrowthAutomationRule, GrowthAutomationRule.brand_id == brand_id)
    active_rules = _count(
        GrowthAutomationRule,
        GrowthAutomationRule.brand_id == brand_id,
        GrowthAutomationRule.status == "active",
    )
    run_status_counts = {
        status: _count(
            GrowthAutomationRun,
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.status == status,
        )
        for status in schemas.RUN_STATUSES
    }
    event_status_counts = {
        status: _count(
            GrowthAutomationEvent,
            GrowthAutomationEvent.brand_id == brand_id,
            GrowthAutomationEvent.status == status,
        )
        for status in schemas.EVENT_STATUSES
    }
    global_pause = db.scalar(
        select(GrowthAutomationPause)
        .where(
            GrowthAutomationPause.scope == "global",
            GrowthAutomationPause.scope_id.is_(None),
            GrowthAutomationPause.resumed_at.is_(None),
        )
    )
    brand_pause = db.scalar(
        select(GrowthAutomationPause).where(
            GrowthAutomationPause.scope == "brand",
            GrowthAutomationPause.brand_id == brand_id,
            GrowthAutomationPause.resumed_at.is_(None),
        )
    )
    return {
        "brand_id": str(brand_id),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "rule_count": rule_count,
        "active_rules": active_rules,
        "paused_rules": _count(
            GrowthAutomationRule,
            GrowthAutomationRule.brand_id == brand_id,
            GrowthAutomationRule.status == "paused",
        ),
        "pending_runs": run_status_counts["pending"],
        "failed_runs": run_status_counts["failed"],
        "manual_review_runs": run_status_counts["manual_review"],
        "succeeded_runs": run_status_counts["succeeded"],
        "pending_events": event_status_counts["pending"],
        "failed_events": event_status_counts["failed"],
        "run_status_counts": run_status_counts,
        "event_status_counts": event_status_counts,
        "global_paused": global_pause is not None,
        "global_pause": {
            "id": str(global_pause.id),
            "reason": global_pause.reason,
            "paused_by": global_pause.paused_by,
            "paused_at": global_pause.paused_at.isoformat() if global_pause.paused_at else None,
        }
        if global_pause is not None
        else None,
        "brand_paused": brand_pause is not None,
        "labels": schemas.LABELS,
        "notes": [
            "自动化只执行白名单动作：创建执行任务、按模板拆解、依赖检查、提醒负责人、转人工。",
            "不会自动投放广告、不会扣款、不会修改预算、不会自动批准决策或内容。",
            "全局暂停开启后所有品牌的所有规则停止触发。",
        ],
    }


# ============================================================
# P4-M19 自动化运行观测与运营分析（只读统计）
# ============================================================

@router.get("/analytics/overview", dependencies=VIEW)
def analytics_overview(
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None, description="统计起始时间（ISO8601，含）"),
    date_to: datetime | None = Query(None, description="统计结束时间（ISO8601，不含）"),
    timezone_offset_minutes: int = Query(480, description="业务时区相对 UTC 的偏移（分钟）"),
    rule_ids: str | None = Query(None, description="逗号分隔的规则 ID 过滤"),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return analytics.overview(
        db, auth, brand_id, date_from, date_to, timezone_offset_minutes, rule_ids
    )


@router.get("/analytics/rules", dependencies=VIEW)
def analytics_rules(
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    rule_ids: str | None = Query(None),
    status: str | None = Query(None, description="按规则当前生命周期状态过滤"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return analytics.rule_effect(
        db, auth, brand_id, date_from, date_to, timezone_offset_minutes,
        rule_ids, status, page, page_size,
    )


@router.get("/analytics/failures", dependencies=VIEW)
def analytics_failures(
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    rule_ids: str | None = Query(None),
    failure_kind: str | None = Query(None, description="失败类型过滤"),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return analytics.failures(
        db, auth, brand_id, date_from, date_to, timezone_offset_minutes,
        rule_ids, failure_kind,
    )


@router.get("/analytics/task-conversion", dependencies=VIEW)
def analytics_task_conversion(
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
    return analytics.task_conversion(
        db, auth, brand_id, date_from, date_to, timezone_offset_minutes,
        rule_ids, page, page_size,
    )


@router.get("/analytics/trends", dependencies=VIEW)
def analytics_trends(
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    granularity: str = Query("day", description="day / week / month"),
    rule_ids: str | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return analytics.trends(
        db, auth, brand_id, date_from, date_to, timezone_offset_minutes,
        granularity, rule_ids,
    )


@router.get("/analytics/anomalies", dependencies=VIEW)
def analytics_anomalies(
    brand_id: uuid.UUID = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    rule_ids: str | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return analytics.anomalies(
        db, auth, brand_id, date_from, date_to, timezone_offset_minutes, rule_ids
    )


# ============================================================
# P4-M20 自动化转化关联分析（只读统计）
# ============================================================


@router.get("/analytics/conversions/overview", dependencies=VIEW)
def conversion_analytics_overview(
    brand_id: uuid.UUID = Query(...),
    attribution_model: str = Query(..., description="M14 归因模型（必填，不同模型结果禁止混合）"),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    rule_ids: str | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """自动化转化关联总览（只读；关联覆盖率 ≠ 转化率，关联 ≠ 因果）。"""
    from app.automation_conversion import analytics as conv_analytics

    return conv_analytics.overview(
        db, auth, brand_id, attribution_model, date_from, date_to,
        timezone_offset_minutes, rule_ids,
    )


@router.get("/analytics/conversions/rules", dependencies=VIEW)
def conversion_analytics_rules(
    brand_id: uuid.UUID = Query(...),
    attribution_model: str = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    rule_ids: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """规则维度的转化关联表现（只读，分页）。"""
    from app.automation_conversion import analytics as conv_analytics

    return conv_analytics.rules(
        db, auth, brand_id, attribution_model, date_from, date_to,
        timezone_offset_minutes, rule_ids, page, page_size,
    )


@router.get("/analytics/conversions/trends", dependencies=VIEW)
def conversion_analytics_trends(
    brand_id: uuid.UUID = Query(...),
    attribution_model: str = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    granularity: str = Query("day", description="day / week / month"),
    rule_ids: str | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """转化关联趋势（只读，按转化事件时间分桶）。"""
    from app.automation_conversion import analytics as conv_analytics

    return conv_analytics.trends(
        db, auth, brand_id, attribution_model, date_from, date_to,
        timezone_offset_minutes, granularity, rule_ids,
    )


@router.get("/analytics/conversions/evidence", dependencies=VIEW)
def conversion_analytics_evidence(
    brand_id: uuid.UUID = Query(...),
    attribution_model: str = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    rule_ids: str | None = Query(None),
    definition_ids: str | None = Query(None, description="逗号分隔的转化定义 ID 过滤"),
    link_type: str | None = Query(None, description="关联类型过滤"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """关联证据明细（只读，分页；每条含完整证据链与来源）。"""
    from app.automation_conversion import analytics as conv_analytics

    return conv_analytics.evidence(
        db, auth, brand_id, attribution_model, date_from, date_to,
        timezone_offset_minutes, rule_ids, definition_ids, link_type, page, page_size,
    )


@router.get("/analytics/conversions/unattributed", dependencies=VIEW)
def conversion_analytics_unattributed(
    brand_id: uuid.UUID = Query(...),
    attribution_model: str = Query(...),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
    timezone_offset_minutes: int = Query(480),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """不可归因转化记录与原因分布（只读，分页；不猜测归属）。"""
    from app.automation_conversion import analytics as conv_analytics

    return conv_analytics.unattributed(
        db, auth, brand_id, attribution_model, date_from, date_to,
        timezone_offset_minutes, page, page_size,
    )


@router.post("/analytics/conversions/links/build", dependencies=EDIT)
def conversion_links_build(
    brand_id: uuid.UUID = Query(...),
    attribution_model: str | None = Query(
        None, description="可选：限定单一归因模型构建；缺省为所有模型逐个构建"
    ),
    date_from: datetime | None = Query(None, description="运行实例扫描起始时间"),
    date_to: datetime | None = Query(None, description="运行实例扫描结束时间"),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """维护操作（非分析）：服务端校验证据链后幂等构建自动化-转化关联。

    边界：
    - 只有可证明的关联才会写入（证据链不成立一律拒绝，绝不弱关联猜测）；
    - 重复调用幂等（唯一约束 + 存在即跳过）；
    - 跨品牌一律拒绝；
    - 不修改任何自动化运行状态、任务状态或转化记录。
    """
    from app.automation_conversion import service as link_service
    from app.models.tracking import ATTRIBUTION_MODELS

    if attribution_model is not None and attribution_model not in ATTRIBUTION_MODELS:
        _raise(422, "INVALID_ATTRIBUTION_MODEL", f"归因模型非法：{attribution_model}")

    models = [attribution_model] if attribution_model else list(ATTRIBUTION_MODELS)
    results = []
    for model in models:
        result = link_service.build_links_for_brand(
            db, auth, brand_id,
            attribution_model=model,
            date_from=date_from,
            date_to=date_to,
            created_by=_actor(auth),
        )
        results.append({"attribution_model": model, **result})
    db.commit()
    return {
        "brand_id": str(brand_id),
        "models_built": [m for m in models],
        "results": results,
        "notes": [
            "本接口是维护操作：只在证据链成立时建立关联，证据不足一律跳过",
            "幂等：重复调用不会产生重复关联",
            "不修改自动化运行、执行任务或转化记录的任何状态",
        ],
    }
