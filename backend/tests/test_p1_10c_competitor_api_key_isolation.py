"""P1-10C-R1：Competitors API Key 品牌隔离专项回归测试。

覆盖审计阶段确认的防御纵深缺口：Competitors 三个品牌键端点此前用本地
``_check_brand``，对 API Key（``user_id is None``）跳过端点级品牌授权，
仅依赖全局 ``BrandAccessMiddleware``。本轮统一改用
``app.auth.resource_guard.assert_brand_access``，并为本修复建立真实 HTTP +
真实 API Key 的端到端回归。

测试矩阵 T-01～T-16：
- T-01 同品牌读取 200；T-02 同组织跨品牌 403；T-03 跨组织 403
- T-04 同品牌创建 201（含初始快照）；T-05/T-06 越权创建 403 且零写入副作用
- T-07 同组织跨品牌修改 403（字段/快照不变）；T-08 跨品牌历史 403
- T-09/T-10 跨品牌 compare 403
- T-11 缺 competitor.edit 403 且零写入
- T-12/T-13/T-14 撤销/过期/inactive → 401
- T-15 报告与导出越权 403（合法同品牌仍 200）
- T-16 同品牌合法列表/compare/history/更新不受影响

另有 T-17：``mode=AUDIT`` 真实链路（撤销 Key 后 Worker 拒绝，
``run_agent`` 与 ``call_tool`` 调用次数为 0）。

安全约束：仅本地回环 PostgreSQL；禁止 production；独立前缀 p1c10；模块结束物理清理。
"""
from __future__ import annotations

import asyncio
import importlib
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth.api_key_service import create_api_key, revoke_api_key
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    AgentRun,
    ApiKey,
    Brand,
    Competitor,
    CompetitorSnapshot,
    Organization,
)
from app.worker import queue as queue_module

PREFIX = "p1c10"

client = TestClient(app)


# --------------------------------------------------------------------------- #
# 隔离闸门与物理清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-10C 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {"orgs": [], "brands": [], "api_keys": []}
    yield registry
    with SessionLocal() as db:
        brand_ids = list(registry["brands"])
        if registry["orgs"]:
            brand_ids += list(db.execute(
                select(Brand.id).where(Brand.org_id.in_(registry["orgs"]))
            ).scalars().all())
        brand_ids = list(dict.fromkeys(brand_ids))
        if brand_ids:
            # AgentRun.brand_id 为 RESTRICT，必须先清；TaskLog 由 FK CASCADE 级联
            db.execute(delete(AgentRun).where(AgentRun.brand_id.in_(brand_ids)))
            db.execute(delete(CompetitorSnapshot).where(
                CompetitorSnapshot.brand_id.in_(brand_ids)
            ))
            db.execute(delete(Competitor).where(Competitor.brand_id.in_(brand_ids)))
        if registry["api_keys"]:
            db.execute(delete(ApiKey).where(ApiKey.id.in_(registry["api_keys"])))
        if registry["orgs"]:
            db.execute(delete(ApiKey).where(ApiKey.org_id.in_(registry["orgs"])))
        if brand_ids:
            db.execute(delete(Brand).where(Brand.id.in_(brand_ids)))
        if registry["orgs"]:
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()


@pytest.fixture()
def strict(monkeypatch):
    monkeypatch.setattr(settings, "rbac_strict", True)


# --------------------------------------------------------------------------- #
# 队列与 Agent 执行主体 spy
# --------------------------------------------------------------------------- #
class QueueSink:
    """隔离 ARQ 入队依赖，记录真实 _build_job_params 产生的任务参数。"""

    def __init__(self) -> None:
        self.jobs: list[tuple[str, dict]] = []

    async def enqueue_job(self, name: str, params: dict):
        self.jobs.append((name, params))
        # P4-M26：真实 ARQ job_id 全局唯一，持久化后有唯一约束
        return f"job-{PREFIX}-{len(self.jobs)}-{uuid.uuid4().hex[:12]}"

    async def aclose(self) -> None:
        return None


@pytest.fixture()
def queue_sink(monkeypatch) -> QueueSink:
    sink = QueueSink()

    async def _create_pool(_redis_settings):
        return sink

    monkeypatch.setattr(queue_module, "create_pool", _create_pool)
    return sink


