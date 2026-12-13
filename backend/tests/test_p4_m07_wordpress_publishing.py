"""P4-M07-WP1：WordPress 发布连接器测试。

覆盖：
1. Adapter 协议行为（MockTransport，真实 HTTP 协议语义，不代表真实站点发布成功）；
2. 审批闸门、跨品牌隔离、凭证不泄露、幂等与不确定结果、Worker 重复执行；
3. API 层（TestClient + 自助注册账号/品牌）。

真实 WordPress 集成测试见 test_p4_m07_wordpress_integration.py（需 WP_TEST_* 环境变量）。
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import ssl
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters.publishing.wordpress import (
    PublishErrorCode,
    SiteGuard,
    WordPressClient,
    WordPressError,
    validate_site_url_literal,
)
from app.core.exceptions import ConflictError
from app.db.session import SessionLocal
from app.main import app
from app.models import ContentAsset, ContentVersion, PublishingConnection, PublishingRecord
from app.publishing import service as publishing_service
from app.publishing.service import execute_publish, retry_allowed
from app.security.credential_crypto import decrypt_secret, encrypt_secret
from app.worker.queue import publish_content_to_wordpress

client = TestClient(app)
PASSWORD = "Passw0rd@2026!"
APP_PASSWORD = "abcd EFGH 1234 ijkl"
WP_BASE = "http://127.0.0.1:8080"
SITE_URL = "https://wp.example.com"


def _async_test(fn):
    """测试环境未安装 pytest-asyncio：用 asyncio.run 执行协程测试。"""

    @functools.wraps(fn)
    def _wrapper(*args, **kwargs):
        return asyncio.run(fn(*args, **kwargs))

    return _wrapper


# ============================ Adapter（协议 mock） ============================

def _wp(handler, *, allow_private: bool = True) -> WordPressClient:
    return WordPressClient(
        WP_BASE, "editor", APP_PASSWORD,
        allow_private=allow_private,
        connect_timeout=1.0, read_timeout=1.0,
        transport=httpx.MockTransport(handler),
    )


def _post_payload(post_id: int = 42, status: str = "draft") -> dict:
    return {"id": post_id, "link": f"{WP_BASE}/?p={post_id}", "status": status,
            "slug": "geo-guide-ab12cd34"}


@_async_test
async def test_adapter_auth_success() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/wp-json/wp/v2/users/me"
        assert request.headers["authorization"].startswith("Basic ")
        return httpx.Response(200, json={"id": 1, "name": "editor"})

    async with _wp(handler) as wp:
        result = await wp.test_connection()
    assert result["ok"] is True
    assert result["user_name"] == "editor"


@_async_test
async def test_adapter_auth_failed_401() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"code": "rest_forbidden"})

    async with _wp(handler) as wp:
        with pytest.raises(WordPressError) as exc:
            await wp.test_connection()
    assert exc.value.code == PublishErrorCode.AUTH_FAILED
    assert exc.value.retryable is False


@_async_test
async def test_adapter_site_not_found_404() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"code": "rest_no_route"})

    async with _wp(handler) as wp:
        with pytest.raises(WordPressError) as exc:
            await wp.create_post(title="t", content="c")
    assert exc.value.code == PublishErrorCode.NOT_FOUND


@_async_test
async def test_adapter_create_draft_returns_id_and_url() -> None:
    captured: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content) or {})
        return httpx.Response(201, json=_post_payload(status="draft"))

    async with _wp(handler) as wp:
        post = await wp.create_post(title="GEO 指南", content="<p>正文</p>",
                                    excerpt="摘要", slug="geo-guide-ab12cd34",
                                    categories=[3], tags=[5, 6], status="draft")
    assert post.id == "42"
    assert post.link.endswith("/?p=42")
    assert captured["status"] == "draft"
    assert captured["title"] == "GEO 指南"
    assert captured["slug"] == "geo-guide-ab12cd34"
    assert captured["categories"] == [3] and captured["tags"] == [5, 6]


@_async_test
async def test_adapter_create_published_post() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert (json.loads(request.content) or {})["status"] == "publish"
        return httpx.Response(201, json=_post_payload(status="publish"))

    async with _wp(handler) as wp:
        post = await wp.create_post(title="t", content="c", status="publish")
    assert post.status == "publish"


@_async_test
async def test_adapter_rejects_invalid_status() -> None:
    async with _wp(lambda r: httpx.Response(200, json={})) as wp:
        with pytest.raises(WordPressError) as exc:
            await wp.create_post(title="t", content="c", status="future")
    assert exc.value.code == PublishErrorCode.CONFIG


@_async_test
async def test_adapter_rate_limited_429_is_retryable() -> None:
    async with _wp(lambda r: httpx.Response(429, json={})) as wp:
        with pytest.raises(WordPressError) as exc:
            await wp.create_post(title="t", content="c")
    assert exc.value.code == PublishErrorCode.RATE_LIMITED
    assert exc.value.retryable is True
    assert exc.value.uncertain is False


@_async_test
async def test_adapter_server_error_5xx_is_uncertain() -> None:
    async with _wp(lambda r: httpx.Response(503, text="down")) as wp:
        with pytest.raises(WordPressError) as exc:
            await wp.create_post(title="t", content="c")
    assert exc.value.code == PublishErrorCode.SERVER_ERROR
    assert exc.value.uncertain is True


@_async_test
async def test_adapter_timeout_classified() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timeout")

    async with _wp(handler) as wp:
        with pytest.raises(WordPressError) as exc:
            await wp.create_post(title="t", content="c")
    assert exc.value.code == PublishErrorCode.TIMEOUT
    assert exc.value.uncertain is True


@_async_test
async def test_adapter_tls_error_classified() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("certificate verify failed") from ssl.SSLCertVerificationError(
            "certificate verify failed"
        )

    async with _wp(handler) as wp:
        with pytest.raises(WordPressError) as exc:
            await wp.test_connection()
    assert exc.value.code == PublishErrorCode.TLS_ERROR
    assert exc.value.retryable is False


@_async_test
async def test_adapter_ssrf_redirect_blocked() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})

    async with _wp(handler) as wp:
        with pytest.raises(WordPressError) as exc:
            await wp.test_connection()
    assert exc.value.code == PublishErrorCode.SSRF_BLOCKED


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8080",
    "http://localhost",
    "http://10.1.2.3",
    "http://192.168.1.10/wp",
    "http://169.254.169.254/latest",
    "http://[::1]:8000",
    "http://metadata.google.internal",
    "ftp://example.com",
    "http://user:pass@example.com",
])
def test_ssrf_guard_rejects_unsafe_urls(url: str) -> None:
    guard = SiteGuard(allow_private=False)
    with pytest.raises(WordPressError) as exc:
        guard.assert_safe(url)
    assert exc.value.code in {PublishErrorCode.SSRF_BLOCKED, PublishErrorCode.NETWORK_ERROR}


def test_ssrf_literal_validation_rejects_private_ip_on_save() -> None:
    with pytest.raises(WordPressError) as exc:
        validate_site_url_literal("http://192.168.0.5")
    assert exc.value.code == PublishErrorCode.SSRF_BLOCKED
    # 域名保存阶段允许（连接阶段再做 DNS 复核）
    assert validate_site_url_literal("https://wp.example.com/") == "https://wp.example.com"


@_async_test
async def test_adapter_never_logs_credentials(caplog) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={})

    with caplog.at_level(logging.DEBUG):
        async with _wp(handler) as wp:
            with pytest.raises(WordPressError):
                await wp.test_connection()
    assert APP_PASSWORD not in caplog.text
    assert "Basic " not in caplog.text


# ============================ 业务测试工具 ============================

def _register(prefix: str) -> tuple[str, str]:
    uname = f"{prefix}_{uuid.uuid4().hex[:10]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p4m07.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": f"Org-{uname}",
    })
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    return token, me.json()["user"]["id"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _create_brand(token: str) -> dict:
    slug = f"p4m07-{uuid.uuid4().hex[:10]}"
    resp = client.post("/api/v1/brands", headers=_headers(token), json={
        "name": f"P4M07 {slug[-6:]}", "slug": slug,
        "keywords": ["geo"], "contact": {}, "social_links": {},
    })
    assert resp.status_code in (200, 201), resp.text
    return resp.json()


def _create_connection(token: str, brand_id: str, *, status: str = "active") -> dict:
    resp = client.post("/api/v1/publishing/connections", headers=_headers(token), json={
        "brand_id": brand_id, "name": "品牌官网", "site_url": SITE_URL,
        "username": "editor", "application_password": APP_PASSWORD,
        "default_publish_mode": "draft",
    })
    assert resp.status_code == 201, resp.text
    connection = resp.json()
    if status != "active":
        patch = client.patch(f"/api/v1/publishing/connections/{connection['id']}",
                             headers=_headers(token), json={"status": status})
        assert patch.status_code == 200, patch.text
    return connection


def _make_asset(brand_id: str, *, status: str = "approved",
                version_status: str = "approved", fact_check: dict | None = None,
                reviewer_note: str | None = None) -> str:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=uuid.UUID(brand_id), title="GEO 入门指南",
            content_type="article", target_audience="市场负责人",
            target_question="什么是 GEO", keywords=["geo"], outline=[],
            body="# GEO 入门\n\n- 定义\n- 做法", status=status, current_version=1,
            generation_meta={}, fact_check_report=fact_check or {},
            quality_scores={}, reviewer_note=reviewer_note,
        )
        db.add(asset)
        db.flush()
        db.add(ContentVersion(asset_id=asset.id, version=1, title=asset.title,
                              body=asset.body, outline=[], status=version_status,
                              fact_check_report=fact_check or {}, quality_scores={},
                              change_note="测试快照", created_by="tester"))
        db.commit()
        return str(asset.id)


class FakeClient:
    """替代真实 WordPress 客户端的可观测替身（协议层已在上面 mock 验证）。"""

    def __init__(self, *, existing=None, error: Exception | None = None) -> None:
        self.existing = existing
        self.error = error
        self.create_calls = 0
        self.create_bodies: list[dict] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def find_post_by_slug(self, slug: str, *, status: str = "any"):
        return self.existing

    async def create_post(self, **kwargs):
        self.create_calls += 1
        self.create_bodies.append(kwargs)
        if self.error is not None:
            raise self.error
        post_id = 100 + self.create_calls
        return publishing_service.WordPressPost(
            id=str(post_id),
            link=f"{SITE_URL}/?p={post_id}",
            status=kwargs.get("status", "draft"),
            slug=kwargs.get("slug"),
        )


@pytest.fixture()
def fake_wp(monkeypatch):
    holder: dict = {}

    def _install(fake: FakeClient) -> FakeClient:
        holder["client"] = fake
        monkeypatch.setattr(publishing_service, "build_client", lambda *a, **k: fake)
        return fake

    _install.install = _install  # type: ignore[attr-defined]
    _install.holder = holder  # type: ignore[attr-defined]
    return _install


# ============================ 审批闸门 ============================

def test_publish_rejected_for_unapproved_content() -> None:
    token, _ = _register("p4m07-gate")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"], status="draft", version_status="draft")

    resp = client.post(f"/api/v1/publishing/content/{asset_id}", headers=_headers(token),
                       json={"publishing_connection_id": connection["id"], "publish_mode": "publish"})
    assert resp.status_code == 403, resp.text
    assert "PUBLISH_CONTENT_NOT_APPROVED" in resp.text


def test_publish_rejected_for_rejected_and_reviewing() -> None:
    token, _ = _register("p4m07-rej")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    for status in ("rejected", "reviewing"):
        asset_id = _make_asset(brand["id"], status=status, version_status=status)
        resp = client.post(f"/api/v1/publishing/content/{asset_id}", headers=_headers(token),
                           json={"publishing_connection_id": connection["id"],
                                 "publish_mode": "draft"})
        assert resp.status_code == 403, resp.text


def test_publish_rejected_when_fact_check_unverifiable_without_note() -> None:
    token, _ = _register("p4m07-fact")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    blocked = _make_asset(brand["id"], fact_check={"unverifiable_items": ["市占率数据"]})
    resp = client.post(f"/api/v1/publishing/content/{blocked}", headers=_headers(token),
                       json={"publishing_connection_id": connection["id"]})
    assert resp.status_code == 403
    assert "无法核验" in resp.text

    noted = _make_asset(brand["id"], fact_check={"unverifiable_items": ["市占率数据"]},
                        reviewer_note="已人工核对数据来源")
    resp2 = client.post(f"/api/v1/publishing/content/{noted}", headers=_headers(token),
                        json={"publishing_connection_id": connection["id"]})
    assert resp2.status_code in (202, 503), resp2.text


def test_publish_payload_cannot_self_declare_approval() -> None:
    token, _ = _register("p4m07-claim")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"], status="draft", version_status="draft")
    resp = client.post(f"/api/v1/publishing/content/{asset_id}", headers=_headers(token),
                       json={"publishing_connection_id": connection["id"],
                             "publish_mode": "publish", "approved": True})
    assert resp.status_code == 422, resp.text


def test_version_snapshot_must_be_approved() -> None:
    token, _ = _register("p4m07-snap")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"], status="approved", version_status="reviewing")
    resp = client.post(f"/api/v1/publishing/content/{asset_id}", headers=_headers(token),
                       json={"publishing_connection_id": connection["id"]})
    assert resp.status_code == 403
    assert "未通过审批" in resp.text


# ============================ 品牌隔离与凭证 ============================

def test_cross_brand_connection_and_content_rejected() -> None:
    token_a, _ = _register("p4m07-a")
    brand_a = _create_brand(token_a)
    connection = _create_connection(token_a, brand_a["id"])
    asset_a = _make_asset(brand_a["id"])

    token_b, _ = _register("p4m07-b")
    brand_b = _create_brand(token_b)

    r1 = client.get(f"/api/v1/publishing/connections?brand_id={brand_a['id']}",
                    headers=_headers(token_b))
    assert r1.status_code == 403
    r2 = client.patch(f"/api/v1/publishing/connections/{connection['id']}",
                      headers=_headers(token_b), json={"name": "hijack"})
    assert r2.status_code == 403
    r3 = client.post(f"/api/v1/publishing/content/{asset_a}", headers=_headers(token_b),
                     json={"publishing_connection_id": connection["id"]})
    assert r3.status_code == 403
    # 用其他品牌的连接发布自己品牌内容同样拒绝
    asset_b = _make_asset(brand_b["id"])
    r4 = client.post(f"/api/v1/publishing/content/{asset_b}", headers=_headers(token_b),
                     json={"publishing_connection_id": connection["id"]})
    assert r4.status_code == 403


def test_credentials_never_exposed_and_encrypted_at_rest() -> None:
    token, _ = _register("p4m07-secret")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])

    listed = client.get(f"/api/v1/publishing/connections?brand_id={brand['id']}",
                        headers=_headers(token))
    assert listed.status_code == 200, listed.text
    body = listed.text
    assert APP_PASSWORD not in body
    assert "application_password" not in body
    assert "credential_ciphertext" not in body
    item = listed.json()["items"][0]
    assert item["credential_configured"] is True
    assert item["credential_fingerprint"]

    with SessionLocal() as db:
        stored = db.get(PublishingConnection, uuid.UUID(connection["id"]))
        assert stored is not None
        assert stored.credential_ciphertext != APP_PASSWORD
        assert APP_PASSWORD not in stored.credential_ciphertext
        assert decrypt_secret(stored.credential_ciphertext) == APP_PASSWORD


def test_credential_crypto_roundtrip_and_tamper() -> None:
    token = encrypt_secret(APP_PASSWORD)
    assert decrypt_secret(token) == APP_PASSWORD
    with pytest.raises(Exception):
        decrypt_secret(token[:-4] + "AAAA")


def test_connection_duplicate_site_conflict() -> None:
    token, _ = _register("p4m07-dup")
    brand = _create_brand(token)
    _create_connection(token, brand["id"])
    resp = client.post("/api/v1/publishing/connections", headers=_headers(token), json={
        "brand_id": brand["id"], "name": "重复站点", "site_url": SITE_URL,
        "username": "editor", "application_password": APP_PASSWORD,
    })
    assert resp.status_code == 409, resp.text


# ============================ 幂等 / Worker ============================

def _patch_enqueue(monkeypatch) -> list[str]:
    calls: list[str] = []

    async def _fake_enqueue(record_id, brand_id=None, ctx=None, source="user"):
        calls.append(str(record_id))

    monkeypatch.setattr("app.routers.publishing.enqueue_publishing", _fake_enqueue)
    return calls


def test_duplicate_submit_is_idempotent(monkeypatch) -> None:
    calls = _patch_enqueue(monkeypatch)
    token, _ = _register("p4m07-idem")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"])

    first = client.post(f"/api/v1/publishing/content/{asset_id}", headers=_headers(token),
                        json={"publishing_connection_id": connection["id"], "publish_mode": "draft"})
    second = client.post(f"/api/v1/publishing/content/{asset_id}", headers=_headers(token),
                         json={"publishing_connection_id": connection["id"], "publish_mode": "draft"})
    assert first.status_code == 202, first.text
    assert second.status_code == 202, second.text
    assert first.json()["id"] == second.json()["id"]
    assert len(calls) == 1

    with SessionLocal() as db:
        count = db.query(PublishingRecord).filter(
            PublishingRecord.content_asset_id == uuid.UUID(asset_id)).count()
    assert count == 1


def test_disabled_connection_blocks_publish(monkeypatch) -> None:
    _patch_enqueue(monkeypatch)
    token, _ = _register("p4m07-dis")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"], status="disabled")
    asset_id = _make_asset(brand["id"])
    resp = client.post(f"/api/v1/publishing/content/{asset_id}", headers=_headers(token),
                       json={"publishing_connection_id": connection["id"]})
    assert resp.status_code == 403
    assert "PUBLISH_CONNECTION_DISABLED" in resp.text


def _record_for(brand_id: str, connection_id: str, asset_id: str,
                mode: str = "publish") -> str:
    with SessionLocal() as db:
        asset = db.get(ContentAsset, uuid.UUID(asset_id))
        version = db.query(ContentVersion).filter(
            ContentVersion.asset_id == asset.id).order_by(
            ContentVersion.version.desc()).first()
        record = PublishingRecord(
            brand_id=uuid.UUID(brand_id), content_asset_id=asset.id,
            content_version_id=version.id,
            publishing_connection_id=uuid.UUID(connection_id),
            platform="wordpress", publish_mode=mode, publish_status="pending",
            idempotency_key=f"test:{uuid.uuid4()}",
        )
        db.add(record)
        db.commit()
        return str(record.id)


def test_execute_publish_success_then_duplicate_is_noop(fake_wp) -> None:
    fake = fake_wp.install(FakeClient())
    token, _ = _register("p4m07-exec")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"])
    record_id = _record_for(brand["id"], connection["id"], asset_id)

    result = asyncio.run(execute_publish(uuid.UUID(record_id)))
    assert result["status"] == "published", result
    assert fake.create_calls == 1
    assert fake.create_bodies[0]["status"] == "publish"

    again = asyncio.run(execute_publish(uuid.UUID(record_id)))
    assert again["status"] == "already_done"
    assert fake.create_calls == 1

    with SessionLocal() as db:
        record = db.get(PublishingRecord, uuid.UUID(record_id))
        assert record.publish_status == "published"
        assert record.external_url.endswith("?p=101")
        asset = db.get(ContentAsset, uuid.UUID(asset_id))
        assert asset.status == "published"
        assert asset.canonical_url == record.external_url


def test_timeout_marks_unknown_and_never_recreates(fake_wp) -> None:
    fake = fake_wp.install(FakeClient(error=WordPressError(PublishErrorCode.TIMEOUT, "超时")))
    token, _ = _register("p4m07-timeout")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"])
    record_id = _record_for(brand["id"], connection["id"], asset_id)

    result = asyncio.run(execute_publish(uuid.UUID(record_id)))
    assert result["status"] == "unknown"
    assert fake.create_calls == 1

    again = asyncio.run(execute_publish(uuid.UUID(record_id)))
    assert again["status"] == "unknown"
    assert fake.create_calls == 1

    with SessionLocal() as db:
        record = db.get(PublishingRecord, uuid.UUID(record_id))
        assert retry_allowed(record) is False
    # 不确定记录不允许通过 API 重试
    resp = client.post(f"/api/v1/publishing/records/{record_id}/retry", headers=_headers(token))
    assert resp.status_code == 409


def test_worker_finds_existing_post_by_slug(fake_wp) -> None:
    existing = publishing_service.WordPressPost(
        id="77", link=f"{SITE_URL}/?p=77", status="publish", slug="geo-guide")
    fake = fake_wp.install(FakeClient(existing=existing))
    token, _ = _register("p4m07-slug")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"])
    record_id = _record_for(brand["id"], connection["id"], asset_id)

    result = asyncio.run(execute_publish(uuid.UUID(record_id)))
    assert result["external_post_id"] == "77"
    assert fake.create_calls == 0


def test_worker_slug_hit_with_mismatched_status_marks_unknown(fake_wp) -> None:
    """同名文章已存在但状态与目标模式不符：既不能当成功，也不能再建一篇。"""
    existing = publishing_service.WordPressPost(
        id="88", link=f"{SITE_URL}/?p=88", status="publish", slug="geo-guide")
    fake = fake_wp.install(FakeClient(existing=existing))
    token, _ = _register("p4m07-slug-mismatch")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"])
    record_id = _record_for(brand["id"], connection["id"], asset_id, mode="draft")

    result = asyncio.run(execute_publish(uuid.UUID(record_id)))
    assert result["status"] == "unknown"
    assert fake.create_calls == 0
    with SessionLocal() as db:
        record = db.get(PublishingRecord, uuid.UUID(record_id))
        assert record.publish_status == "unknown"
        assert record.external_post_id is None


def test_retryable_failure_can_be_retried(monkeypatch) -> None:
    calls = _patch_enqueue(monkeypatch)
    token, _ = _register("p4m07-retry")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"])
    record_id = _record_for(brand["id"], connection["id"], asset_id)

    with SessionLocal() as db:
        record = db.get(PublishingRecord, uuid.UUID(record_id))
        record.publish_status = "failed"
        record.last_error_code = PublishErrorCode.SERVER_ERROR.value
        db.commit()
        assert retry_allowed(record) is True

    resp = client.post(f"/api/v1/publishing/records/{record_id}/retry", headers=_headers(token))
    assert resp.status_code == 202, resp.text
    assert resp.json()["publish_status"] == "pending"
    assert calls == [record_id]

    with SessionLocal() as db:
        record = db.get(PublishingRecord, uuid.UUID(record_id))
        record.publish_status = "failed"
        record.last_error_code = PublishErrorCode.AUTH_FAILED.value
        db.commit()
        assert retry_allowed(record) is False


def test_worker_rejects_tampered_params() -> None:
    result = asyncio.run(
        publish_content_to_wordpress({}, {"entity_id": str(uuid.uuid4()),
                                          "brand_id": str(uuid.uuid4()), "source": "user"})
    )
    assert result["status"] == "rejected"


def test_delete_connection_keeps_history(monkeypatch) -> None:
    _patch_enqueue(monkeypatch)
    token, _ = _register("p4m07-del")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    asset_id = _make_asset(brand["id"])
    resp = client.post(f"/api/v1/publishing/content/{asset_id}", headers=_headers(token),
                       json={"publishing_connection_id": connection["id"]})
    record_id = resp.json()["id"]

    deleted = client.delete(f"/api/v1/publishing/connections/{connection['id']}",
                            headers=_headers(token))
    assert deleted.status_code == 204

    with SessionLocal() as db:
        record = db.get(PublishingRecord, uuid.UUID(record_id))
        assert record is not None
        assert record.publishing_connection_id is None

    detail = client.get(f"/api/v1/publishing/records/{record_id}", headers=_headers(token))
    assert detail.status_code == 200
    assert detail.json()["connection_name"] is None
    assert detail.json()["content_title"] == "GEO 入门指南"


def test_publish_records_listing_and_publishable(monkeypatch) -> None:
    _patch_enqueue(monkeypatch)
    token, _ = _register("p4m07-list")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])
    approved = _make_asset(brand["id"])
    _make_asset(brand["id"], status="draft", version_status="draft")

    client.post(f"/api/v1/publishing/content/{approved}", headers=_headers(token),
                json={"publishing_connection_id": connection["id"], "publish_mode": "draft"})

    records = client.get(f"/api/v1/publishing/records?brand_id={brand['id']}",
                         headers=_headers(token))
    assert records.status_code == 200
    assert records.json()["total"] == 1
    assert records.json()["items"][0]["content_title"] == "GEO 入门指南"

    publishable = client.get(f"/api/v1/publishing/content/publishable?brand_id={brand['id']}",
                             headers=_headers(token))
    assert publishable.status_code == 200
    assert [item["content_id"] for item in publishable.json()] == [approved]
    assert publishable.json()[0]["last_publish_status"] == "pending"


def test_test_connection_endpoint_uses_adapter_without_publishing(monkeypatch) -> None:
    class OkClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def test_connection(self):
            return {"ok": True, "user_name": "editor", "user_id": "1"}

    monkeypatch.setattr(publishing_service, "build_client", lambda *a, **k: OkClient())
    token, _ = _register("p4m07-test")
    brand = _create_brand(token)
    connection = _create_connection(token, brand["id"])

    resp = client.post(f"/api/v1/publishing/connections/{connection['id']}/test",
                       headers=_headers(token))
    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert resp.json()["site_user"] == "editor"

    with SessionLocal() as db:
        stored = db.get(PublishingConnection, uuid.UUID(connection["id"]))
        assert stored.last_test_status == "ok"
        assert db.query(PublishingRecord).filter(
            PublishingRecord.publishing_connection_id == stored.id).count() == 0
