"""统一的 AI Provider HTTP 调用封装。

所有对外部 AI API 的请求都走这个入口：
- 解析 HTTP 状态码 + 供应商 error.code 做分类
- 读取 Retry-After header 优先使用供应商建议
- 指数退避重试（封顶 backoff_max 秒）
- 不可重试错误（quota 耗尽 / key 无效）直接抛 ProviderError
- 结构化日志（provider / model / status / latency / retry_count）
"""
from __future__ import annotations

import logging
import time

import httpx

from app.adapters.provider_error import (
    NON_RETRYABLE_429_CODES,
    RETRYABLE_HTTP_CODES,
    RETRYABLE_429_CODES,
    ProviderError,
    classify_429,
)
from app.adapters.ai_call_cost import _log_ai_call

logger = logging.getLogger("adapters.http_client")


def _parse_error_payload(body: dict) -> tuple[str, str]:
    """从 OpenAI 兼容错误体提取 (error_code, vendor_message)。

    豆包格式: {"error": {"code": "...", "message": "..."}}
    通用格式: {"code": "...", "message": "..."}
    """
    err = body.get("error", body) if isinstance(body, dict) else {}
    if isinstance(err, dict):
        code = str(err.get("code", "unknown"))
        msg = str(err.get("message", ""))
    else:
        code = "unknown"
        msg = str(err)
    return code, msg


def _sanitize_user_message(error_code: str, vendor_message: str) -> str:
    """把供应商原始错误转成面向用户的简洁描述（去敏）。"""
    if error_code == "AccountQuotaExceeded":
        return "账户配额已耗尽，请等待配额重置或升级套餐"
    if error_code == "InsufficientBalance":
        return "账户余额不足，请充值后重试"
    if error_code == "Suspended":
        return "账户已被冻结，请联系供应商支持"
    if error_code in ("invalid_api_key", "Unauthorized", "401"):
        return "API Key 无效或已过期"
    if error_code in ("403",):
        return "没有访问该资源的权限"
    if error_code in ("404", "model_not_found"):
        return "请求的模型不存在或已下线"
    if error_code in RETRYABLE_429_CODES:
        return "请求过于频繁，稍后重试"
    # 默认：截断原始消息但不暴露敏感细节
    msg = vendor_message.strip() or error_code
    return msg[:200]


