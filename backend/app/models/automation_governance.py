"""P4-M23 自动化规则全局治理与冲突预警模型。

本模块记录「全局治理扫描快照」「治理风险快照」「治理问题」与「治理问题处理历史」，
形成 扫描 → 风险 → 问题 → 人工处置 → 整改任务 的全局治理闭环。

边界（必须遵守）：
- 本模块是**只读治理与预警系统**，不是新的自动化执行引擎：绝不修改规则、
  触发条件、动作参数、规则状态，不启用/暂停/禁用规则，不创建规则版本，
  不发布规则，不绕过 M18 仿真与安全发布，不自动回退，不投放广告、不扣款、
  不调整预算、不自动批准内容或增长决策，不执行任意用户代码；
- 所有风险必须来自真实数据库证据（规则、版本快照、运行实例、回执、依赖、
  仿真、诊断、M22 实施复盘、M16 任务），禁止使用 Mock 数据；
- 扫描快照追加式写入，**不可覆盖**：同一品牌 + 同一扫描范围 + 同一规则版本快照
  只允许一行（幂等），规则版本变化后必须重新扫描，旧快照仍保留历史；
- 风险必须区分「确认冲突」与「潜在冲突」，数据不足时标记为潜在风险并记录
  数据充分性与置信程度，绝不伪装成确定冲突；
- 治理问题生命周期完整留痕，历史问题不会因为后续扫描未发现而自动删除；
- 所有表品牌隔离 + 外键 + 索引。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# ============================================================
# 统一风险级别（由低到高）
# ============================================================
RISK_LEVELS = ("informational", "low", "medium", "high", "critical")

RISK_LEVEL_LABELS: dict[str, str] = {
    "critical": "严重（建议人工立即处理）",
    "high": "高（建议优先复核）",
    "medium": "中（需要人工关注）",
    "low": "低（一般治理提示）",
    "informational": "信息提示",
}

# 风险类型（与检测引擎一一对应）
RISK_TYPES: dict[str, str] = {
    "TRIGGER_OVERLAP": "触发条件重叠",
    "DUPLICATE_TRIGGER": "重复触发",
    "DUPLICATE_TASK_CREATION": "任务重复创建",
    "ACTION_CONFLICT": "规则动作冲突",
    "DEPENDENCY_RISK": "规则依赖风险",
    "EXECUTION_FREQUENCY": "执行频率风险",
    "VERSION_EVIDENCE": "版本与证据风险",
    "EVIDENCE_STALE": "仿真/诊断/复盘证据过期",
    "CONVERSION_ANOMALY": "运行正常但业务转化异常",
}

# 风险结论分类（确认冲突 / 潜在冲突 / 仅重叠不足以确认）
RISK_CATEGORIES = ("confirmed", "potential", "overlap_only")
RISK_CATEGORY_LABELS: dict[str, str] = {
    "confirmed": "确认冲突",
    "potential": "潜在冲突",
    "overlap_only": "仅重叠（不足以确认冲突）",
}

# 数据充分性
DATA_SUFFICIENCY = ("sufficient", "partial", "insufficient")

# 置信程度
CONFIDENCE_LEVELS = ("high", "medium", "low")

# 扫描范围
SCAN_SCOPES = ("brand", "rules")

# 扫描状态
SCAN_STATUSES = ("running", "completed", "failed")

# ============================================================
# 治理问题生命周期
# ============================================================
ISSUE_STATUSES = (
    "open",           # 待处理
    "acknowledged",   # 已确认
    "investigating",  # 调查中
    "resolved",       # 已解决
    "dismissed",      # 人工判定不构成问题（误报）
    "reopened",       # 重新出现
)

ISSUE_STATUS_LABELS: dict[str, str] = {
    "open": "待处理",
    "acknowledged": "已确认",
    "investigating": "调查中",
    "resolved": "已解决",
    "dismissed": "已忽略（人工判定不构成问题）",
    "reopened": "重新出现",
}

# 合法状态转换（from → set(to)）；非法转换一律 409 拒绝
ALLOWED_ISSUE_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "open": ("acknowledged", "investigating", "resolved", "dismissed"),
    "acknowledged": ("investigating", "resolved", "dismissed"),
    "investigating": ("resolved", "dismissed", "reopened"),
    "reopened": ("acknowledged", "investigating", "resolved", "dismissed"),
    "resolved": ("reopened",),
    "dismissed": ("reopened",),
}

# 人工治理决策（系统只记录决定，绝不执行规则修改或回退）
GOVERNANCE_DECISIONS = (
    "accept_risk",          # 接受风险
    "mark_false_positive",  # 标记误报
    "create_remediation",   # 创建人工整改任务（M16 正式服务）
    "link_recommendation",  # 关联 M21 优化建议
    "link_implementation",  # 关联 M22 实施复盘
    "request_simulation",   # 请求重新仿真（人工在 M18 发起）
    "request_diagnosis",    # 请求重新诊断（人工在 M21 发起）
    "continue_observing",   # 继续观察
    "close",                # 关闭治理问题
)

GOVERNANCE_DECISION_LABELS: dict[str, str] = {
    "accept_risk": "接受风险",
    "mark_false_positive": "标记误报",
    "create_remediation": "创建人工整改任务",
    "link_recommendation": "关联 M21 优化建议",
    "link_implementation": "关联 M22 实施复盘",
    "request_simulation": "请求重新仿真",
    "request_diagnosis": "请求重新诊断",
    "continue_observing": "继续观察",
    "close": "关闭治理问题",
}


class AutomationGovernanceScan(Base):
    """全局治理扫描快照（追加式，幂等，不覆盖历史）。"""

    __tablename__ = "automation_governance_scans"
    __table_args__ = (
        # 同品牌 + 同扫描范围 + 同规则版本快照只允许一行（幂等 + 历史不可覆盖）
        UniqueConstraint(
            "brand_id",
            "scan_scope",
            "ruleset_fingerprint",
            name="uq_automation_governance_scan_ruleset",
        ),
        Index("ix_automation_governance_scans_brand_created", "brand_id", "created_at"),
        Index("ix_automation_governance_scans_brand_status", "brand_id", "scan_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    # 扫描范围（brand = 全部规则 / rules = 指定规则集合）
    scan_scope: Mapped[str] = mapped_column(String(20), nullable=False, default="brand")
    scope_rule_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 规则版本快照指纹（规则 ID + 版本 + 状态 的稳定哈希）
    ruleset_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    # 扫描时点的规则版本分布 {rule_id: version}
    ruleset_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 检测规则（检测项 → 是否启用 + 阈值）
    detection_config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 统计窗口
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    offset_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=480)
    # 规则数量与版本分布
    rule_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rule_status_counts: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    rule_version_distribution: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 风险数量与风险明细快照（完整快照，供问题与审计追溯）
    risk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    risk_level_counts: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    risk_snapshot: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 数据充分性
    data_sufficiency: Mapped[str] = mapped_column(String(20), nullable=False, default="sufficient")
    insufficiency_reason: Mapped[str | None] = mapped_column(Text)
    # 扫描执行人 / 状态
    executed_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    scan_status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    failure_reason: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AutomationGovernanceIssue(Base):
    """治理问题（跨扫描延续；下一次扫描未发现不删除历史问题）。"""

    __tablename__ = "automation_governance_issues"
    __table_args__ = (
        # 同一品牌下同一风险指纹只保留一条问题（重新出现走 reopened，不重复建单）
        UniqueConstraint(
            "brand_id",
            "fingerprint",
            name="uq_automation_governance_issue_fingerprint",
        ),
        Index("ix_automation_governance_issues_brand_status", "brand_id", "status"),
        Index("ix_automation_governance_issues_brand_level", "brand_id", "risk_level"),
        Index("ix_automation_governance_issues_first_scan", "first_scan_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    # 风险指纹（风险类型 + 规则集合 + 版本集合 + 业务对象，稳定哈希）
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    risk_type: Mapped[str] = mapped_column(String(40), nullable=False)
    risk_category: Mapped[str] = mapped_column(String(20), nullable=False, default="potential")
    risk_level: Mapped[str] = mapped_column(String(20), nullable=False, default="low")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    impact_scope: Mapped[str] = mapped_column(Text, nullable=False, default="")
    judgment_basis: Mapped[str] = mapped_column(Text, nullable=False, default="")
    suggested_action: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rule_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    rule_versions: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 真实证据记录 ID
    evidence_ids: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    data_sufficiency: Mapped[str] = mapped_column(String(20), nullable=False, default="sufficient")
    confidence: Mapped[str] = mapped_column(String(20), nullable=False, default="medium")
    statistics: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    # 生命周期关联
    first_scan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
    )
    last_scan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
    )
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 人工处置结果（M16 整改任务 / M21 建议 / M22 复盘关联）
    remediation_task_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    linked_recommendation_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    linked_implementation_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AutomationGovernanceIssueHistory(Base):
    """治理问题处理历史（追加式：状态变更 + 人工治理决策，全部留痕）。"""

    __tablename__ = "automation_governance_issue_history"
    __table_args__ = (
        Index(
            "ix_automation_governance_issue_history_issue",
            "issue_id",
            "created_at",
        ),
        Index("ix_automation_governance_issue_history_brand", "brand_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    issue_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_issues.id", ondelete="CASCADE"),
        nullable=False,
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    decision: Mapped[str | None] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    scan_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("automation_governance_scans.id", ondelete="RESTRICT"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
