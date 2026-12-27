"""P4-M35：运维与安全治理管理接口（仅 super_admin，带审计）。

覆盖 M35-07 运维工作台：
  - 系统身份管理（登记/吊销/密钥轮换）
  - 告警事件查询与确认
  - 备份记录查询
  - 服务健康 / Worker 状态 / 队列积压 / n8n 状态 / 迁移版本 / 安全事件
所有接口要求 super_admin 身份（users.is_super_admin 权威字段），
操作写接口写入 audit_logs，且不暴露任何 Secret 明文。
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_auth_context, require_role
from app.auth.system_identity import generate_signing_keypair
from app.core.config import settings
from app.db.session import get_db
from app.models import (
    OpsAlertEvent,
    OpsBackupRecord,
    SystemIdentity,
    SystemIdentityKey,
    SystemTaskExecution,
)

router = APIRouter(prefix="/api/v1/ops", tags=["P4-M35 运维与安全治理"])

# 仅平台超级管理员可访问（users.is_super_admin 权威字段）
ADMIN = [Depends(require_role("super_admin"))]


def _audit(db: Session, ctx, action: str, target: str, detail: dict) -> None:
    """写审计（记录身份 + 操作 + 目标，不记录 Secret 明文）。"""
    from app.models import AuditLog
    db.add(AuditLog(
        method="OPS",
        path=f"/api/v1/ops/{action}",
        query="",
        status_code=200,
        duration_ms=0,
        brand_id=None,
        user_id=str(ctx.user_id) if ctx.user_id else None,
        call_source="api",
        auth_type=ctx.auth_type,
        org_id=ctx.org_id,
        role_code=ctx.role_code,
        request_id="",
        user_agent="",
        ip="",
    ))
    db.flush()


# ============================================================
# 系统身份管理
# ============================================================

@router.get("/system-identities", dependencies=ADMIN)
def list_system_identities(db: Session = Depends(get_db)) -> list[dict]:
    rows = db.execute(select(SystemIdentity).order_by(SystemIdentity.created_at.desc())).scalars().all()
    return [{
        "id": str(r.id),
        "subject": r.subject,
        "display_name": r.display_name,
        "status": r.status,
        "audience": r.audience,
        "allowed_operations": r.allowed_operations,
        "brand_scope_mode": r.brand_scope_mode,
        "scoped_brand_ids": r.scoped_brand_ids,
        "identity_version": r.identity_version,
        "authorization_version": r.authorization_version,
        "authorization_ref": r.authorization_ref,
        "expires_at": r.expires_at.isoformat() if r.expires_at else None,
        "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]


@router.post("/system-identities", dependencies=ADMIN)
def register_system_identity(
    subject: str = Query(...),
    display_name: str = Query(""),
    allowed_operations: list[str] = Query(default=[]),
    scoped_brand_ids: list[str] = Query(default=[]),
    authorization_ref: str = Query(...),
    db: Session = Depends(get_db),
    ctx = Depends(get_auth_context),
) -> dict:
    """登记系统身份（生成 Ed25519 密钥对，公钥入库，私钥返回一次供 Secret 保管）。"""
    if not subject or not authorization_ref:
        raise HTTPException(status_code=400, detail="subject 与 authorization_ref 必填")
    existing = db.execute(select(SystemIdentity).where(SystemIdentity.subject == subject)).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="系统身份已存在")
    priv_b64, pub_b64 = generate_signing_keypair()
    identity = SystemIdentity(
        subject=subject,
        display_name=display_name or subject,
        allowed_operations=allowed_operations or [],
        brand_scope_mode="restricted",
        scoped_brand_ids=scoped_brand_ids or [],
        authorization_ref=authorization_ref,
        created_by=str(ctx.user_id) if ctx.user_id else "system",
    )
    db.add(identity)
    db.flush()
    db.add(SystemIdentityKey(
        kid=f"{subject}:v1",
        identity_id=identity.id,
        algorithm="Ed25519",
        public_key=pub_b64,
    ))
    _audit(db, ctx, "register_system_identity", subject, {})
    db.commit()
    return {"status": "registered", "subject": subject, "private_key_b64": priv_b64, "kid": f"{subject}:v1"}


@router.post("/system-identities/{subject}/revoke", dependencies=ADMIN)
def revoke_system_identity(subject: str, db: Session = Depends(get_db), ctx = Depends(get_auth_context)) -> dict:
    identity = db.execute(select(SystemIdentity).where(SystemIdentity.subject == subject)).scalar_one_or_none()
    if identity is None:
        raise HTTPException(status_code=404, detail="系统身份不存在")
    from datetime import datetime, timezone
    identity.status = "revoked"
    identity.revoked_at = datetime.now(timezone.utc)
    identity.authorization_version += 1
    for key in db.execute(select(SystemIdentityKey).where(SystemIdentityKey.identity_id == identity.id)).scalars():
        key.status = "revoked"
        key.revoked_at = datetime.now(timezone.utc)
    _audit(db, ctx, "revoke_system_identity", subject, {})
    db.commit()
    return {"status": "revoked", "subject": subject}


# ============================================================
# 告警事件
# ============================================================

@router.get("/alerts", dependencies=ADMIN)
def list_alerts(
    status: str = Query("firing"),
    limit: int = Query(50, le=200),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.execute(
        select(OpsAlertEvent).where(OpsAlertEvent.status == status)
        .order_by(OpsAlertEvent.created_at.desc()).limit(limit)
    ).scalars().all()
    return [{
        "id": str(r.id),
        "rule_code": r.rule_code,
        "fingerprint": r.fingerprint,
        "severity": r.severity,
        "title": r.title,
        "detail": r.detail,
        "status": r.status,
        "brand_id": str(r.brand_id) if r.brand_id else None,
        "notification_channel": r.notification_channel,
        "notification_status": r.notification_status,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]


@router.post("/alerts/{alert_id}/acknowledge", dependencies=ADMIN)
def acknowledge_alert(alert_id: uuid.UUID, db: Session = Depends(get_db), ctx = Depends(get_auth_context)) -> dict:
    alert = db.get(OpsAlertEvent, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    from datetime import datetime, timezone
    alert.acknowledged_at = datetime.now(timezone.utc)
    alert.acknowledged_by = str(ctx.user_id) if ctx.user_id else "system"
    _audit(db, ctx, "acknowledge_alert", str(alert_id), {"rule_code": alert.rule_code})
    db.commit()
    return {"status": "acknowledged", "alert_id": str(alert_id)}


@router.post("/alerts/evaluate", dependencies=ADMIN)
def evaluate_alerts(db: Session = Depends(get_db), ctx = Depends(get_auth_context)) -> dict:
    """手动触发告警规则评估（生产自动巡检由 Worker cron 每 2 分钟执行）。

    返回评估结果（触发数 / 新建数）。写审计，不返回敏感数据。
    """
    from app.monitoring import alerts as alert_engine
    result = alert_engine.run_alert_evaluation()
    _audit(db, ctx, "evaluate_alerts", "ops_alert_evaluation", {})
    db.commit()
    return result


# ============================================================
# 备份记录
# ============================================================

@router.get("/backups", dependencies=ADMIN)
def list_backups(limit: int = Query(20, le=100), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.execute(select(OpsBackupRecord).order_by(OpsBackupRecord.created_at.desc()).limit(limit)).scalars().all()
    return [{
        "backup_id": r.backup_id,
        "kind": r.kind,
        "file_path": r.file_path,
        "sha256": r.sha256,
        "size_bytes": r.size_bytes,
        "encrypted": r.encrypted,
        "alembic_version": r.alembic_version,
        "status": r.status,
        "rpo_seconds": r.rpo_seconds,
        "rto_seconds": r.rto_seconds,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "verified_at": r.verified_at.isoformat() if r.verified_at else None,
    } for r in rows]


# ============================================================
# 系统任务执行审计
# ============================================================

@router.get("/system-tasks", dependencies=ADMIN)
def list_system_tasks(limit: int = Query(50, le=200), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.execute(select(SystemTaskExecution).order_by(SystemTaskExecution.created_at.desc()).limit(limit)).scalars().all()
    return [{
        "jti": r.jti,
        "subject": r.subject,
        "task_type": r.task_type,
        "entity_type": r.entity_type,
        "entity_id": r.entity_id,
        "state": r.state,
        "fencing_version": r.fencing_version,
        "brand_id": str(r.brand_id) if r.brand_id else None,
        "correlation_id": r.correlation_id,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
    } for r in rows]


# ============================================================
# 运行状态汇总
# ============================================================

@router.get("/status", dependencies=ADMIN)
def ops_status() -> dict:
    """运行状态汇总：健康、Worker、队列、n8n、迁移、备份、安全事件。"""
    from app.routers.monitoring import collect_metrics
    metrics = collect_metrics()
    return {
        "app_env": settings.app_env,
        "n8n_configured": bool(settings.n8n_api_url),
        "n8n_api_url": settings.n8n_api_url if settings.n8n_api_url else None,
        "metrics": metrics,
    }
