"""P4-M18 规则只读仿真服务。

安全边界（本模块的硬约束）：
1. 只读业务数据：不创建 `GrowthExecutionTask`、不修改 `GrowthExecutionPlan`、
   不创建 `GrowthAutomationRun`、不写真实动作回执、不发外部消息、不发布内容、
   不改预算、不扣款、不投放广告；
2. 不调用任何真实动作执行器（不 import `actions.execute_action`）；
3. 仿真判定必须使用**指定版本的规则快照**，仿真期间绝不回退读取当前规则；
4. 仿真记录独立存储（`growth_automation_simulations` /
   `growth_automation_simulation_results`），与真实运行实例和回执完全隔离；
5. 判定口径复用 `rulespec`（事件类型 / 条件 / 生效窗口 / 暂停 / 前置条件 /
   动作白名单 / 参数 schema），与真实执行保持一致。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.growth_automation import risk, rulespec
from app.growth_automation.schemas import ALLOWED_ACTION_TYPES
from app.models import (
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
    GrowthAutomationSimulation,
    GrowthAutomationSimulationResult,
)

logger = logging.getLogger("growth_automation.simulation")

SIMULATION_STATUSES = ("running", "completed", "failed")


class SimulationError(Exception):
    """仿真失败（带明确失败原因码）。"""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f"[{code}] {message}")


def _actor(auth: Any) -> str:
    if auth and getattr(auth, "user_id", None):
        return f"user:{auth.user_id}"
    if auth and getattr(auth, "api_key_id", None):
        return f"apikey:{auth.api_key_id}"
    return "system"


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# ============================================================
# 规则版本快照读取（只读）
# ============================================================

def load_rule(db: Session, auth: Any, rule_id: uuid.UUID) -> GrowthAutomationRule:
    from app.growth_execution.service import ApiException

    rule = db.get(GrowthAutomationRule, rule_id)
    if rule is None:
        raise ApiException(404, "RULE_NOT_FOUND", "规则不存在")
    if not auth.can_access_brand(rule.brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return rule


def load_version_snapshot(
    db: Session, rule: GrowthAutomationRule, version: int | None
) -> tuple[int, dict[str, Any]]:
    """读取指定版本的固化快照；未指定版本时使用当前版本。"""
    from app.growth_execution.service import ApiException

    target = int(version or rule.current_version)
    row = db.scalar(
        select(GrowthAutomationRuleVersion).where(
            GrowthAutomationRuleVersion.rule_id == rule.id,
            GrowthAutomationRuleVersion.version == target,
        )
    )
    if row is None:
        raise ApiException(
            404, "RULE_VERSION_NOT_FOUND", f"规则版本 v{target} 不存在"
        )
    snapshot = dict(row.snapshot or {})
    snapshot["version"] = target
    return target, snapshot


# ============================================================
# 仿真样本解析
# ============================================================

def parse_samples(raw_samples: list[dict[str, Any]]) -> list[rulespec.EventSample]:
    samples: list[rulespec.EventSample] = []
    for item in raw_samples or []:
        if not isinstance(item, dict):
            raise SimulationError(rulespec.REASON_SAMPLE_INVALID, "仿真样本必须是对象")
        event_type = str(item.get("event_type") or "").strip()
        if not event_type:
            raise SimulationError(rulespec.REASON_SAMPLE_INVALID, "仿真样本缺少 event_type")
        samples.append(
            rulespec.EventSample(
                event_type=event_type,
                object_type=str(item.get("object_type") or ""),
                object_id=str(item["object_id"]) if item.get("object_id") else None,
                payload=dict(item.get("payload") or {}),
                occurred_at=_parse_dt(item.get("occurred_at")),
            )
        )
    return samples


def _sample_to_snapshot(sample: rulespec.EventSample) -> dict[str, Any]:
    return {
        "event_type": sample.event_type,
        "object_type": sample.object_type,
        "object_id": sample.object_id,
        "payload": sample.payload,
        "occurred_at": sample.occurred_at.isoformat() if sample.occurred_at else None,
    }


def _dependency_ids_from_sample(sample: rulespec.EventSample) -> list[uuid.UUID]:
    raw = (sample.payload or {}).get("depends_on_run_ids") or []
    if isinstance(raw, str):
        raw = [raw]
    ids: list[uuid.UUID] = []
    for value in raw:
        try:
            ids.append(uuid.UUID(str(value)))
        except (ValueError, TypeError):
            continue
    return ids


# ============================================================
# 单条样本推演
# ============================================================

def _lifecycle_state(current_status: str) -> dict[str, Any]:
    """把当前规则状态映射为仿真语义。

    - active：按正常执行条件仿真，当前即可执行；
    - draft：待发布候选规则，允许只读候选仿真，但当前不可执行，
      发布后才会真实触发（candidate_only=True）；
    - paused / disabled：规则未启用，不得显示为正常可执行。
    """
    if current_status == "active":
        return {
            "mode": "active",
            "candidate_only": False,
            "executable_now": True,
            "expected_after_publish": True,
        }
    if current_status == "draft":
        return {
            "mode": "candidate",
            "candidate_only": True,
            "executable_now": False,
            "expected_after_publish": True,
        }
    return {
        "mode": "blocked",
        "candidate_only": False,
        "executable_now": False,
        "expected_after_publish": current_status != "disabled",
    }


def simulate_sample(
    db: Session,
    snapshot: dict[str, Any],
    sample: rulespec.EventSample,
    pause: dict[str, Any],
    rule_status: str,
) -> dict[str, Any]:
    """对单条样本做只读推演，返回逐项检查结果与预计动作（不产生任何写入）。"""
    checks: dict[str, Any] = {}

    # 1. 事件类型
    expected_event = str(snapshot.get("trigger_event_type") or "")
    checks["event_type"] = {
        "expected": expected_event,
        "actual": sample.event_type,
        "passed": sample.event_type == expected_event,
    }
    if sample.event_type != expected_event:
        return _result(
            sample, checks,
            rulespec.unmatched(rulespec.REASON_EVENT_TYPE_MISMATCH,
                {"expected": expected_event, "actual": sample.event_type},
            ),
        )

    # 2. 生效时间窗口
    at = sample.occurred_at or datetime.now(timezone.utc)
    in_window = rulespec.in_effective_window(snapshot, at)
    checks["effective_window"] = {
        "effective_from": snapshot.get("effective_from"),
        "effective_to": snapshot.get("effective_to"),
        "checked_at": at.isoformat(),
        "passed": in_window,
    }
    if not in_window:
        return _result(
            sample, checks,
            rulespec.unmatched(rulespec.REASON_OUTSIDE_EFFECTIVE_WINDOW),
        )

    # 3. 结构化触发条件
    condition_outcome = rulespec.match_conditions(
        dict(snapshot.get("trigger_conditions") or {}), sample
    )
    checks["conditions"] = {
        "conditions": snapshot.get("trigger_conditions") or {},
        "passed": condition_outcome.matched,
        "detail": condition_outcome.detail,
    }
    if not condition_outcome.matched:
        return _result(sample, checks, condition_outcome)

    # 4. 规则当前生命周期状态与暂停状态（优先级：global > brand > rule）
    # 状态属于当前生命周期，必须取数据库最新 rule.status；
    # 历史版本快照中的 status 是固化时的历史值，绝不参与判定。
    current_status = str(rule_status or "")
    lifecycle = _lifecycle_state(current_status)
    checks["rule_status"] = {
        "status": current_status,
        "snapshot_status": snapshot.get("status"),
        "status_source": "rule.status",
        "mode": lifecycle["mode"],
        "candidate_only": lifecycle["candidate_only"],
        "executable_now": lifecycle["executable_now"],
        "expected_after_publish": lifecycle["expected_after_publish"],
        "passed": lifecycle["mode"] != "blocked",
    }
    if lifecycle["mode"] == "blocked":
        return _result(
            sample, checks,
            rulespec.unmatched(
                rulespec.REASON_RULE_NOT_ACTIVE,
                {"status": current_status, "mode": lifecycle["mode"]},
            ),
        )

    checks["pause"] = {"flags": pause, "passed": not any(
        (pause.get("global"), pause.get("brand"), pause.get("rule"))
    )}
    if pause.get("global"):
        return _result(sample, checks, rulespec.unmatched(rulespec.REASON_GLOBALLY_PAUSED))
    if pause.get("brand"):
        return _result(sample, checks, rulespec.unmatched(rulespec.REASON_BRAND_PAUSED))
    if pause.get("rule"):
        return _result(sample, checks, rulespec.unmatched(rulespec.REASON_RULE_PAUSED))

    # 5. 动作类型白名单 + 参数 schema
    action_type, action_params = rulespec.resolve_action(snapshot)
    action_outcome = rulespec.validate_action_params(
        action_type, action_params, ALLOWED_ACTION_TYPES
    )
    checks["action"] = {
        "action_type": action_type,
        "params": action_params,
        "passed": action_outcome.matched,
        "detail": action_outcome.detail,
    }
    if not action_outcome.matched:
        return _result(sample, checks, action_outcome)

    # 6. 前置条件（只读求值，复用执行侧同一实现）
    satisfied, reason, detail = rulespec.evaluate_preconditions(
        db,
        snapshot,
        dependency_run_ids=_dependency_ids_from_sample(sample),
        fallback_plan_id=action_params.get("execution_plan_id")
        or (sample.payload or {}).get("execution_plan_id"),
    )
    checks["preconditions"] = {
        "configured": rulespec.normalize_preconditions(snapshot),
        "passed": satisfied,
        "detail": detail,
    }
    if not satisfied:
        return _result(
            sample, checks,
            rulespec.unmatched(rulespec.REASON_PRECONDITION_NOT_SATISFIED,
                {"reason": reason, **detail},
            ),
        )

    # 7. 预计执行结果（纯推演，绝不调用动作执行器）
    planned = _planned_action(action_type, action_params, sample)
    if lifecycle["candidate_only"]:
        # draft 候选仿真：条件匹配、预计动作成立，但当前不会真实执行
        return _result(
            sample,
            checks,
            rulespec.unmatched(
                rulespec.REASON_CANDIDATE_ONLY,
                {
                    "status": current_status,
                    "expected_task_count": planned["expected_task_count"],
                },
            ),
            planned=planned,
            expected_task_count=0,
        )
    return _result(
        sample,
        checks,
        rulespec.MatchOutcome(matched=True),
        planned=planned,
        expected_task_count=planned["expected_task_count"],
    )


def _planned_action(
    action_type: str | None, params: dict[str, Any], sample: rulespec.EventSample
) -> dict[str, Any]:
    """生成预计动作描述。只描述，不执行。"""
    params = dict(params or {})
    task_count = 0
    if action_type == "create_task":
        task_count = 1
    elif action_type == "create_task_group":
        try:
            from app.growth_execution import rules as m16_rules

            templates = m16_rules.template_for(params.get("decision_type", "increase_investment"))
            task_count = len(templates or [])
        except Exception:  # pragma: no cover - 模板缺失时按 0 计
            task_count = 0

    return {
        "action_type": action_type,
        "params": params,
        "target_object": {
            "object_type": sample.object_type,
            "object_id": sample.object_id,
        },
        "side_effects": "none (simulation only)",
        "expected_task_count": task_count,
        "description": _describe_action(action_type, params, task_count),
    }


def _describe_action(action_type: str | None, params: dict[str, Any], task_count: int) -> str:
    if action_type == "create_task":
        return f"将在执行计划 {params.get('execution_plan_id', '-')} 下创建 1 个任务（{params.get('title') or '自动化任务'}）"
    if action_type == "create_task_group":
        return f"将按模板在执行计划 {params.get('execution_plan_id', '-')} 下创建 {task_count} 个任务"
    if action_type == "check_dependencies":
        return "将检查依赖运行实例状态，不创建任务"
    if action_type == "remind_owner":
        return f"将提醒负责人 {params.get('owner_user_id') or '(默认)'}"
    if action_type == "route_to_manual":
        return "将运行实例转人工处理"
    return "未知动作"


def _result(
    sample: rulespec.EventSample,
    checks: dict[str, Any],
    outcome: rulespec.MatchOutcome,
    planned: dict[str, Any] | None = None,
    expected_task_count: int = 0,
) -> dict[str, Any]:
    return {
        "event_snapshot": _sample_to_snapshot(sample),
        "matched": outcome.matched,
        "reason_code": outcome.reason_code,
        "reason": outcome.reason,
        "checks": checks,
        "planned_action": planned or {},
        "expected_task_count": expected_task_count,
    }


# ============================================================
# 仿真执行
# ============================================================

def run_simulation(
    db: Session,
    auth: Any,
    rule_id: uuid.UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """执行只读仿真并持久化仿真记录（独立表，不触碰任何真实业务表）。"""
    from app.growth_execution.service import ApiException

    rule = load_rule(db, auth, rule_id)
    actor = _actor(auth)

    version_raw = payload.get("rule_version")
    try:
        version = int(version_raw) if version_raw not in (None, "") else None
    except (TypeError, ValueError):
        raise ApiException(422, "INVALID_RULE_VERSION", "rule_version 必须是整数")

    window_start = _parse_dt(payload.get("window_start"))
    window_end = _parse_dt(payload.get("window_end"))
    if window_start and window_end and window_end < window_start:
        raise ApiException(422, "INVALID_WINDOW", "仿真时间范围的结束时间不能早于开始时间")

    raw_samples = payload.get("samples")
    if raw_samples is None:
        raw_samples = _collect_samples(db, rule, window_start, window_end)
    if not isinstance(raw_samples, list):
        raise ApiException(422, "INVALID_SAMPLES", "samples 必须是数组")
    if len(raw_samples) > 200:
        raise ApiException(422, "TOO_MANY_SAMPLES", "单次仿真样本数量不能超过 200")

    scope = {
        "brand_id": str(rule.brand_id),
        "data_scope": payload.get("data_scope") or {},
        "window_start": window_start.isoformat() if window_start else None,
        "window_end": window_end.isoformat() if window_end else None,
        "samples_supplied": bool(payload.get("samples")),
    }

    # 先以独立事务落库仿真记录（running），保证失败时也能留下明确失败原因
    sim = GrowthAutomationSimulation(
        brand_id=rule.brand_id,
        rule_id=rule.id,
        rule_version=0,
        rule_snapshot={},
        input_snapshot=scope,
        simulation_status="running",
        created_by=actor,
    )
    db.add(sim)
    db.commit()
    sim_id = sim.id

    try:
        version, snapshot = load_version_snapshot(db, rule, version)
        sim = db.get(GrowthAutomationSimulation, sim_id)
        sim.rule_version = version
        sim.rule_snapshot = snapshot
        db.flush()

        samples = parse_samples(raw_samples)
        pause = rulespec.pause_flags(db, rule.brand_id, rule.id)
        pause_snapshot = pause
        # 生命周期状态一律取数据库当前值，不取历史版本快照中的 status
        current_status = str(rule.status or "")
        lifecycle = _lifecycle_state(current_status)

        results: list[dict[str, Any]] = []
        for sample in samples:
            results.append(simulate_sample(db, snapshot, sample, pause, current_status))

        matched = [r for r in results if r["matched"]]
        candidate = [
            r for r in results
            if not r["matched"] and r["reason_code"] == rulespec.REASON_CANDIDATE_ONLY
        ]
        expected_tasks = sum(int(r["expected_task_count"] or 0) for r in matched)
        projected_tasks = expected_tasks + sum(
            int((r["planned_action"] or {}).get("expected_task_count") or 0)
            for r in candidate
        )
        sim.lifecycle_mode = lifecycle["mode"]
        sim.lifecycle_status = current_status
        sim.candidate_matched_count = len(candidate)
        sim.projected_task_count = projected_tasks

        window_hours = 0.0
        if window_start and window_end:
            window_hours = max(
                (window_end - window_start).total_seconds() / 3600.0, 0.0
            )

        risk_result = risk.check_rule(
            db,
            rule,
            snapshot,
            pause=pause_snapshot,
            simulation_stats={
                "matched_count": len(matched),
                "expected_task_count": expected_tasks,
                "sample_count": len(samples),
                "window_hours": window_hours,
            },
        )

        for index, item in enumerate(results):
            db.add(
                GrowthAutomationSimulationResult(
                    simulation_id=sim.id,
                    brand_id=rule.brand_id,
                    sample_index=index,
                    event_snapshot=item["event_snapshot"],
                    matched=item["matched"],
                    reason_code=item["reason_code"],
                    reason=item["reason"] or None,
                    checks=item["checks"],
                    planned_action=item["planned_action"],
                    expected_task_count=item["expected_task_count"],
                )
            )

        sim.simulation_status = "completed"
        sim.sample_count = len(results)
        sim.matched_count = len(matched)
        sim.unmatched_count = len(results) - len(matched)
        sim.expected_action_count = len(matched)
        sim.expected_task_count = expected_tasks
        sim.risk_level = risk_result["risk_level"]
        sim.risk_reasons = risk_result["findings"]
        sim.finished_at = datetime.now(timezone.utc)
        db.commit()
    except SimulationError as exc:
        db.rollback()
        _mark_failed(db, sim_id, f"[{exc.code}] {exc.message}")
        raise ApiException(422, exc.code, exc.message)
    except ApiException:
        db.rollback()
        _mark_failed(db, sim_id, "仿真参数或版本校验失败")
        raise
    except Exception as exc:  # pragma: no cover - 兜底：必须留下失败原因
        logger.exception("仿真执行异常 sim=%s", sim_id)
        db.rollback()
        _mark_failed(db, sim_id, f"仿真执行异常：{type(exc).__name__}: {exc}")
        raise ApiException(500, "SIMULATION_FAILED", "仿真执行失败，请查看仿真记录的失败原因")

    db.expire_all()
    sim = db.get(GrowthAutomationSimulation, sim_id)
    return serialize_simulation(db, sim, include_results=True)


def _mark_failed(db: Session, simulation_id: uuid.UUID, reason: str) -> None:
    """把仿真记录标记为失败并写入明确失败原因（独立事务，不受主会话回滚影响）。"""
    from app.db.session import SessionLocal

    with SessionLocal() as fresh:
        sim = fresh.get(GrowthAutomationSimulation, simulation_id)
        if sim is None:
            return
        sim.simulation_status = "failed"
        sim.failure_reason = reason[:2000]
        sim.finished_at = datetime.now(timezone.utc)
        fresh.commit()


def _collect_samples(
    db: Session,
    rule: GrowthAutomationRule,
    window_start: datetime | None,
    window_end: datetime | None,
) -> list[dict[str, Any]]:
    """从已投递事件（Outbox 历史）中收集同品牌、同事件类型的样本（只读）。"""
    from app.models import GrowthAutomationEvent

    stmt = select(GrowthAutomationEvent).where(
        GrowthAutomationEvent.brand_id == rule.brand_id,
        GrowthAutomationEvent.event_type == rule.trigger_event_type,
    )
    if window_start:
        stmt = stmt.where(GrowthAutomationEvent.created_at >= window_start)
    if window_end:
        stmt = stmt.where(GrowthAutomationEvent.created_at <= window_end)
    stmt = stmt.order_by(GrowthAutomationEvent.created_at.desc()).limit(100)

    rows = db.scalars(stmt).all()
    return [
        {
            "event_type": row.event_type,
            "object_type": row.object_type,
            "object_id": str(row.object_id) if row.object_id else None,
            "payload": dict(row.payload or {}),
            "occurred_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


# ============================================================
# 查询与序列化
# ============================================================

def _lifecycle_note(mode: str, status: str) -> str:
    if mode == "active":
        return "规则处于启用状态，条件匹配即当前可执行。"
    if mode == "candidate":
        return "候选仿真：draft 规则尚未发布，条件匹配只代表发布后预计触发，当前不会真实执行。"
    if status == "paused":
        return "规则处于暂停状态，当前不可执行；解除暂停前仿真结果不代表真实触发。"
    return "规则处于禁用状态，当前不可执行；启用前仿真结果不代表真实触发。"


def serialize_simulation(
    db: Session, sim: GrowthAutomationSimulation, include_results: bool = False
) -> dict[str, Any]:
    data = {
        "simulation_id": str(sim.id),
        "brand_id": str(sim.brand_id),
        "rule_id": str(sim.rule_id),
        "rule_version": sim.rule_version,
        "simulation_status": sim.simulation_status,
        "failure_reason": sim.failure_reason,
        "input_snapshot": sim.input_snapshot or {},
        "rule_snapshot": sim.rule_snapshot or {},
        "sample_count": sim.sample_count,
        "matched_count": sim.matched_count,
        "unmatched_count": sim.unmatched_count,
        "expected_action_count": sim.expected_action_count,
        "expected_task_count": sim.expected_task_count,
        "lifecycle_mode": sim.lifecycle_mode,
        "lifecycle_status": sim.lifecycle_status,
        "candidate_matched_count": sim.candidate_matched_count,
        "projected_task_count": sim.projected_task_count,
        "executable_now": sim.lifecycle_mode == "active",
        "candidate_only": sim.lifecycle_mode == "candidate",
        "lifecycle_note": _lifecycle_note(sim.lifecycle_mode, sim.lifecycle_status),
        "risk_level": sim.risk_level,
        "risk_reasons": sim.risk_reasons or [],
        "started_at": sim.started_at.isoformat() if sim.started_at else None,
        "finished_at": sim.finished_at.isoformat() if sim.finished_at else None,
        "created_by": sim.created_by,
        "created_at": sim.created_at.isoformat() if sim.created_at else None,
        "is_simulation": True,
        "side_effects": "none",
    }
    if include_results:
        rows = db.scalars(
            select(GrowthAutomationSimulationResult)
            .where(GrowthAutomationSimulationResult.simulation_id == sim.id)
            .order_by(GrowthAutomationSimulationResult.sample_index)
        ).all()
        data["results"] = [
            {
                "sample_index": row.sample_index,
                "event_snapshot": row.event_snapshot or {},
                "matched": row.matched,
                "reason_code": row.reason_code,
                "reason": row.reason,
                "checks": row.checks or {},
                "planned_action": row.planned_action or {},
                "expected_task_count": row.expected_task_count,
            }
            for row in rows
        ]
    return data


def list_simulations(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    from app.growth_execution.service import ApiException

    if not auth.can_access_brand(brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")

    stmt = select(GrowthAutomationSimulation).where(
        GrowthAutomationSimulation.brand_id == brand_id
    )
    if rule_id is not None:
        stmt = stmt.where(GrowthAutomationSimulation.rule_id == rule_id)
    if status:
        stmt = stmt.where(GrowthAutomationSimulation.simulation_status == status)
    stmt = stmt.order_by(GrowthAutomationSimulation.created_at.desc()).limit(min(limit, 200))
    return [serialize_simulation(db, row) for row in db.scalars(stmt).all()]


def get_simulation(db: Session, auth: Any, simulation_id: uuid.UUID) -> dict[str, Any]:
    from app.growth_execution.service import ApiException

    sim = db.get(GrowthAutomationSimulation, simulation_id)
    if sim is None:
        raise ApiException(404, "SIMULATION_NOT_FOUND", "仿真记录不存在")
    if not auth.can_access_brand(sim.brand_id):
        raise ApiException(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return serialize_simulation(db, sim, include_results=True)
