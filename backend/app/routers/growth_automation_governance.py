"""P4-M23 自动化规则全局治理与冲突预警 API 路由。

前缀：/api/v1/growth-automation/governance
RBAC（最小必要权限，不扩大权限）：
- 读接口（GET）：content.view；
- 执行治理扫描（POST /scans）：content.edit —— 扫描本身只读检测，仅写治理表；
- 治理问题人工处置（POST /issues/{id}/review）：content.edit；
- 创建 M16 人工整改任务（POST /issues/{id}/create-task）：content.publish。
品牌隔离：AuthContext.can_access_brand，跨品牌一律 403。

安全边界（硬约束）：
- 本路由绝不修改规则、触发条件、动作参数，不启用/暂停/禁用规则，不创建规则版本，
  不发布规则，不绕过 M18 仿真，不自动回退，不投放广告、不扣款、不调整预算；
- 创建整改任务复用 M16 正式服务与状态机（growth_execution.service.create_task）；
- GET 无写入副作用；扫描幂等（同品牌 + 同范围 + 同规则版本快照返回既有记录）；
- 历史治理扫描不可覆盖；下一次扫描未发现的问题不删除历史问题。
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy.orm import Session

from app.auth.context import AuthContext
from app.auth.dependencies import get_auth_context, require_permission
from app.automation_governance import issues, queries, scans
from app.db.session import get_db

router = APIRouter(
    prefix="/api/v1/growth-automation/governance",
    tags=["P4-M23 自动化规则全局治理与冲突预警"],
)

VIEW = [Depends(require_permission("content.view"))]
EDIT = [Depends(require_permission("content.edit"))]
PUBLISH = [Depends(require_permission("content.publish"))]


def _actor(auth: AuthContext) -> str:
    if auth.user_id:
        return f"user:{auth.user_id}"
    if auth.api_key_id:
        return f"apikey:{auth.api_key_id}"
    return "system"


# ============================================================
# 只读查询（GET 无写入副作用）
# ============================================================


@router.get("/overview", dependencies=VIEW)
def get_overview(
    brand_id: uuid.UUID = Query(...),
    window_days: int | None = Query(None, ge=1, le=31),
    timezone_offset_minutes: int = Query(480, ge=-720, le=840),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """全局规则治理概览（真实规则 / 运行 / 风险 / 治理问题统计）。"""
    return queries.overview(db, auth, brand_id, window_days, timezone_offset_minutes)


@router.get("/rules", dependencies=VIEW)
def list_rules(
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """规则治理列表（版本快照可用性、仿真 / 诊断证据是否过期、关联治理问题）。"""
    return queries.list_rules(db, auth, brand_id, status, page, page_size)


@router.get("/conflicts", dependencies=VIEW)
def list_conflicts(
    brand_id: uuid.UUID = Query(...),
    risk_type: str | None = Query(None),
    risk_level: str | None = Query(None),
    risk_category: str | None = Query(None),
    rule_ids: str | None = Query(None),
    window_days: int | None = Query(None, ge=1, le=31),
    timezone_offset_minutes: int = Query(480, ge=-720, le=840),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """冲突与风险列表（按当前规则版本快照实时只读检测，不落库、不覆盖扫描历史）。"""
    parsed: list[uuid.UUID] = []
    for raw in (rule_ids or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            parsed.append(uuid.UUID(raw))
        except ValueError:
            from app.automation_governance.config import _raise

            _raise(422, "INVALID_RULE_ID", "rule_ids 包含非法 UUID")
    return queries.conflicts(
        db, auth, brand_id, risk_type, risk_level, risk_category, parsed,
        window_days, timezone_offset_minutes, page, page_size,
    )


@router.get("/conflicts/{conflict_id}", dependencies=VIEW)
def get_conflict(
    conflict_id: str,
    brand_id: uuid.UUID = Query(...),
    window_days: int | None = Query(None, ge=1, le=31),
    timezone_offset_minutes: int = Query(480, ge=-720, le=840),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """冲突详情（含关联治理问题）。"""
    return queries.conflict_detail(
        db, auth, brand_id, conflict_id, window_days, timezone_offset_minutes
    )


@router.get("/scans", dependencies=VIEW)
def list_scans(
    brand_id: uuid.UUID = Query(...),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """治理扫描历史（追加式，不覆盖）。"""
    return queries.list_scans(db, auth, brand_id, page, page_size)


@router.get("/scans/{scan_id}", dependencies=VIEW)
def get_scan(
    scan_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """治理扫描详情（含风险明细快照）。"""
    return queries.scan_detail(db, auth, scan_id)


@router.get("/issues", dependencies=VIEW)
def list_issues(
    brand_id: uuid.UUID = Query(...),
    status: str | None = Query(None),
    risk_level: str | None = Query(None),
    risk_type: str | None = Query(None),
    risk_category: str | None = Query(None),
    rule_id: uuid.UUID | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """治理问题列表（支持状态 / 风险等级 / 风险类型 / 规则筛选）。"""
    return queries.list_issues(
        db, auth, brand_id, status, risk_level, risk_type, risk_category, rule_id,
        page, page_size,
    )


@router.get("/issues/{issue_id}", dependencies=VIEW)
def get_issue(
    issue_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """治理问题详情（含 M21 建议 / M22 实施复盘关联与最近扫描）。"""
    return queries.issue_detail(db, auth, issue_id)


@router.get("/issues/{issue_id}/history", dependencies=VIEW)
def get_issue_history(
    issue_id: uuid.UUID,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """治理问题处理历史（状态变更 + 人工治理决策，按时间升序）。"""
    row = issues.load_issue(db, auth, issue_id)
    return {"issue_id": str(row.id), "items": issues.issue_history(db, row)}


# ============================================================
# 写接口（只写治理表；绝不修改自动化规则）
# ============================================================


@router.post("/scans", dependencies=EDIT)
def create_scan(
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """执行治理扫描（需 content.edit）。

    只读检测 M17-M22 真实数据，写入治理扫描快照与治理问题；
    同品牌 + 同扫描范围 + 同规则版本快照重复请求返回既有扫描（幂等，不覆盖历史）。
    """
    body = payload or {}
    brand_id = body.get("brand_id")
    from app.automation_governance.config import as_uuid, _raise

    parsed_brand = as_uuid(brand_id)
    if parsed_brand is None:
        _raise(422, "BRAND_REQUIRED", "brand_id 必填且必须为合法 UUID")
    scan, created = scans.run_scan(db, auth, parsed_brand, body, _actor(auth))
    db.commit()
    db.refresh(scan)
    result = queries.scan_detail(db, auth, scan.id)
    result["created"] = created
    return result


@router.post("/issues/{issue_id}/review", dependencies=EDIT)
def review_issue(
    issue_id: uuid.UUID,
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """提交人工治理决策（需 content.edit）。

    支持：接受风险 / 标记误报 / 关联 M21 建议 / 关联 M22 实施复盘 /
    请求重新仿真 / 请求重新诊断 / 继续观察 / 关闭。
    系统只记录决定与证据，**不执行**规则修改或回退。
    """
    issues.review(db, auth, issue_id, payload or {}, _actor(auth))
    db.commit()
    return queries.issue_detail(db, auth, issue_id)


@router.post("/issues/{issue_id}/create-task", dependencies=PUBLISH)
def create_remediation_task(
    issue_id: uuid.UUID,
    payload: dict[str, Any] | None = Body(default=None),
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
):
    """创建 M16 人工整改任务（需 content.publish）。

    复用 M16 正式服务与状态机，不绕过 M16 直接写任务表；同一治理问题只允许一条
    整改任务（external_reference = governance:<issue_id>），重复请求返回既有任务。
    系统不会因此修改任何自动化规则。
    """
    result = issues.create_remediation_task(db, auth, issue_id, payload or {}, _actor(auth))
    db.commit()
    return result
