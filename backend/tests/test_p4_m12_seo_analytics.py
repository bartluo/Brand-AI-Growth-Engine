"""P4-M12 SEO/GEO 数据分析专项测试。

覆盖真实认证、品牌隔离、OAuth state 防伪造、凭证加密、Google API 适配（受控 mock）、
分页、限流重试、幂等 upsert、回补、Worker 身份校验、URL 规范化、页面关联、
内容版本溯源、活动表现汇总、未匹配处理、"缺失不虚构为零"以及 P4-M07~M11 回归。

说明：Google 外部生产授权与真实数据拉取在无凭证环境下为 NOT_VERIFIED，
本文件只对 HTTP 边界做受控 mock，不伪造任何真实联通证据。
"""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.analytics import ga4, google_oauth, search_console, service
from app.analytics.errors import ProviderTimeoutError, RateLimitedError
from app.analytics.url_utils import InvalidUrlError, normalize_url
from app.auth.context import AuthContext
from app.core.config import settings
from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    AnalyticsConnection,
    AnalyticsPageMapping,
    AnalyticsSyncJob,
    Brand,
    CampaignContent,
    ContentAsset,
    ContentVersion,
    GrowthCampaign,
    PublishingRecord,
    SearchPerformanceDaily,
    TeamMember,
    UserOrgMember,
    WebAnalyticsDaily,
)
from app.security.credential_crypto import decrypt_secret
from app.worker.queue import _build_job_params, sync_analytics_connection

DATA_DATE = datetime.now(timezone.utc).date() - timedelta(days=5)


def override_get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def env():
    return {"orgs": {}}


