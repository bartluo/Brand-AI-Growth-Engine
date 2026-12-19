"""P1-10E-R1：可信工具执行上下文与统一授权门专项测试。

覆盖授权基线的 18 项必测场景，并补充 authority_scan 审批、
website_audit/ai_test_run 零副作用、growth_retest 资源品牌、
knowledge_search 跨品牌块等高风险路径。

安全约束：仅本地回环 PostgreSQL；拒绝 production；独立前缀 p1e10r1；
外部 HTTP / LLM / Embedding / 队列 / orchestrator 全部用 spy 隔离；
拒绝路径必须证明无业务写入、无外部调用、有明确审计记录。
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm.attributes import flag_modified

from app.adapters import embedding as embedding_module
from app.auth import tool_context as tool_context_module
from app.auth.api_key_service import create_api_key, revoke_api_key
from app.auth.context import AuthContext
from app.auth.password import hash_password
from app.auth.tool_authorization import TOOL_PERMISSIONS, TOOL_POLICIES, authorize_tool
from app.auth.tool_context import (
    ToolExecutionContext,
    bind_execution_source,
    context_for_http,
    context_for_system,
    context_for_worker,
    derive_context,
    trust_level,
)
import app.auth.worker_claim as worker_claim_module
from app.auth import invocation_lease as lease_module
from app.auth.worker_claim import WorkerClaimProof
from app.content_factory import pipeline as content_pipeline
from app.core.config import settings
from app.db.session import SessionLocal
from app.growth import orchestrator as orchestrator_module
from app.growth import tools as tools_module
from app.growth.executor import execute_task
from app.growth.tools import call_tool
from app.models import (
    AITestRun,
    AgentRun,
    ApiKey,
    ApprovalRequest,
    AuthoritySource,
    Brand,
    ContentAsset,
    ContentTopic,
    ContentVersion,
    GrowthRetest,
    GrowthTask,
    KnowledgeChunk,
    KnowledgeDocument,
    Organization,
    SourceCheck,
    TaskLog,
    User,
    UserBrandPermission,
    UserOrgMember,
    WebsiteAudit,
)
from app.worker import queue as queue_module
from tool_context_factory import all_tool_permissions, make_tool_context

PREFIX = "p1e10r1"
PASSWORD = "P1E10R1@2026!Strong"
AUDIT_LOGGER = "auth.tool.authorization"


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-10E-R1 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "api_keys": [],
        "topics": [], "assets": [], "sources": [], "retests": [],
        "tasks": [], "approvals": [], "runs": [], "task_logs": [],
        "docs": [], "chunks": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["chunks"]:
            db.execute(delete(KnowledgeChunk).where(KnowledgeChunk.id.in_(registry["chunks"])))
        if registry["docs"]:
            db.execute(delete(KnowledgeDocument).where(KnowledgeDocument.id.in_(registry["docs"])))
        if registry["assets"]:
            db.execute(delete(ContentVersion).where(ContentVersion.asset_id.in_(registry["assets"])))
            db.execute(delete(ContentAsset).where(ContentAsset.id.in_(registry["assets"])))
        if registry["topics"]:
            db.execute(delete(ContentTopic).where(ContentTopic.id.in_(registry["topics"])))
        if registry["sources"]:
            db.execute(delete(SourceCheck).where(SourceCheck.source_id.in_(registry["sources"])))
            db.execute(delete(AuthoritySource).where(AuthoritySource.id.in_(registry["sources"])))
        if registry["approvals"]:
            db.execute(delete(ApprovalRequest).where(ApprovalRequest.id.in_(registry["approvals"])))
        if registry["retests"]:
            db.execute(delete(GrowthRetest).where(GrowthRetest.id.in_(registry["retests"])))
        if registry["task_logs"]:
            db.execute(delete(TaskLog).where(TaskLog.id.in_(registry["task_logs"])))
        if registry["runs"]:
            db.execute(delete(AgentRun).where(AgentRun.id.in_(registry["runs"])))
        if registry["tasks"]:
            db.execute(delete(GrowthTask).where(GrowthTask.id.in_(registry["tasks"])))
        if registry["brands"]:
            db.execute(delete(WebsiteAudit).where(WebsiteAudit.brand_id.in_(registry["brands"])))
            db.execute(delete(AITestRun).where(AITestRun.brand_id.in_(registry["brands"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Brand).where(Brand.id.in_(registry["brands"])))
        if registry["api_keys"]:
            db.execute(delete(ApiKey).where(ApiKey.id.in_(registry["api_keys"])))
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
# 外部调用 / 队列 / Agent spy
# --------------------------------------------------------------------------- #
class ExternalSpies:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def http(self, label: str):
        def _spy(*args, **kwargs):
            self.calls.append((label, str(args[0]) if args else ""))
            return {"ok": True, "spy": label}
        return _spy

    async def _async_spy(self, label: str, *args, **kwargs):
        self.calls.append((label, str(args[0]) if args else ""))
        return {"ok": True, "spy": label}

    def install(self, monkeypatch) -> None:
        monkeypatch.setattr(tools_module, "run_audit", self.http("website_http"))
        monkeypatch.setattr(tools_module, "run_ai_test", self.http("ai_test_llm"))
        monkeypatch.setattr(tools_module, "check_source", self.http("authority_http"))
        monkeypatch.setattr(tools_module, "generate_asset_for_topic",
                            lambda *a, **k: self._async_spy("content_llm", *a, **k))
        monkeypatch.setattr(content_pipeline, "evaluate_asset", self.http("content_evaluate"))
        monkeypatch.setattr(embedding_module, "get_embedding_adapter", self._adapter)

    def _adapter(self):
        spies = self

        class _Adapter:
            name = "spy"
            model = "spy-model"

            def embed_texts(self, texts):
                spies.calls.append(("embedding", str(texts)))
                return [[0.0] * settings.embedding_dim for _ in texts]

        return _Adapter()


@pytest.fixture()
def spies(monkeypatch) -> ExternalSpies:
    spy = ExternalSpies()
    spy.install(monkeypatch)
    return spy


class QueueSink:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, dict]] = []

    async def enqueue_job(self, name: str, params: dict):
        self.jobs.append((name, params))
        # P4-M26：真实 ARQ job_id 全局唯一，持久化后有唯一约束
        return f"job-{len(self.jobs)}-{uuid.uuid4().hex[:12]}"

    async def aclose(self) -> None:
        return None


@pytest.fixture()
def queue_sink(monkeypatch) -> QueueSink:
    sink = QueueSink()

    async def _create_pool(_settings):
        return sink

    monkeypatch.setattr(queue_module, "create_pool", _create_pool)
    return sink


@pytest.fixture()
def agent_spy(monkeypatch):
    calls: list[tuple[str, object]] = []

    def _spy(run_id: str, context):
        calls.append((run_id, context))
        return {"status": "ok", "spy": "orchestrator"}

    monkeypatch.setattr(orchestrator_module, "run_agent", _spy)
    return calls


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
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


def _make_user(env: dict, label: str, org_id: uuid.UUID, *,
               org_role: str = "viewer",
               brand_roles: dict[uuid.UUID, str] | None = None) -> dict:
    uname = f"{PREFIX}_{label}_{uuid.uuid4().hex[:10]}"
    with SessionLocal() as db:
        user = User(
            username=uname,
            email=f"{uname}@{PREFIX}.test.local",
            hashed_password=hash_password(PASSWORD),
            full_name=uname,
            status="active",
        )
        db.add(user)
        db.flush()
        db.add(UserOrgMember(org_id=org_id, user_id=user.id, role_code=org_role))
        brand_permission_ids: list[uuid.UUID] = []
        for brand_id, role_code in (brand_roles or {}).items():
            perm = UserBrandPermission(
                user_id=user.id, brand_id=brand_id, role_code=role_code,
                granted_by=user.id,
            )
            db.add(perm)
            db.flush()
            brand_permission_ids.append(perm.id)
        db.commit()
        user_id = user.id
    env["users"].append(user_id)
    return {"user_id": user_id, "brand_permission_ids": brand_permission_ids}


def _http_ctx(user: dict, org_id: uuid.UUID, *, request_id: str | None = None):
    return context_for_http(
        AuthContext(auth_type="jwt", user_id=str(user["user_id"]), org_id=str(org_id)),
        request_id=request_id,
    )


def _api_key(env: dict, org_id: uuid.UUID, created_by: uuid.UUID,
             brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        record, _ = create_api_key(
            db,
            name=f"{PREFIX}-key-{uuid.uuid4().hex[:10]}",
            org_id=org_id,
            created_by=created_by,
            role_code="org_admin",
            scoped_brand_ids=[brand_id],
            brand_scope_mode="restricted",
        )
        key_id = record.id
    env["api_keys"].append(key_id)
    return key_id


def _make_agent_run(env: dict, brand_id: uuid.UUID, job_id: str) -> uuid.UUID:
    with SessionLocal() as db:
        run = AgentRun(
            brand_id=brand_id,
            mode="GROWTH",
            goal=f"{PREFIX} worker identity chain",
            status="running",
            triggered_by=f"{PREFIX}-test",
            results={"fencing_token": job_id},
        )
        db.add(run)
        db.commit()
        run_id = run.id
    env["runs"].append(run_id)
    return run_id


def _issue_worker_claim_proof(run_id: uuid.UUID, job_id: str, *,
                              subject_type: str, subject_id: object,
                              source: str) -> WorkerClaimProof:
    """走真实领取函数 + 私有签发入口生成合法证明。"""
    receipt = queue_module._claim_agent_run_fencing_token(
        str(run_id), job_id,
        source=source, subject_type=subject_type, subject_id=subject_id,
    )
    return worker_claim_module.seal_worker_claim(receipt)


def _worker_ctx_from_proof(proof: WorkerClaimProof) -> ToolExecutionContext:
    return context_for_worker(proof)


def _make_authority_source(env: dict, brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        source = AuthoritySource(
            brand_id=brand_id,
            name=f"{PREFIX} source",
            url="https://example.test/source",
            domain="example.test",
            source_type="media",
            trust_level=0.8,
            status="active",
        )
        db.add(source)
        db.commit()
        source_id = source.id
    env["sources"].append(source_id)
    return source_id


def _make_topic(env: dict, brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        topic = ContentTopic(
            brand_id=brand_id,
            title=f"{PREFIX} topic",
            content_type="blog",
            target_audience="p1e10r1",
            target_question="p1e10r1 question",
            search_intent="informational",
            keywords=[],
            outline=[],
            expected_effect="p1e10r1",
            status="planned",
        )
        db.add(topic)
        db.commit()
        topic_id = topic.id
    env["topics"].append(topic_id)
    return topic_id


def _make_asset(env: dict, brand_id: uuid.UUID, topic_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        asset = ContentAsset(
            brand_id=brand_id,
            topic_id=topic_id,
            title=f"{PREFIX} asset",
            content_type="blog",
            target_audience="p1e10r1",
            target_question="p1e10r1 question",
            keywords=[],
            outline=[],
            body="p1e10r1 body with claim 42%",
            status="draft",
        )
        db.add(asset)
        db.commit()
        asset_id = asset.id
    env["assets"].append(asset_id)
    return asset_id


def _make_task(env: dict, brand_id: uuid.UUID, *, action: str = "custom") -> uuid.UUID:
    with SessionLocal() as db:
        task = GrowthTask(
            brand_id=brand_id,
            title=f"{PREFIX} task",
            category="test",
            source_module="test",
            source_ref={},
            suggested_action=action,
            action_payload={},
            requires_approval=True,
            status="open",
        )
        db.add(task)
        db.commit()
        task_id = task.id
    env["tasks"].append(task_id)
    return task_id


def _make_approval(env: dict, brand_id: uuid.UUID, action_type: str,
                   reviewer: str, *, task_id: uuid.UUID | None = None) -> uuid.UUID:
    with SessionLocal() as db:
        approval = ApprovalRequest(
            brand_id=brand_id,
            task_id=task_id,
            action_type=action_type,
            target_ref={},
            payload={},
            reason=f"{PREFIX} approval",
            status="approved",
            reviewer=reviewer,
            reviewed_at=datetime.now(timezone.utc),
        )
        db.add(approval)
        db.commit()
        approval_id = approval.id
    env["approvals"].append(approval_id)
    return approval_id


def _make_cross_brand_knowledge(env: dict, chunk_brand_id: uuid.UUID,
                                doc_brand_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        doc = KnowledgeDocument(
            brand_id=doc_brand_id,
            title=f"{PREFIX} cross brand doc",
            doc_type="manual",
            source_uri=f"{PREFIX}://cross-brand",
            source_type="upload",
            content_hash=uuid.uuid4().hex,
            status="ready",
            meta={},
        )
        db.add(doc)
        db.flush()
        chunk = KnowledgeChunk(
            document_id=doc.id,
            brand_id=chunk_brand_id,
            chunk_index=0,
            content=f"{PREFIX} cross brand chunk",
            chunk_hash=uuid.uuid4().hex,
            embedding=[0.0] * settings.embedding_dim,
            meta={},
        )
        db.add(chunk)
        db.commit()
        env["docs"].append(doc.id)
        env["chunks"].append(chunk.id)


def _make_retest(env: dict, brand_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        retest = GrowthRetest(
            brand_id=brand_id,
            retest_type="custom",
            trigger="manual",
            before_data={},
            after_data={},
            delta={},
            test_conditions={},
            status="pending",
        )
        db.add(retest)
        db.commit()
        retest_id = retest.id
    env["retests"].append(retest_id)
    return retest_id


# --------------------------------------------------------------------------- #
# 副作用快照
# --------------------------------------------------------------------------- #
SIDE_EFFECT_MODELS = (
    WebsiteAudit, AITestRun, SourceCheck, ContentAsset, GrowthTask,
    AgentRun, TaskLog, ApprovalRequest, KnowledgeDocument,
)


def _snapshot() -> tuple[int, ...]:
    with SessionLocal() as db:
        return tuple(
            int(db.scalar(select(func.count()).select_from(model)) or 0)
            for model in SIDE_EFFECT_MODELS
        )


def _assert_no_side_effects(before: tuple[int, ...], *, spies: ExternalSpies | None = None,
                            queue_sink: QueueSink | None = None) -> None:
    assert _snapshot() == before, "拒绝路径产生了业务数据库写入"
    if spies is not None:
        assert spies.calls == [], f"拒绝路径触发外部调用: {spies.calls}"
    if queue_sink is not None:
        assert queue_sink.jobs == [], f"拒绝路径新增队列任务: {queue_sink.jobs}"


def _deny_result(result: dict, *, keyword: str | None = None) -> None:
    assert result["ok"] is False, result
    assert result["data"] is None, result
    assert result["error"], result
    if keyword:
        assert keyword in result["error"], result


def _audit_records(caplog) -> list[logging.LogRecord]:
    return [
        record for record in caplog.records
        if record.name == AUDIT_LOGGER and getattr(record, "tool", None)
    ]


# --------------------------------------------------------------------------- #
# 00：17 个工具策略与统一入口完整性
# --------------------------------------------------------------------------- #
def test_00_all_17_tools_have_policy_and_guarded_impl():
    assert len(tools_module.IMPL) == 17
    assert set(tools_module.IMPL) == set(TOOL_PERMISSIONS) == set(TOOL_POLICIES)
    for name, policy in TOOL_POLICIES.items():
        assert policy.required_permission, name
        assert policy.brand_source, name
        assert policy.side_effect is not None, name
        assert policy.requires_approval is not None, name
        assert policy.allowed_execution_sources, name


# --------------------------------------------------------------------------- #
# 01-07：JWT 用户身份、品牌与权限
# --------------------------------------------------------------------------- #
def test_01_authorized_jwt_user_brand_scan_allowed(env, spies, queue_sink, caplog):
    org_id = _make_org(env, "org-allowed")
    brand_id = _make_brand(env, org_id, "brand-allowed")
    owner = _make_user(env, "owner", org_id, org_role="org_admin")
    ctx = _http_ctx(owner, org_id, request_id="req-p1e10r1-01")

    before = _snapshot()
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)

    assert result["ok"] is True, result
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    records = _audit_records(caplog)
    assert any(
        record.__dict__.get("tool") == "brand_scan"
        and record.__dict__.get("allowed") is True
        and record.__dict__.get("actor_type") == "user"
        and record.__dict__.get("actor_id") == str(owner["user_id"])
        and record.__dict__.get("auth_type") == "jwt"
        and record.__dict__.get("brand_id") == str(brand_id)
        and record.__dict__.get("permission") == TOOL_PERMISSIONS["brand_scan"]
        and record.__dict__.get("execution_source") == "http"
        and record.__dict__.get("request_id") == "req-p1e10r1-01"
        for record in records
    ), records


def test_02_same_org_unauthorized_brand_denied(env, spies, queue_sink, caplog):
    org_id = _make_org(env, "org-same")
    brand_owned = _make_brand(env, org_id, "brand-owned")
    brand_other = _make_brand(env, org_id, "brand-unowned")
    viewer = _make_user(env, "viewer-same", org_id, brand_roles={brand_owned: "brand_manager"})
    ctx = _http_ctx(viewer, org_id)

    before = _snapshot()
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    result = call_tool("brand_scan", {"brand_id": str(brand_other)}, execution_context=ctx)

    _deny_result(result, keyword="授权范围")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    assert any(
        record.__dict__.get("tool") == "brand_scan"
        and record.__dict__.get("allowed") is False
        and record.__dict__.get("brand_id") == str(brand_other)
        for record in _audit_records(caplog)
    )


def test_03_cross_org_brand_denied(env, spies, queue_sink):
    org_a = _make_org(env, "org-a")
    org_b = _make_org(env, "org-b")
    brand_b = _make_brand(env, org_b, "brand-b")
    owner_a = _make_user(env, "owner-a", org_a, org_role="org_admin")
    ctx = _http_ctx(owner_a, org_a)

    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_b)}, execution_context=ctx)

    _deny_result(result)
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_04_anonymous_cannot_create_execution_context(env):
    with pytest.raises(PermissionError, match="anonymous"):
        context_for_http(AuthContext())


def test_05_call_tool_without_execution_context_fails_closed(env, spies, queue_sink):
    org_id = _make_org(env, "org-no-ctx")
    brand_id = _make_brand(env, org_id, "brand-no-ctx")
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)})

    _deny_result(result, keyword="ToolExecutionContext")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_06_payload_brand_spoof_cannot_change_authorization_scope(env, spies, queue_sink):
    org_id = _make_org(env, "org-spoof")
    brand_allowed = _make_brand(env, org_id, "brand-spoof-allowed")
    brand_denied = _make_brand(env, org_id, "brand-spoof-denied")
    viewer = _make_user(env, "viewer-spoof", org_id,
                        brand_roles={brand_allowed: "brand_manager"})
    ctx = _http_ctx(viewer, org_id)
    before = _snapshot()

    payload = {
        "brand_id": str(brand_denied),
        "triggered_by": str(viewer["user_id"]),
    }
    result = call_tool("brand_scan", payload, execution_context=ctx)

    _deny_result(result)
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_07_missing_tool_permission_denied(env, spies, queue_sink):
    org_id = _make_org(env, "org-perm")
    brand_id = _make_brand(env, org_id, "brand-perm")
    allowed_permissions = [p for p in all_tool_permissions() if p != TOOL_PERMISSIONS["brand_init"]]
    ctx = make_tool_context(brand_ids=[brand_id], permission_codes=allowed_permissions)
    before = _snapshot()

    result = call_tool("brand_init", {"brand_id": str(brand_id)}, execution_context=ctx)

    _deny_result(result, keyword="权限码")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


# --------------------------------------------------------------------------- #
# 08-11：API Key 排队任务、Worker 委托链与任务完整性
# --------------------------------------------------------------------------- #
def _api_key_ctx(key_id: uuid.UUID, org_id: uuid.UUID) -> AuthContext:
    return AuthContext(auth_type="api_key", api_key_id=str(key_id), org_id=str(org_id))


def test_08_revoked_api_key_queued_task_denied(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-key-revoked")
    brand_id = _make_brand(env, org_id, "brand-key-revoked")
    owner = _make_user(env, "owner-key-revoked", org_id, org_role="org_admin")
    key_id = _api_key(env, org_id, owner["user_id"], brand_id)
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    params = queue_module._build_job_params(
        str(run_id), brand_id, _api_key_ctx(key_id, org_id),
        source="api_key", entity_label="test",
    )
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = params["job_id"]
        run.results = results
        db.commit()
    with SessionLocal() as db:
        revoke_api_key(db, key_id)
    before = _snapshot()

    result = asyncio.run(queue_module.run_growth_agent({}, params))

    assert result["status"] == "rejected", result
    assert "revoked" in result["reason"] or "撤销" in result["reason"], result
    assert agent_spy == [], "撤销后的 API Key 任务仍触发了 orchestrator"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_09_expired_api_key_queued_task_denied(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-key-expired")
    brand_id = _make_brand(env, org_id, "brand-key-expired")
    owner = _make_user(env, "owner-key-expired", org_id, org_role="org_admin")
    key_id = _api_key(env, org_id, owner["user_id"], brand_id)
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    params = queue_module._build_job_params(
        str(run_id), brand_id, _api_key_ctx(key_id, org_id),
        source="api_key", entity_label="test",
    )
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = params["job_id"]
        run.results = results
        db.commit()
    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    before = _snapshot()

    result = asyncio.run(queue_module.run_growth_agent({}, params))

    assert result["status"] == "rejected", result
    assert "已过期" in result["reason"], result
    assert agent_spy == [], "过期的 API Key 任务仍触发了 orchestrator"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_10_legal_worker_delegation_preserves_identity_chain(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-worker-ok")
    brand_id = _make_brand(env, org_id, "brand-worker-ok")
    owner = _make_user(env, "owner-worker-ok", org_id, org_role="org_admin")
    ctx_auth = AuthContext(auth_type="jwt", user_id=str(owner["user_id"]), org_id=str(org_id))
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    params = queue_module._build_job_params(
        str(run_id), brand_id, ctx_auth, source="user", entity_label="test",
    )
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = params["job_id"]
        run.results = results
        db.commit()
    before = _snapshot()

    result = asyncio.run(queue_module.run_growth_agent({}, params))

    assert result["status"] == "ok", result
    assert len(agent_spy) == 1
    passed_run_id, passed_context = agent_spy[0]
    assert passed_run_id == str(run_id)
    assert trust_level(passed_context) == "production"
    assert passed_context.actor_type == "delegated"
    assert passed_context.actor_id == str(owner["user_id"])
    assert passed_context.auth_type == "jwt"
    assert passed_context.execution_source == "worker_user"
    assert passed_context.delegated_by == f"jwt:{owner['user_id']}"
    assert passed_context.originating_run_id == run_id
    assert passed_context.job_id == params["job_id"]
    assert passed_context.fencing_token != params["job_id"]

    with SessionLocal() as db:
        claimed_run = db.get(AgentRun, run_id)
    claimed_token = (claimed_run.results or {}).get("fencing_token")
    assert claimed_token and passed_context.fencing_token == claimed_token
    assert claimed_run.results.get("claimed_job_id") == params["job_id"]

    replay_result = asyncio.run(queue_module.run_growth_agent({}, params))
    assert replay_result.get("status") == "rejected", replay_result
    assert "fencing" in replay_result.get("reason", ""), replay_result
    assert len(agent_spy) == 1, "重放任务不得再次进入可信 Agent"

    decision = authorize_tool("brand_scan", {"brand_id": str(brand_id)}, passed_context)
    assert decision.allowed is True, decision
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_11_tampered_job_params_or_signature_rejected(env, spies, agent_spy):
    org_id = _make_org(env, "org-tamper")
    brand_id = _make_brand(env, org_id, "brand-tamper")
    owner = _make_user(env, "owner-tamper", org_id, org_role="org_admin")
    other = _make_user(env, "other-tamper", org_id, org_role="org_admin")
    ctx_auth = AuthContext(auth_type="jwt", user_id=str(owner["user_id"]), org_id=str(org_id))
    params = queue_module._build_job_params(
        str(uuid.uuid4()), brand_id, ctx_auth, source="user", entity_label="test",
    )
    before = _snapshot()

    tampered_actor = dict(params)
    tampered_actor["user_id"] = str(other["user_id"])
    with pytest.raises(PermissionError, match="签名"):
        queue_module._validate_job_params(tampered_actor, "run_growth_agent")

    tampered_signature = dict(params)
    tampered_signature["signature"] = "0" * 64
    with pytest.raises(PermissionError, match="签名"):
        queue_module._validate_job_params(tampered_signature, "run_growth_agent")

    assert agent_spy == []
    _assert_no_side_effects(before, spies=spies)


# --------------------------------------------------------------------------- #
# 12-14：运行期撤权、system 默认拒绝、直接实现调用拦截
# --------------------------------------------------------------------------- #
def test_12_disabled_user_or_revoked_brand_role_denied_on_next_call(env, spies, queue_sink):
    org_id = _make_org(env, "org-runtime-revoke")
    brand_id = _make_brand(env, org_id, "brand-runtime-revoke")
    viewer = _make_user(env, "viewer-runtime", org_id,
                        brand_roles={brand_id: "brand_manager"})
    ctx = _http_ctx(viewer, org_id)
    before = _snapshot()

    assert call_tool("brand_scan", {"brand_id": str(brand_id)},
                     execution_context=ctx)["ok"] is True

    with SessionLocal() as db:
        perm = db.get(UserBrandPermission, viewer["brand_permission_ids"][0])
        db.delete(perm)
        db.commit()
    _deny_result(call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx))

    with SessionLocal() as db:
        user = db.get(User, viewer["user_id"])
        user.status = "disabled"
        db.commit()
    _deny_result(call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx))

    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_13_system_identity_denied(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-system")
    brand_id = _make_brand(env, org_id, "brand-system")
    before = _snapshot()

    ctx = context_for_system()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)
    _deny_result(result, keyword="system")

    params = queue_module._build_job_params(
        str(uuid.uuid4()), brand_id, None, source="system", entity_label="test",
    )
    worker_result = asyncio.run(queue_module.run_growth_agent({}, params))
    assert worker_result["status"] == "rejected", worker_result
    assert worker_result["reason"] == "system_agent_tool_execution_denied"
    assert agent_spy == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_14_direct_t_impl_or_impl_calls_cannot_bypass_gate(env, spies, queue_sink):
    org_id = _make_org(env, "org-direct")
    brand_id = _make_brand(env, org_id, "brand-direct")
    before = _snapshot()

    direct_t = tools_module.t_brand_scan({"brand_id": str(brand_id)})
    direct_impl = tools_module.IMPL["brand_scan"]({"brand_id": str(brand_id)})

    _deny_result(direct_t, keyword="绕过")
    _deny_result(direct_impl, keyword="绕过")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


# --------------------------------------------------------------------------- #
# 15-18：审批、资源品牌、payload 注入与审计
# --------------------------------------------------------------------------- #
def test_15_approval_reviewer_mismatch_denied_and_approved_flag_forgery_blocked(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-approval")
    brand_id = _make_brand(env, org_id, "brand-approval")
    owner = _make_user(env, "owner-approval", org_id, org_role="org_admin")
    task_id = _make_task(env, brand_id, action="custom")
    _make_approval(env, brand_id, "custom", reviewer="someone-else", task_id=task_id)
    ctx = _http_ctx(owner, org_id)
    before = _snapshot()

    result = call_tool(
        "task_execute",
        {"brand_id": str(brand_id), "task_id": str(task_id), "approved": True},
        execution_context=ctx,
    )
    _deny_result(result, keyword="审批")

    # 执行器对授权拒绝采用历史 blocked 语义：不进入 running、不调用工具。
    denied = execute_task(str(task_id), approved=True, execution_context=ctx)
    assert denied["status"] == "blocked", denied

    with SessionLocal() as db:
        task = db.get(GrowthTask, task_id)
        assert task.status == "blocked", "审批失败时任务不得进入 running/执行"

    # blocked 路径唯一允许的写入是拒绝审计日志（TaskLog），其余业务表必须零新增。
    after_denied = _snapshot()
    log_index = SIDE_EFFECT_MODELS.index(TaskLog)
    assert after_denied[log_index] == before[log_index] + 1, (before, after_denied)
    assert (after_denied[:log_index] + after_denied[log_index + 1:]
            == before[:log_index] + before[log_index + 1:]), (before, after_denied)
    _assert_no_side_effects(after_denied, spies=spies, queue_sink=queue_sink)


def test_16_content_resource_real_brand_mismatch_denied(env, spies, queue_sink):
    org_id = _make_org(env, "org-content")
    brand_target = _make_brand(env, org_id, "brand-content-target")
    brand_other = _make_brand(env, org_id, "brand-content-other")
    topic_other = _make_topic(env, brand_other)
    asset_other = _make_asset(env, brand_other, topic_other)
    ctx = make_tool_context(brand_ids=[brand_target, brand_other])
    before = _snapshot()

    gen = call_tool(
        "content_generate",
        {"brand_id": str(brand_target), "topic_id": str(topic_other)},
        execution_context=ctx,
    )
    validate = call_tool(
        "content_validate",
        {"brand_id": str(brand_target), "asset_id": str(asset_other)},
        execution_context=ctx,
    )

    _deny_result(gen, keyword="品牌")
    _deny_result(validate, keyword="品牌")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_17_payload_identity_injection_and_context_mutation_cannot_escalate(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-injection")
    brand_allowed = _make_brand(env, org_id, "brand-injection-allowed")
    brand_denied = _make_brand(env, org_id, "brand-injection-denied")
    viewer = _make_user(env, "viewer-injection", org_id,
                        brand_roles={brand_allowed: "brand_manager"})
    ctx = _http_ctx(viewer, org_id)
    before = _snapshot()

    injected = {
        "brand_id": str(brand_allowed),
        "auth_context": {"auth_type": "jwt", "user_id": str(viewer["user_id"])},
        "allowed_brand_ids": [str(brand_denied)],
        "permission_codes": ["*"],
        "is_super_admin": True,
        "execution_context": "forged",
    }
    _deny_result(call_tool("brand_scan", injected, execution_context=ctx), keyword="payload")

    forged_ctx = replace(ctx, allowed_brand_ids=frozenset({brand_denied}))
    _deny_result(call_tool("brand_scan", {"brand_id": str(brand_denied)},
                           execution_context=forged_ctx))

    with pytest.raises(FrozenInstanceError):
        ctx.allowed_brand_ids = frozenset({brand_denied})  # type: ignore[misc]

    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_18_audit_log_records_allowed_and_denied_operations(env, spies, queue_sink, caplog):
    org_id = _make_org(env, "org-audit")
    brand_id = _make_brand(env, org_id, "brand-audit")
    owner = _make_user(env, "owner-audit", org_id, org_role="org_admin")
    viewer = _make_user(env, "viewer-audit", org_id, org_role="viewer")
    job_id = "audit-fence-001"
    run_id = _make_agent_run(env, brand_id, job_id)
    proof = _issue_worker_claim_proof(
        run_id, job_id, subject_type="jwt", subject_id=owner["user_id"], source="user"
    )
    allowed_ctx = bind_execution_source(
        context_for_worker(proof),
        execution_source="orchestrator",
    )
    denied_ctx = _http_ctx(viewer, org_id)
    before = _snapshot()

    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    allowed = call_tool("brand_scan", {"brand_id": str(brand_id)},
                        execution_context=allowed_ctx)
    denied = call_tool("brand_init", {"brand_id": str(brand_id)},
                       execution_context=denied_ctx)

    assert allowed["ok"] is True
    _deny_result(denied)
    records = _audit_records(caplog)
    assert any(
        record.__dict__.get("allowed") is True
        and record.__dict__.get("actor_id") == str(owner["user_id"])
        and record.__dict__.get("brand_id") == str(brand_id)
        and record.__dict__.get("permission") == TOOL_PERMISSIONS["brand_scan"]
        and record.__dict__.get("originating_run_id")
        and record.__dict__.get("fencing_token") == proof.claim_token
        and record.__dict__.get("execution_source") == "orchestrator"
        for record in records
    ), records
    assert any(
        record.__dict__.get("allowed") is False
        and record.__dict__.get("actor_id") == str(viewer["user_id"])
        and record.__dict__.get("brand_id") == str(brand_id)
        and record.__dict__.get("permission") == TOOL_PERMISSIONS["brand_init"]
        and record.__dict__.get("execution_source") == "http"
        for record in records
    ), records
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


# --------------------------------------------------------------------------- #
# 19-22：高风险工具专项补充
# --------------------------------------------------------------------------- #
def test_19_authority_scan_requires_real_approval_before_external_call(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-authority")
    brand_id = _make_brand(env, org_id, "brand-authority")
    owner = _make_user(env, "owner-authority", org_id, org_role="org_admin")
    source_id = _make_authority_source(env, brand_id)
    ctx = _http_ctx(owner, org_id)
    payload = {"brand_id": str(brand_id), "source_id": str(source_id)}
    before = _snapshot()

    denied = call_tool("authority_scan", payload, execution_context=ctx)
    _deny_result(denied, keyword="审批")
    assert spies.calls == []
    assert _snapshot() == before, "拒绝路径产生业务数据库写入"

    _make_approval(env, brand_id, "authority_scan", reviewer=str(owner["user_id"]))
    # 审批由测试自身写入，重新取快照后再验证授权通过路径不产生额外副作用。
    before = _snapshot()
    allowed = call_tool("authority_scan", payload, execution_context=ctx)
    assert allowed["ok"] is True, allowed
    assert ("authority_http", str(source_id)) in spies.calls
    _assert_no_side_effects(before, spies=None, queue_sink=queue_sink)


def test_20_website_audit_and_ai_test_run_denied_before_write_or_external_call(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-external")
    brand_id = _make_brand(env, org_id, "brand-external")
    ctx = make_tool_context(
        brand_ids=[brand_id],
        permission_codes=["brand.view", "brand.edit", "growth.run"],
    )
    before = _snapshot()

    audit = call_tool(
        "website_audit",
        {"brand_id": str(brand_id), "target_url": "https://example.test", "max_depth": 1},
        execution_context=ctx,
    )
    ai_test = call_tool(
        "ai_test_run",
        {"brand_id": str(brand_id), "platform_id": str(uuid.uuid4())},
        execution_context=ctx,
    )

    _deny_result(audit, keyword="权限码")
    _deny_result(ai_test, keyword="权限码")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_21_growth_retest_resolves_brand_from_resource(env, spies, queue_sink, caplog):
    org_id = _make_org(env, "org-retest")
    brand_target = _make_brand(env, org_id, "brand-retest-target")
    brand_resource = _make_brand(env, org_id, "brand-retest-resource")
    retest_id = _make_retest(env, brand_resource)
    restricted_ctx = make_tool_context(brand_ids=[brand_target])
    both_ctx = make_tool_context(brand_ids=[brand_target, brand_resource])
    before = _snapshot()

    denied = call_tool(
        "growth_retest",
        {"brand_id": str(brand_target), "retest_id": str(retest_id)},
        execution_context=restricted_ctx,
    )
    _deny_result(denied)

    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    allowed = call_tool(
        "growth_retest",
        {"brand_id": str(brand_target), "retest_id": str(retest_id)},
        execution_context=both_ctx,
    )
    assert allowed["ok"] is True, allowed
    assert any(
        record.__dict__.get("tool") == "growth_retest"
        and record.__dict__.get("allowed") is True
        and record.__dict__.get("brand_id") == str(brand_resource)
        for record in _audit_records(caplog)
    ), _audit_records(caplog)
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_22_knowledge_cross_brand_chunk_denied_before_embedding(env, spies, queue_sink):
    org_id = _make_org(env, "org-knowledge")
    brand_target = _make_brand(env, org_id, "brand-knowledge-target")
    brand_doc = _make_brand(env, org_id, "brand-knowledge-doc")
    _make_cross_brand_knowledge(env, brand_target, brand_doc)
    ctx = make_tool_context(brand_ids=[brand_target, brand_doc])
    before = _snapshot()

    result = call_tool(
        "knowledge_search",
        {"brand_id": str(brand_target), "query": "p1e10r1", "top_k": 5},
        execution_context=ctx,
    )

    _deny_result(result, keyword="品牌")
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_23_api_key_permission_revocation_takes_effect_on_next_tool_call(
    env, spies, queue_sink
):
    org_id = _make_org(env, "org-key-perm-change")
    brand_id = _make_brand(env, org_id, "brand-key-perm-change")
    owner = _make_user(env, "owner-key-perm-change", org_id, org_role="org_admin")
    key_id = _api_key(env, org_id, owner["user_id"], brand_id)
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    proof = _issue_worker_claim_proof(
        run_id, "pending-binding", subject_type="api_key",
        subject_id=key_id, source="api_key"
    )
    ctx = context_for_worker(proof)
    before = _snapshot()

    assert authorize_tool("brand_scan", {"brand_id": str(brand_id)}, ctx).allowed is True

    with SessionLocal() as db:
        record = db.get(ApiKey, key_id)
        record.role_code = "viewer"
        record.permission_codes = ["dashboard.view"]
        db.commit()

    decision = authorize_tool("brand_scan", {"brand_id": str(brand_id)}, ctx)
    assert decision.allowed is False, decision
    assert "权限码" in decision.reason, decision
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


# --------------------------------------------------------------------------- #
# P1-10E-R1-H1：可信构造器与派生权限加固
# --------------------------------------------------------------------------- #
def _impl_spy(monkeypatch, name: str = "brand_scan") -> list[dict]:
    """替换 IMPL 以证明拒绝路径没有真正执行工具实现。"""
    calls: list[dict] = []

    def _spy(payload: dict, *, execution_context=None) -> dict:
        calls.append(payload)
        return {"ok": True, "data": {"spy": name}, "error": None}

    monkeypatch.setitem(tools_module.IMPL, name, _spy)
    return calls


def _direct_context(brand_id: uuid.UUID, **overrides) -> ToolExecutionContext:
    """直接实例化：不经过任何服务端工厂，也不提供信任标记/签发令牌。"""
    now = datetime.now(timezone.utc)
    fields = dict(
        actor_type="user",
        actor_id=str(uuid.uuid4()),
        auth_type="jwt",
        api_key_id=None,
        org_id=None,
        allowed_brand_ids=frozenset({brand_id}),
        permission_codes=all_tool_permissions(),
        execution_source="http",
        authorization_timestamp=now,
        expires_at=now + timedelta(minutes=5),
    )
    fields.update(overrides)
    return ToolExecutionContext(**fields)


def test_h1_01_direct_instantiation_has_no_trust(env):
    org_id = _make_org(env, "org-h1-direct")
    brand_id = _make_brand(env, org_id, "brand-h1-direct")

    ctx = _direct_context(brand_id)

    assert trust_level(ctx) is None, "直接实例化不得获得生产信任"
    assert ctx.is_valid_at() is True


def test_h1_02_direct_instantiation_call_tool_denied(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h1-direct-call")
    brand_id = _make_brand(env, org_id, "brand-h1-direct-call")
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool(
        "brand_scan", {"brand_id": str(brand_id)}, execution_context=_direct_context(brand_id)
    )

    _deny_result(result, keyword="可信工厂")
    assert impl_calls == [], "拒绝路径不得执行 IMPL"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_03_missing_trust_marker_denied(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h1-marker")
    brand_id = _make_brand(env, org_id, "brand-h1-marker")
    ctx = make_tool_context(brand_ids=[brand_id])
    stripped = replace(ctx, _trust=None)
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=stripped)

    assert trust_level(stripped) is None
    _deny_result(result, keyword="可信工厂")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_04_forged_production_marker_cannot_bypass_factory(
    env, spies, queue_sink, monkeypatch
):
    org_id = _make_org(env, "org-h1-forge")
    brand_id = _make_brand(env, org_id, "brand-h1-forge")
    ctx = make_tool_context(brand_ids=[brand_id])
    forged = replace(ctx, _trust=object(), _issuer=object())
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=forged)

    assert trust_level(forged) is None
    _deny_result(result, keyword="可信工厂")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    assert not hasattr(tool_context_module, "PRODUCTION_TRUST"), (
        "生产信任标记不得作为公开构造参数暴露"
    )


def test_h1_05_test_trust_rejected_for_production_source(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h1-test-source")
    brand_id = _make_brand(env, org_id, "brand-h1-test-source")
    ctx = make_tool_context(brand_ids=[brand_id])
    escalated = replace(ctx, execution_source="http")
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=escalated)

    assert trust_level(escalated) == "test"
    _deny_result(result, keyword="测试信任标记")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


@pytest.mark.parametrize(
    "field_name, value",
    [
        ("actor_id", "p1e10r1-forged-actor"),
        ("allowed_brand_ids", frozenset({uuid.UUID(int=0)})),
        ("permission_codes", frozenset({"dashboard.view"})),
    ],
)
def test_h1_06_08_derive_cannot_change_identity_fields(env, field_name, value):
    org_id = _make_org(env, "org-h1-derive-identity")
    brand_id = _make_brand(env, org_id, "brand-h1-derive-identity")
    base = make_tool_context(brand_ids=[brand_id])

    with pytest.raises(PermissionError):
        derive_context(base, **{field_name: value})

    assert trust_level(base) == "test"
    assert base.actor_id == "p1-10e-r1-test"
    assert base.allowed_brand_ids == frozenset({brand_id})


def test_h1_09_derive_cannot_extend_expiry(env):
    org_id = _make_org(env, "org-h1-derive-expiry")
    brand_id = _make_brand(env, org_id, "brand-h1-derive-expiry")
    base = make_tool_context(brand_ids=[brand_id])

    with pytest.raises(PermissionError):
        derive_context(base, expires_at=base.expires_at + timedelta(hours=4))
    with pytest.raises(PermissionError):
        derive_context(base, authorization_timestamp=datetime.now(timezone.utc))


def test_h1_10_derive_cannot_change_execution_source(env):
    org_id = _make_org(env, "org-h1-derive-source")
    brand_id = _make_brand(env, org_id, "brand-h1-derive-source")
    base = make_tool_context(brand_ids=[brand_id])

    with pytest.raises(PermissionError):
        derive_context(base, execution_source="http")


def test_h1_11_derive_cannot_replace_fencing_token(env):
    org_id = _make_org(env, "org-h1-derive-fencing")
    brand_id = _make_brand(env, org_id, "brand-h1-derive-fencing")
    base = make_tool_context(brand_ids=[brand_id])

    with pytest.raises(PermissionError):
        derive_context(base, fencing_token="forged-token")
    with pytest.raises(PermissionError):
        derive_context(base, _trust=object())


def test_h1_12_legal_run_binding_still_works(env):
    org_id = _make_org(env, "org-h1-legal-binding")
    brand_id = _make_brand(env, org_id, "brand-h1-legal-binding")
    owner = _make_user(env, "owner-h1-legal-binding", org_id, org_role="org_admin")
    http_ctx = _http_ctx(owner, org_id)
    run_id = _make_agent_run(env, brand_id, "h1-legal-binding")

    derived = derive_context(http_ctx, originating_run_id=run_id, request_id="req-h1")

    assert derived.originating_run_id == run_id
    assert derived.request_id == "req-h1"
    assert derived.actor_id == http_ctx.actor_id
    assert derived.permission_codes == http_ctx.permission_codes
    assert derived.expires_at == http_ctx.expires_at
    assert trust_level(derived) == "production"

    bound = bind_execution_source(http_ctx, execution_source="orchestrator",
                                  originating_run_id=run_id)
    assert bound.execution_source == "orchestrator"
    assert bound.originating_run_id == run_id
    assert bound.expires_at == http_ctx.expires_at
    assert trust_level(bound) == "production"

    with pytest.raises(PermissionError):
        bind_execution_source(http_ctx, execution_source="worker_api_key")
    with pytest.raises(PermissionError):
        bind_execution_source(make_tool_context(brand_ids=[brand_id]),
                              execution_source="orchestrator")


def test_h1_13_http_factory_still_creates_valid_context(env, spies, queue_sink):
    org_id = _make_org(env, "org-h1-http")
    brand_id = _make_brand(env, org_id, "brand-h1-http")
    owner = _make_user(env, "owner-h1-http", org_id, org_role="org_admin")
    ctx = _http_ctx(owner, org_id, request_id="req-h1-http")

    assert trust_level(ctx) == "production"
    assert ctx.execution_source == "http"
    assert ctx.request_id == "req-h1-http"
    assert ctx.is_valid_at() is True

    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)
    assert result["ok"] is True, result
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_14_worker_factory_still_creates_valid_context(env, spies, queue_sink):
    org_id = _make_org(env, "org-h1-worker")
    brand_id = _make_brand(env, org_id, "brand-h1-worker")
    owner = _make_user(env, "owner-h1-worker", org_id, org_role="org_admin")
    key_id = _api_key(env, org_id, owner["user_id"], brand_id)
    run_id = _make_agent_run(env, brand_id, "h1-worker-binding")
    proof = _issue_worker_claim_proof(
        run_id, "h1-worker-binding", subject_type="api_key",
        subject_id=key_id, source="api_key"
    )
    ctx = context_for_worker(proof)

    assert trust_level(ctx) == "production"
    assert ctx.execution_source == "worker_api_key"
    assert ctx.originating_run_id == run_id
    assert ctx.fencing_token == proof.claim_token
    assert ctx.fencing_token != "h1-worker-binding"

    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)
    assert result["ok"] is True, result
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_15_expired_context_still_fail_closed(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h1-expired")
    brand_id = _make_brand(env, org_id, "brand-h1-expired")
    owner = _make_user(env, "owner-h1-expired", org_id, org_role="org_admin")
    http_ctx = _http_ctx(owner, org_id)
    expired = replace(http_ctx, expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=expired)

    assert trust_level(expired) == "production"
    _deny_result(result, keyword="过期")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h1_16_direct_impl_and_t_star_calls_still_blocked(env):
    org_id = _make_org(env, "org-h1-bypass")
    brand_id = _make_brand(env, org_id, "brand-h1-bypass")
    payload = {"brand_id": str(brand_id)}

    direct = tools_module.IMPL["brand_scan"](
        payload, execution_context=make_tool_context(brand_ids=[brand_id]))
    assert direct["ok"] is False, direct
    assert "绕过" in direct["error"], direct

    t_star = tools_module.t_brand_scan(payload)
    assert t_star["ok"] is False, t_star
    assert "绕过" in t_star["error"], t_star

    no_context = tools_module.IMPL["brand_scan"](payload)
    assert no_context["ok"] is False, no_context
    assert "绕过" in no_context["error"], no_context


# --------------------------------------------------------------------------- #
# P1-10E-R1-H2：封闭 with_run_binding 对 fencing token 的绕过路径
# --------------------------------------------------------------------------- #
def _worker_bound_ctx(user: dict, run_id: uuid.UUID, job_id: str) -> ToolExecutionContext:
    """生产 Worker 工厂上下文：fencing token 只能来自真实领取后的证明。"""
    proof = _issue_worker_claim_proof(
        run_id, job_id, subject_type="jwt", subject_id=user["user_id"], source="user"
    )
    return context_for_worker(proof)


def test_h2_01_http_context_cannot_set_fencing_token(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-http-fence")
    brand_id = _make_brand(env, org_id, "brand-h2-http-fence")
    owner = _make_user(env, "owner-h2-http-fence", org_id, org_role="org_admin")
    http_ctx = _http_ctx(owner, org_id)
    impl_calls = _impl_spy(monkeypatch)

    assert not hasattr(ToolExecutionContext, "with_run_binding"), (
        "可以任意设置 fencing token 的公开方法必须删除"
    )
    assert http_ctx.fencing_token is None
    forged = replace(http_ctx, fencing_token="forged-fence")
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=forged)

    assert trust_level(forged) == "production"
    _deny_result(result, keyword="fencing token 缺少 run 绑定")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_02_worker_context_cannot_replace_fencing_token(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-replace-fence")
    brand_id = _make_brand(env, org_id, "brand-h2-replace-fence")
    owner = _make_user(env, "owner-h2-replace-fence", org_id, org_role="org_admin")
    job_id = "h2-claim-001"
    run_id = _make_agent_run(env, brand_id, job_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    impl_calls = _impl_spy(monkeypatch)

    with pytest.raises(PermissionError):
        derive_context(worker_ctx, fencing_token="rotated-by-caller")

    forged = replace(worker_ctx, fencing_token="forged-fence")
    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=forged)

    _deny_result(result, keyword="fencing token 与 AgentRun 绑定不一致")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_03_cannot_replace_bound_job_id(env):
    org_id = _make_org(env, "org-h2-job-id")
    brand_id = _make_brand(env, org_id, "brand-h2-job-id")
    owner = _make_user(env, "owner-h2-job-id", org_id, org_role="org_admin")
    job_id = "h2-claim-002"
    run_id = _make_agent_run(env, brand_id, job_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    http_ctx = _http_ctx(owner, org_id)

    with pytest.raises(PermissionError):
        derive_context(worker_ctx, job_id="replaced-job")
    with pytest.raises(PermissionError):
        derive_context(http_ctx, job_id="")

    first_bound = derive_context(http_ctx, job_id="first-job")
    assert first_bound.job_id == "first-job"
    assert first_bound.fencing_token is None
    assert trust_level(first_bound) == "production"


def test_h2_04_cannot_rebind_originating_run_id(env):
    org_id = _make_org(env, "org-h2-rebind-run")
    brand_id = _make_brand(env, org_id, "brand-h2-rebind-run")
    owner = _make_user(env, "owner-h2-rebind-run", org_id, org_role="org_admin")
    job_id = "h2-claim-003"
    run_a = _make_agent_run(env, brand_id, job_id)
    run_b = _make_agent_run(env, brand_id, "h2-claim-003b")
    worker_ctx = _worker_bound_ctx(owner, run_a, job_id)
    http_ctx = _http_ctx(owner, org_id)

    with pytest.raises(PermissionError):
        derive_context(worker_ctx, originating_run_id=run_b)
    with pytest.raises(PermissionError):
        bind_execution_source(worker_ctx, execution_source="orchestrator",
                              originating_run_id=run_b)

    bound = bind_execution_source(http_ctx, execution_source="orchestrator",
                                  originating_run_id=run_a)
    with pytest.raises(PermissionError):
        bind_execution_source(bound, execution_source="executor",
                              originating_run_id=run_b)


def test_h2_05_test_context_cannot_escalate_to_production(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-escalate")
    brand_id = _make_brand(env, org_id, "brand-h2-escalate")
    run_id = _make_agent_run(env, brand_id, "h2-claim-004")
    test_ctx = make_tool_context(brand_ids=[brand_id])
    impl_calls = _impl_spy(monkeypatch)

    with pytest.raises(PermissionError):
        bind_execution_source(test_ctx, execution_source="orchestrator",
                              originating_run_id=run_id)
    derived = derive_context(test_ctx, originating_run_id=run_id)
    assert trust_level(derived) == "test", "测试上下文不得通过派生升级为生产信任"

    escalated = replace(test_ctx, execution_source="worker_user")
    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=escalated)

    _deny_result(result, keyword="测试信任标记不能用于生产来源")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_06_no_leftover_with_run_binding_call_sites():
    app_dir = Path(__file__).resolve().parents[1] / "app"
    offenders = sorted(
        str(path.relative_to(app_dir))
        for path in app_dir.rglob("*.py")
        if "with_run_binding" in path.read_text(encoding="utf-8")
    )

    assert offenders == [], f"生产代码仍残留 with_run_binding 调用: {offenders}"
    assert not hasattr(ToolExecutionContext, "with_run_binding")


def test_h2_07_worker_factory_still_binds_fencing_token(
    env, spies, queue_sink, caplog, monkeypatch
):
    org_id = _make_org(env, "org-h2-worker-fence")
    brand_id = _make_brand(env, org_id, "brand-h2-worker-fence")
    owner = _make_user(env, "owner-h2-worker-fence", org_id, org_role="org_admin")
    job_id = "h2-claim-005"
    run_id = _make_agent_run(env, brand_id, job_id)

    # 旧接口：任意字符串直接换生产 Worker 上下文，必须已经不存在。
    with pytest.raises(TypeError):
        context_for_worker(
            "jwt", owner["user_id"], originating_run_id=run_id,
            fencing_token=job_id, job_id=job_id,
        )

    # 即使直接在生产上下文上塞回原始 job_id，没有领取证明也必须拒绝。
    http_ctx = _http_ctx(owner, org_id)
    forged = replace(http_ctx, originating_run_id=run_id, job_id=job_id,
                     fencing_token=job_id)
    impl_calls = _impl_spy(monkeypatch)
    forged_before = _snapshot()
    forged_result = call_tool("brand_scan", {"brand_id": str(brand_id)},
                              execution_context=forged)
    _deny_result(forged_result, keyword="Worker Claim 证明")
    assert impl_calls == []
    _assert_no_side_effects(forged_before, spies=spies, queue_sink=queue_sink)

    # 合法领取后，fencing token 才是轮换值，授权服务放行。
    proof = _issue_worker_claim_proof(
        run_id, job_id, subject_type="jwt", subject_id=owner["user_id"], source="user"
    )
    ctx = context_for_worker(proof)
    before = _snapshot()

    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)

    assert result["ok"] is True, result
    assert ctx.fencing_token == proof.claim_token
    assert ctx.fencing_token != job_id
    assert ctx.execution_source == "worker_user"
    records = _audit_records(caplog)
    assert any(
        record.__dict__.get("allowed") is True
        and record.__dict__.get("fencing_token") == proof.claim_token
        and record.__dict__.get("execution_source") == "worker_user"
        for record in records
    ), records
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_08_legal_worker_claim_path_unaffected(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-h2-claim")
    brand_id = _make_brand(env, org_id, "brand-h2-claim")
    owner = _make_user(env, "owner-h2-claim", org_id, org_role="org_admin")
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    ctx_auth = AuthContext(auth_type="jwt", user_id=str(owner["user_id"]), org_id=str(org_id))
    params = queue_module._build_job_params(
        str(run_id), brand_id, ctx_auth, source="user", entity_label="test",
    )
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = params["job_id"]
        run.results = results
        db.commit()

    result = asyncio.run(queue_module.run_growth_agent({}, params))

    assert result["status"] == "ok", result
    assert len(agent_spy) == 1
    passed_run_id, passed_context = agent_spy[0]
    assert passed_run_id == str(run_id)
    assert trust_level(passed_context) == "production"
    assert passed_context.job_id == params["job_id"]
    assert passed_context.fencing_token != params["job_id"], (
        "执行期 fencing token 必须是领取后轮换的新值"
    )
    with SessionLocal() as db:
        claimed = db.get(AgentRun, run_id)
    assert passed_context.fencing_token == claimed.results.get("fencing_token")

    before = _snapshot()
    tool_result = call_tool("brand_scan", {"brand_id": str(brand_id)},
                            execution_context=passed_context)
    assert tool_result["ok"] is True, tool_result
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_09_expired_worker_context_still_rejected(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-expired")
    brand_id = _make_brand(env, org_id, "brand-h2-expired")
    owner = _make_user(env, "owner-h2-expired", org_id, org_role="org_admin")
    job_id = "h2-claim-006"
    run_id = _make_agent_run(env, brand_id, job_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    expired = replace(worker_ctx, expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=expired)

    assert trust_level(expired) == "production"
    _deny_result(result, keyword="过期")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_10_direct_construction_and_forged_markers_still_rejected(env, spies, queue_sink,
                                                                    monkeypatch):
    org_id = _make_org(env, "org-h2-direct")
    brand_id = _make_brand(env, org_id, "brand-h2-direct")
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    direct = call_tool("brand_scan", {"brand_id": str(brand_id)},
                       execution_context=_direct_context(brand_id))
    _deny_result(direct, keyword="可信工厂")

    forged = replace(make_tool_context(brand_ids=[brand_id]), _trust=object(), _issuer=object())
    forged_result = call_tool("brand_scan", {"brand_id": str(brand_id)},
                              execution_context=forged)
    _deny_result(forged_result, keyword="可信工厂")

    t_star = tools_module.t_brand_scan({"brand_id": str(brand_id)})
    assert t_star["ok"] is False, t_star
    assert "绕过" in t_star["error"], t_star

    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_11_fencing_mismatch_rejected(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-mismatch")
    brand_id = _make_brand(env, org_id, "brand-h2-mismatch")
    owner = _make_user(env, "owner-h2-mismatch", org_id, org_role="org_admin")
    job_id = "h2-claim-007"
    run_id = _make_agent_run(env, brand_id, job_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = "h2-rotated-by-worker"
        run.results = results
        db.commit()
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=worker_ctx)

    _deny_result(result, keyword="fencing token 与 AgentRun 绑定不一致")
    assert impl_calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h2_12_all_fencing_rejections_have_no_side_effects(env, spies, queue_sink, monkeypatch):
    org_id = _make_org(env, "org-h2-matrix")
    brand_id = _make_brand(env, org_id, "brand-h2-matrix")
    owner = _make_user(env, "owner-h2-matrix", org_id, org_role="org_admin")
    job_id = "h2-claim-008"
    run_id = _make_agent_run(env, brand_id, job_id)
    http_ctx = _http_ctx(owner, org_id)
    worker_ctx = _worker_bound_ctx(owner, run_id, job_id)
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()

    payload = {"brand_id": str(brand_id)}
    cases = [
        (replace(http_ctx, fencing_token="forged"), "fencing token 缺少 run 绑定"),
        (replace(worker_ctx, fencing_token="forged"), "fencing token 与 AgentRun 绑定不一致"),
        (replace(make_tool_context(brand_ids=[brand_id]), execution_source="worker_api_key"),
         "测试信任标记不能用于生产来源"),
        (_direct_context(brand_id), "可信工厂"),
    ]
    for ctx, keyword in cases:
        _deny_result(call_tool("brand_scan", payload, execution_context=ctx), keyword=keyword)

    assert impl_calls == [], "拒绝路径不得执行 IMPL"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


# --------------------------------------------------------------------------- #
# P1-10E-R1-H3：Worker Claim Provenance 与 fencing token 可信签发
# --------------------------------------------------------------------------- #
def _h3_setup(env, name: str, *, source: str = "user", job_id: str | None = None) -> dict:
    org_id = _make_org(env, f"org-h3-{name}")
    brand_id = _make_brand(env, org_id, f"brand-h3-{name}")
    owner = _make_user(env, f"owner-h3-{name}", org_id, org_role="org_admin")
    key_id = None
    if source == "api_key":
        key_id = _api_key(env, org_id, owner["user_id"], brand_id)
    resolved_job = job_id or f"h3-{name}-job"
    run_id = _make_agent_run(env, brand_id, resolved_job)
    if source == "api_key":
        subject_type, subject_id, claim_source = "api_key", key_id, "api_key"
    else:
        subject_type, subject_id, claim_source = "jwt", owner["user_id"], "user"
    proof = _issue_worker_claim_proof(
        run_id, resolved_job, subject_type=subject_type,
        subject_id=subject_id, source=claim_source,
    )
    ctx = context_for_worker(proof)
    return {
        "org_id": org_id,
        "brand_id": brand_id,
        "owner": owner,
        "key_id": key_id,
        "job_id": resolved_job,
        "run_id": run_id,
        "proof": proof,
        "ctx": ctx,
        "subject_type": subject_type,
        "subject_id": subject_id,
        "claim_source": claim_source,
    }


def _h3_denied(ctx, brand_id, spies, queue_sink, monkeypatch, keyword: str):
    impl_calls = _impl_spy(monkeypatch)
    before = _snapshot()
    decision = authorize_tool("brand_scan", {"brand_id": str(brand_id)}, ctx)
    assert decision.allowed is False, decision
    result = call_tool("brand_scan", {"brand_id": str(brand_id)}, execution_context=ctx)
    _deny_result(result, keyword=keyword)
    assert impl_calls == [], "拒绝路径不得执行 IMPL"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    return result


def test_h3_01_raw_job_id_cannot_create_worker_authorization(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "raw-job")
    with pytest.raises(TypeError):
        context_for_worker(
            "jwt", data["owner"]["user_id"],
            originating_run_id=data["run_id"], fencing_token=data["job_id"],
            job_id=data["job_id"],
        )
    forged = replace(
        _http_ctx(data["owner"], data["org_id"]),
        originating_run_id=data["run_id"], job_id=data["job_id"],
        fencing_token=data["job_id"],
    )
    _h3_denied(forged, data["brand_id"], spies, queue_sink, monkeypatch,
               "Worker Claim 证明")


def test_h3_02_arbitrary_fencing_string_cannot_authorize(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "arbitrary-fence")
    forged = replace(data["ctx"], fencing_token="arbitrary-fencing-string")
    _h3_denied(forged, data["brand_id"], spies, queue_sink, monkeypatch,
               "fencing token 与 AgentRun 绑定不一致")


def test_h3_03_unclaimed_run_cannot_issue_proof(env):
    org_id = _make_org(env, "org-h3-unclaimed")
    brand_id = _make_brand(env, org_id, "brand-h3-unclaimed")
    owner = _make_user(env, "owner-h3-unclaimed", org_id, org_role="org_admin")
    run_id = _make_agent_run(env, brand_id, "h3-unclaimed-job")
    with pytest.raises(PermissionError):
        _issue_worker_claim_proof(
            run_id, "different-job", subject_type="jwt",
            subject_id=owner["user_id"], source="user",
        )
    with pytest.raises(PermissionError):
        worker_claim_module.new_worker_claim_receipt(
            run_id=run_id, job_id="h3-unclaimed-job",
            claim_token="h3-unclaimed-job", subject_type="jwt",
            subject_id=owner["user_id"], source="user",
            claimed_at=datetime.now(timezone.utc), _issuer=object(),
        )
    with pytest.raises(PermissionError):
        worker_claim_module.seal_worker_claim(object())


def test_h3_04_no_provenance_cannot_create_or_authorize(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "no-proof")
    with pytest.raises(PermissionError):
        context_for_worker(None)  # type: ignore[arg-type]
    no_proof = replace(data["ctx"], worker_claim=None)
    _h3_denied(no_proof, data["brand_id"], spies, queue_sink, monkeypatch,
               "Worker Claim 证明")


def test_h3_05_forged_proof_rejected(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "forged-proof")
    forged_proof = replace(data["proof"], signature="00" * 32)
    forged_ctx = replace(data["ctx"], worker_claim=forged_proof)
    _h3_denied(forged_ctx, data["brand_id"], spies, queue_sink, monkeypatch,
               "签名校验失败")


def test_h3_06_tampered_run_id_rejected(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "tamper-run")
    fake_run = uuid.uuid4()
    fake_proof = replace(data["proof"], run_id=fake_run)
    fake_ctx = replace(data["ctx"], worker_claim=fake_proof, originating_run_id=fake_run)
    _h3_denied(fake_ctx, data["brand_id"], spies, queue_sink, monkeypatch,
               "签名校验失败")


def test_h3_07_tampered_job_id_rejected(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "tamper-job")
    fake_job = "h3-tampered-job"
    fake_proof = replace(data["proof"], job_id=fake_job)
    fake_ctx = replace(data["ctx"], worker_claim=fake_proof, job_id=fake_job)
    _h3_denied(fake_ctx, data["brand_id"], spies, queue_sink, monkeypatch,
               "claim_token 不是领取后轮换值")


def test_h3_08_tampered_subject_id_rejected(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "tamper-subject")
    other = _make_user(env, "owner2-h3-tamper-subject", data["org_id"],
                       org_role="org_admin")
    fake_subject = str(other["user_id"])
    fake_proof = replace(data["proof"], subject_id=fake_subject)
    fake_ctx = replace(data["ctx"], worker_claim=fake_proof, actor_id=fake_subject)
    _h3_denied(fake_ctx, data["brand_id"], spies, queue_sink, monkeypatch,
               "签名校验失败")


def test_h3_09_tampered_claim_token_rejected(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "tamper-token")
    fake_token = f"{data['job_id']}:forged"
    fake_proof = replace(data["proof"], claim_token=fake_token)
    fake_ctx = replace(data["ctx"], worker_claim=fake_proof, fencing_token=fake_token)
    _h3_denied(fake_ctx, data["brand_id"], spies, queue_sink, monkeypatch,
               "签名校验失败")


def test_h3_10_expired_proof_rejected(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "expired-proof")
    expired_payload = replace(
        data["proof"], expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    expired_proof = worker_claim_module._replace_proof_for_signing(
        expired_payload,
        worker_claim_module._sign(expired_payload),
        worker_claim_module._SEALED,
    )
    expired_ctx = replace(data["ctx"], worker_claim=expired_proof)
    _h3_denied(expired_ctx, data["brand_id"], spies, queue_sink, monkeypatch,
               "证明已过期")


def test_h3_11_rotated_claim_old_proof_rejected(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "rotated")
    with SessionLocal() as db:
        run = db.get(AgentRun, data["run_id"])
        results = dict(run.results or {})
        results["fencing_token"] = "h3-rotated-new-token"
        results["claimed_job_id"] = data["job_id"]
        run.results = results
        flag_modified(run, "results")
        db.commit()
    _h3_denied(data["ctx"], data["brand_id"], spies, queue_sink, monkeypatch,
               "fencing token 与 AgentRun 绑定不一致")


def test_h3_12_finished_agent_run_rejected(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "finished-run")
    with SessionLocal() as db:
        run = db.get(AgentRun, data["run_id"])
        run.status = "done"
        db.commit()
    _h3_denied(data["ctx"], data["brand_id"], spies, queue_sink, monkeypatch,
               "AgentRun 已结束")


def test_h3_13_replaying_same_job_cannot_claim_twice(env):
    data = _h3_setup(env, "replay")
    with pytest.raises(PermissionError):
        _issue_worker_claim_proof(
            data["run_id"], data["job_id"], subject_type="jwt",
            subject_id=data["owner"]["user_id"], source="user",
        )


def test_h3_14_http_context_cannot_obtain_worker_claim(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "http-claim")
    http_ctx = _http_ctx(data["owner"], data["org_id"])
    assert http_ctx.worker_claim is None
    forged = replace(
        http_ctx, worker_claim=data["proof"],
        originating_run_id=data["run_id"], job_id=data["job_id"],
        fencing_token=data["proof"].claim_token,
    )
    _h3_denied(forged, data["brand_id"], spies, queue_sink, monkeypatch,
               "HTTP 上下文不得携带 Worker Claim 证明")


def test_h3_15_test_context_cannot_upgrade_to_worker(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "test-upgrade")
    test_ctx = make_tool_context(brand_ids=[data["brand_id"]])
    forged = replace(
        test_ctx, execution_source="worker_user", worker_claim=data["proof"],
        originating_run_id=data["run_id"], job_id=data["job_id"],
        fencing_token=data["proof"].claim_token,
    )
    _h3_denied(forged, data["brand_id"], spies, queue_sink, monkeypatch,
               "测试信任标记不能用于生产来源")


def test_h3_16_legal_claim_signs_proof_and_executes(env, spies, queue_sink, agent_spy):
    data = _h3_setup(env, "legal")
    assert isinstance(data["proof"], WorkerClaimProof)
    assert isinstance(data["proof"].signature, str) and data["proof"].signature
    assert data["proof"].claim_token.startswith(f"{data['job_id']}:")
    assert data["proof"].claim_token != data["job_id"]
    assert worker_claim_module.validate_worker_claim(data["proof"])["run_id"] == data["run_id"]
    before = _snapshot()
    result = call_tool("brand_scan", {"brand_id": str(data["brand_id"])},
                       execution_context=data["ctx"])
    assert result["ok"] is True, result
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)


def test_h3_17_revoked_api_key_worker_execution_rejected(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "revoked-key", source="api_key")
    with SessionLocal() as db:
        key = db.get(ApiKey, data["key_id"])
        key.status = "revoked"
        db.commit()
    _h3_denied(data["ctx"], data["brand_id"], spies, queue_sink, monkeypatch,
               "API Key 已失效")


def test_h3_18_claim_metadata_invalidation_prevents_impl(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "claim-invalid")
    with SessionLocal() as db:
        run = db.get(AgentRun, data["run_id"])
        results = dict(run.results or {})
        results["claimed_job_id"] = "different-job"
        run.results = results
        flag_modified(run, "results")
        db.commit()
    _h3_denied(data["ctx"], data["brand_id"], spies, queue_sink, monkeypatch,
               "claimed_job_id")


def test_h3_19_concurrent_claims_only_one_wins(env):
    org_id = _make_org(env, "org-h3-concurrent")
    brand_id = _make_brand(env, org_id, "brand-h3-concurrent")
    owner = _make_user(env, "owner-h3-concurrent", org_id, org_role="org_admin")
    job_id = "h3-concurrent-job"
    run_id = _make_agent_run(env, brand_id, job_id)
    barrier = threading.Barrier(2)

    def _claim():
        barrier.wait()
        try:
            return _issue_worker_claim_proof(
                run_id, job_id, subject_type="jwt",
                subject_id=owner["user_id"], source="user",
            )
        except PermissionError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: _claim(), range(2)))

    winners = [item for item in outcomes if isinstance(item, WorkerClaimProof)]
    losers = [item for item in outcomes if isinstance(item, str)]
    assert len(winners) == 1, outcomes
    assert len(losers) == 1, outcomes
    assert "fencing token" in losers[0], outcomes


def test_h3_20_duplicate_delivery_rejected_after_first_claim(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-h3-duplicate")
    brand_id = _make_brand(env, org_id, "brand-h3-duplicate")
    owner = _make_user(env, "owner-h3-duplicate", org_id, org_role="org_admin")
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    ctx_auth = AuthContext(auth_type="jwt", user_id=str(owner["user_id"]), org_id=str(org_id))
    params = queue_module._build_job_params(
        str(run_id), brand_id, ctx_auth, source="user", entity_label="h3-test",
    )
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        results = dict(run.results or {})
        results["fencing_token"] = params["job_id"]
        run.results = results
        db.commit()

    first = asyncio.run(queue_module.run_growth_agent({}, params))
    second = asyncio.run(queue_module.run_growth_agent({}, params))
    assert first["status"] == "ok", first
    assert second["status"] == "rejected", second
    assert "fencing token" in second["reason"], second
    assert len(agent_spy) == 1, "重复投递不得再次进入 orchestrator"


def test_h3_21_old_worker_denied_after_new_claim(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "new-claim")
    new_job = "h3-new-claim-job"
    with SessionLocal() as db:
        run = db.get(AgentRun, data["run_id"])
        results = dict(run.results or {})
        results["fencing_token"] = new_job
        run.results = results
        flag_modified(run, "results")
        db.commit()
    _issue_worker_claim_proof(
        data["run_id"], new_job, subject_type="jwt",
        subject_id=data["owner"]["user_id"], source="user",
    )
    _h3_denied(data["ctx"], data["brand_id"], spies, queue_sink, monkeypatch,
               "fencing token 与 AgentRun 绑定不一致")


def test_h3_22_authorization_revoked_during_worker_execution(
    env, spies, queue_sink, monkeypatch
):
    data = _h3_setup(env, "authz-revoke", source="api_key")
    with SessionLocal() as db:
        key = db.get(ApiKey, data["key_id"])
        key.role_code = "viewer"
        key.permission_codes = ["dashboard.view"]
        db.commit()
    _h3_denied(data["ctx"], data["brand_id"], spies, queue_sink, monkeypatch,
               "权限码")


def test_h3_23_api_key_revoked_during_worker_execution(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "key-revoke", source="api_key")
    with SessionLocal() as db:
        revoke_api_key(db, data["key_id"])
        db.commit()
    _h3_denied(data["ctx"], data["brand_id"], spies, queue_sink, monkeypatch,
               "API Key 已失效")


def test_h3_24_expired_queued_job_does_not_issue_claim(env, spies, queue_sink, agent_spy):
    org_id = _make_org(env, "org-h3-expired-queue")
    brand_id = _make_brand(env, org_id, "brand-h3-expired-queue")
    owner = _make_user(env, "owner-h3-expired-queue", org_id, org_role="org_admin")
    run_id = _make_agent_run(env, brand_id, "pending-binding")
    ctx_auth = AuthContext(auth_type="jwt", user_id=str(owner["user_id"]), org_id=str(org_id))
    params = queue_module._build_job_params(
        str(run_id), brand_id, ctx_auth, source="user", entity_label="h3-expired",
    )
    params["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    with pytest.raises(PermissionError, match="任务已过期"):
        queue_module._verify_job_signature(params, "run_growth_agent")
    assert agent_spy == []


# --------------------------------------------------------------------------- #
# P1-10E-R1-H4：Authorization-to-Execution TOCTOU / Invocation Lease
# --------------------------------------------------------------------------- #
def _run_results(run_id: uuid.UUID) -> dict:
    with SessionLocal() as db:
        run = db.get(AgentRun, run_id)
        assert run is not None
        return dict(run.results or {})


def _active_invocation(run_id: uuid.UUID) -> dict | None:
    return _run_results(run_id).get("active_invocation")


def _invocation_history(run_id: uuid.UUID) -> list[dict]:
    return list(_run_results(run_id).get("invocation_history") or [])


def _assert_no_valid_lease(run_id: uuid.UUID) -> None:
    active = _active_invocation(run_id)
    assert active is None or active.get("status") != "running", active
    assert not [item for item in _invocation_history(run_id)
                if item.get("status") == "running"], _invocation_history(run_id)


def _rotate_claim_for_run(env: dict, data: dict) -> dict:
    """模拟新 job 重新排队后由另一个 Worker 完成真实 claim 轮换。"""
    next_job = f"{data['job_id']}-rotated-{uuid.uuid4().hex[:8]}"
    # 模拟另一个 Worker 进程：先重置排队 token，再走真实领取函数。
    # H5：跨 Worker 提交通过可信 claim 轮换事务入口完成（只改 results 的 claim 字段）。
    def _set_queued_token(results: dict) -> None:
        results["fencing_token"] = next_job

    lease_module.rotate_claim_transaction(
        data["run_id"], _set_queued_token,
        _issuer=worker_claim_module._ISSUER_TOKEN,
    )
    proof = _issue_worker_claim_proof(
        data["run_id"], next_job,
        subject_type=data["subject_type"], subject_id=data["subject_id"],
        source=data["claim_source"],
    )
    return {
        "job_id": next_job,
        "proof": proof,
        "ctx": context_for_worker(proof),
    }


def _topic_count(brand_id: uuid.UUID) -> int:
    with SessionLocal() as db:
        return int(db.execute(
            select(func.count()).select_from(ContentTopic).where(ContentTopic.brand_id == brand_id)
        ).scalar_one())


def _install_commit_probe(monkeypatch, env: dict, brand_id: uuid.UUID, calls: list,
                          *, before_write=None) -> None:
    """IMPL 内尝试一次受保护的 ContentTopic DB 写入；用于验证提交保护。"""
    def _spy(payload: dict, *, execution_context=None) -> dict:
        calls.append(payload)
        if before_write is not None:
            before_write()
        topic_id = uuid.uuid4()
        env["topics"].append(topic_id)
        with SessionLocal() as db:
            db.add(ContentTopic(
                id=topic_id,
                brand_id=brand_id,
                title=f"{PREFIX} h4 commit probe",
                content_type="blog",
                target_audience="p1e10r1-h4",
                target_question="p1e10r1-h4 question",
                search_intent="informational",
                keywords=[],
                outline=[],
                expected_effect="p1e10r1-h4",
                status="planned",
            ))
            db.commit()
        return {"ok": True, "tool": "brand_scan", "data": {"probe": True}, "error": None}

    monkeypatch.setitem(tools_module.IMPL, "brand_scan", _spy)


def test_h4_01_authorize_then_claim_rotation_blocks_before_impl(
    env, spies, queue_sink, monkeypatch
):
    data = _h3_setup(env, "h4-01-auth-rotate-before-impl")
    calls = _impl_spy(monkeypatch)
    authorized = threading.Event()
    resume = threading.Event()
    original = lease_module.activate_invocation

    def _paused(*args, **kwargs):
        authorized.set()
        assert resume.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(lease_module, "activate_invocation", _paused)
    before = _snapshot()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            call_tool, "brand_scan", {"brand_id": str(data["brand_id"])},
            execution_context=data["ctx"],
        )
        assert authorized.wait(10)
        _rotate_claim_for_run(env, data)
        resume.set()
        result = future.result(timeout=10)

    _deny_result(result, keyword="claim")
    assert calls == [], "授权后、IMPL 前 claim 轮换必须阻止 IMPL 启动"
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    _assert_no_valid_lease(data["run_id"])


def test_h4_02_stale_claim_cannot_start_new_invocation(
    env, spies, queue_sink, monkeypatch
):
    data = _h3_setup(env, "h4-02-stale-claim")
    _rotate_claim_for_run(env, data)
    calls = _impl_spy(monkeypatch)
    before = _snapshot()
    result = call_tool(
        "brand_scan", {"brand_id": str(data["brand_id"])},
        execution_context=data["ctx"],
    )
    _deny_result(result, keyword="claim")
    assert calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    _assert_no_valid_lease(data["run_id"])


def test_h4_03_claim_rotation_during_invocation_blocks_db_commit(
    env, spies, queue_sink, monkeypatch
):
    data = _h3_setup(env, "h4-03-rotate-during-invocation")
    calls = []
    before = _snapshot()
    topic_before = _topic_count(data["brand_id"])
    _install_commit_probe(
        monkeypatch, env, data["brand_id"], calls,
        before_write=lambda: _rotate_claim_for_run(env, data),
    )
    result = call_tool(
        "brand_scan", {"brand_id": str(data["brand_id"])},
        execution_context=data["ctx"],
    )
    _deny_result(result, keyword="claim")
    assert len(calls) == 1, "IMPL 已启动；需在受保护提交处拒绝"
    assert _topic_count(data["brand_id"]) == topic_before
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    _assert_no_valid_lease(data["run_id"])
    assert any(item.get("reason") == "claim_rotated" for item in _invocation_history(data["run_id"]))


def test_h4_04_api_key_revoked_during_invocation_blocks_db_commit(
    env, spies, queue_sink, monkeypatch
):
    data = _h3_setup(env, "h4-04-key-revoked", source="api_key")
    calls = []

    def _revoke():
        with SessionLocal() as db:
            revoke_api_key(db, data["key_id"])
            db.commit()

    before = _snapshot()
    topic_before = _topic_count(data["brand_id"])
    _install_commit_probe(
        monkeypatch, env, data["brand_id"], calls, before_write=_revoke,
    )
    result = call_tool(
        "brand_scan", {"brand_id": str(data["brand_id"])},
        execution_context=data["ctx"],
    )
    _deny_result(result, keyword="API Key")
    assert len(calls) == 1
    assert _topic_count(data["brand_id"]) == topic_before
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    _assert_no_valid_lease(data["run_id"])


def test_h4_05_expired_claim_blocks_db_commit(env, spies, queue_sink, monkeypatch):
    monkeypatch.setattr(worker_claim_module, "WORKER_CLAIM_TTL_SECONDS", 2)
    data = _h3_setup(env, "h4-05-claim-expired")
    calls = []
    before = _snapshot()
    topic_before = _topic_count(data["brand_id"])
    _install_commit_probe(
        monkeypatch, env, data["brand_id"], calls,
        before_write=lambda: time.sleep(2.2),
    )
    result = call_tool(
        "brand_scan", {"brand_id": str(data["brand_id"])},
        execution_context=data["ctx"],
    )
    _deny_result(result, keyword="过期")
    assert len(calls) == 1
    assert _topic_count(data["brand_id"]) == topic_before
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    _assert_no_valid_lease(data["run_id"])


def test_h4_06_completed_invocation_releases_lease(env, monkeypatch):
    data = _h3_setup(env, "h4-06-complete")
    calls = _impl_spy(monkeypatch)
    result = call_tool(
        "brand_scan", {"brand_id": str(data["brand_id"])},
        execution_context=data["ctx"],
    )
    assert result["ok"] is True, result
    assert len(calls) == 1
    assert _active_invocation(data["run_id"]) is None
    history = _invocation_history(data["run_id"])
    assert history and history[-1]["status"] == "completed"
    assert history[-1]["tool_name"] == "brand_scan"
    assert history[-1]["claim_token"] == data["ctx"].fencing_token


def test_h4_07_failed_invocation_releases_lease(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "h4-07-failed")
    calls = []

    def _boom(payload: dict, *, execution_context=None) -> dict:
        calls.append(payload)
        raise RuntimeError("h4 impl failure")

    monkeypatch.setitem(tools_module.IMPL, "brand_scan", _boom)
    before = _snapshot()
    result = call_tool(
        "brand_scan", {"brand_id": str(data["brand_id"])},
        execution_context=data["ctx"],
    )
    _deny_result(result, keyword="RuntimeError")
    assert len(calls) == 1
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    assert _active_invocation(data["run_id"]) is None
    history = _invocation_history(data["run_id"])
    assert history and history[-1]["status"] == "failed"


def test_h4_08_expired_lease_after_crash_is_reclaimed(env, monkeypatch):
    data = _h3_setup(env, "h4-08-crash-recovery")
    stale_id = str(uuid.uuid4())
    with SessionLocal() as db:
        run = db.get(AgentRun, data["run_id"])
        assert run is not None
        results = dict(run.results or {})
        results["active_invocation"] = {
            "invocation_id": stale_id,
            "run_id": str(data["run_id"]),
            "claim_token": data["ctx"].fencing_token,
            "job_id": data["job_id"],
            "tool_name": "brand_scan",
            "actor_type": data["ctx"].actor_type,
            "actor_id": data["ctx"].actor_id or "",
            "auth_type": data["ctx"].auth_type,
            "api_key_id": "",
            "issued_at": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
            "expires_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
            "status": "running",
        }
        run.results = results
        flag_modified(run, "results")
        db.commit()
    calls = _impl_spy(monkeypatch)
    result = call_tool(
        "brand_scan", {"brand_id": str(data["brand_id"])},
        execution_context=data["ctx"],
    )
    assert result["ok"] is True, result
    assert len(calls) == 1
    history = _invocation_history(data["run_id"])
    assert [item for item in history if item.get("invocation_id") == stale_id
            and item.get("status") == "expired"]
    assert _active_invocation(data["run_id"]) is None


def test_h4_09_same_worker_concurrent_invocations_only_one_wins(env, monkeypatch):
    data = _h3_setup(env, "h4-09-same-worker-concurrency")
    entered = threading.Event()
    release = threading.Event()
    second_activation = threading.Event()
    activation_count = 0
    activation_lock = threading.Lock()
    calls = []
    original = lease_module.activate_invocation

    def _counted(*args, **kwargs):
        nonlocal activation_count
        with activation_lock:
            activation_count += 1
            if activation_count == 2:
                second_activation.set()
        return original(*args, **kwargs)

    def _blocking_impl(payload: dict, *, execution_context=None) -> dict:
        calls.append(payload)
        entered.set()
        assert release.wait(10)
        return {"ok": True, "tool": "brand_scan", "data": {}, "error": None}

    monkeypatch.setattr(lease_module, "activate_invocation", _counted)
    monkeypatch.setitem(tools_module.IMPL, "brand_scan", _blocking_impl)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                call_tool, "brand_scan", {"brand_id": str(data["brand_id"])},
                execution_context=data["ctx"],
            )
            for _ in range(2)
        ]
        assert entered.wait(10)
        assert second_activation.wait(10)
        time.sleep(0.1)
        release.set()
        results = [future.result(timeout=10) for future in futures]

    assert len([item for item in results if item["ok"]]) == 1, results
    assert len([item for item in results if not item["ok"]]) == 1, results
    denied = next(item for item in results if not item["ok"])
    assert "已有执行中" in denied["error"]
    assert len(calls) == 1
    _assert_no_valid_lease(data["run_id"])


def test_h4_10_two_worker_claim_race_same_invocation_id_only_current_wins(
    env, monkeypatch
):
    data = _h3_setup(env, "h4-10-two-worker-race")
    new_claim = _rotate_claim_for_run(env, data)
    invocation_id = uuid.uuid4()
    calls = []

    def _spy(payload: dict, *, execution_context=None) -> dict:
        calls.append(execution_context.fencing_token)
        return {"ok": True, "tool": "brand_scan", "data": {}, "error": None}

    monkeypatch.setitem(tools_module.IMPL, "brand_scan", _spy)
    with ThreadPoolExecutor(max_workers=2) as pool:
        stale = pool.submit(
            call_tool, "brand_scan", {"brand_id": str(data["brand_id"])},
            execution_context=data["ctx"], invocation_id=invocation_id,
        )
        current = pool.submit(
            call_tool, "brand_scan", {"brand_id": str(data["brand_id"])},
            execution_context=new_claim["ctx"], invocation_id=invocation_id,
        )
        stale_result = stale.result(timeout=10)
        current_result = current.result(timeout=10)

    _deny_result(stale_result, keyword="claim")
    assert current_result["ok"] is True, current_result
    assert calls == [new_claim["ctx"].fencing_token]
    _assert_no_valid_lease(data["run_id"])


def test_h4_11_same_invocation_id_replay_denied(env, monkeypatch):
    data = _h3_setup(env, "h4-11-replay")
    calls = _impl_spy(monkeypatch)
    invocation_id = uuid.uuid4()
    payload = {"brand_id": str(data["brand_id"])}
    first = call_tool(
        "brand_scan", payload, execution_context=data["ctx"],
        invocation_id=invocation_id,
    )
    assert first["ok"] is True, first
    second = call_tool(
        "brand_scan", payload, execution_context=data["ctx"],
        invocation_id=invocation_id,
    )
    _deny_result(second, keyword="重放")
    assert len(calls) == 1
    _assert_no_valid_lease(data["run_id"])


def test_h4_12_retry_creates_new_invocation(env, monkeypatch):
    data = _h3_setup(env, "h4-12-retry")
    calls = _impl_spy(monkeypatch)
    payload = {"brand_id": str(data["brand_id"])}
    first = call_tool("brand_scan", payload, execution_context=data["ctx"])
    assert first["ok"] is True, first
    first_id = _invocation_history(data["run_id"])[-1]["invocation_id"]
    new_claim = _rotate_claim_for_run(env, data)
    second = call_tool("brand_scan", payload, execution_context=new_claim["ctx"])
    assert second["ok"] is True, second
    second_id = _invocation_history(data["run_id"])[-1]["invocation_id"]
    assert first_id != second_id
    assert len(calls) == 2
    _assert_no_valid_lease(data["run_id"])


def test_h4_13_cancelled_run_blocks_db_commit(env, spies, queue_sink, monkeypatch):
    data = _h3_setup(env, "h4-13-cancelled")
    calls = []

    def _cancel():
        with SessionLocal() as db:
            run = db.get(AgentRun, data["run_id"])
            assert run is not None
            run.status = "cancelled"
            db.commit()

    before = _snapshot()
    topic_before = _topic_count(data["brand_id"])
    _install_commit_probe(
        monkeypatch, env, data["brand_id"], calls, before_write=_cancel,
    )
    result = call_tool(
        "brand_scan", {"brand_id": str(data["brand_id"])},
        execution_context=data["ctx"],
    )
    _deny_result(result, keyword="AgentRun")
    assert len(calls) == 1
    assert _topic_count(data["brand_id"]) == topic_before
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    _assert_no_valid_lease(data["run_id"])


def test_h4_14_pre_impl_rejection_leaves_no_valid_invocation_or_side_effects(
    env, spies, queue_sink, monkeypatch
):
    data = _h3_setup(env, "h4-14-no-residual")
    _rotate_claim_for_run(env, data)
    calls = _impl_spy(monkeypatch)
    before = _snapshot()
    result = call_tool(
        "brand_scan", {"brand_id": str(data["brand_id"])},
        execution_context=data["ctx"],
    )
    _deny_result(result)
    assert calls == []
    _assert_no_side_effects(before, spies=spies, queue_sink=queue_sink)
    results = _run_results(data["run_id"])
    assert results.get("active_invocation") is None
    assert not [item for item in (results.get("invocation_history") or [])
                if item.get("status") == "running"]


# --------------------------------------------------------------------------- #
# P1-10E-R1-H5：Invocation Commit Fencing 原子性（真实 PostgreSQL 事务与行锁）
# --------------------------------------------------------------------------- #
_H5_LOCK_WAIT_TIMEOUT = 15.0


def _h5_activate(data: dict):
    lease = lease_module.activate_invocation(
        data["ctx"], tool="brand_scan", brand_id=data["brand_id"],
    )
    assert lease is not None
    return lease


def _h5_new_topic(env: dict, brand_id: uuid.UUID) -> ContentTopic:
    topic = ContentTopic(
        id=uuid.uuid4(),
        brand_id=brand_id,
        title=f"{PREFIX} h5 commit probe",
        content_type="blog",
        target_audience="p1e10r1-h5",
        target_question="p1e10r1-h5 question",
        search_intent="informational",
        keywords=[],
        outline=[],
        expected_effect="p1e10r1-h5",
        status="planned",
    )
    env["topics"].append(topic.id)
    return topic


def _h5_commit_topic(env: dict, brand_id: uuid.UUID) -> uuid.UUID:
    """普通业务提交：只有提交保护放行时才会真正落库。"""
    topic = _h5_new_topic(env, brand_id)
    topic_id = topic.id
    with SessionLocal() as db:
        db.add(topic)
        db.commit()
    return topic_id


def _h5_open_locked_tx(env: dict, brand_id: uuid.UUID):
    """打开一个已写入业务数据、随后由 checkpoint 持有 AgentRun 行锁的事务。"""
    db = SessionLocal()
    db.add(_h5_new_topic(env, brand_id))
    db.flush()
    return db


def _h5_wait_blocked_query(marker: str, timeout: float = _H5_LOCK_WAIT_TIMEOUT) -> None:
    """确定性同步点：等到确实有会话被别的会话阻塞，且阻塞语句命中 marker。

    行级锁等待在 pg_locks 中体现为 transactionid 等待，而不是关系级未授予锁，
    因此改用 pg_blocking_pids() 判定真实阻塞；不靠固定 sleep 猜时序。
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with SessionLocal() as db:
            waiting = int(db.execute(
                text(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() "
                    "AND cardinality(pg_blocking_pids(pid)) > 0 "
                    "AND query LIKE :marker"
                ),
                {"marker": f"%{marker}%"},
            ).scalar_one())
        if waiting:
            return
        time.sleep(0.02)
    raise AssertionError(f"等待 {marker} 行锁阻塞超时")


