"""增长计划器 — 7/30/90 天计划 + 任务依赖 + 验收条件。"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.growth.priority import calculate_priority, priority_band
from app.models import GrowthPlan, GrowthPlanItem, GrowthStrategy, GrowthTask


# —— 三类计划的参数 ——
HORIZON_CONFIG: dict[str, dict] = {
    "7d": {
        "title_suffix": "7 天冲刺",
        "days": 7,
        "priority_threshold": 8,
        "max_tasks": 5,
        "filter_urgency_min": 2,
    },
    "30d": {
        "title_suffix": "30 天执行",
        "days": 30,
        "priority_threshold": 5,
        "max_tasks": 15,
        "filter_urgency_min": 2,
    },
    "90d": {
        "title_suffix": "90 天规划",
        "days": 90,
        "priority_threshold": 0,
        "max_tasks": 30,
        "filter_urgency_min": 1,
    },
}


def generate_plan(
    brand_id: str,
    horizon: str,
    *,
    diagnosis_id: str | None = None,
    strategy_id: str | None = None,
    task_ids: list[str] | None = None,
) -> dict:
    """生成某 horizon 计划（持久化）。"""
    if horizon not in HORIZON_CONFIG:
        raise ValueError(f"未知 horizon: {horizon}。支持 {list(HORIZON_CONFIG.keys())}")

    brand_uuid = uuid.UUID(brand_id)
    diag_uuid = uuid.UUID(diagnosis_id) if diagnosis_id else None
    strat_uuid = uuid.UUID(strategy_id) if strategy_id else None

    cfg = HORIZON_CONFIG[horizon]
    now = datetime.now(timezone.utc)

    with SessionLocal() as db:
        # 选任务：从 growth_tasks open 状态 + 满足优先级/紧急度
        stmt = select(GrowthTask).where(
            GrowthTask.brand_id == brand_uuid,
            GrowthTask.status == "open",
            GrowthTask.urgency >= cfg["filter_urgency_min"],
            GrowthTask.priority_score >= cfg["priority_threshold"],
        ).order_by(GrowthTask.priority_score.desc()).limit(cfg["max_tasks"])
        tasks = db.execute(stmt).scalars().all()

        if task_ids:
            # 指定任务优先
            explicit = db.execute(
                select(GrowthTask).where(GrowthTask.id.in_([uuid.UUID(t) for t in task_ids]))
            ).scalars().all()
            by_id = {str(t.id): t for t in explicit}
            remaining = [t for t in tasks if str(t.id) not in by_id]
            tasks = explicit + remaining

        # 幂等：删旧的同 horizon 计划
        db.execute(
            GrowthPlan.__table__.delete().where(
                GrowthPlan.brand_id == brand_uuid, GrowthPlan.horizon == horizon
            )
        )
        db.commit()

        plan = GrowthPlan(
            brand_id=brand_uuid, diagnosis_id=diag_uuid, strategy_id=strat_uuid,
            horizon=horizon,
            title=f"{brand_id} {cfg['title_suffix']}",
            description=f"基于增长诊断自动生成的 {horizon} 计划，含 {len(tasks)} 个任务",
            goals=[],
            start_date=now,
            end_date=now + timedelta(days=cfg["days"]),
            status="planned",
        )
        db.add(plan)
        db.flush()

        items: list[GrowthPlanItem] = []
        order = 0
        cum_days = 0
        for t in tasks:
            work_days = max(1, min(5, t.effort))
            # 依赖：同计划内更早创建的任务
            deps: list[uuid.UUID] = []
            if order > 0 and order % 3 == 0:
                # 每 3 个任务一组，后续依赖前一个
                deps = [str(items[-1].task_id)] if items else []

            criteria = [
                f"执行 GrowthTask action: {t.suggested_action}",
                f"result_summary 非空",
                f"复测任务自动创建（如有 retest_type）",
            ]

            item = GrowthPlanItem(
                plan_id=plan.id, task_id=t.id, strategy_id=strat_uuid,
                dependency_task_ids=deps, assignee=t.assignee or "TBD",
                target_date=now + timedelta(days=cum_days + work_days),
                work_days=work_days,
                completion_criteria=criteria,
                order_index=order,
            )
            items.append(item)
            db.add(item)
            order += 1
            cum_days += work_days

        db.commit()
        db.refresh(plan)

        return {
            "plan_id": str(plan.id),
            "horizon": horizon,
            "task_count": len(items),
            "start_date": plan.start_date.isoformat() if plan.start_date else None,
            "end_date": plan.end_date.isoformat() if plan.end_date else None,
            "items": [
                {
                    "item_id": str(i.id), "task_id": str(i.task_id),
                    "work_days": i.work_days, "target_date": i.target_date.isoformat() if i.target_date else None,
                    "order": i.order_index, "deps": [str(d) for d in i.dependency_task_ids],
                }
                for i in items
            ],
        }
