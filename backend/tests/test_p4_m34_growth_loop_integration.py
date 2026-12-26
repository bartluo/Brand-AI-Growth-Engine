"""P4-M34 增长闭环端到端真实集成测试。

使用真实 PostgreSQL、FastAPI(TestClient)、ARQ Worker 执行函数与 M07-M33 业务 Service；
仅在外部边界（LLM 文本生成、WordPress HTTP 客户端）注入可观测替身，不 Mock 业务 Service。

覆盖负责人要求的 22 项场景。
"""
from __future__ import annotations

import asyncio
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.adapters.publishing.wordpress import PublishErrorCode, WordPressError
from app.content_factory import pipeline
from app.db.session import SessionLocal, get_db
from app.growth_loop import integration, service as loop_service
from app.main import app
from app.models import (
    Brand,
    ContentAsset,
    ContentPerformance,
    ContentSchedule,
    ContentTopic,
    ContentVersion,
    GrowthDecision,
    GrowthExecutionPlan,
    GrowthExecutionTask,
    GrowthExecutionTaskHistory,
    GrowthLoopFlow,
    GrowthLoopFlowAudit,
    GrowthLoopFlowStep,
    GrowthLoopN8nExecution,
    GrowthLoopRetest,
    GrowthLoopSignal,
    PublishingConnection,
    PublishingRecord,
    SearchPerformanceDaily,
    UserBrandPermission,
    UserOrgMember,
    WebAnalyticsDaily,
)
from app.models.rbac import TeamMember
from app.publishing import service as publishing_service
from test_p4_m07_wordpress_publishing import FakeClient
from test_p4_m30_experiment_runtime_monitoring import (
    assert_status,
    create_brand,
    override_get_db,
    register,
)


def _join_org(client, env, name: str, role_code: str, owner_auth):
    auth, user_id = register(client, env, name)
    org_id = env["orgs"][owner_auth["Authorization"].split()[1]]
    with SessionLocal() as db:
        for table in (UserOrgMember, TeamMember):
            for row in db.scalars(select(table).where(table.user_id == uuid.UUID(user_id))).all():
                db.delete(row)
        db.flush()
        db.add(UserOrgMember(org_id=org_id, user_id=uuid.UUID(user_id), role_code=role_code))
        db.commit()
    env["orgs"][auth["Authorization"].split()[1]] = org_id
    return auth, user_id

API = "/api/v1/growth-loop"
NOW = datetime.combine((datetime.now(timezone.utc) - timedelta(days=1)).date(), datetime.min.time(), tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean_m34_rows():
    """每个用例隔离 M34 编排状态，避免历史残留流程被全局 Worker 领取。"""
    from sqlalchemy import text
    with SessionLocal() as db:
        db.execute(text(
            "TRUNCATE growth_loop_retests, growth_loop_n8n_executions, growth_loop_flow_audits, "
            "growth_loop_flow_steps, growth_loop_flows, growth_loop_signals CASCADE"
        ))
        db.commit()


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
    return register(client, env, "M34负责人")


@pytest.fixture(scope="module")
def approver(client, env, admin):
    return _join_org(client, env, "M34审批人", "org_admin", admin[0])


@pytest.fixture(scope="module")
def viewer(client, env, admin):
    return _join_org(client, env, "M34只读用户", "viewer", admin[0])


@pytest.fixture(scope="module")
def outsider(client, env):
    return register(client, env, "M34外部品牌用户")


@pytest.fixture(scope="module")
def brand_a(admin):
    return create_brand(admin[0], "M34闭环品牌A")


@pytest.fixture(scope="module")
def brand_b(outsider):
    return create_brand(outsider[0], "M34闭环品牌B")


@pytest.fixture()
def wp(monkeypatch):
    """只替代外部 WordPress HTTP 客户端；发布 Service 与幂等逻辑保持真实。"""
    holder: dict = {"client": FakeClient()}

    def install(fake=None):
        holder["client"] = fake or FakeClient()
        monkeypatch.setattr(publishing_service, "build_client", lambda *a, **k: holder["client"])
        return holder["client"]

    install(holder["client"])
    install.install = install  # type: ignore[attr-defined]
    return install


@pytest.fixture()
def llm(monkeypatch):
    """只替代外部 LLM 生成文本；事实核查与质量评分使用真实 evaluate_asset。"""
    monkeypatch.setattr(
        pipeline, "generate_content",
        lambda topic, context_text: {
            "content": f"# {topic['title']}\n\n这是一篇基于品牌知识库的可核验增长闭环内容。\n",
            "error": None, "model": "m34-test", "usage": {"total_tokens": 10},
        },
    )


def _connection(brand_id: uuid.UUID, token: str) -> dict:
    site_url = f"https://m34-{uuid.uuid4().hex[:12]}.example.com"
    resp = _client().post(
        "/api/v1/publishing/connections",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "brand_id": str(brand_id), "name": "M34发布站点", "site_url": site_url,
            "username": "editor", "application_password": "test-app-password-1234",
            "default_publish_mode": "publish",
        },
    )
    assert_status(resp, 201)
    return resp.json()