class AgentSpy:
    """Agent 执行主体 + 工具调用 spy：拒绝路径必须保持零调用。"""

    def __init__(self) -> None:
        self.run_agent_calls: list[str] = []
        self.tool_calls: list[str] = []

    def competitor_scan_calls(self) -> int:
        return sum(1 for name in self.tool_calls if name == "competitor_scan")


@pytest.fixture()
def agent_spy(monkeypatch) -> AgentSpy:
    spy = AgentSpy()
    module = importlib.import_module("app.growth.orchestrator")

    def _run_agent(run_id, *args, **kwargs):
        spy.run_agent_calls.append(str(run_id))
        return {"status": "ok", "pipeline": "run_agent"}

    def _call_tool(tool, payload, *args, **kwargs):
        spy.tool_calls.append(str(tool))
        return {"status": "ok", "tool": str(tool)}

    monkeypatch.setattr(module, "run_agent", _run_agent)
    monkeypatch.setattr(module, "call_tool", _call_tool)
    return spy


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _api_key_headers(plaintext: str) -> dict:
    return {"X-API-Key": plaintext}


def _make_org(env: dict, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        org = Organization(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            status="active",
        )
        db.add(org)
        db.commit()
        org_id = org.id
    env["orgs"].append(org_id)
    return org_id


def _make_brand(env: dict, org_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            org_id=org_id,
            status="active",
        )
        db.add(brand)
        db.commit()
        brand_id = brand.id
    env["brands"].append(brand_id)
    return brand_id


def _make_competitor(brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        comp = Competitor(
            brand_id=brand_id,
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:6]}",
            website_url=f"https://{PREFIX}-{label}.example.com/",
            positioning=f"{PREFIX} {label} positioning",
            status="active",
        )
        db.add(comp)
        db.commit()
        return comp.id


def _make_snapshot(competitor_id: uuid.UUID, brand_id: uuid.UUID, marker: str) -> uuid.UUID:
    with SessionLocal() as db:
        snap = CompetitorSnapshot(
            competitor_id=competitor_id,
            brand_id=brand_id,
            data={"marker": marker},
            change_summary={"created": True},
        )
        db.add(snap)
        db.commit()
        return snap.id


def _api_key(env: dict, org_id: uuid.UUID, *, scoped: list[uuid.UUID],
             role_code: str = "brand_manager") -> tuple[uuid.UUID, str]:
    with SessionLocal() as db:
        record, plaintext = create_api_key(
            db,
            name=f"{PREFIX}-key-{uuid.uuid4().hex[:10]}",
            org_id=org_id,
            created_by=None,
            role_code=role_code,
            scoped_brand_ids=scoped,
            brand_scope_mode="restricted",
        )
        key_id = record.id
    env["api_keys"].append(key_id)
    return key_id, plaintext


