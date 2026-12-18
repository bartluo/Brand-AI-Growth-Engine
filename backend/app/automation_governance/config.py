"""P4-M23 治理检测集中配置（阈值、窗口、文案）。

所有阈值集中定义并明确说明口径，便于审计与前端展示。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.growth_automation.analytics import MAX_WINDOW_DAYS

# 默认治理回看窗口（天）
DEFAULT_WINDOW_DAYS = 14
# 单次扫描允许的最大回看天数
MAX_SCAN_WINDOW_DAYS = MAX_WINDOW_DAYS

# 治理检测阈值（集中配置）
GOVERNANCE_THRESHOLDS: dict[str, Any] = {
    # ---- 触发条件重叠 / 重复触发 ----
    # 判定「重复触发风险」所需的最少共同事件数（运行实例级别证据）
    "duplicate_trigger_min_shared_events": 2,
    # ---- 任务重复创建 ----
    # 同一业务计划 + 同一任务类型下，不同规则各自创建任务的数量阈值
    "duplicate_task_min_count": 2,
    # ---- 依赖关系 ----
    "max_dependency_chain_length": 4,
    # ---- 执行频率 ----
    # 统计窗口内单规则运行数 ≥ 该值视为高频触发
    "high_frequency_runs": 30,
    # 高频触发同时平均触发间隔（分钟）低于该值视为短时间高频
    "high_frequency_min_interval_minutes": 10,
    # 短时突发：任意滑动窗口（分钟）内的运行数 ≥ 该值视为突发高频
    "high_frequency_burst_minutes": 60,
    "high_frequency_burst_runs": 20,
    # 失败率异常：窗口内已完成运行 ≥ min_runs 且失败率 ≥ 该值
    "failure_rate_high": 0.3,
    # 重试率异常：窗口内运行 ≥ min_runs 且重试率 ≥ 该值
    "retry_rate_high": 0.3,
    # 人工接管集中：人工接管数 ≥ 该值或占比 ≥ 0.2
    "manual_review_count": 3,
    "manual_review_ratio": 0.2,
    # 频率类检测所需最少运行样本数（不足不出确认结论）
    "min_runs": 5,
    # ---- 转化异常 ----
    "conversion_anomaly_min_runs": 10,
    # 归因转化下降幅度（占比差值）阈值
    "conversion_drop_ratio": 0.2,
    # 两期样本均需达到的最小转化样本数
    "min_conversion_sample": 3,
}

# 检测项定义（扫描记录中的 detection_config 快照）
DETECTIONS: dict[str, str] = {
    "trigger_overlap": "触发条件重叠",
    "action_conflict": "规则动作冲突",
    "dependency_risk": "规则依赖风险",
    "execution_frequency": "执行频率风险",
    "version_evidence": "版本与证据风险",
    "conversion_anomaly": "业务转化异常",
}

# 动作类型中文说明（与 M18 rulespec.ACTION_PARAM_SCHEMA 保持一致）
ACTION_LABELS: dict[str, str] = {
    "create_task": "创建执行任务",
    "create_task_group": "按模板拆解任务组",
    "check_dependencies": "检查依赖",
    "remind_owner": "提醒负责人",
    "route_to_manual": "转人工处理",
}

# 会创建 M16 任务的动作类型
TASK_CREATING_ACTIONS = ("create_task", "create_task_group")


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def resolve_brand(auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def now() -> datetime:
    return datetime.now(timezone.utc)


def aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def ratio(numerator: int | None, denominator: int | None) -> float | None:
    """比率：分母为 0 时返回 None（JSON null），不返回 0%。"""
    if not denominator:
        return None
    return round(float(numerator or 0) / float(denominator), 4)


def resolve_window(
    window_days: int | None,
    offset_minutes: int,
) -> tuple[datetime, datetime]:
    """解析治理统计窗口（默认最近 DEFAULT_WINDOW_DAYS 天）。"""
    days = DEFAULT_WINDOW_DAYS if window_days is None else window_days
    if isinstance(days, bool) or not isinstance(days, int) or days < 1 or days > MAX_SCAN_WINDOW_DAYS:
        _raise(422, "INVALID_WINDOW_DAYS", f"治理回看天数必须在 1 ~ {MAX_SCAN_WINDOW_DAYS} 之间")
    if offset_minutes < -720 or offset_minutes > 840:
        _raise(422, "INVALID_TIMEZONE_OFFSET", "时区偏移超出允许范围（-720 ~ 840 分钟）")
    tz = timezone(timedelta(minutes=offset_minutes))
    end_local = now().astimezone(tz)
    start_local = end_local - timedelta(days=days)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def merge_thresholds(overrides: dict[str, Any] | None) -> dict[str, Any]:
    """合并阈值覆盖（只接受已知键与数值，未知键拒绝）。"""
    thresholds = dict(GOVERNANCE_THRESHOLDS)
    for key, value in (overrides or {}).items():
        if key not in GOVERNANCE_THRESHOLDS:
            _raise(422, "UNKNOWN_THRESHOLD", f"未知阈值配置项：{key}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            _raise(422, "INVALID_THRESHOLD_VALUE", f"阈值 {key} 必须为数值")
        thresholds[key] = value
    return thresholds


def as_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def load_rules(db: Session, brand_id: uuid.UUID, rule_ids: list[uuid.UUID] | None = None) -> list:
    from sqlalchemy import select

    from app.models.growth_automation import GrowthAutomationRule

    stmt = select(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == brand_id)
    if rule_ids:
        stmt = stmt.where(GrowthAutomationRule.id.in_(rule_ids))
    return list(db.scalars(stmt.order_by(GrowthAutomationRule.created_at.asc())).all())