def _client() -> TestClient:
    return TestClient(app)


def _headers(auth) -> dict:
    return dict(auth[0] if isinstance(auth, tuple) else auth)


def _idem_headers(auth, key: str | None = None) -> dict:
    return {**_headers(auth), "Idempotency-Key": key or f"m34-test-{uuid.uuid4().hex}"}


def _signal_payload(brand_id: uuid.UUID, **overrides) -> dict:
    payload = {
        "brand_id": str(brand_id),
        "source_type": "seo_geo",
        "source_ref": f"gsc:{uuid.uuid4().hex[:8]}",
        "title": "核心词点击率下降",
        "summary": "近 14 天展示上升但点击下降，需要优化标题与正文结构",
        "observed_at": NOW.isoformat(),
        "window_start": (NOW - timedelta(days=14)).isoformat(),
        "window_end": NOW.isoformat(),
        "evidence_refs": [{"type": "search_performance_daily", "metric": "ctr"}],
        "raw_payload": {"clicks": 80, "impressions": 10000},
        "data_state": "available",
        "content_title": "增长闭环优化指南",
        "content_type": "article",
        "before_window_start": (NOW - timedelta(days=14)).isoformat(),
        "before_window_end": NOW.isoformat(),
        "after_window_start": NOW.isoformat(),
        "after_window_end": (NOW + timedelta(days=14)).isoformat(),
    }
    payload.update(overrides)
    return payload


def _ingest(client, auth, brand_id, **overrides) -> dict:
    resp = client.post(f"{API}/signals", headers=_idem_headers(auth), json=_signal_payload(brand_id, **overrides))
    assert_status(resp, 200)
    return resp.json()


def _dispatch(db: Session, worker: str = "m34-test-worker") -> bool:
    return asyncio.run(loop_service.dispatch_one_step(db, worker_instance_id=worker))


def _run_to(client, auth, flow_id: str, stop_key: str, *, max_steps: int = 12) -> dict:
    for _ in range(max_steps):
        with SessionLocal() as db:
            if not _dispatch(db):
                break
        detail = client.get(f"{API}/flows/{flow_id}", headers=_headers(auth)).json()
        step = next(s for s in detail["steps"] if s["step_key"] == stop_key)
        if step["status"] in ("awaiting_human", "succeeded", "failed", "dead_letter"):
            return detail
    return client.get(f"{API}/flows/{flow_id}", headers=_headers(auth)).json()


def _step(detail: dict, key: str) -> dict:
    return next(s for s in detail["steps"] if s["step_key"] == key)


def _approve_decision(client, auth, flow_id: str, note: str = "证据充分，批准执行") -> dict:
    resp = client.post(f"{API}/flows/{flow_id}/human-decision", headers=_headers(auth),
                       json={"decision": "approve", "note": note})
    assert_status(resp, 200)
    return resp.json()


def _approve_content(client, auth, flow_id: str, connection_id: str) -> dict:
    resp = client.post(f"{API}/flows/{flow_id}/content-approval", headers=_headers(auth),
                       json={"decision": "approve", "note": "事实核查通过，批准发布",
                             "publish_mode": "publish", "publishing_connection_id": connection_id,
                             "scheduled_at": (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat()})
    assert_status(resp, 200)
    return resp.json()


@pytest.fixture()
def ready_flow(client, admin, approver, brand_a, llm, wp):
    """已接入信号并推进到人工决策关口的真实闭环流程。"""
    conn = _connection(brand_a, _headers(admin[0]))
    created = _ingest(client, admin, brand_a)
    flow_id = created["flow"]["id"]
    detail = _run_to(client, admin, flow_id, "human_decision")
    assert _step(detail, "human_decision")["status"] == "awaiting_human"
    return {"flow_id": flow_id, "connection_id": conn["id"], "detail": detail}


# ------------------------ 1. 增长信号成功进入闭环 ------------------------
def test_01_signal_enters_loop(client, admin, brand_a):
    with SessionLocal() as db:
        redis_ok = True
        try:
            import redis
            from app.core.config import settings
            redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2).ping()
        except Exception:
            redis_ok = False
        assert redis_ok is True, "真实 Redis 不可用"
    created = _ingest(client, admin, brand_a)
    flow = created["flow"]
    assert created["signal"]["data_state"] == "available"
    assert created["signal"]["evidence_refs"][0]["metric"] == "ctr"
    assert flow["trace_id"].startswith("m34-")
    assert len(flow["steps"]) == 9
    assert flow["steps"][0]["correlation_id"].startswith(flow["trace_id"])
    with SessionLocal() as db:
        assert db.scalar(select(GrowthLoopSignal).where(GrowthLoopSignal.id == uuid.UUID(created["signal"]["id"]))) is not None
        assert db.scalar(select(GrowthLoopFlow).where(GrowthLoopFlow.id == uuid.UUID(flow["id"]))) is not None


