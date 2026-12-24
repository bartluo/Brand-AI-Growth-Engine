"""P4-M30 实验监控规则与统计口径（规则版本 M30-R1）。

设计原则：
- 所有阈值、适用条件、自由度与显著性水平显式声明；
- 样本不足时不报样本比例异常（SRM），也不把未知数据伪装成零值；
- 统计异常只作为风险提示与证据，不自动修改实验配置、不宣布实验结果无效。
"""
from __future__ import annotations

import math
from typing import Any

MONITORING_RULE_VERSION = "M30-R1"

# 统计口径
DEFAULT_WINDOW_MINUTES = 60
EVENT_DISTRIBUTION_BUCKETS = 6
MIN_SAMPLE_FOR_METRIC = 30
MIN_EXPOSURE_EVENTS_FOR_DUPLICATE_RATIO = 50

# 样本比例异常（SRM：chi-square goodness-of-fit）
SRM_METHOD = "chi_square_goodness_of_fit"
SRM_MIN_ASSIGNMENTS = 200
SRM_MIN_EXPECTED_PER_VARIANT = 5
SRM_ALPHA = 0.001
SRM_CRITICAL_ALPHA = 1e-6

# 流量分配与数据完整性
RATIO_DEVIATION_WARNING = 0.05   # 5 个百分点
RATIO_DEVIATION_CRITICAL = 0.15  # 15 个百分点
EXPOSURE_RATE_WARNING = 0.5      # 有效曝光访客 / 分配访客
DUPLICATE_EVENT_RATIO_WARNING = 0.30

# 新鲜度与延迟（分钟）
FRESHNESS_WARNING_MINUTES = 60
FRESHNESS_CRITICAL_MINUTES = 240
INGESTION_DELAY_WARNING_MINUTES = 30
INGESTION_DELAY_CRITICAL_MINUTES = 120

# 异常增长
EVENT_SPIKE_FACTOR = 5.0
EVENT_SPIKE_MIN_COUNT = 100


def _gamma_q(a: float, x: float) -> float:
    """正则化上不完全 Gamma 函数 Q(a, x)，用于卡方检验 p 值（无外部依赖）。"""
    if x <= 0:
        return 1.0
    if x < a + 1.0:
        # 级数展开求 P(a, x)，再取 Q = 1 - P
        term = 1.0 / a
        total = term
        for n in range(1, 1000):
            term *= x / (a + n)
            total += term
            if abs(term) < abs(total) * 1e-14:
                break
        return max(0.0, min(1.0, 1.0 - total * math.exp(-x + a * math.log(x) - math.lgamma(a))))
    # 连分式求 Q(a, x)
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < tiny:
            d = tiny
        c = b + an / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return max(0.0, min(1.0, math.exp(-x + a * math.log(x) - math.lgamma(a)) * h))


def chi_square_sf(statistic: float, df: int) -> float:
    """卡方分布右尾概率 P(X > statistic)。"""
    if df <= 0 or statistic < 0:
        return 1.0
    return _gamma_q(df / 2.0, statistic / 2.0)


