"""P4-M14 第一方行为追踪与转化归因专项测试。

覆盖：公开 key 有效性、域名白名单、参数与体积校验、限流、event_id 幂等、批量采集、
品牌隔离、未授权拒绝、page_view/会话计算、UTM 采集、四种归因模型、跨会话归因、
内容/活动关联、未匹配保留、转化目标启停与价值 null、重复转化去重、访客数据删除、
保留期清理、同意状态、以及 M11/M12/M13 回归。

所有事件都通过真实的公开采集接口写入数据库，不 mock 业务逻辑。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    AnalyticsPageMapping,
    Brand,
    CampaignTrackingLink,
    ContentAsset,
    ConversionAttribution,
    GrowthCampaign,
    TrackingEvent,
    TrackingProperty,
    TrackingSession,
    TrackingVisitor,
    UserOrgMember,
)
from app.tracking import privacy

TODAY = datetime.now(timezone.utc).date()
NOW = datetime.now(timezone.utc)
SITE = "https://www.example.com"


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
            "TRUNCATE TABLE users, organizations, teams, brands "
            "RESTART IDENTITY CASCADE"
        ))
        db.commit()


@pytest.fixture(autouse=True)
def _reset_ingest_limiter():
    privacy.INGEST_LIMITER.reset()
    yield
    privacy.INGEST_LIMITER.reset()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def register(client: TestClient, env, name: str):
    email = f"p4m14-{uuid.uuid4().hex}@example.com"
    resp = client.post("/api/v1/auth/register", json={
        "username": email.split("@")[0],
        "email": email,
        "password": "Test123456!",
        "full_name": name,
        "org_name": f"P4-M14 {name} Org",
    })
    assert_status(resp, 200)
    token = resp.json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    me = client.get("/api/v1/auth/me", headers=auth)
    user_id = uuid.UUID(me.json()["user"]["id"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    env["orgs"][token] = org_id
    return auth, str(user_id)


def create_brand(env, auth: dict, name: str, website: str | None = None) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m14-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
            website_url=website,
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_property(client: TestClient, auth: dict, brand_id: uuid.UUID, **overrides) -> dict:
    payload = {
        "brand_id": str(brand_id),
        "property_name": overrides.pop("property_name", "官网"),
        "allowed_domains": overrides.pop("allowed_domains", ["example.com"]),
        "configuration": overrides.pop("configuration", {"retention_days": 400}),
    }
    payload.update(overrides)
    resp = client.post("/api/v1/tracking/properties", json=payload, headers=auth)
    assert_status(resp, 200)
    return resp.json()


def post_event(client: TestClient, key: str, **overrides) -> dict:
    payload = {
        "tracking_key": key,
        "event_name": "page_view",
        "visitor_id": "visitor-0001",
        "session_id": "session-0001",
        "page_url": f"{SITE}/pricing",
    }
    payload.update(overrides)
    resp = client.post("/api/v1/tracking/events", json=payload)
    return {"status_code": resp.status_code, "body": resp.json() if resp.content else {}}


def seed_asset(brand_id: uuid.UUID, url: str, title: str = "定价页内容") -> uuid.UUID:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=brand_id,
            title=title,
            content_type="article",
            target_audience="决策者",
            target_question="如何选择方案？",
            keywords=["定价"],
            outline=["方案"],
            body="本文介绍定价方案。",
            status="published",
            current_version=1,
        )
        db.add(asset)
        db.flush()
        db.add(
            AnalyticsPageMapping(
                brand_id=brand_id,
                content_asset_id=asset.id,
                url=url,
                normalized_url=_normalized(url),
                match_source="manual",
                match_status="confirmed",
            )
        )
        db.commit()
        return asset.id


def _normalized(url: str) -> str:
    from app.analytics.url_utils import normalize_url

    return normalize_url(url)


def seed_campaign(brand_id: uuid.UUID, *, campaign="launch", source="google", medium="cpc") -> uuid.UUID:
    with SessionLocal() as db:
        campaign_row = GrowthCampaign(
            brand_id=brand_id,
            name=f"活动 {campaign}",
            campaign_type="launch",
            start_at=NOW - timedelta(days=10),
            end_at=NOW + timedelta(days=10),
            status="running",
        )
        db.add(campaign_row)
        db.flush()
        db.add(
            CampaignTrackingLink(
                campaign_id=campaign_row.id,
                brand_id=brand_id,
                base_url=f"{SITE}/pricing",
                generated_url=f"{SITE}/pricing?utm_source={source}&utm_medium={medium}&utm_campaign={campaign}",
                utm_source=source,
                utm_medium=medium,
                utm_campaign=campaign,
            )
        )
        db.commit()
        return campaign_row.id


def utm(source: str | None = None, medium: str | None = None,
        campaign: str | None = None, content: str | None = None,
        term: str | None = None) -> dict:
    return {"source": source, "medium": medium, "campaign": campaign,
            "content": content, "term": term}


# ============================================================
# 1-3 公开 key、域名白名单、参数校验
# ============================================================

def test_public_key_and_invalid_key_rejected(client: TestClient, env):
    auth, _ = register(client, env, "公开key")
    brand = create_brand(env, auth, "公开key品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]
    assert key.startswith("pk_")

    ok = post_event(client, key)
    assert ok["status_code"] == 200
    assert ok["body"]["accepted"] == 1

    invalid = post_event(client, "pk_not_exists_key")
    assert invalid["status_code"] == 404
    assert invalid["body"]["code"] == "TRACKING_KEY_INVALID"

    # 停用属性后拒绝
    patch_resp = client.patch(
        f"/api/v1/tracking/properties/{prop['id']}",
        json={"tracking_status": "disabled"},
        headers=auth,
    )
    assert_status(patch_resp, 200)
    disabled = post_event(client, key)
    assert disabled["status_code"] == 403
    assert disabled["body"]["code"] == "TRACKING_DISABLED"


def test_domain_whitelist_enforced(client: TestClient, env):
    auth, _ = register(client, env, "域名")
    brand = create_brand(env, auth, "域名品牌")
    # 未配置白名单 → fail-closed（按事件返回真实拒绝原因，不写入任何数据）
    no_domain = make_property(client, auth, brand, allowed_domains=[])
    resp = post_event(client, no_domain["public_tracking_key"])
    assert resp["body"]["rejected"] == 1
    assert resp["body"]["results"][0]["reason"] == "DOMAIN_NOT_CONFIGURED"

    prop = make_property(client, auth, brand, allowed_domains=["example.com"])
    key = prop["public_tracking_key"]

    # 子域允许
    sub = post_event(client, key, page_url="https://shop.example.com/pricing")
    assert sub["status_code"] == 200 and sub["body"]["accepted"] == 1

    # 非白名单域名拒绝
    bad = post_event(client, key, page_url="https://evil.example.org/pricing")
    assert bad["status_code"] == 200
    assert bad["body"]["rejected"] == 1
    assert bad["body"]["results"][0]["reason"] == "DOMAIN_NOT_ALLOWED"

    # Origin 与页面域名不一致时拒绝
    resp = client.post(
        "/api/v1/tracking/events",
        json={
            "tracking_key": key,
            "event_name": "page_view",
            "visitor_id": "visitor-0002",
            "session_id": "session-0002",
            "page_url": f"{SITE}/pricing",
        },
        headers={"Origin": "https://evil.example.org"},
    )
    assert resp.status_code == 200
    assert resp.json()["results"][0]["reason"] == "DOMAIN_NOT_ALLOWED"


def test_event_validation_size_and_sensitive_fields(client: TestClient, env):
    auth, _ = register(client, env, "校验")
    brand = create_brand(env, auth, "校验品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]

    # 敏感字段拒绝（入口即 422，不落库）
    sensitive = post_event(client, key, metadata={"user_password": "x"})
    assert sensitive["status_code"] == 422

    # metadata 嵌套结构拒绝
    nested = post_event(client, key, metadata={"plan": {"tier": "pro"}})
    assert nested["status_code"] == 422

    # metadata 超过 20 个字段
    too_many = post_event(client, key, metadata={f"k{i}": i for i in range(21)})
    assert too_many["status_code"] == 422

    # 事件名含控制字符 → 422
    bad_name = post_event(client, key, event_name="page\nview")
    assert bad_name["status_code"] == 422

    # 非法页面地址 → 采集侧拒绝
    bad_url = post_event(client, key, page_url="javascript:alert(1)")
    assert bad_url["body"]["rejected"] == 1

    # 批量超过 50 条 → 422
    events = [
        {"event_name": "page_view", "visitor_id": "visitor-0001", "session_id": "session-0001",
         "page_url": f"{SITE}/pricing"}
        for _ in range(51)
    ]
    batch = client.post(
        "/api/v1/tracking/events/batch",
        json={"tracking_key": key, "events": events},
    )
    assert batch.status_code == 422


def test_rate_limit_per_client(client: TestClient, env):
    auth, _ = register(client, env, "限流")
    brand = create_brand(env, auth, "限流品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]
    privacy.INGEST_LIMITER.reset()
    with patch.object(privacy, "CLIENT_LIMIT_PER_MINUTE", 2):
        first = post_event(client, key, event_id="evt-rate-1")
        second = post_event(client, key, event_id="evt-rate-2")
        third = post_event(client, key, event_id="evt-rate-3")
    assert first["status_code"] == 200
    assert second["status_code"] == 200
    assert third["status_code"] == 429
    assert third["body"]["code"] == "RATE_LIMITED"


# ============================================================
# 4-6 幂等、批量、页面与会话计算
# ============================================================

def test_event_idempotency_and_batch(client: TestClient, env):
    auth, _ = register(client, env, "幂等")
    brand = create_brand(env, auth, "幂等品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]

    first = post_event(client, key, event_id="evt-fixed-1")
    again = post_event(client, key, event_id="evt-fixed-1")
    assert first["body"]["accepted"] == 1
    assert again["body"]["duplicates"] == 1
    with SessionLocal() as db:
        count = db.scalar(
            select(func.count()).select_from(TrackingEvent).where(
                TrackingEvent.brand_id == brand, TrackingEvent.event_id == "evt-fixed-1"
            )
        )
        assert count == 1
        # 重复上报不重复累计会话事件数
        session = db.scalar(
            select(TrackingSession).where(TrackingSession.brand_id == brand)
        )
        assert session.events_count == 1

    batch = client.post(
        "/api/v1/tracking/events/batch",
        json={
            "tracking_key": key,
            "events": [
                {"event_id": f"evt-batch-{i}", "event_name": "page_view",
                 "visitor_id": "visitor-batch", "session_id": "session-batch",
                 "page_url": f"{SITE}/blog/{i}"}
                for i in range(3)
            ],
        },
    )
    assert_status(batch, 200)
    assert batch.json()["accepted"] == 3


def test_page_view_session_and_utm_capture(client: TestClient, env):
    auth, _ = register(client, env, "会话")
    brand = create_brand(env, auth, "会话品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]

    post_event(client, key, event_name="session_start", event_type="session_start",
               event_id="evt-s1", utm=utm("google", "cpc", "launch"))
    post_event(client, key, event_id="evt-p1", utm=utm("google", "cpc", "launch"))
    post_event(client, key, event_id="evt-p2", page_url=f"{SITE}/blog")

    overview = client.get(
        f"/api/v1/tracking/overview?brand_id={brand}", headers=auth
    )
    assert_status(overview, 200)
    body = overview.json()
    assert body["data_state"] == "ok"
    assert body["metrics"]["page_views"] == 2
    assert body["metrics"]["visitors"] == 1
    assert body["metrics"]["sessions"] == 1
    assert body["utm_sources"][0]["utm_source"] == "google"

    with SessionLocal() as db:
        session = db.scalar(select(TrackingSession).where(TrackingSession.brand_id == brand))
        assert session.page_views == 2
        assert session.events_count == 3
        assert session.utm_medium == "cpc"
        assert session.landing_page.endswith("/pricing")


# ============================================================
# 7-9 归因模型
# ============================================================

def test_attribution_models_first_last_non_direct(client: TestClient, env):
    auth, _ = register(client, env, "归因")
    brand = create_brand(env, auth, "归因品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]
    client.post(
        "/api/v1/tracking/conversion-definitions",
        json={
            "brand_id": str(brand),
            "event_name": "signup",
            "display_name": "注册",
            "conversion_type": "signup",
            "value_configuration": {"mode": "none"},
        },
        headers=auth,
    )

    # 首次触点：google/cpc，跨会话保留
    post_event(client, key, event_name="session_start", event_type="session_start",
               event_id="evt-a1", visitor_id="visitor-attr", session_id="session-a",
               utm=utm("google", "cpc", "launch"))
    # 第二次会话：newsletter 进入并转化
    post_event(client, key, event_id="evt-a2", visitor_id="visitor-attr", session_id="session-b",
               utm=utm("newsletter", "email", "digest"))
    conv = post_event(client, key, event_name="signup", event_type="conversion",
                      event_id="evt-a3", visitor_id="visitor-attr", session_id="session-b",
                      utm=utm("newsletter", "email", "digest"))
    assert conv["body"]["accepted"] == 1
    assert conv["body"]["results"][0]["attribution_rows"] == 4

    with SessionLocal() as db:
        rows = {
            row.attribution_model: row
            for row in db.scalars(
                select(ConversionAttribution).where(ConversionAttribution.brand_id == brand)
            ).all()
        }
    assert set(rows) == {"first_touch", "last_non_direct", "last_touch", "direct"}
    assert (rows["first_touch"].attributed_source, rows["first_touch"].attributed_medium) == ("google", "cpc")
    assert (rows["last_non_direct"].attributed_source, rows["last_non_direct"].attributed_medium) == ("newsletter", "email")
    assert (rows["last_touch"].attributed_source, rows["last_touch"].attributed_medium) == ("newsletter", "email")
    # 最后一次触点为非直接 → direct 模型不归因，但仍保留快照与解释
    assert rows["direct"].attributed_source == ""
    assert rows["direct"].attribution_snapshot["attributed"] is False
    assert rows["first_touch"].attribution_snapshot["resolved_via"] == "visitor_first_touch"

    considered = client.get(
        f"/api/v1/tracking/attribution?brand_id={brand}&model=first_touch", headers=auth
    )
    assert_status(considered, 200)
    data = considered.json()
    assert data["total_conversions"] == 1
    assert data["items"][0]["attributed_source"] == "google"

    # 不同模型只在各自模型内计数，不能相加
    other = client.get(
        f"/api/v1/tracking/attribution?brand_id={brand}&model=direct", headers=auth
    ).json()
    assert other["total_conversions"] == 1
    assert other["unattributed_conversions"] == 1


def test_direct_visit_attribution(client: TestClient, env):
    auth, _ = register(client, env, "直接访问")
    brand = create_brand(env, auth, "直接访问品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]
    client.post(
        "/api/v1/tracking/conversion-definitions",
        json={"brand_id": str(brand), "event_name": "contact", "display_name": "联系",
              "conversion_type": "contact", "value_configuration": {"mode": "none"}},
        headers=auth,
    )
    post_event(client, key, event_id="evt-d1", visitor_id="visitor-direct",
               session_id="session-d", page_url=f"{SITE}/contact")
    post_event(client, key, event_name="contact", event_type="conversion",
               event_id="evt-d2", visitor_id="visitor-direct", session_id="session-d",
               page_url=f"{SITE}/contact")

    with SessionLocal() as db:
        rows = {
            row.attribution_model: row
            for row in db.scalars(
                select(ConversionAttribution).where(ConversionAttribution.brand_id == brand)
            ).all()
        }
    assert rows["last_touch"].attributed_source == ""
    assert rows["direct"].attributed_source == "direct"
    assert rows["direct"].attributed_medium == "direct"
    assert rows["first_touch"].attributed_source == ""
    assert rows["first_touch"].attribution_snapshot["attributed"] is False


def test_cross_session_attribution_can_be_disabled_and_consent_enforced(client: TestClient, env):
    auth, _ = register(client, env, "跨会话")
    brand = create_brand(env, auth, "跨会话品牌")
    prop = make_property(
        client, auth, brand,
        configuration={"cross_session_attribution": False, "require_consent": True},
    )
    key = prop["public_tracking_key"]
    client.post(
        "/api/v1/tracking/conversion-definitions",
        json={"brand_id": str(brand), "event_name": "signup", "display_name": "注册",
              "conversion_type": "signup", "value_configuration": {"mode": "none"}},
        headers=auth,
    )
    # 未授权同意 → 直接忽略，不建会话/访客/事件
    blocked = post_event(client, key, event_id="evt-c0", consent="unknown",
                         visitor_id="visitor-c", session_id="session-c1",
                         utm=utm("google", "cpc", "launch"))
    assert blocked["body"]["ignored"] == 1
    assert blocked["body"]["results"][0]["reason"] == "consent_required"
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(TrackingEvent).where(
            TrackingEvent.brand_id == brand)) == 0
        assert db.scalar(select(func.count()).select_from(TrackingVisitor).where(
            TrackingVisitor.brand_id == brand)) == 0

    # 授权后：第一会话有 UTM，第二会话直接转化；跨会话关闭 → first_touch 不跨会话
    post_event(client, key, event_id="evt-c1", consent="granted", visitor_id="visitor-c",
               session_id="session-c1", utm=utm("google", "cpc", "launch"))
    post_event(client, key, event_name="signup", event_type="conversion", consent="granted",
               event_id="evt-c2", visitor_id="visitor-c", session_id="session-c2",
               page_url=f"{SITE}/thanks")
    with SessionLocal() as db:
        first = db.scalar(
            select(ConversionAttribution).where(
                ConversionAttribution.brand_id == brand,
                ConversionAttribution.attribution_model == "first_touch",
            )
        )
    assert first.attributed_source == ""

    # denied → 不采集
    denied = post_event(client, key, event_id="evt-c3", consent="denied",
                        visitor_id="visitor-c", session_id="session-c2")
    assert denied["body"]["ignored"] == 1
    assert denied["body"]["results"][0]["reason"] == "consent_denied"


# ============================================================
# 10-12 内容与活动关联、转化目标、价值 null
# ============================================================

def test_content_and_campaign_association(client: TestClient, env):
    auth, _ = register(client, env, "关联")
    brand = create_brand(env, auth, "关联品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]
    asset_id = seed_asset(brand, f"{SITE}/pricing")
    campaign_id = seed_campaign(brand, campaign="launch", source="google", medium="cpc")
    client.post(
        "/api/v1/tracking/conversion-definitions",
        json={"brand_id": str(brand), "event_name": "purchase", "display_name": "购买",
              "conversion_type": "purchase",
              "value_configuration": {"mode": "fixed", "fixed_value": 199, "currency": "CNY"}},
        headers=auth,
    )
    post_event(client, key, event_id="evt-l1", visitor_id="visitor-link",
               session_id="session-l", utm=utm("google", "cpc", "launch"),
               page_url=f"{SITE}/pricing")
    post_event(client, key, event_name="purchase", event_type="conversion",
               event_id="evt-l2", visitor_id="visitor-link", session_id="session-l",
               utm=utm("google", "cpc", "launch"), page_url=f"{SITE}/pricing")
    # 未匹配页面：不产生内容归属
    post_event(client, key, event_id="evt-l3", visitor_id="visitor-other",
               session_id="session-o", page_url=f"{SITE}/unknown-page")

    with SessionLocal() as db:
        rows = db.scalars(
            select(ConversionAttribution).where(ConversionAttribution.brand_id == brand)
        ).all()
        assert all(row.content_asset_id == asset_id for row in rows)
        attributed_rows = [row for row in rows if row.attributed_source]
        assert attributed_rows
        assert all(row.campaign_id == campaign_id for row in attributed_rows)
        assert all(float(row.attributed_value) == 199.0 for row in rows)

    content = client.get(
        f"/api/v1/tracking/content-performance?brand_id={brand}", headers=auth
    )
    assert_status(content, 200)
    items = content.json()["items"]
    assert len(items) == 1
    assert items[0]["asset_title"] == "定价页内容"
    assert items[0]["conversions"] == 1
    assert items[0]["conversion_value"] == 199.0
    assert content.json()["unattributed_event_count"] == 1

    campaigns = client.get(
        f"/api/v1/tracking/campaign-performance?brand_id={brand}", headers=auth
    )
    assert_status(campaigns, 200)
    assert campaigns.json()["items"][0]["campaign_name"] == "活动 launch"
    assert campaigns.json()["items"][0]["conversions"] == 1


def test_conversion_definition_toggle_and_value_null(client: TestClient, env):
    auth, _ = register(client, env, "转化目标")
    brand = create_brand(env, auth, "转化目标品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]

    created = client.post(
        "/api/v1/tracking/conversion-definitions",
        json={"brand_id": str(brand), "event_name": "download", "display_name": "下载白皮书",
              "conversion_type": "download", "value_configuration": {"mode": "none"}},
        headers=auth,
    )
    assert_status(created, 200)
    definition = created.json()
    assert definition["value_configuration"]["mode"] == "none"

    # 未配置价值 → conversion_value 为 null，不是 0
    post_event(client, key, event_name="download", event_type="conversion",
               event_id="evt-v1", visitor_id="visitor-v", session_id="session-v")
    with SessionLocal() as db:
        event = db.scalar(select(TrackingEvent).where(TrackingEvent.event_id == "evt-v1"))
        assert event.is_conversion is True
        assert event.conversion_value is None

    overview = client.get(f"/api/v1/tracking/overview?brand_id={brand}", headers=auth).json()
    assert overview["metrics"]["conversions"] == 1
    assert overview["metrics"]["conversion_value"] is None

    # 停用后同一事件名不再算转化
    disabled = client.patch(
        f"/api/v1/tracking/conversion-definitions/{definition['id']}",
        json={"is_active": False},
        headers=auth,
    )
    assert_status(disabled, 200)
    after = post_event(client, key, event_name="download", event_type="conversion",
                       event_id="evt-v2", visitor_id="visitor-v", session_id="session-v")
    assert after["body"]["results"][0]["reason"] == "conversion_definition_missing_or_inactive"
    with SessionLocal() as db:
        event = db.scalar(select(TrackingEvent).where(TrackingEvent.event_id == "evt-v2"))
        assert event.is_conversion is False
        assert event.event_type == "custom"

    # 历史查询返回真实计数
    history = client.get(
        f"/api/v1/tracking/conversion-definitions/{definition['id']}/history", headers=auth
    )
    assert_status(history, 200)
    assert history.json()["conversion_count"] == 1


def test_duplicate_conversion_not_counted_twice(client: TestClient, env):
    auth, _ = register(client, env, "重复转化")
    brand = create_brand(env, auth, "重复转化品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]
    client.post(
        "/api/v1/tracking/conversion-definitions",
        json={"brand_id": str(brand), "event_name": "lead", "display_name": "线索",
              "conversion_type": "lead",
              "value_configuration": {"mode": "fixed", "fixed_value": 50}},
        headers=auth,
    )
    for _ in range(3):
        post_event(client, key, event_name="lead", event_type="conversion",
                   event_id="evt-dup", visitor_id="visitor-dup", session_id="session-dup")

    with SessionLocal() as db:
        conversions = db.scalar(
            select(func.count()).select_from(TrackingEvent).where(
                TrackingEvent.brand_id == brand, TrackingEvent.is_conversion.is_(True)
            )
        )
        attributions = db.scalar(
            select(func.count()).select_from(ConversionAttribution).where(
                ConversionAttribution.brand_id == brand
            )
        )
        session = db.scalar(select(TrackingSession).where(TrackingSession.brand_id == brand))
    assert conversions == 1
    assert attributions == 4
    assert session.conversion_count == 1

    overview = client.get(f"/api/v1/tracking/overview?brand_id={brand}", headers=auth).json()
    assert overview["metrics"]["conversions"] == 1
    assert overview["metrics"]["conversion_value"] == 50.0


# ============================================================
# 13-15 品牌隔离、未授权、删除与保留
# ============================================================

def test_brand_isolation_and_unauthorized(client: TestClient, env):
    auth_a, _ = register(client, env, "品牌A")
    auth_b, _ = register(client, env, "品牌B")
    brand_a = create_brand(env, auth_a, "隔离品牌A")
    prop = make_property(client, auth_a, brand_a)
    key = prop["public_tracking_key"]
    post_event(client, key, event_id="evt-iso-1")

    # 另一品牌用户读取 → 403
    other = client.get("/api/v1/tracking/events", params={"brand_id": str(brand_a)}, headers=auth_b)
    assert other.status_code == 403
    other_props = client.get(
        "/api/v1/tracking/properties", params={"brand_id": str(brand_a)}, headers=auth_b
    )
    assert other_props.status_code == 403

    # 跨品牌修改属性 → 404（不泄露存在性）
    cross = client.patch(
        f"/api/v1/tracking/properties/{prop['id']}",
        json={"property_name": "hijack"},
        headers=auth_b,
    )
    assert cross.status_code == 404

    # 匿名访问管理接口 → 403
    anon = client.get("/api/v1/tracking/events", params={"brand_id": str(brand_a)})
    assert anon.status_code == 403
    anon_props = client.get("/api/v1/tracking/properties", params={"brand_id": str(brand_a)})
    assert anon_props.status_code == 403

    # 公开 key 不能调用管理接口
    with_key = client.get(
        "/api/v1/tracking/properties",
        params={"brand_id": str(brand_a)},
        headers={"X-Tracking-Key": key},
    )
    assert with_key.status_code == 403


def test_visitor_deletion(client: TestClient, env):
    auth, _ = register(client, env, "删除访客")
    brand = create_brand(env, auth, "删除访客品牌")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]
    client.post(
        "/api/v1/tracking/conversion-definitions",
        json={"brand_id": str(brand), "event_name": "signup", "display_name": "注册",
              "conversion_type": "signup", "value_configuration": {"mode": "none"}},
        headers=auth,
    )
    post_event(client, key, event_id="evt-del-1", visitor_id="visitor-del",
               session_id="session-del")
    post_event(client, key, event_name="signup", event_type="conversion",
               event_id="evt-del-2", visitor_id="visitor-del", session_id="session-del")

    deleted = client.delete(
        f"/api/v1/tracking/visitors/visitor-del", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(deleted, 200)
    payload = deleted.json()
    assert payload["deleted_events"] == 2
    assert payload["deleted_attributions"] == 4
    assert payload["deleted_sessions"] == 1

    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(TrackingEvent).where(
            TrackingEvent.brand_id == brand)) == 0
        assert db.scalar(select(func.count()).select_from(TrackingSession).where(
            TrackingSession.brand_id == brand)) == 0
        assert db.scalar(select(func.count()).select_from(TrackingVisitor).where(
            TrackingVisitor.brand_id == brand)) == 0

    again = client.delete(
        "/api/v1/tracking/visitors/visitor-del", params={"brand_id": str(brand)}, headers=auth
    )
    assert again.status_code == 404


def test_retention_purge(client: TestClient, env):
    auth, _ = register(client, env, "保留期")
    brand = create_brand(env, auth, "保留期品牌")
    prop = make_property(client, auth, brand, configuration={"retention_days": 7})
    key = prop["public_tracking_key"]
    post_event(client, key, event_id="evt-keep", visitor_id="visitor-keep",
               session_id="session-keep")

    # 直接写入一条真实发生但已超保留期的历史事件
    with SessionLocal() as db:
        property_row = db.get(TrackingProperty, uuid.UUID(prop["id"]))
        old_time = NOW - timedelta(days=30)
        db.add(TrackingEvent(
            brand_id=brand,
            property_id=property_row.id,
            event_id="evt-old",
            event_name="page_view",
            event_type="page_view",
            visitor_id="visitor-old",
            session_id="session-old",
            event_time=old_time,
            page_url=f"{SITE}/old",
            page_path="/old",
        ))
        db.add(TrackingSession(
            brand_id=brand,
            property_id=property_row.id,
            session_id="session-old",
            visitor_id="visitor-old",
            started_at=old_time,
            ended_at=old_time,
            landing_page=f"{SITE}/old",
        ))
        db.add(TrackingVisitor(
            brand_id=brand,
            property_id=property_row.id,
            visitor_id="visitor-old",
            first_seen_at=old_time,
            last_seen_at=old_time,
        ))
        db.commit()

    purged = client.post(
        "/api/v1/tracking/retention/purge", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(purged, 200)
    assert purged.json()["events"] == 1
    with SessionLocal() as db:
        remaining = db.scalars(
            select(TrackingEvent.event_id).where(TrackingEvent.brand_id == brand)
        ).all()
    assert remaining == ["evt-keep"]


def test_events_pagination_and_query_over_bulk_data(client: TestClient, env):
    """批量写入后验证分页与按名称查询（真实 SQL 排序 + offset/limit）。"""
    auth, _ = register(client, env, "分页")
    brand = create_brand(env, auth, "分页品牌")
    prop = make_property(client, auth, brand)
    with SessionLocal() as db:
        property_row = db.get(TrackingProperty, uuid.UUID(prop["id"]))
        rows = []
        for index in range(120):
            rows.append(TrackingEvent(
                brand_id=brand,
                property_id=property_row.id,
                event_id=f"bulk-{index:04d}",
                event_name="page_view" if index % 10 else "cta_click",
                event_type="page_view" if index % 10 else "custom",
                visitor_id="visitor-bulk",
                session_id="session-bulk",
                event_time=NOW - timedelta(minutes=index),
                page_url=f"{SITE}/page/{index % 7}",
                page_path=f"/page/{index % 7}",
            ))
        db.add_all(rows)
        db.commit()

    first = client.get(
        "/api/v1/tracking/events",
        params={"brand_id": str(brand), "page": 1, "page_size": 50},
        headers=auth,
    )
    assert_status(first, 200)
    body = first.json()
    assert body["total"] == 120
    assert len(body["items"]) == 50
    # 时间倒序：最新的在前面
    times = [item["event_time"] for item in body["items"]]
    assert times == sorted(times, reverse=True)

    second = client.get(
        "/api/v1/tracking/events",
        params={"brand_id": str(brand), "page": 3, "page_size": 50},
        headers=auth,
    )
    assert_status(second, 200)
    assert len(second.json()["items"]) == 20

    filtered = client.get(
        "/api/v1/tracking/events",
        params={"brand_id": str(brand), "event_name": "cta_click", "page_size": 50},
        headers=auth,
    )
    assert_status(filtered, 200)
    assert filtered.json()["total"] == 12

    by_path = client.get(
        "/api/v1/tracking/events",
        params={"brand_id": str(brand), "keyword": "/page/3", "page_size": 100},
        headers=auth,
    )
    assert_status(by_path, 200)
    assert by_path.json()["total"] > 0
    assert all("/page/3" in item["page_path"] for item in by_path.json()["items"])


# ============================================================
# 16-17 SDK 与回归
# ============================================================

def test_sdk_served_without_secrets(client: TestClient, env):
    resp = client.get("/api/v1/tracking/sdk.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"]
    source = resp.text
    assert "BageTracker" in source
    assert "conversion" in source
    assert "api_key" not in source.lower()

    auth_sdk, _ = register(client, env, "SDK")
    brand_sdk = create_brand(env, auth_sdk, "SDK品牌")
    prop = make_property(client, auth_sdk, brand_sdk)
    assert prop["install_snippet"].startswith("<script async src=")
    assert "data-tracking-key" in prop["install_snippet"]
    assert prop["install_doc"]["conversion"].startswith("BageTracker.conversion")


def test_existing_modules_regression(client: TestClient, env):
    auth, _ = register(client, env, "回归")
    brand = create_brand(env, auth, "回归品牌")

    # M13 规则接口
    rules = client.get("/api/v1/seo-optimization/rules", headers=auth)
    assert_status(rules, 200)
    assert rules.json()["rules"]

    # M12 分析总览：未连接时明确 not_connected，不伪造数据
    analytics = client.get(
        "/api/v1/analytics/overview", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(analytics, 200)
    assert analytics.json()["search"]["data_state"] in ("not_connected", "no_data")

    # M11 活动列表可访问
    campaigns = client.get("/api/v1/campaigns", params={"brand_id": str(brand)}, headers=auth)
    assert campaigns.status_code == 200

    # 第一方追踪总览：无属性 → not_installed，指标为空
    tracking = client.get(
        "/api/v1/tracking/overview", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(tracking, 200)
    assert tracking.json()["data_state"] == "not_installed"
    assert tracking.json()["metrics"] is None

    # 隐私说明可读
    privacy_resp = client.get(
        "/api/v1/tracking/privacy", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(privacy_resp, 200)
    assert len(privacy_resp.json()["principles"]) >= 5
