"""P1-10E-R1-H6：Worker Run 生命周期 fencing 专项测试（真实 PostgreSQL）。

覆盖用户授权的 15 项必测场景（并补充 2 项）：
  - 正常开始 / 正常结束 / 异常结束的 claim 复核与行锁；
  - claim 轮换后旧 Worker 的所有生命周期写入被拒绝且不产生副作用；
  - 取消、接管、双 Worker 并发完成之间的竞争；
  - 生命周期写入与 claim 轮换共用 AgentRun 行锁（pg_blocking_pids 确定性同步）；
  - 事务回滚不留部分状态；并发执行不死锁。

约束：真实 PostgreSQL 事务与行锁，不使用 Mock / SQLite / 固定 sleep 猜时序；
仅本地回环数据库，独立前缀 p1e10r1-h6。
"""
from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import delete, update

from app.auth import run_lifecycle
from app.auth.context import AuthContext
from app.auth.tool_context import context_for_http, context_for_worker
from app.auth.worker_claim import WorkerClaimProof
from app.core.config import settings
from app.db.session import SessionLocal
from app.growth import orchestrator as orchestrator_module
from app.models import (
    AgentRun,
    Brand,
    Organization,
    TaskLog,
    User,
    UserBrandPermission,
    UserOrgMember,
)
from test_p1_10e_r1_tool_execution_context import (
    _h5_wait_blocked_query,
    _issue_worker_claim_proof,
    _make_brand,
    _make_org,
    _make_user,
    _rotate_claim_for_run,
)

_LOCK_WAIT_TIMEOUT = 15.0


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


@pytest.fixture(scope="module", autouse=True)
def env():
    assert settings.app_env != "production", "拒绝在 production 执行 P1-10E-R1 安全测试"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "runs": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["runs"]:
            db.execute(delete(TaskLog).where(TaskLog.run_id.in_(registry["runs"])))
            db.execute(delete(AgentRun).where(AgentRun.id.in_(registry["runs"])))
        if registry["brands"]:
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Brand).where(Brand.id.in_(registry["brands"])))
        if registry["users"]:
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.user_id.in_(registry["users"])
            ))
            db.execute(delete(UserOrgMember).where(UserOrgMember.user_id.in_(registry["users"])))
            db.execute(delete(User).where(User.id.in_(registry["users"])))
        if registry["orgs"]:
            db.execute(delete(UserOrgMember).where(UserOrgMember.org_id.in_(registry["orgs"])))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()


# --------------------------------------------------------------------------- #
# 数据工厂与断言工具
# --------------------------------------------------------------------------- #
def _h6_setup(env: dict, name: str, *, status: str = "queued") -> dict:
    org_id = _make_org(env, f"h6-{name}")
    brand_id = _make_brand(env, org_id, f"h6-{name}")
    owner = _make_user(env, f"h6-owner-{name}", org_id, org_role="org_admin")
    job_id = f"h6-{name}-{uuid.uuid4().hex[:8]}"
    with SessionLocal() as db:
        run = AgentRun(
            brand_id=brand_id,
            mode="GROWTH",
            goal="h6 lifecycle goal",
            status=status,
            triggered_by="p1e10r1-h6",
            results={"fencing_token": job_id},
        )
        db.add(run)
        db.commit()
        run_id = run.id
    env["runs"].append(run_id)
    proof = _issue_worker_claim_proof(
        run_id, job_id, subject_type="jwt",
        subject_id=owner["user_id"], source="user",
    )
    return {
        "org_id": org_id,
        "brand_id": brand_id,
        "owner": owner,
        "run_id": run_id,
        "job_id": job_id,
        "subject_type": "jwt",
        "subject_id": owner["user_id"],
        "claim_source": "user",
        "proof": proof,
        "ctx": context_for_worker(proof),
    }


def _h6_row(run_id: uuid.UUID) -> dict:
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None
        db.refresh(run)
        return {
            "status": run.status,
            "results": dict(run.results or {}),
            "steps": list(run.steps or []),
            "error_detail": run.error_detail,
            "started_at": run.started_at,
            "finished_at": run.finished_at,
        }


