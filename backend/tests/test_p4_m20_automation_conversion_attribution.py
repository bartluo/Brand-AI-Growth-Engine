"""P4-M20 自动化运行与业务转化关联闭环专项测试。

覆盖（22 项）：
 1  合法 E3 证据关联建立（触发事件与转化共享内容资产）
 2  无证据拒绝（弱关联猜测一律拒绝）
 3  跨品牌关联拒绝
 4  无效外键（运行/归因不存在 → 404）
 5  数据库层唯一约束（同一运行对同一转化只允许一行）
 6  构建幂等（重复构建不产生重复关联）
 7  同一转化不重复计数（多运行关联同一转化时转化数去重）
 8  多运行区分（有/无关联的运行分开统计）
 9  规则维度隔离（各规则独立统计）
10  归因模型隔离（模型必填、非法拒绝、跨模型不混合）
11  分母为零返回 NULL（不返回虚假 0%）
12  时区处理（趋势分桶按业务时区）
13  不可归因原因分类（不猜测）
14  证据明细可回溯（关联依据与来源完整呈现）
15  趋势序列正确性（空桶显式为零）
16  访客删除级联（转化删除后关联自动清除）
17  运行删除级联（源运行删除后关联自动清除）
18  consent 拒绝的数据不进入统计（沿用 M14 摄取边界）
19  只读角色（查看允许、构建拒绝）
20  未授权访问（无凭证 → 401）
21  品牌隔离（跨品牌不可见）
22  分析接口无副作用（GET 不产生任何写入）

所有关键行为均基于真实数据库读写验证，不使用 Mock 结果作为验收依据。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from app.automation_conversion import service as link_service
from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    ContentAsset,
    GrowthAutomationEvent,
    GrowthAutomationRun,
    GrowthAutomationRule,
    GrowthCampaign,
    TeamMember,
    TrackingEvent,
    TrackingProperty,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.tracking import (
    ConversionAttribution,
    ConversionDefinition,
)
from app.tracking import privacy

NOW = datetime.now(timezone.utc)
API = "/api/v1/growth-automation/analytics"
DAY = NOW.replace(hour=0, minute=0, second=0, microsecond=0)


def override_get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def env():
    return {"orgs": {}, "users": {}}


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


def error_code(resp) -> str:
    body = resp.json()
    return body.get("code") or (body.get("detail") or {}).get("code")


def register(client: TestClient, env, name: str):
    email = f"p4m20-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M20 {name} Org",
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
    env["users"][token] = user_id
    return auth, str(user_id)


@pytest.fixture(scope="module")
def admin(client, env):
    return register(client, env, "转化关联主账号")


@pytest.fixture(scope="module")
def other_admin(client, env):
    return register(client, env, "另一组织账号")


@pytest.fixture(scope="module")
def viewer(client, env):
    """只读角色账号：把组织/团队/品牌三层角色全部降为 viewer。

    注册用户默认 org_admin，必须三层同步降级才能得到真正的只读角色。
    viewer 内置权限：brand.view / content.view / knowledge.view 等，无 content.edit。
    """
    auth_user, user_id = register(client, env, "只读角色账号")
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(
            UserOrgMember.__table__.update()
            .where(UserOrgMember.user_id == uid)
            .values(role_code="viewer")
        )
        db.execute(
            TeamMember.__table__.update().where(TeamMember.user_id == uid).values(role_code="viewer")
        )
        db.execute(
            UserBrandPermission.__table__.update()
            .where(UserBrandPermission.user_id == uid)
            .values(role_code="viewer")
        )
        db.commit()
    return auth_user, user_id


@pytest.fixture(scope="module")
def outsider(client, env, admin):
    """无品牌权限账号（清空品牌权限，验证跨品牌 403）。"""
    auth_user, user_id = register(client, env, "无权限账号")
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        db.commit()
    return auth_user, user_id


def create_brand(env, auth: dict, name: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=name,
            slug=f"p4m20-{uuid.uuid4().hex[:12]}",
            org_id=env["orgs"][auth["Authorization"].split()[1]],
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def window_params(**overrides) -> dict:
    params = {
        "date_from": (DAY - timedelta(days=1)).isoformat(),
        "date_to": (DAY + timedelta(days=2)).isoformat(),
        "timezone_offset_minutes": 480,
    }
    params.update(overrides)
    return params


def make_property(db, brand_id: uuid.UUID) -> TrackingProperty:
    prop = TrackingProperty(
        brand_id=brand_id,
        property_name="M20 测试属性",
        public_tracking_key=f"pk-m20-{uuid.uuid4().hex[:24]}",
        tracking_status="active",
        allowed_domains=["example.com"],
        configuration={"retention_days": 400},
        created_by="test",
    )
    db.add(prop)
    db.commit()
    db.refresh(prop)
    prop_id = prop.id
    db.expunge(prop)
    prop.id = prop_id
    return prop


def make_asset(db, brand_id: uuid.UUID, title: str = "M20 内容资产") -> ContentAsset:
    asset = ContentAsset(
        brand_id=brand_id,
        title=f"{title}-{uuid.uuid4().hex[:6]}",
        content_type="article",
        target_audience="决策者",
        target_question="如何选择？",
        keywords=[],
        outline=[],
        body="测试内容。",
        status="published",
        current_version=1,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    asset_id = asset.id
    db.expunge(asset)
    asset.id = asset_id
    return asset


def make_campaign(db, brand_id: uuid.UUID) -> GrowthCampaign:
    campaign = GrowthCampaign(
        brand_id=brand_id,
        name=f"M20 活动-{uuid.uuid4().hex[:6]}",
        campaign_type="custom",
        start_at=DAY - timedelta(days=5),
        end_at=DAY + timedelta(days=30),
        status="active",
    )
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    campaign_id = campaign.id
    db.expunge(campaign)
    campaign.id = campaign_id
    return campaign


def make_definition(db, brand_id: uuid.UUID, event_name: str = "signup") -> ConversionDefinition:
    definition = ConversionDefinition(
        brand_id=brand_id,
        event_name=event_name,
        display_name=f"转化目标-{event_name}",
        conversion_type="signup",
        value_configuration={"mode": "none"},
        is_active=True,
        created_by="test",
    )
    db.add(definition)
    db.commit()
    db.refresh(definition)
    definition_id = definition.id
    db.expunge(definition)
    definition.id = definition_id
    return definition


def make_conversion_event(
    db,
    brand_id: uuid.UUID,
    prop: TrackingProperty,
    event_time: datetime | None = None,
    content_asset_id: uuid.UUID | None = None,
    campaign_id: uuid.UUID | None = None,
    event_name: str = "signup",
    is_conversion: bool = True,
) -> TrackingEvent:
    event = TrackingEvent(
        brand_id=brand_id,
        property_id=prop.id,
        event_id=f"evt-m20-{uuid.uuid4().hex[:16]}",
        event_name=event_name,
        event_type="conversion" if is_conversion else "custom",
        visitor_id=f"visitor-{uuid.uuid4().hex[:8]}",
        session_id=f"session-{uuid.uuid4().hex[:8]}",
        event_time=event_time or (DAY + timedelta(hours=1)),
        page_url="https://www.example.com/thanks",
        page_path="/thanks",
        is_conversion=is_conversion,
    )
    if content_asset_id is not None:
        event.content_asset_id = content_asset_id
    if campaign_id is not None:
        event.campaign_id = campaign_id
    db.add(event)
    db.commit()
    db.refresh(event)
    event_fields = (event.id, event.event_id)
    db.expunge(event)
    event.id, event.event_id = event_fields
    return event


def make_attribution(
    db,
    brand_id: uuid.UUID,
    conversion_event: TrackingEvent,
    attribution_model: str = "first_touch",
    content_asset_id: uuid.UUID | None = None,
    campaign_id: uuid.UUID | None = None,
) -> ConversionAttribution:
    attribution = ConversionAttribution(
        brand_id=brand_id,
        conversion_event_id=conversion_event.id,
        visitor_id=conversion_event.visitor_id,
        session_id=conversion_event.session_id,
        content_asset_id=content_asset_id,
        campaign_id=campaign_id,
        attribution_model=attribution_model,
        attribution_snapshot={"attributed": True},
    )
    db.add(attribution)
    db.commit()
    db.refresh(attribution)
    attribution_id = attribution.id
    db.expunge(attribution)
    attribution.id = attribution_id
    return attribution


def make_rule(db, brand_id: uuid.UUID, name: str | None = None) -> GrowthAutomationRule:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=name or f"M20规则-{uuid.uuid4().hex[:8]}",
        description="",
        trigger_event_type="content.published",
        trigger_conditions={},
        precondition={},
        action_type="create_task",
        action_params={},
        priority=100,
        max_retries=3,
        retry_interval_seconds=60,
        status="active",
        current_version=1,
        created_by="test",
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    rule_fields = (rule.id, rule.current_version)
    db.expunge(rule)
    rule.id, rule.current_version = rule_fields
    return rule


def make_asset_event(
    db,
    brand_id: uuid.UUID,
    asset_id: uuid.UUID,
    created_at: datetime | None = None,
) -> GrowthAutomationEvent:
    event = GrowthAutomationEvent(
        event_type="content.published",
        brand_id=brand_id,
        object_type="content_asset",
        object_id=asset_id,
        payload={},
        status="processed",
        created_at=created_at or DAY,
        processed_at=created_at or DAY,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    event_id = event.id
    db.expunge(event)
    event.id = event_id
    return event


def make_run(
    db,
    brand_id: uuid.UUID,
    rule: GrowthAutomationRule,
    event: GrowthAutomationEvent | None = None,
    created_at: datetime | None = None,
    execution_task_id: uuid.UUID | None = None,
) -> GrowthAutomationRun:
    run = GrowthAutomationRun(
        brand_id=brand_id,
        rule_id=rule.id,
        rule_version=rule.current_version,
        rule_snapshot={},
        event_id=event.id if event else None,
        status="succeeded",
        precondition_result={},
        planned_action={},
        idempotent_key=f"{uuid.uuid4().hex}:{rule.id}:1",
        created_at=created_at or DAY,
        execution_task_id=execution_task_id,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    run_id = run.id
    db.expunge(run)
    run.id = run_id
    return run


def make_link(
    db,
    brand_id: uuid.UUID,
    run: GrowthAutomationRun,
    attribution: ConversionAttribution,
    conversion_event: TrackingEvent,
    definition: ConversionDefinition | None = None,
    created_by: str = "test",
):
    link = link_service.link_run_to_conversion(
        db, _fake_auth(brand_id), brand_id, run.id, attribution.id, created_by=created_by
    )
    db.commit()
    return link


class _FakeAuth:
    """测试服务层直调时的授权上下文（绕过 API 层，服务层仍校验品牌一致）。"""

    def __init__(self, brand_ids: set[uuid.UUID]):
        self._brand_ids = brand_ids

    def can_access_brand(self, brand_id: uuid.UUID) -> bool:
        return brand_id in self._brand_ids


def _fake_auth(*brand_ids: uuid.UUID) -> _FakeAuth:
    return _FakeAuth(set(brand_ids))


def post_public_event(client: TestClient, key: str, **overrides) -> dict:
    payload = {
        "tracking_key": key,
        "event_name": "page_view",
        "visitor_id": "visitor-m20",
        "session_id": "session-m20",
        "page_url": "https://www.example.com/pricing",
    }
    payload.update(overrides)
    resp = client.post("/api/v1/tracking/events", json=payload)
    return {"status_code": resp.status_code, "body": resp.json() if resp.content else {}}


# ============================================================
# 1-6 服务层：证据校验与幂等
# ============================================================


class TestLinkService:
    def test_01_valid_e3_link(self, client, env, admin):
        """E3 证据链：触发事件与转化共享内容资产 → 建立关联并记录完整证据。"""
        auth, _ = admin
        brand = create_brand(env, auth, "E3 证据品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            definition = make_definition(db, brand, "signup")
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=2),
                content_asset_id=asset.id, event_name="signup",
            )
            attribution = make_attribution(
                db, brand, conv_event,
                attribution_model="first_touch", content_asset_id=asset.id,
            )
            link = link_service.link_run_to_conversion(
                db, _fake_auth(brand), brand, run.id, attribution.id, created_by="user:test"
            )
            db.commit()
            assert link.link_type == "trigger_asset_shared"
            assert link.evidence["trigger_object_id"] == str(asset.id)
            assert link.evidence["conversion_content_asset_id"] == str(asset.id)
            assert link.evidence["conversion_event_id"] == str(conv_event.id)
            assert link.evidence_source == "automation_event.object_id;conversion.content_asset_id"
            assert link.conversion_event_id == conv_event.id
            assert link.conversion_definition_id == definition.id
            assert link.created_by == "user:test"
            assert link.brand_id == brand

    def test_02_insufficient_evidence_rejected(self, client, env, admin):
        """证据不足（无共享对象）→ 422，绝不建立弱关联。"""
        from app.growth_execution.service import ApiException

        auth, _ = admin
        brand = create_brand(env, auth, "无证据品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset_a = make_asset(db, brand)
            asset_b = make_asset(db, brand)  # 转化指向另一个资产：无共享对象
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset_a.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset_b.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset_b.id
            )
            with pytest.raises(ApiException) as exc_info:
                link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attribution.id)
            assert exc_info.value.status_code == 422
            assert exc_info.value.code == "LINK_EVIDENCE_INSUFFICIENT"
            db.rollback()
            # 事件时间早于运行开始（时间顺序不成立）同样拒绝
            early_event = make_conversion_event(
                db, brand, prop, event_time=DAY - timedelta(hours=1),
                content_asset_id=asset_a.id,
            )
            early_attribution = make_attribution(
                db, brand, early_event, attribution_model="first_touch", content_asset_id=asset_a.id
            )
            with pytest.raises(ApiException) as exc_info:
                link_service.link_run_to_conversion(
                    db, _fake_auth(brand), brand, run.id, early_attribution.id
                )
            assert exc_info.value.code == "LINK_EVIDENCE_INSUFFICIENT"
            db.rollback()

    def test_03_cross_brand_rejected(self, client, env, admin, other_admin):
        """运行与归因属于不同品牌 → 403。"""
        from app.growth_execution.service import ApiException

        auth_a, _ = admin
        auth_b, _ = other_admin
        brand_a = create_brand(env, auth_a, "跨品牌 A")
        brand_b = create_brand(env, auth_b, "跨品牌 B")
        with SessionLocal() as db:
            prop = make_property(db, brand_a)
            asset = make_asset(db, brand_a)
            rule = make_rule(db, brand_a)
            event = make_asset_event(db, brand_a, asset.id, created_at=DAY)
            run = make_run(db, brand_a, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand_a, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand_a, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            # 以品牌 B 的身份尝试关联品牌 A 的运行与转化 → 403
            with pytest.raises(ApiException) as exc_info:
                link_service.link_run_to_conversion(
                    db, _fake_auth(brand_b), brand_b, run.id, attribution.id
                )
            assert exc_info.value.status_code == 403
            db.rollback()

    def test_04_invalid_fk(self, client, env, admin):
        """不存在的运行或归因 → 404。"""
        from app.growth_execution.service import ApiException

        auth, _ = admin
        brand = create_brand(env, auth, "无效外键品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            with pytest.raises(ApiException) as exc_info:
                link_service.link_run_to_conversion(
                    db, _fake_auth(brand), brand, uuid.uuid4(), attribution.id
                )
            assert exc_info.value.status_code == 404
            assert exc_info.value.code == "AUTOMATION_RUN_NOT_FOUND"
            db.rollback()
            with pytest.raises(ApiException) as exc_info:
                link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, uuid.uuid4())
            assert exc_info.value.status_code == 404
            assert exc_info.value.code == "CONVERSION_ATTRIBUTION_NOT_FOUND"
            db.rollback()

    def test_05_unique_constraint(self, client, env, admin):
        """数据库层唯一约束：同一运行对同一转化只允许一行。"""
        from app.models.automation_conversion import AutomationConversionLink

        auth, _ = admin
        brand = create_brand(env, auth, "唯一约束品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link = AutomationConversionLink(
                brand_id=brand,
                automation_run_id=run.id,
                conversion_attribution_id=attribution.id,
                conversion_event_id=conv_event.id,
                link_type="trigger_asset_shared",
                evidence={"conversion_event_id": str(conv_event.id)},
                evidence_source="automation_event.object_id;conversion.content_asset_id",
                created_by="test",
            )
            db.add(link)
            db.commit()
            duplicate = AutomationConversionLink(
                brand_id=brand,
                automation_run_id=run.id,
                conversion_attribution_id=attribution.id,
                conversion_event_id=conv_event.id,
                link_type="trigger_asset_shared",
                evidence={},
                evidence_source="dup",
                created_by="test",
            )
            db.add(duplicate)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

    def test_06_idempotent_build(self, client, env, admin):
        """构建幂等：重复调用 build_links_for_run 不产生重复关联。"""
        from app.models.automation_conversion import AutomationConversionLink

        auth, _ = admin
        brand = create_brand(env, auth, "幂等品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )

            first = link_service.build_links_for_run(
                db, _fake_auth(brand), brand, run.id, attribution_model="first_touch"
            )
            db.commit()
            assert first["linked"] == 1
            count_after_first = db.scalar(
                select(func.count()).select_from(AutomationConversionLink).where(
                    AutomationConversionLink.automation_run_id == run.id
                )
            )
            assert count_after_first == 1

            second = link_service.build_links_for_run(
                db, _fake_auth(brand), brand, run.id, attribution_model="first_touch"
            )
            db.commit()
            assert second["linked"] == 0  # 已存在，不再写入
            count_after_second = db.scalar(
                select(func.count()).select_from(AutomationConversionLink).where(
                    AutomationConversionLink.automation_run_id == run.id
                )
            )
            assert count_after_second == 1


# ============================================================
# 7-15 分析 API：统计口径
# ============================================================


class TestAnalyticsAPI:
    def _setup_two_runs_one_conversion(self, env, admin, name: str):
        """两个运行关联同一转化：total_links=2，但转化数去重=1。"""
        auth, _ = admin
        brand = create_brand(env, auth, name)
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run_a = make_run(db, brand, rule, event=event, created_at=DAY)
            run_b = make_run(db, brand, rule, event=event, created_at=DAY + timedelta(minutes=5))
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_a.id, attribution.id)
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_b.id, attribution.id)
            db.commit()
        return brand, run_a, run_b, conv_event

    def test_07_no_double_counting(self, client, env, admin):
        """同一转化被两个运行关联：转化计数去重（只计一次）。"""
        brand, _, _, conv_event = self._setup_two_runs_one_conversion(env, admin, "去重品牌")
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=admin[0],
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["total_links"] == 2
        assert body["attributable_conversions"] == 1
        assert body["linked_tracking_events"] == 1
        assert body["total_conversions"] == 1
        assert body["unattributed_conversions"] == 0

    def test_08_multi_run_distinction(self, client, env, admin):
        """有/无关联的运行分开统计：runs_with_links 只计有关联的运行。"""
        auth, _ = admin
        brand = create_brand(env, auth, "多运行区分品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            other_asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run_linked = make_run(db, brand, rule, event=event, created_at=DAY)
            # 无证据运行：触发事件指向另一资产
            other_event = make_asset_event(db, brand, other_asset.id, created_at=DAY)
            run_unlinked = make_run(db, brand, rule, event=other_event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_linked.id, attribution.id)
            db.commit()

        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["automation_runs_total"] == 2
        assert body["runs_with_links"] == 1
        assert body["linkage_coverage"] == 0.5

    def test_09_rule_dimension(self, client, env, admin):
        """规则维度隔离：各规则独立统计，互不串扰。"""
        auth, _ = admin
        brand = create_brand(env, auth, "规则维度品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule_a = make_rule(db, brand, name="规则A")
            rule_b = make_rule(db, brand, name="规则B")
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run_a = make_run(db, brand, rule_a, event=event, created_at=DAY)
            run_b = make_run(db, brand, rule_b, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_a.id, attribution.id)
            db.commit()

        resp = client.get(
            f"{API}/conversions/rules",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        items = {item["rule_name"]: item for item in resp.json()["items"]}
        assert items["规则A"]["automation_runs_total"] == 1
        assert items["规则A"]["linked_conversions"] == 1
        assert items["规则A"]["runs_with_links"] == 1
        assert items["规则B"]["automation_runs_total"] == 1
        assert items["规则B"]["linked_conversions"] == 0
        assert items["规则B"]["runs_with_links"] == 0
        # 规则 B 有运行但全部无关联 → 覆盖率为真实 0（分母非零，非不可计算）
        assert items["规则B"]["linkage_coverage"] == 0.0
        assert items["规则A"]["linkage_coverage"] == 1.0

    def test_10_model_isolation(self, client, env, admin):
        """归因模型隔离：模型必填、非法拒绝、跨模型不混合。"""
        auth, _ = admin
        brand = create_brand(env, auth, "模型隔离品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            # 转化只有 first_touch 归因，没有 last_touch 归因
            make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )

        # 模型缺失 → 422
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), **window_params()},
            headers=auth,
        )
        assert_status(resp, 422)
        # 模型非法 → 422
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "mixed", **window_params()},
            headers=auth,
        )
        assert_status(resp, 422)
        # first_touch：有 1 个转化（未建立关联）
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        assert resp.json()["total_conversions"] == 1
        assert resp.json()["unattributed_conversions"] == 1
        # last_touch：无归因记录 → 分母为零 → 转化占比不可计算
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "last_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        assert resp.json()["total_conversions"] == 0
        assert resp.json()["unattributed_conversions"] == 0

    def test_11_denominator_zero_null(self, client, env, admin):
        """分母为零返回 NULL + unavailable_reasons 说明（不返回虚假 0%）。"""
        auth, _ = admin
        brand = create_brand(env, auth, "空数据品牌")
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["automation_runs_total"] == 0
        assert body["total_conversions"] == 0
        assert body["linkage_coverage"] is None
        assert body["evidence_completeness"] is None
        assert len(body["unavailable_reasons"]) == 2

    def test_12_timezone_bucketing(self, client, env, admin):
        """趋势分桶按业务时区（UTC+8）：UTC 前一日 17 点落入北京当日桶。"""
        auth, _ = admin
        brand = create_brand(env, auth, "时区品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            # 运行开始于 DAY-2，保证转化时间（DAY-1 17:00 UTC）晚于运行开始（时间顺序成立）
            event = make_asset_event(db, brand, asset.id, created_at=DAY - timedelta(days=2))
            run = make_run(db, brand, rule, event=event, created_at=DAY - timedelta(days=2))
            # 事件时间 DAY-1 17:00 UTC = DAY 01:00 北京 → 落入 DAY 桶（北京时区）
            conv_event = make_conversion_event(
                db, brand, prop, event_time=(DAY - timedelta(days=1)) + timedelta(hours=17),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attribution.id)
            db.commit()

        params = window_params(
            date_from=(DAY - timedelta(days=1)).isoformat(),
            date_to=(DAY + timedelta(days=1)).isoformat(),
        )
        resp = client.get(
            f"{API}/conversions/trends",
            params={"brand_id": str(brand), "attribution_model": "first_touch", "granularity": "day", **params},
            headers=auth,
        )
        assert_status(resp, 200)
        series = {p["bucket"]: p for p in resp.json()["series"]}
        assert series[DAY.date().isoformat()]["total_conversions"] == 1
        assert series[DAY.date().isoformat()]["attributable_conversions"] == 1
        assert series[DAY.date().isoformat()]["unattributed_conversions"] == 0
        # 按 UTC 日截断的话该事件会落入 DAY-1 桶 —— 断言北京时区正确性
        assert series[(DAY - timedelta(days=1)).date().isoformat()]["total_conversions"] == 0

    def test_13_unattributed_reasons(self, client, env, admin):
        """不可归因原因分类：基于数据事实，不猜测。"""
        auth, _ = admin
        brand = create_brand(env, auth, "不可归因品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            # 转化 1：无对象引用（无资产无活动）
            make_conversion_event(db, brand, prop, event_time=DAY + timedelta(hours=1))
            # 转化 2：引用资产，但没有任何运行指向同一资产
            orphan_asset = make_asset(db, brand, title="无运行资产")
            make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=2),
                content_asset_id=orphan_asset.id,
            )
            # 转化 3：引用资产，有运行指向同一资产，但转化发生在运行之前
            early_event = make_asset_event(db, brand, asset.id, created_at=DAY + timedelta(hours=10))
            make_run(db, brand, rule, event=early_event, created_at=DAY + timedelta(hours=10))
            make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            # 归因记录（无 link，模拟尚未构建关联的场景）
            conv_rows = db.execute(
                select(TrackingEvent).where(
                    TrackingEvent.brand_id == brand,
                    TrackingEvent.is_conversion.is_(True),
                )
            ).scalars().all()
            for conv in conv_rows:
                make_attribution(db, brand, conv, attribution_model="first_touch")
            db.commit()

        resp = client.get(
            f"{API}/conversions/unattributed",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params(page_size=50)},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["total"] == 3
        reasons = {r["reason"]: r["count"] for r in body["reasons"]}
        assert reasons == {
            "no_object_reference": 1,
            "no_matching_automation_run": 1,
            "time_order_insufficient": 1,
        }

    def test_14_evidence_detail(self, client, env, admin):
        """证据明细：关联依据、来源、规则名、转化定义名完整可回溯。"""
        auth, _ = admin
        brand = create_brand(env, auth, "证据明细品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            definition = make_definition(db, brand, "purchase")
            rule = make_rule(db, brand, name="证据明细规则")
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id, event_name="purchase",
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(
                db, _fake_auth(brand), brand, run.id, attribution.id, created_by="user:evidence"
            )
            db.commit()

        resp = client.get(
            f"{API}/conversions/evidence",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["total"] == 1
        item = body["items"][0]
        assert item["link_type"] == "trigger_asset_shared"
        assert item["link_type_label"] == "触发事件与转化共享内容资产"
        assert item["evidence"]["conversion_event_id"] == str(conv_event.id)
        assert item["evidence"]["trigger_object_id"] == str(asset.id)
        assert item["evidence_source"] == "automation_event.object_id;conversion.content_asset_id"
        assert item["rule_name"] == "证据明细规则"
        assert item["conversion_definition_id"] == str(definition.id)
        assert item["conversion_definition_name"] == "转化目标-purchase"
        assert item["created_by"] == "user:evidence"
        assert item["automation_run_id"] == str(run.id)
        # link_type 过滤
        resp = client.get(
            f"{API}/conversions/evidence",
            params={
                "brand_id": str(brand),
                "attribution_model": "first_touch",
                "link_type": "task_asset_shared",
                **window_params(),
            },
            headers=auth,
        )
        assert_status(resp, 200)
        assert resp.json()["total"] == 0
        # link_type 非法 → 422
        resp = client.get(
            f"{API}/conversions/evidence",
            params={
                "brand_id": str(brand),
                "attribution_model": "first_touch",
                "link_type": "guess",
                **window_params(),
            },
            headers=auth,
        )
        assert_status(resp, 422)

    def test_15_trends_series(self, client, env, admin):
        """趋势序列：空桶显式为零（真实零值，不是数据缺失）。"""
        auth, _ = admin
        brand = create_brand(env, auth, "趋势品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attribution.id)
            # 一个不可归因转化（不同资产，无运行指向）
            other_asset = make_asset(db, brand, title="趋势无关联资产")
            unlinked_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=2),
                content_asset_id=other_asset.id,
            )
            make_attribution(db, brand, unlinked_event, attribution_model="first_touch")
            db.commit()

        params = window_params(date_from=DAY.isoformat(), date_to=(DAY + timedelta(days=2)).isoformat())
        resp = client.get(
            f"{API}/conversions/trends",
            params={
                "brand_id": str(brand),
                "attribution_model": "first_touch",
                "granularity": "day",
                **params,
            },
            headers=auth,
        )
        assert_status(resp, 200)
        series = {p["bucket"]: p for p in resp.json()["series"]}
        today = series[DAY.date().isoformat()]
        assert today["total_conversions"] == 2
        assert today["attributable_conversions"] == 1
        assert today["unattributed_conversions"] == 1
        tomorrow = series[(DAY + timedelta(days=1)).date().isoformat()]
        assert tomorrow["total_conversions"] == 0  # 空桶显式为零
        assert tomorrow["attributable_conversions"] == 0


# ============================================================
# 16-18 数据治理：级联删除与 consent
# ============================================================


class TestDataGovernance:
    def test_16_attribution_deletion_cascade(self, client, env, admin):
        """访客删除后转化归因被清除，关联随之级联消失（不遗留失效证据）。"""
        from app.models.automation_conversion import AutomationConversionLink

        auth, _ = admin
        brand = create_brand(env, auth, "归因删除级联品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attribution.id)
            db.commit()

            link_count = db.scalar(
                select(func.count()).select_from(AutomationConversionLink).where(
                    AutomationConversionLink.brand_id == brand
                )
            )
            assert link_count == 1

            # 模拟访客删除路径：删除归因记录（M14 删除访客时同样删除归因）
            db.execute(delete(ConversionAttribution).where(ConversionAttribution.id == attribution.id))
            db.commit()

            remaining = db.scalar(
                select(func.count()).select_from(AutomationConversionLink).where(
                    AutomationConversionLink.brand_id == brand
                )
            )
            assert remaining == 0

    def test_17_run_deletion_cascade(self, client, env, admin):
        """源运行删除后关联自动清除。"""
        from app.models.automation_conversion import AutomationConversionLink

        auth, _ = admin
        brand = create_brand(env, auth, "运行删除级联品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attribution.id)
            db.commit()

            db.execute(delete(GrowthAutomationRun).where(GrowthAutomationRun.id == run.id))
            db.commit()

            remaining = db.scalar(
                select(func.count()).select_from(AutomationConversionLink).where(
                    AutomationConversionLink.brand_id == brand
                )
            )
            assert remaining == 0

    def test_18_consent_denied_not_counted(self, client, env, admin):
        """consent 拒绝的转化上报在 M14 摄取层被忽略 → 不进入 M20 统计分母。"""
        auth, _ = admin
        brand = create_brand(env, auth, "consent 品牌")
        resp = client.post(
            "/api/v1/tracking/properties",
            json={
                "brand_id": str(brand),
                "property_name": "consent 属性",
                "allowed_domains": ["example.com"],
                "configuration": {"retention_days": 400, "require_consent": True},
            },
            headers=auth,
        )
        assert_status(resp, 200)
        key = resp.json()["public_tracking_key"]

        blocked = post_public_event(
            client, key,
            event_name="signup", event_type="conversion",
            event_id="evt-m20-consent", consent="unknown",
            visitor_id="visitor-consent", session_id="session-consent",
        )
        assert blocked["body"]["results"][0]["reason"] == "consent_required"

        with SessionLocal() as db:
            assert db.scalar(
                select(func.count()).select_from(TrackingEvent).where(TrackingEvent.brand_id == brand)
            ) == 0

        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["total_conversions"] == 0
        assert body["linkage_coverage"] is None


# ============================================================
# 19-22 访问控制与副作用
# ============================================================


class TestAccessControl:
    def test_19_readonly_role(self, client, env, viewer):
        """只读角色（viewer）：查看允许，构建关联拒绝。"""
        auth_v, user_id = viewer
        brand = create_brand(env, auth_v, "只读品牌")
        # viewer 三层角色降级后通过直接品牌绑定获得只读访问
        with SessionLocal() as db:
            db.add(
                UserBrandPermission(
                    user_id=uuid.UUID(user_id),
                    brand_id=brand,
                    role_code="viewer",
                    granted_by=uuid.UUID(user_id),
                )
            )
            db.commit()
            rule = make_rule(db, brand)
            make_run(db, brand, rule, created_at=DAY)

        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth_v,
        )
        assert_status(resp, 200)
        resp = client.post(
            f"{API}/conversions/links/build",
            params={"brand_id": str(brand), "attribution_model": "first_touch"},
            headers=auth_v,
        )
        assert resp.status_code == 403, f"{resp.status_code}: {resp.text}"

    def test_20_unauthorized_access(self, client, env, admin):
        """严格 RBAC 模式下未携带凭证访问分析接口返回 401。"""
        from app.core.config import settings

        auth, _ = admin
        brand = create_brand(env, auth, "未授权品牌")
        original = settings.rbac_strict
        settings.rbac_strict = True
        try:
            for path in ("overview", "rules", "trends", "evidence", "unattributed"):
                resp = client.get(
                    f"{API}/conversions/{path}",
                    params={"brand_id": str(brand), "attribution_model": "first_touch"},
                )
                assert_status(resp, 401)
            resp = client.post(
                f"{API}/conversions/links/build",
                params={"brand_id": str(brand), "attribution_model": "first_touch"},
            )
            assert_status(resp, 401)
        finally:
            settings.rbac_strict = original

    def test_21_cross_brand_invisible(self, client, env, admin, other_admin, outsider):
        """品牌隔离：无权限账号 403；另一组织账号的品牌数据互不可见。"""
        auth_a, _ = admin
        auth_b, _ = other_admin
        brand_a = create_brand(env, auth_a, "隔离品牌 A")
        brand_b = create_brand(env, auth_b, "隔离品牌 B")
        with SessionLocal() as db:
            prop = make_property(db, brand_a)
            asset = make_asset(db, brand_a)
            rule = make_rule(db, brand_a)
            event = make_asset_event(db, brand_a, asset.id, created_at=DAY)
            run = make_run(db, brand_a, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand_a, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand_a, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand_a), brand_a, run.id, attribution.id)
            db.commit()

        # 无品牌权限账号 → 403
        for path in ("overview", "rules", "trends", "evidence", "unattributed"):
            resp = client.get(
                f"{API}/conversions/{path}",
                params={"brand_id": str(brand_a), "attribution_model": "first_touch", **window_params()},
                headers=outsider[0],
            )
            assert resp.status_code == 403, f"{path}: {resp.status_code}: {resp.text}"
        resp = client.post(
            f"{API}/conversions/links/build",
            params={"brand_id": str(brand_a), "attribution_model": "first_touch"},
            headers=outsider[0],
        )
        assert resp.status_code == 403

        # 另一组织账号查询自己品牌（无品牌 A 数据），品牌 A 数据不可见
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand_b), "attribution_model": "first_touch", **window_params()},
            headers=auth_b,
        )
        assert_status(resp, 200)
        assert resp.json()["automation_runs_total"] == 0
        assert resp.json()["total_conversions"] == 0
        assert resp.json()["total_links"] == 0

    def test_22_get_no_side_effects(self, client, env, admin):
        """分析 GET 接口不产生任何写入（关联、运行、事件计数不变）。"""
        from app.models.automation_conversion import AutomationConversionLink

        auth, _ = admin
        brand = create_brand(env, auth, "无副作用品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attribution.id)
            db.commit()

        def snapshot():
            with SessionLocal() as db:
                return {
                    "links": db.scalar(
                        select(func.count()).select_from(AutomationConversionLink)
                    ),
                    "runs": db.scalar(select(func.count()).select_from(GrowthAutomationRun)),
                    "events": db.scalar(select(func.count()).select_from(TrackingEvent)),
                    "attributions": db.scalar(
                        select(func.count()).select_from(ConversionAttribution)
                    ),
                }

        before = snapshot()
        for path in ("overview", "rules", "trends", "evidence", "unattributed"):
            resp = client.get(
                f"{API}/conversions/{path}",
                params={
                    "brand_id": str(brand),
                    "attribution_model": "first_touch",
                    "page": 1,
                    "page_size": 10,
                    **window_params(),
                },
                headers=auth,
            )
            assert_status(resp, 200)
        after = snapshot()
        assert before == after


# ============================================================
# 补充：build 维护端点（API 级，覆盖服务端校验与幂等）
# ============================================================


class TestBuildEndpoint:
    def test_build_endpoint_validates_evidence_and_idempotent(self, client, env, admin):
        """POST build：只在证据链成立时建立关联，重复调用幂等。"""
        from app.models.automation_conversion import AutomationConversionLink

        auth, _ = admin
        brand = create_brand(env, auth, "构建端点品牌")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )

        resp = client.post(
            f"{API}/conversions/links/build",
            params={"brand_id": str(brand), "attribution_model": "first_touch"},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["results"][0]["total_runs_scanned"] == 1
        assert body["results"][0]["runs_with_links"] == 1
        assert body["results"][0]["total_links_created"] == 1

        with SessionLocal() as db:
            count = db.scalar(
                select(func.count()).select_from(AutomationConversionLink).where(
                    AutomationConversionLink.brand_id == brand
                )
            )
            assert count == 1

        # 重复调用幂等
        resp = client.post(
            f"{API}/conversions/links/build",
            params={"brand_id": str(brand), "attribution_model": "first_touch"},
            headers=auth,
        )
        assert_status(resp, 200)
        assert resp.json()["results"][0]["total_links_created"] == 0
        with SessionLocal() as db:
            count = db.scalar(
                select(func.count()).select_from(AutomationConversionLink).where(
                    AutomationConversionLink.brand_id == brand
                )
            )
            assert count == 1

        # 非法模型 → 422
        resp = client.post(
            f"{API}/conversions/links/build",
            params={"brand_id": str(brand), "attribution_model": "mixed"},
            headers=auth,
        )
        assert_status(resp, 422)


# ============================================================
# R1 修复：关联覆盖率时间窗口径错配回归（真实数据库）
# ============================================================
#
# 修复前：运行关联覆盖率分子按 tracking_events.event_time 过滤关联，
# 分母却按 growth_automation_runs.created_at 过滤运行，两者不同轴导致：
#   - 运行在窗口内、转化事件在窗口外的关联被错误排除（分子漏计）；
#   - 运行在窗口外、转化事件在窗口内的运行被错误计入（分子多计）。
# 修复后：分子严格是运行 cohort（run.created_at 窗口）的子集，与分母同轴；
# 转化侧指标（总转化/可归因/不可归因/趋势/原因分布）保留按 event_time。


class TestAnalyticsR1:
    def test_r1_01_both_in_window(self, client, env, admin):
        """运行与转化都在窗口内：关联运行计入分子，覆盖率=1。"""
        auth, _ = admin
        brand = create_brand(env, auth, "R1-01 双双在窗")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attribution.id)
            db.commit()
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["automation_runs_total"] == 1
        assert body["runs_with_links"] == 1
        assert body["linkage_coverage"] == 1.0
        assert body["total_conversions"] == 1
        assert body["attributable_conversions"] == 1

    def test_r1_02_run_in_conversion_outside(self, client, env, admin):
        """运行在窗口内、转化事件在窗口外：该运行仍按运行 cohort 计入分子。

        修复前该关联被 event_time 过滤排除 → 分子漏计；修复后正确计入。
        转化侧指标（按 event_time）不受影响（total_conversions=0）。
        """
        auth, _ = admin
        brand = create_brand(env, auth, "R1-02 运行在窗转化外")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            # 转化事件在窗口外（DAY+3d > date_to=DAY+2），但晚于运行（时间顺序成立）
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(days=3),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attribution.id)
            db.commit()
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        # 运行 cohort：该运行 created_at=DAY 在窗口内 → 计入分子
        assert body["automation_runs_total"] == 1
        assert body["runs_with_links"] == 1
        assert body["linkage_coverage"] == 1.0
        # 转化侧：转化事件时间在窗口外 → 不计
        assert body["total_conversions"] == 0
        assert body["total_links"] == 0

    def test_r1_03_run_outside_conversion_in(self, client, env, admin):
        """运行在窗口外、转化事件在窗口内：该运行不得计入当前窗口分子。

        修复前该运行被 event_time 过滤错误计入 → 分子多计；修复后排除。
        转化侧指标（按 event_time）正常计入。
        """
        auth, _ = admin
        brand = create_brand(env, auth, "R1-03 运行窗外转化内")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            # 运行在窗口外（DAY-2d < date_from=DAY-1）
            event = make_asset_event(db, brand, asset.id, created_at=DAY - timedelta(days=2))
            run = make_run(db, brand, rule, event=event, created_at=DAY - timedelta(days=2))
            # 转化在窗口内，且晚于运行（时间顺序成立）
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attribution.id)
            db.commit()
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        # 运行 cohort：该运行 created_at 在窗口外 → 不计分母、不计分子
        assert body["automation_runs_total"] == 0
        assert body["runs_with_links"] == 0
        assert body["linkage_coverage"] is None  # 分母零 → null
        # 转化侧：转化事件在窗口内 → 计（按 event_time）
        assert body["total_conversions"] == 1
        assert body["total_links"] == 1

    def test_r1_04_one_run_many_conversions_once(self, client, env, admin):
        """同一运行关联多个转化：运行分子只计一次，转化数按事件去重。"""
        auth, _ = admin
        brand = create_brand(env, auth, "R1-04 一运行多转化")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run = make_run(db, brand, rule, event=event, created_at=DAY)
            conv_a = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id, event_name="signup",
            )
            attr_a = make_attribution(
                db, brand, conv_a, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attr_a.id)
            conv_b = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=2),
                content_asset_id=asset.id, event_name="purchase",
            )
            attr_b = make_attribution(
                db, brand, conv_b, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run.id, attr_b.id)
            db.commit()
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["automation_runs_total"] == 1
        assert body["runs_with_links"] == 1  # 分子只计一次
        assert body["linkage_coverage"] == 1.0
        assert body["total_links"] == 2
        assert body["attributable_conversions"] == 2  # 两个不同转化事件

    def test_r1_05_one_conversion_many_runs(self, client, env, admin):
        """同一转化关联多个运行：每个符合条件运行分别计分子，转化数去重。"""
        auth, _ = admin
        brand = create_brand(env, auth, "R1-05 一转化多运行")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run_a = make_run(db, brand, rule, event=event, created_at=DAY)
            run_b = make_run(db, brand, rule, event=event, created_at=DAY + timedelta(minutes=5))
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_a.id, attribution.id)
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_b.id, attribution.id)
            db.commit()
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["automation_runs_total"] == 2
        assert body["runs_with_links"] == 2  # 两个运行都计入
        assert body["linkage_coverage"] == 1.0
        assert body["attributable_conversions"] == 1  # 转化去重
        assert body["total_links"] == 2

    def test_r1_06_multi_rule_no_cross_talk(self, client, env, admin):
        """多规则：各规则分子/分母互不串扰。"""
        auth, _ = admin
        brand = create_brand(env, auth, "R1-06 多规则无串扰")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule_a = make_rule(db, brand, name="R1规则A")
            rule_b = make_rule(db, brand, name="R1规则B")
            event_a = make_asset_event(db, brand, asset.id, created_at=DAY)
            run_a = make_run(db, brand, rule_a, event=event_a, created_at=DAY)
            # 规则B 运行：触发事件指向另一资产 → 无关联
            other_asset = make_asset(db, brand, title="R1 无关联资产")
            event_b = make_asset_event(db, brand, other_asset.id, created_at=DAY)
            make_run(db, brand, rule_b, event=event_b, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_a.id, attribution.id)
            db.commit()
        resp = client.get(
            f"{API}/conversions/rules",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        items = {item["rule_name"]: item for item in resp.json()["items"]}
        assert items["R1规则A"]["automation_runs_total"] == 1
        assert items["R1规则A"]["runs_with_links"] == 1
        assert items["R1规则A"]["linkage_coverage"] == 1.0
        assert items["R1规则B"]["automation_runs_total"] == 1
        assert items["R1规则B"]["runs_with_links"] == 0
        assert items["R1规则B"]["linkage_coverage"] == 0.0

    def test_r1_07_rule_filter_excludes_other(self, client, env, admin):
        """规则筛选：只查规则A 时，规则B 的运行不计入规则A 分子/分母。"""
        auth, _ = admin
        brand = create_brand(env, auth, "R1-07 规则筛选")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            rule_a = make_rule(db, brand, name="R1筛选A")
            rule_b = make_rule(db, brand, name="R1筛选B")
            event_a = make_asset_event(db, brand, asset.id, created_at=DAY)
            run_a = make_run(db, brand, rule_a, event=event_a, created_at=DAY)
            # 规则B 也有关联（同一转化），但查询限定规则A → 不应串扰
            event_b = make_asset_event(db, brand, asset.id, created_at=DAY)
            make_run(db, brand, rule_b, event=event_b, created_at=DAY)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_a.id, attribution.id)
            db.commit()
        resp = client.get(
            f"{API}/conversions/rules",
            params={
                "brand_id": str(brand),
                "attribution_model": "first_touch",
                "rule_ids": str(rule_a.id),
                **window_params(),
            },
            headers=auth,
        )
        assert_status(resp, 200)
        items = {item["rule_name"]: item for item in resp.json()["items"]}
        # 只返回规则A；规则B 的运行不串扰
        assert set(items.keys()) == {"R1筛选A"}
        assert items["R1筛选A"]["automation_runs_total"] == 1
        assert items["R1筛选A"]["runs_with_links"] == 1

    def test_r1_08_denominator_zero_null(self, client, env, admin):
        """有转化但无运行：运行分母为零 → 覆盖率 null（不是虚假 0%）。"""
        auth, _ = admin
        brand = create_brand(env, auth, "R1-08 分母零")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            db.commit()
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["automation_runs_total"] == 0
        assert body["runs_with_links"] == 0
        assert body["linkage_coverage"] is None

    def test_r1_09_runs_with_links_never_exceeds_total(self, client, env, admin):
        """任何场景下 runs_with_links ≤ automation_runs_total。"""
        auth, _ = admin
        brand = create_brand(env, auth, "R1-09 分子小于等于分母")
        with SessionLocal() as db:
            prop = make_property(db, brand)
            asset = make_asset(db, brand)
            other_asset = make_asset(db, brand, title="R1-09 无关资产")
            rule = make_rule(db, brand)
            event = make_asset_event(db, brand, asset.id, created_at=DAY)
            run_linked_1 = make_run(db, brand, rule, event=event, created_at=DAY)
            run_linked_2 = make_run(db, brand, rule, event=event, created_at=DAY + timedelta(minutes=1))
            # 窗口内无关运行
            other_event = make_asset_event(db, brand, other_asset.id, created_at=DAY)
            make_run(db, brand, rule, event=other_event, created_at=DAY)
            # 窗口外运行（有关联）→ 不计入分母
            outside_event = make_asset_event(db, brand, asset.id, created_at=DAY - timedelta(days=2))
            make_run(db, brand, rule, event=outside_event, created_at=DAY - timedelta(days=2))
            # 转化（窗口内）
            conv_event = make_conversion_event(
                db, brand, prop, event_time=DAY + timedelta(hours=1),
                content_asset_id=asset.id,
            )
            attribution = make_attribution(
                db, brand, conv_event, attribution_model="first_touch", content_asset_id=asset.id
            )
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_linked_1.id, attribution.id)
            link_service.link_run_to_conversion(db, _fake_auth(brand), brand, run_linked_2.id, attribution.id)
            db.commit()
        resp = client.get(
            f"{API}/conversions/overview",
            params={"brand_id": str(brand), "attribution_model": "first_touch", **window_params()},
            headers=auth,
        )
        assert_status(resp, 200)
        body = resp.json()
        assert body["automation_runs_total"] == 3  # 3 个窗口内运行
        assert body["runs_with_links"] == 2
        assert body["runs_with_links"] <= body["automation_runs_total"]
        assert body["linkage_coverage"] == round(2 / 3, 4)
