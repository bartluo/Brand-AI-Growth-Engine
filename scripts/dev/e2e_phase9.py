"""阶段 9 全系统端到端：品牌→产品→事实→知识→官网→AI→内容→信源→任务→报告。

全程携带 API Key，真实调用运行中的服务；未实际执行的环节不标记通过。
"""
from __future__ import annotations

import http.server
import json
import socketserver
import sys
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from _http import auth_client  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SITE_DIR = ROOT / "tests" / "fixtures" / "site"
PORT = 8765
SOLO_BRAND = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(SITE_DIR), **kwargs)

    def log_message(self, *args):
        pass


def poll(client, url: str, key: str, ok_values, tries=60, wait=3):
    for _ in range(tries):
        data = client.get(url).json()
        if data.get(key) in ok_values:
            return data
        time.sleep(wait)
    raise TimeoutError(f"轮询超时: {url} -> {data.get(key)}")


def main() -> None:
    server = socketserver.TCPServer(("127.0.0.1", PORT), QuietHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    report: dict = {"steps": []}
    try:
        with auth_client() as client:
            # 1 品牌创建
            brand = client.post("/api/v1/brands", json={
                "name": f"阶段9验收-{uuid.uuid4().hex[:6]}",
                "slug": f"p9-{uuid.uuid4().hex[:8]}",
                "website_url": f"http://127.0.0.1:{PORT}",
            }).json()
            bid = brand["id"]
            report["steps"].append({"1_brand": bid})

            # 2 产品资料
            product = client.post("/api/v1/products", json={
                "brand_id": bid, "name": "阶段9测试产品",
                "description": "用于全链路验收的产品记录",
                "core_features": ["功能甲", "功能乙"], "status": "active",
            }).json()
            report["steps"].append({"2_product": product["id"]})

            # 3 品牌事实（已验证 + 待验证）
            fact = client.post("/api/v1/facts", json={
                "brand_id": bid, "product_id": product["id"],
                "fact_type": "claim", "content": "阶段9产品具备功能甲与功能乙",
                "source_name": "验收资料", "source_url": f"http://127.0.0.1:{PORT}/index.html",
                "review_status": "verified", "confidence": 0.9,
            }).json()
            report["steps"].append({"3_fact": fact["id"], "status": fact["review_status"]})

            # 4 文档上传 + 知识库构建（轮询 worker）
            doc = client.post(
                "/api/v1/knowledge/documents",
                files={"file": ("p9.md",
                                "# P9\n\n阶段9知识文档，包含功能甲的操作说明。".encode("utf-8"),
                                "text/markdown")},
                data={"brand_id": bid, "title": "阶段9知识文档"},
            ).json()
            doc_done = poll(client, f"/api/v1/knowledge/documents/{doc['id']}",
                            "status", ["ready", "failed"])
            assert doc_done["status"] == "ready", doc_done
            report["steps"].append({"4_document": doc_done["status"],
                                    "chunks": doc_done["doc_version"]})

            # 5 向量检索
            search = client.post("/api/v1/knowledge/search",
                                 json={"brand_id": bid, "query": "功能甲怎么用", "top_k": 3}).json()
            assert search["total"] >= 1
            report["steps"].append({"5_search_hits": search["total"],
                                    "top_similarity": search["hits"][0]["similarity"]})

            # 6 官网检测（本地授权夹具站）
            audit = client.post("/api/v1/website-audits", json={
                "brand_id": bid, "target_url": f"http://127.0.0.1:{PORT}/index.html",
                "max_depth": 1, "max_pages": 3,
            }).json()
            audit_done = poll(client, f"/api/v1/website-audits/{audit['id']}",
                              "status", ["succeeded", "failed"])
            assert audit_done["status"] == "succeeded"
            report["steps"].append({"6_website_score": float(audit_done["score"])})

            # 7 AI 问题测试（在已含 200 问题的 SoloAgent 品牌真实执行，限 2 题控成本）
            run = client.post("/api/v1/ai-tests/runs", json={
                "brand_id": SOLO_BRAND, "platform_code": "ark-doubao",
                "question_limit": 2, "language": "zh-CN",
            }).json()
            run_done = poll(client, f"/api/v1/ai-tests/runs/{run['id']}",
                            "status", ["succeeded", "failed"], tries=100, wait=5)
            assert run_done["succeeded_queries"] >= 1
            report["steps"].append({"7_ai_run": run_done["status"],
                                    "succeeded": run_done["succeeded_queries"]})

            # 8 内容审核（对已存在内容资产执行事实核验，真实评分，不触发新 LLM）
            asset = client.get(
                f"/api/v1/content/assets?brand_id={SOLO_BRAND}&page_size=1").json()["items"][0]
            validated = client.post(
                f"/api/v1/content/assets/{asset['id']}/fact-check").json()
            assert "overall" in validated["quality_scores"]
            report["steps"].append({"8_content_quality": validated["quality_scores"]["overall"]})

            # 9 信源记录与公开页面检查
            source = client.post("/api/v1/authority-sources", json={
                "brand_id": bid, "name": "阶段9信源",
                "url": f"http://127.0.0.1:{PORT}/press.html",
                "source_type": "media", "trust_level": 0.8,
            }).json()
            check = client.post(
                f"/api/v1/authority-sources/{source['id']}/check").json()
            assert check["page_alive"] is True
            report["steps"].append({"9_source_mentioned": check["mentioned"]})

            # 10 增长任务 + 报告
            plan = client.post(f"/api/v1/growth/plan?brand_id={bid}").json()
            report["steps"].append({"10_tasks": plan["created_or_open"]})
            growth_report = client.get(
                f"/api/v1/growth/report?brand_id={bid}").json()
            assert "tasks" in growth_report and "knowledge" in growth_report
            export = client.get("/api/v1/reports/export", params={
                "brand_id": bid, "report_type": "growth",
                "period": "weekly", "format": "json",
            })
            assert export.status_code == 200 and len(export.content) > 0
            report["steps"].append({"report_export_bytes": len(export.content)})

    finally:
        server.shutdown()

    out = ROOT / "storage" / "e2e_phase9_result.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n报告已写入: {out}")
if __name__ == "__main__":
    main()