# ------------------------ 2. 重复信号幂等 ------------------------
def test_02_duplicate_signal_idempotent(client, admin, approver, brand_a, llm, wp):
    _connection(brand_a, _headers(admin[0]))
    payload = _signal_payload(brand_a, dedup_key="m34-dup-signal-01")
    key = f"m34-dup-idem-{uuid.uuid4().hex}"
    first = client.post(f"{API}/signals", headers=_idem_headers(admin, key), json=payload)
    second = client.post(f"{API}/signals", headers=_idem_headers(admin, key), json=payload)
    assert_status(first, 200)
    assert_status(second, 200)
    assert first.json()["signal"]["id"] == second.json()["signal"]["id"]
    assert first.json()["flow"]["id"] == second.json()["flow"]["id"]
    assert second.json()["idempotent"] is True
    flow_id = first.json()["flow"]["id"]
    _run_to(client, admin, flow_id, "human_decision")
    _approve_decision(client, approver, flow_id)
    _run_to(client, admin, flow_id, "human_content_approval")
    with SessionLocal() as db:
        flow = db.get(GrowthLoopFlow, uuid.UUID(flow_id))
        assert len(db.scalars(select(GrowthExecutionTask).where(
            GrowthExecutionTask.execution_plan_id == flow.plan_id)).all()) == 1


# ------------------------ 3. 未经人工决策不能进入执行计划 ------------------------
def test_03_no_execution_plan_without_human_decision(client, admin, ready_flow):
    detail = ready_flow["detail"]
    assert detail["decision_id"] is not None
    assert detail["plan_id"] is None and detail["task_id"] is None
    with SessionLocal() as db:
        decision = db.get(GrowthDecision, uuid.UUID(detail["decision_id"]))
        assert decision.status == "pending_review"
        assert decision.evidence_snapshot["signal_id"] == _step(detail, "signal_intake")["output_ref"]["signal_id"]
        assert decision.evidence_snapshot["source_type"] == "seo_geo"
    # 反复消费不得越过人工关口
    with SessionLocal() as db:
        for _ in range(3):
            assert _dispatch(db) is False


# ------------------------ 4. 决策创建执行任务 ------------------------
def test_04_decision_creates_execution_task(client, admin, approver, ready_flow):
    flow_id = ready_flow["flow_id"]
    detail = _approve_decision(client, approver, flow_id)
    assert detail["status"] == "running"
    with SessionLocal() as db:
        flow = db.get(GrowthLoopFlow, uuid.UUID(flow_id))
        assert flow.approved_user_id == uuid.UUID(approver[1])
        assert flow.decision_id is not None
    detail = _run_to(client, admin, flow_id, "content_production")
    assert detail["plan_id"] and detail["task_id"]
    with SessionLocal() as db:
        plan = db.get(GrowthExecutionPlan, uuid.UUID(detail["plan_id"]))
        task = db.get(GrowthExecutionTask, uuid.UUID(detail["task_id"]))
        assert plan.status == "in_progress"
        assert task.status == "in_progress"
        assert task.owner_user_id is not None
        assert task.due_at is not None
        assert uuid.UUID(detail["decision_id"]) == plan.decision_id


