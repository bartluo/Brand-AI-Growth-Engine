"""P4-M23 规则冲突检测引擎（只读，纯计算 + 只读查询）。

检测项与判定口径（全部基于真实数据库证据，禁止猜测）：

1. 触发条件重叠（`TRIGGER_OVERLAP` / `DUPLICATE_TRIGGER`）
   - 先按 `trigger_event_type` 分组，再比较结构化触发条件
     （`object_type` / `object_id` / `payload` 的 equals / in / not_in）；
   - 条件集合互斥（同一 payload 字段 equals 不同值，或 in 集合无交集，
     或 object_id 不同，或 object_type 不同）→ **不构成重叠**，不产生风险；
   - 条件完全一致 + 动作类型相同 + 同为 Active → **确认冲突**（confirmed）；
   - 条件一致但动作类型不同、或至少一方非 Active → **潜在冲突**（potential）；
   - 条件一方为空（全量匹配）或条件为另一方的真子集 → **潜在冲突**；
   - 条件部分重叠（存在可同时满足的取值，但不互相包含）→ **仅重叠**（overlap_only）；
   - 重复触发（`DUPLICATE_TRIGGER`）必须有运行实例级证据：
     同一 `event_id` 在同一窗口内被 ≥ 阈值条规则命中，才判定重复触发；
   - 仅有触发事件类型相同、没有任何条件或运行证据 → 只输出
     informational / overlap_only，不升级为冲突。

2. 动作冲突（`DUPLICATE_TASK_CREATION` / `ACTION_CONFLICT`）
   - 只使用 M17 稳定关联证据 `growth_automation_runs.execution_task_id` 与
     M16 `growth_execution_tasks.external_reference = auto:<run_id>:...`；
   - 绝不按任务标题、创建人、创建时间接近来认定同一任务或冲突；
   - 不同规则在同一执行计划下创建相同 `task_type` 的任务（阈值 ≥ 2）→
     `DUPLICATE_TASK_CREATION`；
   - 同一业务对象（同 event_type + 同 object_id）被不同规则用不同动作类型处理，
     或同为 `create_task` 但计划 / 任务类型 / 优先级不一致 → `ACTION_CONFLICT`。

3. 依赖关系风险（`DEPENDENCY_RISK`）
   - 基于真实运行实例依赖（`growth_automation_dependencies`）；
   - 循环依赖（DFS 找环）、依赖链过长（> 阈值）、依赖目标失败或已取消
     （导致规则无法正常执行）；依赖目标不存在 / 停用按规则版本与状态判定。

4. 执行频率风险（`EXECUTION_FREQUENCY`）
   - 高频触发：窗口内运行数 ≥ 阈值且平均触发间隔 < 阈值（分钟）；
   - 失败率异常 / 重试率异常 / 人工接管集中（分母口径与 M19/M21 一致）；
   - 样本不足（运行数 < min_runs）只输出 informational 提示，不出确认结论。

5. 版本与证据风险（`VERSION_EVIDENCE` / `EVIDENCE_STALE`）
   - 当前规则版本没有版本快照 → 高风险；
   - 最近一次成功仿真对应旧版本 → 仿真证据过期（不得当作当前版本的安全证明）；
   - 最近一次诊断对应旧版本 → 诊断证据过期；
   - M22 实施后复盘对应旧版本 → 复盘失效；
   - 窗口内运行使用的规则版本与当前版本不一致 → 运行版本漂移。
"""
from __future__ import annotations

import hashlib
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.automation_governance import collector
from app.automation_governance.config import (
    ACTION_LABELS,
    TASK_CREATING_ACTIONS,
    aware,
    ratio,
)
from app.models.growth_automation import GrowthAutomationRule

# 严重级别排序（用于比较）
_LEVEL_ORDER = ("informational", "low", "medium", "high", "critical")


def fingerprint(*parts: Any) -> str:
    """风险指纹（稳定哈希，供治理问题跨扫描延续）。"""
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


# ============================================================
# 触发条件重叠
# ============================================================

_ALL_MARKER = "__any__"


def _values(value: Any) -> set[str]:
    return {str(v) for v in value} if isinstance(value, (list, tuple, set)) else {str(value)}


def _condition_signature(conditions: dict[str, Any]) -> dict[str, Any]:
    """把触发条件规范化为可比对结构。

    返回 {"object_type": set|None, "object_id": set|None,
          "payload": {field: set_of_values}}
    只取「必须同时满足」的取值；未知结构按无法比较处理（返回空签名）。
    """
    conditions = conditions or {}
    signature: dict[str, Any] = {"object_type": None, "object_id": None, "payload": {}}
    if "object_type" in conditions:
        signature["object_type"] = _values(conditions["object_type"])
    if "object_id" in conditions:
        signature["object_id"] = _values(conditions["object_id"])
    payload = conditions.get("payload") or {}
    if isinstance(payload, dict):
        for key, matcher in payload.items():
            if isinstance(matcher, dict):
                if "equals" in matcher:
                    signature["payload"][key] = _values(matcher["equals"])
                elif "in" in matcher:
                    signature["payload"][key] = _values(matcher["in"])
                else:
                    # not_in 只排除取值，不限定必须满足的取值
                    signature["payload"][key] = None
            else:
                signature["payload"][key] = _values(matcher)
    return signature


def _overlap_kind(left: dict[str, Any], right: dict[str, Any]) -> str:
    """返回 identical / subset / partial / disjoint。

    两侧均为空条件（全量匹配）视为 identical；一方为空视为 subset。
    """
    l_empty = _is_empty_signature(left)
    r_empty = _is_empty_signature(right)
    if l_empty and r_empty:
        return "identical"
    if l_empty or r_empty:
        return "subset"
    for key in ("object_type", "object_id"):
        lv, rv = left.get(key), right.get(key)
        if lv is None or rv is None:
            continue
        if not (lv & rv):
            return "disjoint"
    lfields = {k: v for k, v in (left.get("payload") or {}).items() if v}
    rfields = {k: v for k, v in (right.get("payload") or {}).items() if v}
    for key in set(lfields) & set(rfields):
        if not (lfields[key] & rfields[key]):
            return "disjoint"

    def subset_of(a: dict[str, Any], b: dict[str, Any]) -> bool:
        for key in ("object_type", "object_id"):
            av, bv = a.get(key), b.get(key)
            if bv is not None and (av is None or not av <= bv):
                return False
        afields = {k: v for k, v in (a.get("payload") or {}).items() if v}
        bfields = {k: v for k, v in (b.get("payload") or {}).items() if v}
        for key, values in afields.items():
            if key in bfields and not values <= bfields[key]:
                return False
        return True

    a_subset = subset_of(left, right)
    b_subset = subset_of(right, left)
    if a_subset and b_subset:
        return "identical"
    if a_subset or b_subset:
        return "subset"
    return "partial"


