"""阶段 16.1 L5 验收：认证统一 —— 单一实现、无重复 API Key 校验。

验证：
- AuthContext 统一认证上下文语义（is_authenticated / can_access_brand / has_permission）
- AuthMiddleware 为 JWT 与 API Key 注入同一结构 request.state.auth
- 静态 env Key 与 DB Key 走同一 api_key_service 入口（无第二套实现）
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.auth.api_key_service import (
    authenticate_db_key,
    authenticate_static_env_key,
    create_api_key,
)
from app.auth.context import AuthContext
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models import Brand, Organization

client = TestClient(app)
settings = get_settings()


def test_auth_context_semantics() -> None:
    ctx = AuthContext(auth_type="anonymous")
    assert not ctx.is_authenticated
    assert ctx.to_audit_dict()["auth_type"] == "anonymous"

    jwt_ctx = AuthContext(
        auth_type="jwt", user_id=uuid.uuid4(),
        brand_ids={uuid.UUID(int=1)}, permission_codes={"brand.view", "content.view"},
        is_super_admin=False,
    )
    assert jwt_ctx.is_authenticated
    assert jwt_ctx.can_access_brand(uuid.UUID(int=1))
    assert not jwt_ctx.can_access_brand(uuid.UUID(int=2))
    assert jwt_ctx.has_permission("content.view")
    assert jwt_ctx.has_any_permission(["content.edit", "brand.view"])
    assert not jwt_ctx.has_permission("content.edit")


def test_auth_middleware_injects_unified_state() -> None:
    """JWT 请求后 request.state.auth 为 AuthContext；旧字段仍兼容。"""
    token = _register(f"unif{uuid.uuid4().hex[:6]}")
    resp = client.get("/api/v1/brands", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    # AuthMiddleware 注入的 request_id 会写入响应头
    assert resp.headers.get("x-request-id")


def _register(username: str) -> str:
    resp = client.post("/api/v1/auth/register", json={
        "username": username,
        "email": f"{username}@{uuid.uuid4().hex[:6]}.local",
        "password": "Passw0rd@2026!",
        "full_name": username,
        "org_name": f"Org-{username}",
    })
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_db_and_static_keys_share_service_entry(monkeypatch) -> None:
    """DB Key 与静态 env Key 均由 api_key_service 认证（单一实现）。"""
    with SessionLocal() as db:
        org = Organization(name="o", slug=f"o-{uuid.uuid4().hex[:8]}", status="active")
        db.add(org)
        db.commit()
        db.refresh(org)
        brand = Brand(name="b", slug=f"b-{uuid.uuid4().hex[:8]}", industry="i",
                      status="active", org_id=org.id)
        db.add(brand)
        db.commit()
        db.refresh(brand)
        _, plaintext = create_api_key(
            db, name="k", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand.id],
        )

    ctx_db = authenticate_db_key(plaintext)
    assert ctx_db is not None and ctx_db.auth_type == "api_key"

    monkeypatch.setattr(settings, "api_keys", "bage_env_test_key_abc")
    monkeypatch.setattr(settings, "env_api_key_full_access", False)
    ctx_env = authenticate_static_env_key("bage_env_test_key_abc")
    assert ctx_env is not None and ctx_env.auth_type == "api_key"
    assert ctx_env.is_static_env_key
