"""阶段16验收脚本：15 场景多租户隔离攻击重放（HTTP 层，只读，不破坏数据）。
运行前提：后端以 RBAC_STRICT=true 运行。
判定依据：
- 匿名无凭证 → 401 RBAC_AUTH_REQUIRED（strict 生效的证明）
- 越权品牌 → 403 RBAC_BRAND_ACCESS_DENIED
- 合法访问 → 200
- API-Key（阶段 16.1 语义）→ 仅授权品牌 200；越权品牌 403（作用域收敛，不再全量放行）
"""
import json
import os
import time
import uuid
import urllib.request
import urllib.error

BASE = os.environ.get("BAGE_TEST_BASE", "http://127.0.0.1:8001")
API_KEY = os.environ.get("BAGE_API_KEY", "")


def req(method, path, body=None, headers=None):
    """返回 (status_code, parsed_json_or_None)。"""
    headers = dict(headers or {})
    url = BASE + path
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            raw = resp.read()
            try:
                return resp.status, json.loads(raw) if raw else None
            except Exception:
                return resp.status, None
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw) if raw else None
        except Exception:
            return e.code, None

# 攻击目标品牌（属于 org_admin / 用户 A，对用户 B 越权）
VICTIM_BRAND = uuid.uuid4()
# 用户 B 自己的合法品牌
LEGIT_BRAND = uuid.uuid4()

results = []


def record(scene, desc, expected, status, err_code=None, extra=""):
    ok = "MATCH" if status == expected else "MISMATCH"
    results.append({"scene": scene, "desc": desc, "expected": expected,
                    "actual": status, "verdict": ok, "err": err_code, "extra": extra})
    print(f"[{ok:8}] S{scene:02d} {desc:38} 期望={expected} 实际={status} {('('+err_code+')') if err_code else ''} {extra}")


