"""Stage 16 — 15 场景隔离攻击测试 (生产级)。"""
import os, sys, uuid
os.environ["RBAC_STRICT"] = "true"
os.environ["REQUIRE_API_KEY"] = "false"
os.environ["JWT_SECRET"] = "strict-security-test-secret-9876543210abcdef"

class _D:
    def __getattr__(self, n): return self
    def __call__(self, *a, **kw): return self
    def __iter__(self): return iter([])
    def items(self): return []
    def keys(self): return []
    def values(self): return []

import builtins as _bi
_orig = _bi.__import__
_bi.__import__ = lambda n, *a, **kw: (_D() if (n.startswith("app.adapters.llm") or n.startswith("app.content_factory")) else _orig(n, *a, **kw))

from fastapi.testclient import TestClient
from app.main import app
from app.db.session import SessionLocal
from app.models import Brand, User, Organization
from sqlalchemy import select

c = TestClient(app)
rand = uuid.uuid4().hex[:6]

# —— 准备两个用户 + 两个 org + 两个 brand ——
rA = c.post("/api/v1/auth/register", json={
    "username": f"atA_{rand}", "email": f"{rand}a@atk.com", "password": "testpass123",
    "full_name": "AtkA", "org_name": f"AtkOrgA_{rand}",
})
lA = c.post("/api/v1/auth/login", json={"username": f"atA_{rand}", "password": "testpass123"})
ta = lA.json()["access_token"]

rB = c.post("/api/v1/auth/register", json={
    "username": f"atB_{rand}", "email": f"{rand}b@atk.com", "password": "testpass123",
    "full_name": "AtkB", "org_name": f"AtkOrgB_{rand}",
})
lB = c.post("/api/v1/auth/login", json={"username": f"atB_{rand}", "password": "testpass123"})
tb = lB.json()["access_token"]

with SessionLocal() as db:
    orgs = db.execute(select(Organization)).scalars().all()
    orgA = next(o for o in orgs if o.name == f"AtkOrgA_{rand}")
    orgB = next(o for o in orgs if o.name == f"AtkOrgB_{rand}")
    brandA = Brand(name=f"BrandA_{rand}", slug=f"branda-{rand}", org_id=orgA.id, status="active")
    brandB = Brand(name=f"BrandB_{rand}", slug=f"brandb-{rand}", org_id=orgB.id, status="active")
    db.add_all([brandA, brandB]); db.commit()
    db.refresh(brandA); db.refresh(brandB)
    brandA_id = str(brandA.id)
    brandB_id = str(brandB.id)
    orgA_id = str(orgA.id)
    orgB_id = str(orgB.id)

print(f"brandA={brandA_id} (OrgA)")
print(f"brandB={brandB_id} (OrgB)")
print(f"orgB={orgB_id}")

hA = {"Authorization": f"Bearer {ta}"}
hB = {"Authorization": f"Bearer {tb}"}

# —— 15 场景 ——
results = []
def t(name, desc, resp, expect_block=True):
    s = resp.status_code
    blocked = s in (401, 403)
    ok = blocked if expect_block else (s == 200)
    tag = ("✅ BLOCKED" if blocked else "❌ PASS-THRU" if expect_block else "✅ ALLOWED") if ok else "❌ UNEXPECTED"
    results.append((name, desc, s, tag, resp.text[:150]))
    return ok

print("\n=== 路径 brand_id 隔离 ===")
t("S1", "A GET /brands/B (path)", c.get(f"/api/v1/brands/{brandB_id}", headers=hA))
t("S2", "A PATCH /brands/B (path)", c.patch(f"/api/v1/brands/{brandB_id}", headers=hA, json={"name": "Hack"}))
t("S3", "A GET /brands/A (合法访问)", c.get(f"/api/v1/brands/{brandA_id}", headers=hA), expect_block=False)

print("\n=== Query / Body 绕过 ===")
t("S4", "A GET /competitors/compare?brand_id=B", c.get("/api/v1/competitors/compare", headers=hA, params={"brand_id": brandB_id}))
t("S5", "A POST /knowledge/search body brand_id=B", c.post("/api/v1/knowledge/search", headers=hA, json={"brand_id": brandB_id, "query": "test"}))
t("S6", "A POST /competitors body brand_id=B", c.post("/api/v1/competitors", headers=hA, json={"brand_id": brandB_id, "name": "Hack"}))

print("\n=== 匿名 / 无效 Token ===")
t("S7", "Anonymous GET /brands/A", c.get(f"/api/v1/brands/{brandA_id}"))
t("S8", "Bearer garbage GET /brands/A", c.get(f"/api/v1/brands/{brandA_id}", headers={"Authorization": "Bearer garbage.token.here"}))

print("\n=== 跨组织 RBAC ===")
t("S9", "A POST /rbac/teams body org_id=orgB (跨 org 创建 Team)", c.post("/api/v1/rbac/teams", headers=hA, json={"name": "HackTeam", "org_id": orgB_id}))
t("S10", "A POST /rbac/teams body org_id=orgA (合法在本 org 创建)", c.post("/api/v1/rbac/teams", headers=hA, json={"name": "LegitTeam", "org_id": orgA_id}), expect_block=False)

print("\n=== Public 端点不应被拦 ===")
t("S11", "Anonymous /health (public)", c.get("/health"), expect_block=False)
t("S12", "Anonymous /api/v1/auth/login (public)", c.post("/api/v1/auth/login", json={"username": f"atA_{rand}", "password": "testpass123"}), expect_block=False)

print("\n=== Brand 级 RBAC 成员管理 ===")
# A 尝试给 B 品牌加成员（brand_manager 或 org_admin 才能加）
# brandB 在 orgB，A 是 orgA 的 org_admin，不应该能改 brandB 的成员
t("S13", "A POST /rbac/brands/B/members body user_id=A_id (跨品牌加成员)", c.post(f"/api/v1/rbac/brands/{brandB_id}/members", headers=hA, json={"user_id": lA.json().get("user_id") or rA.json().get("user_id", str(uuid.uuid4())), "role_code": "content_editor"}))

print("\n=== 内容创建 body brand_id ===")
t("S14", "A POST /content body brand_id=B", c.post("/api/v1/content", headers=hA, json={"brand_id": brandB_id, "title": "Hack", "content_body": "x", "content_type": "article"}))

print("\n=== 跨组织 visibility ===")
t("S15", "A GET /rbac/organizations (org list 应允许，但 detail 要 scope)", c.get("/api/v1/rbac/organizations", headers=hA), expect_block=False)

# —— 汇总 ——
print(f"\n{'='*60}")
total = len(results)
vulns = [r for r in results if r[3].startswith("❌")]
blocked = sum(1 for r in results if "BLOCKED" in r[3] or "ALLOWED" in r[3])
print(f"✅ 通过: {blocked}/{total}")
print(f"❌ 漏洞: {len(vulns)}/{total}")
if vulns:
    print("\n⚠️  漏洞列表:")
    for n, d, s, t, b in vulns:
        print(f"  [{n}] {d} → {s}: {b[:120]}")
else:
    print("\n🎉 全部 15 场景已验证拦截！无越权漏洞！")
print(f"✅ RBAC_STRICT=true 生产模式")
