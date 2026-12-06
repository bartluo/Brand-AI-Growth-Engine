"""端到端验证：真实 HTTP 请求 (httpx)。"""
import httpx, uuid, json

API = "http://127.0.0.1:8000"
rand = uuid.uuid4().hex[:6]

print("=" * 55)
print("Brand AI Growth Engine — 本地端到端验证")
print("=" * 55)

with httpx.Client(timeout=10.0) as c:
    r = c.get(f"{API}/health")
    print(f"\n1. GET /health              → {r.status_code} {r.json()}")
    assert r.status_code == 200

    r = c.post(f"{API}/api/v1/auth/register", json={
        "username": f"e2e_{rand}", "email": f"{rand}@e2e.local",
        "password": "testpass123", "full_name": "E2E User",
        "org_name": f"E2E Org_{rand}",
    })
    print(f"2. POST /auth/register      → {r.status_code}")
    assert r.status_code == 200, r.text
    ta = r.json()["access_token"]
    print(f"    access_token: {ta[:40]}...")

    r = c.post(f"{API}/api/v1/auth/login", json={
        "username": f"e2e_{rand}", "password": "testpass123",
    })
    print(f"\n3. POST /auth/login         → {r.status_code}")
    assert r.status_code == 200
    ta = r.json()["access_token"]
    h = {"Authorization": f"Bearer {ta}"}

    r = c.get(f"{API}/api/v1/brands", headers=h)
    print(f"\n4. GET /brands (JWT)        → {r.status_code}")
    data = r.json()
    print(f"    品牌总数: {data.get('total', data.get('count', '?'))}")

    r = c.post(f"{API}/api/v1/brands", headers=h, json={
        "name": f"E2E Brand {rand}", "slug": f"e2e-brand-{rand}",
    })
    print(f"\n5. POST /brands             → {r.status_code}")
    if r.status_code in (200, 201):
        brand_id = r.json()["id"]
        print(f"    brand_id = {brand_id}")
    else:
        print(f"    body = {r.text[:300]}")
        brand_id = None

    if brand_id:
        r = c.get(f"{API}/api/v1/brands/{brand_id}", headers=h)
        print(f"\n6. GET /brands/{{id}}       → {r.status_code} name={r.json().get('name','')}")

    r = c.get(f"{API}/api/v1/plans")
    print(f"\n7. GET /api/v1/plans        → {r.status_code} (public)")
    assert r.status_code == 200

    r = c.get(f"{API}/openapi.json")
    print(f"8. GET /openapi.json        → {r.status_code} (size={len(r.text)}B)")

    # RBAC 隔离测试
    rand2 = uuid.uuid4().hex[:6]
    c.post(f"{API}/api/v1/auth/register", json={
        "username": f"other_{rand2}", "email": f"{rand2}@other.local",
        "password": "testpass123", "full_name": "Other",
        "org_name": f"OtherOrg_{rand2}",
    })
    r2 = c.post(f"{API}/api/v1/auth/login", json={
        "username": f"other_{rand2}", "password": "testpass123",
    })
    ta2 = r2.json()["access_token"]

    if brand_id:
        r = c.get(f"{API}/api/v1/brands/{brand_id}",
                  headers={"Authorization": f"Bearer {ta2}"})
        print(f"\n9. RBAC 隔离 (other 读 our brand) → {r.status_code}")
        print(f"    body: {r.text[:200]}")
        if r.status_code == 403:
            print("    ✅ 拦截成功！RBAC 隔离生效")
        elif r.status_code == 200:
            print("    ❌ 漏洞：其他用户可读我们的品牌")

    print("\n" + "=" * 55)
    print("✅ 端到端验证完成！")
    print("=" * 55)
