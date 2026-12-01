"""M13 增长策略引擎路由组 — 诊断/机会/策略/计划/复测/驾驶舱。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import require_permission
from app.auth.resource_guard import require_resource_brand
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.growth.cockpit import build_cockpit
from app.growth.diagnoser import run_diagnosis
from app.growth.opportunity import discover_opportunities
from app.growth.planner import generate_plan
from app.growth.retest import create_retest_for_task, run_retest
from app.growth.strategy_generator import generate_strategies
from app.models import GrowthDiagnosis, GrowthPlan, GrowthPlanItem, GrowthRetest, GrowthStrategy

router = APIRouter(prefix="/api/v1/growth", tags=["M13 增长策略引擎"])


# ============================================================
# 诊断
# ============================================================
@router.post("/diagnose",
             dependencies=[Depends(require_permission("growth.run"))])
def api_diagnose(brand_id: uuid.UUID, trigger: str = "manual"):
    return run_diagnosis(str(brand_id), persist=True, trigger=trigger)


@router.get("/diagnoses",
            dependencies=[Depends(require_permission("growth.view"))])
def list_diagnoses(brand_id: uuid.UUID, db: Session = Depends(get_db)):
    return db.execute(
        select(GrowthDiagnosis).where(GrowthDiagnosis.brand_id == brand_id)
        .order_by(GrowthDiagnosis.created_at.desc()).limit(50)
    ).scalars().all()


@router.get("/diagnoses/{diagnosis_id}",
            dependencies=[Depends(require_permission("growth.view")),
                          Depends(require_resource_brand(GrowthDiagnosis, "diagnosis_id"))])
def get_diagnosis(diagnosis_id: uuid.UUID, db: Session = Depends(get_db)):
    d = db.get(GrowthDiagnosis, diagnosis_id)
    if not d:
        raise NotFoundError("诊断", str(diagnosis_id))
    return d


# ============================================================
# 策略
# ============================================================
@router.get("/strategies",
            dependencies=[Depends(require_permission("growth.view"))])
def list_strategies(brand_id: uuid.UUID, db: Session = Depends(get_db)):
    return db.execute(
        select(GrowthStrategy).where(GrowthStrategy.brand_id == brand_id)
        .order_by(GrowthStrategy.priority.desc())
    ).scalars().all()


@router.post("/strategies/generate",
             dependencies=[Depends(require_permission("growth.run"))])
def api_generate_strategies(brand_id: uuid.UUID, diagnosis_id: uuid.UUID | None = None):
    diag = run_diagnosis(str(brand_id), persist=False)
    drafts = generate_strategies(
        str(brand_id), diag["problems"], diag["opportunities"],
        diagnosis_id=str(diagnosis_id) if diagnosis_id else diag.get("diagnosis_id"),
        persist=True,
    )
    return {"strategies": drafts, "diagnosis_id": diag.get("diagnosis_id")}


# ============================================================
# 计划
# ============================================================
@router.post("/plans/generate",
             dependencies=[Depends(require_permission("growth.run"))])
def api_generate_plan(brand_id: uuid.UUID, horizon: str = "30d"):
    return generate_plan(str(brand_id), horizon)


@router.get("/plans",
            dependencies=[Depends(require_permission("growth.view"))])
def list_plans(brand_id: uuid.UUID, db: Session = Depends(get_db)):
    return db.execute(
        select(GrowthPlan).where(GrowthPlan.brand_id == brand_id)
        .order_by(GrowthPlan.created_at.desc())
    ).scalars().all()


@router.get("/plans/{plan_id}",
            dependencies=[Depends(require_permission("growth.view")),
                          Depends(require_resource_brand(GrowthPlan, "plan_id"))])
def get_plan(plan_id: uuid.UUID, db: Session = Depends(get_db)):
    plan = db.get(GrowthPlan, plan_id)
    if not plan:
        raise NotFoundError("计划", str(plan_id))
    items = db.execute(
        select(GrowthPlanItem).where(GrowthPlanItem.plan_id == plan_id)
        .order_by(GrowthPlanItem.order_index)
    ).scalars().all()
    return {"plan": plan, "items": items}


# ============================================================
# 复测
# ============================================================
@router.post("/retests/create",
             dependencies=[Depends(require_permission("growth.run"))])
def api_create_retest(task_id: uuid.UUID):
    return create_retest_for_task(str(task_id))


@router.post("/retests/{retest_id}/run",
             dependencies=[Depends(require_permission("growth.run")),
                           Depends(require_resource_brand(GrowthRetest, "retest_id"))])
def api_run_retest(retest_id: uuid.UUID):
    return run_retest(str(retest_id))


@router.get("/retests",
            dependencies=[Depends(require_permission("growth.view"))])
def list_retests(brand_id: uuid.UUID | None = None, db: Session = Depends(get_db)):
    q = select(GrowthRetest)
    if brand_id:
        q = q.where(GrowthRetest.brand_id == brand_id)
    return db.execute(q.order_by(GrowthRetest.created_at.desc()).limit(100)).scalars().all()


# ============================================================
# 驾驶舱
# ============================================================
@router.get("/cockpit",
            dependencies=[Depends(require_permission("growth.view"))])
def api_cockpit(brand_id: uuid.UUID):
    return build_cockpit(str(brand_id))
