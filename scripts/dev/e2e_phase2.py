"""阶段 2 端到端验收脚本：真实调用运行中的 API，不使用任何 Mock。

链路：创建 SoloAgent 品牌 → 产品 → 品牌事实 → 上传文档 →
等待 Worker 解析向量化 → 向量检索 → 输出来源溯源结果。
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "知识引擎验收文档.md"

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def main() -> None:
    report: dict = {"steps": []}
    suffix = uuid.uuid4().hex[:8]

    with httpx.Client(base_url=BASE, timeout=30) as client:
        # 1. 就绪检查
        ready = client.get("/ready").json()
        report["steps"].append({"step": "就绪检查", "result": ready})
        assert ready["status"] == "ok"

        # 2. 创建 SoloAgent 品牌（只填能确定的字段，不编造官网等信息）
        brand_payload = {
            "name": "SoloAgent",
            "slug": f"soloagent-{suffix}",
            "description": "阶段 2 验收创建的品牌空间，资料待品牌方确认后补充",
            "status": "active",
        }
        brand = client.post("/api/v1/brands", json=brand_payload)
        brand.raise_for_status()
        brand_data = brand.json()
        brand_id = brand_data["id"]
        report["steps"].append({"step": "创建 SoloAgent 品牌", "brand_id": brand_id})

        # 3. 添加产品（明确标注为验收测试数据）
        product = client.post(
            "/api/v1/products",
            json={
                "brand_id": brand_id,
                "name": "SoloAgent 测试产品（验收用，可删除）",
                "description": "阶段 2 验收链路使用的测试产品记录",
                "core_features": ["多源信息采集", "智能任务编排", "知识检索问答"],
                "use_cases": ["竞品公开信息监测", "知识库问答"],
                "status": "active",
            },
        )
        product.raise_for_status()
        product_data = product.json()
        report["steps"].append({"step": "添加产品", "product_id": product_data["id"]})

        # 4. 品牌事实：待验证 + 已验证（带来源）各一条
        fact_pending = client.post(
            "/api/v1/facts",
            json={
                "brand_id": brand_id,
                "fact_type": "profile",
                "content": "SoloAgent 是阶段 2 试点品牌（待验证信息）",
                "review_status": "pending",
                "confidence": 0.4,
            },
        )
        fact_pending.raise_for_status()
        fact_verified = client.post(
            "/api/v1/facts",
            json={
                "brand_id": brand_id,
                "fact_type": "claim",
                "content": "知识文档入库后会被切块并向量化（验收文档来源）",
                "source_name": "阶段2验收文档",
                "source_url": "file://tests/fixtures/知识引擎验收文档.md",
                "confidence": 0.9,
                "review_status": "verified",
            },
        )
        fact_verified.raise_for_status()
        report["steps"].append(
            {"step": "创建品牌事实", "ids": [fact_pending.json()["id"], fact_verified.json()["id"]]}
        )

        # 5. 上传知识文档（真实 multipart 上传）
        with FIXTURE.open("rb") as f:
            upload = client.post(
                "/api/v1/knowledge/documents",
                data={"brand_id": brand_id, "title": "知识引擎验收文档"},
                files={"file": (FIXTURE.name, f, "text/markdown")},
            )
        upload.raise_for_status()
        doc = upload.json()
        doc_id = doc["id"]
        report["steps"].append({"step": "上传文档（202 异步入库）", "document_id": doc_id, "initial_status": doc["status"]})

        # 6. 轮询等待 Worker 处理完成
        final_doc = None
        for _ in range(30):
            time.sleep(2)
            final_doc = client.get(f"/api/v1/knowledge/documents/{doc_id}").json()
            if final_doc["status"] in {"ready", "failed"}:
                break
        assert final_doc is not None and final_doc["status"] == "ready", f"文档未成功入库: {final_doc}"
        chunks = client.get(f"/api/v1/knowledge/documents/{doc_id}/chunks").json()
        report["steps"].append(
            {
                "step": "Worker 解析+切块+向量化完成",
                "status": final_doc["status"],
                "embedding_model": final_doc["embedding_model"],
                "chunk_count": chunks["chunk_count"],
            }
        )

        # 7. 真实向量检索（两个不同问题）
        queries = ["系统的核心功能有哪些？", "定价是怎么规定的？"]
        search_results = []
        for q in queries:
            resp = client.post(
                "/api/v1/knowledge/search",
                json={"brand_id": brand_id, "query": q, "top_k": 3},
            )
            resp.raise_for_status()
            search_results.append(resp.json())
        report["steps"].append({"step": "向量检索", "results": search_results})

        # 8. 断言：检索必须真实命中且带来源
        for r in search_results:
            assert r["total"] > 0, f"检索无结果: {r['query']}"
            top = r["hits"][0]
            assert top["similarity"] > 0 and top["document_id"] == doc_id
            assert top["original_file"] == FIXTURE.name

    out = ROOT / "storage" / "e2e_phase2_result.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n报告已写入: {out}")


if __name__ == "__main__":
    main()
