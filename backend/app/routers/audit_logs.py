"""审计日志查询端点 — 仅 super_admin 可访问。

GET /api/v1/audit-logs 支持过滤：
- method / path 模糊搜索 / status_code / user_id / call_source
- 时间范围 start_at / end_at
- 分页 page / page_size
- 排序默认 created_at DESC
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, select, func

from app.auth.dependencies import require_role
from app.db.session import SessionLocal
from app.models import AuditLog

router = APIRouter(prefix="/api/v1/audit-logs", tags=["audit-logs"])


@router.get("", dependencies=[Depends(require_role("super_admin"))])
async def list_audit_logs(
    method: str | None = Query(default=None, max_length=10),
    path: str | None = Query(default=None, max_length=500),
    status_code: int | None = Query(default=None),
    user_id: str | None = Query(default=None, max_length=100),
    call_source: str | None = Query(default=None, max_length=40),
    is_rate_limited: bool | None = Query(default=None),
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    # 全局审计日志（无 org 范围过滤）：仅 super_admin，由 require_role 统一拦截
    with SessionLocal() as db:
        stmt = select(AuditLog)
        count_stmt = select(func.count()).select_from(AuditLog)

        # 动态过滤
        filters = []
        if method:
            filters.append(AuditLog.method == method.upper())
        if path:
            filters.append(AuditLog.path.ilike(f"%{path}%"))
        if status_code is not None:
            filters.append(AuditLog.status_code == status_code)
        if user_id:
            filters.append(AuditLog.user_id == user_id)
        if call_source:
            filters.append(AuditLog.call_source == call_source)
        if is_rate_limited is not None:
            filters.append(AuditLog.is_rate_limited == is_rate_limited)
        if start_at:
            filters.append(AuditLog.created_at >= start_at)
        if end_at:
            filters.append(AuditLog.created_at <= end_at)

        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = db.execute(count_stmt).scalar_one()

        stmt = (
            stmt.order_by(desc(AuditLog.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = db.execute(stmt).scalars().all()

        return {
            "items": [
                {
                    "id": str(r.id),
                    "method": r.method,
                    "path": r.path,
                    "query": r.query,
                    "status_code": r.status_code,
                    "duration_ms": r.duration_ms,
                    "brand_id": str(r.brand_id) if r.brand_id else None,
                    "user_id": r.user_id,
                    "ip": r.ip,
                    "user_agent": r.user_agent,
                    "call_source": r.call_source,
                    "is_rate_limited": r.is_rate_limited,
                    "is_billing_limited": r.is_billing_limited,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


@router.get("/stats", dependencies=[Depends(require_role("super_admin"))])
async def audit_log_stats() -> dict[str, Any]:
    """审计日志汇总统计 — 仅 super_admin。"""
    with SessionLocal() as db:
        total = db.execute(select(func.count()).select_from(AuditLog)).scalar_one()
        errors = db.execute(
            select(func.count()).select_from(AuditLog).where(AuditLog.status_code >= 400)
        ).scalar_one()
        rate_limited = db.execute(
            select(func.count()).select_from(AuditLog).where(AuditLog.is_rate_limited == True)  # noqa: E712
        ).scalar_one()
        avg_duration = db.execute(
            select(func.avg(AuditLog.duration_ms))
        ).scalar()

        # 按状态码分组统计
        status_rows = db.execute(
            select(AuditLog.status_code, func.count())
            .group_by(AuditLog.status_code)
            .order_by(AuditLog.status_code)
        ).all()

        # 按方法分组
        method_rows = db.execute(
            select(AuditLog.method, func.count())
            .group_by(AuditLog.method)
        ).all()

        return {
            "total_requests": total,
            "error_requests": errors,
            "rate_limited_requests": rate_limited,
            "avg_duration_ms": round(float(avg_duration), 1) if avg_duration else 0,
            "by_status_code": {str(s): c for s, c in status_rows},
            "by_method": {m: c for m, c in method_rows},
        }