def call_provider(
    url: str,
    payload: dict,
    headers: dict,
    *,
    provider: str = "",
    model: str = "",
    max_retries: int = 3,
    base_timeout: int = 120,
    backoff_max: float = 60.0,
    client: httpx.Client | None = None,
) -> dict:
    """调用 AI Provider，返回成功响应 JSON；失败抛 ProviderError。

    返回 dict：供应商成功响应体（含 choices / usage / model 等）。
    失败情况（网络错误 / HTTP 4xx-5xx）一律抛 ProviderError，
    由调用方根据 provider_error.retryable 决定下一步。
    """
    last_error: ProviderError | None = None
    external_client = client is not None
    hc = client or httpx.Client(timeout=base_timeout)
    try:
        for attempt in range(max_retries + 1):
            started = time.perf_counter()
            try:
                resp = hc.post(url, json=payload, headers=headers)
                latency_ms = int((time.perf_counter() - started) * 1000)
            except httpx.TimeoutException as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                pe = ProviderError(
                    status_code=0,
                    error_code="TIMEOUT",
                    message=f"请求超时（{base_timeout}s）",
                    provider=provider, model=model,
                    retryable=True, latency_ms=latency_ms,
                    vendor_message=str(exc)[:300],
                )
                last_error = pe
                if attempt < max_retries:
                    _backoff(attempt, backoff_max)
                    continue
                logger.warning("provider_call:timeout provider=%s model=%s latency=%d retries=%d",
                               provider, model, latency_ms, attempt)
                raise pe from exc

            except httpx.NetworkError as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                pe = ProviderError(
                    status_code=0,
                    error_code="NETWORK_ERROR",
                    message="网络连接失败",
                    provider=provider, model=model,
                    retryable=True, latency_ms=latency_ms,
                    vendor_message=str(exc)[:300],
                )
                last_error = pe
                if attempt < max_retries:
                    _backoff(attempt, backoff_max)
                    continue
                logger.warning("provider_call:network_error provider=%s model=%s latency=%d retries=%d",
                               provider, model, latency_ms, attempt)
                raise pe from exc

            # 有 HTTP 响应
            if resp.status_code == 200:
                try:
                    data = resp.json()
                except Exception as exc:
                    latency_ms = int((time.perf_counter() - started) * 1000)
                    pe = ProviderError(
                        status_code=200, error_code="INVALID_JSON",
                        message="供应商返回了无法解析的响应",
                        provider=provider, model=model,
                        retryable=False, latency_ms=latency_ms,
                        vendor_message=resp.text[:300],
                    )
                    logger.error("provider_call:invalid_json provider=%s model=%s", provider, model)
                    raise pe from exc
                latency_ms = int((time.perf_counter() - started) * 1000)
                # 成功路径：只记录，不抛错
                logger.info("provider_call:ok provider=%s model=%s latency_ms=%d",
                            provider, model, latency_ms)
                # —— M14：AI 成本埋点 ——
                try:
                    usage = data.get("usage", {}) or {}
                    _log_ai_call(
                        provider=provider, model=model, latency_ms=latency_ms,
                        success=True, error_code=None, retries=attempt,
                        input_tokens=usage.get("prompt_tokens"),
                        output_tokens=usage.get("completion_tokens"),
                    )
                except Exception:
                    pass  # 成本日志失败不阻塞主流程
                return data

            # HTTP 非 200：解析 error.payload
            latency_ms = int((time.perf_counter() - started) * 1000)
            try:
                body = resp.json()
            except Exception:
                body = {}
            error_code, vendor_msg = _parse_error_payload(body)

            # 429 特殊处理：看 error.code 分类
            if resp.status_code == 429:
                retryable, retry_after = classify_429(error_code, vendor_msg)
                pe = ProviderError(
                    status_code=429, error_code=error_code,
                    message=_sanitize_user_message(error_code, vendor_msg),
                    provider=provider, model=model,
                    retryable=retryable,
                    retry_after_seconds=retry_after,
                    latency_ms=latency_ms,
                    vendor_message=vendor_msg[:500],
                )
                last_error = pe
                logger.warning("provider_call:429 provider=%s model=%s code=%s retryable=%s latency_ms=%d",
                               provider, model, error_code, retryable, latency_ms)
                if retryable and attempt < max_retries:
                    # 优先使用 Retry-After header
                    header_retry_after = resp.headers.get("Retry-After")
                    wait = None
                    if header_retry_after:
                        try:
                            wait = float(header_retry_after)
                        except ValueError:
                            pass
                    if wait is None:
                        pe.retry_after_seconds = wait = min(2 ** attempt, backoff_max)
                    time.sleep(wait)
                    continue
                # 不可重试 或 已用尽重试次数：直接抛出
                raise pe

            # 4xx 其他：大多不可重试
            if resp.status_code in (400, 401, 403, 404, 422):
                retryable = False
            else:
                # 5xx 等：可重试
                retryable = resp.status_code in RETRYABLE_HTTP_CODES

            pe = ProviderError(
                status_code=resp.status_code, error_code=error_code,
                message=_sanitize_user_message(error_code, vendor_msg),
                provider=provider, model=model,
                retryable=retryable, latency_ms=latency_ms,
                vendor_message=vendor_msg[:500],
            )
            last_error = pe
            if retryable and attempt < max_retries:
                _backoff(attempt, backoff_max)
                continue
            logger.warning("provider_call:http_error status=%d code=%s provider=%s model=%s retryable=%s",
                           resp.status_code, error_code, provider, model, retryable)
            raise pe

        # 循环耗尽还没 return：兜底
        if last_error:
            # —— M14：失败成本埋点（循环耗尽）——
            try:
                _log_ai_call(
                    provider=provider, model=model, latency_ms=last_error.latency_ms or 0,
                    success=False, error_code=last_error.error_code, retries=max_retries,
                )
            except Exception:
                pass
            raise last_error
        pe = ProviderError(
            status_code=0, error_code="MAX_RETRIES_EXHAUSTED",
            message="多次重试后仍未能完成请求",
            provider=provider, model=model, retryable=False,
        )
        # —— M14：失败成本埋点（MAX_RETRIES 兜底）——
        try:
            _log_ai_call(
                provider=provider, model=model, latency_ms=0,
                success=False, error_code=pe.error_code, retries=max_retries,
            )
        except Exception:
            pass
        raise pe

    finally:
        if not external_client:
            hc.close()


def _backoff(attempt: int, backoff_max: float) -> None:
    """指数退避，封顶 backoff_max 秒。"""
    wait = min(2 ** attempt, backoff_max)
    time.sleep(wait)


# ——————————————————————————————————————————————————
# 便捷工具：从成功响应中提取关键字段
# ——————————————————————————————————————————————————

def extract_success_fields(data: dict, *, default_model: str = "") -> dict:
    """从成功的 chat completion 响应中提取 content / model / usage。

    返回: {"content": str, "model": str, "usage": dict}
    """
    choices = data.get("choices", [])
    content = ""
    if choices:
        msg = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
        content = msg.get("content", "") or ""
    model = data.get("model", default_model)
    usage = data.get("usage", {}) or {}
    return {"content": content, "model": model, "usage": usage}
