"""P4-M23 治理数据采集（只读）。

只读 M17-M22 真实数据，不做任何写入：
- 规则与规则版本快照（M17）
- 运行实例 / 动作回执 / 依赖（M17）
- 仿真记录（M18）
- 诊断与建议（M21）
- M22 实施记录与复盘快照
- M16 任务（仅按稳定 external_reference 关联，绝不按标题/创建人/时间猜测）
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.automation_diagnostics import (
    AutomationDiagnostic,
    AutomationDiagnosticRecommendation,
)
from app.models.automation_governance import AutomationGovernanceScan
from app.models.automation_optimization import (
    AutomationOptimizationComparison,
    AutomationOptimizationImplementation,
)
from app.models.growth_automation import (
    GrowthAutomationDependency,
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
    GrowthAutomationRun,
    GrowthAutomationSimulation,
)
from app.models.growth_execution import GrowthExecutionTask

# 已结束运行（失败率 / 重试率分母口径与 M19/M21 一致）
COMPLETED_RUN_STATUSES = ("succeeded", "failed", "cancelled")
FAILED_RUN_STATUSES = ("failed", "manual_review")


def versions_by_rule(
    db: Session, brand_id: uuid.UUID, rule_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[int, GrowthAutomationRuleVersion]]:
    """规则版本快照（{rule_id: {version: row}}）。"""
    if not rule_ids:
        return {}
    rows = db.scalars(
        select(GrowthAutomationRuleVersion).where(
            GrowthAutomationRuleVersion.brand_id == brand_id,
            GrowthAutomationRuleVersion.rule_id.in_(rule_ids),
        )
    ).all()
    result: dict[uuid.UUID, dict[int, GrowthAutomationRuleVersion]] = {}
    for row in rows:
        result.setdefault(row.rule_id, {})[int(row.version)] = row
    return result


def runs_in_window(
    db: Session,
    brand_id: uuid.UUID,
    start: datetime,
    end: datetime,
    rule_ids: list[uuid.UUID] | None = None,
) -> list[GrowthAutomationRun]:
    """统计窗口内的运行实例（真实数据，窗口左闭右开）。"""
    stmt = select(GrowthAutomationRun).where(
        GrowthAutomationRun.brand_id == brand_id,
        GrowthAutomationRun.created_at >= start,
        GrowthAutomationRun.created_at < end,
    )
    if rule_ids:
        stmt = stmt.where(GrowthAutomationRun.rule_id.in_(rule_ids))
    return list(db.scalars(stmt.order_by(GrowthAutomationRun.created_at.asc())).all())


def latest_successful_simulations(
    db: Session, brand_id: uuid.UUID, rule_ids: list[uuid.UUID]
) -> dict[uuid.UUID, GrowthAutomationSimulation]:
    """每条规则最近一次成功仿真（M18）。"""
    if not rule_ids:
        return {}
    rows = db.scalars(
        select(GrowthAutomationSimulation)
        .where(
            GrowthAutomationSimulation.brand_id == brand_id,
            GrowthAutomationSimulation.rule_id.in_(rule_ids),
            GrowthAutomationSimulation.simulation_status == "completed",
        )
        .order_by(GrowthAutomationSimulation.created_at.desc())
    ).all()
    latest: dict[uuid.UUID, GrowthAutomationSimulation] = {}
    for row in rows:
        latest.setdefault(row.rule_id, row)
    return latest


def latest_diagnostics(
    db: Session, brand_id: uuid.UUID, rule_ids: list[uuid.UUID]
) -> dict[uuid.UUID, AutomationDiagnostic]:
    """每条规则最近一次诊断（M21，跨诊断类型取最新）。"""
    if not rule_ids:
        return {}
    rows = db.scalars(
        select(AutomationDiagnostic)
        .where(
            AutomationDiagnostic.brand_id == brand_id,
            AutomationDiagnostic.rule_id.in_(rule_ids),
        )
        .order_by(AutomationDiagnostic.created_at.desc())
    ).all()
    latest: dict[uuid.UUID, AutomationDiagnostic] = {}
    for row in rows:
        latest.setdefault(row.rule_id, row)
    return latest


def implementations_for_rules(
    db: Session, brand_id: uuid.UUID, rule_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[AutomationOptimizationImplementation]]:
    """M22 实施记录（按规则分组，最新在前）。"""
    if not rule_ids:
        return {}
    rows = db.scalars(
        select(AutomationOptimizationImplementation)
        .where(
            AutomationOptimizationImplementation.brand_id == brand_id,
            AutomationOptimizationImplementation.rule_id.in_(rule_ids),
        )
        .order_by(AutomationOptimizationImplementation.created_at.desc())
    ).all()
    result: dict[uuid.UUID, list[AutomationOptimizationImplementation]] = {}
    for row in rows:
        result.setdefault(row.rule_id, []).append(row)
    return result


def latest_comparison(
    db: Session, implementation_id: uuid.UUID
) -> AutomationOptimizationComparison | None:
    return db.scalar(
        select(AutomationOptimizationComparison)
        .where(AutomationOptimizationComparison.implementation_id == implementation_id)
        .order_by(AutomationOptimizationComparison.created_at.desc())
        .limit(1)
    )


def accepted_recommendations(
    db: Session, brand_id: uuid.UUID, rule_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[AutomationDiagnosticRecommendation]]:
    """M21 已接受建议（供治理问题关联）。"""
    if not rule_ids:
        return {}
    rows = db.scalars(
        select(AutomationDiagnosticRecommendation)
        .where(
            AutomationDiagnosticRecommendation.brand_id == brand_id,
            AutomationDiagnosticRecommendation.rule_id.in_(rule_ids),
            AutomationDiagnosticRecommendation.status.in_(("accepted", "implemented")),
        )
        .order_by(AutomationDiagnosticRecommendation.created_at.desc())
    ).all()
    result: dict[uuid.UUID, list[AutomationDiagnosticRecommendation]] = {}
    for row in rows:
        result.setdefault(row.rule_id, []).append(row)
    return result


def runs_by_rule(runs: list[GrowthAutomationRun]) -> dict[uuid.UUID, list[GrowthAutomationRun]]:
    grouped: dict[uuid.UUID, list[GrowthAutomationRun]] = {}
    for run in runs:
        grouped.setdefault(run.rule_id, []).append(run)
    return grouped


def run_event_pairs(
    db: Session, brand_id: uuid.UUID, run_ids: list[uuid.UUID]
) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]]:
    """运行实例 → (event_id, rule_id, run_id)；仅统计有真实事件的运行。

    同一事件被多条规则命中会产生多个运行实例（M17 幂等键 event:rule:version），
    这是「重复触发」的唯一可信证据来源（不是按触发事件类型猜测）。
    """
    if not run_ids:
        return []
    rows = db.execute(
        select(
            GrowthAutomationRun.event_id,
            GrowthAutomationRun.rule_id,
            GrowthAutomationRun.id,
        ).where(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.id.in_(run_ids),
            GrowthAutomationRun.event_id.is_not(None),
        )
    ).all()
    return [(row[0], row[1], row[2]) for row in rows]


def dependency_edges(
    db: Session, brand_id: uuid.UUID
) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]]:
    """依赖边：返回 (run_id, depends_on_run_id, rule_id_of_run) 列表。"""
    rows = db.execute(
        select(
            GrowthAutomationDependency.run_id,
            GrowthAutomationDependency.depends_on_run_id,
            GrowthAutomationRun.rule_id,
        )
        .join(GrowthAutomationRun, GrowthAutomationRun.id == GrowthAutomationDependency.run_id)
        .where(
            GrowthAutomationDependency.brand_id == brand_id,
            GrowthAutomationRun.brand_id == brand_id,
        )
    ).all()
    return [(row[0], row[1], row[2]) for row in rows]


def tasks_created_by_runs(
    db: Session, brand_id: uuid.UUID, run_ids: list[uuid.UUID]
) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID | None, str]]:
    """按稳定 external_reference（auto:<run_id>:...）取回运行实例创建的任务。

    返回 (task_id, run_id, plan_id, task_type)。绝不按标题/创建人/时间猜测关联。
    """
    if not run_ids:
        return []
    refs = {}
    for run_id in run_ids:
        refs[f"auto:{run_id}:task"] = run_id
        for seq in range(1, 21):
            refs[f"auto:{run_id}:{seq}"] = run_id
    rows = db.execute(
        select(
            GrowthExecutionTask.id,
            GrowthExecutionTask.external_reference,
            GrowthExecutionTask.execution_plan_id,
            GrowthExecutionTask.task_type,
        ).where(
            GrowthExecutionTask.brand_id == brand_id,
            GrowthExecutionTask.external_reference.in_(list(refs.keys())),
        )
    ).all()
    result = []
    for row in rows:
        result.append((row[0], refs[row[1]], row[2], row[3]))
    return result


def scan_count(db: Session, brand_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count(AutomationGovernanceScan.id)).where(
                AutomationGovernanceScan.brand_id == brand_id
            )
        )
        or 0
    )


def rules_payload(rules: list[GrowthAutomationRule]) -> dict[str, Any]:
    return {str(rule.id): int(rule.current_version) for rule in rules}
