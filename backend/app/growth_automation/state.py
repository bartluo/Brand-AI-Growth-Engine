"""P4-M17-R1 运行实例状态机（唯一权威定义）。

允许的流转（非法流转一律拒绝，并保留错误信息）：
    pending     → evaluating / cancelled
    evaluating  → waiting / running / cancelled
    waiting     → evaluating / cancelled
    running     → succeeded / failed / waiting（执行中发现前置条件未满足） / cancelled
    failed      → pending（仅合法重试） / manual_review / cancelled
    succeeded   → （终态，不可再流转）
    manual_review → pending（人工授权重试） / cancelled
    cancelled   → （终态）

`manual_review` 是人工控制状态：自动 Worker 永不领取它，只有显式人工授权才能回到 `pending`。
"""
from __future__ import annotations

from app.models.growth_automation import RUN_STATUSES

RUN_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "pending": ("evaluating", "cancelled"),
    "evaluating": ("waiting", "running", "cancelled"),
    "waiting": ("evaluating", "cancelled"),
    "running": ("succeeded", "failed", "waiting", "cancelled"),
    "failed": ("pending", "manual_review", "cancelled"),
    "succeeded": (),
    "manual_review": ("pending", "cancelled"),
    "cancelled": (),
}

# 终态：不允许再被 Worker 领取
TERMINAL_STATUSES = ("succeeded", "cancelled")

# 人工控制状态：自动 Worker 不得抢占
MANUAL_STATUSES = ("manual_review",)

# 失败分类：决定重试策略
FAILURE_CLASSES = (
    "transient",      # 可重试：网络抖动、锁冲突、外部依赖暂不可用
    "validation",     # 不可重试：参数/前置条件不合法
    "permission",     # 不可重试：权限边界（禁止绕过审批）
    "business",       # 不可重试：业务规则拒绝
    "exhausted",      # 重试耗尽（系统自动标记）
)

# 不可重试的失败分类
NON_RETRYABLE_CLASSES = ("validation", "permission", "business")


class InvalidTransition(Exception):
    """非法状态流转。"""

    def __init__(self, from_status: str, to_status: str, reason: str = "") -> None:
        self.from_status = from_status
        self.to_status = to_status
        self.reason = reason or f"运行实例状态 {from_status} 不能流转到 {to_status}"
        super().__init__(self.reason)


def is_valid_status(status: str) -> bool:
    return status in RUN_STATUSES


def can_transition(from_status: str, to_status: str) -> bool:
    return to_status in RUN_TRANSITIONS.get(from_status, ())


def assert_transition(from_status: str, to_status: str) -> None:
    if not can_transition(from_status, to_status):
        raise InvalidTransition(from_status, to_status)