# ------------------------ 5/6. 内容需求、事实核查与人工审批 ------------------------
def test_05_06_content_fact_check_and_human_approval(client, admin, approver, brand_a, ready_flow):
    flow_id = ready_flow["flow_id"]
    _approve_decision(client, approver, flow_id)
    detail = _run_to(client, admin, flow_id, "human_content_approval")
    assert _step(detail, "human_content_approval")["status"] == "awaiting_human"
    assert detail["content_asset_id"]
    with SessionLocal() as db:
        asset = db.get(ContentAsset, uuid.UUID(detail["content_asset_id"]))
        topic = db.get(ContentTopic, asset.topic_id)
        assert topic.brand_id == brand_a
        assert asset.status == "reviewing"
        assert asset.fact_check_report
        assert asset.quality_scores
        assert len(db.scalars(select(ContentVersion).where(ContentVersion.asset_id == asset.id)).all()) >= 2
        task = db.get(GrowthExecutionTask, uuid.UUID(detail["task_id"]))
        assert task.content_asset_id == asset.id
    approved = _approve_content(client, approver, flow_id, ready_flow["connection_id"])
    assert _step(approved, "human_content_approval")["status"] == "succeeded"
    with SessionLocal() as db:
        asset = db.get(ContentAsset, uuid.UUID(detail["content_asset_id"]))
        assert asset.status == "approved"
        assert asset.reviewer_note
        schedule = db.get(ContentSchedule, uuid.UUID(approved["payload"]["schedule_id"]))
        assert schedule.brand_id == brand_a
        assert schedule.content_asset_id == asset.id


# ------------------------ 7. 未审批内容不能发布 ------------------------
def test_07_unapproved_content_cannot_publish(client, admin, approver, ready_flow):
    flow_id = ready_flow["flow_id"]
    _approve_decision(client, approver, flow_id)
    _run_to(client, admin, flow_id, "human_content_approval")
    with SessionLocal() as db:
        flow = db.get(GrowthLoopFlow, uuid.UUID(flow_id))
        asset = db.get(ContentAsset, flow.content_asset_id)
        with pytest.raises(publishing_service.PublishDenied):
            publishing_service.assert_publishable(db, asset, expected_brand_id=flow.brand_id,
                                                  version_number=asset.current_version)
        # 未通过前置人工审批关口时，统一编排器不允许领取 publish 步骤
        step = next(s for s in db.scalars(select(GrowthLoopFlowStep).where(
            GrowthLoopFlowStep.flow_id == flow.id, GrowthLoopFlowStep.step_key == "publish")))
        step.status = "pending"
        flow.status = "running"
        db.commit()
        assert _dispatch(db) is False
        # 即使直接调用发布集成步骤，也必须被 M07 原有审批闸门拒绝且不生成发布记录
        with pytest.raises(publishing_service.PublishDenied):
            asyncio.run(integration._publish(db, flow, step))
    detail = client.get(f"{API}/flows/{flow_id}", headers=_headers(admin)).json()
    assert _step(detail, "publish")["status"] != "succeeded"
    assert detail["publishing_record_id"] is None


# ------------------------ 8. 发布成功回写 ------------------------
def test_08_publish_success_writes_back(client, admin, approver, ready_flow, wp):
    fake = wp.install(FakeClient())
    flow_id = ready_flow["flow_id"]
    _approve_decision(client, approver, flow_id)
    _run_to(client, admin, flow_id, "human_content_approval")
    _approve_content(client, approver, flow_id, ready_flow["connection_id"])
    detail = _run_to(client, admin, flow_id, "retest")
    assert detail["publishing_record_id"]
    assert _step(detail, "publish")["status"] == "succeeded"
    assert fake.create_calls == 1
    with SessionLocal() as db:
        flow = db.get(GrowthLoopFlow, uuid.UUID(flow_id))
        record = db.get(PublishingRecord, flow.publishing_record_id)
        task = db.get(GrowthExecutionTask, flow.task_id)
        assert record.publish_status in publishing_service.FINAL_OK_STATUSES
        assert task.status == "completed"
        assert task.result_summary and str(flow.publishing_record_id) in task.result_summary
        assert len(db.scalars(select(GrowthExecutionTaskHistory).where(
            GrowthExecutionTaskHistory.task_id == task.id)).all()) >= 3