def _h6_cancel(run_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        db.execute(update(AgentRun).where(AgentRun.id == run_id).values(status="cancelled"))
        db.commit()


# --------------------------------------------------------------------------- #
# H6-01 正常开始
# --------------------------------------------------------------------------- #
def test_h6_01_current_worker_begin_moves_queued_to_running(env):
    data = _h6_setup(env, "01-begin")
    out = run_lifecycle.begin_run(data["ctx"])
    row = _h6_row(data["run_id"])
    assert out["status"] == "running"
    assert row["status"] == "running"
    assert row["started_at"] is not None
    assert row["results"]["fencing_token"] == data["proof"].claim_token


def test_h6_02_stale_worker_begin_after_rotation_is_denied(env):
    data = _h6_setup(env, "02-begin-stale")
    rotated = _rotate_claim_for_run(env, data)
    with pytest.raises(PermissionError, match="claim|fencing"):
        run_lifecycle.begin_run(data["ctx"])
    row = _h6_row(data["run_id"])
    assert row["status"] == "queued"
    assert row["started_at"] is None
    assert row["results"]["fencing_token"] == rotated["proof"].claim_token


# --------------------------------------------------------------------------- #
# H6-02 正常结束
# --------------------------------------------------------------------------- #
def test_h6_03_current_worker_completes_and_commits_final_state(env):
    data = _h6_setup(env, "03-complete")
    run_lifecycle.begin_run(data["ctx"])
    steps = run_lifecycle.append_step(
        data["ctx"], {"name": "step", "tool": "brand_scan", "ok": True, "error": None},
    )
    assert [s["name"] for s in steps] == ["step"]
    out = run_lifecycle.complete_run(
        data["ctx"],
        results_patch={"steps_detail": {"step": {"ok": True}}, "goal": "h6 lifecycle goal"},
        status="succeeded",
    )
    row = _h6_row(data["run_id"])
    assert out["status"] == "succeeded"
    assert row["status"] == "succeeded"
    assert row["finished_at"] is not None
    assert row["steps"] == steps
    assert row["results"]["steps_detail"] == {"step": {"ok": True}}
    assert row["results"]["goal"] == "h6 lifecycle goal"
    # results 原有键必须保留（不做整体覆盖）
    assert row["results"]["fencing_token"] == data["proof"].claim_token


def test_h6_04_stale_worker_complete_is_denied_without_side_effects(env):
    data = _h6_setup(env, "04-complete-stale")
    rotated = _rotate_claim_for_run(env, data)
    run_lifecycle.begin_run(rotated["ctx"])
    before = _h6_row(data["run_id"])
    with pytest.raises(PermissionError, match="claim|fencing"):
        run_lifecycle.complete_run(
            data["ctx"], results_patch={"steps_detail": {"old": True}}, status="succeeded",
        )
    after = _h6_row(data["run_id"])
    assert after == before
    assert after["status"] == "running"
    assert "steps_detail" not in after["results"]


# --------------------------------------------------------------------------- #
# H6-03 异常结束
# --------------------------------------------------------------------------- #
def test_h6_05_stale_worker_failure_does_not_overwrite_new_worker(env):
    data = _h6_setup(env, "05-fail-stale")
    rotated = _rotate_claim_for_run(env, data)
    run_lifecycle.begin_run(rotated["ctx"])
    run_lifecycle.append_step(
        rotated["ctx"], {"name": "new", "tool": "brand_scan", "ok": True, "error": None},
    )
    before = _h6_row(data["run_id"])
    written = run_lifecycle.fail_run(data["ctx"], error_detail="old worker boom")
    after = _h6_row(data["run_id"])
    assert written is False
    assert after == before
    assert after["status"] == "running"
    assert after["error_detail"] is None
    assert [s["name"] for s in after["steps"]] == ["new"]


def test_h6_13_current_worker_failure_writes_failed(env):
    data = _h6_setup(env, "13-fail-current")
    run_lifecycle.begin_run(data["ctx"])
    written = run_lifecycle.fail_run(data["ctx"], error_detail="boom")
    row = _h6_row(data["run_id"])
    assert written is True
    assert row["status"] == "failed"
    assert row["error_detail"] == "boom"
    assert row["finished_at"] is not None


def test_h6_14_invalid_claim_exception_path_cannot_touch_current_state(env):
    data = _h6_setup(env, "14-fail-invalid")
    rotated = _rotate_claim_for_run(env, data)
    run_lifecycle.begin_run(rotated["ctx"])
    before = _h6_row(data["run_id"])
    assert run_lifecycle.fail_run(data["ctx"], error_detail="stale boom") is False
    assert _h6_row(data["run_id"]) == before


# --------------------------------------------------------------------------- #
# Worker 接管
# --------------------------------------------------------------------------- #
def test_h6_06_old_worker_cannot_write_results_after_takeover(env):
    data = _h6_setup(env, "06-takeover")
    rotated = _rotate_claim_for_run(env, data)
    run_lifecycle.begin_run(rotated["ctx"])
    run_lifecycle.complete_run(
        rotated["ctx"], results_patch={"steps_detail": {"worker": "new"}}, status="succeeded",
    )
    with pytest.raises(PermissionError):
        run_lifecycle.append_step(
            data["ctx"], {"name": "old", "tool": "brand_scan", "ok": True, "error": None},
        )
    with pytest.raises(PermissionError):
        run_lifecycle.complete_run(
            data["ctx"], results_patch={"steps_detail": {"worker": "old"}}, status="partial",
        )
    row = _h6_row(data["run_id"])
    assert row["status"] == "succeeded"
    assert row["results"]["steps_detail"] == {"worker": "new"}
    assert row["steps"] == []


def test_h6_08_rotation_first_then_lifecycle_write_fails(env):
    data = _h6_setup(env, "08-rotation-first", status="running")
    rotated = _rotate_claim_for_run(env, data)
    before = _h6_row(data["run_id"])
    with pytest.raises(PermissionError, match="claim|fencing"):
        run_lifecycle.complete_run(
            data["ctx"], results_patch={"steps_detail": {"old": True}}, status="succeeded",
        )
    after = _h6_row(data["run_id"])
    assert after == before
    assert after["status"] == "running"
    assert after["results"]["fencing_token"] == rotated["proof"].claim_token


# --------------------------------------------------------------------------- #
# H6-05 锁与事务边界
# --------------------------------------------------------------------------- #
def test_h6_07_lifecycle_lock_blocks_claim_rotation(env):
    data = _h6_setup(env, "07-lock-wait")
    db = SessionLocal()
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        # 生命周期写入先取得 AgentRun 行锁（未提交）
        run_lifecycle.begin_run(data["ctx"], db=db)
        future = pool.submit(_rotate_claim_for_run, env, data)
        _h5_wait_blocked_query("FROM agent_runs")
        assert not future.done(), "A 提交前 B 不得完成 claim 轮换"
        db.commit()
        rotated = future.result(timeout=_LOCK_WAIT_TIMEOUT)
    finally:
        db.rollback()
        db.close()
        pool.shutdown(wait=True)
    row = _h6_row(data["run_id"])
    assert row["status"] == "running"
    assert row["results"]["fencing_token"] == rotated["proof"].claim_token


def test_h6_11_rollback_leaves_no_partial_lifecycle_state(env):
    data = _h6_setup(env, "11-rollback")
    db = SessionLocal()
    try:
        run_lifecycle.begin_run(data["ctx"], db=db)
        run_lifecycle.append_step(
            data["ctx"], {"name": "temp", "tool": "brand_scan", "ok": True, "error": None},
            db=db,
        )
        db.rollback()
    finally:
        db.close()
    row = _h6_row(data["run_id"])
    assert row["status"] == "queued"
    assert row["started_at"] is None
    assert row["steps"] == []
    # 回滚后同一 claim 仍可正常推进
    run_lifecycle.begin_run(data["ctx"])
    assert _h6_row(data["run_id"])["status"] == "running"


# --------------------------------------------------------------------------- #
# H6-04 状态转换约束
# --------------------------------------------------------------------------- #
def test_h6_12_completed_run_cannot_reenter_running(env):
    data = _h6_setup(env, "12-no-reentry")
    run_lifecycle.begin_run(data["ctx"])
    run_lifecycle.complete_run(data["ctx"], results_patch={"steps_detail": {}}, status="succeeded")
    before = _h6_row(data["run_id"])
    with pytest.raises(PermissionError, match="终态|不允许"):
        run_lifecycle.begin_run(data["ctx"])
    after = _h6_row(data["run_id"])
    assert after == before
    assert after["status"] == "succeeded"


def test_h6_09_cancel_is_not_resurrected_by_worker_completion(env):
    data = _h6_setup(env, "09-cancel")
    run_lifecycle.begin_run(data["ctx"])
    _h6_cancel(data["run_id"])
    before = _h6_row(data["run_id"])
    assert before["status"] == "cancelled"
    with pytest.raises(PermissionError):
        run_lifecycle.complete_run(
            data["ctx"], results_patch={"steps_detail": {"late": True}}, status="succeeded",
        )
    with pytest.raises(PermissionError):
        run_lifecycle.append_step(
            data["ctx"], {"name": "late", "tool": "brand_scan", "ok": True, "error": None},
        )
    after = _h6_row(data["run_id"])
    assert after["status"] == "cancelled"
    assert "steps_detail" not in after["results"]
    assert after["steps"] == []


def test_h6_17_cancelled_before_start_cannot_begin(env):
    data = _h6_setup(env, "17-cancel-before-start")
    _h6_cancel(data["run_id"])
    with pytest.raises(PermissionError, match="终态"):
        run_lifecycle.begin_run(data["ctx"])
    row = _h6_row(data["run_id"])
    assert row["status"] == "cancelled"
    assert row["started_at"] is None


# --------------------------------------------------------------------------- #
# 双 Worker 并发 / 无死锁
# --------------------------------------------------------------------------- #
def test_h6_10_two_workers_completing_concurrently_no_result_overwrite(env):
    data = _h6_setup(env, "10-concurrent-complete")
    rotated = _rotate_claim_for_run(env, data)
    run_lifecycle.begin_run(rotated["ctx"])
    barrier = threading.Barrier(2)
    results: dict[str, object] = {}

    def _complete(label: str, ctx) -> None:
        barrier.wait(timeout=_LOCK_WAIT_TIMEOUT)
        try:
            run_lifecycle.complete_run(
                ctx, results_patch={"steps_detail": {"worker": label}}, status="succeeded",
            )
            results[label] = "committed"
        except PermissionError:
            results[label] = "denied"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(_complete, "old", data["ctx"]),
            pool.submit(_complete, "new", rotated["ctx"]),
        ]
        for future in futures:
            future.result(timeout=_LOCK_WAIT_TIMEOUT)

    row = _h6_row(data["run_id"])
    assert results["old"] == "denied"
    assert results["new"] == "committed"
    assert row["status"] == "succeeded"
    assert row["results"]["steps_detail"] == {"worker": "new"}


