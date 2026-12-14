from __future__ import annotations

import uuid
from collections.abc import Iterable
from difflib import SequenceMatcher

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
from app.models import Brand, ContentAsset, ContentTopic, ContentVersion, PublishingConnection, PublishingRecord
from app.publishing.service import (
    STATUS_UNKNOWN,
    publish_blockers,
    retry_allowed,
)
from app.schemas.common import Page
from app.schemas.content import (
    AssetOut,
    AssetUpdate,
    GenerateFromTopic,
    PublishLinkOut,
    ReviewAction,
    ReviewEntryOut,
    ReviewOut,
    TopicCreate,
    TopicOut,
    VersionCompareOut,
    VersionDetailOut,
    VersionFieldDiff,
    VersionLineDiff,
    VersionOut,
)
from app.worker.queue import enqueue_content_generation

router = APIRouter(prefix="/api/v1/content", tags=["M05 GEO 内容工厂"])

ASSET_STATUSES = ("draft", "reviewing", "approved", "rejected", "published")


# ---------- M08：发布状态聚合（只读，复用 M07 发布记录，不新建记录） ----------
def _publish_link(db: Session, record: PublishingRecord | None) -> PublishLinkOut | None:
    if record is None:
        return None
    connection = db.get(PublishingConnection, record.publishing_connection_id) \
        if record.publishing_connection_id else None
    return PublishLinkOut(
        record_id=record.id,
        connection_id=connection.id if connection else None,
        connection_name=connection.name if connection else None,
        site_url=connection.site_url if connection else None,
        publish_mode=record.publish_mode,
        publish_status=record.publish_status,
        external_url=record.external_url,
        published_at=record.published_at,
        last_error_code=record.last_error_code,
        last_error_message=record.last_error_message,
        attempts=record.attempts or 0,
        retry_allowed=retry_allowed(record),
        needs_manual_review=record.publish_status == STATUS_UNKNOWN,
        created_at=record.created_at,
    )


def _latest_records(db: Session, asset_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, PublishingRecord]:
    """批量取每个内容最近一次发布记录（避免列表 N+1 查询）。"""
    ids = list(asset_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(PublishingRecord)
        .where(PublishingRecord.content_asset_id.in_(ids))
        .order_by(PublishingRecord.content_asset_id, PublishingRecord.created_at.desc())
    ).scalars()
    latest: dict[uuid.UUID, PublishingRecord] = {}
    for record in rows:
        latest.setdefault(record.content_asset_id, record)
    return latest


def _asset_out(db: Session, asset: ContentAsset,
               latest: dict[uuid.UUID, PublishingRecord] | None = None) -> AssetOut:
    record = None
    if latest is not None:
        record = latest.get(asset.id)
    else:
        record = db.execute(
            select(PublishingRecord).where(PublishingRecord.content_asset_id == asset.id)
            .order_by(PublishingRecord.created_at.desc()).limit(1)
        ).scalars().first()
    out = AssetOut.model_validate(asset)
    return out.model_copy(update={"last_publish": _publish_link(db, record)})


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
    content_type: str | None = None,
    keyword: str | None = Query(default=None, max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> Page[AssetOut]:
    # M08：品牌来自 query 参数，必须显式校验归属（不依赖中间件推断）
    assert_brand_access(ctx, brand_id, "内容资产列表")
    if status and status not in ASSET_STATUSES:
        raise ValidationError(f"未知的内容状态: {status}")
    stmt = select(ContentAsset).where(ContentAsset.brand_id == brand_id)
    if status:
        stmt = stmt.where(ContentAsset.status == status)
    if content_type:
        stmt = stmt.where(ContentAsset.content_type == content_type)
    if keyword:
        stmt = stmt.where(ContentAsset.title.ilike(f"%{keyword.strip()}%"))
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(
        stmt.order_by(ContentAsset.updated_at.desc(), ContentAsset.created_at.desc())
        .offset((page - 1) * page_size).limit(page_size)
    ).scalars().all()
    latest = _latest_records(db, [r.id for r in rows])
    return Page(items=[_asset_out(db, r, latest) for r in rows], total=total,
                page=page, page_size=page_size)


@router.get("/assets/status-counts", response_model=dict[str, int],
            dependencies=[Depends(require_permission("content.view"))])
def asset_status_counts(brand_id: uuid.UUID, db: Session = Depends(get_db),
                        ctx: AuthContext = Depends(get_auth_context)) -> dict[str, int]:
    """状态筛选栏计数（与列表同一品牌范围）。"""
    assert_brand_access(ctx, brand_id, "内容状态统计")
    rows = db.execute(
        select(ContentAsset.status, func.count())
        .where(ContentAsset.brand_id == brand_id)
        .group_by(ContentAsset.status)
    ).all()
    counts = {status: 0 for status in ASSET_STATUSES}
    for status, count in rows:
        counts[status] = count
    return counts


@router.get("/assets/{asset_id}", response_model=AssetOut,
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(ContentAsset, "asset_id"))])
def get_asset(asset_id: uuid.UUID, db: Session = Depends(get_db)) -> AssetOut:
    asset = db.get(ContentAsset, asset_id)
    if not asset:
        raise NotFoundError("内容资产", str(asset_id))
    return _asset_out(db, asset)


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
    change_note = data.pop("change_note", None)
    if not data:
        raise ValidationError("没有需要保存的修改")
    if not any(str(data.get(key, "")).strip() for key in ("title", "body") if key in data):
        # 标题/正文是版本核心内容，全空保存会产出无意义快照
        if "title" in data or "body" in data:
            raise ValidationError("标题与正文不能同时为空")
    for key, value in data.items():
        setattr(asset, key, value)

    sources = asset.generation_meta.get("sources", [])
    if asset.body and sources:
        existing = db.execute(
            select(ContentAsset.body).where(
                ContentAsset.brand_id == asset.brand_id, ContentAsset.id != asset.id
            )
        ).scalars().all()
        # 关键词/大纲参与检索意图与完整性评分，修改后必须整体重新评估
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
        change_note=change_note or "人工编辑保存",
        created_by="manual",
    ))
    db.commit()
    db.refresh(asset)
    return _asset_out(db, asset)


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