def test_h5_01_worker_b_claim_rotation_waits_for_a_locked_commit(env):
    data = _h3_setup(env, "h5-01-lock-wait")
    lease = _h5_activate(data)
    before = _topic_count(data["brand_id"])
    db = _h5_open_locked_tx(env, data["brand_id"])
    lease_module.checkpoint_invocation(lease, db=db)  # 业务 Session 持有 AgentRun 行锁
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(_rotate_claim_for_run, env, data)
    try:
        _h5_wait_blocked_query("FROM agent_runs")
        assert not future.done(), "A 提交前 B 不得完成 claim 轮换"
        with lease_module.invocation_scope(lease):
            db.commit()
        rotated = future.result(timeout=_H5_LOCK_WAIT_TIMEOUT)
    finally:
        db.rollback()
        db.close()
        pool.shutdown(wait=True)
    assert _topic_count(data["brand_id"]) == before + 1
    assert _run_results(data["run_id"])["fencing_token"] == rotated["ctx"].fencing_token


def test_h5_02_claim_rotated_before_commit_blocks_a_db_commit(env):
    data = _h3_setup(env, "h5-02-rotate-before-commit")
    lease = _h5_activate(data)
    _rotate_claim_for_run(env, data)
    before = _topic_count(data["brand_id"])
    with lease_module.invocation_scope(lease):
        with pytest.raises(PermissionError, match="claim"):
            _h5_commit_topic(env, data["brand_id"])
    assert _topic_count(data["brand_id"]) == before
    _assert_no_valid_lease(data["run_id"])


