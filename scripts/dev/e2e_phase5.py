"""阶段 5 端到端验收：知识检索 → 选题 → 真实 LLM 生成 → 核验评分 → 人工审核。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[2]
BRAND_ID = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"


def get_json(client: httpx.Client, path: str, retries: int = 3):
    for attempt in range(retries):
        try:
            return client.get(path).json()
        except httpx.HTTPError:
            if attempt == retries - 1:
                raise
            time.sleep(2)


def main() -> None:
    report: dict = {"steps": []}
    with httpx.Client(base_url=BASE, timeout=180) as client:
        assert client.get("/ready").json()["status"] == "ok"

        topics = get_json(client, f"/api/v1/content/topics?brand_id={BRAND_ID}&page_size=100")
        assert topics["total"] >= 40, f"首批选题不足 40：{topics['total']}"
        topic = topics["items"][0]
        assert topic["priority_score"] > 0 and topic["priority_reasons"]
        report["steps"].append({"step": "首批选题规划", "total": topics["total"], "sample": topic["title"]})

        created = client.post("/api/v1/content/assets/generate", json={"topic_id": topic["id"]})
        created.raise_for_status()
        asset = created.json()
        asset_id = asset["id"]

        final = None
        for _ in range(90):
            time.sleep(5)
            final = get_json(client, f"/api/v1/content/assets/{asset_id}")
            if final["generation_meta"].get("status") == "completed":
                break
            if final["generation_meta"].get("status") == "failed":
                raise AssertionError(final["generation_meta"])
        assert final and final["body"], "未生成正文"
        assert "S" in str(final["generation_meta"]["sources"])
        assert final["fact_check_report"], "缺少事实核验报告"
        assert len(final["quality_scores"].get("categories", {})) == 7
        assert final["quality_scores"]["overall"] > 0
        report["steps"].append({
            "step": "真实 LLM 生成并自动核验",
            "model": final["generation_meta"]["model"],
            "sources": len(final["generation_meta"]["sources"]),
            "quality": final["quality_scores"]["overall"],
            "unverifiable": len(final["fact_check_report"]["unverifiable_items"]),
            "body_chars": len(final["body"]),
        })

        fact = client.post(f"/api/v1/content/assets/{asset_id}/fact-check").json()
        assert fact["fact_check_report"]["available_sources"] >= 1

        submitted = client.post(f"/api/v1/content/assets/{asset_id}/submit").json()
        assert submitted["status"] == "reviewing"
        approved = client.post(
            f"/api/v1/content/assets/{asset_id}/approve", json={"note": "验收人工审核通过"}
        ).json()
        assert approved["status"] == "approved"
        published = client.post(f"/api/v1/content/assets/{asset_id}/publish").json()
        assert published["status"] == "published"

        versions = client.get(f"/api/v1/content/assets/{asset_id}/versions").json()
        assert len(versions) >= 3, f"版本记录不足: {len(versions)}"
        report["steps"].append({
            "step": "审核与版本",
            "status": published["status"],
            "versions": len(versions),
            "scores": published["quality_scores"]["categories"],
        })

        # 未审核内容不能发布
        second_topic = get_json(client, f"/api/v1/content/topics?brand_id={BRAND_ID}&page_size=100")["items"][1]
        second = client.post("/api/v1/content/assets/generate", json={"topic_id": second_topic["id"]}).json()
        blocked = client.post(f"/api/v1/content/assets/{second['id']}/publish")
        assert blocked.status_code in {400, 422}
        report["steps"].append({"step": "未审核禁止发布", "status_code": blocked.status_code})

    out = ROOT / "storage" / "e2e_phase5_result.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n报告已写入: {out}")


if __name__ == "__main__":
    main()