# ------------------------ 9/10. 发布失败恢复与幂等重试 ------------------------
def test_09_10_publish_failure_recovery_and_retry_idempotent(client, admin, approver, ready_flow, wp):
    bad = wp.install(FakeClient(error=WordPressError(PublishErrorCode.RATE_LIMITED, "远端限流")))
    flow_id = ready_flow["flow_id"]
    _approve_decision(client, approver, flow_id)
    _run_to(client, admin, flow_id, "human_content_approval")
    _approve_content(client, approver, flow_id, ready_flow["connection_id"])
    detail = _run_to(client, admin, flow_id, "publish")
    assert _step(detail, "publish")["status"] == "failed"
    assert _step(detail, "publish")["error_code"] == "rate_limited"
    with SessionLocal() as db:
        flow = db.get(GrowthLoopFlow, uuid.UUID(flow_id))
        task = db.get(GrowthExecutionTask, flow.task_id)
        assert task.status == "blocked"
        failed_record_id = flow.publishing_record_id
    good = wp.install(FakeClient())
    recover = client.post(f"{API}/flows/{flow_id}/control", headers=_headers(approver),
                          json={"action": "recover", "step_key": "publish", "note": "远端已恢复"})
    assert_status(recover, 200)
    detail = _run_to(client, admin, flow_id, "retest")
    assert detail["publishing_record_id"] == str(failed_record_id)
    assert fake_calls(good) == 1
    # 重复消费同一发布步骤不会造成第二次外部发布
    with SessionLocal() as db:
        flow = db.get(GrowthLoopFlow, uuid.UUID(flow_id))
        pub_step = db.scalar(select(GrowthLoopFlowStep).where(
            GrowthLoopFlowStep.flow_id == flow.id, GrowthLoopFlowStep.step_key == "publish"))
        result = asyncio.run(integration._publish(db, flow, pub_step))
        assert result.output_ref["publishing_record_id"] == str(failed_record_id)
    assert fake_calls(good) == 1


def fake_calls(fake: FakeClient) -> int:
    return fake.create_calls


# ------------------------ 11/12. 复测建立与关联 ------------------------
def test_11_12_retest_created_and_linked(client, admin, approver, brand_a, ready_flow, wp):
    wp.install(FakeClient())
    flow_id = ready_flow["flow_id"]
    _approve_decision(client, approver, flow_id)
    _run_to(client, admin, flow_id, "human_content_approval")
    _approve_content(client, approver, flow_id, ready_flow["connection_id"])
    detail = _run_to(client, admin, flow_id, "human_retest_review")
    assert _step(detail, "human_retest_review")["status"] == "awaiting_human"
    retest = detail["retest"]
    assert retest and retest["outcome"] == "insufficient_data"
    assert retest["decision_id"] == detail["decision_id"]
    assert retest["plan_id"] == detail["plan_id"]
    assert retest["task_id"] == detail["task_id"]
    assert retest["content_asset_id"] == detail["content_asset_id"]
    assert retest["content_version"] == detail["content_version"]
    assert retest["publishing_record_id"] == detail["publishing_record_id"]
    assert retest["before_window_start"] < retest["before_window_end"] <= retest["after_window_start"] < retest["after_window_end"]
    assert retest["metric_definitions"]
    review = client.post(f"{API}/flows/{flow_id}/retest-review", headers=_headers(approver),
                         json={"decision": "confirm", "note": "确认数据不足结论"})
    assert_status(review, 200)
    assert review.json()["status"] == "completed"
    assert review.json()["retest"]["human_review_status"] == "confirmed"


# ------------------------ 13. 数据不足不显示增长成功 ------------------------
def test_13_insufficient_data_not_growth_success(client, admin, approver, brand_a, llm, wp):
    wp.install(FakeClient())
    conn = _connection(brand_a, _headers(admin[0]))
    before_start = NOW - timedelta(days=14)
    after_end = NOW + timedelta(days=14)
    created = _ingest(client, admin, brand_a, before_window_start=before_start.isoformat(),
                      before_window_end=NOW.isoformat(), after_window_start=NOW.isoformat(),
                      after_window_end=after_end.isoformat())
    flow_id = created["flow"]["id"]
    _run_to(client, admin, flow_id, "human_decision")
    _approve_decision(client, approver, flow_id)
    _run_to(client, admin, flow_id, "human_content_approval")
    _approve_content(client, approver, flow_id, conn["id"])
    detail = _run_to(client, admin, flow_id, "human_retest_review")
    assert detail["retest"]["data_sufficiency"] == "insufficient"
    assert detail["retest"]["outcome"] == "insufficient_data"
    assert detail["retest"]["before_metrics"]["gsc_clicks"] is None
    assert detail["retest"]["after_metrics"]["ga4_sessions"] is None
    assert "search_performance_daily" in detail["retest"]["missing_data"]
    assert "不得将任务完成或发布成功视为增长成功" in detail["retest"]["conclusion"]
    assert "不构成因果证明" in detail["retest"]["causality_boundary"]
    # 真实写入前后指标后再次接入信号，应观测到改善但仍仅表述相关性
    with SessionLocal() as db:
        sync_ts = datetime.now(timezone.utc)
        asset_id = uuid.UUID(detail["content_asset_id"])
        rows_spec = [
            (NOW - timedelta(days=7), 10, 100, 1),
            (NOW + timedelta(days=2), 90, 240, 2),
        ]
        for dt, clicks, sessions, live_count in rows_spec:
            day = dt.date()
            ts = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
            db.add(SearchPerformanceDaily(brand_id=brand_a, date=day, clicks=clicks, impressions=1000,
                                          ctr=clicks / 1000, average_position=8.0, synced_at=sync_ts))
            db.add(WebAnalyticsDaily(brand_id=brand_a, date=day, sessions=sessions, total_users=sessions,
                                     page_views=sessions * 2, engagement_rate=0.7,
                                     conversions=1, synced_at=sync_ts))
            for idx in range(live_count):
                db.add(ContentPerformance(brand_id=brand_a, asset_id=asset_id, platform="website",
                                          url=f"/guide-{idx}", published_at=ts,
                                          page_status="live", access_data_status="FETCHED",
                                          access_data={"views": sessions}))
        db.commit()
    created2 = _ingest(client, admin, brand_a)
    fid2 = created2["flow"]["id"]
    _run_to(client, admin, fid2, "human_decision")
    _approve_decision(client, approver, fid2)
    _run_to(client, admin, fid2, "human_content_approval")
    _approve_content(client, approver, fid2, conn["id"])
    detail2 = _run_to(client, admin, fid2, "human_retest_review")
    assert detail2["retest"]["data_sufficiency"] == "sufficient"
    assert detail2["retest"]["outcome"] == "observed_improvement"
    assert "不构成因果证明" in detail2["retest"]["causality_boundary"]