def test_h5_03_b_rotation_waits_then_succeeds_after_a_rollback(env):
    data = _h3_setup(env, "h5-03-rollback")
    lease = _h5_activate(data)
    before = _topic_count(data["brand_id"])
    db = _h5_open_locked_tx(env, data["brand_id"])
    lease_module.checkpoint_invocation(lease, db=db)
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(_rotate_claim_for_run, env, data)
    try:
        _h5_wait_blocked_query("FROM agent_runs")
        assert not future.done()
        db.rollback()
        db.close()
        rotated = future.result(timeout=_H5_LOCK_WAIT_TIMEOUT)
    finally:
        pool.shutdown(wait=True)
    assert _topic_count(data["brand_id"]) == before
    assert _run_results(data["run_id"])["fencing_token"] == rotated["ctx"].fencing_token


def test_h5_04_second_invocation_waits_then_denied_while_first_running(env):
    data = _h3_setup(env, "h5-04-serialize")
    lease = _h5_activate(data)
    db = _h5_open_locked_tx(env, data["brand_id"])
    lease_module.checkpoint_invocation(lease, db=db)
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(
        lease_module.activate_invocation, data["ctx"],
        tool="brand_scan", brand_id=data["brand_id"],
    )
    try:
        _h5_wait_blocked_query("FROM agent_runs")
        assert not future.done(), "同一 AgentRun 的第二个 invocation 必须先等待行锁"
        with lease_module.invocation_scope(lease):
            db.commit()
        db.close()
        with pytest.raises(PermissionError, match="已有执行中"):
            future.result(timeout=_H5_LOCK_WAIT_TIMEOUT)
    finally:
        db.rollback()
        db.close()
        pool.shutdown(wait=True)


