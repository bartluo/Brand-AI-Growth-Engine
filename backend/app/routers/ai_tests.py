from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.ai_platform import get_chat_adapter
from app.ai_visibility.metrics import compute_brand_trends, compute_run_metrics
from app.ai_visibility.pipeline import _brand_context, analyze_manual_answer, _persist_result, _store_raw
from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.auth.resource_guard import require_resource_brand
from app.core.exceptions import NotFoundError, ValidationError
from app.db.session import get_db
from app.models import AITestResult, AITestRun, AIPlatform, Brand, QueryQuestion
from app.schemas.ai_test import (
    ManualAnswerIn,
    PlatformOut,
    ResultOut,
    ReviewIn,
    RunCreate,
    RunOut,
)
from app.schemas.common import Page
from app.worker.queue import enqueue_ai_test
from app.core.config import settings

router = APIRouter(prefix="/api/v1/ai-tests", tags=["M02/M08 AI 可见性测试"])


@router.get("/platforms", response_model=list[PlatformOut],
            dependencies=[Depends(require_permission("ai_test.view"))])
def list_platforms(db: Session = Depends(get_db)) -> list[PlatformOut]:
    rows = db.execute(select(AIPlatform).where(AIPlatform.status == "active")).scalars()
    result = []
    for row in rows:
        data = PlatformOut.model_validate(row)
        if row.adapter_key == "openai-compatible":
            from app.core.config import settings

            adapter = get_chat_adapter(row.code, row.adapter_key)
            base_ok = True
            # 平台 code 必须与实际配置的端点主机匹配，避免共用环境变量导致误报
            if row.code == "ark-doubao":
                base_ok = "ark" in settings.llm_base_url
            elif row.code == "openrouter":
                base_ok = "openrouter" in settings.llm_base_url
            data.configured = adapter.is_configured() and base_ok
        result.append(data)
    return result


@router.post("/runs", response_model=RunOut, status_code=202,
             dependencies=[Depends(require_permission("ai_test.run"))])
