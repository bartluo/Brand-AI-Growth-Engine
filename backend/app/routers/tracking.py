"""P4-M14 第一方行为追踪与转化归因 API。

公开入口（无需登录，但必须携带公开 tracking key + 合法域名 + 未超限）：
- `POST /events`、`POST /events/batch`、`GET /sdk.js`

管理入口（真实 AuthContext + RBAC + 品牌隔离）：
- 读取：`content.view`；配置追踪属性 / 转化目标：`content.edit`；
- 轮换 key、删除访客数据、执行保留期清理：`content.publish`（与发布同级的高危操作）。

公开 tracking key 只用于定位品牌与配置，不承担任何认证作用。
"""
from __future__ import annotations

import uuid
from datetime import date
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse

from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.schemas import tracking as schemas
from app.tracking import ingest, sdk, service

router = APIRouter(prefix="/api/v1/tracking", tags=["P4-M14 第一方追踪"])

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
ADMIN = [Depends(require_permission("content.publish"))]


def _api_base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def _client_host(request: Request) -> str | None:
    client = getattr(request, "client", None)
    return getattr(client, "host", None) if client else None


def _origin_host(request: Request) -> str:
    origin = request.headers.get("origin") or ""
    if not origin:
        return ""
    try:
        return (urlsplit(origin).hostname or "").lower()
    except ValueError:
        return ""


# ============================================================
# 公开采集入口
# ============================================================

@router.get("/sdk.js", include_in_schema=False)
def get_sdk() -> PlainTextResponse:
    """追踪 SDK 源码。可被任意站点直接引用，不含任何密钥。"""
    return PlainTextResponse(
        sdk.sdk_source(),
        media_type="application/javascript; charset=utf-8",
        headers={"Cache-Control": "public, max-age=300"},
    )


@router.post("/events")
def post_event(request: Request, payload: schemas.EventIn, db=Depends(get_db)):
    """公开单条事件采集。重复 event_id 返回 duplicates=1，不重复入库。"""
    data = payload.model_dump()
    tracking_key = data.pop("tracking_key")
    result = ingest.ingest_payload(
        db,
        tracking_key=tracking_key,
        events=[data],
        origin_host=_origin_host(request),
        client_host=_client_host(request),
    )
    db.commit()
    return result


@router.post("/events/batch")
def post_event_batch(request: Request, payload: schemas.EventBatchIn, db=Depends(get_db)):
    """公开批量事件采集（单次最多 50 条）。"""
    result = ingest.ingest_payload(
        db,
        tracking_key=payload.tracking_key,
        events=[item.model_dump() for item in payload.events],
        origin_host=_origin_host(request),
        client_host=_client_host(request),
    )
    db.commit()
    return result


# ============================================================
# 追踪属性
# ============================================================

@router.get("/properties", dependencies=VIEW)
def list_properties(request: Request, brand_id: uuid.UUID = Query(...), db=Depends(get_db)):
    auth = get_auth_context(request)
    items = service.list_properties(db, auth, brand_id, _api_base(request))
    return {"brand_id": brand_id, "items": items, "total": len(items)}


