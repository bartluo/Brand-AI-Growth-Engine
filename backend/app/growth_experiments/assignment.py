"""P4-M28 实验流量分配：稳定准入 + 稳定哈希分组 + 幂等记录。

设计边界：
- 准入依据 = sha256(实验盐值 | admission | visitor_id) 映射到 [0,1)，与请求次数、时间无关，可复现；
- 分组依据 = sha256(实验盐值 | variant | visitor_id) 取模权重，与请求次数、时间无关，可复现；
- 准入与分组使用**不同哈希域**（P4-M28-R2-1）：两者不再共享同一个哈希值，
  避免低 traffic_fraction 下"被准入的访客"在变体之间出现系统性偏差；
- 只有进入 traffic_fraction 范围的访客才分配变体；未进入的访客返回 excluded，不创建记录；
- 同一访客在同一实验中重复请求必须得到相同结果（准入与变体），并发下依赖唯一约束稳定；
- 不同实验使用不同盐值，准入与分组均独立，避免互相污染；
- 已存在历史分配的访客优先幂等返回，调整 traffic_fraction 或算法升级不改变既有访客实验组；
- 变体只能由服务端稳定分组决定，正式分配路径不接受调用方指定变体（P4-M28-R2-2）；
- 实验暂停、结束或取消后不再分配新流量。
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

# 哈希域前缀：准入与分组必须落在互不相关的域，避免同一哈希值同时决定两件事。
ADMISSION_DOMAIN = "admission"
VARIANT_DOMAIN = "variant"


class ExperimentError(AppError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _actor(auth: AuthContext) -> str:
    return str(auth.user_id or auth.api_key_id or "system")


def _digest(salt: str, domain: str, visitor_id: str) -> bytes:
    """域分隔的稳定哈希：同一 (salt, domain, visitor_id) 永远相同。"""
    return hashlib.sha256(f"{salt}|{domain}|{visitor_id}".encode("utf-8")).digest()


def assignment_key(salt: str, visitor_id: str) -> str:
    """稳定分组指纹：同一 (salt, visitor_id) 永远相同，不同实验盐值不同则分组独立。"""
    return hashlib.sha256(f"{salt}|{visitor_id}".encode("utf-8")).hexdigest()[:32]


def traffic_admitted(salt: str, visitor_id: str, traffic_fraction: float | None) -> bool:
    """稳定流量准入判断：把盐值+访客的确定性指纹映射到 [0,1)，与请求时间/次数无关。

    - 使用 ADMISSION_DOMAIN 独立哈希域，与变体分组哈希互不相关；
    - 同一 (salt, visitor_id) 永远得到相同准入结果，可复现；
    - 不同实验盐值不同，准入相互独立，互不污染；
    - traffic_fraction 为 None 时视为全量（1.0），与历史行为向后兼容；
    - 不使用请求时间或随机数，并发/重复请求结果一致。
    """
    fraction = 1.0 if traffic_fraction is None else float(traffic_fraction)
    if fraction >= 1.0:
        return True
    if fraction <= 0.0:
        return False
    digest = _digest(salt, ADMISSION_DOMAIN, visitor_id)
    bucket = int.from_bytes(digest[:8], "big") / float(1 << 64)
    return bucket < fraction


def pick_variant(variants: list[GrowthExperimentVariant], salt: str, visitor_id: str) -> GrowthExperimentVariant:
    """按权重做确定性分桶；权重总和必须大于 0（服务端已在写入时校验）。

    使用 VARIANT_DOMAIN 独立哈希域，与准入哈希互不相关；
    变体选择只由 (实验盐值, visitor_id, 权重) 决定，不接受调用方指定。
    """
    total = sum(variant.traffic_weight for variant in variants)
    digest = _digest(salt, VARIANT_DOMAIN, visitor_id)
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
    session_id: str | None = None,
    source: str = "sdk",
    now: datetime | None = None,
) -> dict:
    """分配一个访客到实验变体；幂等返回既有分配，并发下同样稳定。

    变体只能由服务端 pick_variant() 决定（P4-M28-R2-2）：
    正式分配路径不接受调用方指定 variant_id，避免绕过分组算法污染 A/B 统计。

    返回三种明确结果（通过 status 区分）：
    - "assigned":  进入实验流量并完成变体分配（首次 created=True，幂等 created=False）；
    - "excluded":  未进入实验流量（traffic_fraction 之外），不创建任何分配记录。
    """
    moment = now or _now()
    experiment = _experiment_or_404(db, experiment_id)
    if not auth.can_access_brand(experiment.brand_id):
        raise ExperimentError(code="BRAND_FORBIDDEN", message="无权访问该品牌的实验", status_code=403)
    _ensure_runnable(experiment)

    # 幂等优先：已有历史分配先返回，保证调整 traffic_fraction 不会改变既有访客的实验组，
    # 也不会把已分配的访客重新排除出实验。
    existing = db.scalar(
        select(GrowthExperimentAssignment).where(
            GrowthExperimentAssignment.experiment_id == experiment.id,
            GrowthExperimentAssignment.visitor_id == visitor_id,
        )
    )
    if existing is not None:
        variant = _variant_or_404(db, experiment, existing.variant_id)
        return _serialize(existing, variant.name, first=False)

    # 稳定流量准入：未进入实验流量的访客不分配变体，也不创建记录。
    # 判定只依赖 (实验盐值, visitor_id) 的准入哈希域，与请求时间/次数无关，可复现且实验间独立。
    if not traffic_admitted(experiment.salt, visitor_id, experiment.traffic_fraction):
        return _serialize_excluded(experiment, visitor_id)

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


def _serialize_excluded(experiment: GrowthExperiment, visitor_id: str) -> dict:
    """未进入实验流量的访客：明确返回 excluded，不创建分配记录。"""
    return {
        "id": None,
        "experiment_id": str(experiment.id),
        "variant_id": None,
        "variant_name": None,
        "visitor_id": visitor_id,
        "session_id": None,
        "assignment_key": None,
        "source": None,
        "status": "excluded",
        "reason": "not_in_experiment",
        "assigned_at": None,
        "created": False,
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
