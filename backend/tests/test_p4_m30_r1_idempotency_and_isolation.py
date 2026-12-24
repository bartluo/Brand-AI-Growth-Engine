"""P4-M30-R1：手动巡检幂等与实验级最近巡检时间隔离专项测试（真实 PostgreSQL + FastAPI）。"""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.session import SessionLocal, get_db
from app.growth_experiment_monitoring import inspection as inspection_service
from app.main import app
from app.models import GrowthExperimentInspectionRun
from test_p4_m30_experiment_runtime_monitoring import (
    API,
    assert_status,
    create_brand,
    create_experiment,
    error_code,
    override_get_db,
    register,
    run_inspection,
    seed_data,
    variants_of,
)


@pytest.fixture(scope="module")
def env():
    return {"orgs": {}, "users": {}}


@pytest.fixture(scope="module")
def client(env):
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture(scope="module")
def admin(client, env):
    return register(client, env, "R1主账号")


RUN_PREFIX = uuid.uuid4().hex[:10]


def k(name: str) -> str:
    """每次测试运行生成独立幂等键，避免历史数据库记录影响重跑。"""
    return f"r1-{RUN_PREFIX}-{name}"


def inspection_count(key: str | None = None, brand_id: uuid.UUID | None = None) -> int:
    with SessionLocal() as db:
        stmt = select(func.count(GrowthExperimentInspectionRun.id))
        if key is not None:
            stmt = stmt.where(GrowthExperimentInspectionRun.idempotency_key == key)
        if brand_id is not None:
            stmt = stmt.where(GrowthExperimentInspectionRun.brand_id == brand_id)
        return db.scalar(stmt) or 0


def post_inspection(client, auth, brand_id, experiment_id=None, *, key=None, body_key=None):
    headers = dict(auth)
    if key is not None:
        headers["Idempotency-Key"] = key
    payload = {"brand_id": str(brand_id), "experiment_id": str(experiment_id) if experiment_id else None}
    if body_key is not None:
        payload["idempotency_key"] = body_key
    return client.post(f"{API}/inspections", headers=headers, json=payload)


def test_m30_r1_01_same_key_creates_single_record_and_returns_same_id(client, admin, env):
    """1/2. 同一幂等键重复手动巡检只产生一条记录，返回相同巡检 ID。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-R1-01 幂等重复")
    exp = create_experiment(client, auth, brand_id)
    key = k("idem-same-key")

    first = post_inspection(client, auth, brand_id, uuid.UUID(exp["id"]), key=key)
    second = post_inspection(client, auth, brand_id, uuid.UUID(exp["id"]), key=key)
    assert_status(first, 200)
    assert_status(second, 200)
    assert first.json()["id"] == second.json()["id"]
    assert second.json()["idempotent_replay"] is True
    assert first.json()["idempotent_replay"] is False
    assert inspection_count("manual:client:" + key, brand_id) == 1


def test_m30_r1_02_concurrent_same_key_no_duplicate(client, admin, env):
    """3. 同一幂等键并发请求不会创建重复记录。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-R1-02 并发幂等")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    key = k("idem-concurrent")

    def call(_: int):
        return post_inspection(client, auth, brand_id, exp_id, key=key)

    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(call, range(6)))
    for resp in responses:
        assert_status(resp, 200)
    ids = {r.json()["id"] for r in responses}
    assert len(ids) == 1
    assert inspection_count("manual:client:" + key, brand_id) == 1


