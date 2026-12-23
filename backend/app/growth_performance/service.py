"""P4-M15 增长表现分析与资源投入决策服务。

统一入口：时间范围、品牌范围、数据来源、归因模型、成本与回报口径。

硬性口径（任何改动都必须保持）：
- 实际投入只来自 `CampaignSpend` 真实记录，计划预算 `GrowthCampaign.budget_amount` 永不参与 ROI；
- 第一方转化与 GA4 转化分别统计，不做相加；不同归因模型的结果同样不可相加；
- 未配置转化价值时返回 NULL（不折算 0）；分母为零、币种不一致时 CPA/ROI/ROAS 返回 NULL 并说明原因；
- 渠道/内容级投入只在投入记录显式关联时才存在，绝不把活动总支出平均分摊；
- 内容与活动归属只使用已确认页面映射和真实 `campaign_id`，不按标题相似度推断。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.analytics.url_utils import InvalidUrlError, normalize_url, path_key_of_normalized
from app.auth.context import AuthContext
from app.core.exceptions import AppError, NotFoundError
from app.growth_performance import rules
from app.models import (
    AnalyticsConnection,
    AnalyticsPageMapping,
    Brand,
    CampaignContent,
    CampaignSpend,
    CampaignSpendHistory,
    ContentAsset,
    ConversionAttribution,
    ConversionDefinition,
    GrowthCampaign,
    GrowthDecision,
    GrowthDecisionHistory,
    PublishingRecord,
    SearchPerformanceDaily,
    SEOOptimizationTask,
    TrackingEvent,
    TrackingProperty,
    TrackingSession,
    WebAnalyticsDaily,
)
from app.models.content_schedule import ContentSchedule
from app.tracking.service import _session_touch_columns as _touch_columns

DEFAULT_RANGE_DAYS = 28
_UNSET = object()

SPEND_CATEGORY_LABELS = {
    "content_production": "内容生产",
    "paid_media": "付费推广",
    "seo_geo": "SEO/GEO",
    "agency": "外部服务",
    "tools": "软件与工具",
    "labor": "人工",
    "other": "其他",
}
DECISION_TYPE_LABELS = {
    "increase_investment": "增加投入",
    "maintain_investment": "维持投入",
    "reduce_investment": "减少投入",
    "pause_and_observe": "暂停观察",
    "produce_more_content": "继续生产内容",
    "optimize_existing_content": "优化现有内容",
    "investigate_data": "先核查数据",
}
DECISION_STATUS_LABELS = {
    "draft": "草稿",
    "pending_review": "待审核",
    "approved": "已批准",
    "rejected": "已驳回",
    "completed": "已完成",
    "cancelled": "已取消",
}
DECISION_OPEN_STATUSES = ("draft", "pending_review", "approved")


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


def _money(value: Any) -> float | None:
    if value is None:
        return None
    return float(Decimal(str(value)))


def _rate(numerator: Any, denominator: Any) -> float | None:
    if numerator is None or denominator in (None, 0):
        return None
    return float(Decimal(str(numerator)) / Decimal(str(denominator)))


def _add_reason(returns: dict[str, Any], reason: str) -> dict[str, Any]:
    if reason not in returns["unavailable_reasons"]:
        returns["unavailable_reasons"].append(reason)
    return returns


# ============================================================
# 数据状态
# ============================================================

def _tracking_state(db: Session, brand_id: uuid.UUID, start_at: datetime, end_at: datetime) -> dict[str, Any]:
    property_count = int(
        db.scalar(
            select(func.count()).select_from(TrackingProperty).where(TrackingProperty.brand_id == brand_id)
        )
        or 0
    )
    last_event_at = db.scalar(
        select(func.max(TrackingEvent.received_at)).where(TrackingEvent.brand_id == brand_id)
    )
    events_in_range = int(
        db.scalar(
            select(func.count())
            .select_from(TrackingEvent)
            .where(
                TrackingEvent.brand_id == brand_id,
                TrackingEvent.event_time >= start_at,
                TrackingEvent.event_time < end_at,
            )
        )
        or 0
    )
    if property_count == 0:
        state = rules.STATE_NOT_CONNECTED
    elif events_in_range == 0:
        state = rules.STATE_NO_DATA
    else:
        state = rules.STATE_AVAILABLE
    return {
        "state": state,
        "property_count": property_count,
        "events_in_range": events_in_range,
        "last_event_at": last_event_at,
        "source": "first_party_tracking",
        "note": "第一方追踪事件独立统计，不与 GA4 数据相加",
    }


def _connection_state(
    db: Session, brand_id: uuid.UUID, provider: str, begin: date, end: date
) -> dict[str, Any]:
    rows = db.scalars(
        select(AnalyticsConnection).where(
            AnalyticsConnection.brand_id == brand_id,
            AnalyticsConnection.provider == provider,
        )
    ).all()
    connected = [row for row in rows if row.connection_status == "connected"]
    last_sync_at = max((row.last_sync_at for row in rows if row.last_sync_at), default=None)
    if provider == "google_search_console":
        has_rows = bool(
            db.scalar(
                select(func.count())
                .select_from(SearchPerformanceDaily)
                .where(
                    SearchPerformanceDaily.brand_id == brand_id,
                    SearchPerformanceDaily.date >= begin,
                    SearchPerformanceDaily.date <= end,
                )
                .limit(1)
            )
        )
    else:
        has_rows = bool(
            db.scalar(
                select(func.count())
                .select_from(WebAnalyticsDaily)
                .where(
                    WebAnalyticsDaily.brand_id == brand_id,
                    WebAnalyticsDaily.date >= begin,
                    WebAnalyticsDaily.date <= end,
                )
                .limit(1)
            )
        )
    if not connected and not has_rows:
        state = rules.STATE_NOT_CONNECTED
    elif not has_rows:
        state = rules.STATE_NO_DATA
    else:
        state = rules.STATE_AVAILABLE
    return {
        "state": state,
        "provider": provider,
        "connection_count": len(rows),
        "connected_count": len(connected),
        "last_sync_at": last_sync_at,
        "last_error": next((row.last_error for row in rows if row.last_error), None),
    }


# ============================================================
# 投入记录
# ============================================================

def _spend_snapshot(row: CampaignSpend) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "campaign_id": str(row.campaign_id) if row.campaign_id else None,
        "content_asset_id": str(row.content_asset_id) if row.content_asset_id else None,
        "spend_category": row.spend_category,
        "amount": str(Decimal(row.amount).quantize(Decimal("0.01"))),
        "currency": row.currency,
        "occurred_at": row.occurred_at.isoformat() if row.occurred_at else None,
        "source_kind": row.source_kind,
        "source_reference": row.source_reference,
        "description": row.description,
        "evidence_reference": row.evidence_reference,
        "channel_source": row.channel_source,
        "channel_medium": row.channel_medium,
        "channel_campaign": row.channel_campaign,
        "recorded_by": row.recorded_by,
    }


def serialize_spend(row: CampaignSpend, campaign_name: str | None = None) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "campaign_id": row.campaign_id,
        "campaign_name": campaign_name,
        "content_asset_id": row.content_asset_id,
        "spend_category": row.spend_category,
        "spend_category_label": SPEND_CATEGORY_LABELS.get(row.spend_category, row.spend_category),
        "amount": _money(row.amount),
        "currency": row.currency,
        "occurred_at": row.occurred_at,
        "source_kind": row.source_kind,
        "source_reference": row.source_reference,
        "description": row.description,
        "evidence_reference": row.evidence_reference,
        "channel_source": row.channel_source,
        "channel_medium": row.channel_medium,
        "channel_campaign": row.channel_campaign,
        "recorded_by": row.recorded_by,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _spend_history(
    db: Session,
    *,
    brand_id: uuid.UUID,
    spend_id: uuid.UUID | None,
    campaign_id: uuid.UUID | None,
    action: str,
    actor: str,
    note: str,
    before: dict[str, Any],
    after: dict[str, Any],
) -> None:
    db.add(
        CampaignSpendHistory(
            spend_id=spend_id,
            brand_id=brand_id,
            campaign_id=campaign_id,
            action=action,
            actor=actor,
            note=note,
            before_snapshot=before,
            after_snapshot=after,
        )
    )


def _currency_or_422(value: str) -> str:
    currency = (value or "").strip().upper()
    if not currency or len(currency) > 10 or not currency.isalnum():
        raise ApiException(422, "INVALID_CURRENCY", "币种必须是 1-10 位字母数字代码，例如 CNY / USD")
    return currency


def _resolve_campaign_ref(db: Session, brand_id: uuid.UUID, campaign_id: uuid.UUID | None) -> GrowthCampaign | None:
    if campaign_id is None:
        return None
    campaign = db.get(GrowthCampaign, campaign_id)
    if campaign is None:
        raise ApiException(404, "CAMPAIGN_NOT_FOUND", "活动不存在")
    if campaign.brand_id != brand_id:
        raise ApiException(409, "CROSS_BRAND_CAMPAIGN", "活动不属于当前品牌，禁止跨品牌记录投入")
    return campaign


def _resolve_asset_ref(db: Session, brand_id: uuid.UUID, asset_id: uuid.UUID | None) -> ContentAsset | None:
    if asset_id is None:
        return None
    asset = db.get(ContentAsset, asset_id)
    if asset is None:
        raise ApiException(404, "CONTENT_ASSET_NOT_FOUND", "内容资产不存在")
    if asset.brand_id != brand_id:
        raise ApiException(409, "CROSS_BRAND_CONTENT", "内容资产不属于当前品牌，禁止跨品牌记录投入")
    return asset


def _spend_totals(
    db: Session,
    brand_id: uuid.UUID,
    start_at: datetime,
    end_at: datetime,
    *,
    campaign_id: Any = _UNSET,
    content_asset_id: uuid.UUID | None = None,
    channel: tuple[str, str, str] | None = None,
) -> dict[str, Any]:
    """真实投入合计；多币种时返回分币种明细，绝不直接相加。"""
    stmt = (
        select(
            CampaignSpend.currency.label("currency"),
            func.sum(CampaignSpend.amount).label("amount"),
            func.count().label("records"),
        )
        .where(
            CampaignSpend.brand_id == brand_id,
            CampaignSpend.occurred_at >= start_at,
            CampaignSpend.occurred_at < end_at,
        )
        .group_by(CampaignSpend.currency)
    )
    if campaign_id is not _UNSET:
        stmt = stmt.where(CampaignSpend.campaign_id == campaign_id)
    if content_asset_id is not None:
        stmt = stmt.where(CampaignSpend.content_asset_id == content_asset_id)
    if channel is not None:
        source, medium, campaign = channel
        stmt = stmt.where(
            func.coalesce(CampaignSpend.channel_source, "") == source,
            func.coalesce(CampaignSpend.channel_medium, "") == medium,
            func.coalesce(CampaignSpend.channel_campaign, "") == campaign,
        )
    rows = db.execute(stmt).all()
    by_currency = [
        {"currency": row.currency, "amount": _money(row.amount), "records": int(row.records or 0)}
        for row in rows
        if row.currency
    ]
    by_currency.sort(key=lambda item: item["currency"])
    record_count = sum(item["records"] for item in by_currency)
    if not by_currency:
        return {
            "amount": None,
            "currency": None,
            "by_currency": [],
            "record_count": 0,
            "data_state": rules.STATE_NO_DATA,
        }
    if len(by_currency) > 1:
        return {
            "amount": None,
            "currency": None,
            "by_currency": by_currency,
            "record_count": record_count,
            "data_state": rules.STATE_MULTI_CURRENCY,
        }
    return {
        "amount": by_currency[0]["amount"],
        "currency": by_currency[0]["currency"],
        "by_currency": by_currency,
        "record_count": record_count,
        "data_state": rules.STATE_AVAILABLE,
    }


def list_spend(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    campaign_id: uuid.UUID | None = None,
    spend_category: str | None = None,
    currency: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, finish = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, finish)
    stmt = select(CampaignSpend).where(
        CampaignSpend.brand_id == brand_id,
        CampaignSpend.occurred_at >= start_at,
        CampaignSpend.occurred_at < end_at,
    )
    if campaign_id is not None:
        _resolve_campaign_ref(db, brand_id, campaign_id)
        stmt = stmt.where(CampaignSpend.campaign_id == campaign_id)
    if spend_category:
        stmt = stmt.where(CampaignSpend.spend_category == spend_category)
    if currency:
        stmt = stmt.where(CampaignSpend.currency == currency.strip().upper())
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(CampaignSpend.occurred_at.desc(), CampaignSpend.created_at.desc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
    ).all()
    campaign_ids = {row.campaign_id for row in rows if row.campaign_id}
    names = {
        row.id: row.name
        for row in db.scalars(select(GrowthCampaign).where(GrowthCampaign.id.in_(campaign_ids))).all()
    } if campaign_ids else {}
    totals = _spend_totals(db, brand_id, start_at, end_at)
    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": finish,
        "items": [serialize_spend(row, names.get(row.campaign_id)) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "totals": totals,
        "note": "实际投入来自真实投入记录；活动计划预算不计入实际成本",
    }


def create_spend(db: Session, auth: AuthContext, payload: dict[str, Any]) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, payload["brand_id"])
    campaign = _resolve_campaign_ref(db, brand_id, payload.get("campaign_id"))
    asset = _resolve_asset_ref(db, brand_id, payload.get("content_asset_id"))
    amount = Decimal(str(payload["amount"]))
    if amount < 0:
        raise ApiException(422, "INVALID_AMOUNT", "投入金额必须大于等于 0")
    row = CampaignSpend(
        brand_id=brand_id,
        campaign_id=campaign.id if campaign else None,
        content_asset_id=asset.id if asset else None,
        spend_category=payload.get("spend_category") or "other",
        amount=amount,
        currency=_currency_or_422(payload["currency"]),
        occurred_at=payload["occurred_at"],
        source_kind=payload.get("source_kind") or "manual",
        source_reference=(payload.get("source_reference") or "").strip(),
        description=(payload.get("description") or "").strip(),
        evidence_reference=payload.get("evidence_reference") or None,
        channel_source=_clean_channel(payload.get("channel_source")),
        channel_medium=_clean_channel(payload.get("channel_medium")),
        channel_campaign=_clean_channel(payload.get("channel_campaign")),
        recorded_by=_actor(auth),
    )
    db.add(row)
    db.flush()
    _spend_history(
        db,
        brand_id=brand_id,
        spend_id=row.id,
        campaign_id=row.campaign_id,
        action="created",
        actor=row.recorded_by,
        note=(payload.get("note") or "").strip(),
        before={},
        after=_spend_snapshot(row),
    )
    db.commit()
    db.refresh(row)
    return serialize_spend(row, campaign.name if campaign else None)


def _clean_channel(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _spend_row_or_404(db: Session, auth: AuthContext, spend_id: uuid.UUID) -> CampaignSpend:
    row = db.get(CampaignSpend, spend_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("投入记录", str(spend_id))
    return row


def update_spend(
    db: Session, auth: AuthContext, spend_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    row = _spend_row_or_404(db, auth, spend_id)
    before = _spend_snapshot(row)
    campaign = None
    if "campaign_id" in payload:
        campaign = _resolve_campaign_ref(db, row.brand_id, payload["campaign_id"])
        row.campaign_id = campaign.id if campaign else None
    if "content_asset_id" in payload:
        asset = _resolve_asset_ref(db, row.brand_id, payload["content_asset_id"])
        row.content_asset_id = asset.id if asset else None
    if payload.get("spend_category") is not None:
        row.spend_category = payload["spend_category"]
    if payload.get("amount") is not None:
        amount = Decimal(str(payload["amount"]))
        if amount < 0:
            raise ApiException(422, "INVALID_AMOUNT", "投入金额必须大于等于 0")
        row.amount = amount
    if payload.get("currency") is not None:
        row.currency = _currency_or_422(payload["currency"])
    if payload.get("occurred_at") is not None:
        row.occurred_at = payload["occurred_at"]
    if payload.get("source_kind") is not None:
        row.source_kind = payload["source_kind"]
    for field in ("source_reference", "description"):
        if payload.get(field) is not None:
            setattr(row, field, str(payload[field]).strip())
    if "evidence_reference" in payload:
        row.evidence_reference = payload["evidence_reference"] or None
    for field in ("channel_source", "channel_medium", "channel_campaign"):
        if field in payload:
            setattr(row, field, _clean_channel(payload[field]))
    db.flush()
    _spend_history(
        db,
        brand_id=row.brand_id,
        spend_id=row.id,
        campaign_id=row.campaign_id,
        action="updated",
        actor=_actor(auth),
        note=(payload.get("note") or "").strip(),
        before=before,
        after=_spend_snapshot(row),
    )
    db.commit()
    db.refresh(row)
    if campaign is None and row.campaign_id:
        campaign = db.get(GrowthCampaign, row.campaign_id)
    return serialize_spend(row, campaign.name if campaign else None)


def delete_spend(db: Session, auth: AuthContext, spend_id: uuid.UUID) -> dict[str, Any]:
    row = _spend_row_or_404(db, auth, spend_id)
    snapshot = _spend_snapshot(row)
    _spend_history(
        db,
        brand_id=row.brand_id,
        spend_id=row.id,
        campaign_id=row.campaign_id,
        action="deleted",
        actor=_actor(auth),
        note="删除投入记录",
        before=snapshot,
        after={},
    )
    db.flush()
    db.delete(row)
    db.commit()
    return {"id": spend_id, "deleted": True, "snapshot": snapshot}


def spend_history(db: Session, auth: AuthContext, spend_id: uuid.UUID) -> dict[str, Any]:
    row = _spend_row_or_404(db, auth, spend_id)
    rows = db.scalars(
        select(CampaignSpendHistory)
        .where(CampaignSpendHistory.spend_id == row.id)
        .order_by(CampaignSpendHistory.created_at.desc())
    ).all()
    return {
        "spend_id": row.id,
        "items": [
            {
                "id": item.id,
                "action": item.action,
                "actor": item.actor,
                "note": item.note,
                "before_snapshot": item.before_snapshot,
                "after_snapshot": item.after_snapshot,
                "created_at": item.created_at,
            }
            for item in rows
        ],
    }


# ============================================================
# 第一方 / 归因基础指标
# ============================================================

def _tracking_totals(
    db: Session,
    brand_id: uuid.UUID,
    start_at: datetime,
    end_at: datetime,
    *,
    campaign_id: uuid.UUID | None = None,
    content_asset_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    base = [
        TrackingEvent.brand_id == brand_id,
        TrackingEvent.event_time >= start_at,
        TrackingEvent.event_time < end_at,
    ]
    if campaign_id is not None:
        base.append(TrackingEvent.campaign_id == campaign_id)
    if content_asset_id is not None:
        base.append(TrackingEvent.content_asset_id == content_asset_id)
    row = db.execute(
        select(
            func.count(func.distinct(TrackingEvent.visitor_id)).label("visitors"),
            func.count(func.distinct(TrackingEvent.session_id)).label("sessions"),
            func.count().filter(TrackingEvent.event_type == "page_view").label("page_views"),
            func.count().filter(TrackingEvent.is_conversion.is_(True)).label("conversions"),
            func.count().label("events"),
        ).where(*base)
    ).one()
    return {
        "events": int(row.events or 0),
        "visitors": int(row.visitors or 0),
        "sessions": int(row.sessions or 0),
        "page_views": int(row.page_views or 0),
        "conversions": int(row.conversions or 0),
    }


def _attribution_totals(
    db: Session,
    brand_id: uuid.UUID,
    model: str,
    start_at: datetime,
    end_at: datetime,
    *,
    campaign_id: uuid.UUID | None = None,
    content_asset_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    filters = [
        ConversionAttribution.brand_id == brand_id,
        ConversionAttribution.attribution_model == model,
        ConversionAttribution.created_at >= start_at,
        ConversionAttribution.created_at < end_at,
    ]
    if campaign_id is not None:
        filters.append(ConversionAttribution.campaign_id == campaign_id)
    if content_asset_id is not None:
        filters.append(ConversionAttribution.content_asset_id == content_asset_id)
    attributed_filter = or_(
        ConversionAttribution.attributed_source != "",
        ConversionAttribution.attributed_medium != "",
    )
    row = db.execute(
        select(
            func.count().filter(attributed_filter).label("conversions"),
            func.sum(ConversionAttribution.attributed_value)
            .filter(attributed_filter)
            .label("value_sum"),
            func.count(ConversionAttribution.attributed_value)
            .filter(attributed_filter)
            .label("value_count"),
        ).where(*filters)
    ).one()
    unattributed = db.scalar(
        select(func.count())
        .select_from(ConversionAttribution)
        .where(
            *filters,
            ConversionAttribution.attributed_source == "",
            ConversionAttribution.attributed_medium == "",
        )
    ) or 0
    value_count = int(row.value_count or 0)
    return {
        "conversions": int(row.conversions or 0),
        "value": _money(row.value_sum) if value_count else None,
        "value_count": value_count,
        "unattributed_conversions": int(unattributed),
    }


def _value_currency(db: Session, brand_id: uuid.UUID, start_at: datetime, end_at: datetime) -> dict[str, Any]:
    """转化价值币种取自本期产生转化的转化目标配置；多币种或未配置时不可计算 ROI。"""
    names = set(
        db.scalars(
            select(TrackingEvent.event_name)
            .where(
                TrackingEvent.brand_id == brand_id,
                TrackingEvent.is_conversion.is_(True),
                TrackingEvent.event_time >= start_at,
                TrackingEvent.event_time < end_at,
            )
            .distinct()
        ).all()
    )
    if not names:
        return {"currency": None, "reason": "NO_CONVERSIONS", "currencies": []}
    definitions = db.scalars(
        select(ConversionDefinition).where(
            ConversionDefinition.brand_id == brand_id,
            ConversionDefinition.event_name.in_(names),
        )
    ).all()
    currencies = sorted(
        {
            str((definition.value_configuration or {}).get("currency") or "").strip().upper()
            for definition in definitions
            if str((definition.value_configuration or {}).get("currency") or "").strip()
        }
    )
    if not currencies:
        return {"currency": None, "reason": "VALUE_CURRENCY_MISSING", "currencies": []}
    if len(currencies) > 1:
        return {"currency": "MIXED", "reason": "MULTI_CURRENCY_VALUE", "currencies": currencies}
    return {"currency": currencies[0], "reason": "OK", "currencies": currencies}


# ============================================================
# 外部数据（GSC / GA4 分列，不合并）
# ============================================================

def _search_rows(db: Session, brand_id: uuid.UUID, begin: date, end: date) -> list[Any]:
    return db.execute(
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
            SearchPerformanceDaily.date >= begin,
            SearchPerformanceDaily.date <= end,
            SearchPerformanceDaily.page != "",
            SearchPerformanceDaily.query == "",
            SearchPerformanceDaily.device == "",
            SearchPerformanceDaily.country == "",
        )
        .group_by(SearchPerformanceDaily.page)
    ).all()


def _web_rows(db: Session, brand_id: uuid.UUID, begin: date, end: date) -> list[Any]:
    return db.execute(
        select(
            WebAnalyticsDaily.page_path.label("page_path"),
            func.coalesce(func.sum(WebAnalyticsDaily.sessions), 0).label("sessions"),
            func.coalesce(func.sum(WebAnalyticsDaily.total_users), 0).label("users"),
            func.coalesce(func.sum(WebAnalyticsDaily.page_views), 0).label("page_views"),
        )
        .where(
            WebAnalyticsDaily.brand_id == brand_id,
            WebAnalyticsDaily.date >= begin,
            WebAnalyticsDaily.date <= end,
            WebAnalyticsDaily.page_path != "",
            WebAnalyticsDaily.source == "",
            WebAnalyticsDaily.medium == "",
            WebAnalyticsDaily.device_category == "",
            WebAnalyticsDaily.country == "",
        )
        .group_by(WebAnalyticsDaily.page_path)
    ).all()


def _brand_web_totals(db: Session, brand_id: uuid.UUID, begin: date, end: date) -> dict[str, Any]:
    row = db.execute(
        select(
            func.coalesce(func.sum(WebAnalyticsDaily.sessions), 0).label("sessions"),
            func.coalesce(func.sum(WebAnalyticsDaily.total_users), 0).label("users"),
            func.coalesce(func.sum(WebAnalyticsDaily.page_views), 0).label("page_views"),
            func.coalesce(func.sum(WebAnalyticsDaily.conversions), 0).label("conversions"),
        ).where(
            WebAnalyticsDaily.brand_id == brand_id,
            WebAnalyticsDaily.date >= begin,
            WebAnalyticsDaily.date <= end,
            WebAnalyticsDaily.page_path == "",
            WebAnalyticsDaily.source == "",
            WebAnalyticsDaily.medium == "",
            WebAnalyticsDaily.device_category == "",
            WebAnalyticsDaily.country == "",
        )
    ).one()
    return {
        "sessions": int(row.sessions or 0),
        "users": int(row.users or 0),
        "page_views": int(row.page_views or 0),
        "conversions": _money(row.conversions) or 0.0,
    }


def _brand_search_totals(db: Session, brand_id: uuid.UUID, begin: date, end: date) -> dict[str, Any]:
    rows = _search_rows(db, brand_id, begin, end)
    clicks = sum(int(row.clicks or 0) for row in rows)
    impressions = sum(int(row.impressions or 0) for row in rows)
    weighted = sum(float(row.weighted_position or 0) for row in rows)
    return {
        "clicks": clicks,
        "impressions": impressions,
        "ctr": _rate(clicks, impressions),
        "average_position": round(weighted / impressions, 2) if impressions else None,
        "page_count": len(rows),
    }


def _analytics_by_asset(
    db: Session, brand_id: uuid.UUID, begin: date, end: date
) -> dict[str, Any]:
    """按已确认页面映射把 GSC / GA4 数据归到内容资产；未匹配页面单独计数。"""
    mappings = db.scalars(
        select(AnalyticsPageMapping).where(
            AnalyticsPageMapping.brand_id == brand_id,
            AnalyticsPageMapping.match_status == "confirmed",
        )
    ).all()
    assets: dict[uuid.UUID, dict[str, Any]] = {}
    url_to_asset: dict[str, uuid.UUID] = {}
    path_to_asset: dict[str, uuid.UUID] = {}
    for mapping in mappings:
        entry = assets.setdefault(
            mapping.content_asset_id,
            {
                "urls": set(),
                "clicks": 0,
                "impressions": 0,
                "weighted_position": 0.0,
                "sessions": 0,
                "users": 0,
                "page_views": 0,
                "matched_search_urls": 0,
                "matched_web_paths": 0,
            },
        )
        entry["urls"].add(mapping.normalized_url)
        path = path_key_of_normalized(mapping.normalized_url)
        url_to_asset[mapping.normalized_url] = mapping.content_asset_id
        if path:
            path_to_asset[path] = mapping.content_asset_id

    unmatched_search: set[str] = set()
    for row in _search_rows(db, brand_id, begin, end):
        normalized = _safe_normalize(row.page)
        asset_id = url_to_asset.get(normalized) or path_to_asset.get(
            path_key_of_normalized(normalized) if normalized else ""
        )
        if asset_id is None:
            if normalized:
                unmatched_search.add(normalized)
            continue
        entry = assets[asset_id]
        entry["clicks"] += int(row.clicks or 0)
        entry["impressions"] += int(row.impressions or 0)
        entry["weighted_position"] += float(row.weighted_position or 0)
        entry["matched_search_urls"] += 1

    unmatched_web: set[str] = set()
    for row in _web_rows(db, brand_id, begin, end):
        path = path_key_of_normalized(row.page_path) if str(row.page_path or "").startswith("http") else str(row.page_path or "")
        key = path.rstrip("/") if len(path) > 1 else path
        asset_id = path_to_asset.get(key)
        if asset_id is None:
            if key:
                unmatched_web.add(key)
            continue
        entry = assets[asset_id]
        entry["sessions"] += int(row.sessions or 0)
        entry["users"] += int(row.users or 0)
        entry["page_views"] += int(row.page_views or 0)
        entry["matched_web_paths"] += 1

    for entry in assets.values():
        impressions = entry["impressions"]
        entry["ctr"] = round(entry["clicks"] / impressions, 6) if impressions else None
        entry["average_position"] = (
            round(entry["weighted_position"] / impressions, 2) if impressions else None
        )
        entry["urls"] = sorted(entry["urls"])
        entry.pop("weighted_position", None)
    return {
        "assets": assets,
        "unmatched_search_count": len(unmatched_search),
        "unmatched_web_count": len(unmatched_web),
    }


def _asset_metrics(asset_id: uuid.UUID, analytics: dict[str, Any]) -> dict[str, Any]:
    entry = analytics["assets"].get(asset_id)
    if entry is None:
        return {
            "gsc_clicks": None,
            "gsc_impressions": None,
            "gsc_ctr": None,
            "gsc_average_position": None,
            "ga4_sessions": None,
            "ga4_users": None,
            "ga4_page_views": None,
            "matched_urls": [],
        }
    return {
        "gsc_clicks": entry["clicks"],
        "gsc_impressions": entry["impressions"],
        "gsc_ctr": entry["ctr"],
        "gsc_average_position": entry["average_position"],
        "ga4_sessions": entry["sessions"],
        "ga4_users": entry["users"],
        "ga4_page_views": entry["page_views"],
        "matched_urls": entry["urls"],
    }


# ============================================================
# 总览
# ============================================================

def overview(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    attribution_model: str = "last_touch",
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, finish = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, finish)

    tracking = _tracking_totals(db, brand_id, start_at, end_at)
    attributed = _attribution_totals(db, brand_id, attribution_model, start_at, end_at)
    spend = _spend_totals(db, brand_id, start_at, end_at)
    value_currency = _value_currency(db, brand_id, start_at, end_at)

    campaigns = db.scalars(
        select(GrowthCampaign).where(
            GrowthCampaign.brand_id == brand_id,
            GrowthCampaign.archived_at.is_(None),
            GrowthCampaign.start_at < end_at,
            GrowthCampaign.end_at >= start_at,
        )
    ).all()
    budget_by_currency: dict[str, Decimal] = {}
    for campaign in campaigns:
        if campaign.budget_amount is None or not campaign.currency:
            continue
        budget_by_currency[campaign.currency] = budget_by_currency.get(campaign.currency, Decimal("0")) + Decimal(
            str(campaign.budget_amount)
        )
    planned_budget = None
    planned_currency = None
    if len(budget_by_currency) == 1:
        planned_currency, budget_value = next(iter(budget_by_currency.items()))
        planned_budget = float(budget_value)
    completed = [row for row in campaigns if row.status == "completed"]

    content_with_data = int(
        db.scalar(
            select(func.count(func.distinct(TrackingEvent.content_asset_id))).where(
                TrackingEvent.brand_id == brand_id,
                TrackingEvent.event_time >= start_at,
                TrackingEvent.event_time < end_at,
                TrackingEvent.content_asset_id.is_not(None),
            )
        )
        or 0
    )

    tracking_state = _tracking_state(db, brand_id, start_at, end_at)
    gsc_state = _connection_state(db, brand_id, "google_search_console", begin, finish)
    ga4_state = _connection_state(db, brand_id, "google_analytics_4", begin, finish)
    search_totals = _brand_search_totals(db, brand_id, begin, finish)
    web_totals = _brand_web_totals(db, brand_id, begin, finish)

    returns = rules.return_metrics(
        spend=spend["amount"],
        spend_currency=spend["currency"],
        conversion_value=attributed["value"],
        value_currency=value_currency["currency"],
        conversions=attributed["conversions"],
    )
    if spend["data_state"] == rules.STATE_MULTI_CURRENCY:
        returns = _add_reason(returns, "MULTI_CURRENCY_SPEND")

    states = [tracking_state["state"], spend["data_state"], gsc_state["state"], ga4_state["state"]]
    available_count = sum(1 for state in states if state == rules.STATE_AVAILABLE)
    if all(state == rules.STATE_NOT_CONNECTED for state in states):
        overall_state = rules.STATE_NOT_CONNECTED
    elif available_count == 0:
        overall_state = rules.STATE_NO_DATA
    elif available_count == len(states):
        overall_state = rules.STATE_AVAILABLE
    else:
        overall_state = rules.STATE_PARTIAL

    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": finish,
        "attribution_model": attribution_model,
        "generated_at": _now(),
        "data_state": {
            "overall": overall_state,
            "tracking": tracking_state["state"],
            "spend": spend["data_state"],
            "search_console": gsc_state["state"],
            "ga4": ga4_state["state"],
            "details": {
                "tracking": tracking_state,
                "search_console": gsc_state,
                "ga4": ga4_state,
            },
        },
        "metrics": {
            "first_party_visitors": tracking["visitors"],
            "first_party_sessions": tracking["sessions"],
            "first_party_page_views": tracking["page_views"],
            "first_party_conversions": tracking["conversions"],
            "attributed_conversions": attributed["conversions"],
            "unattributed_conversions": attributed["unattributed_conversions"],
            "conversion_value": attributed["value"],
            "conversion_value_currency": value_currency["currency"]
            if value_currency["currency"] not in (None, "MIXED")
            else None,
            "actual_spend": spend["amount"],
            "actual_spend_currency": spend["currency"],
            "planned_budget": planned_budget,
            "planned_budget_currency": planned_currency,
            "campaign_count": len(campaigns),
            "completed_campaign_count": len(completed),
            "content_with_data_count": content_with_data,
            "cpa": returns["cpa"],
            "roi": returns["roi"],
            "roas": returns["roas"],
            "unavailable_reasons": returns["unavailable_reasons"],
            "spend_completion": rules.budget_completion(
                spend["amount"], planned_budget, spend["currency"], planned_currency
            ),
        },
        "spend_breakdown": spend["by_currency"],
        "planned_budget_breakdown": [
            {"currency": currency, "amount": float(amount)}
            for currency, amount in sorted(budget_by_currency.items())
        ],
        "ga4": {**web_totals, "data_state": ga4_state["state"]},
        "search_console": {**search_totals, "data_state": gsc_state["state"]},
        "value_currency": value_currency,
        "metric_definitions": rules.METRIC_DEFINITIONS,
        "notes": [
            "实际投入来自真实投入记录，与活动计划预算严格分开。",
            "第一方转化、GA4 转化与 Search Console 表现分别展示，不做相加。",
            "归因转化数与转化价值仅在所选归因模型内统计，不可跨模型累加。",
            "未配置转化价值时 ROI/ROAS 返回“不可计算”，不会折算为 0。",
        ],
    }


# ============================================================
# 渠道表现
# ============================================================

def _channel_visits(
    db: Session, brand_id: uuid.UUID, start_at: datetime, end_at: datetime, model: str
) -> dict[tuple[str, str, str], int]:
    if model == "direct":
        count = db.scalar(
            select(func.count())
            .select_from(TrackingSession)
            .where(
                TrackingSession.brand_id == brand_id,
                TrackingSession.started_at >= start_at,
                TrackingSession.started_at < end_at,
                TrackingSession.utm_source == "",
                TrackingSession.utm_medium == "",
                TrackingSession.landing_referrer_host == "",
            )
        ) or 0
        return {("direct", "direct", ""): int(count)}
    source_col, medium_col, campaign_col = _touch_columns(model)
    rows = db.execute(
        select(source_col, medium_col, campaign_col, func.count().label("visits"))
        .where(
            TrackingSession.brand_id == brand_id,
            TrackingSession.started_at >= start_at,
            TrackingSession.started_at < end_at,
        )
        .group_by(source_col, medium_col, campaign_col)
    ).all()
    return {(row[0] or "", row[1] or "", row[2] or ""): int(row.visits or 0) for row in rows}


def channels(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    attribution_model: str = "last_touch",
    sort: str = "conversions",
    direction: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, finish = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, finish)

    visits_map = _channel_visits(db, brand_id, start_at, end_at, attribution_model)
    conversion_rows = db.execute(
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
            ConversionAttribution.attribution_model == attribution_model,
            ConversionAttribution.created_at >= start_at,
            ConversionAttribution.created_at < end_at,
        )
        .group_by(
            ConversionAttribution.attributed_source,
            ConversionAttribution.attributed_medium,
            ConversionAttribution.attributed_campaign,
        )
    ).all()
    conversion_map: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in conversion_rows:
        key = (row[0] or "", row[1] or "", row[2] or "")
        value_count = int(row.value_count or 0)
        conversion_map[key] = {
            "conversions": int(row.conversions or 0),
            "value": _money(row.value_sum) if value_count else None,
        }

    spend_rows = db.execute(
        select(
            func.coalesce(CampaignSpend.channel_source, "").label("source"),
            func.coalesce(CampaignSpend.channel_medium, "").label("medium"),
            func.coalesce(CampaignSpend.channel_campaign, "").label("campaign"),
            CampaignSpend.currency,
            func.sum(CampaignSpend.amount).label("amount"),
            func.count().label("records"),
        )
        .where(
            CampaignSpend.brand_id == brand_id,
            CampaignSpend.occurred_at >= start_at,
            CampaignSpend.occurred_at < end_at,
            or_(
                CampaignSpend.channel_source.is_not(None),
                CampaignSpend.channel_medium.is_not(None),
                CampaignSpend.channel_campaign.is_not(None),
            ),
        )
        .group_by(
            func.coalesce(CampaignSpend.channel_source, ""),
            func.coalesce(CampaignSpend.channel_medium, ""),
            func.coalesce(CampaignSpend.channel_campaign, ""),
            CampaignSpend.currency,
        )
    ).all()
    spend_map: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in spend_rows:
        key = (row.source or "", row.medium or "", row.campaign or "")
        spend_map.setdefault(key, []).append(
            {"currency": row.currency, "amount": _money(row.amount), "records": int(row.records or 0)}
        )

    value_currency = _value_currency(db, brand_id, start_at, end_at)
    keys = set(visits_map) | set(conversion_map) | set(spend_map)
    items: list[dict[str, Any]] = []
    for key in keys:
        source, medium, campaign = key
        visits = int(visits_map.get(key, 0))
        conversion = conversion_map.get(key, {"conversions": 0, "value": None})
        spend_entries = sorted(spend_map.get(key, []), key=lambda entry: entry["currency"] or "")
        if not spend_entries:
            spend_amount = None
            spend_currency = None
            spend_state = rules.STATE_NO_DATA
        elif len(spend_entries) > 1:
            spend_amount = None
            spend_currency = None
            spend_state = rules.STATE_MULTI_CURRENCY
        else:
            spend_amount = spend_entries[0]["amount"]
            spend_currency = spend_entries[0]["currency"]
            spend_state = rules.STATE_AVAILABLE
        returns = rules.return_metrics(
            spend=spend_amount,
            spend_currency=spend_currency,
            conversion_value=conversion["value"],
            value_currency=value_currency["currency"],
            conversions=conversion["conversions"],
        )
        if spend_state == rules.STATE_MULTI_CURRENCY:
            returns = _add_reason(returns, "MULTI_CURRENCY_SPEND")
        unattributed = not source and not medium
        items.append(
            {
                "attributed_source": rules.UNATTRIBUTED_LABEL if unattributed else (source or "(direct)"),
                "attributed_medium": medium,
                "attributed_campaign": campaign,
                "unattributed": unattributed,
                "visits": visits,
                "conversions": conversion["conversions"],
                "conversion_rate": _rate(conversion["conversions"], visits),
                "conversion_value": conversion["value"],
                "actual_spend": spend_amount,
                "actual_spend_currency": spend_currency,
                "spend_breakdown": spend_entries,
                "spend_data_state": spend_state,
                "cpa": returns["cpa"],
                "roi": returns["roi"],
                "roas": returns["roas"],
                "unavailable_reasons": returns["unavailable_reasons"],
                "data_state": rules.STATE_AVAILABLE if (visits or conversion["conversions"]) else rules.STATE_NO_DATA,
            }
        )

    sort_key = {
        "conversions": lambda item: item["conversions"],
        "visits": lambda item: item["visits"],
        "conversion_value": lambda item: item["conversion_value"] or 0.0,
        "actual_spend": lambda item: item["actual_spend"] or 0.0,
        "cpa": lambda item: item["cpa"] if item["cpa"] is not None else float("inf"),
    }.get(sort, lambda item: item["conversions"])
    items.sort(key=sort_key, reverse=(direction != "asc"))

    total_visits = sum(visits_map.values())
    total_conversions = sum(item["conversions"] for item in items)
    unattributed_conversions = sum(item["conversions"] for item in items if item["unattributed"])
    unattributed_visits = sum(item["visits"] for item in items if item["unattributed"])
    channel_spend_currency = sorted({entry["currency"] for entries in spend_map.values() for entry in entries if entry["currency"]})
    offset = max(0, (page - 1) * page_size)
    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": finish,
        "attribution_model": attribution_model,
        "items": items[offset : offset + page_size],
        "total": len(items),
        "page": page,
        "page_size": page_size,
        "summary": {
            "total_visits": total_visits,
            "total_conversions": total_conversions,
            "unattributed_conversions": unattributed_conversions,
            "unattributed_visits": unattributed_visits,
            "channel_spend_currencies": channel_spend_currency,
        },
        "metric_definitions": rules.METRIC_DEFINITIONS,
        "notes": [
            "渠道的实际投入只统计显式填写了渠道字段的投入记录；活动总支出不会被平均分摊到各渠道。",
            "未归因流量与转化单独成行，不分配给任何渠道。",
        ],
    }


# ============================================================
# 活动表现
# ============================================================

def _campaign_content_counts(db: Session, campaign_id: uuid.UUID) -> dict[str, int]:
    total = int(
        db.scalar(
            select(func.count(func.distinct(CampaignContent.content_asset_id))).where(
                CampaignContent.campaign_id == campaign_id
            )
        )
        or 0
    )
    published = int(
        db.scalar(
            select(func.count(func.distinct(CampaignContent.content_asset_id)))
            .select_from(CampaignContent)
            .outerjoin(ContentSchedule, ContentSchedule.id == CampaignContent.content_schedule_id)
            .outerjoin(PublishingRecord, PublishingRecord.id == ContentSchedule.publishing_record_id)
            .where(
                CampaignContent.campaign_id == campaign_id,
                or_(
                    ContentSchedule.schedule_status == "published",
                    PublishingRecord.publish_status == "published",
                ),
            )
        )
        or 0
    )
    return {"content_count": total, "published_content_count": published}


def _campaign_payload(
    db: Session,
    campaign: GrowthCampaign,
    *,
    start_at: datetime,
    end_at: datetime,
    begin: date,
    finish: date,
    model: str,
    analytics: dict[str, Any],
    value_currency: dict[str, Any],
) -> dict[str, Any]:
    tracking = _tracking_totals(db, campaign.brand_id, start_at, end_at, campaign_id=campaign.id)
    attributed = _attribution_totals(db, campaign.brand_id, model, start_at, end_at, campaign_id=campaign.id)
    spend = _spend_totals(db, campaign.brand_id, start_at, end_at, campaign_id=campaign.id)
    counts = _campaign_content_counts(db, campaign.id)
    asset_ids = set(
        db.scalars(
            select(CampaignContent.content_asset_id).where(CampaignContent.campaign_id == campaign.id)
        ).all()
    )
    gsc = {"clicks": None, "impressions": None, "ctr": None, "average_position": None}
    ga4 = {"sessions": None, "users": None, "page_views": None}
    if asset_ids:
        gsc = {"clicks": 0, "impressions": 0, "weighted_position": 0.0, "matched_urls": 0}
        ga4 = {"sessions": 0, "users": 0, "page_views": 0}
        for asset_id in asset_ids:
            metrics = _asset_metrics(asset_id, analytics)
            if metrics["gsc_impressions"] is not None:
                gsc["clicks"] += metrics["gsc_clicks"] or 0
                gsc["impressions"] += metrics["gsc_impressions"] or 0
                gsc["matched_urls"] += len(metrics["matched_urls"])
                if metrics["gsc_average_position"] is not None and metrics["gsc_impressions"]:
                    gsc["weighted_position"] += metrics["gsc_average_position"] * metrics["gsc_impressions"]
            if metrics["ga4_sessions"] is not None:
                ga4["sessions"] += metrics["ga4_sessions"]
                ga4["users"] += metrics["ga4_users"] or 0
                ga4["page_views"] += metrics["ga4_page_views"] or 0
        if not gsc["matched_urls"]:
            gsc = {"clicks": None, "impressions": None, "ctr": None, "average_position": None}
        else:
            impressions = gsc["impressions"]
            gsc["ctr"] = _rate(gsc["clicks"], impressions)
            gsc["average_position"] = (
                round(gsc["weighted_position"] / impressions, 2) if impressions else None
            )
            gsc.pop("weighted_position", None)
    returns = rules.return_metrics(
        spend=spend["amount"],
        spend_currency=spend["currency"],
        conversion_value=attributed["value"],
        value_currency=value_currency["currency"],
        conversions=attributed["conversions"],
    )
    if spend["data_state"] == rules.STATE_MULTI_CURRENCY:
        returns = _add_reason(returns, "MULTI_CURRENCY_SPEND")
    budget = _money(campaign.budget_amount)
    return {
        "campaign_id": campaign.id,
        "campaign_name": campaign.name,
        "status": campaign.status,
        "campaign_type": campaign.campaign_type,
        "objective": campaign.objective,
        "start_at": campaign.start_at,
        "end_at": campaign.end_at,
        "currency": campaign.currency,
        "planned_budget": budget,
        "planned_budget_currency": campaign.currency,
        "actual_spend": spend["amount"],
        "actual_spend_currency": spend["currency"],
        "spend_breakdown": spend["by_currency"],
        "spend_records": spend["record_count"],
        "spend_completion": rules.budget_completion(
            spend["amount"], budget, spend["currency"], campaign.currency
        ),
        "content_count": counts["content_count"],
        "published_content_count": counts["published_content_count"],
        "first_party": tracking,
        "attributed": {
            "conversions": attributed["conversions"],
            "conversion_value": attributed["value"],
            "conversion_value_currency": value_currency["currency"]
            if value_currency["currency"] not in (None, "MIXED")
            else None,
            "unattributed_conversions": attributed["unattributed_conversions"],
        },
        "conversion_rate": _rate(attributed["conversions"], tracking["sessions"]),
        "cpa": returns["cpa"],
        "roi": returns["roi"],
        "roas": returns["roas"],
        "unavailable_reasons": returns["unavailable_reasons"],
        "ga4": ga4,
        "gsc": gsc,
        "data_state": {
            "tracking": rules.STATE_AVAILABLE if tracking["events"] else rules.STATE_NO_DATA,
            "spend": spend["data_state"],
            "search_console": rules.STATE_AVAILABLE if gsc["impressions"] else rules.STATE_NO_DATA,
            "ga4": rules.STATE_AVAILABLE if ga4["sessions"] else rules.STATE_NO_DATA,
        },
        "date_from": begin,
        "date_to": finish,
        "attribution_model": model,
    }


def list_campaigns(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    attribution_model: str = "last_touch",
    status: str | None = None,
    sort: str = "actual_spend",
    direction: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, finish = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, finish)
    stmt = select(GrowthCampaign).where(
        GrowthCampaign.brand_id == brand_id,
        GrowthCampaign.archived_at.is_(None),
        GrowthCampaign.start_at < end_at,
        GrowthCampaign.end_at >= start_at,
    )
    if status:
        stmt = stmt.where(GrowthCampaign.status == status)
    campaigns = db.scalars(stmt.order_by(GrowthCampaign.start_at.desc())).all()
    analytics = _analytics_by_asset(db, brand_id, begin, finish)
    value_currency = _value_currency(db, brand_id, start_at, end_at)
    items = [
        _campaign_payload(
            db,
            campaign,
            start_at=start_at,
            end_at=end_at,
            begin=begin,
            finish=finish,
            model=attribution_model,
            analytics=analytics,
            value_currency=value_currency,
        )
        for campaign in campaigns
    ]
    sort_key = {
        "actual_spend": lambda item: item["actual_spend"] or 0.0,
        "conversions": lambda item: item["attributed"]["conversions"],
        "conversion_value": lambda item: item["attributed"]["conversion_value"] or 0.0,
        "cpa": lambda item: item["cpa"] if item["cpa"] is not None else float("inf"),
        "roi": lambda item: item["roi"] if item["roi"] is not None else float("-inf"),
        "status": lambda item: item["status"],
    }.get(sort, lambda item: item["actual_spend"] or 0.0)
    items.sort(key=sort_key, reverse=(direction != "asc"))
    offset = max(0, (page - 1) * page_size)
    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": finish,
        "attribution_model": attribution_model,
        "items": items[offset : offset + page_size],
        "total": len(items),
        "page": page,
        "page_size": page_size,
        "metric_definitions": rules.METRIC_DEFINITIONS,
        "notes": [
            "活动归因只使用真实关联的 campaign_id，未匹配活动的转化不会被分配。",
            "计划预算与实际投入分列展示；计划预算不参与 ROI/CPA 计算。",
            "GA4 与 Search Console 指标单独展示，不与第一方数据相加。",
        ],
    }


def campaign_detail(
    db: Session,
    auth: AuthContext,
    campaign_id: uuid.UUID,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    attribution_model: str = "last_touch",
) -> dict[str, Any]:
    campaign = db.get(GrowthCampaign, campaign_id)
    if campaign is None or not auth.can_access_brand(campaign.brand_id):
        raise NotFoundError("增长活动", str(campaign_id))
    begin, finish = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, finish)
    analytics = _analytics_by_asset(db, campaign.brand_id, begin, finish)
    payload = _campaign_payload(
        db,
        campaign,
        start_at=start_at,
        end_at=end_at,
        begin=begin,
        finish=finish,
        model=attribution_model,
        analytics=analytics,
        value_currency=_value_currency(db, campaign.brand_id, start_at, end_at),
    )
    content_rows = db.scalars(
        select(CampaignContent).where(CampaignContent.campaign_id == campaign.id)
    ).all()
    asset_ids = {row.content_asset_id for row in content_rows}
    assets = {
        row.id: row
        for row in db.scalars(select(ContentAsset).where(ContentAsset.id.in_(asset_ids))).all()
    } if asset_ids else {}
    spend_rows = db.execute(
        select(CampaignSpend, GrowthCampaign.name)
        .outerjoin(GrowthCampaign, GrowthCampaign.id == CampaignSpend.campaign_id)
        .where(
            CampaignSpend.brand_id == campaign.brand_id,
            CampaignSpend.campaign_id == campaign.id,
            CampaignSpend.occurred_at >= start_at,
            CampaignSpend.occurred_at < end_at,
        )
        .order_by(CampaignSpend.occurred_at.desc())
    ).all()
    decisions = db.scalars(
        select(GrowthDecision)
        .where(
            GrowthDecision.brand_id == campaign.brand_id,
            GrowthDecision.target_type == "campaign",
            GrowthDecision.target_id == campaign.id,
        )
        .order_by(GrowthDecision.created_at.desc())
        .limit(20)
    ).all()
    payload.update(
        {
            "contents": [
                {
                    "campaign_content_id": row.id,
                    "content_asset_id": row.content_asset_id,
                    "asset_title": assets[row.content_asset_id].title if row.content_asset_id in assets else None,
                    "content_status": assets[row.content_asset_id].status if row.content_asset_id in assets else None,
                    "content_version": assets[row.content_asset_id].current_version
                    if row.content_asset_id in assets
                    else None,
                    "content_role": row.content_role,
                    "status": row.status,
                    "content_schedule_id": row.content_schedule_id,
                }
                for row in content_rows
            ],
            "spend_records": [serialize_spend(row, name) for row, name in spend_rows],
            "decisions": [serialize_decision(row) for row in decisions],
            "metric_definitions": rules.METRIC_DEFINITIONS,
        }
    )
    return payload


# ============================================================
# 内容表现
# ============================================================

def _content_payload(
    db: Session,
    asset: ContentAsset,
    *,
    start_at: datetime,
    end_at: datetime,
    begin: date,
    finish: date,
    model: str,
    analytics: dict[str, Any],
    value_currency: dict[str, Any],
) -> dict[str, Any]:
    tracking = _tracking_totals(db, asset.brand_id, start_at, end_at, content_asset_id=asset.id)
    attributed = _attribution_totals(
        db, asset.brand_id, model, start_at, end_at, content_asset_id=asset.id
    )
    spend = _spend_totals(db, asset.brand_id, start_at, end_at, content_asset_id=asset.id)
    metrics = _asset_metrics(asset.id, analytics)
    campaigns = db.execute(
        select(GrowthCampaign.id, GrowthCampaign.name, GrowthCampaign.status)
        .join(CampaignContent, CampaignContent.campaign_id == GrowthCampaign.id)
        .where(
            CampaignContent.content_asset_id == asset.id,
            GrowthCampaign.brand_id == asset.brand_id,
        )
        .distinct()
    ).all()
    mappings = db.scalars(
        select(AnalyticsPageMapping).where(
            AnalyticsPageMapping.brand_id == asset.brand_id,
            AnalyticsPageMapping.content_asset_id == asset.id,
            AnalyticsPageMapping.match_status == "confirmed",
        )
    ).all()
    returns = rules.return_metrics(
        spend=spend["amount"],
        spend_currency=spend["currency"],
        conversion_value=attributed["value"],
        value_currency=value_currency["currency"],
        conversions=attributed["conversions"],
    )
    rate = _rate(attributed["conversions"], tracking["sessions"])
    classification = rules.classify_content_performance(
        sessions=tracking["sessions"],
        conversions=attributed["conversions"],
        conversion_rate=rate,
        impressions=metrics["gsc_impressions"] or 0,
        ctr=metrics["gsc_ctr"],
        has_tracking_data=tracking["events"] > 0,
        has_search_data=(metrics["gsc_impressions"] or 0) > 0 or (metrics["ga4_sessions"] or 0) > 0,
    )
    return {
        "content_asset_id": asset.id,
        "asset_title": asset.title,
        "content_status": asset.status,
        "content_version": asset.current_version,
        "published_at": asset.published_at,
        "canonical_url": asset.canonical_url,
        "published_urls": sorted({mapping.url for mapping in mappings}),
        "mapping_count": len(mappings),
        "first_party": tracking,
        "attributed": {
            "conversions": attributed["conversions"],
            "conversion_value": attributed["value"],
            "conversion_value_currency": value_currency["currency"]
            if value_currency["currency"] not in (None, "MIXED")
            else None,
        },
        "conversion_rate": rate,
        "actual_spend": spend["amount"],
        "actual_spend_currency": spend["currency"],
        "spend_breakdown": spend["by_currency"],
        "cpa": returns["cpa"],
        "roi": returns["roi"],
        "roas": returns["roas"],
        "unavailable_reasons": returns["unavailable_reasons"],
        "gsc": {
            "clicks": metrics["gsc_clicks"],
            "impressions": metrics["gsc_impressions"],
            "ctr": metrics["gsc_ctr"],
            "average_position": metrics["gsc_average_position"],
        },
        "ga4": {
            "sessions": metrics["ga4_sessions"],
            "users": metrics["ga4_users"],
            "page_views": metrics["ga4_page_views"],
        },
        "campaigns": [
            {"campaign_id": row[0], "campaign_name": row[1], "status": row[2]} for row in campaigns
        ],
        "performance_status": classification["status"],
        "performance_reason": classification["reason"],
        "data_state": {
            "tracking": rules.STATE_AVAILABLE if tracking["events"] else rules.STATE_NO_DATA,
            "spend": spend["data_state"],
            "search_console": rules.STATE_AVAILABLE
            if metrics["gsc_impressions"] is not None
            else rules.STATE_NO_DATA,
            "ga4": rules.STATE_AVAILABLE if metrics["ga4_sessions"] is not None else rules.STATE_NO_DATA,
        },
        "date_from": begin,
        "date_to": finish,
        "attribution_model": model,
    }


def list_contents(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    date_from: date | None = None,
    date_to: date | None = None,
    attribution_model: str = "last_touch",
    performance: str | None = None,
    campaign_id: uuid.UUID | None = None,
    sort: str = "sessions",
    direction: str = "desc",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    begin, finish = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, finish)
    stmt = select(ContentAsset).where(ContentAsset.brand_id == brand_id)
    if campaign_id is not None:
        _resolve_campaign_ref(db, brand_id, campaign_id)
        stmt = stmt.where(
            ContentAsset.id.in_(
                select(CampaignContent.content_asset_id).where(
                    CampaignContent.campaign_id == campaign_id
                )
            )
        )
    assets = db.scalars(stmt.order_by(ContentAsset.updated_at.desc())).all()
    analytics = _analytics_by_asset(db, brand_id, begin, finish)
    value_currency = _value_currency(db, brand_id, start_at, end_at)
    items = [
        _content_payload(
            db,
            asset,
            start_at=start_at,
            end_at=end_at,
            begin=begin,
            finish=finish,
            model=attribution_model,
            analytics=analytics,
            value_currency=value_currency,
        )
        for asset in assets
    ]
    if performance:
        items = [item for item in items if item["performance_status"] == performance]
    sort_key = {
        "sessions": lambda item: item["first_party"]["sessions"],
        "conversions": lambda item: item["attributed"]["conversions"],
        "conversion_value": lambda item: item["attributed"]["conversion_value"] or 0.0,
        "page_views": lambda item: item["first_party"]["page_views"],
        "gsc_clicks": lambda item: item["gsc"]["clicks"] or 0,
        "gsc_impressions": lambda item: item["gsc"]["impressions"] or 0,
    }.get(sort, lambda item: item["first_party"]["sessions"])
    items.sort(key=sort_key, reverse=(direction != "asc"))
    offset = max(0, (page - 1) * page_size)
    return {
        "brand_id": brand_id,
        "date_from": begin,
        "date_to": finish,
        "attribution_model": attribution_model,
        "items": items[offset : offset + page_size],
        "total": len(items),
        "page": page,
        "page_size": page_size,
        "unmatched_search_count": analytics["unmatched_search_count"],
        "unmatched_web_count": analytics["unmatched_web_count"],
        "metric_definitions": rules.METRIC_DEFINITIONS,
        "notes": [
            "只统计已确认页面映射的内容资产；未匹配页面单独计数，不归入任何内容。",
            "内容投入只统计显式关联到该内容资产的投入记录。",
            "内容表现标签基于可解释阈值，不代表因果结论。",
        ],
    }


def content_detail(
    db: Session,
    auth: AuthContext,
    content_asset_id: uuid.UUID,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    attribution_model: str = "last_touch",
) -> dict[str, Any]:
    asset = db.get(ContentAsset, content_asset_id)
    if asset is None or not auth.can_access_brand(asset.brand_id):
        raise NotFoundError("内容资产", str(content_asset_id))
    begin, finish = default_range(date_from, date_to)
    start_at, end_at = _range_bounds(begin, finish)
    analytics = _analytics_by_asset(db, asset.brand_id, begin, finish)
    payload = _content_payload(
        db,
        asset,
        start_at=start_at,
        end_at=end_at,
        begin=begin,
        finish=finish,
        model=attribution_model,
        analytics=analytics,
        value_currency=_value_currency(db, asset.brand_id, start_at, end_at),
    )
    tasks = db.scalars(
        select(SEOOptimizationTask)
        .where(
            SEOOptimizationTask.brand_id == asset.brand_id,
            SEOOptimizationTask.content_asset_id == asset.id,
        )
        .order_by(SEOOptimizationTask.created_at.desc())
        .limit(10)
    ).all()
    spend_rows = db.execute(
        select(CampaignSpend)
        .where(
            CampaignSpend.brand_id == asset.brand_id,
            CampaignSpend.content_asset_id == asset.id,
            CampaignSpend.occurred_at >= start_at,
            CampaignSpend.occurred_at < end_at,
        )
        .order_by(CampaignSpend.occurred_at.desc())
    ).scalars().all()
    decisions = db.scalars(
        select(GrowthDecision)
        .where(
            GrowthDecision.brand_id == asset.brand_id,
            GrowthDecision.target_type == "content",
            GrowthDecision.target_id == asset.id,
        )
        .order_by(GrowthDecision.created_at.desc())
        .limit(20)
    ).all()
    payload.update(
        {
            "optimization_tasks": [
                {
                    "task_id": task.id,
                    "opportunity_type": task.opportunity_type,
                    "task_status": task.task_status,
                    "priority": task.priority,
                    "date_from": task.date_from,
                    "date_to": task.date_to,
                    "baseline_metrics": task.baseline_metrics,
                    "created_at": task.created_at,
                    "completed_at": task.completed_at,
                }
                for task in tasks
            ],
            "spend_records": [serialize_spend(row) for row in spend_rows],
            "decisions": [serialize_decision(row) for row in decisions],
            "optimization_note": "优化任务的指标变化需在 M13 任务详情中核对，不能据此断言是优化动作导致的因果结果。",
            "metric_definitions": rules.METRIC_DEFINITIONS,
        }
    )
    return payload


# ============================================================
# 决策
# ============================================================

def serialize_decision(row: GrowthDecision) -> dict[str, Any]:
    return {
        "id": row.id,
        "brand_id": row.brand_id,
        "decision_type": row.decision_type,
        "decision_type_label": DECISION_TYPE_LABELS.get(row.decision_type, row.decision_type),
        "target_type": row.target_type,
        "target_id": row.target_id,
        "target_label": row.target_label,
        "recommendation": row.recommendation,
        "priority": row.priority,
        "confidence": row.confidence,
        "evidence_snapshot": dict(row.evidence_snapshot or {}),
        "reasoning": row.reasoning,
        "proposed_budget_change": _money(row.proposed_budget_change),
        "proposed_budget_currency": row.proposed_budget_currency,
        "status": row.status,
        "status_label": DECISION_STATUS_LABELS.get(row.status, row.status),
        "created_by": row.created_by,
        "decided_by": row.decided_by,
        "decision_note": row.decision_note,
        "decided_at": row.decided_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _decision_history(
    db: Session,
    row: GrowthDecision,
    *,
    action: str,
    actor: str,
    from_status: str | None,
    to_status: str | None,
    note: str = "",
    payload: dict[str, Any] | None = None,
) -> None:
    db.add(
        GrowthDecisionHistory(
            decision_id=row.id,
            brand_id=row.brand_id,
            action=action,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            note=note,
            payload=payload or {},
        )
    )


def _decision_or_404(db: Session, auth: AuthContext, decision_id: uuid.UUID) -> GrowthDecision:
    row = db.get(GrowthDecision, decision_id)
    if row is None or not auth.can_access_brand(row.brand_id):
        raise NotFoundError("资源决策", str(decision_id))
    return row


def list_decisions(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    status: str | None = None,
    decision_type: str | None = None,
    target_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, brand_id)
    stmt = select(GrowthDecision).where(GrowthDecision.brand_id == brand_id)
    if status:
        stmt = stmt.where(GrowthDecision.status == status)
    if decision_type:
        stmt = stmt.where(GrowthDecision.decision_type == decision_type)
    if target_type:
        stmt = stmt.where(GrowthDecision.target_type == target_type)
    total = int(db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = db.scalars(
        stmt.order_by(GrowthDecision.created_at.desc())
        .offset(max(0, (page - 1) * page_size))
        .limit(page_size)
    ).all()
    return {
        "brand_id": brand_id,
        "items": [serialize_decision(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "status_labels": DECISION_STATUS_LABELS,
    }


def create_decision(
    db: Session, auth: AuthContext, payload: dict[str, Any], *, commit: bool = True
) -> dict[str, Any]:
    brand_id = resolve_brand(db, auth, payload["brand_id"])
    if payload.get("generate"):
        begin, finish = default_range(payload.get("date_from"), payload.get("date_to"))
        created = _create_generated_decisions(
            db,
            auth,
            brand_id=brand_id,
            begin=begin,
            finish=finish,
            model=payload.get("attribution_model") or "last_touch",
        )
        return {"generated": True, "created": created, "count": len(created)}
    target_type = payload.get("target_type") or "brand"
    target_id = payload.get("target_id")
    target_label = (payload.get("target_label") or "").strip()
    if target_type == "campaign" and target_id is not None:
        campaign = _resolve_campaign_ref(db, brand_id, target_id)
        target_label = target_label or (campaign.name if campaign else "")
    if target_type == "content" and target_id is not None:
        asset = _resolve_asset_ref(db, brand_id, target_id)
        target_label = target_label or (asset.title if asset else "")
    evidence = payload.get("evidence_snapshot") or {}
    row = GrowthDecision(
        brand_id=brand_id,
        decision_type=payload["decision_type"],
        target_type=target_type,
        target_id=target_id,
        target_label=target_label,
        recommendation=(payload.get("recommendation") or "").strip(),
        priority=payload.get("priority") or "medium",
        confidence=payload.get("confidence") or "partial",
        evidence_snapshot=evidence,
        reasoning=(payload.get("reasoning") or "").strip(),
        proposed_budget_change=payload.get("proposed_budget_change"),
        proposed_budget_currency=_currency_or_422(payload["proposed_budget_currency"])
        if payload.get("proposed_budget_currency")
        else None,
        status="draft",
        created_by=_actor(auth),
    )
    db.add(row)
    db.flush()
    _decision_history(
        db,
        row,
        action="created",
        actor=row.created_by,
        from_status=None,
        to_status="draft",
        note="人工创建决策草稿",
        payload={"evidence_snapshot": evidence},
    )
    # P4-M29-1：实验复核在同事务内追加复核记录，由调用方统一提交
    if commit:
        db.commit()
        db.refresh(row)
    return serialize_decision(row)


def update_decision(
    db: Session, auth: AuthContext, decision_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    row = _decision_or_404(db, auth, decision_id)
    if row.status != "draft":
        raise ApiException(409, "DECISION_LOCKED", "只有草稿状态的决策可以编辑")
    if payload.get("evidence_snapshot") is not None:
        raise ApiException(409, "EVIDENCE_IMMUTABLE", "证据快照在生成时固化，不允许修改")
    before = {
        "recommendation": row.recommendation,
        "reasoning": row.reasoning,
        "priority": row.priority,
        "proposed_budget_change": _money(row.proposed_budget_change),
        "proposed_budget_currency": row.proposed_budget_currency,
    }
    if payload.get("decision_type") is not None:
        row.decision_type = payload["decision_type"]
    if payload.get("recommendation") is not None:
        row.recommendation = str(payload["recommendation"]).strip()
    if payload.get("reasoning") is not None:
        row.reasoning = str(payload["reasoning"]).strip()
    if payload.get("priority") is not None:
        row.priority = payload["priority"]
    if payload.get("proposed_budget_change") is not None:
        row.proposed_budget_change = payload["proposed_budget_change"]
    if payload.get("proposed_budget_currency") is not None:
        row.proposed_budget_currency = _currency_or_422(payload["proposed_budget_currency"])
    if payload.get("decision_note") is not None:
        row.decision_note = str(payload["decision_note"]).strip()
    _decision_history(
        db,
        row,
        action="updated",
        actor=_actor(auth),
        from_status=row.status,
        to_status=row.status,
        note="编辑决策草稿",
        payload={
            "before": before,
            "after": {
                "recommendation": row.recommendation,
                "reasoning": row.reasoning,
                "priority": row.priority,
                "proposed_budget_change": _money(row.proposed_budget_change),
                "proposed_budget_currency": row.proposed_budget_currency,
            },
        },
    )
    db.commit()
    db.refresh(row)
    return serialize_decision(row)


_ALLOWED_TRANSITIONS = {
    "submit": (("draft",), "pending_review"),
    "approve": (("pending_review",), "approved"),
    "reject": (("pending_review",), "rejected"),
    "complete": (("approved",), "completed"),
    "cancel": (("draft", "pending_review", "approved"), "cancelled"),
}


def _apply_decision_action(
    db: Session, auth: AuthContext, decision_id: uuid.UUID, action: str, note: str | None
) -> dict[str, Any]:
    row = _decision_or_404(db, auth, decision_id)
    allowed_from, target = _ALLOWED_TRANSITIONS[action]
    if row.status not in allowed_from:
        raise ApiException(
            409,
            "INVALID_DECISION_TRANSITION",
            f"决策当前状态 {row.status} 不能执行 {action}",
        )
    if action == "reject" and not (note or "").strip():
        raise ApiException(422, "REJECT_REASON_REQUIRED", "驳回决策必须填写理由")
    previous = row.status
    row.status = target
    actor = _actor(auth)
    if action in {"approve", "reject"}:
        row.decided_by = actor
        row.decided_at = _now()
    if note:
        row.decision_note = note.strip()
    _decision_history(
        db,
        row,
        action=action,
        actor=actor,
        from_status=previous,
        to_status=target,
        note=(note or "").strip(),
    )
    db.flush()
    # P4-M17 Outbox 事件：决策状态变化（同事务写入，不丢失）
    if action == "approve":
        from app.growth_automation.outbox import publish_event
        publish_event(
            db,
            event_type="decision.approved",
            brand_id=row.brand_id,
            object_type="decision",
            object_id=row.id,
            payload={"decision_id": str(row.id), "action": action, "actor": actor},
            dedup_key=f"decision:{row.id}:approved:{row.current_version if hasattr(row, 'current_version') else previous}",
        )
    elif action == "reject":
        from app.growth_automation.outbox import publish_event
        publish_event(
            db,
            event_type="decision.rejected",
            brand_id=row.brand_id,
            object_type="decision",
            object_id=row.id,
            payload={"decision_id": str(row.id), "action": action, "actor": actor},
            dedup_key=f"decision:{row.id}:rejected",
        )
    elif action == "complete":
        from app.growth_automation.outbox import publish_event
        publish_event(
            db,
            event_type="decision.completed",
            brand_id=row.brand_id,
            object_type="decision",
            object_id=row.id,
            payload={"decision_id": str(row.id), "action": action, "actor": actor},
            dedup_key=f"decision:{row.id}:completed",
        )
    db.commit()
    db.refresh(row)
    return serialize_decision(row)


def submit_decision(db: Session, auth: AuthContext, decision_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    return _apply_decision_action(db, auth, decision_id, "submit", note)


def approve_decision(db: Session, auth: AuthContext, decision_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    return _apply_decision_action(db, auth, decision_id, "approve", note)


def reject_decision(db: Session, auth: AuthContext, decision_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    return _apply_decision_action(db, auth, decision_id, "reject", note)


def complete_decision(db: Session, auth: AuthContext, decision_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    return _apply_decision_action(db, auth, decision_id, "complete", note)


def cancel_decision(db: Session, auth: AuthContext, decision_id: uuid.UUID, note: str | None = None) -> dict[str, Any]:
    return _apply_decision_action(db, auth, decision_id, "cancel", note)


def decision_detail(db: Session, auth: AuthContext, decision_id: uuid.UUID) -> dict[str, Any]:
    row = _decision_or_404(db, auth, decision_id)
    history = db.scalars(
        select(GrowthDecisionHistory)
        .where(GrowthDecisionHistory.decision_id == row.id)
        .order_by(GrowthDecisionHistory.created_at.asc())
    ).all()
    payload = serialize_decision(row)
    payload["history"] = [
        {
            "id": item.id,
            "action": item.action,
            "from_status": item.from_status,
            "to_status": item.to_status,
            "actor": item.actor,
            "note": item.note,
            "payload": item.payload,
            "created_at": item.created_at,
        }
        for item in history
    ]
    return payload


# ============================================================
# 建议生成
# ============================================================

def _evidence(
    *,
    begin: date,
    finish: date,
    model: str,
    sources: list[str],
    metrics: dict[str, Any],
    data_state: dict[str, Any],
    confidence: str,
    missing: list[str],
) -> dict[str, Any]:
    return {
        "date_from": begin.isoformat(),
        "date_to": finish.isoformat(),
        "attribution_model": model,
        "data_sources": sources,
        "metrics": metrics,
        "data_state": data_state,
        "confidence": confidence,
        "missing_information": missing,
        "generated_at": _now().isoformat(),
        "definitions": rules.METRIC_DEFINITIONS,
    }


def _suggestions(
    db: Session,
    brand_id: uuid.UUID,
    begin: date,
    finish: date,
    model: str,
) -> list[dict[str, Any]]:
    start_at, end_at = _range_bounds(begin, finish)
    value_currency = _value_currency(db, brand_id, start_at, end_at)
    suggestions: list[dict[str, Any]] = []

    overview_tracking = _tracking_totals(db, brand_id, start_at, end_at)
    overview_attributed = _attribution_totals(db, brand_id, model, start_at, end_at)
    overview_spend = _spend_totals(db, brand_id, start_at, end_at)
    overview_web = _brand_web_totals(db, brand_id, begin, finish)
    tracking_state = _tracking_state(db, brand_id, start_at, end_at)

    if tracking_state["state"] == rules.STATE_NOT_CONNECTED:
        suggestions.append(
            {
                "decision_type": "investigate_data",
                "target_type": "brand",
                "target_id": None,
                "target_label": "品牌级",
                "priority": "high",
                "confidence": "insufficient",
                "recommendation": "先完成第一方追踪安装并采集真实访问数据，再评估投入产出。",
                "reasoning": "该品牌还没有追踪属性，任何 ROI/CPA 结论都缺少第一方转化依据。",
                "evidence": _evidence(
                    begin=begin,
                    finish=finish,
                    model=model,
                    sources=["first_party_tracking"],
                    metrics={"events": 0, "spend": overview_spend["amount"]},
                    data_state={"tracking": tracking_state["state"]},
                    confidence="insufficient",
                    missing=["第一方追踪属性", "真实访问与转化事件"],
                ),
            }
        )
    elif overview_spend["data_state"] == rules.STATE_MULTI_CURRENCY:
        suggestions.append(
            {
                "decision_type": "investigate_data",
                "target_type": "brand",
                "target_id": None,
                "target_label": "品牌级",
                "priority": "high",
                "confidence": "insufficient",
                "recommendation": "本期投入记录存在多币种，先统一记账币种再计算 ROI/ROAS。",
                "reasoning": "不同币种的金额不能直接相加，系统不会合并出一个虚假的总投入。",
                "evidence": _evidence(
                    begin=begin,
                    finish=finish,
                    model=model,
                    sources=["campaign_spend"],
                    metrics={"spend_breakdown": overview_spend["by_currency"]},
                    data_state={"spend": overview_spend["data_state"]},
                    confidence="insufficient",
                    missing=["统一币种的实际投入记录"],
                ),
            }
        )
    elif overview_spend["amount"] and overview_attributed["conversions"] == 0:
        suggestions.append(
            {
                "decision_type": "investigate_data",
                "target_type": "brand",
                "target_id": None,
                "target_label": "品牌级",
                "priority": "high",
                "confidence": "insufficient",
                "recommendation": "本期存在真实投入但没有归因转化，先核查转化目标配置与追踪链路。",
                "reasoning": f"实际投入 {overview_spend['amount']} {overview_spend['currency']}，所选归因模型下归因转化为 0，直接得出“投入无效”结论并不成立。",
                "evidence": _evidence(
                    begin=begin,
                    finish=finish,
                    model=model,
                    sources=["campaign_spend", "first_party_tracking", "conversion_attribution"],
                    metrics={
                        "actual_spend": overview_spend["amount"],
                        "currency": overview_spend["currency"],
                        "attributed_conversions": 0,
                        "first_party_conversions": overview_tracking["conversions"],
                    },
                    data_state={"spend": overview_spend["data_state"], "tracking": tracking_state["state"]},
                    confidence="insufficient",
                    missing=["可归因的转化事件", "转化目标价值配置"],
                ),
            }
        )

    if tracking_state["state"] == rules.STATE_AVAILABLE and overview_web["sessions"]:
        first_party = overview_tracking["sessions"]
        ga4 = overview_web["sessions"]
        if first_party and ga4:
            diff = abs(first_party - ga4) / max(first_party, ga4)
            if diff >= float(rules.GA4_DIVERGENCE_RATIO):
                suggestions.append(
                    {
                        "decision_type": "investigate_data",
                        "target_type": "brand",
                        "target_id": None,
                        "target_label": "品牌级",
                        "priority": "medium",
                        "confidence": "partial",
                        "recommendation": "GA4 与第一方会话数差异较大，先核查统计口径（同意状态、拦截规则、页面覆盖）再判断表现。",
                        "reasoning": "两个来源的会话口径天然不同，差异不能直接说明其中一方“错误”，也不应把两者相加。",
                        "evidence": _evidence(
                            begin=begin,
                            finish=finish,
                            model=model,
                            sources=["first_party_tracking", "google_analytics_4"],
                            metrics={
                                "first_party_sessions": first_party,
                                "ga4_sessions": ga4,
                                "difference_ratio": round(diff, 4),
                            },
                            data_state={"tracking": tracking_state["state"], "ga4": rules.STATE_AVAILABLE},
                            confidence="partial",
                            missing=["口径差异原因确认"],
                        ),
                    }
                )

    campaigns = db.scalars(
        select(GrowthCampaign).where(
            GrowthCampaign.brand_id == brand_id,
            GrowthCampaign.archived_at.is_(None),
            GrowthCampaign.start_at < end_at,
            GrowthCampaign.end_at >= start_at,
        )
    ).all()
    for campaign in campaigns:
        tracking = _tracking_totals(db, brand_id, start_at, end_at, campaign_id=campaign.id)
        attributed = _attribution_totals(db, brand_id, model, start_at, end_at, campaign_id=campaign.id)
        spend = _spend_totals(db, brand_id, start_at, end_at, campaign_id=campaign.id)
        returns = rules.return_metrics(
            spend=spend["amount"],
            spend_currency=spend["currency"],
            conversion_value=attributed["value"],
            value_currency=value_currency["currency"],
            conversions=attributed["conversions"],
        )
        confidence = rules.confidence_of(
            conversions=attributed["conversions"],
            has_spend=spend["amount"] is not None,
            has_value=attributed["value"] is not None,
        )
        missing: list[str] = []
        if spend["amount"] is None:
            missing.append("实际投入记录")
        if attributed["value"] is None:
            missing.append("转化价值配置")
        if attributed["conversions"] < rules.MIN_CONVERSIONS_FOR_RECOMMENDATION:
            missing.append(f"至少 {rules.MIN_CONVERSIONS_FOR_RECOMMENDATION} 个归因转化样本")
        decision_type: str | None = None
        recommendation = ""
        reasoning = ""
        priority = "medium"
        proposed_change = None
        if spend["amount"] is not None and spend["amount"] > 0 and attributed["conversions"] == 0:
            decision_type = "investigate_data"
            priority = "high"
            recommendation = "该活动有真实投入但没有归因转化，先复核活动目标、落地页与转化路径。"
            reasoning = (
                f"活动实际投入 {spend['amount']} {spend['currency']}，"
                f"第一方会话 {tracking['sessions']}，所选归因模型下归因转化为 0。"
            )
        elif returns["roi"] is not None and returns["roi"] >= float(rules.GOOD_ROI) and attributed["conversions"] >= rules.MIN_CONVERSIONS_FOR_RECOMMENDATION:
            decision_type = "increase_investment"
            priority = "high"
            recommendation = "该活动在现有口径下投入产出为正且有足够转化样本，可考虑逐步增加投入并继续观察。"
            reasoning = (
                f"ROI {returns['roi']:.2f}、ROAS {returns['roas']:.2f}，"
                f"归因转化 {attributed['conversions']} 次，投入 {spend['amount']} {spend['currency']}。"
            )
        elif returns["roi"] is not None and returns["roi"] < 0 and attributed["conversions"] >= rules.MIN_CONVERSIONS_FOR_RECOMMENDATION:
            decision_type = "reduce_investment"
            priority = "high"
            recommendation = "该活动当前投入高于可归因转化价值，建议降低投入或先优化转化路径。"
            reasoning = (
                f"ROI {returns['roi']:.2f}、ROAS {returns['roas']:.2f}，"
                f"投入 {spend['amount']} {spend['currency']}，转化价值 {attributed['value']}。"
            )
        elif spend["amount"] is None and campaign.status in {"active", "running", "planned"}:
            decision_type = "investigate_data"
            priority = "low"
            recommendation = "该活动没有实际投入记录，无法计算投入产出；需要先补录真实投入或确认是否未发生支出。"
            reasoning = "计划预算不等于实际投入，缺少投入记录时系统不会用预算替代成本。"
        elif attributed["conversions"] > 0 and attributed["conversions"] < rules.MIN_CONVERSIONS_FOR_RECOMMENDATION:
            decision_type = "maintain_investment"
            priority = "low"
            recommendation = "该活动已有转化但样本偏小，建议维持投入并继续收集数据后再调整预算。"
            reasoning = f"归因转化 {attributed['conversions']} 次，少于建议阈值 {rules.MIN_CONVERSIONS_FOR_RECOMMENDATION}。"
        if decision_type is None:
            continue
        suggestions.append(
            {
                "decision_type": decision_type,
                "target_type": "campaign",
                "target_id": campaign.id,
                "target_label": campaign.name,
                "priority": priority,
                "confidence": confidence,
                "recommendation": recommendation,
                "reasoning": reasoning,
                "proposed_budget_change": proposed_change,
                "proposed_budget_currency": spend["currency"],
                "evidence": _evidence(
                    begin=begin,
                    finish=finish,
                    model=model,
                    sources=["campaign_spend", "first_party_tracking", "conversion_attribution"],
                    metrics={
                        "actual_spend": spend["amount"],
                        "currency": spend["currency"],
                        "planned_budget": _money(campaign.budget_amount),
                        "planned_budget_currency": campaign.currency,
                        "first_party_sessions": tracking["sessions"],
                        "first_party_conversions": tracking["conversions"],
                        "attributed_conversions": attributed["conversions"],
                        "conversion_value": attributed["value"],
                        "cpa": returns["cpa"],
                        "roi": returns["roi"],
                        "roas": returns["roas"],
                        "unavailable_reasons": returns["unavailable_reasons"],
                    },
                    data_state={"spend": spend["data_state"]},
                    confidence=confidence,
                    missing=missing,
                ),
            }
        )

    assets = db.scalars(
        select(ContentAsset).where(ContentAsset.brand_id == brand_id, ContentAsset.status != "archived")
    ).all()
    analytics = _analytics_by_asset(db, brand_id, begin, finish)
    for asset in assets:
        tracking = _tracking_totals(db, brand_id, start_at, end_at, content_asset_id=asset.id)
        attributed = _attribution_totals(db, brand_id, model, start_at, end_at, content_asset_id=asset.id)
        metrics = _asset_metrics(asset.id, analytics)
        rate = _rate(attributed["conversions"], tracking["sessions"])
        classification = rules.classify_content_performance(
            sessions=tracking["sessions"],
            conversions=attributed["conversions"],
            conversion_rate=rate,
            impressions=metrics["gsc_impressions"] or 0,
            ctr=metrics["gsc_ctr"],
            has_tracking_data=tracking["events"] > 0,
            has_search_data=(metrics["gsc_impressions"] or 0) > 0 or (metrics["ga4_sessions"] or 0) > 0,
        )
        decision_type = None
        recommendation = ""
        reasoning = ""
        priority = "medium"
        if classification["status"] == "weak" and (metrics["gsc_impressions"] or 0) >= rules.GSC_MIN_IMPRESSIONS:
            decision_type = "optimize_existing_content"
            recommendation = "该内容有搜索曝光但点击表现偏弱，建议优化标题与摘要。"
            reasoning = classification["reason"]
        elif classification["status"] == "no_conversion":
            decision_type = "investigate_data"
            priority = "high"
            recommendation = "该内容有访问但几乎没有转化，先检查内容与转化目标的匹配度及落地页路径。"
            reasoning = classification["reason"]
        elif classification["status"] == "strong":
            decision_type = "produce_more_content"
            recommendation = "该内容转化表现较好，可继续生产同类型内容并加大分发。"
            reasoning = classification["reason"]
        elif classification["status"] == "insufficient_data":
            continue
        if decision_type is None:
            continue
        suggestions.append(
            {
                "decision_type": decision_type,
                "target_type": "content",
                "target_id": asset.id,
                "target_label": asset.title,
                "priority": priority,
                "confidence": "partial" if tracking["sessions"] else "insufficient",
                "recommendation": recommendation,
                "reasoning": reasoning,
                "evidence": _evidence(
                    begin=begin,
                    finish=finish,
                    model=model,
                    sources=["first_party_tracking", "conversion_attribution", "google_search_console"],
                    metrics={
                        "first_party_sessions": tracking["sessions"],
                        "first_party_page_views": tracking["page_views"],
                        "attributed_conversions": attributed["conversions"],
                        "conversion_value": attributed["value"],
                        "gsc_clicks": metrics["gsc_clicks"],
                        "gsc_impressions": metrics["gsc_impressions"],
                        "gsc_ctr": metrics["gsc_ctr"],
                        "performance_status": classification["status"],
                    },
                    data_state={"tracking": rules.STATE_AVAILABLE if tracking["events"] else rules.STATE_NO_DATA},
                    confidence="partial" if tracking["sessions"] else "insufficient",
                    missing=[] if tracking["sessions"] else ["第一方访问数据"],
                ),
            }
        )
    return suggestions


def _create_generated_decisions(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    begin: date,
    finish: date,
    model: str,
) -> list[dict[str, Any]]:
    suggestions = _suggestions(db, brand_id, begin, finish, model)
    existing = db.scalars(
        select(GrowthDecision).where(
            GrowthDecision.brand_id == brand_id,
            GrowthDecision.status.in_(DECISION_OPEN_STATUSES),
        )
    ).all()
    seen = {
        (row.decision_type, row.target_type, row.target_id, row.target_label)
        for row in existing
    }
    created: list[dict[str, Any]] = []
    for suggestion in suggestions:
        key = (
            suggestion["decision_type"],
            suggestion["target_type"],
            suggestion["target_id"],
            suggestion["target_label"],
        )
        if key in seen:
            continue
        seen.add(key)
        row = GrowthDecision(
            brand_id=brand_id,
            decision_type=suggestion["decision_type"],
            target_type=suggestion["target_type"],
            target_id=suggestion["target_id"],
            target_label=suggestion["target_label"],
            recommendation=suggestion["recommendation"],
            priority=suggestion["priority"],
            confidence=suggestion["confidence"],
            evidence_snapshot=suggestion["evidence"],
            reasoning=suggestion["reasoning"],
            proposed_budget_change=suggestion.get("proposed_budget_change"),
            proposed_budget_currency=suggestion.get("proposed_budget_currency"),
            status="draft",
            created_by=_actor(auth),
        )
        db.add(row)
        db.flush()
        _decision_history(
            db,
            row,
            action="generated",
            actor=row.created_by,
            from_status=None,
            to_status="draft",
            note="系统根据真实数据生成建议",
            payload={"evidence_snapshot": row.evidence_snapshot},
        )
        created.append(serialize_decision(row))
    db.commit()
    return created
