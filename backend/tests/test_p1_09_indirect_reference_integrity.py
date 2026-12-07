"""P1-09 间接引用完整性 — 跨品牌 product_id / diagnosis_id 攻击与回归测试。

覆盖风险（P1-05 风险登记）：
- P1-05-U1：POST /api/v1/facts 的 product_id 可引用其他品牌产品；
- P1-05-U2：POST /api/v1/knowledge/documents 的 product_id 可引用其他品牌产品；
- P1-05-U3：POST /api/v1/growth/strategies/generate 的 diagnosis_id 可跨品牌关联。

测试约束（沿用 P0 / P1-04 / P1-06 / P1-07 / P1-08）：
- 仅本地回环隔离 PostgreSQL；APP_ENV=production 或 is_production=True 直接拒绝执行；
- 身份 / 组织 / 品牌 / 数据统一 p1a9 前缀，模块结束物理清理；
- 真实 FastAPI API + 真实数据库副作用断言，不 mock 品牌授权与产品归属校验；
- 仅在 U2 中 monkeypatch 入队函数统计调用次数，在 U3 中 monkeypatch 诊断/策略生成函数
  统计调用次数，均不替换授权判定本身；
- 文件上传使用独立临时目录，测试结束清理。
"""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.auth.password import hash_password
from app.core.config import settings
from app.db.session import SessionLocal
from app.main import app
from app.models import (
    Brand,
    BrandFact,
    GrowthDiagnosis,
    GrowthStrategy,
    KnowledgeDocument,
    Organization,
    Product,
    Team,
    TeamMember,
    User,
    UserBrandPermission,
    UserOrgMember,
)

PREFIX = "p1a9"
PASSWORD = "P1A9@2026!Strong"

client = TestClient(app)


# --------------------------------------------------------------------------- #
# 隔离闸门与清理
# --------------------------------------------------------------------------- #
def _db_host() -> str:
    return settings.database_url.split("@", 1)[-1].split("/", 1)[0] or ""


def _assert_isolated_test_db() -> None:
    assert settings.app_env != "production", "拒绝在 production 执行 P1-09 安全测试"
    assert getattr(settings, "is_production", False) is False, "is_production=True，拒绝执行"
    host = _db_host()
    assert host.startswith("127.0.0.1") or host.startswith("localhost"), (
        f"目标数据库非本地回环（{host}），隔离闸门拒绝执行"
    )


