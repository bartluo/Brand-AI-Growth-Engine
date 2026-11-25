from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import NotFoundError, ValidationError
from app.db.session import get_db
from app.knowledge.parser import SUPPORTED_EXTENSIONS, detect_doc_type
from app.knowledge.search import knowledge_search
from app.models import Brand, KnowledgeChunk, KnowledgeDocument
from app.schemas.common import Page
from app.schemas.knowledge import DocumentOut, SearchRequest, SearchResponse
from app.worker.queue import enqueue_document_processing

router = APIRouter(prefix="/api/v1/knowledge", tags=["M03 知识引擎"])


@router.post("/documents", response_model=DocumentOut, status_code=202)
async def upload_document(
    file: UploadFile = File(...),
    brand_id: uuid.UUID = Form(...),
    product_id: uuid.UUID | None = Form(None),
    title: str | None = Form(None),
    db: Session = Depends(get_db),
) -> DocumentOut:
    if not db.get(Brand, brand_id):
        raise NotFoundError("品牌", str(brand_id))
    doc_type = detect_doc_type(file.filename or "")

    # 同名文档再次上传 = 新版本：旧版本归档，新版本重新入队
    base_title = title or (file.filename or "未命名文档")
    previous = db.execute(
        select(KnowledgeDocument)
        .where(KnowledgeDocument.brand_id == brand_id, KnowledgeDocument.title == base_title)
        .order_by(KnowledgeDocument.doc_version.desc())
    ).scalars().first()
    next_version = (previous.doc_version + 1) if previous else 1
    if previous:
        previous.status = "archived"

    brand_dir = settings.upload_path / str(brand_id)
    brand_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}{('.' + doc_type) if doc_type != 'markdown' else '.md'}"
    stored_path = brand_dir / stored_name
    content = await file.read()
    if not content:
        raise ValidationError("上传文件为空")
    stored_path.write_bytes(content)

    document = KnowledgeDocument(
        brand_id=brand_id,
        product_id=product_id,
        title=base_title,
        doc_type=doc_type,
        source_uri=str(stored_path.resolve()),
        source_type="upload",
        content_hash="",
        status="pending",
        doc_version=next_version,
        meta={"original_filename": file.filename, "size_bytes": len(content)},
    )
    db.add(document)
    db.commit()
    db.refresh(document)

    await enqueue_document_processing(str(document.id))
    return DocumentOut.model_validate(document)


@router.get("/documents", response_model=Page[DocumentOut])
def list_documents(
    brand_id: uuid.UUID,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Page[DocumentOut]:
    stmt = select(KnowledgeDocument).where(KnowledgeDocument.brand_id == brand_id)
    if status:
        stmt = stmt.where(KnowledgeDocument.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(KnowledgeDocument.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[DocumentOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentOut:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise NotFoundError("知识文档", str(document_id))
    return DocumentOut.model_validate(document)


@router.get("/documents/{document_id}/chunks")
def get_document_chunks(document_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise NotFoundError("知识文档", str(document_id))
    count = db.execute(
        select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
    ).scalar_one()
    return {"document_id": str(document_id), "chunk_count": count}


@router.post("/documents/{document_id}/reprocess", response_model=DocumentOut, status_code=202)
async def reprocess_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentOut:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise NotFoundError("知识文档", str(document_id))
    document.status = "pending"
    document.error_detail = None
    db.commit()
    db.refresh(document)
    await enqueue_document_processing(str(document.id))
    return DocumentOut.model_validate(document)


@router.delete("/documents/{document_id}", status_code=204, response_model=None)
def delete_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> None:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise NotFoundError("知识文档", str(document_id))
    # 切块由数据库外键级联删除；原始文件在事务成功后清理
    source_uri = document.source_uri
    db.delete(document)
    db.commit()
    try:
        from pathlib import Path

        Path(source_uri).unlink(missing_ok=True)
    except OSError:
        pass


@router.post("/search", response_model=SearchResponse)
def search(payload: SearchRequest) -> SearchResponse:
    # 真实向量检索：查询向量化 → pgvector 余弦距离排序，无任何固定返回
    return knowledge_search(payload)
