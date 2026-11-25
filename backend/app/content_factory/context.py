"""从品牌事实、产品、知识库切块中检索生成上下文，并保留来源编号。"""
from __future__ import annotations

import uuid

from sqlalchemy import select

from app.adapters.embedding import get_embedding_adapter
from app.models import BrandFact, KnowledgeChunk, KnowledgeDocument, Product
from app.db.session import SessionLocal


def build_generation_context(
    *,
    brand_id: uuid.UUID,
    product_id: uuid.UUID | None,
    question: str,
    keywords: list[str],
    top_k: int = 6,
) -> dict:
    query = " ".join([question, *keywords[:5]])
    adapter = get_embedding_adapter()
    vector = adapter.embed_texts([query])[0]

    with SessionLocal() as db:
        fact_stmt = select(BrandFact).where(
            BrandFact.brand_id == brand_id,
            BrandFact.review_status.in_(["verified", "pending"]),
        ).order_by(BrandFact.review_status.desc(), BrandFact.confidence.desc()).limit(10)
        if product_id:
            fact_stmt = fact_stmt.where(
                (BrandFact.product_id == product_id) | (BrandFact.product_id.is_(None))
            )
        facts = db.execute(fact_stmt).scalars().all()

        product_stmt = select(Product).where(Product.brand_id == brand_id, Product.status == "active")
        if product_id:
            product_stmt = product_stmt.where(Product.id == product_id)
        products = db.execute(product_stmt.limit(5)).scalars().all()

        distance = KnowledgeChunk.embedding.cosine_distance(vector).label("distance")
        chunk_stmt = (
            select(KnowledgeChunk, KnowledgeDocument, distance)
            .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
            .where(
                KnowledgeChunk.brand_id == brand_id,
                KnowledgeDocument.status == "ready",
            )
            .order_by(distance.asc())
            .limit(top_k)
        )
        if product_id:
            chunk_stmt = chunk_stmt.where(
                (KnowledgeChunk.product_id == product_id) | (KnowledgeChunk.product_id.is_(None))
            )
        chunk_rows = db.execute(chunk_stmt).all()

    sources: list[dict] = []
    source_blocks: list[str] = []

    for fact in facts:
        sid = f"S{len(sources) + 1}"
        source = {
            "id": sid,
            "type": "brand_fact",
            "status": fact.review_status,
            "confidence": float(fact.confidence),
            "title": fact.source_name or fact.fact_type,
            "url": fact.source_url,
            "content": fact.content,
        }
        sources.append(source)
        source_blocks.append(
            f"[{sid}] 品牌事实（{fact.review_status}，可信度 {fact.confidence}）：{fact.content}"
            f" 来源：{fact.source_name or '未命名来源'} {fact.source_url or '无链接'}"
        )

    for product in products:
        sid = f"S{len(sources) + 1}"
        content = (
            f"产品名：{product.name}；介绍：{product.description or '待补充'}；"
            f"核心功能：{'、'.join(product.core_features)}；优势：{'、'.join(product.advantages)}；"
            f"适用场景：{'、'.join(product.use_cases)}；版本：{product.version or '待确认'}；"
            f"链接：{product.product_url or '待确认'}"
        )
        sources.append({
            "id": sid,
            "type": "product_record",
            "status": "brand_provided",
            "confidence": 0.7,
            "title": product.name,
            "url": product.product_url,
            "content": content,
        })
        source_blocks.append(f"[{sid}] 品牌产品资料：{content}")

    for chunk, document, dist in chunk_rows:
        sid = f"S{len(sources) + 1}"
        sources.append({
            "id": sid,
            "type": "knowledge_chunk",
            "status": "document",
            "confidence": round(1 - float(dist), 3),
            "title": f"{document.title} v{document.doc_version}#chunk-{chunk.chunk_index}",
            "url": document.source_uri,
            "content": chunk.content,
        })
        source_blocks.append(
            f"[{sid}] 知识文档《{document.title}》v{document.doc_version} 分块{chunk.chunk_index}：{chunk.content}"
        )

    return {
        "sources": sources,
        "context_text": "\n\n".join(source_blocks),
        "retrieval_model": adapter.model,
    }
