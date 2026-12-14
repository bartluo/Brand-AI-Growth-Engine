"""P4-M14 追踪管理服务：属性、转化目标、事件/会话/转化查询、渠道归因、内容与活动效果、隐私操作。

统计口径（必须保持）：
- 只统计本系统第一方采集到的事件，不与 GA4/Search Console 数据相加；
- 转化次数只在单一归因模型内计数，跨模型不可累加；
- 转化价值只汇总非 NULL 值，全部为 NULL 时返回 NULL 而不是 0；
- 无属性/无数据时返回明确的 data_state，不生成任何虚构指标。
"""
from __future__ import annotations

import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.core.exceptions import AppError, NotFoundError
from app.db.session import SessionLocal
from app.models import (
    Brand,
    ContentAsset,
    ConversionAttribution,
    ConversionDefinition,
    GrowthCampaign,
    TrackingEvent,
    TrackingProperty,
    TrackingSession,
    TrackingVisitor,
)
from app.tracking import ingest as ingest_mod
from app.tracking import sdk
from app.tracking.attribution import resolve_content_asset

DEFAULT_RANGE_DAYS = 28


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
    return "system"


def resolve_brand(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    if db.get(Brand, brand_id) is None:
        raise ApiException(404, "BRAND_NOT_FOUND", "品牌不存在")
    return brand_id


def default_range(start: date | None, end: date | None) -> tuple[date, date]:
    today = _now().date()
    finish = end or today
    begin = start or (finish - timedelta(days=DEFAULT_RANGE_DAYS - 1))
    if begin > finish:
        raise ApiException(422, "INVALID_RANGE", "开始日期不能晚于结束日期")
    return begin, finish


def _range_bounds(begin: date, end: date) -> tuple[datetime, datetime]:
    return (
        datetime.combine(begin, datetime.min.time(), tzinfo=timezone.utc),
        datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc),
    )


