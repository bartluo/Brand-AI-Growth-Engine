"""阶段 16.1：API Key 作用域表 + 审计身份上下文列 + 新增细粒度权限码。

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-28

内容：
1. 新建 api_keys 表（哈希存储、org/brand/permission 作用域、撤销/过期/最后使用）
2. audit_logs 增加 auth_type/org_id/api_key_id/role_code/request_id 列（均可空，向后兼容）
3. 幂等 seed 14 个新权限码 + 对应角色映射（ON CONFLICT DO NOTHING，不改写既有 82 条）
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


# (code, name, category)
_NEW_PERMISSIONS = [
    ("product.view", "查看产品", "product"),
    ("product.edit", "创建/编辑/删除产品", "product"),
    ("competitor.view", "查看竞品", "competitor"),
    ("competitor.edit", "创建/编辑竞品", "competitor"),
    ("authority.view", "查看权威信源", "authority"),
    ("authority.edit", "管理权威信源与检查", "authority"),
    ("fact.view", "查看品牌事实", "fact"),
    ("fact.edit", "创建/编辑品牌事实", "fact"),
    ("question.view", "查看问题库", "question"),
    ("question.edit", "管理问题库", "question"),
    ("website_audit.view", "查看网站审计", "website_audit"),
    ("website_audit.run", "创建/重试网站审计", "website_audit"),
    ("dashboard.view", "查看聚合仪表盘", "report"),
    ("api_key.manage", "管理 API Key", "org"),
]

# 角色 → 新增权限码（最小授权；viewer 仅读；analyst 只读；content_editor 内容相关读写）
_NEW_ROLE_PERMS = {
    "org_admin": [c for c, _, _ in _NEW_PERMISSIONS],
    "brand_manager": [
        "product.view", "product.edit",
        "competitor.view", "competitor.edit",
        "authority.view", "authority.edit",
        "fact.view", "fact.edit",
        "question.view", "question.edit",
        "website_audit.view", "website_audit.run",
        "dashboard.view", "api_key.manage",
    ],
    "content_editor": [
        "product.view", "competitor.view", "authority.view",
        "fact.view", "fact.edit", "question.view", "question.edit",
        "website_audit.view", "dashboard.view",
    ],
    "analyst": [
        "product.view", "competitor.view", "authority.view",
        "fact.view", "question.view", "website_audit.view", "dashboard.view",
    ],
    "viewer": [
        "product.view", "competitor.view", "authority.view",
        "fact.view", "question.view", "website_audit.view", "dashboard.view",
    ],
}

_AUDIT_NEW_COLUMNS = [
    ("auth_type", sa.String(20), True),
    ("org_id", postgresql.UUID(as_uuid=True), True),
    ("api_key_id", postgresql.UUID(as_uuid=True), True),
    ("role_code", sa.String(60), False),
    ("request_id", sa.String(64), True),
]


def upgrade() -> None:
    # —— 1. api_keys 表 ——
    op.create_table(
        "api_keys",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.String(500), nullable=False, server_default=""),
        sa.Column("org_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"),
                  nullable=False, index=True),
        sa.Column("key_prefix", sa.String(16), nullable=False, index=True),
        sa.Column("key_hash", sa.String(128), nullable=False, unique=True, index=True),
        sa.Column("scoped_brand_ids", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("permission_codes", postgresql.JSONB, nullable=False, server_default="[]"),
        sa.Column("role_code", sa.String(60), nullable=False, server_default="viewer"),
        sa.Column("status", sa.String(20), nullable=False, server_default="active", index=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # —— 2. audit_logs 身份上下文列（add_column 不自动建索引，显式 create_index）——
    for col_name, col_type, indexed in _AUDIT_NEW_COLUMNS:
        op.add_column("audit_logs", sa.Column(col_name, col_type, nullable=True))
        if indexed:
            op.create_index(f"ix_audit_logs_{col_name}", "audit_logs", [col_name])

    # —— 3. 新权限码 seed（幂等）——
    conn = op.get_bind()
    for code, name, cat in _NEW_PERMISSIONS:
        conn.execute(sa.text(
            "INSERT INTO permissions (code, name, category, description) "
            "VALUES (:code, :name, :cat, '') ON CONFLICT (code) DO NOTHING"
        ), {"code": code, "name": name, "cat": cat})

    # —— 4. 角色 → 新权限映射（幂等，不动既有映射）——
    for role_code, perms in _NEW_ROLE_PERMS.items():
        for pc in perms:
            conn.execute(sa.text(
                "INSERT INTO role_permissions (role_id, permission_code) "
                "SELECT r.id, :pc FROM roles r WHERE r.code = :role "
                "ON CONFLICT DO NOTHING"
            ), {"pc": pc, "role": role_code})


def downgrade() -> None:
    conn = op.get_bind()
    # 删除新增角色映射与权限码
    all_new_codes = [c for c, _, _ in _NEW_PERMISSIONS]
    for pc in all_new_codes:
        conn.execute(sa.text("DELETE FROM role_permissions WHERE permission_code = :pc"), {"pc": pc})
        conn.execute(sa.text("DELETE FROM permissions WHERE code = :pc"), {"pc": pc})

    for col in reversed(_AUDIT_NEW_COLUMNS):
        # _AUDIT_NEW_COLUMNS 为 (name, type, nullable) 元组，旧写法 col.name 会在 downgrade 崩溃
        op.drop_column("audit_logs", col[0])
    op.drop_table("api_keys")
