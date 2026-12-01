from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.resource_guard import require_resource_brand
from app.competitor.compare import compare_competitors, competitor_history
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models import Brand, Competitor, CompetitorSnapshot
from app.schemas.common import Page
from app.schemas.competitor import CompetitorCreate, CompetitorOut, CompetitorUpdate

router = APIRouter(prefix="/api/v1/competitors", tags=["M09 竞品情报"])


def _check_brand(ctx: AuthContext, brand_id: uuid.UUID, label: str) -> None:
    """JWT 用户做品牌归属校验；API Key 走其作用域；宽松模式匿名跳过。"""
    if ctx.user_id is not None and not ctx.is_super_admin:
        if not ctx.can_access_brand(brand_id):
            from fastapi import HTTPException
            raise HTTPException(status_code=403, detail=f"无权限访问品牌 {brand_id}（{label}）")


@router.get("", response_model=Page[CompetitorOut],
            dependencies=[Depends(require_permission("competitor.view"))])
def list_competitors(
    request: Request,
    brand_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> Page[CompetitorOut]:
    _check_brand(ctx, brand_id, "GET /competitors")
    stmt = select(Competitor).where(Competitor.brand_id == brand_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(Competitor.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[CompetitorOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("", response_model=CompetitorOut, status_code=201,
             dependencies=[Depends(require_permission("competitor.edit"))])
def create_competitor(request: Request, payload: CompetitorCreate, db: Session = Depends(get_db),
                      ctx: AuthContext = Depends(get_auth_context)) -> CompetitorOut:
    _check_brand(ctx, payload.brand_id, "POST /competitors")
    if not db.get(Brand, payload.brand_id):
        raise NotFoundError("品牌", str(payload.brand_id))
    comp = Competitor(**payload.model_dump())
    db.add(comp)
    db.commit()
    db.refresh(comp)
    # 初始快照
    db.add(CompetitorSnapshot(
        competitor_id=comp.id,
        brand_id=comp.brand_id,
        data=payload.model_dump(mode="json"),
        change_summary={"created": True},
    ))
    db.commit()
    return CompetitorOut.model_validate(comp)


@router.patch("/{competitor_id}", response_model=CompetitorOut,
              dependencies=[Depends(require_permission("competitor.edit")),
                            Depends(require_resource_brand(Competitor, "competitor_id"))])
def update_competitor(competitor_id: uuid.UUID, payload: CompetitorUpdate,
                      db: Session = Depends(get_db)) -> CompetitorOut:
    comp = db.get(Competitor, competitor_id)
    if not comp:
        raise NotFoundError("竞品", str(competitor_id))
    updates = payload.model_dump(exclude_unset=True)
    changes: dict = {}
    for key, value in updates.items():
        old = getattr(comp, key)
        if old != value:
            changes[key] = {"old": old, "new": value}
        setattr(comp, key, value)
    if changes:
        json_fields = ("name", "website_url", "positioning", "target_users", "products",
                       "pricing", "features", "content_themes", "public_sources",
                       "notes", "status")
        db.add(CompetitorSnapshot(
            competitor_id=comp.id,
            brand_id=comp.brand_id,
            data={key: getattr(comp, key) for key in json_fields},
            change_summary={"changed_fields": list(changes.keys())},
        ))
    db.commit()
    db.refresh(comp)
    return CompetitorOut.model_validate(comp)


@router.get("/compare",
            dependencies=[Depends(require_permission("competitor.view"))])
def comparison(request: Request, brand_id: uuid.UUID,
               ctx: AuthContext = Depends(get_auth_context)) -> dict:
    _check_brand(ctx, brand_id, "GET /competitors/compare")
    return compare_competitors(str(brand_id))


@router.get("/{competitor_id}/history",
            dependencies=[Depends(require_permission("competitor.view")),
                          Depends(require_resource_brand(Competitor, "competitor_id"))])
def history(competitor_id: uuid.UUID) -> list[dict]:
    return competitor_history(str(competitor_id))
