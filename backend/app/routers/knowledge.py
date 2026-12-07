from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.resource_guard import require_resource_brand
from app.core.config import settings
from app.core.exceptions import NotFoundError, ValidationError
from app.db.session import get_db
from app.knowledge.parser import SUPPORTED_EXTENSIONS, detect_doc_type
from app.knowledge.search import knowledge_search
from app.models import Brand, KnowledgeChunk, KnowledgeDocument, Product
from app.schemas.common import Page
from app.schemas.knowledge import DocumentOut, SearchRequest, SearchResponse
from app.worker.queue import enqueue_document_processing

router = APIRouter(prefix="/api/v1/knowledge", tags=["M03 知识引擎"])


def _check_brand(ctx: AuthContext, brand_id: uuid.UUID, label: str) -> None:
    """品牌归属校验：JWT 用户与 API Key 均按其品牌作用域判定；super_admin 放行。

    P0-04：multipart/form-data 的 brand_id 无法被全局中间件提取，
    因此上传等写操作必须在本函数中显式完成资源级品牌授权。
    """
    if not ctx.is_authenticated:
        return  # 宽松模式匿名兼容由 require_permission / 中间件统一处理
    if ctx.is_super_admin:
        return
    if not ctx.can_access_brand(brand_id):
        from fastapi import HTTPException
        raise HTTPException(
            status_code=403,
            detail=f"无权限访问品牌 {brand_id}（{label}）",
            headers={"X-RBAC-Error": "RBAC_BRAND_ACCESS_DENIED"},
        )


@router.post("/documents", response_model=DocumentOut, status_code=202,
             dependencies=[Depends(require_permission("knowledge.upload"))])
async def upload_document(
    file: UploadFile = File(...),
    brand_id: uuid.UUID = Form(...),
    product_id: uuid.UUID | None = Form(None),
    title: str | None = Form(None),
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> DocumentOut:
    # P0-04：在任何文件读取 / 磁盘写入 / 数据库提交之前完成品牌授权，
    # 不能仅依赖"品牌是否存在"，也不能依赖全局中间件解析 multipart 表单。
    _check_brand(ctx, brand_id, "POST /knowledge/documents")
    if not db.get(Brand, brand_id):
        raise NotFoundError("品牌", str(brand_id))
    # P1-09-U2：产品归属校验必须先于文件读取、旧文档归档、磁盘写入、数据库提交与入队，
    # 拒绝跨品牌间接引用，且不产生任何孤儿文件或状态变更。
    if product_id is not None:
        product = db.get(Product, product_id)
        if product is None:
            raise NotFoundError("产品", str(product_id))
        if product.brand_id != brand_id:
            raise ValidationError("产品不属于当前上传品牌，拒绝跨品牌引用")
    doc_type = detect_doc_type(file.filename or "")
    # detect_doc_type 返回规范类型名（pdf/docx/markdown/txt/html），此处与扩展名集合对齐比较
    if ("." + doc_type) not in SUPPORTED_EXTENSIONS:
        raise ValidationError(f"不支持的文件类型：{file.filename or ''}（允许：{', '.join(SUPPORTED_EXTENSIONS)}）")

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
    # M14 安全加固：文件大小上限 20MB
    MAX_UPLOAD_BYTES = 20 * 1024 * 1024
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValidationError(f"文件过大（{len(content)//1024//1024}MB），上限 20MB")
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
    try:
        db.commit()
    except Exception:
        # 文件与数据库一致性：提交失败不留下孤儿文件
        stored_path.unlink(missing_ok=True)
        raise
    db.refresh(document)

    await enqueue_document_processing(str(document.id), brand_id=brand_id, ctx=ctx)
    return DocumentOut.model_validate(document)


@router.get("/documents", response_model=Page[DocumentOut],
            dependencies=[Depends(require_permission("knowledge.view"))])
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


@router.get("/documents/{document_id}", response_model=DocumentOut,
            dependencies=[Depends(require_permission("knowledge.view")),
                          Depends(require_resource_brand(KnowledgeDocument, "document_id"))])
def get_document(document_id: uuid.UUID, db: Session = Depends(get_db)) -> DocumentOut:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise NotFoundError("知识文档", str(document_id))
    return DocumentOut.model_validate(document)


@router.get("/documents/{document_id}/chunks",
            dependencies=[Depends(require_permission("knowledge.view")),
                          Depends(require_resource_brand(KnowledgeDocument, "document_id"))])
def get_document_chunks(document_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise NotFoundError("知识文档", str(document_id))
    count = db.execute(
        select(func.count()).select_from(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
    ).scalar_one()
    return {"document_id": str(document_id), "chunk_count": count}


@router.post("/documents/{document_id}/reprocess", response_model=DocumentOut, status_code=202,
             dependencies=[Depends(require_permission("knowledge.edit")),
                           Depends(require_resource_brand(KnowledgeDocument, "document_id"))])
async def reprocess_document(document_id: uuid.UUID, db: Session = Depends(get_db),
                             ctx: AuthContext = Depends(get_auth_context)) -> DocumentOut:
    document = db.get(KnowledgeDocument, document_id)
    if not document:
        raise NotFoundError("知识文档", str(document_id))
    document.status = "pending"
    document.error_detail = None
    db.commit()
    db.refresh(document)
    await enqueue_document_processing(str(document.id), brand_id=document.brand_id, ctx=ctx)
    return DocumentOut.model_validate(document)


@router.delete("/documents/{document_id}", status_code=204, response_model=None,
               dependencies=[Depends(require_permission("knowledge.delete")),
                             Depends(require_resource_brand(KnowledgeDocument, "document_id"))])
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


@router.post("/search", response_model=SearchResponse,
             dependencies=[Depends(require_permission("knowledge.view"))])
def search(payload: SearchRequest,
           ctx: AuthContext = Depends(get_auth_context)) -> SearchResponse:
    _check_brand(ctx, payload.brand_id, "POST /knowledge/search")
    # 真实向量检索：查询向量化 → pgvector 余弦距离排序，无任何固定返回
    return knowledge_search(payload)