def _decimal(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def _sum_value(values: list[Any]) -> float | None:
    numbers = [v for v in values if v is not None]
    if not numbers:
        return None
    total = sum(Decimal(str(v)) for v in numbers)
    return float(total)


# ============================================================
# 追踪属性
# ============================================================

def serialize_property(prop: TrackingProperty, api_base: str = "") -> dict[str, Any]:
    cfg = ingest_mod.property_config(prop)
    return {
        "id": prop.id,
        "brand_id": prop.brand_id,
        "property_name": prop.property_name,
        "public_tracking_key": prop.public_tracking_key,
        "tracking_status": prop.tracking_status,
        "allowed_domains": list(prop.allowed_domains or []),
        "configuration": dict(prop.configuration or {}),
        "effective_config": cfg,
        "install_snippet": sdk.snippet(prop.public_tracking_key, api_base),
        "install_doc": sdk.install_doc(prop.public_tracking_key, api_base),
        "created_at": prop.created_at,
        "updated_at": prop.updated_at,
        "brand_website_url": None,
    }


def _property_or_404(db: Session, auth: AuthContext, property_id: uuid.UUID) -> TrackingProperty:
    row = db.get(TrackingProperty, property_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("追踪属性", str(property_id))
    return row


def list_properties(
    db: Session, auth: AuthContext, brand_id: uuid.UUID, api_base: str = ""
) -> list[dict[str, Any]]:
    brand_id = resolve_brand(db, auth, brand_id)
    rows = db.scalars(
        select(TrackingProperty)
        .where(TrackingProperty.brand_id == brand_id)
        .order_by(TrackingProperty.created_at.desc())
    ).all()
    brand = db.get(Brand, brand_id)
    items = []
    for row in rows:
        payload = serialize_property(row, api_base)
        payload["brand_website_url"] = brand.website_url if brand else None
        items.append(payload)
    return items


def _derive_domains(db: Session, brand_id: uuid.UUID, provided: list[str]) -> list[str]:
    if provided:
        return provided
    brand = db.get(Brand, brand_id)
    url = (brand.website_url if brand else "") or ""
    if url.startswith("http"):
        from urllib.parse import urlsplit

        host = (urlsplit(url).hostname or "").strip().lower()
        return [host] if host else []
    return []


def create_property(
    db: Session, auth: AuthContext, payload: dict[str, Any], api_base: str = ""
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, payload["brand_id"])
    existing = db.scalar(
        select(func.count()).select_from(TrackingProperty).where(TrackingProperty.brand_id == brand_id)
    )
    if int(existing or 0) >= 20:
        raise ApiException(409, "PROPERTY_LIMIT", "单个品牌最多创建 20 个追踪属性")
    domains = _derive_domains(db, brand_id, list(payload.get("allowed_domains") or []))
    key = f"pk_{secrets.token_urlsafe(24)}"[:64]
    row = TrackingProperty(
        brand_id=brand_id,
        property_name=payload["property_name"].strip(),
        public_tracking_key=key,
        tracking_status=payload.get("tracking_status") or "active",
        allowed_domains=domains,
        configuration=dict(payload.get("configuration") or {}),
        created_by=_actor(auth),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return serialize_property(row, api_base)


def update_property(
    db: Session, auth: AuthContext, property_id: uuid.UUID, payload: dict[str, Any], api_base: str = ""
) -> dict[str, Any]:
    row = _property_or_404(db, auth, property_id)
    if payload.get("property_name") is not None:
        row.property_name = payload["property_name"].strip()
    if payload.get("tracking_status") is not None:
        row.tracking_status = payload["tracking_status"]
    if payload.get("allowed_domains") is not None:
        row.allowed_domains = list(payload["allowed_domains"])
    if payload.get("configuration") is not None:
        row.configuration = dict(payload["configuration"])
    db.commit()
    db.refresh(row)
    return serialize_property(row, api_base)


def rotate_key(
    db: Session, auth: AuthContext, property_id: uuid.UUID, api_base: str = ""
) -> dict[str, Any]:
    row = _property_or_404(db, auth, property_id)
    row.public_tracking_key = f"pk_{secrets.token_urlsafe(24)}"[:64]
    db.commit()
    db.refresh(row)
    return serialize_property(row, api_base)


# ============================================================
# 转化目标
# ============================================================

def serialize_definition(row: ConversionDefinition) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "event_name": row.event_name,
        "display_name": row.display_name,
        "conversion_type": row.conversion_type,
        "value_configuration": dict(row.value_configuration or {}),
        "is_active": row.is_active,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def list_definitions(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> list[dict[str, Any]]:
    brand_id = resolve_brand(db, auth, brand_id)
    rows = db.scalars(
        select(ConversionDefinition)
        .where(ConversionDefinition.brand_id == brand_id)
        .order_by(ConversionDefinition.created_at.desc())
    ).all()
    return [serialize_definition(row) for row in rows]


def create_definition(db: Session, auth: AuthContext, payload: dict[str, Any]) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, payload["brand_id"])
    event_name = payload["event_name"].strip()
    exists = db.scalar(
        select(ConversionDefinition).where(
            ConversionDefinition.brand_id == brand_id,
            ConversionDefinition.event_name == event_name,
        )
    )
    if exists is not None:
        raise ApiException(409, "DEFINITION_EXISTS", "该事件名已存在转化目标")
    row = ConversionDefinition(
        brand_id=brand_id,
        event_name=event_name,
        display_name=payload["display_name"].strip(),
        conversion_type=payload.get("conversion_type") or "custom",
        value_configuration=dict(payload.get("value_configuration") or {}),
        is_active=bool(payload.get("is_active", True)),
        created_by=_actor(auth),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return serialize_definition(row)


def update_definition(
    db: Session, auth: AuthContext, definition_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    row = db.get(ConversionDefinition, definition_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("转化目标", str(definition_id))
    if payload.get("display_name") is not None:
        row.display_name = payload["display_name"].strip()
    if payload.get("conversion_type") is not None:
        row.conversion_type = payload["conversion_type"]
    if payload.get("value_configuration") is not None:
        row.value_configuration = dict(payload["value_configuration"])
    if payload.get("is_active") is not None:
        row.is_active = bool(payload["is_active"])
    db.commit()
    db.refresh(row)
    return serialize_definition(row)


def definition_history(db: Session, auth: AuthContext, definition_id: uuid.UUID) -> dict[str, Any]:
    row = db.get(ConversionDefinition, definition_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("转化目标", str(definition_id))
    conversions = db.scalar(
        select(func.count())
        .select_from(TrackingEvent)
        .where(
            TrackingEvent.brand_id == row.brand_id,
            TrackingEvent.event_name == row.event_name,
            TrackingEvent.is_conversion.is_(True),
        )
    )
    first_event = db.scalar(
        select(func.min(TrackingEvent.event_time)).where(
            TrackingEvent.brand_id == row.brand_id,
            TrackingEvent.event_name == row.event_name,
        )
    )
    last_event = db.scalar(
        select(func.max(TrackingEvent.event_time)).where(
            TrackingEvent.brand_id == row.brand_id,
            TrackingEvent.event_name == row.event_name,
        )
    )
    return {
        "definition": serialize_definition(row),
        "conversion_count": int(conversions or 0),
        "first_event_at": first_event,
        "last_event_at": last_event,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


# ============================================================
# 事件 / 会话 / 转化查询
# ============================================================

def serialize_event(row: TrackingEvent) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "property_id": row.property_id,
        "event_id": row.event_id,
        "event_name": row.event_name,
        "event_type": row.event_type,
        "visitor_id": row.visitor_id,
        "session_id": row.session_id,
        "event_time": row.event_time,
        "page_url": row.page_url,
        "page_path": row.page_path,
        "referrer": row.referrer,
        "referrer_host": row.referrer_host,
        "utm_source": row.utm_source,
        "utm_medium": row.utm_medium,
        "utm_campaign": row.utm_campaign,
        "utm_content": row.utm_content,
        "utm_term": row.utm_term,
        "content_asset_id": row.content_asset_id,
        "campaign_id": row.campaign_id,
        "metadata": dict(row.metadata_json or {}),
        "consent_state": row.consent_state,
        "is_conversion": row.is_conversion,
        "conversion_value": _decimal(row.conversion_value),
        "received_at": row.received_at,
    }


def serialize_session(row: TrackingSession) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "property_id": row.property_id,
        "session_id": row.session_id,
        "visitor_id": row.visitor_id,
        "started_at": row.started_at,
        "ended_at": row.ended_at,
        "landing_page": row.landing_page,
        "landing_referrer": row.landing_referrer,
        "landing_referrer_host": row.landing_referrer_host,
        "utm_source": row.utm_source,
        "utm_medium": row.utm_medium,
        "utm_campaign": row.utm_campaign,
        "utm_content": row.utm_content,
        "utm_term": row.utm_term,
        "first_touch": dict(row.first_touch or {}),
        "last_non_direct_touch": dict(row.last_non_direct_touch or {}),
        "last_touch": dict(row.last_touch or {}),
        "page_views": row.page_views,
        "events_count": row.events_count,
        "conversion_count": row.conversion_count,
    }


def list_events(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    event_name: str | None = None,
    event_type: str | None = None,
    visitor_id: str | None = None,
    page_keyword: str | None = None,
    only_conversions: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, end = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, end)
    stmt = select(TrackingEvent).where(
        TrackingEvent.brand_id == brand_id,
        TrackingEvent.event_time >= start_at,
        TrackingEvent.event_time < end_at,
    )
    if event_name:
        stmt = stmt.where(TrackingEvent.event_name == event_name)
    if event_type:
        stmt = stmt.where(TrackingEvent.event_type == event_type)
    if visitor_id:
        stmt = stmt.where(TrackingEvent.visitor_id == visitor_id)
    if page_keyword:
        like = f"%{page_keyword.strip()}%"
        stmt = stmt.where(
            or_(TrackingEvent.page_url.ilike(like), TrackingEvent.page_path.ilike(like))
        )
    if only_conversions:
        stmt = stmt.where(TrackingEvent.is_conversion.is_(True))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(TrackingEvent.event_time.desc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
    ).all()
    return {
        "items": [serialize_event(row) for row in rows],
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "date_from": begin,
        "date_to": end,
    }


def list_sessions(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    utm_source: str | None = None,
    utm_medium: str | None = None,
    utm_campaign: str | None = None,
    visitor_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, end = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, end)
    stmt = select(TrackingSession).where(
        TrackingSession.brand_id == brand_id,
        TrackingSession.started_at >= start_at,
        TrackingSession.started_at < end_at,
    )
    if utm_source:
        stmt = stmt.where(TrackingSession.utm_source == utm_source)
    if utm_medium:
        stmt = stmt.where(TrackingSession.utm_medium == utm_medium)
    if utm_campaign:
        stmt = stmt.where(TrackingSession.utm_campaign == utm_campaign)
    if visitor_id:
        stmt = stmt.where(TrackingSession.visitor_id == visitor_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(TrackingSession.started_at.desc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
    ).all()
    return {
        "items": [serialize_session(row) for row in rows],
        "total": int(total),
        "page": page,
        "page_size": page_size,
        "date_from": begin,
        "date_to": end,
    }


# ============================================================
# 总览
# ============================================================

def _first_property(db: Session, brand_id: uuid.UUID) -> TrackingProperty | None:
    return db.scalar(
        select(TrackingProperty)
        .where(TrackingProperty.brand_id == brand_id)
        .order_by(TrackingProperty.created_at.asc())
    )


def overview(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    api_base: str = "",
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, end = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, end)
    props = db.scalars(
        select(TrackingProperty)
        .where(TrackingProperty.brand_id == brand_id)
        .order_by(TrackingProperty.created_at.asc())
    ).all()
    if not props:
        return {
            "brand_id": brand_id,
            "date_from": begin,
            "date_to": end,
            "data_state": "not_installed",
            "note": "尚未创建追踪属性，未安装 SDK 前不会有任何第一方数据",
            "properties": [],
            "metrics": None,
            "top_pages": [],
            "entry_pages": [],
            "referrers": [],
            "utm_sources": [],
            "utm_mediums": [],
            "technical_note": "",
        }

    base = [
        TrackingEvent.brand_id == brand_id,
        TrackingEvent.event_time >= start_at,
        TrackingEvent.event_time < end_at,
    ]
    page_views = db.scalar(
        select(func.count()).select_from(TrackingEvent).where(*base, TrackingEvent.event_type == "page_view")
    ) or 0
    visitors = db.scalar(
        select(func.count(func.distinct(TrackingEvent.visitor_id))).where(*base)
    ) or 0
    session_count = db.scalar(
        select(func.count())
        .select_from(TrackingSession)
        .where(
            TrackingSession.brand_id == brand_id,
            TrackingSession.started_at >= start_at,
            TrackingSession.started_at < end_at,
        )
    ) or 0
    conversions = db.scalar(
        select(func.count()).select_from(TrackingEvent).where(*base, TrackingEvent.is_conversion.is_(True))
    ) or 0
    conversion_values = db.scalars(
        select(TrackingEvent.conversion_value).where(
            *base, TrackingEvent.is_conversion.is_(True), TrackingEvent.conversion_value.is_not(None)
        )
    ).all()
    total_value = _sum_value(conversion_values)
    last_event_at = db.scalar(select(func.max(TrackingEvent.event_time)).where(TrackingEvent.brand_id == brand_id))

    top_pages = [
        {
            "page_path": row.page_path or "(未提供路径)",
            "page_url": row.page_url,
            "page_views": int(row.page_views),
            "visitors": int(row.visitors),
        }
        for row in db.execute(
            select(
                TrackingEvent.page_path,
                func.min(TrackingEvent.page_url).label("page_url"),
                func.count().label("page_views"),
                func.count(func.distinct(TrackingEvent.visitor_id)).label("visitors"),
            )
            .where(*base, TrackingEvent.event_type == "page_view")
            .group_by(TrackingEvent.page_path)
            .order_by(func.count().desc())
            .limit(10)
        ).all()
    ]
    entry_pages = [
        {
            "landing_page": row.landing_page,
            "sessions": int(row.sessions),
        }
        for row in db.execute(
            select(TrackingSession.landing_page, func.count().label("sessions"))
            .where(
                TrackingSession.brand_id == brand_id,
                TrackingSession.started_at >= start_at,
                TrackingSession.started_at < end_at,
            )
            .group_by(TrackingSession.landing_page)
            .order_by(func.count().desc())
            .limit(10)
        ).all()
    ]
    referrers = [
        {
            "referrer_host": row.landing_referrer_host or "(direct)",
            "sessions": int(row.sessions),
        }
        for row in db.execute(
            select(TrackingSession.landing_referrer_host, func.count().label("sessions"))
            .where(
                TrackingSession.brand_id == brand_id,
                TrackingSession.started_at >= start_at,
                TrackingSession.started_at < end_at,
            )
            .group_by(TrackingSession.landing_referrer_host)
            .order_by(func.count().desc())
            .limit(10)
        ).all()
    ]
    utm_sources = [
        {
            "utm_source": row.utm_source or "(direct)",
            "utm_medium": row.utm_medium or "",
            "sessions": int(row.sessions),
        }
        for row in db.execute(
            select(
                TrackingSession.utm_source,
                TrackingSession.utm_medium,
                func.count().label("sessions"),
            )
            .where(
                TrackingSession.brand_id == brand_id,
                TrackingSession.started_at >= start_at,
                TrackingSession.started_at < end_at,
            )
            .group_by(TrackingSession.utm_source, TrackingSession.utm_medium)
            .order_by(func.count().desc())
            .limit(20)
        ).all()
    ]
    utm_mediums = [
        {
            "utm_medium": row.utm_medium or "(none)",
            "sessions": int(row.sessions),
        }
        for row in db.execute(
            select(TrackingSession.utm_medium, func.count().label("sessions"))
            .where(
                TrackingSession.brand_id == brand_id,
                TrackingSession.started_at >= start_at,
                TrackingSession.started_at < end_at,
            )
            .group_by(TrackingSession.utm_medium)
            .order_by(func.count().desc())
            .limit(20)
        ).all()
    ]

    definitions = db.scalars(
        select(ConversionDefinition)
        .where(ConversionDefinition.brand_id == brand_id)
        .order_by(ConversionDefinition.created_at.desc())
    ).all()

    data_state = "ok" if (page_views or session_count or conversions) else "no_data"
    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": end,
        "data_state": data_state,
        "note": (
            "第一方事件数据，与 GA4 / Search Console 数据分别统计，不做相加"
            if data_state == "ok"
            else "追踪属性已创建，但该区间内没有采集到任何事件（尚未安装或未产生访问）"
        ),
        "properties": [serialize_property(row, api_base) for row in props],
        "metrics": {
            "page_views": int(page_views),
            "visitors": int(visitors),
            "sessions": int(session_count),
            "conversions": int(conversions),
            "conversion_value": total_value,
            "conversion_rate": (float(conversions) / float(session_count)) if session_count else None,
            "last_event_at": last_event_at,
            "retention_days": ingest_mod.property_config(props[0])["retention_days"],
        },
        "conversion_definitions": [serialize_definition(row) for row in definitions],
        "top_pages": top_pages,
        "entry_pages": entry_pages,
        "referrers": referrers,
        "utm_sources": utm_sources,
        "utm_mediums": utm_mediums,
        "technical_note": (
            "转化次数按真实转化事件计数；同一转化在多个归因模型下各有记录，"
            "渠道对比必须选定同一模型查看，不能把不同模型相加。"
        ),
    }


# ============================================================
# 渠道归因
# ============================================================

def _session_touch_columns(model: str):
    if model == "first_touch":
        return (
            func.coalesce(TrackingSession.first_touch["source"].astext, ""),
            func.coalesce(TrackingSession.first_touch["medium"].astext, ""),
            func.coalesce(TrackingSession.first_touch["campaign"].astext, ""),
        )
    if model == "last_non_direct":
        return (
            func.coalesce(TrackingSession.last_non_direct_touch["source"].astext, ""),
            func.coalesce(TrackingSession.last_non_direct_touch["medium"].astext, ""),
            func.coalesce(TrackingSession.last_non_direct_touch["campaign"].astext, ""),
        )
    return (
        TrackingSession.utm_source,
        TrackingSession.utm_medium,
        TrackingSession.utm_campaign,
    )


def attribution_analysis(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    model: str = "last_touch",
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, end = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, end)

    if model == "direct":
        sessions_rows = db.execute(
            select(
                func.count().label("visits"),
            )
            .where(
                TrackingSession.brand_id == brand_id,
                TrackingSession.started_at >= start_at,
                TrackingSession.started_at < end_at,
                TrackingSession.utm_source == "",
                TrackingSession.utm_medium == "",
                TrackingSession.landing_referrer_host == "",
            )
        ).one()
        visits_map: dict[tuple[str, str, str], int] = {
            ("direct", "direct", ""): int(sessions_rows.visits or 0)
        }
    else:
        src_col, med_col, camp_col = _session_touch_columns(model)
        visits_map = {}
        for row in db.execute(
            select(src_col, med_col, camp_col, func.count().label("visits"))
            .where(
                TrackingSession.brand_id == brand_id,
                TrackingSession.started_at >= start_at,
                TrackingSession.started_at < end_at,
            )
            .group_by(src_col, med_col, camp_col)
        ).all():
            visits_map[(row[0] or "", row[1] or "", row[2] or "")] = int(row.visits)

    conversion_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    rows = db.execute(
        select(
            ConversionAttribution.attributed_source,
            ConversionAttribution.attributed_medium,
            ConversionAttribution.attributed_campaign,
            func.count().label("conversions"),
            func.sum(ConversionAttribution.attributed_value).label("value_sum"),
            func.count(ConversionAttribution.attributed_value).label("value_count"),
        )
        .where(
            ConversionAttribution.brand_id == brand_id,
            ConversionAttribution.attribution_model == model,
            ConversionAttribution.created_at >= start_at,
            ConversionAttribution.created_at < end_at,
        )
        .group_by(
            ConversionAttribution.attributed_source,
            ConversionAttribution.attributed_medium,
            ConversionAttribution.attributed_campaign,
        )
    ).all()
    for row in rows:
        key = (row[0] or "", row[1] or "", row[2] or "")
        conversion_map[key] = {
            "conversions": int(row.conversions or 0),
            "value_sum": _decimal(row.value_sum) if int(row.value_count or 0) else None,
        }

    keys = set(visits_map) | set(conversion_map)
    items: list[dict[str, Any]] = []
    unattributed_conversions = 0
    for key in keys:
        source, medium, campaign = key
        visits = visits_map.get(key, 0)
        conv = conversion_map.get(key, {"conversions": 0, "value_sum": None})
        is_unattributed = not source and not medium
        if is_unattributed:
            unattributed_conversions += int(conv["conversions"])
        items.append(
            {
                "attributed_source": source or "(未归因)",
                "attributed_medium": medium,
                "attributed_campaign": campaign,
                "visits": visits,
                "conversions": int(conv["conversions"]),
                "conversion_rate": (conv["conversions"] / visits) if visits else None,
                "conversion_value": conv["value_sum"],
                "unattributed": is_unattributed,
            }
        )
    items.sort(key=lambda item: (item["conversions"], item["visits"]), reverse=True)
    total_conversions = db.scalar(
        select(func.count())
        .select_from(ConversionAttribution)
        .where(
            ConversionAttribution.brand_id == brand_id,
            ConversionAttribution.attribution_model == model,
            ConversionAttribution.created_at >= start_at,
            ConversionAttribution.created_at < end_at,
        )
    ) or 0
    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": end,
        "attribution_model": model,
        "items": items[:limit],
        "total_conversions": int(total_conversions),
        "unattributed_conversions": unattributed_conversions,
        "total_visits": sum(visits_map.values()),
        "note": (
            "不同归因模型下的转化数不可相加；unattributed 表示没有可归因触点，"
            "不代表数据缺失以外的任何业务结论"
        ),
    }


# ============================================================
# 内容 / 活动效果
# ============================================================

def content_performance(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, end = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, end)
    base = [
        TrackingEvent.brand_id == brand_id,
        TrackingEvent.event_time >= start_at,
        TrackingEvent.event_time < end_at,
    ]
    rows = db.execute(
        select(
            TrackingEvent.content_asset_id,
            func.count(func.distinct(TrackingEvent.session_id)).label("sessions"),
            func.count(func.distinct(TrackingEvent.visitor_id)).label("visitors"),
            func.count().filter(TrackingEvent.event_type == "page_view").label("page_views"),
            func.count().filter(TrackingEvent.is_conversion.is_(True)).label("conversions"),
            func.sum(TrackingEvent.conversion_value).label("value_sum"),
            func.count(TrackingEvent.conversion_value).label("value_count"),
        )
        .where(*base, TrackingEvent.content_asset_id.is_not(None))
        .group_by(TrackingEvent.content_asset_id)
    ).all()
    items = []
    for row in rows:
        asset = db.get(ContentAsset, row.content_asset_id)
        sessions = int(row.sessions or 0)
        conversions = int(row.conversions or 0)
        items.append(
            {
                "content_asset_id": row.content_asset_id,
                "asset_title": asset.title if asset else None,
                "sessions": sessions,
                "visitors": int(row.visitors or 0),
                "page_views": int(row.page_views or 0),
                "conversions": conversions,
                "conversion_rate": (conversions / sessions) if sessions else None,
                "conversion_value": _decimal(row.value_sum) if int(row.value_count or 0) else None,
            }
        )
    items.sort(key=lambda item: (item["conversions"], item["page_views"]), reverse=True)
    unattributed_events = db.scalar(
        select(func.count())
        .select_from(TrackingEvent)
        .where(*base, TrackingEvent.content_asset_id.is_(None))
    ) or 0
    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": end,
        "items": items,
        "unattributed_event_count": int(unattributed_events),
        "note": (
            "只统计已确认页面映射的内容资产；未匹配到真实内容的事件保留在未归因数量中，"
            "不按标题相似度自动归属"
        ),
    }


def campaign_performance(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, end = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, end)
    base = [
        TrackingEvent.brand_id == brand_id,
        TrackingEvent.event_time >= start_at,
        TrackingEvent.event_time < end_at,
    ]
    rows = db.execute(
        select(
            TrackingEvent.campaign_id,
            func.count(func.distinct(TrackingEvent.session_id)).label("sessions"),
            func.count().filter(TrackingEvent.event_type == "page_view").label("page_views"),
            func.count().filter(TrackingEvent.is_conversion.is_(True)).label("conversions"),
            func.sum(TrackingEvent.conversion_value).label("value_sum"),
            func.count(TrackingEvent.conversion_value).label("value_count"),
        )
        .where(*base, TrackingEvent.campaign_id.is_not(None))
        .group_by(TrackingEvent.campaign_id)
    ).all()
    items = []
    for row in rows:
        campaign = db.get(GrowthCampaign, row.campaign_id)
        sessions = int(row.sessions or 0)
        conversions = int(row.conversions or 0)
        items.append(
            {
                "campaign_id": row.campaign_id,
                "campaign_name": campaign.name if campaign else None,
                "campaign_status": campaign.status if campaign else None,
                "sessions": sessions,
                "page_views": int(row.page_views or 0),
                "conversions": conversions,
                "conversion_rate": (conversions / sessions) if sessions else None,
                "conversion_value": _decimal(row.value_sum) if int(row.value_count or 0) else None,
            }
        )
    items.sort(key=lambda item: (item["conversions"], item["sessions"]), reverse=True)
    unattributed = db.scalar(
        select(func.count())
        .select_from(TrackingEvent)
        .where(*base, TrackingEvent.campaign_id.is_(None))
    ) or 0
    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": end,
        "items": items,
        "unattributed_event_count": int(unattributed),
        "note": "活动归属只使用真实 GrowthCampaign 与 UTM 追踪链接的匹配结果",
    }


# ============================================================
# 隐私：访客数据删除与保留期清理
# ============================================================

def delete_visitor_data(
    db: Session, auth: AuthContext, *, brand_id: uuid.UUID, visitor_id: str
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    events = db.scalars(
        select(TrackingEvent.id).where(
            TrackingEvent.brand_id == brand_id, TrackingEvent.visitor_id == visitor_id
        )
    ).all()
    attributions = db.scalars(
        select(ConversionAttribution.id).where(
            ConversionAttribution.brand_id == brand_id,
            ConversionAttribution.visitor_id == visitor_id,
        )
    ).all()
    sessions = db.scalars(
        select(TrackingSession.id).where(
            TrackingSession.brand_id == brand_id, TrackingSession.visitor_id == visitor_id
        )
    ).all()
    visitors = db.scalars(
        select(TrackingVisitor.id).where(
            TrackingVisitor.brand_id == brand_id, TrackingVisitor.visitor_id == visitor_id
        )
    ).all()
    if not (events or attributions or sessions or visitors):
        raise NotFoundError("访客追踪数据", visitor_id)
    db.execute(
        delete(ConversionAttribution).where(
            ConversionAttribution.brand_id == brand_id,
            ConversionAttribution.visitor_id == visitor_id,
        )
    )
    db.execute(
        delete(TrackingEvent).where(
            TrackingEvent.brand_id == brand_id, TrackingEvent.visitor_id == visitor_id
        )
    )
    db.execute(
        delete(TrackingSession).where(
            TrackingSession.brand_id == brand_id, TrackingSession.visitor_id == visitor_id
        )
    )
    db.execute(
        delete(TrackingVisitor).where(
            TrackingVisitor.brand_id == brand_id, TrackingVisitor.visitor_id == visitor_id
        )
    )
    db.commit()
    return {
        "visitor_id": visitor_id,
        "deleted_events": len(events),
        "deleted_attributions": len(attributions),
        "deleted_sessions": len(sessions),
        "deleted_visitors": len(visitors),
    }


def purge_expired_data(db: Session, *, brand_id: uuid.UUID | None = None) -> dict[str, Any]:
    """按各属性的保留期删除过期事件/会话/访客。返回真实删除行数。"""
    stmt = select(TrackingProperty)
    if brand_id is not None:
        stmt = stmt.where(TrackingProperty.brand_id == brand_id)
    props = db.scalars(stmt).all()
    now = _now()
    total = {"events": 0, "sessions": 0, "visitors": 0}
    for prop in props:
        retention_days = ingest_mod.property_config(prop)["retention_days"]
        cutoff = now - timedelta(days=retention_days)
        event_result = db.execute(
            delete(TrackingEvent).where(
                TrackingEvent.property_id == prop.id, TrackingEvent.event_time < cutoff
            )
        )
        session_result = db.execute(
            delete(TrackingSession).where(
                TrackingSession.property_id == prop.id, TrackingSession.started_at < cutoff
            )
        )
        visitor_result = db.execute(
            delete(TrackingVisitor).where(
                TrackingVisitor.property_id == prop.id, TrackingVisitor.last_seen_at < cutoff
            )
        )
        total["events"] += int(event_result.rowcount or 0)
        total["sessions"] += int(session_result.rowcount or 0)
        total["visitors"] += int(visitor_result.rowcount or 0)
    db.commit()
    return total


def purge_all_brands() -> dict[str, Any]:
    """Worker 入口：按品牌逐个执行保留期清理，单品牌失败不影响其它品牌。"""
    with SessionLocal() as db:
        brand_ids = db.scalars(select(Brand.id)).all()
    totals = {"events": 0, "sessions": 0, "visitors": 0, "failed": 0}
    for brand_id in brand_ids:
        with SessionLocal() as db:
            try:
                result = purge_expired_data(db, brand_id=brand_id)
                for key in ("events", "sessions", "visitors"):
                    totals[key] += result[key]
            except Exception:
                db.rollback()
                totals["failed"] += 1
    return totals


def resolve_asset_for_page(db: Session, brand_id: uuid.UUID, page_url: str) -> tuple[uuid.UUID | None, dict]:
    """对外暴露的内容映射查询（供联调与诊断使用）。"""
    return resolve_content_asset(db, brand_id, page_url)
