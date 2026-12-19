"""P4-M27 真实分布式验证：独立 Worker 进程 + PostgreSQL + Redis。

覆盖多品牌并发领取、公平调度、容量上限、Worker 饱和/失联/恢复、
重试资源隔离、策略并发一致性、进程崩溃恢复、M26 fencing 与 M24 暂停回归。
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
    UserBrandPermission,
    UserOrgMember,
)
from app.models.automation_operations import JOB_STATE_SUCCEEDED, AutomationJobRecord, WorkerHeartbeat
from app.models.capacity_governance import (
    EVENT_PROTECTION_APPLIED,
    PRESSURE_OVERLOADED,
    SCOPE_BRAND,
    SCOPE_GLOBAL,
    AutomationCapacityEvent,
    AutomationCapacityPolicy,
    AutomationCapacitySnapshot,
    AutomationSchedulingDecision,
)
from app.models.growth_automation import GrowthAutomationPause

API = "/api/v1/growth-automation/operations"
BACKEND_ROOT = Path(__file__).resolve().parents[1]
NOW = datetime.now(timezone.utc)
BRAND_A = uuid.UUID("b0000000-0000-4000-8000-000000000001")
BRAND_B = uuid.UUID("b0000000-0000-4000-8000-000000000002")
BRAND_C = uuid.UUID("b0000000-0000-4000-8000-000000000003")

_CLAIM_SCRIPT = textwrap.dedent(
    """
    import json, sys, time
    from pathlib import Path
    from app.automation_capacity.scheduler import governed_claim_runs
    from app.automation_operations import worker
    from app.db.session import SessionLocal

    start_file = Path(sys.argv[1])
    out_file = Path(sys.argv[2])
    ready_file = Path(sys.argv[3])
    tracker = worker.get_tracker()
    tracker.max_concurrency = 8
    instance = tracker.instance_id
    with SessionLocal() as db:
        tracker.register(db)
    ready_file.write_text(instance, encoding="utf-8")
    while not start_file.exists():
        time.sleep(0.02)
    claimed = governed_claim_runs(limit=200)
    with SessionLocal() as db:
        tracker.beat(db)
    out_file.write_text(
        json.dumps({"instance": instance, "claimed": [str(c) for c in claimed]}),
        encoding="utf-8",
    )
    """
)


def _spawn_claimers(tmp_path: Path, count: int, start_file: Path | None = None):
    start = start_file or tmp_path / "go.flag"
    script = tmp_path / "claimers.py"
    script.write_text(_CLAIM_SCRIPT, encoding="utf-8")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_ROOT)
    procs, outs, ready_files = [], [], []
    for index in range(count):
        out = tmp_path / f"claim-{index}.json"
        ready = tmp_path / f"ready-{index}.flag"
        procs.append(
            subprocess.Popen(
                [sys.executable, str(script), str(start), str(out), str(ready)],
                cwd=str(BACKEND_ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        )
        outs.append(out)
        ready_files.append(ready)
    deadline = time.time() + 120
    while time.time() < deadline:
        if all(path.exists() for path in ready_files):
            break
        for proc in procs:
            if proc.poll() is not None and proc.returncode != 0:
                _, err = proc.communicate()
                raise AssertionError(f"子进程启动失败: {err.decode('utf-8', 'replace')}")
        time.sleep(0.05)
    else:
        raise AssertionError("Worker 子进程未在 120 秒内就绪")
    start.write_text("go", encoding="utf-8")
    results = []
    for proc, out in zip(procs, outs):
        stdout, stderr = proc.communicate(timeout=120)
        assert proc.returncode == 0, stderr.decode("utf-8", "replace")
        results.append(json.loads(out.read_text(encoding="utf-8")))
    return results


def _ensure_brands():
    with SessionLocal() as db:
        for brand_id, name in (
            (BRAND_A, "M27 分布式品牌 A"),
            (BRAND_B, "M27 分布式品牌 B"),
            (BRAND_C, "M27 分布式品牌 C"),
        ):
            if db.get(Brand, brand_id) is None:
                db.add(
                    Brand(
                        id=brand_id,
                        name=name,
                        slug=f"p4m27d-{brand_id.hex[-12:]}",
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
        db.execute(delete(AutomationJobRecord))
        db.execute(delete(WorkerHeartbeat))
        db.execute(
            delete(GrowthAutomationRun).where(GrowthAutomationRun.brand_id.in_([BRAND_A, BRAND_B, BRAND_C]))
        )
        db.execute(
            delete(GrowthAutomationRule).where(GrowthAutomationRule.brand_id.in_([BRAND_A, BRAND_B, BRAND_C]))
        )
        db.commit()
    yield


def make_rule(db, brand_id: uuid.UUID) -> uuid.UUID:
    rule = GrowthAutomationRule(
        brand_id=brand_id,
        name=f"M27D规则-{uuid.uuid4().hex[:8]}",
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
    retry_count: int = 0,
    lease_expires_at: datetime | None = None,
    fencing_token: int = 0,
    idempotent_key: str | None = None,
) -> uuid.UUID:
    rule_id = make_rule(db, brand_id)
    run = GrowthAutomationRun(
        brand_id=brand_id,
        rule_id=rule_id,
        rule_version=1,
        rule_snapshot={},
        status=status,
        planned_action={"action_type": "create_task"},
        idempotent_key=idempotent_key or f"m27d-{uuid.uuid4().hex}",
        retry_count=retry_count,
        lease_expires_at=lease_expires_at,
        fencing_token=fencing_token,
    )
    db.add(run)
    db.commit()
    return run.id


def set_policy(
    db,
    *,
    scope: str,
    scope_key: str,
    config: dict,
    enabled: bool = True,
    brand_id: uuid.UUID | None = None,
):
    row = policies.create_policy(
        db, scope=scope, scope_key=scope_key, name=f"m27d-{uuid.uuid4().hex[:6]}",
        config=config, actor="test", brand_id=brand_id,
    )
    return policies.set_enabled(db, policy_id=row.id, enabled=enabled, actor="test")


def make_worker(db, instance_id: str, *, max_concurrency=8, current=0, heartbeat=None, status="running"):
    db.add(
        WorkerHeartbeat(
            instance_id=instance_id,
            hostname="dist-host",
            pid=4321,
            queue_name="arq:queue",
            status=status,
            max_concurrency=max_concurrency,
            current_concurrency=current,
            last_heartbeat_at=heartbeat or NOW,
            last_activity_at=heartbeat or NOW,
        )
    )
    db.commit()


# ============================================================
# 真实多进程调度（10）
# ============================================================


def test_two_workers_governed_claim_no_duplicates(tmp_path):
    created = []
    with SessionLocal() as db:
        for _ in range(20):
            created.append(make_run(db, BRAND_A))
        set_policy(
            db, scope=SCOPE_BRAND, scope_key=str(BRAND_A), brand_id=BRAND_A,
            config={"max_concurrency": 100},
        )
    results = _spawn_claimers(tmp_path, 2)
    claimed = [uuid.UUID(c) for result in results for c in result["claimed"]]
    assert len(claimed) == len(set(claimed)), "多进程领取出现重复任务"
    with SessionLocal() as db:
        assert db.scalar(
            select(GrowthAutomationRun.id)
            .where(
                GrowthAutomationRun.id.in_(created),
                GrowthAutomationRun.status == "pending",
            )
        ) is None


def test_three_brands_fair_scheduling_multiprocess(tmp_path):
    with SessionLocal() as db:
        for brand_id in (BRAND_A, BRAND_B, BRAND_C):
            for _ in range(10):
                make_run(db, brand_id)
    results = _spawn_claimers(tmp_path, 2)
    claimed = [uuid.UUID(c) for r in results for c in r["claimed"]]
    with SessionLocal() as db:
        rows = db.scalars(select(GrowthAutomationRun).where(GrowthAutomationRun.id.in_(claimed))).all()
    counts = {b: sum(1 for r in rows if r.brand_id == b) for b in (BRAND_A, BRAND_B, BRAND_C)}
    assert all(counts[b] > 0 for b in counts), f"公平调度导致品牌饿死: {counts}"


def test_single_brand_backlog_does_not_block_others(tmp_path):
    with SessionLocal() as db:
        for _ in range(40):
            make_run(db, BRAND_A)
        make_run(db, BRAND_A, status="running", lease_expires_at=NOW + timedelta(hours=1))
        for _ in range(6):
            make_run(db, BRAND_B)
        set_policy(
            db, scope=SCOPE_BRAND, scope_key=str(BRAND_A), brand_id=BRAND_A,
            config={"max_concurrency": 1, "max_pending": 100},
        )
    results = _spawn_claimers(tmp_path, 2)
    claimed = [uuid.UUID(c) for r in results for c in r["claimed"]]
    with SessionLocal() as db:
        rows = db.scalars(select(GrowthAutomationRun).where(GrowthAutomationRun.id.in_(claimed))).all()
    assert rows and all(r.brand_id == BRAND_B for r in rows), "单一品牌超额阻塞了其他品牌"


def test_brand_concurrency_cap_multiprocess(tmp_path):
    with SessionLocal() as db:
        for _ in range(12):
            make_run(db, BRAND_A)
        set_policy(
            db, scope=SCOPE_BRAND, scope_key=str(BRAND_A), brand_id=BRAND_A,
            config={"max_concurrency": 2},
        )
    claimed = [uuid.UUID(c) for r in _spawn_claimers(tmp_path, 2) for c in r["claimed"]]
    assert len(claimed) <= 2, f"品牌并发上限失效: {len(claimed)}"


def test_global_overload_blocks_new_claims(tmp_path):
    with SessionLocal() as db:
        for _ in range(8):
            make_run(db, BRAND_A)
        metrics.record_snapshot(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            metrics={"usage_ratio": 1.4}, pressure_state=PRESSURE_OVERLOADED,
        )
        db.add(
            AutomationCapacityEvent(
                id=uuid.uuid4(), event_type=EVENT_PROTECTION_APPLIED, scope=SCOPE_GLOBAL,
                scope_key=SCOPE_GLOBAL, reason="test overload",
            )
        )
        db.commit()
    claimed = [c for r in _spawn_claimers(tmp_path, 2) for c in r["claimed"]]
    assert claimed == [], f"全局过载仍分配任务: {claimed}"


def test_recovery_after_overload_resumes_claims(tmp_path):
    with SessionLocal() as db:
        metrics.record_snapshot(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            metrics={"usage_ratio": 1.4}, pressure_state=PRESSURE_OVERLOADED,
        )
        db.add(
            AutomationCapacityEvent(
                id=uuid.uuid4(), event_type=EVENT_PROTECTION_APPLIED, scope=SCOPE_GLOBAL,
                scope_key=SCOPE_GLOBAL, reason="test overload",
            )
        )
        db.commit()
    assert [c for r in _spawn_claimers(tmp_path, 1) for c in r["claimed"]] == []
    with SessionLocal() as db:
        for _ in range(4):
            make_run(db, BRAND_A)
        db.execute(delete(AutomationCapacityEvent))
        db.execute(delete(AutomationCapacitySnapshot))
        db.commit()
    claimed = [c for r in _spawn_claimers(tmp_path, 2) for c in r["claimed"]]
    assert len(claimed) == 4, f"容量恢复后未重新调度: {len(claimed)}"


def test_worker_saturation_no_overclaim():
    with SessionLocal() as db:
        for _ in range(6):
            make_run(db, BRAND_A)
        make_worker(db, "m27d-saturated", max_concurrency=2, current=2)
    claimed = scheduler.governed_claim_runs(limit=10)
    assert claimed == [], f"Worker 全部饱和仍分配任务: {claimed}"


def test_worker_stale_then_recovery(tmp_path):
    with SessionLocal() as db:
        make_worker(db, "m27d-stale", heartbeat=NOW - timedelta(minutes=10))
        make_run(db, BRAND_A)
        row = db.scalar(select(WorkerHeartbeat).where(WorkerHeartbeat.instance_id == "m27d-stale"))
        stale = metrics.collect_worker_metrics(db, row=row, now=NOW)
        assert stale["assignable"] is False
        db.execute(
            update(WorkerHeartbeat)
            .where(WorkerHeartbeat.instance_id == "m27d-stale")
            .values(last_heartbeat_at=NOW, last_activity_at=NOW)
        )
        db.commit()
        recovered = metrics.collect_worker_metrics(db, row=row, now=NOW)
        assert recovered["assignable"] is True


def test_process_crash_no_task_loss(tmp_path):
    created = []
    with SessionLocal() as db:
        for _ in range(10):
            created.append(make_run(db, BRAND_A))
    script = tmp_path / "crash.py"
    script.write_text(
        textwrap.dedent(
            """
            from app.automation_capacity.scheduler import governed_claim_runs
            claimed = governed_claim_runs(limit=5)
            raise SystemExit(7)
            """
        ),
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_ROOT)
    proc = subprocess.run(
        [sys.executable, str(script)], cwd=str(BACKEND_ROOT), env=env,
        capture_output=True, timeout=120,
    )
    assert proc.returncode == 7
    with SessionLocal() as db:
        remaining = db.scalar(
            select(GrowthAutomationRun.id).where(
                GrowthAutomationRun.id.in_(created),
                GrowthAutomationRun.status == "pending",
            )
        )
        assert remaining is not None, "进程崩溃导致任务丢失"


def test_policy_change_under_concurrent_claims(tmp_path):
    with SessionLocal() as db:
        for _ in range(12):
            make_run(db, BRAND_A)
    start = tmp_path / "go.flag"
    policy_script = tmp_path / "policy.py"
    policy_script.write_text(
        textwrap.dedent(
            """
            import sys, time
            from pathlib import Path
            from app.automation_capacity import policies
            from app.db.session import SessionLocal
            from app.models.capacity_governance import SCOPE_GLOBAL, SCOPE_BRAND

            target = Path(sys.argv[1])
            brand_id = sys.argv[2]
            while not target.exists():
                time.sleep(0.02)
            with SessionLocal() as db:
                row = policies.create_policy(
                    db, scope=SCOPE_BRAND, scope_key=brand_id, name="concurrent",
                    config={"max_concurrency": 3}, actor="test",
                    brand_id=__import__("uuid").UUID(brand_id),
                )
                policies.set_enabled(db, policy_id=row.id, enabled=False, actor="test")
                policies.set_enabled(db, policy_id=row.id, enabled=True, actor="test")
            """
        ),
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(BACKEND_ROOT)
    writer = subprocess.Popen(
        [sys.executable, str(policy_script), str(start), str(BRAND_A)],
        cwd=str(BACKEND_ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    claimed = [c for r in _spawn_claimers(tmp_path, 2, start_file=start) for c in r["claimed"]]
    _, err = writer.communicate(timeout=120)
    assert writer.returncode == 0, err.decode("utf-8", "replace")
    with SessionLocal() as db:
        versions = policies.list_versions(db, scope=SCOPE_BRAND, scope_key=str(BRAND_A))
        assert versions and len(versions) >= 2
        assert db.scalar(select(GrowthAutomationRun.id).where(GrowthAutomationRun.id.in_(claimed))) is not None or not claimed


# ============================================================
# 重试隔离、安全边界回归（8）
# ============================================================


def test_retry_resources_isolated_from_normal(tmp_path):
    with SessionLocal() as db:
        set_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            config={"max_retry_ratio": 0.0},
        )
        for _ in range(4):
            make_run(db, BRAND_A, retry_count=3, status="retrying")
        for _ in range(4):
            make_run(db, BRAND_A, retry_count=0, status="pending")
        decision = scheduler.check_enqueue_capacity(db, brand_id=BRAND_A)
        assert decision.decision != "reject"
        assert decision.decision in ("allow", "delay")


def test_retry_cap_rejects_new_retry():
    with SessionLocal() as db:
        for _ in range(5):
            make_run(db, BRAND_A, retry_count=1, status="pending")
        set_policy(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            config={"max_retry_ratio": 0.1},
        )
        result = metrics.collect_retry_metrics(
            db, policy=policies.get_effective_policy(db, scope=SCOPE_GLOBAL)
        )
        assert result["retry_resources_exhausted"] is True


def test_retry_does_not_repeat_confirmed_success():
    with SessionLocal() as db:
        run_id = make_run(db, BRAND_A, status="succeeded")
        token = f"m27d-{uuid.uuid4().hex}"
        db.add(
            AutomationJobRecord(
                id=uuid.uuid4(),
                arq_job_id=f"m27d-{uuid.uuid4().hex}",
                trace_id=f"m27d-trace-{uuid.uuid4().hex}",
                brand_id=BRAND_A,
                business_entity_type="automation_run",
                business_entity_id=run_id,
                job_name="execute_automation_run",
                enqueue_token=token,
                state=JOB_STATE_SUCCEEDED,
            )
        )
        db.commit()
        before = db.scalar(
            select(AutomationJobRecord.id).where(AutomationJobRecord.business_entity_id == run_id)
        )
        governed_claim_runs_result = scheduler.governed_claim_runs(limit=10)
        after = db.scalar(
            select(AutomationJobRecord.id).where(AutomationJobRecord.business_entity_id == run_id)
        )
        assert before == after
        assert run_id not in governed_claim_runs_result


def test_protection_keeps_task_states_intact():
    with SessionLocal() as db:
        run_id = make_run(db, BRAND_A, status="pending")
        metrics.record_snapshot(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            metrics={"usage_ratio": 2.0}, pressure_state=PRESSURE_OVERLOADED,
        )
        protection.auto_protect(db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL)
        run = db.get(GrowthAutomationRun, run_id)
        assert run.status == "pending"


def test_fencing_token_still_effective_after_capacity_claim(tmp_path):
    with SessionLocal() as db:
        run_id = make_run(
            db, BRAND_A, status="running",
            lease_expires_at=NOW - timedelta(hours=1), fencing_token=4,
        )
        before = db.get(GrowthAutomationRun, run_id).fencing_token
    claimed = [uuid.UUID(c) for r in _spawn_claimers(tmp_path, 1) for c in r["claimed"]]
    assert run_id in claimed
    with SessionLocal() as db:
        assert db.get(GrowthAutomationRun, run_id).fencing_token > before


def test_m24_pause_still_blocks_capacity_claims(tmp_path):
    with SessionLocal() as db:
        db.add(
            GrowthAutomationPause(
                id=uuid.uuid4(),
                scope="brand",
                scope_id=BRAND_A,
                brand_id=BRAND_A,
                reason="M24 巡检暂停",
                paused_by="test",
                paused_at=NOW,
            )
        )
        db.commit()
        paused_run = make_run(db, BRAND_A)
        normal_run = make_run(db, BRAND_B)
    claimed = [uuid.UUID(c) for r in _spawn_claimers(tmp_path, 1) for c in r["claimed"]]
    assert paused_run not in claimed
    assert normal_run in claimed


def test_capacity_snapshot_persists_across_sessions():
    with SessionLocal() as db:
        metrics.record_snapshot(
            db, scope=SCOPE_GLOBAL, scope_key=SCOPE_GLOBAL,
            metrics={"queue_length": 7}, pressure_state=PRESSURE_OVERLOADED,
        )
    with SessionLocal() as db:
        rows = db.scalars(select(AutomationCapacitySnapshot)).all()
        assert rows and rows[0].metrics["queue_length"] == 7


def test_rbac_brand_isolation_capacity_api():
    from fastapi.testclient import TestClient

    def _override():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as client:
        email = f"p4m27d-{uuid.uuid4().hex}@example.com"
        resp = client.post(
            "/api/v1/auth/register",
            json={
                "username": email.split("@")[0],
                "email": email,
                "password": "Test123456!",
                "full_name": "隔离账号",
                "org_name": f"P4-M27D {uuid.uuid4().hex[:6]}",
            },
        )
        assert resp.status_code == 200
        headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
        with SessionLocal() as db:
            user_id = uuid.UUID(client.get("/api/v1/auth/me", headers=headers).json()["user"]["id"])
            org_id = db.execute(
                select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
            ).scalars().first()
            db.add(
                UserBrandPermission(
                    user_id=user_id, brand_id=BRAND_A, role_code="brand_manager"
                )
            )
            db.commit()
        allowed = client.get(f"{API}/capacity/brands?brand_id={BRAND_A}", headers=headers)
        denied = client.get(f"{API}/capacity/brands?brand_id={BRAND_B}", headers=headers)
        assert allowed.status_code == 200
        assert denied.status_code == 403
    app.dependency_overrides.clear()
