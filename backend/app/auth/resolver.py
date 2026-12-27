"""RoleResolver — 把 User → Role → Permission 全部解析出来。

这是 RBAC 的核心查询层：给定一个 User，返回：
- 他能访问的所有 brand_id 列表（去重）
- 他在每个 brand 上的 role（取最高优先级）
- 他在每个 org 上的 role
- 他拥有的所有 permission codes

支持多条路径取 brand 访问：
1. super_admin → 跨越所有 brand
2. user_org_members（org_admin）→ 该 org 所有 team 下所有 brand
3. team_members → 该 team 下所有 brand
4. user_brand_permissions → 直接绑定的 brand

Role 优先级（高 → 低）：super_admin > org_admin > brand_manager > content_editor > analyst > viewer
"""
from __future__ import annotations

import uuid
from typing import Iterable

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import (
    Brand, Permission, Role, RolePermission, Team, TeamMember,
    User, UserBrandPermission, UserOrgMember, Organization,
)

ROLE_PRIORITY = {
    "super_admin": 6,
    "org_admin": 5,
    "brand_manager": 4,
    "content_editor": 3,
    "analyst": 2,
    "viewer": 1,
}

# P0-02：租户级（org / team / brand）授权只接受这些角色。
# super_admin 是平台级身份，只能由 users.is_super_admin 决定；
# 历史库中任何租户级 role_code=super_admin（或未知角色）一律忽略（fail-closed）。
TENANT_ROLE_CODES = frozenset(
    {"org_admin", "brand_manager", "content_editor", "analyst", "viewer"}
)


def role_rank(code: str) -> int:
    return ROLE_PRIORITY.get(code, 0)


