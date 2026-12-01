from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_auth_context, get_current_user, require_permission
from app.auth.context import AuthContext
from app.auth.resolver import ResolvedUser
from app.core.exceptions import ConflictError, NotFoundError
from app.db.session import get_db
from app.models import Brand, UserBrandPermission
from app.schemas.brand import BrandCreate, BrandOut, BrandUpdate
from app.schemas.common import Page

router = APIRouter(prefix="/api/v1/brands", tags=["M01 品牌"])


@router.get("", response_model=Page[BrandOut],
            dependencies=[Depends(require_permission("brand.view"))])
def list_brands(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = None,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> Page[BrandOut]:
    stmt = select(Brand)
    if status:
        stmt = stmt.where(Brand.status == status)
    # 阶段16.1.1 F-03：非 super_admin 严格按组织边界过滤，禁止跨组织枚举
    if not ctx.is_super_admin:
        if ctx.org_id is None:
            stmt = stmt.where(False)
        else:
            stmt = stmt.where(Brand.org_id == ctx.org_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.order_by(Brand.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).scalars()
    return Page(items=[BrandOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("", response_model=BrandOut, status_code=201,
            dependencies=[Depends(require_permission("brand.create"))])
def create_brand(
    payload: BrandCreate,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> BrandOut:
    if db.execute(select(Brand).where(Brand.slug == payload.slug)).scalar_one_or_none():
        raise ConflictError(f"品牌标识 slug 已存在: {payload.slug}")
    brand = Brand(**payload.model_dump())
    db.add(brand)
    # M15 归属：仅在已登录（JWT）时写入 org 归属与创建者品牌权限。
    user_id = ctx.user_id
    if user_id is not None:
        resolved = ResolvedUser(user_id)
        resolved.load()
        if not resolved.is_super_admin and resolved.org_roles:
            brand.org_id = next(iter(resolved.org_roles))
        db.flush()
        # 创建者自动获得 brand_manager 直接品牌权限（UserBrandPermission）
        db.add(UserBrandPermission(
            user_id=resolved.user_id,
            brand_id=brand.id,
            role_code="brand_manager",
            granted_by=resolved.user_id,
        ))
    db.commit()
    db.refresh(brand)
    return BrandOut.model_validate(brand)


@router.get("/{brand_id}", response_model=BrandOut,
            dependencies=[Depends(require_permission("brand.view"))])
def get_brand(brand_id: uuid.UUID, db: Session = Depends(get_db)) -> BrandOut:
    brand = db.get(Brand, brand_id)
    if not brand:
        raise NotFoundError("品牌", str(brand_id))
    return BrandOut.model_validate(brand)


@router.patch("/{brand_id}", response_model=BrandOut,
              dependencies=[Depends(require_permission("brand.edit"))])
def update_brand(brand_id: uuid.UUID, payload: BrandUpdate, db: Session = Depends(get_db)) -> BrandOut:
    brand = db.get(Brand, brand_id)
    if not brand:
        raise NotFoundError("品牌", str(brand_id))
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(brand, key, value)
    db.commit()
    db.refresh(brand)
    return BrandOut.model_validate(brand)