def test_h6_15_concurrent_lifecycles_do_not_deadlock(env):
    setups = [_h6_setup(env, f"15-concurrent-{i}") for i in range(4)]

    def _full_cycle(data: dict) -> None:
        run_lifecycle.begin_run(data["ctx"])
        run_lifecycle.append_step(
            data["ctx"], {"name": "s1", "tool": "brand_scan", "ok": True, "error": None},
        )
        run_lifecycle.append_step(
            data["ctx"], {"name": "s2", "tool": "brand_scan", "ok": True, "error": None},
        )
        run_lifecycle.complete_run(
            data["ctx"], results_patch={"steps_detail": {"run": str(data["run_id"])}},
            status="succeeded",
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_full_cycle, data) for data in setups]
        for future in futures:
            future.result(timeout=_LOCK_WAIT_TIMEOUT)

    for data in setups:
        row = _h6_row(data["run_id"])
        assert row["status"] == "succeeded"
        assert [s["name"] for s in row["steps"]] == ["s1", "s2"]
        assert row["results"]["steps_detail"] == {"run": str(data["run_id"])}


# --------------------------------------------------------------------------- #
# 上下文可信边界
# --------------------------------------------------------------------------- #
def test_h6_16_http_context_cannot_write_lifecycle(env):
    data = _h6_setup(env, "16-http-denied")
    http_ctx = context_for_http(
        AuthContext(
            auth_type="jwt", user_id=str(data["owner"]["user_id"]),
            org_id=str(data["org_id"]),
        ),
        request_id="h6-http",
    )
    with pytest.raises(PermissionError, match="Worker Claim|生产上下文"):
        run_lifecycle.begin_run(http_ctx)
    with pytest.raises(PermissionError):
        run_lifecycle.complete_run(
            http_ctx, results_patch={"steps_detail": {"http": True}}, status="succeeded",
        )
    row = _h6_row(data["run_id"])
    assert row["status"] == "queued"
    assert "steps_detail" not in row["results"]