def _do_transition(asset_id: uuid.UUID, action: str, note: str | None, db: Session,
                   change_note: str | None = None):
    try:
        asset = transition_asset(asset_id, action, note, created_by="manual",
                                 change_note=change_note)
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
    asset = _do_transition(asset_id, "submit", "提交人工审核", db, change_note="提交人工审核")
    return _asset_out(db, asset)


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
    asset = _do_transition(asset_id, "approve", payload.note, db, change_note="审核通过")
    return _asset_out(db, asset)


@router.post("/assets/{asset_id}/reject", response_model=AssetOut,
             dependencies=[Depends(require_permission("content.publish")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def reject_asset(asset_id: uuid.UUID, payload: ReviewAction,
                 db: Session = Depends(get_db)) -> AssetOut:
    if not (payload.note and payload.note.strip()):
        raise ValidationError("驳回必须填写原因")
    asset = _do_transition(asset_id, "reject", payload.note.strip(), db, change_note="审核驳回")
    return _asset_out(db, asset)


@router.post("/assets/{asset_id}/publish", response_model=AssetOut,
             dependencies=[Depends(require_permission("content.publish")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def publish_asset(asset_id: uuid.UUID, db: Session = Depends(get_db)) -> AssetOut:
    # 系统内发布：仅标记审核通过的内容可交付；第三方平台发布由 M07 连接器实现
    asset = _do_transition(asset_id, "publish", "系统内标记发布（等待 M07 外部连接器）", db,
                           change_note="系统内标记发布（等待 M07 外部连接器）")
    return _asset_out(db, asset)


# ---------- M08：版本历史（只读；恢复必须创建新版本） ----------
def _version_out(asset: ContentAsset, version: ContentVersion) -> VersionOut:
    scores = version.quality_scores or {}
    report = version.fact_check_report or {}
    return VersionOut(
        id=version.id,
        version=version.version,
        title=version.title,
        status=version.status,
        change_note=version.change_note,
        created_by=version.created_by,
        created_at=version.created_at,
        quality_overall=scores.get("overall"),
        unverifiable_count=len(report.get("unverifiable_items") or []),
        is_current=version.version == asset.current_version,
    )


def _load_asset(db: Session, asset_id: uuid.UUID) -> ContentAsset:
    asset = db.get(ContentAsset, asset_id)
    if asset is None:
        raise NotFoundError("内容资产", str(asset_id))
    return asset


def _load_version(db: Session, asset: ContentAsset, version: int) -> ContentVersion:
    row = db.execute(
        select(ContentVersion)
        .where(ContentVersion.asset_id == asset.id, ContentVersion.version == version)
        .order_by(ContentVersion.created_at.desc()).limit(1)
    ).scalars().first()
    if row is None:
        raise NotFoundError("内容版本", f"{asset.id} v{version}")
    return row


@router.get("/assets/{asset_id}/versions", response_model=list[VersionOut],
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(ContentAsset, "asset_id"))])
def list_versions(asset_id: uuid.UUID, db: Session = Depends(get_db)) -> list[VersionOut]:
    asset = _load_asset(db, asset_id)
    rows = db.execute(
        select(ContentVersion).where(ContentVersion.asset_id == asset.id)
        .order_by(ContentVersion.version.desc(), ContentVersion.created_at.desc())
    ).scalars().all()
    return [_version_out(asset, r) for r in rows]


@router.get("/assets/{asset_id}/versions/{version}", response_model=VersionDetailOut,
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(ContentAsset, "asset_id"))])
def get_version(asset_id: uuid.UUID, version: int, db: Session = Depends(get_db)) -> VersionDetailOut:
    asset = _load_asset(db, asset_id)
    row = _load_version(db, asset, version)
    base = _version_out(asset, row)
    return VersionDetailOut(**base.model_dump(), asset_id=asset.id, body=row.body,
                            outline=row.outline or [])


def _compare(asset_id: uuid.UUID, base: ContentVersion, target: ContentVersion) -> VersionCompareOut:
    def _join(items: list | None) -> str:
        return "\n".join(str(x) for x in (items or []))

    pairs = [
        ("title", base.title, target.title),
        ("outline", _join(base.outline), _join(target.outline)),
        ("status", base.status, target.status),
    ]
    fields = [
        VersionFieldDiff(field=name, base=b, target=t, changed=b != t)
        for name, b, t in pairs
    ]
    base_lines = (base.body or "").splitlines()
    target_lines = (target.body or "").splitlines()
    matcher = SequenceMatcher(None, base_lines, target_lines, autojunk=False)
    body_diff: list[VersionLineDiff] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset, line in enumerate(base_lines[i1:i2]):
                body_diff.append(VersionLineDiff(kind="equal", base_line=i1 + offset + 1,
                                                 target_line=j1 + offset + 1, text=line))
        if tag in {"replace", "delete"}:
            for offset, line in enumerate(base_lines[i1:i2]):
                body_diff.append(VersionLineDiff(kind="removed", base_line=i1 + offset + 1,
                                                 text=line))
        if tag in {"replace", "insert"}:
            for offset, line in enumerate(target_lines[j1:j2]):
                body_diff.append(VersionLineDiff(kind="added", target_line=j1 + offset + 1,
                                                 text=line))
    return VersionCompareOut(asset_id=asset_id, base_version=base.version,
                             target_version=target.version, fields=fields, body_diff=body_diff)


@router.get("/assets/{asset_id}/versions/{version}/compare", response_model=VersionCompareOut,
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(ContentAsset, "asset_id"))])
def compare_version(asset_id: uuid.UUID, version: int,
                    against: int = Query(..., ge=1, description="对比基线版本号"),
                    db: Session = Depends(get_db)) -> VersionCompareOut:
    """历史版本与基线版本对比（默认前端传当前版本号作为 against）。"""
    asset = _load_asset(db, asset_id)
    return _compare(asset.id, _load_version(db, asset, against), _load_version(db, asset, version))