@router.post("/properties", dependencies=EDIT)
def create_property(request: Request, payload: schemas.PropertyCreate, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.create_property(db, auth, payload.model_dump(), _api_base(request))


@router.patch("/properties/{property_id}", dependencies=EDIT)
def update_property(
    request: Request,
    property_id: uuid.UUID,
    payload: schemas.PropertyUpdate,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.update_property(
        db, auth, property_id, payload.model_dump(exclude_unset=True), _api_base(request)
    )


@router.post("/properties/{property_id}/rotate-key", dependencies=ADMIN)
def rotate_key(request: Request, property_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.rotate_key(db, auth, property_id, _api_base(request))


# ============================================================
# 事件 / 会话 / 转化查询
# ============================================================

@router.get("/events", dependencies=VIEW)
def list_events(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    event_name: str | None = Query(default=None, max_length=120),
    event_type: str | None = Query(default=None),
    visitor_id: str | None = Query(default=None, max_length=64),
    keyword: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_events(
        db, auth, brand_id=brand_id, date_from=date_from, date_to=date_to,
        event_name=event_name, event_type=event_type, visitor_id=visitor_id,
        page_keyword=keyword, page=page, page_size=page_size,
    )


@router.get("/sessions", dependencies=VIEW)
def list_sessions(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    utm_source: str | None = Query(default=None, max_length=200),
    utm_medium: str | None = Query(default=None, max_length=200),
    utm_campaign: str | None = Query(default=None, max_length=200),
    visitor_id: str | None = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_sessions(
        db, auth, brand_id=brand_id, date_from=date_from, date_to=date_to,
        utm_source=utm_source, utm_medium=utm_medium, utm_campaign=utm_campaign,
        visitor_id=visitor_id, page=page, page_size=page_size,
    )


@router.get("/conversions", dependencies=VIEW)
def list_conversions(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    event_name: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.list_events(
        db, auth, brand_id=brand_id, date_from=date_from, date_to=date_to,
        event_name=event_name, only_conversions=True, page=page, page_size=page_size,
    )


# ============================================================
# 转化目标
# ============================================================

@router.get("/conversion-definitions", dependencies=VIEW)
def list_definitions(request: Request, brand_id: uuid.UUID = Query(...), db=Depends(get_db)):
    auth = get_auth_context(request)
    items = service.list_definitions(db, auth, brand_id)
    return {"brand_id": brand_id, "items": items, "total": len(items)}


@router.post("/conversion-definitions", dependencies=EDIT)
def create_definition(
    request: Request, payload: schemas.ConversionDefinitionCreate, db=Depends(get_db)
):
    auth = get_auth_context(request)
    return service.create_definition(db, auth, payload.model_dump())


@router.patch("/conversion-definitions/{definition_id}", dependencies=EDIT)
def update_definition(
    request: Request,
    definition_id: uuid.UUID,
    payload: schemas.ConversionDefinitionUpdate,
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.update_definition(
        db, auth, definition_id, payload.model_dump(exclude_unset=True)
    )


@router.get("/conversion-definitions/{definition_id}/history", dependencies=VIEW)
def definition_history(request: Request, definition_id: uuid.UUID, db=Depends(get_db)):
    auth = get_auth_context(request)
    return service.definition_history(db, auth, definition_id)


# ============================================================
# 分析与效果
# ============================================================

@router.get("/overview", dependencies=VIEW)
def get_overview(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.overview(
        db, auth, brand_id=brand_id, date_from=date_from, date_to=date_to,
        api_base=_api_base(request),
    )


@router.get("/attribution", dependencies=VIEW)
def get_attribution(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    model: str = Query(default="last_touch", pattern="^(first_touch|last_non_direct|last_touch|direct)$"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.attribution_analysis(
        db, auth, brand_id=brand_id, model=model,
        date_from=date_from, date_to=date_to, limit=limit,
    )


@router.get("/content-performance", dependencies=VIEW)
def get_content_performance(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.content_performance(
        db, auth, brand_id=brand_id, date_from=date_from, date_to=date_to
    )


@router.get("/campaign-performance", dependencies=VIEW)
def get_campaign_performance(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    db=Depends(get_db),
):
    auth = get_auth_context(request)
    return service.campaign_performance(
        db, auth, brand_id=brand_id, date_from=date_from, date_to=date_to
    )


# ============================================================
# 隐私与保留期
# ============================================================

@router.delete("/visitors/{visitor_id}", dependencies=ADMIN)
def delete_visitor(
    request: Request,
    visitor_id: str,
    brand_id: uuid.UUID = Query(...),
    db=Depends(get_db),
):
    """删除指定匿名访客的全部追踪数据（事件、会话、归因、访客记录）。"""
    auth = get_auth_context(request)
    return service.delete_visitor_data(db, auth, brand_id=brand_id, visitor_id=visitor_id)


@router.post("/retention/purge", dependencies=ADMIN)
def purge_retention(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    db=Depends(get_db),
):
    """按属性保留期立即清理过期数据（Worker 也会每日自动执行）。"""
    auth = get_auth_context(request)
    service.resolve_brand(db, auth, brand_id)
    return service.purge_expired_data(db, brand_id=brand_id)


@router.get("/privacy", dependencies=VIEW)
def get_privacy(request: Request, brand_id: uuid.UUID = Query(...), db=Depends(get_db)):
    """隐私与配置说明（供管理界面展示，不返回任何凭证或密钥）。"""
    auth = get_auth_context(request)
    items = service.list_properties(db, auth, brand_id, _api_base(request))
    return {
        "brand_id": brand_id,
        "items": [
            {
                "property_id": item["id"],
                "property_name": item["property_name"],
                "tracking_status": item["tracking_status"],
                "effective_config": item["effective_config"],
            }
            for item in items
        ],
        "principles": [
            "只采集第一方行为事件：页面浏览、会话开始、自定义事件与业务转化",
            "不采集密码、表单内容、支付信息、证件号、联系方式等敏感信息",
            "不保存完整 IP，不使用设备指纹或跨站隐蔽追踪",
            "匿名 visitor/session 标识可随时通过 SDK 的 reset() 或后台删除重置",
            "跨会话归因服从同意状态与保留期设置，超期数据由 Worker 定期清理",
            "公开 tracking key 是公开标识，不具备任何管理或认证权限",
        ],
    }

