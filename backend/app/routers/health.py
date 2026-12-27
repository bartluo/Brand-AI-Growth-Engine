from __future__ import annotations

import asyncio
import redis
from fastapi import APIRouter, Depends, Response
from sqlalchemy import text

from app.adapters.health import check_provider_health
from app.auth.dependencies import require_authenticated
from app.core.config import settings
from app.db.session import engine

router = APIRouter(tags=["系统"])


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/ready")
def ready(response: Response) -> dict:
    checks: dict[str, str] = {}
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception as exc:  # 真实连通性，失败显式暴露
        checks["postgres"] = f"error: {exc.__class__.__name__}"

    try:
        client = redis.from_url(settings.redis_url)
        checks["redis"] = "ok" if client.ping() else "error"
        client.close()
    except Exception as exc:
        checks["redis"] = f"error: {exc.__class__.__name__}"

    overall = "ok" if all(v == "ok" for v in checks.values()) else "degraded"
    # P4-M35：degraded 必须返回 503，容器/负载均衡 healthcheck 才会真正失败
    if overall != "ok":
        response.status_code = 503
    return {"status": overall, "checks": checks}


# ——————————————————————————————————————————————————
# AI Provider 健康检查（阶段 10 新增）
# ——————————————————————————————————————————————————


@router.get("/api/v1/ai/health", dependencies=[Depends(require_authenticated())])
def ai_provider_health() -> dict:
    """返回当前 Provider 真实健康快照。

    不伪造状态：
    - 配置缺失 → status=UNKNOWN
    - 配额耗尽 → status=QUOTA_EXHAUSTED + 恢复时间提示
    - Key 无效 → status=INVALID_KEY
    - 调用成功 → status=OK + 延迟
    """
    h = check_provider_health()
    return {
        "provider": h.provider,
        "model": h.model,
        "configured": h.configured,
        "status": h.status,
        "latency_ms": h.latency_ms,
        "error_code": h.error_code,
        "error_message": h.error_message,
        "quota_reset_hint": h.quota_reset_hint,
        "checked_at": h.checked_at,
    }


@router.get("/api/v1/ai/health/snapshot", dependencies=[Depends(require_authenticated())])
def ai_provider_snapshot() -> dict:
    """批量快照：当前 Provider + 可能的备用配置。

    只对已配置的地址做检查，不编造 provider 列表。
    """
    results = []
    results.append(check_provider_health().to_dict())

    # 如果 settings 里有备用 provider 字段（未来扩展），这里会加；
    # 当前只返回一个主 provider 快照，避免在没显式配置时盲测外部 endpoint
    return {
        "providers": results,
        "total": len(results),
        "ok_count": sum(1 for r in results if r["status"] == "OK"),
    }
