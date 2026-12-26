"""P4-M34 增长闭环状态机与口径常量。

流程与步骤状态只在此定义；Worker 与 API 必须共同遵守，禁止跨状态跃迁。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.core.exceptions import AppError
from app.models.growth_loop import FLOW_STEP_DEFINITIONS  # re-export convenience


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime | str) -> datetime:
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


FLOW_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"running", "cancelled"},
    "running": {"awaiting_human", "paused", "failed", "completed", "cancelled"},
    "awaiting_human": {"running", "paused", "failed", "completed", "cancelled"},
    "paused": {"running", "cancelled"},
    "failed": {"running", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}

STEP_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"running", "awaiting_human", "cancelled"},
    "running": {"succeeded", "awaiting_human", "failed", "dead_letter", "cancelled", "pending"},
    "awaiting_human": {"succeeded", "failed", "dead_letter", "cancelled", "pending"},
    "failed": {"pending", "running", "dead_letter", "cancelled"},
    "dead_letter": {"pending", "cancelled"},
    "succeeded": set(),
    "cancelled": set(),
}

LEASE_SECONDS = 300
MAX_ATTEMPTS = 3
BACKOFF_BASE_SECONDS = 5
BACKOFF_MAX_SECONDS = 300
MAX_RETENTION_DAYS = 30
MAX_STALE_SIGNAL_DAYS = 7

CAUSALITY_BOUNDARY = (
    "本复测为观测性前后对比，仅描述同期指标变化与相关性，不构成因果证明；"
    "未控制外部流量、季节性和其他并行变更，不得据此自动宣布实验胜出或增长成功。"
)

STEP_OWNERSHIP: dict[str, str] = {
    "signal_intake": "growth.view",
    "decision_material": "growth.view",
    "human_decision": "growth.approve",
    "execution_plan": "growth.edit",
    "content_production": "content.edit",
    "human_content_approval": "content.publish",
    "publish": "content.publish",
    "retest": "growth.view",
    "human_retest_review": "growth.approve",
}


class GrowthLoopStateError(AppError):
    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(code=code, message=message, status_code=status_code)


def assert_flow_transition(current: str, target: str) -> None:
    if target not in FLOW_TRANSITIONS.get(current, set()):
        raise GrowthLoopStateError(
            "INVALID_FLOW_TRANSITION",
            f"流程不允许从 {current} 转为 {target}",
        )


def assert_step_transition(current: str, target: str) -> None:
    if target not in STEP_TRANSITIONS.get(current, set()):
        raise GrowthLoopStateError(
            "INVALID_STEP_TRANSITION",
            f"步骤不允许从 {current} 转为 {target}",
        )


def backoff_seconds(attempt: int) -> int:
    return min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * (2 ** max(0, attempt - 1)))


def stable_hash(payload: Any) -> str:
    import hashlib
    import json

    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