class ResolvedUser:
    """缓存一个 User 的权限解析结果（单次请求内复用）。"""

    def __init__(self, user_id: uuid.UUID | str):
        self.user_id = uuid.UUID(str(user_id)) if not isinstance(user_id, uuid.UUID) else user_id
        self.is_super_admin = False
        self.token_version: int = 1
        self.roles: list[str] = []          # 所有 role_code（可能多个）
        self.brand_roles: dict[uuid.UUID, str] = {}   # brand_id → 最高 role
        self.org_roles: dict[uuid.UUID, str] = {}     # org_id → role
        self.accessible_brand_ids: set[uuid.UUID] = set()
        self.permission_codes: set[str] = set()
        self._loaded = False

    def load(self) -> None:
        """一次性从 DB 把所有权限查出来。"""
        if self._loaded:
            return
        with SessionLocal() as db:
            user = db.get(User, self.user_id)
            if user is None or user.status != "active":
                self._loaded = True
                return
            self.is_super_admin = bool(user.is_super_admin)
            self.token_version = user.token_version or 1

            # 1. super_admin → 所有 brand + 所有 permission
            if self.is_super_admin:
                self.permission_codes = {row[0] for row in db.execute(
                    select(Permission.code)
                ).all()}
                # 所有 brand
                self.accessible_brand_ids = {b[0] for b in db.execute(select(Brand.id)).all()}
                self.roles.append("super_admin")
                self._loaded = True
                return

            # 2. org_admin 路径
            org_rows = db.execute(
                select(UserOrgMember.org_id, UserOrgMember.role_code)
                .where(UserOrgMember.user_id == self.user_id)
            ).all()
            for org_id, role_code in org_rows:
                if role_code not in TENANT_ROLE_CODES:
                    continue  # fail-closed：非法/平台级角色不得产生租户权限
                self.org_roles[org_id] = role_code
                self.roles.append(role_code)
                if role_rank(role_code) >= role_rank("org_admin"):
                    # 该 org 下所有 brand
                    brand_rows = db.execute(
                        select(Brand.id).where(Brand.org_id == org_id)
                    ).all()
                    for (bid,) in brand_rows:
                        self.accessible_brand_ids.add(bid)
                        self._set_brand_role(bid, role_code)

            # 3. team_members 路径
            team_rows = db.execute(
                select(TeamMember.team_id, TeamMember.role_code)
                .where(TeamMember.user_id == self.user_id)
            ).all()
            for team_id, role_code in team_rows:
                if role_code not in TENANT_ROLE_CODES:
                    continue  # fail-closed：非法/平台级角色不得授予品牌访问
                self.roles.append(role_code)
                brand_rows = db.execute(
                    select(Brand.id).where(Brand.team_id == team_id)
                ).all()
                for (bid,) in brand_rows:
                    self.accessible_brand_ids.add(bid)
                    self._set_brand_role(bid, role_code)

            # 4. user_brand_permissions 路径（直接绑定）
            ubp_rows = db.execute(
                select(UserBrandPermission.brand_id, UserBrandPermission.role_code)
                .where(UserBrandPermission.user_id == self.user_id)
            ).all()
            for bid, role_code in ubp_rows:
                if role_code not in TENANT_ROLE_CODES:
                    continue  # fail-closed：非法/平台级角色不得授予品牌访问
                self.accessible_brand_ids.add(bid)
                self._set_brand_role(bid, role_code)
                self.roles.append(role_code)

            # 5. 解析所有 role → permission codes
            if self.roles:
                max_role_codes = set()
                for role_code in set(self.roles):
                    perms = db.execute(
                        select(RolePermission.permission_code)
                        .join(Role, Role.id == RolePermission.role_id)
                        .where(Role.code == role_code)
                    ).all()
                    for (pc,) in perms:
                        max_role_codes.add(pc)
                self.permission_codes = max_role_codes

            self._loaded = True

    def _set_brand_role(self, brand_id: uuid.UUID, role_code: str) -> None:
        existing = self.brand_roles.get(brand_id)
        if existing is None or role_rank(role_code) > role_rank(existing):
            self.brand_roles[brand_id] = role_code

    # —— 便捷查询 ——
    def can_access_brand(self, brand_id: uuid.UUID | str) -> bool:
        self.load()
        if self.is_super_admin:
            return True
        bid = uuid.UUID(str(brand_id))
        return bid in self.accessible_brand_ids

    def brand_role(self, brand_id: uuid.UUID | str) -> str | None:
        self.load()
        if self.is_super_admin:
            return "super_admin"
        bid = uuid.UUID(str(brand_id))
        return self.brand_roles.get(bid)

    def has_permission(self, permission_code: str) -> bool:
        self.load()
        if self.is_super_admin:
            return True
        return permission_code in self.permission_codes

    def has_any_permission(self, codes: Iterable[str]) -> bool:
        return any(self.has_permission(c) for c in codes)

    def primary_role(self) -> str | None:
        """返回当前数据库解析出的唯一主角色（授权上下文 role_code 的权威来源）。

        规则（RISK-BE-1 修复）：
        - 复用 load() 已查库的 self.roles，不新增任何数据库查询；
        - 按权威 ROLE_PRIORITY 取最高优先级角色，多角色聚合时结果确定、可复现；
        - 仅采信已知角色（role_rank > 0）；未知角色 rank=0、空角色集 → 返回 None（fail-closed），
          绝不回退到 JWT 登录快照，避免降级/异常身份继承高权限。
        - super_admin 只允许来自 users.is_super_admin（load() 早退分支）；租户角色集合中的
          super_admin 非法残留不得成为主角色。
        """
        self.load()
        known = [
            code for code in set(self.roles)
            if role_rank(code) > 0 and (code != "super_admin" or self.is_super_admin)
        ]
        if not known:
            return None
        return max(known, key=role_rank)

    def summary(self) -> dict:
        self.load()
        return {
            "user_id": str(self.user_id),
            "is_super_admin": self.is_super_admin,
            "roles": list(set(self.roles)),
            "accessible_brands": len(self.accessible_brand_ids),
            "total_permissions": len(self.permission_codes),
        }
