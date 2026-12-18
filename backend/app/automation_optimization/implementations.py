"""P4-M22 优化建议实施验证服务。

边界（必须遵守）：
- 实施记录创建**绝不修改** GrowthAutomationRule、触发条件、动作参数或规则状态，
  也不创建规则版本、不发布规则、不绕过 M18 仿真；
- 实施是否真实完成必须由可信版本证据判定：
  1) 规则版本快照 `growth_automation_rule_versions` 中存在目标版本；
  2) 目标版本快照内容与建议对应的原版本快照不同（规则内容确实变化）；
  3) 目标版本号不超前于规则当前版本。
  三条同时满足才记 `verified`；否则 `pending_verification`（待核实），
  绝不凭用户提交的版本号伪造实施完成；
- 建议必须属于当前品牌且状态为 accepted（人工已接受）才能创建实施记录；
- 同一建议 + 同一规则只允许一条实施记录（重复创建返回既有记录，幂等）；
- 人工"记录实施完成"不代表系统执行了规则变更。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.growth_automation.analytics import MAX_WINDOW_DAYS
from app.models.automation_diagnostics import (
    AutomationDiagnostic,
    AutomationDiagnosticRecommendation,
)
from app.models.automation_optimization import AutomationOptimizationImplementation
from app.models.growth_automation import (
    GrowthAutomationRule,
    GrowthAutomationRuleRelease,
    GrowthAutomationRuleVersion,
)

# 默认观察窗口（天）
DEFAULT_OBSERVATION_DAYS = 7
# 允许的最大观察天数
MAX_OBSERVATION_DAYS = MAX_WINDOW_DAYS
# 实施说明 / 措施最小长度（拒绝空实施记录）
MIN_TEXT_LENGTH = 5

IMPLEMENTATION_STATUS_LABELS: dict[str, str] = {
    "pending_verification": "待核实（缺少可信版本变更证据）",
    "verified": "实施已核实",
    "observing": "实施后观察中",
    "reviewed": "已有复盘快照",
}


def _raise(status: int, code: str, message: str) -> None:
    from app.growth_execution.service import ApiException

    raise ApiException(status, code, message)


def resolve_brand(auth: Any, brand_id: uuid.UUID) -> uuid.UUID:
    if not auth.can_access_brand(brand_id):
        _raise(403, "BRAND_FORBIDDEN", "无权访问该品牌")
    return brand_id


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def load_implementation(
    db: Session, auth: Any, implementation_id: uuid.UUID
) -> AutomationOptimizationImplementation:
    row = db.get(AutomationOptimizationImplementation, implementation_id)
    if row is None:
        _raise(404, "IMPLEMENTATION_NOT_FOUND", "实施记录不存在")
    resolve_brand(auth, row.brand_id)
    return row


def _load_recommendation(
    db: Session, recommendation_id: uuid.UUID
) -> tuple[AutomationDiagnosticRecommendation, AutomationDiagnostic]:
    rec = db.get(AutomationDiagnosticRecommendation, recommendation_id)
    if rec is None:
        _raise(404, "RECOMMENDATION_NOT_FOUND", "建议不存在")
    diag = db.get(AutomationDiagnostic, rec.diagnostic_id)
    if diag is None:
        _raise(409, "DIAGNOSTIC_MISSING", "建议关联的诊断记录缺失")
    return rec, diag


def _version_row(
    db: Session, rule_id: uuid.UUID, brand_id: uuid.UUID, version: int
) -> GrowthAutomationRuleVersion | None:
    return db.scalar(
        select(GrowthAutomationRuleVersion).where(
            GrowthAutomationRuleVersion.rule_id == rule_id,
            GrowthAutomationRuleVersion.brand_id == brand_id,
            GrowthAutomationRuleVersion.version == version,
        )
    )


def version_diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """快照内容差异（比较全部配置字段，记录前后取值）。"""
    keys = sorted(set(before) | set(after))
    diff: dict[str, dict[str, Any]] = {}
    for key in keys:
        if before.get(key) != after.get(key):
            diff[key] = {"before": before.get(key), "after": after.get(key)}
    return diff


def verify_version_evidence(
    db: Session,
    rule: GrowthAutomationRule,
    original_version: int,
    target_version: int,
) -> dict[str, Any]:
    """判定实施是否具有可信版本证据（只读，绝不修改规则）。"""
    reasons: list[str] = []
    original_row = _version_row(db, rule.id, rule.brand_id, original_version)
    target_row = _version_row(db, rule.id, rule.brand_id, target_version)
    diff: dict[str, dict[str, Any]] = {}

    if target_version <= original_version:
        reasons.append(f"实施后版本 v{target_version} 未高于建议对应版本 v{original_version}")
    if original_row is None:
        reasons.append(f"规则版本快照中不存在建议对应版本 v{original_version}")
    if target_row is None:
        reasons.append(f"规则版本快照中不存在实施后版本 v{target_version}")
    if target_version > int(rule.current_version):
        reasons.append(
            f"实施后版本 v{target_version} 超前于规则当前版本 v{rule.current_version}"
        )
    if original_row is not None and target_row is not None:
        diff = version_diff(original_row.snapshot or {}, target_row.snapshot or {})
        if not diff:
            reasons.append("实施后版本快照内容与建议对应版本完全一致（未见规则内容变化）")

    release = None
    if target_row is not None:
        release = db.scalar(
            select(GrowthAutomationRuleRelease)
            .where(
                GrowthAutomationRuleRelease.brand_id == rule.brand_id,
                GrowthAutomationRuleRelease.rule_id == rule.id,
                GrowthAutomationRuleRelease.rule_version == target_version,
            )
            .order_by(GrowthAutomationRuleRelease.created_at.desc())
            .limit(1)
        )

    verified = not reasons
    return {
        "status": "verified" if verified else "pending_verification",
        "verified": verified,
        "verified_at": _now().isoformat() if verified else None,
        "original_version_row_id": str(original_row.id) if original_row else None,
        "target_version_row_id": str(target_row.id) if target_row else None,
        "target_version_created_at": target_row.created_at.isoformat() if target_row else None,
        "target_version_created_by": target_row.created_by if target_row else None,
        "rule_current_version": int(rule.current_version),
        "release_id": str(release.id) if release else None,
        "released_at": release.created_at.isoformat() if release else None,
        "content_changed": bool(diff),
        "changed_fields": sorted(diff.keys()),
        "content_diff": diff,
        "reasons": reasons,
    }


def _parse_dt(value: datetime | str | None, label: str) -> datetime | None:
    """解析 ISO 时间字符串（允许 None 透传）。"""
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        _raise(422, "INVALID_WINDOW", f"{label}格式不正确，需为 ISO 8601 时间")


def resolve_windows(
    implemented_at: datetime,
    offset_minutes: int,
    observation_days: int,
    baseline_start: datetime | None,
    baseline_end: datetime | None,
    after_start: datetime | None,
    after_end: datetime | None,
) -> tuple[datetime, datetime, datetime, datetime]:
    """解析实施前 / 实施后统计窗口（前后等长，默认各 observation_days 天）。"""
    if offset_minutes < -720 or offset_minutes > 840:
        _raise(422, "INVALID_TIMEZONE_OFFSET", "时区偏移超出允许范围（-720 ~ 840 分钟）")
    if observation_days < 1 or observation_days > MAX_OBSERVATION_DAYS:
        _raise(422, "INVALID_OBSERVATION_DAYS", f"观察天数必须在 1 ~ {MAX_OBSERVATION_DAYS} 之间")
    if (baseline_start is None) != (baseline_end is None):
        _raise(422, "INVALID_WINDOW", "实施前窗口必须同时提供开始与结束时间")
    if (after_start is None) != (after_end is None):
        _raise(422, "INVALID_WINDOW", "实施后窗口必须同时提供开始与结束时间")

    tz = timezone(timedelta(minutes=offset_minutes))
    baseline_start = _parse_dt(baseline_start, "实施前窗口开始时间")
    baseline_end = _parse_dt(baseline_end, "实施前窗口结束时间")
    after_start = _parse_dt(after_start, "实施后窗口开始时间")
    after_end = _parse_dt(after_end, "实施后窗口结束时间")
    impl_local = _aware(_parse_dt(implemented_at, "实施时间")).astimezone(tz)
    after_s = (
        _aware(after_start).astimezone(timezone.utc)
        if after_start
        else impl_local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    )
    after_e = (
        _aware(after_end).astimezone(timezone.utc)
        if after_end
        else after_s + timedelta(days=observation_days)
    )
    base_e = (
        _aware(baseline_end).astimezone(timezone.utc)
        if baseline_end
        else after_s
    )
    base_s = (
        _aware(baseline_start).astimezone(timezone.utc)
        if baseline_start
        else base_e - (after_e - after_s)
    )
    if after_e <= after_s:
        _raise(422, "INVALID_WINDOW", "实施后窗口结束时间必须晚于开始时间")
    if base_e <= base_s:
        _raise(422, "INVALID_WINDOW", "实施前窗口结束时间必须晚于开始时间")
    for name, start, end in (
        ("实施前窗口", base_s, base_e),
        ("实施后窗口", after_s, after_e),
    ):
        if (end - start) > timedelta(days=MAX_OBSERVATION_DAYS):
            _raise(422, "WINDOW_TOO_LARGE", f"{name}跨度不得超过 {MAX_OBSERVATION_DAYS} 天")
    if after_s < base_e:
        _raise(422, "WINDOW_OVERLAP", "实施后窗口不得早于实施前窗口结束时间（前后必须可比较且隔离）")
    return base_s, base_e, after_s, after_e


_resolve_windows = resolve_windows


def create_implementation(
    db: Session,
    auth: Any,
    recommendation_id: uuid.UUID,
    payload: dict[str, Any],
    actor: str,
) -> tuple[AutomationOptimizationImplementation, bool]:
    """创建实施记录（幂等）。返回 (记录, 是否新建)。"""
    rec, diag = _load_recommendation(db, recommendation_id)
    resolve_brand(auth, rec.brand_id)

    if rec.status != "accepted":
        _raise(
            409,
            "RECOMMENDATION_NOT_ACCEPTED",
            f"建议当前状态为 {rec.status}，只有已接受（accepted）的建议可以记录实施",
        )

    rule = db.get(GrowthAutomationRule, rec.rule_id)
    if rule is None:
        _raise(409, "RULE_MISSING", "建议关联的规则不存在")
    if rule.brand_id != rec.brand_id:
        _raise(409, "RULE_BRAND_MISMATCH", "建议关联的规则不属于当前品牌")

    # 实施记录关联的规则必须与建议一致（不允许借建议改挂其它规则）
    submitted_rule_id = payload.get("rule_id")
    if submitted_rule_id is not None:
        try:
            submitted_rule_id = uuid.UUID(str(submitted_rule_id))
        except (ValueError, AttributeError, TypeError):
            _raise(422, "INVALID_RULE_ID", "规则 ID 格式非法")
        if submitted_rule_id != rec.rule_id:
            other = db.get(GrowthAutomationRule, submitted_rule_id)
            if other is None or other.brand_id != rec.brand_id:
                _raise(422, "RULE_NOT_FOUND", "规则不存在或不属于当前品牌")
            _raise(409, "RULE_MISMATCH", "实施记录的规则与建议关联的规则不一致")

    target_version_raw = payload.get("implemented_rule_version")
    if isinstance(target_version_raw, bool) or not isinstance(target_version_raw, int):
        _raise(422, "INVALID_RULE_VERSION", "实施后规则版本必须为整数")
    target_version = int(target_version_raw)
    if target_version < 1:
        _raise(422, "INVALID_RULE_VERSION", "实施后规则版本必须为正整数")
    original_version = int(rec.rule_version)

    note = str(payload.get("implementation_note", "") or "").strip()
    measures = str(payload.get("measures", "") or "").strip()
    if len(measures) < MIN_TEXT_LENGTH:
        _raise(422, "MEASURES_REQUIRED", "实际采取的措施不能为空（至少 5 个字符）")
    if len(note) < MIN_TEXT_LENGTH:
        _raise(422, "NOTE_REQUIRED", "实施说明不能为空（至少 5 个字符）")

    evidence = payload.get("implementation_evidence")
    if evidence is not None and not isinstance(evidence, dict):
        _raise(422, "INVALID_EVIDENCE", "实施证据必须为结构化对象")
    evidence = dict(evidence or {})

    implemented_at = payload.get("implemented_at")
    if implemented_at is None:
        implemented_at = _now()
    elif isinstance(implemented_at, str):
        try:
            implemented_at = datetime.fromisoformat(implemented_at.replace("Z", "+00:00"))
        except ValueError:
            _raise(422, "INVALID_IMPLEMENTED_AT", "实施时间格式非法（需 ISO 8601）")
    elif not isinstance(implemented_at, datetime):
        _raise(422, "INVALID_IMPLEMENTED_AT", "实施时间格式非法")
    implemented_at = _aware(implemented_at)

    observation_days = payload.get("observation_days", DEFAULT_OBSERVATION_DAYS)
    if isinstance(observation_days, bool) or not isinstance(observation_days, int):
        _raise(422, "INVALID_OBSERVATION_DAYS", "观察天数必须为整数")
    offset_minutes = payload.get("timezone_offset_minutes", diag.offset_minutes or 480)
    if isinstance(offset_minutes, bool) or not isinstance(offset_minutes, int):
        _raise(422, "INVALID_TIMEZONE_OFFSET", "时区偏移必须为整数")

    base_s, base_e, after_s, after_e = _resolve_windows(
        implemented_at,
        int(offset_minutes),
        int(observation_days),
        payload.get("baseline_window_start"),
        payload.get("baseline_window_end"),
        payload.get("after_window_start"),
        payload.get("after_window_end"),
    )

    # 幂等：同一建议 + 同一规则已存在实施记录 → 返回既有记录
    existing = db.scalar(
        select(AutomationOptimizationImplementation).where(
            AutomationOptimizationImplementation.recommendation_id == rec.id,
            AutomationOptimizationImplementation.rule_id == rec.rule_id,
        )
    )
    if existing is not None:
        return existing, False

    version_evidence = verify_version_evidence(db, rule, original_version, target_version)

    row = AutomationOptimizationImplementation(
        brand_id=rec.brand_id,
        recommendation_id=rec.id,
        diagnostic_id=rec.diagnostic_id,
        rule_id=rec.rule_id,
        diagnosis_type=diag.diagnosis_type,
        recommendation_type=rec.recommendation_type,
        original_rule_version=original_version,
        implemented_rule_version=target_version,
        version_evidence=version_evidence,
        implementation_status=version_evidence["status"],
        implemented_by=actor,
        implemented_at=implemented_at,
        implementation_note=note,
        measures=measures,
        implementation_evidence=evidence,
        review_plan={
            "observation_days": int(observation_days),
            "baseline_window": {"start": base_s.isoformat(), "end": base_e.isoformat()},
            "after_window": {"start": after_s.isoformat(), "end": after_e.isoformat()},
            "timezone_offset_minutes": int(offset_minutes),
        },
        observation_days=int(observation_days),
        baseline_window_start=base_s,
        baseline_window_end=base_e,
        after_window_start=after_s,
        after_window_end=after_e,
        offset_minutes=int(offset_minutes),
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        # 并发重复创建：返回已落库的记录（幂等）
        existing = db.scalar(
            select(AutomationOptimizationImplementation).where(
                AutomationOptimizationImplementation.recommendation_id == rec.id,
                AutomationOptimizationImplementation.rule_id == rec.rule_id,
            )
        )
        if existing is not None:
            return existing, False
        _raise(409, "IMPLEMENTATION_CONFLICT", "实施记录创建冲突，请重试")
    return row, True


def advance_status(
    db: Session,
    row: AutomationOptimizationImplementation,
    to_status: str,
) -> AutomationOptimizationImplementation:
    """推进实施记录状态（仅限无副作用状态；非法转换拒绝）。"""
    from app.models.automation_optimization import ALLOWED_IMPLEMENTATION_TRANSITIONS

    allowed = ALLOWED_IMPLEMENTATION_TRANSITIONS.get(row.implementation_status, ())
    if to_status == row.implementation_status:
        return row
    if to_status not in allowed:
        _raise(
            409,
            "INVALID_IMPLEMENTATION_TRANSITION",
            f"非法实施状态转换：{row.implementation_status} → {to_status}"
            f"（允许：{', '.join(allowed) or '无'}）",
        )
    row.implementation_status = to_status
    row.updated_at = _now()
    db.flush()
    return row
