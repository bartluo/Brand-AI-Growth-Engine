"""P4-M13 SEO/GEO 内容优化任务服务层。

业务闭环：
真实数据机会 → 任务 + 证据快照 → AI/人工建议 → 提交审批 → 批准 →
创建新 ContentVersion（不覆盖旧版本）→ 进入既有审核 → 既有排期/发布 → 效果观察。

硬性约束：
- 状态迁移只在服务端，前端不能直接改状态；
- 证据快照创建后不被后续同步覆盖；
- 批准后才允许创建版本，且创建版本失败不把任务标成完成；
- 重复批准 / 重复创建版本幂等；
- 效果对比只使用已确认真实页面关联，缺失数据不补零，不做因果断言。
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.analytics.url_utils import (
    InvalidUrlError,
    normalize_url,
    page_key_from_path,
    path_key_of_normalized,
)
from app.auth.context import AuthContext
from app.content_factory.pipeline import evaluate_asset
from app.core.exceptions import AppError, NotFoundError
from app.db.session import SessionLocal
from app.growth_automation.outbox import emit_business_event
from app.models import (
    AnalyticsConnection,
    AnalyticsPageMapping,
    Brand,
    BrandFact,
    ContentAsset,
    ContentSchedule,
    ContentVersion,
    PublishingRecord,
    SEOOptimizationTask,
    SEOOptimizationTaskHistory,
    SearchPerformanceDaily,
    WebAnalyticsDaily,
)
from app.seo_optimization import engine, generator

logger = logging.getLogger("seo_optimization.service")

OPEN_STATUSES = (
    "suggested", "pending_review", "approved", "version_created",
    "content_review", "scheduled", "published", "monitoring",
)
EDITABLE_STATUSES = ("suggested", "pending_review", "rejected", "approved")
ACTION_TRANSITIONS: dict[str, dict[str, str]] = {
    "submit": {"suggested": "pending_review", "rejected": "pending_review"},
    "approve": {"pending_review": "approved"},
    "reject": {"pending_review": "rejected"},
    "create_version": {"approved": "version_created"},
    "complete": {"monitoring": "completed", "published": "completed"},
}
DEFAULT_BASELINE_DAYS = 28


class ApiException(AppError):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(code=code, message=message, status_code=status_code)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _actor(auth: AuthContext) -> str:
    if auth.user_id:
        return f"user:{auth.user_id}"
    if auth.api_key_id:
        return f"apikey:{auth.api_key_id}"
    return "anonymous"


def resolve_brand_scope(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> uuid.UUID:
    """公开入口：品牌访问校验（路由层复用）。"""
    return _resolve_brand(db, auth, brand_id)


def default_range(start: date | None, end: date | None) -> tuple[date, date]:
    return _default_range(start, end)


def get_task_or_404(db: Session, auth: AuthContext, task_id: uuid.UUID) -> SEOOptimizationTask:
    return _task_row(db, auth, task_id)


def _resolve_brand(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    if db.get(Brand, brand_id) is None:
        raise ApiException(404, "BRAND_NOT_FOUND", "品牌不存在")
    return brand_id


def _task_row(db: Session, auth: AuthContext, task_id: uuid.UUID) -> SEOOptimizationTask:
    row = db.get(SEOOptimizationTask, task_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("优化任务", str(task_id))
    return row


def _history(
    db: Session,
    task: SEOOptimizationTask,
    *,
    action: str,
    from_status: str | None,
    to_status: str | None,
    actor: str,
    note: str | None = None,
    payload: dict | None = None,
) -> None:
    db.add(SEOOptimizationTaskHistory(
        task_id=task.id,
        brand_id=task.brand_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        note=note,
        payload=payload or {},
    ))


# ============================================================
# 扫描与任务创建
# ============================================================

def _default_range(start: date | None, end: date | None) -> tuple[date, date]:
    today = _now().date()
    finish = end or today
    begin = start or (finish - timedelta(days=int(engine.rule("window_days")) - 1))
    if begin > finish:
        raise ApiException(422, "INVALID_RANGE", "开始日期不能晚于结束日期")
    if finish > today:
        raise ApiException(422, "FUTURE_RANGE", "统计区间不能包含未来日期")
    return begin, finish


def _persist_candidate(
    db: Session,
    *,
    brand_id: uuid.UUID,
    candidate: engine.Candidate,
    actor: str,
) -> SEOOptimizationTask | None:
    asset = db.get(ContentAsset, candidate.content_asset_id)
    if asset is None or asset.brand_id != brand_id:
        # 跨品牌或内容已删除：绝不落任务
        return None
    current = db.scalar(
        select(ContentVersion).where(
            ContentVersion.asset_id == asset.id,
            ContentVersion.version == asset.current_version,
        )
    )
    task = SEOOptimizationTask(
        brand_id=brand_id,
        content_asset_id=asset.id,
        source_mapping_id=candidate.source_mapping_id,
        source_page_url=candidate.source_page_url,
        opportunity_type=candidate.opportunity_type,
        priority=candidate.priority,
        task_status="suggested",
        score=candidate.score,
        score_breakdown=candidate.score_breakdown,
        evidence_snapshot=candidate.evidence,
        baseline_metrics=candidate.baseline_metrics,
        date_from=candidate.date_from,
        date_to=candidate.date_to,
        source_connection_ids=candidate.source_connection_ids,
        source_data_updated_at=candidate.source_data_updated_at,
        recommendation=candidate.recommendation,
        suggested_keywords=[],
        suggested_outline=[],
        geo_suggestions=[],
        unverified_flags=generator.default_flags(asset),
        baseline_version_id=current.id if current else None,
        baseline_version=asset.current_version,
        created_by=actor,
    )
    try:
        with db.begin_nested():
            db.add(task)
            db.flush()
    except IntegrityError:
        # 已有未完成任务（部分唯一索引兜底）
        return None
    _history(
        db, task,
        action="created",
        from_status=None,
        to_status="suggested",
        actor=actor,
        note=f"由真实搜索数据识别：{engine.OPPORTUNITY_LABELS.get(candidate.opportunity_type)}",
        payload={"score": candidate.score, "priority": candidate.priority},
    )
    return task


def scan_opportunities(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    start: date | None = None,
    end: date | None = None,
    opportunity_types: list[str] | None = None,
    persist: bool = True,
) -> dict[str, Any]:
    brand_id = _resolve_brand(db, auth, brand_id)
    begin, finish = _default_range(start, end)
    scan = engine.detect_opportunities(
        db, brand_id=brand_id, start=begin, end=finish, opportunity_types=opportunity_types
    )
    result = {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": finish,
        "data_state": scan["data_state"],
        "insufficient_data": scan["insufficient_data"],
        "unmatched_page_count": scan["unmatched_page_count"],
        "counts_by_type": scan["counts_by_type"],
        "notes": scan["notes"],
        "created": 0,
        "skipped_duplicate": 0,
        "created_task_ids": [],
    }
    if not persist or scan["insufficient_data"]:
        return result

    actor = _actor(auth)
    existing = {
        (row.content_asset_id, row.opportunity_type)
        for row in db.scalars(
            select(SEOOptimizationTask).where(
                SEOOptimizationTask.brand_id == brand_id,
                SEOOptimizationTask.task_status.in_(OPEN_STATUSES),
            )
        ).all()
    }
    for candidate in scan["candidates"]:
        if (candidate.content_asset_id, candidate.opportunity_type) in existing:
            result["skipped_duplicate"] += 1
            continue
        task = _persist_candidate(db, brand_id=brand_id, candidate=candidate, actor=actor)
        if task is None:
            result["skipped_duplicate"] += 1
            continue
        existing.add((candidate.content_asset_id, candidate.opportunity_type))
        result["created"] += 1
        result["created_task_ids"].append(str(task.id))
    _advance_open_tasks(db, brand_id=brand_id, actor=actor)
    return result


def create_task_from_opportunity(db: Session, auth: AuthContext, payload) -> dict[str, Any]:
    """手动把某个已识别的机会落成任务（仍然要求真实数据支撑）。"""
    brand_id = _resolve_brand(db, auth, payload.brand_id)
    asset = db.get(ContentAsset, payload.content_asset_id)
    if asset is None or asset.brand_id != brand_id:
        raise ApiException(404, "CONTENT_NOT_FOUND", "内容资产不存在或不属于该品牌")
    begin, finish = _default_range(payload.date_from, payload.date_to)
    scan = engine.detect_opportunities(
        db, brand_id=brand_id, start=begin, end=finish,
        opportunity_types=[payload.opportunity_type],
    )
    candidate = next(
        (item for item in scan["candidates"] if item.content_asset_id == asset.id),
        None,
    )
    if candidate is None:
        raise ApiException(
            422, "NO_EVIDENCE",
            "该内容在当前数据下没有对应机会证据，不创建任务（请先完成数据同步或调整统计区间）",
        )
    task = _persist_candidate(db, brand_id=brand_id, candidate=candidate, actor=_actor(auth))
    if task is None:
        raise ApiException(409, "TASK_EXISTS", "该内容已有同类型未完成优化任务")
    return serialize_task(db, task)


# ============================================================
# 查询
# ============================================================

def _urls_for_asset(db: Session, brand_id: uuid.UUID, asset_id: uuid.UUID) -> list[AnalyticsPageMapping]:
    return list(db.scalars(
        select(AnalyticsPageMapping).where(
            AnalyticsPageMapping.brand_id == brand_id,
            AnalyticsPageMapping.content_asset_id == asset_id,
            AnalyticsPageMapping.match_status == "confirmed",
        )
    ).all())


def _content_progress(db: Session, task: SEOOptimizationTask) -> dict[str, Any]:
    asset = db.get(ContentAsset, task.content_asset_id)
    schedules = db.scalars(
        select(ContentSchedule).where(
            ContentSchedule.brand_id == task.brand_id,
            ContentSchedule.content_asset_id == task.content_asset_id,
        )
    ).all()
    records = db.scalars(
        select(PublishingRecord).where(
            PublishingRecord.brand_id == task.brand_id,
            PublishingRecord.content_asset_id == task.content_asset_id,
            PublishingRecord.publish_status == "published",
        ).order_by(PublishingRecord.created_at.desc())
    ).all()
    next_schedule = min(
        (item.scheduled_at for item in schedules if item.scheduled_at), default=None
    )
    latest_publish = records[0] if records else None
    return {
        "asset_status": asset.status if asset else None,
        "asset_current_version": asset.current_version if asset else None,
        "asset_updated_at": asset.updated_at if asset else None,
        "schedule_count": len(schedules),
        "next_schedule_at": next_schedule,
        "published_record_count": len(records),
        "latest_published_at": (latest_publish.published_at or latest_publish.created_at)
        if latest_publish else None,
        "latest_external_url": latest_publish.external_url if latest_publish else None,
    }


def serialize_task(db: Session, task: SEOOptimizationTask, *, with_history: bool = False) -> dict[str, Any]:
    asset = db.get(ContentAsset, task.content_asset_id)
    mappings = _urls_for_asset(db, task.brand_id, task.content_asset_id)
    payload = {
        "id": task.id,
        "brand_id": task.brand_id,
        "content_asset_id": task.content_asset_id,
        "asset_title": asset.title if asset else None,
        "source_mapping_id": task.source_mapping_id,
        "source_page_url": task.source_page_url,
        "opportunity_type": task.opportunity_type,
        "opportunity_label": engine.OPPORTUNITY_LABELS.get(task.opportunity_type, task.opportunity_type),
        "priority": task.priority,
        "task_status": task.task_status,
        "score": float(task.score) if task.score is not None else None,
        "score_breakdown": task.score_breakdown or {},
        "evidence_snapshot": task.evidence_snapshot or {},
        "baseline_metrics": task.baseline_metrics or {},
        "date_from": task.date_from,
        "date_to": task.date_to,
        "source_connection_ids": task.source_connection_ids or [],
        "source_data_updated_at": task.source_data_updated_at,
        "recommendation": task.recommendation,
        "suggested_title": task.suggested_title,
        "suggested_keywords": task.suggested_keywords or [],
        "suggested_outline": task.suggested_outline or [],
        "suggested_body": task.suggested_body,
        "geo_suggestions": task.geo_suggestions or [],
        "unverified_flags": task.unverified_flags or [],
        "ai_generation_meta": task.ai_generation_meta or {},
        "baseline_version_id": task.baseline_version_id,
        "baseline_version": task.baseline_version,
        "resulting_content_version_id": task.resulting_content_version_id,
        "resulting_version": task.resulting_version,
        "version_created_at": task.version_created_at,
        "published_at": task.published_at,
        "created_by": task.created_by,
        "assigned_to": task.assigned_to,
        "approved_by": task.approved_by,
        "approved_at": task.approved_at,
        "rejected_by": task.rejected_by,
        "rejected_at": task.rejected_at,
        "review_note": task.review_note,
        "close_reason": task.close_reason,
        "completed_at": task.completed_at,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
        "page_urls": [row.normalized_url for row in mappings],
        "content_progress": _content_progress(db, task),
        "current_content": {
            "title": asset.title if asset else None,
            "body": asset.body if asset else None,
            "outline": list(asset.outline or []) if asset else [],
            "keywords": list(asset.keywords or []) if asset else [],
            "status": asset.status if asset else None,
            "current_version": asset.current_version if asset else None,
        },
    }
    if with_history:
        payload["history"] = history_payload(db, task)
    return payload


def history_payload(db: Session, task: SEOOptimizationTask) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(SEOOptimizationTaskHistory)
        .where(SEOOptimizationTaskHistory.task_id == task.id)
        .order_by(SEOOptimizationTaskHistory.created_at.asc())
    ).all()
    return [{
        "id": row.id,
        "action": row.action,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "actor": row.actor,
        "note": row.note,
        "payload": row.payload or {},
        "created_at": row.created_at,
    } for row in rows]


def list_tasks(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    opportunity_type: str | None = None,
    priority: str | None = None,
    task_status: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    brand_id = _resolve_brand(db, auth, brand_id)
    stmt = select(SEOOptimizationTask).where(SEOOptimizationTask.brand_id == brand_id)
    if opportunity_type:
        stmt = stmt.where(SEOOptimizationTask.opportunity_type == opportunity_type)
    if priority:
        stmt = stmt.where(SEOOptimizationTask.priority == priority)
    if task_status:
        stmt = stmt.where(SEOOptimizationTask.task_status == task_status)
    if keyword:
        like = f"%{keyword.strip()}%"
        asset_ids = select(ContentAsset.id).where(
            ContentAsset.brand_id == brand_id,
            or_(ContentAsset.title.ilike(like), ContentAsset.body.ilike(like)),
        )
        stmt = stmt.where(
            or_(
                SEOOptimizationTask.content_asset_id.in_(asset_ids),
                SEOOptimizationTask.source_page_url.ilike(like),
                SEOOptimizationTask.recommendation.ilike(like),
            )
        )
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(
            SEOOptimizationTask.score.desc().nullslast(),
            SEOOptimizationTask.created_at.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [serialize_task(db, row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def overview(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    start: date | None = None,
    end: date | None = None,
) -> dict[str, Any]:
    brand_id = _resolve_brand(db, auth, brand_id)
    begin, finish = _default_range(start, end)
    return engine.opportunity_overview(db, brand_id=brand_id, start=begin, end=finish)


# ============================================================
# 编辑与状态迁移
# ============================================================

def update_task(db: Session, auth: AuthContext, task_id: uuid.UUID, payload) -> dict[str, Any]:
    task = _task_row(db, auth, task_id)
    if task.task_status not in EDITABLE_STATUSES:
        raise ApiException(
            409, "NOT_EDITABLE",
            f"当前状态 {task.task_status} 不允许编辑建议，请先重新打开任务",
        )
    fields = payload.model_dump(exclude_unset=True)
    for key in (
        "recommendation", "suggested_title", "suggested_keywords", "suggested_outline",
        "suggested_body", "geo_suggestions", "unverified_flags", "assigned_to", "review_note",
    ):
        if key in fields:
            setattr(task, key, fields[key])
    _history(
        db, task,
        action="edited",
        from_status=task.task_status,
        to_status=task.task_status,
        actor=_actor(auth),
        note="人工编辑优化建议",
        payload={"fields": sorted(fields.keys())},
    )
    return serialize_task(db, task)


def submit_task(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    task = _task_row(db, auth, task_id)
    _apply_transition(db, auth, task, "submit", note=None)
    return serialize_task(db, task)


def approve_task(db: Session, auth: AuthContext, task_id: uuid.UUID, note: str | None) -> dict[str, Any]:
    task = _task_row(db, auth, task_id)
    if task.task_status == "approved":
        # 幂等：重复批准不报错、不重复写历史
        return serialize_task(db, task)
    _apply_transition(db, auth, task, "approve", note=note)
    task.approved_by = _actor(auth)
    task.approved_at = _now()
    return serialize_task(db, task)


def reject_task(db: Session, auth: AuthContext, task_id: uuid.UUID, reason: str) -> dict[str, Any]:
    if not (reason or "").strip():
        raise ApiException(422, "REASON_REQUIRED", "驳回必须填写原因")
    task = _task_row(db, auth, task_id)
    if task.task_status == "rejected":
        return serialize_task(db, task)
    _apply_transition(db, auth, task, "reject", note=reason)
    task.rejected_by = _actor(auth)
    task.rejected_at = _now()
    task.review_note = reason
    return serialize_task(db, task)


def close_task(db: Session, auth: AuthContext, task_id: uuid.UUID, reason: str | None) -> dict[str, Any]:
    task = _task_row(db, auth, task_id)
    if task.task_status in ("completed", "closed"):
        return serialize_task(db, task)
    from_status = task.task_status
    task.task_status = "closed"
    task.close_reason = reason
    _history(
        db, task, action="closed", from_status=from_status, to_status="closed",
        actor=_actor(auth), note=reason,
    )
    return serialize_task(db, task)


def _apply_transition(
    db: Session, auth: AuthContext, task: SEOOptimizationTask, action: str, *, note: str | None
) -> None:
    mapping = ACTION_TRANSITIONS.get(action)
    if mapping is None:
        raise ApiException(422, "UNKNOWN_ACTION", f"未知操作：{action}")
    target = mapping.get(task.task_status)
    if target is None:
        raise ApiException(
            409, "INVALID_TRANSITION",
            f"当前状态 {task.task_status} 不能执行 {action}",
        )
    from_status = task.task_status
    task.task_status = target
    _history(
        db, task, action=action, from_status=from_status, to_status=target, actor=_actor(auth), note=note,
    )


def complete_task(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    task = _task_row(db, auth, task_id)
    if task.task_status == "completed":
        return serialize_task(db, task)
    from_status = task.task_status
    _apply_transition(db, auth, task, "complete", note=None)
    task.completed_at = _now()
    # P4-M17-R1: SEO 优化任务完成事件，随路由层 commit 一起提交/回滚。
    emit_business_event(
        db,
        event_type="seo_optimization.completed",
        brand_id=task.brand_id,
        object_type="seo_optimization_task",
        object_id=task.id,
        dedup_key=f"m13:seo-opt-completed:{task.id}",
        payload={
            "task_id": task.id,
            "from_status": from_status,
            "to_status": task.task_status,
            "actor": _actor(auth),
            "completed_at": task.completed_at,
        },
    )
    return serialize_task(db, task)


def sync_stage(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    """按真实内容/排期/发布状态推进任务阶段（只前进，不回退）。"""
    task = _task_row(db, auth, task_id)
    _advance_task_stage(db, task, actor=_actor(auth))
    return serialize_task(db, task)


def _advance_task_stage(db: Session, task: SEOOptimizationTask, *, actor: str) -> None:
    if task.task_status in ("completed", "closed", "rejected", "suggested", "pending_review", "approved"):
        return
    asset = db.get(ContentAsset, task.content_asset_id)
    if asset is None:
        return
    current = task.task_status
    target = current
    if current == "version_created" and asset.status in ("reviewing", "approved"):
        target = "content_review"
    if target in ("content_review", "version_created"):
        scheduled = db.scalar(
            select(func.count()).select_from(ContentSchedule).where(
                ContentSchedule.brand_id == task.brand_id,
                ContentSchedule.content_asset_id == task.content_asset_id,
                ContentSchedule.schedule_status.in_(("scheduled", "running", "succeeded")),
            )
        )
        if scheduled:
            target = "scheduled"
    if target in ("scheduled", "content_review", "version_created"):
        published = db.scalars(
            select(PublishingRecord).where(
                PublishingRecord.brand_id == task.brand_id,
                PublishingRecord.content_asset_id == task.content_asset_id,
                PublishingRecord.publish_status == "published",
            ).order_by(PublishingRecord.created_at.desc())
        ).all()
        if published:
            record = published[0]
            published_at = record.published_at or record.created_at
            if task.version_created_at is not None:
                version_created = task.version_created_at
                if published_at is not None and published_at >= version_created:
                    target = "published"
                    task.published_at = published_at
                    if published_at <= _now() - timedelta(days=7):
                        target = "monitoring"
    if target != current:
        task.task_status = target
        _history(
            db, task, action="stage_synced", from_status=current, to_status=target, actor=actor,
            note="根据真实审核/排期/发布状态自动推进",
        )


def _advance_open_tasks(db: Session, *, brand_id: uuid.UUID, actor: str) -> None:
    rows = db.scalars(
        select(SEOOptimizationTask).where(
            SEOOptimizationTask.brand_id == brand_id,
            SEOOptimizationTask.task_status.in_(("version_created", "content_review", "scheduled", "published")),
        )
    ).all()
    for row in rows:
        _advance_task_stage(db, row, actor=actor)


# ============================================================
# AI 建议生成
# ============================================================

def generate_task_suggestion(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    task = _task_row(db, auth, task_id)
    if task.task_status not in EDITABLE_STATUSES:
        raise ApiException(
            409, "NOT_EDITABLE",
            f"当前状态 {task.task_status} 不允许重新生成建议",
        )
    asset = db.get(ContentAsset, task.content_asset_id)
    if asset is None or asset.brand_id != task.brand_id:
        raise ApiException(409, "CONTENT_MISSING", "内容资产不存在或品牌不一致")
    result = generator.generate_suggestion(
        asset=asset,
        evidence={
            "opportunity_type": task.opportunity_type,
            "evidence_snapshot": task.evidence_snapshot or {},
            "baseline_metrics": task.baseline_metrics or {},
        },
        recommendation=task.recommendation,
        opportunity_type=task.opportunity_type,
    )
    task.ai_generation_meta = {
        **(result["meta"] or {}),
        "error_code": result["error_code"],
        "error_message": result["error_message"],
        "attempted_by": _actor(auth),
    }
    if result["error_code"]:
        _history(
            db, task, action="generate_failed", from_status=task.task_status,
            to_status=task.task_status, actor=_actor(auth),
            note=result["error_message"], payload={"error_code": result["error_code"]},
        )
        # 失败信息必须持久化，便于前端展示真实原因；随后再抛出业务错误
        db.commit()
        raise ApiException(502, result["error_code"], result["error_message"] or "AI 建议生成失败")
    payload = result["payload"] or {}
    task.suggested_title = payload.get("title") or task.suggested_title
    task.suggested_keywords = payload.get("keywords") or task.suggested_keywords
    task.suggested_outline = payload.get("outline") or task.suggested_outline
    task.suggested_body = payload.get("body") or task.suggested_body
    task.geo_suggestions = payload.get("geo_suggestions") or task.geo_suggestions
    flags = list(generator.default_flags(asset))
    for item in payload.get("unverified_flags") or []:
        if item not in flags:
            flags.append(item)
    task.unverified_flags = flags
    _history(
        db, task, action="generated", from_status=task.task_status, to_status=task.task_status,
        actor=_actor(auth), note="AI 生成优化建议（需人工审核）",
        payload={"model": result["meta"].get("model")},
    )
    return serialize_task(db, task)


# ============================================================
# 创建新内容版本（核心闭环）
# ============================================================

def _normalized_sources(sources: list) -> list[dict]:
    """保证事实核验所需的最小来源结构（id + text），不改变来源内容本身。"""
    normalized: list[dict] = []
    for index, item in enumerate(sources or []):
        payload = dict(item) if isinstance(item, dict) else {"text": str(item)}
        payload.setdefault("id", f"S{index + 1}")
        payload.setdefault("text", str(payload.get("text") or ""))
        normalized.append(payload)
    return normalized


def _sources_for_asset(db: Session, asset: ContentAsset) -> list[dict]:
    sources = (asset.generation_meta or {}).get("sources") or []
    if sources:
        return _normalized_sources(sources)
    facts = db.scalars(
        select(BrandFact).where(
            BrandFact.brand_id == asset.brand_id,
            BrandFact.review_status.in_(("verified", "pending")),
        )
    ).all()
    return _normalized_sources([
        {
            "id": f"F{index + 1}",
            "text": fact.content,
            "type": fact.fact_type,
            "source_name": fact.source_name,
            "source_url": fact.source_url,
        }
        for index, fact in enumerate(facts)
    ])


def create_content_version(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    task = _task_row(db, auth, task_id)
    if task.resulting_content_version_id is not None:
        # 幂等：已经创建过版本
        return serialize_task(db, task)
    if task.task_status != "approved":
        raise ApiException(
            409, "INVALID_TRANSITION",
            f"只有已批准的任务才能创建新版本（当前 {task.task_status}）",
        )
    asset = db.get(ContentAsset, task.content_asset_id)
    if asset is None:
        raise ApiException(409, "CONTENT_MISSING", "内容资产已不存在")
    if asset.brand_id != task.brand_id:
        raise ApiException(409, "CROSS_BRAND_CONTENT", "内容资产品牌与任务不一致")

    new_title = (task.suggested_title or asset.title or "").strip()
    new_body = task.suggested_body or asset.body
    new_outline = task.suggested_outline or list(asset.outline or [])
    new_keywords = task.suggested_keywords or list(asset.keywords or [])
    if (
        new_title == (asset.title or "")
        and new_body == (asset.body or "")
        and list(new_outline) == list(asset.outline or [])
        and list(new_keywords) == list(asset.keywords or [])
    ):
        raise ApiException(409, "NO_CHANGES", "建议内容与原内容一致，没有可创建的新版本")

    sources = _sources_for_asset(db, asset)
    if not sources:
        raise ApiException(
            422, "NO_SOURCES",
            "缺少可核验的知识来源，无法创建新版本；请先补全品牌事实或原始生成来源",
        )

    baseline_version = asset.current_version
    baseline_row = db.scalar(
        select(ContentVersion).where(
            ContentVersion.asset_id == asset.id,
            ContentVersion.version == baseline_version,
        )
    )
    asset.title = new_title[:300]
    asset.body = new_body
    asset.outline = list(new_outline)
    asset.keywords = list(new_keywords)
    # 内容已变化：回到草稿状态，必须重新走既有审核，不能沿用已发布状态
    asset.status = "draft"
    asset.current_version = baseline_version + 1

    existing = db.execute(
        select(ContentAsset.body).where(
            ContentAsset.brand_id == asset.brand_id,
            ContentAsset.id != asset.id,
        )
    ).scalars().all()
    fact_report, scores = evaluate_asset(asset, sources, list(existing))
    asset.fact_check_report = fact_report
    asset.quality_scores = scores

    snapshot = ContentVersion(
        asset_id=asset.id,
        version=asset.current_version,
        title=asset.title,
        body=asset.body,
        outline=asset.outline,
        status="draft",
        fact_check_report=fact_report,
        quality_scores=scores,
        change_note=f"P4-M13 优化任务 {task.id}（{engine.OPPORTUNITY_LABELS.get(task.opportunity_type)}）",
        created_by=_actor(auth),
    )
    db.add(snapshot)
    db.flush()

    task.baseline_version_id = baseline_row.id if baseline_row else None
    task.baseline_version = baseline_version
    task.resulting_content_version_id = snapshot.id
    task.resulting_version = asset.current_version
    task.version_created_at = _now()
    task.task_status = "version_created"
    _history(
        db, task, action="version_created", from_status="approved", to_status="version_created",
        actor=_actor(auth),
        note=f"已创建新内容版本 v{asset.current_version}，历史版本 v{baseline_version} 保留",
        payload={
            "baseline_version": baseline_version,
            "resulting_version": asset.current_version,
            "content_version_id": str(snapshot.id),
            "asset_status": asset.status,
        },
    )
    return serialize_task(db, task)


def version_diff(db: Session, auth: AuthContext, task_id: uuid.UUID) -> dict[str, Any]:
    task = _task_row(db, auth, task_id)
    if task.resulting_content_version_id is None:
        raise ApiException(409, "VERSION_NOT_CREATED", "该任务尚未创建新版本")
    left = db.get(ContentVersion, task.resulting_content_version_id)
    if left is None:
        raise ApiException(409, "VERSION_MISSING", "新版本记录已不存在")
    right = db.get(ContentVersion, task.baseline_version_id) if task.baseline_version_id else None
    return {
        "task_id": task.id,
        "baseline": None if right is None else {
            "version": right.version,
            "title": right.title,
            "body": right.body,
            "outline": list(right.outline or []),
            "status": right.status,
            "created_at": right.created_at,
        },
        "resulting": {
            "version": left.version,
            "title": left.title,
            "body": left.body,
            "outline": list(left.outline or []),
            "status": left.status,
            "created_at": left.created_at,
        },
        "changed": {
            "title": bool(right and right.title != left.title),
            "body": bool(right and right.body != left.body),
            "outline": bool(right and list(right.outline or []) != list(left.outline or [])),
        },
    }


# ============================================================
# 效果追踪
# ============================================================

def _connections(db: Session, brand_id: uuid.UUID) -> list[AnalyticsConnection]:
    return list(db.scalars(
        select(AnalyticsConnection).where(AnalyticsConnection.brand_id == brand_id)
    ).all())


def _connected(db: Session, brand_id: uuid.UUID, provider: str) -> bool:
    return any(
        item.provider == provider and item.connection_status == "connected"
        for item in _connections(db, brand_id)
    )


def _asset_urls(db: Session, task: SEOOptimizationTask) -> list[AnalyticsPageMapping]:
    return _urls_for_asset(db, task.brand_id, task.content_asset_id)


def _window_metrics(
    db: Session,
    *,
    brand_id: uuid.UUID,
    mappings: list[AnalyticsPageMapping],
    start: date,
    end: date,
) -> dict[str, Any]:
    normalized = {row.normalized_url for row in mappings}
    paths = {path_key_of_normalized(row.normalized_url) for row in mappings}
    search_connections = _connected(db, brand_id, "google_search_console")
    web_connections = _connected(db, brand_id, "google_analytics_4")

    search_rows = db.execute(
        select(
            SearchPerformanceDaily.page.label("page"),
            func.coalesce(func.sum(SearchPerformanceDaily.clicks), 0).label("clicks"),
            func.coalesce(func.sum(SearchPerformanceDaily.impressions), 0).label("impressions"),
            func.coalesce(
                func.sum(SearchPerformanceDaily.average_position * SearchPerformanceDaily.impressions), 0
            ).label("weighted_position"),
        )
        .where(
            SearchPerformanceDaily.brand_id == brand_id,
            SearchPerformanceDaily.date >= start,
            SearchPerformanceDaily.date <= end,
            SearchPerformanceDaily.page != "",
            SearchPerformanceDaily.query == "",
            SearchPerformanceDaily.device == "",
            SearchPerformanceDaily.country == "",
        )
        .group_by(SearchPerformanceDaily.page)
    ).all()
    web_rows = db.execute(
        select(
            WebAnalyticsDaily.page_path.label("page_path"),
            func.coalesce(func.sum(WebAnalyticsDaily.sessions), 0).label("sessions"),
            func.coalesce(func.sum(WebAnalyticsDaily.engaged_sessions), 0).label("engaged_sessions"),
            func.coalesce(func.sum(WebAnalyticsDaily.page_views), 0).label("page_views"),
        )
        .where(
            WebAnalyticsDaily.brand_id == brand_id,
            WebAnalyticsDaily.date >= start,
            WebAnalyticsDaily.date <= end,
            WebAnalyticsDaily.page_path != "",
            WebAnalyticsDaily.source == "",
            WebAnalyticsDaily.medium == "",
            WebAnalyticsDaily.device_category == "",
            WebAnalyticsDaily.country == "",
        )
        .group_by(WebAnalyticsDaily.page_path)
    ).all()

    clicks = impressions = 0
    weighted = 0.0
    matched_search: set[str] = set()
    for row in search_rows:
        try:
            normalized_row = normalize_url(row.page)
        except InvalidUrlError:
            continue
        if normalized_row in normalized or path_key_of_normalized(normalized_row) in paths:
            matched_search.add(normalized_row)
            clicks += int(row.clicks or 0)
            impressions += int(row.impressions or 0)
            weighted += float(row.weighted_position or 0)

    sessions = engaged = page_views = 0
    matched_web: set[str] = set()
    for row in web_rows:
        key = page_key_from_path(row.page_path)
        if key in paths:
            matched_web.add(key)
            sessions += int(row.sessions or 0)
            engaged += int(row.engaged_sessions or 0)
            page_views += int(row.page_views or 0)

    search_state = "ok" if matched_search else ("no_data" if search_connections else "not_connected")
    web_state = "ok" if matched_web else ("no_data" if web_connections else "not_connected")
    return {
        "date_from": start,
        "date_to": end,
        "search": {
            "data_state": search_state,
            "clicks": clicks if search_state == "ok" else None,
            "impressions": impressions if search_state == "ok" else None,
            "ctr": round(clicks / impressions, 6) if impressions and search_state == "ok" else None,
            "average_position": (
                round(weighted / impressions, 2)
                if impressions and search_state == "ok" else None
            ),
            "matched_page_count": len(matched_search),
        },
        "web": {
            "data_state": web_state,
            "sessions": sessions if web_state == "ok" else None,
            "engaged_sessions": engaged if web_state == "ok" else None,
            "page_views": page_views if web_state == "ok" else None,
            "engagement_rate": (
                round(engaged / sessions, 6) if sessions and web_state == "ok" else None
            ),
            "matched_page_count": len(matched_web),
        },
        "mapped_url_count": len(normalized),
    }


def _change(current: Any, previous: Any) -> dict[str, Any]:
    if current is None or previous is None:
        return {"rate": None, "reason": "缺少对比数据"}
    if float(previous) == 0:
        return {"rate": None, "reason": "基准为 0，无法计算变化率"}
    return {"rate": round((float(current) - float(previous)) / float(previous), 6), "reason": None}


def _published_at(db: Session, task: SEOOptimizationTask) -> tuple[datetime | None, str | None]:
    if task.version_created_at is None:
        return None, None
    records = db.scalars(
        select(PublishingRecord).where(
            PublishingRecord.brand_id == task.brand_id,
            PublishingRecord.content_asset_id == task.content_asset_id,
            PublishingRecord.publish_status == "published",
            PublishingRecord.created_at >= task.version_created_at - timedelta(days=1),
        ).order_by(PublishingRecord.created_at.asc())
    ).all()
    for record in records:
        published_at = record.published_at or record.created_at
        if published_at is not None and published_at >= task.version_created_at - timedelta(minutes=5):
            return published_at, str(record.id)
    return None, None


def task_performance(
    db: Session,
    auth: AuthContext,
    task_id: uuid.UUID,
    *,
    baseline_from: date | None = None,
    baseline_to: date | None = None,
    post_from: date | None = None,
    post_to: date | None = None,
) -> dict[str, Any]:
    task = _task_row(db, auth, task_id)
    today = _now().date()
    published_at, publish_record_id = _published_at(db, task)
    if task.published_at and published_at is None:
        published_at = task.published_at

    post_end = post_to or today
    post_start = post_from
    base_end = baseline_to
    base_start = baseline_from
    if published_at is not None:
        publish_day = published_at.date()
        post_start = post_start or publish_day
        base_end = base_end or (publish_day - timedelta(days=1))
        base_start = base_start or (base_end - timedelta(days=DEFAULT_BASELINE_DAYS - 1))
    else:
        base_start = base_start or (task.date_from or (today - timedelta(days=DEFAULT_BASELINE_DAYS - 1)))
        base_end = base_end or (task.date_to or today)
        post_start = None

    mappings = _asset_urls(db, task)
    payload: dict[str, Any] = {
        "task_id": task.id,
        "content_asset_id": task.content_asset_id,
        "brand_id": task.brand_id,
        "opportunity_type": task.opportunity_type,
        "versions": {
            "baseline_version": task.baseline_version,
            "resulting_version": task.resulting_version,
            "version_created_at": task.version_created_at,
            "published_at": published_at,
            "publish_record_id": publish_record_id,
            "publish_source": "publishing_record" if publish_record_id else None,
        },
        "urls": [row.normalized_url for row in mappings],
        "url_mapping_state": "ok" if mappings else "no_confirmed_url",
        "baseline": None,
        "post": None,
        "changes": {},
        "caveats": [
            "优化前后对比是观察性数据，不代表因果效果",
            "仅统计已确认关联的真实页面 URL；未匹配页面不参与计算",
            "发布日期来自真实发布记录，不存在发布记录时不做优化后对比",
            "数据存在 2-3 天延迟，最近日期的数据可能仍会修正",
        ],
        "connections": [
            {
                "id": row.id,
                "provider": row.provider,
                "connection_status": row.connection_status,
                "last_sync_at": row.last_sync_at,
            }
            for row in _connections(db, task.brand_id)
        ],
    }
    if not mappings:
        payload["data_state"] = "no_confirmed_url"
        payload["message"] = "该内容还没有已确认的页面 URL 关联，无法计算优化效果"
        return payload

    payload["baseline"] = _window_metrics(
        db, brand_id=task.brand_id, mappings=mappings, start=base_start, end=base_end
    )
    if post_start is None:
        payload["data_state"] = "not_published"
        payload["message"] = "优化版本尚未真实发布，暂不提供优化后对比数据"
        return payload
    payload["post"] = _window_metrics(
        db, brand_id=task.brand_id, mappings=mappings, start=post_start, end=post_end
    )
    base_search = payload["baseline"]["search"]
    post_search = payload["post"]["search"]
    base_web = payload["baseline"]["web"]
    post_web = payload["post"]["web"]
    payload["changes"] = {
        "clicks": _change(post_search["clicks"], base_search["clicks"]),
        "impressions": _change(post_search["impressions"], base_search["impressions"]),
        "ctr": _change(post_search["ctr"], base_search["ctr"]),
        "average_position": _change(post_search["average_position"], base_search["average_position"]),
        "sessions": _change(post_web["sessions"], base_web["sessions"]),
        "page_views": _change(post_web["page_views"], base_web["page_views"]),
        "engagement_rate": _change(post_web["engagement_rate"], base_web["engagement_rate"]),
    }
    states = {base_search["data_state"], post_search["data_state"],
              base_web["data_state"], post_web["data_state"]}
    if "not_connected" in states:
        payload["data_state"] = "not_connected"
        payload["message"] = "数据源未连接，无法完整对比优化前后表现"
    elif states == {"ok"}:
        payload["data_state"] = "ok"
    else:
        payload["data_state"] = "partial"
        payload["message"] = "部分区间或数据源没有返回数据，相关指标为 null 而不是 0"
    return payload


def asset_performance(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    content_asset_id: uuid.UUID,
) -> dict[str, Any]:
    brand_id = _resolve_brand(db, auth, brand_id)
    asset = db.get(ContentAsset, content_asset_id)
    if asset is None or asset.brand_id != brand_id:
        raise NotFoundError("内容资产", str(content_asset_id))
    tasks = db.scalars(
        select(SEOOptimizationTask).where(
            SEOOptimizationTask.brand_id == brand_id,
            SEOOptimizationTask.content_asset_id == content_asset_id,
            SEOOptimizationTask.resulting_content_version_id.is_not(None),
        ).order_by(SEOOptimizationTask.created_at.desc())
    ).all()
    return {
        "content_asset_id": content_asset_id,
        "asset_title": asset.title,
        "asset_status": asset.status,
        "current_version": asset.current_version,
        "versions": [
            {
                "task_id": task.id,
                "opportunity_type": task.opportunity_type,
                "baseline_version": task.baseline_version,
                "resulting_version": task.resulting_version,
                "version_created_at": task.version_created_at,
                "published_at": task.published_at,
                "task_status": task.task_status,
            }
            for task in tasks
        ],
    }
