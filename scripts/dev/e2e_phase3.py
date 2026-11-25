"""阶段 3 端到端验收：对本地授权夹具站点做真实抓取、诊断、保存与历史对比。"""
from __future__ import annotations

import http.server
import json
import socketserver
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[2]
SITE_DIR = ROOT / "tests" / "fixtures" / "site"
PORT = 8765


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SITE_DIR), **kwargs)

    def log_message(self, *args):  # 静默访问日志
        pass


def start_server() -> socketserver.TCPServer:
    server = socketserver.TCPServer(("127.0.0.1", PORT), QuietHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def main() -> None:
    server = start_server()
    report: dict = {"steps": []}
    try:
        with httpx.Client(base_url=BASE, timeout=60) as client:
            ready = client.get("/ready").json()
            assert ready["status"] == "ok"
            report["steps"].append({"step": "就绪检查", "result": ready})

            suffix = uuid.uuid4().hex[:8]
            brand = client.post(
                "/api/v1/brands",
                json={"name": f"M04验收品牌-{suffix}", "slug": f"m04-{suffix}"},
            ).json()
            brand_id = brand["id"]

            target = f"http://127.0.0.1:{PORT}/index.html"
            audit_ids = []
            for run_no in (1, 2):
                created = client.post(
                    "/api/v1/website-audits",
                    json={"brand_id": brand_id, "target_url": target, "max_depth": 1, "max_pages": 10},
                )
                created.raise_for_status()
                audit_id = created.json()["id"]
                audit_ids.append(audit_id)

                final = None
                for _ in range(40):
                    time.sleep(2)
                    final = client.get(f"/api/v1/website-audits/{audit_id}").json()
                    if final["status"] in {"succeeded", "failed"}:
                        break
                assert final and final["status"] == "succeeded", f"审计失败: {final}"
                report["steps"].append({
                    "step": f"第{run_no}次真实审计",
                    "audit_id": audit_id,
                    "score": final["score"],
                    "breakdown": final["score_breakdown"],
                })

            pages = client.get(f"/api/v1/website-audits/{audit_ids[-1]}/pages").json()
            history = client.get(f"/api/v1/website-audits/history?brand_id={brand_id}").json()
            latest = client.get(f"/api/v1/website-audits/{audit_ids[-1]}").json()
            report_data = latest["report"]

            # 验收断言
            assert len(pages) == 2, f"应抓取首页+关于页，实际 {len(pages)}"
            assert report_data["sitemap"]["exists"] is True
            assert report_data["llms_txt"]["exists"] is True
            assert "experimental_note" in report_data["llms_txt"]
            bots = {b["user_agent"]: b for b in report_data["robots"]["bots"]}
            assert len(bots) == 6
            assert bots["GPTBot"]["allowed"] is False and bots["GPTBot"]["purpose"] == "training"
            assert bots["ChatGPT-User"]["purpose"] == "user_triggered"
            assert len(latest["score_breakdown"]) == 5
            assert all(i["reason"] and i["advice"] for i in report_data["issues"])
            assert len(history) == 2, "历史对比需包含两次成功审计"

            report["steps"].append({
                "step": "页面与历史",
                "pages": [{"url": p["url"], "status": p["status_code"], "title": p["title"]} for p in pages],
                "history_scores": [h["score"] for h in history],
                "issues_count": len(report_data["issues"]),
                "render_check": report_data["render_check"],
            })
    finally:
        server.shutdown()

    out = ROOT / "storage" / "e2e_phase3_result.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n报告已写入: {out}")


if __name__ == "__main__":
    main()
