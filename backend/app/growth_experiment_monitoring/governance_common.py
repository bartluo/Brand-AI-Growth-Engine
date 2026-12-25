"""P4-M32 监控治理成效分析公共约定（口径、窗口、权限、幂等与错误）。"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.core.exceptions import AppError

DEFAULT_WINDOW_DAYS = 7
MAX_WINDOW_DAYS = 366
MIN_TERMINAL_RUNS = 2
LONG_UNRESOLVED_HOURS = 24
KEY_MAX_LENGTH = 160
VIEW_PERMISSION = "content.view"
EDIT_PERMISSION = "content.edit"
APPROVE_PERMISSION = "growth.monitoring_policy_approve"

TERMINAL_RUN_STATUSES = ("succeeded", "succeeded_with_anomalies", "insufficient_data", "failed")
SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
SEVERE_SEVERITIES = ("critical", "high")
DURATION_BUCKET_LABELS = ("<1h", "1-6h", "6-24h", "1-7d", ">7d")

CAUSALITY_DISCLAIMER = (
    "本报告仅描述观察到的关联与时间变化，不能证明策略版本变化导致异常数量变化；"
    "受时间窗口、实验 cohort、样本量和数据完整性影响，任何阈值或配置调整须由人工按 M31 既有流程决策。"
)
NON_BINDING_NOTICE = (
    "优化建议仅作为人工决策材料，不会自动修改 M31 策略配置、创建策略版本、审批、发布、回滚，"
    "也不会调整实验流量/变体/预算或宣布实验胜出。"
)


class GovernanceError(AppError):
    """M32 治理分析业务错误（统一 AppError 响应格式）。"""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(code, message, status_code)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def iso(value: datetime | None) -> str | None:
    parsed = as_utc(value)
    return parsed.isoformat() if parsed else None


def parse_window(
    window_start: datetime | None,
    window_end: datetime | None,
    *,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """解析并校验统计时间窗口（左闭右开）。"""
    end = as_utc(window_end) or as_utc(now) or datetime.now(UTC)
    start = as_utc(window_start) or (end - timedelta(days=DEFAULT_WINDOW_DAYS))
    if start >= end:
        raise GovernanceError("INVALID_WINDOW", "窗口开始时间必须早于结束时间", 400)
    if (end - start) > timedelta(days=MAX_WINDOW_DAYS):
        raise GovernanceError("INVALID_WINDOW", f"窗口跨度不得超过 {MAX_WINDOW_DAYS} 天", 400)
    if start.year < 2000:
        raise GovernanceError("INVALID_WINDOW", "窗口开始时间超出允许范围", 400)
    return start, end


def window_descriptor(start: datetime, end: datetime) -> dict[str, Any]:
    return {
        "window_start": iso(start),
        "window_end": iso(end),
        "window_days": round((end - start).total_seconds() / 86400, 4),
        "boundary": "[window_start, window_end)",
    }


def actor_of(auth: AuthContext) -> str:
    return str(auth.user_id or auth.api_key_id or "system")


def require_brand(db: Session, auth: AuthContext, brand_id: uuid.UUID) -> None:
    if not auth.can_access_brand(brand_id):
        raise GovernanceError("BRAND_FORBIDDEN", "无权访问该品牌", 403)
    from app.models import Brand

    if db.get(Brand, brand_id) is None:
        raise GovernanceError("BRAND_NOT_FOUND", "品牌不存在", 404)


def require_permission(auth: AuthContext, code: str, error_code: str) -> None:
    if not auth.has_permission(code):
        raise GovernanceError(error_code, f"缺少必要权限: {code}", 403)


def require_idempotency_key(raw: str | None) -> str:
    if raw is None:
        raise GovernanceError("IDEMPOTENCY_KEY_REQUIRED", "写操作必须提供 Idempotency-Key 请求头", 400)
    key = raw.strip()
    if not key or len(key) > KEY_MAX_LENGTH or any(c in key for c in ("\x00", "\n", "\r")):
        raise GovernanceError("INVALID_IDEMPOTENCY_KEY", "幂等键格式无效", 400)
    return key


def payload_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()


def metric_definitions(descriptor: dict[str, Any]) -> dict[str, Any]:
    """所有指标的分子、分母、时间窗口、过滤条件与缺失数据处理方式。"""
    return {
        "time_window": descriptor,
        "inspection_total": {
            "numerator": "窗口内创建的巡检运行记录数",
            "denominator": "不适用（计数）",
            "time_window": "growth_experiment_inspection_runs.created_at ∈ [window_start, window_end)",
            "filters": "brand_id；可选 strategy_id / strategy_version / anomaly_type（异常类型筛选按关联异常 narrowing 实验集合）",
            "missing_data_handling": "0 条巡检运行明确返回 no_inspection，不视为失败率 0",
        },
        "inspection_success_failed_insufficient": {
            "numerator": "按终态 status 分组计数：succeeded / succeeded_with_anomalies 为成功，failed 为失败，insufficient_data 为数据不足；pending/running 单列为未完成",
            "denominator": "窗口内全部巡检运行记录数",
            "time_window": "同上",
            "filters": "brand_id",
            "missing_data_handling": "无巡检记录时各项为 null + data_status=no_inspection，不伪造 0",
        },
        "inspection_failure_rate": {
            "numerator": "status='failed' 的终态巡检运行数",
            "denominator": "终态巡检运行数（succeeded / succeeded_with_anomalies / insufficient_data / failed）",
            "time_window": "同上",
            "filters": "brand_id；排除 pending/running",
            "missing_data_handling": "分母不足 MIN_TERMINAL_RUNS 或为 0 时返回 null + insufficient_data，不伪造零失败",
        },
        "data_unavailable_rate": {
            "numerator": "status='insufficient_data' 或 status='failed' 的终态巡检运行数（两类分别给出，合并率标注为不可用占比）",
            "denominator": "终态巡检运行数",
            "time_window": "同上",
            "filters": "brand_id；排除 pending/running",
            "missing_data_handling": "分母不足时返回 null + insufficient_data",
        },
        "anomaly_lifecycle_events": {
            "numerator": "窗口内异常历史动作计数：detected=创建、persisted=更新、auto_resolved/resolve=恢复、reopened=重新打开",
            "denominator": "不适用（计数）",
            "time_window": "growth_experiment_anomaly_histories.created_at ∈ [window_start, window_end)",
            "filters": "brand_id",
            "missing_data_handling": "无巡检时返回 no_inspection；有足够巡检但无事件时返回 0（区分零异常与无数据）",
        },
        "severity_and_type_distribution": {
            "numerator": "窗口内首次发现（first_detected_at ∈ 窗口）的异常按 severity / anomaly_type 分组计数",
            "denominator": "窗口内首次发现异常总数",
            "time_window": "growth_experiment_anomalies.first_detected_at ∈ [window_start, window_end)",
            "filters": "brand_id；按 anomaly_type 过滤时同步过滤分子与分母",
            "missing_data_handling": "分母为 0 时占比为 null + zero_anomalies（若巡检充分）或 insufficient_data（若巡检不足）",
        },
        "strategy_version_coverage": {
            "numerator": "窗口内巡检运行按固定 (strategy_id, strategy_version, policy_source) 分组计数",
            "denominator": "窗口内巡检运行总数",
            "time_window": "growth_experiment_inspection_runs.created_at ∈ [window_start, window_end)",
            "filters": "brand_id；无 active 策略的固定为 fallback_default",
            "missing_data_handling": "未固定策略版本的历史运行单列为 unknown_version，不隐式归入任何策略版本",
        },
        "anomaly_durations": {
            "numerator": "resolved_at ∈ 窗口的异常，时长 = resolved_at - first_detected_at（秒），按桶分布与中位数/P95 汇总",
            "denominator": "窗口内已恢复异常总数",
            "time_window": "growth_experiment_anomalies.resolved_at ∈ [window_start, window_end)",
            "filters": "brand_id",
            "missing_data_handling": "窗口内无恢复异常时样本为 0 且统计量为 null + insufficient_data，不用 0 秒冒充",
        },
        "long_unresolved_anomalies": {
            "numerator": "status ∉ ('resolved') 且 (window_end - first_detected_at) >= 24 小时的异常数与年龄分布",
            "denominator": "不适用（风险清单）",
            "time_window": "first_detected_at < window_end 且截至 window_end 仍未恢复",
            "filters": "brand_id",
            "missing_data_handling": "无长期未处理异常返回空清单（不是数据不足）",
        },
        "experiment_variant_risk_distribution": {
            "numerator": "窗口内首次发现异常按 experiment_id / variant_id 分组计数及严重度加权分（critical=4, high=3, medium=2, low=1, info=0）",
            "denominator": "窗口内首次发现异常总数",
            "time_window": "growth_experiment_anomalies.first_detected_at ∈ [window_start, window_end)",
            "filters": "brand_id；variant_id 为空时单列 unassigned",
            "missing_data_handling": "零异常返回空分布；不将未反馈异常视为有效或误报",
        },
        "false_positive_rate": {
            "numerator": "以每个异常最新一条反馈为准，feedback_type='false_positive' 的已反馈异常数",
            "denominator": "窗口内有人工反馈的异常去重数（已反馈样本；未反馈异常明确排除）",
            "time_window": "growth_experiment_monitoring_governance_feedback.created_at ∈ [window_start, window_end)",
            "filters": "brand_id；更正反馈以新审计事件形成最新有效反馈，历史反馈全部保留",
            "missing_data_handling": "已反馈样本为 0 时返回 null + insufficient_data；未反馈异常不进入分母且不自动算作有效或误报",
        },
        "causality": CAUSALITY_DISCLAIMER,
        "data_status_semantics": {
            "no_inspection": "窗口内无任何巡检运行记录（区分于零异常）",
            "insufficient_data": "有巡检但终态运行不足 MIN_TERMINAL_RUNS 或无任何可用观测，不得伪造零值",
            "zero_anomalies": "巡检样本充分且窗口内首次发现异常数为 0（真实的零异常）",
            "ok": "样本满足最低口径，指标可计算；仍需注意相关性非因果性",
        },
        "min_terminal_runs": MIN_TERMINAL_RUNS,
        "long_unresolved_hours": LONG_UNRESOLVED_HOURS,
    }
