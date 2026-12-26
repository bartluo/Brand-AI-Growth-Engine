"""P4-M34 集成层：通过既有 Service 契约编排跨模块业务，不复制业务状态机。

所有跨模块写入均使用 `TransactionalSessionProxy` 在同一事务内调用原有 Service；
执行身份在 Worker 侧从数据库实时解析流程授权人，不允许伪造或权限提升。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.resolver import ResolvedUser
from app.content_factory import content_calendar_service, pipeline
from app.content_factory.platform_adapter import PLATFORM_SPECS
from app.db.session import SessionLocal
from app.growth_execution import service as execution_service
from app.growth_performance import service as performance_service
from app.models.analytics import SearchPerformanceDaily, WebAnalyticsDaily
from app.models.content import ContentAsset, ContentTopic, ContentVersion
from app.models.content_schedule import ContentSchedule
from app.models.content_strategy import ContentPerformance
from app.models.growth_loop import (
    GrowthLoopFlow,
    GrowthLoopFlowStep,
    GrowthLoopRetest,
    GrowthLoopSignal,
)
from app.models.growth_execution import GrowthExecutionTask
from app.models.publishing import PublishingConnection, PublishingRecord
from app.publishing import service as publishing_service
from app.schemas.content_calendar import ScheduleCreate

from .state import (
    CAUSALITY_BOUNDARY,
    GrowthLoopStateError,
    STEP_OWNERSHIP,
    as_utc,
    stable_hash,
    utcnow,
)


class TransactionalSessionProxy:
    """把既有 Service 内部的 commit 收敛为 flush，保证集成步骤原子性。"""

    def __init__(self, db: Session):
        self._db = db

    def __getattr__(self, name: str) -> Any:
        return getattr(self._db, name)

    def commit(self) -> None:
        self._db.flush()

    def rollback(self) -> None:
        raise GrowthLoopStateError(
            "INTEGRATION_ROLLBACK_BLOCKED",
            "集成层禁止局部回滚，必须由编排事务统一提交或回滚",
        )


@dataclass
class StepExecutionResult:
    status: str = "succeeded"
    output_ref: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = True
    next_step_status: str | None = None


def resolve_scoped_auth(
    db: Session, user_id: uuid.UUID | None, brand_id: uuid.UUID, required_permission: str
) -> AuthContext:
    """按当前数据库权限实时构造受限 AuthContext；失败一律拒绝，不提升权限。"""
    if user_id is None:
        raise GrowthLoopStateError("EXECUTOR_MISSING", "流程缺少已授权执行人", 403)
    resolved = ResolvedUser(user_id)
    resolved.load()
    if not resolved._loaded:
        raise GrowthLoopStateError("EXECUTOR_INACTIVE", "流程执行人不存在或已停用", 403)
    if not resolved.is_super_admin:
        if brand_id not in resolved.accessible_brand_ids:
            raise GrowthLoopStateError("BRAND_FORBIDDEN", "执行人无权访问该品牌", 403)
        if required_permission not in resolved.permission_codes:
            raise GrowthLoopStateError(
                "PERMISSION_DENIED", f"执行人缺少权限 {required_permission}", 403
            )
    return AuthContext(
        auth_type="jwt",
        user_id=resolved.user_id,
        brand_ids={brand_id},
        permission_codes=set(resolved.permission_codes),
        is_super_admin=resolved.is_super_admin,
        role_code=resolved.brand_roles.get(brand_id),
    )


def _as_uuid(value: Any) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def _actor(auth: AuthContext) -> str:
    return f"user:{auth.user_id}" if auth.user_id else "api_key"


def _flow_auth(db: Session, flow: GrowthLoopFlow, step_key: str) -> AuthContext:
    executor_user = flow.approved_user_id or flow.created_user_id
    return resolve_scoped_auth(db, executor_user, flow.brand_id, STEP_OWNERSHIP[step_key])


def _flow_payload(flow: GrowthLoopFlow) -> dict[str, Any]:
    return dict(flow.payload or {})


def _set_flow_payload(flow: GrowthLoopFlow, updates: dict[str, Any]) -> None:
    payload = _flow_payload(flow)
    payload.update(updates)
    flow.payload = payload


def _signal_intake(db: Session, flow: GrowthLoopFlow, step: GrowthLoopFlowStep) -> StepExecutionResult:
    signal = db.get(GrowthLoopSignal, flow.signal_id) if flow.signal_id else None
    if signal is None or signal.brand_id != flow.brand_id:
        raise GrowthLoopStateError("SIGNAL_NOT_FOUND", "关联增长信号不存在或跨品牌", 404)
    observed = as_utc(signal.observed_at)
    stale = (utcnow() - observed) > timedelta(days=30)
    if signal.data_state == "unavailable":
        raise GrowthLoopStateError("SIGNAL_UNAVAILABLE", "数据来源不可用，禁止生成执行链路", 422)
    warnings = []
    if signal.data_state in ("insufficient", "stale"):
        warnings.append(f"signal_data_state:{signal.data_state}")
    if stale:
        warnings.append("signal_observed_at_stale")
        _set_flow_payload(flow, {"signal_stale": True})
    _set_flow_payload(flow, {"data_warnings": warnings, "signal_data_state": signal.data_state})
    return StepExecutionResult(
        output_ref={
            "signal_id": str(signal.id),
            "source_type": signal.source_type,
            "source_ref": signal.source_ref,
            "data_state": signal.data_state,
            "warnings": warnings,
            "evidence_refs": signal.evidence_refs,
        }
    )


def _decision_material(db: Session, flow: GrowthLoopFlow, step: GrowthLoopFlowStep) -> StepExecutionResult:
    if flow.decision_id is not None:
        return StepExecutionResult(output_ref={"decision_id": str(flow.decision_id), "idempotent": True})
    signal = db.get(GrowthLoopSignal, flow.signal_id)
    auth = _flow_auth(db, flow, "decision_material")
    proxy = TransactionalSessionProxy(db)
    cfg = _flow_payload(flow)
    evidence_snapshot = {
        "growth_loop_trace_id": flow.trace_id,
        "signal_id": str(signal.id),
        "source_type": signal.source_type,
        "source_ref": signal.source_ref,
        "observed_at": signal.observed_at.isoformat(),
        "window_start": signal.window_start.isoformat() if signal.window_start else None,
        "window_end": signal.window_end.isoformat() if signal.window_end else None,
        "evidence_refs": signal.evidence_refs,
        "raw_payload": signal.raw_payload,
        "data_state": signal.data_state,
        "data_warnings": cfg.get("data_warnings", []),
    }
    decision = performance_service.create_decision(
        proxy,
        auth,
        {
            "brand_id": flow.brand_id,
            "decision_type": cfg.get("decision_type", "content_optimization"),
            "target_type": cfg.get("target_type", "brand"),
            "target_id": cfg.get("target_id"),
            "target_label": cfg.get("target_label"),
            "recommendation": f"基于 {signal.source_type} 信号形成待人工判断的增长建议：{signal.title}",
            "reasoning": signal.summary or "依据增长闭环信号生成的决策材料，仍需人工审核",
            "priority": "medium",
            "confidence": "partial",
            "evidence_snapshot": evidence_snapshot,
        },
        commit=False,
    )
    decision_id = _as_uuid(decision["id"])
    performance_service.submit_decision(proxy, auth, decision_id, note="M34 提交人工判断")
    flow.decision_id = decision_id
    return StepExecutionResult(
        status="awaiting_human",
        output_ref={"decision_id": str(flow.decision_id), "decision_status": "pending_review"},
        next_step_status="awaiting_human",
    )


def _execution_plan(db: Session, flow: GrowthLoopFlow, step: GrowthLoopFlowStep) -> StepExecutionResult:
    if flow.plan_id is not None and flow.task_id is not None:
        return StepExecutionResult(
            output_ref={"plan_id": str(flow.plan_id), "task_id": str(flow.task_id), "idempotent": True}
        )
    if flow.decision_id is None:
        raise GrowthLoopStateError("DECISION_MISSING", "缺少人工决策，禁止创建执行计划", 409)
    auth = _flow_auth(db, flow, "execution_plan")
    proxy = TransactionalSessionProxy(db)
    cfg = _flow_payload(flow)
    plan_name = cfg.get("plan_name") or f"M34 增长闭环计划 {flow.flow_code}"
    plan = execution_service.create_plan(
        proxy,
        auth,
        {
            "brand_id": flow.brand_id,
            "decision_id": flow.decision_id,
            "plan_name": plan_name,
            "objective": cfg.get("objective") or "执行人工批准的增长闭环决策",
            "owner_user_id": str(auth.user_id),
            "apply_template": False,
            "_commit": False,
        },
    )
    plan_id = _as_uuid(plan["plan"]["id"])
    execution_service.start_plan(proxy, auth, plan_id)
    task_type = "content_create" if cfg.get("content_title") else (
        {"seo_geo": "seo_optimize", "governance_analysis": "seo_optimize"}.get(
            cfg.get("source_type", ""), "other"
        )
    )
    task = execution_service.create_task(
        proxy,
        auth,
        {
            "brand_id": flow.brand_id,
            "execution_plan_id": str(plan_id),
            "task_type": task_type,
            "title": cfg.get("task_title") or f"执行增长决策：{cfg.get('content_title') or flow.flow_code}",
            "description": "由 M34 增长闭环从已批准决策拆解，需完成内容生产、审批与发布",
            "owner_user_id": str(auth.user_id),
            "due_at": (utcnow() + timedelta(days=7)).isoformat(),
            "external_reference": f"auto:m34-flow:{flow.id}",
        },
    )
    task_id = _as_uuid(task["id"])
    execution_service.task_action(proxy, auth, task_id, "start", {"note": "M34 执行计划已启动"})
    flow.plan_id = plan_id
    flow.task_id = task_id
    return StepExecutionResult(
        output_ref={"plan_id": str(plan_id), "task_id": str(task_id), "task_status": "in_progress"}
    )


def _create_content_request(db: Session, flow: GrowthLoopFlow, auth: AuthContext) -> ContentAsset:
    cfg = _flow_payload(flow)
    title = cfg.get("content_title") or f"增长闭环内容 · {flow.flow_code}"
    topic = ContentTopic(
        brand_id=flow.brand_id,
        title=title[:300],
        content_type=cfg.get("content_type", "article"),
        target_audience="",
        target_question="",
        search_intent="",
        keywords=[],
        outline=[],
        expected_effect="",
        status="planned",
    )
    db.add(topic)
    db.flush()
    asset = ContentAsset(
        brand_id=flow.brand_id,
        topic_id=topic.id,
        title=title[:300],
        content_type=cfg.get("content_type", "article"),
        status="draft",
        current_version=1,
        generation_meta={"status": "m34_pending", "flow_id": str(flow.id)},
    )
    db.add(asset)
    db.flush()
    return asset


def _link_task_to_asset(db: Session, flow: GrowthLoopFlow, asset: ContentAsset, auth: AuthContext) -> None:
    """内容事实核查后关联真实任务与内容版本（复用 M16 引用校验）。"""
    if flow.task_id is None:
        return
    version_id = db.scalar(
        select(ContentVersion.id).where(
            ContentVersion.asset_id == asset.id,
            ContentVersion.version == asset.current_version,
        )
    )
    execution_service.update_task(
        TransactionalSessionProxy(db),
        auth,
        flow.task_id,
        {
            "content_asset_id": str(asset.id),
            "content_version_id": str(version_id) if version_id else None,
        },
    )


async def _content_production(db: Session, flow: GrowthLoopFlow, step: GrowthLoopFlowStep) -> StepExecutionResult:
    auth = _flow_auth(db, flow, "content_production")
    asset = db.get(ContentAsset, flow.content_asset_id) if flow.content_asset_id else None
    if asset is None:
        asset = _create_content_request(db, flow, auth)
        flow.content_asset_id = asset.id
        db.flush()
    if asset.generation_meta.get("status") != "completed":
        pipeline.generate_asset_in_session(db, asset.id, commit=False)
        asset = db.get(ContentAsset, asset.id)
    if asset.status == "draft":
        # 走 M08 原有状态机：draft → reviewing（事实核查已由 generate_asset_for_topic 完成）
        pipeline.transition_asset_in_session(
            TransactionalSessionProxy(db),
            asset.id,
            "submit",
            note="M34 事实核查完成，提交人工审批",
            created_by=_actor(auth),
            change_note="m34:fact_checked",
            commit=False,
        )
    elif asset.status != "reviewing":
        raise GrowthLoopStateError("CONTENT_STATE_CONFLICT", f"内容状态 {asset.status} 不符合审批前状态", 409)
    flow.content_version = asset.current_version
    _link_task_to_asset(db, flow, asset, auth)
    return StepExecutionResult(
        status="awaiting_human",
        output_ref={
            "content_asset_id": str(asset.id),
            "content_version": asset.current_version,
            "content_status": asset.status,
            "fact_check_report": asset.fact_check_report,
            "quality_scores": asset.quality_scores,
        },
        next_step_status="awaiting_human",
    )


def apply_human_content_approval(
    db: Session,
    flow: GrowthLoopFlow,
    *,
    decision: str,
    note: str,
    auth: AuthContext,
    scheduled_at: Any = None,
    publish_mode: str = "publish",
    publishing_connection_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """人工内容审批关口：审批通过后才创建日历排期，审批本身复用 M08 状态机。"""
    proxy = TransactionalSessionProxy(db)
    asset = db.get(ContentAsset, flow.content_asset_id)
    if asset is None or asset.brand_id != flow.brand_id:
        raise GrowthLoopStateError("CONTENT_NOT_FOUND", "内容资产不存在或跨品牌", 404)
    if decision == "reject":
        if not note.strip():
            raise GrowthLoopStateError("REJECT_REASON_REQUIRED", "驳回内容必须填写理由", 422)
        pipeline.transition_asset_in_session(
            proxy, asset.id, "reject", note=note, created_by=_actor(auth), commit=False
        )
        return {"decision": "reject", "content_status": "rejected"}
    if decision != "approve":
        raise GrowthLoopStateError("INVALID_DECISION", "不支持的审批动作", 422)
    pipeline.transition_asset_in_session(
        proxy, asset.id, "approve", note=note, created_by=_actor(auth), commit=False
    )
    asset = db.get(ContentAsset, asset.id)
    flow.content_version = asset.current_version
    _link_task_to_asset(db, flow, asset, auth)
    conn_id = publishing_connection_id
    if conn_id is None:
        conn = db.scalar(
            select(PublishingConnection.id).where(
                PublishingConnection.brand_id == flow.brand_id,
                PublishingConnection.status == "active",
            ).order_by(PublishingConnection.created_at.asc())
        )
        if conn is None:
            raise GrowthLoopStateError("PUBLISH_CONNECTION_MISSING", "品牌未配置可用发布站点", 409)
        conn_id = conn
    else:
        conn = db.get(PublishingConnection, conn_id)
        if conn is None or conn.brand_id != flow.brand_id or conn.status != "active":
            raise GrowthLoopStateError("PUBLISH_CONNECTION_MISSING", "发布站点不存在或不可用", 409)
    topic = db.get(ContentTopic, asset.topic_id)
    calendar_platform = topic.content_type if topic and topic.content_type in PLATFORM_SPECS else "官网博客"
    when = as_utc(scheduled_at) if scheduled_at else utcnow() + timedelta(seconds=10)
    latest = db.scalar(
        select(func.max(ContentSchedule.scheduled_at)).where(
            ContentSchedule.brand_id == flow.brand_id,
            ContentSchedule.platform == calendar_platform,
        )
    )
    if latest is not None:
        when = max(when, as_utc(latest) + timedelta(hours=1))
    schedule = content_calendar_service.create_schedule(
        proxy,
        ScheduleCreate(
            brand_id=flow.brand_id,
            content_asset_id=asset.id,
            content_version=asset.current_version,
            platform=calendar_platform,
            publishing_connection_id=conn.id,
            scheduled_at=when,
            timezone="UTC",
            publish_mode=publish_mode,
        ),
        auth,
    )
    _set_flow_payload(
        flow,
        {
            "publishing_connection_id": str(conn.id),
            "publish_mode": publish_mode,
            "scheduled_at": when.isoformat(),
            "schedule_id": str(schedule.id),
        },
    )
    return {
        "decision": "approve",
        "content_status": asset.status,
        "content_version": asset.current_version,
        "schedule_id": str(schedule.id),
        "scheduled_at": when.isoformat(),
    }


async def _publish(db: Session, flow: GrowthLoopFlow, step: GrowthLoopFlowStep) -> StepExecutionResult:
    auth = _flow_auth(db, flow, "publish")
    if flow.publishing_record_id is not None:
        prior = db.get(PublishingRecord, flow.publishing_record_id)
        if prior is None or prior.brand_id != flow.brand_id:
            raise GrowthLoopStateError("PUBLISH_RECORD_INVALID", "既有发布记录不存在或跨品牌", 409)
        if prior.publish_status in publishing_service.FINAL_OK_STATUSES:
            return StepExecutionResult(
                output_ref={
                    "publishing_record_id": str(prior.id),
                    "publish_status": prior.publish_status,
                    "external_post_id": prior.external_post_id,
                    "idempotency_key": prior.idempotency_key,
                    "reused_existing_record": True,
                }
            )
    asset = db.get(ContentAsset, flow.content_asset_id)
    if asset is None:
        raise GrowthLoopStateError("CONTENT_NOT_FOUND", "内容资产不存在", 404)
    cfg = _flow_payload(flow)
    conn_id = cfg.get("publishing_connection_id")
    conn = db.get(PublishingConnection, uuid.UUID(conn_id)) if conn_id else db.scalar(
        select(PublishingConnection).where(
            PublishingConnection.brand_id == flow.brand_id,
            PublishingConnection.status == "active",
        ).order_by(PublishingConnection.created_at.asc())
    )
    if conn is None or conn.brand_id != flow.brand_id:
        raise GrowthLoopStateError("PUBLISH_CONNECTION_MISSING", "发布站点不存在或跨品牌", 409)
    # 复用 M07 审批闸门；未审批内容直接失败（不可重试）
    publishing_service.assert_publishable(
        db, asset, expected_brand_id=flow.brand_id, version_number=asset.current_version
    )
    publish_mode = cfg.get("publish_mode", "publish")
    key = publishing_service.build_idempotency_key(conn.id, asset.id, asset.current_version, publish_mode)
    record = db.scalar(select(PublishingRecord).where(PublishingRecord.idempotency_key == key))
    if record is None:
        record, _ = publishing_service.create_or_get_record(
            TransactionalSessionProxy(db),
            asset=asset,
            connection=conn,
            publish_mode=publish_mode,
            request_id=f"m34:{flow.trace_id}",
            actor=_actor(auth),
            version_number=asset.current_version,
        )
    flow.publishing_record_id = record.id
    if record.publish_status in publishing_service.FINAL_OK_STATUSES:
        return StepExecutionResult(
            output_ref={
                "publishing_record_id": str(record.id),
                "publish_status": record.publish_status,
                "external_post_id": record.external_post_id,
                "idempotency_key": record.idempotency_key,
                "reused_existing_record": True,
            }
        )
    if record.publish_status == "failed" and publishing_service.retry_allowed(record):
        publishing_service.reset_for_retry(record)
    db.commit()
    # 外部网络调用在编排事务之外执行；崩溃恢复时按同一幂等键重试，避免重复发布
    result = await publishing_service.execute_publish(record.id)
    db.expire_all()
    flow = db.get(GrowthLoopFlow, flow.id)
    record = db.get(PublishingRecord, record.id)
    status = str(result.get("status") or record.publish_status)
    if record.publish_status in publishing_service.FINAL_OK_STATUSES:
        status = record.publish_status
    if status in publishing_service.FINAL_OK_STATUSES:
        task = db.get(GrowthExecutionTask, flow.task_id) if flow.task_id else None
        if task is not None and task.status != "completed":
            execution_service.task_action(
                TransactionalSessionProxy(db),
                auth,
                flow.task_id,
                "complete",
                {
                    "completion_note": "M34 发布成功并回写任务",
                    "result_summary": f"publishing_record_id={record.id}; status={status}",
                },
            )
        return StepExecutionResult(
            output_ref={
                "publishing_record_id": str(record.id),
                "publish_status": status,
                "external_post_id": record.external_post_id,
                "idempotency_key": record.idempotency_key,
            }
        )
    failure_code = str(result.get("reason") or result.get("error_code") or record.last_error_code or "PUBLISH_FAILED")
    failure_message = str(result.get("message") or record.last_error_message or "发布失败")
    task = db.get(GrowthExecutionTask, flow.task_id) if flow.task_id else None
    if task is not None and task.status not in ("blocked", "completed"):
        execution_service.task_action(
            TransactionalSessionProxy(db),
            auth,
            flow.task_id,
            "block",
            {"note": f"M34 发布失败({failure_code}): {failure_message}"[:2000]},
        )
    return StepExecutionResult(
        status="failed",
        output_ref={
            "publishing_record_id": str(record.id),
            "publish_status": status,
            "error_code": failure_code,
            "retryable": bool(result.get("retryable")),
        },
        error_code=failure_code,
        error_message=failure_message[:2000],
        retryable=bool(result.get("retryable")),
    )


DEFAULT_METRIC_DEFINITIONS = {
    "gsc_clicks": "search_performance_daily.clicks 求和（同品牌、窗口完整覆盖的 UTC 自然日、全维度聚合）",
    "gsc_impressions": "search_performance_daily.impressions 求和（同品牌、窗口完整覆盖的 UTC 自然日）",
    "gsc_ctr": "search_performance_daily.clicks / impressions（无曝光时为 null，不记 0）",
    "ga4_sessions": "web_analytics_daily.sessions 求和（同品牌、窗口完整覆盖的 UTC 自然日）",
    "content_live_pages": "content_performance 中 page_status='live' 的记录数（published_at 落在 [start, end) 内）",
    "publish_status": "publishing_records.publish_status 实际状态（当前时点状态快照，不参与前后差值）",
    "content_status": "content_assets.status 实际状态（当前时点状态快照，不参与前后差值）",
}

# 仅支持上述内置固定口径指标参与计算；自定义 metric_definitions 仅作元数据留存，不执行未经验证的自定义公式。
COMPARABLE_METRIC_KEYS = ("gsc_clicks", "gsc_impressions", "ga4_sessions", "content_live_pages")


def _sum_metric(rows: list, attr: str) -> int | None:
    if not rows:
        return None
    return sum(int(getattr(r, attr) or 0) for r in rows)


def _daily_date_bounds(begin: Any, finish: Any) -> tuple[Any, Any]:
    """每日数据归属规则：仅纳入完整落在 [begin, finish) 内的 UTC 自然日。

    - 起点恰为 00:00 时首日为 begin.date()，否则当日不完整、顺延至次日；
    - 末日一律满足 date < finish.date()（finish 非 00:00 时，finish 当日不完整、不纳入）。
    因 before_end <= after_start，前后窗口的日集合严格不相交，交界日绝不重复计入。
    """
    first_date = begin.date() if begin.time() == time.min else begin.date() + timedelta(days=1)
    last_date_excl = finish.date()
    return first_date, last_date_excl


def _window_metrics(
    db: Session, brand_id: uuid.UUID, start: Any, end: Any, asset_id: uuid.UUID | None
) -> tuple[dict[str, Any], dict[str, Any], list[str], dict[str, Any]]:
    begin, finish = as_utc(start), as_utc(end)
    first_date, last_date_excl = _daily_date_bounds(begin, finish)
    start_aligned = begin.time() == time.min
    end_aligned = finish.time() == time.min
    daily_granularity_limited = not (start_aligned and end_aligned)
    partial_dates = sorted({
        d.isoformat() for d, aligned in ((begin.date(), start_aligned), (finish.date(), end_aligned)) if not aligned
    })
    gsc = db.scalars(
        select(SearchPerformanceDaily).where(
            SearchPerformanceDaily.brand_id == brand_id,
            SearchPerformanceDaily.date >= first_date,
            SearchPerformanceDaily.date < last_date_excl,
        )
    ).all()
    ga4 = db.scalars(
        select(WebAnalyticsDaily).where(
            WebAnalyticsDaily.brand_id == brand_id,
            WebAnalyticsDaily.date >= first_date,
            WebAnalyticsDaily.date < last_date_excl,
        )
    ).all()
    # 精确时间戳数据按半开区间 [begin, finish) 过滤，保证首尾相接窗口边界点不重复计入。
    perf = db.scalars(
        select(ContentPerformance).where(
            ContentPerformance.brand_id == brand_id,
            ContentPerformance.published_at >= begin,
            ContentPerformance.published_at < finish,
        )
    ).all()
    clicks = _sum_metric(gsc, "clicks")
    impressions = _sum_metric(gsc, "impressions")
    sessions = _sum_metric(ga4, "sessions")
    metrics = {
        "gsc_clicks": clicks,
        "gsc_impressions": impressions,
        "gsc_ctr": (round(clicks / impressions, 8) if clicks is not None and impressions else None),
        "ga4_sessions": sessions,
        "content_live_pages": sum(1 for r in perf if r.page_status == "live") if perf else None,
    }
    samples = {
        "search_performance_daily_rows": len(gsc),
        "web_analytics_daily_rows": len(ga4),
        "content_performance_rows": len(perf),
    }
    missing = []
    if not gsc:
        missing.append("search_performance_daily")
    if not ga4:
        missing.append("web_analytics_daily")
    if not perf:
        missing.append("content_performance")
    window_meta = {
        "daily_first_date": first_date.isoformat() if first_date < last_date_excl else None,
        "daily_last_date": (last_date_excl - timedelta(days=1)).isoformat() if first_date < last_date_excl else None,
        "daily_granularity_limited": daily_granularity_limited,
        "excluded_partial_boundary_dates": partial_dates,
    }
    return metrics, samples, missing, window_meta


def create_retest_snapshot(db: Session, flow: GrowthLoopFlow, step: GrowthLoopFlowStep) -> GrowthLoopRetest:
    """建立不可变复测快照：严格区分执行完成、发布成功与增长效果改善。"""
    existing = db.scalar(select(GrowthLoopRetest).where(GrowthLoopRetest.flow_id == flow.id))
    if existing is not None:
        return existing
    cfg = _flow_payload(flow)
    now = utcnow()
    published_at = now
    asset = db.get(ContentAsset, flow.content_asset_id) if flow.content_asset_id else None
    record = db.get(PublishingRecord, flow.publishing_record_id) if flow.publishing_record_id else None
    if record and record.published_at:
        published_at = as_utc(record.published_at)
    elif asset and asset.published_at:
        published_at = as_utc(asset.published_at)
    before_start = as_utc(cfg["before_window_start"]) if cfg.get("before_window_start") else published_at - timedelta(days=14)
    before_end = as_utc(cfg["before_window_end"]) if cfg.get("before_window_end") else published_at
    after_start = as_utc(cfg["after_window_start"]) if cfg.get("after_window_start") else published_at
    after_end = as_utc(cfg["after_window_end"]) if cfg.get("after_window_end") else published_at + timedelta(days=14)
    if not (before_start < before_end and after_start < after_end and before_end <= after_start):
        raise GrowthLoopStateError("INVALID_RETEST_WINDOW", "复测窗口起止时间必须不重叠且起止合法", 422)
    before_metrics, before_samples, before_missing, before_window_meta = _window_metrics(
        db, flow.brand_id, before_start, before_end, asset.id if asset else None
    )
    after_metrics, after_samples, after_missing, after_window_meta = _window_metrics(
        db, flow.brand_id, after_start, after_end, asset.id if asset else None
    )
    before_metrics["content_status"] = "published" if asset and asset.status == "published" else (
        asset.status if asset else None
    )
    after_metrics["content_status"] = before_metrics["content_status"]
    before_metrics["publish_status"] = record.publish_status if record else None
    after_metrics["publish_status"] = record.publish_status if record else None
    requested_definitions = cfg.get("metric_definitions") or {}
    definitions = dict(DEFAULT_METRIC_DEFINITIONS)
    missing_data = sorted(set(before_missing + after_missing))
    # 真实 0 值是有效观测：只要前后两侧都有采集记录（非 None）即可比较；无记录才为 None。
    comparable = [
        key for key in COMPARABLE_METRIC_KEYS
        if before_metrics.get(key) is not None and after_metrics.get(key) is not None
    ]
    daily_granularity_limited = (
        before_window_meta["daily_granularity_limited"] or after_window_meta["daily_granularity_limited"]
    )
    limitations = [
        "仅基于同品牌聚合观测数据，未控制外部流量、季节性与并行变更，不构成因果证明",
    ]
    if missing_data:
        limitations.append(
            f"缺失数据来源：{', '.join(missing_data)}；无记录指标保留为 null（不转为 0），缺失来源未参与差值比较"
        )
    if daily_granularity_limited:
        limitations.append(
            "窗口起止未对齐 UTC 自然日 00:00 边界，日粒度统计仅汇总完整覆盖的自然日，"
            "无法精确区分同一自然日内的前后边界，不作为精确前后对照依据"
        )
    if requested_definitions:
        limitations.append(
            "自定义 metric_definitions 仅作为请求元数据保存于 comparison_meta.requested_metric_definitions，"
            "未参与计算；实际计算仅采用 metric_definitions 中列出的内置固定口径指标"
        )

    comparison_meta = {
        "daily_rule": "complete_utc_calendar_days_within_[start,end): start 非 00:00 顺延至次日，date < end.date()",
        "timestamp_rule": "half_open_[start,end): published_at >= start and published_at < end",
        "daily_granularity_limited": daily_granularity_limited,
        "before_window": before_window_meta,
        "after_window": after_window_meta,
        "missing_data_by_window": {"before": sorted(before_missing), "after": sorted(after_missing)},
        "requested_metric_definitions": requested_definitions,
        "custom_metric_definitions_applied": False,
        "supported_metric_keys": sorted(DEFAULT_METRIC_DEFINITIONS.keys()),
        "candidate_comparable_metrics": comparable,
    }

    if not comparable:
        sufficiency, outcome = "insufficient", "insufficient_data"
        conclusion = "执行前后指标数据不足，无法判定增长效果；不得将任务完成或发布成功视为增长成功。"
    elif daily_granularity_limited:
        # 日粒度边界无法精确区分前后，即使有数据也不能输出虚假的精确改善/下降结论。
        sufficiency, outcome = "limited", "inconclusive"
        conclusion = (
            f"前后窗口存在非整自然日边界，日粒度指标虽记录完整自然日汇总（候选可比较 {len(comparable)} 项），"
            "但无法精确区分交界自然日内的前后变化，结论为 inconclusive（limited），不产生虚假的精确比较；"
            "不得将任务完成或发布成功视为增长成功。"
        )
    else:
        deltas = {key: after_metrics[key] - before_metrics[key] for key in comparable}
        improvements = sum(1 for key, delta in deltas.items() if delta > 0)
        regressions = sum(1 for key, delta in deltas.items() if delta < 0)
        if improvements and not regressions:
            outcome = "observed_improvement"
        elif regressions and not improvements:
            outcome = "observed_regression"
        elif improvements and regressions:
            outcome = "inconclusive"
        else:
            outcome = "no_observed_improvement"
        sufficiency = "limited" if missing_data else "sufficient"
        coverage_note = (
            f"仅覆盖部分数据来源，缺失来源（{', '.join(missing_data)}）未参与比较；" if missing_data else ""
        )
        conclusion = (
            f"观测窗口内可比较指标 {len(comparable)} 项，变化量 {deltas}；{coverage_note}"
            "仅为相关性观测，不构成因果证明；不得将任务完成或发布成功视为增长成功。"
        )
    comparison_meta["compared_metrics"] = [] if (not comparable or daily_granularity_limited) else comparable
    payload = {
        "flow_id": str(flow.id),
        "signal_id": str(flow.signal_id) if flow.signal_id else None,
        "decision_id": str(flow.decision_id) if flow.decision_id else None,
        "plan_id": str(flow.plan_id) if flow.plan_id else None,
        "task_id": str(flow.task_id) if flow.task_id else None,
        "content_asset_id": str(asset.id) if asset else None,
        "content_version": asset.current_version if asset else None,
        "publishing_record_id": str(record.id) if record else None,
        "windows": {
            "before": [before_start.isoformat(), before_end.isoformat()],
            "after": [after_start.isoformat(), after_end.isoformat()],
        },
        "before_metrics": before_metrics,
        "after_metrics": after_metrics,
        "comparison_meta": comparison_meta,
        "outcome": outcome,
    }
    retest = GrowthLoopRetest(
        brand_id=flow.brand_id,
        flow_id=flow.id,
        step_id=step.id,
        signal_id=flow.signal_id,
        decision_id=flow.decision_id,
        plan_id=flow.plan_id,
        task_id=flow.task_id,
        content_asset_id=asset.id if asset else None,
        content_version=asset.current_version if asset else None,
        publishing_record_id=record.id if record else None,
        before_window_start=before_start,
        before_window_end=before_end,
        after_window_start=after_start,
        after_window_end=after_end,
        metric_definitions=definitions,
        comparison_meta=comparison_meta,
        before_metrics=before_metrics,
        after_metrics=after_metrics,
        sample_sizes={"before": before_samples, "after": after_samples},
        data_sources=["search_performance_daily", "web_analytics_daily", "content_performance", "publishing_records"],
        missing_data=missing_data,
        data_sufficiency=sufficiency,
        outcome=outcome,
        conclusion=conclusion,
        limitations=limitations,
        causality_boundary=CAUSALITY_BOUNDARY,
        evidence_hash=stable_hash(payload),
        executed_by="m34:service",
    )
    db.add(retest)
    db.flush()
    return retest


def _retest_step(db: Session, flow: GrowthLoopFlow, step: GrowthLoopFlowStep) -> StepExecutionResult:
    retest = create_retest_snapshot(db, flow, step)
    return StepExecutionResult(
        status="awaiting_human",
        output_ref={
            "retest_id": str(retest.id),
            "data_sufficiency": retest.data_sufficiency,
            "outcome": retest.outcome,
            "missing_data": retest.missing_data,
            "evidence_hash": retest.evidence_hash,
        },
        next_step_status="awaiting_human",
    )


def recover_publish_for_retry(db: Session, flow: GrowthLoopFlow, auth: AuthContext) -> dict[str, Any]:
    """失败发布的人工恢复：仅复用 M07 幂等记录与 reset_for_retry，禁止新建重复发布记录。"""
    record = db.get(PublishingRecord, flow.publishing_record_id) if flow.publishing_record_id else None
    if record is None:
        raise GrowthLoopStateError("PUBLISH_RECORD_MISSING", "没有可恢复的发布记录", 404)
    if not publishing_service.retry_allowed(record):
        raise GrowthLoopStateError("PUBLISH_NOT_RETRYABLE", "该发布失败不可自动重试，需先处理失败原因", 409)
    publishing_service.reset_for_retry(record)
    if flow.task_id is not None:
        execution_service.task_action(
            TransactionalSessionProxy(db), auth, flow.task_id, "resume", {"note": "M34 发布失败人工恢复"}
        )
    db.flush()
    return {"publishing_record_id": str(record.id), "publish_status": record.publish_status}