@pytest.fixture(scope="module")
def client(env):
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    with SessionLocal() as db:
        db.execute(text(
            "TRUNCATE TABLE users, organizations, teams, brands, publishing_connections "
            "RESTART IDENTITY CASCADE"
        ))
        db.commit()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def register(client: TestClient, env, name: str):
    email = f"p4m12-{uuid.uuid4().hex}@example.com"
    resp = client.post("/api/v1/auth/register", json={
        "username": email.split("@")[0],
        "email": email,
        "password": "Test123456!",
        "full_name": name,
        "org_name": f"P4-M12 {name} Org",
    })
    assert_status(resp, 200)
    token = resp.json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=auth)
    assert_status(me, 200)
    user_id = uuid.UUID(me.json()["user"]["id"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    env["orgs"][token] = org_id
    return auth, str(user_id)


def create_brand(client: TestClient, env, auth: dict, name: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m12-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_asset(db, brand_id: uuid.UUID, *, title: str = "M12 内容"):
    asset = ContentAsset(
        brand_id=brand_id,
        title=title,
        content_type="article",
        target_audience="增长负责人",
        target_question="搜索表现如何？",
        keywords=["SEO"],
        outline=["背景"],
        body="正文",
        status="approved",
        current_version=1,
        generation_meta={},
        fact_check_report={},
        quality_scores={"total": 90},
    )
    db.add(asset)
    db.flush()
    version = ContentVersion(
        asset_id=asset.id,
        version=1,
        title=title,
        body="正文",
        outline=["背景"],
        status="approved",
        fact_check_report={},
        quality_scores={"total": 90},
        created_by="p4m12-test",
    )
    db.add(version)
    db.flush()
    ref = SimpleNamespace(id=asset.id, brand_id=asset.brand_id, title=title, current_version=1)
    version_ref = SimpleNamespace(id=version.id, version=1)
    db.commit()
    db.expunge(asset)
    db.expunge(version)
    return ref, version_ref


def make_user_context(user_id: str, brand_id: uuid.UUID) -> AuthContext:
    return AuthContext(
        auth_type="jwt",
        user_id=uuid.UUID(user_id),
        brand_ids={brand_id},
        permission_codes={"content.view", "content.edit", "content.publish"},
        role_code="org_admin",
    )


def _enable_oauth(monkeypatch):
    monkeypatch.setattr(settings, "google_oauth_client_id", "test-client-id")
    monkeypatch.setattr(settings, "google_oauth_client_secret", "test-client-secret")
    monkeypatch.setattr(settings, "google_oauth_redirect_uri", "https://app.example.com/callback")


def _mock_token_exchange(monkeypatch):
    def _post(url, payload, headers):
        return {
            "access_token": "ya29.test-access-token",
            "refresh_token": "1//test-refresh-token",
            "token_type": "Bearer",
            "scope": "https://www.googleapis.com/auth/webmasters.readonly",
            "expires_in": 3600,
        }
    monkeypatch.setattr(google_oauth, "post_json", _post)


def connect_provider(
    client: TestClient,
    auth: dict,
    brand_id: uuid.UUID,
    *,
    provider: str = "google_search_console",
    property_id: str = "https://example.com/",
    monkeypatch=None,
) -> uuid.UUID:
    resp = client.post("/api/v1/analytics/connections", headers=auth, json={
        "brand_id": str(brand_id),
        "provider": provider,
        "property_id": property_id,
        "property_name": "测试属性",
    })
    assert_status(resp, 201)
    connection_id = resp.json()["id"]
    authorize = client.post(f"/api/v1/analytics/connections/{connection_id}/authorize", headers=auth)
    assert_status(authorize, 200)
    state = parse_qs(urlsplit(authorize.json()["authorize_url"]).query)["state"][0]
    callback = client.post(
        f"/api/v1/analytics/connections/{connection_id}/oauth-callback",
        headers=auth,
        json={"state": state, "code": "test-authorization-code"},
    )
    assert_status(callback, 200)
    assert callback.json()["connection_status"] == "connected"
    return uuid.UUID(connection_id)


def _gsc_mock(rows_by_dims: dict):
    def _post(url, payload, headers):
        dims = tuple(payload.get("dimensions") or [])
        rows = rows_by_dims.get(dims, [])
        start_row = int(payload.get("startRow") or 0)
        return {"rows": rows[start_row:start_row + int(payload.get("rowLimit") or 0)]}
    return _post


def _gsc_rows(*, include_unmatched: bool = True):
    day = DATA_DATE.isoformat()
    page_a = "https://example.com/blog/a/?utm_source=newsletter"
    data = {
        ("date", "search_type"): [
            {"keys": [day, "web"], "clicks": 10, "impressions": 100, "ctr": 0.1, "position": 4.5},
        ],
        ("date", "query"): [
            {"keys": [day, "geo 优化"], "clicks": 6, "impressions": 60, "ctr": 0.1, "position": 4.0},
            {"keys": [day, "brand ai"], "clicks": 4, "impressions": 40, "ctr": 0.1, "position": 5.0},
        ],
        ("date", "page"): [
            {"keys": [day, page_a], "clicks": 8, "impressions": 80, "ctr": 0.1, "position": 3.0},
        ],
        ("date", "device"): [
            {"keys": [day, "MOBILE"], "clicks": 4, "impressions": 40, "ctr": 0.1, "position": 6.0},
        ],
        ("date", "country"): [
            {"keys": [day, "chn"], "clicks": 7, "impressions": 70, "ctr": 0.1, "position": 5.0},
        ],
    }
    if include_unmatched:
        data[("date", "page")].append(
            {"keys": [day, "https://example.com/other"], "clicks": 2, "impressions": 20, "ctr": 0.1, "position": 9.0}
        )
    return data


def _ga_mock(rows_by_dims: dict):
    def _post(url, payload, headers):
        dims = tuple(item["name"] for item in payload.get("dimensions") or [])
        rows = rows_by_dims.get(dims, [])
        offset = int(payload.get("offset") or 0)
        return {"rows": rows[offset:offset + int(payload.get("limit") or 0)]}
    return _post


def _ga_rows(*, include_unmatched: bool = False):
    day = DATA_DATE.strftime("%Y%m%d")
    values = lambda v: [{"value": str(item)} for item in v]  # noqa: E731
    data = {
        ("date",): [
            {"dimensionValues": values([day]), "metricValues": values([30, 20, 10, 15, 0.5, 1, 60, 120])},
        ],
        ("date", "pagePath"): [
            {"dimensionValues": values([day, "/blog/a"]), "metricValues": values([20, 15, 8, 10, 0.5, 1, 40, 80])},
        ],
        ("date", "sessionSource", "sessionMedium"): [
            {"dimensionValues": values([day, "google", "organic"]), "metricValues": values([10, 8, 4, 5, 0.5, 0, 20, 40])},
        ],
        ("date", "deviceCategory"): [
            {"dimensionValues": values([day, "desktop"]), "metricValues": values([18, 12, 6, 9, 0.5, 1, 30, 70])},
        ],
        ("date", "country"): [
            {"dimensionValues": values([day, "China"]), "metricValues": values([25, 18, 9, 12, 0.5, 1, 50, 100])},
        ],
    }
    if include_unmatched:
        data[("date", "pagePath")].append(
            {"dimensionValues": values([day, "/other"]), "metricValues": values([5, 4, 2, 2, 0.4, 0, 10, 15])}
        )
    return data


def create_sync_job(user_id: str, brand_id: uuid.UUID, connection_id: uuid.UUID, **kwargs) -> uuid.UUID:
    ctx = make_user_context(user_id, brand_id)
    with SessionLocal() as db:
        job = service.create_sync_job(db, ctx, connection_id, **kwargs)
        db.commit()
        return job.id


def test_connection_create_validation_and_status(client: TestClient, env):
    auth, _ = register(client, env, "连接校验")
    brand = create_brand(client, env, auth, "连接品牌")

    gsc = client.post("/api/v1/analytics/connections", headers=auth, json={
        "brand_id": str(brand), "provider": "google_search_console",
        "property_id": "https://example.com/", "property_name": "官网",
    })
    assert_status(gsc, 201)
    assert gsc.json()["connection_status"] == "pending_authorization"
    assert gsc.json()["credential_configured"] is False

    ga = client.post("/api/v1/analytics/connections", headers=auth, json={
        "brand_id": str(brand), "provider": "google_analytics_4",
        "property_id": "123456789", "property_name": "GA4",
    })
    assert_status(ga, 201)

    duplicate = client.post("/api/v1/analytics/connections", headers=auth, json={
        "brand_id": str(brand), "provider": "google_search_console",
        "property_id": "https://example.com/", "property_name": "重复",
    })
    assert_status(duplicate, 409)

    bad_property = client.post("/api/v1/analytics/connections", headers=auth, json={
        "brand_id": str(brand), "provider": "google_analytics_4",
        "property_id": "not-a-number", "property_name": "错误",
    })
    assert_status(bad_property, 422)

    bad_provider = client.post("/api/v1/analytics/connections", headers=auth, json={
        "brand_id": str(brand), "provider": "bing_webmaster",
        "property_id": "x", "property_name": "不支持",
    })
    assert bad_provider.status_code == 422

    # 未配置 OAuth 时必须明确报"未配置"，且连接仍处于待授权
    authorize = client.post(f"/api/v1/analytics/connections/{gsc.json()['id']}/authorize", headers=auth)
    assert_status(authorize, 503)
    assert authorize.json()["code"] == "OAUTH_NOT_CONFIGURED"
    detail = client.get(f"/api/v1/analytics/connections/{gsc.json()['id']}", headers=auth)
    assert_status(detail, 200)
    assert detail.json()["connection_status"] == "pending_authorization"

    listing = client.get("/api/v1/analytics/connections", headers=auth, params={"brand_id": str(brand)})
    assert_status(listing, 200)
    assert {item["provider"] for item in listing.json()} == {"google_search_console", "google_analytics_4"}

    renamed = client.patch(f"/api/v1/analytics/connections/{ga.json()['id']}", headers=auth, json={
        "property_name": "GA4 主属性",
    })
    assert_status(renamed, 200)
    assert renamed.json()["property_name"] == "GA4 主属性"


def test_oauth_state_anti_forgery_and_replay(client: TestClient, env, monkeypatch):
    auth, _ = register(client, env, "OAuth")
    brand = create_brand(client, env, auth, "OAuth 品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)

    created = client.post("/api/v1/analytics/connections", headers=auth, json={
        "brand_id": str(brand), "provider": "google_search_console",
        "property_id": "https://example.com/", "property_name": "官网",
    })
    connection_id = created.json()["id"]
    authorize = client.post(f"/api/v1/analytics/connections/{connection_id}/authorize", headers=auth)
    assert_status(authorize, 200)
    url = authorize.json()["authorize_url"]
    assert "client_secret" not in url
    state = parse_qs(urlsplit(url).query)["state"][0]

    forged = client.post(
        f"/api/v1/analytics/connections/{connection_id}/oauth-callback",
        headers=auth,
        json={"state": "forged-state", "code": "code"},
    )
    assert_status(forged, 400)
    assert forged.json()["code"] == "OAUTH_STATE_INVALID"

    ok = client.post(
        f"/api/v1/analytics/connections/{connection_id}/oauth-callback",
        headers=auth,
        json={"state": state, "code": "code"},
    )
    assert_status(ok, 200)

    replay = client.post(
        f"/api/v1/analytics/connections/{connection_id}/oauth-callback",
        headers=auth,
        json={"state": state, "code": "code"},
    )
    assert_status(replay, 400)
    assert replay.json()["code"] in {"OAUTH_STATE_MISSING", "OAUTH_STATE_INVALID"}


def test_credentials_encrypted_and_never_returned(client: TestClient, env, monkeypatch):
    auth, _ = register(client, env, "凭证")
    brand = create_brand(client, env, auth, "凭证品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth, brand, monkeypatch=monkeypatch)

    with SessionLocal() as db:
        row = db.get(AnalyticsConnection, connection_id)
        assert row is not None
        assert row.encrypted_credentials and row.encrypted_credentials.startswith("aes256gcm.")
        assert "test-refresh-token" not in row.encrypted_credentials
        assert "test-access-token" not in row.encrypted_credentials
        credentials = json.loads(decrypt_secret(row.encrypted_credentials))
        assert credentials["refresh_token"] == "1//test-refresh-token"

    detail = client.get(f"/api/v1/analytics/connections/{connection_id}", headers=auth)
    body = detail.text
    assert "test-access-token" not in body
    assert "test-refresh-token" not in body
    assert "encrypted_credentials" not in body
    assert detail.json()["credential_configured"] is True

    disconnected = client.post(f"/api/v1/analytics/connections/{connection_id}/disconnect", headers=auth)
    assert_status(disconnected, 200)
    assert disconnected.json()["connection_status"] == "disconnected"
    assert disconnected.json()["credential_configured"] is False
    with SessionLocal() as db:
        row = db.get(AnalyticsConnection, connection_id)
        assert row.encrypted_credentials is None


def test_cross_brand_connection_denied(client: TestClient, env, monkeypatch):
    auth_a, _ = register(client, env, "隔离A")
    auth_b, _ = register(client, env, "隔离B")
    brand_a = create_brand(client, env, auth_a, "隔离品牌A")
    brand_b = create_brand(client, env, auth_b, "隔离品牌B")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth_a, brand_a, monkeypatch=monkeypatch)

    assert_status(client.get(f"/api/v1/analytics/connections/{connection_id}", headers=auth_b), 404)
    assert_status(
        client.get("/api/v1/analytics/connections", headers=auth_b, params={"brand_id": str(brand_a)}), 403
    )
    assert_status(
        client.get("/api/v1/analytics/search-performance", headers=auth_b, params={"brand_id": str(brand_a)}), 403
    )
    own = client.get("/api/v1/analytics/connections", headers=auth_b, params={"brand_id": str(brand_b)})
    assert_status(own, 200)
    assert own.json() == []


def test_search_console_sync_idempotent_and_real_totals(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "搜索同步")
    brand = create_brand(client, env, auth, "搜索品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth, brand, monkeypatch=monkeypatch)
    monkeypatch.setattr(search_console, "post_json", _gsc_mock(_gsc_rows()))

    job_id = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
    result = service.run_sync_job(job_id)
    assert result["status"] == "succeeded"

    with SessionLocal() as db:
        total_rows = db.scalar(
            select(func.count()).select_from(SearchPerformanceDaily)
            .where(SearchPerformanceDaily.brand_id == brand)
        )
        job = db.get(AnalyticsSyncJob, job_id)
        assert job.sync_status == "succeeded"
        assert job.rows_written == total_rows
        assert job.rows_received >= total_rows // 2

    # 重复同步不累加
    job2 = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
    assert service.run_sync_job(job2)["status"] == "succeeded"
    with SessionLocal() as db:
        again = db.scalar(
            select(func.count()).select_from(SearchPerformanceDaily)
            .where(SearchPerformanceDaily.brand_id == brand)
        )
        assert again == total_rows
        summed = db.scalar(
            select(func.sum(SearchPerformanceDaily.clicks))
            .where(SearchPerformanceDaily.brand_id == brand)
            .where(SearchPerformanceDaily.query == "", SearchPerformanceDaily.page == "",
                   SearchPerformanceDaily.device == "", SearchPerformanceDaily.country == "")
        )
        assert int(summed or 0) == 10

    overview = client.get("/api/v1/analytics/search-performance", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
    })
    assert_status(overview, 200)
    payload = overview.json()
    assert payload["data_state"] == "ok"
    assert payload["totals"]["clicks"] == 10
    assert payload["totals"]["impressions"] == 100
    assert payload["totals"]["ctr"] == pytest.approx(0.1)
    assert payload["totals"]["average_position"] == pytest.approx(4.5)

    by_query = client.get("/api/v1/analytics/search-performance", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
        "group_by": "query",
    })
    assert_status(by_query, 200)
    queries = {item["query"]: item for item in by_query.json()["items"]}
    assert set(queries) == {"geo 优化", "brand ai"}
    assert queries["geo 优化"]["clicks"] == 6

    by_device = client.get("/api/v1/analytics/search-performance", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
        "group_by": "device", "device": "MOBILE",
    })
    assert_status(by_device, 200)
    assert by_device.json()["items"][0]["device"] == "MOBILE"

    trend = client.get("/api/v1/analytics/search-performance", headers=auth, params={
        "brand_id": str(brand), "start": (DATA_DATE - timedelta(days=2)).isoformat(),
        "end": DATA_DATE.isoformat(), "group_by": "date",
    })
    assert_status(trend, 200)
    assert [item["date"] for item in trend.json()["items"]] == [DATA_DATE.isoformat()]

    jobs = client.get(f"/api/v1/analytics/connections/{connection_id}/sync-jobs", headers=auth)
    assert_status(jobs, 200)
    assert all(item["sync_status"] == "succeeded" for item in jobs.json())


def test_ga4_sync_and_metric_caliber(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "GA4")
    brand = create_brand(client, env, auth, "GA4 品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(
        client, auth, brand, provider="google_analytics_4", property_id="123456789",
        monkeypatch=monkeypatch,
    )
    monkeypatch.setattr(ga4, "post_json", _ga_mock(_ga_rows()))

    job_id = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
    assert service.run_sync_job(job_id)["status"] == "succeeded"

    resp = client.get("/api/v1/analytics/web-analytics", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
    })
    assert_status(resp, 200)
    data = resp.json()
    assert data["data_state"] == "ok"
    assert data["totals"]["sessions"] == 30
    assert data["totals"]["total_users"] == 20
    assert data["totals"]["new_users"] == 10
    assert data["totals"]["engaged_sessions"] == 15
    assert data["totals"]["engagement_rate"] == pytest.approx(0.5)
    assert data["totals"]["conversions"] == pytest.approx(1.0)
    assert data["totals"]["page_views"] == 120
    assert "不代表真实业务转化" in data["conversions_note"]

    by_page = client.get("/api/v1/analytics/web-analytics", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
        "group_by": "page",
    })
    assert_status(by_page, 200)
    assert by_page.json()["items"][0]["page"] == "/blog/a"
    assert by_page.json()["items"][0]["sessions"] == 20


