"""P4-M15 增长表现分析与资源投入决策专项测试。

覆盖：投入记录 CRUD 与审计、品牌/活动归属校验、跨品牌拒绝、多币种禁止相加、
计划预算不进入实际投入、无投入时成本为 NULL、CPA/ROI/ROAS 边界、归因模型切换且不重复累计、
GA4 与第一方分列、活动/内容归因只使用真实关联、未归因独立统计、证据快照固化、
决策状态机与驳回理由、数据不足时不生成误导性 ROI 建议、品牌级未关联投入、
时间范围边界、无数据/部分数据状态，以及 M11/M12/M13/M14 回归。

所有第一方数据都通过真实公开采集接口写入，不 mock 业务计算。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    AnalyticsPageMapping,
    Brand,
    CampaignContent,
    CampaignTrackingLink,
    ContentAsset,
    ContentVersion,
    GrowthCampaign,
    TrackingEvent,
    UserOrgMember,
    WebAnalyticsDaily,
)
from app.tracking import privacy

NOW = datetime.now(timezone.utc)
TODAY = NOW.date()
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
        db.execute(text("TRUNCATE TABLE users, organizations, teams, brands RESTART IDENTITY CASCADE"))
        db.commit()


@pytest.fixture(autouse=True)
def _reset_ingest_limiter():
    privacy.INGEST_LIMITER.reset()
    yield
    privacy.INGEST_LIMITER.reset()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def register(client: TestClient, env, name: str):
    email = f"p4m15-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M15 {name} Org",
        },
    )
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


@pytest.fixture(scope="module")
def admin(client, env):
    return register(client, env, "主账号")


def create_brand(env, auth: dict, name: str, website: str = SITE) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m15-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
            website_url=website,
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def make_property(client: TestClient, auth: dict, brand_id: uuid.UUID) -> dict:
    resp = client.post(
        "/api/v1/tracking/properties",
        json={
            "brand_id": str(brand_id),
            "property_name": "官网",
            "allowed_domains": ["example.com"],
        },
        headers=auth,
    )
    assert_status(resp, 200)
    return resp.json()


def make_definition(
    client: TestClient,
    auth: dict,
    brand_id: uuid.UUID,
    event_name: str = "signup",
    fixed_value: float | None = 100,
    currency: str = "CNY",
) -> dict:
    resp = client.post(
        "/api/v1/tracking/conversion-definitions",
        json={
            "brand_id": str(brand_id),
            "event_name": event_name,
            "display_name": "注册",
            "conversion_type": "signup",
            "value_configuration": {"mode": "fixed", "fixed_value": fixed_value, "currency": currency},
        },
        headers=auth,
    )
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
    assert_status(resp, 200)
    return resp.json()


def seed_asset(
    brand_id: uuid.UUID,
    title: str = "定价页内容",
    url: str = f"{SITE}/pricing",
    match_status: str = "confirmed",
) -> uuid.UUID:
    from app.analytics.url_utils import normalize_url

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
            ContentVersion(
                asset_id=asset.id,
                version=1,
                title=title,
                body="本文介绍定价方案。",
                outline=["方案"],
                status="published",
                created_by="tester",
            )
        )
        db.add(
            AnalyticsPageMapping(
                brand_id=brand_id,
                content_asset_id=asset.id,
                url=url,
                normalized_url=normalize_url(url),
                match_source="manual",
                match_status=match_status,
            )
        )
        db.commit()
        return asset.id


def seed_campaign(
    brand_id: uuid.UUID,
    name: str = "春季获客",
    *,
    budget: float | None = 5000,
    currency: str | None = "CNY",
    status: str = "active",
    with_link: bool = True,
    source: str = "google",
    medium: str = "cpc",
    utm_campaign: str = "spring",
    content_asset_id: uuid.UUID | None = None,
) -> uuid.UUID:
    with SessionLocal() as db:
        campaign = GrowthCampaign(
            brand_id=brand_id,
            name=name,
            campaign_type="lead_conversion",
            objective="获取线索",
            start_at=NOW - timedelta(days=10),
            end_at=NOW + timedelta(days=10),
            status=status,
            budget_amount=budget,
            currency=currency,
        )
        db.add(campaign)
        db.flush()
        if with_link:
            db.add(
                CampaignTrackingLink(
                    campaign_id=campaign.id,
                    brand_id=brand_id,
                    base_url=f"{SITE}/pricing",
                    generated_url=f"{SITE}/pricing?utm_source={source}&utm_medium={medium}&utm_campaign={utm_campaign}",
                    utm_source=source,
                    utm_medium=medium,
                    utm_campaign=utm_campaign,
                )
            )
        if content_asset_id is not None:
            version = db.scalar(
                select(ContentVersion).where(ContentVersion.asset_id == content_asset_id)
            )
            db.add(
                CampaignContent(
                    campaign_id=campaign.id,
                    brand_id=brand_id,
                    content_asset_id=content_asset_id,
                    content_version_id=version.id,
                    content_role="primary",
                    status="published",
                )
            )
        db.commit()
        return campaign.id


def add_spend(client: TestClient, auth: dict, brand_id: uuid.UUID, amount: float = 200, **overrides) -> dict:
    payload = {
        "brand_id": str(brand_id),
        "spend_category": "paid_media",
        "amount": amount,
        "currency": "CNY",
        "occurred_at": NOW.isoformat(),
        "source_kind": "manual",
        "description": "测试投入",
    }
    payload.update(overrides)
    resp = client.post("/api/v1/growth-performance/spend", json=payload, headers=auth)
    assert_status(resp, 200)
    return resp.json()


def get_overview(client: TestClient, auth: dict, brand_id: uuid.UUID, **params) -> dict:
    query = {"brand_id": str(brand_id), **{k: str(v) for k, v in params.items()}}
    resp = client.get("/api/v1/growth-performance/overview", params=query, headers=auth)
    assert_status(resp, 200)
    return resp.json()


def utm(source: str | None, medium: str | None = None, campaign: str | None = None) -> dict:
    return {"source": source, "medium": medium, "campaign": campaign, "content": None, "term": None}


def _seed_conversion_flow(client: TestClient, auth: dict, brand_id: uuid.UUID) -> dict:
    """安装追踪 + 转化目标 + 活动/内容关联，并产生一次带 UTM 的真实转化。"""
    prop = make_property(client, auth, brand_id)
    make_definition(client, auth, brand_id)
    asset_id = seed_asset(brand_id)
    campaign_id = seed_campaign(brand_id, content_asset_id=asset_id)
    key = prop["public_tracking_key"]
    post_event(
        client,
        key,
        utm=utm("google", "cpc", "spring"),
        page_url=f"{SITE}/pricing",
    )
    post_event(
        client,
        key,
        event_name="signup",
        event_type="conversion",
        page_url=f"{SITE}/pricing",
        utm=utm("google", "cpc", "spring"),
    )
    return {"property": prop, "asset_id": asset_id, "campaign_id": campaign_id, "key": key}


# ============================================================
# 1. 投入记录 CRUD 与审计、汇总同步变化
# ============================================================

def test_spend_crud_history_and_totals(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "投入CRUD")
    campaign = seed_campaign(brand, name="CRUD 活动")

    created = add_spend(client, auth, brand, amount=300, campaign_id=str(campaign), description="首笔投放")
    assert created["amount"] == 300.0
    assert created["currency"] == "CNY"
    assert created["spend_category"] == "paid_media"
    assert created["campaign_id"] == str(campaign)

    listed = client.get(
        "/api/v1/growth-performance/spend",
        params={"brand_id": str(brand)},
        headers=auth,
    )
    assert_status(listed, 200)
    body = listed.json()
    assert body["total"] == 1
    assert body["totals"]["amount"] == 300.0
    assert body["totals"]["currency"] == "CNY"

    patched = client.patch(
        f"/api/v1/growth-performance/spend/{created['id']}",
        json={"amount": 450, "description": "修正后的投放金额"},
        headers=auth,
    )
    assert_status(patched, 200)
    assert patched.json()["amount"] == 450.0

    history = client.get(
        f"/api/v1/growth-performance/spend/{created['id']}/history", headers=auth
    )
    assert_status(history, 200)
    actions = [item["action"] for item in history.json()["items"]]
    assert "created" in actions and "updated" in actions
    updated = next(item for item in history.json()["items"] if item["action"] == "updated")
    assert updated["before_snapshot"]["amount"] == "300.00"
    assert updated["after_snapshot"]["amount"] == "450.00"

    overview = get_overview(client, auth, brand)
    assert overview["metrics"]["actual_spend"] == 450.0

    deleted = client.delete(f"/api/v1/growth-performance/spend/{created['id']}", headers=auth)
    assert_status(deleted, 200)
    after = get_overview(client, auth, brand)
    # 删除后实际投入回到"无数据"，不会残留旧金额，也不会显示为 0
    assert after["metrics"]["actual_spend"] is None
    assert after["data_state"]["spend"] == "no_data"


# ============================================================
# 2-3. 归属校验与跨品牌拒绝
# ============================================================

def test_spend_cross_brand_rejected(client: TestClient, env, admin):
    auth, _ = admin
    brand_a = create_brand(env, auth, "归属A")
    brand_b = create_brand(env, auth, "归属B")
    campaign_b = seed_campaign(brand_b, name="B 活动")

    # 品牌 A 下引用品牌 B 的活动 → 拒绝
    resp = client.post(
        "/api/v1/growth-performance/spend",
        json={
            "brand_id": str(brand_a),
            "campaign_id": str(campaign_b),
            "spend_category": "paid_media",
            "amount": 100,
            "currency": "CNY",
            "occurred_at": NOW.isoformat(),
        },
        headers=auth,
    )
    assert_status(resp, 409)
    assert resp.json()["code"] == "CROSS_BRAND_CAMPAIGN"

    # 外部账号访问该品牌 → 403
    other_auth, _ = register(client, env, "外部账号")
    denied = client.get(
        "/api/v1/growth-performance/spend",
        params={"brand_id": str(brand_a)},
        headers=other_auth,
    )
    assert denied.status_code in (403, 404)


def test_spend_patch_delete_other_brand_not_found(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "隔离品牌")
    created = add_spend(client, auth, brand, amount=90)
    other_auth, _ = register(client, env, "隔离外部")
    patch_resp = client.patch(
        f"/api/v1/growth-performance/spend/{created['id']}",
        json={"amount": 1},
        headers=other_auth,
    )
    assert patch_resp.status_code in (403, 404)
    delete_resp = client.delete(
        f"/api/v1/growth-performance/spend/{created['id']}", headers=other_auth
    )
    assert delete_resp.status_code in (403, 404)


# ============================================================
# 4-6. 币种 / 计划预算 / 无投入
# ============================================================

def test_multi_currency_spend_not_summed(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "多币种")
    add_spend(client, auth, brand, amount=100, currency="CNY")
    add_spend(client, auth, brand, amount=100, currency="USD")
    overview = get_overview(client, auth, brand)
    assert overview["metrics"]["actual_spend"] is None
    assert overview["data_state"]["spend"] == "multi_currency"
    assert {item["currency"] for item in overview["spend_breakdown"]} == {"CNY", "USD"}
    assert "MULTI_CURRENCY_SPEND" in overview["metrics"]["unavailable_reasons"]
    assert overview["metrics"]["roi"] is None


def test_planned_budget_is_not_actual_spend(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "预算与投入")
    seed_campaign(brand, name="有预算无支出", budget=8000, currency="CNY")
    overview = get_overview(client, auth, brand)
    assert overview["metrics"]["planned_budget"] == 8000.0
    assert overview["metrics"]["actual_spend"] is None
    assert overview["metrics"]["cpa"] is None
    assert overview["metrics"]["roi"] is None
    assert "NO_SPEND_DATA" in overview["metrics"]["unavailable_reasons"]

    campaigns = client.get(
        "/api/v1/growth-performance/campaigns", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(campaigns, 200)
    row = campaigns.json()["items"][0]
    assert row["planned_budget"] == 8000.0
    assert row["actual_spend"] is None
    assert row["spend_completion"] is None
    assert row["cpa"] is None


# ============================================================
# 7-9. CPA / ROI / ROAS 边界与正常计算
# ============================================================

def test_cpa_null_when_no_conversions(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "零转化")
    prop = make_property(client, auth, brand)
    campaign = seed_campaign(brand, name="零转化活动")
    post_event(client, prop["public_tracking_key"], utm=utm("google", "cpc", "spring"))
    add_spend(client, auth, brand, amount=500, campaign_id=str(campaign))
    overview = get_overview(client, auth, brand)
    assert overview["metrics"]["attributed_conversions"] == 0
    assert overview["metrics"]["cpa"] is None
    assert overview["metrics"]["roas"] is None
    assert "NO_CONVERSIONS" in overview["metrics"]["unavailable_reasons"]


def test_roi_null_when_conversion_value_missing(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "无价值")
    prop = make_property(client, auth, brand)
    # 价值模式 none：转化数存在，但价值为 NULL
    make_definition(client, auth, brand, fixed_value=None, currency="CNY")
    seed_asset(brand)
    campaign = seed_campaign(brand, name="无价值活动")
    key = prop["public_tracking_key"]
    post_event(client, key, utm=utm("google", "cpc", "spring"))
    post_event(
        client, key, event_name="signup", event_type="conversion",
        utm=utm("google", "cpc", "spring"),
    )
    add_spend(client, auth, brand, amount=200, campaign_id=str(campaign))
    overview = get_overview(client, auth, brand)
    assert overview["metrics"]["attributed_conversions"] == 1
    assert overview["metrics"]["conversion_value"] is None
    assert overview["metrics"]["roi"] is None
    assert overview["metrics"]["roas"] is None
    assert "NO_CONVERSION_VALUE" in overview["metrics"]["unavailable_reasons"]


def test_roas_and_roi_normal_calculation(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "正常回报")
    flow = _seed_conversion_flow(client, auth, brand)
    add_spend(client, auth, brand, amount=200, campaign_id=str(flow["campaign_id"]))
    overview = get_overview(client, auth, brand)
    metrics = overview["metrics"]
    assert metrics["attributed_conversions"] == 1
    assert metrics["conversion_value"] == 100.0
    assert metrics["conversion_value_currency"] == "CNY"
    assert metrics["actual_spend"] == 200.0
    assert metrics["cpa"] == 200.0
    assert metrics["roas"] == 0.5
    assert metrics["roi"] == -0.5


# ============================================================
# 10-11. 归因模型切换、同一转化不重复累计
# ============================================================

def test_attribution_model_switch_no_double_count(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "归因切换")
    _seed_conversion_flow(client, auth, brand)

    last_touch = get_overview(client, auth, brand, attribution_model="last_touch")
    first_touch = get_overview(client, auth, brand, attribution_model="first_touch")
    direct = get_overview(client, auth, brand, attribution_model="direct")

    # 每个模型内部各自计数，绝不因切换模型而把同一转化累加
    assert last_touch["metrics"]["attributed_conversions"] == 1
    assert first_touch["metrics"]["attributed_conversions"] == 1
    assert direct["metrics"]["attributed_conversions"] == 0
    assert last_touch["metrics"]["first_party_conversions"] == 1

    channels = client.get(
        "/api/v1/growth-performance/channels",
        params={"brand_id": str(brand), "attribution_model": "last_touch"},
        headers=auth,
    )
    assert_status(channels, 200)
    body = channels.json()
    assert body["summary"]["total_conversions"] == 1
    assert body["attribution_model"] == "last_touch"


# ============================================================
# 12-13. GA4 与第一方分列、未归因独立
# ============================================================

def test_ga4_and_first_party_are_separate(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "GA4分列")
    prop = make_property(client, auth, brand)
    post_event(client, prop["public_tracking_key"], utm=utm("google", "cpc", "spring"))
    with SessionLocal() as db:
        db.add(
            WebAnalyticsDaily(
                brand_id=brand,
                date=TODAY,
                page_path="",
                source="",
                medium="",
                device_category="",
                country="",
                sessions=50,
                total_users=40,
                page_views=120,
                conversions=3,
                synced_at=NOW,
            )
        )
        db.commit()
    overview = get_overview(client, auth, brand)
    assert overview["ga4"]["sessions"] == 50
    assert overview["ga4"]["conversions"] == 3.0
    assert overview["metrics"]["first_party_sessions"] == 1
    # 不存在把两种来源相加的字段
    assert "total_sessions" not in overview["metrics"]
    assert overview["data_state"]["ga4"] in ("available", "no_data")


def test_unattributed_conversions_reported_separately(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "未归因")
    prop = make_property(client, auth, brand)
    make_definition(client, auth, brand)
    key = prop["public_tracking_key"]
    # 无 UTM、无 referrer 的直接访问转化
    post_event(client, key, page_url=f"{SITE}/pricing")
    post_event(client, key, event_name="signup", event_type="conversion", page_url=f"{SITE}/pricing")
    overview = get_overview(client, auth, brand)
    assert overview["metrics"]["first_party_conversions"] == 1
    assert overview["metrics"]["unattributed_conversions"] == 1
    channels = client.get(
        "/api/v1/growth-performance/channels", params={"brand_id": str(brand)}, headers=auth
    )
    body = channels.json()
    assert body["summary"]["unattributed_conversions"] == 1
    assert any(item["unattributed"] for item in body["items"])


# ============================================================
# 14-15. 活动 / 内容归因只使用真实关联
# ============================================================

def test_campaign_attribution_only_linked(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "活动归因")
    flow = _seed_conversion_flow(client, auth, brand)
    # 另一次没有活动 UTM 的访问（未归属任何活动）
    post_event(
        client,
        flow["key"],
        visitor_id="visitor-0002",
        session_id="session-0002",
        page_url=f"{SITE}/pricing",
    )
    campaigns = client.get(
        "/api/v1/growth-performance/campaigns", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(campaigns, 200)
    rows = campaigns.json()["items"]
    assert len(rows) == 1
    row = rows[0]
    assert row["campaign_id"] == str(flow["campaign_id"])
    assert row["first_party"]["sessions"] == 1
    assert row["attributed"]["conversions"] == 1
    assert row["first_party"]["page_views"] == 1

    detail = client.get(
        f"/api/v1/growth-performance/campaigns/{flow['campaign_id']}", headers=auth
    )
    assert_status(detail, 200)
    assert detail.json()["contents"][0]["content_asset_id"] == str(flow["asset_id"])


def test_content_attribution_requires_confirmed_mapping(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "内容映射")
    prop = make_property(client, auth, brand)
    key = prop["public_tracking_key"]
    confirmed = seed_asset(brand, title="已确认内容", url=f"{SITE}/pricing")
    pending = seed_asset(brand, title="未确认内容", url=f"{SITE}/blog", match_status="rejected")
    post_event(client, key, page_url=f"{SITE}/pricing")
    post_event(
        client, key, visitor_id="visitor-0002", session_id="session-0002",
        page_url=f"{SITE}/blog",
    )
    contents = client.get(
        "/api/v1/growth-performance/contents", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(contents, 200)
    rows = {row["content_asset_id"]: row for row in contents.json()["items"]}
    assert rows[str(confirmed)]["first_party"]["sessions"] == 1
    assert rows[str(confirmed)]["mapping_count"] == 1
    # 未确认映射的内容不会被外部页面数据关联
    assert rows[str(pending)]["first_party"]["sessions"] == 0
    assert rows[str(pending)]["mapping_count"] == 0
    assert rows[str(pending)]["performance_status"] == "insufficient_data"


# ============================================================
# 16-17. 证据快照固化与状态机
# ============================================================

def test_decision_evidence_snapshot_frozen(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "证据固化")
    flow = _seed_conversion_flow(client, auth, brand)
    gen = client.post(
        "/api/v1/growth-performance/decisions",
        json={"brand_id": str(brand), "generate": True},
        headers=auth,
    )
    assert_status(gen, 200)
    created = gen.json()["created"]
    assert created, "应基于真实数据生成建议"
    campaign_decision = next(
        item for item in created if item["target_type"] == "campaign"
    )
    snapshot_before = campaign_decision["evidence_snapshot"]
    assert snapshot_before["date_from"] and snapshot_before["data_sources"]
    assert snapshot_before["definitions"], "证据快照必须带口径说明"

    # 后续数据变化（新增投入与转化）不得改写历史证据
    add_spend(client, auth, brand, amount=999, campaign_id=str(flow["campaign_id"]))
    detail = client.get(
        f"/api/v1/growth-performance/decisions/{campaign_decision['id']}", headers=auth
    )
    assert_status(detail, 200)
    after = detail.json()
    assert after["evidence_snapshot"] == snapshot_before
    assert after["evidence_snapshot"]["metrics"]["actual_spend"] != 999

    # 编辑证据快照被拒绝
    tamper = client.patch(
        f"/api/v1/growth-performance/decisions/{campaign_decision['id']}",
        json={"evidence_snapshot": {"metrics": {}}},
        headers=auth,
    )
    assert_status(tamper, 409)
    assert tamper.json()["code"] == "EVIDENCE_IMMUTABLE"


def test_decision_state_machine_and_reject_reason(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "决策状态机")
    created = client.post(
        "/api/v1/growth-performance/decisions",
        json={
            "brand_id": str(brand),
            "decision_type": "maintain_investment",
            "target_type": "brand",
            "recommendation": "维持当前投入并继续观察两周数据。",
            "reasoning": "样本量仍然偏小。",
        },
        headers=auth,
    )
    assert_status(created, 200)
    decision_id = created.json()["id"]
    assert created.json()["status"] == "draft"

    # 草稿不能直接批准
    invalid = client.post(
        f"/api/v1/growth-performance/decisions/{decision_id}/approve", headers=auth
    )
    assert_status(invalid, 409)

    submitted = client.post(
        f"/api/v1/growth-performance/decisions/{decision_id}/submit", headers=auth
    )
    assert_status(submitted, 200)
    assert submitted.json()["status"] == "pending_review"

    # 驳回必须给理由
    reject_no_reason = client.post(
        f"/api/v1/growth-performance/decisions/{decision_id}/reject", headers=auth
    )
    assert_status(reject_no_reason, 422)

    rejected = client.post(
        f"/api/v1/growth-performance/decisions/{decision_id}/reject",
        json={"note": "本期预算已锁定"},
        headers=auth,
    )
    assert_status(rejected, 200)
    body = rejected.json()
    assert body["status"] == "rejected"
    assert body["decision_note"] == "本期预算已锁定"
    assert body["decided_by"] and body["decided_at"]

    history = client.get(
        f"/api/v1/growth-performance/decisions/{decision_id}", headers=auth
    ).json()["history"]
    assert [item["action"] for item in history][-1] == "reject"
    assert all(item["actor"] for item in history)

    # 另一条决策走完整批准→完成链路
    second = client.post(
        "/api/v1/growth-performance/decisions",
        json={
            "brand_id": str(brand),
            "decision_type": "investigate_data",
            "target_type": "brand",
            "recommendation": "先核对转化目标配置。",
        },
        headers=auth,
    ).json()
    client.post(f"/api/v1/growth-performance/decisions/{second['id']}/submit", headers=auth)
    approved = client.post(
        f"/api/v1/growth-performance/decisions/{second['id']}/approve",
        json={"note": "同意核查"},
        headers=auth,
    )
    assert_status(approved, 200)
    assert approved.json()["status"] == "approved"
    completed = client.post(
        f"/api/v1/growth-performance/decisions/{second['id']}/complete", headers=auth
    )
    assert_status(completed, 200)
    assert completed.json()["status"] == "completed"


# ============================================================
# 18. 数据不足时不生成误导性 ROI 建议
# ============================================================

def test_insufficient_data_does_not_claim_roi(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "数据不足")
    prop = make_property(client, auth, brand)
    campaign = seed_campaign(brand, name="样本不足活动")
    post_event(client, prop["public_tracking_key"], utm=utm("google", "cpc", "spring"))
    add_spend(client, auth, brand, amount=500, campaign_id=str(campaign))
    gen = client.post(
        "/api/v1/growth-performance/decisions",
        json={"brand_id": str(brand), "generate": True},
        headers=auth,
    )
    assert_status(gen, 200)
    created = gen.json()["created"]
    assert created
    assert not any(item["decision_type"] in {"increase_investment"} for item in created)
    for item in created:
        evidence = item["evidence_snapshot"]
        assert evidence["confidence"] in ("partial", "insufficient")
        assert "attribution_model" in evidence
        assert evidence["metrics"].get("roi") is None


# ============================================================
# 19. 品牌级未关联投入
# ============================================================

def test_brand_level_spend_not_allocated_to_campaign(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "品牌级投入")
    campaign = seed_campaign(brand, name="无投入活动")
    add_spend(client, auth, brand, amount=600, description="品牌级市场费用")
    overview = get_overview(client, auth, brand)
    assert overview["metrics"]["actual_spend"] == 600.0
    campaigns = client.get(
        "/api/v1/growth-performance/campaigns", params={"brand_id": str(brand)}, headers=auth
    ).json()["items"]
    row = next(item for item in campaigns if item["campaign_id"] == str(campaign))
    assert row["actual_spend"] is None
    assert row["spend_completion"] is None


# ============================================================
# 20-21. 时间范围边界与数据状态
# ============================================================

def test_time_range_boundary(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "时间边界")
    old_time = NOW - timedelta(days=60)
    add_spend(client, auth, brand, amount=777, occurred_at=old_time.isoformat())
    default_overview = get_overview(client, auth, brand)
    assert default_overview["metrics"]["actual_spend"] is None

    wide = get_overview(
        client,
        auth,
        brand,
        date_from=(TODAY - timedelta(days=90)).isoformat(),
        date_to=TODAY.isoformat(),
    )
    assert wide["metrics"]["actual_spend"] == 777.0

    invalid = client.get(
        "/api/v1/growth-performance/overview",
        params={
            "brand_id": str(brand),
            "date_from": TODAY.isoformat(),
            "date_to": (TODAY - timedelta(days=5)).isoformat(),
        },
        headers=auth,
    )
    assert_status(invalid, 422)


def test_data_states_not_connected_no_data_and_partial(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "数据状态")
    not_connected = get_overview(client, auth, brand)
    assert not_connected["data_state"]["tracking"] == "not_connected"

    prop = make_property(client, auth, brand)
    no_data = get_overview(client, auth, brand)
    assert no_data["data_state"]["tracking"] == "no_data"

    post_event(client, prop["public_tracking_key"], utm=utm("google", "cpc", "spring"))
    available = get_overview(client, auth, brand)
    assert available["data_state"]["tracking"] == "available"
    # Google 数据源未连接时保持 not_connected，不补零
    assert available["data_state"]["search_console"] == "not_connected"
    assert available["data_state"]["ga4"] == "not_connected"
    assert available["data_state"]["spend"] == "no_data"
    assert available["data_state"]["overall"] == "partial"


# ============================================================
# 22. 渠道与内容接口口径
# ============================================================

def test_channels_and_contents_payload(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "渠道内容")
    flow = _seed_conversion_flow(client, auth, brand)
    # 渠道投入只有在显式填写渠道字段时才计入
    add_spend(
        client,
        auth,
        brand,
        amount=150,
        channel_source="google",
        channel_medium="cpc",
        channel_campaign="spring",
    )
    channels = client.get(
        "/api/v1/growth-performance/channels",
        params={"brand_id": str(brand), "attribution_model": "last_touch"},
        headers=auth,
    )
    assert_status(channels, 200)
    body = channels.json()
    row = next(item for item in body["items"] if item["attributed_source"] == "google")
    assert row["visits"] == 1
    assert row["conversions"] == 1
    assert row["actual_spend"] == 150.0
    assert row["cpa"] == 150.0
    assert row["roi"] is not None

    contents = client.get(
        "/api/v1/growth-performance/contents", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(contents, 200)
    content_row = contents.json()["items"][0]
    assert content_row["content_asset_id"] == str(flow["asset_id"])
    assert content_row["first_party"]["page_views"] == 1
    assert content_row["published_urls"] == [f"{SITE}/pricing"]
    assert content_row["performance_status"] in (
        "strong", "weak", "no_conversion", "insufficient_data", "moderate"
    )
    detail = client.get(
        f"/api/v1/growth-performance/contents/{flow['asset_id']}", headers=auth
    )
    assert_status(detail, 200)
    assert "optimization_note" in detail.json()


# ============================================================
# 23. M11 / M12 / M13 / M14 回归
# ============================================================

def test_m11_m12_m13_m14_regression(client: TestClient, env, admin):
    auth, _ = admin
    brand = create_brand(env, auth, "回归品牌")
    flow = _seed_conversion_flow(client, auth, brand)

    campaigns = client.get("/api/v1/campaigns", params={"brand_id": str(brand)}, headers=auth)
    assert_status(campaigns, 200)
    assert campaigns.json()["items"]

    campaign_detail = client.get(
        f"/api/v1/campaigns/{flow['campaign_id']}/overview", headers=auth
    )
    assert_status(campaign_detail, 200)

    analytics = client.get(
        "/api/v1/analytics/overview",
        params={"brand_id": str(brand), "start": (TODAY - timedelta(days=7)).isoformat(), "end": TODAY.isoformat()},
        headers=auth,
    )
    assert_status(analytics, 200)

    optimization = client.get(
        "/api/v1/seo-optimization/overview", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(optimization, 200)

    tracking = client.get(
        "/api/v1/tracking/overview", params={"brand_id": str(brand)}, headers=auth
    )
    assert_status(tracking, 200)
    assert tracking.json()["metrics"]["conversions"] == 1

    with SessionLocal() as db:
        events = db.scalars(
            select(TrackingEvent).where(TrackingEvent.brand_id == brand)
        ).all()
        assert len(events) == 2
