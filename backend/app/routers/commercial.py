"""M14 商业化 API：usage 统计 + plan 查询 + AI 成本。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query

from app.auth.dependencies import require_authenticated, require_permission
from app.commercial.quotas import get_brand_usage
from app.db.session import SessionLocal
from app.models import AICallLog, Plan

router = APIRouter(prefix="/api/v1", tags=["commercial"])


@router.get("/plans", dependencies=[Depends(require_authenticated())])
async def list_plans() -> list[dict]:
    with SessionLocal() as db:
        rows = db.query(Plan).filter(Plan.is_active == True).order_by(Plan.price_monthly_usd.asc()).all()
    return [
        {
            "plan_code": p.plan_code, "name": p.name, "tier": p.tier,
            "max_brands": p.max_brands, "max_users": p.max_users,
            "ai_calls_per_month": p.ai_calls_per_month,
            "content_generations_per_month": p.content_generations_per_month,
            "website_audits_per_month": p.website_audits_per_month,
            "ai_tests_per_month": p.ai_tests_per_month,
            "report_exports_per_month": p.report_exports_per_month,
            "features": p.features,
            "price_monthly_usd": float(p.price_monthly_usd) if p.price_monthly_usd is not None else None,
            "description": p.description,
        }
        for p in rows
    ]


@router.get("/usage/{brand_id}",
            dependencies=[Depends(require_permission("report.view"))])
async def get_usage(brand_id: uuid.UUID) -> dict:
    return get_brand_usage(brand_id)


@router.get("/ai-costs/{brand_id}",
            dependencies=[Depends(require_permission("cost.view"))])
async def get_ai_costs(
    brand_id: uuid.UUID,
    limit: int = Query(default=50, le=500),
) -> dict:
    with SessionLocal() as db:
        rows = (
            db.query(AICallLog)
            .filter(AICallLog.brand_id == brand_id)
            .order_by(AICallLog.created_at.desc())
            .limit(limit).all()
        )

    total_cost = sum((l.estimated_cost_usd or 0) for l in rows)
    total_success = sum(1 for l in rows if l.success)
    total_fail = sum(1 for l in rows if not l.success)

    return {
        "brand_id": str(brand_id),
        "total_calls": len(rows),
        "successful": total_success,
        "failed": total_fail,
        "estimated_cost_total_usd": round(float(total_cost), 6),
        "calls": [
            {
                "provider": l.provider, "model": l.model,
                "success": l.success, "error_code": l.error_code,
                "latency_ms": l.latency_ms,
                "estimated_cost_usd": float(l.estimated_cost_usd) if l.estimated_cost_usd is not None else None,
                "input_tokens": l.input_tokens, "output_tokens": l.output_tokens,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in rows
        ],
    }
