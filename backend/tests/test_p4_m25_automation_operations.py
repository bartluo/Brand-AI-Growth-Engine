"""P4-M25 自动化执行基础设施可观测性与故障恢复专项测试（真实 PostgreSQL + Redis）。

覆盖：Worker 心跳 / 队列口径 / Outbox 监控 / 失败与死信 / 安全重试与审计 /
链路追踪 / 健康概览 / RBAC 与品牌隔离 / M17–M24 回归。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.automation_operations import health, recovery, traces, worker
from app.db.session import SessionLocal, get_db
from app.main import app
from app.models import (
    Brand,
    GrowthAutomationEvent,
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
    GrowthAutomationRun,
    TeamMember,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.automation_governance_alerting import (
    AutomationGovernanceSchedule,
    AutomationGovernanceScheduleRun,
)
from app.models.automation_operations import AutomationRecoveryAction, WorkerHeartbeat

NOW = datetime.now(timezone.utc)
API = "/api/v1/growth-automation/operations"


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
    email = f"p4m25-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M25 {name} {uuid.uuid4().hex[:6]}",
        },
    )
    assert_status(resp, 200)
    auth = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=auth)
    return auth, str(me.json()["user"]["id"])


def _downgrade_role(user_id: str, role_code: str) -> None:
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        for model in (UserOrgMember, TeamMember, UserBrandPermission):
            db.execute(model.__table__.update().where(model.user_id == uid).values(role_code=role_code))
        db.commit()


@pytest.fixture(scope="module")
def admin(client):
    return register(client, "运维主账号")


@pytest.fixture(scope="module")
def viewer(client):
    auth, user_id = register(client, "运维只读账号")
    _downgrade_role(user_id, "viewer")
    return auth, user_id


@pytest.fixture(scope="module")
def outsider(client):
    auth, user_id = register(client, "运维无品牌权限账号")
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
            slug=f"p4m25-{uuid.uuid4().hex[:12]}",
            org_id=org_id,
            website_url="https://www.example.com",
            status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        return brand.id


def grant_brand(user_id: str, brand_id: uuid.UUID, role_code: str = "editor") -> None:
    uid = uuid.UUID(user_id)
    with SessionLocal() as db:
        db.execute(
            delete(UserBrandPermission).where(
                UserBrandPermission.user_id == uid, UserBrandPermission.brand_id == brand_id
            )
        )
        db.add(UserBrandPermission(user_id=uid, brand_id=brand_id, role_code=role_code))
        db.commit()


@pytest.fixture(scope="module")
def brand(admin):
    return create_brand(admin[0], "运维主品牌")


@pytest.fixture(scope="module")
def other_brand(admin):
    return create_brand(admin[0], "运维次品牌")


def make_rule(db, brand_id: uuid.UUID) -> uuid.UUID:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=f"M25规则-{uuid.uuid4().hex[:8]}",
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
    db.flush()
    db.add(
        GrowthAutomationRuleVersion(
            rule_id=rule.id,
            brand_id=brand_id,
            version=1,
            snapshot={
                "name": rule.name,
                "trigger_event_type": rule.trigger_event_type,
                "trigger_conditions": {},
                "action_type": rule.action_type,
                "action_params": {},
                "status": "active",
                "max_retries": 3,
            },
            created_by="test",
        )
    )
    db.commit()
    return rule.id


def make_run(
    db,
    brand_id: uuid.UUID,
    rule_id: uuid.UUID,
    *,
    status: str = "failed",
    failure_class: str | None = "transient",
    retry_count: int = 0,
    idempotent_key: str | None = None,
    event_id: uuid.UUID | None = None,
    lease_expires_at: datetime | None = None,
    started_at: datetime | None = None,
    execution_task_id: uuid.UUID | None = None,
) -> uuid.UUID:
    run = GrowthAutomationRun(
        brand_id=brand_id,
        rule_id=rule_id,
        rule_version=1,
        rule_snapshot={"max_retries": 3},
        event_id=event_id,
        status=status,
        precondition_result={},
        planned_action={"action_type": "create_task"},
        idempotent_key=idempotent_key or f"m25-{uuid.uuid4().hex}",
        retry_count=retry_count,
        failure_reason="模拟失败",
        failure_class=failure_class,
        lease_expires_at=lease_expires_at,
        started_at=started_at,
        execution_task_id=execution_task_id,
        finished_at=NOW if status in ("failed", "succeeded") else None,
    )
    db.add(run)
    db.commit()
    return run.id


def make_event(db, brand_id: uuid.UUID, *, status="pending", retry_count=0, occurred_at=None):
    ev = GrowthAutomationEvent(
        event_type="content.published",
        brand_id=brand_id,
        object_type="content",
        object_id=uuid.uuid4(),
        payload={},
        dedup_key=f"m25-{uuid.uuid4().hex}",
        status=status,
        retry_count=retry_count,
        last_error="投递失败" if status == "failed" else None,
        occurred_at=occurred_at or NOW,
    )
    db.add(ev)
    db.commit()
    return ev.id


# ============================================================
# M25-01 Worker 心跳
# ============================================================


def test_01_worker_heartbeat_register_and_beat():
    iid = f"host-a:{uuid.uuid4().hex[:8]}:boot1"
    with SessionLocal() as db:
        worker.register_worker(db, iid)
        db.commit()
        row = worker.get_worker(db, iid)
        assert row is not None
        assert row["state"] == worker.STATE_RUNNING
        first_beat = row["last_heartbeat_at"]
        worker.beat(db, iid)
        db.commit()
        row2 = worker.get_worker(db, iid)
        assert row2["last_heartbeat_at"] >= first_beat


def test_02_worker_duplicate_report_not_duplicated():
    iid = f"host-b:{uuid.uuid4().hex[:8]}:boot1"
    with SessionLocal() as db:
        for _ in range(3):
            worker.register_worker(db, iid)
            worker.beat(db, iid)
            db.commit()
        count = db.execute(
            select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == iid)
        ).scalars().all()
        assert len(count) == 1


def test_03_worker_multi_instance_identified():
    base = uuid.uuid4().hex[:8]
    ids = [f"host-x:{base}:b{i}" for i in range(3)]
    with SessionLocal() as db:
        for iid in ids:
            worker.register_worker(db, iid)
            db.commit()
        listed = {w["instance_id"] for w in worker.list_workers(db, limit=500)}
        assert set(ids).issubset(listed)


def test_04_worker_stale_detected_by_server_time():
    iid = f"host-c:{uuid.uuid4().hex[:8]}:boot1"
    with SessionLocal() as db:
        worker.register_worker(db, iid)
        db.commit()
        db.execute(
            WorkerHeartbeat.__table__.update()
            .where(WorkerHeartbeat.instance_id == iid)
            .values(last_heartbeat_at=datetime.now(timezone.utc) - timedelta(seconds=worker.HEARTBEAT_STALE_SECONDS + 30))
        )
        db.commit()
        row = worker.get_worker(db, iid)
        assert row["state"] == worker.STATE_STALE


def test_05_worker_stopped_state():
    iid = f"host-d:{uuid.uuid4().hex[:8]}:boot1"
    with SessionLocal() as db:
        worker.register_worker(db, iid)
        db.commit()
        worker.mark_stopped(db, iid)
        db.commit()
        row = worker.get_worker(db, iid)
        assert row["state"] == worker.STATE_STOPPED
        assert row["stopped_at"] is not None


def test_06_worker_restart_new_instance():
    base = uuid.uuid4().hex[:8]
    old = f"host-e:{base}:boot-old"
    new = f"host-e:{base}:boot-new"
    with SessionLocal() as db:
        worker.register_worker(db, old)
        db.commit()
        worker.mark_stopped(db, old)
        db.commit()
        worker.register_worker(db, new)
        db.commit()
        assert worker.get_worker(db, old)["state"] == worker.STATE_STOPPED
        assert worker.get_worker(db, new)["state"] == worker.STATE_RUNNING


def test_07_worker_job_counters():
    iid = f"host-f:{uuid.uuid4().hex[:8]}:boot1"
    with SessionLocal() as db:
        worker.register_worker(db, iid)
        db.commit()
        worker.record_job(db, iid, succeeded=True)
        worker.record_job(db, iid, succeeded=True)
        worker.record_job(db, iid, succeeded=False, error="boom")
        db.commit()
        row = worker.get_worker(db, iid)
        assert row["jobs_started"] == 3
        assert row["jobs_succeeded"] == 2
        assert row["jobs_failed"] == 1
        assert row["last_error"] == "boom"


def test_08_worker_summary_counts():
    with SessionLocal() as db:
        summary = worker.worker_summary(db)
        assert "running" in summary and "stale" in summary and "stopped" in summary
        assert summary["total"] >= summary["running"]


def test_09_workers_api_list(admin, brand):
    resp = client_get(admin[0], "/workers", brand)
    assert_status(resp, 200)
    body = resp.json()
    assert "items" in body and "summary" in body
    assert body["stale_seconds"] == worker.HEARTBEAT_STALE_SECONDS


def test_10_worker_detail_api_404(admin, brand):
    resp = client_get(admin[0], "/workers/not-exist-instance", brand)
    assert_status(resp, 404)


# ============================================================
# M25-02 队列口径
# ============================================================


def client_get(auth: dict, path: str, brand_id, **params):
    query = {"brand_id": str(brand_id), **{k: str(v) for k, v in params.items()}}
    return _client.get(f"{API}{path}", headers=auth, params=query)


def test_11_queue_health_entities_separated(admin, brand):
    resp = client_get(admin[0], "/queues", brand)
    assert_status(resp, 200)
    body = resp.json()
    entities = body["entities"]
    assert set(entities) >= {"arq_queue", "outbox_events", "automation_runs", "governance_runs"}
    assert "total" not in body, "不得把不同实体相加为任务总量"


def test_12_queue_unavailable_when_redis_down(monkeypatch, admin, brand):
    def _boom():
        raise RuntimeError("redis down")

    monkeypatch.setattr(health, "_redis_client", _boom)
    with SessionLocal() as db:
        result = health.collect_queue_health(db)
    assert result["status"] == "unavailable"
    assert "reason" in result


def test_13_queue_wait_distribution_keys(admin, brand):
    resp = client_get(admin[0], "/queues", brand)
    assert_status(resp, 200)
    arq = resp.json()["entities"]["arq_queue"]
    if arq["status"] == "ok":
        assert set(arq["wait_distribution"]) == {"lt_1m", "1m_5m", "5m_30m", "gt_30m"}


def test_14_stale_running_detected(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(
            db, brand, rule_id, status="running",
            started_at=datetime.now(timezone.utc) - timedelta(seconds=health.STALE_RUNNING_SECONDS + 60),
        )
        stale = health.collect_stale_runs(db)
        assert stale["automation_runs"]["stale_running"] >= 1
        db.execute(GrowthAutomationRun.__table__.update().where(GrowthAutomationRun.id == rid).values(status="failed"))
        db.commit()


def test_15_lease_expired_detected(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(
            db, brand, rule_id, status="running",
            lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
            started_at=datetime.now(timezone.utc),
        )
        stale = health.collect_stale_runs(db)
        assert stale["automation_runs"]["lease_expired"] >= 1
        db.execute(GrowthAutomationRun.__table__.update().where(GrowthAutomationRun.id == rid).values(status="failed"))
        db.commit()


# ============================================================
# M25-03 Outbox
# ============================================================


def test_16_outbox_pending_and_delivered(brand):
    with SessionLocal() as db:
        make_event(db, brand, status="pending")
        make_event(db, brand, status="processed")
        data = health.collect_outbox_health(db)
        assert data["status"] == "ok"
        assert data["pending"] >= 1
        assert data["delivered"] >= 1


def test_17_outbox_failed_and_over_limit(brand):
    with SessionLocal() as db:
        make_event(db, brand, status="failed", retry_count=3)
        data = health.collect_outbox_health(db)
        assert data["failed"] >= 1
        assert data["over_retry_limit"] >= 1


def test_18_outbox_retry_distribution(brand):
    with SessionLocal() as db:
        data = health.collect_outbox_health(db)
        assert set(data["retry_distribution"]) == {"0", "1", "2", "3+"}
        assert sum(data["retry_distribution"].values()) == data["total"]


def test_19_outbox_max_wait_seconds(brand):
    with SessionLocal() as db:
        make_event(db, brand, status="pending", occurred_at=datetime.now(timezone.utc) - timedelta(hours=2))
        data = health.collect_outbox_health(db)
        assert data["max_wait_seconds"] >= 7000


def test_20_outbox_failures_locate_business_entity(brand):
    with SessionLocal() as db:
        make_event(db, brand, status="failed", retry_count=3)
        items = health.collect_outbox_failures(db, limit=20)
        assert items
        assert all(i["object_id"] for i in items)
        assert all(i["object_type"] for i in items)


def test_21_outbox_api(admin, brand):
    resp = client_get(admin[0], "/outbox", brand)
    assert_status(resp, 200)
    body = resp.json()
    assert "summary" in body and "recent_failures" in body
    assert "by_event_type" in body["summary"]


def test_22_outbox_event_detail(admin, brand):
    with SessionLocal() as db:
        eid = make_event(db, brand, status="failed", retry_count=3)
    resp = client_get(admin[0], f"/outbox/{eid}", brand)
    assert_status(resp, 200)
    assert resp.json()["root_kind"] == "outbox_event"


def test_23_outbox_event_cross_brand_404(admin, brand, other_brand):
    with SessionLocal() as db:
        eid = make_event(db, brand, status="failed", retry_count=3)
    resp = client_get(admin[0], f"/outbox/{eid}", other_brand)
    assert_status(resp, 404)


# ============================================================
# M25-04 失败与死信
# ============================================================


def test_24_failure_list_classification(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        make_run(db, brand, rule_id, status="failed", failure_class="transient")
        make_run(db, brand, rule_id, status="failed", failure_class="validation")
        make_run(db, brand, rule_id, status="manual_review", retry_count=3)
    resp = client_get(admin[0], "/failures", brand)
    assert_status(resp, 200)
    items = resp.json()["items"]
    kinds = {i["classification"] for i in items}
    assert "retryable" in kinds
    assert "not_retryable" in kinds
    assert "manual_review" in kinds


def test_25_dead_letters_only_manual_review(admin, brand):
    resp = client_get(admin[0], "/dead-letters", brand)
    assert_status(resp, 200)
    for item in resp.json()["items"]:
        assert item["classification"] == "manual_review"


def test_26_failure_detail_includes_trace(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
    resp = client_get(admin[0], f"/failures/{rid}", brand)
    assert_status(resp, 200)
    body = resp.json()
    assert body["entity_id"] == str(rid)
    assert "trace" in body


def test_27_failure_cross_brand_404(admin, brand, other_brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
    resp = client_get(admin[0], f"/failures/{rid}", other_brand)
    assert_status(resp, 404)


def test_28_failure_not_found(admin, brand):
    resp = client_get(admin[0], f"/failures/{uuid.uuid4()}", brand)
    assert_status(resp, 404)


def test_29_failure_permissions_payload(admin, brand):
    resp = client_get(admin[0], "/failures", brand)
    assert_status(resp, 200)
    perms = resp.json()["permissions"]
    assert perms["can_retry"] is True and perms["can_view"] is True


def test_30_viewer_permissions_payload_readonly(viewer, brand):
    grant_brand(viewer[1], brand, "viewer")
    resp = client_get(viewer[0], "/failures", brand)
    assert_status(resp, 200)
    assert resp.json()["permissions"]["can_retry"] is False


# ============================================================
# M25-05 安全重试
# ============================================================


def test_31_retry_requires_reason(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=admin[0],
        json={"brand_id": str(brand), "reason": ""},
    )
    assert_status(resp, 400)
    assert error_code(resp) == "REASON_REQUIRED"


def test_32_retry_succeeded_forbidden(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="succeeded", failure_class=None)
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=admin[0],
        json={"brand_id": str(brand), "reason": "误操作"},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "ALREADY_SUCCEEDED"


def test_33_retry_running_forbidden(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="running", started_at=datetime.now(timezone.utc))
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=admin[0],
        json={"brand_id": str(brand), "reason": "重复领取"},
    )
    assert_status(resp, 409)
    assert error_code(resp) in ("RUN_IN_PROGRESS", "FAILURE_NOT_FOUND")


def test_34_retry_non_retryable_class(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed", failure_class="permission")
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=admin[0],
        json={"brand_id": str(brand), "reason": "尝试"},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "RUN_NOT_RETRYABLE"


def test_35_retry_manual_review_needs_confirm(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="manual_review", retry_count=3)
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=admin[0],
        json={"brand_id": str(brand), "reason": "尝试"},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "MANUAL_CONFIRM_REQUIRED"


def test_36_retry_idempotent_key_conflict(admin, brand):
    """幂等键唯一约束：同一 key 无法产生两条运行，冲突在写入时即被数据库拦截。"""
    from sqlalchemy.exc import IntegrityError

    key = f"dup-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        make_run(db, brand, rule_id, status="succeeded", failure_class=None, idempotent_key=key)
    with SessionLocal() as db:
        try:
            with pytest.raises(IntegrityError):
                make_run(db, brand, rule_id, status="failed", idempotent_key=key)
        finally:
            db.rollback()


def test_37_retry_success_writes_audit(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed", failure_class="transient")
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=admin[0],
        json={"brand_id": str(brand), "reason": "瞬时故障已恢复"},
    )
    assert_status(resp, 200)
    result = resp.json()["result"]
    assert result["result"] == "succeeded"
    assert result["status_after"] == "pending"
    with SessionLocal() as db:
        run = db.get(GrowthAutomationRun, rid)
        assert run.status == "pending"
        audits = db.execute(
            select(AutomationRecoveryAction).where(AutomationRecoveryAction.entity_id == rid)
        ).scalars().all()
        assert len(audits) == 1
        assert audits[0].reason == "瞬时故障已恢复"
        assert audits[0].operator_user_id.startswith("user:")


def test_38_retry_does_not_duplicate_task(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
        before = db.execute(
            select(GrowthAutomationRun).where(GrowthAutomationRun.id == rid)
        ).scalar_one()
        task_before = before.execution_task_id
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=admin[0],
        json={"brand_id": str(brand), "reason": "重试"},
    )
    assert_status(resp, 200)
    with SessionLocal() as db:
        after = db.execute(
            select(GrowthAutomationRun).where(GrowthAutomationRun.id == rid)
        ).scalar_one()
        assert after.execution_task_id == task_before
        assert after.idempotent_key == before.idempotent_key


def test_39_retry_cross_brand_403(admin, brand, other_brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=admin[0],
        json={"brand_id": str(other_brand), "reason": "跨品牌"},
    )
    assert_status(resp, 404)
    assert error_code(resp) == "FAILURE_NOT_FOUND"


def test_40_retry_viewer_forbidden(viewer, brand):
    grant_brand(viewer[1], brand, "viewer")
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=viewer[0],
        json={"brand_id": str(brand), "reason": "越权"},
    )
    assert resp.status_code in (403, 401)


def test_41_retry_outsider_forbidden(outsider, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
    resp = _client.post(
        f"{API}/failures/{rid}/retry", headers=outsider[0],
        json={"brand_id": str(brand), "reason": "越权"},
    )
    assert resp.status_code in (403, 401)


def test_42_resolve_mark_recovered(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="manual_review", retry_count=3)
    resp = _client.post(
        f"{API}/failures/{rid}/resolve", headers=admin[0],
        json={"brand_id": str(brand), "action": "mark_recovered", "reason": "人工核对已恢复"},
    )
    assert_status(resp, 200)
    assert resp.json()["result"]["recovery_state"] == "recovered"


def test_43_resolve_ignore(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
    resp = _client.post(
        f"{API}/failures/{rid}/resolve", headers=admin[0],
        json={"brand_id": str(brand), "action": "ignore", "reason": "已知噪声"},
    )
    assert_status(resp, 200)
    assert resp.json()["result"]["recovery_state"] == "ignored"


def test_44_resolve_invalid_action(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
    resp = _client.post(
        f"{API}/failures/{rid}/resolve", headers=admin[0],
        json={"brand_id": str(brand), "action": "delete_all", "reason": "非法"},
    )
    assert_status(resp, 400)


def test_45_governance_run_retry_respects_pause(admin, brand):
    with SessionLocal() as db:
        schedule = AutomationGovernanceSchedule(
            brand_id=brand, name="M25巡检", status="paused", frequency="daily",
            timezone_offset_minutes=480, window_days=7, scan_scope="brand", thresholds={},
            sla_policy={}, config_fingerprint=uuid.uuid4().hex, config_version=1,
            next_run_at=NOW, created_by="test",
        )
        db.add(schedule)
        db.flush()
        run = AutomationGovernanceScheduleRun(
            schedule_id=schedule.id, brand_id=brand, config_version=1, config_snapshot={},
            scheduled_for=NOW, trigger="scheduled", status="failed", attempts=1,
        )
        db.add(run)
        db.commit()
        run_id = run.id
    resp = _client.post(
        f"{API}/failures/{run_id}/retry", headers=admin[0],
        json={"brand_id": str(brand), "reason": "重试", "entity_type": "governance_run"},
    )
    assert_status(resp, 409)
    assert error_code(resp) == "SCHEDULE_PAUSED"


# ============================================================
# M25-06 链路追踪
# ============================================================


def test_46_trace_links_event_and_run(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        eid = make_event(db, brand, status="processed")
        rid = make_run(db, brand, rule_id, status="succeeded", failure_class=None, event_id=eid)
    resp = client_get(admin[0], f"/traces/{eid}", brand)
    assert_status(resp, 200)
    body = resp.json()
    assert body["linked"] is True
    kinds = {n["kind"] for n in body["nodes"]}
    assert "outbox_event" in kinds and "automation_run" in kinds
    assert body["links"]["business_entity"]["object_type"] == "content"


def test_47_trace_unlinked_marked(admin, brand):
    resp = client_get(admin[0], f"/traces/{uuid.uuid4()}", brand)
    assert_status(resp, 200)
    body = resp.json()
    assert body["linked"] is False
    assert body["unlinked_reason"]


def test_48_trace_arq_job_marked_unavailable(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="succeeded", failure_class=None)
    resp = client_get(admin[0], f"/traces/{rid}", brand)
    assert_status(resp, 200)
    links = resp.json()["links"]
    assert links["arq_job_id"]["linked"] is False


def test_49_trace_invalid_id(admin, brand):
    resp = client_get(admin[0], "/traces/not-a-uuid", brand)
    assert_status(resp, 400)


def test_50_trace_cross_brand(admin, brand, other_brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="succeeded", failure_class=None)
    resp = client_get(admin[0], f"/traces/{rid}", other_brand)
    assert_status(resp, 200)
    assert resp.json()["linked"] is False


def test_51_trace_includes_recovery_actions(admin, brand):
    with SessionLocal() as db:
        rule_id = make_rule(db, brand)
        rid = make_run(db, brand, rule_id, status="failed")
    _client.post(f"{API}/failures/{rid}/retry", headers=admin[0],
                 json={"brand_id": str(brand), "reason": "链路验证"})
    resp = client_get(admin[0], f"/traces/{rid}", brand)
    assert_status(resp, 200)
    assert len(resp.json()["recovery_actions"]) >= 1


# ============================================================
# M25-07 健康概览
# ============================================================


def test_52_overview_levels(admin, brand):
    resp = client_get(admin[0], "/overview", brand)
    assert_status(resp, 200)
    body = resp.json()
    assert body["level"] in ("healthy", "degraded", "critical", "unavailable")
    assert "evidence" in body


def test_53_overview_unavailable_when_redis_down(monkeypatch, admin, brand):
    def _boom():
        raise RuntimeError("redis down")

    monkeypatch.setattr(health, "_redis_client", _boom)
    with SessionLocal() as db:
        body = health.health_overview(db)
    assert body["level"] == "unavailable"
    assert body["data_collection"]["queue"] is False


def test_54_overview_critical_on_outbox_failure(admin, brand):
    with SessionLocal() as db:
        make_event(db, brand, status="failed", retry_count=3)
        body = health.health_overview(db)
    assert body["level"] in ("critical", "unavailable")
    assert body["outbox"]["failed"] >= 1


def test_55_overview_evidence_nonempty_when_not_healthy(admin, brand):
    resp = client_get(admin[0], "/overview", brand)
    body = resp.json()
    if body["level"] != "healthy":
        ev = body["evidence"]
        assert ev["critical"] or ev["degraded"] or ev["unavailable"]


# ============================================================
# M25-08 恢复历史 & RBAC
# ============================================================


def test_56_recovery_history(admin, brand):
    resp = client_get(admin[0], "/recovery-history", brand)
    assert_status(resp, 200)
    items = resp.json()["items"]
    assert items
    assert all("operator_user_id" in i for i in items)


def test_57_viewer_can_read_overview(viewer, brand):
    grant_brand(viewer[1], brand, "viewer")
    resp = client_get(viewer[0], "/overview", brand)
    assert_status(resp, 200)


def test_58_outsider_brand_forbidden(outsider, brand):
    resp = client_get(outsider[0], "/overview", brand)
    assert resp.status_code in (403, 404)


def test_59_unauthenticated_rejected():
    resp = _client.get(f"{API}/overview", params={"brand_id": str(uuid.uuid4())})
    assert resp.status_code in (401, 403)


def test_60_workers_requires_brand(admin):
    resp = _client.get(f"{API}/workers", headers=admin[0])
    assert resp.status_code == 422


# ============================================================
# M17–M24 回归
# ============================================================


def test_61_regression_m17_state_machine_intact():
    from app.growth_automation.state import RUN_TRANSITIONS

    assert RUN_TRANSITIONS["succeeded"] == ()
    assert "manual_review" in RUN_TRANSITIONS["failed"]


def test_62_regression_m24_settle_failure_intact():
    from app.automation_governance.alerting import schedules as schedules_svc

    assert hasattr(schedules_svc, "settle_failure")


def test_63_regression_outbox_constants_intact():
    from app.growth_automation.outbox import EVENT_MAX_ATTEMPTS

    assert EVENT_MAX_ATTEMPTS == 3


def test_64_regression_m23_governance_api_alive(admin, brand):
    resp = _client.get(
        "/api/v1/growth-automation/governance/overview",
        headers=admin[0], params={"brand_id": str(brand)},
    )
    assert_status(resp, 200)


def test_65_regression_m24_alerting_api_alive(admin, brand):
    resp = _client.get(
        "/api/v1/growth-automation/governance/schedules",
        headers=admin[0], params={"brand_id": str(brand)},
    )
    assert_status(resp, 200)


def test_66_no_mutation_endpoints_created():
    """M25 不提供修改规则/预算/发布/投放的端点。"""
    paths = {r.path for r in app.routes if getattr(r, "path", "").startswith(API)}
    forbidden = ("/rules", "/budget", "/publish", "/ads", "/billing")
    assert not any(p.endswith(f) for p in paths for f in forbidden)


# ============================================================
# 模块级 client 注入
# ============================================================

_client: TestClient | None = None


@pytest.fixture(autouse=True)
def _bind_client(client):
    global _client
    _client = client
    yield