def test_m30_r1_03_same_key_different_experiment_rejected(client, admin, env):
    """4. 同一品牌不同实验不能错误复用巡检结果。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-R1-03 实验隔离")
    exp1 = create_experiment(client, auth, brand_id)
    exp2 = create_experiment(client, auth, brand_id)
    key = k("idem-exp-scope")

    first = post_inspection(client, auth, brand_id, uuid.UUID(exp1["id"]), key=key)
    second = post_inspection(client, auth, brand_id, uuid.UUID(exp2["id"]), key=key)
    assert_status(first, 200)
    assert_status(second, 409)
    assert error_code(second) == "IDEMPOTENCY_KEY_CONFLICT"
    assert inspection_count("manual:client:" + key, brand_id) == 1


def test_m30_r1_04_same_key_different_brand_rejected(client, admin, env):
    """5. 不同品牌不能复用同一个幂等键。"""
    auth, _ = admin
    brand_a = create_brand(auth, "M30-R1-04 品牌A")
    brand_b = create_brand(auth, "M30-R1-04 品牌B")
    exp_a = create_experiment(client, auth, brand_a)
    exp_b = create_experiment(client, auth, brand_b)
    key = k("idem-brand-scope")

    first = post_inspection(client, auth, brand_a, uuid.UUID(exp_a["id"]), key=key)
    second = post_inspection(client, auth, brand_b, uuid.UUID(exp_b["id"]), key=key)
    assert_status(first, 200)
    assert_status(second, 409)
    assert error_code(second) == "IDEMPOTENCY_KEY_CONFLICT"
    assert inspection_count("manual:client:" + key) == 1


def test_m30_r1_05_in_progress_run_replay(client, admin, env):
    """6. 处理中任务重复请求返回明确处理中状态，不创建新任务。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-R1-05 处理中")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    key = k("idem-in-progress")
    now = datetime.now(UTC)
    run_id = uuid.uuid4()
    with SessionLocal() as db:
        db.add(
            GrowthExperimentInspectionRun(
                id=run_id,
                brand_id=brand_id,
                experiment_id=exp_id,
                slot_at=now,
                idempotency_key="manual:client:" + key,
                trigger="manual",
                status="running",
                attempts=1,
                lease_token="worker-token-1",
                lease_expires_at=now + timedelta(seconds=900),
                worker_id="other-worker",
                requested_by="test",
            )
        )
        db.commit()

    resp = post_inspection(client, auth, brand_id, exp_id, key=key)
    assert_status(resp, 200)
    body = resp.json()
    assert body["id"] == str(run_id)
    assert body["status"] == "running"
    assert body["in_progress"] is True
    assert body["idempotent_replay"] is True
    with SessionLocal() as db:
        row = db.get(GrowthExperimentInspectionRun, run_id)
        assert row.attempts == 1
        assert row.worker_id == "other-worker"
    assert inspection_count("manual:client:" + key, brand_id) == 1


