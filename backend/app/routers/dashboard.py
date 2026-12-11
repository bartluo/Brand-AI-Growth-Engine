from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.resource_guard import assert_brand_access
from app.core.exceptions import ValidationError
from app.dashboard.reports import PERIOD_DAYS, build_report, export_report
from app.dashboard.service import build_dashboard
from app.db.session import get_db
from app.models import AuthoritySource, SourceCheck

router = APIRouter(tags=["后台仪表盘与报告"])


@router.get("/api/v1/dashboard/summary",
            dependencies=[Depends(require_permission("dashboard.view"))])
def dashboard_summary(brand_id: uuid.UUID) -> dict:
    return build_dashboard(str(brand_id))


@router.get("/api/v1/authority-sources/trend",
            dependencies=[Depends(require_permission("authority.view"))])
def authority_trend(brand_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    """信源变化趋势：每个信源的最近状态 + 累计检查次数。"""
    sources = db.execute(
        select(AuthoritySource).where(AuthoritySource.brand_id == brand_id)
    ).scalars().all()
    items = []
    for source in sources:
        check_count = db.execute(
            select(func.count()).select_from(SourceCheck).where(
                SourceCheck.source_id == source.id)
        ).scalar()
        items.append({
            "source_id": str(source.id),
            "name": source.name,
            "source_type": source.source_type,
            "trust_level": float(source.trust_level),
            "mentioned": source.last_mentioned,
            "has_brand_link": source.last_has_brand_link,
            "status_code": source.last_status_code,
            "last_checked_at": source.last_checked_at.isoformat()
            if source.last_checked_at else None,
            "check_count": check_count,
        })
    mentioned = sum(1 for i in items if i["mentioned"])
    return {"total": len(items), "mentioned": mentioned, "sources": items}


@router.get("/api/v1/reports",
            dependencies=[Depends(require_permission("report.view"))])
def get_report(
    brand_id: uuid.UUID,
    report_type: str = Query(pattern="^(growth|ai_visibility|website_diagnosis|competitor|content)$"),
    period: str = Query(default="weekly", pattern=f"^({'|'.join(PERIOD_DAYS)})$"),
    ctx: AuthContext = Depends(get_auth_context),
) -> dict:
    # P1-10C-R1：报告直接读取 Competitors 数据（report_type=competitor），
    # 必须在 build_report 之前做端点级品牌授权（第二道防线）。
    assert_brand_access(ctx, brand_id, "GET /reports")
    return build_report(str(brand_id), report_type, period)


@router.get("/api/v1/reports/export",
            dependencies=[Depends(require_permission("report.export"))])
def export(
    brand_id: uuid.UUID,
    report_type: str = Query(pattern="^(growth|ai_visibility|website_diagnosis|competitor|content)$"),
    period: str = Query(default="weekly", pattern=f"^({'|'.join(PERIOD_DAYS)})$"),
    format: str = Query(default="markdown", pattern="^(markdown|csv|json)$"),
    ctx: AuthContext = Depends(get_auth_context),
) -> Response:
    # P1-10C-R1：导出与报告同源（competitor 报告读取竞品数据），先做品牌授权再构建。
    assert_brand_access(ctx, brand_id, "GET /reports/export")
    report = build_report(str(brand_id), report_type, period)
    if report.get("error"):
        raise ValidationError(report["error"])
    media_type, filename, body = export_report(report, format)
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
