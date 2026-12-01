from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_permission
from app.auth.resource_guard import require_resource_brand
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models import Brand, Product
from app.schemas.common import Page
from app.schemas.product import ProductCreate, ProductOut, ProductUpdate

router = APIRouter(prefix="/api/v1/products", tags=["M01 产品"])


@router.get("", response_model=Page[ProductOut],
            dependencies=[Depends(require_permission("product.view"))])
def list_products(
    brand_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Page[ProductOut]:
    stmt = select(Product).where(Product.brand_id == brand_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(Product.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[ProductOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("", response_model=ProductOut, status_code=201,
            dependencies=[Depends(require_permission("product.edit"))])
def create_product(payload: ProductCreate, db: Session = Depends(get_db)) -> ProductOut:
    if not db.get(Brand, payload.brand_id):
        raise NotFoundError("品牌", str(payload.brand_id))
    product = Product(**payload.model_dump())
    db.add(product)
    db.commit()
    db.refresh(product)
    return ProductOut.model_validate(product)


@router.get("/{product_id}", response_model=ProductOut,
            dependencies=[Depends(require_permission("product.view")),
                          Depends(require_resource_brand(Product, "product_id"))])
def get_product(product_id: uuid.UUID, db: Session = Depends(get_db)) -> ProductOut:
    product = db.get(Product, product_id)
    if not product:
        raise NotFoundError("产品", str(product_id))
    return ProductOut.model_validate(product)


@router.patch("/{product_id}", response_model=ProductOut,
              dependencies=[Depends(require_permission("product.edit")),
                            Depends(require_resource_brand(Product, "product_id"))])
def update_product(product_id: uuid.UUID, payload: ProductUpdate, db: Session = Depends(get_db)) -> ProductOut:
    product = db.get(Product, product_id)
    if not product:
        raise NotFoundError("产品", str(product_id))
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(product, key, value)
    db.commit()
    db.refresh(product)
    return ProductOut.model_validate(product)


@router.delete("/{product_id}", status_code=204, response_model=None,
               dependencies=[Depends(require_permission("product.edit")),
                             Depends(require_resource_brand(Product, "product_id"))])
def deactivate_product(product_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    product = db.get(Product, product_id)
    if not product:
        raise NotFoundError("产品", str(product_id))
    product.status = "discontinued"  # 软删除，不物理移除
    db.commit()