# ------------------------ 14. 品牌隔离 ------------------------
def test_14_brand_isolation(client, admin, outsider, brand_a, brand_b, ready_flow):
    flow_id = ready_flow["flow_id"]
    assert_status(client.get(f"{API}/flows/{flow_id}", headers=_headers(outsider)), 404)
    assert_status(client.get(f"{API}/signals?brand_id={brand_b}", headers=_headers(admin)), 403)
    assert_status(client.get(f"{API}/flows?brand_id={brand_b}", headers=_headers(admin)), 403)
    resp = client.post(f"{API}/signals", headers=_idem_headers(admin), json=_signal_payload(brand_b))
    assert_status(resp, 403)


# ------------------------ 15. 非授权人员不能审批 ------------------------
def test_15_unauthorized_approval(client, admin, viewer, approver, ready_flow):
    flow_id = ready_flow["flow_id"]
    resp = client.post(f"{API}/flows/{flow_id}/human-decision", headers=_headers(viewer),
                       json={"decision": "approve", "note": "不允许"})
    assert_status(resp, 403)
    assert_status(client.post(f"{API}/flows/{flow_id}/content-approval", headers=_headers(viewer),
                              json={"decision": "approve", "note": "不允许"}), 403)
    assert_status(client.post(f"{API}/flows/{flow_id}/retest-review", headers=_headers(viewer),
                              json={"decision": "confirm", "note": "不允许"}), 403)
    assert_status(client.post(f"{API}/flows/{flow_id}/human-decision", headers=_headers(viewer),
                              json={"decision": "approve", "note": "不允许", "created_by": "viewer"}), 403)
    _approve_decision(client, approver, flow_id)


# ------------------------ 16. 重复事件消费幂等 ------------------------
def test_16_duplicate_event_consumption_idempotent(client, admin, brand_a):
    payload = {
        "workflow_id": "BAGE-M34-01", "execution_id": "exec-dup-001",
        "brand_id": str(brand_a), "status": "success", "payload": {"source": "n8n"},
    }
    first = client.post(f"{API}/n8n/callback", headers=_idem_headers(admin), json=payload)
    second = client.post(f"{API}/n8n/callback", headers=_idem_headers(admin), json=payload)
    assert_status(first, 200)
    assert_status(second, 200)
    assert first.json()["id"] == second.json()["id"]
    assert second.json()["idempotent"] is True
    with SessionLocal() as db:
        assert len(db.scalars(select(GrowthLoopN8nExecution).where(
            GrowthLoopN8nExecution.execution_id == "exec-dup-001")).all()) == 1

    # 版本化 n8n 工作流定义契约：6 类流程、默认未激活、无明文凭证与占位符、统一回写后端
    import json as _json

    n8n_dir = Path(__file__).resolve().parents[2] / "workflows" / "n8n" / "m34"
    files = sorted(n8n_dir.glob("*.json"))
    assert len(files) == 6
    for f in files:
        raw = f.read_text(encoding="utf-8")
        data = _json.loads(raw)
        assert data["active"] is False
        assert "REPLACE" not in raw and "password" not in raw.lower()
        assert "n8n/callback" in raw and "$env.BRAND_ID" in raw