def _revoke(key_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        assert revoke_api_key(db, key_id) is True


def _expire(key_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        assert record is not None
        record.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()


def _set_status(key_id: uuid.UUID, status: str) -> None:
    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        assert record is not None
        record.status = status
        db.commit()


# --------------------------------------------------------------------------- #
# 状态查询
# --------------------------------------------------------------------------- #
def _competitor_count(brand_ids: list[uuid.UUID] | None = None) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(Competitor)
        if brand_ids is not None:
            stmt = stmt.where(Competitor.brand_id.in_(brand_ids))
        return db.execute(stmt).scalar_one()


def _snapshot_count(competitor_id: uuid.UUID | None = None) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(CompetitorSnapshot)
        if competitor_id is not None:
            stmt = stmt.where(CompetitorSnapshot.competitor_id == competitor_id)
        return db.execute(stmt).scalar_one()


def _competitor_row(competitor_id: uuid.UUID) -> Competitor:
    with SessionLocal() as db:
        row = db.get(Competitor, competitor_id)
        assert row is not None
        db.expunge(row)
        return row


def _world(env: dict) -> dict:
    """构造 O1(O1: A/A2) + O2(B) + 三竞品 + Brand A restricted Key。"""
    org1 = _make_org(env, "o1")
    org2 = _make_org(env, "o2")
    brand_a = _make_brand(env, org1, "a")
    brand_a2 = _make_brand(env, org1, "a2")
    brand_b = _make_brand(env, org2, "b")
    ca = _make_competitor(brand_a, "ca")
    ca2 = _make_competitor(brand_a2, "ca2")
    cb = _make_competitor(brand_b, "cb")
    key_id, plaintext = _api_key(env, org1, scoped=[brand_a], role_code="brand_manager")
    return {
        "org1": org1,
        "org2": org2,
        "brand_a": brand_a,
        "brand_a2": brand_a2,
        "brand_b": brand_b,
        "ca": ca,
        "ca2": ca2,
        "cb": cb,
        "key_id": key_id,
        "key": plaintext,
    }


def _assert_world_shape(w: dict) -> None:
    """证明"同组织跨品牌"是真实构造：同 org、不同 brand。"""
    with SessionLocal() as db:
        a = db.get(Brand, w["brand_a"])
        a2 = db.get(Brand, w["brand_a2"])
        b = db.get(Brand, w["brand_b"])
        assert a is not None and a2 is not None and b is not None
        assert a.org_id == a2.org_id, "Brand A / A2 必须同组织"
        assert a.id != a2.id, "Brand A / A2 必须不同品牌"
        assert b.org_id != a.org_id, "Brand B 必须属于另一组织"
        names = {str(x.id): x.name for x in (a, a2, b)}
    assert names[str(w["brand_a"])] != names[str(w["brand_a2"])]


# =========================================================================== #
# T-01 ～ T-03：读取隔离
# =========================================================================== #
def test_t01_same_brand_list_allowed(env) -> None:
    """T-01：Brand A Key 读取 Brand A 竞品 → 200，且不泄露 A2 / B 的竞品。"""
    w = _world(env)
    _assert_world_shape(w)
    resp = client.get(
        "/api/v1/competitors",
        params={"brand_id": str(w["brand_a"])},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    ids = {item["id"] for item in body["items"]}
    assert str(w["ca"]) in ids
    assert str(w["ca2"]) not in ids
    assert str(w["cb"]) not in ids
    assert all(item["brand_id"] == str(w["brand_a"]) for item in body["items"])


def test_t02_same_org_cross_brand_list_denied(env) -> None:
    """T-02：同组织跨品牌读取（A → A2）→ 403，且不返回任何竞品数据。"""
    w = _world(env)
    _assert_world_shape(w)
    resp = client.get(
        "/api/v1/competitors",
        params={"brand_id": str(w["brand_a2"])},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 403, resp.text
    payload = resp.json()
    assert payload.get("error") == "RBAC_BRAND_ACCESS_DENIED" or "无权限" in str(payload)
    text = json.dumps(payload, ensure_ascii=False)
    assert str(w["ca2"]) not in text


def test_t03_cross_org_list_denied(env) -> None:
    """T-03：跨组织读取（A → B）→ 403。"""
    w = _world(env)
    _assert_world_shape(w)
    resp = client.get(
        "/api/v1/competitors",
        params={"brand_id": str(w["brand_b"])},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 403, resp.text


# =========================================================================== #
# T-04 ～ T-06：创建隔离与写入副作用
# =========================================================================== #
def test_t04_same_brand_create_allowed_with_snapshot(env) -> None:
    """T-04：Brand A Key 在 Brand A 创建竞品 → 201，初始快照 brand_id 一致。"""
    w = _world(env)
    name = f"{PREFIX} t04 new {uuid.uuid4().hex[:6]}"
    resp = client.post(
        "/api/v1/competitors",
        json={"brand_id": str(w["brand_a"]), "name": name},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 201, resp.text
    created_id = uuid.UUID(resp.json()["id"])
    assert resp.json()["brand_id"] == str(w["brand_a"])

    with SessionLocal() as db:
        comp = db.get(Competitor, created_id)
        assert comp is not None and comp.brand_id == w["brand_a"]
        snaps = db.execute(
            select(CompetitorSnapshot).where(
                CompetitorSnapshot.competitor_id == created_id)
        ).scalars().all()
        assert len(snaps) == 1, "初始 CompetitorSnapshot 必须创建且仅一条"
        assert snaps[0].brand_id == comp.brand_id


def test_t05_same_org_cross_brand_create_denied_without_side_effects(env) -> None:
    """T-05：同组织跨品牌创建（A → A2）→ 403，且无 Competitor / Snapshot 写入。"""
    w = _world(env)
    _assert_world_shape(w)
    before_all = _competitor_count([w["brand_a"], w["brand_a2"], w["brand_b"]])
    before_a2 = _competitor_count([w["brand_a2"]])
    before_snaps = _snapshot_count()
    before_ca2 = _competitor_row(w["ca2"])

    resp = client.post(
        "/api/v1/competitors",
        json={"brand_id": str(w["brand_a2"]), "name": f"{PREFIX} t05 attack"},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 403, resp.text

    assert _competitor_count([w["brand_a"], w["brand_a2"], w["brand_b"]]) == before_all
    assert _competitor_count([w["brand_a2"]]) == before_a2
    assert _snapshot_count() == before_snaps
    after_ca2 = _competitor_row(w["ca2"])
    assert after_ca2.name == before_ca2.name
    assert after_ca2.updated_at == before_ca2.updated_at


def test_t06_cross_org_create_denied_without_side_effects(env) -> None:
    """T-06：跨组织创建（A → B）→ 403，且零写入副作用。"""
    w = _world(env)
    _assert_world_shape(w)
    before_all = _competitor_count([w["brand_a"], w["brand_a2"], w["brand_b"]])
    before_snaps = _snapshot_count()

    resp = client.post(
        "/api/v1/competitors",
        json={"brand_id": str(w["brand_b"]), "name": f"{PREFIX} t06 attack"},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 403, resp.text
    assert _competitor_count([w["brand_a"], w["brand_a2"], w["brand_b"]]) == before_all
    assert _snapshot_count() == before_snaps


# =========================================================================== #
# T-07 ～ T-10：更新 / 历史 / compare 隔离
# =========================================================================== #
def test_t07_same_org_cross_brand_patch_denied(env) -> None:
    """T-07：A Key 修改 A2 竞品 → 403，目标字段与快照均不变。"""
    w = _world(env)
    _assert_world_shape(w)
    before = _competitor_row(w["ca2"])
    before_snaps = _snapshot_count(w["ca2"])

    resp = client.patch(
        f"/api/v1/competitors/{w['ca2']}",
        json={"name": f"{PREFIX} t07 hacked", "notes": "t07 attack"},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 403, resp.text

    after = _competitor_row(w["ca2"])
    assert after.name == before.name
    assert after.notes == before.notes
    assert after.updated_at == before.updated_at
    assert _snapshot_count(w["ca2"]) == before_snaps


def test_t08_same_org_cross_brand_history_denied(env) -> None:
    """T-08：A Key 读取 A2 竞品历史 → 403，且不返回快照内容。"""
    w = _world(env)
    _assert_world_shape(w)
    marker = f"{PREFIX}-t08-secret-{uuid.uuid4().hex[:8]}"
    _make_snapshot(w["ca2"], w["brand_a2"], marker)

    resp = client.get(
        f"/api/v1/competitors/{w['ca2']}/history",
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 403, resp.text
    assert marker not in resp.text


def test_t09_same_org_cross_brand_compare_denied(env) -> None:
    """T-09：A Key 对 A2 做 compare → 403。"""
    w = _world(env)
    _assert_world_shape(w)
    resp = client.get(
        "/api/v1/competitors/compare",
        params={"brand_id": str(w["brand_a2"])},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 403, resp.text
    assert str(w["ca2"]) not in resp.text


def test_t10_cross_org_compare_denied(env) -> None:
    """T-10：A Key 对 B 做 compare → 403。"""
    w = _world(env)
    _assert_world_shape(w)
    resp = client.get(
        "/api/v1/competitors/compare",
        params={"brand_id": str(w["brand_b"])},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 403, resp.text


# =========================================================================== #
# T-11 ～ T-14：权限与 Key 生命周期
# =========================================================================== #
def test_t11_view_only_key_cannot_create(env) -> None:
    """T-11：只有 competitor.view（analyst）的 Key 创建竞品 → 403 且零写入。"""
    w = _world(env)
    _, view_only_key = _api_key(
        env, w["org1"], scoped=[w["brand_a"]], role_code="analyst",
    )
    before_all = _competitor_count([w["brand_a"], w["brand_a2"], w["brand_b"]])
    before_snaps = _snapshot_count()

    resp = client.post(
        "/api/v1/competitors",
        json={"brand_id": str(w["brand_a"]), "name": f"{PREFIX} t11 forbidden"},
        headers=_api_key_headers(view_only_key),
    )
    assert resp.status_code == 403, resp.text
    assert _competitor_count([w["brand_a"], w["brand_a2"], w["brand_b"]]) == before_all
    assert _snapshot_count() == before_snaps


def test_t12_revoked_key_rejected(env, strict) -> None:
    """T-12：撤销后的 Key 调用 Competitors → 401，不返回数据。"""
    w = _world(env)
    _revoke(w["key_id"])
    resp = client.get(
        "/api/v1/competitors",
        params={"brand_id": str(w["brand_a"])},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 401, resp.text
    assert str(w["ca"]) not in resp.text


def test_t13_expired_key_rejected(env, strict) -> None:
    """T-13：过期 Key 调用 Competitors → 401。"""
    w = _world(env)
    _expire(w["key_id"])
    resp = client.get(
        "/api/v1/competitors",
        params={"brand_id": str(w["brand_a"])},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 401, resp.text


def test_t14_inactive_key_rejected_without_side_effects(env, strict) -> None:
    """T-14：非 active 状态 Key → 401，且无业务副作用。"""
    w = _world(env)
    _set_status(w["key_id"], "inactive")
    before_all = _competitor_count([w["brand_a"], w["brand_a2"], w["brand_b"]])
    before_snaps = _snapshot_count()

    resp = client.post(
        "/api/v1/competitors",
        json={"brand_id": str(w["brand_a"]), "name": f"{PREFIX} t14 forbidden"},
        headers=_api_key_headers(w["key"]),
    )
    assert resp.status_code == 401, resp.text
    assert _competitor_count([w["brand_a"], w["brand_a2"], w["brand_b"]]) == before_all
    assert _snapshot_count() == before_snaps


# =========================================================================== #
# T-15：报告与导出（Competitors 间接读取入口）
# =========================================================================== #
def test_t15_reports_brand_isolation(env) -> None:
    """T-15：报告与导出越权读 A2 → 403；合法同品牌报告仍 200。"""
    w = _world(env)
    _assert_world_shape(w)
    headers = _api_key_headers(w["key"])

    report = client.get(
        "/api/v1/reports",
        params={"brand_id": str(w["brand_a2"]), "report_type": "competitor"},
        headers=headers,
    )
    assert report.status_code == 403, report.text
    assert str(w["ca2"]) not in report.text

    export = client.get(
        "/api/v1/reports/export",
        params={"brand_id": str(w["brand_a2"]), "report_type": "competitor"},
        headers=headers,
    )
    assert export.status_code == 403, export.text

    legit = client.get(
        "/api/v1/reports",
        params={"brand_id": str(w["brand_a"]), "report_type": "competitor"},
        headers=headers,
    )
    assert legit.status_code == 200, legit.text
    comparison = legit.json()["comparison"]
    assert comparison["brand_id"] == str(w["brand_a"])
    names = {item["name"] for item in comparison["competitors"]}
    assert _competitor_row(w["ca"]).name in names
    assert _competitor_row(w["ca2"]).name not in names


# =========================================================================== #
# T-16：同品牌合法操作不被误伤
# =========================================================================== #
def test_t16_same_brand_operations_not_overblocked(env) -> None:
    """T-16：同品牌列表 / compare / history / 更新全部正常通过。"""
    w = _world(env)
    headers = _api_key_headers(w["key"])
    _make_snapshot(w["ca"], w["brand_a"], f"{PREFIX}-t16-own")

    listing = client.get(
        "/api/v1/competitors",
        params={"brand_id": str(w["brand_a"])},
        headers=headers,
    )
    assert listing.status_code == 200, listing.text

    compare = client.get(
        "/api/v1/competitors/compare",
        params={"brand_id": str(w["brand_a"])},
        headers=headers,
    )
    assert compare.status_code == 200, compare.text
    assert compare.json()["brand_id"] == str(w["brand_a"])

    history = client.get(
        f"/api/v1/competitors/{w['ca']}/history",
        headers=headers,
    )
    assert history.status_code == 200, history.text
    assert len(history.json()) >= 1

    before_snaps = _snapshot_count(w["ca"])
    updated = client.patch(
        f"/api/v1/competitors/{w['ca']}",
        json={"notes": f"{PREFIX} t16 legit note"},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["notes"] == f"{PREFIX} t16 legit note"
    with SessionLocal() as db:
        row = db.get(Competitor, w["ca"])
        assert row is not None
        assert row.notes == f"{PREFIX} t16 legit note"
        assert row.brand_id == w["brand_a"]
    assert _snapshot_count(w["ca"]) == before_snaps + 1


# =========================================================================== #
# T-17：mode=AUDIT 真实链路 —— 撤销 Key 后 Worker 拒绝且不触达 Agent
# =========================================================================== #
def test_t17_audit_mode_revoked_key_worker_rejects(env, queue_sink, agent_spy) -> None:
    """T-17：AUDIT 运行入队 → 撤销 Key → Worker 拒绝，run_agent/call_tool 零调用。"""
    w = _world(env)
    headers = _api_key_headers(w["key"])

    resp = client.post(
        "/api/v1/growth/runs",
        json={
            "brand_id": str(w["brand_a"]),
            "mode": "AUDIT",
            "goal": "P1-10C-R1 AUDIT 模式竞品扫描授权链路校验",
        },
        headers=headers,
    )
    assert resp.status_code == 202, resp.text
    run_id = str(resp.json()["id"])

    assert len(queue_sink.jobs) == 1, "AUDIT 运行未产生入队任务"
    job_name, params = queue_sink.jobs[0]
    assert job_name == "run_growth_agent"
    assert params["source"] == "api_key"
    assert params["api_key_id"] == str(w["key_id"])
    assert params["brand_id"] == str(w["brand_a"])
    assert params["entity_id"] == run_id
    assert w["key"] not in json.dumps(params, ensure_ascii=False)

    with SessionLocal() as db:
        run = db.get(AgentRun, uuid.UUID(run_id))
        assert run is not None
        assert run.mode == "AUDIT"
        assert run.brand_id == w["brand_a"]
        assert run.status == "queued", "任务必须处于待执行状态"

    _revoke(w["key_id"])

    result = asyncio.run(queue_module.run_growth_agent({}, params))
    assert result.get("status") == "rejected", f"撤销后 Worker 未拒绝: {result}"
    assert agent_spy.run_agent_calls == [], "拒绝路径仍进入 run_agent"
    assert agent_spy.tool_calls == [], "拒绝路径仍调用了 Agent 工具"
    assert agent_spy.competitor_scan_calls() == 0, "competitor_scan 必须零调用"


# =========================================================================== #
# T-18：端点级守卫单点验证（第二道防线的直接证据，不替代上面的端到端断言）
# =========================================================================== #
def test_t18_endpoint_guard_denies_api_key_context(env) -> None:
    """T-18：真实 API Key 解析出的 AuthContext 被 assert_brand_access 拒绝越权品牌。

    端到端用例（T-01～T-16）中全局 BrandAccessMiddleware 会先返回 403，
    因此单点验证 ``assert_brand_access`` 自身对 api_key 身份（user_id is None）
    的判定，作为"端点级第二道防线确实生效"的直接证据。
    """
    from fastapi import HTTPException

    from app.auth.api_key_service import authenticate_db_key
    from app.auth.resource_guard import assert_brand_access

    w = _world(env)
    _assert_world_shape(w)
    ctx = authenticate_db_key(w["key"])
    assert ctx is not None
    assert ctx.auth_type == "api_key"
    assert ctx.user_id is None, "API Key 上下文的 user_id 必须为 None（原缺口触发条件）"

    assert_brand_access(ctx, w["brand_a"], "T-18 own brand")

    with pytest.raises(HTTPException) as same_org:
        assert_brand_access(ctx, w["brand_a2"], "T-18 same org other brand")
    assert same_org.value.status_code == 403

    with pytest.raises(HTTPException) as cross_org:
        assert_brand_access(ctx, w["brand_b"], "T-18 cross org")
    assert cross_org.value.status_code == 403
