"""P4-M12 分析数据接入的内部错误类型。

区分"可重试/不可重试"与"权限不足/配额/超时"，让同步任务做出正确决策：
- 可重试：限流、超时、5xx → 受控退避后重试，达到上限即失败，不无限重试；
- 不可重试：凭证失效、属性不存在、请求非法 → 立即失败并标记连接状态，不重试。
"""
from __future__ import annotations


class AnalyticsError(Exception):
    """分析模块基础错误。"""

    code = "ANALYTICS_ERROR"
    retryable = False

    def __init__(self, message: str, *, code: str | None = None, retryable: bool | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable


class AnalyticsApiError(AnalyticsError):
    """外部 Google API 返回错误或调用失败。"""

    def __init__(
        self,
        message: str,
        *,
        code: str = "PROVIDER_ERROR",
        retryable: bool = False,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message, code=code, retryable=retryable)
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds


class CredentialsExpiredError(AnalyticsApiError):
    def __init__(self, message: str = "OAuth 凭证已失效或被撤销，请重新授权") -> None:
        super().__init__(message, code="CREDENTIALS_EXPIRED", retryable=False, status_code=401)


class RateLimitedError(AnalyticsApiError):
    def __init__(self, message: str = "Google API 限流，稍后重试", retry_after_seconds: float | None = None) -> None:
        super().__init__(
            message, code="RATE_LIMITED", retryable=True, status_code=429,
            retry_after_seconds=retry_after_seconds,
        )


class QuotaExceededError(AnalyticsApiError):
    def __init__(self, message: str = "Google API 配额已用尽") -> None:
        super().__init__(message, code="QUOTA_EXCEEDED", retryable=False, status_code=403)


class ProviderTimeoutError(AnalyticsApiError):
    def __init__(self, message: str = "调用 Google API 超时") -> None:
        super().__init__(message, code="PROVIDER_TIMEOUT", retryable=True, status_code=0)


class AnalyzeConfigError(AnalyticsError):
    """OAuth 或连接配置不完整（不是外部 API 故障）。"""

    code = "OAUTH_NOT_CONFIGURED"
