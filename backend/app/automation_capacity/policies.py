"""容量策略管理：CRUD、参数校验、版本历史、审计与历史恢复。

策略以 (scope, scope_key, version) 唯一约束追加新版本；启用/停用与恢复历史
同样生成新版本，历史版本永不原地修改。非法配置被拒绝，避免系统失去执行能力。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.capacity_governance import (
    EVENT_POLICY_CHANGED,
    POLICY_SCOPES,
    SCOPE_BRAND,
    SCOPE_GLOBAL,
    SCOPE_QUEUE,
    SCOPE_WORKER,
    AutomationCapacityEvent,
    AutomationCapacityPolicy,
)


class CapacityPolicyError(ValueError):
    """策略参数非法或版本不存在。"""


DEFAULT_GLOBAL_CONFIG: dict[str, Any] = {
    "max_concurrency": 100,
    "max_queue_length": 500,
    "high_watermark": 0.7,
    "low_watermark": 0.4,
    "max_enqueue_rate_per_minute": 200,
    "max_retry_ratio": 0.3,
    "recover_streak": 3,
    "allow_delay": True,
}

DEFAULT_BRAND_CONFIG: dict[str, Any] = {
    "max_concurrency": 10,
    "max_pending": 50,
    "max_enqueue_rate_per_minute": 30,
    "priority": 100,
    "max_retry_ratio": 0.3,
}

DEFAULT_QUEUE_CONFIG: dict[str, Any] = {
    "max_queue_length": 500,
    "high_watermark": 0.7,
    "low_watermark": 0.4,
    "max_enqueue_rate_per_minute": 200,
}

DEFAULT_WORKER_CONFIG: dict[str, Any] = {
    "max_concurrency": 8,
}

_DEFAULT_CONFIGS: dict[str, dict[str, Any]] = {
    SCOPE_GLOBAL: DEFAULT_GLOBAL_CONFIG,
    SCOPE_BRAND: DEFAULT_BRAND_CONFIG,
    SCOPE_QUEUE: DEFAULT_QUEUE_CONFIG,
    SCOPE_WORKER: DEFAULT_WORKER_CONFIG,
}

_NUMERIC_BOUNDS: dict[str, tuple[float, float]] = {
    "max_concurrency": (1, 100000),
    "max_queue_length": (1, 1000000),
    "max_pending": (1, 1000000),
    "max_enqueue_rate_per_minute": (1, 1000000),
    "priority": (0, 1000000),
    "max_retry_ratio": (0.0, 1.0),
    "high_watermark": (0.01, 1.0),
    "low_watermark": (0.0, 1.0),
    "recover_streak": (1, 100),
}


@dataclass(frozen=True)
class EffectivePolicy:
    """解析后的有效策略（已合并默认值与覆盖项）。"""

    scope: str
    scope_key: str
    version: int
    config: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str, default: Any = None) -> Any:
        return self.config.get(key, default)


def global_scope_key() -> str:
    return SCOPE_GLOBAL


def brand_scope_key(brand_id: uuid.UUID) -> str:
    return str(brand_id)


def queue_scope_key(queue_name: str) -> str:
    return f"queue:{queue_name}"


def worker_scope_key(instance_id: str) -> str:
    return f"worker:{instance_id}"


def validate_config(scope: str, config: dict[str, Any]) -> dict[str, Any]:
    """校验策略参数并返回规范化副本；拒绝会导致系统失去执行能力的配置。"""
    if scope not in POLICY_SCOPES:
        raise CapacityPolicyError(f"未知策略作用域: {scope}")
    if not isinstance(config, dict):
        raise CapacityPolicyError("策略配置必须是对象")

    clean: dict[str, Any] = {}
    for key, value in config.items():
        if key in _NUMERIC_BOUNDS:
            low, high = _NUMERIC_BOUNDS[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise CapacityPolicyError(f"策略参数 {key} 必须是数值")
            if not (low <= value <= high):
                raise CapacityPolicyError(f"策略参数 {key} 必须在 [{low}, {high}] 范围内")
            clean[key] = value
        elif key == "allow_delay":
            if not isinstance(value, bool):
                raise CapacityPolicyError("策略参数 allow_delay 必须是布尔值")
            clean[key] = value
        else:
            raise CapacityPolicyError(f"不支持的策略参数: {key}")

    merged = {**_DEFAULT_CONFIGS[scope], **clean}
    low = float(merged.get("low_watermark", 0.0))
    high = float(merged.get("high_watermark", 1.0))
    if low >= high:
        raise CapacityPolicyError("低水位必须小于高水位")
    # 防止非法配置令系统彻底失去执行能力
    if int(merged.get("max_concurrency", 1)) < 1:
        raise CapacityPolicyError("并发上限必须至少为 1")
    return merged


def _max_version(db: Session, scope: str, scope_key: str) -> int:
    value = db.scalar(
        select(func.max(AutomationCapacityPolicy.version)).where(
            AutomationCapacityPolicy.scope == scope,
            AutomationCapacityPolicy.scope_key == scope_key,
        )
    )
    return int(value or 0)


def _resolve_current(db: Session, policy_id: uuid.UUID) -> AutomationCapacityPolicy:
    """按策略作用域定位最新版本，允许调用方传入历史版本 ID。"""
    row = db.get(AutomationCapacityPolicy, policy_id)
    if row is None:
        raise CapacityPolicyError("策略不存在")
    current = db.scalar(
        select(AutomationCapacityPolicy)
        .where(
            AutomationCapacityPolicy.scope == row.scope,
            AutomationCapacityPolicy.scope_key == row.scope_key,
        )
        .order_by(AutomationCapacityPolicy.version.desc())
        .limit(1)
    )
    return current or row


def _latest(db: Session, scope: str, scope_key: str, *, enabled_only: bool = False) -> AutomationCapacityPolicy | None:
    stmt = select(AutomationCapacityPolicy).where(
        AutomationCapacityPolicy.scope == scope,
        AutomationCapacityPolicy.scope_key == scope_key,
    )
    # 只认最新版本；若最新版本已停用，则不使用旧版本的配置。
    row = db.scalar(stmt.order_by(AutomationCapacityPolicy.version.desc()).limit(1))
    if enabled_only and (row is None or not row.enabled):
        return None
    return row


def _audit(
    db: Session,
    *,
    action: str,
    scope: str,
    scope_key: str,
    brand_id: uuid.UUID | None,
    actor: str,
    details: dict[str, Any],
) -> None:
    db.add(
        AutomationCapacityEvent(
            event_type=EVENT_POLICY_CHANGED,
            brand_id=brand_id,
            scope=scope,
            scope_key=scope_key,
            reason=action,
            details={**details, "actor": actor},
        )
    )


def create_policy(
    db: Session,
    *,
    scope: str,
    scope_key: str,
    name: str,
    config: dict[str, Any],
    actor: str,
    brand_id: uuid.UUID | None = None,
) -> AutomationCapacityPolicy:
    """创建新策略的首个版本。作用域+scope_key 已存在时抛错，避免误覆盖。"""
    clean = validate_config(scope, config)
    if _latest(db, scope, scope_key) is not None:
        raise CapacityPolicyError("该作用域已存在策略，请使用 update_policy 追加版本")
    version = _max_version(db, scope, scope_key) + 1
    row = AutomationCapacityPolicy(
        id=uuid.uuid4(),
        brand_id=brand_id,
        scope=scope,
        scope_key=scope_key,
        name=name,
        config=clean,
        version=version,
        enabled=True,
        created_by=actor,
    )
    db.add(row)
    _audit(db, action="created", scope=scope, scope_key=scope_key, brand_id=brand_id, actor=actor,
           details={"version": version, "config": clean})
    db.commit()
    db.refresh(row)
    return row


def update_policy(
    db: Session,
    *,
    policy_id: uuid.UUID,
    config: dict[str, Any],
    actor: str,
    name: str | None = None,
) -> AutomationCapacityPolicy:
    """追加新版本；不修改任何历史版本。"""
    current = _resolve_current(db, policy_id)
    clean = validate_config(current.scope, config)
    version = _max_version(db, current.scope, current.scope_key) + 1
    row = AutomationCapacityPolicy(
        id=uuid.uuid4(),
        brand_id=current.brand_id,
        scope=current.scope,
        scope_key=current.scope_key,
        name=name or current.name,
        config=clean,
        version=version,
        enabled=current.enabled,
        created_by=actor,
    )
    db.add(row)
    _audit(db, action="updated", scope=current.scope, scope_key=current.scope_key,
           brand_id=current.brand_id, actor=actor,
           details={"version": version, "previous_version": current.version, "config": clean})
    db.commit()
    db.refresh(row)
    return row


def set_enabled(db: Session, *, policy_id: uuid.UUID, enabled: bool, actor: str) -> AutomationCapacityPolicy:
    current = _resolve_current(db, policy_id)
    if current.enabled == enabled:
        return current
    version = _max_version(db, current.scope, current.scope_key) + 1
    row = AutomationCapacityPolicy(
        id=uuid.uuid4(),
        brand_id=current.brand_id,
        scope=current.scope,
        scope_key=current.scope_key,
        name=current.name,
        config=dict(current.config),
        version=version,
        enabled=enabled,
        created_by=actor,
    )
    db.add(row)
    _audit(db, action="enabled" if enabled else "disabled", scope=current.scope,
           scope_key=current.scope_key, brand_id=current.brand_id, actor=actor,
           details={"version": version, "previous_version": current.version})
    db.commit()
    db.refresh(row)
    return row


def restore_version(db: Session, *, policy_id: uuid.UUID, version: int, actor: str) -> AutomationCapacityPolicy:
    """恢复历史配置为新版本，历史记录保持不变。"""
    current = _resolve_current(db, policy_id)
    target = db.scalar(
        select(AutomationCapacityPolicy).where(
            AutomationCapacityPolicy.scope == current.scope,
            AutomationCapacityPolicy.scope_key == current.scope_key,
            AutomationCapacityPolicy.version == version,
        )
    )
    if target is None:
        raise CapacityPolicyError("目标历史版本不存在")
    clean = validate_config(current.scope, dict(target.config))
    new_version = _max_version(db, current.scope, current.scope_key) + 1
    row = AutomationCapacityPolicy(
        id=uuid.uuid4(),
        brand_id=current.brand_id,
        scope=current.scope,
        scope_key=current.scope_key,
        name=current.name,
        config=clean,
        version=new_version,
        enabled=True,
        created_by=actor,
    )
    db.add(row)
    _audit(db, action="restored", scope=current.scope, scope_key=current.scope_key,
           brand_id=current.brand_id, actor=actor,
           details={"version": new_version, "restored_from": version, "config": clean})
    db.commit()
    db.refresh(row)
    return row


def list_versions(
    db: Session, *, scope: str, scope_key: str, limit: int = 100
) -> list[AutomationCapacityPolicy]:
    stmt = (
        select(AutomationCapacityPolicy)
        .where(AutomationCapacityPolicy.scope == scope, AutomationCapacityPolicy.scope_key == scope_key)
        .order_by(AutomationCapacityPolicy.version.desc())
        .limit(max(1, min(limit, 200)))
    )
    return list(db.scalars(stmt))


def list_active_policies(
    db: Session, *, brand_id: uuid.UUID | None = None, scope: str | None = None, limit: int = 200
) -> list[AutomationCapacityPolicy]:
    """列出每个 (scope, scope_key) 的最新版本（无论启用与否），供运维查询。"""
    latest_ids = (
        select(
            AutomationCapacityPolicy.scope,
            AutomationCapacityPolicy.scope_key,
            func.max(AutomationCapacityPolicy.version).label("max_version"),
        )
        .group_by(AutomationCapacityPolicy.scope, AutomationCapacityPolicy.scope_key)
        .subquery()
    )
    stmt = select(AutomationCapacityPolicy).join(
        latest_ids,
        (AutomationCapacityPolicy.scope == latest_ids.c.scope)
        & (AutomationCapacityPolicy.scope_key == latest_ids.c.scope_key)
        & (AutomationCapacityPolicy.version == latest_ids.c.max_version),
    )
    if brand_id is not None:
        stmt = stmt.where(AutomationCapacityPolicy.brand_id == brand_id)
    if scope is not None:
        stmt = stmt.where(AutomationCapacityPolicy.scope == scope)
    stmt = stmt.order_by(AutomationCapacityPolicy.scope, AutomationCapacityPolicy.scope_key)
    return list(db.scalars(stmt.limit(max(1, min(limit, 200)))))


def get_effective_policy(
    db: Session, *, scope: str, scope_key: str | None = None
) -> EffectivePolicy:
    """读取有效策略：作用域精确匹配优先，品牌级回退全局，其余回退默认。"""
    defaults = _DEFAULT_CONFIGS[scope]
    if scope == SCOPE_GLOBAL:
        key = global_scope_key()
    else:
        key = scope_key or global_scope_key()

    row = _latest(db, scope, key, enabled_only=True)
    if row is None and scope == SCOPE_BRAND:
        # 品牌未配置时回退全局策略，保证品牌隔离同时不失去执行能力
        row = _latest(db, SCOPE_GLOBAL, global_scope_key(), enabled_only=True)
        return EffectivePolicy(scope=scope, scope_key=key, version=row.version if row else 0,
                               config={**defaults, **(row.config if row else {})})
    return EffectivePolicy(scope=scope, scope_key=key, version=row.version if row else 0,
                           config={**defaults, **(row.config if row else {})})


def serialize_policy(row: AutomationCapacityPolicy) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "brand_id": str(row.brand_id) if row.brand_id else None,
        "scope": row.scope,
        "scope_key": row.scope_key,
        "name": row.name,
        "config": dict(row.config),
        "version": row.version,
        "enabled": bool(row.enabled),
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
