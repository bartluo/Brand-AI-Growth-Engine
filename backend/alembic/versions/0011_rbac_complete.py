"""RBAC 完整架构：User → Organization → Team → Brand。

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-26
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # —— organizations ——
    op.create_table(
        "organizations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False, unique=True, index=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active", index=True),
        sa.Column("plan_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("plans.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # —— users ——
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("username", sa.String(80), nullable=False, unique=True, index=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True, index=True),
        sa.Column("hashed_password", sa.String(255), nullable=False),
        sa.Column("full_name", sa.String(200)),
        sa.Column("status", sa.String(20), nullable=False, server_default="active", index=True),
        sa.Column("is_super_admin", sa.Boolean, nullable=False, server_default=sa.false(), index=True),
        sa.Column("last_login_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # —— teams ——
    op.create_table(
        "teams",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("org_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("org_id", "name", name="teams_org_name_uniq"),
    )

    # —— teams.brands 关联（一个 Team 管多个 Brand）——
    op.add_column("brands", sa.Column("org_id", postgresql.UUID(as_uuid=True),
                                      sa.ForeignKey("organizations.id", ondelete="SET NULL"), index=True))
    op.add_column("brands", sa.Column("team_id", postgresql.UUID(as_uuid=True),
                                      sa.ForeignKey("teams.id", ondelete="SET NULL"), index=True))

    # —— roles（6 系统角色 + 可扩展自定义）——
    op.create_table(
        "roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("code", sa.String(60), nullable=False, unique=True, index=True),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
        sa.Column("is_system", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    # —— permissions（所有权限点，code 形式如 content.publish）——
    op.create_table(
        "permissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("code", sa.String(80), nullable=False, unique=True, index=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("category", sa.String(40), nullable=False, index=True),
        sa.Column("description", sa.Text, nullable=False, server_default=""),
    )

    # —— role_permissions（Role → Permission 集合）——
    op.create_table(
        "role_permissions",
        sa.Column("role_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("roles.id", ondelete="CASCADE"), nullable=False),
        sa.Column("permission_code", sa.String(80),
                  sa.ForeignKey("permissions.code", ondelete="CASCADE"), nullable=False),
        sa.PrimaryKeyConstraint("role_id", "permission_code"),
    )

    # —— team_members（User 在 Team 里的 Role）——
    op.create_table(
        "team_members",
        sa.Column("team_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_code", sa.String(60), nullable=False),  # 引用 roles.code（跨 Org 通用）
        sa.Column("joined_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("team_id", "user_id"),
    )

    # —— user_org_members（User 在 Organization 层级的 Role，如 org_admin）——
    op.create_table(
        "user_org_members",
        sa.Column("org_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role_code", sa.String(60), nullable=False),
        sa.Column("joined_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("org_id", "user_id"),
    )

    # —— user_brand_permissions（绕过 Team 的直接 Brand 访问）——
    op.create_table(
        "user_brand_permissions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("uuid_generate_v4()")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("brand_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("brands.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("role_code", sa.String(60), nullable=False),
        sa.Column("granted_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "brand_id", name="ubp_user_brand_uniq"),
    )

    # —— 内置 permissions ——
    _SEED_PERMISSIONS()
    _SEED_ROLES()


def _SEED_PERMISSIONS() -> None:
    perms = [
        ("brand.view", "查看品牌信息", "brand"),
        ("brand.edit", "修改品牌信息", "brand"),
        ("brand.delete", "删除品牌", "brand"),
        ("brand.manage_members", "管理品牌成员", "brand"),
        ("brand.create", "创建新品牌", "brand"),
        ("content.view", "查看内容", "content"),
        ("content.edit", "创建/编辑内容", "content"),
        ("content.publish", "发布内容", "content"),
        ("content.delete", "删除内容", "content"),
        ("content.strategy", "内容策略分析", "content"),
        ("ai_test.view", "查看 AI 测试", "ai"),
        ("ai_test.run", "执行 AI 测试", "ai"),
        ("ai_test.delete", "删除 AI 测试", "ai"),
        ("knowledge.view", "查看知识库", "knowledge"),
        ("knowledge.upload", "上传文档", "knowledge"),
        ("knowledge.edit", "编辑文档", "knowledge"),
        ("knowledge.delete", "删除文档", "knowledge"),
        ("growth.view", "查看增长策略", "growth"),
        ("growth.run", "运行增长诊断/生成策略", "growth"),
        ("growth.edit", "修改任务/计划", "growth"),
        ("growth.approve", "审批操作", "growth"),
        ("report.view", "查看报告", "report"),
        ("report.export", "导出报告", "report"),
        ("cost.view", "查看 AI 成本", "report"),
        ("audit.view", "查看审计日志", "report"),
        ("org.view", "查看组织信息", "org"),
        ("org.edit", "修改组织信息", "org"),
        ("team.view", "查看团队", "org"),
        ("team.edit", "创建/修改团队", "org"),
        ("team.delete", "删除团队", "org"),
        ("org.manage_users", "管理组织成员", "org"),
    ]
    conn = op.get_bind()
    for code, name, cat in perms:
        conn.execute(sa.text(
            "INSERT INTO permissions (code, name, category, description) "
            "VALUES (:code, :name, :cat, '') ON CONFLICT (code) DO NOTHING"
        ), {"code": code, "name": name, "cat": cat})


def _SEED_ROLES() -> None:
    roles = [
        ("super_admin", "Super Admin", True,
         "跨越所有 Organization 的最高权限", None),
        ("org_admin", "Organization Admin", True,
         "管理整个 Organization",
         ["brand.view", "brand.edit", "brand.delete", "brand.manage_members", "brand.create",
          "content.view", "content.edit", "content.publish", "content.delete", "content.strategy",
          "ai_test.view", "ai_test.run", "ai_test.delete",
          "knowledge.view", "knowledge.upload", "knowledge.edit", "knowledge.delete",
          "growth.view", "growth.run", "growth.edit", "growth.approve",
          "report.view", "report.export", "cost.view", "audit.view",
          "org.view", "org.edit", "team.view", "team.edit", "team.delete", "org.manage_users"]),
        ("brand_manager", "Brand Manager", True,
         "管理单个 Brand",
         ["brand.view", "brand.edit", "brand.delete", "brand.manage_members",
          "content.view", "content.edit", "content.publish", "content.delete", "content.strategy",
          "ai_test.view", "ai_test.run", "ai_test.delete",
          "knowledge.view", "knowledge.upload", "knowledge.edit", "knowledge.delete",
          "growth.view", "growth.run", "growth.edit", "growth.approve",
          "report.view", "report.export", "cost.view", "audit.view"]),
        ("content_editor", "Content Editor", True,
         "创建/编辑/发布品牌内容",
         ["brand.view",
          "content.view", "content.edit", "content.publish", "content.strategy",
          "knowledge.view", "knowledge.upload", "knowledge.edit",
          "ai_test.view",
          "growth.view", "growth.run",
          "report.view"]),
        ("analyst", "Analyst", True,
         "只读 + 报告导出 + 成本查看",
         ["brand.view",
          "content.view",
          "knowledge.view",
          "ai_test.view",
          "growth.view",
          "report.view", "report.export", "cost.view", "audit.view"]),
        ("viewer", "Viewer", True,
         "纯只读",
         ["brand.view", "content.view", "knowledge.view", "ai_test.view", "growth.view", "report.view"]),
    ]
    conn = op.get_bind()
    for code, name, is_sys, desc, perms in roles:
        conn.execute(sa.text(
            "INSERT INTO roles (name, code, description, is_system) "
            "VALUES (:name, :code, :desc, :is_sys) ON CONFLICT (code) DO NOTHING"
        ), {"name": name, "code": code, "desc": desc, "is_sys": is_sys})
        if perms is not None:
            for pc in perms:
                conn.execute(sa.text(
                    "INSERT INTO role_permissions (role_id, permission_code) "
                    "SELECT r.id, :pc FROM roles r WHERE r.code = :code "
                    "ON CONFLICT DO NOTHING"
                ), {"pc": pc, "code": code})


def downgrade() -> None:
    op.drop_table("user_brand_permissions")
    op.drop_table("user_org_members")
    op.drop_table("team_members")
    op.drop_table("role_permissions")
    op.drop_table("permissions")
    op.drop_table("roles")
    op.drop_constraint("brands_team_id_fkey", "brands", type_="foreignkey")
    op.drop_constraint("brands_org_id_fkey", "brands", type_="foreignkey")
    op.drop_column("brands", "team_id")
    op.drop_column("brands", "org_id")
    op.drop_table("teams")
    op.drop_table("users")
    op.drop_table("organizations")
