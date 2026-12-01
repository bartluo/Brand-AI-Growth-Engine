from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_permission
from app.auth.resource_guard import require_resource_brand
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models import Brand, QueryQuestion
from app.schemas.common import Page
from app.schemas.question import QuestionBulkCreate, QuestionCreate, QuestionOut, QuestionUpdate

router = APIRouter(prefix="/api/v1/questions", tags=["M02 问题库"])


@router.get("", response_model=Page[QuestionOut],
            dependencies=[Depends(require_permission("question.view"))])
def list_questions(
    brand_id: uuid.UUID,
    category: str | None = None,
    language: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> Page[QuestionOut]:
    stmt = select(QueryQuestion).where(QueryQuestion.brand_id == brand_id)
    if category:
        stmt = stmt.where(QueryQuestion.category == category)
    if language:
        stmt = stmt.where(QueryQuestion.language == language)
    if status:
        stmt = stmt.where(QueryQuestion.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(QueryQuestion.category, QueryQuestion.priority.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[QuestionOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("", response_model=QuestionOut, status_code=201,
             dependencies=[Depends(require_permission("question.edit"))])
def create_question(payload: QuestionCreate, db: Session = Depends(get_db)) -> QuestionOut:
    if not db.get(Brand, payload.brand_id):
        raise NotFoundError("品牌", str(payload.brand_id))
    question = QueryQuestion(**payload.model_dump())
    db.add(question)
    db.commit()
    db.refresh(question)
    return QuestionOut.model_validate(question)


@router.post("/bulk", status_code=201,
             dependencies=[Depends(require_permission("question.edit"))])
def bulk_create(payload: QuestionBulkCreate, db: Session = Depends(get_db)) -> dict:
    if not db.get(Brand, payload.brand_id):
        raise NotFoundError("品牌", str(payload.brand_id))
    rows = [QueryQuestion(**item.model_dump(), is_template=True) for item in payload.questions]
    db.add_all(rows)
    db.commit()
    return {"created": len(rows)}


@router.patch("/{question_id}", response_model=QuestionOut,
              dependencies=[Depends(require_permission("question.edit")),
                            Depends(require_resource_brand(QueryQuestion, "question_id"))])
def update_question(question_id: uuid.UUID, payload: QuestionUpdate,
                    db: Session = Depends(get_db)) -> QuestionOut:
    question = db.get(QueryQuestion, question_id)
    if not question:
        raise NotFoundError("测试问题", str(question_id))
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(question, key, value)
    db.commit()
    db.refresh(question)
    return QuestionOut.model_validate(question)


@router.delete("/{question_id}", status_code=204, response_model=None,
               dependencies=[Depends(require_permission("question.edit")),
                             Depends(require_resource_brand(QueryQuestion, "question_id"))])
def archive_question(question_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    question = db.get(QueryQuestion, question_id)
    if not question:
        raise NotFoundError("测试问题", str(question_id))
    question.status = "archived"  # 软删除，保留历史测试关联
    db.commit()
