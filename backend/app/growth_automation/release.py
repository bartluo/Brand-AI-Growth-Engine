"""P4-M18 规则安全发布流程。

规则状态机沿用 M17（`active` / `paused` / `disabled`），本模块只增加**发布闸门**，
不新增状态、不改变既有生命周期，旧数据完全兼容：

1. 规则编辑后 `current_version` 递增，旧版本的仿真结果不再满足发布验证要求；
2. 发布必须引用**与当前规则版本一致**的已完成仿真记录；
3. 仿真固化的规则快照必须与当前版本快照一致（防止版本漂移）；
4. high / critical 风险禁止发布（由后端强制，前端隐藏按钮不构成控制）；
5. 发布必须显式人工授权（`authorized=true` + 权限校验）；
6. 发布**绝不解除**任何暂停（global / brand / rule 原样保留，仅记录快照）；
7. 发布记录保留规则版本、仿真记录、风险快照与操作者。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.growth_automation import risk, rulespec, simulation
from app.models import (
    GrowthAutomationRule,
    GrowthAutomationRuleRelease,
    GrowthAutomationSimulation,
)

# 允许发布的最高风险等级
BLOCKING_RISK_LEVELS = ("high", "critical")

# 发布要求的人工授权字段
REQUIRED_AUTHORIZATION_FIELDS = ("authorized", "authorization_note")


def _actor(auth: Any) -> str:
    if auth and getattr(auth, "user_id", None):
        return f"user:{auth.user_id}"
    if auth and getattr(auth, "api_key_id", None):
        return f"apikey:{auth.api_key_id}"
    return "system"


def _can_release(auth: Any) -> bool:
    """发布权限：严格复用 M17/M07 既有 RBAC（`content.publish`），不新建权限体系。"""
    if auth is None:
        return False
    checker = getattr(auth, "has_permission", None)
    if callable(checker):
        return bool(checker("content.publish"))
    return bool(getattr(auth, "is_super_admin", False))


def _current_snapshot(db: Session, rule: GrowthAutomationRule) -> tuple[int, dict[str, Any]]:
    return simulation.load_version_snapshot(db, rule, rule.current_version)


def evaluate_release(db: Session, auth: Any, rule_id: uuid.UUID) -> dict[str, Any]:
    """发布前校验：返回是否可发布、阻塞原因、建议与最近一次有效仿真。"""
    rule = simulation.load_rule(db, auth, rule_id)
    version, snapshot = _current_snapshot(db, rule)
    pause = rulespec.pause_flags(db, rule.brand_id, rule.id)

    blocking: list[dict[str, Any]] = []
    latest_sim = latest_valid_simulation(db, rule)
    risk_result = risk.check_rule(db, rule, snapshot, pause=pause)

    can_release = True
    if not _can_release(auth):
        can_release = False
        blocking.append({
            "code": "RELEASE_FORBIDDEN",
            "reason": "当前账号没有规则发布权限",
            "suggestion": "请使用具备发布权限的账号，或申请相应角色。",
        })

    if latest_sim is None:
        can_release = False
        blocking.append({
            "code": "SIMULATION_REQUIRED",
            "reason": f"规则当前版本 v{version} 尚未执行成功仿真，不能发布。",
            "suggestion": "先对当前版本执行只读仿真，并确认匹配结果与风险等级。",
        })
    else:
        if int(latest_sim.rule_version) != version:
            can_release = False
            blocking.append({
                "code": "SIMULATION_VERSION_MISMATCH",
                "reason": (
                    f"最近一次仿真基于 v{latest_sim.rule_version}，"
                    f"与当前规则版本 v{version} 不一致，必须重新仿真。"
                ),
                "suggestion": "对当前版本重新执行仿真后再发布。",
            })
        if latest_sim.simulation_status != "completed":
            can_release = False
            blocking.append({
                "code": "SIMULATION_NOT_COMPLETED",
                "reason": f"最近一次仿真状态为 {latest_sim.simulation_status}，不能作为发布凭据。",
                "suggestion": "重新执行仿真并确保其成功完成。",
            })
        if latest_sim.risk_level in BLOCKING_RISK_LEVELS:
            can_release = False
            blocking.append({
                "code": "SIMULATION_RISK_BLOCKED",
                "reason": f"仿真记录的风险等级为 {latest_sim.risk_level}，禁止发布。",
                "suggestion": "按风险提示修复规则后重新仿真。",
            })

    if risk_result["risk_level"] in BLOCKING_RISK_LEVELS:
        can_release = False
        blocking.append({
            "code": "CURRENT_RISK_BLOCKED",
            "reason": f"当前版本静态风险等级为 {risk_result['risk_level']}，禁止发布。",
            "suggestion": "先修复高风险项（事件/动作/参数/条件/暂停/近期失败）后重新仿真。",
        })

    if rule.status == "disabled":
        blocking.append({
            "code": "RULE_DISABLED",
            "reason": "规则处于禁用状态，发布后需手动恢复为启用。",
            "suggestion": "发布后由人工显式启用规则，发布操作不会自动启用或解除暂停。",
        })

    return {
        "rule_id": str(rule.id),
        "brand_id": str(rule.brand_id),
        "current_version": version,
        "current_status": rule.status,
        "can_release": can_release,
        "blocking": blocking,
        "risk_level": risk_result["risk_level"],
        "risk_findings": risk_result["findings"],
        "pause": pause,
        "latest_valid_simulation": (
            simulation.serialize_simulation(db, latest_sim) if latest_sim else None
        ),
        "authorized": _can_release(auth),
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def latest_valid_simulation(
    db: Session, rule: GrowthAutomationRule
) -> GrowthAutomationSimulation | None:
    """最近一次**针对当前版本**且已完成的仿真（旧版本仿真不构成验证凭据）。"""
    return db.scalar(
        select(GrowthAutomationSimulation)
        .where(
            GrowthAutomationSimulation.rule_id == rule.id,
            GrowthAutomationSimulation.rule_version == rule.current_version,
            GrowthAutomationSimulation.simulation_status == "completed",
        )
        .order_by(GrowthAutomationSimulation.created_at.desc())
        .limit(1)
    )


def publish_rule(
    db: Session, auth: Any, rule_id: uuid.UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    """执行人工授权发布。所有校验均在后端完成。"""
    from app.growth_execution.service import ApiException

    rule = simulation.load_rule(db, auth, rule_id)

    if not _can_release(auth):
        raise ApiException(403, "RELEASE_FORBIDDEN", "当前账号没有规则发布权限")

    if not payload.get("authorized"):
        raise ApiException(
            403, "RELEASE_NOT_AUTHORIZED", "发布必须显式人工授权（authorized=true）"
        )
    note = str(payload.get("authorization_note") or "").strip()
    if len(note) < 2:
        raise ApiException(
            422, "AUTHORIZATION_NOTE_REQUIRED", "发布必须填写人工授权说明"
        )

    version = rule.current_version
    requested_version = payload.get("rule_version")
    if requested_version not in (None, "") and int(requested_version) != version:
        raise ApiException(
            409, "RULE_VERSION_CHANGED",
            f"规则已变更为 v{version}，请基于最新版本重新仿真并发布",
        )

    sim_id = payload.get("simulation_id")
    if sim_id:
        sim = db.get(GrowthAutomationSimulation, uuid.UUID(str(sim_id)))
        if sim is None:
            raise ApiException(404, "SIMULATION_NOT_FOUND", "指定的仿真记录不存在")
        if sim.brand_id != rule.brand_id:
            raise ApiException(403, "BRAND_FORBIDDEN", "仿真记录不属于该品牌")
        if sim.rule_id != rule.id:
            raise ApiException(422, "SIMULATION_RULE_MISMATCH", "仿真记录不属于该规则")
        if sim.simulation_status != "completed":
            raise ApiException(422, "SIMULATION_NOT_COMPLETED", "仿真记录未成功完成，不能作为发布凭据")
        if int(sim.rule_version) != version:
            raise ApiException(
                409, "SIMULATION_VERSION_MISMATCH",
                f"仿真版本 v{sim.rule_version} 与当前规则版本 v{version} 不一致，请重新仿真",
            )
    else:
        sim = latest_valid_simulation(db, rule)
        if sim is None:
            raise ApiException(
                409, "SIMULATION_REQUIRED", "当前版本尚无成功仿真记录，不能发布"
            )

    pause = rulespec.pause_flags(db, rule.brand_id, rule.id)

    if sim.risk_level in BLOCKING_RISK_LEVELS:
        raise ApiException(
            409, "RELEASE_RISK_BLOCKED",
            f"仿真风险等级 {sim.risk_level}，禁止发布",
        )

    _, snapshot = _current_snapshot(db, rule)
    risk_result = risk.check_rule(db, rule, snapshot, pause=pause)
    if risk_result["risk_level"] in BLOCKING_RISK_LEVELS:
        raise ApiException(
            409, "RELEASE_RISK_BLOCKED",
            f"当前版本风险等级 {risk_result['risk_level']}，禁止发布",
        )

    # 规则快照一致性：仿真固化的快照必须与当前版本一致
    if dict(sim.rule_snapshot or {}) != dict(snapshot or {}):
        raise ApiException(
            409, "SIMULATION_STALE",
            "仿真使用的规则快照与当前版本不一致，请重新仿真",
        )

    from_status = rule.status
    # 发布不改变暂停语义：paused 保持 paused，disabled 保持 disabled
    if from_status == "paused":
        to_status = "paused"
    elif from_status == "disabled":
        to_status = "disabled"
    else:
        to_status = "active"

    rule.status = to_status
    rule.updated_by = _actor(auth)

    release = GrowthAutomationRuleRelease(
        brand_id=rule.brand_id,
        rule_id=rule.id,
        rule_version=version,
        simulation_id=sim.id,
        simulation_rule_version=sim.rule_version,
        risk_level=risk_result["risk_level"],
        risk_reasons=risk_result["findings"],
        from_status=from_status,
        to_status=to_status,
        authorized=True,
        authorization_note=note[:2000],
        release_status="released",
        pause_snapshot=pause,
        released_by=_actor(auth),
    )
    db.add(release)
    db.commit()
    db.refresh(release)
    return serialize_release(release)


def serialize_release(release: GrowthAutomationRuleRelease) -> dict[str, Any]:
    return {
        "release_id": str(release.id),
        "brand_id": str(release.brand_id),
        "rule_id": str(release.rule_id),
        "rule_version": release.rule_version,
        "simulation_id": str(release.simulation_id) if release.simulation_id else None,
        "simulation_rule_version": release.simulation_rule_version,
        "risk_level": release.risk_level,
        "risk_reasons": release.risk_reasons or [],
        "from_status": release.from_status,
        "to_status": release.to_status,
        "authorized": release.authorized,
        "authorization_note": release.authorization_note,
        "release_status": release.release_status,
        "pause_snapshot": release.pause_snapshot or {},
        "released_by": release.released_by,
        "created_at": release.created_at.isoformat() if release.created_at else None,
    }


def list_releases(db: Session, auth: Any, rule_id: uuid.UUID) -> list[dict[str, Any]]:
    rule = simulation.load_rule(db, auth, rule_id)
    rows = db.scalars(
        select(GrowthAutomationRuleRelease)
        .where(GrowthAutomationRuleRelease.rule_id == rule.id)
        .order_by(GrowthAutomationRuleRelease.created_at.desc())
    ).all()
    return [serialize_release(row) for row in rows]
