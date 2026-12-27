"""P4-M34 增长闭环统一 API。

权限：
- 读取信号/流程/步骤/审计/复测：growth.view
- 接入信号、创建流程、流程控制、n8n 回写：growth.edit
- 人工增长决策与复测复核：growth.approve
- 内容人工审批与排期：content.publish

所有信号与流程创建接口要求 Idempotency-Key；其余写操作由状态机关口与业务唯一键保证幂等；
身份仅来自服务端 AuthContext，不接受客户端伪造操作人。
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.orm import Session

from app.auth.dependencies import get_auth_context, require_permission
from app.auth.webhook_auth import verify_webhook_dep
from app.db.session import get_db
from app.growth_loop import service
from app.schemas import growth_loop as schemas

router = APIRouter(prefix="/api/v1/growth-loop", tags=["P4-M34 增长闭环端到端集成"])

VIEW = [Depends(require_permission("growth.view"))]
EDIT = [Depends(require_permission("growth.edit"))]
APPROVE = [Depends(require_permission("growth.approve"))]
CONTENT_APPROVE = [Depends(require_permission("content.publish"))]


def _idem(idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> str:
    if not idempotency_key or not idempotency_key.strip():
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail="IDEMPOTENCY_KEY_REQUIRED")
    return idempotency_key.strip()


@router.post("/signals", dependencies=EDIT)
def ingest_signal(
    request: Request,
    payload: schemas.SignalIngestRequest,
    idempotency_key: str = Depends(_idem),
    db: Session = Depends(get_db),
):
    return service.ingest_signal(db, get_auth_context(request), payload, idempotency_key=idempotency_key)


@router.get("/signals", dependencies=VIEW)
def list_signals(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return {"items": service.list_signals(db, get_auth_context(request), brand_id, limit=limit)}


@router.post("/flows", dependencies=EDIT)
def create_flow(
    request: Request,
    payload: schemas.FlowCreateRequest,
    idempotency_key: str = Depends(_idem),
    db: Session = Depends(get_db),
):
    flow = service.create_flow(db, get_auth_context(request), payload, idempotency_key=idempotency_key)
    db.commit()
    return service.get_flow_detail(db, get_auth_context(request), flow.id)


@router.get("/flows", dependencies=VIEW)
def list_flows(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return {"items": service.list_flows(db, get_auth_context(request), brand_id, limit=limit)}


@router.get("/flows/{flow_id}", dependencies=VIEW)
def get_flow(
    request: Request,
    flow_id: uuid.UUID,
    db: Session = Depends(get_db),
):
    return service.get_flow_detail(db, get_auth_context(request), flow_id)


@router.post("/flows/{flow_id}/human-decision", dependencies=APPROVE)
def human_decision(
    request: Request,
    flow_id: uuid.UUID,
    payload: schemas.HumanDecisionRequest,
    db: Session = Depends(get_db),
):
    return service.apply_human_decision(db, get_auth_context(request), flow_id, payload)


@router.post("/flows/{flow_id}/content-approval", dependencies=CONTENT_APPROVE)
def content_approval(
    request: Request,
    flow_id: uuid.UUID,
    payload: schemas.HumanContentApprovalRequest,
    db: Session = Depends(get_db),
):
    return service.apply_human_content_approval(db, get_auth_context(request), flow_id, payload)


@router.post("/flows/{flow_id}/retest-review", dependencies=APPROVE)
def retest_review(
    request: Request,
    flow_id: uuid.UUID,
    payload: schemas.HumanRetestReviewRequest,
    db: Session = Depends(get_db),
):
    return service.apply_human_retest_review(db, get_auth_context(request), flow_id, payload)


@router.post("/flows/{flow_id}/control", dependencies=EDIT)
def control_flow(
    request: Request,
    flow_id: uuid.UUID,
    payload: schemas.FlowControlRequest,
    db: Session = Depends(get_db),
):
    return service.control_flow(db, get_auth_context(request), flow_id, payload)


@router.post("/retests/trigger", dependencies=EDIT)
def trigger_due_retests(
    request: Request,
    brand_id: uuid.UUID = Query(...),
    db: Session = Depends(get_db),
):
    return service.trigger_due_retests(db, get_auth_context(request), brand_id)


@router.post("/n8n/callback", dependencies=[Depends(verify_webhook_dep)])
async def n8n_callback(
    request: Request,
    payload: schemas.N8nCallbackRequest,
    db: Session = Depends(get_db),
):
    # P4-M35：n8n 回调改用独立 HMAC 签名 + nonce 防重放认证（verify_webhook_dep 依赖，
    # fail-closed），不再借用普通用户/API Key 权限（避免 n8n 与业务调用方共享权限模型）。
    # HMAC 签名通过即系统级授权：n8n 作为可信编排方，品牌/权限校验由
    # record_n8n_callback 保留（系统身份放行），业务幂等与隔离语义不变。
    from app.auth.context import AuthContext
    system_auth = AuthContext(auth_type="system", is_super_admin=True)
    return service.record_n8n_callback(db, system_auth, payload)
