"""Simple static audit: read all router .py files and list every @router.<METHOD> call."""
from __future__ import annotations

import os
import re
import csv

ROUTERS_DIR = r"d:\Brand AI Growth Engine\backend\app\routers"

results = []

for fname in sorted(os.listdir(ROUTERS_DIR)):
    if not fname.endswith(".py") or fname.startswith("_"):
        continue
    fpath = os.path.join(ROUTERS_DIR, fname)
    router_name = fname.replace(".py", "")

    with open(fpath, "r", encoding="utf-8") as f:
        text = f.read()

    # Find all @router.<METHOD>("/path" or '/path'
    pattern = r'@router\.(get|post|put|delete|patch|options)\(\s*["\']([^"\']+)["\']'
    for m in re.finditer(pattern, text):
        method = m.group(1).upper()
        path = m.group(2)

        # Check if this endpoint has require_* decorators
        # Look at the 5 lines BEFORE the @router line
        pos = m.start()
        before = text[max(0, pos-500):pos]
        has_require_role = "require_role" in before
        has_require_perm = "require_permission" in before
        has_depends_role = "Depends(require_role" in before or "dependencies=[Depends(require_role" in before or "dependencies=[Depends(require_permission" in before

        # Check if path contains {something_id} (UUID brand/product/etc)
        has_id_param = "{" in path and "}" in path
        id_params = re.findall(r'\{([^}]+)\}', path)

        is_public = any(path.startswith(p) for p in [
            "/health", "/ready", "/live",
            "/api/v1/auth/register", "/api/v1/auth/login", "/api/v1/auth/refresh",
        ])
        is_plan = path.startswith("/api/v1/plans")

        results.append({
            "method": method,
            "path": path,
            "router": router_name,
            "id_params": ", ".join(id_params),
            "has_require_role": has_require_role or has_depends_role,
            "has_require_perm": has_require_perm or has_depends_role,
            "is_public": is_public or is_plan,
            "path_in_url": "uuid" in path.lower() or any("uuid" in ip.lower() for ip in id_params),
        })

results.sort(key=lambda r: (r["path"], r["method"]))

# Write CSV
out = r"d:\Brand AI Growth Engine\backend\scripts\audit_routes.csv"
with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["method", "path", "router", "id_params", "has_require_role", "has_require_perm", "is_public"])
    for r in results:
        w.writerow([r["method"], r["path"], r["router"], r["id_params"],
                    "Y" if r["has_require_role"] else "",
                    "Y" if r["has_require_perm"] else "",
                    "Y" if r["is_public"] else ""])

print(f"Total endpoints: {len(results)}")
print(f"With require_role: {sum(1 for r in results if r['has_require_role'])}")
print(f"With require_permission: {sum(1 for r in results if r['has_require_perm'])}")
print(f"Public (no check needed): {sum(1 for r in results if r['is_public'])}")
print(f"Business (need BrandAccessMiddleware + may need fine-grained): {sum(1 for r in results if not r['is_public'])}")
print(f"Gap: {sum(1 for r in results if not r['is_public'] and not r['has_require_role'] and not r['has_require_perm'])} business endpoints have NO fine-grained permission check")
print(f"CSV: {out}")
print("\n=== ALL NON-PUBLIC ENDPOINTS ===")
for r in results:
    if not r["is_public"]:
        tag = ""
        if r["has_require_role"]: tag += " [ROLE]"
        if r["has_require_perm"]: tag += " [PERM]"
        if not tag: tag = " [NO_CHECK]"
        print(f"  {r['method']:6s} {r['path']:55s} [{r['router']:20s}] {tag}")
