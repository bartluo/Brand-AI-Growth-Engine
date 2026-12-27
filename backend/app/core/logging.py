"""结构化日志配置（P4-M35 脱敏版）。"""
from __future__ import annotations

import logging
import re
import sys

from app.core.config import settings

# 敏感字段脱敏：password/token/secret/api_key/authorization 等
_SENSITIVE_PATTERNS = [
    re.compile(r'(?i)(password|passwd|secret|api[_-]?key|token|authorization)\s*[=:]\s*([^\s&,"\'}{]+)'),
    re.compile(r'(?i)(Bearer\s+)[A-Za-z0-9\-._~+/=]+'),
    re.compile(r'(?i)(JWT[_-]?SECRET|QUEUE_JOB_SIGNING_SECRET|SYSTEM_IDENTITY_PRIVATE_KEY|N8N_WEBHOOK_SECRET|PUBLISHING_CREDENTIAL_ENCRYPTION_KEY)\s*=\s*\S+'),
]

_REDACTED = "***"


def redact_message(message: str) -> str:
    """剔除日志消息中的敏感字段值。"""
    if not message:
        return message
    for pattern in _SENSITIVE_PATTERNS:
        message = pattern.sub(lambda m: f"{m.group(1)}={_REDACTED}", message)
    return message


class RedactingFilter(logging.Filter):
    """日志脱敏 Filter：不记录密码、Token、Secret。"""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            record.msg = redact_message(msg)
            record.args = ()
        except Exception:
            pass
        return True


def setup_logging() -> None:
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt='{"level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
        )
    )
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