def _risk(
    *,
    brand_id: uuid.UUID,
    risk_type: str,
    category: str,
    level: str,
    title: str,
    description: str,
    rule_ids: list[uuid.UUID],
    rule_versions: dict[str, int],
    evidence_ids: dict[str, Any],
    judgment_basis: str,
    impact_scope: str,
    suggested_action: str,
    data_sufficiency: str,
    confidence: str,
    statistics: dict[str, Any],
    object_key: str = "",
) -> dict[str, Any]:
    fp = fingerprint(
        risk_type,
        brand_id,
        ",".join(sorted(str(r) for r in rule_ids)),
        ",".join(f"{k}:{rule_versions.get(k)}" for k in sorted(rule_versions)),
        object_key,
    )
    return {
        "fingerprint": fp,
        "brand_id": str(brand_id),
        "risk_type": risk_type,
        "risk_category": category,
        "risk_level": level,
        "title": title,
        "description": description,
        "rule_ids": [str(r) for r in rule_ids],
        "rule_versions": {str(k): v for k, v in rule_versions.items()},
        "evidence_ids": evidence_ids,
        "judgment_basis": judgment_basis,
        "impact_scope": impact_scope,
        "suggested_action": suggested_action,
        "data_sufficiency": data_sufficiency,
        "confidence": confidence,
        "statistics": statistics,
    }


def _rule_label(rule: GrowthAutomationRule) -> str:
    return f"{rule.name}(v{rule.current_version})"


# ============================================================
# 1. 触发条件重叠 / 重复触发
# ============================================================

def detect_trigger_overlap(
    rules: list[GrowthAutomationRule],
    runs: list[GrowthAutomationRun],
    thresholds: dict[str, Any],
) -> list[dict[str, Any]]:
    brand_id = rules[0].brand_id if rules else None
    if brand_id is None:
        return []
    by_event: dict[str, list[GrowthAutomationRule]] = defaultdict(list)
    for rule in rules:
        by_event[rule.trigger_event_type].append(rule)

    risks: list[dict[str, Any]] = []
    for event_type, group in sorted(by_event.items()):
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                left, right = group[i], group[j]
                kind = _overlap_kind(
                    _condition_signature(left.trigger_conditions or {}),
                    _condition_signature(right.trigger_conditions or {}),
                )
                if kind == "disjoint":
                    continue
                both_active = left.status == "active" and right.status == "active"
                same_action = left.action_type == right.action_type
                versions = {str(left.id): left.current_version, str(right.id): right.current_version}
                base = {
                    "brand_id": brand_id,
                    "rule_ids": [left.id, right.id],
                    "rule_versions": versions,
                    "evidence_ids": {
                        "rule_ids": [str(left.id), str(right.id)],
                        "event_type": event_type,
                        "left_conditions": left.trigger_conditions or {},
                        "right_conditions": right.trigger_conditions or {},
                    },
                    "statistics": {
                        "event_type": event_type,
                        "overlap_kind": kind,
                        "both_active": both_active,
                        "same_action_type": same_action,
                        "left_status": left.status,
                        "right_status": right.status,
                    },
                    "object_key": event_type,
                }
                pair = f"{_rule_label(left)} 与 {_rule_label(right)}"
                if kind == "identical" and both_active and same_action:
                    risks.append(_risk(
                        risk_type="TRIGGER_OVERLAP",
                        category="confirmed",
                        level="high",
                        title=f"确认冲突：{pair} 触发条件与动作完全一致",
                        description=(
                            f"两条 Active 规则监听同一事件 {event_type}，结构化触发条件完全一致，"
                            f"且动作类型同为 {ACTION_LABELS.get(left.action_type, left.action_type)}，"
                            "同一事件可能被两条规则同时执行。"
                        ),
                        judgment_basis=(
                            "触发事件类型相同 + 结构化触发条件逐字段一致 + 动作类型相同 + 均为 Active。"
                        ),
                        impact_scope=(
                            f"事件 {event_type} 下的全部业务对象将同时被 2 条规则处理，"
                            "可能产生重复任务或重复提醒。"
                        ),
                        suggested_action=(
                            "人工复核两条规则，通过 M18 仿真验证重叠影响后，决定保留、合并或"
                            "调整其中一条的触发条件（系统不会自动修改规则）。"
                        ),
                        data_sufficiency="sufficient",
                        confidence="high",
                        **base,
                    ))
                elif kind in ("identical", "subset"):
                    risks.append(_risk(
                        risk_type="TRIGGER_OVERLAP",
                        category="potential",
                        level="medium" if both_active else "low",
                        title=f"潜在冲突：{pair} 触发条件重叠",
                        description=(
                            f"两条规则监听同一事件 {event_type}，触发条件"
                            + ("完全一致" if kind == "identical" else "存在包含关系")
                            + "，但"
                            + ("动作类型不同" if not same_action else "至少一条规则未处于 Active")
                            + "，是否构成冲突需人工确认。"
                        ),
                        judgment_basis=(
                            "触发事件类型相同 + 条件一致或包含；但动作类型不同或规则未全部启用，"
                            "不足以直接确认冲突。"
                        ),
                        impact_scope=f"事件 {event_type} 下部分业务对象可能被两条规则同时匹配。",
                        suggested_action="人工确认业务意图后，在 M18 仿真中对比两条规则的命中范围。",
                        data_sufficiency="partial",
                        confidence="medium",
                        **base,
                    ))
                else:
                    risks.append(_risk(
                        risk_type="TRIGGER_OVERLAP",
                        category="overlap_only",
                        level="informational",
                        title=f"仅重叠：{pair} 触发条件部分重叠",
                        description=(
                            f"两条规则监听同一事件 {event_type}，触发条件存在部分重叠取值，"
                            "但不互相包含，也不构成重复执行。"
                        ),
                        judgment_basis="触发事件类型相同且条件取值有交集，但无完全重复的匹配范围。",
                        impact_scope="少量业务对象可能同时匹配两条规则。",
                        suggested_action="一般治理提示，可按需补充更精确的触发条件。",
                        data_sufficiency="partial",
                        confidence="low",
                        **base,
                    ))

    # 重复触发：必须有运行实例级证据（同一 event_id 被多条规则命中）
    event_rules: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for run in runs:
        if run.event_id is not None:
            event_rules[run.event_id].add(run.rule_id)
    min_shared = int(thresholds.get("duplicate_trigger_min_shared_events", 2))
    pairs: dict[tuple[uuid.UUID, uuid.UUID], list[str]] = defaultdict(list)
    for event_id, rule_set in event_rules.items():
        ordered = sorted(rule_set, key=str)
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                pairs[(ordered[i], ordered[j])].append(str(event_id))
    rule_map = {rule.id: rule for rule in rules}
    for (rid_a, rid_b), event_ids in sorted(pairs.items(), key=lambda kv: str(kv[0])):
        if rid_a not in rule_map or rid_b not in rule_map:
            continue
        left, right = rule_map[rid_a], rule_map[rid_b]
        level = "high" if len(event_ids) >= min_shared * 2 else "medium"
        # 共享事件数达到阈值才算确认冲突，否则仅作为潜在风险
        shared_enough = len(event_ids) >= min_shared
        risks.append(_risk(
            brand_id=brand_id,
            risk_type="DUPLICATE_TRIGGER",
            category="confirmed" if shared_enough else "potential",
            level=level if shared_enough else "low",
            title=f"重复触发：{_rule_label(left)} 与 {_rule_label(right)} 命中同一批事件",
            description=(
                f"统计窗口内共有 {len(event_ids)} 个同一业务事件被两条规则同时命中并各自创建运行实例。"
            ),
            judgment_basis=(
                "运行实例 event_id 相同且规则不同（M17 真实运行记录），不是按触发事件类型推断。"
            ),
            impact_scope="同一业务事件重复产生自动化运行，可能重复创建任务或重复提醒。",
            suggested_action="人工复核两条规则的匹配范围，必要时通过 M18 仿真验证后调整。",
            data_sufficiency="sufficient" if shared_enough else "partial",
            confidence="high" if shared_enough else "medium",
            rule_ids=[left.id, right.id],
            rule_versions={str(left.id): left.current_version, str(right.id): right.current_version},
            evidence_ids={"event_ids": event_ids[:50], "shared_event_count": len(event_ids)},
            statistics={
                "shared_event_count": len(event_ids),
                "threshold_min_shared_events": min_shared,
                "left_event_type": left.trigger_event_type,
                "right_event_type": right.trigger_event_type,
            },
            object_key="duplicate_trigger",
        ))
    return risks


