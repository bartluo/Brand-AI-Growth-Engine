"""P4-M18 规则匹配口径（唯一权威定义，纯函数，零副作用）。

设计目的：
- 真实执行（`matching.process_event` / `dispatcher.check_preconditions`）与
  只读仿真（`simulation`）必须使用**同一套判定函数**，避免出现两套口径；
- 本模块所有函数均为纯函数：只读入参（规则快照 + 事件描述 + 可选的只读 DB 会话），
  不写库、不创建运行实例、不调用任何动作执行器；
- 判定所需的规则信息一律以**规则快照 dict** 传入，保证仿真可以固化指定版本，
  不会在仿真过程中读取当前规则替代。

快照结构（与 `schemas._rule_snapshot` 一致）：
    name / description / trigger_event_type / trigger_conditions / precondition
    action_type / action_params / priority / max_retries / retry_interval_seconds
    effective_from / effective_to / status
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.models.growth_automation import RUN_STATUSES  # noqa: F401  (供调用方复用常量)

# 未匹配原因码（结构化，前端直接展示）
REASON_EVENT_TYPE_MISMATCH = "EVENT_TYPE_MISMATCH"
REASON_OBJECT_TYPE_MISMATCH = "OBJECT_TYPE_MISMATCH"
REASON_OBJECT_ID_MISMATCH = "OBJECT_ID_MISMATCH"
REASON_PAYLOAD_EQUALS_MISMATCH = "PAYLOAD_EQUALS_MISMATCH"
REASON_PAYLOAD_IN_MISMATCH = "PAYLOAD_IN_MISMATCH"
REASON_PAYLOAD_NOT_IN_MISMATCH = "PAYLOAD_NOT_IN_MISMATCH"
REASON_OUTSIDE_EFFECTIVE_WINDOW = "OUTSIDE_EFFECTIVE_WINDOW"
REASON_RULE_NOT_ACTIVE = "RULE_NOT_ACTIVE"
# 仅用于仿真：draft（待发布候选规则）条件满足，但当前未启用，不会真实执行
REASON_CANDIDATE_ONLY = "CANDIDATE_ONLY"
REASON_GLOBALLY_PAUSED = "GLOBALLY_PAUSED"
REASON_BRAND_PAUSED = "BRAND_PAUSED"
REASON_RULE_PAUSED = "RULE_PAUSED"
REASON_PRECONDITION_NOT_SATISFIED = "PRECONDITION_NOT_SATISFIED"
REASON_UNKNOWN_PRECONDITION = "UNKNOWN_PRECONDITION"
REASON_ACTION_NOT_ALLOWED = "ACTION_NOT_ALLOWED"
REASON_ACTION_PARAMS_INVALID = "ACTION_PARAMS_INVALID"
REASON_SAMPLE_INVALID = "SAMPLE_INVALID"

REASON_LABELS: dict[str, str] = {
    REASON_EVENT_TYPE_MISMATCH: "事件类型不匹配",
    REASON_OBJECT_TYPE_MISMATCH: "对象类型不匹配",
    REASON_OBJECT_ID_MISMATCH: "对象 ID 不匹配",
    REASON_PAYLOAD_EQUALS_MISMATCH: "字段值不等于期望值",
    REASON_PAYLOAD_IN_MISMATCH: "字段值不在允许集合内",
    REASON_PAYLOAD_NOT_IN_MISMATCH: "字段值命中排除集合",
    REASON_OUTSIDE_EFFECTIVE_WINDOW: "不在规则生效时间范围内",
    REASON_RULE_NOT_ACTIVE: "规则未处于启用状态",
    REASON_CANDIDATE_ONLY: "候选规则仿真：条件满足，但规则未启用，发布后才会真实执行",
    REASON_GLOBALLY_PAUSED: "全局暂停生效中",
    REASON_BRAND_PAUSED: "品牌暂停生效中",
    REASON_RULE_PAUSED: "规则暂停生效中",
    REASON_PRECONDITION_NOT_SATISFIED: "前置条件未满足",
    REASON_UNKNOWN_PRECONDITION: "未知前置条件类型",
    REASON_ACTION_NOT_ALLOWED: "动作类型不在白名单内",
    REASON_ACTION_PARAMS_INVALID: "动作参数不满足 schema",
    REASON_SAMPLE_INVALID: "仿真样本不合法",
}

# 动作参数 schema：required 为必填键，allowed 为允许键（None 表示不限制）
ACTION_PARAM_SCHEMA: dict[str, dict[str, Any]] = {
    "create_task": {
        "required": ("execution_plan_id",),
        "allowed": (
            "execution_plan_id", "task_type", "title", "description",
            "priority", "owner_user_id", "due_at",
        ),
    },
    "create_task_group": {
        "required": ("execution_plan_id",),
        "allowed": ("execution_plan_id", "decision_type", "owner_user_id"),
    },
    "check_dependencies": {
        "required": (),
        "allowed": ("depends_on_run_ids", "dependency_type"),
    },
    "remind_owner": {
        "required": (),
        "allowed": ("owner_user_id", "message"),
    },
    "route_to_manual": {
        "required": (),
        "allowed": ("reason", "assigned_to"),
    },
}


@dataclass
class EventSample:
    """仿真样本：等价于一条 Outbox 事件（只读描述，不落库）。"""

    event_type: str
    object_type: str = ""
    object_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime | None = None


@dataclass
class MatchOutcome:
    """单条样本的匹配判定结果。"""

    matched: bool
    reason_code: str | None = None
    reason: str = ""
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "matched": self.matched,
            "reason_code": self.reason_code,
            "reason": self.reason,
            "detail": self.detail,
        }


def _unmatched(code: str, detail: dict[str, Any] | None = None) -> MatchOutcome:
    return MatchOutcome(
        matched=False,
        reason_code=code,
        reason=REASON_LABELS.get(code, code),
        detail=detail or {},
    )


def unmatched(code: str, detail: dict[str, Any] | None = None) -> MatchOutcome:
    """构造未匹配结果（公开，供仿真模块复用同一原因码与文案）。"""
    return _unmatched(code, detail)


def _as_datetime(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def in_effective_window(snapshot: dict[str, Any], at: datetime | None = None) -> bool:
    """快照生效时间窗口判定（与 M17 `_rule_in_effective_window` 完全等价）。"""
    now = at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    start = _as_datetime(snapshot.get("effective_from"))
    end = _as_datetime(snapshot.get("effective_to"))
    if start is not None and now < start:
        return False
    if end is not None and now > end:
        return False
    return True


def match_conditions(
    conditions: dict[str, Any],
    sample: EventSample,
) -> MatchOutcome:
    """结构化触发条件判定（禁止任意代码，与 M17 `_conditions_match` 等价）。

    支持键：object_type / object_id / payload{ key: 值 | {equals|in|not_in} }。
    """
    conditions = conditions or {}
    if not conditions:
        return MatchOutcome(matched=True)

    if "object_type" in conditions:
        if str(sample.object_type) != str(conditions["object_type"]):
            return _unmatched(
                REASON_OBJECT_TYPE_MISMATCH,
                {"expected": str(conditions["object_type"]), "actual": str(sample.object_type)},
            )

    if "object_id" in conditions:
        if str(sample.object_id) != str(conditions["object_id"]):
            return _unmatched(
                REASON_OBJECT_ID_MISMATCH,
                {"expected": str(conditions["object_id"]), "actual": str(sample.object_id)},
            )

    payload_conditions = conditions.get("payload", {})
    if isinstance(payload_conditions, dict):
        for key, matcher in payload_conditions.items():
            actual = (sample.payload or {}).get(key)
            if isinstance(matcher, dict):
                if "equals" in matcher and str(actual) != str(matcher["equals"]):
                    return _unmatched(
                        REASON_PAYLOAD_EQUALS_MISMATCH,
                        {"field": key, "expected": matcher["equals"], "actual": actual},
                    )
                if "in" in matcher and str(actual) not in [str(v) for v in matcher["in"]]:
                    return _unmatched(
                        REASON_PAYLOAD_IN_MISMATCH,
                        {"field": key, "allowed": list(matcher["in"]), "actual": actual},
                    )
                if "not_in" in matcher and str(actual) in [str(v) for v in matcher["not_in"]]:
                    return _unmatched(
                        REASON_PAYLOAD_NOT_IN_MISMATCH,
                        {"field": key, "excluded": list(matcher["not_in"]), "actual": actual},
                    )
            else:
                if str(actual) != str(matcher):
                    return _unmatched(
                        REASON_PAYLOAD_EQUALS_MISMATCH,
                        {"field": key, "expected": matcher, "actual": actual},
                    )
    return MatchOutcome(matched=True)


def normalize_preconditions(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """把快照里的前置条件统一成 [{type, config}] 列表（与 M17 执行侧解析一致）。"""
    raw = snapshot.get("preconditions")
    if raw is None:
        single = snapshot.get("precondition") or {}
        raw = [single] if single else []
    if isinstance(raw, dict):
        raw = [raw]

    items: list[dict[str, Any]] = []
    for item in raw or []:
        if isinstance(item, str):
            items.append({"type": item, "config": {}})
        elif isinstance(item, dict):
            config = dict(item.get("config") or item)
            config.pop("type", None)
            items.append({"type": item.get("type", ""), "config": config})
        else:
            items.append({"type": "", "config": {}})
    return items


def resolve_action(snapshot: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """从快照解析 (动作类型, 参数)，与 dispatcher 的解析顺序一致。"""
    actions = snapshot.get("actions") or []
    action_type = actions[0].get("type") if actions else None
    action_type = action_type or snapshot.get("action_type")
    params = dict(actions[0].get("params") or {}) if actions else {}
    if not params:
        params = dict(snapshot.get("action_params") or {})
    return action_type, params


def validate_action_params(
    action_type: str | None, params: dict[str, Any], allowed_actions: tuple[str, ...]
) -> MatchOutcome:
    """动作类型白名单 + 参数 schema 校验。"""
    if not action_type:
        return _unmatched(REASON_ACTION_NOT_ALLOWED, {"action_type": None})
    if action_type not in allowed_actions:
        return _unmatched(REASON_ACTION_NOT_ALLOWED, {"action_type": action_type})

    schema = ACTION_PARAM_SCHEMA.get(action_type)
    if schema is None:
        return _unmatched(REASON_ACTION_NOT_ALLOWED, {"action_type": action_type})

    missing = [key for key in schema["required"] if params.get(key) in (None, "")]
    if missing:
        return _unmatched(
            REASON_ACTION_PARAMS_INVALID,
            {"action_type": action_type, "missing": missing},
        )
    allowed = schema["allowed"]
    unknown = sorted(k for k in params if k not in allowed)
    if unknown:
        return _unmatched(
            REASON_ACTION_PARAMS_INVALID,
            {"action_type": action_type, "unknown": unknown},
        )
    return MatchOutcome(matched=True)


def pause_flags(db: Any, brand_id: uuid.UUID, rule_id: uuid.UUID) -> dict[str, Any]:
    """读取三级暂停状态（只读查询，不修改任何数据）。

    返回 {"global": bool, "brand": bool, "rule": bool, "reason": str}。
    优先级与执行侧一致：global > brand > rule。
    """
    from sqlalchemy import select

    from app.models import GrowthAutomationPause

    active = GrowthAutomationPause.resumed_at.is_(None)
    result = {"global": False, "brand": False, "rule": False, "reason": ""}

    global_pause = db.scalar(
        select(GrowthAutomationPause).where(GrowthAutomationPause.scope == "global", active)
    )
    if global_pause is not None:
        result["global"] = True
        result["reason"] = f"全局暂停：{global_pause.reason or '无原因'}"
        return result

    brand_pause = db.scalar(
        select(GrowthAutomationPause).where(
            GrowthAutomationPause.scope == "brand",
            GrowthAutomationPause.scope_id == brand_id,
            active,
        )
    )
    if brand_pause is not None:
        result["brand"] = True
        result["reason"] = f"品牌暂停：{brand_pause.reason or '无原因'}"
        return result

    rule_pause = db.scalar(
        select(GrowthAutomationPause).where(
            GrowthAutomationPause.scope == "rule",
            GrowthAutomationPause.scope_id == rule_id,
            active,
        )
    )
    if rule_pause is not None:
        result["rule"] = True
        result["reason"] = f"规则暂停：{rule_pause.reason or '无原因'}"

    return result


def is_condition_empty(conditions: dict[str, Any]) -> bool:
    """触发条件是否为空（空条件 = 全量匹配）。"""
    if not conditions:
        return True
    payload = conditions.get("payload")
    return not payload and "object_type" not in conditions and "object_id" not in conditions


def is_condition_too_broad(conditions: dict[str, Any]) -> bool:
    """过宽匹配：仅有 object_type 或 payload 条件全部为“任意值”语义。"""
    if is_condition_empty(conditions):
        return True
    payload = conditions.get("payload") or {}
    if payload:
        return False
    return "object_type" in conditions and "object_id" not in conditions


def evaluate_preconditions(
    db: Any,
    snapshot: dict[str, Any],
    dependency_run_ids: list[uuid.UUID] | None = None,
    fallback_plan_id: Any = None,
) -> tuple[bool, str, dict[str, Any]]:
    """结构化前置条件求值（执行与仿真共用的唯一实现）。

    参数：
    - `dependency_run_ids`：需要检查的依赖运行实例（真实执行传运行实例依赖，
      仿真传样本中声明的依赖；空表示无依赖）；
    - `fallback_plan_id`：快照未声明计划时使用的默认执行计划（真实执行传
      运行实例的 execution_plan_id，仿真传样本 payload 中的计划）。

    返回 (是否满足, 不满足原因, 明细)。只读，不写任何数据。
    """
    from sqlalchemy import select

    from app.models import GrowthAutomationRun
    from app.models.growth_execution import GrowthExecutionPlan, GrowthExecutionTask

    detail: dict[str, Any] = {"checked": [], "unsatisfied": []}

    def wait(reason: str, extra: dict[str, Any]) -> tuple[bool, str, dict[str, Any]]:
        detail["unsatisfied"].append(extra)
        return False, reason, detail

    for item in normalize_preconditions(snapshot):
        ptype, config = item["type"], item["config"]
        detail["checked"].append(ptype)

        if ptype in ("dependency_satisfied", "dependencies_completed"):
            unsatisfied: list[str] = []
            for dep_id in dependency_run_ids or []:
                dep_run = db.get(GrowthAutomationRun, dep_id)
                if dep_run is None or dep_run.status != "succeeded":
                    unsatisfied.append(str(dep_id))
            if unsatisfied:
                return wait(
                    f"等待依赖完成：{len(unsatisfied)} 个依赖运行实例未成功",
                    {"type": ptype, "run_ids": unsatisfied},
                )

        elif ptype == "task_completed":
            task_id = config.get("task_id") or config.get("execution_task_id")
            if task_id:
                task = _safe_get(db, GrowthExecutionTask, task_id)
                if task is None or task.status != "completed":
                    return wait(
                        f"等待任务完成：{task_id}",
                        {"type": ptype, "task_id": str(task_id)},
                    )

        elif ptype in ("all_tasks_completed", "no_blocked_tasks"):
            plan_id = config.get("execution_plan_id") or fallback_plan_id
            if not plan_id:
                continue
            plan = _safe_get(db, GrowthExecutionPlan, plan_id)
            if plan is None:
                return wait(
                    f"执行计划不存在：{plan_id}",
                    {"type": ptype, "plan_id": str(plan_id)},
                )
            tasks = db.scalars(
                select(GrowthExecutionTask).where(
                    GrowthExecutionTask.execution_plan_id == plan.id
                )
            ).all()
            if ptype == "no_blocked_tasks":
                blocked = [str(t.id) for t in tasks if t.status == "blocked"]
                if blocked:
                    return wait(
                        f"存在阻塞任务：{', '.join(blocked)}",
                        {"type": ptype, "task_ids": blocked},
                    )
            else:
                incomplete = [
                    str(t.id) for t in tasks if t.status not in ("completed", "cancelled")
                ]
                if incomplete or not tasks:
                    return wait(
                        f"等待计划内任务完成：{len(incomplete)} 个未完成",
                        {"type": ptype, "task_ids": incomplete},
                    )

        else:
            return wait(
                f"未知前置条件类型：{ptype}",
                {"type": ptype, "error": "未知前置条件类型"},
            )

    return True, "", detail


def _safe_get(db: Any, model: Any, raw_id: Any) -> Any:
    """按 UUID 只读取对象；非法 ID 返回 None（仿真样本可能包含任意字符串）。"""
    try:
        return db.get(model, uuid.UUID(str(raw_id)))
    except (ValueError, TypeError, AttributeError):
        return None