async def create_run(payload: RunCreate, db: Session = Depends(get_db),
                     ctx: AuthContext = Depends(get_auth_context)) -> RunOut:
    brand = db.get(Brand, payload.brand_id)
    if not brand:
        raise NotFoundError("品牌", str(payload.brand_id))
    platform = db.execute(
        select(AIPlatform).where(AIPlatform.code == payload.platform_code, AIPlatform.status == "active")
    ).scalar_one_or_none()
    if not platform:
        raise NotFoundError("AI 平台", payload.platform_code)

    adapter = get_chat_adapter(platform.code, platform.adapter_key)
    if platform.adapter_key == "openai-compatible" and not adapter.is_configured():
        raise ValidationError("该平台未配置 API 凭证，请在 .env 配置 LLM_BASE_URL/LLM_MODEL/LLM_API_KEY")
    if platform.adapter_key == "openai-compatible":
        if platform.code == "ark-doubao" and "ark" not in settings.llm_base_url:
            raise ValidationError("ark-doubao 平台与当前 LLM_BASE_URL 端点不匹配")
        if platform.code == "openrouter" and "openrouter" not in settings.llm_base_url:
            raise ValidationError("openrouter 平台与当前 LLM_BASE_URL 端点不匹配")

    run = AITestRun(
        brand_id=payload.brand_id,
        platform_id=platform.id,
        test_type=payload.test_type,
        trigger_type="manual",
        model_name=payload.model_name,
        language=payload.language,
        web_search=payload.web_search,
        config={
            "question_limit": payload.question_limit,
            "categories": payload.categories,
            "competitor_names": payload.competitor_names,
        },
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    await enqueue_ai_test(str(run.id), brand_id=payload.brand_id, ctx=ctx)
    return RunOut.model_validate(run)


@router.get("/runs", response_model=Page[RunOut],
            dependencies=[Depends(require_permission("ai_test.view"))])
def list_runs(
    brand_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Page[RunOut]:
    stmt = select(AITestRun).where(AITestRun.brand_id == brand_id)
    total = db.execute(
        select(func.count()).select_from(AITestRun).where(AITestRun.brand_id == brand_id)
    ).scalar_one()
    rows = db.execute(
        stmt.order_by(AITestRun.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).scalars()
    return Page(items=[RunOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/runs/{run_id}", response_model=RunOut,
            dependencies=[Depends(require_permission("ai_test.view")),
                          Depends(require_resource_brand(AITestRun, "run_id"))])
def get_run(run_id: uuid.UUID, db: Session = Depends(get_db)) -> RunOut:
    run = db.get(AITestRun, run_id)
    if not run:
        raise NotFoundError("测试运行", str(run_id))
    return RunOut.model_validate(run)


@router.get("/runs/{run_id}/results", response_model=list[ResultOut],
            dependencies=[Depends(require_permission("ai_test.view")),
                          Depends(require_resource_brand(AITestRun, "run_id"))])
def list_results(run_id: uuid.UUID, db: Session = Depends(get_db)) -> list[ResultOut]:
    if not db.get(AITestRun, run_id):
        raise NotFoundError("测试运行", str(run_id))
    rows = db.execute(
        select(AITestResult).where(AITestResult.run_id == run_id).order_by(AITestResult.created_at)
    ).scalars()
    return [ResultOut.model_validate(r) for r in rows]


@router.get("/runs/{run_id}/metrics",
            dependencies=[Depends(require_permission("ai_test.view")),
                          Depends(require_resource_brand(AITestRun, "run_id"))])
def run_metrics(run_id: uuid.UUID, db: Session = Depends(get_db)) -> dict:
    if not db.get(AITestRun, run_id):
        raise NotFoundError("测试运行", str(run_id))
    return compute_run_metrics(str(run_id), db)


@router.get("/trends",
            dependencies=[Depends(require_permission("ai_test.view"))])
def trends(brand_id: uuid.UUID, limit: int = Query(20, ge=1, le=100),
           db: Session = Depends(get_db)) -> list[dict]:
    return compute_brand_trends(str(brand_id), db, limit)


@router.post("/runs/{run_id}/manual-results", response_model=ResultOut, status_code=201,
             dependencies=[Depends(require_permission("ai_test.run")),
                           Depends(require_resource_brand(AITestRun, "run_id"))])
def submit_manual_answer(run_id: uuid.UUID, payload: ManualAnswerIn,
                         db: Session = Depends(get_db)) -> ResultOut:
    """无官方 API 平台的人工录入通道，与自动调用共用分析规则。"""
    run = db.get(AITestRun, run_id)
    if not run:
        raise NotFoundError("测试运行", str(run_id))
    question = db.get(QueryQuestion, payload.question_id)
    if not question or question.brand_id != run.brand_id:
        raise NotFoundError("测试问题", str(payload.question_id))

    ctx = _brand_context(db, run.brand_id)
    competitor_names = (run.config or {}).get("competitor_names", [])
    analysis = analyze_manual_answer(ctx, competitor_names, payload.answer)

    result = AITestResult(
        run_id=run.id,
        brand_id=run.brand_id,
        question_id=question.id,
        query_text=question.question_text,
        category=question.category,
        language=run.language or question.language,
        review_status="manual",
    )
    db.add(result)
    db.flush()
    _persist_result(
        db, run, result, payload.answer, analysis, ctx,
        {"manual_input": True, "model": payload.model_name}, None, {}, None
    )
    run.total_queries = run.total_queries + 1
    run.succeeded_queries = run.succeeded_queries + 1
    db.commit()
    db.refresh(result)
    return ResultOut.model_validate(result)


@router.patch("/results/{result_id}/review", response_model=ResultOut,
              dependencies=[Depends(require_permission("ai_test.run")),
                            Depends(require_resource_brand(AITestResult, "result_id"))])
def review_result(result_id: uuid.UUID, payload: ReviewIn,
                  db: Session = Depends(get_db)) -> ResultOut:
    """人工复核：可修正推荐等级，复核后指标以 reviewed_level 为准。"""
    result = db.get(AITestResult, result_id)
    if not result:
        raise NotFoundError("测试结果", str(result_id))
    result.review_status = payload.review_status
    result.reviewer_note = payload.reviewer_note
    if payload.reviewed_level is not None:
        result.reviewed_level = payload.reviewed_level
    db.commit()
    db.refresh(result)
    return ResultOut.model_validate(result)
