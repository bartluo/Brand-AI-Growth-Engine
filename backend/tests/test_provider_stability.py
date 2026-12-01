"""阶段 10：Provider 错误分类 + 重试策略单元测试。

不依赖任何外部 AI Provider，全部用 mock httpx.Response 测试。
区分：代码测试通过（逻辑正确）vs 真实 Provider 测试通过（需外部服务）。
"""
from __future__ import annotations

import time
from unittest.mock import MagicMock, patch, PropertyMock

import pytest
import httpx

from app.adapters.provider_error import (
    NON_RETRYABLE_429_CODES,
    RETRYABLE_429_CODES,
    ProviderError,
    classify_429,
)
from app.adapters.http_client import (
    call_provider,
    extract_success_fields,
)


# ============================================================
# Part 1: ProviderError 分类表单元测试（纯逻辑，0 外部依赖）
# ============================================================


class TestProviderErrorClassification:
    """错误分类表不依赖任何外部服务，100% 可测。"""

    def test_account_quota_exhausted_not_retryable(self):
        retryable, wait = classify_429("AccountQuotaExhausted", "weekly quota exceeded")
        assert retryable is False
        assert wait is None

    def test_insufficient_balance_not_retryable(self):
        retryable, wait = classify_429("InsufficientBalance", "no funds")
        assert retryable is False

    def test_suspended_not_retryable(self):
        retryable, wait = classify_429("Suspended", "account suspended")
        assert retryable is False

    def test_rate_limit_exceeded_retryable(self):
        retryable, wait = classify_429("rate_limit_exceeded", "")
        assert retryable is True

    def test_token_limit_exceeded_retryable(self):
        retryable, wait = classify_429("token_limit_exceeded", "")
        assert retryable is True

    def test_unknown_429_falls_back_to_retryable(self):
        """未知 error.code 的 429 默认 retryable，让重试次数兜底。"""
        retryable, wait = classify_429("SomeUnknownCode", "")
        assert retryable is True

    def test_vendor_message_contains_quota_keyword(self):
        retryable, wait = classify_429("SomeUnknownCode", "Your quota is exhausted")
        assert retryable is False

    # —— front_code 属性 ——

    def test_front_code_auth_failed_401(self):
        pe = ProviderError(401, "Unauthorized", "bad key", retryable=False)
        assert pe.front_code == "AUTH_FAILED"

    def test_front_code_auth_failed_403(self):
        pe = ProviderError(403, "Forbidden", "no perm", retryable=False)
        assert pe.front_code == "AUTH_FAILED"

    def test_front_code_quota_exhausted(self):
        pe = ProviderError(429, "AccountQuotaExceeded", "no quota", retryable=False)
        assert pe.front_code == "QUOTA_EXHAUSTED"

    def test_front_code_quota_insufficient_balance(self):
        pe = ProviderError(429, "InsufficientBalance", "no funds", retryable=False)
        assert pe.front_code == "QUOTA_EXHAUSTED"

    def test_front_code_rate_limited(self):
        pe = ProviderError(429, "rate_limit_exceeded", "slow down", retryable=True)
        assert pe.front_code == "RATE_LIMITED"

    def test_front_code_model_not_found(self):
        pe = ProviderError(404, "model_not_found", "no model", retryable=False)
        assert pe.front_code == "MODEL_NOT_FOUND"

    def test_front_code_network_timeout(self):
        pe = ProviderError(0, "TIMEOUT", "timed out", retryable=True)
        assert pe.front_code == "NETWORK_TIMEOUT"

    def test_front_code_provider_unavailable_503(self):
        pe = ProviderError(503, "ServiceUnavailable", "down", retryable=True)
        assert pe.front_code == "PROVIDER_UNAVAILABLE"


# ============================================================
# Part 2: call_provider 单元测试（mock httpx.Client 实例）
# ============================================================


def _make_resp(status: int, body: dict, extra_headers: dict | None = None) -> httpx.Response:
    r = httpx.Response(status, json=body, request=httpx.Request(
        "POST", "https://test.example.com/v1/chat/completions"))
    if extra_headers:
        r.headers.update(extra_headers)
    return r


