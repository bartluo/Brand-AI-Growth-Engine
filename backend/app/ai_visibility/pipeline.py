"""AI 测试执行流水线：逐题调用适配器 → 原始回答留档 → 规则分析 → 指标聚合。"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from app.adapters.ai_platform import get_chat_adapter
from app.adapters.ai_platform.base import ChatRequest
from app.ai_visibility.analyzer import AnalysisInput, analyze
from app.ai_visibility.metrics import compute_run_metrics
from app.core.config import settings
from app.db.session import SessionLocal
from app.models import (
    AITestResult,
    AITestRun,
    AIPlatform,
    Brand,
    Citation,
    Product,
    QueryQuestion,
)

logger = logging.getLogger("ai_visibility.pipeline")


def _brand_context(db, brand_id: uuid.UUID) -> dict:
    brand = db.get(Brand, brand_id)
    aliases = [brand.name_en] if getattr(brand, "name_en", None) else []
    aliases.extend(brand.keywords or [])
    products = db.execute(
        select(Product.name).where(Product.brand_id == brand_id, Product.status == "active")
    ).scalars().all()
    official_domain = None
    if brand.website_url:
        from urllib.parse import urlparse

        official_domain = (urlparse(brand.website_url).hostname or "").lower() or None
    return {
        "brand_name": brand.name,
        "brand_aliases": [a for a in aliases if a],
        "official_domain": official_domain,
        "product_names": list(products),
    }


def _store_raw(run_id: uuid.UUID, result_id: uuid.UUID, raw: dict) -> str:
    directory = settings.upload_path.parent / "ai_responses" / str(run_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{result_id}.json"
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def _persist_result(db, run: AITestRun, result: AITestResult, answer: str,
                    analysis_data: dict, ctx: dict, raw: dict,
                    latency_ms: int | None, token_usage: dict, error: str | None) -> None:
    result.mentioned = analysis_data["mentioned"]
    result.product_introduced = analysis_data["product_introduced"]
    result.has_brand_link = analysis_data["has_brand_link"]
    result.cites_official_site = analysis_data["cites_official_site"]
    result.cites_third_party = analysis_data["cites_third_party"]
    result.describes_advantages = analysis_data["describes_advantages"]
    result.recommends_brand = analysis_data["recommends_brand"]
    result.has_error_info = analysis_data["has_error_info"] or bool(error)
    result.competitor_recommended = analysis_data["competitor_recommended"]
    result.recommendation_level = analysis_data["recommendation_level"]
    result.analysis = analysis_data
    result.answer_excerpt = answer[:500] if answer else None
    result.answer_hash = hashlib.sha256(answer.encode("utf-8")).hexdigest() if answer else None
    result.latency_ms = latency_ms
    result.token_usage = token_usage or {}
    if error:
        result.analysis["execution_error"] = error
    ref = _store_raw(run.id, result.id, raw)
    result.raw_response_ref = ref

    # 引用来源落 citations 表
    for order, url in enumerate(analysis_data["evidence"].get("urls", [])[:20]):
        from urllib.parse import urlparse

        domain = (urlparse(url).hostname or "").lower()
        is_official = ctx["official_domain"] and (
            domain == ctx["official_domain"] or domain.endswith("." + ctx["official_domain"])
        )
        db.add(Citation(
            result_id=result.id,
            brand_id=run.brand_id,
            source_url=url,
            source_domain=domain or "unknown",
            citation_order=order,
            url_type="official" if is_official else "third_party",
        ))
    db.add(result)


async def run_ai_test(run_id: str) -> dict:
    run_uuid = uuid.UUID(run_id)
    with SessionLocal() as db:
        run = db.get(AITestRun, run_uuid)
        if run is None:
            raise FileNotFoundError(f"测试运行不存在: {run_id}")
        platform = db.get(AIPlatform, run.platform_id)
        run.status = "running"
        run.started_at = datetime.now(timezone.utc)
        db.commit()

        try:
            adapter = get_chat_adapter(platform.code, platform.adapter_key)
            if getattr(adapter, "supports_manual_input", False):
                # 无官方 API 的平台不做任何自动采集，等待人工录入
                run.status = "succeeded"
                run.error_summary = "人工录入平台：请通过 manual-results 接口提交测试回答"
                run.finished_at = datetime.now(timezone.utc)
                db.commit()
                return {"run_id": run_id, "manual": True}
            ctx = _brand_context(db, run.brand_id)
            competitor_names = (run.config or {}).get("competitor_names", [])
            questions = db.execute(
                select(QueryQuestion).where(
                    QueryQuestion.brand_id == run.brand_id,
                    QueryQuestion.status == "active",
                ).order_by(QueryQuestion.priority.desc(), QueryQuestion.created_at.asc())
            ).scalars().all()

            category_filter = (run.config or {}).get("categories")
            if category_filter:
                questions = [q for q in questions if q.category in category_filter]
            limit = (run.config or {}).get("question_limit")
            if limit:
                questions = questions[: int(limit)]

            run.total_queries = len(questions)
            db.commit()
            if not questions:
                raise RuntimeError("问题库中没有可用的 active 问题")

            succeeded = failed = 0
            for question in questions:
                result = AITestResult(
                    run_id=run.id,
                    brand_id=run.brand_id,
                    question_id=question.id,
                    query_text=question.question_text,
                    category=question.category,
                    language=run.language or question.language,
                )
                db.add(result)
                db.flush()
                try:
                    chat_resp = adapter.chat(ChatRequest(
                        question=question.question_text,
                        model=run.model_name or "",
                        web_search=run.web_search,
                        language=result.language or "zh-CN",
                    ))
                    answer = chat_resp.content
                    error = chat_resp.error
                    latency = chat_resp.latency_ms
                    usage = chat_resp.token_usage
                    raw = chat_resp.raw or {"error": error}
                except Exception as exc:  # 单题失败不阻断整轮
                    answer, error, latency, usage, raw = "", exc.__class__.__name__, None, {}, {
                        "error": str(exc)[:300]
                    }
                    logger.warning("问题 %s 调用失败: %s", question.id, exc)

                analysis_input = AnalysisInput(
                    brand_name=ctx["brand_name"],
                    brand_aliases=ctx["brand_aliases"],
                    official_domain=ctx["official_domain"],
                    product_names=ctx["product_names"],
                    competitor_names=competitor_names,
                    answer=answer,
                )
                analysis_data = analyze(analysis_input).to_dict()
                _persist_result(db, run, result, answer, analysis_data, ctx, raw, latency, usage, error)
                if error:
                    failed += 1
                else:
                    succeeded += 1
                # 实时回写进度，供后台轮询展示
                run.succeeded_queries = succeeded
                run.failed_queries = failed
            # 回写实际生效的模型名，保证指标按模型拆分可用
            if not run.model_name:
                run.model_name = settings.llm_model
                db.commit()

            run.status = "succeeded" if succeeded else "failed"
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
            run.metrics = compute_run_metrics(run.id, db)
            db.commit()
            logger.info("AI 测试 %s 完成：成功 %d 失败 %d", run_id, succeeded, failed)
            return {"run_id": run_id, "succeeded": succeeded, "failed": failed}
        except Exception as exc:
            from app.adapters.provider_error import ProviderError
            db.rollback()
            run = db.get(AITestRun, run_uuid)
            run.status = "failed"
            run.finished_at = datetime.now(timezone.utc)
            # Provider 不可重试错误 → 标记原因后正常返回（不 raise，避免 Worker 盲目重试）
            if isinstance(exc, ProviderError) and not exc.retryable:
                run.error_summary = f"{exc.front_code}: {exc.message}"
                db.commit()
                logger.warning("AI 测试 %s 终止（Provider 不可重试）: %s", run_id, exc.message)
                return {"run_id": run_id, "retryable": False,
                        "reason": exc.front_code, "message": exc.message}
            # 基础设施故障 / 编程错误 → raise 让 Worker 按 max_tries 重试
            run.error_summary = str(exc)[:1000]
            db.commit()
            logger.exception("AI 测试 %s 失败（基础设施/未知）: %s", run_id, exc)
            raise


def analyze_manual_answer(brand_ctx: dict, competitor_names: list[str], answer: str) -> dict:
    """人工录入回答走同一套分析规则，保证口径一致。"""
    return analyze(AnalysisInput(
        brand_name=brand_ctx["brand_name"],
        brand_aliases=brand_ctx["brand_aliases"],
        official_domain=brand_ctx["official_domain"],
        product_names=brand_ctx["product_names"],
        competitor_names=competitor_names,
        answer=answer,
    )).to_dict()
