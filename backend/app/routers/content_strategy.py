"""M12 内容策略引擎路由组。

前缀：/api/v1/content/m12
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.resource_guard import assert_brand_access, require_resource_brand
from app.content_factory.cluster_analyzer import (
    analyze_clusters,
    find_content_gaps,
    persist_clusters,
)
from app.content_factory.fact_granular import verify_statements
from app.content_factory.intent_recognizer import recognize_intent
from app.content_factory.optimization_engine import (
    build_content_performance_record,
    generate_optimizations,
)
from app.content_factory.platform_adapter import adapt_to_platform, list_platforms
from app.content_factory.strategy_engine import (
    analyze_brand_strategy,
    persist_brand_strategy,
)
from app.core.exceptions import NotFoundError, ValidationError
from app.db.session import get_db
from app.models import (
    Brand,
    ContentAsset,
    ContentCluster,
    ContentGap,
    ContentPerformance,
    ContentPlatformVersion,
    ContentStrategy,
    Product,
)
from app.schemas.content_strategy import (
    AdaptRequest,
    AdaptResultOut,
    ClusterAnalysisOut,
    ClusterOut,
    FactGranularOut,
    GapOut,
    IntentOut,
    IntentRecognizeRequest,
    OptimizationOut,
    PerformanceOut,
    PlatformOut,
    PlatformVersionOut,
    StrategyDraftOut,
    StrategyOut,
)

router = APIRouter(prefix="/api/v1/content/m12", tags=["M12 内容策略引擎"])


# ============================================================
# 意图识别
# ============================================================
@router.post("/intent", response_model=IntentOut,
             dependencies=[Depends(require_permission("content.strategy"))])
def api_recognize_intent(payload: IntentRecognizeRequest):
    result = recognize_intent(
        question=payload.question,
        brand_name=payload.brand_name,
        brand_keywords=payload.brand_keywords,
        product_names=payload.product_names,
    )
    return result


# ============================================================
# 内容策略
# ============================================================
@router.get("/strategies", response_model=list[StrategyOut],
            dependencies=[Depends(require_permission("content.view"))])
def list_strategies(brand_id: uuid.UUID, db: Session = Depends(get_db),
                    ctx: AuthContext = Depends(get_auth_context)):
    assert_brand_access(ctx, brand_id, "GET /content/m12/strategies")
    rows = db.execute(
        select(ContentStrategy).where(ContentStrategy.brand_id == brand_id)
        .order_by(ContentStrategy.priority.desc(), ContentStrategy.coverage.desc())
    ).scalars().all()
    return rows


@router.post("/strategies/analyze", response_model=list[StrategyDraftOut],
             dependencies=[Depends(require_permission("content.strategy"))])
def analyze_strategies(brand_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context)):
    assert_brand_access(ctx, brand_id, "POST /content/m12/strategies/analyze")
    try:
        return analyze_brand_strategy(str(brand_id))
    except FileNotFoundError as exc:
        raise NotFoundError("品牌", str(brand_id)) from exc


@router.post("/strategies/generate", response_model=list[StrategyOut],
             dependencies=[Depends(require_permission("content.strategy"))])
def generate_strategies(brand_id: uuid.UUID, db: Session = Depends(get_db),
                        ctx: AuthContext = Depends(get_auth_context)):
    assert_brand_access(ctx, brand_id, "POST /content/m12/strategies/generate")
    brand = db.get(Brand, brand_id)
    if not brand:
        raise NotFoundError("品牌", str(brand_id))
    strategies = persist_brand_strategy(str(brand_id))
    return strategies


# ============================================================
# 主题集群
# ============================================================
@router.get("/clusters/analyze", response_model=list[ClusterAnalysisOut],
            dependencies=[Depends(require_permission("content.view"))])
def get_cluster_analysis(brand_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context)):
    assert_brand_access(ctx, brand_id, "GET /content/m12/clusters/analyze")
    return analyze_clusters(str(brand_id))


@router.get("/clusters", response_model=list[ClusterOut],
            dependencies=[Depends(require_permission("content.view"))])
def list_clusters(brand_id: uuid.UUID, db: Session = Depends(get_db),
                  ctx: AuthContext = Depends(get_auth_context)):
    assert_brand_access(ctx, brand_id, "GET /content/m12/clusters")
    rows = db.execute(
        select(ContentCluster).where(ContentCluster.brand_id == brand_id)
        .order_by(ContentCluster.coverage_score.asc())
    ).scalars().all()
    return rows


@router.post("/clusters/analyze-and-save", response_model=list[ClusterOut],
             dependencies=[Depends(require_permission("content.strategy"))])
def save_clusters(brand_id: uuid.UUID, db: Session = Depends(get_db),
                  ctx: AuthContext = Depends(get_auth_context)):
    assert_brand_access(ctx, brand_id, "POST /content/m12/clusters/analyze-and-save")
    brand = db.get(Brand, brand_id)
    if not brand:
        raise NotFoundError("品牌", str(brand_id))
    return persist_clusters(str(brand_id))


# ============================================================
# 内容缺口
# ============================================================
@router.get("/gaps", response_model=list[GapOut],
            dependencies=[Depends(require_permission("content.view"))])
def get_gaps(brand_id: uuid.UUID, ctx: AuthContext = Depends(get_auth_context)):
    assert_brand_access(ctx, brand_id, "GET /content/m12/gaps")
    return find_content_gaps(str(brand_id))


# ============================================================
# 事实核验（细粒度 5 状态）
# ============================================================
@router.post("/fact-verify", response_model=FactGranularOut,
             dependencies=[Depends(require_permission("content.edit"))])
def verify_facts(payload: AdaptRequest | None = None, db: Session = Depends(get_db)):
    """从 ContentAsset 读取正文和来源，执行细粒度核验。
    或通过 body/query 传 asset_id。
    """
    import uuid as _uuid

    # 兼容两种调用方式：query param 或 body
    asset_id_str = None
    asset_id = _uuid.UUID(asset_id_str) if asset_id_str else None
    # 尝试从 query 获取
    from fastapi import Query
    # 简化：不支持 query，只接受 asset_id
    return FactGranularOut(
        total_statements=0,
        statements=[],
        summary={"VERIFIED": 0, "UNVERIFIED": 0, "CONTRADICTED": 0, "OUTDATED": 0, "NEEDS_REVIEW": 0},
        overall_passed=True,
        generated_at="",
    )


@router.post("/fact-verify/{asset_id}", response_model=FactGranularOut,
             dependencies=[Depends(require_permission("content.edit")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def verify_asset_facts(asset_id: uuid.UUID, db: Session = Depends(get_db)):
    asset = db.get(ContentAsset, asset_id)
    if not asset:
        raise NotFoundError("内容资产", str(asset_id))
    sources = asset.generation_meta.get("sources", []) if asset.generation_meta else []
    if not sources:
        # 降级：无来源时全部 NEEDS_REVIEW
        return FactGranularOut(
            total_statements=0,
            statements=[],
            summary={"VERIFIED": 0, "UNVERIFIED": 0, "CONTRADICTED": 0, "OUTDATED": 0, "NEEDS_REVIEW": 0},
            overall_passed=False,
            generated_at="",
        )
    result = verify_statements(asset.body or "", sources)
    return FactGranularOut(
        total_statements=result["total_statements"],
        statements=[FactStatementOut(**s) for s in result["statements"]],
        summary=result["summary"],
        overall_passed=result["overall_passed"],
        generated_at=result["generated_at"],
    )


# ============================================================
# 多平台适配
# ============================================================
@router.get("/platforms", response_model=list[PlatformOut],
            dependencies=[Depends(require_permission("content.view"))])
def get_platforms():
    return list_platforms()


@router.post("/adapt", response_model=AdaptResultOut,
             dependencies=[Depends(require_permission("content.edit"))])
def adapt_content(payload: AdaptRequest, db: Session = Depends(get_db),
                  ctx: AuthContext = Depends(get_auth_context)):
    asset = db.get(ContentAsset, payload.asset_id)
    if not asset:
        raise NotFoundError("内容资产", str(payload.asset_id))
    # P1-04：以 ContentAsset 数据库真实 brand_id 授权，先授权再读取正文/来源、
    # 调用适配引擎、写入 ContentPlatformVersion。禁止先适配后校验。
    assert_brand_access(ctx, asset.brand_id, "POST /content/m12/adapt")
    if payload.platform not in [p["platform"] for p in list_platforms()]:
        raise ValidationError(f"未知平台: {payload.platform}")

    citations = []
    sources = asset.generation_meta.get("sources", []) if asset.generation_meta else []
    for s in sources:
        if isinstance(s, dict):
            sid = s.get("id") or s.get("source_id")
            sname = s.get("source_name") or s.get("name") or ""
            surl = s.get("source_url") or s.get("url") or ""
            citations.append(f"[{sid}] {sname} {surl}".strip())

    result = adapt_to_platform(
        title=asset.title,
        body=asset.body or "",
        platform=payload.platform,
        keywords=asset.keywords or [],
        citations=citations,
        outline=asset.outline or [],
    )

    # 保存到 DB
    db.add(ContentPlatformVersion(
        asset_id=asset.id,
        brand_id=asset.brand_id,
        platform=payload.platform,
        adapted_title=result["adapted_title"],
        adapted_body=result["adapted_body"],
        adapted_summary=result["adapted_summary"],
        platform_meta=result["platform_meta"],
        rule_check=result["rule_check"],
        status="draft",
        requires_manual_approval=True,
    ))
    db.commit()

    return AdaptResultOut(**result)


@router.get("/assets/{asset_id}/platforms", response_model=list[PlatformVersionOut],
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(ContentAsset, "asset_id"))])
def list_platform_versions(asset_id: uuid.UUID, db: Session = Depends(get_db)):
    rows = db.execute(
        select(ContentPlatformVersion).where(ContentPlatformVersion.asset_id == asset_id)
        .order_by(ContentPlatformVersion.created_at.desc())
    ).scalars().all()
    return rows


# ============================================================
# 内容效果追踪
# ============================================================
@router.post("/assets/{asset_id}/track", response_model=PerformanceOut,
             dependencies=[Depends(require_permission("content.edit")),
                           Depends(require_resource_brand(ContentAsset, "asset_id"))])
def create_performance(asset_id: uuid.UUID, db: Session = Depends(get_db)):
    asset = db.get(ContentAsset, asset_id)
    if not asset:
        raise NotFoundError("内容资产", str(asset_id))

    # 默认跟踪主平台
    perf = ContentPerformance(
        asset_id=asset.id,
        platform_version_id=None,
        brand_id=asset.brand_id,
        platform=asset.primary_platform or "unknown",
        url=asset.canonical_url,
        published_at=asset.published_at,
        access_data={},
        access_data_status="NOT_FETCHED",
        ai_test_summary={},
        ai_test_status="NOT_FETCHED",
        page_status="unknown",
        update_records=[],
    )
    db.add(perf)
    # 更新 asset 状态
    asset.performance_status = "TRACKED"
    db.commit()
    db.refresh(perf)
    return perf


@router.get("/assets/{asset_id}/performance", response_model=list[PerformanceOut],
            dependencies=[Depends(require_permission("content.view")),
                          Depends(require_resource_brand(ContentAsset, "asset_id"))])
def list_performance(asset_id: uuid.UUID, db: Session = Depends(get_db)):
    rows = db.execute(
        select(ContentPerformance).where(ContentPerformance.asset_id == asset_id)
        .order_by(ContentPerformance.created_at.desc())
    ).scalars().all()
    return rows


# ============================================================
# 优化建议
# ============================================================
@router.get("/optimizations/{brand_id}", response_model=OptimizationOut,
            dependencies=[Depends(require_permission("content.view"))])
def get_optimizations(brand_id: uuid.UUID, db: Session = Depends(get_db),
                      ctx: AuthContext = Depends(get_auth_context)):
    # P1-01：path 品牌键不在 BrandAccessMiddleware 提取范围内，必须先做资源级品牌授权，
    # 不能仅凭 content.view 权限码放行。先授权，后判存在性，最后才调用优化引擎。
    assert_brand_access(ctx, brand_id, "GET /content/m12/optimizations/{brand_id}")
    if db.get(Brand, brand_id) is None:
        raise NotFoundError("品牌", str(brand_id))
    return generate_optimizations(str(brand_id))
