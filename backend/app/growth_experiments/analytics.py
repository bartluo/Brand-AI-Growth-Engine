"""P4-M28 实验转化分析。

统计口径（必须在结果中显式说明）：
- 分母：有效曝光访客（存在真实分配且曝光变体与分配变体一致，experiment_exposure 按 visitor_id 去重）；
- 分子：观察窗口内发生 experiment_conversion 的去重访客（仅限真实分配且有效曝光，转化变体须与分配变体一致）；
- 按访客去重：同一访客同一变体多次曝光只计 1 次曝光访客；
- 转化窗口：优先 [start_at, end_at]；否则从 started_at 起观察窗口分钟数；否则全部事件；
- 跨会话转化：同一访客任意会话的转化事件均计入，但必须归属同一实验分配访客；
- 重复曝光：不重复计数；缺失/异常数据以 data_quality 状态与原因显式表达；
- 零转化：有效曝光 > 0 且转化 = 0 时转化率返回 0.0（真实零转化），仅无有效曝光时返回 None。

相关性与因果边界：统计结果只描述观察窗口内的相关差异，不构成因果证明；
样本不足、数据不完整或分组异常时返回证据不足，不宣布胜出。
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.growth_experiments.safety import CONVERSION_ZERO_BASIS, detect_anomalies
from app.models import (
    GrowthExperiment,
    GrowthExperimentAssignment,
    GrowthExperimentEvent,
    GrowthExperimentVariant,
)

MIN_EXPOSED_FOR_TEST = 30
MIN_CONVERSIONS_FOR_TEST = 5
Z_95 = 1.959963984540054


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _two_proportion_test(
    control_exposed: int,
    control_converted: int,
    variant_exposed: int,
    variant_converted: int,
) -> dict[str, Any]:
    """两组比例差异的 z 检验 + 95% 置信区间；样本不足返回 None，不伪造结论。"""
    if (
        control_exposed < MIN_EXPOSED_FOR_TEST
        or variant_exposed < MIN_EXPOSED_FOR_TEST
        or control_converted + variant_converted < MIN_CONVERSIONS_FOR_TEST
        or control_exposed == 0
        or variant_exposed == 0
    ):
        return {"p_value": None, "confidence_interval_95": None, "z_score": None}

    r1 = control_converted / control_exposed
    r2 = variant_converted / variant_exposed
    pooled = (control_converted + variant_converted) / (control_exposed + variant_exposed)
    if pooled <= 0 or pooled >= 1:
        return {"p_value": None, "confidence_interval_95": None, "z_score": None}
    se = math.sqrt(pooled * (1 - pooled) * (1 / control_exposed + 1 / variant_exposed))
    diff = r2 - r1
    z = diff / se if se > 0 else None
    p_value = 2 * (1 - _normal_cdf(abs(z))) if z is not None else None
    ci = (
        [round(diff - Z_95 * se, 6), round(diff + Z_95 * se, 6)]
        if se > 0 and diff is not None
        else None
    )
    return {"p_value": round(p_value, 6) if p_value is not None else None, "confidence_interval_95": ci, "z_score": round(z, 6) if z is not None else None}


def _normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def analyze_experiment(
    db: Session,
    experiment: GrowthExperiment,
    *,
    variants: list[GrowthExperimentVariant] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """生成实验分析结果（与结果快照 metric_results 同构）。"""
    moment = _as_utc(now) or _now()
    variant_rows = variants or list(
        db.scalars(
            select(GrowthExperimentVariant)
            .where(GrowthExperimentVariant.experiment_id == experiment.id)
            .order_by(GrowthExperimentVariant.created_at)
        ).all()
    )
    if not variant_rows:
        return {
            "experiment_id": str(experiment.id),
            "status": experiment.status,
            "generated_at": moment.isoformat(),
            "definitions": _definitions(experiment),
            "data_quality": {"status": "not_computable", "reasons": ["实验没有变体配置，无法计算统计口径"]},
            "overall": {"assigned_visitors": 0, "exposed_visitors": 0, "converted_visitors": 0, "conversion_rate": None},
            "variants": [],
            "evidence": {"sufficient": False, "reasons": ["实验没有变体配置"], "winner": None, "conclusion": "证据不足：实验没有变体配置"},
            "anomalies": [],
        }

    variant_ids = [variant.id for variant in variant_rows]
    control = next((variant for variant in variant_rows if variant.is_control), variant_rows[0])

    # 分配数（按 visitor 去重）
    assignment_rows = list(
        db.scalars(
            select(GrowthExperimentAssignment)
            .where(GrowthExperimentAssignment.experiment_id == experiment.id)
        ).all()
    )
    assigned_by_variant: dict[str, set[str]] = {str(variant.id): set() for variant in variant_rows}
    for row in assignment_rows:
        if str(row.variant_id) in assigned_by_variant:
            assigned_by_variant[str(row.variant_id)].add(row.visitor_id)
    assigned = {key: len(value) for key, value in assigned_by_variant.items()}

    # 曝光 / 转化事件（按 visitor 去重）
    exposure_rows = list(
        db.scalars(
            select(GrowthExperimentEvent).where(
                GrowthExperimentEvent.experiment_id == experiment.id,
                GrowthExperimentEvent.event_type == "experiment_exposure",
            )
        ).all()
    )
    conversion_rows = list(
        db.scalars(
            select(GrowthExperimentEvent).where(
                GrowthExperimentEvent.experiment_id == experiment.id,
                GrowthExperimentEvent.event_type == "experiment_conversion",
            )
        ).all()
    )

    window_start, window_end = _conversion_window(experiment, moment)
    conversions_in_window = [
        row for row in conversion_rows
        if (window_start is None or _as_utc(row.event_time) >= window_start)
        and (window_end is None or _as_utc(row.event_time) <= window_end)
    ]

    # 访客 -> 真实分配变体（只有分配记录属于本实验有效变体才算）
    assigned_variant_by_visitor: dict[str, str] = {}
    for row in assignment_rows:
        vid = str(row.variant_id)
        if vid in assigned_by_variant:
            assigned_variant_by_visitor[row.visitor_id] = vid

    exposed_by_variant: dict[str, set[str]] = {str(variant.id): set() for variant in variant_rows}
    for row in exposure_rows:
        vid = str(row.variant_id)
        if vid in exposed_by_variant and assigned_variant_by_visitor.get(row.visitor_id) == vid:
            # 有效曝光：访客真实分配的变体必须与曝光变体一致
            exposed_by_variant[vid].add(row.visitor_id)

    converted_by_variant: dict[str, set[str]] = {str(variant.id): set() for variant in variant_rows}
    for row in conversions_in_window:
        vid = str(row.variant_id)
        if vid not in converted_by_variant:
            continue
        # 转化分子只统计：真实分配变体与转化变体一致，且该访客存在有效曝光。
        # 跨会话转化保留（同一访客多次转化只计一次），但必须归属同一实验分配访客。
        if assigned_variant_by_visitor.get(row.visitor_id) != vid:
            continue
        if row.visitor_id not in exposed_by_variant.get(vid, set()):
            continue
        converted_by_variant[vid].add(row.visitor_id)

    exposed = {key: len(value) for key, value in exposed_by_variant.items()}
    converted = {key: len(value) for key, value in converted_by_variant.items()}

    # 曝光与分配链路一致性：曝光访客未出现在分配记录中，或曝光变体与分配变体不一致
    unassigned_exposures = sum(
        1 for row in exposure_rows
        if assigned_variant_by_visitor.get(row.visitor_id) != str(row.variant_id)
    )

    total_assigned = len(assigned_variant_by_visitor)
    total_exposed = len(set().union(*exposed_by_variant.values())) if exposed_by_variant else 0
    total_converted = len(set().union(*converted_by_variant.values())) if converted_by_variant else 0

    control_rate = _rate(converted.get(str(control.id)), exposed.get(str(control.id)))

    variant_metrics: list[dict[str, Any]] = []
    for variant in variant_rows:
        variant_id = str(variant.id)
        rate = _rate(converted.get(variant_id), exposed.get(variant_id))
        absolute_difference = None
        relative_lift = None
        ci = None
        p_value = None
        if variant.id != control.id and control_rate is not None and rate is not None:
            absolute_difference = round(rate - control_rate, 6)
            if control_rate > 0:
                relative_lift = round((rate - control_rate) / control_rate, 6)
            test = _two_proportion_test(
                exposed.get(str(control.id), 0),
                converted.get(str(control.id), 0),
                exposed.get(variant_id, 0),
                converted.get(variant_id, 0),
            )
            p_value = test["p_value"]
            ci = test["confidence_interval_95"]
        variant_metrics.append(
            {
                "variant_id": variant_id,
                "name": variant.name,
                "is_control": bool(variant.id == control.id or variant.is_control),
                "assigned_visitors": assigned.get(variant_id, 0),
                "exposed_visitors": exposed.get(variant_id, 0),
                "converted_visitors": converted.get(variant_id, 0),
                "conversion_rate": rate,
                "absolute_difference": absolute_difference,
                "relative_lift": relative_lift,
                "confidence_interval_95": ci,
                "p_value": p_value,
            }
        )

    weights = {str(variant.id): variant.traffic_weight for variant in variant_rows}
    anomalies = detect_anomalies(
        variants=variant_metrics,
        weights=weights,
        assigned=assigned,
        exposed=exposed,
        converted=converted,
        total_exposed=total_exposed,
        total_assigned=total_assigned,
        target_sample_size=experiment.target_sample_size,
        observation_window_minutes=experiment.observation_window_minutes,
        experiment_status=experiment.status,
        started_at=_as_utc(experiment.started_at),
        now=moment,
        unassigned_exposures=unassigned_exposures,
    )

    reasons: list[str] = []
    if total_exposed == 0:
        data_quality = {"status": "not_computable", "reasons": ["没有任何曝光事件，无法计算转化率"]}
        reasons.append("没有任何曝光事件")
    else:
        # 仅降级数据质量的异常才视为数据不充分；零转化提示不误判为缺失。
        degrading = [a for a in anomalies if a.get("data_quality", True)]
        if degrading:
            data_quality = {"status": "insufficient", "reasons": [a["message"] for a in degrading]}
            reasons.extend(a["message"] for a in degrading)
        else:
            data_quality = {"status": "sufficient", "reasons": []}

    # P4-M28-R2-3：转化数据状态必须诚实反映"能否区分真实零转化与数据源缺失"。
    # - zero_conversion：有曝光、有有效转化，数据确实非零，无需判定；
    # - unverified：有曝光、有效转化为 0，但系统没有任何采集健康证据可区分两种情况；
    # - no_exposure：没有有效曝光，转化率本身不可计算（None），不是"零转化"。
    unverified_variants = [a for a in anomalies if a.get("conversion_state") == "unverified"]
    if total_exposed == 0:
        conversion_state = "no_exposure"
        conversion_state_reason = "没有任何有效曝光，无法计算转化率，也不能据此判定转化数据是否存在"
    elif unverified_variants:
        conversion_state = "unverified"
        conversion_state_reason = CONVERSION_ZERO_BASIS
    else:
        conversion_state = "observed"
        conversion_state_reason = "观察窗口内存在有效转化事件，转化采集链路至少部分可用"
    conversion_health = {
        "state": conversion_state,
        "basis": conversion_state_reason,
        "zero_conversion_variants": [a["message"] for a in unverified_variants],
        "verified_zero_conversion": False,
        "data_source_missing_evidence": False,
        # P4-M28-R3：只有 observed 才允许统计显著性转化为胜出结论
        "eligible_for_winner": conversion_state == "observed",
        "limitation": (
            "系统未持久化被拒/被忽略/被过滤事件，也没有采集健康或数据源可用性信号；"
            "因此无法把'有效转化为 0'判定为已证实的真实零转化，也无法判定为已证实的转化数据缺失"
        ),
    }

    # 证据完整度
    significant = [
        item for item in variant_metrics
        if item["p_value"] is not None and item["p_value"] < 0.05 and item["absolute_difference"] is not None
    ]
    winners = sorted(
        (item for item in significant if item["absolute_difference"] > 0),
        key=lambda item: item["absolute_difference"],
        reverse=True,
    )
    # P4-M28-R3：转化采集状态未验证时，统计显著性不能作为胜出证据。
    # 统计量本身（曝光、转化、转化率、p_value、置信区间）照常保留，只是不可采纳。
    conversion_verified = conversion_state == "observed"
    sufficient = (
        conversion_verified
        and data_quality["status"] == "sufficient"
        and total_exposed >= (experiment.target_sample_size or 0)
        and any(item["p_value"] is not None for item in variant_metrics if not item["is_control"])
    )
    evidence_reasons = list(reasons)
    if conversion_state == "unverified":
        evidence_reasons.append(
            "转化采集状态未验证（unverified）：存在有效曝光但零转化的变体，系统没有采集健康证据"
            "区分真实零转化与转化数据缺失，不能可靠宣布实验胜出"
        )
    elif conversion_state == "no_exposure":
        evidence_reasons.append("没有任何有效曝光，无法计算转化率，不能宣布实验胜出")
    if not sufficient:
        evidence_reasons.append("样本量不足或数据不完整，不足以支撑统计结论")
    # 未验证/无曝光时强制清空胜出者，即使 p_value < 0.05 也不得绕过
    winner = winners[0]["variant_id"] if (winners and sufficient) else None
    winner_name = next((item["name"] for item in variant_metrics if item["variant_id"] == winner), None) if winner else None
    if not sufficient:
        if conversion_state == "unverified":
            conclusion = (
                "证据不足：转化采集状态未验证，不能可靠宣布实验胜出。"
                "各变体的曝光、转化与转化率已按实际数据保留，"
                "p 值与置信区间仅描述当前观测，不构成可采纳的胜出证据。"
            )
        elif conversion_state == "no_exposure":
            conclusion = "证据不足：没有任何有效曝光，无法计算转化率，不能据此宣布胜出或结论。"
        else:
            conclusion = "证据不足：样本量不足或数据不完整，不能据此宣布胜出或结论。"
    elif winner is not None:
        conclusion = f"在观察窗口内，实验组「{winner_name}」转化率与对照组存在显著相关差异（p<0.05）。该差异为观察相关，不构成因果证明，是否采纳需结合业务判断。"
    else:
        conclusion = "观察窗口内未发现变体间显著差异（p≥0.05）。该结论仅描述当前观察窗口内的数据，不构成因果证明。"

    return {
        "experiment_id": str(experiment.id),
        "status": experiment.status,
        "generated_at": moment.isoformat(),
        "definitions": _definitions(experiment, window_start=window_start, window_end=window_end),
        "data_quality": data_quality,
        "conversion_health": conversion_health,
        "overall": {
            "assigned_visitors": total_assigned,
            "exposed_visitors": total_exposed,
            "converted_visitors": total_converted,
            "conversion_rate": _rate(total_converted, total_exposed),
        },
        "variants": variant_metrics,
        "evidence": {
            "sufficient": sufficient,
            "reasons": evidence_reasons,
            "winner": winner,
            "winner_name": winner_name,
            "conclusion": conclusion,
        },
        "anomalies": anomalies,
    }


def _rate(converted: int | None, exposed: int | None) -> float | None:
    """转化率口径：有效曝光为 0 时返回 None（数据缺失，无法计算）；有曝光但零转化返回 0.0（真实零转化）。

    零转化必须被识别为真实的 0.0，而不是被当作缺失数据（None）。
    """
    if not exposed or exposed <= 0:
        return None
    conv = converted or 0
    return round(conv / exposed, 6)


def _conversion_window(experiment: GrowthExperiment, now: datetime) -> tuple[datetime | None, datetime | None]:
    """转化窗口：优先显式 [start_at, end_at]；否则 started_at 起观察窗口分钟；否则全量。"""
    start = _as_utc(experiment.start_at) or _as_utc(experiment.started_at)
    end = _as_utc(experiment.end_at)
    if end is None and start is not None and experiment.observation_window_minutes:
        end = start + timedelta(minutes=experiment.observation_window_minutes)
    if end is None and start is not None:
        end = now
    return start, end


def _definitions(experiment: GrowthExperiment, *, window_start=None, window_end=None) -> dict[str, Any]:
    return {
        "denominator": "有效曝光访客（存在真实分配且曝光变体与分配变体一致，按 visitor_id 去重）",
        "numerator": "观察窗口内发生 experiment_conversion 的去重访客（仅限真实分配且有效曝光，转化变体须与分配变体一致）",
        "dedup": "按 visitor_id 去重，同一访客多次曝光/转化只计一次",
        "conversion_window": f"[{window_start.isoformat() if window_start else '—'}, {window_end.isoformat() if window_end else '—'}]",
        "duplicate_exposure": "同一访客同一变体多次曝光不重复计数",
        "cross_session_conversion": "同一访客任意会话的转化事件均计入，但必须归属同一实验分配访客",
        "missing_data": "以 data_quality 状态与 reasons 显式表达，不伪造零值；零转化返回 0.0 而非 None",
        "causality": "统计结果只描述观察窗口内的相关差异，不构成因果证明",
        "target_metrics": experiment.target_metrics or [],
        "guardrail_metrics": experiment.guardrail_metrics or [],
    }
