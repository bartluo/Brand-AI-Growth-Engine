"""P4-M10 内容日历 API。

前缀：/api/v1/content/calendar
所有品牌/版本/审核状态均由服务端从数据库推导；客户端声明只用于显式核对。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.content_factory import content_calendar_service as svc
from app.db.session import get_db
from app.schemas.content_calendar import (
    ScheduleBatchCreate,
    ScheduleCreate,
    SchedulePatch,
)

router = APIRouter(prefix="/api/v1/content/calendar", tags=["P4-M10 内容日历"])


def _range(start: datetime | None, end: datetime | None, timezone_name: str):
    svc.parse_timezone(timezone_name)  # 提前校验，非法时区返回 422
    current = datetime.now(timezone.utc)
    start_utc = svc.to_utc(start, timezone_name) if start else current - timedelta(days=30)
    end_utc = svc.to_utc(end, timezone_name) if end else current + timedelta(days=90)
    if end_utc <= start_utc:
        from app.core.exceptions import ValidationError
        raise ValidationError("end 必须晚于 start")
    return start_utc, end_utc


def _statuses(status: str | None) -> list[str] | None:
    if not status:
        return None
    values = [item.strip() for item in status.split(",") if item.strip()]
    allowed = {
        "draft", "scheduled", "dispatching", "publishing", "published",
        "failed", "cancelled", "needs_review",
    }
    unknown = set(values) - allowed
    if unknown:
        from app.core.exceptions import ValidationError
        raise ValidationError(f"未知排期状态: {', '.join(sorted(unknown))}")
    return values


@router.get("", dependencies=[Depends(require_permission("content.view"))])
def get_calendar(
    start: datetime | None = None,
    end: datetime | None = None,
    timezone: str = "UTC",
    brand_id: uuid.UUID | None = None,
    platform: str | None = None,
    status: str | None = None,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
):
    start_utc, end_utc = _range(start, end, timezone)
    return svc.list_schedules(
        db, ctx,
        start=start_utc,
        end=end_utc,
        timezone_name=timezone,
        brand_id=brand_id,
        platform=platform,
        statuses=_statuses(status),
    )


@router.post("/batch", dependencies=[Depends(require_permission("content.edit"))])
def create_schedule_batch(
    payload: ScheduleBatchCreate,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
):
    return svc.create_batch(db, payload, ctx)


@router.get("/availability", dependencies=[Depends(require_permission("content.view"))])
def get_availability(
    start: datetime | None = None,
    end: datetime | None = None,
    timezone: str = "UTC",
    brand_id: uuid.UUID | None = None,
    platform: str | None = None,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
):
    start_utc, end_utc = _range(start, end, timezone)
    return svc.availability(
        db, ctx,
        start=start_utc,
        end=end_utc,
        timezone_name=timezone,
        brand_id=brand_id,
        platform=platform,
    )


@router.get("/summary", dependencies=[Depends(require_permission("content.view"))])
def get_summary(
    brand_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
):
    return svc.summary(db, ctx, brand_id)


@router.post("", dependencies=[Depends(require_permission("content.edit"))])
def create_schedule(
    payload: ScheduleCreate,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
):
    schedule = svc.create_schedule(db, payload, ctx)
    return svc.schedule_out(db, schedule)


@router.get("/{schedule_id}", dependencies=[Depends(require_permission("content.view"))])
def get_schedule(
    schedule_id: uuid.UUID,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
):
    schedule = svc._load_schedule_for_brand(db, schedule_id, ctx)
    return svc.schedule_out(db, schedule)


@router.patch("/{schedule_id}", dependencies=[Depends(require_permission("content.edit"))])
def patch_schedule(
    schedule_id: uuid.UUID,
    payload: SchedulePatch,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
):
    schedule = svc.update_schedule(db, schedule_id, payload, ctx)
    return svc.schedule_out(db, schedule)


@router.post("/{schedule_id}/cancel", dependencies=[Depends(require_permission("content.edit"))])
def cancel_schedule(
    schedule_id: uuid.UUID,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
):
    schedule = svc.cancel_schedule(db, schedule_id, ctx)
    return svc.schedule_out(db, schedule)


@router.post("/{schedule_id}/retry", dependencies=[Depends(require_permission("content.publish"))])
def retry_schedule(
    schedule_id: uuid.UUID,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
):
    schedule = svc.retry_schedule(db, schedule_id, ctx)
    return svc.schedule_out(db, schedule)
