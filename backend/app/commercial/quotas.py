"""M14 商业化：套餐配额校验 + usage 统计。

**设计原则**：
- 所有套餐限制**配置化**（plans + brand_plan_quotas 表），无硬编码
- 不接真实支付，只提供配额检查 + 使用量统计
- 超配额返回 429 BillingLimitError，不静默吞掉
- 统计与配额检查在**每请求**轻量执行（缓存到内存，60s 刷新）
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.db.session import SessionLocal
from app.models import BrandPlanQuota, Plan

logger = logging.getLogger("commercial.quotas")


class QuotaType(str, Enum):
    AI_CALL = "ai_calls_this_month"
    CONTENT_GEN = "content_generations_this_month"
    WEBSITE_AUDIT = "website_audits_this_month"
    AI_TEST = "ai_tests_this_month"
    REPORT_EXPORT = "report_exports_this_month"


QUOTA_COLUMN_MAP = {
    QuotaType.AI_CALL: "ai_calls_per_month",
    QuotaType.CONTENT_GEN: "content_generations_per_month",
    QuotaType.WEBSITE_AUDIT: "website_audits_per_month",
    QuotaType.AI_TEST: "ai_tests_per_month",
    QuotaType.REPORT_EXPORT: "report_exports_per_month",
}


class BillingLimitError(HTTPException):
    """套餐配额超限。"""
    def __init__(self, quota_type: QuotaType, current: int, limit: int | None):
        super().__init__(
            status_code=429,
            detail={
                "error": "BILLING_PLAN_LIMIT",
                "message": f"当前套餐配额不足：{quota_type.value}",
                "quota_type": quota_type.value,
                "current": current,
                "limit": limit,
                "hint": "升级套餐以获取更高配额",
            },
            headers={"Retry-After": "3600"},
        )


# —— 内存缓存（避免每请求查 DB）——
_PLAN_CACHE: dict[uuid.UUID, Plan] = {}
_QUOTA_CACHE: dict[uuid.UUID, BrandPlanQuota] = {}
_CACHE_TS: dict[str, float] = {}
_CACHE_TTL = 60.0  # 秒


def _get_plan(plan_id: uuid.UUID | None) -> Plan | None:
    if plan_id is None:
        return None
    cached = _PLAN_CACHE.get(plan_id)
    if cached and time.time() - _CACHE_TS.get(f"plan_{plan_id}", 0) < _CACHE_TTL:
        return cached
    with SessionLocal() as db:
        p = db.query(Plan).filter(Plan.id == plan_id).first()
    if p:
        _PLAN_CACHE[plan_id] = p
        _CACHE_TS[f"plan_{plan_id}"] = time.time()
    return p


def _get_or_create_quota(brand_id: uuid.UUID) -> BrandPlanQuota:
    cached = _QUOTA_CACHE.get(brand_id)
    if cached and time.time() - _CACHE_TS.get(f"quota_{brand_id}", 0) < _CACHE_TTL:
        return cached
    with SessionLocal() as db:
        q = db.query(BrandPlanQuota).filter(BrandPlanQuota.brand_id == brand_id).first()
        if q is None:
            q = BrandPlanQuota(brand_id=brand_id)
            db.add(q)
            db.commit()
            db.refresh(q)
    _QUOTA_CACHE[brand_id] = q
    _CACHE_TS[f"quota_{brand_id}"] = time.time()
    return q


def check_and_consume_quota(
    brand_id: uuid.UUID,
    quota_type: QuotaType,
    *,
    consume: bool = True,
    increment: int = 1,
) -> bool:
    """检查配额是否足够；足够则消耗，不够则抛 BillingLimitError。

    返回 True 表示通过。consume=False 时只检查不消耗。
    """
    quota = _get_or_create_quota(brand_id)
    plan = _get_plan(quota.plan_id)
    if plan is None:
        # 无套餐：放行（开发期默认无限）
        return True

    col_name = QUOTA_COLUMN_MAP[quota_type]
    limit = getattr(plan, col_name, None)
    if limit is None:
        return True  # 套餐字段为 null 表示不限

    used_col = quota_type.value  # e.g. "ai_calls_this_month"
    current = getattr(quota, used_col, 0) or 0

    if not consume:
        return current < limit

    if current + increment > limit:
        raise BillingLimitError(quota_type, current, limit)

    # 消耗
    with SessionLocal() as db:
        q = db.query(BrandPlanQuota).filter(BrandPlanQuota.brand_id == brand_id).first()
        if q is not None:
            setattr(q, used_col, current + increment)
            q.updated_at = datetime.now(timezone.utc)
            db.commit()
            # 失效缓存
            _QUOTA_CACHE.pop(brand_id, None)

    logger.info("quota_consumed brand=%s type=%s new_used=%d limit=%d",
                brand_id, quota_type.value, current + increment, limit)
    return True


def get_brand_usage(brand_id: uuid.UUID) -> dict:
    """品牌 usage 快照（用于 /api/v1/usage/{brand_id}）。"""
    quota = _get_or_create_quota(brand_id)
    plan = _get_plan(quota.plan_id)

    result = {
        "brand_id": str(brand_id),
        "plan": {
            "id": str(plan.id) if plan else None,
            "code": plan.plan_code if plan else None,
            "name": plan.name if plan else None,
            "tier": plan.tier if plan else None,
        },
        "quotas": {},
    }

    for qtype, plan_col in QUOTA_COLUMN_MAP.items():
        used_col = qtype.value
        used = getattr(quota, used_col, 0) or 0
        limit = getattr(plan, plan_col, None) if plan else None
        result["quotas"][qtype.value] = {
            "used": used,
            "limit": limit,  # null = 不限
            "remaining": None if limit is None else max(0, limit - used),
            "pct": None if limit is None else round(used / limit * 100, 1),
        }

    return result


# —— FastAPI 依赖注入 ——
async def require_ai_quota(request: Request) -> None:
    brand_id = getattr(request.state, "brand_id", None)
    if brand_id is None:
        return  # 无 brand_id（health 等）放行
    check_and_consume_quota(brand_id, QuotaType.AI_CALL)