def test_h5_05_expired_invocation_cannot_commit(env):
    data = _h3_setup(env, "h5-05-expired-lease")
    lease = _h5_activate(data)
    expired = replace(
        lease, expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)
    )
    before = _topic_count(data["brand_id"])
    with lease_module.invocation_scope(expired):
        with pytest.raises(PermissionError, match="过期"):
            _h5_commit_topic(env, data["brand_id"])
    assert _topic_count(data["brand_id"]) == before


def test_h5_06_cancelled_run_blocks_commit(env):
    data = _h3_setup(env, "h5-06-cancelled-run")
    lease = _h5_activate(data)
    with SessionLocal() as db:
        run = db.get(AgentRun, data["run_id"])
        assert run is not None
        run.status = "cancelled"
        db.commit()
    before = _topic_count(data["brand_id"])
    with lease_module.invocation_scope(lease):
        with pytest.raises(PermissionError, match="AgentRun"):
            _h5_commit_topic(env, data["brand_id"])
    assert _topic_count(data["brand_id"]) == before


def test_h5_07_api_key_revoked_before_commit_denied(env):
    data = _h3_setup(env, "h5-07-key-revoked", source="api_key")
    lease = _h5_activate(data)
    with SessionLocal() as db:
        revoke_api_key(db, data["key_id"])
        db.commit()
    before = _topic_count(data["brand_id"])
    with lease_module.invocation_scope(lease):
        with pytest.raises(PermissionError, match="API Key"):
            _h5_commit_topic(env, data["brand_id"])
    assert _topic_count(data["brand_id"]) == before


