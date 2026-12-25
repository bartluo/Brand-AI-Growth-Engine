"""P4-M31 品牌级监控策略、不可变版本、人工审批、发布、回滚与审计服务。

硬性边界：
- 所有查询强制 brand_id 范围；审批人身份仅由服务端 AuthContext 解析，绝不接受客户端传入；
- 已发布版本不可原地修改（服务层 + 数据库触发器）；
- 发布使用品牌级咨询锁 + 单 active 部分唯一索引 + 单事务失效旧版本；
- 回滚创建新版本引用历史版本，仍须人工审批；不删除历史策略或历史巡检证据；
- 与 M28/M29 人工决策及执行闭环完全隔离，不提供任何实验流量/变体/预算操作。
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.core.exceptions import AppError
from app.growth_experiment_monitoring.anomalies import _actor
from app.growth_experiment_monitoring.policy_rules import (
    DEFAULT_CONFIG,
    canonical_config_hash,
    validate_policy_config,
)
from app.models import (
    Brand,
    GrowthExperimentMonitoringPolicy,
    GrowthExperimentMonitoringPolicyAudit,
    GrowthExperimentMonitoringPolicyVersion,
)

APPROVE_PERMISSION = "growth.monitoring_policy_approve"
EDIT_PERMISSION = "content.edit"
VIEW_PERMISSION = "content.view"
KEY_MAX_LENGTH = 160


class PolicyError(AppError):
    """M31 策略治理业务错误（统一 AppError 响应格式）。"""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(code, message, status_code)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    parsed = _as_utc(value)
    return parsed.isoformat() if parsed else None


def _request_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def _lock_brand(db: Session, brand_id: uuid.UUID) -> None:
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"monitoring-policy:{brand_id}"))))


def serialize_policy(row: GrowthExperimentMonitoringPolicy) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "strategy_id": row.strategy_id,
        "name": row.name,
        "description": row.description,
        "created_by": row.created_by,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def serialize_version(row: GrowthExperimentMonitoringPolicyVersion) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "policy_id": str(row.policy_id),
        "strategy_id": row.strategy_id,
        "version": row.version,
        "status": row.status,
        "config": row.config,
        "config_hash": row.config_hash,
        "change_reason": row.change_reason,
        "review_decision": row.review_decision,
        "reviewer_id": row.reviewer_id,
        "reviewed_at": _iso(row.reviewed_at),
        "review_note": row.review_note,
        "submitted_by": row.submitted_by,
        "submitted_at": _iso(row.submitted_at),
        "published_by": row.published_by,
        "published_at": _iso(row.published_at),
        "effective_from": _iso(row.effective_from),
        "archived_at": _iso(row.archived_at),
        "rollback_from_version_id": str(row.rollback_from_version_id) if row.rollback_from_version_id else None,
        "rollback_to_version_id": str(row.rollback_to_version_id) if row.rollback_to_version_id else None,
        "idempotency_key": row.idempotency_key,
        "created_by": row.created_by,
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def serialize_audit(row: GrowthExperimentMonitoringPolicyAudit) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "policy_id": str(row.policy_id) if row.policy_id else None,
        "version_id": str(row.version_id) if row.version_id else None,
        "action": row.action,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "actor": row.actor,
        "note": row.note,
        "payload": row.payload,
        "idempotency_key": row.idempotency_key,
        "created_at": _iso(row.created_at),
    }


@dataclass(frozen=True)
class ResolvedPolicy:
    """一次巡检开始时解析并固定的策略版本。"""

    version: GrowthExperimentMonitoringPolicyVersion | None
    config: dict[str, Any]
    strategy_id: str | None
    strategy_version: int | None
    source: str  # "active" | "fallback_default"

    @property
    def policy_version_id(self) -> uuid.UUID | None:
        return self.version.id if self.version else None


def resolve_active_policy(db: Session, brand_id: uuid.UUID) -> ResolvedPolicy:
    """解析品牌当前 active 策略；缺失时回退到经确认的 M30 默认配置并标记来源。"""
    row = db.scalar(
        select(GrowthExperimentMonitoringPolicyVersion)
        .where(
            GrowthExperimentMonitoringPolicyVersion.brand_id == brand_id,
            GrowthExperimentMonitoringPolicyVersion.status == "active",
        )
        .limit(1)
    )
    if row is None:
        return ResolvedPolicy(None, DEFAULT_CONFIG, None, None, "fallback_default")
    return ResolvedPolicy(row, row.config, row.strategy_id, row.version, "active")


def _require_brand(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> Brand:
    if not auth.can_access_brand(brand_id):
        raise PolicyError("BRAND_FORBIDDEN", "无权访问该品牌策略", 403)
    brand = db.get(Brand, brand_id)
    if brand is None:
        raise PolicyError("BRAND_NOT_FOUND", "品牌不存在", 404)
    return brand


def _require_edit(auth: AuthContext) -> None:
    if not auth.has_permission(EDIT_PERMISSION):
        raise PolicyError("POLICY_EDIT_FORBIDDEN", "缺少策略编辑权限", 403)


def _require_approver(auth: AuthContext) -> None:
    if not auth.has_permission(APPROVE_PERMISSION):
        raise PolicyError("POLICY_APPROVE_FORBIDDEN", "缺少品牌策略管理审批权限", 403)


def _policy_or_404(db: Session, auth: AuthContext, policy_id: uuid.UUID) -> GrowthExperimentMonitoringPolicy:
    row = db.get(GrowthExperimentMonitoringPolicy, policy_id)
    if row is None:
        raise PolicyError("POLICY_NOT_FOUND", "策略不存在", 404)
    _require_brand(db, auth, row.brand_id)
    return row


def _version_or_404(
    db: Session, auth: AuthContext, version_id: uuid.UUID
) -> GrowthExperimentMonitoringPolicyVersion:
    row = db.get(GrowthExperimentMonitoringPolicyVersion, version_id)
    if row is None:
        raise PolicyError("POLICY_VERSION_NOT_FOUND", "策略版本不存在", 404)
    _require_brand(db, auth, row.brand_id)
    return row


def _clean_key(raw: str | None) -> str | None:
    if raw is None:
        return None
    key = raw.strip()
    if not key:
        return None
    if len(key) > KEY_MAX_LENGTH or any(c in key for c in ("\x00", "\n", "\r")):
        raise PolicyError("INVALID_IDEMPOTENCY_KEY", "幂等键格式无效", 400)
    return key


def _append_audit(
    db: Session,
    *,
    brand_id: uuid.UUID,
    action: str,
    actor: str,
    policy_id: uuid.UUID | None = None,
    version_id: uuid.UUID | None = None,
    from_status: str | None = None,
    to_status: str | None = None,
    note: str = "",
    payload: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> GrowthExperimentMonitoringPolicyAudit:
    row = GrowthExperimentMonitoringPolicyAudit(
        brand_id=brand_id,
        policy_id=policy_id,
        version_id=version_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        note=note or "",
        payload=payload or {},
        idempotency_key=idempotency_key,
    )
    db.add(row)
    db.flush()
    return row


def _find_idempotent_audit(
    db: Session,
    *,
    brand_id: uuid.UUID,
    action: str,
    idempotency_key: str | None,
    request_hash: str,
) -> GrowthExperimentMonitoringPolicyAudit | None:
    if not idempotency_key:
        return None
    row = db.scalar(
        select(GrowthExperimentMonitoringPolicyAudit).where(
            GrowthExperimentMonitoringPolicyAudit.brand_id == brand_id,
            GrowthExperimentMonitoringPolicyAudit.action == action,
            GrowthExperimentMonitoringPolicyAudit.idempotency_key == idempotency_key,
        )
    )
    if row is None:
        return None
    if row.payload.get("request_hash") != request_hash:
        raise PolicyError("IDEMPOTENCY_KEY_CONFLICT", "幂等键已被其他请求使用", 409)
    return row


def _replay_response(db: Session, audit: GrowthExperimentMonitoringPolicyAudit) -> dict[str, Any]:
    policy = (
        db.scalar(
            select(GrowthExperimentMonitoringPolicy).where(
                GrowthExperimentMonitoringPolicy.id == audit.policy_id,
                GrowthExperimentMonitoringPolicy.brand_id == audit.brand_id,
            )
        )
        if audit.policy_id
        else None
    )
    version = (
        db.scalar(
            select(GrowthExperimentMonitoringPolicyVersion).where(
                GrowthExperimentMonitoringPolicyVersion.id == audit.version_id,
                GrowthExperimentMonitoringPolicyVersion.brand_id == audit.brand_id,
            )
        )
        if audit.version_id
        else None
    )
    return {
        "policy": serialize_policy(policy) if policy else None,
        "version": serialize_version(version) if version else None,
        "idempotent_replay": True,
    }


def _audit_with_idempotency(
    db: Session,
    *,
    brand_id: uuid.UUID,
    action: str,
    actor: str,
    idempotency_key: str | None,
    request_hash: str,
    policy_id: uuid.UUID | None = None,
    version_id: uuid.UUID | None = None,
    from_status: str | None = None,
    to_status: str | None = None,
    note: str = "",
    payload: dict[str, Any] | None = None,
) -> GrowthExperimentMonitoringPolicyAudit:
    body = dict(payload or {})
    body["request_hash"] = request_hash
    try:
        with db.begin_nested():
            return _append_audit(
                db,
                brand_id=brand_id,
                action=action,
                actor=actor,
                policy_id=policy_id,
                version_id=version_id,
                from_status=from_status,
                to_status=to_status,
                note=note,
                payload=body,
                idempotency_key=idempotency_key,
            )
    except IntegrityError:
        existing = _find_idempotent_audit(
            db,
            brand_id=brand_id,
            action=action,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )
        if existing is not None:
            return existing
        raise PolicyError("POLICY_IDEMPOTENCY_CONFLICT", "策略操作冲突，请重试", 409)


def active_version(db: Session, brand_id: uuid.UUID) -> GrowthExperimentMonitoringPolicyVersion | None:
    return db.scalar(
        select(GrowthExperimentMonitoringPolicyVersion)
        .where(
            GrowthExperimentMonitoringPolicyVersion.brand_id == brand_id,
            GrowthExperimentMonitoringPolicyVersion.status == "active",
        )
        .limit(1)
    )


def list_policies(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> dict[str, Any]:
    _require_brand(db, auth, brand_id)
    rows = list(
        db.scalars(
            select(GrowthExperimentMonitoringPolicy)
            .where(GrowthExperimentMonitoringPolicy.brand_id == brand_id)
            .order_by(GrowthExperimentMonitoringPolicy.created_at, GrowthExperimentMonitoringPolicy.id)
        ).all()
    )
    current = active_version(db, brand_id)
    items = []
    for row in rows:
        versions = list(
            db.scalars(
                select(GrowthExperimentMonitoringPolicyVersion)
                .where(GrowthExperimentMonitoringPolicyVersion.policy_id == row.id)
                .order_by(GrowthExperimentMonitoringPolicyVersion.version.desc())
            ).all()
        )
        item = serialize_policy(row)
        item["active_version"] = serialize_version(current) if current and current.policy_id == row.id else None
        item["version_count"] = len(versions)
        item["latest_version"] = serialize_version(versions[0]) if versions else None
        items.append(item)
    return {"items": items, "total": len(items), "active_version": serialize_version(current) if current else None}


def get_policy_detail(db: Session, auth: AuthContext, policy_id: uuid.UUID) -> dict[str, Any]:
    policy = _policy_or_404(db, auth, policy_id)
    versions = list(
        db.scalars(
            select(GrowthExperimentMonitoringPolicyVersion)
            .where(GrowthExperimentMonitoringPolicyVersion.policy_id == policy.id)
            .order_by(GrowthExperimentMonitoringPolicyVersion.version.desc())
        ).all()
    )
    current = active_version(db, policy.brand_id)
    return {
        "policy": serialize_policy(policy),
        "versions": [serialize_version(v) for v in versions],
        "active_version": serialize_version(current) if current and current.policy_id == policy.id else None,
    }


def _check_config(raw: Any) -> dict[str, Any]:
    result = validate_policy_config(raw)
    if not result.valid:
        raise PolicyError("INVALID_POLICY_CONFIG", "；".join(result.errors), 422)
    return result.config


def _add_and_flush(db: Session, *rows: Any) -> None:
    for row in rows:
        db.add(row)
    db.flush()


def _with_nested_integrity(db: Session, fn):
    try:
        with db.begin_nested():
            return fn()
    except IntegrityError as exc:
        raise PolicyError("POLICY_CONFLICT", "策略版本或审计写入冲突，请重试", 409) from exc


def _policy_dict(db: Session, policy_id: uuid.UUID) -> dict[str, Any]:
    policy = db.get(GrowthExperimentMonitoringPolicy, policy_id)
    if policy is None:
        raise PolicyError("POLICY_NOT_FOUND", "策略不存在", 404)
    return serialize_policy(policy)


def create_policy(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    name: str,
    description: str = "",
    config: dict[str, Any] | None = None,
    change_reason: str = "",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    _require_edit(auth)
    _require_brand(db, auth, brand_id)
    key = _clean_key(idempotency_key)
    actor = _actor(auth)
    normalized = _check_config(config or {})
    req_hash = _request_hash(
        {"brand_id": str(brand_id), "name": name, "description": description, "config": normalized, "change_reason": change_reason}
    )
    _lock_brand(db, brand_id)
    existing = _find_idempotent_audit(db, brand_id=brand_id, action="create_policy", idempotency_key=key, request_hash=req_hash)
    if existing is not None:
        return _replay_response(db, existing)

    existing_policy = db.scalar(
        select(GrowthExperimentMonitoringPolicy).where(GrowthExperimentMonitoringPolicy.brand_id == brand_id).limit(1)
    )
    if existing_policy is not None:
        raise PolicyError("POLICY_ALREADY_EXISTS", "该品牌已存在监控策略，请通过创建新版本变更", 409)

    strategy_id = f"m31-{uuid.uuid4().hex[:16]}"
    policy = GrowthExperimentMonitoringPolicy(
        brand_id=brand_id,
        strategy_id=strategy_id,
        name=name.strip() or "实验运行监控默认策略",
        description=description or "",
        created_by=actor,
    )
    _with_nested_integrity(db, lambda: _add_and_flush(db, policy))
    version = GrowthExperimentMonitoringPolicyVersion(
        brand_id=brand_id,
        policy_id=policy.id,
        strategy_id=strategy_id,
        version=1,
        status="draft",
        config=normalized,
        config_hash=canonical_config_hash(normalized),
        change_reason=change_reason or "创建品牌默认策略",
        created_by=actor,
    )
    _with_nested_integrity(db, lambda: _add_and_flush(db, version))
    _audit_with_idempotency(
        db,
        brand_id=brand_id,
        action="create_policy",
        actor=actor,
        idempotency_key=key,
        request_hash=req_hash,
        policy_id=policy.id,
        version_id=version.id,
        to_status="draft",
        note=version.change_reason,
        payload={"strategy_id": strategy_id, "version": 1, "config_hash": version.config_hash},
    )
    return {"policy": serialize_policy(policy), "version": serialize_version(version), "idempotent_replay": False}


def create_version(
    db: Session,
    auth: AuthContext,
    *,
    policy_id: uuid.UUID,
    config: dict[str, Any],
    change_reason: str,
    base_version_id: uuid.UUID | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    _require_edit(auth)
    policy = _policy_or_404(db, auth, policy_id)
    key = _clean_key(idempotency_key)
    actor = _actor(auth)
    normalized = _check_config(config)
    req_hash = _request_hash(
        {"policy_id": str(policy_id), "config": normalized, "change_reason": change_reason, "base_version_id": str(base_version_id) if base_version_id else None}
    )
    _lock_brand(db, policy.brand_id)
    existing = _find_idempotent_audit(db, brand_id=policy.brand_id, action="create_version", idempotency_key=key, request_hash=req_hash)
    if existing is not None:
        return _replay_response(db, existing)

    if base_version_id is not None:
        base = _version_or_404(db, auth, base_version_id)
        if base.policy_id != policy.id:
            raise PolicyError("CROSS_POLICY_VERSION", "基准版本不属于该策略", 404)
    next_version = (
        db.scalar(
            select(func.max(GrowthExperimentMonitoringPolicyVersion.version)).where(
                GrowthExperimentMonitoringPolicyVersion.policy_id == policy.id
            )
        )
        or 0
    ) + 1
    version = GrowthExperimentMonitoringPolicyVersion(
        brand_id=policy.brand_id,
        policy_id=policy.id,
        strategy_id=policy.strategy_id,
        version=next_version,
        status="draft",
        config=normalized,
        config_hash=canonical_config_hash(normalized),
        change_reason=change_reason.strip() or "创建新策略版本",
        created_by=actor,
    )
    _with_nested_integrity(db, lambda: _add_and_flush(db, version))
    _audit_with_idempotency(
        db,
        brand_id=policy.brand_id,
        action="create_version",
        actor=actor,
        idempotency_key=key,
        request_hash=req_hash,
        policy_id=policy.id,
        version_id=version.id,
        to_status="draft",
        note=version.change_reason,
        payload={"version": next_version, "base_version_id": str(base_version_id) if base_version_id else None, "config_hash": version.config_hash},
    )
    return {"policy": serialize_policy(policy), "version": serialize_version(version), "idempotent_replay": False}


def update_draft(
    db: Session,
    auth: AuthContext,
    *,
    version_id: uuid.UUID,
    config: dict[str, Any] | None = None,
    change_reason: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    _require_edit(auth)
    version = _version_or_404(db, auth, version_id)
    key = _clean_key(idempotency_key)
    actor = _actor(auth)
    req_hash = _request_hash(
        {"version_id": str(version_id), "config": config, "change_reason": change_reason}
    )
    _lock_brand(db, version.brand_id)
    existing = _find_idempotent_audit(db, brand_id=version.brand_id, action="update_draft", idempotency_key=key, request_hash=req_hash)
    if existing is not None:
        return _replay_response(db, existing)
    if version.status != "draft":
        raise PolicyError("POLICY_VERSION_IMMUTABLE", "仅草稿版本可以编辑；已发布版本不可原地修改", 409)
    from_status = version.status
    if config is not None:
        normalized = _check_config(config)
        version.config = normalized
        version.config_hash = canonical_config_hash(normalized)
    if change_reason is not None:
        version.change_reason = change_reason.strip()
    _audit_with_idempotency(
        db,
        brand_id=version.brand_id,
        action="update_draft",
        actor=actor,
        idempotency_key=key,
        request_hash=req_hash,
        policy_id=version.policy_id,
        version_id=version.id,
        from_status=from_status,
        to_status="draft",
        note="更新草稿配置",
        payload={"config_hash": version.config_hash},
    )
    return {"policy": _policy_dict(db, version.policy_id), "version": serialize_version(version), "idempotent_replay": False}


def submit_review(
    db: Session,
    auth: AuthContext,
    *,
    version_id: uuid.UUID,
    note: str = "",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    _require_edit(auth)
    version = _version_or_404(db, auth, version_id)
    key = _clean_key(idempotency_key)
    actor = _actor(auth)
    req_hash = _request_hash({"version_id": str(version_id), "note": note})
    _lock_brand(db, version.brand_id)
    existing = _find_idempotent_audit(db, brand_id=version.brand_id, action="submit_review", idempotency_key=key, request_hash=req_hash)
    if existing is not None:
        return _replay_response(db, existing)
    if version.status == "pending_review":
        return {"policy": _policy_dict(db, version.policy_id), "version": serialize_version(version), "idempotent_replay": True}
    if version.status != "draft":
        raise PolicyError("INVALID_POLICY_TRANSITION", "仅草稿版本可以提交审批", 409)
    version.status = "pending_review"
    version.submitted_by = actor
    version.submitted_at = datetime.now(UTC)
    version.review_decision = None
    version.reviewer_id = None
    version.reviewed_at = None
    version.review_note = ""
    _audit_with_idempotency(
        db,
        brand_id=version.brand_id,
        action="submit_review",
        actor=actor,
        idempotency_key=key,
        request_hash=req_hash,
        policy_id=version.policy_id,
        version_id=version.id,
        from_status="draft",
        to_status="pending_review",
        note=note or "提交人工审批",
    )
    return {"policy": _policy_dict(db, version.policy_id), "version": serialize_version(version), "idempotent_replay": False}


def _ensure_independent_reviewer(
    version: GrowthExperimentMonitoringPolicyVersion, actor: str
) -> None:
    """审批/拒绝必须独立于版本创建者与实际提交者，防止作者与提交者分离导致自审绕过。"""
    if version.submitted_by == actor or version.created_by == actor:
        raise PolicyError(
            "SELF_APPROVAL_FORBIDDEN",
            "策略创建者或实际提交者不能审批/拒绝自己提交的版本",
            403,
        )


def approve_version(
    db: Session,
    auth: AuthContext,
    *,
    version_id: uuid.UUID,
    note: str = "",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    _require_approver(auth)
    version = _version_or_404(db, auth, version_id)
    _require_brand(db, auth, version.brand_id)
    key = _clean_key(idempotency_key)
    actor = _actor(auth)
    req_hash = _request_hash({"version_id": str(version_id), "note": note})
    _lock_brand(db, version.brand_id)
    existing = _find_idempotent_audit(db, brand_id=version.brand_id, action="approve", idempotency_key=key, request_hash=req_hash)
    if existing is not None:
        return _replay_response(db, existing)
    if version.status != "pending_review":
        raise PolicyError("INVALID_POLICY_TRANSITION", "仅待审批版本可以审批", 409)
    _ensure_independent_reviewer(version, actor)
    if version.review_decision == "approved":
        return {"policy": _policy_dict(db, version.policy_id), "version": serialize_version(version), "idempotent_replay": True}
    if version.review_decision == "rejected":
        raise PolicyError("INVALID_POLICY_TRANSITION", "该版本已被拒绝，请修改后重新提交", 409)
    version.review_decision = "approved"
    version.reviewer_id = actor
    version.reviewed_at = datetime.now(UTC)
    version.review_note = note or "审批通过"
    _audit_with_idempotency(
        db,
        brand_id=version.brand_id,
        action="approve",
        actor=actor,
        idempotency_key=key,
        request_hash=req_hash,
        policy_id=version.policy_id,
        version_id=version.id,
        from_status=version.status,
        to_status=version.status,
        note=version.review_note,
        payload={"review_decision": "approved"},
    )
    return {"policy": _policy_dict(db, version.policy_id), "version": serialize_version(version), "idempotent_replay": False}


def reject_version(
    db: Session,
    auth: AuthContext,
    *,
    version_id: uuid.UUID,
    note: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    _require_approver(auth)
    version = _version_or_404(db, auth, version_id)
    _require_brand(db, auth, version.brand_id)
    if not note.strip():
        raise PolicyError("REVIEW_NOTE_REQUIRED", "拒绝审批必须填写意见", 422)
    key = _clean_key(idempotency_key)
    actor = _actor(auth)
    req_hash = _request_hash({"version_id": str(version_id), "note": note})
    _lock_brand(db, version.brand_id)
    existing = _find_idempotent_audit(db, brand_id=version.brand_id, action="reject", idempotency_key=key, request_hash=req_hash)
    if existing is not None:
        return _replay_response(db, existing)
    if version.status != "pending_review":
        raise PolicyError("INVALID_POLICY_TRANSITION", "仅待审批版本可以拒绝", 409)
    _ensure_independent_reviewer(version, actor)
    from_status = version.status
    version.status = "draft"
    version.review_decision = "rejected"
    version.reviewer_id = actor
    version.reviewed_at = datetime.now(UTC)
    version.review_note = note.strip()
    _audit_with_idempotency(
        db,
        brand_id=version.brand_id,
        action="reject",
        actor=actor,
        idempotency_key=key,
        request_hash=req_hash,
        policy_id=version.policy_id,
        version_id=version.id,
        from_status=from_status,
        to_status="draft",
        note=version.review_note,
        payload={"review_decision": "rejected"},
    )
    return {"policy": _policy_dict(db, version.policy_id), "version": serialize_version(version), "idempotent_replay": False}


def publish_version(
    db: Session,
    auth: AuthContext,
    *,
    version_id: uuid.UUID,
    effective_from: datetime | None = None,
    note: str = "",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    _require_approver(auth)
    version = _version_or_404(db, auth, version_id)
    _require_brand(db, auth, version.brand_id)
    key = _clean_key(idempotency_key)
    actor = _actor(auth)
    effective = _as_utc(effective_from) or datetime.now(UTC)
    req_hash = _request_hash({"version_id": str(version_id), "effective_from": effective.isoformat(), "note": note})
    _lock_brand(db, version.brand_id)
    existing = _find_idempotent_audit(db, brand_id=version.brand_id, action="publish", idempotency_key=key, request_hash=req_hash)
    if existing is not None:
        return _replay_response(db, existing)
    if version.status == "active":
        return {"policy": _policy_dict(db, version.policy_id), "version": serialize_version(version), "idempotent_replay": True}
    if version.status != "pending_review" or version.review_decision != "approved":
        raise PolicyError("POLICY_NOT_APPROVED", "策略版本未经审批通过，禁止发布", 409)
    previous = active_version(db, version.brand_id)
    if previous is not None and previous.id == version.id:
        return {"policy": _policy_dict(db, version.policy_id), "version": serialize_version(version), "idempotent_replay": True}
    if previous is not None:
        previous.status = "archived"
        previous.archived_at = effective
        # 先失效旧 active，再激活新版本，避免品牌级部分唯一索引在 UPDATE 顺序上冲突
        db.flush()
    version.status = "active"
    version.published_by = actor
    version.published_at = effective
    version.effective_from = effective
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:
        raise PolicyError("ACTIVE_POLICY_CONFLICT", "并发发布冲突，请重试", 409) from exc
    _audit_with_idempotency(
        db,
        brand_id=version.brand_id,
        action="publish",
        actor=actor,
        idempotency_key=key,
        request_hash=req_hash,
        policy_id=version.policy_id,
        version_id=version.id,
        from_status="pending_review",
        to_status="active",
        note=note or "发布策略版本",
        payload={
            "previous_version_id": str(previous.id) if previous else None,
            "effective_from": effective.isoformat(),
            "rollback_to_version_id": str(version.rollback_to_version_id) if version.rollback_to_version_id else None,
        },
    )
    return {"policy": _policy_dict(db, version.policy_id), "version": serialize_version(version), "idempotent_replay": False}


def rollback_policy(
    db: Session,
    auth: AuthContext,
    *,
    policy_id: uuid.UUID,
    target_version_id: uuid.UUID,
    reason: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """回滚：创建新版本引用历史版本，绝不修改历史版本，且仍需人工审批。"""
    _require_edit(auth)
    policy = _policy_or_404(db, auth, policy_id)
    target = _version_or_404(db, auth, target_version_id)
    if target.policy_id != policy.id:
        raise PolicyError("CROSS_POLICY_VERSION", "目标版本不属于该策略", 404)
    if not reason.strip():
        raise PolicyError("ROLLBACK_REASON_REQUIRED", "回滚必须填写原因", 422)
    key = _clean_key(idempotency_key)
    actor = _actor(auth)
    current = active_version(db, policy.brand_id)
    from_version_id = current.id if current else None
    req_hash = _request_hash(
        {"policy_id": str(policy_id), "target_version_id": str(target_version_id), "reason": reason}
    )
    _lock_brand(db, policy.brand_id)
    existing = _find_idempotent_audit(db, brand_id=policy.brand_id, action="rollback", idempotency_key=key, request_hash=req_hash)
    if existing is not None:
        return _replay_response(db, existing)

    next_version = (
        db.scalar(
            select(func.max(GrowthExperimentMonitoringPolicyVersion.version)).where(
                GrowthExperimentMonitoringPolicyVersion.policy_id == policy.id
            )
        )
        or 0
    ) + 1
    normalized = _check_config(target.config)
    version = GrowthExperimentMonitoringPolicyVersion(
        brand_id=policy.brand_id,
        policy_id=policy.id,
        strategy_id=policy.strategy_id,
        version=next_version,
        status="draft",
        config=normalized,
        config_hash=canonical_config_hash(normalized),
        change_reason=f"回滚至 v{target.version}：{reason.strip()}",
        rollback_from_version_id=from_version_id,
        rollback_to_version_id=target.id,
        created_by=actor,
    )
    _with_nested_integrity(db, lambda: _add_and_flush(db, version))
    _audit_with_idempotency(
        db,
        brand_id=policy.brand_id,
        action="rollback",
        actor=actor,
        idempotency_key=key,
        request_hash=req_hash,
        policy_id=policy.id,
        version_id=version.id,
        to_status="draft",
        note=version.change_reason,
        payload={
            "from_version_id": str(from_version_id) if from_version_id else None,
            "target_version_id": str(target.id),
            "target_version": target.version,
            "new_version": next_version,
        },
    )
    return {"policy": serialize_policy(policy), "version": serialize_version(version), "idempotent_replay": False}


def diff_versions(
    db: Session,
    auth: AuthContext,
    *,
    version_id: uuid.UUID,
    compare_to_version_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    version = _version_or_404(db, auth, version_id)
    baseline = (
        _version_or_404(db, auth, compare_to_version_id)
        if compare_to_version_id is not None
        else active_version(db, version.brand_id)
    )
    left = baseline.config if baseline else DEFAULT_CONFIG
    right = version.config
    changes: list[dict[str, Any]] = []
    for key in sorted(set(left) | set(right)):
        old = left.get(key)
        new = right.get(key)
        if old != new:
            changes.append({"field": key, "before": old, "after": new})
    return {
        "brand_id": str(version.brand_id),
        "policy_id": str(version.policy_id),
        "version_id": str(version.id),
        "version": version.version,
        "compare_to_version_id": str(baseline.id) if baseline else None,
        "compare_to_version": baseline.version if baseline else None,
        "compare_to_source": "active" if baseline and baseline.status == "active" else ("default" if baseline is None else "specified"),
        "changes": changes,
        "unchanged": not changes,
    }


def list_history(
    db: Session,
    auth: AuthContext,
    *,
    policy_id: uuid.UUID,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    policy = _policy_or_404(db, auth, policy_id)
    stmt = select(GrowthExperimentMonitoringPolicyAudit).where(
        GrowthExperimentMonitoringPolicyAudit.brand_id == policy.brand_id,
        GrowthExperimentMonitoringPolicyAudit.policy_id == policy.id,
    )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(GrowthExperimentMonitoringPolicyAudit.created_at, GrowthExperimentMonitoringPolicyAudit.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {"items": [serialize_audit(r) for r in rows], "total": total, "page": page, "page_size": page_size}
