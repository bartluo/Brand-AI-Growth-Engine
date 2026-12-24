"""P4-M31 监控策略规则定义、默认值与严格服务端校验。

默认配置与 M30-R1 规则常量逐项一致；所有字段具备类型、范围与默认值，
缺失配置自动使用已验证默认值；非法阈值、越界数值、相互矛盾配置及
试图关闭关键数据完整性保护的配置一律拒绝。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.growth_experiment_monitoring import rules as m30_rules
from app.models.growth_experiment_monitoring import ANOMALY_SEVERITIES
from app.models.growth_experiment_monitoring_policy import (
    PROTECTED_RULE_TOGGLES,
    PROTECTED_SEVERITY_MINIMUMS,
    SEVERITY_RANK,
)

POLICY_CONFIG_VERSION = "M31-R1"

# 字段规格：类型 -> (最小值, 最大值)
NUMERIC_SPECS: dict[str, tuple[type, float, float]] = {
    "window_minutes": (int, 1, 1440),
    "srm_alpha": (float, 1e-9, 0.1),
    "srm_critical_alpha": (float, 1e-12, 0.01),
    "srm_min_assignments": (int, 50, 100000),
    "srm_min_expected_per_variant": (int, 1, 1000),
    "ratio_deviation_warning": (float, 0.001, 0.5),
    "ratio_deviation_critical": (float, 0.001, 0.9),
    "exposure_rate_warning": (float, 0.01, 1.0),
    "duplicate_event_ratio_warning": (float, 0.01, 1.0),
    "freshness_warning_minutes": (int, 1, 10080),
    "freshness_critical_minutes": (int, 1, 43200),
    "ingestion_delay_warning_minutes": (int, 1, 10080),
    "ingestion_delay_critical_minutes": (int, 1, 43200),
    "min_sample_for_metric": (int, 1, 100000),
    "event_spike_factor": (float, 1.1, 100.0),
    "event_spike_min_count": (int, 10, 100000),
}

DEFAULT_CONFIG: dict[str, Any] = {
    "window_minutes": m30_rules.DEFAULT_WINDOW_MINUTES,
    "srm_alpha": m30_rules.SRM_ALPHA,
    "srm_critical_alpha": m30_rules.SRM_CRITICAL_ALPHA,
    "srm_min_assignments": m30_rules.SRM_MIN_ASSIGNMENTS,
    "srm_min_expected_per_variant": m30_rules.SRM_MIN_EXPECTED_PER_VARIANT,
    "ratio_deviation_warning": m30_rules.RATIO_DEVIATION_WARNING,
    "ratio_deviation_critical": m30_rules.RATIO_DEVIATION_CRITICAL,
    "exposure_rate_warning": m30_rules.EXPOSURE_RATE_WARNING,
    "duplicate_event_ratio_warning": m30_rules.DUPLICATE_EVENT_RATIO_WARNING,
    "freshness_warning_minutes": m30_rules.FRESHNESS_WARNING_MINUTES,
    "freshness_critical_minutes": m30_rules.FRESHNESS_CRITICAL_MINUTES,
    "ingestion_delay_warning_minutes": m30_rules.INGESTION_DELAY_WARNING_MINUTES,
    "ingestion_delay_critical_minutes": m30_rules.INGESTION_DELAY_CRITICAL_MINUTES,
    "min_sample_for_metric": m30_rules.MIN_SAMPLE_FOR_METRIC,
    "event_spike_factor": m30_rules.EVENT_SPIKE_FACTOR,
    "event_spike_min_count": m30_rules.EVENT_SPIKE_MIN_COUNT,
    "severity_mapping": {},
    "enabled_rules": {},
}

# 默认严重程度映射（与 M30-R1 判定一致）
DEFAULT_SEVERITY_MAPPING: dict[str, str] = {
    "COLLECTION_MISSING": "critical",
    "EXPOSURE_NOT_BOUND_TO_ASSIGNMENT": "critical",
    "SRM_CHI_SQUARE": "high",
    "TRAFFIC_RATIO_DEVIATION": "medium",
    "EXPOSURE_MISSING": "high",
    "EXPOSURE_DROP": "medium",
    "CONVERSION_ZERO_UNVERIFIED": "medium",
    "INGESTION_DELAY": "medium",
    "FRESHNESS_STALE": "medium",
    "REPEAT_EXPOSURE_HIGH": "medium",
    "EXPOSURE_EVENT_SPIKE": "medium",
    "EXPERIMENT_OVERDUE": "low",
}

KNOWN_ANOMALY_CODES = frozenset(DEFAULT_SEVERITY_MAPPING)

KNOWN_RULE_TOGGLES = frozenset(
    (
        "srm_check",
        "ratio_deviation",
        "exposure_rate",
        "conversion_zero_unverified",
        "ingestion_delay",
        "freshness",
        "repeat_exposure",
        "event_spike",
        "experiment_overdue",
        "data_collection",
        "data_integrity",
    )
)


@dataclass
class PolicyValidationResult:
    valid: bool
    config: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    defaults_applied: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "config": self.config,
            "errors": self.errors,
            "defaults_applied": self.defaults_applied,
        }


def canonical_config_hash(config: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(config, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def validate_policy_config(raw: Any) -> PolicyValidationResult:
    """严格校验规则配置；返回规范化配置（含默认值）与逐项错误列表。"""
    errors: list[str] = []
    defaults_applied: list[str] = []
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        return PolicyValidationResult(False, errors=["配置必须是 JSON 对象"])

    allowed_keys = set(NUMERIC_SPECS) | {"severity_mapping", "enabled_rules"}
    unknown = sorted(set(raw) - allowed_keys)
    if unknown:
        errors.append(f"禁止的配置字段: {', '.join(unknown)}")

    config: dict[str, Any] = {}
    for key, (expected_type, low, high) in NUMERIC_SPECS.items():
        if key not in raw:
            config[key] = DEFAULT_CONFIG[key]
            defaults_applied.append(key)
            continue
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            errors.append(f"{key} 必须是数值类型")
            continue
        if expected_type is int:
            if isinstance(value, float) and not value.is_integer():
                errors.append(f"{key} 必须是整数")
                continue
            value = int(value)
        else:
            value = float(value)
        if value < low or value > high:
            errors.append(f"{key} 超出允许范围 [{low}, {high}]：{value}")
            continue
        config[key] = value

    severity_mapping = dict(DEFAULT_SEVERITY_MAPPING)
    raw_severity = raw.get("severity_mapping", {})
    if not isinstance(raw_severity, dict):
        errors.append("severity_mapping 必须是对象")
    else:
        for code, severity in raw_severity.items():
            if code not in KNOWN_ANOMALY_CODES:
                errors.append(f"severity_mapping 包含未知异常编码: {code}")
                continue
            if severity not in ANOMALY_SEVERITIES:
                errors.append(f"severity_mapping[{code}] 严重程度无效: {severity}")
                continue
            minimum = PROTECTED_SEVERITY_MINIMUMS.get(code)
            if minimum and SEVERITY_RANK[severity] < SEVERITY_RANK[minimum]:
                errors.append(f"关键保护异常 {code} 严重程度不得低于 {minimum}")
                continue
            severity_mapping[code] = severity
    config["severity_mapping"] = severity_mapping

    enabled_rules = {key: True for key in KNOWN_RULE_TOGGLES}
    raw_enabled = raw.get("enabled_rules", {})
    if not isinstance(raw_enabled, dict):
        errors.append("enabled_rules 必须是对象")
    else:
        for toggle, enabled in raw_enabled.items():
            if toggle not in KNOWN_RULE_TOGGLES:
                errors.append(f"enabled_rules 包含未知规则开关: {toggle}")
                continue
            if not isinstance(enabled, bool):
                errors.append(f"enabled_rules[{toggle}] 必须是布尔值")
                continue
            if toggle in PROTECTED_RULE_TOGGLES and not enabled:
                errors.append(f"关键数据完整性保护规则 {toggle} 不允许关闭")
                continue
            enabled_rules[toggle] = enabled
    config["enabled_rules"] = enabled_rules

    # 交叉字段一致性校验
    if "srm_alpha" in config and "srm_critical_alpha" in config:
        if config["srm_critical_alpha"] >= config["srm_alpha"]:
            errors.append("srm_critical_alpha 必须严格小于 srm_alpha")
    if "srm_min_assignments" in config and "srm_min_expected_per_variant" in config:
        if config["srm_min_assignments"] < 2 * config["srm_min_expected_per_variant"]:
            errors.append("srm_min_assignments 必须至少为 srm_min_expected_per_variant 的 2 倍")
    for field_warning, field_critical in (
        ("ratio_deviation_warning", "ratio_deviation_critical"),
        ("freshness_warning_minutes", "freshness_critical_minutes"),
        ("ingestion_delay_warning_minutes", "ingestion_delay_critical_minutes"),
    ):
        if field_warning in config and field_critical in config:
            if config[field_critical] <= config[field_warning]:
                errors.append(f"{field_critical} 必须严格大于 {field_warning}")

    return PolicyValidationResult(not errors, config, errors, defaults_applied)


def effective_severity(config: dict[str, Any], code: str, base_severity: str) -> str:
    """按策略严重程度映射调整候选异常严重程度（不低于关键保护下限）。"""
    override = config.get("severity_mapping", {}).get(code)
    if override is None:
        return base_severity
    minimum = PROTECTED_SEVERITY_MINIMUMS.get(code)
    if minimum and SEVERITY_RANK[override] < SEVERITY_RANK[minimum]:
        return minimum
    return override


def rule_enabled(config: dict[str, Any], toggle: str) -> bool:
    """检查规则开关；关键数据完整性保护始终开启。"""
    if toggle in PROTECTED_RULE_TOGGLES:
        return True
    return bool(config.get("enabled_rules", {}).get(toggle, True))


def srm_parameters(config: dict[str, Any]) -> dict[str, Any]:
    return {
        "min_assignments": config["srm_min_assignments"],
        "min_expected_per_variant": config["srm_min_expected_per_variant"],
        "alpha": config["srm_alpha"],
        "critical_alpha": config["srm_critical_alpha"],
    }