def test_h5_08_invocation_principal_lock_blocks_revocation_until_commit(env):
    data = _h3_setup(env, "h5-08-key-lock", source="api_key")
    lease = _h5_activate(data)
    db = _h5_open_locked_tx(env, data["brand_id"])
    lease_module.checkpoint_invocation(lease, db=db)  # 先锁 AgentRun，再锁 ApiKey

    def _revoke() -> None:
        with SessionLocal() as session:
            revoke_api_key(session, data["key_id"])
            session.commit()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_revoke)
        try:
            _h5_wait_blocked_query("api_keys")
            assert not future.done(), "撤销事务必须等待 invocation 的主体行锁"
            with lease_module.invocation_scope(lease):
                db.commit()
            db.close()
            future.result(timeout=_H5_LOCK_WAIT_TIMEOUT)
        finally:
            db.rollback()
            db.close()
    with SessionLocal() as session:
        assert session.get(ApiKey, data["key_id"]).status == "revoked"


def test_h5_09_user_disabled_before_commit_denied(env):
    data = _h3_setup(env, "h5-09-user-disabled")
    lease = _h5_activate(data)
    with SessionLocal() as db:
        db.execute(
            update(User).where(User.id == data["owner"]["user_id"]).values(status="disabled")
        )
        db.commit()
    before = _topic_count(data["brand_id"])
    with lease_module.invocation_scope(lease):
        with pytest.raises(PermissionError, match="JWT 主体"):
            _h5_commit_topic(env, data["brand_id"])
    assert _topic_count(data["brand_id"]) == before


