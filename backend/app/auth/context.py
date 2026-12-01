"""统一请求认证上下文（阶段 16.1）。

把 JWT 用户与 API Key 两种身份归一到同一个对象，挂在 request.state.auth，
供 BrandAccess 中间件、依赖注入、限流、审计统一读取，消除历史上
current_user / state.user_id / state.brand_id 字段不一致的问题。

auth_type 取值：
- "jwt"     ：真实登录用户，user_id 有值
- "api_key" ：数据库型或静态 API Key，user_id 为 None，api_key_id 可能有值
- "anonymous"：未提供任何受信凭证
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field


@dataclass
class AuthContext:
    auth_type: str = "anonymous"
    user_id: uuid.UUID | None = None
    api_key_id: uuid.UUID | None = None
    org_id: uuid.UUID | None = None
    role_code: str | None = None
    brand_ids: set[uuid.UUID] = field(default_factory=set)
    permission_codes: set[str] = field(default_factory=set)
    is_super_admin: bool = False
    # 静态 .env key（非 DB key）标记：默认收敛，不授予跨品牌全量访问
    is_static_env_key: bool = False

    @property
    def is_authenticated(self) -> bool:
        return self.auth_type in ("jwt", "api_key")

    def can_access_brand(self, brand_id: uuid.UUID | str) -> bool:
        """统一品牌访问判定。super_admin 放行；其余必须命中授权品牌集合。"""
        if self.auth_type == "anonymous":
            return False
        if self.is_super_admin:
            return True
        try:
            bid = uuid.UUID(str(brand_id))
        except (ValueError, TypeError):
            return False
        return bid in self.brand_ids

    def has_permission(self, code: str) -> bool:
        if self.is_super_admin:
            return True
        return code in self.permission_codes

    def has_any_permission(self, codes: tuple[str, ...] | list[str]) -> bool:
        if self.is_super_admin:
            return True
        return any(c in self.permission_codes for c in codes)

    def to_audit_dict(self) -> dict:
        """审计落库字段（不含任何明文凭证）。"""
        return {
            "auth_type": self.auth_type,
            "user_id": str(self.user_id) if self.user_id else None,
            "org_id": self.org_id,
            "api_key_id": self.api_key_id,
            "role_code": self.role_code,
        }