# ------------------------ 17. Worker 中断恢复 ------------------------
def test_17_worker_crash_recovery(client, admin, brand_a):
    created = _ingest(client, admin, brand_a)
    flow_id = created["flow"]["id"]
    with SessionLocal() as db:
        step = loop_service.claim_next_step(db, worker_instance_id="crashed-worker")
        assert step.step_key == "signal_intake"
        step.lease_expires_at = NOW - timedelta(seconds=10)
        db.commit()
        fencing_before = step.fencing_token
    with SessionLocal() as db:
        assert loop_service.recover_stale_steps(db) >= 1
        recovered = db.get(GrowthLoopFlowStep, step.id)
        assert recovered.status == "pending"
        assert recovered.fencing_token == fencing_before + 1
        assert recovered.next_retry_at > datetime.now(timezone.utc)
        # 验证退避已生效后推进到可执行时刻，避免测试空等
        recovered.next_retry_at = NOW - timedelta(seconds=1)
        db.commit()
    detail = _run_to(client, admin, flow_id, "decision_material")
    assert _step(detail, "signal_intake")["status"] == "succeeded"
    with SessionLocal() as db:
        assert len(db.scalars(select(GrowthLoopFlowAudit).where(
            GrowthLoopFlowAudit.flow_id == uuid.UUID(flow_id),
            GrowthLoopFlowAudit.action == "step.recovered")).all()) >= 1

    # 真实 Redis + ARQ Worker burst 验证周期函数与 WorkerSettings 注册
    from arq import create_pool
    from arq.connections import RedisSettings
    from arq.worker import Worker, func

    from app.core.config import settings
    from app.worker.queue import WorkerSettings
    from app.growth_loop.worker import dispatch_growth_loop_steps, recover_stale_growth_loop_steps

    assert dispatch_growth_loop_steps in WorkerSettings.functions
    assert recover_stale_growth_loop_steps in WorkerSettings.functions
    cron_names = {job.coroutine.__name__ for job in WorkerSettings.cron_jobs}
    assert {"dispatch_growth_loop_steps", "recover_stale_growth_loop_steps"} <= cron_names

    second_flow_id = _ingest(client, admin, brand_a)["flow"]["id"]
    queue_name = f"arq:m34-test:{uuid.uuid4().hex[:8]}"

    async def run_real_worker():
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        await pool.enqueue_job("dispatch_growth_loop_steps", _queue_name=queue_name)
        await pool.aclose()
        worker = Worker(
            functions=[func(dispatch_growth_loop_steps, name="dispatch_growth_loop_steps")],
            redis_settings=RedisSettings.from_dsn(settings.redis_url),
            queue_name=queue_name,
            burst=True,
            max_burst_jobs=1,
            cron_jobs=[],
            handle_signals=False,
            retry_jobs=False,
            ctx={"worker_id": "arq-m34-burst-test"},
        )
        await worker.async_run()
        if worker.pool is not None:
            await worker.pool.aclose()

    asyncio.run(run_real_worker())
    detail2 = client.get(f"{API}/flows/{second_flow_id}", headers=_headers(admin)).json()
    assert _step(detail2, "signal_intake")["status"] == "succeeded"


# ------------------------ 18. 并发领取不重复执行 ------------------------
def test_18_concurrent_claim_no_duplicate(client, admin, brand_a):
    created = _ingest(client, admin, brand_a)
    flow_id = created["flow"]["id"]
    def claim(idx: int):
        with SessionLocal() as db:
            step = loop_service.claim_next_step(db, worker_instance_id=f"worker-{idx}")
            if step is None:
                return None
            db.commit()
            return str(step.id), step.fencing_token, str(step.flow_id), step.step_key
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(claim, range(5)))
    claimed = [r for r in results if r is not None]
    assert len(claimed) == 1, f"并发领取结果: {claimed}, 目标流程={flow_id}"
    with SessionLocal() as db:
        flow = db.get(GrowthLoopFlow, uuid.UUID(flow_id))
        flow.status = "running"
        step = next(s for s in db.scalars(select(GrowthLoopFlowStep).where(
            GrowthLoopFlowStep.flow_id == flow.id, GrowthLoopFlowStep.step_key == "signal_intake")))
        assert step.attempt == 1


