from __future__ import annotations

import redis
from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import settings
from app.db.session import engine

router = APIRouter(tags=["系统"])


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/ready")
def ready() -> dict:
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
    return {"status": overall, "checks": checks}
