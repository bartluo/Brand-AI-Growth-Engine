"""P4-M26 统一执行追踪上下文（Trace Context）。

设计原则：
- 追踪上下文只在**业务事件产生时**建立（Outbox 写入），此后一律由持久化字段传递，
  绝不在执行期按标题/创建人/相近时间推测关联。
- 上下文只保存标识（UUID / 键名 / 幂等键），**不保存**凭据、完整请求体或敏感业务数据。
- `trace_id` 在整条链路内不可变：重试、人工恢复、子任务都沿用同一 `trace_id`；
  子任务只允许派生新的 `causation_id`，不得覆盖原始 `trace_id`。
- 缺少可靠关联时返回 `None`，由调用方明确标记“未关联”，不填充占位值。

上下文传递链：
    emit_business_event（建立上下文 + 写入事件行 trace_id）
      → Outbox 事件行（trace_id / correlation_id / causation_id 列）
      → ARQ 入队参数（签名覆盖的 trace 字段）
      → Worker 执行期恢复（`resolve_from_job_params`）
      → 业务执行记录（automation_job_records.trace_id）
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GrowthAutomationEvent
from app.models.automation_operations import AutomationTraceContext

logger = logging.getLogger("automation_operations.trace_context")

# ARQ 任务参数中承载追踪上下文的字段名（必须与 worker.queue._JOB_SIGNED_FIELDS 一致）
JOB_PARAM_FIELDS = (
    "trace_id",
    "correlation_id",
    "causation_id",
    "outbox_event_id",
    "business_entity_type",
    "business_entity_id",
    "idempotency_key",
)

# 根上下文来源
ROOT_KIND_BUSINESS_EVENT = "business_event"
ROOT_KIND_MANUAL = "manual"


@dataclass(frozen=True)
class TraceContext:
    """不可变追踪上下文。所有字段为字符串或 None，可直接 JSON 序列化。"""

    trace_id: str
    correlation_id: str | None = None
    causation_id: str | None = None
    outbox_event_id: str | None = None
    business_entity_type: str | None = None
    business_entity_id: str | None = None
    idempotency_key: str | None = None

    def derive(
        self,
        *,
        causation_id: str | None = None,
        outbox_event_id: str | None = None,
        business_entity_type: str | None = None,
        business_entity_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> "TraceContext":
        """派生子上下文：保留原始 trace_id，只允许新增 causation 关系。"""
        return replace(
            self,
            causation_id=causation_id if causation_id is not None else self.causation_id,
            outbox_event_id=(
                outbox_event_id if outbox_event_id is not None else self.outbox_event_id
            ),
            business_entity_type=(
                business_entity_type if business_entity_type is not None
                else self.business_entity_type
            ),
            business_entity_id=(
                business_entity_id if business_entity_id is not None
                else self.business_entity_id
            ),
            idempotency_key=(
                idempotency_key if idempotency_key is not None else self.idempotency_key
            ),
        )

    def job_params(self) -> dict[str, str]:
        """生成写入 ARQ 任务参数的追踪字段（仅非空字段）。"""
        data: dict[str, str] = {"trace_id": self.trace_id}
        for key in JOB_PARAM_FIELDS[1:]:
            value = getattr(self, key)
            if value:
                data[key] = str(value)
        return data

    @classmethod
    def from_job_params(cls, params: dict[str, Any]) -> "TraceContext | None":
        """从已验签的任务参数恢复上下文；缺少 trace_id 返回 None（未关联）。"""
        return resolve_from_job_params(params)

    def to_dict(self) -> dict[str, Any]:
        return {key: getattr(self, key) for key in ("trace_id", *JOB_PARAM_FIELDS[1:])}


def new_root_context(
    *,
    business_entity_type: str,
    business_entity_id: uuid.UUID | str,
    correlation_id: str | None = None,
    idempotency_key: str | None = None,
) -> TraceContext:
    """建立新的根上下文（一个业务触发对应一个新 trace_id）。"""
    trace_id = uuid.uuid4().hex
    return TraceContext(
        trace_id=trace_id,
        correlation_id=correlation_id or trace_id,
        causation_id=None,
        business_entity_type=business_entity_type,
        business_entity_id=str(business_entity_id),
        idempotency_key=idempotency_key,
    )


def persist_context(
    db: Session,
    context: TraceContext,
    *,
    brand_id: uuid.UUID,
    root_kind: str = ROOT_KIND_BUSINESS_EVENT,
    root_reason: str | None = None,
) -> AutomationTraceContext:
    """持久化上下文根记录（与业务事件同事务）。幂等：同一 trace_id 只写一条。"""
    existing = db.execute(
        select(AutomationTraceContext).where(
            AutomationTraceContext.trace_id == context.trace_id
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    row = AutomationTraceContext(
        trace_id=context.trace_id,
        brand_id=brand_id,
        correlation_id=context.correlation_id,
        causation_id=context.causation_id,
        outbox_event_id=context.outbox_event_id,
        business_entity_type=context.business_entity_type,
        business_entity_id=context.business_entity_id,
        idempotency_key=context.idempotency_key,
        root_kind=root_kind,
        root_reason=root_reason,
    )
    db.add(row)
    db.flush()
    return row


def load_context(db: Session, trace_id: str) -> TraceContext | None:
    """按 trace_id 读取上下文根。未登记返回 None（不构造推断值）。"""
    if not trace_id:
        return None
    row = db.execute(
        select(AutomationTraceContext).where(AutomationTraceContext.trace_id == trace_id)
    ).scalar_one_or_none()
    if row is None:
        return None
    return TraceContext(
        trace_id=row.trace_id,
        correlation_id=row.correlation_id,
        causation_id=row.causation_id,
        outbox_event_id=row.outbox_event_id,
        business_entity_type=row.business_entity_type,
        business_entity_id=row.business_entity_id,
        idempotency_key=row.idempotency_key,
    )


def load_context_by_entity(
    db: Session,
    *,
    brand_id: uuid.UUID,
    business_entity_type: str,
    business_entity_id: uuid.UUID,
) -> TraceContext | None:
    """按业务实体查找最近建立的上下文（同一业务触发复用同一 trace_id）。

    只按持久化的实体标识匹配，不按时间/标题/创建人推测。
    """
    row = db.execute(
        select(AutomationTraceContext)
        .where(
            AutomationTraceContext.brand_id == brand_id,
            AutomationTraceContext.business_entity_type == business_entity_type,
            AutomationTraceContext.business_entity_id == business_entity_id,
        )
        .order_by(AutomationTraceContext.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return None
    return TraceContext(
        trace_id=row.trace_id,
        correlation_id=row.correlation_id,
        causation_id=row.causation_id,
        outbox_event_id=row.outbox_event_id,
        business_entity_type=row.business_entity_type,
        business_entity_id=row.business_entity_id,
        idempotency_key=row.idempotency_key,
    )


def context_from_event(event: GrowthAutomationEvent) -> TraceContext | None:
    """从 Outbox 事件行读取上下文。历史事件缺少 trace_id → 返回 None（未关联）。"""
    trace_id = getattr(event, "trace_id", None)
    if not trace_id:
        return None
    return TraceContext(
        trace_id=str(trace_id),
        correlation_id=getattr(event, "correlation_id", None),
        causation_id=getattr(event, "causation_id", None),
        outbox_event_id=str(event.id),
        business_entity_type=event.object_type,
        business_entity_id=str(event.object_id),
        idempotency_key=event.dedup_key,
    )


def resolve_from_job_params(params: dict[str, Any]) -> TraceContext | None:
    """Worker 执行期恢复上下文：只接受已验签的任务参数中的 trace 字段。"""
    if not isinstance(params, dict):
        return None
    trace_id = params.get("trace_id")
    if not trace_id:
        return None
    return TraceContext(
        trace_id=str(trace_id),
        correlation_id=params.get("correlation_id"),
        causation_id=params.get("causation_id"),
        outbox_event_id=params.get("outbox_event_id"),
        business_entity_type=params.get("business_entity_type"),
        business_entity_id=params.get("business_entity_id"),
        idempotency_key=params.get("idempotency_key"),
    )


def merge_job_params(params: dict[str, Any], context: TraceContext | None) -> dict[str, Any]:
    """把上下文写入任务参数（不覆盖已有 trace_id，防止跨链路串号）。"""
    if context is None:
        return params
    merged = dict(params)
    for key, value in context.job_params().items():
        current = merged.get(key)
        if current and key == "trace_id" and str(current) != value:
            # 已存在不同 trace_id：保留原值（上下文不可被后续覆盖）
            continue
        merged[key] = value
    return merged


def utc(value: datetime | None) -> datetime | None:
    from datetime import timezone

    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(
        timezone.utc
    )


__all__ = [
    "JOB_PARAM_FIELDS",
    "ROOT_KIND_BUSINESS_EVENT",
    "ROOT_KIND_MANUAL",
    "TraceContext",
    "context_from_event",
    "load_context",
    "load_context_by_entity",
    "merge_job_params",
    "new_root_context",
    "persist_context",
    "resolve_from_job_params",
    "utc",
]