# ------------------------ 19. 暂停/恢复/取消遵循状态机 ------------------------
def test_19_pause_resume_cancel_state_machine(client, admin, ready_flow):
    flow_id = ready_flow["flow_id"]
    paused = client.post(f"{API}/flows/{flow_id}/control", headers=_headers(admin),
                         json={"action": "pause", "note": "人工暂停"})
    assert_status(paused, 200)
    assert paused.json()["status"] == "paused"
    assert_status(client.post(f"{API}/flows/{flow_id}/control", headers=_headers(admin),
                              json={"action": "pause"}), 409)
    resumed = client.post(f"{API}/flows/{flow_id}/control", headers=_headers(admin),
                          json={"action": "resume"})
    assert_status(resumed, 200)
    assert resumed.json()["status"] == "awaiting_human"
    cancelled = client.post(f"{API}/flows/{flow_id}/control", headers=_headers(admin),
                            json={"action": "cancel", "note": "业务取消"})
    assert_status(cancelled, 200)
    assert cancelled.json()["status"] == "cancelled"
    assert_status(client.post(f"{API}/flows/{flow_id}/control", headers=_headers(admin),
                              json={"action": "resume"}), 409)


# ------------------------ 20. 失败后从正确节点继续 ------------------------
def test_20_failed_flow_resumes_from_correct_node(client, admin, approver, brand_a, llm, wp):
    wp.install(FakeClient())
    created = _ingest(client, admin, brand_a)
    flow_id = created["flow"]["id"]
    _run_to(client, admin, flow_id, "human_decision")
    _approve_decision(client, approver, flow_id)
    # 临时将审批人降级为只读，使执行计划步骤因真实权限不足进入死信（不伪造失败）
    with SessionLocal() as db:
        from app.models.rbac import UserOrgMember
        row = db.scalar(select(UserOrgMember).where(UserOrgMember.user_id == uuid.UUID(approver[1])))
        original_role = row.role_code
        row.role_code = "viewer"
        db.commit()
    detail = _run_to(client, admin, flow_id, "execution_plan")
    assert _step(detail, "execution_plan")["status"] == "dead_letter"
    assert detail["status"] == "failed"
    with SessionLocal() as db:
        row = db.scalar(select(UserOrgMember).where(UserOrgMember.user_id == uuid.UUID(approver[1])))
        row.role_code = original_role
        db.commit()
    recovered = client.post(f"{API}/flows/{flow_id}/control", headers=_headers(admin),
                            json={"action": "recover", "step_key": "execution_plan"})
    assert_status(recovered, 200)
    assert recovered.json()["status"] == "running"
    detail = _run_to(client, admin, flow_id, "human_content_approval")
    assert _step(detail, "execution_plan")["status"] == "succeeded"
    assert _step(detail, "content_production")["status"] == "awaiting_human"


# ------------------------ 21. 审计写入失败事务回滚 ------------------------
def test_21_audit_failure_rolls_back(client, admin, approver, ready_flow):
    flow_id = ready_flow["flow_id"]
    def fail_audit(mapper, connection, target):
        if target.action == "decision.approved":
            raise RuntimeError("audit sink unavailable")
    event.listen(GrowthLoopFlowAudit, "before_insert", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="audit sink unavailable"):
            client.post(f"{API}/flows/{flow_id}/human-decision", headers=_headers(approver),
                        json={"decision": "approve", "note": "将随审计失败回滚"})
    finally:
        event.remove(GrowthLoopFlowAudit, "before_insert", fail_audit)
    with SessionLocal() as db:
        flow = db.get(GrowthLoopFlow, uuid.UUID(flow_id))
        decision = db.get(GrowthDecision, flow.decision_id)
        assert decision.status == "pending_review"
        assert flow.status == "awaiting_human"
        assert flow.approved_user_id is None


# ------------------------ 22. M28-M33 关键业务语义不变 ------------------------
def test_22_m28_m33_semantics_unchanged(client, admin, approver, brand_a, ready_flow):
    flow_id = ready_flow["flow_id"]
    # M15/M16 决策与计划门槛不变
    assert_status(client.post("/api/v1/growth-execution/plans", headers=_idem_headers(admin), json={
        "brand_id": str(brand_a), "decision_id": ready_flow["detail"]["decision_id"],
        "plan_name": f"should-fail-{uuid.uuid4().hex[:8]}", "owner_user_id": admin[1],
    }), 409)
    # M33 实施追踪接口仍遵循既有权限与查询契约
    resp = client.get("/api/v1/growth-experiment-monitoring/implementation-verification/implementations",
                      headers=_headers(admin), params={"brand_id": str(brand_a)})
    assert resp.status_code == 200
    assert "items" in resp.json()
    # M34 人工决策后 M16 状态机仍保持原语义
    _approve_decision(client, approver, flow_id)
    with SessionLocal() as db:
        decision = db.get(GrowthDecision, uuid.UUID(ready_flow["detail"]["decision_id"]))
        assert decision.status == "approved"