class TestCallProvider:
    """用传入预先构造好的 httpx.Client 实例来 mock。"""

    def _make_client(self, responses: list[httpx.Response | Exception]) -> httpx.Client:
        """构造一个 httpx.Client，其 .post() 依次返回 responses。"""
        client = httpx.Client()
        mock_post = MagicMock()
        mock_post.side_effect = responses
        client.post = mock_post
        return client

    def test_success_first_try(self):
        data = {"choices": [{"message": {"content": "hi"}}],
                "model": "test", "usage": {"total_tokens": 10}}
        client = self._make_client([_make_resp(200, data)])
        result = call_provider(
            "https://test.example.com/v1/chat/completions",
            {}, {}, provider="test", model="test",
            max_retries=2, base_timeout=10, client=client,
        )
        assert result == data
        assert client.post.call_count == 1

    def test_429_quota_exhausted_not_retried(self):
        """AccountQuotaExceeded → 只调 1 次，不重试。"""
        client = self._make_client([
            _make_resp(429, {"error": {"code": "AccountQuotaExceeded",
                                        "message": "weekly quota exceeded"}}),
        ])
        with pytest.raises(ProviderError) as exc_info:
            call_provider(
                "https://test.example.com/v1/chat/completions",
                {}, {}, provider="test", model="test",
                max_retries=3, base_timeout=10, client=client,
            )
        assert client.post.call_count == 1
        assert exc_info.value.retryable is False
        assert exc_info.value.error_code == "AccountQuotaExceeded"
        assert exc_info.value.front_code == "QUOTA_EXHAUSTED"

    def test_401_never_retried(self):
        """401 → 永远只调 1 次。"""
        client = self._make_client([
            _make_resp(401, {"error": {"code": "Unauthorized",
                                        "message": "invalid key"}}),
        ])
        with pytest.raises(ProviderError) as exc_info:
            call_provider(
                "https://test.example.com/v1/chat/completions",
                {}, {}, provider="test", model="test",
                max_retries=3, base_timeout=10, client=client,
            )
        assert client.post.call_count == 1
        assert exc_info.value.retryable is False
        assert exc_info.value.front_code == "AUTH_FAILED"

    def test_429_rate_limit_retried_then_exhausted(self):
        """rate_limit_exceeded → 尝试全部 max_retries+1 次。"""
        resp = _make_resp(429, {"error": {"code": "rate_limit_exceeded",
                                           "message": "too fast"}})
        client = self._make_client([resp, resp, resp])  # 初始 + 2 次重试
        with pytest.raises(ProviderError) as exc_info:
            call_provider(
                "https://test.example.com/v1/chat/completions",
                {}, {}, provider="test", model="test",
                max_retries=2, base_timeout=10, client=client,
            )
        assert client.post.call_count == 3
        assert exc_info.value.retryable is True

    def test_500_retried(self):
        """500 → 可重试。"""
        resp = _make_resp(500, {"error": {"code": "InternalError",
                                           "message": "boom"}})
        client = self._make_client([resp, resp])  # 初始 + 1 次重试
        with pytest.raises(ProviderError) as exc_info:
            call_provider(
                "https://test.example.com/v1/chat/completions",
                {}, {}, provider="test", model="test",
                max_retries=1, base_timeout=10, client=client,
            )
        assert client.post.call_count == 2

    def test_retry_after_header_respected(self):
        """429 + Retry-After header → 读取并等待指定秒数。"""
        first = _make_resp(429, {"error": {"code": "rate_limit_exceeded",
                                            "message": "too fast"}},
                           extra_headers={"Retry-After": "2"})
        second = _make_resp(200, {"choices": [{"message": {"content": "ok"}}]})

        client = self._make_client([first, second])
        with patch("app.adapters.http_client.time.sleep") as mock_sleep:
            result = call_provider(
                "https://test.example.com/v1/chat/completions",
                {}, {}, provider="test", model="test",
                max_retries=3, base_timeout=10, client=client,
            )
        assert client.post.call_count == 2
        mock_sleep.assert_called_with(2)
        assert result["choices"][0]["message"]["content"] == "ok"

    def test_timeout_retried_then_failed(self):
        """httpx.TimeoutException → 可重试，重试后仍失败。"""
        client = httpx.Client()
        mock_post = MagicMock()
        mock_post.side_effect = httpx.TimeoutException("timed out")
        client.post = mock_post

        with pytest.raises(ProviderError) as exc_info:
            call_provider(
                "https://test.example.com/v1/chat/completions",
                {}, {}, provider="test", model="test",
                max_retries=1, base_timeout=10, client=client,
            )
        assert mock_post.call_count == 2
        assert exc_info.value.retryable is True
        assert exc_info.value.front_code == "NETWORK_TIMEOUT"

    def test_success_after_retry(self):
        """先 500 后 200 → 成功返回。"""
        fail = _make_resp(500, {"error": {"code": "InternalError",
                                           "message": "boom"}})
        ok = _make_resp(200, {"choices": [{"message": {"content": "ok"}}]})
        client = self._make_client([fail, ok])

        result = call_provider(
            "https://test.example.com/v1/chat/completions",
            {}, {}, provider="test", model="test",
            max_retries=2, base_timeout=10, client=client,
        )
        assert client.post.call_count == 2
        assert result["choices"][0]["message"]["content"] == "ok"


