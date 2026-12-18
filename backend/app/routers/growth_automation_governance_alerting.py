"""P4-M24 治理预警自动巡检与通知闭环 API 路由。

前缀：/api/v1/growth-automation/governance（与 M23 同一命名空间）

RBAC（最小必要权限，不扩大权限）：
- 读接口（GET schedules / schedule-runs / changes / notifications / subscriptions / sla）：content.view；
- 巡检计划增改、暂停、恢复、手动执行、通知已读/确认/忽略、订阅写入：content.edit；
- 品牌级默认订阅策略（管理员管理他人订阅）：content.edit + 品牌访问权。

品牌隔离：AuthContext.can_access_brand，跨品牌一律 403 / 404。
安全边界（硬约束）：
- 本路由绝不修改规则、触发条件、动作参数，不启用/暂停/禁用规则，不创建规则版本，
  不发布/回退规则，不绕过 M18，不自动投放广告、不扣款、不调整预算、不自动批准决策；
- 巡检执行调用 M23 正式治理扫描服务，不复制冲突检测算法；
- 通知订阅只是通知偏好，**不构成品牌访问授权**；
- GET 无写入副作用；通知状态不可伪造（read / acknowledged / dismissed 只由用户动作产生）。
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.automation_governance.alerting import (
    notifications as notify_svc,
    queries as alerting_queries,
    schedules as schedules_svc,
    sla as sla_svc,
    worker as worker_svc,
)
from app.automation_governance.config import _raise, as_uuid
from app.db.session import get_db

router = APIRouter(
    prefix="/api/v1/growth-automation/governance",
    tags=["P4-M24 治理预警自动巡检与通知闭环"],
)

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]


def _actor(auth: AuthContext) -> str:
    if auth.user_id:
        return f"user:{auth.user_id}"
    if auth.api_key_id:
        return f"apikey:{auth.api_key_id}"
    return "system"


# ============================================================
# 巡检计划
# ============================================================


@router.get("/schedules", dependencies=VIEW)
def list_schedules(
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """治理巡检计划列表（含最近执行 / 下次执行 / 连续失败）。"""
    return alerting_queries.list_schedules(db, auth, brand_id, status, page, page_size)


@router.post("/schedules", dependencies=EDIT)
def create_schedule(
    payload: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """创建巡检计划（同品牌相同配置返回既有计划，created=False）。"""
    brand_id = as_uuid(payload.get("brand_id"))
    if brand_id is None:
        _raise(422, "BRAND_REQUIRED", "brand_id 必填且必须为合法 UUID")
    row, created = schedules_svc.create_schedule(db, auth, brand_id, payload, _actor(auth))
    db.commit()
    db.refresh(row)
    return {"schedule": alerting_queries.schedule_detail(db, row), "created": created}


@router.get("/schedules/{schedule_id}", dependencies=VIEW)
def get_schedule(
    schedule_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    row = schedules_svc.load_schedule(db, auth, schedule_id)
    return alerting_queries.schedule_detail(db, row)


@router.patch("/schedules/{schedule_id}", dependencies=EDIT)
def update_schedule(
    schedule_id: uuid.UUID,
    payload: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    row = schedules_svc.update_schedule(db, auth, schedule_id, payload, _actor(auth))
    db.commit()
    db.refresh(row)
    return alerting_queries.schedule_detail(db, row)


@router.post("/schedules/{schedule_id}/pause", dependencies=EDIT)
def pause_schedule(
    schedule_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    row = schedules_svc.pause_schedule(db, auth, schedule_id, _actor(auth))
    db.commit()
    db.refresh(row)
    return alerting_queries.schedule_detail(db, row)


@router.post("/schedules/{schedule_id}/resume", dependencies=EDIT)
def resume_schedule(
    schedule_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    row = schedules_svc.resume_schedule(db, auth, schedule_id, _actor(auth))
    db.commit()
    db.refresh(row)
    return alerting_queries.schedule_detail(db, row)


@router.post("/schedules/{schedule_id}/run", dependencies=EDIT)
def run_schedule_now(
    schedule_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """立即执行一次巡检（生成执行记录并由当前进程领取执行，幂等）。"""
    row = schedules_svc.load_schedule(db, auth, schedule_id)
    if row.status != "active":
        _raise(409, "SCHEDULE_PAUSED", "巡检计划已暂停，恢复后才能执行")
    run, created = schedules_svc.create_run(
        db, row, trigger="manual", requested_by=_actor(auth)
    )
    db.flush()
    if not created and run.status not in ("pending",):
        return {"run": alerting_queries.run_detail(db, run), "created": False}
    claimed = schedules_svc.claim_runs(db, limit=1, worker_id=f"manual:{_actor(auth)}")
    target = next((item for item in claimed if item.id == run.id), None)
    if target is not None:
        worker_svc.execute_run(db, target, worker_id="manual")
    db.commit()
    db.refresh(run)
    return {"run": alerting_queries.run_detail(db, run), "created": created}


# ============================================================
# 巡检执行历史
# ============================================================


@router.get("/schedule-runs", dependencies=VIEW)
def list_schedule_runs(
    brand_id: uuid.UUID = Query(...),
    schedule_id: uuid.UUID | None = Query(None),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return alerting_queries.list_runs(db, auth, brand_id, schedule_id, status, page, page_size)


@router.get("/schedule-runs/{run_id}", dependencies=VIEW)
def get_schedule_run(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return alerting_queries.run_detail_by_id(db, auth, run_id)


@router.post("/schedule-runs/{run_id}/retry", dependencies=EDIT)
def retry_schedule_run(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """人工恢复：对达到重试上限的执行重新排队（保留原执行历史，新执行追加）。"""
    return alerting_queries.retry_run(db, auth, run_id, _actor(auth))


# ============================================================
# 风险变化
# ============================================================


@router.get("/changes", dependencies=VIEW)
def list_changes(
    brand_id: uuid.UUID = Query(...),
    change_type: str | None = Query(None),
    issue_id: uuid.UUID | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return alerting_queries.list_changes(db, auth, brand_id, change_type, issue_id, page, page_size)


@router.get("/changes/{change_id}", dependencies=VIEW)
def get_change(
    change_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return alerting_queries.change_detail_by_id(db, auth, change_id)


# ============================================================
# 通知中心
# ============================================================


@router.get("/notifications", dependencies=VIEW)
def list_notifications(
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(None),
    notification_type: str | None = Query(None),
    severity: str | None = Query(None),
    unread_only: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """当前用户的治理预警通知（只返回本人通知）。"""
    return notify_svc.list_notifications(
        db,
        auth,
        brand_id,
        status=status,
        notification_type=notification_type,
        severity=severity,
        unread_only=unread_only,
        page=page,
        page_size=page_size,
    )


@router.get("/notifications/{notification_id}", dependencies=VIEW)
def get_notification(
    notification_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    row = notify_svc.load_notification(db, auth, notification_id)
    return notify_svc.notification_detail(db, row)


@router.post("/notifications/{notification_id}/read", dependencies=VIEW)
def read_notification(
    notification_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    row = notify_svc.act_on_notification(db, auth, notification_id, "read", _actor(auth))
    db.commit()
    db.refresh(row)
    return notify_svc.notification_detail(db, row)


@router.post("/notifications/{notification_id}/acknowledge", dependencies=EDIT)
def acknowledge_notification(
    notification_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    row = notify_svc.act_on_notification(db, auth, notification_id, "acknowledge", _actor(auth))
    db.commit()
    db.refresh(row)
    return notify_svc.notification_detail(db, row)


@router.post("/notifications/{notification_id}/dismiss", dependencies=EDIT)
def dismiss_notification(
    notification_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    row = notify_svc.act_on_notification(db, auth, notification_id, "dismiss", _actor(auth))
    db.commit()
    db.refresh(row)
    return notify_svc.notification_detail(db, row)


# ============================================================
# 订阅
# ============================================================


@router.get("/subscriptions", dependencies=VIEW)
def list_subscriptions(
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return notify_svc.list_subscriptions(db, auth, brand_id)


@router.put("/subscriptions", dependencies=EDIT)
def upsert_subscription(
    payload: dict[str, Any] = Body(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    target_user_id = as_uuid(payload.get("user_id"))
    row, created = notify_svc.upsert_subscription(
        db, auth, payload, _actor(auth), target_user_id=target_user_id
    )
    db.commit()
    db.refresh(row)
    return {"subscription": notify_svc.subscription_detail(db, row), "created": created}


@router.get("/subscriptions/{subscription_id}", dependencies=VIEW)
def get_subscription(
    subscription_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return notify_svc.get_subscription(db, auth, subscription_id)


# ============================================================
# SLA
# ============================================================


@router.get("/sla/overview", dependencies=VIEW)
def sla_overview(
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return sla_svc.sla_overview(db, auth, brand_id)


@router.get("/sla/issues", dependencies=VIEW)
def sla_issues(
    brand_id: uuid.UUID = Query(...),
    bucket: str | None = Query(None),
    risk_level: str | None = Query(None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return sla_svc.sla_issues(db, auth, brand_id, bucket=bucket, risk_level=risk_level)


# ============================================================
# 运营概览（巡检 / 变化 / 通知 / SLA 汇总，供前端工作台）
# ============================================================


@router.get("/alerting-overview", dependencies=VIEW)
def alerting_overview(
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    return alerting_queries.alerting_overview(db, auth, brand_id)