@pytest.fixture(scope="module", autouse=True)
def env():
    _assert_isolated_test_db()
    registry: dict[str, list] = {
        "users": [], "orgs": [], "brands": [], "products": [],
        "facts": [], "documents": [], "diagnoses": [], "strategies": [], "files": [],
    }
    yield registry
    with SessionLocal() as db:
        if registry["facts"]:
            db.execute(delete(BrandFact).where(BrandFact.id.in_(registry["facts"])))
        if registry["documents"]:
            db.execute(delete(KnowledgeDocument).where(
                KnowledgeDocument.id.in_(registry["documents"])
            ))
        if registry["strategies"]:
            db.execute(delete(GrowthStrategy).where(
                GrowthStrategy.id.in_(registry["strategies"])
            ))
        if registry["diagnoses"]:
            db.execute(delete(GrowthDiagnosis).where(
                GrowthDiagnosis.id.in_(registry["diagnoses"])
            ))
        if registry["brands"]:
            db.execute(delete(BrandFact).where(BrandFact.brand_id.in_(registry["brands"])))
            db.execute(delete(KnowledgeDocument).where(
                KnowledgeDocument.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(GrowthStrategy).where(
                GrowthStrategy.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(GrowthDiagnosis).where(
                GrowthDiagnosis.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Product).where(Product.brand_id.in_(registry["brands"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.brand_id.in_(registry["brands"])
            ))
            db.execute(delete(Brand).where(Brand.id.in_(registry["brands"])))
        if registry["users"]:
            db.execute(delete(TeamMember).where(TeamMember.user_id.in_(registry["users"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.user_id.in_(registry["users"])))
            db.execute(delete(UserBrandPermission).where(
                UserBrandPermission.user_id.in_(registry["users"])
            ))
            db.execute(delete(User).where(User.id.in_(registry["users"])))
        if registry["orgs"]:
            db.execute(delete(Team).where(Team.org_id.in_(registry["orgs"])))
            db.execute(delete(UserOrgMember).where(UserOrgMember.org_id.in_(registry["orgs"])))
            db.execute(delete(Organization).where(Organization.id.in_(registry["orgs"])))
        db.commit()
    for raw in registry["files"]:
        Path(raw).unlink(missing_ok=True)


# --------------------------------------------------------------------------- #
# 数据工厂
# --------------------------------------------------------------------------- #
def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _register(env: dict) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    resp = client.post("/api/v1/auth/register", json={
        "username": uname,
        "email": f"{uname}@p1a9.test.local",
        "password": PASSWORD,
        "full_name": uname,
        "org_name": f"{PREFIX} Org {uname}",
    })
    assert resp.status_code == 200, f"注册失败: {resp.status_code} {resp.text}"
    token = resp.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers=_auth(token))
    assert me.status_code == 200, me.text
    user_id = uuid.UUID(me.json()["user"]["id"])
    env["users"].append(user_id)
    with SessionLocal() as db:
        org_id = db.execute(
            select(UserOrgMember.org_id).where(UserOrgMember.user_id == user_id)
        ).scalars().first()
    assert org_id is not None
    env["orgs"].append(org_id)
    return {"username": uname, "token": token, "user_id": user_id, "org_id": org_id}


def _make_user(env: dict, org_id: uuid.UUID, org_role: str) -> dict:
    uname = f"{PREFIX}_{uuid.uuid4().hex[:12]}"
    with SessionLocal() as db:
        user = User(
            username=uname, email=f"{uname}@p1a9.test.local",
            hashed_password=hash_password(PASSWORD), full_name=uname, status="active",
        )
        db.add(user)
        db.flush()
        db.add(UserOrgMember(org_id=org_id, user_id=user.id, role_code=org_role))
        db.commit()
        user_id = user.id
    env["users"].append(user_id)
    tok = client.post("/api/v1/auth/login", json={"username": uname, "password": PASSWORD})
    assert tok.status_code == 200, tok.text
    return {"username": uname, "user_id": user_id, "org_id": org_id,
            "token": tok.json()["access_token"]}


def _make_brand(env: dict, org_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        brand = Brand(
            name=f"{PREFIX} {label} {uuid.uuid4().hex[:8]}",
            slug=f"{PREFIX}-{label}-{uuid.uuid4().hex[:10]}",
            org_id=org_id, status="active",
        )
        db.add(brand)
        db.commit()
        db.refresh(brand)
        brand_id = brand.id
    env["brands"].append(brand_id)
    return brand_id


def _make_product(env: dict, brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        product = Product(brand_id=brand_id, name=f"{PREFIX} product {label}")
        db.add(product)
        db.commit()
        db.refresh(product)
        product_id = product.id
    env["products"].append(product_id)
    return product_id


def _make_diagnosis(env: dict, brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        diagnosis = GrowthDiagnosis(
            brand_id=brand_id, trigger="manual", snapshot={}, problems=[],
            opportunities=[], health_score=0, module_scores={},
        )
        db.add(diagnosis)
        db.commit()
        db.refresh(diagnosis)
        diagnosis_id = diagnosis.id
    env["diagnoses"].append(diagnosis_id)
    return diagnosis_id


def _make_strategy(env: dict, brand_id: uuid.UUID, label: str) -> uuid.UUID:
    with SessionLocal() as db:
        strategy = GrowthStrategy(
            brand_id=brand_id, diagnosis_id=None, category="A",
            title=f"{PREFIX} {label}", description="", current_problem="",
            evidence={}, optimization_goal="", execution_method=[], involved_modules=[],
            workload="low", priority=1, estimated_completion_days=1,
            verification_metrics=[], risks_and_limits=[], status="planned",
        )
        db.add(strategy)
        db.commit()
        db.refresh(strategy)
        strategy_id = strategy.id
    env["strategies"].append(strategy_id)
    return strategy_id


def _make_legacy_document(env: dict, brand_id: uuid.UUID, title: str,
                          status: str = "ready") -> uuid.UUID:
    with SessionLocal() as db:
        document = KnowledgeDocument(
            brand_id=brand_id, product_id=None, title=title, doc_type="markdown",
            source_uri=f"/tmp/{PREFIX}/{uuid.uuid4().hex}.md", source_type="upload",
            content_hash="", status=status, doc_version=1, meta={},
        )
        db.add(document)
        db.commit()
        db.refresh(document)
        document_id = document.id
    env["documents"].append(document_id)
    return document_id


def _count(model, **filters) -> int:
    with SessionLocal() as db:
        stmt = select(func.count()).select_from(model)
        for key, value in filters.items():
            stmt = stmt.where(getattr(model, key) == value)
        return db.execute(stmt).scalar_one()


def _document_status(document_id: uuid.UUID) -> str:
    with SessionLocal() as db:
        document = db.get(KnowledgeDocument, document_id)
        assert document is not None
        return document.status


def _strategy_snapshot(brand_id: uuid.UUID) -> list[tuple]:
    with SessionLocal() as db:
        rows = db.execute(
            select(GrowthStrategy).where(GrowthStrategy.brand_id == brand_id)
            .order_by(GrowthStrategy.id)
        ).scalars().all()
        return [
            (row.id, row.diagnosis_id, row.category, row.title, row.priority)
            for row in rows
        ]


def _fact_payload(brand_id: uuid.UUID, **overrides) -> dict:
    payload = {
        "brand_id": str(brand_id),
        "fact_type": "claim",
        "content": f"{PREFIX} fact {uuid.uuid4().hex[:8]}",
        "review_status": "pending",
    }
    payload.update(overrides)
    return payload


def _upload(token: str, brand_id: uuid.UUID, product_id: uuid.UUID | None = None,
            *, title: str | None = None, filename: str = "p1a9.md",
            content: bytes = b"# P1-09 document\n"):
    data: dict[str, str] = {"brand_id": str(brand_id)}
    if product_id is not None:
        data["product_id"] = str(product_id)
    if title is not None:
        data["title"] = title
    return client.post(
        "/api/v1/knowledge/documents",
        data=data,
        files={"file": (filename, content, "text/markdown")},
        headers=_auth(token),
    )


def _files_under(root: Path) -> list[Path]:
    return sorted(p for p in Path(root).rglob("*") if p.is_file())


@pytest.fixture()
def upload_dir(tmp_path, monkeypatch):
    """每个文件测试使用独立临时上传目录。"""
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    return tmp_path


@pytest.fixture()
def enqueue_spy(monkeypatch):
    """隔离 ARQ 入队依赖（不 mock 授权逻辑），记录调用次数。"""
    calls: list[tuple] = []

    async def _spy(*args, **kwargs):
        calls.append((args, kwargs))
        return "job-p1a9"

    monkeypatch.setattr("app.routers.knowledge.enqueue_document_processing", _spy)
    return calls


@pytest.fixture()
def growth_spy(monkeypatch):
    """统计诊断 / 策略生成调用次数（不 mock 授权与归属校验）。"""
    calls = {"run_diagnosis": 0, "generate_strategies": 0}

    def _run_diagnosis(*args, **kwargs):
        calls["run_diagnosis"] += 1
        return {"problems": [], "opportunities": [], "diagnosis_id": None}

    def _generate_strategies(*args, **kwargs):
        calls["generate_strategies"] += 1
        return []

    monkeypatch.setattr("app.routers.growth_m13.run_diagnosis", _run_diagnosis)
    monkeypatch.setattr("app.routers.growth_m13.generate_strategies", _generate_strategies)
    return calls


# =========================================================================== #
# U1：facts.product_id 归属校验
# =========================================================================== #
def test_t1_same_brand_product_fact_created(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t1")
    product = _make_product(env, brand, "t1")

    resp = client.post(
        "/api/v1/facts",
        json=_fact_payload(brand, product_id=str(product)),
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 201, f"T1 同品牌事实创建失败: {resp.status_code} {resp.text}"
    body = resp.json()
    fact_id = uuid.UUID(body["id"])
    env["facts"].append(fact_id)
    assert uuid.UUID(body["brand_id"]) == brand
    assert uuid.UUID(body["product_id"]) == product
    with SessionLocal() as db:
        fact = db.get(BrandFact, fact_id)
        assert fact is not None
        assert fact.brand_id == brand and fact.product_id == product


def test_t2_cross_brand_product_fact_rejected(env) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t2-a")
    brand_b = _make_brand(env, victim["org_id"], "t2-b")
    product_b = _make_product(env, brand_b, "t2-b")

    before_total = _count(BrandFact)
    before_a = _count(BrandFact, brand_id=brand_a)
    before_b = _count(BrandFact, brand_id=brand_b)

    resp = client.post(
        "/api/v1/facts",
        json=_fact_payload(brand_a, product_id=str(product_b), content="p1a9 t2 cross"),
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 422, f"T2 预期 422，实际 {resp.status_code} {resp.text}"
    assert _count(BrandFact) == before_total, "T2 拒绝后事实总数异常变化"
    assert _count(BrandFact, brand_id=brand_a) == before_a, "T2 品牌 A 事实数量异常变化"
    assert _count(BrandFact, brand_id=brand_b) == before_b, "T2 品牌 B 事实数量异常变化"
    assert _count(BrandFact, product_id=product_b) == 0, "T2 受害品牌产品被事实引用"


def test_t3_missing_product_fact_returns_404(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t3")
    missing = uuid.uuid4()

    before_total = _count(BrandFact)
    resp = client.post(
        "/api/v1/facts",
        json=_fact_payload(brand, product_id=str(missing)),
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 404, f"T3 预期 404，实际 {resp.status_code} {resp.text}"
    assert _count(BrandFact) == before_total
    assert _count(BrandFact, product_id=missing) == 0


def test_t4_fact_without_product_created(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t4")

    resp = client.post(
        "/api/v1/facts",
        json=_fact_payload(brand),
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 201, f"T4 无产品事实创建失败: {resp.status_code} {resp.text}"
    body = resp.json()
    env["facts"].append(uuid.UUID(body["id"]))
    assert body["product_id"] is None


def test_t5_cross_brand_rejection_creates_no_fact(env) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t5-a")
    brand_b = _make_brand(env, victim["org_id"], "t5-b")
    product_b = _make_product(env, brand_b, "t5-b")
    marker = f"p1a9-t5-cross-{uuid.uuid4().hex[:8]}"

    before_total = _count(BrandFact)
    resp = client.post(
        "/api/v1/facts",
        json=_fact_payload(brand_a, product_id=str(product_b), content=marker),
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 422, f"T5 预期 422，实际 {resp.status_code} {resp.text}"
    assert _count(BrandFact) == before_total, "T5 拒绝后仍存在新增事实"
    with SessionLocal() as db:
        leaked = db.execute(
            select(BrandFact).where(BrandFact.content == marker)
        ).scalars().all()
    assert leaked == [], "T5 攻击内容被写入事实表"


def test_t6_verified_source_url_rule_preserved(env) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t6-a")
    brand_b = _make_brand(env, victim["org_id"], "t6-b")
    product_a = _make_product(env, brand_a, "t6-a")
    product_b = _make_product(env, brand_b, "t6-b")

    no_source = client.post(
        "/api/v1/facts",
        json=_fact_payload(
            brand_a, product_id=str(product_a),
            review_status="verified", source_url=None,
        ),
        headers=_auth(attacker["token"]),
    )
    assert no_source.status_code == 422, "T6 verified 缺 source_url 规则被破坏"
    assert "source_url" in no_source.json()["message"]

    with_source = client.post(
        "/api/v1/facts",
        json=_fact_payload(
            brand_a, product_id=str(product_a),
            review_status="verified", source_url="https://example.com/p1a9",
        ),
        headers=_auth(attacker["token"]),
    )
    assert with_source.status_code == 201, f"T6 同品牌 verified 事实被误伤: {with_source.text}"
    body = with_source.json()
    env["facts"].append(uuid.UUID(body["id"]))
    assert body["verified_at"] is not None

    cross = client.post(
        "/api/v1/facts",
        json=_fact_payload(
            brand_a, product_id=str(product_b),
            review_status="verified", source_url="https://example.com/p1a9",
        ),
        headers=_auth(attacker["token"]),
    )
    assert cross.status_code == 422, "T6 附带 source_url 不应绕过跨品牌校验"


# =========================================================================== #
# U2：knowledge.upload_document product_id 归属校验
# =========================================================================== #
def test_t7_same_brand_product_upload_succeeds(env, upload_dir, enqueue_spy) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t7")
    product = _make_product(env, brand, "t7")

    resp = _upload(owner["token"], brand, product)

    assert resp.status_code == 202, f"T7 同品牌上传失败: {resp.status_code} {resp.text}"
    body = resp.json()
    document_id = uuid.UUID(body["id"])
    env["documents"].append(document_id)
    env["files"].append(body["source_uri"])
    assert uuid.UUID(body["brand_id"]) == brand
    assert uuid.UUID(body["product_id"]) == product
    assert len(enqueue_spy) == 1, "T7 合法上传未入队"


def test_t8_cross_brand_product_upload_rejected(env, upload_dir, enqueue_spy) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t8-a")
    brand_b = _make_brand(env, victim["org_id"], "t8-b")
    product_b = _make_product(env, brand_b, "t8-b")

    before_docs = _count(KnowledgeDocument)
    resp = _upload(attacker["token"], brand_a, product_b)

    assert resp.status_code == 422, f"T8 预期 422，实际 {resp.status_code} {resp.text}"
    assert _count(KnowledgeDocument) == before_docs, "T8 拒绝后仍新增知识文档"
    assert _files_under(upload_dir) == [], "T8 拒绝后产生磁盘文件"
    assert enqueue_spy == [], "T8 拒绝后仍触发 Worker 入队"


def test_t9_missing_product_upload_returns_404(env, upload_dir, enqueue_spy) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t9")
    missing = uuid.uuid4()

    before_docs = _count(KnowledgeDocument)
    resp = _upload(owner["token"], brand, missing)

    assert resp.status_code == 404, f"T9 预期 404，实际 {resp.status_code} {resp.text}"
    assert _count(KnowledgeDocument) == before_docs
    assert _files_under(upload_dir) == []
    assert enqueue_spy == []


def test_t10_upload_without_product_succeeds(env, upload_dir, enqueue_spy) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t10")

    resp = _upload(owner["token"], brand, None)

    assert resp.status_code == 202, f"T10 无产品上传失败: {resp.status_code} {resp.text}"
    body = resp.json()
    env["documents"].append(uuid.UUID(body["id"]))
    env["files"].append(body["source_uri"])
    assert body["product_id"] is None
    assert len(enqueue_spy) == 1


def test_t11_cross_brand_rejection_creates_no_document(env, upload_dir, enqueue_spy) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t11-a")
    brand_b = _make_brand(env, victim["org_id"], "t11-b")
    product_b = _make_product(env, brand_b, "t11-b")

    before_total = _count(KnowledgeDocument)
    resp = _upload(attacker["token"], brand_a, product_b)

    assert resp.status_code == 422, f"T11 预期 422，实际 {resp.status_code} {resp.text}"
    assert _count(KnowledgeDocument) == before_total
    assert _count(KnowledgeDocument, brand_id=brand_a) == 0
    assert _count(KnowledgeDocument, product_id=product_b) == 0


def test_t12_cross_brand_rejection_does_not_archive_legacy_document(
    env, upload_dir, enqueue_spy,
) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t12-a")
    brand_b = _make_brand(env, victim["org_id"], "t12-b")
    product_b = _make_product(env, brand_b, "t12-b")
    title = f"p1a9-shared-{uuid.uuid4().hex[:8]}"
    legacy_id = _make_legacy_document(env, brand_a, title, status="ready")

    resp = _upload(attacker["token"], brand_a, product_b, title=title)

    assert resp.status_code == 422, f"T12 预期 422，实际 {resp.status_code} {resp.text}"
    assert _document_status(legacy_id) == "ready", "T12 拒绝请求却归档了同名旧文档"
    assert _count(KnowledgeDocument, title=title) == 1, "T12 拒绝请求却新增了同名文档"


def test_t13_cross_brand_rejection_writes_no_file(env, upload_dir, enqueue_spy) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t13-a")
    brand_b = _make_brand(env, victim["org_id"], "t13-b")
    product_b = _make_product(env, brand_b, "t13-b")

    before_entries = list(upload_dir.iterdir())
    resp = _upload(attacker["token"], brand_a, product_b)

    assert resp.status_code == 422, f"T13 预期 422，实际 {resp.status_code} {resp.text}"
    assert before_entries == []
    assert list(upload_dir.iterdir()) == [], "T13 拒绝后留下品牌目录或文件"
    assert _files_under(upload_dir) == [], "T13 拒绝后留下孤儿文件"


def test_t14_cross_brand_rejection_does_not_enqueue(env, upload_dir, enqueue_spy) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t14-a")
    brand_b = _make_brand(env, victim["org_id"], "t14-b")
    product_b = _make_product(env, brand_b, "t14-b")

    resp = _upload(attacker["token"], brand_a, product_b)

    assert resp.status_code == 422, f"T14 预期 422，实际 {resp.status_code} {resp.text}"
    assert len(enqueue_spy) == 0, "T14 跨品牌拒绝后仍调用 Worker 入队"


def test_t15_legal_upload_still_enqueues(env, upload_dir, enqueue_spy) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t15")
    product = _make_product(env, brand, "t15")

    resp = _upload(owner["token"], brand, product)

    assert resp.status_code == 202, f"T15 合法上传失败: {resp.status_code} {resp.text}"
    body = resp.json()
    env["documents"].append(uuid.UUID(body["id"]))
    env["files"].append(body["source_uri"])
    assert len(enqueue_spy) == 1, "T15 合法上传未入队"
    _, kwargs = enqueue_spy[0]
    assert uuid.UUID(str(kwargs["brand_id"])) == brand


# =========================================================================== #
# U3：growth diagnosis_id 归属校验
# =========================================================================== #
def test_t16_same_brand_diagnosis_generate_succeeds(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t16")
    diagnosis = _make_diagnosis(env, brand, "t16")

    resp = client.post(
        "/api/v1/growth/strategies/generate",
        params={"brand_id": str(brand), "diagnosis_id": str(diagnosis)},
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 200, f"T16 同品牌策略生成失败: {resp.status_code} {resp.text}"
    body = resp.json()
    assert body["strategies"], "T16 未生成任何策略"
    with SessionLocal() as db:
        rows = db.execute(
            select(GrowthStrategy).where(GrowthStrategy.brand_id == brand)
        ).scalars().all()
    assert rows, "T16 策略未写入数据库"
    assert all(row.brand_id == brand for row in rows)


def test_t17_cross_brand_diagnosis_rejected(env, growth_spy) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t17-a")
    brand_b = _make_brand(env, victim["org_id"], "t17-b")
    diagnosis_b = _make_diagnosis(env, brand_b, "t17-b")

    before_a = _strategy_snapshot(brand_a)
    resp = client.post(
        "/api/v1/growth/strategies/generate",
        params={"brand_id": str(brand_a), "diagnosis_id": str(diagnosis_b)},
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 422, f"T17 预期 422，实际 {resp.status_code} {resp.text}"
    assert _strategy_snapshot(brand_a) == before_a, "T17 拒绝后品牌 A 策略被改动"
    assert growth_spy["run_diagnosis"] == 0
    assert growth_spy["generate_strategies"] == 0


def test_t18_missing_diagnosis_returns_404(env, growth_spy) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t18")
    missing = uuid.uuid4()

    before = _strategy_snapshot(brand)
    resp = client.post(
        "/api/v1/growth/strategies/generate",
        params={"brand_id": str(brand), "diagnosis_id": str(missing)},
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 404, f"T18 预期 404，实际 {resp.status_code} {resp.text}"
    assert _strategy_snapshot(brand) == before
    assert growth_spy["run_diagnosis"] == 0
    assert growth_spy["generate_strategies"] == 0


def test_t19_no_diagnosis_auto_generate_still_works(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t19")

    resp = client.post(
        "/api/v1/growth/strategies/generate",
        params={"brand_id": str(brand)},
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 200, f"T19 自动诊断策略生成失败: {resp.status_code} {resp.text}"
    body = resp.json()
    assert body["diagnosis_id"] is None
    assert body["strategies"], "T19 自动诊断未生成策略"
    with SessionLocal() as db:
        rows = db.execute(
            select(GrowthStrategy).where(GrowthStrategy.brand_id == brand)
        ).scalars().all()
    assert rows and all(row.diagnosis_id is None for row in rows)


def test_t20_cross_brand_rejection_does_not_call_run_diagnosis(env, growth_spy) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t20-a")
    brand_b = _make_brand(env, victim["org_id"], "t20-b")
    diagnosis_b = _make_diagnosis(env, brand_b, "t20-b")

    resp = client.post(
        "/api/v1/growth/strategies/generate",
        params={"brand_id": str(brand_a), "diagnosis_id": str(diagnosis_b)},
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 422, f"T20 预期 422，实际 {resp.status_code} {resp.text}"
    assert growth_spy["run_diagnosis"] == 0, "T20 跨品牌拒绝后仍调用 run_diagnosis"


def test_t21_cross_brand_rejection_does_not_call_generate_strategies(env, growth_spy) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t21-a")
    brand_b = _make_brand(env, victim["org_id"], "t21-b")
    diagnosis_b = _make_diagnosis(env, brand_b, "t21-b")

    resp = client.post(
        "/api/v1/growth/strategies/generate",
        params={"brand_id": str(brand_a), "diagnosis_id": str(diagnosis_b)},
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 422, f"T21 预期 422，实际 {resp.status_code} {resp.text}"
    assert growth_spy["generate_strategies"] == 0, (
        "T21 跨品牌拒绝后仍调用 generate_strategies"
    )


def test_t22_cross_brand_rejection_keeps_existing_strategies(env) -> None:
    attacker = _register(env)
    victim = _register(env)
    brand_a = _make_brand(env, attacker["org_id"], "t22-a")
    brand_b = _make_brand(env, victim["org_id"], "t22-b")
    diagnosis_b = _make_diagnosis(env, brand_b, "t22-b")
    _make_strategy(env, brand_a, "t22-existing-1")
    _make_strategy(env, brand_a, "t22-existing-2")

    before = _strategy_snapshot(brand_a)
    assert len(before) == 2

    resp = client.post(
        "/api/v1/growth/strategies/generate",
        params={"brand_id": str(brand_a), "diagnosis_id": str(diagnosis_b)},
        headers=_auth(attacker["token"]),
    )

    assert resp.status_code == 422, f"T22 预期 422，实际 {resp.status_code} {resp.text}"
    assert _strategy_snapshot(brand_a) == before, "T22 跨品牌拒绝却删除/重建了品牌 A 策略"


def test_t23_same_brand_strategy_links_requested_diagnosis(env) -> None:
    owner = _register(env)
    brand = _make_brand(env, owner["org_id"], "t23")
    diagnosis = _make_diagnosis(env, brand, "t23")

    resp = client.post(
        "/api/v1/growth/strategies/generate",
        params={"brand_id": str(brand), "diagnosis_id": str(diagnosis)},
        headers=_auth(owner["token"]),
    )

    assert resp.status_code == 200, f"T23 同品牌策略生成失败: {resp.status_code} {resp.text}"
    with SessionLocal() as db:
        rows = db.execute(
            select(GrowthStrategy).where(GrowthStrategy.brand_id == brand)
        ).scalars().all()
    assert rows, "T23 未生成策略"
    assert all(row.diagnosis_id == diagnosis for row in rows), (
        "T23 策略 diagnosis_id 与请求指定 ID 不一致"
    )
