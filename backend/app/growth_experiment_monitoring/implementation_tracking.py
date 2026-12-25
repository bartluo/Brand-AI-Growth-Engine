"""P4-M33 治理建议实施追踪 Service。

职责：
- 仅允许 M32 已接受建议创建实施记录；实施人/创建人身份只来自服务端 AuthContext；
- 只读关联 M31 策略容器、不可变版本与发布审计，绝不修改或发布 M31 策略；
- 实施记录状态机与证据更正均通过行级锁事务 + 追加式审计完成，历史不可静默覆盖。
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.growth_experiment_monitoring.governance_common import (
    EDIT_PERMISSION,
    VIEW_PERMISSION,
    GovernanceError,
    as_utc,
    iso,
    payload_hash,
    require_brand,
    require_idempotency_key,
    require_permission,
)
from app.models import (
    GrowthExperimentMonitoringGovernanceImplementation,
    GrowthExperimentMonitoringGovernanceImplementationAudit,
    GrowthExperimentMonitoringGovernanceRecommendation,
    GrowthExperimentMonitoringGovernanceVerification,
    GrowthExperimentMonitoringGovernanceVerificationReview,
    GrowthExperimentMonitoringPolicy,
    GrowthExperimentMonitoringPolicyAudit,
    GrowthExperimentMonitoringPolicyVersion,
)

IMPLEMENTATION_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "planned": ("awaiting_policy_release", "insufficient_evidence", "rejected", "cancelled"),
    "awaiting_policy_release": ("awaiting_verification", "insufficient_evidence", "rejected", "cancelled"),
    "awaiting_verification": ("verified", "insufficient_evidence", "rejected", "cancelled"),
    "insufficient_evidence": ("awaiting_verification", "rejected", "cancelled"),
    "verified": (),
    "rejected": (),
    "cancelled": (),
}
TERMINAL_IMPLEMENTATION_STATUSES = ("verified", "rejected", "cancelled")
EVIDENCE_STATUSES = ("incomplete", "complete", "insufficient_evidence")
CODE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,63}$")
NON_BINDING_NOTICE = (
    "实施追踪与效果复验仅记录证据和观察结论；不得自动创建或发布 M31 策略版本，"
    "不得自动修改 M32 建议状态或 M31 策略状态，也不得调整实验流量、预算或宣布胜出。"
)


def actor_of(auth: AuthContext) -> str:
    return str(auth.user_id or auth.api_key_id or "system")


def serialize_implementation(
    row: GrowthExperimentMonitoringGovernanceImplementation,
    *,
    evidence_check: dict[str, Any] | None = None,
    verification_count: int = 0,
) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "recommendation_id": str(row.recommendation_id),
        "implementation_code": row.implementation_code,
        "description": row.description,
        "owner_actor": row.owner_actor,
        "created_by": row.created_by,
        "created_at": iso(row.created_at),
        "policy_id": str(row.policy_id) if row.policy_id else None,
        "before_policy_version_id": str(row.before_policy_version_id) if row.before_policy_version_id else None,
        "before_version": row.before_version,
        "after_policy_version_id": str(row.after_policy_version_id) if row.after_policy_version_id else None,
        "after_version": row.after_version,
        "publish_audit_id": str(row.publish_audit_id) if row.publish_audit_id else None,
        "effective_from": iso(row.effective_from),
        "status": row.status,
        "evidence_status": row.evidence_status,
        "notes": row.notes,
        "payload": row.payload,
        "allowed_transitions": list(IMPLEMENTATION_TRANSITIONS.get(row.status, ())),
        "evidence_check": evidence_check,
        "verification_count": verification_count,
        "non_binding_notice": NON_BINDING_NOTICE,
    }


def serialize_implementation_audit(
    row: GrowthExperimentMonitoringGovernanceImplementationAudit,
) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id),
        "implementation_id": str(row.implementation_id),
        "action": row.action,
        "from_status": row.from_status,
        "to_status": row.to_status,
        "actor": row.actor,
        "note": row.note,
        "payload": row.payload,
        "idempotency_key": row.idempotency_key,
        "created_at": iso(row.created_at),
    }


def _implementation_or_404(
    db: Session,
    auth: AuthContext,
    implementation_id: uuid.UUID,
    *,
    lock: bool = False,
) -> GrowthExperimentMonitoringGovernanceImplementation:
    stmt = select(GrowthExperimentMonitoringGovernanceImplementation).where(
        GrowthExperimentMonitoringGovernanceImplementation.id == implementation_id
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    row = db.scalar(stmt)
    if row is None:
        raise GovernanceError("IMPLEMENTATION_NOT_FOUND", "实施记录不存在", 404)
    require_brand(db, auth, row.brand_id)
    return row


def _existing_audit(
    db: Session,
    *,
    brand_id: uuid.UUID,
    action: str,
    key: str,
    digest: str,
) -> GrowthExperimentMonitoringGovernanceImplementationAudit | None:
    row = db.scalar(
        select(GrowthExperimentMonitoringGovernanceImplementationAudit).where(
            GrowthExperimentMonitoringGovernanceImplementationAudit.brand_id == brand_id,
            GrowthExperimentMonitoringGovernanceImplementationAudit.action == action,
            GrowthExperimentMonitoringGovernanceImplementationAudit.idempotency_key == key,
        )
    )
    if row is None:
        return None
    if (row.payload or {}).get("request_hash") != digest:
        raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409)
    return row


def _append_audit_with_state(
    db: Session,
    *,
    brand_id: uuid.UUID,
    implementation_id: uuid.UUID,
    action: str,
    actor: str,
    note: str,
    payload: dict[str, Any],
    key: str,
    digest: str,
    from_status: str | None = None,
    to_status: str | None = None,
) -> GrowthExperimentMonitoringGovernanceImplementationAudit:
    """状态更新与审计写入共用同一 SAVEPOINT，审计失败时整体回滚。"""
    audit = GrowthExperimentMonitoringGovernanceImplementationAudit(
        brand_id=brand_id,
        implementation_id=implementation_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        actor=actor,
        note=note,
        payload={**payload, "request_hash": digest},
        idempotency_key=key,
    )
    try:
        with db.begin_nested():
            db.add(audit)
            db.flush()
    except IntegrityError as exc:
        orig = getattr(exc, "orig", None)
        if getattr(orig, "pgcode", None) != "23505":
            raise
        raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409) from exc
    return audit


def evaluate_evidence(
    db: Session,
    row: GrowthExperimentMonitoringGovernanceImplementation,
    *,
    publish_audit_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """只读校验 M31 策略版本关联证据，不修改任何 M31 数据。"""
    checks: dict[str, bool] = {}
    missing: list[str] = []
    policy = db.get(GrowthExperimentMonitoringPolicy, row.policy_id) if row.policy_id else None
    checks["policy_exists"] = policy is not None
    if policy is None:
        missing.append("POLICY_NOT_FOUND")
    elif policy.brand_id != row.brand_id:
        checks["policy_brand_match"] = False
        missing.append("CROSS_BRAND_POLICY_VERSION")

    rec = db.get(GrowthExperimentMonitoringGovernanceRecommendation, row.recommendation_id)
    checks["recommendation_brand_match"] = rec is not None and rec.brand_id == row.brand_id
    if not checks["recommendation_brand_match"]:
        missing.append("CROSS_BRAND_RECOMMENDATION")

    before = (
        db.get(GrowthExperimentMonitoringPolicyVersion, row.before_policy_version_id)
        if row.before_policy_version_id
        else None
    )
    after = (
        db.get(GrowthExperimentMonitoringPolicyVersion, row.after_policy_version_id)
        if row.after_policy_version_id
        else None
    )
    checks["before_version_exists"] = before is not None
    checks["after_version_exists"] = after is not None
    if before is None:
        missing.append("BEFORE_POLICY_VERSION_NOT_FOUND")
    if after is None:
        missing.append("AFTER_POLICY_VERSION_NOT_FOUND")
        return {
            "evidence_complete": False,
            "evidence_status": "insufficient_evidence",
            "checks": checks,
            "missing_evidence": missing,
            "policy": None,
            "before_version": None,
            "after_version": None,
            "publish_audit": None,
        }

    checks["before_version_belongs_to_policy"] = bool(
        policy is not None and before.policy_id == policy.id and before.brand_id == row.brand_id
    )
    checks["after_version_belongs_to_policy"] = bool(
        policy is not None and after.policy_id == policy.id and after.brand_id == row.brand_id
    )
    if not checks["before_version_belongs_to_policy"]:
        missing.append("BEFORE_VERSION_CROSS_POLICY_OR_BRAND")
    if not checks["after_version_belongs_to_policy"]:
        missing.append("AFTER_VERSION_CROSS_POLICY_OR_BRAND")

    checks["after_version_published"] = (
        after.status in ("active", "archived")
        and after.review_decision == "approved"
        and after.published_at is not None
        and after.published_by is not None
        and after.effective_from is not None
    )
    if not checks["after_version_published"]:
        missing.append("POLICY_VERSION_NOT_PUBLISHED")

    checks["before_version_traceable"] = (
        before.status in ("active", "archived")
        and before.published_at is not None
        and before.review_decision == "approved"
    )
    if not checks["before_version_traceable"]:
        missing.append("BEFORE_VERSION_NOT_TRACEABLE")

    checks["versions_ordered"] = (
        after.version > before.version and before.strategy_id == after.strategy_id
    )
    if not checks["versions_ordered"]:
        missing.append("INVALID_VERSION_SEQUENCE")

    audit: GrowthExperimentMonitoringPolicyAudit | None = None
    if publish_audit_id is not None:
        audit = db.get(GrowthExperimentMonitoringPolicyAudit, publish_audit_id)
    if audit is None:
        audit = db.scalar(
            select(GrowthExperimentMonitoringPolicyAudit).where(
                GrowthExperimentMonitoringPolicyAudit.brand_id == row.brand_id,
                GrowthExperimentMonitoringPolicyAudit.version_id == after.id,
                GrowthExperimentMonitoringPolicyAudit.action == "publish",
                GrowthExperimentMonitoringPolicyAudit.to_status == "active",
            )
        )
    payload = audit.payload or {} if audit else {}
    checks["publish_audit_exists"] = (
        audit is not None
        and audit.brand_id == row.brand_id
        and audit.version_id == after.id
        and audit.actor == after.published_by
        and payload.get("effective_from") == iso(after.effective_from)
        and payload.get("previous_version_id") == str(before.id)
    )
    if not checks["publish_audit_exists"]:
        missing.append("PUBLISH_AUDIT_MISMATCH")

    checks["effective_from_matches"] = (
        row.effective_from is not None
        and as_utc(row.effective_from) == as_utc(after.effective_from)
    )
    if not checks["effective_from_matches"]:
        missing.append("EFFECTIVE_FROM_MISMATCH")

    complete = all(checks.values())
    return {
        "evidence_complete": complete,
        "evidence_status": "complete" if complete else "insufficient_evidence",
        "checks": checks,
        "missing_evidence": missing,
        "policy": {
            "id": str(policy.id),
            "strategy_id": policy.strategy_id,
            "name": policy.name,
        } if policy else None,
        "before_version": {
            "id": str(before.id),
            "version": before.version,
            "status": before.status,
            "published_at": iso(before.published_at),
        },
        "after_version": {
            "id": str(after.id),
            "version": after.version,
            "status": after.status,
            "published_by": after.published_by,
            "published_at": iso(after.published_at),
            "effective_from": iso(after.effective_from),
        },
        "publish_audit": {
            "id": str(audit.id),
            "action": audit.action,
            "actor": audit.actor,
            "payload": payload,
            "created_at": iso(audit.created_at),
        } if audit else None,
    }


def create_implementation(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    recommendation_id: uuid.UUID,
    implementation_code: str,
    description: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    require_permission(auth, EDIT_PERMISSION, "IMPLEMENTATION_EDIT_FORBIDDEN")
    require_brand(db, auth, brand_id)
    key = require_idempotency_key(idempotency_key)
    code = (implementation_code or "").strip()
    clean_description = (description or "").strip()
    if not CODE_PATTERN.match(code):
        raise GovernanceError("INVALID_IMPLEMENTATION_CODE", "实施记录编号需为 3-64 位字母/数字/下划线/连字符", 400)
    if len(clean_description) < 2 or len(clean_description) > 2000:
        raise GovernanceError("INVALID_IMPLEMENTATION_DESCRIPTION", "实施说明需为 2-2000 字", 400)
    actor = actor_of(auth)
    digest = payload_hash(
        {
            "brand_id": str(brand_id),
            "recommendation_id": str(recommendation_id),
            "implementation_code": code,
            "description": clean_description,
            "owner_actor": actor,
        }
    )
    existing = db.scalar(
        select(GrowthExperimentMonitoringGovernanceImplementation).where(
            GrowthExperimentMonitoringGovernanceImplementation.brand_id == brand_id,
            GrowthExperimentMonitoringGovernanceImplementation.idempotency_key == key,
        )
    )
    if existing is not None:
        if (existing.payload or {}).get("request_hash") != digest:
            raise GovernanceError("IDEMPOTENCY_CONFLICT", "幂等键已被不同参数使用", 409)
        return {**serialize_implementation(existing), "idempotent_replay": True}

    rec = db.get(GrowthExperimentMonitoringGovernanceRecommendation, recommendation_id)
    if rec is None:
        raise GovernanceError("RECOMMENDATION_NOT_FOUND", "治理建议不存在", 404)
    require_brand(db, auth, rec.brand_id)
    if rec.status != "accepted":
        raise GovernanceError(
            "RECOMMENDATION_NOT_ACCEPTED",
            "只有已接受（accepted）的 M32 治理建议允许创建实施记录",
            400,
        )

    row = GrowthExperimentMonitoringGovernanceImplementation(
        brand_id=brand_id,
        recommendation_id=recommendation_id,
        implementation_code=code,
        description=clean_description,
        owner_actor=actor,
        created_by=actor,
        status="planned",
        evidence_status="incomplete",
        notes="",
        payload={"request_hash": digest, "recommendation_status": rec.status},
        idempotency_key=key,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError as exc:
        replay = db.scalar(
            select(GrowthExperimentMonitoringGovernanceImplementation).where(
                GrowthExperimentMonitoringGovernanceImplementation.brand_id == brand_id,
                GrowthExperimentMonitoringGovernanceImplementation.idempotency_key == key,
            )
        )
        if replay is not None and (replay.payload or {}).get("request_hash") == digest:
            return {**serialize_implementation(replay), "idempotent_replay": True}
        raise GovernanceError("IMPLEMENTATION_CODE_CONFLICT", "实施记录编号或幂等键冲突", 409) from exc
    _append_audit_with_state(
        db,
        brand_id=brand_id,
        implementation_id=row.id,
        action="create",
        actor=actor,
        note="基于已接受建议创建实施记录",
        payload={"recommendation_id": str(recommendation_id), "implementation_code": code},
        key=key,
        digest=digest,
        from_status=None,
        to_status="planned",
    )
    return {**serialize_implementation(row), "idempotent_replay": False}


def link_policy_version(
    db: Session,
    auth: AuthContext,
    *,
    implementation_id: uuid.UUID,
    policy_id: uuid.UUID,
    before_policy_version_id: uuid.UUID,
    after_policy_version_id: uuid.UUID,
    publish_audit_id: uuid.UUID | None = None,
    effective_from: datetime | None = None,
    note: str = "",
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    require_permission(auth, EDIT_PERMISSION, "IMPLEMENTATION_EDIT_FORBIDDEN")
    key = require_idempotency_key(idempotency_key)
    clean_note = (note or "").strip()
    actor = actor_of(auth)
    row = _implementation_or_404(db, auth, implementation_id, lock=True)
    digest = payload_hash(
        {
            "implementation_id": str(implementation_id),
            "policy_id": str(policy_id),
            "before_policy_version_id": str(before_policy_version_id),
            "after_policy_version_id": str(after_policy_version_id),
            "publish_audit_id": str(publish_audit_id) if publish_audit_id else None,
            "effective_from": iso(as_utc(effective_from)),
            "note": clean_note,
        }
    )
    existing = _existing_audit(db, brand_id=row.brand_id, action="policy_link", key=key, digest=digest)
    if existing is not None:
        return {
            **serialize_implementation(row, evidence_check=evaluate_evidence(db, row)),
            "audit": serialize_implementation_audit(existing),
            "idempotent_replay": True,
        }
    if row.status != "planned" or row.after_policy_version_id is not None:
        raise GovernanceError(
            "IMPLEMENTATION_LINK_NOT_ALLOWED",
            "仅 planned 且未绑定策略版本的实施记录可以关联新版本；如需重试请新建实施记录",
            400,
        )
    from types import SimpleNamespace

    after_version_row = db.get(GrowthExperimentMonitoringPolicyVersion, after_policy_version_id)
    candidate = SimpleNamespace(
        brand_id=row.brand_id,
        recommendation_id=row.recommendation_id,
        policy_id=policy_id,
        before_policy_version_id=before_policy_version_id,
        after_policy_version_id=after_policy_version_id,
        effective_from=as_utc(effective_from) or as_utc(after_version_row.effective_from) if after_version_row else None,
    )
    check = evaluate_evidence(db, candidate, publish_audit_id=publish_audit_id)  # type: ignore[arg-type]
    if not check["evidence_complete"]:
        db.expire(row)
        raise GovernanceError(
            check["missing_evidence"][0] or "INVALID_POLICY_EVIDENCE",
            "M31 策略版本关联校验失败：" + ", ".join(check["missing_evidence"]),
            400,
        )
    provided_effective = as_utc(effective_from)
    actual_effective = datetime.fromisoformat(check["after_version"]["effective_from"])
    if provided_effective is not None and provided_effective != actual_effective:
        raise GovernanceError("EFFECTIVE_FROM_MISMATCH", "策略生效时间与 M31 发布版本不一致", 400)
    row.policy_id = policy_id
    row.before_policy_version_id = before_policy_version_id
    row.after_policy_version_id = after_policy_version_id
    row.before_version = check["before_version"]["version"]
    row.after_version = check["after_version"]["version"]
    row.publish_audit_id = uuid.UUID(check["publish_audit"]["id"])
    row.effective_from = actual_effective
    from_status = row.status
    row.status = "awaiting_policy_release"
    row.evidence_status = "complete"
    audit = _append_audit_with_state(
        db,
        brand_id=row.brand_id,
        implementation_id=row.id,
        action="policy_link",
        actor=actor,
        note=clean_note or "关联 M31 正常审批发布的策略版本",
        payload={
            "policy_id": str(policy_id),
            "before_policy_version_id": str(before_policy_version_id),
            "after_policy_version_id": str(after_policy_version_id),
            "publish_audit_id": row.publish_audit_id and str(row.publish_audit_id),
            "effective_from": iso(row.effective_from),
        },
        key=key,
        digest=digest,
        from_status=from_status,
        to_status=row.status,
    )
    return {
        **serialize_implementation(row, evidence_check=check),
        "audit": serialize_implementation_audit(audit),
        "idempotent_replay": False,
    }


def transition_status(
    db: Session,
    auth: AuthContext,
    *,
    implementation_id: uuid.UUID,
    status: str,
    note: str,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    require_permission(auth, EDIT_PERMISSION, "IMPLEMENTATION_EDIT_FORBIDDEN")
    key = require_idempotency_key(idempotency_key)
    clean_note = (note or "").strip()
    if len(clean_note) < 2 or len(clean_note) > 2000:
        raise GovernanceError("TRANSITION_NOTE_REQUIRED", "状态变更说明需为 2-2000 字", 400)
    actor = actor_of(auth)
    row = _implementation_or_404(db, auth, implementation_id, lock=True)
    digest = payload_hash(
        {"implementation_id": str(implementation_id), "status": status, "note": clean_note}
    )
    existing = _existing_audit(db, brand_id=row.brand_id, action="status_transition", key=key, digest=digest)
    if existing is not None:
        return {
            **serialize_implementation(row, evidence_check=evaluate_evidence(db, row)),
            "audit": serialize_implementation_audit(existing),
            "idempotent_replay": True,
        }
    if status not in IMPLEMENTATION_TRANSITIONS.get(row.status, ()):
        raise GovernanceError(
            "INVALID_IMPLEMENTATION_TRANSITION",
            f"不允许从 {row.status} 流转到 {status}",
            400,
        )
    if status == "awaiting_verification" and (
        row.evidence_status != "complete" or row.effective_from is None
    ):
        raise GovernanceError(
            "IMPLEMENTATION_EVIDENCE_INCOMPLETE",
            "证据不完整时不能进入待复验状态",
            400,
        )
    if status == "verified":
        confirmed = db.scalar(
            select(GrowthExperimentMonitoringGovernanceVerificationReview.id)
            .join(
                GrowthExperimentMonitoringGovernanceVerification,
                GrowthExperimentMonitoringGovernanceVerification.id
                == GrowthExperimentMonitoringGovernanceVerificationReview.verification_id,
            )
            .where(
                GrowthExperimentMonitoringGovernanceVerification.brand_id == row.brand_id,
                GrowthExperimentMonitoringGovernanceVerification.implementation_id == row.id,
                GrowthExperimentMonitoringGovernanceVerificationReview.to_human_review_status == "confirmed",
            )
            .limit(1)
        )
        if confirmed is None:
            raise GovernanceError(
                "HUMAN_REVIEW_REQUIRED",
                "必须存在人工复核确认的复验结论才能标记实施记录为 verified",
                400,
            )
    from_status = row.status
    row.status = status
    audit = _append_audit_with_state(
        db,
        brand_id=row.brand_id,
        implementation_id=row.id,
        action="status_transition",
        actor=actor,
        note=clean_note,
        payload={"from_status": from_status, "to_status": status},
        key=key,
        digest=digest,
        from_status=from_status,
        to_status=status,
    )
    return {
        **serialize_implementation(row, evidence_check=evaluate_evidence(db, row)),
        "audit": serialize_implementation_audit(audit),
        "idempotent_replay": False,
    }


def correct_implementation(
    db: Session,
    auth: AuthContext,
    *,
    implementation_id: uuid.UUID,
    note: str,
    evidence_status: str | None = None,
    status: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """证据更正必须新增审计事件，历史证据字段与既有审计不可覆盖。"""
    require_permission(auth, EDIT_PERMISSION, "IMPLEMENTATION_EDIT_FORBIDDEN")
    key = require_idempotency_key(idempotency_key)
    clean_note = (note or "").strip()
    if len(clean_note) < 2 or len(clean_note) > 2000:
        raise GovernanceError("CORRECTION_NOTE_REQUIRED", "更正说明需为 2-2000 字", 400)
    if evidence_status is not None and evidence_status not in EVIDENCE_STATUSES:
        raise GovernanceError("INVALID_EVIDENCE_STATUS", "证据完整性状态无效", 400)
    actor = actor_of(auth)
    row = _implementation_or_404(db, auth, implementation_id, lock=True)
    digest = payload_hash(
        {
            "implementation_id": str(implementation_id),
            "note": clean_note,
            "evidence_status": evidence_status,
            "status": status,
        }
    )
    existing = _existing_audit(db, brand_id=row.brand_id, action="correction", key=key, digest=digest)
    if existing is not None:
        return {
            **serialize_implementation(row, evidence_check=evaluate_evidence(db, row)),
            "audit": serialize_implementation_audit(existing),
            "idempotent_replay": True,
        }
    from_status = row.status
    old_evidence_status = row.evidence_status
    if status is not None:
        if status not in IMPLEMENTATION_TRANSITIONS.get(from_status, ()) and status != from_status:
            raise GovernanceError(
                "INVALID_IMPLEMENTATION_TRANSITION",
                f"不允许从 {from_status} 流转到 {status}",
                400,
            )
        row.status = status
    if evidence_status is not None:
        row.evidence_status = evidence_status
    row.notes = (row.notes + "\n" if row.notes else "") + clean_note
    audit = _append_audit_with_state(
        db,
        brand_id=row.brand_id,
        implementation_id=row.id,
        action="correction",
        actor=actor,
        note=clean_note,
        payload={
            "from_status": from_status,
            "to_status": row.status,
            "from_evidence_status": old_evidence_status,
            "to_evidence_status": row.evidence_status,
        },
        key=key,
        digest=digest,
        from_status=from_status,
        to_status=row.status,
    )
    return {
        **serialize_implementation(row, evidence_check=evaluate_evidence(db, row)),
        "audit": serialize_implementation_audit(audit),
        "idempotent_replay": False,
    }


def list_implementations(
    db: Session,
    auth: AuthContext,
    *,
    brand_id: uuid.UUID,
    status: str | None = None,
    recommendation_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    require_permission(auth, VIEW_PERMISSION, "IMPLEMENTATION_VIEW_FORBIDDEN")
    require_brand(db, auth, brand_id)
    if page < 1 or page_size < 1 or page_size > 100:
        raise GovernanceError("INVALID_PAGINATION", "分页参数无效", 400)
    stmt = select(GrowthExperimentMonitoringGovernanceImplementation).where(
        GrowthExperimentMonitoringGovernanceImplementation.brand_id == brand_id
    )
    if status:
        stmt = stmt.where(GrowthExperimentMonitoringGovernanceImplementation.status == status)
    if recommendation_id:
        stmt = stmt.where(
            GrowthExperimentMonitoringGovernanceImplementation.recommendation_id == recommendation_id
        )
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = list(
        db.scalars(
            stmt.order_by(
                GrowthExperimentMonitoringGovernanceImplementation.created_at.desc(),
                GrowthExperimentMonitoringGovernanceImplementation.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    return {
        "items": [serialize_implementation(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "non_binding_notice": NON_BINDING_NOTICE,
    }


def get_implementation_detail(
    db: Session, auth: AuthContext, implementation_id: uuid.UUID
) -> dict[str, Any]:
    require_permission(auth, VIEW_PERMISSION, "IMPLEMENTATION_VIEW_FORBIDDEN")
    row = _implementation_or_404(db, auth, implementation_id)
    audits = list(
        db.scalars(
            select(GrowthExperimentMonitoringGovernanceImplementationAudit)
            .where(
                GrowthExperimentMonitoringGovernanceImplementationAudit.implementation_id == row.id,
                GrowthExperimentMonitoringGovernanceImplementationAudit.brand_id == row.brand_id,
            )
            .order_by(
                GrowthExperimentMonitoringGovernanceImplementationAudit.created_at,
                GrowthExperimentMonitoringGovernanceImplementationAudit.id,
            )
        ).all()
    )
    verifications = list(
        db.scalars(
            select(GrowthExperimentMonitoringGovernanceVerification)
            .where(
                GrowthExperimentMonitoringGovernanceVerification.implementation_id == row.id,
                GrowthExperimentMonitoringGovernanceVerification.brand_id == row.brand_id,
            )
            .order_by(
                GrowthExperimentMonitoringGovernanceVerification.executed_at,
                GrowthExperimentMonitoringGovernanceVerification.id,
            )
        ).all()
    )
    from app.growth_experiment_monitoring.implementation_verification import (
        serialize_verification,
    )

    return {
        **serialize_implementation(
            row,
            evidence_check=evaluate_evidence(db, row),
            verification_count=len(verifications),
        ),
        "audit_history": [serialize_implementation_audit(a) for a in audits],
        "verification_history": [serialize_verification(v, db=db) for v in verifications],
    }


def get_implementation_history(
    db: Session, auth: AuthContext, implementation_id: uuid.UUID
) -> dict[str, Any]:
    detail = get_implementation_detail(db, auth, implementation_id)
    return {
        "implementation_id": detail["id"],
        "brand_id": detail["brand_id"],
        "status": detail["status"],
        "evidence_status": detail["evidence_status"],
        "audit_history": detail["audit_history"],
        "verification_history": detail["verification_history"],
    }
