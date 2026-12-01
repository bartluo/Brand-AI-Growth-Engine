"""AI Provider 结构化错误类型与重试分类表。

所有外部 AI 调用统一抛出 ProviderError，上层根据 retryable 字段
决定是否自动重试；不可重试错误（quota 耗尽 / key 无效）直接返回
给用户并显示明确指引，禁止在 Adapter 和 Worker 层无限重试。
"""
from __future__ import annotations

from dataclasses import dataclass


# ——————————————————————————————————————————————————
# 错误分类表：按 HTTP status_code + provider error.code
# 决定 retryable、是否需要退避、是否应暴露给用户
# ——————————————————————————————————————————————————

RETRYABLE_HTTP_CODES = {500, 502, 503, 504, 509}


# 429 下可重试 vs 不可重试的 error.code 对照
RETRYABLE_429_CODES = frozenset([
    "rate_limit_exceeded",          # QPS/TPM 瞬时限流
    "token_limit_exceeded",         # Token 速率限流
    "TooManyRequests",              # 通用限流
])

NON_RETRYABLE_429_CODES = frozenset([
    "AccountQuotaExceeded",        # 周/月配额耗尽（需等重置日）
    "InsufficientBalance",          # 账户余额不足（需充值）
    "Suspended",                    # 账户被冻结
])

NON_RETRYABLE_4XX_CODES = frozenset([
    "401", "403",                   # 认证/鉴权失败
    "invalid_api_key", "Unauthorized",
    "400", "404",                   # 参数错误 / 模型不存在
])


@dataclass
class ProviderError(Exception):
    """统一的 Provider 错误结构。

    Attributes:
        status_code: HTTP 状态码（0 表示网络/超时，没收到 HTTP 响应）
        error_code:  供应商返回的错误代码（如 AccountQuotaExceeded）
        message:     面向用户的简洁错误描述（去敏后的摘要）
        provider:    供应商标识（doubao / openrouter / ...）
        model:       调用的模型名
        retryable:   是否可以在 Adapter 层自动重试
        retry_after_seconds: 供应商建议的等待秒数（None 表示未提供）
        vendor_message: 供应商原始错误消息（仅写日志，不暴露前端）
        latency_ms:  本次调用耗时
    """
    status_code: int
    error_code: str
    message: str
    provider: str = ""
    model: str = ""
    retryable: bool = False
    retry_after_seconds: int | None = None
    vendor_message: str = ""
    latency_ms: int = 0

    # 面向前端的错误码（简短、稳定，用于 UI 分支处理）
    @property
    def front_code(self) -> str:
        if self.status_code == 0:
            return "NETWORK_TIMEOUT"
        if self.status_code in (401, 403):
            return "AUTH_FAILED"
        if self.status_code == 404:
            return "MODEL_NOT_FOUND"
        if self.status_code == 429:
            if self.error_code in NON_RETRYABLE_429_CODES:
                return "QUOTA_EXHAUSTED"
            return "RATE_LIMITED"
        if self.status_code in RETRYABLE_HTTP_CODES:
            return "PROVIDER_UNAVAILABLE"
        return "PROVIDER_ERROR"

    def __str__(self) -> str:
        return f"[{self.provider}/{self.model}] HTTP {self.status_code} {self.error_code}: {self.message}"


def classify_429(error_code: str, vendor_message: str = "") -> tuple[bool, int | None]:
    """
    根据供应商 error.code 决定 429 的处理策略。

    Returns:
        (retryable, retry_after_seconds)
    """
    # 先查不可重试表（精确匹配）
    if error_code in NON_RETRYABLE_429_CODES:
        return False, None

    # 可重试表
    if error_code in RETRYABLE_429_CODES:
        return True, None

    # 兜底：从 vendor_message 解析 retry_after_seconds
    msg_lower = vendor_message.lower()
    if any(k in msg_lower for k in ("quota", "余额", "billing", "suspended")):
        return False, None

    # 未知 429：默认重试（可能是瞬时限流），让重试次数兜底
    return True, None
