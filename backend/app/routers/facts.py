from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_permission
from app.auth.resource_guard import require_resource_brand
from app.core.exceptions import NotFoundError, ValidationError
from app.db.session import get_db
from app.models import Brand, BrandFact, Product
from app.schemas.fact import FactCreate, FactOut, FactUpdate
from app.schemas.common import Page

router = APIRouter(prefix="/api/v1/facts", tags=["M01 品牌事实"])


@router.get("", response_model=Page[FactOut],
            dependencies=[Depends(require_permission("fact.view"))])
def list_facts(
    brand_id: uuid.UUID,
    review_status: str | None = None,
    product_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Page[FactOut]:
    stmt = select(BrandFact).where(BrandFact.brand_id == brand_id)
    if review_status:
        stmt = stmt.where(BrandFact.review_status == review_status)
    if product_id:
        stmt = stmt.where(BrandFact.product_id == product_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(BrandFact.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[FactOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("", response_model=FactOut, status_code=201,
             dependencies=[Depends(require_permission("fact.edit"))])
def create_fact(payload: FactCreate, db: Session = Depends(get_db)) -> FactOut:
    if not db.get(Brand, payload.brand_id):
        raise NotFoundError("品牌", str(payload.brand_id))
    if payload.product_id:
        product = db.get(Product, payload.product_id)
        if not product:
            raise NotFoundError("产品", str(payload.product_id))
        # P1-09-U1：产品必须属于当前品牌，拒绝跨品牌间接引用
        if product.brand_id != payload.brand_id:
            raise ValidationError("产品不属于当前品牌，拒绝跨品牌引用")
    # 已验证事实必须具备来源链接；推测内容不允许标记为 verified
    if payload.review_status == "verified" and not payload.source_url:
        raise ValidationError("已验证事实必须提供来源链接 source_url")
    data = payload.model_dump()
    data["verified_at"] = datetime.now(timezone.utc) if payload.review_status == "verified" else None
    fact = BrandFact(**data)
    db.add(fact)
    db.commit()
    db.refresh(fact)
    return FactOut.model_validate(fact)


@router.patch("/{fact_id}", response_model=FactOut,
              dependencies=[Depends(require_permission("fact.edit")),
                            Depends(require_resource_brand(BrandFact, "fact_id"))])
def update_fact(fact_id: uuid.UUID, payload: FactUpdate, db: Session = Depends(get_db)) -> FactOut:
    fact = db.get(BrandFact, fact_id)
    if not fact:
        raise NotFoundError("品牌事实", str(fact_id))
    updates = payload.model_dump(exclude_unset=True)
    if updates.get("review_status") == "verified" and not (updates.get("source_url") or fact.source_url):
        raise ValidationError("已验证事实必须提供来源链接 source_url")
    if updates.get("review_status") == "verified":
        updates["verified_at"] = datetime.now(timezone.utc)
    for key, value in updates.items():
        setattr(fact, key, value)
    db.commit()
    db.refresh(fact)
    return FactOut.model_validate(fact)