# --------------------------------------------------------------------------- #
# 真实 orchestrator 收尾路径（H6-01 / H6-02 / H6-03 集成）
# --------------------------------------------------------------------------- #
def _fake_call_tool(recorder: list, *, on_call=None):
    def _spy(tool: str, payload: dict, *, execution_context=None):
        recorder.append(tool)
        if on_call is not None:
            on_call(tool)
        return {"ok": True, "error": None}

    return _spy


def test_h6_18_real_orchestrator_completes_through_fenced_lifecycle(env, monkeypatch):
    data = _h6_setup(env, "18-orchestrator")
    tools: list[str] = []
    monkeypatch.setattr(orchestrator_module, "call_tool", _fake_call_tool(tools))

    out = orchestrator_module.run_agent(str(data["run_id"]), data["ctx"])

    row = _h6_row(data["run_id"])
    assert tools == ["growth_plan", "growth_report"]
    assert out["status"] == "succeeded"
    assert row["status"] == "succeeded"
    assert row["started_at"] is not None and row["finished_at"] is not None
    assert set(row["results"]["steps_detail"]) == {"生成增长任务", "跨模块增长报告"}
    assert [s["name"] for s in row["steps"]] == ["生成增长任务", "跨模块增长报告"]
    assert row["results"]["fencing_token"] == data["proof"].claim_token


