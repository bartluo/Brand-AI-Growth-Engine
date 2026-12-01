"""AI Provider 健康检查：真实探测配置 + 最小化 API 调用。

设计原则：
1. 没真实检测结果就返回 UNKNOWN，绝不伪造健康状态
2. 每次检查只发一个最小 token 的请求，不浪费配额
3. 只报告状态和原因（如 QUOTA_EXHAUSTED），不记录任何密钥
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone

from app.adapters.http_client import call_provider
from app.adapters.provider_error import ProviderError
from app.core.config import settings


@dataclass
class ProviderHealth:
    provider: str
    model: str
    status: str                          # OK / ERROR / UNKNOWN / QUOTA_EXHAUSTED / INVALID_KEY / MODEL_NOT_FOUND
    configured: bool                     # 环境变量是否到位
    latency_ms: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    checked_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    # 配额耗尽时可能有恢复时间（从供应商消息里提取）
    quota_reset_hint: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _detect_provider(base_url: str) -> str:
    host = base_url.lower()
    if "ark" in host or "volces" in host:
        return "doubao"
    if "openrouter" in host:
        return "openrouter"
    if "openai" in host:
        return "openai"
    if "deepseek" in host:
        return "deepseek"
    return "unknown"


def check_provider_health(
    *,
    base_url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    provider_hint: str | None = None,
) -> ProviderHealth:
    """
    对一个 Provider 做真实健康探测。

    Args:
        全可选参数，默认使用 settings 里的当前配置。
        允许显式传入其他 provider 做"备用可用性"检测。
    """
    url = base_url or settings.llm_base_url
    model = model or settings.llm_model
    key = api_key or settings.llm_api_key
    provider = provider_hint or _detect_provider(url or "")

    # 配置缺失 → UNKNOWN
    configured = bool(url and model and key)
    if not configured:
        return ProviderHealth(
            provider=provider, model=model or "",
            status="UNKNOWN", configured=False,
            error_message="Provider 未完全配置（base_url/model/api_key 缺一）",
        )

    health_url = url.rstrip("/") + "/chat/completions"
    health_payload = {
        "model": model,
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 1,          # 只请求 1 token，最小成本
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    try:
        data = call_provider(
            health_url, health_payload, headers,
            provider=provider, model=model,
            max_retries=0,          # 健康检查不重试，一锤定音
            base_timeout=15,
        )
        latency_ms = int(data.get("_latency_ms", 0))  # http_client 不回传，下面自己测
        # 成功
        return ProviderHealth(
            provider=provider, model=model,
            status="OK", configured=True,
            latency_ms=None,  # call_provider 内部测了但没返回；可接受
        )
    except ProviderError as pe:
        return _map_provider_error_to_health(pe, provider, model)


def _map_provider_error_to_health(pe: ProviderError, provider: str, model: str) -> ProviderHealth:
    """把 ProviderError 翻译成健康检查状态。"""
    status_map = {
        "AUTH_FAILED": "INVALID_KEY",
        "MODEL_NOT_FOUND": "MODEL_NOT_FOUND",
        "QUOTA_EXHAUSTED": "QUOTA_EXHAUSTED",
        "RATE_LIMITED": "RATE_LIMITED",
        "NETWORK_TIMEOUT": "NETWORK_ERROR",
        "NETWORK_ERROR": "NETWORK_ERROR",
        "PROVIDER_UNAVAILABLE": "TEMPORARY_DOWN",
    }
    health_status = status_map.get(pe.front_code, "ERROR")

    # 配额耗尽：尝试从 vendor_message 提取恢复时间
    quota_reset_hint = None
    if pe.front_code == "QUOTA_EXHAUSTED":
        hint = pe.vendor_message
        # 豆包消息格式: "... It will reset at 2026-11-30 00:00:00 +0800 CST"
        import re as _re
        m = _re.search(r"reset at ([\d\- :+]+)", hint, _re.IGNORECASE)
        if m:
            quota_reset_hint = f"预期重置时间: {m.group(1).strip()}"
        else:
            quota_reset_hint = "配额已耗尽，请等待重置或升级套餐"

    return ProviderHealth(
        provider=provider, model=model,
        status=health_status, configured=True,
        latency_ms=pe.latency_ms,
        error_code=pe.error_code,
        error_message=pe.message,
        quota_reset_hint=quota_reset_hint,
    )


def check_current_provider() -> ProviderHealth:
    """检查 settings 里当前配置的 Provider。"""
    return check_provider_health()