def test_search_console_pagination(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "分页")
    brand = create_brand(client, env, auth, "分页品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth, brand, monkeypatch=monkeypatch)

    day = DATA_DATE.isoformat()
    page_rows = [
        {"keys": [day, f"https://example.com/p{i}"], "clicks": i, "impressions": 10, "ctr": 0.1, "position": 3}
        for i in range(3)
    ]
    calls: list[tuple[str, ...]] = []

    def _post(url, payload, headers):
        dims = tuple(payload.get("dimensions") or [])
        calls.append(dims)
        if dims != ("date", "page"):
            return {"rows": []}
        start_row = int(payload.get("startRow") or 0)
        return {"rows": page_rows[start_row:start_row + 2]}

    monkeypatch.setattr(search_console, "ROW_LIMIT", 2)
    monkeypatch.setattr(search_console, "post_json", _post)

    job_id = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
    assert service.run_sync_job(job_id)["status"] == "succeeded"
    page_calls = [item for item in calls if item == ("date", "page")]
    assert len(page_calls) == 2
    with SessionLocal() as db:
        stored = db.scalar(
            select(func.count()).select_from(SearchPerformanceDaily)
            .where(SearchPerformanceDaily.brand_id == brand, SearchPerformanceDaily.page != "")
        )
        assert stored == 3


def test_rate_limit_retry_then_success(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "限流")
    brand = create_brand(client, env, auth, "限流品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth, brand, monkeypatch=monkeypatch)

    state = {"count": 0}
    good = _gsc_mock(_gsc_rows())

    def _post(url, payload, headers):
        state["count"] += 1
        if state["count"] == 1:
            raise RateLimitedError(retry_after_seconds=0)
        return good(url, payload, headers)

    monkeypatch.setattr(search_console, "post_json", _post)
    monkeypatch.setattr(service.time, "sleep", lambda _seconds: None)

    job_id = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
    result = service.run_sync_job(job_id)
    assert result["status"] == "succeeded"
    with SessionLocal() as db:
        job = db.get(AnalyticsSyncJob, job_id)
        assert job.retry_count == 1
        assert job.sync_status == "succeeded"


def test_sync_failure_is_not_marked_success(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "失败")
    brand = create_brand(client, env, auth, "失败品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth, brand, monkeypatch=monkeypatch)

    def _post(url, payload, headers):
        raise ProviderTimeoutError()

    monkeypatch.setattr(search_console, "post_json", _post)
    monkeypatch.setattr(service.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(settings, "analytics_sync_max_attempts", 3)

    calls = {"count": 0}

    def _counting(url, payload, headers):
        calls["count"] += 1
        raise ProviderTimeoutError()

    monkeypatch.setattr(search_console, "post_json", _counting)

    job_id = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
    result = service.run_sync_job(job_id)
    assert result["status"] == "failed"
    assert calls["count"] == 3  # 受控重试上限，不无限重试
    with SessionLocal() as db:
        job = db.get(AnalyticsSyncJob, job_id)
        assert job.sync_status == "failed"
        assert job.error_code == "PROVIDER_TIMEOUT"
        assert job.retry_count == 2
        assert job.completed_at is not None


def test_recent_window_backfill_corrects_without_duplication(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "回补")
    brand = create_brand(client, env, auth, "回补品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth, brand, monkeypatch=monkeypatch)

    first = _gsc_mock(_gsc_rows())
    monkeypatch.setattr(search_console, "post_json", first)
    job1 = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
    assert service.run_sync_job(job1)["status"] == "succeeded"

    # 回补窗口：同一日期数据被 Google 修正（clicks 从 10 变 12），应更新而不是新增
    day = DATA_DATE.isoformat()
    corrected = {
        ("date", "search_type"): [
            {"keys": [day, "web"], "clicks": 12, "impressions": 100, "ctr": 0.12, "position": 4.5},
        ],
    }
    monkeypatch.setattr(search_console, "post_json", _gsc_mock(corrected))
    job2 = create_sync_job(
        user_id, brand, connection_id,
        date_from=DATA_DATE - timedelta(days=1), date_to=DATA_DATE,
    )
    assert service.run_sync_job(job2)["status"] == "succeeded"

    resp = client.get("/api/v1/analytics/search-performance", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
    })
    assert_status(resp, 200)
    assert resp.json()["totals"]["clicks"] == 12
    with SessionLocal() as db:
        total = db.scalar(
            select(func.count()).select_from(SearchPerformanceDaily)
            .where(SearchPerformanceDaily.brand_id == brand)
        )
        assert total == 7  # 5 个粒度层共 7 行，回补只更新不新增


def test_worker_identity_and_brand_context(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "Worker")
    brand = create_brand(client, env, auth, "Worker 品牌")
    other_brand = create_brand(client, env, auth, "Worker 其它品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth, brand, monkeypatch=monkeypatch)
    monkeypatch.setattr(search_console, "post_json", _gsc_mock(_gsc_rows()))

    job_id = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
    # 篡改品牌：任务参数声明的品牌与数据库记录不一致 → 拒绝执行
    forged = _build_job_params(job_id, other_brand, None, "system", "test_worker")
    result = asyncio.run(sync_analytics_connection({}, forged))
    assert result["status"] == "rejected"
    with SessionLocal() as db:
        job = db.get(AnalyticsSyncJob, job_id)
        assert job.sync_status == "queued"

    # 正常签名任务可执行
    legit = _build_job_params(job_id, brand, None, "system", "test_worker")
    ok = asyncio.run(sync_analytics_connection({}, legit))
    assert ok["status"] == "succeeded"


def test_credential_expiry_marks_connection_error(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "过期")
    brand = create_brand(client, env, auth, "过期品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth, brand, monkeypatch=monkeypatch)

    from app.security.credential_crypto import encrypt_secret
    with SessionLocal() as db:
        row = db.get(AnalyticsConnection, connection_id)
        credentials = json.loads(decrypt_secret(row.encrypted_credentials))
        credentials["access_token"] = "expired-token"
        credentials["expires_at"] = 1
        credentials["refresh_token"] = ""
        row.encrypted_credentials = encrypt_secret(json.dumps(credentials))
        db.commit()

    monkeypatch.setattr(search_console, "post_json", _gsc_mock(_gsc_rows()))
    job_id = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
    assert service.run_sync_job(job_id)["status"] == "failed"
    with SessionLocal() as db:
        job = db.get(AnalyticsSyncJob, job_id)
        assert job.error_code == "CREDENTIALS_EXPIRED"
        row = db.get(AnalyticsConnection, connection_id)
        assert row.connection_status == "error"
        assert row.last_error and "CREDENTIALS_EXPIRED" in row.last_error


def test_url_normalization_rules():
    base = "https://example.com/blog/a"
    assert normalize_url("https://example.com/blog/a/") == base
    assert normalize_url("http://example.com/blog/a") == base
    assert normalize_url("https://example.com/blog/a?utm_source=x&utm_medium=y") == base
    assert normalize_url("https://EXAMPLE.com:443/blog/a#section") == base
    assert normalize_url("https://example.com/blog/a?b=2&a=1") == "https://example.com/blog/a?a=1&b=2"
    assert normalize_url("https://example.com/blog/a?gclid=abc") == base
    with pytest.raises(InvalidUrlError):
        normalize_url("javascript:alert(1)")
    with pytest.raises(InvalidUrlError):
        normalize_url("data:text/html;base64,AAAA")
    with pytest.raises(InvalidUrlError):
        normalize_url("ftp://example.com/a")


def test_page_mapping_crud_and_cross_brand(client: TestClient, env):
    auth, _ = register(client, env, "页面关联")
    brand = create_brand(client, env, auth, "关联品牌")
    other_brand = create_brand(client, env, auth, "关联其它品牌")
    with SessionLocal() as db:
        asset, version = make_asset(db, brand)
        other_asset, other_version = make_asset(db, other_brand, title="其它品牌内容")

    created = client.post("/api/v1/analytics/page-mappings", headers=auth, json={
        "brand_id": str(brand),
        "content_asset_id": str(asset.id),
        "content_version_id": str(version.id),
        "url": "https://example.com/blog/a/?utm_source=newsletter",
    })
    assert_status(created, 201)
    mapping = created.json()
    assert mapping["normalized_url"] == "https://example.com/blog/a"
    assert mapping["content_version_id"] == str(version.id)
    assert mapping["match_source"] == "manual"

    duplicate = client.post("/api/v1/analytics/page-mappings", headers=auth, json={
        "brand_id": str(brand), "content_asset_id": str(asset.id),
        "url": "https://example.com/blog/a",
    })
    assert_status(duplicate, 409)

    invalid = client.post("/api/v1/analytics/page-mappings", headers=auth, json={
        "brand_id": str(brand), "content_asset_id": str(asset.id), "url": "javascript:alert(1)",
    })
    assert_status(invalid, 422)

    cross = client.post("/api/v1/analytics/page-mappings", headers=auth, json={
        "brand_id": str(brand), "content_asset_id": str(other_asset.id),
        "url": "https://example.com/cross",
    })
    assert_status(cross, 409)

    wrong_version = client.post("/api/v1/analytics/page-mappings", headers=auth, json={
        "brand_id": str(brand), "content_asset_id": str(asset.id),
        "content_version_id": str(other_version.id), "url": "https://example.com/wrong-version",
    })
    assert_status(wrong_version, 422)

    patched = client.patch(f"/api/v1/analytics/page-mappings/{mapping['id']}", headers=auth, json={
        "note": "人工确认", "match_status": "confirmed",
    })
    assert_status(patched, 200)
    assert patched.json()["note"] == "人工确认"

    listing = client.get("/api/v1/analytics/page-mappings", headers=auth, params={"brand_id": str(brand)})
    assert_status(listing, 200)
    assert len(listing.json()) == 1

    deleted = client.delete(f"/api/v1/analytics/page-mappings/{mapping['id']}", headers=auth)
    assert_status(deleted, 204)
    assert client.get("/api/v1/analytics/page-mappings", headers=auth,
                      params={"brand_id": str(brand)}).json() == []


def test_publishing_record_mapping_and_asset_scoping(client: TestClient, env):
    auth, _ = register(client, env, "发布关联")
    brand = create_brand(client, env, auth, "发布品牌")
    with SessionLocal() as db:
        asset, version = make_asset(db, brand, title="已发布内容")
        record = PublishingRecord(
            brand_id=brand,
            content_asset_id=asset.id,
            content_version_id=version.id,
            platform="wordpress",
            publish_mode="publish",
            external_url="https://example.com/blog/published/",
            publish_status="published",
            idempotency_key=f"p4m12-{uuid.uuid4().hex}",
            created_by="p4m12-test",
        )
        db.add(record)
        db.commit()
        record_id = record.id

    result = client.post("/api/v1/analytics/page-mappings/sync", headers=auth,
                         params={"brand_id": str(brand)})
    assert_status(result, 200)
    assert result.json()["created"] == 1

    mappings = client.get("/api/v1/analytics/page-mappings", headers=auth,
                          params={"brand_id": str(brand)}).json()
    assert len(mappings) == 1
    assert mappings[0]["match_source"] == "publishing_record"
    assert mappings[0]["publishing_record_id"] == str(record_id)
    assert mappings[0]["normalized_url"] == "https://example.com/blog/published"

    again = client.post("/api/v1/analytics/page-mappings/sync", headers=auth,
                        params={"brand_id": str(brand)})
    assert again.json()["created"] == 0  # 幂等


def test_pages_and_content_performance(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "页面表现")
    brand = create_brand(client, env, auth, "页面品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    gsc_conn = connect_provider(client, auth, brand, monkeypatch=monkeypatch)
    ga_conn = connect_provider(
        client, auth, brand, provider="google_analytics_4",
        property_id="987654321", monkeypatch=monkeypatch,
    )
    monkeypatch.setattr(search_console, "post_json", _gsc_mock(_gsc_rows()))
    monkeypatch.setattr(ga4, "post_json", _ga_mock(_ga_rows(include_unmatched=True)))

    with SessionLocal() as db:
        asset, version = make_asset(db, brand, title="页面表现内容")
    created = client.post("/api/v1/analytics/page-mappings", headers=auth, json={
        "brand_id": str(brand), "content_asset_id": str(asset.id),
        "content_version_id": str(version.id), "url": "https://example.com/blog/a/",
    })
    assert_status(created, 201)

    for connection_id in (gsc_conn, ga_conn):
        job = create_sync_job(user_id, brand, connection_id, date_from=DATA_DATE, date_to=DATA_DATE)
        assert service.run_sync_job(job)["status"] == "succeeded"

    pages = client.get("/api/v1/analytics/pages", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
    })
    assert_status(pages, 200)
    payload = pages.json()
    matched = [item for item in payload["items"] if item["match_status"] == "confirmed"]
    assert len(matched) == 1
    assert matched[0]["search"]["clicks"] == 8
    assert matched[0]["web"]["sessions"] == 20
    assert payload["summary"]["unmatched_count"] >= 1

    content = client.get("/api/v1/analytics/content-performance", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
    })
    assert_status(content, 200)
    body = content.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["clicks"] == 8
    assert body["items"][0]["sessions"] == 20
    assert body["unmatched_page_count"] >= 1
    assert body["items"][0]["asset_title"] == "页面表现内容"


def test_missing_data_is_not_reported_as_zero(client: TestClient, env, monkeypatch):
    auth, _ = register(client, env, "缺失")
    brand = create_brand(client, env, auth, "缺失品牌")

    not_connected = client.get("/api/v1/analytics/search-performance", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
    })
    assert_status(not_connected, 200)
    assert not_connected.json()["data_state"] == "not_connected"
    assert not_connected.json()["totals"]["clicks"] is None

    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connect_provider(client, auth, brand, monkeypatch=monkeypatch)

    connected_but_empty = client.get("/api/v1/analytics/search-performance", headers=auth, params={
        "brand_id": str(brand), "start": DATA_DATE.isoformat(), "end": DATA_DATE.isoformat(),
    })
    assert_status(connected_but_empty, 200)
    assert connected_but_empty.json()["data_state"] == "no_data"
    assert connected_but_empty.json()["totals"]["clicks"] is None


def test_campaign_search_performance_linkage(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "活动联动")
    brand = create_brand(client, env, auth, "活动品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    gsc_conn = connect_provider(client, auth, brand, monkeypatch=monkeypatch)
    monkeypatch.setattr(search_console, "post_json", _gsc_mock(_gsc_rows()))

    with SessionLocal() as db:
        asset, version = make_asset(db, brand, title="活动内容")

    campaign = client.post("/api/v1/campaigns", headers=auth, json={
        "brand_id": str(brand),
        "name": "搜索增长活动",
        "campaign_type": "seo_geo_growth",
        "start_at": (datetime.now(timezone.utc) - timedelta(days=10)).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=10)).isoformat(),
        "status": "planned",
    })
    assert_status(campaign, 201)
    campaign_id = campaign.json()["id"]

    # 未关联页面时：诚实标记为"没有已确认的页面关联"，且不伪造 0
    overview_before = client.get(f"/api/v1/campaigns/{campaign_id}/overview", headers=auth)
    assert_status(overview_before, 200)
    before = overview_before.json()["search_performance"]
    assert before["data_state"] in {"no_data", "not_connected"}
    assert before["clicks"] is None

    assert_status(client.post(f"/api/v1/campaigns/{campaign_id}/contents", headers=auth, json={
        "content_asset_id": str(asset.id),
        "content_version_id": str(version.id),
        "content_role": "primary",
        "status": "planned",
    }), 201)
    assert_status(client.post("/api/v1/analytics/page-mappings", headers=auth, json={
        "brand_id": str(brand), "content_asset_id": str(asset.id),
        "content_version_id": str(version.id), "url": "https://example.com/blog/a",
    }), 201)

    job = create_sync_job(user_id, brand, gsc_conn, date_from=DATA_DATE, date_to=DATA_DATE)
    assert service.run_sync_job(job)["status"] == "succeeded"

    overview = client.get(f"/api/v1/campaigns/{campaign_id}/overview", headers=auth)
    assert_status(overview, 200)
    search = overview.json()["search_performance"]
    assert search["data_state"] == "ok"
    assert search["clicks"] == 8
    assert search["impressions"] == 80
    assert search["ctr"] == pytest.approx(0.1)
    assert search["matched_url_count"] == 1
    # /other 未匹配，单独计数，不并入活动
    assert search["unmatched_page_count"] == 1

    detail = client.get(f"/api/v1/campaigns/{campaign_id}", headers=auth)
    assert_status(detail, 200)
    assert detail.json()["overview"]["search_performance"]["clicks"] == 8


def test_permission_denied_for_connection_management(client: TestClient, env):
    auth, user_id = register(client, env, "只读")
    brand = create_brand(client, env, auth, "只读品牌")
    with SessionLocal() as db:
        for model in (TeamMember, UserOrgMember):
            member = db.query(model).filter(model.user_id == uuid.UUID(user_id)).first()
            assert member is not None
            member.role_code = "viewer"
        db.commit()

    denied = client.post("/api/v1/analytics/connections", headers=auth, json={
        "brand_id": str(brand), "provider": "google_search_console",
        "property_id": "https://example.com/", "property_name": "官网",
    })
    assert_status(denied, 403)
    assert_status(client.get("/api/v1/analytics/search-performance", headers=auth,
                             params={"brand_id": str(brand)}), 403)


def test_sync_range_guards(client: TestClient, env, monkeypatch):
    auth, user_id = register(client, env, "范围")
    brand = create_brand(client, env, auth, "范围品牌")
    _enable_oauth(monkeypatch)
    _mock_token_exchange(monkeypatch)
    connection_id = connect_provider(client, auth, brand, monkeypatch=monkeypatch)
    ctx = make_user_context(user_id, brand)

    future = datetime.now(timezone.utc).date() + timedelta(days=2)
    with SessionLocal() as db:
        with pytest.raises(service.ApiException) as exc_info:
            service.create_sync_job(db, ctx, connection_id, date_from=future, date_to=future)
    assert exc_info.value.code == "FUTURE_RANGE"

    with SessionLocal() as db:
        with pytest.raises(service.ApiException) as exc_info:
            service.create_sync_job(
                db, ctx, connection_id,
                date_from=DATA_DATE - timedelta(days=600), date_to=DATA_DATE,
            )
    assert exc_info.value.code == "RANGE_TOO_LARGE"

    # 未授权连接不允许同步
    created = client.post("/api/v1/analytics/connections", headers=auth, json={
        "brand_id": str(brand), "provider": "google_analytics_4",
        "property_id": "555555555", "property_name": "未授权",
    })
    with SessionLocal() as db:
        with pytest.raises(service.ApiException) as exc_info:
            service.create_sync_job(db, ctx, uuid.UUID(created.json()["id"]),
                                    date_from=DATA_DATE, date_to=DATA_DATE)
    assert exc_info.value.code == "CONNECTION_NOT_READY"


def test_existing_modules_regression(client: TestClient, env, monkeypatch):
    """P4-M07~M11 核心链路回归：发布连接、内容日历、活动工作台仍可用。"""
    auth, _ = register(client, env, "回归")
    brand = create_brand(client, env, auth, "回归品牌")
    with SessionLocal() as db:
        asset, version = make_asset(db, brand, title="回归内容")

    publishable = client.get("/api/v1/publishing/content/publishable", headers=auth,
                             params={"brand_id": str(brand)})
    assert_status(publishable, 200)

    schedule = client.post("/api/v1/content/calendar", headers=auth, json={
        "content_asset_id": str(asset.id),
        "content_version": 1,
        "platform": "小红书",
        "scheduled_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
        "timezone": "UTC",
        "publish_mode": "manual",
    })
    assert_status(schedule, 200)

    calendar = client.get("/api/v1/content/calendar", headers=auth, params={"brand_id": str(brand)})
    assert_status(calendar, 200)
    assert len(calendar.json()) >= 1

    campaign = client.post("/api/v1/campaigns", headers=auth, json={
        "brand_id": str(brand),
        "name": "回归活动",
        "start_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        "end_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        "status": "planned",
    })
    assert_status(campaign, 201)
    overview = client.get(f"/api/v1/campaigns/{campaign.json()['id']}/overview", headers=auth)
    assert_status(overview, 200)
    # 未连接数据源时活动搜索表现为 not_connected，而不是伪造的 0
    assert overview.json()["search_performance"]["data_state"] == "not_connected"

    variants = client.get(f"/api/v1/content/platform-adaptation/assets/{asset.id}/variants",
                          headers=auth)
    assert_status(variants, 200)