def test_h5_10_no_public_suspend_entry_and_issuer_required(env):
    assert not hasattr(lease_module, "suspended_invocation_guard")
    data = _h3_setup(env, "h5-10-public-entry")
    with pytest.raises(PermissionError, match="可信"):
        lease_module.rotate_claim_transaction(
            data["run_id"], lambda results: None, _issuer=object()
        )
    with pytest.raises(TypeError):
        lease_module.rotate_claim_transaction(data["run_id"], lambda results: None)


def test_h5_11_rotation_exception_restores_invocation_context(env):
    data = _h3_setup(env, "h5-11-restore-context")
    lease = _h5_activate(data)

    def _boom(results: dict) -> None:
        results["fencing_token"] = "h5-tampered-token"
        raise RuntimeError("h5 rotation failure")

    with lease_module.invocation_scope(lease):
        with pytest.raises(RuntimeError):
            lease_module.rotate_claim_transaction(
                data["run_id"], _boom, _issuer=worker_claim_module._ISSUER_TOKEN
            )
        assert lease_module.current_invocation() is lease
    assert _run_results(data["run_id"])["fencing_token"] == lease.claim_token


def test_h5_12_commit_protection_active_after_rotation_transaction(env):
    data = _h3_setup(env, "h5-12-after-rotation")
    lease = _h5_activate(data)
    before = _topic_count(data["brand_id"])
    with lease_module.invocation_scope(lease):
        _rotate_claim_for_run(env, data)
        assert lease_module.current_invocation() is lease
        with pytest.raises(PermissionError, match="claim"):
            _h5_commit_topic(env, data["brand_id"])
    assert _topic_count(data["brand_id"]) == before