# ============================================================
# Part 3: 重构后适配器单元测试（mock http_client）
# ============================================================


class TestRefactoredLLMAdapter:
    """LLM 适配器：patch 调用者模块里的引用（Python patch 路径规则）。"""

    def test_quota_exhausted_maps_to_result_error(self):
        from app.adapters.llm.openai_compatible import OpenAICompatibleLLM
        from app.adapters.llm.base import LLMMessage
        from app.adapters.provider_error import ProviderError

        adapter = OpenAICompatibleLLM()

        # 关键：patch 调用者模块里的引用（不是定义处）
        with patch("app.adapters.llm.openai_compatible.settings") as mock_s, \
             patch.object(adapter, "is_configured", return_value=True), \
             patch("app.adapters.llm.openai_compatible.call_provider") as mock_call:
            mock_s.llm_base_url = "https://example.com/api/v3"
            mock_s.llm_model = "test-model"
            mock_s.llm_api_key = "test-key"

            mock_call.side_effect = ProviderError(
                status_code=429, error_code="AccountQuotaExceeded",
                message="周配额已耗尽，请 11-30 恢复",
                provider="doubao", model="test-model",
                retryable=False, latency_ms=15,
            )
            result = adapter.complete(
                [LLMMessage(role="user", content="hi")],
                temperature=0.2, max_tokens=100,
            )
        assert result.content == ""
        assert "QUOTA_EXHAUSTED" in result.error

    def test_success_maps_to_result(self):
        from app.adapters.llm.openai_compatible import OpenAICompatibleLLM
        from app.adapters.llm.base import LLMMessage

        adapter = OpenAICompatibleLLM()

        with patch("app.adapters.llm.openai_compatible.settings") as mock_s, \
             patch.object(adapter, "is_configured", return_value=True), \
             patch("app.adapters.llm.openai_compatible.call_provider") as mock_call:
            mock_s.llm_base_url = "https://example.com/api/v3"
            mock_s.llm_model = "test-model"
            mock_s.llm_api_key = "test-key"
            mock_call.return_value = {
                "choices": [{"message": {"content": "Hello World"}}],
                "model": "test-model",
                "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
            }
            result = adapter.complete(
                [LLMMessage(role="user", content="hi")],
                temperature=0.2, max_tokens=100,
            )
        assert result.content == "Hello World"
        assert result.model == "test-model"
        assert result.error is None


class TestRefactoredChatAdapter:
    def test_quota_exhausted_maps_to_chat_response_error(self):
        from app.adapters.ai_platform.openai_compatible import OpenAICompatibleChatAdapter
        from app.adapters.ai_platform.base import ChatRequest
        from app.adapters.provider_error import ProviderError

        adapter = OpenAICompatibleChatAdapter(platform_code="doubao", max_retries=0)

        with patch("app.adapters.ai_platform.openai_compatible.settings") as mock_s, \
             patch.object(adapter, "is_configured", return_value=True), \
             patch("app.adapters.ai_platform.openai_compatible.call_provider") as mock_call:
            mock_s.llm_provider = "openai-compatible"
            mock_s.llm_base_url = "https://example.com/api/v3"
            mock_s.llm_model = "test-model"
            mock_s.llm_api_key = "test-key"

            mock_call.side_effect = ProviderError(
                status_code=429, error_code="AccountQuotaExceeded",
                message="周配额已耗尽", retryable=False, latency_ms=10,
            )
            resp = adapter.chat(ChatRequest(question="hi", model="test-model"))

        assert resp.content == ""
        assert "QUOTA_EXHAUSTED" in (resp.error or "")


# ============================================================
# Part 4: extract_success_fields 工具函数
# ============================================================


class TestExtractSuccessFields:
    def test_extracts_content_model_usage(self):
        data = {
            "choices": [{"message": {"content": "Hello!"}}],
            "model": "doubao-lite",
            "usage": {"total_tokens": 10, "prompt_tokens": 5},
        }
        r = extract_success_fields(data, default_model="fallback")
        assert r["content"] == "Hello!"
        assert r["model"] == "doubao-lite"
        assert r["usage"]["total_tokens"] == 10

    def test_falls_back_to_default_model(self):
        data = {"choices": [{"message": {"content": "hi"}}]}
        r = extract_success_fields(data, default_model="fallback-model")
        assert r["model"] == "fallback-model"

    def test_empty_choices_returns_empty(self):
        data = {"choices": []}
        r = extract_success_fields(data)
        assert r["content"] == ""
