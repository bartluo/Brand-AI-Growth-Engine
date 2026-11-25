"""知识入库流水线：解析 → 清洗 → 分块 → 向量化 → 写入 pgvector。

由 ARQ Worker 异步调用，全程更新文档状态，失败写入 error_detail，可重试。
"""
from __future__ import annotations

import hashlib
import logging
import uuid
from pathlib import Path

from sqlalchemy import delete, select

from app.adapters.embedding import get_embedding_adapter
from app.db.session import SessionLocal
from app.knowledge.chunker import chunk_text, clean_text
from app.knowledge.parser import parse_file
from app.models import KnowledgeChunk, KnowledgeDocument

logger = logging.getLogger("knowledge.pipeline")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def process_document(document_id: str) -> dict:
    """同步处理函数，Worker 与测试均可调用。返回处理摘要。"""
    doc_id = uuid.UUID(document_id)
    adapter = get_embedding_adapter()

    with SessionLocal() as db:
        document = db.get(KnowledgeDocument, doc_id)
        if document is None:
            raise FileNotFoundError(f"知识文档不存在: {document_id}")

        document.status = "processing"
        document.error_detail = None
        db.commit()

        try:
            path = Path(document.source_uri)
            if not path.exists():
                raise FileNotFoundError(f"原始文件缺失: {path}")

            raw_text = parse_file(path, document.doc_type)
            clean = clean_text(raw_text)
            if not clean:
                raise ValueError("文档解析后无有效文本，可能是扫描件或空文件")

            chunks = chunk_text(clean)
            vectors = adapter.embed_texts(chunks)
            if len(vectors) != len(chunks):
                raise RuntimeError("Embedding 返回数量与分块数量不一致")

            # 重建该文档的全部切块，保证重复处理幂等
            db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_id))
            db.flush()

            for index, (content, vector) in enumerate(zip(chunks, vectors, strict=True)):
                db.add(
                    KnowledgeChunk(
                        document_id=doc_id,
                        brand_id=document.brand_id,
                        product_id=document.product_id,
                        chunk_index=index,
                        content=content,
                        chunk_hash=_sha256(content),
                        embedding=vector,
                        token_count=len(content),
                        meta={"chars": len(content)},
                    )
                )

            document.status = "ready"
            document.embedding_model = adapter.model
            document.token_count = len(clean)
            document.content_hash = _sha256(clean)
            db.commit()
            logger.info("文档 %s 入库完成，分块 %d 个", document_id, len(chunks))
            return {"document_id": document_id, "chunks": len(chunks), "status": "ready"}
        except Exception as exc:  # 失败显式落库，不吞异常
            db.rollback()
            document = db.get(KnowledgeDocument, doc_id)
            document.status = "failed"
            document.error_detail = str(exc)[:1000]
            db.commit()
            logger.exception("文档 %s 处理失败: %s", document_id, exc)
            raise


def list_pending_documents() -> list[str]:
    with SessionLocal() as db:
        rows = db.execute(select(KnowledgeDocument.id).where(KnowledgeDocument.status == "pending")).scalars()
        return [str(r) for r in rows]
