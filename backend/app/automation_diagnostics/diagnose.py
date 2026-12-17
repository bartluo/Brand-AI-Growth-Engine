"""P4-M21 自动化规则效果诊断与优化建议生成引擎。

边界（必须遵守）：
- 诊断只读 M17-M20 数据并生成诊断记录与建议，绝不修改规则配置、触发条件、
  动作参数、规则状态，不自动创建任务、不投放、不扣款、不批准内容；
- 建议由人工审核并执行：人工接受建议不等于系统自动修改规则；
- 诊断必须基于真实证据：样本不足输出 `insufficient_data`，无法计算输出
  `not_computable` 并给出明确原因，绝不强行给出好坏结论；
- 不同规则、规则版本、归因模型隔离；同一转化去重；任务产出 ≠ 转化；
  关联覆盖率 ≠ 转化率；关联 ≠ 因果；诊断结论不得表述为已证明的因果；
- 历史诊断不覆盖：同一 (rule_id, rule_version, diagnosis_type, window_start,
  window_end) 幂等返回既有记录；建议同诊断下同类型只生成一次；
- 每条建议携带：问题、真实证据、影响范围、措施、原因、风险提示、数据充分性、
  规则与版本。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.automation_diagnostics.stats import (
    collect_baseline_run_stats,
    collect_linkage_stats,
    collect_run_stats,
    collect_task_stats,
    merge_thresholds,
    resolve_diagnosis_window,
)
from app.models.automation_diagnostics import (
    AutomationDiagnostic,
    AutomationDiagnosticRecommendation,
)
from app.models.growth_automation import (
    GrowthAutomationRule,
    GrowthAutomationRun,
    GrowthAutomationSimulation,
)
from app.models.automation_conversion import AutomationConversionLink
from app.models.tracking import ATTRIBUTION_MODELS

DIAGNOSIS_TYPES = (
    "execution_reliability",
    "task_performance",
    "business_linkage",
    "data_quality",
)

# 失败类状态（与 stats 一致，诊断建议按真实 failure_class 归类）
FAILED_RUN_STATUSES = ("failed", "manual_review")

DIAGNOSIS_TYPE_LABELS: dict[str, str] = {
    "execution_reliability": "执行可靠性",
    "task_performance": "任务执行表现",
    "business_linkage": "业务关联表现",
    "data_quality": "数据质量",
}

CONCLUSION_LABELS: dict[str, str] = {
    "normal": "正常",
    "attention": "需关注",
    "critical": "严重",
    "insufficient_data": "数据不足（不做好坏结论）",
    "not_computable": "不可计算",
}

SEVERITY_BY_CONCLUSION: dict[str, str] = {
    "normal": "info",
    "attention": "warning",
    "critical": "critical",
    "insufficient_data": "info",
    "not_computable": "info",
}


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def _resolve_brand(auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _local(value: datetime | None, offset_minutes: int) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone(timedelta(minutes=offset_minutes))).isoformat()


def load_rule(db: Session, auth: Any, rule_id: uuid.UUID) -> GrowthAutomationRule:
    rule = db.get(GrowthAutomationRule, rule_id)
    if rule is None:
        _raise(404, "RULE_NOT_FOUND", "规则不存在")
    _resolve_brand(auth, rule.brand_id)
    return rule


def _last_simulation_for_version(
    db: Session, brand_id: uuid.UUID, rule_id: uuid.UUID, version: int
) -> GrowthAutomationSimulation | None:
    """该规则在指定版本下最近一次已完成的仿真记录（M18，真实数据）。"""
    return db.scalar(
        select(GrowthAutomationSimulation)
        .where(
            GrowthAutomationSimulation.brand_id == brand_id,
            GrowthAutomationSimulation.rule_id == rule_id,
            GrowthAutomationSimulation.rule_version == version,
            GrowthAutomationSimulation.simulation_status == "completed",
        )
        .order_by(GrowthAutomationSimulation.created_at.desc())
        .limit(1)
    )


def _any_completed_simulation(
    db: Session, brand_id: uuid.UUID, rule_id: uuid.UUID
) -> GrowthAutomationSimulation | None:
    return db.scalar(
        select(GrowthAutomationSimulation)
        .where(
            GrowthAutomationSimulation.brand_id == brand_id,
            GrowthAutomationSimulation.rule_id == rule_id,
            GrowthAutomationSimulation.simulation_status == "completed",
        )
        .order_by(GrowthAutomationSimulation.created_at.desc())
        .limit(1)
    )


def _conclusion_data(
    status: str,
    severity: str,
    conclusion: str,
    evidence_summary: dict[str, Any],
    linked_record_ids: dict[str, Any],
    data_sufficiency: str,
    insufficiency_reason: str | None,
) -> dict[str, Any]:
    return {
        "conclusion_status": status,
        "severity": severity,
        "conclusion": conclusion,
        "evidence_summary": evidence_summary,
        "linked_record_ids": linked_record_ids,
        "data_sufficiency": data_sufficiency,
        "insufficiency_reason": insufficiency_reason,
    }


# ============================================================
# 各诊断维度的结论生成（真实证据 + 阈值驱动）
# ============================================================


def _diagnose_execution_reliability(
    stats: dict[str, Any],
    baseline: dict[str, Any],
    thresholds: dict[str, Any],
    offset: int,
) -> dict[str, Any]:
    run_total = stats["run_total"]
    min_runs = int(thresholds["min_runs"])
    if run_total == 0:
        return _conclusion_data(
            "not_computable",
            "info",
            "窗口内没有该规则的运行实例，执行可靠性不可计算（无样本，不做好坏结论）。",
            {"run_total": 0, "thresholds": {"min_runs": min_runs}, "reason": "窗口内无运行数据"},
            {"run_ids": [], "receipt_ids": []},
            "insufficient",
            "统计窗口内没有该规则的运行实例，执行可靠性不可计算",
        )
    if run_total < min_runs:
        return _conclusion_data(
            "insufficient_data",
            "info",
            f"运行样本不足（{run_total} < {min_runs}），不做执行可靠性好坏结论。",
            {"run_total": run_total, "thresholds": {"min_runs": min_runs}},
            {"run_ids": stats["run_ids"]},
            "insufficient",
            f"运行样本不足（{run_total} < {min_runs}）",
        )

    succeeded = stats["succeeded"]
    failed = stats["failed"]
    completed = stats["completed"]
    success_rate = stats["success_rate"]
    failure_rate = stats["failure_rate"]
    retry_rate = stats["retry_rate"]
    consecutive = int(thresholds["consecutive_failures"])

    reasons: list[str] = []
    status = "normal"
    # 持续失败（窗口内失败数 ≥ 阈值且零成功）
    zero_success = succeeded == 0 and failed >= consecutive
    # 失败率异常（分母为已完成运行实例）
    failure_high = failure_rate is not None and failure_rate >= float(thresholds["failure_rate_high"])
    # 近期失败率明显抬升（与上一等长基准期比较，两期样本均 ≥ min_runs）
    uplift = False
    base_completed = baseline["completed"]
    base_failed = baseline["failed"]
    base_rate = None
    if base_completed >= min_runs:
        base_rate = round(base_failed / base_completed, 4)
        if (
            failure_rate is not None
            and failure_rate >= float(thresholds["failure_rate_high"])
            and failure_rate - base_rate >= float(thresholds["failure_rate_uplift"])
        ):
            uplift = True

    if failure_high or zero_success:
        status = "critical"
        reasons.append(
            f"窗口内运行失败率 {failure_rate}（≥ {thresholds['failure_rate_high']}）"
            if failure_high
            else f"窗口内失败 {failed} 次且零成功（≥ {consecutive}）"
        )
    if uplift:
        status = "critical" if status == "normal" else status
        reasons.append(
            f"失败率较基准期（{base_rate}）明显抬升（≥ {thresholds['failure_rate_uplift']} 个百分点）"
        )
    if retry_rate is not None and retry_rate >= float(thresholds["retry_rate_high"]):
        status = "attention" if status == "normal" else status
        reasons.append(
            f"重试率 {retry_rate}（≥ {thresholds['retry_rate_high']}，分母为窗口内运行总数 {run_total}）"
        )
    # 失败原因集中度
    failure_classes = stats["failure_classes"]
    concentrated = None
    if failure_classes and failed > 0:
        top_class, top_count = max(failure_classes.items(), key=lambda item: item[1])
        if top_count / failed >= float(thresholds["failure_class_top1_ratio"]):
            concentrated = top_class

    if status == "normal":
        conclusion = (
            f"执行可靠性正常：窗口内运行 {run_total} 次，成功率 {success_rate}"
            f"（{succeeded}/{completed}），失败率 {failure_rate}（{failed}/{completed}），"
            f"重试率 {retry_rate}（{stats['retried_runs']}/{run_total}）。"
        )
    elif status == "critical":
        conclusion = (
            f"执行可靠性严重异常：{'；'.join(reasons)}。"
            f"窗口内运行 {run_total} 次，成功率 {success_rate}，失败率 {failure_rate}"
            f"（分母为已完成运行实例 {completed}）。建议人工复核并在仿真中验证后决定是否暂停。"
        )
    else:
        conclusion = (
            f"执行可靠性需关注：{'；'.join(reasons)}。"
            f"窗口内运行 {run_total} 次，成功率 {success_rate}，失败率 {failure_rate}。"
        )
    if concentrated:
        conclusion += f" 失败原因集中于「{concentrated}」（占比 ≥ {thresholds['failure_class_top1_ratio']}）。"

    evidence_summary = {
        "run_total": run_total,
        "succeeded": succeeded,
        "failed": failed,
        "manual_review": stats["manual_review"],
        "cancelled": stats["cancelled"],
        "completed": completed,
        "success_rate": success_rate,
        "failure_rate": failure_rate,
        "retry_rate": retry_rate,
        "retried_runs": stats["retried_runs"],
        "retry_total": stats["retry_total"],
        "failure_classes": failure_classes,
        "concentrated_failure_class": concentrated,
        "baseline": {
            "completed": base_completed,
            "failed": base_failed,
            "failure_rate": base_rate,
            "window": baseline.get("baseline_window"),
        },
        "thresholds_used": {
            "failure_rate_high": thresholds["failure_rate_high"],
            "failure_rate_uplift": thresholds["failure_rate_uplift"],
            "retry_rate_high": thresholds["retry_rate_high"],
            "consecutive_failures": thresholds["consecutive_failures"],
            "failure_class_top1_ratio": thresholds["failure_class_top1_ratio"],
        },
        "denominators": {
            "success_rate": "已完成运行实例（succeeded + failed + cancelled）",
            "failure_rate": "已完成运行实例（succeeded + failed + cancelled）",
            "retry_rate": "窗口内运行总数",
        },
    }
    linked_record_ids = {
        "run_ids": stats["run_ids"],
        "failed_run_ids": stats["failed_run_ids"],
    }
    return _conclusion_data(
        status, SEVERITY_BY_CONCLUSION[status], conclusion, evidence_summary,
        linked_record_ids, "sufficient", None,
    )


def _diagnose_task_performance(
    stats: dict[str, Any],
    task_stats: dict[str, Any],
    thresholds: dict[str, Any],
    offset: int,
) -> dict[str, Any]:
    run_total = stats["run_total"]
    min_runs = int(thresholds["min_runs"])
    if run_total == 0:
        return _conclusion_data(
            "not_computable",
            "info",
            "窗口内没有该规则的运行实例，任务执行表现不可计算（无样本，不做好坏结论）。",
            {"run_total": 0, "thresholds": {"min_runs": min_runs}, "reason": "窗口内无运行数据"},
            {"run_ids": [], "task_ids": []},
            "insufficient",
            "统计窗口内没有该规则的运行实例，任务执行表现不可计算",
        )
    if run_total < min_runs:
        return _conclusion_data(
            "insufficient_data",
            "info",
            f"运行样本不足（{run_total} < {min_runs}），不做任务表现好坏结论。",
            {"run_total": run_total, "task_total": task_stats["task_total"],
             "thresholds": {"min_runs": min_runs}},
            {"run_ids": stats["run_ids"], "task_ids": task_stats["task_ids"]},
            "insufficient",
            f"运行样本不足（{run_total} < {min_runs}）",
        )

    task_total = task_stats["task_total"]
    completed = task_stats["completed"]
    cancelled = task_stats["cancelled"]
    open_tasks = task_stats["open"]
    long_unfinished = task_stats["long_unfinished_count"]
    completion_rate = task_stats["completion_rate"]

    reasons: list[str] = []
    status = "normal"
    # 频繁触发但无任务产出
    if task_total == 0 and run_total >= int(thresholds["no_task_min_runs"]):
        status = "attention"
        reasons.append(
            f"窗口内运行 {run_total} 次（≥ {thresholds['no_task_min_runs']}）但无可归因任务产出"
        )
    # 长期未完成任务
    if long_unfinished > 0:
        status = "attention" if status == "normal" else status
        reasons.append(
            f"存在 {long_unfinished} 个创建超过 {thresholds['task_long_unfinished_days']} 天仍未完成的任务"
        )
    # 任务完成率偏低
    if (
        task_total >= min_runs
        and completion_rate is not None
        and completion_rate < float(thresholds["task_completion_low"])
    ):
        status = "attention" if status == "normal" else status
        reasons.append(
            f"任务完成率 {completion_rate}（< {thresholds['task_completion_low']}，"
            f"分母为已完成+已取消任务 {completed + cancelled}）"
        )

    if status == "normal":
        conclusion = (
            f"任务执行表现正常：窗口内可归因任务 {task_total} 个，完成 {completed}，"
            f"取消 {cancelled}，未关闭 {open_tasks}，长期未完成 {long_unfinished}。"
        )
    else:
        conclusion = (
            f"任务执行表现需关注：{'；'.join(reasons)}。"
            "任务产出数量与完成情况来自可归因任务（M17 稳定外部引用），"
            "任务产出 ≠ 业务转化，不得将任务完成数量当作转化数量。"
        )

    evidence_summary = {
        "run_total": run_total,
        "task_total": task_total,
        "status_counts": task_stats["status_counts"],
        "completed": completed,
        "cancelled": cancelled,
        "open": open_tasks,
        "pending": task_stats["pending"],
        "in_progress": task_stats["in_progress"],
        "blocked": task_stats["blocked"],
        "review_required": task_stats["review_required"],
        "completion_rate": completion_rate,
        "long_unfinished_count": long_unfinished,
        "thresholds_used": {
            "no_task_min_runs": thresholds["no_task_min_runs"],
            "task_completion_low": thresholds["task_completion_low"],
            "task_long_unfinished_days": thresholds["task_long_unfinished_days"],
        },
        "metric_notes": [
            "任务归属只使用 run.execution_task_id 显式外键与 auto:<run_id>:... 稳定外部引用",
            "任务完成数量是自动化创建任务的执行表现，不是业务转化数量",
            "长期未完成（积压）统计口径为全部未关闭任务，不受统计窗口起点限制",
        ],
    }
    linked_record_ids = {
        "run_ids": stats["run_ids"],
        "task_ids": task_stats["task_ids"],
        "long_unfinished_task_ids": task_stats["long_unfinished_task_ids"],
    }
    return _conclusion_data(
        status, SEVERITY_BY_CONCLUSION[status], conclusion, evidence_summary,
        linked_record_ids, "sufficient", None,
    )


def _diagnose_business_linkage(
    stats: dict[str, Any],
    linkage: dict[str, Any],
    thresholds: dict[str, Any],
    offset: int,
) -> dict[str, Any]:
    run_total = stats["run_total"]
    min_runs = int(thresholds["min_runs"])
    if run_total == 0:
        return _conclusion_data(
            "not_computable",
            "info",
            "窗口内没有该规则的运行实例，业务关联表现不可计算（无样本，不做好坏结论）。",
            {"run_total": 0, "reason": "窗口内无运行数据"},
            {"run_ids": [], "link_ids": [], "conversion_event_ids": []},
            "insufficient",
            "统计窗口内没有该规则的运行实例，业务关联表现不可计算",
        )
    if run_total < min_runs:
        return _conclusion_data(
            "insufficient_data",
            "info",
            f"运行样本不足（{run_total} < {min_runs}），不做业务关联好坏结论。",
            {"run_total": run_total, "thresholds": {"min_runs": min_runs}},
            {"run_ids": stats["run_ids"]},
            "insufficient",
            f"运行样本不足（{run_total} < {min_runs}）",
        )

    per_model = linkage["per_model"]
    # 逐归因模型独立判断，绝不混合模型
    model_statuses: dict[str, str] = {}
    model_notes: dict[str, str] = {}
    for model in ATTRIBUTION_MODELS:
        m = per_model[model]
        coverage = m["linkage_coverage"]
        conversions = m["attributable_conversions"]
        total_conversions = m["total_conversions"]
        if coverage is not None and coverage < float(thresholds["linkage_coverage_low"]):
            # 运行样本充足时关联覆盖率是确定可计算的事实（分母为窗口内运行数），
            # 转化样本不足只影响「转化侧」结论，不能掩盖「多数运行无显式关联」这一事实。
            model_statuses[model] = "attention"
            model_notes[model] = f"运行关联覆盖率 {coverage}（< {thresholds['linkage_coverage_low']}）"
            if total_conversions < int(thresholds["min_conversion_sample"]):
                model_notes[model] += (
                    f"；该模型窗口内转化样本不足（{total_conversions} < "
                    f"{thresholds['min_conversion_sample']}），不评价转化效果"
                )
        elif total_conversions < int(thresholds["min_conversion_sample"]):
            model_statuses[model] = "insufficient_data"
            model_notes[model] = (
                f"窗口内该模型转化样本不足（{total_conversions} < "
                f"{thresholds['min_conversion_sample']}），不做关联结论"
            )
        elif (
            conversions == 0
            and run_total >= int(thresholds["no_conversion_min_runs"])
        ):
            model_statuses[model] = "attention"
            model_notes[model] = (
                f"运行 {run_total} 次（≥ {thresholds['no_conversion_min_runs']}）但无可归因转化证据"
            )
        else:
            model_statuses[model] = "normal"
            model_notes[model] = "正常"

    if "attention" in model_statuses.values():
        status = "attention"
    elif all(s == "insufficient_data" for s in model_statuses.values()):
        status = "insufficient_data"
    elif all(s == "normal" for s in model_statuses.values()):
        status = "normal"
    else:
        status = "attention"

    if status == "normal":
        conclusion = (
            "业务关联表现正常：各归因模型下运行关联覆盖率与可归因转化证据符合阈值"
            "（覆盖率是运行关联覆盖率，不是转化率；关联存在不代表因果关系）。"
        )
    elif status == "attention":
        detail = "；".join(
            f"{model}: {model_notes[model]}" for model in ATTRIBUTION_MODELS
            if model_statuses[model] != "normal"
        )
        conclusion = (
            f"业务关联表现需关注：{detail}。"
            "运行与转化的关联使用 M20 显式证据（共享资产/活动的可证明关联），"
            "不使用时间接近、标题相似等弱关系猜测转化；关联覆盖率 ≠ 转化率。"
        )
    else:
        conclusion = (
            "业务关联表现数据不足：各归因模型窗口内转化样本不足，不做关联好坏结论"
            "（数据缺失不表示规则无效）。"
        )

    evidence_summary = {
        "per_model": {
            model: {
                "run_total": per_model[model]["run_total"],
                "linked_runs": per_model[model]["linked_runs"],
                "linkage_coverage": per_model[model]["linkage_coverage"],
                "attributable_conversions": per_model[model]["attributable_conversions"],
                "unattributed_conversions": per_model[model]["unattributed_conversions"],
                "total_conversions": per_model[model]["total_conversions"],
                "total_links": per_model[model]["total_links"],
                "evidence_completeness": per_model[model]["evidence_completeness"],
                "runs_with_task_output": per_model[model]["runs_with_task_output"],
                "status": model_statuses[model],
                "note": model_notes[model],
            }
            for model in ATTRIBUTION_MODELS
        },
        "thresholds_used": {
            "linkage_coverage_low": thresholds["linkage_coverage_low"],
            "no_conversion_min_runs": thresholds["no_conversion_min_runs"],
            "min_conversion_sample": thresholds["min_conversion_sample"],
        },
        "metric_notes": [
            "同一归因模型内同一转化（conversion_event_id）只计一次",
            "不同归因模型结果独立统计，禁止混合累加",
            "运行关联覆盖率按运行创建时间确定 cohort（与 M20 口径一致）",
            "任务产出数不是转化数",
        ],
    }
    linked_record_ids = {
        "run_ids": stats["run_ids"],
        "link_ids": [
            link_id
            for model in ATTRIBUTION_MODELS
            for link_id in per_model[model]["link_ids"]
        ],
        "linked_run_ids": [
            rid
            for model in ATTRIBUTION_MODELS
            for rid in per_model[model]["linked_run_ids"]
        ],
        "conversion_event_ids": [],
    }
    data_sufficiency = "sufficient" if status != "insufficient_data" else "insufficient"
    insufficiency = None if status != "insufficient_data" else "各归因模型窗口内转化样本不足"
    return _conclusion_data(
        status, SEVERITY_BY_CONCLUSION[status], conclusion, evidence_summary,
        linked_record_ids, data_sufficiency, insufficiency,
    )


def _diagnose_data_quality(
    stats: dict[str, Any],
    task_stats: dict[str, Any],
    linkage: dict[str, Any],
    rule: GrowthAutomationRule,
    thresholds: dict[str, Any],
    window_start: datetime,
    window_end: datetime,
    db: Session,
    offset: int,
) -> dict[str, Any]:
    run_total = stats["run_total"]
    min_runs = int(thresholds["min_runs"])
    findings: list[dict[str, Any]] = []

    if run_total == 0:
        return _conclusion_data(
            "not_computable",
            "info",
            "统计窗口内没有任何运行数据，数据质量不可计算。",
            {"findings": [{"code": "NO_RUN_DATA", "label": "统计窗口没有运行数据",
                           "reason": "窗口内没有该规则的运行实例"}]},
            {"run_ids": []},
            "insufficient",
            "统计窗口内没有该规则的运行实例",
        )
    if run_total < min_runs:
        return _conclusion_data(
            "insufficient_data",
            "info",
            f"样本数量不足（运行 {run_total} < {min_runs}），数据质量不做好坏结论。",
            {"findings": [{"code": "INSUFFICIENT_SAMPLE", "label": "样本数量不足",
                           "reason": f"窗口内运行样本 {run_total} < {min_runs}"}]},
            {"run_ids": stats["run_ids"]},
            "insufficient",
            f"窗口内运行样本不足（{run_total} < {min_runs}）",
        )

    # 规则版本不明确（数据库当前版本缺失或非法）
    if not rule.current_version or rule.current_version <= 0:
        findings.append({
            "code": "RULE_VERSION_UNCLEAR",
            "label": "规则版本不明确",
            "reason": "规则当前版本号缺失或非法，诊断无法绑定具体版本快照",
        })
    # 转化证据缺失（部分模型：运行样本充足但窗口内无该模型转化数据）
    for model in ATTRIBUTION_MODELS:
        m = linkage["per_model"][model]
        if m["total_conversions"] == 0:
            findings.append({
                "code": "CONVERSION_EVIDENCE_MISSING",
                "label": "转化证据缺失",
                "reason": f"归因模型 {model} 窗口内没有任何转化归因记录",
                "model": model,
            })
    # 关联证据失效（is_valid=False 的关联记录）
    invalid_links = db.scalar(
        select(func.count()).select_from(AutomationConversionLink).where(
            AutomationConversionLink.brand_id == rule.brand_id,
            AutomationConversionLink.automation_run_id.in_(
                select(GrowthAutomationRun.id).where(
                    GrowthAutomationRun.brand_id == rule.brand_id,
                    GrowthAutomationRun.rule_id == rule.id,
                )
            ),
            AutomationConversionLink.is_valid.is_(False),
        )
    ) or 0
    if invalid_links > 0:
        findings.append({
            "code": "LINK_EVIDENCE_INVALID",
            "label": "关联证据失效",
            "reason": f"窗口内存在 {invalid_links} 条标记失效的关联证据",
            "count": invalid_links,
        })
    # 统计口径不可计算：窗口内无已完成运行（成功率/失败率分母为零）
    if stats["completed"] == 0:
        findings.append({
            "code": "RATE_DENOMINATOR_ZERO",
            "label": "统计口径不可计算",
            "reason": "窗口内没有已完成运行实例，成功率/失败率分母为零，比率不可计算",
        })

    warning_findings = [
        f for f in findings
        if f["code"] in ("RULE_VERSION_UNCLEAR", "CONVERSION_EVIDENCE_MISSING", "LINK_EVIDENCE_INVALID")
    ]
    status = "attention" if warning_findings else "normal"
    conclusion = (
        f"数据质量{'需关注' if warning_findings else '正常'}：窗口内运行 {run_total} 次。"
        + ("；".join(f['reason'] for f in warning_findings) if warning_findings else "")
        + " 数据缺失不代表规则无效，不做好坏结论。"
    )

    evidence_summary = {
        "run_total": run_total,
        "findings": findings,
        "task_total": task_stats["task_total"],
        "rule_version": rule.current_version,
        "thresholds_used": {"min_runs": min_runs},
        "metric_notes": [
            "样本不足、转化证据缺失、关联证据失效均只作数据质量提示，不推导规则结论",
        ],
    }
    return _conclusion_data(
        status, SEVERITY_BY_CONCLUSION[status], conclusion, evidence_summary,
        {"run_ids": stats["run_ids"]},
        "sufficient" if status == "normal" else "insufficient",
        None if status == "normal" else "存在数据质量警示（见 findings）",
    )


# ============================================================
# 优化建议生成（每条建议必须携带真实证据，绝不无证据泛泛）
# ============================================================

RECOMMENDATION_LABELS: dict[str, str] = {
    "check_trigger_conditions": "检查触发条件",
    "check_execution_frequency": "检查规则执行频率",
    "check_action_config": "检查动作配置",
    "check_failure_reasons": "检查失败原因",
    "check_task_assignment": "检查任务分配及处理流程",
    "check_content_or_campaign_linkage": "检查内容资产或营销活动关联",
    "check_rule_revalidation": "检查规则版本是否需要重新仿真",
    "suggest_manual_pause": "建议人工暂停观察",
    "suggest_rule_adjustment": "建议人工调整规则",
}


def _recommendation(
    rec_type: str,
    rule_id: uuid.UUID,
    rule_version: int,
    severity: str,
    problem: str,
    evidence: dict[str, Any],
    impact: str,
    action: str,
    reason: str,
    risk_note: str,
    data_sufficiency: str,
) -> dict[str, Any]:
    return {
        "recommendation_type": rec_type,
        "title": RECOMMENDATION_LABELS[rec_type],
        "severity": severity,
        "problem": problem,
        "evidence": evidence,
        "impact": impact,
        "action": action,
        "reason": reason,
        "risk_note": risk_note,
        "data_sufficiency": data_sufficiency,
        "rule_id": str(rule_id),
        "rule_version": rule_version,
    }


def _build_execution_recommendations(
    stats: dict[str, Any], baseline: dict[str, Any], thresholds: dict[str, Any],
    rule_id: uuid.UUID, rule_version: int, status: str,
) -> list[dict[str, Any]]:
    if status not in ("attention", "critical"):
        return []
    recs: list[dict[str, Any]] = []
    failure_rate = stats["failure_rate"]
    failed = stats["failed"]
    retry_rate = stats["retry_rate"]
    failure_classes = stats["failure_classes"]
    failure_high = failure_rate is not None and failure_rate >= float(thresholds["failure_rate_high"])
    consecutive = failed >= int(thresholds["consecutive_failures"]) and stats["succeeded"] == 0

    evidence_base = {
        "run_total": stats["run_total"],
        "failed": failed,
        "succeeded": stats["succeeded"],
        "failure_rate": failure_rate,
        "retry_rate": retry_rate,
        "failure_classes": failure_classes,
        "failed_run_ids": stats["failed_run_ids"],
        "thresholds_used": {
            "failure_rate_high": thresholds["failure_rate_high"],
            "consecutive_failures": thresholds["consecutive_failures"],
        },
        "denominators": {
            "failure_rate": "已完成运行实例（succeeded + failed + cancelled）",
            "retry_rate": "窗口内运行总数",
        },
    }

    if failure_high or consecutive or failed > 0:
        recs.append(_recommendation(
            "check_failure_reasons",
            rule_id, rule_version,
            "critical" if (failure_high or consecutive) else "warning",
            f"窗口内失败运行 {failed} 次（失败率 {failure_rate}），失败原因集中在 "
            f"{sorted(failure_classes.items(), key=lambda item: -item[1])[:3]}。",
            evidence_base,
            "失败运行不会产生预期的任务或业务动作，持续失败可能掩盖规则配置问题。",
            "人工查看失败运行实例的 failure_class / failure_reason 与动作回执失败明细，"
            "定位根因（参数校验、权限、外部依赖或重试耗尽）。",
            "失败率分母为已完成运行实例（succeeded + failed + cancelled）；"
            "失败原因只按真实 failure_class / 回执错误信息归类，不做猜测。",
            "不要仅凭失败率数值直接修改规则；先在仿真中验证调整后再人工发布。",
            "sufficient",
        ))
        if any(k in failure_classes for k in ("validation", "permission", "business")):
            recs.append(_recommendation(
                "check_trigger_conditions",
                rule_id, rule_version, "warning",
                f"失败原因中存在不可重试的业务/校验类失败（{failure_classes}）。",
                {**evidence_base, "hint": "validation/permission/business 为不可重试失败"},
                "触发条件或前置条件与真实事件不匹配会稳定产生失败运行。",
                "核对规则触发条件与前置条件是否与事件 payload 字段一致，在仿真中重放样本验证。",
                "不可重试失败通常意味着条件配置与事件实际结构不匹配。",
                "条件调整必须通过 M17/M18 版本流程：修改 → 仿真 → 安全发布。",
                "sufficient",
            ))
        if any(k in failure_classes for k in ("transient", "exhausted")):
            recs.append(_recommendation(
                "check_action_config",
                rule_id, rule_version, "warning",
                f"失败原因中存在可重试/耗尽类失败（{failure_classes}）。",
                {**evidence_base, "hint": "transient/exhausted 为可重试或重试耗尽失败"},
                "动作执行受外部依赖影响，重试策略不当可能放大影响。",
                "核对动作参数、外部依赖与 max_retries / retry_interval_seconds 配置是否合理。",
                "可重试失败（transient）与重试耗尽（exhausted）指向动作层或外部依赖问题。",
                "调整重试参数也属于规则配置变更，必须走 M17/M18 版本与发布流程。",
                "sufficient",
            ))
    if failure_high or consecutive:
        recs.append(_recommendation(
            "suggest_manual_pause",
            rule_id, rule_version, "critical",
            f"窗口内失败率 {failure_rate}（≥ {thresholds['failure_rate_high']}）"
            f"或持续失败（失败 {failed} 次且零成功）。",
            evidence_base,
            "持续失败会持续消耗资源并产生误导性运营数据。",
            "由具备内容发布权限的人工决定是否暂停该规则（M17 pause 流程），观察失败根因。",
            "系统不自动暂停；暂停与否由人工依据真实证据决定。",
            "暂停是观察手段不是修复手段；恢复前必须完成根因修复与仿真验证。",
            "sufficient",
        ))
        recs.append(_recommendation(
            "suggest_rule_adjustment",
            rule_id, rule_version, "warning",
            "失败率异常或持续失败提示规则配置可能与实际业务不匹配。",
            evidence_base,
            "不调整配置则失败模式会持续，但不建议凭失败率直接下结论。",
            "人工评估触发条件、前置条件与动作参数，在仿真中验证修改方案后走安全发布。",
            "诊断只提供证据与建议，不自动修改规则；调整必须经 M17/M18 审批。",
            "调整必须基于失败根因与仿真结果，避免凭数值盲目修改。",
            "sufficient",
        ))
    if retry_rate is not None and retry_rate >= float(thresholds["retry_rate_high"]):
        recs.append(_recommendation(
            "check_execution_frequency",
            rule_id, rule_version, "warning",
            f"重试率 {retry_rate}（≥ {thresholds['retry_rate_high']}，"
            f"重试过的运行 {stats['retried_runs']}/{stats['run_total']}）。",
            {**evidence_base,
             "thresholds_used": {"retry_rate_high": thresholds["retry_rate_high"]}},
            "高频重试会产生重试风暴，放大外部依赖压力并增加运行记录噪声。",
            "人工排查可重试失败根因（外部依赖、锁冲突），评估触发频率与重试策略是否合理。",
            "重试率分母为窗口内运行总数；重试次数来自 run.retry_count 真实字段。",
            "调整触发频率/重试策略属于规则配置变更，必须走版本与发布流程。",
            "sufficient",
        ))
    return recs


def _build_task_recommendations(
    stats: dict[str, Any], task_stats: dict[str, Any], thresholds: dict[str, Any],
    rule_id: uuid.UUID, rule_version: int, status: str,
) -> list[dict[str, Any]]:
    if status != "attention":
        return []
    recs: list[dict[str, Any]] = []
    evidence_base = {
        "run_total": stats["run_total"],
        "task_total": task_stats["task_total"],
        "status_counts": task_stats["status_counts"],
        "completed": task_stats["completed"],
        "cancelled": task_stats["cancelled"],
        "open": task_stats["open"],
        "completion_rate": task_stats["completion_rate"],
        "long_unfinished_count": task_stats["long_unfinished_count"],
        "long_unfinished_task_ids": task_stats["long_unfinished_task_ids"],
        "thresholds_used": {
            "no_task_min_runs": thresholds["no_task_min_runs"],
            "task_completion_low": thresholds["task_completion_low"],
            "task_long_unfinished_days": thresholds["task_long_unfinished_days"],
        },
        "metric_notes": ["任务产出 ≠ 业务转化，任务完成数量不是转化数量"],
    }
    if task_stats["task_total"] == 0 and stats["run_total"] >= int(thresholds["no_task_min_runs"]):
        recs.append(_recommendation(
            "check_action_config",
            rule_id, rule_version, "warning",
            f"窗口内运行 {stats['run_total']} 次（≥ {thresholds['no_task_min_runs']}）"
            "但可归因任务产出为 0。",
            evidence_base,
            "规则频繁触发却没有任务产出，可能是动作配置未落地或动作白名单拦截。",
            "人工核对动作类型与任务创建参数（action_type / action_params），"
            "检查动作回执是否全部失败或任务创建未执行。",
            "任务归属只使用 M17 稳定外部引用，不会漏归因正常创建的任务。",
            "不得仅凭“无任务产出”判定规则无效；先检查动作回执与配置。",
            "sufficient",
        ))
        recs.append(_recommendation(
            "check_trigger_conditions",
            rule_id, rule_version, "warning",
            "频繁触发但无任务产出也可能说明触发条件过宽。",
            evidence_base,
            "触发条件过宽会产生大量无意义运行。",
            "人工评估触发条件是否过于宽泛，在仿真中统计匹配率与预期任务数。",
            "触发条件调整属于规则配置变更，必须走 M17/M18 版本与发布流程。",
            "调整条件前先用仿真验证，避免影响其他规则。",
            "sufficient",
        ))
    if task_stats["long_unfinished_count"] > 0 or (
        task_stats["task_total"] >= int(thresholds["min_runs"])
        and task_stats["completion_rate"] is not None
        and task_stats["completion_rate"] < float(thresholds["task_completion_low"])
    ):
        recs.append(_recommendation(
            "check_task_assignment",
            rule_id, rule_version, "warning",
            f"存在 {task_stats['long_unfinished_count']} 个长期未完成任务"
            f"或任务完成率 {task_stats['completion_rate']}（< {thresholds['task_completion_low']}）。",
            evidence_base,
            "任务积压或长期未完成会延迟业务动作执行，影响转化证据的可归因窗口。",
            "人工检查任务分派、负责人与处理流程，评估积压任务是否需要重新分配或调整截止时间。",
            "任务状态来自 M16 真实状态机；长期未完成按创建时间超过阈值判定。",
            "任务处理流程调整不影响自动化规则本身，但仍需人工操作。",
            "sufficient",
        ))
    return recs


def _build_linkage_recommendations(
    stats: dict[str, Any], linkage: dict[str, Any], thresholds: dict[str, Any],
    rule_id: uuid.UUID, rule_version: int, status: str,
) -> list[dict[str, Any]]:
    if status != "attention":
        return []
    per_model = linkage["per_model"]
    recs: list[dict[str, Any]] = []
    coverage_low_models = [
        model for model in ATTRIBUTION_MODELS
        if per_model[model]["linkage_coverage"] is not None
        and per_model[model]["linkage_coverage"] < float(thresholds["linkage_coverage_low"])
    ]
    no_conversion_models = [
        model for model in ATTRIBUTION_MODELS
        if per_model[model]["attributable_conversions"] == 0
        and stats["run_total"] >= int(thresholds["no_conversion_min_runs"])
    ]
    evidence_base = {
        "run_total": stats["run_total"],
        "per_model": {
            model: {
                "run_total": per_model[model]["run_total"],
                "linked_runs": per_model[model]["linked_runs"],
                "linkage_coverage": per_model[model]["linkage_coverage"],
                "attributable_conversions": per_model[model]["attributable_conversions"],
                "total_conversions": per_model[model]["total_conversions"],
            }
            for model in ATTRIBUTION_MODELS
        },
        "thresholds_used": {
            "linkage_coverage_low": thresholds["linkage_coverage_low"],
            "no_conversion_min_runs": thresholds["no_conversion_min_runs"],
        },
        "metric_notes": [
            "关联覆盖率是运行关联覆盖率（有可证明关联的运行/窗口内运行总数），不是转化率",
            "可归因转化按 conversion_event_id 在单一模型内去重",
            "关联存在不代表自动化造成转化（相关性 ≠ 因果）",
        ],
    }
    if coverage_low_models:
        recs.append(_recommendation(
            "check_content_or_campaign_linkage",
            rule_id, rule_version, "warning",
            f"归因模型 {coverage_low_models} 的运行关联覆盖率低于 "
            f"{thresholds['linkage_coverage_low']}（运行有可证明转化关联的比例偏低）。",
            evidence_base,
            "关联覆盖率低意味着自动化运行与业务转化之间缺少可证明的显式关联，"
            "无法评估自动化的业务价值。",
            "人工检查规则动作关联的内容资产/营销活动是否与真实转化对象一致，"
            "确认 M20 关联构建是否已执行且证据链完整。",
            "覆盖率是运行侧指标（按运行创建时间确定 cohort），不是转化率；"
            "转化缺失可能是数据原因而非规则无效。",
            "不得把关联覆盖率低直接解读为“规则无效”；先确认关联构建与证据链。",
            "sufficient",
        ))
    if no_conversion_models and not coverage_low_models:
        recs.append(_recommendation(
            "check_content_or_campaign_linkage",
            rule_id, rule_version, "warning",
            f"归因模型 {no_conversion_models} 运行样本充足（≥ {thresholds['no_conversion_min_runs']}）"
            "但窗口内无可归因转化证据。",
            evidence_base,
            "有任务产出但缺转化证据时，无法评估自动化对业务转化的贡献（任务产出 ≠ 转化）。",
            "人工核对转化归因数据是否已正确接入（M14）、关联构建是否已执行，"
            "以及转化定义与规则动作对象是否匹配。",
            "转化证据缺失属于数据与关联层面的事实，不推导规则无效结论。",
            "不得把“无转化证据”描述成“规则无效”；先排查数据接入与关联构建。",
            "sufficient",
        ))
    return recs


def _build_data_recommendations(
    db: Session,
    rule: GrowthAutomationRule,
    stats: dict[str, Any],
    status: str,
    diagnosis: dict[str, Any],
) -> list[dict[str, Any]]:
    if status != "attention":
        return []
    recs: list[dict[str, Any]] = []
    findings = diagnosis["evidence_summary"].get("findings", [])
    codes = {f.get("code") for f in findings}
    if "RULE_VERSION_UNCLEAR" in codes:
        recs.append(_recommendation(
            "check_rule_revalidation",
            rule.id, rule.current_version, "warning",
            "规则版本号缺失或非法，诊断无法绑定具体版本快照。",
            {"findings": findings, "rule_version": rule.current_version},
            "版本不明确时，历史诊断与运行实例无法与规则版本可靠对齐。",
            "人工确认规则版本记录是否完整，必要时重新建立版本快照。",
            "诊断按 rule_version 隔离，版本不明确会导致结论无法绑定。",
            "补齐版本信息后重新诊断即可，无需改动规则配置。",
            "insufficient",
        ))
    return recs


def _check_revalidation_recommendation(
    db: Session,
    rule: GrowthAutomationRule,
    stats: dict[str, Any],
    thresholds: dict[str, Any],
    run_total: int,
) -> list[dict[str, Any]]:
    """规则版本是否需要重新仿真：版本无已完成仿真或仿真早于规则最近更新。"""
    if run_total < int(thresholds["min_runs"]):
        return []
    version_sim = _last_simulation_for_version(db, rule.brand_id, rule.id, rule.current_version)
    needs = False
    reason_detail = ""
    if version_sim is None:
        if _any_completed_simulation(db, rule.brand_id, rule.id) is None:
            needs = True
            reason_detail = f"规则版本 v{rule.current_version} 没有已完成仿真记录（M18）"
        else:
            # 有历史版本仿真但当前版本无仿真
            needs = True
            reason_detail = f"当前版本 v{rule.current_version} 没有已完成仿真记录（M18）"
    else:
        if rule.updated_at and version_sim.created_at < rule.updated_at:
            needs = True
            reason_detail = (
                f"最近一次 v{rule.current_version} 仿真（{_iso(version_sim.created_at)}）"
                f"早于规则最后更新（{_iso(rule.updated_at)}）"
            )
    if not needs:
        return []
    return [_recommendation(
        "check_rule_revalidation",
        rule.id, rule.current_version, "info",
        f"{reason_detail}；窗口内该规则运行 {run_total} 次。",
        {
            "rule_version": rule.current_version,
            "rule_updated_at": _iso(rule.updated_at),
            "last_simulation_at": _iso(version_sim.created_at) if version_sim else None,
            "last_simulation_id": str(version_sim.id) if version_sim else None,
            "run_total": run_total,
        },
        "规则配置变更后未仿真即继续运行，存在行为偏离预期的风险。",
        "人工发起该规则当前版本的只读仿真（M18），验证匹配率与预期任务数后再评估是否需要调整。",
        "仿真只读、无副作用；仿真通过并人工授权后才能发布规则版本。",
        "仿真不能替代真实运行观测，仿真结果不代表真实执行结果。",
        "sufficient",
    )]


# ============================================================
# 诊断入口（幂等 + 不覆盖历史）
# ============================================================


def run_rule_diagnosis(
    db: Session,
    auth: Any,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    timezone_offset_minutes: int = 480,
    window_days: int | None = None,
    thresholds_override: dict[str, Any] | None = None,
    created_by: str = "system",
) -> dict[str, Any]:
    """为单个规则执行诊断（幂等；同一窗口/版本重复诊断返回既有记录，不覆盖历史）。"""
    _resolve_brand(auth, brand_id)
    rule = load_rule(db, auth, rule_id)
    if rule.brand_id != brand_id:
        _raise(403, "BRAND_FORBIDDEN", "规则不属于该品牌")
    thresholds = merge_thresholds(thresholds_override)
    start, end, offset = resolve_diagnosis_window(
        date_from, date_to, timezone_offset_minutes, window_days
    )

    now = datetime.now(timezone.utc)
    stats = collect_run_stats(db, brand_id, rule_id, rule.current_version, start, end)
    baseline = collect_baseline_run_stats(db, brand_id, rule_id, rule.current_version, start, end)
    task_stats = collect_task_stats(
        db, brand_id, rule_id, rule.current_version, start, end, now, thresholds
    )
    linkage = collect_linkage_stats(
        db, brand_id, rule_id, rule.current_version, start, end, thresholds
    )
    stats["run_ids"] = _run_ids(db, brand_id, rule_id, rule.current_version, start, end)
    stats["failed_run_ids"] = _failed_run_ids(db, brand_id, rule_id, rule.current_version, start, end)

    conclusions = {
        "execution_reliability": _diagnose_execution_reliability(
            stats, baseline, thresholds, offset
        ),
        "task_performance": _diagnose_task_performance(
            stats, task_stats, thresholds, offset
        ),
        "business_linkage": _diagnose_business_linkage(
            stats, linkage, thresholds, offset
        ),
        "data_quality": _diagnose_data_quality(
            stats, task_stats, linkage, rule, thresholds, start, end, db, offset
        ),
    }

    created_diagnostics: list[AutomationDiagnostic] = []
    skipped = 0
    all_diagnostics: list[AutomationDiagnostic] = []
    for diag_type in DIAGNOSIS_TYPES:
        conc = conclusions[diag_type]
        existing = db.scalar(
            select(AutomationDiagnostic).where(
                AutomationDiagnostic.brand_id == brand_id,
                AutomationDiagnostic.rule_id == rule_id,
                AutomationDiagnostic.rule_version == rule.current_version,
                AutomationDiagnostic.diagnosis_type == diag_type,
                AutomationDiagnostic.window_start == start,
                AutomationDiagnostic.window_end == end,
            )
        )
        if existing is not None:
            skipped += 1
            all_diagnostics.append(existing)
            continue
        row = AutomationDiagnostic(
            brand_id=brand_id,
            rule_id=rule_id,
            rule_version=rule.current_version,
            diagnosis_type=diag_type,
            severity=conc["severity"],
            conclusion_status=conc["conclusion_status"],
            conclusion=conc["conclusion"],
            evidence_summary=conc["evidence_summary"],
            linked_record_ids=conc["linked_record_ids"],
            data_sufficiency=conc["data_sufficiency"],
            insufficiency_reason=conc["insufficiency_reason"],
            window_start=start,
            window_end=end,
            offset_minutes=offset,
            created_by=created_by,
        )
        db.add(row)
        db.flush()
        created_diagnostics.append(row)
        all_diagnostics.append(row)

    # 建议生成（只对新建诊断生成；同诊断同类型只生成一次）
    created_recommendations: list[AutomationDiagnosticRecommendation] = []
    for diag in created_diagnostics:
        if diag.diagnosis_type == "execution_reliability":
            candidate = _build_execution_recommendations(
                stats, baseline, thresholds, rule_id, rule.current_version,
                diag.conclusion_status,
            )
        elif diag.diagnosis_type == "task_performance":
            candidate = _build_task_recommendations(
                stats, task_stats, thresholds, rule_id, rule.current_version,
                diag.conclusion_status,
            )
        elif diag.diagnosis_type == "business_linkage":
            candidate = _build_linkage_recommendations(
                stats, linkage, thresholds, rule_id, rule.current_version,
                diag.conclusion_status,
            )
        elif diag.diagnosis_type == "data_quality":
            candidate = _build_data_recommendations(
                db, rule, stats, diag.conclusion_status, conclusions["data_quality"]
            )
        else:
            candidate = []
        # 版本再仿真建议（附加在执行可靠性维度上，避免重复）
        if diag.diagnosis_type == "execution_reliability":
            candidate += _check_revalidation_recommendation(
                db, rule, stats, thresholds, stats["run_total"]
            )
        for rec in candidate:
            existing_rec = db.scalar(
                select(AutomationDiagnosticRecommendation).where(
                    AutomationDiagnosticRecommendation.diagnostic_id == diag.id,
                    AutomationDiagnosticRecommendation.recommendation_type == rec["recommendation_type"],
                )
            )
            if existing_rec is not None:
                continue
            row_rec = AutomationDiagnosticRecommendation(
                brand_id=brand_id,
                diagnostic_id=diag.id,
                rule_id=rule_id,
                rule_version=rule.current_version,
                recommendation_type=rec["recommendation_type"],
                title=rec["title"],
                severity=rec["severity"],
                problem=rec["problem"],
                evidence=rec["evidence"],
                impact=rec["impact"],
                action=rec["action"],
                reason=rec["reason"],
                risk_note=rec["risk_note"],
                data_sufficiency=rec["data_sufficiency"],
                status="pending_review",
                created_by=created_by,
            )
            db.add(row_rec)
            db.flush()
            created_recommendations.append(row_rec)

    db.flush()
    return {
        "brand_id": str(brand_id),
        "rule_id": str(rule_id),
        "rule_name": rule.name,
        "rule_version": rule.current_version,
        "window": {"start": _iso(start), "end": _iso(end), "timezone_offset_minutes": offset},
        "diagnostics_created": len(created_diagnostics),
        "diagnostics_skipped_idempotent": skipped,
        "recommendations_created": len(created_recommendations),
        "notes": [
            "诊断只读 M17-M20 数据并生成诊断记录，绝不修改规则配置或状态",
            "同一 (rule_id, rule_version, diagnosis_type, window, window_end) 幂等返回既有记录，历史诊断不被覆盖",
            "样本不足输出 insufficient_data，无样本输出 not_computable，不强行给出好坏结论",
            "人工接受建议不代表系统自动修改规则；规则调整必须沿用 M17/M18 生命周期",
        ],
    }


def _run_ids(
    db: Session, brand_id: uuid.UUID, rule_id: uuid.UUID, rule_version: int, start: datetime, end: datetime
) -> list[str]:
    rows = db.execute(
        select(GrowthAutomationRun.id).where(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.rule_id == rule_id,
            GrowthAutomationRun.rule_version == rule_version,
            GrowthAutomationRun.created_at >= start,
            GrowthAutomationRun.created_at < end,
        )
    ).scalars().all()
    return [str(r) for r in rows]


def _failed_run_ids(
    db: Session, brand_id: uuid.UUID, rule_id: uuid.UUID, rule_version: int, start: datetime, end: datetime
) -> list[str]:
    rows = db.execute(
        select(GrowthAutomationRun.id).where(
            GrowthAutomationRun.brand_id == brand_id,
            GrowthAutomationRun.rule_id == rule_id,
            GrowthAutomationRun.rule_version == rule_version,
            GrowthAutomationRun.created_at >= start,
            GrowthAutomationRun.created_at < end,
            GrowthAutomationRun.status.in_(FAILED_RUN_STATUSES),
        )
    ).scalars().all()
    return [str(r) for r in rows]
