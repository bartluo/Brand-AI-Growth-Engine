"""P4-M24 治理预警自动巡检与通知闭环专项测试（真实 PostgreSQL）。

覆盖：巡检计划 / Worker 执行 / 风险变化识别 / 通知与订阅 / SLA 提醒 / M23 回归。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text

from app.automation_governance.alerting import (
    notifications as notify_svc,
    schedules as schedules_svc,
    sla as sla_svc,
    worker as worker_svc,
)
from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
    GrowthAutomationRun,
    TeamMember,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.automation_governance import (
    AutomationGovernanceIssue,
    AutomationGovernanceIssueHistory,
    AutomationGovernanceScan,
)
from app.models.automation_governance_alerting import (
    AutomationGovernanceChange,
    AutomationGovernanceNotification,
    AutomationGovernanceSchedule,
    AutomationGovernanceScheduleRun,
    AutomationGovernanceSubscription,
)

NOW = datetime.now(timezone.utc)
API = "/api/v1/growth-automation/governance"
RISK_NOTIFICATION_TYPES = {"new_risk", "escalated_risk", "persistent_risk", "reopened_risk"}


# ============================================================
# 基础设施
# ============================================================


def override_get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(scope="module")
def client():
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def assert_status(resp, expected: int):
    assert resp.status_code == expected, f"{resp.status_code}: {resp.text}"


def error_code(resp) -> str | None:
    body = resp.json()
    if isinstance(body.get("detail"), dict):
        return body["detail"].get("code")
    return body.get("code")


def register(client: TestClient, name: str):
    email = f"p4m24-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M24 {name} {uuid.uuid4().hex[:6]}",
        },
    )
    assert_status(resp, 200)
    auth = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=auth)
    return auth, str(me.json()["user"]["id"])


def _downgrade_role(user_id: str, role_code: str) -> None:
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(
            UserOrgMember.__table__.update()
            .where(UserOrgMember.user_id == uid)
            .values(role_code=role_code)
        )
        db.execute(
            TeamMember.__table__.update().where(TeamMember.user_id == uid).values(role_code=role_code)
        )
        db.execute(
            UserBrandPermission.__table__.update()
            .where(UserBrandPermission.user_id == uid)
            .values(role_code=role_code)
        )
        db.commit()


@pytest.fixture(scope="module")
def admin(client):
    return register(client, "巡检主账号")


@pytest.fixture(scope="module")
def other_admin(client):
    return register(client, "巡检另一组织账号")


@pytest.fixture(scope="module")
def viewer(client):
    auth, user_id = register(client, "巡检只读账号")
    _downgrade_role(user_id, "viewer")
    return auth, user_id


@pytest.fixture(scope="module")
def outsider(client):
    auth, user_id = register(client, "巡检无品牌权限账号")
    with SessionLocal() as db:
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uuid.UUID(user_id)))
        db.commit()
    return auth, user_id


def create_brand(auth: dict, name: str) -> uuid.UUID:
    from app.auth.jwt import decode_token

    user_id = uuid.UUID(decode_token(auth["Authorization"].split()[1])["sub"])
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
        brand = Brand(
            name=name,
            slug=f"p4m24-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def grant_brand(user_id: str, brand_id: uuid.UUID, role_code: str = "editor") -> None:
    with SessionLocal() as db:
        db.add(
            UserBrandPermission(user_id=uuid.UUID(user_id), brand_id=brand_id, role_code=role_code)
        )
        db.commit()


# ============================================================
# 数据构造
# ============================================================


def make_rule(
    db,
    brand_id: uuid.UUID,
    *,
    trigger_event_type: str = "content.published",
    action_type: str = "create_task",
    status: str = "active",
    version: int = 1,
) -> uuid.UUID:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=f"M24规则-{uuid.uuid4().hex[:8]}",
        description="",
        trigger_event_type=trigger_event_type,
        trigger_conditions={},
        precondition={},
        action_type=action_type,
        action_params={},
        priority=100,
        max_retries=3,
        retry_interval_seconds=60,
        status=status,
        current_version=version,
        created_by="test",
    )
    db.add(rule)
    db.flush()
    db.add(
        GrowthAutomationRuleVersion(
            rule_id=rule.id,
            brand_id=brand_id,
            version=version,
            snapshot={
                "name": rule.name,
                "trigger_event_type": rule.trigger_event_type,
                "trigger_conditions": {},
                "action_type": action_type,
                "action_params": {},
                "status": status,
            },
            created_by="test",
        )
    )
    db.commit()
    return rule.id


def make_run(db, brand_id: uuid.UUID, rule_id: uuid.UUID, *, hours_ago: int = 2, status: str = "succeeded"):
    db.add(
        GrowthAutomationRun(
            brand_id=brand_id,
            rule_id=rule_id,
            rule_version=1,
            rule_snapshot={},
            status=status,
            precondition_result={},
            planned_action={},
            idempotent_key=uuid.uuid4().hex,
            retry_count=0,
            created_at=NOW - timedelta(hours=hours_ago),
            finished_at=NOW - timedelta(hours=hours_ago) + timedelta(minutes=1),
        )
    )


def make_conflicting_rules(db, brand_id: uuid.UUID, *, runs: int = 6, event_type: str = "content.published"):
    """两条规则监听同一事件且动作相同 → M23「触发事件重叠」风险。"""
    ids = [make_rule(db, brand_id, trigger_event_type=event_type) for _ in range(2)]
    for rule_id in ids:
        for idx in range(runs):
            make_run(db, brand_id, rule_id, hours_ago=2 + idx)
    db.commit()
    return ids


def create_schedule_api(client, auth, brand_id, **overrides):
    payload = {
        "brand_id": str(brand_id),
        "name": f"巡检-{uuid.uuid4().hex[:6]}",
        "frequency": "daily",
    }
    payload.update(overrides)
    return client.post(f"{API}/schedules", headers=auth, json=payload)


def schedule_id_of(client, auth, brand_id, **overrides) -> uuid.UUID:
    resp = create_schedule_api(client, auth, brand_id, **overrides)
    assert_status(resp, 200)
    return uuid.UUID(resp.json()["schedule"]["id"])


def execute_once(schedule_id: uuid.UUID) -> dict:
    """生成一条执行（独立时间槽）并由 Worker 执行。"""
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        slot = NOW - timedelta(seconds=1 + uuid.uuid4().int % 100000)
        run, created = schedules_svc.create_run(
            db, row, trigger="scheduled", requested_by="test", scheduled_for=slot
        )
        db.commit()
        if not created:
            return {"status": run.status, "reused": True}
        claimed = schedules_svc.claim_runs(db, worker_id="test-worker")
        target = next((item for item in claimed if item.id == run.id), None)
        assert target is not None, "执行记录未被领取"
        result = worker_svc.execute_run(db, target, worker_id="test-worker")
        db.commit()
        result["run_id"] = str(run.id)
        return result


def make_issue(db, brand_id: uuid.UUID, **kwargs) -> AutomationGovernanceIssue:
    defaults = dict(
        fingerprint=f"fp-{uuid.uuid4().hex}",
        risk_type="trigger_overlap",
        risk_category="confirmed",
        risk_level="high",
        title=f"M24 风险-{uuid.uuid4().hex[:6]}",
        description="测试风险",
        impact_scope="brand",
        judgment_basis="测试判定依据",
        suggested_action="人工确认规则配置",
        rule_ids=[],
        rule_versions={},
        evidence_ids={"rule_ids": [], "run_ids": []},
        data_sufficiency="sufficient",
        confidence=0.9,
        statistics={},
        status="open",
        occurrence_count=1,
        first_detected_at=NOW,
        last_detected_at=NOW,
    )
    defaults.update(kwargs)
    issue = AutomationGovernanceIssue(brand_id=brand_id, **defaults)
    db.add(issue)
    db.commit()
    db.refresh(issue)
    return issue


@pytest.fixture(scope="module")
def brand(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 主品牌")
    with SessionLocal() as db:
        make_conflicting_rules(db, brand_id)
    return brand_id


@pytest.fixture(scope="module")
def other_brand(client, other_admin):
    auth, _ = other_admin
    return create_brand(auth, "P4-M24 另一组织品牌")


# ============================================================
# M24-A 巡检计划
# ============================================================


def test_01_create_schedule(client, admin, brand):
    auth, _ = admin
    resp = create_schedule_api(client, auth, brand, name="每日巡检", frequency="daily")
    assert_status(resp, 200)
    body = resp.json()
    assert body["created"] is True
    schedule = body["schedule"]
    assert schedule["brand_id"] == str(brand)
    assert schedule["status"] == "active"
    assert schedule["interval_minutes"] == 1440
    assert schedule["next_run_at"] is not None
    assert schedule["config_version"] == 1
    assert schedule["consecutive_failures"] == 0
    assert schedule["last_run_status"] is None


def test_02_duplicate_config_not_created_twice(client, admin, brand):
    auth, _ = admin
    first = create_schedule_api(client, auth, brand, name="重复配置", frequency="weekly")
    second = create_schedule_api(client, auth, brand, name="重复配置", frequency="weekly")
    assert_status(first, 200)
    assert_status(second, 200)
    assert first.json()["created"] is True
    assert second.json()["created"] is False
    assert first.json()["schedule"]["id"] == second.json()["schedule"]["id"]


def test_03_invalid_frequency_rejected(client, admin, brand):
    auth, _ = admin
    resp = create_schedule_api(client, auth, brand, frequency="every_minute")
    assert_status(resp, 422)
    assert error_code(resp) == "INVALID_FREQUENCY"


def test_04_invalid_window_days_rejected(client, admin, brand):
    auth, _ = admin
    resp = create_schedule_api(client, auth, brand, frequency="hourly", window_days=0)
    assert_status(resp, 422)
    assert error_code(resp) == "INVALID_WINDOW_DAYS"


def test_05_invalid_sla_policy_rejected(client, admin, brand):
    auth, _ = admin
    # 低于下限 / 高于上限都必须拒绝，避免品牌把时限压到无法人工处理
    too_small = create_schedule_api(
        client, auth, brand, frequency="every_6_hours", sla_policy={"critical": 0}
    )
    assert_status(too_small, 422)
    assert error_code(too_small) == "INVALID_SLA_HOURS"
    too_large = create_schedule_api(
        client, auth, brand, frequency="every_6_hours", sla_policy={"critical": 999}
    )
    assert_status(too_large, 422)
    assert error_code(too_large) == "INVALID_SLA_HOURS"
    unknown = create_schedule_api(
        client, auth, brand, frequency="every_6_hours", sla_policy={"urgent": 4}
    )
    assert_status(unknown, 422)
    assert error_code(unknown) == "UNKNOWN_SLA_LEVEL"
    ok = create_schedule_api(
        client, auth, brand, frequency="every_6_hours", sla_policy={"critical": 2, "high": 12}
    )
    assert_status(ok, 200)
    assert ok.json()["schedule"]["sla_policy"]["critical"] == 2
    assert ok.json()["schedule"]["sla_policy"]["medium"] == 72


def test_06_update_bumps_config_version(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 配置版本品牌")
    created = create_schedule_api(client, auth, brand_id, frequency="every_6_hours").json()
    schedule_id = created["schedule"]["id"]
    resp = client.patch(
        f"{API}/schedules/{schedule_id}",
        headers=auth,
        json={"window_days": 30, "name": "改为 30 天"},
    )
    assert_status(resp, 200)
    body = resp.json()
    assert body["window_days"] == 30
    assert body["name"] == "改为 30 天"
    assert body["config_version"] == created["schedule"]["config_version"] + 1
    # 仅改名称不属于配置变更，不得递增版本
    rename = client.patch(f"{API}/schedules/{schedule_id}", headers=auth, json={"name": "仅改名"})
    assert_status(rename, 200)
    assert rename.json()["name"] == "仅改名"
    assert rename.json()["config_version"] == body["config_version"]
    # 改成与同品牌其它计划完全相同的配置必须拒绝
    create_schedule_api(client, auth, brand_id, frequency="daily", window_days=21, name="同配置兄弟")
    dup = client.patch(
        f"{API}/schedules/{schedule_id}", headers=auth, json={"frequency": "daily", "window_days": 21}
    )
    assert dup.status_code == 409
    assert error_code(dup) == "DUPLICATE_SCHEDULE"


def test_07_update_never_touches_rules(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 不改规则品牌")
    with SessionLocal() as db:
        make_conflicting_rules(db, brand_id)
        before = db.execute(
            select(GrowthAutomationRule.status, GrowthAutomationRule.current_version)
            .where(GrowthAutomationRule.brand_id == brand_id)
            .order_by(GrowthAutomationRule.id)
        ).all()
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="hourly")
    resp = client.patch(f"{API}/schedules/{schedule_id}", headers=auth, json={"frequency": "weekly"})
    assert_status(resp, 200)
    assert_status(client.post(f"{API}/schedules/{schedule_id}/pause", headers=auth), 200)
    assert_status(client.post(f"{API}/schedules/{schedule_id}/run", headers=auth), 409)
    with SessionLocal() as db:
        after = db.execute(
            select(GrowthAutomationRule.status, GrowthAutomationRule.current_version)
            .where(GrowthAutomationRule.brand_id == brand_id)
            .order_by(GrowthAutomationRule.id)
        ).all()
    assert before == after


def test_08_pause_and_resume(client, admin, brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, brand, frequency="weekly")
    paused = client.post(f"{API}/schedules/{schedule_id}/pause", headers=auth)
    assert_status(paused, 200)
    assert paused.json()["status"] == "paused"
    resumed = client.post(f"{API}/schedules/{schedule_id}/resume", headers=auth)
    assert_status(resumed, 200)
    assert resumed.json()["status"] == "active"
    assert resumed.json()["next_run_at"] is not None


def test_09_paused_schedule_not_enqueued(client, admin, brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, brand, frequency="weekly", name="暂停不触发")
    with SessionLocal() as db:
        db.get(AutomationGovernanceSchedule, schedule_id).next_run_at = NOW - timedelta(minutes=5)
        db.commit()
    client.post(f"{API}/schedules/{schedule_id}/pause", headers=auth)
    with SessionLocal() as db:
        schedules_svc.enqueue_due(db)
        db.commit()
        runs = db.scalars(
            select(AutomationGovernanceScheduleRun).where(
                AutomationGovernanceScheduleRun.schedule_id == schedule_id
            )
        ).all()
    assert runs == []


def test_10_pause_cancels_pending_run(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 暂停取消品牌")
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="weekly", name="暂停取消")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        run, _ = schedules_svc.create_run(
            db, row, trigger="scheduled", requested_by="system", scheduled_for=NOW - timedelta(hours=1)
        )
        db.commit()
        run_id = run.id
    paused = client.post(f"{API}/schedules/{schedule_id}/pause", headers=auth)
    assert_status(paused, 200)
    with SessionLocal() as db:
        run = db.get(AutomationGovernanceScheduleRun, run_id)
        assert run.status == "cancelled"
        assert run.error_code == "SCHEDULE_PAUSED"


def test_11_brand_isolation(client, admin, other_admin, brand, other_brand):
    auth, _ = admin
    other_auth, _ = other_admin
    foreign_id = str(schedule_id_of(client, other_auth, other_brand, frequency="daily"))
    assert client.get(f"{API}/schedules/{foreign_id}", headers=auth).status_code in (403, 404)
    listing = client.get(f"{API}/schedules", headers=auth, params={"brand_id": str(brand)})
    assert_status(listing, 200)
    assert foreign_id not in [item["id"] for item in listing.json()["items"]]
    cross = create_schedule_api(client, auth, other_brand, frequency="daily")
    assert cross.status_code in (403, 404)


def test_12_outsider_cannot_read(client, outsider, brand):
    auth, _ = outsider
    resp = client.get(f"{API}/schedules", headers=auth, params={"brand_id": str(brand)})
    assert resp.status_code in (403, 404)


def test_13_viewer_read_only(client, viewer, brand):
    auth, user_id = viewer
    grant_brand(user_id, brand, "viewer")
    resp = create_schedule_api(client, auth, brand, frequency="daily")
    assert resp.status_code == 403
    listing = client.get(f"{API}/schedules", headers=auth, params={"brand_id": str(brand)})
    assert_status(listing, 200)


def test_14_read_has_no_side_effect(client, admin, brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, brand, frequency="daily", name="只读无副作用")
    with SessionLocal() as db:
        before = db.execute(
            select(
                AutomationGovernanceSchedule.updated_at,
                AutomationGovernanceSchedule.config_version,
                AutomationGovernanceSchedule.next_run_at,
            ).where(AutomationGovernanceSchedule.id == schedule_id)
        ).first()
    assert_status(client.get(f"{API}/schedules/{schedule_id}", headers=auth), 200)
    with SessionLocal() as db:
        after = db.execute(
            select(
                AutomationGovernanceSchedule.updated_at,
                AutomationGovernanceSchedule.config_version,
                AutomationGovernanceSchedule.next_run_at,
            ).where(AutomationGovernanceSchedule.id == schedule_id)
        ).first()
    assert before == after


# ============================================================
# M24-B 自动巡检 Worker
# ============================================================


@pytest.fixture(scope="module")
def worker_brand(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 巡检执行品牌")
    with SessionLocal() as db:
        make_conflicting_rules(db, brand_id)
    return brand_id


def test_15_worker_executes_due_schedule(client, admin, worker_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, worker_brand, frequency="hourly", name="Worker 巡检")
    with SessionLocal() as db:
        db.get(AutomationGovernanceSchedule, schedule_id).next_run_at = NOW - timedelta(minutes=1)
        db.commit()
        result = worker_svc.run_due_schedules(db, worker_id="test-worker")
        db.commit()
    assert result["enqueue"]["enqueued"] >= 1
    assert any(item["status"] == "succeeded" for item in result["executed"]), result
    succeeded_ids = {
        item["run_id"] for item in result["executed"] if item["status"] == "succeeded"
    }
    with SessionLocal() as db:
        schedule = db.get(AutomationGovernanceSchedule, schedule_id)
        assert schedule.last_run_status == "succeeded"
        assert schedule.last_success_scan_id is not None
        assert schedule.consecutive_failures == 0
        run = db.scalars(
            select(AutomationGovernanceScheduleRun)
            .where(
                AutomationGovernanceScheduleRun.schedule_id == schedule_id,
                AutomationGovernanceScheduleRun.status == "succeeded",
            )
            .order_by(AutomationGovernanceScheduleRun.finished_at.desc())
        ).first()
        assert run is not None
        assert str(run.id) in succeeded_ids
        assert run.scan_id is not None
        assert run.lease_token is None
        assert run.finished_at is not None
        assert run.attempts == 1


def test_16_worker_calls_m23_scan_service(client, admin, worker_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, worker_brand, frequency="daily", name="复用 M23")
    result = execute_once(schedule_id)
    assert result["status"] == "succeeded", result
    with SessionLocal() as db:
        schedule = db.get(AutomationGovernanceSchedule, schedule_id)
        scan = db.get(AutomationGovernanceScan, schedule.last_success_scan_id)
        assert scan is not None
        assert scan.executed_by.startswith("governance-worker:")
        assert scan.scan_status == "completed"
        assert scan.rule_count >= 2


def test_17_concurrent_run_protected(client, admin, worker_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, worker_brand, frequency="weekly", name="并发保护")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        run, _ = schedules_svc.create_run(
            db, row, trigger="scheduled", requested_by="system", scheduled_for=NOW - timedelta(hours=1)
        )
        db.commit()
        run_id = run.id
    resp = client.post(f"{API}/schedules/{schedule_id}/run", headers=auth)
    assert_status(resp, 409)
    assert error_code(resp) == "SCHEDULE_RUN_IN_PROGRESS"
    with SessionLocal() as db:
        claimed_a = [item.id for item in schedules_svc.claim_runs(db, worker_id="worker-a")]
        claimed_b = [item.id for item in schedules_svc.claim_runs(db, worker_id="worker-b")]
        db.commit()
    assert claimed_a.count(run_id) == 1
    assert run_id not in claimed_b


def test_18_paused_schedule_run_rejected(client, admin, worker_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, worker_brand, frequency="weekly", name="暂停拒绝")
    client.post(f"{API}/schedules/{schedule_id}/pause", headers=auth)
    resp = client.post(f"{API}/schedules/{schedule_id}/run", headers=auth)
    assert_status(resp, 409)
    assert error_code(resp) == "SCHEDULE_PAUSED"


def test_19_old_run_cannot_override_new_config(client, admin, worker_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, worker_brand, frequency="weekly", name="配置变更")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        run, _ = schedules_svc.create_run(
            db, row, trigger="scheduled", requested_by="system", scheduled_for=NOW - timedelta(hours=2)
        )
        db.commit()
        run_id = run.id
    assert_status(client.patch(f"{API}/schedules/{schedule_id}", headers=auth, json={"window_days": 7}), 200)
    with SessionLocal() as db:
        run = db.get(AutomationGovernanceScheduleRun, run_id)
        assert run.status == "cancelled"
        assert run.superseded is True
        assert run.error_code == "CONFIG_SUPERSEDED"
        assert all(item.id != run_id for item in schedules_svc.claim_runs(db, worker_id="test-worker"))
        db.commit()


def test_20_slot_idempotent(client, admin, worker_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, worker_brand, frequency="weekly", name="槽位幂等")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        slot = NOW - timedelta(hours=3)
        run, created = schedules_svc.create_run(
            db, row, trigger="scheduled", requested_by="system", scheduled_for=slot
        )
        again, created_again = schedules_svc.create_run(
            db, row, trigger="scheduled", requested_by="system", scheduled_for=slot
        )
        db.commit()
        same_id = run.id == again.id
    assert created is True and created_again is False
    assert same_id


def test_21_scan_failure_records_scan_failed_change(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 失败品牌")
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="hourly", name="失败巡检")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        # 规则 ID 不存在 → M23 扫描服务返回 404，执行失败
        row.scope_rule_ids = [str(uuid.uuid4())]
        row.scan_scope = "rules"
        db.commit()
    result = execute_once(schedule_id)
    assert result["status"] == "failed", result
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        assert row.last_run_status == "failed"
        assert row.consecutive_failures >= 1
        assert db.scalars(
            select(AutomationGovernanceChange).where(
                AutomationGovernanceChange.brand_id == brand_id,
                AutomationGovernanceChange.change_type == "scan_failed",
            )
        ).all()
        assert not db.scalar(
            select(AutomationGovernanceChange.id).where(
                AutomationGovernanceChange.brand_id == brand_id,
                AutomationGovernanceChange.change_type == "resolved",
            )
        )
        run = db.get(AutomationGovernanceScheduleRun, uuid.UUID(result["run_id"]))
        assert run.status == "failed"
        assert run.attempts == 1
        assert run.error_code == "SCAN_FAILED"
        assert run.lease_token is None
        assert run.scan_id is None


def test_22_failure_exceeds_retry_limit(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 重试上限品牌")
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="hourly", name="重试上限")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        row.scope_rule_ids = [str(uuid.uuid4())]
        row.scan_scope = "rules"
        db.commit()
        run, _ = schedules_svc.create_run(
            db, row, trigger="scheduled", requested_by="system", scheduled_for=NOW - timedelta(minutes=5)
        )
        db.commit()
        run_id = run.id
        for _ in range(3):
            claimed = schedules_svc.claim_runs(db, worker_id="test-worker")
            target = next((item for item in claimed if item.id == run_id), None)
            assert target is not None, "失败执行应可重试领取"
            worker_svc.execute_run(db, target, worker_id="test-worker")
            db.commit()
        final = db.get(AutomationGovernanceScheduleRun, run_id)
        assert final.status == "abandoned"
        assert final.attempts == 3
        assert db.get(AutomationGovernanceSchedule, schedule_id).consecutive_failures == 3


def test_23_manual_retry_of_abandoned_run(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 人工恢复品牌")
    with SessionLocal() as db:
        make_conflicting_rules(db, brand_id)
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="hourly", name="人工恢复")
    with SessionLocal() as db:
        run = AutomationGovernanceScheduleRun(
            schedule_id=schedule_id,
            brand_id=brand_id,
            config_version=1,
            config_snapshot={"window_days": 14, "timezone_offset_minutes": 480},
            scheduled_for=NOW - timedelta(hours=2),
            trigger="scheduled",
            status="abandoned",
            attempts=3,
            error_code="SCAN_FAILED",
            error_message="测试失败",
        )
        db.add(run)
        db.commit()
        abandoned_id = run.id
    resp = client.post(f"{API}/schedule-runs/{abandoned_id}/retry", headers=auth)
    assert_status(resp, 200)
    body = resp.json()
    assert body["source_run_id"] == str(abandoned_id)
    with SessionLocal() as db:
        assert db.get(AutomationGovernanceScheduleRun, abandoned_id).status == "abandoned"
    again = client.post(f"{API}/schedule-runs/{body['run']['id']}/retry", headers=auth)
    assert again.status_code == 409


def test_24_worker_restart_recovery(client, admin, worker_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, worker_brand, frequency="weekly", name="重启恢复")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        run, _ = schedules_svc.create_run(
            db, row, trigger="scheduled", requested_by="system", scheduled_for=NOW - timedelta(hours=4)
        )
        run.status = "running"
        run.attempts = 1
        run.lease_token = "expired"
        run.lease_expires_at = NOW - timedelta(minutes=30)
        db.commit()
        run_id = run.id
        result = worker_svc.recover_stale_runs(db)
        db.commit()
    assert result["recovered"] >= 1
    with SessionLocal() as db:
        run = db.get(AutomationGovernanceScheduleRun, run_id)
        assert run.status == "pending"
        assert run.lease_token is None
        assert any(item.id == run_id for item in schedules_svc.claim_runs(db, worker_id="test-worker"))
        db.commit()


def test_25_restart_exceed_limit_abandoned(client, admin, worker_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, worker_brand, frequency="weekly", name="重启超限")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        run, _ = schedules_svc.create_run(
            db, row, trigger="scheduled", requested_by="system", scheduled_for=NOW - timedelta(hours=6)
        )
        run.status = "running"
        run.attempts = 3
        run.lease_token = "expired"
        run.lease_expires_at = NOW - timedelta(minutes=30)
        db.commit()
        run_id = run.id
        worker_svc.recover_stale_runs(db)
        db.commit()
        run = db.get(AutomationGovernanceScheduleRun, run_id)
        assert run.status == "abandoned"
        assert run.error_code == "LEASE_EXPIRED"


def test_26_run_history_and_api(client, admin, worker_brand):
    auth, _ = admin
    listing = client.get(
        f"{API}/schedule-runs", headers=auth, params={"brand_id": str(worker_brand), "page_size": 100}
    )
    assert_status(listing, 200)
    body = listing.json()
    assert body["total"] >= 5
    assert "succeeded" in {item["status"] for item in body["items"]}
    detail = client.get(f"{API}/schedule-runs/{body['items'][0]['id']}", headers=auth)
    assert_status(detail, 200)
    assert detail.json()["schedule_id"] == body["items"][0]["schedule_id"]
    other = client.get(
        f"{API}/schedule-runs/{body['items'][0]['id']}", headers=(register(client, "临时账号")[0])
    )
    assert other.status_code in (403, 404)


# ============================================================
# M24-C 风险变化识别
# ============================================================


@pytest.fixture(scope="module")
def change_brand(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 变化识别品牌")
    with SessionLocal() as db:
        make_conflicting_rules(db, brand_id)
    return brand_id


def test_27_new_risk_change(client, admin, change_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, change_brand, frequency="daily", name="新风险")
    result = execute_once(schedule_id)
    assert result["status"] == "succeeded", result
    assert result["change_counts"].get("new", 0) >= 1
    with SessionLocal() as db:
        change = db.scalars(
            select(AutomationGovernanceChange).where(
                AutomationGovernanceChange.brand_id == change_brand,
                AutomationGovernanceChange.change_type == "new",
            )
        ).first()
        assert change is not None
        assert change.current_level in ("critical", "high", "medium", "low")
        assert change.issue_id is not None
        assert change.evidence["scan_id"]
        assert change.fingerprint
        assert change.dedup_key
        # 关联的是 M23 稳定风险指纹，而不是标题
        issue = db.get(AutomationGovernanceIssue, change.issue_id)
        assert issue.fingerprint == change.fingerprint


def test_28_persistent_risk_change(client, admin, change_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, change_brand, frequency="daily", name="持续风险")
    result = execute_once(schedule_id)
    assert result["status"] == "succeeded", result
    assert result["change_counts"].get("persistent", 0) >= 1


def test_29_repeat_scan_no_duplicate_change(client, admin, change_brand):
    auth, _ = admin
    schedule_id = schedule_id_of(client, auth, change_brand, frequency="daily", name="重复扫描")
    first = execute_once(schedule_id)
    second = execute_once(schedule_id)
    assert first["status"] == "succeeded", first
    assert second["status"] == "succeeded", second
    with SessionLocal() as db:
        duplicates = db.execute(
            text(
                "SELECT dedup_key, count(*) FROM automation_governance_changes "
                "GROUP BY dedup_key HAVING count(*) > 1"
            )
        ).all()
    assert duplicates == []


def test_30_resolved_never_closes_issue(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 风险消失品牌")
    with SessionLocal() as db:
        make_conflicting_rules(db, brand_id)
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="daily", name="消失巡检")
    assert execute_once(schedule_id)["status"] == "succeeded"
    with SessionLocal() as db:
        issues = db.scalars(
            select(AutomationGovernanceIssue).where(AutomationGovernanceIssue.brand_id == brand_id)
        ).all()
        assert issues
        issue_ids = [issue.id for issue in issues]
        # 风险来源规则被人工删除（模拟治理完成），但问题状态必须保持，等待人工在 M23 关闭
        db.execute(
            delete(GrowthAutomationRun).where(GrowthAutomationRun.brand_id == brand_id)
        )
        db.execute(delete(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == brand_id))
        db.commit()
    result = execute_once(schedule_id)
    assert result["status"] == "succeeded", result
    with SessionLocal() as db:
        for issue_id in issue_ids:
            issue = db.get(AutomationGovernanceIssue, issue_id)
            assert issue.status in ("open", "acknowledged", "investigating")
        resolved = db.scalars(
            select(AutomationGovernanceChange).where(
                AutomationGovernanceChange.issue_id.in_(issue_ids),
                AutomationGovernanceChange.change_type == "resolved",
            )
        ).all()
        for change in resolved:
            assert change.evidence.get("reason")
            assert change.evidence.get("previous_scan_id")


def test_31_insufficient_evidence_no_resolved(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 证据不足品牌")
    with SessionLocal() as db:
        issue = make_issue(db, brand_id, risk_level="high", status="open")
        issue_id = issue.id
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="daily", name="证据不足")
    assert execute_once(schedule_id)["status"] == "succeeded"
    with SessionLocal() as db:
        assert (
            db.scalar(
                select(AutomationGovernanceChange.id).where(
                    AutomationGovernanceChange.issue_id == issue_id,
                    AutomationGovernanceChange.change_type == "resolved",
                )
            )
            is None
        )
        assert db.get(AutomationGovernanceIssue, issue_id).status == "open"


def test_32_partial_scope_no_resolved(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 范围不完整品牌")
    with SessionLocal() as db:
        rule_ids = make_conflicting_rules(db, brand_id)
        issue = make_issue(db, brand_id, risk_level="high", status="open")
        issue_id = issue.id
    schedule_id = schedule_id_of(
        client, auth, brand_id, frequency="daily", name="范围受限", rule_ids=[str(rule_ids[0])]
    )
    result = execute_once(schedule_id)
    assert result["status"] == "succeeded", result
    with SessionLocal() as db:
        assert (
            db.scalar(
                select(AutomationGovernanceChange.id).where(
                    AutomationGovernanceChange.issue_id == issue_id,
                    AutomationGovernanceChange.change_type == "resolved",
                )
            )
            is None
        )
        assert db.get(AutomationGovernanceIssue, issue_id).status == "open"


def test_33_reopened_risk(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 重新出现品牌")
    with SessionLocal() as db:
        make_conflicting_rules(db, brand_id)
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="daily", name="重新出现")
    assert execute_once(schedule_id)["status"] == "succeeded"
    with SessionLocal() as db:
        issue = db.scalars(
            select(AutomationGovernanceIssue).where(AutomationGovernanceIssue.brand_id == brand_id)
        ).first()
        assert issue is not None
        issue_id = issue.id
        # 人工判定为误报（M23 状态机：dismissed）
        issue.status = "dismissed"
        db.commit()
    result = execute_once(schedule_id)
    assert result["status"] == "succeeded", result
    with SessionLocal() as db:
        issue = db.get(AutomationGovernanceIssue, issue_id)
        # M24 不得擅自把误报风险重新打开或改写人工判定
        assert issue.status == "dismissed"
        # 也不会把误报当成"风险消失"或重新生成新风险变化
        types = {
            row.change_type
            for row in db.scalars(
                select(AutomationGovernanceChange).where(
                    AutomationGovernanceChange.brand_id == brand_id,
                    AutomationGovernanceChange.issue_id == issue_id,
                )
            ).all()
        }
        assert "resolved" not in types
        assert "reopened" not in types
        # 规则未被 M24 自动改动
        assert all(
            rule.status == "active"
            for rule in db.scalars(
                select(GrowthAutomationRule).where(GrowthAutomationRule.brand_id == brand_id)
            ).all()
        )


def test_34_rule_version_captured_in_evidence(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 版本证据品牌")
    with SessionLocal() as db:
        rules = make_conflicting_rules(db, brand_id)
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="daily", name="版本证据")
    first = execute_once(schedule_id)
    assert first["status"] == "succeeded", first
    with SessionLocal() as db:
        changes = db.scalars(
            select(AutomationGovernanceChange).where(
                AutomationGovernanceChange.brand_id == brand_id,
            )
        ).all()
        assert changes
        for change in changes:
            assert change.current_rule_versions is not None
            assert change.previous_rule_versions is not None
            assert set(change.current_rule_versions) == {str(r) for r in rules}
        issue = db.scalars(
            select(AutomationGovernanceIssue).where(AutomationGovernanceIssue.brand_id == brand_id)
        ).first()
        # M23 扫描快照记录了规则版本，证据链可追溯到规则版本
        scan = db.get(AutomationGovernanceScan, issue.first_scan_id)
        assert scan.ruleset_snapshot
        assert all(int(v) == 1 for v in scan.ruleset_snapshot.values())
        scan_id = scan.id
        # 提升版本：规则快照与风险变化证据都必须体现
        for rule_id in rules:
            db.get(GrowthAutomationRule, rule_id).current_version = 2
        db.commit()
    result = execute_once(schedule_id)
    assert result["status"] == "succeeded", result
    with SessionLocal() as db:
        latest = db.get(AutomationGovernanceScan, uuid.UUID(result["scan_id"]))
        # 新扫描快照记录了新的规则版本，旧扫描快照保持原值（历史不可覆盖）
        assert all(int(v) == 2 for v in latest.ruleset_snapshot.values())
        previous = db.get(AutomationGovernanceScan, scan_id)
        assert all(int(v) == 1 for v in previous.ruleset_snapshot.values())
        # 变化证据中携带规则版本
        changes = db.scalars(
            select(AutomationGovernanceChange).where(
                AutomationGovernanceChange.brand_id == brand_id,
                AutomationGovernanceChange.scan_id == latest.id,
            )
        ).all()
        assert changes
        assert any(c.current_rule_versions for c in changes)
        assert any(c.evidence.get("scan_id") == str(latest.id) for c in changes)


def test_35_change_api_and_brand_isolation(client, admin, other_admin, change_brand):
    auth, _ = admin
    other_auth, _ = other_admin
    listing = client.get(f"{API}/changes", headers=auth, params={"brand_id": str(change_brand)})
    assert_status(listing, 200)
    body = listing.json()
    assert body["total"] >= 1
    change_id = body["items"][0]["id"]
    detail = client.get(f"{API}/changes/{change_id}", headers=auth)
    assert_status(detail, 200)
    assert detail.json()["change_type"]
    assert client.get(f"{API}/changes/{change_id}", headers=other_auth).status_code in (403, 404)
    filtered = client.get(
        f"{API}/changes",
        headers=auth,
        params={"brand_id": str(change_brand), "change_type": "new"},
    )
    assert_status(filtered, 200)
    assert all(item["change_type"] == "new" for item in filtered.json()["items"])
    bad = client.get(f"{API}/changes", headers=auth, params={"change_type": "nope"})
    assert_status(bad, 422)


# ============================================================
# M24-D / M24-E 通知与订阅
# ============================================================


def notifications_for(brand_id: uuid.UUID, user_id: str | None = None):
    with SessionLocal() as db:
        stmt = select(AutomationGovernanceNotification).where(
            AutomationGovernanceNotification.brand_id == brand_id
        )
        if user_id:
            stmt = stmt.where(
                AutomationGovernanceNotification.recipient_user_id == uuid.UUID(user_id)
            )
        return db.scalars(stmt.order_by(AutomationGovernanceNotification.created_at)).all()


def test_36_new_risk_notification(client, admin, change_brand):
    auth, user_id = admin
    rows = notifications_for(change_brand, user_id)
    assert rows
    types = {row.notification_type for row in rows}
    assert types & {"new_risk", "escalated_risk", "persistent_risk", "reopened_risk"}
    row = next(r for r in rows if r.notification_type in RISK_NOTIFICATION_TYPES)
    assert row.status in ("sent", "read")
    assert row.sent_at is not None
    assert row.target_path.startswith("/growth-automation/governance")
    payload = row.payload
    assert payload["brand_id"] == str(change_brand)
    assert payload["risk_level"]
    assert payload["risk_type"]
    assert payload["issue_id"]
    assert "rule_versions" in payload
    assert "evidence_summary" in payload
    assert payload["first_detected_at"]
    assert payload["suggested_action"] is not None
    # 不包含凭证类敏感内容
    blob = f"{row.title}{row.body}{payload}".lower()
    for secret in ("password", "secret", "api_key", "token"):
        assert secret not in blob


def test_37_notification_dedup_across_runs(client, admin, change_brand):
    auth, user_id = admin
    before = len(notifications_for(change_brand, user_id))
    schedule_id = schedule_id_of(client, auth, change_brand, frequency="daily", name="通知去重")
    assert execute_once(schedule_id)["status"] == "succeeded"
    assert execute_once(schedule_id)["status"] == "succeeded"
    after = notifications_for(change_brand, user_id)
    with SessionLocal() as db:
        keys = [row.dedup_key for row in after]
        assert len(keys) == len(set(keys))
    # 静默窗口内不得因重复扫描重复轰炸
    assert len(after) - before <= 2


def test_38_delivery_failure_retry(client, admin, change_brand):
    auth, user_id = admin
    with SessionLocal() as db:
        row = AutomationGovernanceNotification(
            brand_id=change_brand,
            recipient_user_id=uuid.UUID(user_id),
            notification_type="risk_persistent",
            severity="high",
            title="投递失败重试测试",
            body="",
            payload={},
            target_path="/growth-automation/governance",
            dedup_key=f"retry-{uuid.uuid4().hex}",
            status="failed",
            attempts=1,
            delivery_error="simulated",
        )
        db.add(row)
        db.commit()
        row_id = row.id
    with SessionLocal() as db:
        notify_svc.deliver_pending(db)
        db.commit()
        row = db.get(AutomationGovernanceNotification, row_id)
        assert row.status == "sent"
        assert row.attempts == 2
        assert row.sent_at is not None
        assert row.delivery_error is None


def test_39_read_acknowledge_dismiss(client, admin, change_brand):
    auth, _ = admin
    listing = client.get(
        f"{API}/notifications", headers=auth, params={"brand_id": str(change_brand)}
    )
    assert_status(listing, 200)
    body = listing.json()
    assert body["total"] >= 1
    ids = [item["id"] for item in body["items"]]
    assert len(ids) >= 1
    assert_status(client.post(f"{API}/notifications/{ids[0]}/read", headers=auth), 200)
    assert client.get(f"{API}/notifications/{ids[0]}", headers=auth).json()["status"] == "read"
    # 已读之后不可再忽略；已读可确认
    ack = client.post(f"{API}/notifications/{ids[0]}/acknowledge", headers=auth)
    assert_status(ack, 200)
    assert ack.json()["status"] == "acknowledged"
    # 另建一条通知验证忽略与终态保护
    with SessionLocal() as db:
        row = AutomationGovernanceNotification(
            brand_id=change_brand,
            recipient_user_id=uuid.UUID(admin[1]),
            notification_type="persistent_risk",
            severity="medium",
            title="M24 忽略测试",
            body="",
            payload={"brand_id": str(change_brand)},
            target_path="/growth-automation/governance",
            dedup_key=f"dismiss-{uuid.uuid4().hex}",
            status="sent",
            sent_at=NOW,
        )
        db.add(row)
        db.commit()
        dismiss_id = row.id
    dismissed = client.post(f"{API}/notifications/{dismiss_id}/dismiss", headers=auth)
    assert_status(dismissed, 200)
    assert dismissed.json()["status"] == "dismissed"
    # 终态不可重复处理
    again = client.post(f"{API}/notifications/{dismiss_id}/acknowledge", headers=auth)
    assert_status(again, 409)
    assert error_code(again) == "INVALID_NOTIFICATION_STATE"


def test_40_notification_brand_isolation_and_404(client, admin, other_admin, change_brand):
    auth, _ = admin
    other_auth, _ = other_admin
    listing = client.get(
        f"{API}/notifications", headers=auth, params={"brand_id": str(change_brand)}
    )
    notification_id = listing.json()["items"][0]["id"]
    assert client.get(f"{API}/notifications/{notification_id}", headers=other_auth).status_code in (403, 404)
    assert (
        client.post(f"{API}/notifications/{notification_id}/read", headers=other_auth).status_code
        in (403, 404)
    )
    # 他人通知不可见（仅本人接收人可读）
    other_view = client.get(
        f"{API}/notifications", headers=other_auth, params={"brand_id": str(change_brand)}
    )
    assert other_view.status_code in (403, 404) or notification_id not in [
        item["id"] for item in other_view.json()["items"]
    ]


def test_41_outsider_gets_no_brand_notification(client, outsider, change_brand, admin):
    auth, user_id = outsider
    own = client.get(f"{API}/notifications", headers=auth, params={"brand_id": str(change_brand)})
    assert own.status_code in (403, 404) or own.json()["total"] == 0
    assert notifications_for(change_brand, user_id) == []
    auth_admin, admin_id = admin
    grant_brand(user_id, change_brand, "viewer")
    rows = notifications_for(change_brand, admin_id)
    assert rows
    # 加入品牌后也只能看到自己的通知（历史通知不会补发）
    assert notifications_for(change_brand, user_id) == []


def test_42_quiet_window_suppresses_repeat(client, admin, change_brand):
    auth, user_id = admin
    with SessionLocal() as db:
        issue = db.scalars(
            select(AutomationGovernanceIssue).where(
                AutomationGovernanceIssue.brand_id == change_brand,
                AutomationGovernanceIssue.status.in_(("open", "reopened", "investigating")),
            )
        ).first()
        assert issue is not None
        schedule = db.scalars(
            select(AutomationGovernanceSchedule)
            .where(AutomationGovernanceSchedule.brand_id == change_brand)
            .order_by(AutomationGovernanceSchedule.created_at.desc())
        ).first()
        before = db.scalar(
            select(func.count()).select_from(AutomationGovernanceNotification).where(
                AutomationGovernanceNotification.issue_id == issue.id,
                AutomationGovernanceNotification.recipient_user_id == uuid.UUID(user_id),
            )
        )
        counts = notify_svc.notify_changes(
            db,
            schedule=schedule,
            run_id=None,
            scan=None,
            changes=[
                type(
                    "Change",
                    (),
                    {
                        "change_type": "persistent",
                        "issue_id": issue.id,
                        "fingerprint": issue.fingerprint,
                        "risk_type": issue.risk_type,
                        "current_level": issue.risk_level,
                        "previous_level": issue.risk_level,
                        "brand_id": change_brand,
                        "previous_rule_versions": {},
                        "current_rule_versions": {},
                        "id": uuid.uuid4(),
                    },
                )()
            ],
        )
        db.commit()
        after = db.scalar(
            select(func.count()).select_from(AutomationGovernanceNotification).where(
                AutomationGovernanceNotification.issue_id == issue.id,
                AutomationGovernanceNotification.recipient_user_id == uuid.UUID(user_id),
            )
        )
    assert counts["created"] == 0
    assert counts["suppressed"] >= 1
    assert before == after


def test_43_critical_escalation_breaks_quiet_window(client, admin):
    auth, user_id = admin
    brand_id = create_brand(auth, "P4-M24 升级突破静默品牌")
    grant_brand(user_id, brand_id, "admin")
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="daily", name="升级突破")
    with SessionLocal() as db:
        issue = make_issue(db, brand_id, risk_level="high", first_detected_at=NOW)
        schedule = db.get(AutomationGovernanceSchedule, schedule_id)
        # 同一问题的历史升级通知可能来自扫描链路，清空以保证本用例聚焦静默规则
        db.query(AutomationGovernanceNotification).filter(
            AutomationGovernanceNotification.brand_id == brand_id,
        ).delete(synchronize_session=False)
        db.flush()
        issue.risk_level = "critical"
        db.commit()
        issue_id = issue.id
        fingerprint = issue.fingerprint
        risk_type = issue.risk_type

        def escalated(change_id):
            return type(
                "Change",
                (),
                {
                    "change_type": "escalated",
                    "issue_id": issue_id,
                    "fingerprint": fingerprint,
                    "risk_type": risk_type,
                    "current_level": "critical",
                    "previous_level": "high",
                    "brand_id": brand_id,
                    "previous_rule_versions": {},
                    "current_rule_versions": {},
                    "scan_id": None,
                    "id": change_id,
                },
            )()

        # 先在同一问题上制造一条普通风险通知，使其进入静默窗口
        first = notify_svc.notify_changes(
            db, schedule=schedule, run_id=None, scan=None, changes=[escalated(uuid.uuid4())]
        )
        db.commit()
        assert first["created"] >= 1
        # 静默窗口内的 critical 升级仍必须送达
        second_change = uuid.uuid4()
        second = notify_svc.notify_changes(
            db, schedule=schedule, run_id=None, scan=None, changes=[escalated(second_change)]
        )
        db.commit()
        assert second["created"] >= 1
        # 仍然幂等：同一升级事件不重复创建
        again = notify_svc.notify_changes(
            db, schedule=schedule, run_id=None, scan=None, changes=[escalated(second_change)]
        )
        db.commit()
        assert again["created"] == 0
    rows = notifications_for(brand_id, user_id)
    assert len([r for r in rows if r.notification_type == "escalated_risk"]) == 2


def test_44_subscription_defaults_and_put(client, admin, change_brand):
    auth, user_id = admin
    resp = client.get(f"{API}/subscriptions", headers=auth, params={"brand_id": str(change_brand)})
    assert_status(resp, 200)
    body = resp.json()
    effective = body["effective"]
    assert effective["risk_levels"] == ["critical", "high", "medium"]
    assert effective["quiet_window_minutes"] > 0
    assert effective["scope"] in ("system_default", "brand_default", "user")
    assert body["defaults"]["risk_levels"] == ["critical", "high", "medium"]
    assert body["sla_policy_default"]["critical"] == 4
    updated = client.put(
        f"{API}/subscriptions",
        headers=auth,
        json={
            "brand_id": str(change_brand),
            "risk_levels": ["critical", "high"],
            "persistent_enabled": False,
            "quiet_window_minutes": 720,
        },
    )
    assert_status(updated, 200)
    sub = updated.json()["subscription"]
    assert sub["risk_levels"] == ["critical", "high"]
    assert sub["persistent_enabled"] is False
    assert sub["quiet_window_minutes"] == 720
    with SessionLocal() as db:
        row = db.scalars(
            select(AutomationGovernanceSubscription).where(
                AutomationGovernanceSubscription.brand_id == change_brand,
                AutomationGovernanceSubscription.user_id == uuid.UUID(user_id),
            )
        ).first()
        assert row is not None
        assert row.scope == "user"
        subscription_id = row.id
    detail = client.get(f"{API}/subscriptions/{subscription_id}", headers=auth)
    assert_status(detail, 200)
    assert detail.json()["id"] == str(subscription_id)
    # 修改后再次读取生效订阅
    again = client.get(f"{API}/subscriptions", headers=auth, params={"brand_id": str(change_brand)})
    assert again.json()["effective"]["risk_levels"] == ["critical", "high"]
    assert again.json()["effective"]["scope"] == "user"


def test_45_cannot_unsubscribe_required_levels(client, admin, change_brand):
    auth, _ = admin
    resp = client.put(
        f"{API}/subscriptions",
        headers=auth,
        json={"brand_id": str(change_brand), "risk_levels": ["medium"]},
    )
    assert_status(resp, 422)
    assert error_code(resp) == "REQUIRED_RISK_LEVEL"
    too_long = client.put(
        f"{API}/subscriptions",
        headers=auth,
        json={"brand_id": str(change_brand), "quiet_window_minutes": 99999},
    )
    assert_status(too_long, 422)


def test_46_subscription_does_not_grant_access(client, outsider, brand):
    auth, user_id = outsider
    resp = client.put(
        f"{API}/subscriptions",
        headers=auth,
        json={"brand_id": str(brand), "risk_levels": ["critical", "high"]},
    )
    assert resp.status_code in (403, 404)
    own = client.get(f"{API}/notifications", headers=auth, params={"brand_id": str(brand)})
    assert own.status_code in (403, 404) or own.json()["total"] == 0
    assert client.get(f"{API}/schedules", headers=auth, params={"brand_id": str(brand)}).status_code in (403, 404)


def test_47_viewer_cannot_modify_others_subscription(client, viewer, admin, brand):
    viewer_auth, viewer_id = viewer
    admin_auth, admin_id = admin
    with SessionLocal() as db:
        row = AutomationGovernanceSubscription(
            brand_id=brand,
            user_id=uuid.UUID(admin_id),
            scope="user",
            enabled=True,
            risk_levels=["critical", "high"],
            risk_types=[],
            persistent_enabled=True,
            scan_failed_enabled=True,
            sla_due_soon_enabled=True,
            sla_overdue_enabled=True,
            resolved_enabled=False,
            quiet_window_minutes=360,
            created_by=admin_id,
            updated_by=admin_id,
        )
        db.add(row)
        db.commit()
        admin_sub_id = row.id
    resp = client.put(
        f"{API}/subscriptions",
        headers=viewer_auth,
        json={"brand_id": str(brand), "target_user_id": admin_id, "persistent_enabled": False},
    )
    assert resp.status_code == 403
    with SessionLocal() as db:
        assert db.get(AutomationGovernanceSubscription, admin_sub_id).persistent_enabled is True


def test_48_scan_failed_notification(client, admin):
    auth, user_id = admin
    brand_id = create_brand(auth, "P4-M24 失败通知品牌")
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="hourly", name="失败通知")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        row.scope_rule_ids = [str(uuid.uuid4())]
        row.scan_scope = "rules"
        db.commit()
    assert execute_once(schedule_id)["status"] == "failed"
    rows = notifications_for(brand_id, user_id)
    assert any(r.notification_type == "scan_failed" for r in rows)
    assert all(r.status in ("sent", "read", "acknowledged") for r in rows)
    with SessionLocal() as db:
        run = db.scalars(
            select(AutomationGovernanceScheduleRun)
            .where(AutomationGovernanceScheduleRun.schedule_id == schedule_id)
            .order_by(AutomationGovernanceScheduleRun.scheduled_for.desc())
        ).first()
        assert run is not None
        # 失败执行记录了 scan_failed 变化与通知计数
        assert run.change_counts.get("scan_failed", 0) >= 1
        assert run.notification_counts.get("created", 0) >= 1


def test_49_consecutive_failure_alert_dedup(client, admin):
    auth, user_id = admin
    brand_id = create_brand(auth, "P4-M24 连续失败品牌")
    schedule_id = schedule_id_of(client, auth, brand_id, frequency="hourly", name="连续失败")
    with SessionLocal() as db:
        row = db.get(AutomationGovernanceSchedule, schedule_id)
        row.scope_rule_ids = [str(uuid.uuid4())]
        row.scan_scope = "rules"
        db.commit()
    results = [execute_once(schedule_id) for _ in range(2)]
    assert [r["status"] for r in results] == ["failed", "failed"]
    rows = notifications_for(brand_id, user_id)
    failed_rows = [r for r in rows if r.notification_type == "scan_failed"]
    consecutive = [r for r in rows if r.notification_type == "consecutive_failure"]
    # 每次失败一条 scan_failed（不同执行），连续失败提醒只发一次
    assert len(failed_rows) == 2
    assert len(consecutive) == 1
    assert consecutive[0].payload["consecutive_failures"] == 2
    with SessionLocal() as db:
        assert db.get(AutomationGovernanceSchedule, schedule_id).consecutive_failures == 2


# ============================================================
# M24-F SLA 与升级提醒
# ============================================================


@pytest.fixture(scope="module")
def sla_brand(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 SLA 品牌")
    with SessionLocal() as db:
        for level in ("critical", "high", "medium", "low"):
            make_issue(
                db,
                brand_id,
                risk_level=level,
                risk_type=f"sla_{level}",
                first_detected_at=NOW - timedelta(hours=2),
            )
    return brand_id


def test_50_default_sla_hours_by_level(client, admin, sla_brand):
    auth, _ = admin
    resp = client.get(f"{API}/sla/overview", headers=auth, params={"brand_id": str(sla_brand)})
    assert_status(resp, 200)
    body = resp.json()
    assert body["default_policy"]["critical"] == 4
    assert body["default_policy"]["high"] == 24
    assert body["default_policy"]["medium"] == 72
    assert body["policy"]["low"] is not None
    assert body["open_issue_count"] == 4
    issues = client.get(f"{API}/sla/issues", headers=auth, params={"brand_id": str(sla_brand)})
    assert_status(issues, 200)
    by_level = {item["risk_level"]: item for item in issues.json()["items"]}
    assert by_level["critical"]["sla_hours"] == 4
    assert by_level["high"]["sla_hours"] == 24
    assert by_level["medium"]["sla_hours"] == 72
    assert by_level["critical"]["deadline_at"] is not None


def test_51_brand_can_override_sla_policy(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 SLA 覆盖品牌")
    with SessionLocal() as db:
        # critical 覆盖为 12h，已过 10h → 落在 80% 之后 → due_soon
        make_issue(db, brand_id, risk_level="critical", first_detected_at=NOW - timedelta(hours=10))
    create_schedule_api(
        client, auth, brand_id, frequency="daily", sla_policy={"critical": 12, "high": 48}
    )
    resp = client.get(f"{API}/sla/overview", headers=auth, params={"brand_id": str(brand_id)})
    assert_status(resp, 200)
    policy = resp.json()["policy"]
    assert policy["critical"] == 12
    assert policy["high"] == 48
    assert policy["medium"] == 72
    issues = client.get(
        f"{API}/sla/issues", headers=auth, params={"brand_id": str(brand_id), "bucket": "due_soon"}
    )
    assert_status(issues, 200)
    assert issues.json()["items"][0]["sla_hours"] == 12


def test_52_due_soon_bucket(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 即将超期品牌")
    with SessionLocal() as db:
        # critical 4h，已过 3.5h → 剩余 0.5h，落在 80% 之后 → due_soon
        make_issue(db, brand_id, risk_level="critical", first_detected_at=NOW - timedelta(hours=3, minutes=40))
        # critical 4h，已过 1h → on_track
        make_issue(db, brand_id, risk_level="critical", first_detected_at=NOW - timedelta(hours=1))
    issues = client.get(
        f"{API}/sla/issues", headers=auth, params={"brand_id": str(brand_id), "bucket": "due_soon"}
    )
    assert_status(issues, 200)
    assert issues.json()["total"] == 1
    track = client.get(
        f"{API}/sla/issues", headers=auth, params={"brand_id": str(brand_id), "bucket": "on_track"}
    )
    assert track.json()["total"] == 1
    bad = client.get(f"{API}/sla/issues", headers=auth, params={"brand_id": str(brand_id), "bucket": "x"})
    assert_status(bad, 422)


def test_53_overdue_bucket(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 已超期品牌")
    with SessionLocal() as db:
        make_issue(db, brand_id, risk_level="high", first_detected_at=NOW - timedelta(hours=30))
    issues = client.get(
        f"{API}/sla/issues", headers=auth, params={"brand_id": str(brand_id), "bucket": "overdue"}
    )
    assert_status(issues, 200)
    item = issues.json()["items"][0]
    assert item["overdue"] is True
    assert item["remaining_seconds"] < 0
    overview = client.get(f"{API}/sla/overview", headers=auth, params={"brand_id": str(brand_id)})
    assert overview.json()["counts"]["overdue"] == 1


def test_54_sla_reminder_emitted_and_dedup(client, admin):
    auth, user_id = admin
    brand_id = create_brand(auth, "P4-M24 SLA 提醒品牌")
    with SessionLocal() as db:
        make_issue(db, brand_id, risk_level="high", first_detected_at=NOW - timedelta(hours=30))
    with SessionLocal() as db:
        first = sla_svc.emit_sla_reminders(db, brand_id=brand_id)
        db.commit()
        second = sla_svc.emit_sla_reminders(db, brand_id=brand_id)
        db.commit()
    assert first["created"] >= 1
    assert second["created"] == 0
    assert second["suppressed"] >= 1
    rows = [r for r in notifications_for(brand_id, user_id) if r.notification_type == "sla_overdue"]
    assert len(rows) == 1
    assert rows[0].payload["issue_url"].startswith("/growth-automation/governance")
    assert rows[0].payload["deadline_at"]


def test_55_closed_issue_not_reminded(client, admin):
    auth, user_id = admin
    brand_id = create_brand(auth, "P4-M24 关闭不提醒品牌")
    with SessionLocal() as db:
        issue = make_issue(
            db, brand_id, risk_level="critical", first_detected_at=NOW - timedelta(hours=48)
        )
        issue_id = issue.id
    with SessionLocal() as db:
        assert sla_svc.emit_sla_reminders(db, brand_id=brand_id)["created"] >= 1
        db.commit()
    # 人工在 M23 正式状态机关闭问题
    with SessionLocal() as db:
        db.get(AutomationGovernanceIssue, issue_id).status = "resolved"
        db.commit()
        assert sla_svc.emit_sla_reminders(db, brand_id=brand_id)["created"] == 0
        db.commit()
    issues = client.get(
        f"{API}/sla/issues", headers=auth, params={"brand_id": str(brand_id)}
    )
    assert issues.json()["total"] == 0


def test_56_reopened_issue_resumes_reminders(client, admin):
    auth, user_id = admin
    brand_id = create_brand(auth, "P4-M24 重新提醒品牌")
    with SessionLocal() as db:
        issue = make_issue(db, brand_id, risk_level="critical", first_detected_at=NOW - timedelta(hours=48))
        issue_id = issue.id
    with SessionLocal() as db:
        assert sla_svc.emit_sla_reminders(db, brand_id=brand_id)["created"] >= 1
        db.commit()
        assert sla_svc.emit_sla_reminders(db, brand_id=brand_id)["created"] == 0  # 同窗口去重
        issue = db.get(AutomationGovernanceIssue, issue_id)
        issue.status = "resolved"
        db.commit()
        assert sla_svc.emit_sla_reminders(db, brand_id=brand_id)["created"] == 0  # 已关闭不再提醒
        issue = db.get(AutomationGovernanceIssue, issue_id)
        issue.status = "reopened"
        db.commit()
        assert sla_svc.emit_sla_reminders(db, brand_id=brand_id)["created"] == 0  # 仍在重复间隔内
        # 模拟进入下一个重复提醒窗口：历史提醒已过期，不再阻塞新窗口
        db.query(AutomationGovernanceNotification).filter(
            AutomationGovernanceNotification.brand_id == brand_id,
            AutomationGovernanceNotification.notification_type == "sla_overdue",
        ).delete()
        db.commit()
        assert sla_svc.emit_sla_reminders(db, brand_id=brand_id)["created"] >= 1
        db.commit()
        assert sla_svc.emit_sla_reminders(db, brand_id=brand_id)["created"] == 0
        db.commit()
    types = {r.notification_type for r in notifications_for(brand_id, user_id)}
    assert "sla_overdue" in types
    # 关闭状态保持不变：只提醒，不自动治理
    with SessionLocal() as db:
        assert db.get(AutomationGovernanceIssue, issue_id).status == "reopened"
    types = {r.notification_type for r in notifications_for(brand_id, user_id)}
    assert "sla_overdue" in types


def test_57_sla_does_not_mutate_issue(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 SLA 无副作用品牌")
    with SessionLocal() as db:
        issue = make_issue(db, brand_id, risk_level="critical", first_detected_at=NOW - timedelta(hours=48))
        issue_id = issue.id
        rule_id = make_rule(db, brand_id)
        make_run(db, brand_id, rule_id)
    with SessionLocal() as db:
        before = db.execute(
            select(
                AutomationGovernanceIssue.status,
                AutomationGovernanceIssue.risk_level,
                AutomationGovernanceIssue.remediation_task_id,
            ).where(AutomationGovernanceIssue.id == issue_id)
        ).first()
        rule_before = db.execute(
            select(GrowthAutomationRule.status, GrowthAutomationRule.current_version).where(
                GrowthAutomationRule.id == rule_id
            )
        ).first()
    with SessionLocal() as db:
        sla_svc.emit_sla_reminders(db, brand_id=brand_id)
        db.commit()
        after = db.execute(
            select(
                AutomationGovernanceIssue.status,
                AutomationGovernanceIssue.risk_level,
                AutomationGovernanceIssue.remediation_task_id,
            ).where(AutomationGovernanceIssue.id == issue_id)
        ).first()
        rule_after = db.execute(
            select(GrowthAutomationRule.status, GrowthAutomationRule.current_version).where(
                GrowthAutomationRule.id == rule_id
            )
        ).first()
    assert before == after
    assert rule_before == rule_after
    assert after[2] is None


# ============================================================
# 回归：M23 治理扫描与问题状态机
# ============================================================


def test_58_m23_governance_api_still_works(client, admin, brand):
    auth, _ = admin
    listing = client.get(
        "/api/v1/growth-automation/governance/issues", headers=auth, params={"brand_id": str(brand)}
    )
    assert_status(listing, 200)
    scan = client.post(
        "/api/v1/growth-automation/governance/scans",
        headers=auth,
        json={"brand_id": str(brand), "window_days": 14},
    )
    assert_status(scan, 200)
    body = scan.json()
    assert body["scan_status"] == "completed"
    issues = client.get(
        "/api/v1/growth-automation/governance/issues",
        headers=auth,
        params={"brand_id": str(brand)},
    ).json()["items"]
    assert issues
    issue_id = issues[0]["id"]
    ack = client.post(
        f"/api/v1/growth-automation/governance/issues/{issue_id}/review",
        headers=auth,
        json={"decision": "accept_risk", "note": "M24 回归确认"},
    )
    assert ack.status_code in (200, 409)


def test_59_m23_issue_state_machine_unchanged(client, admin):
    auth, _ = admin
    brand_id = create_brand(auth, "P4-M24 状态机回归品牌")
    with SessionLocal() as db:
        issue = make_issue(db, brand_id, risk_level="high", status="open")
        issue_id = issue.id
    resp = client.post(
        f"/api/v1/growth-automation/governance/issues/{issue_id}/review",
        headers=auth,
        json={"decision": "accept_risk", "note": "回归"},
    )
    assert_status(resp, 200)
    assert resp.json()["status"] == "acknowledged"
    with SessionLocal() as db:
        history = db.scalars(
            select(AutomationGovernanceIssueHistory).where(
                AutomationGovernanceIssueHistory.issue_id == issue_id
            )
        ).all()
        assert any(row.to_status == "acknowledged" for row in history)
    # 确认后 SLA 已确认长期未处理分支可识别
    with SessionLocal() as db:
        issue = db.get(AutomationGovernanceIssue, issue_id)
        issue.first_detected_at = NOW - timedelta(hours=48)
        db.commit()
        state = sla_svc.sla_state(db, issue, sla_svc.resolve_sla_policy(db, brand_id), current=NOW)
        assert state["status"] == "acknowledged"
        assert state["acknowledged_at"] is not None
        assert state["bucket"] in ("overdue", "stale_acknowledged")


def test_60_alerting_overview(client, admin, brand):
    auth, _ = admin
    resp = client.get(f"{API}/alerting-overview", headers=auth, params={"brand_id": str(brand)})
    assert_status(resp, 200)
    body = resp.json()
    assert body["schedule_count"] >= 1
    assert "sla_counts" in body
    assert body["unread_notification_count"] >= 0
    assert body["change_type_labels"]["new"]
    assert body["notification_status_labels"]["pending"]


def test_61_m17_worker_regression(client):
    from app.worker.queue import WorkerSettings

    names = {func.__name__ for func in WorkerSettings.functions}
    assert {"dispatch_due_automation_events", "dispatch_due_automation_runs"} <= names
    assert {"run_governance_schedules", "recover_stale_governance_runs"} <= names
    cron_names = {job.coroutine.__name__ for job in WorkerSettings.cron_jobs}
    assert "run_governance_schedules" in cron_names
    assert WorkerSettings.max_tries >= 3


def test_62_m23_scan_regression_after_m24(client, admin, brand):
    auth, _ = admin
    before = client.get(
        "/api/v1/growth-automation/governance/issues", headers=auth, params={"brand_id": str(brand)}
    ).json()["total"]
    with SessionLocal() as db:
        count_before = db.scalar(
            select(func.count()).select_from(GrowthAutomationRule).where(
                GrowthAutomationRule.brand_id == brand
            )
        )
    schedule_id = schedule_id_of(client, auth, brand, frequency="daily", name="回归扫描")
    assert execute_once(schedule_id)["status"] == "succeeded"
    after = client.get(
        "/api/v1/growth-automation/governance/issues", headers=auth, params={"brand_id": str(brand)}
    ).json()["total"]
    with SessionLocal() as db:
        count_after = db.scalar(
            select(func.count()).select_from(GrowthAutomationRule).where(
                GrowthAutomationRule.brand_id == brand
            )
        )
    assert count_after == count_before
    assert after >= before
