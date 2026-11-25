"""阶段 6 端到端验收：真实信源检查 + 竞品档案 + 对比报告 + 历史快照。

需要本地授权夹具站运行于 127.0.0.1:8765（脚本自动启动）。
"""
from __future__ import annotations

import http.server
import json
import socketserver
import sys
import threading
import time
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[2]
SITE_DIR = ROOT / "tests" / "fixtures" / "site"
PORT = 8765
BRAND_ID = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SITE_DIR), **kwargs)

    def log_message(self, *args):
        pass


def main() -> None:
    server = socketserver.TCPServer(("127.0.0.1", PORT), QuietHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    report: dict = {"steps": []}
    try:
        with httpx.Client(base_url=BASE, timeout=60) as client:
            # 1. 建立真实信源（本地授权媒体夹具页）
            source = client.post("/api/v1/authority-sources", json={
                "brand_id": BRAND_ID,
                "name": "行业媒体测试报道",
                "url": f"http://127.0.0.1:{PORT}/press.html",
                "source_type": "media",
                "trust_level": 0.8,
                "notes": "M06 验收授权夹具页",
            }).json()
            source_id = source["id"]

            # 2. 两次公开页面检查，形成历史
            check1 = client.post(f"/api/v1/authority-sources/{source_id}/check").json()
            check2 = client.post(f"/api/v1/authority-sources/{source_id}/check").json()
            assert check1["page_alive"] is True
            assert check1["mentioned"] is True
            assert check1["has_brand_link"] is True
            assert check1["evidence"]["brand_hits"], "应命中品牌名"
            report["steps"].append({
                "step": "信源公开页面检查",
                "alive": check1["page_alive"],
                "mentioned": check1["mentioned"],
                "product_mentioned": check1["product_mentioned"],
                "brand_link": check1["has_brand_link"],
                "evidence": check1["evidence"],
            })
            history = client.get(f"/api/v1/authority-sources/{source_id}/checks").json()
            assert len(history) >= 2
            report["steps"].append({"step": "检查历史", "records": len(history)})

            # 3. 失效页面检查（404 也要如实记录）
            dead = client.post("/api/v1/authority-sources", json={
                "brand_id": BRAND_ID,
                "name": "已失效信源",
                "url": f"http://127.0.0.1:{PORT}/not-exist.html",
                "source_type": "other",
            }).json()
            dead_check = client.post(
                f"/api/v1/authority-sources/{dead['id']}/check"
            ).json()
            assert dead_check["page_alive"] is False
            assert dead_check["status_code"] == 404
            report["steps"].append({"step": "失效页面如实记录", "status_code": dead_check["status_code"]})

            # 4. 建立两个竞品
            comp_a = client.post("/api/v1/competitors", json={
                "brand_id": BRAND_ID,
                "name": "竞品增长平台A",
                "positioning": "一站式 SEO/GEO 平台",
                "target_users": "中大型企业市场部",
                "features": ["关键词监测", "内容生成", "竞品分析"],
                "pricing": {"plans": [{"name": "pro", "price": 599}]},
                "content_themes": ["SEO 教程", "关键词研究"],
                "public_sources": [{"title": "公开报道", "url": f"http://127.0.0.1:{PORT}/press.html"}],
            }).json()
            comp_b = client.post("/api/v1/competitors", json={
                "brand_id": BRAND_ID,
                "name": "竞品AI监测B",
                "positioning": "轻量 AI 提及监测工具",
                "target_users": "独立开发者",
                "features": ["AI提及监测", "告警"],
                "pricing": {"plans": [{"name": "starter", "price": 99}]},
                "content_themes": ["AI 监测周报"],
            }).json()

            # 5. 更新竞品产生快照
            client.patch(f"/api/v1/competitors/{comp_b['id']}", json={
                "features": ["AI提及监测", "告警", "趋势图"],
            })
            snap_history = client.get(f"/api/v1/competitors/{comp_b['id']}/history").json()
            assert len(snap_history) >= 2

            # 6. 对比报告（含 AI 共现）
            comparison = client.get(
                f"/api/v1/competitors/compare?brand_id={BRAND_ID}"
            ).json()
            assert len(comparison["competitors"]) >= 2
            comp_a_report = next(c for c in comparison["competitors"] if c["name"] == "竞品增长平台A")
            assert "features" in comp_a_report and "ai_cooccurrence" in comp_a_report
            assert comp_a_report["features"]["shared"] or comp_a_report["features"]["brand_only"]
            assert "sample_size" in comp_a_report["ai_cooccurrence"]
            report["steps"].append({
                "step": "竞品对比报告",
                "competitors": len(comparison["competitors"]),
                "brand_features": comparison["brand_feature_count"],
                "ai_samples": comp_a_report["ai_cooccurrence"]["sample_size"],
                "feature_sample": comp_a_report["features"],
            })

            # 7. 越界 URL 防护（私网外的非法/越域仍按 SSRF 规则）
            blocked = client.post("/api/v1/authority-sources", json={
                "brand_id": BRAND_ID,
                "name": "内网地址",
                "url": "http://169.254.169.254/latest/meta-data",
                "source_type": "other",
            })
            report["steps"].append({"step": "信源可登记（检查时才触发 SSRF）", "created": blocked.status_code == 201})

    finally:
        server.shutdown()

    out = ROOT / "storage" / "e2e_phase6_result.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n报告已写入: {out}")


if __name__ == "__main__":
    main()
