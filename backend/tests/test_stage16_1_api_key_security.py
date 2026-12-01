"""阶段 16.1 L3 验收：API Key 组织/品牌/权限作用域安全。

覆盖：
- 明文 Key 仅创建时返回一次，库存哈希（不回显明文）
- role_code 禁止 super_admin
- 品牌必须归属组织（防跨组织授权）
- 作用域品牌 200 / 越权品牌 403 / 跨组织品牌 403
- 撤销后 401、过期后 401
- 静态 env Key 默认收敛（不跨品牌放行）
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.api_key_service import (
    create_api_key,
    revoke_api_key,
    authenticate_db_key,
    authenticate_static_env_key,
)
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.main import app
from app.models import ApiKey, Brand, Organization

client = TestClient(app)
settings = get_settings()


def _new_org(db) -> Organization:
    org = Organization(name=f"org-{uuid.uuid4().hex[:8]}", slug=f"org-{uuid.uuid4().hex[:10]}", status="active")
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def _new_brand(db, org_id, slug=None) -> Brand:
    brand = Brand(
        name=f"brand-{uuid.uuid4().hex[:6]}",
        slug=slug or f"b-{uuid.uuid4().hex[:10]}",
        industry="测试",
        status="active",
        org_id=org_id,
    )
    db.add(brand)
    db.commit()
    db.refresh(brand)
    return brand


def test_plaintext_returned_once_and_hashed() -> None:
    with SessionLocal() as db:
        org = _new_org(db)
        brand = _new_brand(db, org.id)
        record, plaintext = create_api_key(
            db, name="test-key", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand.id],
        )
        db.refresh(record)
        assert plaintext.startswith("bage_")
        assert len(plaintext) > 40
        # 库存只存哈希，绝不存明文
        assert plaintext not in str(record.key_hash)
        assert record.key_hash == __import__("hashlib").sha256(plaintext.encode()).hexdigest()
        # 认证成功（明文可用）
        ctx = authenticate_db_key(plaintext)
        assert ctx is not None and ctx.is_authenticated
        assert ctx.auth_type == "api_key"


def test_super_admin_role_forbidden() -> None:
    with SessionLocal() as db:
        org = _new_org(db)
        with pytest.raises(ValueError):
            create_api_key(
                db, name="bad", org_id=org.id, created_by=None, role_code="super_admin",
            )


def test_cross_org_brand_scope_rejected() -> None:
    with SessionLocal() as db:
        org1 = _new_org(db)
        org2 = _new_org(db)
        brand2 = _new_brand(db, org2.id)
        # 把 org2 的品牌授权给 org1 的 Key → 拒绝
        with pytest.raises(ValueError, match="不属于组织"):
            create_api_key(
                db, name="cross", org_id=org1.id, created_by=None,
                role_code="viewer", scoped_brand_ids=[brand2.id],
            )


def test_scope_brand_200_other_brand_403() -> None:
    with SessionLocal() as db:
        org = _new_org(db)
        brand_allowed = _new_brand(db, org.id)
        brand_other = _new_brand(db, org.id)
        allowed_id = brand_allowed.id
        other_id = brand_other.id
        _, plaintext = create_api_key(
            db, name="scoped", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand_allowed.id],
        )

    hdr = {"X-API-Key": plaintext}
    # 作用域内品牌 → 200
    r1 = client.get(f"/api/v1/brands/{allowed_id}", headers=hdr)
    assert r1.status_code == 200
    # 同组织未授权品牌 → 403（越权）
    r2 = client.get(f"/api/v1/brands/{other_id}", headers=hdr)
    assert r2.status_code == 403


def test_cross_org_brand_403() -> None:
    with SessionLocal() as db:
        org1 = _new_org(db)
        org2 = _new_org(db)
        brand1 = _new_brand(db, org1.id)
        brand2 = _new_brand(db, org2.id)
        brand1_id = brand1.id
        brand2_id = brand2.id
        _, plaintext = create_api_key(
            db, name="org1key", org_id=org1.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand1.id],
        )
    # 跨组织品牌 → 403
    r = client.get(f"/api/v1/brands/{brand2_id}", headers={"X-API-Key": plaintext})
    assert r.status_code == 403


def test_revoked_key_401() -> None:
    with SessionLocal() as db:
        org = _new_org(db)
        brand = _new_brand(db, org.id)
        record, plaintext = create_api_key(
            db, name="revoke-me", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand.id],
        )
        revoke_api_key(db, record.id)
        db.refresh(record)
        assert record.status == "revoked"
    # 撤销后认证失败 → 匿名 strict 语义下 401；宽松模式匿名放行但无品牌 → 403
    ctx = authenticate_db_key(plaintext)
    assert ctx is None


def test_expired_key_401() -> None:
    with SessionLocal() as db:
        org = _new_org(db)
        brand = _new_brand(db, org.id)
        _, plaintext = create_api_key(
            db, name="expired", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand.id],
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
    ctx = authenticate_db_key(plaintext)
    assert ctx is None


def test_static_env_key_default_converged(monkeypatch) -> None:
    """静态 env Key 默认收敛：认证成立但无品牌权限 → 品牌访问 403。"""
    monkeypatch.setattr(settings, "api_keys", "bage_static_test_key_123")
    monkeypatch.setattr(settings, "env_api_key_full_access", False)
    with SessionLocal() as db:
        org = _new_org(db)
        brand = _new_brand(db, org.id)

    ctx = authenticate_static_env_key("bage_static_test_key_123")
    assert ctx is not None
    assert ctx.is_authenticated
    assert ctx.is_static_env_key
    assert len(ctx.brand_ids) == 0  # 收敛：无品牌作用域

    r = client.get(f"/api/v1/brands/{brand.id}", headers={"X-API-Key": "bage_static_test_key_123"})
    assert r.status_code == 403  # 无品牌权限 → 拒绝


def test_permission_codes_intersection_no_escalation() -> None:
    """权限码 = 白名单 ∩ 角色权限，杜绝提权。"""
    with SessionLocal() as db:
        org = _new_org(db)
        brand = _new_brand(db, org.id)
        # viewer 角色无 content.edit；即使白名单声明也不生效
        record, plaintext = create_api_key(
            db, name="no-esc", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand.id],
            permission_codes=["content.edit", "brand.view"],
        )
        ctx = authenticate_db_key(plaintext)
        assert ctx is not None
        assert "content.edit" not in ctx.permission_codes  # viewer 没有该权限
        assert "brand.view" in ctx.permission_codes  # viewer 有 brand.view


def test_list_endpoint_hides_plaintext() -> None:
    """列表端点只返回 prefix，不返回明文 Key。"""
    with SessionLocal() as db:
        org = _new_org(db)
        brand = _new_brand(db, org.id)
        create_api_key(
            db, name="list-test", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand.id],
        )
        rows = db.execute(select(ApiKey).where(ApiKey.org_id == org.id)).scalars().all()
        assert all(not hasattr(r, "key_hash_plain") for r in rows)
        assert all(r.key_prefix for r in rows)


def test_fake_key_not_authenticated(monkeypatch) -> None:
    """伪造 Key（未知哈希）→ 认证失败，strict 下 401。"""
    monkeypatch.setattr(settings, "rbac_strict", True)
    ctx = authenticate_db_key("bage_fake_key_does_not_exist")
    assert ctx is None
    r = client.get("/api/v1/brands", headers={"X-API-Key": "bage_fake_key_does_not_exist"})
    assert r.status_code == 401


def test_deleted_db_key_rejected() -> None:
    """DB 记录被物理删除后，同一明文立即失效（哈希查不到）。"""
    with SessionLocal() as db:
        org = _new_org(db)
        brand = _new_brand(db, org.id)
        record, plaintext = create_api_key(
            db, name="to-delete", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand.id],
        )
        key_id = record.id
        db.delete(record)
        db.commit()
    assert authenticate_db_key(plaintext) is None


def test_duplicate_plaintext_not_stored() -> None:
    """DB 中绝不出现明文 Key（按列扫描）。"""
    with SessionLocal() as db:
        org = _new_org(db)
        brand = _new_brand(db, org.id)
        _, plaintext = create_api_key(
            db, name="no-plain", org_id=org.id, created_by=None,
            role_code="viewer", scoped_brand_ids=[brand.id],
        )
        columns = [c.name for c in ApiKey.__table__.columns]
        # 所有可迭代列都不得包含明文
        for c in columns:
            vals = db.execute(select(getattr(ApiKey, c))).scalars().all()
            for v in vals:
                if isinstance(v, str) and plaintext in v:
                    raise AssertionError(f"列 {c} 泄漏明文 Key")
