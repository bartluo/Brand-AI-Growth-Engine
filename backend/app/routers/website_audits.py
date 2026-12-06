from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audits.ssrf import assert_url_allowed, build_scope
from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.resource_guard import require_resource_brand
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models import Brand, WebsiteAudit, WebsitePage
from app.schemas.audit import AuditCreate, AuditHistoryPoint, AuditOut, PageOut
from app.schemas.common import Page
from app.worker.queue import enqueue_website_audit

router = APIRouter(prefix="/api/v1/website-audits", tags=["M04 官网技术诊断"])


@router.post("", response_model=AuditOut, status_code=202,
             dependencies=[Depends(require_permission("website_audit.run"))])
async def create_audit(payload: AuditCreate, db: Session = Depends(get_db),
                       ctx: AuthContext = Depends(get_auth_context)) -> AuditOut:
    if not db.get(Brand, payload.brand_id):
        raise NotFoundError("品牌", str(payload.brand_id))
    # 创建前即执行 SSRF 与范围校验，非法目标不会落库
    scope = build_scope(payload.target_url, payload.max_depth, payload.max_pages)
    assert_url_allowed(payload.target_url, scope)  # 私网/环回/链路本地地址直接拒绝
    audit = WebsiteAudit(
        brand_id=payload.brand_id,
        target_url=payload.target_url,
        root_domain=scope.root_domain,
        max_depth=payload.max_depth,
        max_pages=payload.max_pages,
        status="queued",
    )
    db.add(audit)
    db.commit()
    db.refresh(audit)
    await enqueue_website_audit(str(audit.id), brand_id=payload.brand_id, ctx=ctx)
    return AuditOut.model_validate(audit)


@router.get("", response_model=Page[AuditOut],
            dependencies=[Depends(require_permission("website_audit.view"))])
def list_audits(
    brand_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Page[AuditOut]:
    stmt = select(WebsiteAudit).where(WebsiteAudit.brand_id == brand_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(WebsiteAudit.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[AuditOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/history", response_model=list[AuditHistoryPoint],
            dependencies=[Depends(require_permission("website_audit.view"))])
def audit_history(brand_id: uuid.UUID, limit: int = Query(10, ge=1, le=50),
                  db: Session = Depends(get_db)) -> list[AuditHistoryPoint]:
    rows = db.execute(
        select(WebsiteAudit)
        .where(WebsiteAudit.brand_id == brand_id, WebsiteAudit.status == "succeeded")
        .order_by(WebsiteAudit.created_at.asc())
        .limit(limit)
    ).scalars()
    return [AuditHistoryPoint.model_validate(r) for r in rows]


@router.get("/{audit_id}", response_model=AuditOut,
            dependencies=[Depends(require_permission("website_audit.view")),
                          Depends(require_resource_brand(WebsiteAudit, "audit_id"))])
def get_audit(audit_id: uuid.UUID, db: Session = Depends(get_db)) -> AuditOut:
    audit = db.get(WebsiteAudit, audit_id)
    if not audit:
        raise NotFoundError("审计任务", str(audit_id))
    return AuditOut.model_validate(audit)


@router.get("/{audit_id}/pages", response_model=list[PageOut],
            dependencies=[Depends(require_permission("website_audit.view")),
                          Depends(require_resource_brand(WebsiteAudit, "audit_id"))])
def get_audit_pages(audit_id: uuid.UUID, db: Session = Depends(get_db)) -> list[PageOut]:
    if not db.get(WebsiteAudit, audit_id):
        raise NotFoundError("审计任务", str(audit_id))
    rows = db.execute(
        select(WebsitePage).where(WebsitePage.audit_id == audit_id).order_by(WebsitePage.depth, WebsitePage.url)
    ).scalars()
    return [PageOut.model_validate(r) for r in rows]


@router.post("/{audit_id}/retry", response_model=AuditOut, status_code=202,
             dependencies=[Depends(require_permission("website_audit.run")),
                           Depends(require_resource_brand(WebsiteAudit, "audit_id"))])
async def retry_audit(audit_id: uuid.UUID, db: Session = Depends(get_db),
                      ctx: AuthContext = Depends(get_auth_context)) -> AuditOut:
    audit = db.get(WebsiteAudit, audit_id)
    if not audit:
        raise NotFoundError("审计任务", str(audit_id))
    audit.status = "queued"
    audit.error_detail = None
    db.commit()
    db.refresh(audit)
    await enqueue_website_audit(str(audit.id), brand_id=audit.brand_id, ctx=ctx)
    return AuditOut.model_validate(audit)
