from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.competitor.compare import compare_competitors, competitor_history
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models import Brand, Competitor, CompetitorSnapshot
from app.schemas.common import Page
from app.schemas.competitor import CompetitorCreate, CompetitorOut, CompetitorUpdate

router = APIRouter(prefix="/api/v1/competitors", tags=["M09 竞品情报"])


@router.get("", response_model=Page[CompetitorOut])
def list_competitors(
    brand_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Page[CompetitorOut]:
    stmt = select(Competitor).where(Competitor.brand_id == brand_id)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(Competitor.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[CompetitorOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("", response_model=CompetitorOut, status_code=201)
def create_competitor(payload: CompetitorCreate, db: Session = Depends(get_db)) -> CompetitorOut:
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


@router.patch("/{competitor_id}", response_model=CompetitorOut)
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


@router.get("/compare")
def comparison(brand_id: uuid.UUID) -> dict:
    return compare_competitors(str(brand_id))


@router.get("/{competitor_id}/history")
def history(competitor_id: uuid.UUID) -> list[dict]:
    return competitor_history(str(competitor_id))