def test_m30_r1_06_completed_run_replay_preserves_result(client, admin, env):
    """7. 已完成任务重复请求返回原有结果，不重新执行。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-R1-06 已完成")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    vmap = variants_of(exp_id)
    now = datetime.now(UTC)
    key = k("idem-completed")

    seed_data(
        exp_id, brand_id,
        assignments=[(f"u{i}", vmap["对照组"] if i < 15 else vmap["实验组"]) for i in range(20)],
        exposures=[(f"u{i}", vmap["对照组"], now, now, 1) for i in range(15)],
    )
    first = post_inspection(client, auth, brand_id, exp_id, key=key)
    assert_status(first, 200)
    first_body = first.json()
    # 补齐数据后重复请求应仍返回第一次的结论
    with SessionLocal() as db:
        from app.models import GrowthExperimentEvent

        for i in range(15, 20):
            db.add(
                GrowthExperimentEvent(
                    experiment_id=exp_id, variant_id=vmap["实验组"], brand_id=brand_id,
                    event_type="experiment_exposure", visitor_id=f"u{i}",
                    event_id=f"r1-done-exp-{i}", event_time=now, received_at=now, source="manual",
                )
            )
        db.commit()
    second = post_inspection(client, auth, brand_id, exp_id, key=key)
    assert_status(second, 200)
    second_body = second.json()
    assert second_body["id"] == first_body["id"]
    assert second_body["status"] == first_body["status"]
    assert second_body["finished_at"] == first_body["finished_at"]
    assert second_body["result_summary"] == first_body["result_summary"]
    assert second_body["idempotent_replay"] is True
    assert inspection_count("manual:client:" + key, brand_id) == 1


def test_m30_r1_07_failed_retry_respects_lease_and_attempts(client, admin, env):
    """10. 失败任务重试遵守租约与最大重试次数，不通过重复建单绕开限制。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-R1-07 失败重试")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])
    now = datetime.now(UTC)

    exhausted_key = k("idem-exhausted")
    exhausted_id = uuid.uuid4()
    retryable_key = k("idem-retryable")
    retryable_id = uuid.uuid4()
    with SessionLocal() as db:
        for run_id, key, attempts in ((exhausted_id, exhausted_key, 3), (retryable_id, retryable_key, 1)):
            db.add(
                GrowthExperimentInspectionRun(
                    id=run_id,
                    brand_id=brand_id,
                    experiment_id=exp_id,
                    slot_at=now,
                    idempotency_key="manual:client:" + key,
                    trigger="manual",
                    status="failed",
                    attempts=attempts,
                    max_attempts=3,
                    lease_token=None,
                    lease_expires_at=None,
                    error_code="INSPECTION_EXECUTION_FAILED",
                    finished_at=now,
                    requested_by="test",
                )
            )
        db.commit()

    exhausted = post_inspection(client, auth, brand_id, exp_id, key=exhausted_key)
    assert_status(exhausted, 200)
    assert exhausted.json()["id"] == str(exhausted_id)
    assert exhausted.json()["status"] == "failed"
    assert exhausted.json()["attempts"] == 3
    assert exhausted.json()["idempotent_replay"] is True

    retry = post_inspection(client, auth, brand_id, exp_id, key=retryable_key)
    assert_status(retry, 200)
    assert retry.json()["id"] == str(retryable_id)
    assert retry.json()["attempts"] == 2
    assert retry.json()["status"] in ("succeeded", "succeeded_with_anomalies", "insufficient_data")
    assert inspection_count("manual:client:" + exhausted_key, brand_id) == 1
    assert inspection_count("manual:client:" + retryable_key, brand_id) == 1


def test_m30_r1_08_last_inspection_at_isolated_between_experiments(client, admin, env):
    """8/9. 同品牌两个实验最近巡检时间相互隔离；未巡检实验返回 null。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-R1-08 时间隔离")
    exp1 = create_experiment(client, auth, brand_id)
    exp2 = create_experiment(client, auth, brand_id)
    exp1_id, exp2_id = uuid.UUID(exp1["id"]), uuid.UUID(exp2["id"])
    vmap = variants_of(exp1_id)
    now = datetime.now(UTC)
    seed_data(
        exp1_id, brand_id,
        assignments=[(f"u{i}", vmap["对照组"] if i % 2 == 0 else vmap["实验组"]) for i in range(20)],
        exposures=[(f"u{i}", vmap["对照组"] if i % 2 == 0 else vmap["实验组"], now, now, 1) for i in range(20)],
    )

    health2 = client.get(f"{API}/experiments/{exp2_id}/health", headers=auth)
    assert_status(health2, 200)
    assert health2.json()["last_inspection_at"] is None

    run1 = run_inspection(client, auth, brand_id, exp1_id, idempotency_key=k("time-exp1"))
    health1 = client.get(f"{API}/experiments/{exp1_id}/health", headers=auth)
    assert_status(health1, 200)
    assert health1.json()["last_inspection_at"] == run1["finished_at"]
    # 另一实验仍无巡检时间
    assert client.get(f"{API}/experiments/{exp2_id}/health", headers=auth).json()["last_inspection_at"] is None

    run2 = run_inspection(client, auth, brand_id, exp2_id, idempotency_key=k("time-exp2"))
    health1_after = client.get(f"{API}/experiments/{exp1_id}/health", headers=auth).json()
    health2_after = client.get(f"{API}/experiments/{exp2_id}/health", headers=auth).json()
    assert health1_after["last_inspection_at"] == run1["finished_at"]
    assert health2_after["last_inspection_at"] == run2["finished_at"]
    assert health2_after["last_inspection_at"] != health1_after["last_inspection_at"]
    with SessionLocal() as db:
        assert inspection_service.last_inspection_at(db, brand_id, exp1_id).isoformat() == run1["finished_at"]
        assert inspection_service.last_inspection_at(db, brand_id, exp2_id).isoformat() == run2["finished_at"]


def test_m30_r1_09_server_side_key_window_and_body_key(client, admin, env):
    """服务端 60 秒窗口幂等、请求体幂等键与非法键校验。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-R1-09 服务端幂等")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])

    first = post_inspection(client, auth, brand_id, exp_id)
    second = post_inspection(client, auth, brand_id, exp_id)
    assert_status(first, 200)
    assert_status(second, 200)
    assert first.json()["id"] == second.json()["id"]
    assert second.json()["idempotent_replay"] is True

    body_key_value = k("body-key")
    body_key = post_inspection(client, auth, brand_id, exp_id, body_key=body_key_value)
    assert_status(body_key, 200)
    assert body_key.json()["id"] != first.json()["id"]
    assert inspection_count("manual:client:" + body_key_value, brand_id) == 1

    invalid = post_inspection(client, auth, brand_id, exp_id, key="x" * 121)
    assert_status(invalid, 400)
    assert error_code(invalid) == "INVALID_IDEMPOTENCY_KEY"


