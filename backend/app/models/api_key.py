"""阶段 16.1：数据库型 API Key 模型（带组织/品牌/权限作用域）。

安全设计：
- 明文 Key 仅在创建时返回一次，数据库只存 SHA-256 哈希（key_hash）与展示前缀（key_prefix）。
- Key 绑定 Organization，scoped_brand_ids 限定品牌（空数组=该组织内全部品牌，绝不跨组织）。
- permission_codes 为权限白名单，运行时再与绑定角色的实际权限取交集，防止提权。
- role_code 绝不允许 super_admin；支持撤销、过期、最后使用时间追踪。
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")

    # 所属组织：API Key 的隔离边界，不可跨组织
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )

    # 明文识别前缀（如 bage_ab12…），仅用于列表展示，不参与鉴权
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    # SHA-256 哈希，唯一索引；明文不落库
    key_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)

    # 允许访问的品牌集合；restricted 模式下空数组 = 拒绝所有品牌（最小权限）
    scoped_brand_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 品牌范围模式（阶段16.1.1）：restricted（仅 scoped_brand_ids 显式品牌）| organization_all（组织内全部品牌）
    brand_scope_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="restricted")
    # 允许执行的权限码白名单；空数组 = 仅绑定角色的只读基线
    permission_codes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # 绑定角色，默认 viewer，服务层强制不得为 super_admin
    role_code: Mapped[str] = mapped_column(String(60), nullable=False, default="viewer")

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False,
    )
