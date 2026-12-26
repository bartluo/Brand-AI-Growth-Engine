"""M05 内容生成流水线与状态机。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.content_factory.context import build_generation_context
from app.content_factory.generator import generate_content
from app.content_factory.quality import fact_check, quality_score
from app.db.session import SessionLocal
from app.growth_automation.outbox import emit_business_event
from app.models import ContentAsset, ContentTopic, ContentVersion

ALLOWED_TRANSITIONS = {
    "submit": {"draft": "reviewing", "rejected": "reviewing"},
    "approve": {"reviewing": "approved"},
    "reject": {"reviewing": "rejected"},
    "publish": {"approved": "published"},
}


def _snapshot(db, asset: ContentAsset, note: str, created_by: str = "system") -> None:
    db.add(ContentVersion(
        asset_id=asset.id,
        version=asset.current_version,
        title=asset.title,
        body=asset.body,
        outline=asset.outline,
        status=asset.status,
        fact_check_report=asset.fact_check_report,
        quality_scores=asset.quality_scores,
        change_note=note,
        created_by=created_by,
    ))


def evaluate_asset(asset: ContentAsset, sources: list[dict], existing_bodies: list[str]) -> tuple[dict, dict]:
    topic_data = {
        "title": asset.title,
        "keywords": asset.keywords,
        "outline": asset.outline,
        "target_question": asset.target_question,
    }
    fact_report = fact_check(asset.body, sources, existing_bodies)
    scores = quality_score(
        body=asset.body,
        title=asset.title,
        topic=topic_data,
        sources=sources,
        fact_report=fact_report,
    )
    return fact_report, scores


def generate_asset_in_session(db, asset_id: uuid.UUID, *, commit: bool = True) -> dict:
    """在给定事务内复用 M08 内容生成与事实核查；commit=False 供集成层原子编排。"""
    asset_uuid = uuid.UUID(str(asset_id))
    asset = db.get(ContentAsset, asset_uuid)
    if asset is None:
        raise FileNotFoundError(f"内容资产不存在: {asset_id}")
    topic = db.get(ContentTopic, asset.topic_id)
    if topic is None:
        raise RuntimeError("内容选题不存在，无法生成")

    asset.generation_meta = {"status": "generating", "started_at": datetime.now(timezone.utc).isoformat()}
    if commit:
        db.commit()
    else:
        db.flush()

    context = build_generation_context(
        brand_id=asset.brand_id,
        product_id=asset.product_id,
        question=topic.target_question,
        keywords=topic.keywords,
    )
    topic_payload = {
        "title": topic.title,
        "content_type": topic.content_type,
        "target_audience": topic.target_audience,
        "target_question": topic.target_question,
        "search_intent": topic.search_intent,
        "keywords": topic.keywords,
        "expected_effect": topic.expected_effect,
        "outline": topic.outline,
    }
    generated = generate_content(topic=topic_payload, context_text=context["context_text"])
    if generated["error"] or not generated["content"].strip():
        asset.generation_meta = {"status": "failed", "error": generated["error"] or "空响应"}
        if commit:
            db.commit()
        else:
            db.flush()
        raise RuntimeError(f"LLM 生成失败: {generated['error']}")

    existing = db.execute(
        select(ContentAsset.body).where(
            ContentAsset.brand_id == asset.brand_id,
            ContentAsset.id != asset.id,
        )
    ).scalars().all()
    asset.body = generated["content"]
    fact_report, scores = evaluate_asset(asset, context["sources"], list(existing))
    asset.fact_check_report = fact_report
    asset.quality_scores = scores
    asset.status = "draft"
    asset.generation_meta = {
        "status": "completed",
        "model": generated["model"],
        "usage": generated["usage"],
        "sources": context["sources"],
        "retrieval_model": context["retrieval_model"],
    }
    _snapshot(db, asset, "AI 基于品牌知识库生成初稿")
    if commit:
        db.commit()
    else:
        db.flush()
    return {"asset_id": str(asset.id), "score": scores["overall"], "unverifiable": len(fact_report["unverifiable_items"])}


async def generate_asset_for_topic(asset_id: str) -> dict:
    with SessionLocal() as db:
        return generate_asset_in_session(db, uuid.UUID(str(asset_id)), commit=True)


def transition_asset_in_session(
    db,
    asset_id: uuid.UUID,
    action: str,
    note: str | None = None,
    created_by: str = "manual",
    change_note: str | None = None,
    *,
    commit: bool = True,
) -> ContentAsset:
    """在给定事务内执行内容审核状态机；commit=False 供跨模块集成层复用。"""
    asset = db.get(ContentAsset, asset_id)
    if asset is None:
        raise FileNotFoundError(f"内容资产不存在: {asset_id}")
    allowed = ALLOWED_TRANSITIONS[action]
    if asset.status not in allowed:
        raise ValueError(f"不允许从 {asset.status} 执行 {action}")
    from_status = asset.status
    asset.status = allowed[from_status]
    if action == "reject":
        asset.reviewer_note = note
    elif action == "approve" and note:
        # P4-M07-WP1：审批说明作为发布闸门的审批证据（存在无法核验事实时必须留痕）
        asset.reviewer_note = note
    if action == "publish":
        asset.published_at = datetime.now(timezone.utc)
    # 审核动作产生新版本，保留审核轨迹（change_note 为稳定动作标签，note 为审核说明）
    asset.current_version += 1
    _snapshot(db, asset, change_note or note or action, created_by=created_by)
    # P4-M17-R1: 审核状态变更事件（仅 approve/reject 由 reviewing 流出的真实审核动作）。
    # dedup 用 asset.id + current_version + 目标状态（每次审核版本号递增，稳定且支持多次审核）。
    # 只放 id/状态/版本/actor，禁止 reviewer_note/change_note 等自由文本进入 payload。
    if action in ("approve", "reject"):
        emit_business_event(
            db,
            event_type="content.review_status_changed",
            brand_id=asset.brand_id,
            object_type="content_asset",
            object_id=asset.id,
            dedup_key=f"m08:content-review:{asset.id}:v{asset.current_version}:{asset.status}",
            payload={
                "asset_id": asset.id,
                "from_status": from_status,
                "to_status": asset.status,
                "action": action,
                "version": asset.current_version,
                "actor": created_by,
            },
        )
    if commit:
        db.commit()
        db.refresh(asset)
    else:
        db.flush()
    return asset


def transition_asset(asset_id: uuid.UUID, action: str, note: str | None = None,
                     created_by: str = "manual",
                     change_note: str | None = None) -> ContentAsset:
    with SessionLocal() as db:
        return transition_asset_in_session(
            db, asset_id, action, note=note, created_by=created_by,
            change_note=change_note, commit=True,
        )
