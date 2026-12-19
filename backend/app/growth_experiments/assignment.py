"""P4-M28 实验流量分配：稳定哈希分组 + 幂等记录。

设计边界：
- 分组依据 = sha256(实验盐值 | visitor_id)，与请求次数、时间无关，可复现；
- 同一访客在同一实验中重复请求必须得到相同变体（唯一约束 + 幂等返回）；
- 不同实验使用不同盐值，实验之间独立分组，避免互相污染；
- 实验暂停、结束或取消后不再分配新流量；
- 并发请求依赖 (experiment_id, visitor_id) 唯一约束，冲突时返回既有记录。
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.core.exceptions import AppError
from app.models import (
    GrowthExperiment,
    GrowthExperimentAssignment,
    GrowthExperimentVariant,
)

RUNNABLE_STATUSES = ("running",)


class ExperimentError(AppError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _actor(auth: AuthContext) -> str:
    return str(auth.user_id or auth.api_key_id or "system")


def assignment_key(salt: str, visitor_id: str) -> str:
    """稳定分组指纹：同一 (salt, visitor_id) 永远相同，不同实验盐值不同则分组独立。"""
    digest = hashlib.sha256(f"{salt}|{visitor_id}".encode("utf-8")).hexdigest()
    return digest[:32]


def pick_variant(variants: list[GrowthExperimentVariant], salt: str, visitor_id: str) -> GrowthExperimentVariant:
    """按权重做确定性分桶；权重总和必须大于 0（服务端已在写入时校验）。"""
    total = sum(variant.traffic_weight for variant in variants)
    digest = hashlib.sha256(f"{salt}|{visitor_id}".encode("utf-8")).digest()
    bucket = int.from_bytes(digest[:8], "big") % total
    running = 0
    for variant in variants:
        running += variant.traffic_weight
        if bucket < running:
            return variant
    return variants[-1]


def _experiment_or_404(db: Session, experiment_id: uuid.UUID) -> GrowthExperiment:
    experiment = db.scalar(
        select(GrowthExperiment).where(GrowthExperiment.id == experiment_id)
    )
    if experiment is None:
        raise ExperimentError(code="EXPERIMENT_NOT_FOUND", message="实验不存在", status_code=404)
    return experiment


def _variant_or_404(db: Session, experiment: GrowthExperiment, variant_id: uuid.UUID) -> GrowthExperimentVariant:
    variant = db.scalar(
        select(GrowthExperimentVariant).where(
            GrowthExperimentVariant.id == variant_id,
            GrowthExperimentVariant.experiment_id == experiment.id,
            GrowthExperimentVariant.brand_id == experiment.brand_id,
        )
    )
    if variant is None:
        raise ExperimentError(code="VARIANT_NOT_FOUND", message="变体不存在或不属于该实验", status_code=404)
    return variant


def _ensure_runnable(experiment: GrowthExperiment) -> None:
    if experiment.status not in RUNNABLE_STATUSES:
        raise ExperimentError(
            code="EXPERIMENT_NOT_RUNNING",
            message=f"只有运行中的实验可以分配新流量（当前状态：{experiment.status}）",
            status_code=409,
        )


def assign_visitor(
    db: Session,
    auth: AuthContext,
    *,
    experiment_id: uuid.UUID,
    visitor_id: str,
    variant_id: uuid.UUID | None = None,
    session_id: str | None = None,
    source: str = "sdk",
    now: datetime | None = None,
) -> dict:
    """分配一个访客到实验变体；幂等返回既有分配，并发下同样稳定。"""
    moment = now or _now()
    experiment = _experiment_or_404(db, experiment_id)
    if not auth.can_access_brand(experiment.brand_id):
        raise ExperimentError(code="BRAND_FORBIDDEN", message="无权访问该品牌的实验", status_code=403)
    _ensure_runnable(experiment)

    variants = list(
        db.scalars(
            select(GrowthExperimentVariant)
            .where(
                GrowthExperimentVariant.experiment_id == experiment.id,
                GrowthExperimentVariant.brand_id == experiment.brand_id,
            )
            .order_by(GrowthExperimentVariant.created_at)
        ).all()
    )
    if not variants:
        raise ExperimentError(code="NO_VARIANTS", message="实验尚未配置变体，无法分配流量", status_code=409)
    total_weight = sum(variant.traffic_weight for variant in variants)
    if total_weight <= 0:
        raise ExperimentError(code="INVALID_TRAFFIC_WEIGHTS", message="变体流量权重总和必须大于 0", status_code=409)

    if variant_id is not None:
        variant = _variant_or_404(db, experiment, variant_id)
    else:
        variant = pick_variant(variants, experiment.salt, visitor_id)

    key = assignment_key(experiment.salt, visitor_id)
    row = GrowthExperimentAssignment(
        experiment_id=experiment.id,
        variant_id=variant.id,
        brand_id=experiment.brand_id,
        visitor_id=visitor_id,
        session_id=session_id,
        assignment_key=key,
        source=source,
        assigned_at=moment,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        # 幂等：已存在的分配返回既有记录，保证并发下同一访客只得到一个变体
        existing = db.scalar(
            select(GrowthExperimentAssignment).where(
                GrowthExperimentAssignment.experiment_id == experiment.id,
                GrowthExperimentAssignment.visitor_id == visitor_id,
            )
        )
        if existing is None:
            raise
        variant = _variant_or_404(db, experiment, existing.variant_id)
        return _serialize(existing, variant.name, first=False)

    variant = _variant_or_404(db, experiment, variant.id)
    db.commit()
    return _serialize(row, variant.name, first=True)


def _serialize(row: GrowthExperimentAssignment, variant_name: str, *, first: bool) -> dict:
    return {
        "id": str(row.id),
        "experiment_id": str(row.experiment_id),
        "variant_id": str(row.variant_id),
        "variant_name": variant_name,
        "visitor_id": row.visitor_id,
        "session_id": row.session_id,
        "assignment_key": row.assignment_key,
        "source": row.source,
        "status": "assigned",
        "assigned_at": row.assigned_at.isoformat() if row.assigned_at else None,
        "created": first,
    }


def list_assignments(
    db: Session, auth: AuthContext, *, experiment_id: uuid.UUID, page: int = 1, page_size: int = 100
) -> dict:
    experiment = _experiment_or_404(db, experiment_id)
    if not auth.can_access_brand(experiment.brand_id):
        raise ExperimentError(code="BRAND_FORBIDDEN", message="无权访问该品牌的实验", status_code=403)
    total = db.scalar(
        select(func.count())
        .select_from(GrowthExperimentAssignment)
        .where(GrowthExperimentAssignment.experiment_id == experiment.id)
    ) or 0
    rows = list(
        db.scalars(
            select(GrowthExperimentAssignment)
            .where(GrowthExperimentAssignment.experiment_id == experiment.id)
            .order_by(GrowthExperimentAssignment.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    )
    variant_names = {
        row.id: row.name
        for row in db.scalars(
            select(GrowthExperimentVariant).where(GrowthExperimentVariant.experiment_id == experiment.id)
        ).all()
    }
    return {
        "items": [_serialize(row, variant_names.get(row.variant_id, ""), first=False) for row in rows],
        "total": total or 0,
        "page": page,
        "page_size": page_size,
    }
