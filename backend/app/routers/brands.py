from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_auth_context, get_current_user, require_permission
from app.auth.context import AuthContext
from app.auth.resolver import TENANT_ROLE_CODES, ResolvedUser
from app.core.exceptions import ConflictError, NotFoundError
from app.db.session import get_db
from app.models import Brand, UserBrandPermission, UserOrgMember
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


def _resolve_creator_org_id(db: Session, ctx: AuthContext) -> uuid.UUID | None:
    """P1-10E：品牌组织归属只能来自可信 JWT 用户的唯一组织成员关系。

    - super_admin：保持既有平台级语义（org_id 为空），不改变其管理能力；
    - API Key / 匿名 / 无 user_id 的非 super_admin：禁止创建品牌（关闭 U10 孤儿品牌入口）；
    - 非 super_admin JWT：必须恰好一条可信 UserOrgMember；0 条或多条一律 fail-closed，
      禁止 next(iter(org_roles)) 式随机选择，也不允许留下 org_id=NULL 作为降级成功路径。
    """
    if ctx.is_super_admin:
        return None
    if ctx.auth_type != "jwt" or ctx.user_id is None:
        raise HTTPException(
            status_code=403,
            detail="仅 JWT 登录用户可创建品牌；API Key/匿名主体禁止创建品牌",
        )
    resolved = ResolvedUser(ctx.user_id)
    resolved.load()
    if resolved.is_super_admin:
        return None
    org_ids = db.execute(
        select(UserOrgMember.org_id).where(
            UserOrgMember.user_id == ctx.user_id,
            UserOrgMember.role_code.in_(TENANT_ROLE_CODES),
        )
    ).scalars().all()
    if not org_ids:
        raise HTTPException(status_code=403, detail="当前用户没有组织成员关系，禁止创建品牌")
    if len(org_ids) > 1:
        raise HTTPException(
            status_code=403,
            detail="当前用户属于多个组织且请求未指定组织，禁止创建品牌",
        )
    return org_ids[0]


@router.post("", response_model=BrandOut, status_code=201,
            dependencies=[Depends(require_permission("brand.create"))])
def create_brand(
    payload: BrandCreate,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> BrandOut:
    # P1-10E：身份与组织归属判定先于任何数据库写入，拒绝不产生半成品数据
    org_id = _resolve_creator_org_id(db, ctx)
    if db.execute(select(Brand).where(Brand.slug == payload.slug)).scalar_one_or_none():
        raise ConflictError(f"品牌标识 slug 已存在: {payload.slug}")
    brand = Brand(**payload.model_dump())
    brand.org_id = org_id
    db.add(brand)
    db.flush()
    # 创建者自动获得 brand_manager 直接品牌权限（UserBrandPermission）
    db.add(UserBrandPermission(
        user_id=ctx.user_id,
        brand_id=brand.id,
        role_code="brand_manager",
        granted_by=ctx.user_id,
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
