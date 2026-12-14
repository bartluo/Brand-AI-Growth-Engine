"""P4-M09 多平台内容适配与分发 API。

前缀：/api/v1/content/platform-adaptation
- GET  /platforms                         七个平台规则
- POST /assets/{asset_id}/variants/{platform}          单平台生成
- POST /assets/{asset_id}/variants/batch               批量生成
- GET  /assets/{asset_id}/variants                     平台版本列表
- GET  /variants/{variant_id}                          平台版本详情
- PUT  /variants/{variant_id}/versions                 编辑生成新版本
- GET  /variants/{variant_id}/versions                 历史版本
- GET  /variants/{variant_id}/versions/{version}       指定版本
- GET  /variants/{variant_id}/compare?base=&target=    版本对比
- POST /variants/{variant_id}/reviews                  审核状态机
- GET  /variants/{variant_id}/export?format=&version=  导出

安全：brand_id 与 source_version 一律由服务端从数据库推导；跨品牌一律 404。
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.resource_guard import assert_brand_access
from app.content_factory import platform_variant_service as svc
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models import ContentAsset, ContentPlatformVariant
from app.schemas.platform_variant import (
    PlatformRuleOut,
    VariantBatchGenerateRequest,
    VariantCompareOut,
    VariantDetailOut,
    VariantEditRequest,
    VariantGenerateRequest,
    VariantReviewRequest,
    VariantSummaryOut,
    VariantVersionOut,
)

router = APIRouter(
    prefix="/api/v1/content/platform-adaptation",
    tags=["M09 多平台内容适配"],
)


def _actor(ctx: AuthContext) -> str:
    """操作者标识：仅记录用户 ID 或 API Key ID，不输出敏感身份信息。"""
    if ctx.user_id:
        return f"user:{ctx.user_id}"
    if ctx.api_key_id:
        return f"apikey:{ctx.api_key_id}"
    return "anonymous"


def _load_asset_scoped(db: Session, asset_id: uuid.UUID, ctx: AuthContext) -> ContentAsset:
    """按认证身份读取原始内容：不存在或跨品牌一律 404（不泄露存在性）。"""
    asset = db.get(ContentAsset, asset_id)
    if asset is None or not ctx.can_access_brand(asset.brand_id):
        raise NotFoundError("内容资产", str(asset_id))
    return asset


def _load_variant_scoped(db: Session, variant_id: uuid.UUID, ctx: AuthContext) -> ContentPlatformVariant:
    variant = svc.load_variant(db, variant_id, None)
    assert_brand_access(ctx, variant.brand_id, "平台版本")
    return variant


def _version_out(snapshot, *, current_version: int) -> VariantVersionOut:
    return VariantVersionOut(
        id=snapshot.id,
        variant_id=snapshot.variant_id,
        asset_id=snapshot.asset_id,
        platform=snapshot.platform,
        version=snapshot.version,
        source_version=snapshot.source_version,
        source_title=snapshot.source_title,
        adapted_title=snapshot.adapted_title,
        adapted_body=snapshot.adapted_body,
        adapted_summary=snapshot.adapted_summary,
        platform_meta=snapshot.platform_meta or {},
        rule_check=snapshot.rule_check or {},
        review_status=snapshot.review_status,
        review_note=snapshot.review_note,
        reviewed_by=snapshot.reviewed_by,
        reviewed_at=snapshot.reviewed_at,
        change_note=snapshot.change_note,
        origin=snapshot.origin,
        created_by=snapshot.created_by,
        created_at=snapshot.created_at,
        is_current=snapshot.version == current_version,
    )


def _summary_out(variant: ContentPlatformVariant, snapshot) -> VariantSummaryOut:
    rule = snapshot.rule_check or {}
    return VariantSummaryOut(
        variant_id=variant.id,
        asset_id=variant.asset_id,
        platform=variant.platform,
        current_version=variant.current_version,
        review_status=variant.review_status,
        review_note=snapshot.review_note,
        adapted_title=snapshot.adapted_title,
        adapted_summary=snapshot.adapted_summary,
        source_version=snapshot.source_version,
        rule_all_passed=bool(rule.get("all_passed", False)),
        rule_failed_checks=list(rule.get("failed_checks") or []),
        created_at=variant.created_at,
        updated_at=variant.updated_at,
    )


@router.get("/platforms", response_model=list[PlatformRuleOut],
            dependencies=[Depends(require_permission("content.view"))])
def list_platforms() -> list[PlatformRuleOut]:
    return [PlatformRuleOut(**item) for item in svc.list_platform_rules()]


# 注意：批量路由必须注册在 /variants/{platform} 之前，否则 "batch" 会被当成平台名。
@router.post("/assets/{asset_id}/variants/batch", response_model=list[VariantSummaryOut],
             dependencies=[Depends(require_permission("content.edit"))])
def generate_batch(
    asset_id: uuid.UUID,
    payload: VariantBatchGenerateRequest,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> list[VariantSummaryOut]:
    asset = _load_asset_scoped(db, asset_id, ctx)
    results = svc.generate_batch(
        db, asset=asset, platforms=payload.platforms, created_by=_actor(ctx)
    )
    return [_summary_out(variant, snapshot) for variant, snapshot in results]


@router.post("/assets/{asset_id}/variants/{platform}", response_model=VariantDetailOut,
             dependencies=[Depends(require_permission("content.edit"))])
def generate_variant(
    asset_id: uuid.UUID,
    platform: str,
    payload: VariantGenerateRequest | None = None,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> VariantDetailOut:
    # brand_id 来自认证上下文；跨品牌按不存在处理
    asset = _load_asset_scoped(db, asset_id, ctx)
    variant, snapshot = svc.generate_variant(
        db, asset=asset, platform=platform, created_by=_actor(ctx)
    )
    return VariantDetailOut(
        variant_id=variant.id,
        asset_id=asset.id,
        platform=platform,
        current_version=variant.current_version,
        review_status=variant.review_status,
        current=_version_out(snapshot, current_version=variant.current_version),
        asset_title=asset.title,
        asset_status=asset.status,
        asset_version=asset.current_version,
    )


@router.get("/assets/{asset_id}/variants", response_model=list[VariantSummaryOut],
            dependencies=[Depends(require_permission("content.view"))])
def list_asset_variants(
    asset_id: uuid.UUID,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> list[VariantSummaryOut]:
    asset = _load_asset_scoped(db, asset_id, ctx)
    rows = svc.list_variants(db, asset_id, asset.brand_id)
    return [_summary_out(v, s) for v, s in rows]


@router.get("/variants/{variant_id}", response_model=VariantDetailOut,
            dependencies=[Depends(require_permission("content.view"))])
def get_variant(
    variant_id: uuid.UUID,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> VariantDetailOut:
    variant = _load_variant_scoped(db, variant_id, ctx)
    asset = svc.load_asset(db, variant.asset_id, variant.brand_id)
    current = svc.load_version(db, variant, variant.current_version, variant.brand_id)
    return VariantDetailOut(
        variant_id=variant.id,
        asset_id=asset.id,
        platform=variant.platform,
        current_version=variant.current_version,
        review_status=variant.review_status,
        current=_version_out(current, current_version=variant.current_version),
        asset_title=asset.title,
        asset_status=asset.status,
        asset_version=asset.current_version,
    )


@router.put("/variants/{variant_id}/versions", response_model=VariantVersionOut,
            dependencies=[Depends(require_permission("content.edit"))])
def edit_variant(
    variant_id: uuid.UUID,
    payload: VariantEditRequest,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> VariantVersionOut:
    variant = _load_variant_scoped(db, variant_id, ctx)
    snapshot = svc.edit_variant(
        db,
        variant=variant,
        version=payload.base_version,
        title=payload.title,
        body=payload.body,
        summary=payload.summary,
        change_note=payload.change_note,
        created_by=_actor(ctx),
    )
    return _version_out(snapshot, current_version=variant.current_version)


@router.get("/variants/{variant_id}/versions", response_model=list[VariantVersionOut],
            dependencies=[Depends(require_permission("content.view"))])
def list_variant_history(
    variant_id: uuid.UUID,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> list[VariantVersionOut]:
    variant = _load_variant_scoped(db, variant_id, ctx)
    history = svc.list_version_history(db, variant, variant.brand_id)
    return [_version_out(h, current_version=variant.current_version) for h in history]


@router.get("/variants/{variant_id}/versions/{version}", response_model=VariantVersionOut,
            dependencies=[Depends(require_permission("content.view"))])
def get_variant_version(
    variant_id: uuid.UUID,
    version: int,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> VariantVersionOut:
    variant = _load_variant_scoped(db, variant_id, ctx)
    snapshot = svc.load_version(db, variant, version, variant.brand_id)
    return _version_out(snapshot, current_version=variant.current_version)


@router.get("/variants/{variant_id}/compare", response_model=VariantCompareOut,
            dependencies=[Depends(require_permission("content.view"))])
def compare_variant_versions(
    variant_id: uuid.UUID,
    base: int = Query(ge=1),
    target: int = Query(ge=1),
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> VariantCompareOut:
    variant = _load_variant_scoped(db, variant_id, ctx)
    return VariantCompareOut(
        **svc.compare_versions(db, variant, base, target, variant.brand_id)
    )


@router.post("/variants/{variant_id}/reviews", response_model=VariantVersionOut,
             dependencies=[Depends(require_permission("content.publish"))])
def review_variant(
    variant_id: uuid.UUID,
    payload: VariantReviewRequest,
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> VariantVersionOut:
    variant = _load_variant_scoped(db, variant_id, ctx)
    snapshot = svc.transition_variant(
        db, variant=variant, action=payload.action, note=payload.note, actor=_actor(ctx)
    )
    return _version_out(snapshot, current_version=variant.current_version)


@router.get("/variants/{variant_id}/export", response_class=PlainTextResponse,
            dependencies=[Depends(require_permission("content.view"))])
def export_variant(
    variant_id: uuid.UUID,
    format: str = Query(default="markdown"),
    version: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    ctx: AuthContext = Depends(get_auth_context),
) -> PlainTextResponse:
    variant = _load_variant_scoped(db, variant_id, ctx)
    target_version = version or variant.current_version
    content, media_type, filename = svc.export_variant(
        db, variant, target_version, format, variant.brand_id
    )
    return PlainTextResponse(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