def _is_empty_signature(signature: dict[str, Any]) -> bool:
    return (
        signature.get("object_type") is None
        and signature.get("object_id") is None
        and not any(v for v in (signature.get("payload") or {}).values())
    )


# ============================================================
# 2. 动作冲突 / 重复任务创建
# ============================================================

def detect_action_conflicts(
    db: Session,
    brand_id: uuid.UUID,
    rules: list[GrowthAutomationRule],
    runs: list[GrowthAutomationRun],
    thresholds: dict[str, Any],
) -> list[dict[str, Any]]:
    if not runs:
        return []
    rule_map = {rule.id: rule for rule in rules}
    tasks = collector.tasks_created_by_runs(db, brand_id, [run.id for run in runs])
    run_map = {run.id: run for run in runs}
    min_count = int(thresholds.get("duplicate_task_min_count", 2))

    # 执行计划 + 任务类型 → {rule_id: [task_id]}
    grouped: dict[tuple[str, str], dict[uuid.UUID, list[str]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for task_id, run_id, plan_id, task_type in tasks:
        run = run_map.get(run_id)
        if run is None or plan_id is None:
            continue
        grouped[(str(plan_id), task_type or "unknown")][run.rule_id].append(str(task_id))

    risks: list[dict[str, Any]] = []
    for (plan_id, task_type), per_rule in sorted(grouped.items()):
        if len(per_rule) < min_count:
            continue
        rule_ids = sorted(per_rule.keys(), key=str)
        involved = [rule_map[r] for r in rule_ids if r in rule_map]
        if len(involved) < min_count:
            continue
        total = sum(len(v) for v in per_rule.values())
        versions = {str(r.id): r.current_version for r in involved}
        risks.append(_risk(
            brand_id=brand_id,
            risk_type="DUPLICATE_TASK_CREATION",
            category="confirmed",
            level="high" if total >= min_count * 2 else "medium",
            title=(
                "任务重复创建："
                + "、".join(_rule_label(r) for r in involved)
                + f" 在同一执行计划下重复创建 {task_type} 任务"
            ),
            description=(
                f"统计窗口内 {len(involved)} 条规则在同一执行计划（{plan_id}）下创建了 "
                f"{total} 个相同类型（{task_type}）的 M16 任务。"
            ),
            rule_ids=[r.id for r in involved],
            rule_versions=versions,
            evidence_ids={
                "plan_id": plan_id,
                "task_type": task_type,
                "task_ids": [tid for ids in per_rule.values() for tid in ids][:100],
                "tasks_by_rule": {str(k): v for k, v in per_rule.items()},
                "run_ids": sorted({str(r.id) for r in runs if r.rule_id in rule_ids}),
            },
            judgment_basis=(
                "仅使用 M17 运行实例 execution_task_id 与 M16 任务稳定 external_reference"
                "（auto:<run_id>:...）建立的任务归属证据，不使用标题、创建人或时间推断。"
            ),
            impact_scope=f"执行计划 {plan_id} 下产生重复的 {task_type} 任务，增加执行负担并可能重复处理业务。",
            suggested_action="人工确认任务归属后，通过 M16 正式状态机取消多余任务并调整规则动作范围。",
            data_sufficiency="sufficient",
            confidence="high",
            statistics={
                "rule_count": len(involved),
                "task_count": total,
                "threshold_min_rules": min_count,
                "plan_id": plan_id,
                "task_type": task_type,
            },
            object_key=f"{plan_id}:{task_type}",
        ))

    # 同一业务对象被不同规则用不同动作处理
    by_object: dict[tuple[str, str], dict[uuid.UUID, set[str]]] = defaultdict(
        lambda: defaultdict(set)
    )
    event_map = {run.id: run for run in runs}
    for task_id, run_id, plan_id, task_type in tasks:
        run = event_map.get(run_id)
        if run is None:
            continue
        # 业务对象证据来自真实事件（object_type + object_id）
        event = run.event_id
        if event is None:
            continue
        by_object[(str(event), str(run.rule_id))].add(task_type or "unknown")

    object_rules: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for run in runs:
        if run.event_id is not None:
            object_rules[run.event_id].add(run.rule_id)
    from app.models.growth_automation import GrowthAutomationEvent

    event_ids = [eid for eid, rids in object_rules.items() if len(rids) >= 2]
    if not event_ids:
        return risks
    events = {
        row.id: row
        for row in db.query(GrowthAutomationEvent)
        .filter(
            GrowthAutomationEvent.brand_id == brand_id,
            GrowthAutomationEvent.id.in_(event_ids),
        )
        .all()
    }
    object_actions: dict[tuple[str, str], dict[uuid.UUID, set[tuple[str, str]]]] = defaultdict(
        lambda: defaultdict(set)
    )
    for event_id, rule_ids in object_rules.items():
        if len(rule_ids) < 2:
            continue
        event = events.get(event_id)
        if event is None:
            continue
        key = (event.event_type, str(event.object_id))
        for rid in rule_ids:
            rule = rule_map.get(rid)
            if rule is None:
                continue
            params = rule.action_params or {}
            signature = (
                rule.action_type,
                str(params.get("execution_plan_id") or ""),
                str(params.get("task_type") or ""),
                str(params.get("priority") or ""),
            )
            object_actions[key][rid].add(signature)

    for (event_type, object_id), per_rule in sorted(object_actions.items()):
        if len(per_rule) < 2:
            continue
        signatures = {rid: next(iter(sigs)) for rid, sigs in per_rule.items()}
        action_types = {sig[0] for sig in signatures.values()}
        distinct_signatures = set(signatures.values())
        if len(distinct_signatures) < 2:
            continue
        involved = [rule_map[r] for r in sorted(per_rule.keys(), key=str) if r in rule_map]
        if len(involved) < 2:
            continue
        kinds = sorted(
            {ACTION_LABELS.get(a, a) for a in action_types}
        )
        risks.append(_risk(
            brand_id=brand_id,
            risk_type="ACTION_CONFLICT",
            category="confirmed" if len(action_types) >= 2 else "potential",
            level="high" if len(action_types) >= 2 else "medium",
            title=(
                "动作冲突："
                + "、".join(_rule_label(r) for r in involved)
                + f" 对同一业务对象 {event_type}/{object_id} 产生不一致的处理动作"
            ),
            description=(
                f"同一业务对象被 {len(involved)} 条规则同时处理，动作意图分别为："
                + "；".join(kinds)
                + "。"
            ),
            rule_ids=[r.id for r in involved],
            rule_versions={str(r.id): r.current_version for r in involved},
            evidence_ids={
                "event_type": event_type,
                "object_id": object_id,
                "actions_by_rule": {
                    str(rid): {
                        "action_type": sig[0],
                        "execution_plan_id": sig[1] or None,
                        "task_type": sig[2] or None,
                        "priority": sig[3] or None,
                    }
                    for rid, sig in signatures.items()
                },
            },
            judgment_basis=(
                "同一真实业务事件（event_type + object_id）被多条规则命中，且动作类型或"
                "动作参数（计划 / 任务类型 / 优先级）不一致。"
            ),
            impact_scope=f"业务对象 {object_id}（{event_type}）会收到相互不一致的自动化处理。",
            suggested_action="人工确认业务意图，统一动作口径（系统不会自动修改规则）。",
            data_sufficiency="sufficient",
            confidence="high",
            statistics={
                "rule_count": len(involved),
                "action_types": sorted(action_types),
                "event_type": event_type,
            },
            object_key=f"{event_type}:{object_id}",
        ))
    return risks


# ============================================================
# 3. 依赖关系风险
# ============================================================

def detect_dependency_risks(
    db: Session,
    brand_id: uuid.UUID,
    rules: list[GrowthAutomationRule],
    thresholds: dict[str, Any],
) -> list[dict[str, Any]]:
    from app.models.growth_automation import GrowthAutomationRun

    edges = collector.dependency_edges(db, brand_id)
    if not edges:
        return []
    rule_map = {rule.id: rule for rule in rules}
    # 依赖边两端的运行实例都要能反查到所属规则（run_id 与 depends_on_run_id 均需覆盖）
    run_rule: dict[uuid.UUID, uuid.UUID] = {run_id: rule_id for run_id, _, rule_id in edges}
    all_run_ids = {run_id for run_id, _, _ in edges} | {dep_id for _, dep_id, _ in edges}
    missing = [rid for rid in all_run_ids if rid not in run_rule]
    if missing:
        for row in db.query(GrowthAutomationRun.id, GrowthAutomationRun.rule_id).filter(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.id.in_(missing),
        ).all():
            run_rule[row[0]] = row[1]
    graph: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for run_id, dep_id, _ in edges:
        graph[run_id].append(dep_id)
    max_len = int(thresholds.get("max_dependency_chain_length", 4))

    risks: list[dict[str, Any]] = []

    # 循环依赖
    cycles = _find_cycles(graph, max_cycles=20)
    for cycle in cycles:
        cycle_rule_ids = sorted({run_rule[r] for r in cycle if r in run_rule}, key=str)
        involved = [rule_map[r] for r in cycle_rule_ids if r in rule_map]
        if not involved:
            continue
        risks.append(_risk(
            brand_id=brand_id,
            risk_type="DEPENDENCY_RISK",
            category="confirmed",
            level="critical",
            title="循环依赖：" + " → ".join(str(r) for r in cycle[:5]),
            description=(
                f"依赖链形成闭环（长度 {len(cycle)}），链上规则"
                + "、".join(_rule_label(r) for r in involved)
                + " 相互等待，可能永久无法执行。"
            ),
            rule_ids=[r.id for r in involved],
            rule_versions={str(r.id): r.current_version for r in involved},
            evidence_ids={
                "run_ids": [str(r) for r in cycle],
                "cycle": [str(r) for r in cycle],
            },
            judgment_basis="真实运行实例依赖边构成的有向图存在闭环（DFS 检测）。",
            impact_scope="依赖链上的运行实例将长期停在等待状态，规则无法正常执行。",
            suggested_action="人工解除循环依赖（调整规则动作参数或依赖配置）。",
            data_sufficiency="sufficient",
            confidence="high",
            statistics={"cycle_length": len(cycle), "max_chain_length": max_len},
            object_key="cycle:" + ",".join(sorted(str(r) for r in cycle)),
        ))

    # 依赖链过长
    longest, chain = _longest_chain(graph)
    if longest > max_len and chain:
        chain_rule_ids = sorted({run_rule[r] for r in chain if r in run_rule}, key=str)
        involved = [rule_map[r] for r in chain_rule_ids if r in rule_map]
        risks.append(_risk(
            brand_id=brand_id,
            risk_type="DEPENDENCY_RISK",
            category="confirmed",
            level="medium",
            title=f"依赖链过长：最长 {longest} 层（阈值 {max_len}）",
            description=(
                "依赖链层级超过阈值，链上规则"
                + "、".join(_rule_label(r) for r in involved)
                + " 的执行等待时间不可控。"
            ),
            rule_ids=[r.id for r in involved],
            rule_versions={str(r.id): r.current_version for r in involved},
            evidence_ids={"run_ids": [str(r) for r in chain]},
            judgment_basis=f"真实依赖边最长路径长度 {longest} > 阈值 {max_len}。",
            impact_scope="链路末端规则可能长时间无法执行。",
            suggested_action="人工评估是否可将部分依赖改为事件驱动或缩短链路。",
            data_sufficiency="sufficient",
            confidence="high",
            statistics={"longest_chain": longest, "threshold": max_len},
            object_key="long_chain",
        ))

    # 依赖目标失败 / 取消：导致依赖规则无法正常执行
    dep_run_ids = {dep_id for _, dep_id, _ in edges}
    dep_rows = {
        row.id: row
        for row in db.query(GrowthAutomationRun)
        .filter(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.id.in_(dep_run_ids),
        )
        .all()
    }
    blocked: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for run_id, dep_id, rule_id in edges:
        dep = dep_rows.get(dep_id)
        if dep is not None and dep.status in ("failed", "cancelled"):
            blocked[rule_id].append(dep_id)
    for rule_id, dep_ids in sorted(blocked.items(), key=lambda kv: str(kv[0])):
        rule = rule_map.get(rule_id)
        if rule is None:
            continue
        risks.append(_risk(
            brand_id=brand_id,
            risk_type="DEPENDENCY_RISK",
            category="confirmed",
            level="high",
            title=f"依赖目标异常：{_rule_label(rule)} 的依赖运行已失败或取消",
            description=(
                f"规则 {rule.name} 有 {len(dep_ids)} 个依赖运行实例处于失败或取消状态，"
                "依赖满足检查将永久无法通过。"
            ),
            rule_ids=[rule.id],
            rule_versions={str(rule.id): rule.current_version},
            evidence_ids={"dependency_run_ids": [str(d) for d in dep_ids]},
            judgment_basis="真实依赖边指向的运行实例状态为 failed / cancelled。",
            impact_scope="依赖该运行的规则实例将长期无法执行。",
            suggested_action="人工处理失败运行或调整依赖配置。",
            data_sufficiency="sufficient",
            confidence="high",
            statistics={"blocked_dependency_count": len(dep_ids)},
            object_key="blocked_deps:" + ",".join(sorted(str(d) for d in dep_ids)),
        ))

    # 停用 / 暂停依赖规则
    inactive = {
        rule.id: rule for rule in rules if rule.status != "active"
    }
    if inactive:
        for run_id, dep_id, rule_id in edges:
            dep_rule_id = run_rule.get(dep_id)
            dep_rule = inactive.get(dep_rule_id) if dep_rule_id else None
            current = rule_map.get(rule_id)
            if dep_rule is None or current is None:
                continue
            risks.append(_risk(
                brand_id=brand_id,
                risk_type="DEPENDENCY_RISK",
                category="confirmed",
                level="medium",
                title=f"依赖规则停用：{_rule_label(current)} 依赖未启用的 {_rule_label(dep_rule)}",
                description=(
                    f"规则 {current.name} 的运行依赖规则 {dep_rule.name} 的运行实例，"
                    f"但依赖规则当前状态为 {dep_rule.status}，其运行可能无法完成。"
                ),
                rule_ids=[current.id, dep_rule.id],
                rule_versions={
                    str(current.id): current.current_version,
                    str(dep_rule.id): dep_rule.current_version,
                },
                evidence_ids={
                    "run_id": str(run_id),
                    "dependency_run_id": str(dep_id),
                    "dependency_rule_status": dep_rule.status,
                },
                judgment_basis="依赖边指向的运行实例所属规则当前未处于 Active。",
                impact_scope=f"规则 {current.name} 的依赖满足率下降。",
                suggested_action="人工确认依赖规则是否应恢复启用或解除依赖。",
                data_sufficiency="sufficient",
                confidence="medium",
                statistics={"dependency_rule_status": dep_rule.status},
                object_key=f"inactive_dep:{dep_rule.id}",
            ))
    return risks


def _find_cycles(graph: dict[uuid.UUID, list[uuid.UUID]], max_cycles: int = 20) -> list[list[uuid.UUID]]:
    """DFS 检测有向图环（每个环返回一次，去重）。"""
    cycles: list[list[uuid.UUID]] = []
    seen: set[frozenset] = set()
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[uuid.UUID, int] = defaultdict(int)
    stack: list[uuid.UUID] = []

    def visit(node: uuid.UUID) -> None:
        if len(cycles) >= max_cycles:
            return
        color[node] = GRAY
        stack.append(node)
        for nxt in graph.get(node, []):
            if len(cycles) >= max_cycles:
                break
            if color[nxt] == WHITE:
                visit(nxt)
            elif color[nxt] == GRAY:
                idx = stack.index(nxt)
                cycle = stack[idx:]
                key = frozenset(cycle)
                if key not in seen:
                    seen.add(key)
                    cycles.append(list(cycle))
        stack.pop()
        color[node] = BLACK

    for node in list(graph.keys()):
        if color[node] == WHITE:
            visit(node)
    return cycles


def _longest_chain(graph: dict[uuid.UUID, list[uuid.UUID]]) -> tuple[int, list[uuid.UUID]]:
    """最长无环依赖链（有环部分按已访问截断）。"""
    memo: dict[uuid.UUID, tuple[int, list[uuid.UUID]]] = {}

    def walk(node: uuid.UUID, visiting: set[uuid.UUID]) -> tuple[int, list[uuid.UUID]]:
        if node in memo:
            return memo[node]
        if node in visiting:
            return 0, []
        best_len, best_chain = 0, []
        for nxt in graph.get(node, []):
            sub_len, sub_chain = walk(nxt, visiting | {node})
            if sub_len > best_len:
                best_len, best_chain = sub_len, sub_chain
        result = (best_len + 1, [node] + best_chain)
        memo[node] = result
        return result

    best = (0, [])
    for node in graph:
        candidate = walk(node, set())
        if candidate[0] > best[0]:
            best = candidate
    return best


# ============================================================
# 4. 执行频率风险
# ============================================================

def detect_frequency_risks(
    db: Session,
    brand_id: uuid.UUID,
    rules: list[GrowthAutomationRule],
    runs: list[GrowthAutomationRun],
    window_start: datetime,
    window_end: datetime,
    thresholds: dict[str, Any],
) -> list[dict[str, Any]]:
    if not runs:
        return []
    rule_map = {rule.id: rule for rule in rules}
    grouped = collector.runs_by_rule(runs)
    min_runs = int(thresholds.get("min_runs", 5))
    risks: list[dict[str, Any]] = []
    window_seconds = max((window_end - window_start).total_seconds(), 1)

    for rule_id, rule_runs in sorted(grouped.items(), key=lambda kv: str(kv[0])):
        rule = rule_map.get(rule_id)
        if rule is None:
            continue
        total = len(rule_runs)
        completed = [r for r in rule_runs if r.status in collector.COMPLETED_RUN_STATUSES]
        failed = [r for r in rule_runs if r.status in collector.FAILED_RUN_STATUSES]
        retried = [r for r in rule_runs if int(r.retry_count or 0) > 0]
        manual = [r for r in rule_runs if r.status == "manual_review"]
        failure_rate = ratio(len(failed), len(completed))
        retry_rate = ratio(len(retried), total)
        manual_ratio = ratio(len(manual), total)
        avg_interval = window_seconds / total / 60.0 if total else None
        burst_minutes = int(thresholds.get("high_frequency_burst_minutes", 60))
        burst_window = timedelta(minutes=max(1, burst_minutes))
        times = sorted(
            (aware(r.created_at) for r in rule_runs if r.created_at), reverse=False
        )
        burst_count = 0
        burst_start = burst_end = None
        left = 0
        for right in range(len(times)):
            while times[right] - times[left] > burst_window:
                left += 1
            if right - left + 1 > burst_count:
                burst_count = right - left + 1
                burst_start, burst_end = times[left], times[right]
        stats = {
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "run_count": total,
            "completed_run_count": len(completed),
            "failed_run_count": len(failed),
            "retried_run_count": len(retried),
            "manual_review_count": len(manual),
            "failure_rate": failure_rate,
            "failure_rate_denominator": len(completed),
            "retry_rate": retry_rate,
            "retry_rate_denominator": total,
            "manual_review_ratio": manual_ratio,
            "avg_interval_minutes": round(avg_interval, 2) if avg_interval else None,
            "burst_window_minutes": burst_minutes,
            "burst_run_count": burst_count,
            "burst_window_start": burst_start.isoformat() if burst_start else None,
            "burst_window_end": burst_end.isoformat() if burst_end else None,
        }
        base = {
            "brand_id": brand_id,
            "rule_ids": [rule.id],
            "rule_versions": {str(rule.id): rule.current_version},
            "evidence_ids": {
                "run_ids": [str(r.id) for r in rule_runs][:100],
                "run_count": total,
            },
            "statistics": stats,
            "object_key": str(rule.id),
        }

        if total < min_runs:
            risks.append(_risk(
                risk_type="EXECUTION_FREQUENCY",
                category="potential",
                level="informational",
                title=f"样本不足：{_rule_label(rule)} 窗口内仅 {total} 次运行",
                description=(
                    f"统计窗口内运行数 {total} 少于判定阈值 {min_runs}，"
                    "无法可靠判断执行频率、失败率或重试率异常。"
                ),
                judgment_basis="样本不足时不出确认结论，仅提示。",
                impact_scope="该规则的频率类风险暂无法评估。",
                suggested_action="积累更多运行数据后重新扫描。",
                data_sufficiency="insufficient",
                confidence="low",
                **base,
            ))
            continue

        high_freq = int(thresholds.get("high_frequency_runs", 30))
        min_interval = float(thresholds.get("high_frequency_min_interval_minutes", 10))
        burst_runs = int(thresholds.get("high_frequency_burst_runs", 20))
        burst_hit = burst_count >= burst_runs
        avg_hit = total >= high_freq and avg_interval is not None and avg_interval < min_interval
        if burst_hit or avg_hit:
            if burst_hit:
                basis = (
                    f"任意 {burst_minutes} 分钟滑动窗口内运行 {burst_count} 次，"
                    f"达到突发阈值 {burst_runs} 次。"
                )
                desc = (
                    f"统计窗口内运行 {total} 次，其中 {burst_minutes} 分钟滑动窗口内最多 "
                    f"{burst_count} 次（{burst_start:%Y-%m-%d %H:%M} ~ {burst_end:%Y-%m-%d %H:%M}），"
                    f"达到突发阈值 {burst_runs} 次。"
                )
            else:
                basis = f"运行数 ≥ {high_freq} 且平均间隔 < {min_interval} 分钟。"
                desc = (
                    f"统计窗口内运行 {total} 次，平均触发间隔约 {avg_interval:.1f} 分钟，"
                    f"低于阈值 {min_interval} 分钟。"
                )
            risks.append(_risk(
                risk_type="EXECUTION_FREQUENCY",
                category="confirmed",
                level="high",
                title=f"短时间高频触发：{_rule_label(rule)} 窗口内 {total} 次运行",
                description=desc,
                judgment_basis=basis,
                impact_scope="高频触发可能带来重复任务与执行积压。",
                suggested_action="人工复核触发条件范围，必要时通过 M18 仿真验证后调整。",
                data_sufficiency="sufficient",
                confidence="high",
                **base,
            ))

        fr_high = float(thresholds.get("failure_rate_high", 0.3))
        if failure_rate is not None and failure_rate >= fr_high:
            risks.append(_risk(
                risk_type="EXECUTION_FREQUENCY",
                category="confirmed",
                level="high" if failure_rate >= 0.5 else "medium",
                title=f"失败率异常：{_rule_label(rule)} 失败率 {failure_rate:.0%}",
                description=(
                    f"窗口内已完成运行 {len(completed)} 次，其中失败/人工接管 {len(failed)} 次，"
                    f"失败率 {failure_rate:.1%}，达到阈值 {fr_high:.0%}。"
                ),
                judgment_basis=(
                    "失败率 = (failed + manual_review) / (succeeded + failed + cancelled)，"
                    "分母为已完成运行实例（与 M19/M21 口径一致）。"
                ),
                impact_scope="规则执行可靠性下降，业务动作可能未按预期完成。",
                suggested_action="复核失败原因（M19 失败分析），必要时人工接管或调整动作参数。",
                data_sufficiency="sufficient",
                confidence="high",
                **base,
            ))

        rr_high = float(thresholds.get("retry_rate_high", 0.3))
        if retry_rate is not None and retry_rate >= rr_high:
            risks.append(_risk(
                risk_type="EXECUTION_FREQUENCY",
                category="confirmed",
                level="medium",
                title=f"重试率异常：{_rule_label(rule)} 重试率 {retry_rate:.0%}",
                description=(
                    f"窗口内运行 {total} 次，其中 {len(retried)} 次发生重试，"
                    f"重试率 {retry_rate:.1%}，达到阈值 {rr_high:.0%}。"
                ),
                judgment_basis="重试率 = 发生重试的运行数 / 窗口内运行总数。",
                impact_scope="大量重试会放大执行负载与重复副作用风险。",
                suggested_action="检查动作前置条件与外部依赖稳定性。",
                data_sufficiency="sufficient",
                confidence="medium",
                **base,
            ))

        mr_count = int(thresholds.get("manual_review_count", 3))
        mr_ratio = float(thresholds.get("manual_review_ratio", 0.2))
        if len(manual) >= mr_count and manual_ratio is not None and manual_ratio >= mr_ratio:
            risks.append(_risk(
                risk_type="EXECUTION_FREQUENCY",
                category="confirmed",
                level="high",
                title=f"人工接管集中：{_rule_label(rule)} 人工接管 {len(manual)} 次",
                description=(
                    f"窗口内 {total} 次运行中有 {len(manual)} 次进入人工接管，"
                    f"占比 {manual_ratio:.1%}，达到阈值 {mr_ratio:.0%}。"
                ),
                judgment_basis=(
                    f"人工接管数 ≥ {mr_count} 且占比 ≥ {mr_ratio:.0%}（分母为窗口内运行总数）。"
                ),
                impact_scope="规则长期处于人工接管状态，自动化收益下降。",
                suggested_action="人工排查接管原因，评估规则是否需要重新仿真或调整。",
                data_sufficiency="sufficient",
                confidence="high",
                **base,
            ))
    return risks


# ============================================================
# 5. 版本与证据风险
# ============================================================

def detect_version_evidence_risks(
    db: Session,
    brand_id: uuid.UUID,
    rules: list[GrowthAutomationRule],
    runs: list[GrowthAutomationRun],
) -> list[dict[str, Any]]:
    if not rules:
        return []
    rule_ids = [rule.id for rule in rules]
    versions = collector.versions_by_rule(db, brand_id, rule_ids)
    simulations = collector.latest_successful_simulations(db, brand_id, rule_ids)
    diagnostics = collector.latest_diagnostics(db, brand_id, rule_ids)
    implementations = collector.implementations_for_rules(db, brand_id, rule_ids)
    risks: list[dict[str, Any]] = []

    for rule in rules:
        current = int(rule.current_version)
        version_rows = versions.get(rule.id, {})
        base_versions = {str(rule.id): current}
        # 版本快照缺失
        if current not in version_rows:
            risks.append(_risk(
                brand_id=brand_id,
                risk_type="VERSION_EVIDENCE",
                category="confirmed",
                level="high",
                title=f"版本快照缺失：{_rule_label(rule)} 当前版本没有版本快照",
                description=(
                    f"规则当前版本 v{current} 在 growth_automation_rule_versions 中不存在，"
                    "无法追溯该版本的配置内容，运行结果不可审计。"
                ),
                rule_ids=[rule.id],
                rule_versions=base_versions,
                evidence_ids={
                    "rule_id": str(rule.id),
                    "existing_versions": sorted(version_rows.keys()),
                },
                judgment_basis="当前版本号在版本快照表中无对应记录。",
                impact_scope="该规则的所有运行与仿真证据均缺少版本依据。",
                suggested_action="人工补建版本快照（通过正式规则管理流程），系统不会自动创建。",
                data_sufficiency="sufficient",
                confidence="high",
                statistics={"current_version": current, "snapshot_versions": sorted(version_rows.keys())},
                object_key="missing_snapshot",
            ))

        sim = simulations.get(rule.id)
        if sim is not None and int(sim.rule_version) != current:
            risks.append(_risk(
                brand_id=brand_id,
                risk_type="EVIDENCE_STALE",
                category="confirmed",
                level="high",
                title=f"仿真证据过期：{_rule_label(rule)} 最近仿真对应 v{sim.rule_version}",
                description=(
                    f"最近一次成功仿真基于规则 v{sim.rule_version}，而当前规则版本为 v{current}，"
                    "旧版本仿真结果不能作为当前版本的安全证明。"
                ),
                rule_ids=[rule.id],
                rule_versions=base_versions,
                evidence_ids={
                    "simulation_id": str(sim.id),
                    "simulation_rule_version": int(sim.rule_version),
                    "current_version": current,
                },
                judgment_basis="仿真记录 rule_version ≠ 规则 current_version。",
                impact_scope="当前版本的发布缺少有效的仿真凭据。",
                suggested_action="人工在 M18 对当前版本重新仿真后再评估发布。",
                data_sufficiency="sufficient",
                confidence="high",
                statistics={
                    "simulation_rule_version": int(sim.rule_version),
                    "current_version": current,
                    "simulation_created_at": sim.created_at.isoformat() if sim.created_at else None,
                },
                object_key="stale_simulation",
            ))

        diag = diagnostics.get(rule.id)
        if diag is not None and int(diag.rule_version) != current:
            risks.append(_risk(
                brand_id=brand_id,
                risk_type="EVIDENCE_STALE",
                category="confirmed",
                level="medium",
                title=f"诊断证据过期：{_rule_label(rule)} 最近诊断对应 v{diag.rule_version}",
                description=(
                    f"最近一次诊断基于规则 v{diag.rule_version}（{diag.diagnosis_type}），"
                    f"当前规则版本为 v{current}，诊断结论已不代表当前规则状态。"
                ),
                rule_ids=[rule.id],
                rule_versions=base_versions,
                evidence_ids={
                    "diagnostic_id": str(diag.id),
                    "diagnostic_rule_version": int(diag.rule_version),
                    "current_version": current,
                },
                judgment_basis="诊断记录 rule_version ≠ 规则 current_version。",
                impact_scope="基于旧版本的优化建议可能已不适用。",
                suggested_action="人工在 M21 对当前版本重新诊断。",
                data_sufficiency="sufficient",
                confidence="high",
                statistics={
                    "diagnostic_rule_version": int(diag.rule_version),
                    "current_version": current,
                    "diagnosis_type": diag.diagnosis_type,
                },
                object_key="stale_diagnostic",
            ))

        for impl in implementations.get(rule.id, []):
            comparison = collector.latest_comparison(db, impl.id)
            if comparison is None:
                continue
            if int(comparison.implemented_rule_version) != current:
                risks.append(_risk(
                    brand_id=brand_id,
                    risk_type="EVIDENCE_STALE",
                    category="confirmed",
                    level="medium",
                    title=(
                        f"M22 复盘失效：{_rule_label(rule)} 实施复盘对应 "
                        f"v{comparison.implemented_rule_version}"
                    ),
                    description=(
                        f"实施记录 {impl.id} 的效果复盘基于 v{comparison.implemented_rule_version}，"
                        f"当前规则版本为 v{current}，复盘结论已失效。"
                    ),
                    rule_ids=[rule.id],
                    rule_versions=base_versions,
                    evidence_ids={
                        "implementation_id": str(impl.id),
                        "comparison_id": str(comparison.id),
                        "comparison_rule_version": int(comparison.implemented_rule_version),
                        "current_version": current,
                    },
                    judgment_basis="M22 复盘快照 implemented_rule_version ≠ 规则 current_version。",
                    impact_scope="复盘结论不可用于当前版本的治理决策。",
                    suggested_action="人工在 M22 重新生成复盘快照。",
                    data_sufficiency="sufficient",
                    confidence="high",
                    statistics={
                        "comparison_rule_version": int(comparison.implemented_rule_version),
                        "current_version": current,
                        "comparison_status": comparison.comparison_status,
                    },
                    object_key=f"stale_comparison:{impl.id}",
                ))
            break

    # 运行版本漂移
    drift: dict[uuid.UUID, set[int]] = defaultdict(set)
    for run in runs:
        drift[run.rule_id].add(int(run.rule_version))
    rule_map = {rule.id: rule for rule in rules}
    for rule_id, run_versions in sorted(drift.items(), key=lambda kv: str(kv[0])):
        rule = rule_map.get(rule_id)
        if rule is None:
            continue
        if run_versions - {int(rule.current_version)}:
            risks.append(_risk(
                brand_id=brand_id,
                risk_type="VERSION_EVIDENCE",
                category="confirmed",
                level="medium",
                title=f"运行版本不一致：{_rule_label(rule)} 窗口内出现旧版本运行",
                description=(
                    f"统计窗口内该规则的运行实例使用了版本 "
                    + "、".join(f"v{v}" for v in sorted(run_versions))
                    + f"，当前规则版本为 v{rule.current_version}。"
                ),
                rule_ids=[rule.id],
                rule_versions={str(rule.id): rule.current_version},
                evidence_ids={
                    "run_versions": sorted(run_versions),
                    "run_ids": [str(r.id) for r in runs if r.rule_id == rule_id][:100],
                },
                judgment_basis="窗口内运行实例 rule_version 集合包含非当前版本。",
                impact_scope="旧版本运行结果与当前版本配置不一致，分析结论可能失真。",
                suggested_action="人工确认旧版本运行是否应终止，并对当前版本重新诊断。",
                data_sufficiency="sufficient",
                confidence="high",
                statistics={
                    "run_versions": sorted(run_versions),
                    "current_version": int(rule.current_version),
                },
                object_key="version_drift",
            ))
    return risks


# ============================================================
# 6. 业务转化异常（运行正常但转化异常）
# ============================================================

def detect_conversion_risks(
    db: Session,
    brand_id: uuid.UUID,
    rules: list[GrowthAutomationRule],
    runs: list[GrowthAutomationRun],
    window_start: datetime,
    window_end: datetime,
    thresholds: dict[str, Any],
) -> list[dict[str, Any]]:
    from app.models.automation_conversion import AutomationConversionLink

    if not runs:
        return []
    rule_map = {rule.id: rule for rule in rules}
    run_ids = [run.id for run in runs]
    links = db.query(AutomationConversionLink).filter(
        AutomationConversionLink.brand_id == brand_id,
        AutomationConversionLink.automation_run_id.in_(run_ids),
    ).all()
    converted_runs: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    link_ids: dict[uuid.UUID, list[str]] = defaultdict(list)
    for link in links:
        converted_runs[link.automation_run_id].add(link.id)
        link_ids[link.automation_run_id].append(str(link.id))

    min_runs = int(thresholds.get("conversion_anomaly_min_runs", 10))
    grouped = collector.runs_by_rule(runs)
    midpoint = window_start + (window_end - window_start) / 2
    risks: list[dict[str, Any]] = []
    for rule_id, rule_runs in sorted(grouped.items(), key=lambda kv: str(kv[0])):
        rule = rule_map.get(rule_id)
        if rule is None or len(rule_runs) < min_runs:
            continue
        failed = [r for r in rule_runs if r.status in collector.FAILED_RUN_STATUSES]
        failure_rate = ratio(len(failed), len(rule_runs))
        if failure_rate is None or failure_rate > 0.1:
            continue
        early = [r for r in rule_runs if r.created_at and r.created_at < midpoint]
        late = [r for r in rule_runs if r.created_at and r.created_at >= midpoint]
        early_conv = sum(1 for r in early if r.id in converted_runs)
        late_conv = sum(1 for r in late if r.id in converted_runs)
        early_rate = ratio(early_conv, len(early))
        late_rate = ratio(late_conv, len(late))
        if early_rate is None or late_rate is None:
            continue
        min_sample = int(thresholds.get("min_conversion_sample", 3))
        drop = float(thresholds.get("conversion_drop_ratio", 0.2))
        if early_conv < min_sample or (early_rate - late_rate) < drop:
            continue
        evidence_links = [
            lid for r in rule_runs for lid in link_ids.get(r.id, [])
        ]
        risks.append(_risk(
            brand_id=brand_id,
            risk_type="CONVERSION_ANOMALY",
            category="potential",
            level="medium",
            title=f"转化异常：{_rule_label(rule)} 运行正常但关联转化率下降",
            description=(
                f"窗口后半段运行 {len(late)} 次中可归因转化 {late_conv} 次（{late_rate:.1%}），"
                f"前半段 {len(early)} 次中 {early_conv} 次（{early_rate:.1%}），"
                f"下降 {early_rate - late_rate:.1%}。"
            ),
            rule_ids=[rule.id],
            rule_versions={str(rule.id): rule.current_version},
            evidence_ids={
                "run_ids": [str(r.id) for r in rule_runs][:100],
                "conversion_link_ids": evidence_links[:100],
                "converted_run_ids": [str(r.id) for r in rule_runs if r.id in converted_runs][:100],
            },
            judgment_basis=(
                "运行失败率正常（≤10%），但前后半窗口可归因转化占比下降超过阈值；"
                "关联存在不代表因果，需人工进一步诊断。"
            ),
            impact_scope="规则运行正常但业务产出下降，可能触发条件或动作范围不再适配业务。",
            suggested_action="人工在 M20/M21 复核业务关联，并请求重新诊断。",
            data_sufficiency="sufficient" if late_conv >= min_sample else "partial",
            confidence="medium",
            statistics={
                "window_midpoint": midpoint.isoformat(),
                "early_run_count": len(early),
                "late_run_count": len(late),
                "early_conversion_count": early_conv,
                "late_conversion_count": late_conv,
                "early_conversion_rate": early_rate,
                "late_conversion_rate": late_rate,
                "drop": round(early_rate - late_rate, 4),
                "drop_threshold": drop,
                "failure_rate": failure_rate,
            },
            object_key=str(rule.id),
        ))
    return risks


def detect_all(
    db: Session,
    brand_id: uuid.UUID,
    rules: list[GrowthAutomationRule],
    runs: list[GrowthAutomationRun],
    window_start: datetime,
    window_end: datetime,
    thresholds: dict[str, Any],
) -> list[dict[str, Any]]:
    """执行全部检测项，返回风险列表（含确认 / 潜在 / 仅重叠分类）。"""
    risks: list[dict[str, Any]] = []
    risks.extend(detect_trigger_overlap(rules, runs, thresholds))
    risks.extend(detect_action_conflicts(db, brand_id, rules, runs, thresholds))
    risks.extend(detect_dependency_risks(db, brand_id, rules, thresholds))
    risks.extend(
        detect_frequency_risks(db, brand_id, rules, runs, window_start, window_end, thresholds)
    )
    risks.extend(detect_version_evidence_risks(db, brand_id, rules, runs))
    risks.extend(
        detect_conversion_risks(db, brand_id, rules, runs, window_start, window_end, thresholds)
    )
    order = {level: idx for idx, level in enumerate(reversed(_LEVEL_ORDER))}
    risks.sort(key=lambda r: (order.get(r["risk_level"], 99), r["risk_type"], r["title"]))
    return risks
