from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.resource_guard import assert_brand_access, require_resource_brand
from app.content_factory.pipeline import evaluate_asset, transition_asset
from app.content_factory.planning import score_priority
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.db.session import get_db
from app.models import Brand, ContentAsset, ContentTopic, ContentVersion
from app.schemas.common import Page
from app.schemas.content import (
    AssetOut,
    AssetUpdate,
    GenerateFromTopic,
    ReviewAction,
    TopicCreate,
    TopicOut,
    VersionOut,
)
from app.worker.queue import enqueue_content_generation

router = APIRouter(prefix="/api/v1/content", tags=["M05 GEO 内容工厂"])


def _priority(payload: TopicCreate) -> tuple[float, dict]:
    funnel = "consideration"
    if payload.search_intent in {"transactional", "navigational"}:
        funnel = "decision"
    elif payload.search_intent == "informational":
        funnel = "awareness"
    return score_priority(
        intent=payload.search_intent,
        content_type=payload.content_type,
        priority=payload.priority,
        keyword_count=len(payload.keywords),
        has_outline=bool(payload.outline),
        funnel_stage=funnel,
    )


@router.get("/topics", response_model=Page[TopicOut],
            dependencies=[Depends(require_permission("content.view"))])
def list_topics(
    brand_id: uuid.UUID,
    content_type: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> Page[TopicOut]:
    stmt = select(ContentTopic).where(ContentTopic.brand_id == brand_id)
    if content_type:
        stmt = stmt.where(ContentTopic.content_type == content_type)
    if status:
        stmt = stmt.where(ContentTopic.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(ContentTopic.priority_score.desc(), ContentTopic.planned_date.asc())
        .offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[TopicOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.post("/topics", response_model=TopicOut, status_code=201,
             dependencies=[Depends(require_permission("content.edit"))])
def create_topic(payload: TopicCreate, db: Session = Depends(get_db)) -> TopicOut:
    if not db.get(Brand, payload.brand_id):
        raise NotFoundError("品牌", str(payload.brand_id))
    score, reasons = _priority(payload)
    topic = ContentTopic(**payload.model_dump(), priority_score=score, priority_reasons=reasons)
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return TopicOut.model_validate(topic)


@router.post("/assets/generate", response_model=AssetOut, status_code=202,
             dependencies=[Depends(require_permission("content.edit"))])
async def generate_asset(payload: GenerateFromTopic, db: Session = Depends(get_db),
                          ctx: AuthContext = Depends(get_auth_context)) -> AssetOut:
    topic = db.get(ContentTopic, payload.topic_id)
    if not topic:
        raise NotFoundError("内容选题", str(payload.topic_id))
    # P1-06：以数据库真实 topic.brand_id 做资源级授权，必须先于任何读取/写入/入队。
    # 越权请求不得创建 ContentAsset、不得修改 ContentTopic.status、不得触发异步任务。
    assert_brand_access(ctx, topic.brand_id, "POST /content/assets/generate")
    existing = db.execute(
        select(ContentAsset).where(
            ContentAsset.topic_id == topic.id,
            ContentAsset.status.in_(["draft", "reviewing", "approved"]),
        )
    ).scalar_one_or_none()
    if existing:
        raise ConflictError("该选题已有未完成内容资产，请编辑现有资产或先驳回")

    asset = ContentAsset(
        brand_id=topic.brand_id,
        topic_id=topic.id,
        product_id=topic.product_id,
        title=topic.title,
        content_type=topic.content_type,
        target_audience=topic.target_audience,
        target_question=topic.target_question,
        keywords=topic.keywords,
        outline=topic.outline,
        status="draft",
        generation_meta={"status": "queued"},
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    topic.status = "generating"
    db.commit()
    await enqueue_content_generation(str(asset.id), brand_id=asset.brand_id, ctx=ctx)
    return AssetOut.model_validate(asset)


@router.get("/assets", response_model=Page[AssetOut],
            dependencies=[Depends(require_permission("content.view"))])
def list_assets(
    brand_id: uuid.UUID,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Page[AssetOut]:
    stmt = select(ContentAsset).where(ContentAsset.brand_id == brand_id)
    if status:
        stmt = stmt.where(ContentAsset.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(ContentAsset.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[AssetOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/assets/{asset_id}", response_model=AssetOut,
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(ContentAsset, "asset_id"))])
def get_asset(asset_id: uuid.UUID, db: Session = Depends(get_db)) -> AssetOut:
    asset = db.get(ContentAsset, asset_id)
    if not asset:
        raise NotFoundError("内容资产", str(asset_id))
    return AssetOut.model_validate(asset)


@router.patch("/assets/{asset_id}", response_model=AssetOut,
              dependencies=[Depends(require_permission("content.edit")),
                            Depends(require_resource_brand(ContentAsset, "asset_id"))])
def update_asset(asset_id: uuid.UUID, payload: AssetUpdate,
                 db: Session = Depends(get_db)) -> AssetOut:
    asset = db.get(ContentAsset, asset_id)
    if not asset:
        raise NotFoundError("内容资产", str(asset_id))
    if asset.status == "published":
        raise ConflictError("已发布内容不可直接编辑，请创建新版本")
    data = payload.model_dump(exclude_unset=True)
    data.pop("change_note", None)
    for key, value in data.items():
        setattr(asset, key, value)

    sources = asset.generation_meta.get("sources", [])
    if asset.body and sources:
        existing = db.execute(
            select(ContentAsset.body).where(
                ContentAsset.brand_id == asset.brand_id, ContentAsset.id != asset.id
            )
        ).scalars().all()
        fact_report, scores = evaluate_asset(asset, sources, list(existing))
        asset.fact_check_report = fact_report
        asset.quality_scores = scores

    asset.current_version += 1
    db.add(ContentVersion(
        asset_id=asset.id,
        version=asset.current_version,
        title=asset.title,
        body=asset.body,
        outline=asset.outline,
        status=asset.status,
        fact_check_report=asset.fact_check_report,
        quality_scores=asset.quality_scores,
        change_note=payload.change_note or "人工编辑保存",
        created_by="manual",
    ))
    db.commit()
    db.refresh(asset)
    return AssetOut.model_validate(asset)


@router.post("/assets/{asset_id}/fact-check", response_model=AssetOut,
             dependencies=[Depends(require_permission("content.edit")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def rerun_fact_check(asset_id: uuid.UUID, db: Session = Depends(get_db)) -> AssetOut:
    asset = db.get(ContentAsset, asset_id)
    if not asset:
        raise NotFoundError("内容资产", str(asset_id))
    sources = asset.generation_meta.get("sources", [])
    if not sources:
        raise ValidationError("缺少生成时的知识来源，无法核验")
    existing = db.execute(
        select(ContentAsset.body).where(
            ContentAsset.brand_id == asset.brand_id, ContentAsset.id != asset.id
        )
    ).scalars().all()
    fact_report, scores = evaluate_asset(asset, sources, list(existing))
    asset.fact_check_report = fact_report
    asset.quality_scores = scores
    db.commit()
    db.refresh(asset)
    return AssetOut.model_validate(asset)


def _do_transition(asset_id: uuid.UUID, action: str, note: str | None, db: Session):
    try:
        asset = transition_asset(asset_id, action, note, created_by="manual")
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    if action == "publish":
        topic = db.get(ContentTopic, asset.topic_id) if asset.topic_id else None
        if topic:
            topic.status = "published"
            db.commit()
    return asset


@router.post("/assets/{asset_id}/submit", response_model=AssetOut,
             dependencies=[Depends(require_permission("content.edit")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def submit_asset(asset_id: uuid.UUID, db: Session = Depends(get_db)) -> AssetOut:
    asset = _do_transition(asset_id, "submit", "提交人工审核", db)
    return AssetOut.model_validate(asset)


@router.post("/assets/{asset_id}/approve", response_model=AssetOut,
             dependencies=[Depends(require_permission("content.publish")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def approve_asset(asset_id: uuid.UUID, payload: ReviewAction,
                  db: Session = Depends(get_db)) -> AssetOut:
    asset = db.get(ContentAsset, asset_id)
    if not asset:
        raise NotFoundError("内容资产", str(asset_id))
    unverifiable = len(asset.fact_check_report.get("unverifiable_items", []))
    if unverifiable > 0 and not (payload.note and payload.note.strip()):
        raise ValidationError(f"仍有 {unverifiable} 个未核实项，审核通过必须填写人工处理说明")
    asset = _do_transition(asset_id, "approve", payload.note or "审核通过", db)
    return AssetOut.model_validate(asset)


@router.post("/assets/{asset_id}/reject", response_model=AssetOut,
             dependencies=[Depends(require_permission("content.publish")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def reject_asset(asset_id: uuid.UUID, payload: ReviewAction,
                 db: Session = Depends(get_db)) -> AssetOut:
    note = payload.note or "内容被驳回，请修改后重新提交"
    asset = _do_transition(asset_id, "reject", note, db)
    return AssetOut.model_validate(asset)


@router.post("/assets/{asset_id}/publish", response_model=AssetOut,
             dependencies=[Depends(require_permission("content.publish")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def publish_asset(asset_id: uuid.UUID, db: Session = Depends(get_db)) -> AssetOut:
    # 系统内发布：仅标记审核通过的内容可交付；第三方平台发布由 M07 连接器实现
    asset = _do_transition(asset_id, "publish", "系统内标记发布（等待 M07 外部连接器）", db)
    return AssetOut.model_validate(asset)


@router.get("/assets/{asset_id}/versions", response_model=list[VersionOut],
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(ContentAsset, "asset_id"))])
def list_versions(asset_id: uuid.UUID, db: Session = Depends(get_db)) -> list[VersionOut]:
    if not db.get(ContentAsset, asset_id):
        raise NotFoundError("内容资产", str(asset_id))
    rows = db.execute(
        select(ContentVersion).where(ContentVersion.asset_id == asset_id)
        .order_by(ContentVersion.version.desc())
    ).scalars()
    return [VersionOut.model_validate(r) for r in rows]