def srm_check(
    assignments: dict[str, int],
    weights: dict[str, int],
    *,
    min_assignments: int = SRM_MIN_ASSIGNMENTS,
    min_expected_per_variant: int = SRM_MIN_EXPECTED_PER_VARIANT,
    alpha: float = SRM_ALPHA,
    critical_alpha: float = SRM_CRITICAL_ALPHA,
) -> dict[str, Any]:
    """样本比例异常（SRM）检测。

    适用条件：变体数 >= 2、总分配样本 >= min_assignments、每个变体期望样本 >= min_expected_per_variant。
    自由度 df = k - 1，显著性水平 alpha（默认 0.001，critical 阈值默认 1e-6）。
    条件不满足时返回 applicable=False 且不给出异常结论。
    """
    total = sum(assignments.values())
    total_weight = sum(weights.values())
    df = max(0, len(assignments) - 1)
    base = {
        "method": SRM_METHOD,
        "applicable": False,
        "sufficient": False,
        "total_assignments": total,
        "df": df,
        "alpha": alpha,
        "critical_alpha": critical_alpha,
        "min_assignments": min_assignments,
        "min_expected_per_variant": min_expected_per_variant,
        "chi_square": None,
        "p_value": None,
        "anomaly": False,
        "severity": None,
        "expected_ratios": {},
        "actual_ratios": {},
    }
    if total_weight <= 0 or len(assignments) < 2:
        base["reason"] = "有效变体不足或权重总和为 0，不具备卡方检验条件"
        return base
    expected_ratios = {vid: weights.get(vid, 0) / total_weight for vid in assignments}
    actual_ratios = {vid: (count / total if total else 0.0) for vid, count in assignments.items()}
    base["expected_ratios"] = expected_ratios
    base["actual_ratios"] = actual_ratios
    expected_counts = {vid: total * ratio for vid, ratio in expected_ratios.items()}
    if total < min_assignments or min(expected_counts.values()) < min_expected_per_variant:
        base["reason"] = (
            f"样本不足：需总分配 >= {min_assignments} 且各变体期望 >= "
            f"{min_expected_per_variant}，当前总分配 {total}"
        )
        return base
    chi2 = sum(
        (assignments[vid] - expected_counts[vid]) ** 2 / expected_counts[vid]
        for vid in assignments
    )
    p_value = chi_square_sf(chi2, df)
    base.update(
        applicable=True,
        sufficient=True,
        chi_square=round(chi2, 6),
        p_value=p_value,
        expected_counts={k: round(v, 3) for k, v in expected_counts.items()},
        anomaly=p_value < alpha,
        severity=("critical" if p_value < critical_alpha else "high") if p_value < alpha else None,
        interpretation="统计异常仅标记风险并提供证据，不直接等同于实验结果无效，不自动修改实验",
    )
    return base


def definitions(
    window_start: Any,
    window_end: Any,
    *,
    rule_version: str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """监控指标口径定义（与 M28 分析同口径，绝不回写 M28 快照）。"""
    cfg = config or {}
    srm_min = cfg.get("srm_min_assignments", SRM_MIN_ASSIGNMENTS)
    srm_expected = cfg.get("srm_min_expected_per_variant", SRM_MIN_EXPECTED_PER_VARIANT)
    srm_a = cfg.get("srm_alpha", SRM_ALPHA)
    fresh_w = cfg.get("freshness_warning_minutes", FRESHNESS_WARNING_MINUTES)
    fresh_c = cfg.get("freshness_critical_minutes", FRESHNESS_CRITICAL_MINUTES)
    delay_w = cfg.get("ingestion_delay_warning_minutes", INGESTION_DELAY_WARNING_MINUTES)
    delay_c = cfg.get("ingestion_delay_critical_minutes", INGESTION_DELAY_CRITICAL_MINUTES)
    return {
        "rule_version": rule_version or MONITORING_RULE_VERSION,
        "data_source": "growth_experiment_assignments_and_events",
        "window": f"[{window_start.isoformat() if window_start else '—'}, {window_end.isoformat() if window_end else '—'})",
        "assignment": "按 (experiment_id, visitor_id) 唯一分配记录统计；唯一性由数据库约束保证",
        "exposure": "valid_exposure = 存在真实分配且曝光变体与分配变体一致；按 visitor_id 去重计算人数，事件数单独计数",
        "conversion": "valid_conversion = 存在真实分配与有效曝光且转化变体与分配变体一致；按 visitor_id 去重计算人数",
        "conversion_rate": "有效曝光去重访客为分母、其中转化去重访客为分子；分母为 0 时返回 None，非零零转化返回 0.0",
        "conversion_state": "observed=有有效转化；unverified=有曝光但零转化且采集链路无缺失证据；no_exposure=无有效曝光；missing_collection=采集链路缺失",
        "srm": (
            f"{SRM_METHOD}；df=k-1；总分配 >= {srm_min} 且各变体期望 >= "
            f"{srm_expected}；alpha={srm_a}；仅标记风险与证据"
        ),
        "freshness": f"warning > {fresh_w} 分钟，critical > {fresh_c} 分钟",
        "ingestion_delay": f"warning > {delay_w} 分钟，critical > {delay_c} 分钟",
        "causality": "监控结果只描述数据状态与相关变化，不构成因果证明，不自动修改实验或执行动作",
    }