def test_h5_13_stale_identity_map_run_cannot_bypass_fencing(env):
    data = _h3_setup(env, "h5-13-identity-map")
    lease = _h5_activate(data)
    db = SessionLocal()
    cached = db.get(AgentRun, data["run_id"])
    assert cached is not None
    assert cached.results["fencing_token"] == lease.claim_token
    _rotate_claim_for_run(env, data)
    # identity map 中仍是旧 claim，但提交保护必须读取数据库当前值。
    assert db.get(AgentRun, data["run_id"]).results["fencing_token"] == lease.claim_token
    db.add(_h5_new_topic(env, data["brand_id"]))
    with lease_module.invocation_scope(lease):
        with pytest.raises(PermissionError, match="claim"):
            db.commit()
    db.rollback()
    db.close()


def test_h5_14_valid_lease_allows_protected_commit(env):
    data = _h3_setup(env, "h5-14-valid-commit")
    lease = _h5_activate(data)
    before = _topic_count(data["brand_id"])
    with lease_module.invocation_scope(lease):
        _h5_commit_topic(env, data["brand_id"])
    assert _topic_count(data["brand_id"]) == before + 1


def test_h5_15_rotation_and_protected_commit_complete_without_deadlock(env):
    data = _h3_setup(env, "h5-15-deadlock")
    lease = _h5_activate(data)

    def _commit_path() -> str:
        try:
            with lease_module.invocation_scope(lease):
                _h5_commit_topic(env, data["brand_id"])
            return "committed"
        except PermissionError:
            return "denied"

    with ThreadPoolExecutor(max_workers=2) as pool:
        commit_future = pool.submit(_commit_path)
        rotate_future = pool.submit(_rotate_claim_for_run, env, data)
        outcome = commit_future.result(timeout=20)
        rotate_future.result(timeout=20)
    assert outcome in {"committed", "denied"}
    _assert_no_valid_lease(data["run_id"])
