"""P4-M18 规则静态风险检查。

约束：
- 纯只读：只分析规则快照与少量只读统计，**绝不修改规则**，只提供原因与修复建议；
- 风险等级由低到高：low / medium / high / critical；
- high / critical 禁止直接发布（由 `release` 模块强制校验，不能只靠前端隐藏按钮）；
- 判定与真实执行口径一致：白名单、参数 schema、暂停、生效窗口都复用 `rulespec`。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.growth_automation import rulespec
from app.growth_automation.schemas import ALLOWED_ACTION_TYPES, ALLOWED_EVENT_TYPES

RISK_LEVELS = ("low", "medium", "high", "critical")
_LEVEL_ORDER = {level: idx for idx, level in enumerate(RISK_LEVELS)}

# 高影响动作：可能批量创建任务或改动执行计划内容
HIGH_IMPACT_ACTIONS = ("create_task", "create_task_group")

# 近期失败统计窗口
RECENT_FAILURE_WINDOW_HOURS = 24
RECENT_FAILURE_RUN_THRESHOLD = 3
RECENT_FAILURE_EVENT_THRESHOLD = 5

# 高频触发判定
HIGH_FREQUENCY_SAMPLE_THRESHOLD = 10
HIGH_FREQUENCY_EVENTS_PER_HOUR = 20

# 任务规模阈值（按仿真样本外推）
TASK_VOLUME_MEDIUM = 20
TASK_VOLUME_HIGH = 100


def max_level(a: str, b: str) -> str:
    return a if _LEVEL_ORDER.get(a, 0) >= _LEVEL_ORDER.get(b, 0) else b


def _finding(code: str, level: str, reason: str, suggestion: str,
             scope: str = "rule", detail: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "code": code,
        "level": level,
        "reason": reason,
        "suggestion": suggestion,
        "scope": scope,
        "detail": detail or {},
    }


def check_rule(
    db: Session,
    rule: Any,
    snapshot: dict[str, Any],
    pause: dict[str, Any] | None = None,
    simulation_stats: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """对指定规则版本快照做静态风险检查。

    `snapshot` 必须是待检查版本（通常是规则当前版本或待发布版本的固化快照），
    `pause` 为 `rulespec.pause_flags` 结果，`simulation_stats` 为可选仿真统计
    （含 matched_count / expected_task_count / sample_count / window_hours）。
    """
    findings: list[dict[str, Any]] = []
    pause = pause or rulespec.pause_flags(db, rule.brand_id, rule.id)

    event_type = str(snapshot.get("trigger_event_type") or "")
    conditions = dict(snapshot.get("trigger_conditions") or {})
    action_type, action_params = rulespec.resolve_action(snapshot)
    preconditions = rulespec.normalize_preconditions(snapshot)

    # ---------- 1. 事件类型合法性 ----------
    if event_type not in ALLOWED_EVENT_TYPES:
        findings.append(_finding(
            "INVALID_EVENT_TYPE", "critical",
            f"触发事件类型 {event_type or '(空)'} 不在白名单内，规则永远不会按预期触发。",
            "从白名单事件类型中选择一个有效事件类型后重新仿真。",
            detail={"event_type": event_type},
        ))

    # ---------- 2. 动作类型合法性 ----------
    if action_type not in ALLOWED_ACTION_TYPES:
        findings.append(_finding(
            "INVALID_ACTION_TYPE", "critical",
            f"动作类型 {action_type or '(空)'} 不在动作白名单内。",
            "改用白名单动作：创建任务、按模板拆解任务组、检查依赖、提醒负责人、转人工处理。",
            detail={"action_type": action_type},
        ))

    # ---------- 3. 动作参数完整性 ----------
    param_outcome = rulespec.validate_action_params(
        action_type, action_params, ALLOWED_ACTION_TYPES
    )
    if not param_outcome.matched and param_outcome.reason_code == rulespec.REASON_ACTION_PARAMS_INVALID:
        missing = param_outcome.detail.get("missing") or []
        unknown = param_outcome.detail.get("unknown") or []
        reason = "动作参数不完整" if missing else "动作参数包含未识别字段"
        extra = f"缺少：{', '.join(missing)}" if missing else f"未识别：{', '.join(unknown)}"
        findings.append(_finding(
            "ACTION_PARAMS_INVALID", "high",
            f"{reason}（{extra}）。",
            "补齐必填参数并移除未识别字段，确保动作执行时不会因参数缺失失败。",
            detail=param_outcome.detail,
        ))

    # ---------- 4. 空匹配 / 过宽匹配 ----------
    if rulespec.is_condition_empty(conditions):
        findings.append(_finding(
            "EMPTY_CONDITIONS", "high",
            "规则没有任何触发过滤条件，该事件类型的**全部**事件都会匹配。",
            "至少增加对象类型、对象 ID 或 payload 字段条件，缩小匹配范围后重新仿真。",
        ))
    elif rulespec.is_condition_too_broad(conditions):
        findings.append(_finding(
            "TOO_BROAD_CONDITIONS", "medium",
            "规则仅按对象类型匹配，未限定具体对象，可能命中大量非预期对象。",
            "增加 object_id 或 payload 字段条件（如状态、负责人）以收紧匹配范围。",
        ))

    # ---------- 5. 高频触发风险 ----------
    if simulation_stats:
        window_hours = float(simulation_stats.get("window_hours") or 0)
        matched = int(simulation_stats.get("matched_count") or 0)
        if matched >= HIGH_FREQUENCY_SAMPLE_THRESHOLD:
            if window_hours > 0 and matched / window_hours >= HIGH_FREQUENCY_EVENTS_PER_HOUR:
                findings.append(_finding(
                    "HIGH_FREQUENCY_TRIGGER", "high",
                    f"仿真样本中匹配 {matched} 条，折算约 {matched / window_hours:.1f} 次/小时，触发过于频繁。",
                    "增加更严格的条件或使用去重前置条件，必要时拆分规则粒度。",
                    detail={"matched": matched, "window_hours": window_hours},
                ))
            elif window_hours <= 0:
                findings.append(_finding(
                    "HIGH_FREQUENCY_TRIGGER", "medium",
                    f"仿真样本中匹配 {matched} 条，且未限定时间范围，无法评估触发频率。",
                    "指定仿真时间范围以评估触发频率。",
                    detail={"matched": matched},
                ))

    # ---------- 6. 重复创建同类任务风险 ----------
    if action_type in HIGH_IMPACT_ACTIONS and not preconditions:
        findings.append(_finding(
            "NO_PRECONDITION_FOR_HIGH_IMPACT", "high",
            f"高影响动作 {action_type} 未配置任何前置条件，同一对象多次触发会重复创建任务。",
            "增加前置条件（如任务已完成 / 依赖已满足 / 计划内无阻塞任务）避免重复创建。",
            detail={"action_type": action_type},
        ))
    elif action_type in HIGH_IMPACT_ACTIONS and rulespec.is_condition_empty(conditions):
        findings.append(_finding(
            "DUPLICATE_TASK_RISK", "medium",
            "规则无触发条件且会创建任务，同一业务对象重复产生事件时会重复建任务。",
            "限定触发对象条件，或增加“任务已完成”类前置条件。",
        ))

    # ---------- 7. 缺少前置条件的高影响动作 ----------
    if action_type == "create_task_group" and not preconditions:
        findings.append(_finding(
            "TASK_GROUP_WITHOUT_PRECONDITION", "medium",
            "按模板拆解任务组会批量创建任务，但未配置前置条件。",
            "增加前置条件避免在依赖未满足时批量建任务。",
        ))

    # ---------- 8. 版本一致性 ----------
    current_version = int(getattr(rule, "current_version", 1) or 1)
    snapshot_version = snapshot.get("version")
    if snapshot_version is not None and int(snapshot_version) != current_version:
        findings.append(_finding(
            "VERSION_MISMATCH", "high",
            f"检查的规则版本 v{snapshot_version} 与当前规则版本 v{current_version} 不一致。",
            "使用当前版本重新执行仿真与风险检查，历史版本结果不能作为新版本发布凭据。",
            detail={"snapshot_version": int(snapshot_version), "current_version": current_version},
        ))

    # ---------- 9. 暂停状态 ----------
    if pause.get("global"):
        findings.append(_finding(
            "GLOBAL_PAUSE_ACTIVE", "critical",
            f"全局暂停生效中：{pause.get('reason') or '无原因'}。发布后规则也不会执行。",
            "先由负责人确认并解除全局暂停，再发布规则。",
            scope="global",
        ))
    elif pause.get("brand"):
        findings.append(_finding(
            "BRAND_PAUSE_ACTIVE", "high",
            f"品牌级暂停生效中：{pause.get('reason') or '无原因'}。",
            "确认品牌暂停原因已解决后再发布，发布操作不会自动解除暂停。",
            scope="brand",
        ))
    elif pause.get("rule"):
        findings.append(_finding(
            "RULE_PAUSE_ACTIVE", "medium",
            f"规则级暂停生效中：{pause.get('reason') or '无原因'}。",
            "如为临时停用，请在发布后单独恢复规则；发布不会自动解除暂停。",
            scope="rule",
        ))

    # ---------- 10. 近期失败记录 ----------
    recent_failures = _recent_failure_stats(db, rule)
    if recent_failures["run_failed"] >= RECENT_FAILURE_RUN_THRESHOLD:
        findings.append(_finding(
            "RECENT_RUN_FAILURES", "high",
            f"近 {RECENT_FAILURE_WINDOW_HOURS} 小时该规则有 {recent_failures['run_failed']} 个运行实例失败。",
            "先排查运行实例失败原因（参数、权限、前置数据），修复后再发布。",
            detail=recent_failures,
        ))
    elif recent_failures["event_failed"] >= RECENT_FAILURE_EVENT_THRESHOLD:
        findings.append(_finding(
            "RECENT_EVENT_FAILURES", "medium",
            f"近 {RECENT_FAILURE_WINDOW_HOURS} 小时该规则有 {recent_failures['event_failed']} 个事件投递失败。",
            "检查事件投递与规则匹配配置，确认无误后再发布。",
            detail=recent_failures,
        ))

    # ---------- 11. 动作规模（来自仿真统计） ----------
    if simulation_stats:
        expected_tasks = int(simulation_stats.get("expected_task_count") or 0)
        if expected_tasks >= TASK_VOLUME_HIGH:
            findings.append(_finding(
                "LARGE_TASK_VOLUME", "high",
                f"按仿真样本外推，预计创建约 {expected_tasks} 个任务，规模过大。",
                "收窄匹配条件或改用任务组模板，分批灰度启用。",
                detail={"expected_task_count": expected_tasks},
            ))
        elif expected_tasks >= TASK_VOLUME_MEDIUM:
            findings.append(_finding(
                "MEDIUM_TASK_VOLUME", "medium",
                f"按仿真样本外推，预计创建约 {expected_tasks} 个任务。",
                "确认任务规模符合预期，必要时先小范围启用观察。",
                detail={"expected_task_count": expected_tasks},
            ))

    level = "low"
    for item in findings:
        level = max_level(level, item["level"])

    if not findings:
        findings.append(_finding(
            "NO_RISK_FOUND", "low",
            "未发现结构性风险：事件类型、动作类型、参数、匹配条件与暂停状态均正常。",
            "可直接按流程执行仿真并提交人工发布确认。",
        ))

    blocking = [f for f in findings if f["level"] in ("high", "critical")]
    return {
        "rule_id": str(rule.id),
        "brand_id": str(rule.brand_id),
        "rule_version": snapshot_version if snapshot_version is not None else current_version,
        "current_version": current_version,
        "risk_level": level,
        "blocking": bool(blocking),
        "findings": findings,
        "reasons": [f["reason"] for f in findings if f["level"] in ("high", "critical")],
        "suggestions": [f["suggestion"] for f in findings if f["level"] in ("high", "critical")],
        "pause": pause,
        "recent_failures": recent_failures,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


def _recent_failure_stats(db: Session, rule: Any) -> dict[str, int]:
    """近 N 小时该规则的失败运行实例与失败事件数量（只读聚合）。

    事件表不记录 rule_id，因此失败事件按“同品牌 + 同触发事件类型”统计。
    """
    from app.models import GrowthAutomationEvent, GrowthAutomationRun

    since = datetime.now(timezone.utc) - timedelta(hours=RECENT_FAILURE_WINDOW_HOURS)
    run_failed = db.scalar(
        select(func.count()).select_from(GrowthAutomationRun).where(
            GrowthAutomationRun.rule_id == rule.id,
            GrowthAutomationRun.status == "failed",
            GrowthAutomationRun.created_at >= since,
        )
    )
    event_failed = db.scalar(
        select(func.count()).select_from(GrowthAutomationEvent).where(
            GrowthAutomationEvent.brand_id == rule.brand_id,
            GrowthAutomationEvent.event_type == rule.trigger_event_type,
            GrowthAutomationEvent.status == "failed",
            GrowthAutomationEvent.created_at >= since,
        )
    )
    return {"run_failed": int(run_failed or 0), "event_failed": int(event_failed or 0)}
