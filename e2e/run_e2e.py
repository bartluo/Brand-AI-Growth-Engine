"""Stage 17 Wave 2.1 — E2E 总编排器（只读测试设施，不改业务代码、不执行任何 Git 写操作）。

执行顺序：
1. preflight：前后端可达性、Playwright/chromium 版本、DB/Redis 健康（经后端 /ready）。
2. E2E-09 单元级文件名解析（test_09_filename_unit.py）。
3. 浏览器认证套件 browser_auth.py（E2E-01..05, 11, 12）。
4. 浏览器导出套件 browser_export.py（E2E-06..10）。
5. 汇总为 artifacts/e2e_results.json（敏感信息已脱敏）。
"""
from __future__ import annotations

import json
import platform
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import ARTIFACTS_DIR, BACKEND_BASE, FRONTEND_BASE, redact  # noqa: E402
import test_09_filename_unit  # noqa: E402
import browser_auth  # noqa: E402
import browser_export  # noqa: E402


def _probe(url: str) -> int | None:
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            return r.status
    except Exception:
        return None


def preflight() -> dict:
    info = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "frontend_base": FRONTEND_BASE,
        "backend_base": BACKEND_BASE,
        "frontend_login_status": _probe(f"{FRONTEND_BASE}/login"),
        "backend_ready_status": _probe(f"{BACKEND_BASE}/ready"),
    }
    try:
        from importlib.metadata import version as _pkg_version
        from playwright.sync_api import sync_playwright
        info["playwright_version"] = _pkg_version("playwright")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            info["chromium_version"] = browser.version
            info["chromium_executable"] = pw.chromium.executable_path
            browser.close()
    except Exception as exc:
        info["playwright_error"] = redact(str(exc))
    try:
        with urllib.request.urlopen(f"{BACKEND_BASE}/ready", timeout=8) as r:
            info["backend_ready_body"] = r.read().decode()
    except Exception as exc:
        info["backend_ready_error"] = redact(str(exc))
    return info


def main() -> int:
    print("== preflight ==", flush=True)
    env = preflight()
    print(json.dumps(env, ensure_ascii=False, indent=2), flush=True)
    if env.get("frontend_login_status") != 200 or env.get("backend_ready_status") != 200:
        print("PREFLIGHT FAILED: 前端或后端不可达，终止浏览器测试", flush=True)
        (ARTIFACTS_DIR / "e2e_results.json").write_text(
            json.dumps({"preflight": env, "results": []}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        return 2

    all_results: list[dict] = []

    # E2E-09 单元级
    print("\n== E2E-09 unit-level filename parsing ==", flush=True)
    unit_rows = test_09_filename_unit.run()
    unit_pass = sum(1 for x in unit_rows if x["passed"])
    all_results.append({
        "id": "E2E-09-UNIT",
        "title": "Content-Disposition 文件名解析（单元级，非浏览器）",
        "status": "PASS" if unit_pass == len(unit_rows) else "FAIL",
        "detail": f"{unit_pass}/{len(unit_rows)} 子用例通过",
        "evidence": [f"{x['case']}: {'PASS' if x['passed'] else 'FAIL'} "
                     f"got={x['actual']!r}" for x in unit_rows],
        "level": "unit",
    })

    # 浏览器认证套件
    print("\n== browser auth suite ==", flush=True)
    for res in browser_auth.run_all():
        d = res.to_dict()
        d["level"] = "browser"
        all_results.append(d)

    # 浏览器导出套件
    print("\n== browser export suite ==", flush=True)
    for res in browser_export.run_all():
        d = res.to_dict()
        d["level"] = "browser"
        all_results.append(d)

    summary = {"preflight": env, "results": all_results,
               "counts": {
                   "PASS": sum(1 for x in all_results if x["status"] == "PASS"),
                   "FAIL": sum(1 for x in all_results if x["status"] == "FAIL"),
                   "BLOCKED": sum(1 for x in all_results if x["status"] == "BLOCKED"),
                   "NOT_VERIFIED": sum(1 for x in all_results if x["status"] == "NOT_VERIFIED"),
                   "total": len(all_results),
               }}
    out = ARTIFACTS_DIR / "e2e_results.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n== SUMMARY ==", flush=True)
    print(json.dumps(summary["counts"], ensure_ascii=False), flush=True)
    print(f"results -> {out}", flush=True)
    return 0 if summary["counts"]["FAIL"] == 0 and summary["counts"]["BLOCKED"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
