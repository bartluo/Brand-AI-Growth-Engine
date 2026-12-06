"""Stage 16 Task 1b：深度审计 — 分类端点 + 检查隔离机制。

三类：
A. 有 brand_id UUID 在 path → BrandAccessMiddleware 覆盖
B. 无 brand_id 但 query 里有 brand_id → 需中间件也检查 query 参数
C. 完全无 brand_id（list 端点） → 需看是否有其他隔离（user_id 关联？org_id 过滤？）
"""
from __future__ import annotations

import os, re, csv

ROUTERS_DIR = r"d:\Brand AI Growth Engine\backend\app\routers"

results = []

for fname in sorted(os.listdir(ROUTERS_DIR)):
    if not fname.endswith(".py") or fname.startswith("_"):
        continue
    fpath = os.path.join(ROUTERS_DIR, fname)
    router_name = fname.replace(".py", "")
    with open(fpath, "r", encoding="utf-8") as f:
        text = f.read()

    # 同时看路由前缀（include_router 时的 prefix）
    prefix = ""
    # 看 router = APIRouter(prefix="/xxx")
    m = re.search(r'APIRouter\([^)]*prefix\s*=\s*["\']([^"\']+)["\']', text)
    if m: prefix = m.group(1)

    for m in re.finditer(r'@router\.(get|post|put|delete|patch)\(\s*["\']([^"\']+)["\']', text):
        method = m.group(1).upper()
        path = prefix + m.group(2)

        pos = m.start()
        before = text[max(0, pos-800):pos]
        full = text[max(0, pos-2000):min(len(text), pos+2000)]

        # 检查函数签名里有没有 brand_id 参数
        func_match = re.search(r'def\s+\w+\(([^)]*)\)\s*:', full)
        func_params = func_match.group(1) if func_match else ""
        has_brand_id_in_params = "brand_id" in func_params

        # 检查 query 参数
        query_params = re.findall(r'(\w+)\s*:\s*uuid\.UUID\s*=\s*Query\(', full)
        query_params += re.findall(r'(\w+)\s*:\s*Optional\[uuid\.UUID\]\s*=\s*Query\(', full)
        has_brand_in_query = any("brand" in q.lower() for q in query_params)

        # 检查是否在 SQL 里过滤 brand_id（db.query().filter(Model.brand_id ==)
        has_db_filter = "brand_id" in full and ("filter(" in full or "where(" in full or "Brand.id ==" in full)

        # 分类
        category = "UNKNOWN"
        has_brand_uuid = "{brand_id}" in path or path.count("{") > 0
        if any(path.startswith(p) for p in [
            "/api/v1/health", "/api/v1/auth", "/health", "/ready", "/api/v1/plans"
        ]):
            category = "PUBLIC"
        elif has_brand_uuid or has_brand_id_in_params:
            category = "A-UUID_IN_PATH"
        elif has_brand_in_query:
            category = "B-BRAND_IN_QUERY"
        elif has_db_filter:
            category = "C-DB_FILTER"
        else:
            category = "D-NO_BRAND_FILTER"  # ⚠️ 危险！

        has_dep_role = "require_role" in before
        has_dep_perm = "require_permission" in before

        results.append({
            "method": method, "path": path, "router": router_name,
            "category": category,
            "dep_role": has_dep_role, "dep_perm": has_dep_perm,
            "risk": "HIGH" if category == "D-NO_BRAND_FILTER" else "MEDIUM" if category in ("B-BRAND_IN_QUERY",) else "LOW",
        })

# 输出 CSV
with open(r"d:\Brand AI Growth Engine\backend\scripts\audit_deep.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["method","path","router","category","dep_role","dep_perm","risk"])
    for r in sorted(results, key=lambda x: x["category"]+x["path"]):
        w.writerow([r["method"],r["path"],r["router"],r["category"],
                    "Y" if r["dep_role"] else "","Y" if r["dep_perm"] else "",r["risk"]])

# 统计
from collections import Counter
cats = Counter(r["category"] for r in results)
risks = Counter(r["risk"] for r in results)

print("=== CATEGORY DISTRIBUTION ===")
for cat, n in cats.most_common():
    print(f"  {cat:20s} {n:3d}")
print(f"\n=== RISK DISTRIBUTION ===")
for risk, n in risks.most_common():
    print(f"  {risk:10s} {n:3d}")
print(f"\n=== D-NO_BRAND_FILTER (HIGH RISK) ===")
for r in sorted([x for x in results if x["category"] == "D-NO_BRAND_FILTER"], key=lambda x: x["path"]):
    print(f"  {r['method']:6s} {r['path']:55s} [{r['router']:20s}]")
print(f"\n=== B-BRAND_IN_QUERY (MEDIUM) ===")
for r in sorted([x for x in results if x["category"] == "B-BRAND_IN_QUERY"], key=lambda x: x["path"]):
    print(f"  {r['method']:6s} {r['path']:55s} [{r['router']:20s}]")
