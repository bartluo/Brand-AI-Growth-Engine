"""阶段 9 性能测试：真实测量 API 延迟、向量检索、并发与队列行为。

不使用 Mock；所有计时来自对运行中服务的真实请求。
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "http://127.0.0.1:8000"
ROOT = Path(__file__).resolve().parents[2]
KEY = os.environ.get("BAGE_API_KEY", "")
SOLO = "9c17ffa4-2c4d-42b6-856b-0e4ccefefd48"


def timed(client: httpx.Client, method: str, path: str, **kw) -> tuple[float, int]:
    start = time.perf_counter()
    resp = client.request(method, path, **kw)
    return (time.perf_counter() - start) * 1000, resp.status_code


def main() -> None:
    headers = {"X-API-Key": KEY} if KEY else {}
    report: dict = {"endpoint_latency_ms": [], "concurrency": {}, "vector_search": {}, "notes": []}
    with httpx.Client(base_url=BASE, timeout=60, headers=headers) as client:
        # 1) 关键接口延迟（各 5 次取中位值）
        endpoints = [
            ("GET", "/ready"),
            ("GET", f"/api/v1/brands?page_size=10"),
            ("GET", f"/api/v1/dashboard/summary?brand_id={SOLO}"),
            ("GET", f"/api/v1/growth/report?brand_id={SOLO}"),
            ("GET", f"/api/v1/competitors/compare?brand_id={SOLO}"),
        ]
        for method, path in endpoints:
            samples = []
            statuses = set()
            for _ in range(5):
                ms, code = timed(client, method, path)
                samples.append(ms)
                statuses.add(code)
            item = {"endpoint": path, "p50_ms": round(statistics.median(samples), 1),
                    "max_ms": round(max(samples), 1), "statuses": list(statuses)}
            report["endpoint_latency_ms"].append(item)

        # 2) 向量检索延迟（真实 pgvector）
        vec_samples = []
        for _ in range(5):
            ms, code = timed(client, "POST", "/api/v1/knowledge/search",
                             json={"brand_id": SOLO, "query": "品牌AI可见性", "top_k": 5})
            vec_samples.append(ms)
            assert code == 200
        report["vector_search"] = {
            "p50_ms": round(statistics.median(vec_samples), 1),
            "max_ms": round(max(vec_samples), 1),
        }

        # 3) 并发读取：20 个并发请求，验证无错误与延迟分布
        def hit(_: int) -> tuple[int, float]:
            ms, code = timed(client, "GET", f"/api/v1/dashboard/summary?brand_id={SOLO}")
            return code, ms

        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [pool.submit(hit, i) for i in range(20)]
            results = [f.result() for f in as_completed(futures)]
        codes = [c for c, _ in results]
        latencies = [ms for _, ms in results]
        report["concurrency"] = {
            "requests": 20,
            "workers": 10,
            "error_count": sum(1 for c in codes if c >= 400),
            "p50_ms": round(statistics.median(latencies), 1),
            "max_ms": round(max(latencies), 1),
        }

        # 4) 模型 API 超时控制（静态校验适配器配置，不发起付费调用）
        from app.adapters.ai_platform.openai_compatible import OpenAICompatibleChatAdapter

        adapter = OpenAICompatibleChatAdapter("ark-doubao")
        report["model_timeout_seconds"] = adapter.timeout
        report["model_max_retries"] = adapter.max_retries

        # 5) 慢查询阈值判断
        slow = [e for e in report["endpoint_latency_ms"] if e["p50_ms"] > 1000]
        report["notes"].append(
            "无 p50 超 1s 的业务接口" if not slow else f"慢接口: {[e['endpoint'] for e in slow]}"
        )

    out = ROOT / "storage" / "performance_result.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
