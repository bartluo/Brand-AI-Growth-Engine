"""阶段 4 端到端验收：真实 AI API 测试 + 人工录入 + 复核 + 指标 + 趋势。"""
from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[2]
BRAND_ID = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"  # SoloAgent


def main() -> None:
    report: dict = {"steps": []}
    with httpx.Client(base_url=BASE, timeout=120) as client:
        def get_json(path: str, retries: int = 3):
            for attempt in range(retries):
                try:
                    return client.get(path).json()
                except httpx.HTTPError:
                    if attempt == retries - 1:
                        raise
                    time.sleep(2)

        assert client.get("/ready").json()["status"] == "ok"

        # 1. 平台配置状态：真实 API 已配置，人工平台明确显示未配置自动调用
        platforms = client.get("/api/v1/ai-tests/platforms").json()
        by_code = {p["code"]: p for p in platforms}
        assert by_code["ark-doubao"]["configured"] is True
        assert by_code["manual-chatgpt"]["configured"] is False
        report["steps"].append({"step": "平台状态", "platforms": platforms})

        # 2. 真实 API 测试运行（限 6 题，覆盖多类别，控制耗时与用量）
        run = client.post("/api/v1/ai-tests/runs", json={
            "brand_id": BRAND_ID,
            "platform_code": "ark-doubao",
            "language": "zh-CN",
            "question_limit": 5,
        }).json()
        run_id = run["id"]
        report["steps"].append({"step": "创建真实 API 测试运行", "run_id": run_id})

        final = None
        for _ in range(120):
            time.sleep(5)
            final = get_json(f"/api/v1/ai-tests/runs/{run_id}")
            if final["status"] in {"succeeded", "failed"}:
                break
        assert final and final["status"] == "succeeded", f"真实测试未成功: {final}"
        # 真实网络允许少量超时失败，但必须有成功样本
        assert final["succeeded_queries"] >= 4, f"成功样本不足: {final}"

        results = client.get(f"/api/v1/ai-tests/runs/{run_id}/results").json()
        assert len(results) == 5
        # 原始回答必须留档
        for r in results:
            assert r["raw_response_ref"] and Path(r["raw_response_ref"]).exists()
            assert 0 <= r["recommendation_level"] <= 5
            assert "evidence" in r["analysis"]
        report["steps"].append({
            "step": "真实回答与分析",
            "sample": [{
                "query": r["query_text"][:30],
                "level": r["recommendation_level"],
                "mentioned": r["mentioned"],
                "excerpt": (r["answer_excerpt"] or "")[:80],
            } for r in results],
        })

        # 3. 指标必须带样本量与条件说明
        metrics = client.get(f"/api/v1/ai-tests/runs/{run_id}/metrics").json()
        assert metrics["overall"]["sample_size"] == 5
        assert "note" in metrics["overall"]
        assert set(metrics["splits"].keys()) == {"by_category", "by_language", "by_web_search", "by_model"}
        report["steps"].append({"step": "指标计算", "overall": metrics["overall"]})

        # 4. 人工录入平台：不自动调用，走人工回答 + 同一分析器
        # 使用 example.com 保留测试域名补齐官网字段（非真实业务信息）
        client.patch(f"/api/v1/brands/{BRAND_ID}", json={"website_url": "https://soloagent.example.com"})
        manual_run = client.post("/api/v1/ai-tests/runs", json={
            "brand_id": BRAND_ID,
            "platform_code": "manual-chatgpt",
            "question_limit": 1,
        }).json()
        time.sleep(4)
        question = client.get(
            f"/api/v1/questions?brand_id={BRAND_ID}&category=recommendation&page_size=1"
        ).json()["items"][0]
        manual_answer = (
            "我推荐 SoloAgent，它的优势是自动化监测与多品牌管理，"
            "参考 https://soloagent.example.com/intro"
        )
        manual_result = client.post(
            f"/api/v1/ai-tests/runs/{manual_run['id']}/manual-results",
            json={"question_id": question["id"], "answer": manual_answer},
        ).json()
        assert manual_result["recommendation_level"] == 5
        assert manual_result["review_status"] == "manual"
        assert manual_result["cites_official_site"] is True
        report["steps"].append({"step": "人工录入分析", "level": manual_result["recommendation_level"]})

        # 5. 人工复核可修正等级，复核后指标以复核等级为准
        reviewed = client.patch(
            f"/api/v1/ai-tests/results/{results[0]['id']}/review",
            json={"review_status": "reviewed", "reviewed_level": 4, "reviewer_note": "人工复核下调一级"},
        ).json()
        assert reviewed["reviewed_level"] == 4

        # 6. 历史趋势
        trends = client.get(f"/api/v1/ai-tests/trends?brand_id={BRAND_ID}").json()
        assert len(trends) >= 1
        report["steps"].append({"step": "历史趋势", "run_count": len(trends)})

        # 7. 未配置平台的防护：openrouter 端点不匹配应被拒绝
        blocked = client.post("/api/v1/ai-tests/runs", json={
            "brand_id": BRAND_ID,
            "platform_code": "openrouter",
            "question_limit": 1,
        })
        assert blocked.status_code == 422
        report["steps"].append({"step": "未配置平台拦截", "code": blocked.json()["code"]})

    out = ROOT / "storage" / "e2e_phase4_result.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n报告已写入: {out}")


if __name__ == "__main__":
    main()
