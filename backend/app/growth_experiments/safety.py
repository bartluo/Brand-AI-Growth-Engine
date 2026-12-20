"""P4-M28 实验启动前检查与异常预警。

只负责发现和提示，不自动修改实验配置、不自动宣布实验结果。
blocking 级别问题会阻止启动；warning 级别问题只提示，由负责人自行判断。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GrowthExperiment, GrowthExperimentVariant

MIN_TARGET_SAMPLE_SIZE = 10
MIN_VARIANTS = 2
MAX_CONTROL_COUNT = 1
RATIO_DEVIATION_THRESHOLD = 0.05
EXPOSURE_RATIO_THRESHOLD = 0.5

# P4-M28-R2-3：曝光>0 且有效转化为 0 时的判定依据。
# 现有 M14 第一方追踪与 M28 实验事件采集入口均不持久化被拒/被忽略/被过滤事件
# （失败只出现在 HTTP 响应体，不留库、不留结构化日志），也缺少最后成功接收时间、
# 拒收计数等健康字段，因此系统没有任何可验证的采集健康证据。
CONVERSION_ZERO_BASIS = (
    "现有采集链路不持久化被拒/被忽略事件，也不提供采集健康或数据源可用性信号；"
    "曝光>0 且有效转化为 0 既无法证明真实零转化，也无法证明转化数据源缺失"
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _overlap(a_start, a_end, b_start, b_end) -> bool:
    """两个区间是否有交集；None 表示开放（未设置）边界。"""
    left = None
    for value in (a_start, b_start):
        if value is not None and (left is None or value > left):
            left = value
    right = None
    for value in (a_end, b_end):
        if value is not None and (right is None or value < right):
            right = value
    if left is not None and right is not None:
        return left <= right
    return True


def validate_experiment(db: Session, experiment: GrowthExperiment) -> dict[str, Any]:
    """启动前检查。返回 {valid, issues, blocking}。"""
    issues: list[dict[str, str]] = []
    variants = list(
        db.scalars(
            select(GrowthExperimentVariant)
            .where(GrowthExperimentVariant.experiment_id == experiment.id)
            .order_by(GrowthExperimentVariant.created_at)
        ).all()
    )

    if len(variants) < MIN_VARIANTS:
        issues.append(
            {"code": "NOT_ENOUGH_VARIANTS", "severity": "blocking", "message": f"至少需要 {MIN_VARIANTS} 个变体（一个对照组 + 至少一个实验组）"}
        )
    control_count = sum(1 for variant in variants if variant.is_control)
    if control_count != MAX_CONTROL_COUNT:
        issues.append(
            {"code": "CONTROL_GROUP_MISMATCH", "severity": "blocking", "message": f"必须恰好有 {MAX_CONTROL_COUNT} 个对照组（当前 {control_count} 个）"}
        )
    empty_names = [variant.name for variant in variants if not (variant.name or "").strip()]
    if empty_names:
        issues.append({"code": "EMPTY_VARIANT_NAME", "severity": "blocking", "message": "存在未命名的变体"})

    total_weight = sum(variant.traffic_weight for variant in variants)
    if any(variant.traffic_weight < 0 for variant in variants):
        issues.append({"code": "NEGATIVE_WEIGHT", "severity": "blocking", "message": "变体权重不能为负"})
    if total_weight <= 0:
        issues.append({"code": "ZERO_WEIGHT_TOTAL", "severity": "blocking", "message": "变体流量权重总和必须大于 0"})

    if not (experiment.objective or "").strip():
        issues.append({"code": "OBJECTIVE_MISSING", "severity": "blocking", "message": "必须填写实验目标"})
    if not (experiment.hypothesis or "").strip():
        issues.append({"code": "HYPOTHESIS_MISSING", "severity": "blocking", "message": "必须填写实验假设"})
    if not experiment.target_metrics:
        issues.append({"code": "TARGET_METRICS_MISSING", "severity": "blocking", "message": "必须配置至少一个目标指标"})

    window_ok = True
    if experiment.observation_window_minutes is None or experiment.observation_window_minutes <= 0:
        issues.append({"code": "INVALID_OBSERVATION_WINDOW", "severity": "blocking", "message": "观察窗口必须大于 0"})
        window_ok = False
    if (
        window_ok
        and experiment.start_at is not None
        and experiment.end_at is not None
        and experiment.end_at <= experiment.start_at
    ):
        issues.append({"code": "INVALID_WINDOW_RANGE", "severity": "blocking", "message": "结束时间必须晚于开始时间"})

    if experiment.target_sample_size is None or experiment.target_sample_size < MIN_TARGET_SAMPLE_SIZE:
        issues.append(
            {
                "code": "TARGET_SAMPLE_TOO_SMALL",
                "severity": "blocking",
                "message": f"目标样本量至少应为 {MIN_TARGET_SAMPLE_SIZE}",
            }
        )
    if experiment.traffic_fraction is not None and not (0 < experiment.traffic_fraction <= 1):
        issues.append({"code": "INVALID_TRAFFIC_FRACTION", "severity": "blocking", "message": "流量比例必须在 (0, 1] 区间"})

    # 重复运行 / 污染检查：同一品牌存在其他未结束实验，且目标指标重叠、窗口重叠
    overlaps = list(
        db.scalars(
            select(GrowthExperiment)
            .where(
                GrowthExperiment.brand_id == experiment.brand_id,
                GrowthExperiment.id != experiment.id,
                GrowthExperiment.status.in_(("scheduled", "running", "paused")),
            )
        ).all()
    )
    target_metrics = set(experiment.target_metrics or [])
    polluting = []
    for other in overlaps:
        other_metrics = set(other.target_metrics or [])
        window = _overlap(experiment.start_at, experiment.end_at, other.start_at, other.end_at)
        if window and target_metrics & other_metrics:
            polluting.append(other)
    if polluting:
        names = "、".join(other.name for other in polluting[:5])
        issues.append(
            {
                "code": "OVERLAPPING_EXPERIMENT",
                "severity": "warning",
                "message": f"存在目标指标重叠且时间窗口重叠的未结束实验：{names}，可能导致实验污染",
            }
        )

    blocking = [issue for issue in issues if issue["severity"] == "blocking"]
    return {
        "valid": not blocking,
        "issues": issues,
        "blocking": [issue["code"] for issue in blocking],
        "status": experiment.status,
        "variant_count": len(variants),
        "weight_total": total_weight,
    }


def detect_anomalies(
    *,
    variants: list[dict[str, Any]],
    weights: dict[str, int],
    assigned: dict[str, int],
    exposed: dict[str, int],
    converted: dict[str, int],
    total_exposed: int,
    total_assigned: int,
    target_sample_size: int | None,
    observation_window_minutes: int | None,
    experiment_status: str,
    started_at: datetime | None,
    now: datetime,
    unassigned_exposures: int,
) -> list[dict[str, Any]]:
    """实验异常预警：只提示，不自动修改配置、不宣布结果。"""
    anomalies: list[dict[str, Any]] = []
    total_weight = sum(weights.values())

    for variant in variants:
        variant_id = str(variant["variant_id"])
        weight = weights.get(variant_id, 0)
        assigned_count = assigned.get(variant_id, 0)
        exposed_count = exposed.get(variant_id, 0)
        converted_count = converted.get(variant_id, 0)

        if total_weight > 0 and assigned_count > 0:
            expected = weight / total_weight
            actual = assigned_count / total_assigned if total_assigned else 0.0
            if abs(actual - expected) > RATIO_DEVIATION_THRESHOLD:
                anomalies.append(
                    {
                        "code": "ASSIGNMENT_RATIO_DEVIATION",
                        "severity": "warning",
                        "message": f"变体「{variant['name']}」实际分配比例 {actual:.1%} 明显偏离权重预期 {expected:.1%}",
                    }
                )

        if assigned_count > 0 and exposed_count == 0:
            anomalies.append(
                {
                    "code": "EXPOSURE_MISSING",
                    "severity": "warning",
                    "message": f"变体「{variant['name']}」已分配 {assigned_count} 人但没有任何曝光记录",
                }
            )
        elif assigned_count > 0 and exposed_count / assigned_count < EXPOSURE_RATIO_THRESHOLD:
            anomalies.append(
                {
                    "code": "EXPOSURE_DROP",
                    "severity": "warning",
                    "message": f"变体「{variant['name']}」曝光率仅 {exposed_count / assigned_count:.1%}，低于预期 50%",
                }
            )

        if exposed_count > 0 and converted_count == 0:
            # P4-M28-R2-3：曝光>0 且转化=0 只说明"没有有效转化事件"，不能证明采集链路正常，
            # 也不能证明数据源缺失。当前 M14/M28 采集入口均不持久化被拒/被过滤事件，
            # 因此既没有"链路健康"证据，也没有"链路失败"证据 → 诚实标记为 unverified。
            anomalies.append(
                {
                    "code": "CONVERSION_ZERO_UNVERIFIED",
                    "severity": "warning",
                    # 不降级数据质量：既不能断言真实零转化，也没有证据断言数据缺失。
                    # 该提示只表达"转化数据状态未验证"，不构成数据完整性缺陷的证据。
                    "data_quality": False,
                    "conversion_state": "unverified",
                    "basis": CONVERSION_ZERO_BASIS,
                    "message": f"变体「{variant['name']}」已曝光 {exposed_count} 人但无有效转化事件：转化数据状态未验证（unverified），既不能确认为真实零转化，也不能确认为数据源缺失",
                }
            )

    if unassigned_exposures > 0:
        anomalies.append(
            {
                "code": "TRACKING_WITHOUT_ASSIGNMENT",
                "severity": "warning",
                "message": f"存在 {unassigned_exposures} 条未关联实验分配的曝光记录，曝光与分配链路不完整",
            }
        )

    if target_sample_size and total_exposed < target_sample_size:
        anomalies.append(
            {
                "code": "SAMPLE_BELOW_TARGET",
                "severity": "warning",
                "message": f"当前有效曝光 {total_exposed} 人，低于目标样本量 {target_sample_size}",
            }
        )

    running_beyond_window = (
        experiment_status in ("running", "paused")
        and observation_window_minutes is not None
        and started_at is not None
    )
    if running_beyond_window and (now - started_at).total_seconds() / 60 > observation_window_minutes:
        anomalies.append(
            {
                "code": "EXPERIMENT_OVERDUE",
                "severity": "warning",
                "message": f"实验运行已超过观察窗口 {observation_window_minutes} 分钟，建议评估是否结束",
            }
        )
    return anomalies
