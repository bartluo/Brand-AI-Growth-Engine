from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.db.session import get_db
from app.models import Brand
from app.schemas.brand import BrandCreate, BrandOut, BrandUpdate
from app.schemas.common import Page

router = APIRouter(prefix="/api/v1/brands", tags=["M01 品牌"])


@router.get("", response_model=Page[BrandOut])
def list_brands(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = None,
    db: Session = Depends(get_db),
) -> Page[BrandOut]:
    stmt = select(Brand)
    if status:
        stmt = stmt.where(Brand.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.order_by(Brand.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).scalars()
    return Page(items=[BrandOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("", response_model=BrandOut, status_code=201)
def create_brand(payload: BrandCreate, db: Session = Depends(get_db)) -> BrandOut:
    if db.execute(select(Brand).where(Brand.slug == payload.slug)).scalar_one_or_none():
        raise ConflictError(f"品牌标识 slug 已存在: {payload.slug}")
    brand = Brand(**payload.model_dump())
    db.add(brand)
    db.commit()
    db.refresh(brand)
    return BrandOut.model_validate(brand)


@router.get("/{brand_id}", response_model=BrandOut)
def get_brand(brand_id: uuid.UUID, db: Session = Depends(get_db)) -> BrandOut:
    brand = db.get(Brand, brand_id)
    if not brand:
        raise NotFoundError("品牌", str(brand_id))
    return BrandOut.model_validate(brand)


@router.patch("/{brand_id}", response_model=BrandOut)
def update_brand(brand_id: uuid.UUID, payload: BrandUpdate, db: Session = Depends(get_db)) -> BrandOut:
    brand = db.get(Brand, brand_id)
    if not brand:
        raise NotFoundError("品牌", str(brand_id))
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(brand, key, value)
    db.commit()
    db.refresh(brand)
    return BrandOut.model_validate(brand)
