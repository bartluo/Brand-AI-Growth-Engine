"""导出全量端点 → 守卫（权限码/角色/认证）矩阵 JSON，供交付文档引用。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.main import app  # noqa: E402

PUBLIC_PREFIXES = (
    "/health", "/ready", "/docs", "/redoc", "/openapi.json",
    "/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/refresh",
)

out = {"public": [], "guarded": []}


def _walk(dependant, guards: list):
    for sub in dependant.dependencies:
        g = getattr(sub.call, "guard", None)
        if g:
            guards.append({"kind": g[0], "value": list(g[1]) if len(g) > 1 else []})
        _walk(sub, guards)


for route in app.routes:
    methods = getattr(route, "methods", None)
    path = getattr(route, "path", "")
    if not methods or "HEAD" in [m for m in methods]:
        continue
    entry = {"methods": sorted(methods), "path": path, "tags": getattr(route, "tags", [])}
    if path.startswith(PUBLIC_PREFIXES):
        out["public"].append(entry)
        continue
    guards = []
    _walk(route.dependant, guards)
    entry["guards"] = guards
    out["guarded"].append(entry)

with open(Path(__file__).parent / "_endpoint_guard_matrix.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print(f"public={len(out['public'])} guarded={len(out['guarded'])} total={len(out['public']) + len(out['guarded'])}")
