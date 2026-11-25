"""统一知识检索：pgvector 余弦距离 + 品牌/产品过滤，返回可溯源结果。"""
from __future__ import annotations

import uuid

from sqlalchemy import select

from app.adapters.embedding import get_embedding_adapter
from app.db.session import SessionLocal
from app.models import BrandFact, KnowledgeChunk, KnowledgeDocument
from app.schemas.knowledge import SearchHit, SearchRequest, SearchResponse


def _brand_confidence(db, brand_id: uuid.UUID) -> float:
    """可信等级：该品牌已验证事实的平均置信度；无事实时给中性 0.5。"""
    rows = db.execute(
        select(BrandFact.confidence).where(
            BrandFact.brand_id == brand_id, BrandFact.review_status == "verified"
        )
    ).scalars().all()
    if not rows:
        return 0.5
    return round(sum(float(r) for r in rows) / len(rows), 3)


def knowledge_search(payload: SearchRequest) -> SearchResponse:
    adapter = get_embedding_adapter()
    query_vector = adapter.embed_texts([payload.query])[0]

    with SessionLocal() as db:
        confidence = _brand_confidence(db, payload.brand_id)
        distance = KnowledgeChunk.embedding.cosine_distance(query_vector).label("distance")
        stmt = (
            select(KnowledgeChunk, KnowledgeDocument, distance)
            .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
            .where(
                KnowledgeChunk.brand_id == payload.brand_id,
                KnowledgeDocument.status == "ready",
            )
            .order_by(distance.asc())
            .limit(payload.top_k)
        )
        if payload.product_id is not None:
            stmt = stmt.where(KnowledgeChunk.product_id == payload.product_id)

        rows = db.execute(stmt).all()
        hits = [
            SearchHit(
                chunk_id=chunk.id,
                document_id=doc.id,
                document_title=doc.title,
                doc_version=doc.doc_version,
                source_uri=doc.source_uri,
                original_file=doc.meta.get("original_filename")
                or doc.source_uri.split("/")[-1].split("\\")[-1],
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                similarity=round(1 - float(dist), 4),
                confidence=confidence,
            )
            for chunk, doc, dist in rows
        ]

    return SearchResponse(
        query=payload.query,
        provider=adapter.name,
        model=adapter.model,
        total=len(hits),
        hits=hits,
    )
