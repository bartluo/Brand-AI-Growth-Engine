"""P4-M12 SEO/GEO 数据分析与搜索表现工作台 API。

安全边界：
- 全部读取接口使用真实 AuthContext + 品牌隔离；
- 连接配置与同步操作使用现有管理权限码 `content.edit`，读取使用 `content.view`；
- 任何接口都不返回 OAuth 凭证、access_token 或 refresh_token；
- OAuth 回调由一次性 state 保护，不依赖 Cookie 会话。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request

from app.analytics import service
from app.auth.dependencies import get_auth_context, require_permission
from app.db.session import get_db
from app.schemas import analytics as schemas

router = APIRouter(prefix="/api/v1/analytics", tags=["P4-M12 SEO/GEO 数据分析"])

VIEW = [Depends(require_permission("content.view"))]
MANAGE = [Depends(require_permission("content.edit"))]

DEFAULT_RANGE_DAYS = 28


def _range(start: date | None, end: date | None) -> tuple[date, date]:
    today = datetime.now(timezone.utc).date()
    finish = end or today
    begin = start or (finish - timedelta(days=DEFAULT_RANGE_DAYS - 1))
    return begin, finish


# ============================================================
# 连接管理
# ============================================================

@router.get("/connections", dependencies=VIEW, response_model=list[schemas.ConnectionOut])
def list_connections(
    request: Request,
    brand_id: uuid.UUID | None = Query(default=None),
    db=Depends(get_db),
):
    return service.list_connections(db, get_auth_context(request), brand_id)


@router.post("/connections", dependencies=MANAGE, response_model=schemas.ConnectionOut, status_code=201)
def create_connection(request: Request, payload: schemas.ConnectionCreate, db=Depends(get_db)):
    result = service.create_connection(db, get_auth_context(request), payload)
    db.commit()
    return result


@router.get("/connections/{connection_id}", dependencies=VIEW, response_model=schemas.ConnectionOut)
def get_connection(request: Request, connection_id: uuid.UUID, db=Depends(get_db)):
    return service.get_connection(db, get_auth_context(request), connection_id)


@router.post(
    "/connections/{connection_id}/oauth-callback",
    dependencies=MANAGE,
    response_model=schemas.ConnectionOut,
)
def oauth_callback(
    request: Request,
    connection_id: uuid.UUID,
    payload: schemas.OAuthCallbackIn,
    db=Depends(get_db),
):
    """OAuth 回调落库。

    Google 授权完成后由前端回调页携带当前登录态转发到这里，因此：
    - 仍然要求真实登录身份与品牌权限（不存在匿名的状态变更端点）；
    - 同时用服务端一次性 state 哈希 + 过期时间防止授权结果被伪造或重放；
    - 凭证只在这里被加密写入，接口响应永远不含 token。
    """
    auth = get_auth_context(request)
    service.get_connection_row(db, auth, connection_id)  # 跨品牌按不存在处理
    try:
        row = service.complete_oauth(db, connection_id=connection_id, state=payload.state, code=payload.code)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return service.connection_out(row)


@router.patch("/connections/{connection_id}", dependencies=MANAGE, response_model=schemas.ConnectionOut)
def update_connection(
    request: Request,
    connection_id: uuid.UUID,
    payload: schemas.ConnectionPatch,
    db=Depends(get_db),
):
    result = service.update_connection(db, get_auth_context(request), connection_id, payload)
    db.commit()
    return result


@router.post("/connections/{connection_id}/authorize", dependencies=MANAGE, response_model=schemas.AuthorizeOut)
def authorize_connection(request: Request, connection_id: uuid.UUID, db=Depends(get_db)):
    result = service.authorize_connection(db, get_auth_context(request), connection_id)
    db.commit()
    return result


@router.post("/connections/{connection_id}/disconnect", dependencies=MANAGE, response_model=schemas.ConnectionOut)
def disconnect_connection(request: Request, connection_id: uuid.UUID, db=Depends(get_db)):
    result = service.disconnect_connection(db, get_auth_context(request), connection_id)
    db.commit()
    return result


@router.post("/connections/{connection_id}/sync", dependencies=MANAGE, response_model=schemas.SyncJobOut)
async def trigger_sync(
    request: Request,
    connection_id: uuid.UUID,
    payload: schemas.SyncTrigger | None = None,
    db=Depends(get_db),
):
    """手动触发同步：先落库任务，再入队；入队失败如实标记失败。"""
    auth = get_auth_context(request)
    body = payload or schemas.SyncTrigger()
    job = service.create_sync_job(
        db, auth, connection_id, date_from=body.date_from, date_to=body.date_to
    )
    db.commit()
    from app.worker.queue import enqueue_analytics_sync

    try:
        await enqueue_analytics_sync(str(job.id), job.brand_id, auth)
    except Exception as exc:  # 队列不可用不能伪装成已排队
        service.mark_enqueue_failed(db, job, f"任务入队失败：{type(exc).__name__}")
        db.commit()
        raise service.ApiException(503, "QUEUE_UNAVAILABLE", "同步任务队列不可用，请稍后重试") from exc
    return service.sync_job_out(job)


@router.get("/connections/{connection_id}/sync-jobs", dependencies=VIEW, response_model=list[schemas.SyncJobOut])
def list_sync_jobs(
    request: Request,
    connection_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    db=Depends(get_db),
):
    return service.list_sync_jobs(db, get_auth_context(request), connection_id, limit=limit)


# ============================================================
# 搜索表现 / 站点分析
# ============================================================

@router.get("/overview", dependencies=VIEW, response_model=schemas.OverviewOut)
def get_overview(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    db=Depends(get_db),
):
    begin, finish = _range(start, end)
    return service.overview(
        db, get_auth_context(request), brand_id=brand_id, start=begin, end=finish
    )


@router.get("/search-performance", dependencies=VIEW, response_model=schemas.SearchPerformanceOut)
def search_performance(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    connection_id: uuid.UUID | None = Query(default=None),
    group_by: str = Query(default="total"),
    query: str | None = Query(default=None),
    page: str | None = Query(default=None),
    device: str | None = Query(default=None),
    country: str | None = Query(default=None),
    search_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    db=Depends(get_db),
):
    begin, finish = _range(start, end)
    return service.search_performance(
        db,
        get_auth_context(request),
        brand_id=brand_id,
        start=begin,
        end=finish,
        connection_id=connection_id,
        group_by=group_by,
        query_text=query,
        page=page,
        device=device,
        country=country,
        search_type=search_type,
        limit=limit,
    )


@router.get("/web-analytics", dependencies=VIEW, response_model=schemas.WebAnalyticsOut)
def web_analytics(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    connection_id: uuid.UUID | None = Query(default=None),
    group_by: str = Query(default="total"),
    page_path: str | None = Query(default=None),
    source: str | None = Query(default=None),
    medium: str | None = Query(default=None),
    device_category: str | None = Query(default=None),
    country: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    db=Depends(get_db),
):
    begin, finish = _range(start, end)
    return service.web_analytics(
        db,
        get_auth_context(request),
        brand_id=brand_id,
        start=begin,
        end=finish,
        connection_id=connection_id,
        group_by=group_by,
        page_path=page_path,
        source=source,
        medium=medium,
        device_category=device_category,
        country=country,
        limit=limit,
    )


@router.get("/pages", dependencies=VIEW, response_model=schemas.PagesOut)
def pages(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    connection_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db=Depends(get_db),
):
    begin, finish = _range(start, end)
    return service.pages_performance(
        db,
        get_auth_context(request),
        brand_id=brand_id,
        start=begin,
        end=finish,
        connection_id=connection_id,
        limit=limit,
    )


@router.get("/content-performance", dependencies=VIEW, response_model=schemas.ContentPerformanceOut)
def content_performance(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    start: date | None = Query(default=None),
    end: date | None = Query(default=None),
    content_asset_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db=Depends(get_db),
):
    begin, finish = _range(start, end)
    return service.content_performance(
        db,
        get_auth_context(request),
        brand_id=brand_id,
        start=begin,
        end=finish,
        content_asset_id=content_asset_id,
        limit=limit,
    )


# ============================================================
# 页面 URL 关联
# ============================================================

@router.get("/page-mappings", dependencies=VIEW, response_model=list[schemas.PageMappingOut])
def list_page_mappings(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    content_asset_id: uuid.UUID | None = Query(default=None),
    match_status: str | None = Query(default=None),
    db=Depends(get_db),
):
    return service.list_page_mappings(
        db,
        get_auth_context(request),
        brand_id=brand_id,
        content_asset_id=content_asset_id,
        match_status=match_status,
    )


@router.post("/page-mappings/sync", dependencies=MANAGE)
def sync_publishing_mappings(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    db=Depends(get_db),
):
    """用真实发布记录里的 external_url 建立页面关联（不做标题推断）。"""
    result = service.sync_publishing_mappings(db, get_auth_context(request), brand_id)
    db.commit()
    return result


@router.post("/page-mappings", dependencies=MANAGE, response_model=schemas.PageMappingOut, status_code=201)
def create_page_mapping(request: Request, payload: schemas.PageMappingCreate, db=Depends(get_db)):
    result = service.create_page_mapping(db, get_auth_context(request), payload)
    db.commit()
    return result


@router.patch("/page-mappings/{mapping_id}", dependencies=MANAGE, response_model=schemas.PageMappingOut)
def update_page_mapping(
    request: Request,
    mapping_id: uuid.UUID,
    payload: schemas.PageMappingPatch,
    db=Depends(get_db),
):
    result = service.update_page_mapping(db, get_auth_context(request), mapping_id, payload)
    db.commit()
    return result


@router.delete("/page-mappings/{mapping_id}", dependencies=MANAGE, status_code=204)
def delete_page_mapping(request: Request, mapping_id: uuid.UUID, db=Depends(get_db)):
    service.delete_page_mapping(db, get_auth_context(request), mapping_id)
    db.commit()
