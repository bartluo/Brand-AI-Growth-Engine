"""P4-M20 自动化运行与业务转化的显式关联。

本模型记录「自动化运行实例」与「真实转化归因」之间**可证明**的关联。

边界（必须遵守）：
- 关联只由服务端在验证证据链后写入（`app/automation_conversion/service.py`），
  禁止客户端直接提交 `automation_run_id` 建立可信关联；
- 每条关联至少可追溯：brand_id / automation_run_id / tracking_event_id /
  conversion_attribution_id / conversion_definition_id（适用时）/ link_type /
  evidence / created_at；
- 关联类型区分：自动化触发的任务产出 / 用户行为 / 最终转化 / 不可可靠关联；
- 同一转化（conversion_event_id）不得因多个自动化运行而重复计入（统计按
  conversion_event_id + attribution_model 去重）；
- 幂等：`uq_automation_conversion_run_attribution` 保证同一运行对同一转化只关联一次；
- 源数据删除：conversion_attribution_id / conversion_event_id 外键 `ondelete=CASCADE`，
  访客删除或转化删除时关联自动清除，不遗留失效证据；
- 禁止跨品牌关联：brand_id 由服务端统一校验，禁止写入他品牌记录。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

# 关联类型（服务端验证证据链后写入，不做启发式猜测）
LINK_TYPES = (
    # 运行触发的事件 object_type=content_asset 且 object_id = 转化归因 content_asset_id
    "trigger_asset_shared",
    # 运行创建的任务 content_asset_id = 转化归因 content_asset_id
    "task_asset_shared",
    # 运行创建的任务 campaign_id = 转化归因 campaign_id
    "task_campaign_shared",
)

# 证据来源（记录每条关联的证据链来源，便于审计）
EVIDENCE_SOURCES = (
    "automation_event.object_id",      # 运行触发事件（content_asset）与转化共享资产
    "task.content_asset_id",           # 运行任务与转化共享 content_asset
    "task.campaign_id",                # 运行任务与转化共享 campaign
    "conversion.content_asset_id",     # 转化归因侧资产引用（配合上表来源）
    "conversion.campaign_id",          # 转化归因侧活动引用（配合上表来源）
)


class AutomationConversionLink(Base):
    """自动化运行 ↔ 转化归因的显式关联（仅记录可证明关联，不可归因不写入）。"""

    __tablename__ = "automation_conversion_links"
    __table_args__ = (
        # 同一运行对同一转化只关联一次（幂等 + 唯一）
        UniqueConstraint(
            "automation_run_id",
            "conversion_attribution_id",
            name="uq_automation_conversion_run_attribution",
        ),
        Index("ix_automation_conversion_brand_created", "brand_id", "created_at"),
        Index("ix_automation_conversion_run", "automation_run_id"),
        Index("ix_automation_conversion_attribution", "conversion_attribution_id"),
        Index("ix_automation_conversion_event", "conversion_event_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    # 关联的自动化运行实例（M17）
    automation_run_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("growth_automation_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    # 关联的转化归因（M14，按 attribution_model 一行）
    conversion_attribution_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conversion_attributions.id", ondelete="CASCADE"),
        nullable=False,
    )
    # 转化事件（M14 tracking_events，用于按转化事件去重）
    conversion_event_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("tracking_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    # 转化定义（M14 conversion_definitions，通过事件名解析；可能未匹配则不存）
    conversion_definition_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("conversion_definitions.id", ondelete="SET NULL"),
    )
    # 关联类型（LINK_TYPES）
    link_type: Mapped[str] = mapped_column(String(40), nullable=False)
    # 证据链详情（结构化，记录每条证据来源与匹配对象）
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # 证据来源简述（EVIDENCE_SOURCES，可多个，逗号分隔）
    evidence_source: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    # 是否有效（源数据仍存在且未失效；默认 True）
    is_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # 服务端创建者（审计，非客户端提交）
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="system")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