@router.post("/assets/{asset_id}/versions/{version}/restore", response_model=AssetOut,
             dependencies=[Depends(require_permission("content.edit")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def restore_version(asset_id: uuid.UUID, version: int, db: Session = Depends(get_db)) -> AssetOut:
    """用历史版本内容生成新的当前版本快照；历史记录保持原样（不覆盖、不删除）。"""
    asset = _load_asset(db, asset_id)
    if asset.status == "published":
        raise ConflictError("已发布内容不可恢复历史版本覆盖，请先创建新的内容版本流程")
    source = _load_version(db, asset, version)
    if version == asset.current_version:
        raise ConflictError("该版本已是当前版本，无需恢复")
    # 恢复的是内容，不是审批结论：新版本状态回落 draft，必须重新走审核
    asset.title = source.title
    asset.body = source.body
    asset.outline = source.outline or []
    asset.fact_check_report = source.fact_check_report or {}
    asset.quality_scores = source.quality_scores or {}
    asset.status = "draft"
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
        change_note=f"从历史版本 v{version} 恢复（内容已回退，需重新审核）",
        created_by="manual",
    ))
    db.commit()
    db.refresh(asset)
    return _asset_out(db, asset)


# ---------- M08：审核工作台 ----------
REVIEW_ACTIONS = {
    "提交人工审核": "提交审核",
    "审核通过": "审核通过",
    "审核驳回": "审核驳回",
    "系统内标记发布（等待 M07 外部连接器）": "标记发布",
}


@router.get("/assets/{asset_id}/reviews", response_model=ReviewOut,
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(ContentAsset, "asset_id"))])
def list_reviews(asset_id: uuid.UUID, db: Session = Depends(get_db)) -> ReviewOut:
    asset = _load_asset(db, asset_id)
    rows = db.execute(
        select(ContentVersion).where(ContentVersion.asset_id == asset.id)
        .order_by(ContentVersion.version.desc(), ContentVersion.created_at.desc())
    ).scalars().all()
    entries = [
        ReviewEntryOut(
            version_id=r.id, version=r.version, status=r.status,
            action=REVIEW_ACTIONS.get(r.change_note or "", "内容变更"),
            created_by=r.created_by, created_at=r.created_at,
            # 审核说明当前版本由 reviewer_note 保存；历史版本的变更说明为动作标签
            note=asset.reviewer_note if r.version == asset.current_version and r.change_note in REVIEW_ACTIONS
            else r.change_note,
            quality_overall=(r.quality_scores or {}).get("overall"),
            unverifiable_count=len((r.fact_check_report or {}).get("unverifiable_items") or []),
        )
        for r in rows
    ]
    return ReviewOut(
        asset_id=asset.id,
        asset_status=asset.status,
        current_version=asset.current_version,
        reviewer_note=asset.reviewer_note,
        publish_blockers=publish_blockers(db, asset),
        entries=entries,
    )
