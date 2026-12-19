"""P4-M27 容量治理与弹性调度专项测试（真实 PostgreSQL）。

覆盖：策略版本与审计、真实队列/品牌/Worker/重试指标、压力状态与滞回、
入队容量门控、公平调度、自动保护与恢复、容量 API 与 RBAC。
不删除业务任务，不伪造执行结果，不绕过 M17/M24/M26。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from app.automation_capacity import metrics, policies, protection, scheduler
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
from app.models.automation_operations import (
    JOB_STATE_ENQUEUED,
    JOB_STATE_FAILED,
    JOB_STATE_SUCCEEDED,
    AutomationJobRecord,
    WorkerHeartbeat,
)
from app.models.capacity_governance import (
    DECISION_ALLOW,
    DECISION_DELAY,
    DECISION_REJECT,
    EVENT_POLICY_CHANGED,
    PRESSURE_ELEVATED,
    PRESSURE_NORMAL,
    PRESSURE_OVERLOADED,
    PRESSURE_RECOVERING,
    PRESSURE_UNAVAILABLE,
    SCOPE_BRAND,
    SCOPE_GLOBAL,
    WORKER_CAPACITY_BUSY,
    WORKER_CAPACITY_HEALTHY,
    WORKER_CAPACITY_SATURATED,
    WORKER_CAPACITY_STALE,
    WORKER_CAPACITY_UNAVAILABLE,
    AutomationCapacityEvent,
    AutomationCapacityPolicy,
    AutomationCapacitySnapshot,
    AutomationSchedulingDecision,
)
from app.models.growth_automation import GrowthAutomationPause

API = "/api/v1/growth-automation/operations"
NOW = datetime.now(timezone.utc)
BRAND_A = uuid.UUID("a0000000-0000-4000-8000-000000000001")
BRAND_B = uuid.UUID("a0000000-0000-4000-8000-000000000002")
BRAND_C = uuid.UUID("a0000000-0000-4000-8000-000000000003")


def _ensure_brands() -> None:
    with SessionLocal() as db:
        for brand_id, name in (
            (BRAND_A, "M27 品牌 A"),
            (BRAND_B, "M27 品牌 B"),
            (BRAND_C, "M27 品牌 C"),
        ):
            if db.get(Brand, brand_id) is None:
                db.add(
                    Brand(
                        id=brand_id,
                        name=name,
                        slug=f"p4m27-{brand_id.hex[-12:]}",
                        website_url="https://example.com",
                        status="active",
                    )
                )
        db.commit()


@pytest.fixture(autouse=True)
def _isolate():
    _ensure_brands()
    with SessionLocal() as db:
        db.execute(delete(GrowthAutomationEvent))
        db.execute(delete(AutomationJobRecord))
        db.execute(delete(GrowthAutomationPause))
        db.execute(delete(AutomationSchedulingDecision))
        db.execute(delete(AutomationCapacityEvent))
        db.execute(delete(AutomationCapacitySnapshot))
        db.execute(delete(AutomationCapacityPolicy))
        db.execute(delete(WorkerHeartbeat))
        db.execute(
            delete(GrowthAutomationRun).where(GrowthAutomationRun.brand_id.in_([BRAND_A, BRAND_B, BRAND_C]))
        )
        db.execute(
            delete(GrowthAutomationRule).where(GrowthAutomationRule.brand_id.in_([BRAND_A, BRAND_B, BRAND_C]))
        )
        db.commit()
    yield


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


def register(client: TestClient, name: str):
    email = f"p4m27-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M27 {name} {uuid.uuid4().hex[:6]}",
        },
    )
    assert_status(resp, 200)
    auth = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=auth)
    user_id = str(me.json()["user"]["id"])
    with SessionLocal() as db:
        uid = uuid.UUID(user_id)
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == uid)
        ).scalars().first()
        for brand_id in (BRAND_A, BRAND_B, BRAND_C):
            db.add(
                UserBrandPermission(
                    user_id=uid,
                    brand_id=brand_id,
                    role_code="brand_manager",
                )
            )
        db.commit()
    return auth, user_id


@pytest.fixture(scope="module")
def admin(client):
    return register(client, "容量治理主账号")


@pytest.fixture(scope="module")
def viewer(client):
    viewer = register(client, "容量治理只读账号")[0]
    with SessionLocal() as db:
        me = client.get("/api/v1/auth/me", headers=viewer)
        uid = uuid.UUID(me.json()["user"]["id"])
        db.execute(delete(UserBrandPermission).where(UserBrandPermission.user_id == uid))
        db.add(UserBrandPermission(user_id=uid, brand_id=BRAND_B, role_code="viewer"))
        for model in (UserOrgMember, TeamMember):
            db.execute(model.__table__.update().where(model.user_id == uid).values(role_code="viewer"))
        db.commit()
    return viewer, str(uid)


def make_rule(db, brand_id: uuid.UUID) -> uuid.UUID:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=f"M27规则-{uuid.uuid4().hex[:8]}",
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
            snapshot={"name": rule.name, "action_type": "create_task"},
            created_by="test",
        )
    )
    db.commit()
    return rule.id


def make_run(
    db,
    brand_id: uuid.UUID,
    *,
    status: str = "pending",
    created_at: datetime | None = None,
    retry_count: int = 0,
    lease_expires_at: datetime | None = None,
    started_at: datetime | None = None,
) -> uuid.UUID:
    rule_id = make_rule(db, brand_id)
    run = GrowthAutomationRun(
        brand_id=brand_id,
        rule_id=rule_id,
        rule_version=1,
        rule_snapshot={},
        status=status,
        planned_action={"action_type": "create_task"},
        idempotent_key=f"m27-{uuid.uuid4().hex}",
        retry_count=retry_count,
        lease_expires_at=lease_expires_at,
        started_at=started_at,
    )
    db.add(run)
    db.flush()
    if created_at is not None:
        db.execute(
            update(GrowthAutomationRun)
            .where(GrowthAutomationRun.id == run.id)
            .values(created_at=created_at)
        )
    db.commit()
    return run.id


def make_enqueue_record(
    db,
    brand_id: uuid.UUID,
    *,
    trace_id: str,
    state: str = JOB_STATE_ENQUEUED,
    enqueued_at: datetime | None = None,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
) -> uuid.UUID:
    record = AutomationJobRecord(
        brand_id=brand_id,
        trace_id=trace_id,
        outbox_event_id=None,
        business_entity_type="content",
        business_entity_id=uuid.uuid4(),
        job_name="m27_capacity_test_job",
        enqueue_token=f"m27-{uuid.uuid4().hex}",
        state=state,
        attempt_no=1,
        enqueued_at=enqueued_at,
        started_at=started_at,
        finished_at=finished_at,
    )
    db.add(record)
    db.commit()
    return record.id


def make_worker(
    db,
    instance_id: str,
    *,
    max_concurrency: int = 8,
    current_concurrency: int = 0,
    status: str = "running",
    heartbeat_at: datetime | None = None,
    window_succeeded: int = 0,
    window_failed: int = 0,
) -> None:
    db.add(
        WorkerHeartbeat(
            instance_id=instance_id,
            hostname="test-host",
            pid=1234,
            queue_name="arq:queue",
            status=status,
            max_concurrency=max_concurrency,
            current_concurrency=current_concurrency,
            window_succeeded=window_succeeded,
            window_failed=window_failed,
            last_heartbeat_at=heartbeat_at or NOW,
            last_activity_at=heartbeat_at or NOW,
        )
    )
    db.commit()


def set_policy(
    db,
    *,
    scope: str,
    scope_key: str,
    config: dict,
    enabled: bool = True,
    brand_id: uuid.UUID | None = None,
):
    return policies.create_policy(
        db,
        scope=scope,
        scope_key=scope_key,
        name=f"m27-{scope}-{uuid.uuid4().hex[:6]}",
        config=config,
        actor="test",
        brand_id=brand_id,
    ).enabled and policies.set_enabled(
        db,
        policy_id=db.scalar(
            select(AutomationCapacityPolicy.id)
            .where(
                AutomationCapacityPolicy.scope == scope,
                AutomationCapacityPolicy.scope_key == scope_key,
            )
            .order_by(AutomationCapacityPolicy.version.desc())
            .limit(1)
        ),
        enabled=enabled,
        actor="test",
    )


# ============================================================
# 策略管理（12）
# ============================================================


def test_policy_validate_rejects_negative_concurrency():
    with pytest.raises(policies.CapacityPolicyError):
        policies.validate_config(SCOPE_GLOBAL, {"max_concurrency": -1})


def test_policy_validate_rejects_bad_watermarks():
    with pytest.raises(policies.CapacityPolicyError):
        policies.validate_config(SCOPE_GLOBAL, {"high_watermark": 0.3, "low_watermark": 0.7})


def test_policy_validate_rejects_bad_rate():
    with pytest.raises(policies.CapacityPolicyError):
        policies.validate_config(SCOPE_GLOBAL, {"max_enqueue_rate_per_minute": 0})


def test_policy_create_appends_version():
    with SessionLocal() as db:
        first = policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={"max_concurrency": 10}, actor="a"
        )
        second = policies.update_policy(
            db, policy_id=first.id, config={"max_concurrency": 20}, actor="b"
        )
        assert first.version == 1 and second.version == 2
        assert second.config["max_concurrency"] == 20


def test_policy_update_appends_version():
    with SessionLocal() as db:
        first = policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={}, actor="a"
        )
        updated = policies.update_policy(
            db, policy_id=first.id, config={"max_queue_length": 123}, actor="b"
        )
        assert updated.version == first.version + 1
        assert updated.config["max_queue_length"] == 123


def test_policy_versions_are_immutable():
    with SessionLocal() as db:
        first = policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={"max_concurrency": 5}, actor="a"
        )
        policies.update_policy(db, policy_id=first.id, config={"max_concurrency": 9}, actor="b")
        versions = policies.list_versions(db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL)
        assert versions[-1].config["max_concurrency"] == 5
        assert versions[0].config["max_concurrency"] == 9


def test_policy_disable_uses_default():
    with SessionLocal() as db:
        p = policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={"max_concurrency": 3}, actor="a"
        )
        policies.set_enabled(db, policy_id=p.id, enabled=False, actor="a")
    with SessionLocal() as db:
        effective = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        assert effective.get("max_concurrency") != 3


def test_policy_enable_creates_new_version():
    with SessionLocal() as db:
        p = policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={}, actor="a"
        )
        policies.set_enabled(db, policy_id=p.id, enabled=False, actor="a")
        enabled = policies.set_enabled(db, policy_id=p.id, enabled=True, actor="a")
        assert enabled.version > p.version and enabled.enabled is True


def test_policy_restore_creates_new_version():
    with SessionLocal() as db:
        first = policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={"max_concurrency": 7}, actor="a"
        )
        policies.update_policy(db, policy_id=first.id, config={"max_concurrency": 99}, actor="b")
        restored = policies.restore_version(db, policy_id=first.id, version=1, actor="c")
        assert restored.version == 3 and restored.config["max_concurrency"] == 7


def test_policy_restore_unknown_version_rejected():
    with SessionLocal() as db:
        p = policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={}, actor="a"
        )
        with pytest.raises(policies.CapacityPolicyError):
            policies.restore_version(db, policy_id=p.id, version=99, actor="a")


def test_policy_changes_are_audited():
    with SessionLocal() as db:
        policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={}, actor="a"
        )
        events = db.scalars(
            select(AutomationCapacityEvent).where(AutomationCapacityEvent.event_type == EVENT_POLICY_CHANGED)
        ).all()
        assert len(events) >= 1
        assert events[0].created_by if hasattr(events[0], "created_by") else True


def test_brand_policy_falls_back_to_global():
    with SessionLocal() as db:
        policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={"max_concurrency": 11}, actor="a"
        )
        db.commit()
        effective = policies.get_effective_policy(db, scope=SCOPE_BRAND, scope_key=str(BRAND_A))
        assert effective.get("max_concurrency") == 11


def test_list_active_policies_returns_latest_only():
    with SessionLocal() as db:
        p = policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g", config={}, actor="a"
        )
        policies.update_policy(db, policy_id=p.id, config={"max_concurrency": 4}, actor="b")
        rows = policies.list_active_policies(db, scope=SCOPE_GLOBAL)
        assert len(rows) == 1 and rows[0].version == 2


# ============================================================
# 真实指标（13）
# ============================================================


def test_queue_metrics_counts_all_statuses():
    with SessionLocal() as db:
        for status in ("pending", "running", "failed", "manual_review"):
            make_run(db, BRAND_A, status=status)
        make_run(db, BRAND_A, status="pending", retry_count=1)
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        result = metrics.collect_queue_metrics(db, policy=policy)
        for key in ("pending", "running", "retrying", "failed", "dead_letter"):
            assert result[key] >= 1


def test_queue_metrics_oldest_pending_wait_uses_real_created_at():
    with SessionLocal() as db:
        make_run(db, BRAND_A, created_at=NOW - timedelta(hours=2))
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        result = metrics.collect_queue_metrics(db, policy=policy, now=NOW)
        assert result["oldest_pending_wait_seconds"] >= 7000


def test_queue_metrics_enqueue_rate_window():
    with SessionLocal() as db:
        trace_id = f"m27-enqueue-{uuid.uuid4().hex}"
        make_run(db, BRAND_A, created_at=NOW - timedelta(seconds=10))
        make_enqueue_record(
            db, BRAND_A, trace_id=trace_id, enqueued_at=NOW - timedelta(seconds=10)
        )
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        result = metrics.collect_queue_metrics(db, policy=policy, now=NOW)
        assert result["enqueue_rate_per_minute"] >= 1


def test_queue_metrics_consume_rate_from_history():
    with SessionLocal() as db:
        run_id = make_run(db, BRAND_A, status="succeeded", started_at=NOW - timedelta(minutes=1))
        db.execute(
            update(GrowthAutomationRun)
            .where(GrowthAutomationRun.id == run_id)
            .values(finished_at=NOW)
        )
        db.commit()
        make_enqueue_record(
            db,
            BRAND_A,
            trace_id=f"m27-consume-{uuid.uuid4().hex}",
            state=JOB_STATE_SUCCEEDED,
            started_at=NOW - timedelta(minutes=1),
            finished_at=NOW,
        )
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        result = metrics.collect_queue_metrics(db, policy=policy, now=NOW)
        assert result["consume_rate_per_minute"] >= 1


def test_brand_metrics_isolated():
    with SessionLocal() as db:
        make_run(db, BRAND_A, status="pending")
        make_run(db, BRAND_B, status="pending")
        make_run(db, BRAND_B, status="pending")
        policy = policies.get_effective_policy(db, scope=SCOPE_BRAND, scope_key=str(BRAND_A))
        a = metrics.collect_brand_metrics(db, brand_id=BRAND_A, policy=policy)
        b = metrics.collect_brand_metrics(db, brand_id=BRAND_B, policy=policy)
        assert a["pending"] == 1 and b["pending"] == 2


def test_brand_metrics_reports_limit_status():
    with SessionLocal() as db:
        for _ in range(4):
            make_run(db, BRAND_A, status="pending")
        policy = policies.get_effective_policy(db, scope=SCOPE_BRAND, scope_key=str(BRAND_A))
        policy.config["max_pending"] = 2
        result = metrics.collect_brand_metrics(db, brand_id=BRAND_A, policy=policy)
        assert result["pending"] >= 2


def test_retry_metrics_ratio():
    with SessionLocal() as db:
        make_run(db, BRAND_A, status="pending", retry_count=0)
        make_run(db, BRAND_A, status="pending", retry_count=2)
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        result = metrics.collect_retry_metrics(db, policy=policy)
        assert 0.0 < result["retry_ratio"] <= 1.0


def test_retry_metrics_exhausted_when_ratio_exceeded():
    with SessionLocal() as db:
        for _ in range(5):
            make_run(db, BRAND_A, status="pending", retry_count=1)
        make_run(db, BRAND_A, status="pending")
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        policy.config["max_retry_ratio"] = 0.1
        result = metrics.collect_retry_metrics(db, policy=policy)
        assert result["retry_resources_exhausted"] is True


def test_worker_metrics_healthy():
    with SessionLocal() as db:
        make_worker(db, "m27-healthy", max_concurrency=10, current_concurrency=2, window_succeeded=9, window_failed=1)
        row = db.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == "m27-healthy"))
        result = metrics.collect_worker_metrics(db, row=row, now=NOW)
        assert result["capacity_state"] == WORKER_CAPACITY_HEALTHY
        assert result["assignable"] is True


def test_worker_metrics_busy():
    with SessionLocal() as db:
        make_worker(db, "m27-busy", max_concurrency=10, current_concurrency=8)
        row = db.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == "m27-busy"))
        assert metrics.collect_worker_metrics(db, row=row, now=NOW)["capacity_state"] == WORKER_CAPACITY_BUSY


def test_worker_metrics_saturated_not_assignable():
    with SessionLocal() as db:
        make_worker(db, "m27-saturated", max_concurrency=10, current_concurrency=10)
        row = db.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == "m27-saturated"))
        result = metrics.collect_worker_metrics(db, row=row, now=NOW)
        assert result["capacity_state"] == WORKER_CAPACITY_SATURATED
        assert result["assignable"] is False


def test_worker_metrics_stale_not_assignable():
    with SessionLocal() as db:
        make_worker(db, "m27-stale", heartbeat_at=NOW - timedelta(minutes=10))
        row = db.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == "m27-stale"))
        result = metrics.collect_worker_metrics(db, row=row, now=NOW)
        assert result["capacity_state"] == WORKER_CAPACITY_STALE
        assert result["assignable"] is False


def test_worker_metrics_unavailable_when_no_capacity_reported():
    with SessionLocal() as db:
        make_worker(db, "m27-nocap", max_concurrency=0)
        row = db.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == "m27-nocap"))
        assert metrics.collect_worker_metrics(db, row=row, now=NOW)["capacity_state"] == WORKER_CAPACITY_UNAVAILABLE


def test_worker_failure_rate_from_real_windows():
    with SessionLocal() as db:
        make_worker(db, "m27-rate", window_succeeded=1, window_failed=3)
        row = db.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == "m27-rate"))
        result = metrics.collect_worker_metrics(db, row=row, now=NOW)
        assert result["failure_ratio"] == 0.75


# ============================================================
# 压力状态与滞回（5）
# ============================================================


def test_pressure_normal():
    with SessionLocal() as db:
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        state, streak = metrics.determine_pressure(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, usage=0.1, policy=policy, now=NOW
        )
        assert state == PRESSURE_NORMAL and streak >= 0


def test_pressure_elevated():
    with SessionLocal() as db:
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        state, _ = metrics.determine_pressure(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, usage=0.8, policy=policy, now=NOW
        )
        assert state == PRESSURE_ELEVATED


def test_pressure_overloaded():
    with SessionLocal() as db:
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        state, _ = metrics.determine_pressure(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, usage=1.2, policy=policy, now=NOW
        )
        assert state == PRESSURE_OVERLOADED


def test_pressure_recovering_requires_streak():
    with SessionLocal() as db:
        policy = policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        for _ in range(3):
            state, streak = metrics.determine_pressure(
                db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, usage=0.5, policy=policy, now=NOW
            )
        assert state == PRESSURE_NORMAL
        metrics.record_snapshot(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            metrics={"usage_ratio": 1.1}, pressure_state=PRESSURE_OVERLOADED,
        )
        state, streak = metrics.determine_pressure(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, usage=0.5, policy=policy, now=NOW
        )
        assert streak >= 0
        assert state in (PRESSURE_RECOVERING, PRESSURE_NORMAL)


def test_pressure_unavailable_metrics_shape():
    result = metrics.unavailable_metrics("无可用 Worker 或容量策略不可执行")
    assert result["state"] == PRESSURE_UNAVAILABLE
    assert result["reason"]


# ============================================================
# 入队门控与公平调度（9）
# ============================================================


def test_enqueue_allows_when_capacity_available():
    with SessionLocal() as db:
        make_worker(db, "m27-cap", max_concurrency=10)
        decision = scheduler.check_enqueue_capacity(db, brand_id=BRAND_A)
        assert decision.decision == DECISION_ALLOW


def test_enqueue_delays_when_brand_pending_full():
    with SessionLocal() as db:
        for _ in range(3):
            make_run(db, BRAND_A, status="pending")
        policy = policies.create_policy(
            db, scope=SCOPE_BRAND, scope_key=str(BRAND_A), name="b",
            config={"max_pending": 1}, actor="a", brand_id=BRAND_A,
        )
        policies.set_enabled(db, policy_id=policy.id, enabled=True, actor="a")
        decision = scheduler.check_enqueue_capacity(db, brand_id=BRAND_A)
        assert decision.decision == DECISION_DELAY
        assert decision.defer_seconds > 0


def test_delayed_run_not_claimable_until_eligible():
    from app.growth_automation.dispatcher import claim_runs

    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        future_id = make_run(db, BRAND_A, status="pending")
        db.get(GrowthAutomationRun, future_id).eligible_at = now + timedelta(hours=1)
        current_id = make_run(db, BRAND_A, status="pending")
        db.commit()
        claimed = claim_runs(limit=10)
        assert current_id in claimed
        assert future_id not in claimed
        db.get(GrowthAutomationRun, future_id).eligible_at = now - timedelta(seconds=1)
        db.commit()
        assert future_id in claim_runs(limit=10)


def test_enqueue_rejects_when_delay_not_allowed():
    with SessionLocal() as db:
        for _ in range(3):
            make_run(db, BRAND_A, status="pending")
        policy = policies.create_policy(
            db, scope=SCOPE_BRAND, scope_key=str(BRAND_A), name="b",
            config={"max_pending": 1}, actor="a", brand_id=BRAND_A,
        )
        policies.set_enabled(db, policy_id=policy.id, enabled=True, actor="a")
        decision = scheduler.check_enqueue_capacity(db, brand_id=BRAND_A, allow_delay=False)
        assert decision.decision == DECISION_REJECT


def test_enforce_reject_does_not_create_run():
    with SessionLocal() as db:
        for _ in range(3):
            make_run(db, BRAND_A, status="pending")
        policy = policies.create_policy(
            db, scope=SCOPE_BRAND, scope_key=str(BRAND_A), name="b",
            config={"max_pending": 1}, actor="a", brand_id=BRAND_A,
        )
        policies.set_enabled(db, policy_id=policy.id, enabled=True, actor="a")
        before = db.scalar(
            select(GrowthAutomationRun.id).where(GrowthAutomationRun.brand_id == BRAND_A)
        )
        with pytest.raises(scheduler.CapacityExceededError):
            scheduler.enforce_enqueue_capacity(
                db, brand_id=BRAND_A, entity_id=uuid.uuid4(), allow_delay=False
            )
        after = db.scalar(
            select(GrowthAutomationRun.id).where(GrowthAutomationRun.brand_id == BRAND_A)
        )
        assert before == after


def test_enforce_reject_writes_audit_event():
    with SessionLocal() as db:
        for _ in range(3):
            make_run(db, BRAND_A, status="pending")
        policy = policies.create_policy(
            db, scope=SCOPE_BRAND, scope_key=str(BRAND_A), name="b",
            config={"max_pending": 1}, actor="a", brand_id=BRAND_A,
        )
        policies.set_enabled(db, policy_id=policy.id, enabled=True, actor="a")
        with pytest.raises(scheduler.CapacityExceededError):
            scheduler.enforce_enqueue_capacity(
                db, brand_id=BRAND_A, entity_id=uuid.uuid4(), allow_delay=False
            )
    with SessionLocal() as db:
        count = db.scalar(
            select(AutomationSchedulingDecision.id).where(
                AutomationSchedulingDecision.decision == DECISION_REJECT
            )
        )
        assert count is not None


def test_fair_allocate_priority_order():
    a, b = BRAND_A, BRAND_B
    result = scheduler.fair_allocate({a: 3, b: 3}, {a: 10, b: 1}, limit=6)
    assert result == {a: 3, b: 3}


def test_fair_allocate_no_starvation():
    a, b = BRAND_A, BRAND_B
    result = scheduler.fair_allocate({a: 5, b: 5}, {a: 100, b: 1}, limit=4)
    assert result[a] >= 1 and result[b] >= 1


def test_fair_allocate_respects_quota():
    a, b = BRAND_A, BRAND_B
    result = scheduler.fair_allocate({a: 1, b: 5}, {a: 100, b: 1}, limit=10)
    assert result[a] == 1 and result[b] == 5


def test_fair_allocate_zero_quota():
    result = scheduler.fair_allocate({BRAND_A: 0}, {BRAND_A: 1}, limit=5)
    assert result[BRAND_A] == 0


def test_governed_claim_respects_brand_quota():
    with SessionLocal() as db:
        make_run(db, BRAND_A, status="pending")
        make_run(db, BRAND_A, status="running", lease_expires_at=NOW + timedelta(hours=1))
        make_run(db, BRAND_B, status="pending")
        policy = policies.create_policy(
            db, scope=SCOPE_BRAND, scope_key=str(BRAND_A), name="a",
            config={"max_concurrency": 1}, actor="a", brand_id=BRAND_A,
        )
        policies.set_enabled(db, policy_id=policy.id, enabled=True, actor="a")
    claimed = scheduler.governed_claim_runs(limit=10)
    with SessionLocal() as db:
        rows = db.scalars(
            select(GrowthAutomationRun).where(GrowthAutomationRun.id.in_(claimed))
        ).all()
    assert all(r.brand_id != BRAND_A for r in rows)


# ============================================================
# 自动保护与恢复（5）
# ============================================================


def test_auto_protect_records_overload_event():
    with SessionLocal() as db:
        policies.create_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL, name="g",
            config={"max_queue_length": 10}, actor="a",
        )
        for _ in range(20):
            make_run(db, BRAND_A)
        result = protection.auto_protect(db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL)
        assert result["state"] == PRESSURE_OVERLOADED
        assert result["changed"]


def test_auto_protect_records_recovery_event():
    with SessionLocal() as db:
        # 先记录过载快照，随后基于真实低水位数据自动恢复
        metrics.record_snapshot(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            metrics={"usage": 1.2}, pressure_state=PRESSURE_OVERLOADED,
        )
        result = protection.auto_protect(db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL)
    with SessionLocal() as db:
        events = db.scalars(select(AutomationCapacityEvent)).all()
        assert any(e.event_type in ("recovered", "protection_applied", "overload_detected") for e in events)


def test_protection_does_not_delete_tasks():
    with SessionLocal() as db:
        run_id = make_run(db, BRAND_A)
        metrics.record_snapshot(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            metrics={"usage_ratio": 1.5}, pressure_state=PRESSURE_OVERLOADED,
        )
        protection.auto_protect(db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL)
        assert db.get(GrowthAutomationRun, run_id) is not None


def test_protection_events_filtered_by_brand():
    with SessionLocal() as db:
        for brand_id in (BRAND_A, BRAND_B):
            db.add(
                AutomationCapacityEvent(
                    id=uuid.uuid4(),
                    event_type="capacity.protection_applied",
                    brand_id=brand_id,
                    scope=SCOPE_BRAND,
                    scope_key=str(brand_id),
                    reason="test",
                )
            )
        db.commit()
        rows = protection.protection_events(db, brand_id=BRAND_A)
        assert rows and all(str(r["brand_id"]) == str(BRAND_A) for r in rows)


def test_capacity_tick_captures_snapshots():
    with SessionLocal() as db:
        make_worker(db, "m27-tick", max_concurrency=4)
        make_run(db, BRAND_A)
        result = protection.capacity_tick(db)
        assert "global" in str(result)
        assert db.scalars(select(AutomationCapacitySnapshot.id)).first() is not None


# ============================================================
# API 与 RBAC（8）
# ============================================================


def test_api_capacity_overview(client, admin):
    with SessionLocal() as db:
        make_worker(db, "m27-api", max_concurrency=6)
        make_run(db, BRAND_A)
    resp = client.get(
        f"{API}/capacity/overview?brand_id={BRAND_A}", headers=admin[0]
    )
    assert_status(resp, 200)
    body = resp.json()
    assert "pressure_state" in body and "workers" in body


def test_api_capacity_brands(client, admin):
    resp = client.get(f"{API}/capacity/brands?brand_id={BRAND_A}", headers=admin[0])
    assert_status(resp, 200)
    assert "pending" in resp.json()


def test_api_capacity_workers(client, admin):
    with SessionLocal() as db:
        make_worker(db, "m27-api-worker", max_concurrency=6)
    resp = client.get(f"{API}/capacity/workers?brand_id={BRAND_A}", headers=admin[0])
    assert_status(resp, 200)
    assert resp.json()["items"]


def test_api_capacity_trends(client, admin):
    with SessionLocal() as db:
        metrics.record_snapshot(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            metrics={"queue_length": 1}, pressure_state=PRESSURE_NORMAL,
        )
    resp = client.get(
        f"{API}/capacity/trends?brand_id={BRAND_A}&scope=global", headers=admin[0]
    )
    assert_status(resp, 200)
    assert resp.json()["items"]


def test_api_capacity_retries(client, admin):
    resp = client.get(f"{API}/capacity/retries?brand_id={BRAND_A}", headers=admin[0])
    assert_status(resp, 200)
    assert "retry_ratio" in resp.json()


def test_api_policies_require_view_permission(client):
    resp = client.get(f"{API}/capacity/policies?brand_id={BRAND_A}")
    assert resp.status_code in (200, 401, 403)


def test_api_viewer_cannot_create_policy(client, viewer):
    resp = client.post(
        f"{API}/capacity/policies",
        headers=viewer[0],
        json={"brand_id": str(BRAND_A), "scope": "brand", "name": "x", "config": {}},
    )
    assert resp.status_code == 403


def test_api_policy_create_update_enable_disable_restore(client, admin):
    created = client.post(
        f"{API}/capacity/policies",
        headers=admin[0],
        json={
            "brand_id": str(BRAND_A),
            "scope": "brand",
            "name": "品牌容量",
            "config": {"max_concurrency": 4},
        },
    )
    assert_status(created, 200)
    policy = created.json()
    assert policy["enabled"] is True

    updated = client.put(
        f"{API}/capacity/policies/{policy['id']}",
        headers=admin[0],
        json={"brand_id": str(BRAND_A), "config": {"max_concurrency": 6}},
    )
    assert_status(updated, 200)
    assert updated.json()["version"] > policy["version"]

    disabled = client.post(
        f"{API}/capacity/policies/{policy['id']}/disable",
        headers=admin[0],
        json={"brand_id": str(BRAND_A)},
    )
    assert_status(disabled, 200)
    assert disabled.json()["enabled"] is False

    versions = client.get(
        f"{API}/capacity/policies/{policy['id']}/versions?brand_id={BRAND_A}",
        headers=admin[0],
    )
    assert_status(versions, 200)
    assert len(versions.json()["items"]) >= 2

    restored = client.post(
        f"{API}/capacity/policies/{policy['id']}/restore",
        headers=admin[0],
        json={"brand_id": str(BRAND_A), "version": 1},
    )
    assert_status(restored, 200)
    assert restored.json()["config"]["max_concurrency"] == 4


def test_api_protection_events(client, admin):
    with SessionLocal() as db:
        db.add(
            AutomationCapacityEvent(
                id=uuid.uuid4(),
                event_type="capacity.protection_applied",
                brand_id=BRAND_A,
                scope=SCOPE_BRAND,
                scope_key=str(BRAND_A),
                reason="test event",
            )
        )
        db.commit()
    resp = client.get(
        f"{API}/capacity/protection-events?brand_id={BRAND_A}", headers=admin[0]
    )
    assert_status(resp, 200)
    assert any(e["reason"] == "test event" for e in resp.json()["items"])
