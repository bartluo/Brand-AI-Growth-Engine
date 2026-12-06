"""P0 验证脚本：register / login / refresh / 品牌归属"""
import json
import time
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8001"


def http(method, path, body=None, headers=None):
    url = BASE + path
    data = json.dumps(body).encode() if body else None
    req = urllib.request.Request(url, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except Exception:
            return e.code, {}


ts = time.strftime("%Y%m%d%H%M%S")
uname = f"test_p0fix_{ts}"

# 1. register
code, data = http("POST", "/api/v1/auth/register", {
    "username": uname,
    "email": f"{uname}@test.local",
    "password": "TestP0Fix12345",
    "org_name": f"P0FixTestOrg_{ts}",
})
print(f"[1] register: HTTP {code}")
if code == 200:
    token = data.get("access_token", "")
    print(f"    access_token len={len(token)}, refresh len={len(data.get('refresh_token',''))}")
else:
    print(f"    body: {data}")
    raise SystemExit("register failed")

# 2. login
code, data = http("POST", "/api/v1/auth/login", {
    "username": uname, "password": "TestP0Fix12345",
})
print(f"[2] login: HTTP {code}")
if code == 200:
    token = data.get("access_token", "")
    print(f"    access_token len={len(token)}")
else:
    print(f"    body: {data}")
    raise SystemExit("login failed")

auth = {"Authorization": f"Bearer {token}"}

# 3. refresh
r_tok = data.get("refresh_token", "")
code, data = http("POST", "/api/v1/auth/refresh", {"refresh_token": r_tok})
print(f"[3] refresh: HTTP {code}")
if code == 200:
    print(f"    new access_token len={len(data.get('access_token',''))}")
else:
    print(f"    body: {data}")

# 4. me
code, data = http("GET", "/api/v1/auth/me", headers=auth)
print(f"[4] /me: HTTP {code}")
if code == 200:
    print(f"    user={data.get('user',{}).get('username')}, roles={data.get('roles')}, brands={data.get('accessible_brands_count')}")
else:
    print(f"    body: {data}")

# 5. create brand
slug = f"p0fix-brand-{ts}"
code, data = http("POST", "/api/v1/brands", {
    "name": f"P0 Fix Brand {ts}", "slug": slug,
    "keywords": ["test"], "contact": {}, "social_links": {},
}, headers=auth)
print(f"[5] create brand: HTTP {code}")
if code in (200, 201):
    bid = data.get("id", "")
    print(f"    brand_id={bid}, org_id={data.get('org_id')}")
else:
    print(f"    body: {data}")
    raise SystemExit("create brand failed")

# 6. GET own brand
code, data = http("GET", f"/api/v1/brands/{bid}", headers=auth)
print(f"[6] GET own brand: HTTP {code}")
if code == 200:
    print(f"    name={data.get('name')}, org_id={data.get('org_id')}")
else:
    print(f"    body: {data}")
    raise SystemExit(f"GET own brand returned {code} — P0 brand isolation still broken")

# 7. duplicate register (409, not 500)
code, data = http("POST", "/api/v1/auth/register", {
    "username": uname,
    "email": f"{uname}@test.local",
    "password": "TestP0Fix12345",
})
print(f"[7] duplicate register: HTTP {code} (expect 409)")
if code == 409:
    print("    PASS — 409 Conflict (not 500)")
else:
    print(f"    body: {data}")

print("\n=== P0 verification complete ===")
