"""P4-M26 自动化执行端到端追踪与分布式故障恢复专项测试。

真实 PostgreSQL + Redis；多 Worker 竞争使用独立子进程验证，不使用 Mock 模拟。
覆盖：Trace Context / Outbox→ARQ 关联 / ARQ Job ID 持久化 / Job 重试关联 /
多进程领取竞争 / 过期租约回收 / Fencing Token / Worker 重启与中断恢复 /
入队结果不确定与人工确认 / 故障注入 A–F / M16 与 M17 唯一性 / M24 巡检追踪 /
品牌隔离 / RBAC / 未关联标记 / 历史兼容 / M25 运维 API 回归。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update

from app.automation_operations import job_records, links, traces, worker
from app.automation_operations import trace_context as tc
from app.db.session import SessionLocal, get_db
from app.growth_automation import dispatcher, outbox
from app.main import app
from app.models import (
    Brand,
    GrowthAutomationEvent,
    GrowthAutomationRule,
    GrowthAutomationRuleVersion,
    GrowthAutomationRun,
    GrowthAutomationRunHistory,
    TeamMember,
    UserBrandPermission,
    UserOrgMember,
)
from app.models.automation_operations import (
    JOB_STATE_ABANDONED,
    JOB_STATE_ENQUEUE_FAILED,
    JOB_STATE_ENQUEUED,
    JOB_STATE_FAILED,
    JOB_STATE_PENDING,
    JOB_STATE_STARTED,
    JOB_STATE_SUCCEEDED,
    JOB_STATE_UNCERTAIN,
    AutomationJobRecord,
    AutomationTraceContext,
    WorkerHeartbeat,
)

NOW = datetime.now(timezone.utc)
API = "/api/v1/growth-automation/operations"
BACKEND_ROOT = Path(__file__).resolve().parents[1]

# 固定 UUID：其他阶段的测试会 TRUNCATE brands，因此每个测试前幂等重建（与 conftest 同思路）。
BRAND: uuid.UUID = uuid.UUID("6f26a1c4-8d3b-4f2e-9a71-26c0de5b7a01")


def _ensure_default_brand() -> None:
    """幂等确保默认追踪品牌存在（被 TRUNCATE 后自动重建）。"""
    with SessionLocal() as db:
        if db.get(Brand, BRAND) is not None:
            return
        db.add(
            Brand(
                id=BRAND,
                name="M26 默认追踪品牌",
                slug="p4m26-default-trace-brand",
                website_url="https://www.example.com",
                status="active",
            )
        )
        db.commit()


@pytest.fixture(autouse=True)
def _seed_brand_per_test():
    _ensure_default_brand()
    # 其他测试可能留下未恢复的全局暂停：claim_runs 会据此跳过所有 run，破坏并发/fencing 用例
    from app.models.growth_automation import GrowthAutomationPause
    with SessionLocal() as db:
        db.execute(delete(GrowthAutomationPause))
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


def error_code(resp) -> str | None:
    body = resp.json()
    if isinstance(body.get("detail"), dict):
        return body["detail"].get("code")
    return body.get("code")


def register(client: TestClient, name: str):
    email = f"p4m26-{uuid.uuid4().hex}@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": email.split("@")[0],
            "email": email,
            "password": "Test123456!",
            "full_name": name,
            "org_name": f"P4-M26 {name} {uuid.uuid4().hex[:6]}",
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
            db.execute(
                model.__table__.update().where(model.user_id == uid).values(role_code=role_code)
            )
        db.commit()


@pytest.fixture(scope="module")
def admin(client):
    return register(client, "追踪主账号")


@pytest.fixture(scope="module")
def viewer(client):
    auth, user_id = register(client, "追踪只读账号")
    _downgrade_role(user_id, "viewer")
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
            slug=f"p4m26-{uuid.uuid4().hex[:12]}",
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
    return create_brand(admin[0], "追踪主品牌")


@pytest.fixture(scope="module")
def other_brand(admin):
    return create_brand(admin[0], "追踪次品牌")


def make_rule(db, brand_id: uuid.UUID) -> uuid.UUID:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=f"M26规则-{uuid.uuid4().hex[:8]}",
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
    status: str = "pending",
    failure_class: str | None = None,
    retry_count: int = 0,
    idempotent_key: str | None = None,
    event_id: uuid.UUID | None = None,
    lease_expires_at: datetime | None = None,
    started_at: datetime | None = None,
    trace_id: str | None = None,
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
        idempotent_key=idempotent_key or f"m26-{uuid.uuid4().hex}",
        retry_count=retry_count,
        failure_reason="模拟失败" if status == "failed" else None,
        failure_class=failure_class,
        lease_expires_at=lease_expires_at,
        started_at=started_at,
        trace_id=trace_id,
        finished_at=NOW if status in ("failed", "succeeded") else None,
    )
    db.add(run)
    db.commit()
    return run.id


def make_event(
    db,
    brand_id: uuid.UUID,
    *,
    status: str = "pending",
    retry_count: int = 0,
    trace_id: str | None = None,
):
    # P4-M26：真实事件产生时必须建立追踪上下文；显式传 trace_id=None 可用于历史场景
    if trace_id is None:
        trace_id = f"trace-{uuid.uuid4().hex}"
    ev = GrowthAutomationEvent(
        event_type="content.published",
        brand_id=brand_id,
        object_type="content",
        object_id=uuid.uuid4(),
        payload={},
        dedup_key=f"m26-{uuid.uuid4().hex}",
        status=status,
        retry_count=retry_count,
        last_error="投递失败" if status == "failed" else None,
        occurred_at=NOW,
        trace_id=trace_id,
    )
    db.add(ev)
    db.commit()
    return ev.id


def new_trace(db, brand_id: uuid.UUID, *, entity_type: str = "content", entity_id=None):
    """建立并持久化根上下文（真实入库，不伪造）。"""
    ctx = tc.new_root_context(
        business_entity_type=entity_type,
        business_entity_id=entity_id or uuid.uuid4(),
        idempotency_key=f"idem-{uuid.uuid4().hex}",
    )
    tc.persist_context(db, ctx, brand_id=brand_id)
    db.commit()
    return ctx


def make_job_record(
    db,
    brand_id: uuid.UUID,
    *,
    trace_id: str,
    state: str = JOB_STATE_ENQUEUED,
    arq_job_id: str | None = None,
    attempt_no: int | None = None,
    replaces: uuid.UUID | None = None,
    job_name: str = "generate_content_asset",
    worker_instance_id: str | None = None,
    business_entity_type: str = "content",
    business_entity_id: uuid.UUID | None = None,
    outbox_event_id: uuid.UUID | None = None,
) -> AutomationJobRecord:
    rec = job_records.register_enqueue(
        db,
        brand_id=brand_id,
        trace_id=trace_id,
        job_name=job_name,
        enqueue_token=f"tok-{uuid.uuid4().hex}",
        business_entity_type=business_entity_type,
        business_entity_id=business_entity_id or uuid.uuid4(),
        outbox_event_id=outbox_event_id,
    )
    rec.state = state
    rec.arq_job_id = arq_job_id
    rec.attempt_no = attempt_no if attempt_no is not None else rec.attempt_no
    rec.replaces_job_record_id = replaces
    rec.worker_instance_id = worker_instance_id
    db.commit()
    db.refresh(rec)
    return rec


def reload(record_id: uuid.UUID) -> AutomationJobRecord | None:
    with SessionLocal() as db:
        return db.get(AutomationJobRecord, record_id)

# ============================================================
# M26-01 统一 Trace Context
# ============================================================


def test_01_root_context_new_trace_id_and_correlation():
    a = tc.new_root_context(business_entity_type="content", business_entity_id=uuid.uuid4())
    b = tc.new_root_context(business_entity_type="content", business_entity_id=uuid.uuid4())
    assert len(a.trace_id) == 32
    assert a.trace_id != b.trace_id, "不同业务触发必须得到不同 trace_id"
    assert a.correlation_id == a.trace_id, "根上下文 correlation_id 默认等于 trace_id"
    assert a.causation_id is None


def test_02_job_params_only_identity_fields():
    entity_id = uuid.uuid4()
    ctx = tc.new_root_context(
        business_entity_type="content", business_entity_id=entity_id, idempotency_key="k-1"
    )
    params = ctx.job_params()
    assert params["trace_id"] == ctx.trace_id
    assert params["business_entity_id"] == str(entity_id)
    assert params["idempotency_key"] == "k-1"
    assert set(params).issubset(set(tc.JOB_PARAM_FIELDS))
    assert "password" not in params and "token" not in params and "request_body" not in params


def test_03_trace_context_contains_no_sensitive_payload():
    ctx = tc.new_root_context(business_entity_type="content", business_entity_id=uuid.uuid4())
    dumped = json.dumps(ctx.to_dict(), ensure_ascii=False).lower()
    for banned in ("secret", "password", "authorization", "bearer", "api_key"):
        assert banned not in dumped


def test_04_derive_keeps_original_trace_id():
    root = tc.new_root_context(business_entity_type="content", business_entity_id=uuid.uuid4())
    child = root.derive(causation_id="arq-job-1", business_entity_type="execution_task")
    assert child.trace_id == root.trace_id, "子任务不得覆盖原始 trace_id"
    assert child.causation_id == "arq-job-1"
    assert child.correlation_id == root.correlation_id
    assert child.business_entity_type == "execution_task"


def test_05_derive_does_not_mutate_root():
    root = tc.new_root_context(business_entity_type="content", business_entity_id=uuid.uuid4())
    root.derive(causation_id="x")
    assert root.causation_id is None


def test_06_context_from_job_params_roundtrip():
    root = tc.new_root_context(business_entity_type="content", business_entity_id=uuid.uuid4())
    restored = tc.TraceContext.from_job_params(root.job_params())
    assert restored == root


def test_07_job_params_without_trace_id_is_unlinked():
    assert tc.resolve_from_job_params({"entity_id": "x"}) is None
    assert tc.resolve_from_job_params({}) is None
    assert tc.resolve_from_job_params(None) is None


def test_08_merge_job_params_never_overwrites_trace_id():
    root = tc.new_root_context(business_entity_type="content", business_entity_id=uuid.uuid4())
    other = tc.new_root_context(business_entity_type="content", business_entity_id=uuid.uuid4())
    merged = tc.merge_job_params({"trace_id": other.trace_id}, root)
    assert merged["trace_id"] == other.trace_id, "已有 trace_id 不得被后续上下文覆盖"


def test_09_persist_context_is_idempotent():
    with SessionLocal() as db:
        ctx = tc.new_root_context(business_entity_type="content", business_entity_id=uuid.uuid4())
        first = tc.persist_context(db, ctx, brand_id=BRAND)
        db.commit()
        second = tc.persist_context(db, ctx, brand_id=BRAND)
        db.commit()
        assert first.id == second.id
        count = db.execute(
            select(AutomationTraceContext).where(AutomationTraceContext.trace_id == ctx.trace_id)
        ).scalars().all()
        assert len(count) == 1


def test_10_load_context_returns_none_when_absent():
    with SessionLocal() as db:
        assert tc.load_context(db, uuid.uuid4().hex) is None


def test_11_load_context_by_entity_uses_persisted_ids_only():
    entity_id = uuid.uuid4()
    with SessionLocal() as db:
        ctx = tc.new_root_context(
            business_entity_type="content", business_entity_id=entity_id
        )
        tc.persist_context(db, ctx, brand_id=BRAND)
        db.commit()
        found = tc.load_context_by_entity(
            db, brand_id=BRAND, business_entity_type="content", business_entity_id=entity_id
        )
        assert found is not None and found.trace_id == ctx.trace_id
        missed = tc.load_context_by_entity(
            db, brand_id=BRAND, business_entity_type="content", business_entity_id=uuid.uuid4()
        )
        assert missed is None, "不得按时间/标题猜测关联"


def test_12_context_from_event_carries_outbox_id():
    with SessionLocal() as db:
        ev = db.get(GrowthAutomationEvent, make_event(db, BRAND))
        ctx = tc.context_from_event(ev)
        assert ctx is not None
        assert ctx.outbox_event_id == str(ev.id)
        assert ctx.business_entity_id == str(ev.object_id)
        assert ctx.idempotency_key == ev.dedup_key


def test_13_context_from_historical_event_without_trace_is_none():
    with SessionLocal() as db:
        ev = db.get(GrowthAutomationEvent, make_event(db, BRAND))
        ev.trace_id = None
        db.commit()
        assert tc.context_from_event(ev) is None, "历史无 trace_id 必须标记未关联"


# ============================================================
# M26-02 Outbox → ARQ 关联 / ARQ Job ID 持久化
# ============================================================


def test_14_emit_business_event_writes_trace_columns_same_txn():
    with SessionLocal() as db:
        event = outbox.emit_business_event(
            db,
            event_type="content.published",
            brand_id=BRAND,
            object_type="content",
            object_id=uuid.uuid4(),
            dedup_key=f"m26-{uuid.uuid4().hex}",
        )
        assert event is not None
        trace_id = event.trace_id
        assert trace_id and len(trace_id) == 32
        db.commit()
    with SessionLocal() as db:
        row = tc.load_context(db, trace_id)
        assert row is not None, "业务事件产生时必须登记追踪上下文根"
        assert row.business_entity_type == "content"


def test_15_emit_business_event_dedup_keeps_original_trace():
    object_id = uuid.uuid4()
    dedup = f"m26-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        first = outbox.emit_business_event(
            db, event_type="content.published", brand_id=BRAND,
            object_type="content", object_id=object_id, dedup_key=dedup,
        )
        first_trace = first.trace_id
        db.commit()
    with SessionLocal() as db:
        again = outbox.emit_business_event(
            db, event_type="content.published", brand_id=BRAND,
            object_type="content", object_id=object_id, dedup_key=dedup,
        )
        assert again is None, "重复事件不得产生新事件行"
        db.commit()
    with SessionLocal() as db:
        count = db.execute(
            select(GrowthAutomationEvent).where(GrowthAutomationEvent.dedup_key == dedup)
        ).scalars().all()
        assert len(count) == 1
        assert count[0].trace_id == first_trace


def test_16_register_enqueue_persists_linkage():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = job_records.register_enqueue(
            db,
            brand_id=BRAND,
            trace_id=ctx.trace_id,
            job_name="generate_content_asset",
            enqueue_token=f"tok-{uuid.uuid4().hex}",
            business_entity_type="content",
            business_entity_id=ctx.business_entity_id,
            idempotency_key=ctx.idempotency_key,
        )
        db.commit()
        record_id = rec.id
        assert rec.state == JOB_STATE_PENDING
        assert rec.arq_job_id is None, "未确认入队前不得用令牌冒充 ARQ Job ID"
    with SessionLocal() as db:
        row = db.get(AutomationJobRecord, record_id)
        assert row.trace_id == ctx.trace_id
        assert str(row.business_entity_id) == ctx.business_entity_id


def test_17_register_enqueue_same_token_is_idempotent():
    token = f"tok-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        a = job_records.register_enqueue(
            db, brand_id=BRAND, trace_id=ctx.trace_id, job_name="generate_content_asset",
            enqueue_token=token, business_entity_type="content", business_entity_id=uuid.uuid4(),
        )
        db.commit()
        b = job_records.register_enqueue(
            db, brand_id=BRAND, trace_id=ctx.trace_id, job_name="generate_content_asset",
            enqueue_token=token, business_entity_type="content", business_entity_id=uuid.uuid4(),
        )
        db.commit()
        assert a.id == b.id, "重复登记不得制造重复 Job 记录"


def test_18_mark_enqueued_persists_real_arq_job_id():
    arq_job_id = f"arq-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_PENDING)
        record_id = rec.id
    job_records.mark_enqueued(record_id, arq_job_id)
    row = reload(record_id)
    assert row.state == JOB_STATE_ENQUEUED
    assert row.arq_job_id == arq_job_id
    assert row.enqueued_at is not None
    with SessionLocal() as db:
        assert job_records.get_by_arq_job_id(db, arq_job_id).id == record_id


def test_19_arq_job_id_is_unique():
    arq_job_id = f"arq-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        a = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_PENDING)
        b = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_PENDING)
        a_id, b_id = a.id, b.id
    job_records.mark_enqueued(a_id, arq_job_id)
    with pytest.raises(Exception):
        job_records.mark_enqueued(b_id, arq_job_id)
    assert reload(a_id).arq_job_id == arq_job_id


def test_20_mark_enqueue_failed_keeps_evidence():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_PENDING)
        record_id = rec.id
    job_records.mark_enqueue_failed(record_id, "Redis 连接被拒绝")
    row = reload(record_id)
    assert row.state == JOB_STATE_ENQUEUE_FAILED
    assert row.arq_job_id is None
    assert "Redis" in row.last_error


def test_21_mark_enqueue_uncertain_is_not_auto_retried():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_PENDING)
        record_id = rec.id
    job_records.mark_enqueue_uncertain(record_id, "入队超时，结果未知")
    row = reload(record_id)
    assert row.state == JOB_STATE_UNCERTAIN
    assert row.arq_job_id is None, "不确定状态不得写入未经验证的 Job ID"


def test_22_mark_started_records_worker_ownership():
    arq_job_id = f"arq-{uuid.uuid4().hex}"
    iid = f"host-m26:{uuid.uuid4().hex[:8]}:b1"
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id)
        record_id = rec.id
        job_records.mark_enqueued(record_id, arq_job_id)
    job_records.mark_started(arq_job_id, worker_instance_id=iid, job_try=1)
    row = reload(record_id)
    assert row.state == JOB_STATE_STARTED
    assert row.worker_instance_id == iid
    assert row.started_at is not None


def test_23_mark_finished_terminal_not_overwritten():
    arq_job_id = f"arq-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id)
        record_id = rec.id
        job_records.mark_enqueued(record_id, arq_job_id)
    job_records.mark_started(arq_job_id, worker_instance_id="w-1")
    job_records.mark_finished(arq_job_id, succeeded=True)
    assert reload(record_id).state == JOB_STATE_SUCCEEDED
    job_records.mark_finished(arq_job_id, succeeded=False, message="迟到的重复回调")
    row = reload(record_id)
    assert row.state == JOB_STATE_SUCCEEDED, "已终态记录不得被迟到回调改写"
    assert row.last_error is None


def test_24_mark_started_unknown_job_is_noop():
    assert job_records.mark_started(f"arq-{uuid.uuid4().hex}", worker_instance_id="w-x") is None


def test_25_retry_attempt_links_to_previous_record():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        first = make_job_record(
            db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_FAILED, arq_job_id="arq-a"
        )
        first_id = first.id
        second = job_records.register_enqueue(
            db, brand_id=BRAND, trace_id=ctx.trace_id, job_name="generate_content_asset",
            enqueue_token=f"tok-{uuid.uuid4().hex}", business_entity_type="content",
            business_entity_id=first.business_entity_id, replaces_job_record_id=first_id,
        )
        db.commit()
        assert second.attempt_no == 2
        assert second.replaces_job_record_id == first_id
        assert second.trace_id == first.trace_id, "重试沿用原始 trace_id"


def test_26_retry_rejected_when_previous_not_terminal():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        first = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_ENQUEUED)
        with pytest.raises(job_records.JobRecordError):
            job_records.register_enqueue(
                db, brand_id=BRAND, trace_id=ctx.trace_id, job_name="generate_content_asset",
                enqueue_token=f"tok-{uuid.uuid4().hex}", business_entity_type="content",
                business_entity_id=first.business_entity_id,
                replaces_job_record_id=first.id,
            )
        db.rollback()


def test_27_retry_jobs_not_merged_into_one_execution():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        first = make_job_record(
            db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_FAILED, arq_job_id="arq-old"
        )
        first_id = first.id
        entity_id = first.business_entity_id
    second = None
    with SessionLocal() as db:
        second = job_records.register_enqueue(
            db, brand_id=BRAND, trace_id=ctx.trace_id, job_name="generate_content_asset",
            enqueue_token=f"tok-{uuid.uuid4().hex}", business_entity_type="content",
            business_entity_id=entity_id, replaces_job_record_id=first_id,
        )
        db.commit()
        second_id = second.id
    job_records.mark_enqueued(second_id, "arq-new")
    with SessionLocal() as db:
        rows = db.execute(
            select(AutomationJobRecord).where(AutomationJobRecord.trace_id == ctx.trace_id)
        ).scalars().all()
        assert len(rows) == 2, "原 Job 与新 Job 必须各自独立记录"
        old = db.get(AutomationJobRecord, first_id)
        assert old.state == JOB_STATE_FAILED and old.arq_job_id == "arq-old"
        new = db.get(AutomationJobRecord, second_id)
        assert new.arq_job_id == "arq-new" and new.attempt_no == 2


def test_28_reconcile_matches_verified_job_id():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        record_id = rec.id
        result = job_records.reconcile_job(db, rec, arq_job_id="arq-verified")
        assert result["reconciled"] is True
        assert result["requires_manual_confirmation"] is False
    assert reload(record_id).state == JOB_STATE_ENQUEUED
    assert reload(record_id).arq_job_id == "arq-verified"


def test_29_reconcile_without_job_id_requires_manual_confirmation():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        result = job_records.reconcile_job(db, rec, arq_job_id=None)
        assert result["reconciled"] is False
        assert result["requires_manual_confirmation"] is True
        assert rec.state == JOB_STATE_UNCERTAIN, "无法确认时不得自动改写状态"


def test_30_reconcile_rejects_job_id_of_other_record():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        owner = make_job_record(
            db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_ENQUEUED, arq_job_id="arq-owner"
        )
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        record_id = rec.id
        result = job_records.reconcile_job(db, rec, arq_job_id="arq-owner")
        assert result["reconciled"] is False
        assert result["requires_manual_confirmation"] is True
        assert "不能合并" in result["reason"]
    assert reload(record_id).state == JOB_STATE_UNCERTAIN


def test_31_manual_confirm_enqueued():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        record_id = rec.id
        result = job_records.confirm_manually(
            db, rec, action="confirm_enqueued", reason="人工核对 Redis 队列确认已入队", actor="ops-1"
        )
        assert result["state_before"] == JOB_STATE_UNCERTAIN
        assert result["state_after"] == JOB_STATE_ENQUEUED
    row = reload(record_id)
    assert "ops-1" in row.last_error and "人工核对" in row.last_error


def test_32_manual_confirm_abandon_marks_abandoned():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        record_id = rec.id
        job_records.confirm_manually(
            db, rec, action="abandon", reason="确认未产生业务动作，放弃该次入队", actor="ops-2"
        )
    assert reload(record_id).state == JOB_STATE_ABANDONED


def test_33_manual_confirm_rejects_non_uncertain():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_ENQUEUED)
        with pytest.raises(job_records.JobRecordError):
            job_records.confirm_manually(db, rec, action="abandon", reason="x", actor="ops")
        db.rollback()


# ============================================================
# M26-04 分布式 Worker：真实独立进程竞争（不使用 Mock）
# ============================================================

# 子进程脚本：登记独立 Worker 实例 → 真实 claim_runs → 汇报领取结果。
# 两个进程通过文件锁栅栏同时起跑，使用真实 PostgreSQL 行锁（SKIP LOCKED）竞争。
_CLAIM_SCRIPT = textwrap.dedent(
    """
    import json, sys, time
    from pathlib import Path
    from app.automation_operations import worker
    from app.db.session import SessionLocal
    from app.growth_automation.dispatcher import claim_runs

    start_file = Path(sys.argv[1])
    out_file = Path(sys.argv[2])
    ready_file = Path(sys.argv[3])
    instance = worker.new_instance_id()
    with SessionLocal() as db:
        worker.register_worker(db, instance)
        db.commit()
    ready_file.write_text(instance, encoding="utf-8")
    while not start_file.exists():
        time.sleep(0.02)
    claimed = claim_runs(limit=200)
    with SessionLocal() as db:
        worker.beat(db, instance)
        db.commit()
    out_file.write_text(
        json.dumps({"instance": instance, "claimed": [str(c) for c in claimed]}),
        encoding="utf-8",
    )
    """
)


def _spawn_claim_workers(tmp_path: Path, count: int) -> tuple[list, list]:
    start_file = tmp_path / "go.flag"
    script = tmp_path / "claim_worker.py"
    script.write_text(_CLAIM_SCRIPT, encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_ROOT)
    procs, outs = [], []
    ready_files = []
    for index in range(count):
        out = tmp_path / f"claim-{index}.json"
        ready = tmp_path / f"ready-{index}.flag"
        procs.append(
            subprocess.Popen(
                [sys.executable, str(script), str(start_file), str(out), str(ready)],
                cwd=str(BACKEND_ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        )
        outs.append(out)
        ready_files.append(ready)
    # 两个进程都完成实例登记后统一放行 → 真实并发竞争同一任务
    deadline = time.time() + 120
    while time.time() < deadline:
        if all(path.exists() for path in ready_files):
            break
        for proc in procs:
            if proc.poll() is not None and proc.returncode != 0:
                _, err = proc.communicate()
                raise AssertionError(f"子进程启动失败: {err.decode('utf-8', 'replace')}")
        time.sleep(0.05)
    assert all(path.exists() for path in ready_files), "Worker 子进程未在超时内就绪"
    start_file.write_text("go", encoding="utf-8")
    return procs, outs


def _collect(procs, outs) -> list[dict]:
    results = []
    for proc, out in zip(procs, outs):
        stdout, stderr = proc.communicate(timeout=120)
        assert proc.returncode == 0, f"子进程失败: {stderr.decode('utf-8', 'replace')}"
        results.append(json.loads(out.read_text(encoding="utf-8")))
    return results


def test_34_two_processes_compete_single_claim(tmp_path):
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="pending")
    procs, outs = _spawn_claim_workers(tmp_path, 2)
    results = _collect(procs, outs)
    winners = [r for r in results if str(run_id) in r["claimed"]]
    assert len(results) == 2
    assert len(winners) == 1, f"同一任务只能被一个 Worker 领取: {results}"
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        # pending 被领取后保持 pending（running/waiting 才转 evaluating），领取证据是 fencing/owner
        assert row.status == "pending"
        assert row.worker_instance_id == winners[0]["instance"]
        assert row.fencing_token == 1
    assert results[0]["instance"] != results[1]["instance"], "进程实例标识必须各自独立"


def test_35_competing_worker_does_not_execute_again(tmp_path):
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="pending")
    procs, outs = _spawn_claim_workers(tmp_path, 2)
    results = _collect(procs, outs)
    loser = next(r for r in results if str(run_id) not in r["claimed"])
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        token = row.fencing_token
        loser_token = token - 1
    assert loser_token < token
    with SessionLocal() as db:
        assert dispatcher.verify_fencing(db, run_id, "not-the-lease", loser_token) is False


def test_36_process_instances_have_independent_heartbeats(tmp_path):
    procs, outs = _spawn_claim_workers(tmp_path, 2)
    results = _collect(procs, outs)
    ids = [r["instance"] for r in results]
    with SessionLocal() as db:
        for iid in ids:
            row = worker.get_worker(db, iid)
            assert row is not None and row["state"] == worker.STATE_RUNNING
    assert ids[0] != ids[1]


def test_37_restart_produces_new_instance_id(tmp_path):
    script = tmp_path / "new_id.py"
    script.write_text(
        "import sys\nfrom app.automation_operations import worker\nprint(worker.new_instance_id())\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_ROOT)
    ids = []
    for _ in range(2):
        out = subprocess.run(
            [sys.executable, str(script)], cwd=str(BACKEND_ROOT), env=env,
            capture_output=True, text=True, timeout=120,
        )
        assert out.returncode == 0, out.stderr
        ids.append(out.stdout.strip())
    assert ids[0] != ids[1], "Worker 重启必须产生新实例标识"


def test_38_expired_lease_safely_recovered():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        old_expiry = datetime.now(timezone.utc) - timedelta(hours=1)
        run_id = make_run(
            db, BRAND, rule_id, status="running",
            lease_expires_at=old_expiry, started_at=old_expiry,
        )
        row = db.get(GrowthAutomationRun, run_id)
        row.lease_token = "old-lease"
        row.fencing_token = 5
        db.commit()
    claimed = dispatcher.claim_runs(limit=200)
    assert run_id in claimed
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        assert row.status == "evaluating"
        assert row.lease_token != "old-lease"
        assert row.fencing_token == 6, "回收必须递增 fencing token"
        actions = db.execute(
            select(GrowthAutomationRunHistory.action).where(
                GrowthAutomationRunHistory.run_id == run_id
            )
        ).scalars().all()
        assert "lease_recovered" in actions


def test_39_active_task_not_reclaimed():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(
            db, BRAND, rule_id, status="running",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=120),
        )
    claimed = dispatcher.claim_runs(limit=200)
    assert run_id not in claimed, "正在执行且租约未过期的任务不得被重复领取"
    with SessionLocal() as db:
        assert db.get(GrowthAutomationRun, run_id).status == "running"


def test_40_concurrent_retry_does_not_duplicate_business_task():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="failed", retry_count=3)
        first = dispatcher.manual_retry(db, run_id, actor="ops", reason="人工重试")
        assert first["status"] == "pending"
        with pytest.raises(Exception):
            dispatcher.manual_retry(db, run_id, actor="ops", reason="重复点击重试")
        db.rollback()
    with SessionLocal() as db:
        assert db.get(GrowthAutomationRun, run_id).status == "pending"
        assert db.get(GrowthAutomationRun, run_id).retry_count == 0


# ============================================================
# M26-06 Fencing 与并发安全
# ============================================================


def test_41_claim_increments_fencing_token_monotonically():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="pending")
    tokens = []
    for _ in range(3):
        with SessionLocal() as db:
            row = db.get(GrowthAutomationRun, run_id)
            row.lease_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
            row.status = "pending"
            db.commit()
        assert run_id in dispatcher.claim_runs(limit=200)
        with SessionLocal() as db:
            tokens.append(db.get(GrowthAutomationRun, run_id).fencing_token)
    assert tokens == [1, 2, 3], f"fencing token 必须单调递增: {tokens}"


def test_42_stale_token_cannot_write():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="pending")
    dispatcher.claim_runs(limit=200)
    with SessionLocal() as db:
        stale_token = db.get(GrowthAutomationRun, run_id).fencing_token
        row = db.get(GrowthAutomationRun, run_id)
        row.status = "pending"
        row.lease_expires_at = None
        db.commit()
    dispatcher.claim_runs(limit=200)  # 第二个 Worker 接管 → token+1
    with SessionLocal() as db:
        outcome = dispatcher.execute_run(db, run_id, None, stale_token)
        assert outcome["result"] == "lease_lost"
        assert outcome["reason"] == "fencing_token_stale"


def test_43_old_token_cannot_overwrite_new_result():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="pending")
    dispatcher.claim_runs(limit=200)
    with SessionLocal() as db:
        old_token = db.get(GrowthAutomationRun, run_id).fencing_token
        row = db.get(GrowthAutomationRun, run_id)
        row.status = "pending"
        row.lease_expires_at = None
        db.commit()
    dispatcher.claim_runs(limit=200)
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        assert row.fencing_token == old_token + 1
        assert dispatcher.verify_fencing_locked(db, run_id, old_token, allow_released=True) is False
        assert dispatcher.verify_fencing_locked(
            db, run_id, row.fencing_token, allow_released=True
        ) is True


def test_44_lease_renewal_checks_holder():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="pending")
    dispatcher.claim_runs(limit=200)
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        token, lease = row.fencing_token, row.lease_token
        assert dispatcher.verify_fencing(db, run_id, lease, token) is True
        assert dispatcher.verify_fencing(db, run_id, "other-lease", token) is False
        assert dispatcher.verify_fencing(db, run_id, None, token) is False


def test_45_complete_and_failure_verify_execution_right():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="pending")
    dispatcher.claim_runs(limit=200)
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        token, lease = row.fencing_token, row.lease_token
    # 完成/失败允许已释放租约，但 fencing token 必须仍有效
    with SessionLocal() as db:
        assert dispatcher.verify_fencing(db, run_id, None, token, allow_released=True) is True
        assert dispatcher.verify_fencing(db, run_id, None, token + 1, allow_released=True) is False


def test_46_concurrent_recovery_single_executor():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(
            db, BRAND, rule_id, status="running",
            lease_expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
        row = db.get(GrowthAutomationRun, run_id)
        row.lease_token = "dead-lease"
        row.fencing_token = 2
        db.commit()
    dispatcher.claim_runs(limit=200)
    with SessionLocal() as db:
        first_token = db.get(GrowthAutomationRun, run_id).fencing_token
        row = db.get(GrowthAutomationRun, run_id)
        row.status = "running"
        row.lease_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    dispatcher.claim_runs(limit=200)
    with SessionLocal() as db:
        second_token = db.get(GrowthAutomationRun, run_id).fencing_token
        assert second_token == first_token + 1
        assert dispatcher.verify_fencing(
            db, run_id, "dead-lease", first_token
        ) is False, "并发恢复后旧执行权必须失效"


def test_47_crash_release_skipped_when_taken_over():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(
            db, BRAND, rule_id, status="running",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(seconds=120),
        )
        row = db.get(GrowthAutomationRun, run_id)
        row.lease_token = "new-lease"
        row.fencing_token = 3
        db.commit()
    dispatcher._mark_run_crash(run_id, "旧 Worker 崩溃", fencing_token=2)
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        assert row.lease_token == "new-lease", "旧 Worker 崩溃不得释放新执行者的租约"
        assert row.fencing_token == 3


# ============================================================
# M26-05 关键故障点注入（真实事务与持久化数据）
# ============================================================


def _claim_one(run_id):
    claimed = dispatcher.claim_runs(limit=200)
    assert run_id in claimed
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        return row.lease_token, int(row.fencing_token)


# 场景 A：Outbox 事件已提交，尚未入队
def test_48_scenario_a_event_committed_not_enqueued_is_rediscovered():
    with SessionLocal() as db:
        event_id = make_event(db, BRAND, status="pending")
        trace_id = db.get(GrowthAutomationEvent, event_id).trace_id
    assert trace_id, "事件产生时必须带 trace_id"
    with SessionLocal() as db:
        # 模拟调度进程重启：重新发现 pending 事件
        pending = db.execute(
            select(GrowthAutomationEvent).where(
                GrowthAutomationEvent.id == event_id, GrowthAutomationEvent.status == "pending"
            )
        ).scalar_one_or_none()
        assert pending is not None, "重启后必须能重新发现已提交未入队的事件"
        assert pending.trace_id == trace_id, "重新发现不得改变原始链路"
    with SessionLocal() as db:
        count = db.execute(
            select(func.count()).select_from(GrowthAutomationEvent).where(
                GrowthAutomationEvent.dedup_key == db.get(GrowthAutomationEvent, event_id).dedup_key
            )
        ).scalar()
        assert count == 1, "重新投递不得产生重复业务动作"


# 场景 B：ARQ 入队成功，Job ID 尚未持久化
def test_49_scenario_b_uncertain_enqueue_requires_verification():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_PENDING)
        record_id = rec.id
    # 入队已发生但进程在写回 Job ID 前中断
    job_records.mark_enqueue_uncertain(record_id, "写回 Job ID 前进程中断")
    assert reload(record_id).state == JOB_STATE_UNCERTAIN
    assert reload(record_id).arq_job_id is None
    # 不允许盲目重投：只有核对或人工确认两条路径
    with SessionLocal() as db:
        rec = db.get(AutomationJobRecord, record_id)
        no_info = job_records.reconcile_job(db, rec, arq_job_id=None)
        assert no_info["requires_manual_confirmation"] is True
        assert rec.state == JOB_STATE_UNCERTAIN
        with pytest.raises(job_records.JobRecordError):
            job_records.register_enqueue(
                db, brand_id=BRAND, trace_id=ctx.trace_id, job_name="generate_content_asset",
                enqueue_token=f"tok-{uuid.uuid4().hex}", business_entity_type="content",
                business_entity_id=rec.business_entity_id, replaces_job_record_id=record_id,
            )
        db.rollback()
    # 用可验证 ARQ Job ID 核对
    with SessionLocal() as db:
        rec = db.get(AutomationJobRecord, record_id)
        ok = job_records.reconcile_job(db, rec, arq_job_id="arq-redis-verified")
        assert ok["reconciled"] is True
    assert reload(record_id).state == JOB_STATE_ENQUEUED


# 场景 C：Worker 已领取任务，尚未开始业务执行
def test_50_scenario_c_lease_recovered_after_claim():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="pending")
    old_lease, old_token = _claim_one(run_id)
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        row.lease_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    claimed = dispatcher.claim_runs(limit=200)
    assert run_id in claimed
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        assert row.fencing_token == old_token + 1
        assert row.lease_token != old_lease
        # 原 Worker 恢复后不得继续执行过期任务
        outcome = dispatcher.execute_run(db, run_id, old_lease, old_token)
        assert outcome["result"] == "lease_lost"


# 场景 D：业务动作已完成，回执尚未持久化
def test_51_scenario_d_completed_action_not_duplicated():
    counter = {"calls": 0}

    def handler(db, run, params):
        counter["calls"] += 1
        return {"task_id": str(uuid.uuid4())}

    from app.growth_automation import actions as actions_mod

    actions_mod._ACTION_REGISTRY["m26_probe_action"] = handler
    try:
        with SessionLocal() as db:
            rule_id = make_rule(db, BRAND)
            run_id = make_run(db, BRAND, rule_id, status="pending")
            run = db.get(GrowthAutomationRun, run_id)
            first = actions_mod.execute_action(db, run, "m26_probe_action", {})
            # 回执已 flush 但事务未提交即中断 → 回滚
            db.rollback()
        with SessionLocal() as db:
            run = db.get(GrowthAutomationRun, run_id)
            again = actions_mod.execute_action(db, run, "m26_probe_action", {})
            db.commit()
        assert counter["calls"] == 2
        # 回执持久化后，再执行必须命中幂等，不再调用业务动作
        with SessionLocal() as db:
            run = db.get(GrowthAutomationRun, run_id)
            third = actions_mod.execute_action(db, run, "m26_probe_action", {})
            db.commit()
            assert third == again
        assert counter["calls"] == 2, "已持久化回执后不得重复执行 M16 动作"
        assert first  # 首次结果存在（未提交）
    finally:
        actions_mod._ACTION_REGISTRY.pop("m26_probe_action", None)


# 场景 E：业务回执已持久化，Worker 尚未确认完成
def test_52_scenario_e_receipt_persisted_job_not_confirmed():
    arq_job_id = f"arq-{uuid.uuid4().hex}"
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id)
        record_id = rec.id
        job_records.mark_enqueued(record_id, arq_job_id)
    job_records.mark_started(arq_job_id, worker_instance_id="w-crash")
    assert reload(record_id).state == JOB_STATE_STARTED
    # 重启后识别：ARQ Job 已开始但未确认结束，链路仍需收敛
    with SessionLocal() as db:
        rec = job_records.get_by_arq_job_id(db, arq_job_id)
        assert rec is not None and rec.finished_at is None
    job_records.mark_finished(arq_job_id, succeeded=True)
    row = reload(record_id)
    assert row.state == JOB_STATE_SUCCEEDED
    assert row.finished_at is not None


# 场景 F：Worker 在任务执行中被强制终止
def test_53_scenario_f_forced_kill_blocks_stale_writer():
    with SessionLocal() as db:
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="pending")
    old_lease, old_token = _claim_one(run_id)
    # Worker 被强杀：心跳过期 + 租约过期
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        row.lease_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    with SessionLocal() as db:
        iid = f"host-kill:{uuid.uuid4().hex[:8]}:b1"
        worker.register_worker(db, iid)
        db.execute(
            WorkerHeartbeat.__table__.update()
            .where(WorkerHeartbeat.instance_id == iid)
            .values(last_heartbeat_at=datetime.now(timezone.utc) - timedelta(
                seconds=worker.HEARTBEAT_STALE_SECONDS + 60
            ))
        )
        db.commit()
        assert worker.get_worker(db, iid)["state"] == worker.STATE_STALE
    claimed = dispatcher.claim_runs(limit=200)
    assert run_id in claimed
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        assert row.status == "pending"
        assert row.fencing_token == old_token + 1
        assert dispatcher.verify_fencing_locked(db, run_id, old_token, allow_released=True) is False
        dispatcher._mark_run_crash(run_id, "被强杀", fencing_token=old_token)
    with SessionLocal() as db:
        row = db.get(GrowthAutomationRun, run_id)
        assert row.lease_token is not None, "旧 Worker 恢复不得释放新执行者租约"


# ============================================================
# M26-03 端到端链路详情
# ============================================================


def _full_trace_chain(db, brand_id):
    """构造一条真实持久化链路：Outbox → Job → Run → M16 任务。"""
    event = outbox.emit_business_event(
        db,
        event_type="content.published",
        brand_id=brand_id,
        object_type="content",
        object_id=uuid.uuid4(),
        dedup_key=f"m26-chain-{uuid.uuid4().hex}",
    )
    db.commit()
    trace_id = event.trace_id
    rule_id = make_rule(db, brand_id)
    run_id = make_run(db, brand_id, rule_id, status="pending", event_id=event.id, trace_id=trace_id)
    arq_job_id = f"arq-{uuid.uuid4().hex}"
    rec = job_records.register_enqueue(
        db, brand_id=brand_id, trace_id=trace_id, job_name="generate_content_asset",
        enqueue_token=f"tok-{uuid.uuid4().hex}", business_entity_type="content",
        business_entity_id=event.object_id, outbox_event_id=event.id,
        idempotency_key=event.dedup_key,
    )
    db.commit()
    record_id = rec.id
    job_records.mark_enqueued(record_id, arq_job_id)
    job_records.mark_started(arq_job_id, worker_instance_id="w-chain")
    return trace_id, event.id, run_id, record_id, arq_job_id


def test_54_trace_shows_outbox_job_run_nodes():
    with SessionLocal() as db:
        trace_id, event_id, run_id, record_id, arq_job_id = _full_trace_chain(db, BRAND)
        detail = traces.build_trace(db, trace_id=trace_id, brand_id=BRAND)
    kinds = [node["kind"] for node in detail["nodes"]]
    assert "outbox_event" in kinds
    assert "arq_job" in kinds
    assert "automation_run" in kinds
    assert detail["linked"] is True
    ids = {node["id"] for node in detail["nodes"]}
    assert str(event_id) in ids and str(run_id) in ids and str(record_id) in ids


def test_55_trace_links_real_arq_job_id_and_worker():
    with SessionLocal() as db:
        trace_id, *_ = _full_trace_chain(db, BRAND)
        detail = traces.build_trace(db, trace_id=trace_id, brand_id=BRAND)
    assert detail["links"]["arq_job_id"]["linked"] is True
    assert detail["links"]["arq_job_id"]["state"] == JOB_STATE_STARTED
    assert detail["links"]["worker_id"] == "w-chain" or detail["links"]["worker_linked"] is True
    assert detail["links"]["business_entity"]["object_type"] == "content"


def test_56_trace_shows_retry_timeline_across_attempts():
    with SessionLocal() as db:
        trace_id, event_id, run_id, record_id, arq_job_id = _full_trace_chain(db, BRAND)
        job_records.mark_finished(arq_job_id, succeeded=False, message="执行失败")
        first = db.get(AutomationJobRecord, record_id)
        second = job_records.register_enqueue(
            db, brand_id=BRAND, trace_id=trace_id, job_name="generate_content_asset",
            enqueue_token=f"tok-{uuid.uuid4().hex}", business_entity_type="content",
            business_entity_id=first.business_entity_id,
            outbox_event_id=event_id, replaces_job_record_id=record_id,
        )
        db.commit()
        second_id = second.id
        job_records.mark_enqueued(second_id, "arq-retry-2")
        detail = traces.build_trace(db, trace_id=trace_id, brand_id=BRAND)
    assert detail["attempts"] == 2
    assert len(detail["retry_timeline"]) >= 2
    assert any(item["attempt_no"] == 2 for item in detail["retry_timeline"])


def test_57_trace_marks_uncertain_record():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_PENDING)
        record_id = rec.id
        job_records.mark_enqueue_uncertain(record_id, "入队结果不确定")
        db.expire_all()  # 跨 session 写入后刷新 identity map，模拟真实 API 新请求
        detail = traces.build_trace(db, trace_id=ctx.trace_id, brand_id=BRAND)
    assert detail["uncertain"] is True
    uncertain_nodes = [n for n in detail["nodes"] if n["kind"] == "arq_job" and n["uncertain"]]
    assert len(uncertain_nodes) == 1


def test_58_trace_failures_include_reason():
    with SessionLocal() as db:
        ctx = new_trace(db, BRAND)
        rec = make_job_record(
            db, BRAND, trace_id=ctx.trace_id, state=JOB_STATE_FAILED, arq_job_id="arq-f"
        )
        rec.last_error = "动作执行异常：TimeoutError"
        db.commit()
        detail = traces.build_trace(db, trace_id=ctx.trace_id, brand_id=BRAND)
    assert detail["failures"]
    assert any("TimeoutError" in json.dumps(f, ensure_ascii=False) for f in detail["failures"])


def test_59_trace_marks_historical_incomplete():
    with SessionLocal() as db:
        event_id = make_event(db, BRAND)
        ev = db.get(GrowthAutomationEvent, event_id)
        ev.trace_id = None
        db.commit()
        rule_id = make_rule(db, BRAND)
        make_run(db, BRAND, rule_id, status="succeeded", event_id=event_id, trace_id=None)
        detail = traces.build_trace(db, trace_id=str(event_id), brand_id=BRAND)
    assert detail["historical_incomplete"] is True
    assert detail["verifiable"] is False
    assert detail["unlinked_nodes"]


def test_60_trace_unknown_hex_is_unlinked_not_fabricated():
    with SessionLocal() as db:
        detail = traces.build_trace(db, trace_id=uuid.uuid4().hex, brand_id=BRAND)
    assert detail["linked"] is False
    assert detail["nodes"] == []
    assert "unlinked_reason" in detail


def test_61_trace_rejects_invalid_id():
    with SessionLocal() as db:
        with pytest.raises(ValueError):
            traces.build_trace(db, trace_id="not-a-trace", brand_id=BRAND)


def test_62_trace_includes_m16_execution_task_when_present():
    from app.models import GrowthDecision, GrowthExecutionPlan, GrowthExecutionTask

    with SessionLocal() as db:
        decision = GrowthDecision(
            brand_id=BRAND, decision_type="content", target_type="brand",
            target_label="M26 追踪", recommendation="创建内容任务", created_by="test",
        )
        db.add(decision)
        db.flush()
        plan = GrowthExecutionPlan(
            brand_id=BRAND, decision_id=decision.id, plan_name=f"M26-{uuid.uuid4().hex[:8]}",
            created_by="test",
        )
        db.add(plan)
        db.flush()
        task = GrowthExecutionTask(
            brand_id=BRAND, execution_plan_id=plan.id, task_type="content_generation",
            title="M26 追踪执行任务", priority="high", created_by="test",
        )
        db.add(task)
        db.flush()
        rule_id = make_rule(db, BRAND)
        run_id = make_run(db, BRAND, rule_id, status="succeeded")
        run = db.get(GrowthAutomationRun, run_id)
        run.execution_task_id = task.id
        db.commit()
        detail = traces.build_trace(db, trace_id=str(run_id), brand_id=BRAND)
    kinds = [n["kind"] for n in detail["nodes"]]
    assert "execution_task" in kinds
    assert detail["links"]["execution_task_id"] == str(task.id)


def test_63_m24_governance_run_linked_by_trace():
    from app.automation_governance.alerting import schedules
    from app.models.automation_governance_alerting import AutomationGovernanceSchedule

    with SessionLocal() as db:
        schedule = AutomationGovernanceSchedule(
            brand_id=BRAND,
            name=f"M26巡检-{uuid.uuid4().hex[:8]}",
            interval_minutes=60,
            config_fingerprint=uuid.uuid4().hex,
            next_run_at=NOW,
            created_by="test",
        )
        db.add(schedule)
        db.commit()
        run, created = schedules.create_run(db, schedule, trigger="manual", requested_by="test")
        db.commit()
        run_id = run.id
        trace_id = run.trace_id
        assert trace_id, "M24 巡检运行必须建立追踪上下文"
    with SessionLocal() as db:
        detail = traces.build_trace(db, trace_id=trace_id, brand_id=BRAND)
    assert "governance_run" in [n["kind"] for n in detail["nodes"]]
    assert detail["links"]["governance_run_id"] == str(run_id)


def test_64_m24_paused_schedule_not_resumed_by_trace():
    from app.automation_governance.alerting import schedules
    from app.models.automation_governance_alerting import AutomationGovernanceSchedule

    with SessionLocal() as db:
        schedule = AutomationGovernanceSchedule(
            brand_id=BRAND,
            name=f"M26暂停巡检-{uuid.uuid4().hex[:8]}",
            interval_minutes=60,
            config_fingerprint=uuid.uuid4().hex,
            next_run_at=NOW,
            created_by="test",
        )
        db.add(schedule)
        db.commit()
        run, _ = schedules.create_run(db, schedule, trigger="manual", requested_by="test")
        db.commit()
        trace_id = run.trace_id
        schedule_id = schedule.id
    # 只读追踪不得改变巡检暂停/启用状态
    with SessionLocal() as db:
        before = db.get(AutomationGovernanceSchedule, schedule_id).status
        traces.build_trace(db, trace_id=trace_id, brand_id=BRAND)
        db.commit()
        after = db.get(AutomationGovernanceSchedule, schedule_id).status
        assert before == after


# ============================================================
# M26-07 运维检索 API / 品牌隔离 / RBAC
# ============================================================


def test_65_trace_api_returns_full_chain(client, admin, brand):
    with SessionLocal() as db:
        trace_id, event_id, run_id, record_id, arq_job_id = _full_trace_chain(db, brand)
    resp = client.get(f"{API}/traces/{trace_id}", params={"brand_id": str(brand)}, headers=admin[0])
    assert_status(resp, 200)
    body = resp.json()
    assert body["linked"] is True
    assert body["links"]["arq_job_id"]["job_id"] == arq_job_id
    assert body["nodes"]


def test_66_trace_api_invalid_id_returns_400(client, admin, brand):
    resp = client.get(f"{API}/traces/not-a-trace", params={"brand_id": str(brand)}, headers=admin[0])
    assert_status(resp, 400)
    assert error_code(resp) == "INVALID_TRACE_ID"


def test_67_search_links_by_trace_id(client, admin, brand):
    with SessionLocal() as db:
        trace_id, *_ = _full_trace_chain(db, brand)
    resp = client.get(f"{API}/links/search", params={"brand_id": str(brand), "trace_id": trace_id}, headers=admin[0])
    assert_status(resp, 200)
    body = resp.json()
    assert body["counts"]["job_records"] >= 1
    assert all(row["trace_id"] == trace_id for row in body["job_records"])


def test_68_search_links_by_arq_job_id(client, admin, brand):
    with SessionLocal() as db:
        trace_id, event_id, run_id, record_id, arq_job_id = _full_trace_chain(db, brand)
    resp = client.get(f"{API}/links/search", params={"brand_id": str(brand), "arq_job_id": arq_job_id}, headers=admin[0])
    assert_status(resp, 200)
    rows = resp.json()["job_records"]
    assert any(row["arq_job_id"] == arq_job_id for row in rows)


def test_69_search_links_by_outbox_event_id(client, admin, brand):
    with SessionLocal() as db:
        trace_id, event_id, *_ = _full_trace_chain(db, brand)
    resp = client.get(f"{API}/links/search", params={"brand_id": str(brand), "outbox_event_id": str(event_id)}, headers=admin[0])
    assert_status(resp, 200)
    assert any(row["outbox_event_id"] == str(event_id) for row in resp.json()["job_records"])


def test_70_search_links_by_business_entity_id(client, admin, brand):
    with SessionLocal() as db:
        ctx = new_trace(db, brand, entity_type="content")
        make_job_record(db, brand, trace_id=ctx.trace_id, business_entity_id=uuid.UUID(ctx.business_entity_id))
        entity_id = ctx.business_entity_id
    resp = client.get(f"{API}/links/search", params={"brand_id": str(brand), "business_entity_id": entity_id}, headers=admin[0])
    assert_status(resp, 200)
    assert resp.json()["counts"]["job_records"] >= 1


def test_71_search_links_by_worker_instance(client, admin, brand):
    iid = f"host-search:{uuid.uuid4().hex[:8]}:b1"
    with SessionLocal() as db:
        ctx = new_trace(db, brand)
        rec = make_job_record(db, brand, trace_id=ctx.trace_id, worker_instance_id=iid)
    resp = client.get(f"{API}/links/search", params={"brand_id": str(brand), "worker_instance_id": iid}, headers=admin[0])
    assert_status(resp, 200)
    assert any(row["record_id"] == str(rec.id) for row in resp.json()["job_records"])


def test_72_search_links_uncertain_only(client, admin, brand):
    with SessionLocal() as db:
        ctx = new_trace(db, brand)
        rec = make_job_record(db, brand, trace_id=ctx.trace_id, state=JOB_STATE_PENDING)
        job_records.mark_enqueue_uncertain(rec.id, "不确定")
    resp = client.get(f"{API}/links/search", params={"brand_id": str(brand), "uncertain_only": True}, headers=admin[0])
    assert_status(resp, 200)
    body = resp.json()
    assert body["counts"]["uncertain"] >= 1
    assert all(row["uncertain"] for row in body["uncertain_records"])


def test_73_reconcile_endpoint_requires_reason_and_returns_result(client, admin, brand):
    with SessionLocal() as db:
        ctx = new_trace(db, brand)
        rec = make_job_record(db, brand, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        record_id = rec.id
    resp = client.post(
        f"{API}/job-records/{record_id}/reconcile",
        json={"brand_id": str(brand), "arq_job_id": "arq-api-verified"},
        headers=admin[0],
    )
    assert_status(resp, 200)
    assert resp.json()["reconciled"] is True
    assert reload(record_id).state == JOB_STATE_ENQUEUED


def test_74_confirm_endpoint_requires_reason(client, admin, brand):
    with SessionLocal() as db:
        ctx = new_trace(db, brand)
        rec = make_job_record(db, brand, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        record_id = rec.id
    resp = client.post(
        f"{API}/job-records/{record_id}/confirm",
        json={"brand_id": str(brand), "action": "abandon", "reason": ""},
        headers=admin[0],
    )
    assert_status(resp, 422)
    assert error_code(resp) == "REASON_REQUIRED"
    assert reload(record_id).state == JOB_STATE_UNCERTAIN


def test_75_confirm_endpoint_abandons_uncertain(client, admin, brand):
    with SessionLocal() as db:
        ctx = new_trace(db, brand)
        rec = make_job_record(db, brand, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        record_id = rec.id
    resp = client.post(
        f"{API}/job-records/{record_id}/confirm",
        json={"brand_id": str(brand), "action": "abandon", "reason": "人工确认未入队"},
        headers=admin[0],
    )
    assert_status(resp, 200)
    assert resp.json()["state_after"] == JOB_STATE_ABANDONED
    assert reload(record_id).state == JOB_STATE_ABANDONED


def test_76_job_record_not_found_returns_404(client, admin, brand):
    resp = client.get(f"{API}/job-records/{uuid.uuid4()}", params={"brand_id": str(brand)}, headers=admin[0])
    assert_status(resp, 404)
    assert error_code(resp) == "JOB_RECORD_NOT_FOUND"


def test_77_brand_isolation_trace_query(client, admin, brand, other_brand):
    with SessionLocal() as db:
        trace_id, *_ = _full_trace_chain(db, brand)
    resp = client.get(f"{API}/traces/{trace_id}", params={"brand_id": str(other_brand)}, headers=admin[0])
    assert_status(resp, 200)
    body = resp.json()
    assert body["linked"] is False or not body["nodes"], "跨品牌不得看到其它品牌的链路节点"
    resp2 = client.get(f"{API}/links/search", params={"brand_id": str(other_brand), "trace_id": trace_id}, headers=admin[0])
    assert_status(resp2, 200)
    assert resp2.json()["counts"]["job_records"] == 0


def test_78_brand_isolation_job_record_lookup(client, admin, brand, other_brand):
    with SessionLocal() as db:
        ctx = new_trace(db, brand)
        rec = make_job_record(db, brand, trace_id=ctx.trace_id)
        record_id = rec.id
    resp = client.get(f"{API}/job-records/{record_id}", params={"brand_id": str(other_brand)}, headers=admin[0])
    assert_status(resp, 404)


def test_79_rbac_viewer_cannot_reconcile(client, viewer, brand):
    grant_brand(viewer[1], brand, role_code="viewer")
    with SessionLocal() as db:
        ctx = new_trace(db, brand)
        rec = make_job_record(db, brand, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        record_id = rec.id
    resp = client.post(
        f"{API}/job-records/{record_id}/reconcile",
        json={"brand_id": str(brand), "arq_job_id": "arq-x"},
        headers=viewer[0],
    )
    assert resp.status_code in (401, 403, 404), f"只读角色不得执行核对: {resp.status_code}"
    assert reload(record_id).state == JOB_STATE_UNCERTAIN


def test_80_rbac_viewer_can_read_trace(client, viewer, brand):
    grant_brand(viewer[1], brand, role_code="viewer")
    with SessionLocal() as db:
        trace_id, *_ = _full_trace_chain(db, brand)
    resp = client.get(f"{API}/traces/{trace_id}", params={"brand_id": str(brand)}, headers=viewer[0])
    assert_status(resp, 200)


def test_81_trace_id_is_not_an_authorization_token(client, viewer, brand):
    grant_brand(viewer[1], brand, role_code="viewer")
    with SessionLocal() as db:
        trace_id, *_ = _full_trace_chain(db, brand)
        ctx = new_trace(db, brand)
        rec = make_job_record(db, brand, trace_id=ctx.trace_id, state=JOB_STATE_UNCERTAIN)
        record_id = rec.id
    # 仅凭 trace_id 无法跳过 RBAC 执行恢复操作
    resp = client.post(
        f"{API}/job-records/{record_id}/confirm",
        json={"brand_id": str(brand), "action": "abandon", "reason": trace_id},
        headers=viewer[0],
    )
    assert resp.status_code in (401, 403, 404)
    assert reload(record_id).state == JOB_STATE_UNCERTAIN


def test_82_unlinked_nodes_flagged(client, admin, brand):
    with SessionLocal() as db:
        event_id = make_event(db, brand)
        rule_id = make_rule(db, brand)
        make_run(db, brand, rule_id, status="pending", event_id=event_id, trace_id=None)
        detail = traces.build_trace(db, trace_id=str(event_id), brand_id=brand)
    assert detail["unlinked_nodes"], "缺追踪字段的节点必须显式标记未关联"
    assert all(node.get("reason") for node in detail["unlinked_nodes"])
    assert detail["historical_incomplete"] is True


def test_83_historical_records_without_trace_compatible(client, admin, brand):
    with SessionLocal() as db:
        event_id = make_event(db, brand)
        rule_id = make_rule(db, brand)
        run_id = make_run(db, brand, rule_id, status="failed", event_id=event_id, trace_id=None)
    resp = client.get(f"{API}/traces/{run_id}", params={"brand_id": str(brand)}, headers=admin[0])
    assert_status(resp, 200)
    body = resp.json()
    assert body["historical_incomplete"] is True
    assert body["verifiable"] is False


def test_84_m25_operations_endpoints_regression(client, admin, brand):
    for path in ("/overview", "/workers", "/queues", "/outbox", "/failures"):
        resp = client.get(f"{API}{path}", params={"brand_id": str(brand)}, headers=admin[0])
        assert_status(resp, 200)
    resp = client.get(f"{API}/traces/{uuid.uuid4().hex}", params={"brand_id": str(brand)}, headers=admin[0])
    assert_status(resp, 200)
    resp = client.get(f"{API}/links/search", params={"brand_id": str(brand)}, headers=admin[0])
    assert_status(resp, 200)


def test_85_links_search_requires_brand(client, admin):
    resp = client.get(f"{API}/links/search", headers=admin[0])
    assert resp.status_code in (400, 422)


def teardown_module(module) -> None:  # noqa: ARG001 - pytest 钩子签名
    """清理本模块创建的追踪行与默认品牌，避免残留影响其他测试。"""
    from app.models.automation_operations import AutomationJobRecord, AutomationTraceContext

    with SessionLocal() as db:
        # 先断开重试链的自引用，再批量删除，避免 SET NULL 与同语句删除冲突
        db.execute(
            update(AutomationJobRecord)
            .where(AutomationJobRecord.brand_id == BRAND)
            .values(replaces_job_record_id=None)
        )
        db.execute(delete(AutomationJobRecord).where(AutomationJobRecord.brand_id == BRAND))
        db.execute(delete(AutomationTraceContext).where(AutomationTraceContext.brand_id == BRAND))
        db.commit()
