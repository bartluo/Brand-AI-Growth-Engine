from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_permission
from app.auth.resource_guard import require_resource_brand
from app.authority.checker import check_source
from app.core.exceptions import NotFoundError, ValidationError
from app.db.session import get_db
from app.models import AuthoritySource, Brand, SourceCheck
from app.schemas.authority import CheckOut, SourceCreate, SourceOut, SourceUpdate
from app.schemas.common import Page

router = APIRouter(prefix="/api/v1/authority-sources", tags=["M06 权威信源"])


@router.get("", response_model=Page[SourceOut],
            dependencies=[Depends(require_permission("authority.view"))])
def list_sources(
    brand_id: uuid.UUID,
    source_type: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Page[SourceOut]:
    stmt = select(AuthoritySource).where(AuthoritySource.brand_id == brand_id)
    if source_type:
        stmt = stmt.where(AuthoritySource.source_type == source_type)
    if status:
        stmt = stmt.where(AuthoritySource.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(AuthoritySource.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[SourceOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("", response_model=SourceOut, status_code=201,
             dependencies=[Depends(require_permission("authority.edit"))])
def create_source(payload: SourceCreate, db: Session = Depends(get_db)) -> SourceOut:
    if not db.get(Brand, payload.brand_id):
        raise NotFoundError("品牌", str(payload.brand_id))
    from urllib.parse import urlparse

    host = (urlparse(payload.url).hostname or "").lower()
    if not host:
        raise ValidationError("信源 URL 无效")
    source = AuthoritySource(
        **payload.model_dump(),
        domain=".".join(host.split(".")[-2:]),
    )
    db.add(source)
    db.commit()
    db.refresh(source)
    return SourceOut.model_validate(source)


@router.patch("/{source_id}", response_model=SourceOut,
              dependencies=[Depends(require_permission("authority.edit")),
                            Depends(require_resource_brand(AuthoritySource, "source_id"))])
def update_source(source_id: uuid.UUID, payload: SourceUpdate,
                  db: Session = Depends(get_db)) -> SourceOut:
    source = db.get(AuthoritySource, source_id)
    if not source:
        raise NotFoundError("信源", str(source_id))
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(source, key, value)
    db.commit()
    db.refresh(source)
    return SourceOut.model_validate(source)


@router.post("/{source_id}/check", response_model=CheckOut, status_code=201,
             dependencies=[Depends(require_permission("authority.edit")),
                           Depends(require_resource_brand(AuthoritySource, "source_id"))])
def run_check(source_id: uuid.UUID, db: Session = Depends(get_db)) -> CheckOut:
    """同步执行一次公开页面检查（单页，受 SSRF 防护约束）。"""
    source = db.get(AuthoritySource, source_id)
    if not source:
        raise NotFoundError("信源", str(source_id))
    check_source(str(source_id))
    check = db.execute(
        select(SourceCheck).where(SourceCheck.source_id == source_id)
        .order_by(SourceCheck.checked_at.desc()).limit(1)
    ).scalar_one()
    return CheckOut.model_validate(check)


@router.get("/{source_id}/checks", response_model=list[CheckOut],
            dependencies=[Depends(require_permission("authority.view")),
                          Depends(require_resource_brand(AuthoritySource, "source_id"))])
def list_checks(source_id: uuid.UUID, db: Session = Depends(get_db)) -> list[CheckOut]:
    if not db.get(AuthoritySource, source_id):
        raise NotFoundError("信源", str(source_id))
    rows = db.execute(
        select(SourceCheck).where(SourceCheck.source_id == source_id)
        .order_by(SourceCheck.checked_at.desc()).limit(50)
    ).scalars()
    return [CheckOut.model_validate(r) for r in rows]