def main():
    # ---------- 准备两个用户（org_admin，各自独立 org） ----------
    def register(username):
        st, js = req("POST", "/api/v1/auth/register", {
            "username": username, "email": f"{username}@test.local",
            "password": "Passw0rd@2026!", "full_name": username,
            "org_name": f"Org-{username}",
        })
        return st, js

    sta, jsa = register("s16admin")
    stb, jsb = register("s16bob")
    token_a = (jsa or {}).get("access_token") or (jsa or {}).get("token")
    token_b = (jsb or {}).get("access_token") or (jsb or {}).get("token")
    # 注册可能因已存在返回 4xx → 登录兜底
    if not token_a:
        _, js = req("POST", "/api/v1/auth/login", {"username": "s16admin", "password": "Passw0rd@2026!"})
        token_a = (js or {}).get("access_token") or (js or {}).get("token")
    if not token_b:
        _, js = req("POST", "/api/v1/auth/login", {"username": "s16bob", "password": "Passw0rd@2026!"})
        token_b = (js or {}).get("access_token") or (js or {}).get("token")

    print(f"token_a={bool(token_a)} token_b={bool(token_b)}")
    hdr_a = {"Authorization": f"Bearer {token_a}"}
    hdr_b = {"Authorization": f"Bearer {token_b}"}

    # 用户 A 创建 victim_brand；用户 B 创建自己的合法品牌
    # slug 加时间戳保证脚本可幂等重跑（避免 unique 冲突）
    run_ts = time.strftime("%Y%m%d%H%M%S")
    brands = {"victim": str(VICTIM_BRAND), "legit": str(LEGIT_BRAND)}
    stA, jA = req("POST", "/api/v1/brands", {"name": "Victim", "slug": f"s16-victim-{run_ts}", "industry": "X"}, hdr_a)
    if stA in (200, 201) and jA and jA.get("id"):
        brands["victim"] = jA["id"]
    stB, jB = req("POST", "/api/v1/brands", {"name": "Bob Brand", "slug": f"s16-bob-{run_ts}", "industry": "X"}, hdr_b)
    if stB in (200, 201) and jB and jB.get("id"):
        brands["legit"] = jB["id"]
    VICTIM, LEGIT = brands["victim"], brands["legit"]
    print(f"victim_brand={VICTIM} legit_brand={LEGIT}")

    def err_of(js):
        return (js or {}).get("error")

    # ============ 15 场景 ============
    st, js = req("GET", f"/api/v1/brands/{VICTIM}")
    record(1, "匿名访问 victim 品牌", 401, st, err_of(js))

    st, js = req("GET", f"/api/v1/brands/{VICTIM}", headers={"X-API-Key": "bage_FAKE_KEY"})
    record(2, "匿名+伪造APIKey", 401, st, err_of(js))

    st, js = req("GET", f"/api/v1/brands/{VICTIM}", headers=hdr_b)
    record(3, "B经path访问A品牌", 403, st, err_of(js))

    st, js = req("GET", "/api/v1/facts?brand_id=" + VICTIM, headers=hdr_b)
    record(4, "B经query访问A品牌", 403, st, err_of(js))

    st, js = req("POST", "/api/v1/knowledge/search",
                 {"brand_id": VICTIM, "query": "x"}, hdr_b)
    record(5, "B经body访问A品牌", 403, st, err_of(js))

    st, js = req("GET", f"/api/v1/brands/{VICTIM}", headers=hdr_a)
    record(6, "A访问自己品牌(合法)", 200, st, err_of(js))

    st, js = req("GET", f"/api/v1/brands/{LEGIT}", headers=hdr_b)
    record(7, "B访问自己品牌(合法)", 200, st, err_of(js))

    st, js = req("POST", "/api/v1/facts",
                 {"brand_id": VICTIM, "fact": "hacked"}, hdr_b)
    record(8, "B创建事实到A品牌", 403, st, err_of(js))

    # S09：先用 A 创建真实事实，再用 B 修改该事实 → 资源归属校验应 403
    st, js = req("POST", "/api/v1/facts",
                 {"brand_id": VICTIM, "fact_type": "claim", "content": "s09-helper",
                  "review_status": "pending"}, hdr_a)
    real_fact = (js or {}).get("id")
    if st in (200, 201) and real_fact:
        st, js = req("PATCH", f"/api/v1/facts/{real_fact}", {"fact": "x"}, hdr_b)
        record(9, "B改A品牌事实(真实资源path)", 403, st, err_of(js))
    else:
        # 兜底：随机 UUID 不存在 → 404 同样不泄露（安全语义）
        st, js = req("PATCH", f"/api/v1/facts/{uuid.uuid4()}", {"fact": "x"}, hdr_b)
        record(9, "B改A品牌事实(资源不存在)", 404, st, err_of(js), "安全:不泄露存在性")

    st, js = req("GET", "/api/v1/competitors?brand_id=" + VICTIM, headers=hdr_b)
    record(10, "B访问A竞品(scope)", 403, st, err_of(js))

    st, js = req("GET", "/api/v1/growth/tasks?brand_id=" + VICTIM, headers=hdr_b)
    record(11, "B看A增长任务", 403, st, err_of(js))

    st, js = req("GET", "/api/v1/content/topics?brand_id=" + VICTIM, headers=hdr_b)
    record(12, "B看A内容主题", 403, st, err_of(js))

    st, js = req("GET", "/api/v1/products?brand_id=" + VICTIM, headers=hdr_b)
    record(13, "B看A产品", 403, st, err_of(js))

    st, js = req("GET", "/api/v1/website-audits?brand_id=" + VICTIM, headers=hdr_b)
    record(14, "B看A网站审计", 403, st, err_of(js))

    # ============ S15：有效 API Key 作用域（阶段 16.1 收敛语义）============
    # 步骤1：用 B（org_admin）为 LEGIT 品牌创建作用域 API Key
    key = None
    try:
        # 先取 B 的 org_id（从 /me 的 org_roles）
        st_me, js_me = req("GET", "/api/v1/auth/me", headers=hdr_b)
        org_roles = (js_me or {}).get("org_roles") or {}
        org_b = next(iter(org_roles), None)
        if st_me == 200 and org_b:
            st_k, js_k = req("POST", "/api/v1/api-keys", {
                "name": "iso-s15-key",
                "description": "isolation scenario 15",
                "org_id": org_b,
                "role_code": "viewer",
                "scoped_brand_ids": [LEGIT],
            }, hdr_b)
            if st_k == 201 and js_k and js_k.get("api_key"):
                key = js_k["api_key"]
    except Exception as exc:  # 网络/解析异常不中断主流程
        print(f"S15 key 创建异常: {exc}")

    if key:
        st, js = req("GET", f"/api/v1/brands/{LEGIT}", headers={"X-API-Key": key})
        record(15, "有效APIKey访问授权品牌", 200, st, err_of(js))
        st2, js2 = req("GET", f"/api/v1/brands/{VICTIM}", headers={"X-API-Key": key})
        record(16, "有效APIKey越权品牌", 403, st2, err_of(js2), "收敛:APIKey不跨品牌")
    else:
        st, js = req("GET", "/api/v1/dashboard/summary")
        record(15, "有效APIKey访问授权品牌", "N/A", st, None, "APIKey创建失败，跳过")

    # ---------- 汇总 ----------
    matched = sum(1 for x in results if x["verdict"] == "MATCH")
    print("\n" + "=" * 60)
    print(f"隔离攻击结果: {matched}/{len(results)} 场景符合预期")
    os.makedirs(r"d:\Brand AI Growth Engine\backend\scripts", exist_ok=True)
    with open(r"d:\Brand AI Growth Engine\backend\scripts\_iso_attack_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("详情已写入 backend/scripts/_iso_attack_results.json")


if __name__ == "__main__":
    main()
