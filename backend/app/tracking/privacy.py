"""P4-M14 采集侧隐私与限流工具。

隐私边界：
- 不保存完整 IP：仅用"进程内随机盐 + 客户端地址"的内存哈希做限流键，退出进程即失效，
  不落库、不写日志、不参与任何统计；
- 不采集设备特征、不做指纹：访客标识只是 SDK 生成的随机 UUID；
- 敏感字段一律拒绝，不做"先存后删"。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import time
from collections import defaultdict, deque
from typing import Any

logger = logging.getLogger("tracking.privacy")

# 每个进程独立随机盐：仅用于限流键，重启即变，不构成可关联身份
_IP_SALT = secrets.token_bytes(16)

# 敏感字段名片段：命中即拒绝（密码、支付、证件、联系方式等）
SENSITIVE_KEY_PARTS = (
    "password", "passwd", "pwd", "secret", "token", "api_key", "apikey",
    "card", "cvv", "cvc", "iban", "bank", "pay", "ssn", "id_card", "idcard",
    "passport", "email", "e-mail", "phone", "mobile", "tel", "address",
    "身份证", "手机号", "邮箱", "银行卡", "密码", "地址",
)

MAX_METADATA_KEYS = 20
MAX_METADATA_VALUE_LEN = 200
MAX_METADATA_BYTES = 2048


def client_fingerprint(client_host: str | None) -> str:
    """返回仅存在于内存的客户端指纹（不可逆、不可跨进程关联）。"""
    value = (client_host or "unknown").strip().lower()
    return hashlib.sha256(_IP_SALT + value.encode("utf-8", "ignore")).hexdigest()[:16]


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    return any(part in lowered for part in SENSITIVE_KEY_PARTS)


class MetadataRejected(ValueError):
    """metadata 含敏感字段或超出允许范围。"""


def sanitize_metadata(raw: Any) -> dict[str, Any]:
    """校验并清洗自定义事件属性。

    只允许扁平标量；命中敏感字段、嵌套结构或超限直接拒绝（不落库）。
    """
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise MetadataRejected("metadata 必须是对象")
    if len(raw) > MAX_METADATA_KEYS:
        raise MetadataRejected(f"metadata 最多 {MAX_METADATA_KEYS} 个字段")
    cleaned: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip():
            raise MetadataRejected("metadata 字段名必须是字符串")
        if len(key) > 64:
            raise MetadataRejected("metadata 字段名过长")
        if _is_sensitive_key(key):
            raise MetadataRejected(f"不允许采集敏感字段: {key}")
        if isinstance(value, bool) or isinstance(value, int):
            cleaned[key] = value
        elif isinstance(value, float):
            cleaned[key] = round(value, 6)
        elif isinstance(value, str):
            if len(value) > MAX_METADATA_VALUE_LEN:
                raise MetadataRejected(f"metadata 字段 {key} 内容过长")
            cleaned[key] = value
        else:
            raise MetadataRejected(f"metadata 字段 {key} 只允许字符串/数字/布尔值")
    if len(json.dumps(cleaned, ensure_ascii=False)) > MAX_METADATA_BYTES:
        raise MetadataRejected("metadata 体积超出限制")
    return cleaned


def domain_allowed(host: str, allowed_domains: list[str] | None) -> bool:
    """域名白名单校验：精确匹配或子域后缀匹配；未配置白名单一律拒绝（fail-closed）。"""
    target = (host or "").strip().lower().rstrip(".")
    if not target:
        return False
    domains = [str(item).strip().lower().lstrip(".").rstrip(".") for item in (allowed_domains or [])]
    domains = [item for item in domains if item]
    if not domains:
        return False
    for domain in domains:
        if target == domain or target.endswith("." + domain):
            return True
    return False


class SlidingWindowLimiter:
    """进程内滑动窗口限流。

    多 worker 部署时每个进程独立计数（与现有 RateLimitMiddleware 同一取舍），
    公开采集入口的限流目标只是抑制异常刷量，不作为安全边界。
    """

    def __init__(self, window_seconds: int = 60) -> None:
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit: int) -> tuple[bool, int]:
        now = time.time()
        queue = self._hits[key]
        while queue and now - queue[0] > self.window:
            queue.popleft()
        if len(queue) >= limit:
            retry_after = max(1, int(self.window - (now - queue[0])))
            return False, retry_after
        queue.append(now)
        return True, 0

    def reset(self) -> None:
        self._hits.clear()


# 公开采集入口的两级限流：属性维度 + 客户端维度
INGEST_LIMITER = SlidingWindowLimiter(window_seconds=60)
PROPERTY_LIMIT_PER_MINUTE = int(os.getenv("TRACKING_PROPERTY_RATE_LIMIT", "600"))
CLIENT_LIMIT_PER_MINUTE = int(os.getenv("TRACKING_CLIENT_RATE_LIMIT", "120"))


def check_rate_limits(property_id: str, client_host: str | None) -> tuple[bool, int, str]:
    """返回 (allowed, retry_after, scope)。scope 用于错误码区分。"""
    allowed, retry_after = INGEST_LIMITER.allow(f"property:{property_id}", PROPERTY_LIMIT_PER_MINUTE)
    if not allowed:
        return False, retry_after, "property"
    allowed, retry_after = INGEST_LIMITER.allow(
        f"client:{property_id}:{client_fingerprint(client_host)}", CLIENT_LIMIT_PER_MINUTE
    )
    if not allowed:
        return False, retry_after, "client"
    return True, 0, ""