def test_m30_r1_10_brand_level_runs_and_scheduled_still_work(client, admin, env):
    """10. 品牌级巡检列表与定时巡检正常，且不冒充实验级最近巡检时间。"""
    auth, _ = admin
    brand_id = create_brand(auth, "M30-R1-10 定时巡检")
    exp = create_experiment(client, auth, brand_id)
    exp_id = uuid.UUID(exp["id"])

    with SessionLocal() as db:
        result = inspection_service.run_due_inspections(db, worker_id="r1-scheduled-worker")
        scheduled_run = db.scalar(
            select(GrowthExperimentInspectionRun)
            .where(
                GrowthExperimentInspectionRun.brand_id == brand_id,
                GrowthExperimentInspectionRun.trigger == "scheduled",
            )
            .order_by(GrowthExperimentInspectionRun.created_at.desc())
        )
        assert scheduled_run is not None
        # 全局领取上限可能让本品牌槽位仍在排队，显式领取并执行该定时槽位
        claimed = inspection_service.claim_runs(db, run_ids=[scheduled_run.id], worker_id="r1-scheduled-worker")
        if scheduled_run.id in claimed:
            inspection_service.execute_run(db, scheduled_run.id, worker_id="r1-scheduled-worker")
    assert result["enqueued"] >= 1

    runs = client.get(f"{API}/inspection-runs", params={"brand_id": str(brand_id)}, headers=auth)
    assert_status(runs, 200)
    scheduled = [r for r in runs.json()["items"] if r["trigger"] == "scheduled"]
    assert scheduled
    assert scheduled[0]["experiment_id"] is None
    assert scheduled[0]["status"] in ("succeeded", "succeeded_with_anomalies", "insufficient_data")

    # 品牌级定时巡检不写实验级最近巡检时间
    health = client.get(f"{API}/experiments/{exp_id}/health", headers=auth)
    assert_status(health, 200)
    assert health.json()["last_inspection_at"] is None

    manual = run_inspection(client, auth, brand_id, exp_id, idempotency_key=k("manual-after-scheduled"))
    assert client.get(f"{API}/experiments/{exp_id}/health", headers=auth).json()["last_inspection_at"] == manual["finished_at"]

    # 失败的实验级巡检不覆盖最近成功时间
    with SessionLocal() as db:
        db.add(
            GrowthExperimentInspectionRun(
                brand_id=brand_id,
                experiment_id=exp_id,
                slot_at=datetime.now(UTC) + timedelta(minutes=1),
                idempotency_key=k("failed-later"),
                trigger="manual",
                status="failed",
                attempts=3,
                finished_at=datetime.now(UTC) + timedelta(minutes=2),
                requested_by="test",
            )
        )
        db.commit()
    assert client.get(f"{API}/experiments/{exp_id}/health", headers=auth).json()["last_inspection_at"] == manual["finished_at"]
