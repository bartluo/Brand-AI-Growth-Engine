"""AI 调用成本中心 — 在 http_client 成功/失败后写入 ai_call_logs。

埋点方式：call_provider 成功 return 前 + 失败 raise 前调用 _log_ai_call。
成本估算：基于已知单价表（PRICING_TABLE）。
区分 estimated_cost_usd（估算）和 actual_cost_usd（账单对账后填充）。

**不阻塞主流程**：日志写入失败只记 logging，不影响 AI 调用返回值。
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from app.db.session import SessionLocal
from app.models import AICallLog

logger = logging.getLogger("adapters.ai_call_cost")

# —— 定价表（配置化，美元/1000 tokens）—
# 豆包价格参考（豆包计费页，实际以账单为准）：
#   doubao-seed-2-1-lite: input 0.35 / 1M, output 0.70 / 1M  → 每 1K: 0.00035 + 0.0007
#   doubao-pro-32k:       input 12 / 1M,   output 24 / 1M     → 每 1K: 0.012 + 0.024
# 这里以豆包 lite 为默认，其他通用模型给保守估算值
PRICING_TABLE: dict[str, dict] = {
    "doubao-seed-2-1-lite": {"input": 0.00035, "output": 0.00070},
    "doubao-pro-32k":       {"input": 0.01200, "output": 0.02400},
    "doubao-pro-128k":      {"input": 0.02400, "output": 0.04800},
    "gpt-4o":               {"input": 0.00250, "output": 0.01000},
    "gpt-4o-mini":          {"input": 0.00015, "output": 0.00060},
    "claude-3-5-sonnet":    {"input": 0.00300, "output": 0.01500},
    "default":              {"input": 0.00100, "output": 0.00400},
}


def estimate_cost_usd(model: str, input_tokens: int | None, output_tokens: int | None) -> float | None:
    """估算单次调用成本（美元）。拿不到 token 时返回 None。"""
    if not input_tokens and not output_tokens:
        return None
    pricing = PRICING_TABLE.get(model) or PRICING_TABLE.get("default")
    cost = 0.0
    if input_tokens:
        cost += input_tokens * pricing["input"] / 1000
    if output_tokens:
        cost += output_tokens * pricing["output"] / 1000
    return round(cost, 6)


def _log_ai_call(
    *,
    provider: str,
    model: str,
    latency_ms: int,
    success: bool,
    error_code: str | None,
    retries: int = 0,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    brand_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
    task_id: uuid.UUID | None = None,
    call_source: str = "agent",
    call_type: str = "chat",
    request_type: str = "",
) -> None:
    """写入 ai_call_logs。失败只 logging，不阻塞主流程。"""
    try:
        cost = estimate_cost_usd(model, input_tokens, output_tokens)
        with SessionLocal() as db:
            log = AICallLog(
                provider=provider, model=model, call_type=call_type,
                request_type=request_type,
                input_tokens=input_tokens, output_tokens=output_tokens,
                total_tokens=(input_tokens or 0) + (output_tokens or 0) if (input_tokens or output_tokens) else None,
                latency_ms=latency_ms, success=success, error_code=error_code, retries=retries,
                brand_id=brand_id, run_id=run_id, task_id=task_id, call_source=call_source,
                estimated_cost_usd=cost, pricing_ref=f"{model}:default",
            )
            db.add(log)
            db.commit()
    except Exception as exc:
        logger.warning("ai_call_log: write failed: %s", exc)
