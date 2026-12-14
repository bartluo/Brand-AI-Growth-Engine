"""P4-M12 SEO/GEO 数据分析模型。

数据来源边界（必须遵守）：
- 所有外部指标只保存 Google Search Console / GA4 真实返回值；
- 没有返回的数据不落库、不补零，查询层通过 `data_state` 明确区分"无数据/未匹配/权限不足"；
- 凭证只保存服务端 AES-GCM 密文（复用 app.security.credential_crypto），API 层永不回显；
- 外部聚合表按"品牌 + 连接 + 日期 + 维度组合"建立唯一键，重复同步走幂等 upsert，
  不重复累加、不破坏历史。

维度取值为空字符串表示"该维度未被使用"（例如只按 date 聚合时 page/query 为空），
而不是"该维度真实值为空"；这与"缺失不等于零"不冲突：指标列本身只在 Google 返回时写入。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base

PROVIDER_GSC = "google_search_console"
PROVIDER_GA4 = "google_analytics_4"
PROVIDERS = (PROVIDER_GSC, PROVIDER_GA4)

CONNECTION_STATUSES = (
    "pending_authorization",  # 已创建属性绑定，尚未完成 OAuth
    "connected",
    "error",                  # 凭证失效/被撤销
    "disconnected",
)

SYNC_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")


class AnalyticsConnection(Base):
    """品牌维度的 Google 只读数据连接。

    Search Console 的 `property_id` 是站点属性（如 `https://example.com/` 或 `sc-domain:example.com`）；
    GA4 的 `property_id` 是数字 Property ID。两者语义不同，不互相替代。
    """

    __tablename__ = "analytics_connections"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "provider", "property_id",
            name="uq_analytics_connections_brand_provider_property",
        ),
        Index("ix_analytics_connections_brand_provider", "brand_id", "provider"),
        Index("ix_analytics_connections_status", "connection_status"),
        Index("ix_analytics_connections_oauth_state", "oauth_state_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    property_id: Mapped[str] = mapped_column(String(300), nullable=False)
    property_name: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    # 只保存服务端密文；明文仅在 OAuth 回调与同步调用的内存中出现
    encrypted_credentials: Mapped[str | None] = mapped_column(Text)
    credential_fingerprint: Mapped[str | None] = mapped_column(String(64))
    credential_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # pending_authorization / connected / error / disconnected
    connection_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending_authorization"
    )
    # OAuth state 只保存哈希，且一次性消费（回调成功后清空）
    oauth_state_hash: Mapped[str | None] = mapped_column(String(64))
    oauth_state_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SearchPerformanceDaily(Base):
    """Search Console 聚合行（date × 维度组合）。

    `source` 记录数据来源（当前只有 google_search_console），用于未来多来源并存时区分口径。
    """

    __tablename__ = "search_performance_daily"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "connection_id", "date", "query", "page",
            "device", "country", "search_type",
            name="uq_search_performance_daily_dim",
        ),
        Index("ix_search_perf_brand_date", "brand_id", "date"),
        Index("ix_search_perf_brand_page", "brand_id", "page"),
        Index("ix_search_perf_brand_query", "brand_id", "query"),
        Index("ix_search_perf_connection_date", "connection_id", "date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analytics_connections.id", ondelete="SET NULL"), nullable=True
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    # 空字符串 = 未按该维度拆分
    query: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    page: Mapped[str] = mapped_column(Text, nullable=False, default="")
    device: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    country: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    search_type: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    clicks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    impressions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ctr: Mapped[Decimal] = mapped_column(Numeric(12, 8), nullable=False, default=0)
    average_position: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default=PROVIDER_GSC)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class WebAnalyticsDaily(Base):
    """GA4 聚合行（date × 维度组合）。

    口径说明：`conversions` 只是 GA4 报告里配置的转化事件计数；
    未配置转化事件时 Google 返回 0，本系统不会把它解释为"真实业务转化"。
    """

    __tablename__ = "web_analytics_daily"
    __table_args__ = (
        UniqueConstraint(
            "brand_id", "connection_id", "date", "page_path", "source",
            "medium", "device_category", "country",
            name="uq_web_analytics_daily_dim",
        ),
        Index("ix_web_analytics_brand_date", "brand_id", "date"),
        Index("ix_web_analytics_brand_page", "brand_id", "page_path"),
        Index("ix_web_analytics_connection_date", "connection_id", "date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    connection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analytics_connections.id", ondelete="SET NULL"), nullable=True
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    page_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # GA4 会话来源 / 媒介（不是本系统的数据来源字段）
    source: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    medium: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    device_category: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    country: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    sessions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_users: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_users: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    engaged_sessions: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    engagement_rate: Mapped[Decimal] = mapped_column(Numeric(12, 8), nullable=False, default=0)
    conversions: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False, default=0)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_views: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, default=PROVIDER_GA4)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AnalyticsSyncJob(Base):
    """一次同步尝试的事实记录；数据库是同步状态的事实来源。"""

    __tablename__ = "analytics_sync_jobs"
    __table_args__ = (
        Index("ix_analytics_sync_jobs_brand_created", "brand_id", "created_at"),
        Index("ix_analytics_sync_jobs_connection_created", "connection_id", "created_at"),
        Index("ix_analytics_sync_jobs_status", "sync_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analytics_connections.id", ondelete="CASCADE"), nullable=False
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    date_from: Mapped[date] = mapped_column(Date, nullable=False)
    date_to: Mapped[date] = mapped_column(Date, nullable=False)
    # queued / running / succeeded / failed / cancelled
    sync_status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rows_received: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_written: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(60))
    error_message: Mapped[str | None] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    triggered_by: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AnalyticsPageMapping(Base):
    """内容资产 ↔ 页面 URL 的可追溯关联。

    `match_source` 取值：
    - `publishing_record`：来自 real WordPress 发布记录里的 external_url（可追溯到发布记录 ID）
    - `manual`：人工补充或人工确认
    不允许仅凭标题相似度自动建立关联。
    """

    __tablename__ = "analytics_page_mappings"
    __table_args__ = (
        UniqueConstraint("brand_id", "normalized_url", name="uq_analytics_page_mappings_brand_url"),
        Index("ix_analytics_page_mappings_asset", "content_asset_id"),
        Index("ix_analytics_page_mappings_status", "brand_id", "match_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    content_asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_assets.id", ondelete="CASCADE"), nullable=False
    )
    content_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("content_versions.id", ondelete="SET NULL"), nullable=True
    )
    publishing_record_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("publishing_records.id", ondelete="SET NULL"), nullable=True
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    # publishing_record / manual
    match_source: Mapped[str] = mapped_column(String(30), nullable=False, default="manual")
    # confirmed / rejected
    match_status: Mapped[str] = mapped_column(String(20), nullable=False, default="confirmed")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str | None] = mapped_column(String(120))
    confirmed_by: Mapped[str | None] = mapped_column(String(120))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
