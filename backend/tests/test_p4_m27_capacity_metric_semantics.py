"""P4-M27-R1 容量指标口径专项测试（真实 PostgreSQL）。

覆盖三类数据源同一业务链路去重、未关联记录独立统计、入队/消费速率使用
持久化真实事件、首次/重试入队区分、UNCERTAIN 不计成功入队、品牌隔离、
数据缺失显式不可用，以及过载判断不因重复计数误触发。
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, update

from app.automation_capacity import metrics, policies
from app.db.session import SessionLocal
from app.models import Brand, GrowthAutomationEvent, GrowthAutomationRule, GrowthAutomationRuleVersion, GrowthAutomationRun
from app.models.automation_operations import (
    JOB_STATE_UNCERTAIN,
    JOB_STATE_ENQUEUED,
    JOB_STATE_PENDING,
    JOB_STATE_STARTED,
    JOB_STATE_SUCCEEDED,
    AutomationJobRecord,
)
from app.models.capacity_governance import (
    PRESSURE_NORMAL,
    SCOPE_GLOBAL,
    AutomationCapacityEvent,
    AutomationCapacityPolicy,
    AutomationCapacitySnapshot,
    AutomationSchedulingDecision,
)
from app.models.growth_automation import GrowthAutomationPause

NOW = datetime.now(timezone.utc)
BRAND_A = uuid.UUID("b1000000-0000-4000-8000-000000000001")
BRAND_B = uuid.UUID("b1000000-0000-4000-8000-000000000002")


def _ensure_brands() -> None:
    with SessionLocal() as db:
        for brand_id, name in ((BRAND_A, "R1 品牌 A"), (BRAND_B, "R1 品牌 B")):
            if db.get(Brand, brand_id) is None:
                db.add(
                    Brand(
                        id=brand_id,
                        name=name,
                        slug=f"p4m27r1-{brand_id.hex[-12:]}",
                        website_url="https://example.com",
                        status="active",
                    )
                )
        db.commit()


@pytest.fixture(autouse=True)
def _isolate():
    _ensure_brands()
    with SessionLocal() as db:
        db.execute(delete(AutomationJobRecord))
        db.execute(delete(GrowthAutomationRun).where(GrowthAutomationRun.brand_id.in_([BRAND_A, BRAND_B])))
        db.execute(delete(GrowthAutomationEvent).where(GrowthAutomationEvent.brand_id.in_([BRAND_A, BRAND_B])))
        db.execute(delete(GrowthAutomationRule).where(GrowthAutomationRule.brand_id.in_([BRAND_A, BRAND_B])))
        db.execute(delete(GrowthAutomationPause))
        db.execute(delete(AutomationSchedulingDecision))
        db.execute(delete(AutomationCapacityEvent))
        db.execute(delete(AutomationCapacitySnapshot))
        db.execute(delete(AutomationCapacityPolicy))
        db.commit()
    yield


def make_rule(db, brand_id: uuid.UUID) -> uuid.UUID:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=f"R1规则-{uuid.uuid4().hex[:8]}",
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


def make_event(
    db,
    brand_id: uuid.UUID,
    *,
    trace_id: str | None = None,
    status: str = "pending",
    retry_count: int = 0,
    created_at: datetime | None = None,
    processed_at: datetime | None = None,
) -> uuid.UUID:
    row = GrowthAutomationEvent(
        id=uuid.uuid4(),
        event_type="content.published",
        brand_id=brand_id,
        object_type="content",
        object_id=uuid.uuid4(),
        payload={},
        status=status,
        retry_count=retry_count,
        trace_id=trace_id,
        processed_at=processed_at,
    )
    db.add(row)
    db.flush()
    if created_at is not None:
        db.execute(
            update(GrowthAutomationEvent)
            .where(GrowthAutomationEvent.id == row.id)
            .values(created_at=created_at)
        )
    db.commit()
    return row.id


def make_run(
    db,
    brand_id: uuid.UUID,
    *,
    status: str = "pending",
    event_id: uuid.UUID | None = None,
    trace_id: str | None = None,
    retry_count: int = 0,
    created_at: datetime | None = None,
    lease_token: str | None = None,
    lease_expires_at: datetime | None = None,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
) -> uuid.UUID:
    row = GrowthAutomationRun(
        id=uuid.uuid4(),
        brand_id=brand_id,
        rule_id=make_rule(db, brand_id),
        rule_version=1,
        rule_snapshot={},
        event_id=event_id,
        trace_id=trace_id,
        status=status,
        planned_action={"action_type": "create_task"},
        idempotent_key=f"r1-{uuid.uuid4().hex}",
        retry_count=retry_count,
        lease_token=lease_token,
        lease_expires_at=lease_expires_at,
        started_at=started_at,
        finished_at=finished_at,
    )
    db.add(row)
    db.flush()
    if created_at is not None:
        db.execute(
            update(GrowthAutomationRun)
            .where(GrowthAutomationRun.id == row.id)
            .values(created_at=created_at)
        )
    db.commit()
    return row.id


def make_job(
    db,
    brand_id: uuid.UUID,
    *,
    trace_id: str | None = None,
    outbox_event_id: uuid.UUID | None = None,
    state: str = JOB_STATE_PENDING,
    attempt_no: int = 1,
    replaces_job_record_id: uuid.UUID | None = None,
    enqueued_at: datetime | None = None,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    created_at: datetime | None = None,
) -> uuid.UUID:
    row = AutomationJobRecord(
        id=uuid.uuid4(),
        brand_id=brand_id,
        trace_id=trace_id or f"r1-job-{uuid.uuid4().hex}",
        outbox_event_id=outbox_event_id,
        business_entity_type="content",
        business_entity_id=uuid.uuid4(),
        job_name="r1_test_job",
        enqueue_token=f"r1-token-{uuid.uuid4().hex}",
        state=state,
        attempt_no=attempt_no,
        replaces_job_record_id=replaces_job_record_id,
        enqueued_at=enqueued_at,
        started_at=started_at,
        finished_at=finished_at,
    )
    db.add(row)
    db.flush()
    if created_at is not None:
        db.execute(
            update(AutomationJobRecord)
            .where(AutomationJobRecord.id == row.id)
            .values(created_at=created_at)
        )
    db.commit()
    return row.id


def _global_policy(**overrides):
    policy = policies.get_effective_policy(SessionLocal(), scope=SCOPE_GLOBAL)
    return replace(policy, config={**policy.config, **overrides})


def test_linked_run_event_job_counted_once():
    with SessionLocal() as db:
        trace = f"r1-linked-{uuid.uuid4().hex}"
        event_id = make_event(db, BRAND_A, trace_id=trace)
        make_run(db, BRAND_A, event_id=event_id, trace_id=trace)
        make_job(
            db,
            BRAND_A,
            trace_id=trace,
            outbox_event_id=event_id,
            state=JOB_STATE_ENQUEUED,
            enqueued_at=NOW - timedelta(seconds=10),
        )
        result = metrics.collect_queue_metrics(db, policy=_global_policy(), now=NOW)

    assert result["active_total"] == 1
    assert result["pending"] == 1
    assert result["linked_tasks"] == 1
    assert result["unlinked_tasks"] == 0
    for source in ("runs", "events", "job_records"):
        assert result["by_source"][source]["pending"] >= 1


def test_unlinked_records_keep_independent_classification():
    with SessionLocal() as db:
        make_run(db, BRAND_A)
        make_event(db, BRAND_A)
        make_job(db, BRAND_A, state=JOB_STATE_PENDING)
        result = metrics.collect_queue_metrics(db, policy=_global_policy(), now=NOW)

    assert result["active_total"] == 3
    assert result["unlinked_tasks"] == 3
    assert result["by_source"]["unlinked"]["runs"] == 1
    assert result["by_source"]["unlinked"]["events"] == 1
    assert result["by_source"]["unlinked"]["job_records"] == 1


def test_status_transition_pending_to_running_keeps_total_stable():
    with SessionLocal() as db:
        trace = f"r1-transition-{uuid.uuid4().hex}"
        event_id = make_event(db, BRAND_A, trace_id=trace)
        run_id = make_run(db, BRAND_A, event_id=event_id, trace_id=trace)
        job_id = make_job(db, BRAND_A, trace_id=trace, outbox_event_id=event_id)
        before = metrics.collect_queue_metrics(db, policy=_global_policy(), now=NOW)
        db.execute(update(GrowthAutomationRun).where(GrowthAutomationRun.id == run_id).values(status="running"))
        db.execute(update(GrowthAutomationEvent).where(GrowthAutomationEvent.id == event_id).values(status="claimed"))
        db.execute(
            update(AutomationJobRecord)
            .where(AutomationJobRecord.id == job_id)
            .values(state=JOB_STATE_STARTED, started_at=NOW)
        )
        db.commit()
        after = metrics.collect_queue_metrics(db, policy=_global_policy(), now=NOW)

    assert before["active_total"] == 1
    assert after["active_total"] == 1
    assert before["pending"] == 1
    assert after["pending"] == 0
    assert after["running"] == 1


def test_enqueue_rate_uses_persisted_timestamps_and_separates_attempts():
    with SessionLocal() as db:
        first = make_job(
            db,
            BRAND_A,
            trace_id="r1-rate-attempts",
            state=JOB_STATE_SUCCEEDED,
            attempt_no=1,
            enqueued_at=NOW - timedelta(seconds=20),
            started_at=NOW - timedelta(seconds=15),
            finished_at=NOW - timedelta(seconds=5),
        )
        make_job(
            db,
            BRAND_A,
            trace_id="r1-rate-attempts",
            state=JOB_STATE_STARTED,
            attempt_no=2,
            replaces_job_record_id=first,
            enqueued_at=NOW - timedelta(seconds=10),
            started_at=NOW - timedelta(seconds=8),
        )
        make_job(
            db,
            BRAND_A,
            state=JOB_STATE_UNCERTAIN,
            created_at=NOW - timedelta(seconds=30),
        )
        result = metrics.collect_queue_metrics(db, policy=_global_policy(), now=NOW)

    assert result["enqueue_rate_per_minute"] == 2
    assert result["first_enqueue_rate_per_minute"] == 1
    assert result["retry_enqueue_rate_per_minute"] == 1
    assert result["uncertain_enqueue_count"] == 1
    assert result["enqueue_rate_status"] == "available"
    assert result["enqueue_rate_window_field"] == "automation_job_records.enqueued_at"


def test_uncertain_enqueue_is_not_confirmed_success():
    with SessionLocal() as db:
        make_job(
            db,
            BRAND_A,
            state=JOB_STATE_UNCERTAIN,
            created_at=NOW - timedelta(seconds=10),
        )
        make_job(
            db,
            BRAND_A,
            state=JOB_STATE_ENQUEUED,
            enqueued_at=NOW - timedelta(seconds=20),
        )
        result = metrics.collect_queue_metrics(db, policy=_global_policy(), now=NOW)

    assert result["enqueue_rate_per_minute"] == 1
    assert result["uncertain_enqueue_count"] == 1
    assert result["by_source"]["job_records"]["uncertain"] == 1


def test_brand_metrics_isolated_after_deduplication():
    with SessionLocal() as db:
        trace = f"r1-brand-{uuid.uuid4().hex}"
        event_id = make_event(db, BRAND_A, trace_id=trace)
        make_run(db, BRAND_A, event_id=event_id, trace_id=trace)
        make_job(db, BRAND_A, trace_id=trace, outbox_event_id=event_id)
        make_run(db, BRAND_B)
        make_run(db, BRAND_B)
        policy_a = policies.get_effective_policy(db, scope="brand", scope_key=str(BRAND_A))
        policy_b = policies.get_effective_policy(db, scope="brand", scope_key=str(BRAND_B))
        a = metrics.collect_brand_metrics(db, brand_id=BRAND_A, policy=policy_a, now=NOW)
        b = metrics.collect_brand_metrics(db, brand_id=BRAND_B, policy=policy_b, now=NOW)

    assert a["active_total"] == 1
    assert b["active_total"] == 2
    assert a["by_source"]["events"]["pending"] == 1
    assert b["by_source"]["events"]["pending"] == 0


def test_consume_rate_counts_each_canonical_task_once():
    with SessionLocal() as db:
        trace = f"r1-consume-{uuid.uuid4().hex}"
        event_id = make_event(db, BRAND_A, trace_id=trace, status="processed", processed_at=NOW)
        make_run(
            db,
            BRAND_A,
            status="succeeded",
            event_id=event_id,
            trace_id=trace,
            finished_at=NOW,
        )
        make_job(
            db,
            BRAND_A,
            trace_id=trace,
            outbox_event_id=event_id,
            state=JOB_STATE_SUCCEEDED,
            enqueued_at=NOW - timedelta(seconds=30),
            started_at=NOW - timedelta(seconds=10),
            finished_at=NOW,
        )
        make_run(db, BRAND_A, status="succeeded", finished_at=NOW)
        result = metrics.collect_queue_metrics(db, policy=_global_policy(), now=NOW)

    assert result["consume_rate_per_minute"] == 2
    assert result["consume_rate_components"] == 2
    assert result["consume_rate_status"] == "available"


def test_missing_enqueue_source_is_explicitly_unavailable():
    with SessionLocal() as db:
        make_run(db, BRAND_A, created_at=NOW - timedelta(seconds=10))
        result = metrics.collect_queue_metrics(db, policy=_global_policy(), now=NOW)

    assert result["enqueue_rate_per_minute"] == 0
    assert result["enqueue_rate_status"] in ("incomplete", "unavailable")
    assert result["enqueue_rate_reason"]


def test_overload_not_triggered_by_duplicate_chain():
    with SessionLocal() as db:
        trace = f"r1-pressure-{uuid.uuid4().hex}"
        event_id = make_event(db, BRAND_A, trace_id=trace)
        make_run(db, BRAND_A, event_id=event_id, trace_id=trace)
        make_job(db, BRAND_A, trace_id=trace, outbox_event_id=event_id)
        policy = _global_policy(max_queue_length=3, max_concurrency=3)
        queue = metrics.collect_queue_metrics(db, policy=policy, now=NOW)
        state, _ = metrics.determine_pressure(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            usage=float(queue["usage"]), policy=policy, now=NOW,
        )

    assert queue["pending"] == 1
    assert queue["queue_usage"] == round(1 / 3, 6)
    assert state == PRESSURE_NORMAL


def test_retry_metrics_deduplicate_same_chain():
    with SessionLocal() as db:
        trace = f"r1-retry-{uuid.uuid4().hex}"
        event_id = make_event(db, BRAND_A, trace_id=trace, retry_count=1)
        make_run(db, BRAND_A, event_id=event_id, trace_id=trace, retry_count=1)
        make_job(db, BRAND_A, trace_id=trace, outbox_event_id=event_id, attempt_no=2)
        result = metrics.collect_retry_metrics(db, policy=_global_policy())

    assert result["retrying"] == 1
    assert result["retry_ratio"] == 1.0
