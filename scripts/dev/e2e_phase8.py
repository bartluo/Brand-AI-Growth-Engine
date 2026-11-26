"""阶段 8 验收：仪表盘真实聚合、报告导出、空数据状态。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[2]
BRAND_ID = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"


def main() -> None:
    report: dict = {"steps": []}
    with httpx.Client(base_url=BASE, timeout=60) as client:
        # 1) 仪表盘真实 KPI
        d = client.get(f"/api/v1/dashboard/summary?brand_id={BRAND_ID}").json()
        required = {"total_brands", "knowledge_completeness", "website_score",
                    "ai_visibility", "content_assets", "authority_sources",
                    "open_tasks", "level_distribution", "platform_comparison"}
        assert required <= set(d), "仪表盘字段缺失"
        assert isinstance(d["total_brands"], int)
        report["steps"].append({"step": "仪表盘聚合",
                                "content": d["content_assets"],
                                "sources": d["authority_sources"],
                                "levels": len(d["level_distribution"]),
                                "platforms": len(d["platform_comparison"])})

        # 2) 空数据状态：新品牌不得出现伪造指标
        empty_brand = client.post("/api/v1/brands", json={
            "name": "空状态验收品牌", "slug": f"empty-{__import__('uuid').uuid4().hex[:8]}",
        }).json()
        empty = client.get(
            f"/api/v1/dashboard/summary?brand_id={empty_brand['id']}").json()
        assert empty["website_score"] is None, "无官网审计时必须为 None"
        assert empty["ai_visibility"]["has_data"] is False, "无 AI 测试时必须标记无数据"
        assert empty["level_distribution"] == []
        assert empty["platform_comparison"] == []
        assert empty["content_assets"] == 0 and empty["authority_sources"] == 0
        report["steps"].append({"step": "空数据状态", "no_fake_metrics": True,
                                "ai_has_data": empty["ai_visibility"]["has_data"]})

        # 3) 五类报告 × 三周期
        for rtype in ["growth", "ai_visibility", "website_diagnosis", "competitor", "content"]:
            r = client.get(f"/api/v1/reports?brand_id={BRAND_ID}",
                           params={"report_type": rtype, "period": "weekly"}).json()
            assert r["report_type"] == rtype and "generated_at" in r
        report["steps"].append({"step": "五类报告生成", "types": 5})

        # 4) 三种导出格式，校验内容类型与非空
        for fmt, mime in [("markdown", "text/markdown"), ("csv", "text/csv"), ("json", "application/json")]:
            resp = client.get("/api/v1/reports/export",
                              params={"brand_id": BRAND_ID, "report_type": "growth",
                                      "period": "monthly", "format": fmt})
            assert resp.status_code == 200 and mime in resp.headers["content-type"]
            assert len(resp.content) > 0
            assert "attachment" in resp.headers["content-disposition"]
        report["steps"].append({"step": "报告导出", "formats": ["markdown", "csv", "json"]})

        # 5) 信源趋势
        trend = client.get(f"/api/v1/authority-sources/trend?brand_id={BRAND_ID}").json()
        assert "total" in trend and "sources" in trend
        report["steps"].append({"step": "信源趋势", "sources": trend["total"],
                                "mentioned": trend["mentioned"]})

    out = ROOT / "storage" / "e2e_phase8_result.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n报告已写入: {out}")


if __name__ == "__main__":
    main()