def test_h6_19_real_orchestrator_stale_worker_cannot_start(env, monkeypatch):
    data = _h6_setup(env, "19-orchestrator-stale")
    rotated = _rotate_claim_for_run(env, data)
    tools: list[str] = []
    monkeypatch.setattr(orchestrator_module, "call_tool", _fake_call_tool(tools))

    with pytest.raises(PermissionError, match="claim|fencing"):
        orchestrator_module.run_agent(str(data["run_id"]), data["ctx"])

    row = _h6_row(data["run_id"])
    assert tools == []
    assert row["status"] == "queued"
    assert row["started_at"] is None
    assert row["error_detail"] is None
    assert "steps_detail" not in row["results"]
    assert row["results"]["fencing_token"] == rotated["proof"].claim_token


def test_h6_20_orchestrator_failure_after_takeover_keeps_new_state(env, monkeypatch):
    data = _h6_setup(env, "20-orchestrator-takeover")
    taken: dict = {}

    def _takeover(_tool: str) -> None:
        if not taken:
            taken["rotated"] = _rotate_claim_for_run(env, data)

    monkeypatch.setattr(
        orchestrator_module, "call_tool", _fake_call_tool([], on_call=_takeover),
    )

    with pytest.raises(PermissionError):
        orchestrator_module.run_agent(str(data["run_id"]), data["ctx"])

    row = _h6_row(data["run_id"])
    assert "rotated" in taken
    assert row["status"] == "running"
    assert row["error_detail"] is None
    assert row["results"]["fencing_token"] == taken["rotated"]["proof"].claim_token
    assert row["steps"] == []
