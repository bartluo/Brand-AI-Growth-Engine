"""阶段 16.1 L4 验收：审计日志 user_id/身份上下文关联。

覆盖：
- JWT 请求 → audit_logs.user_id + auth_type=jwt + org_id + role_code + request_id
- API Key 请求 → audit_logs.api_key_id + auth_type=api_key（不伪造 user_id）
- 敏感 query 参数脱敏（password/token/api_key 等不回明文）
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.api_key_service import create_api_key
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models import AuditLog, Brand, Organization

client = TestClient(app)
settings = get_settings()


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


def _new_org(db) -> Organization:
    org = Organization(name=f"org-{uuid.uuid4().hex[:8]}", slug=f"org-{uuid.uuid4().hex[:10]}", status="active")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _new_brand(db, org_id) -> Brand:
    brand = Brand(
        name=f"brand-{uuid.uuid4().hex[:6]}",
        slug=f"b-{uuid.uuid4().hex[:10]}",
        industry="测试", status="active", org_id=org_id,
    )
    db.add(brand)
    db.commit()
    db.refresh(brand)
    return brand


def _latest_audit() -> AuditLog:
    with SessionLocal() as db:
        row = db.execute(
            select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(1)
        ).scalar_one()
        return row


def test_jwt_request_records_identity() -> None:
    token = _register(f"audit{uuid.uuid4().hex[:6]}")
    resp = client.get("/api/v1/brands", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200

    log = _latest_audit()
    assert log.path == "/api/v1/brands"
    assert log.user_id is not None
    assert log.auth_type == "jwt"
    assert log.request_id is not None
    # org_id 通过 Resolver 从 JWT 解析（注册时创建了自己的 org）
    assert log.role_code is not None


def test_api_key_request_records_api_key_id() -> None:
    with SessionLocal() as db:
        org = _new_org(db)
        brand = _new_brand(db, org.id)
        brand_id = brand.id
        _, plaintext = create_api_key(
            db, name="audit-key", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand_id],
        )

    resp = client.get(f"/api/v1/brands/{brand_id}", headers={"X-API-Key": plaintext})
    assert resp.status_code == 200

    log = _latest_audit()
    assert log.path == f"/api/v1/brands/{brand_id}"
    assert log.auth_type == "api_key"
    assert log.api_key_id is not None
    # API Key 请求不得伪造 user_id
    assert log.user_id is None


def test_anonymous_request_records_anonymous() -> None:
    client.get("/api/v1/brands")
    log = _latest_audit()
    assert log.auth_type == "anonymous"
    assert log.user_id is None
    assert log.api_key_id is None


def test_sensitive_query_params_redacted() -> None:
    client.get("/api/v1/brands?page=1&api_key=bage_secret_value_123&token=leakme")
    log = _latest_audit()
    assert "bage_secret_value_123" not in log.query
    assert "leakme" not in log.query
    assert "api_key=***" in log.query
    assert "token=***" in log.query
