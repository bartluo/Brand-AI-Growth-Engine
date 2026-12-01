"""复测机制 — 任务完成后自动创建复测 + before/after 对比 + 归因警示。

重要约束：
- 不能把短期变化直接归因于单一操作
- 必须显示样本量和测试条件
- 归因警示在 delta 明显时触发
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import (
    AITestResult,
    AITestRun,
    Brand,
    GrowthRetest,
    GrowthTask,
    WebsiteAudit,
)


# 任务类型 → 复测类型
TASK_ACTION_TO_RETEST_TYPE: dict[str, str] = {
    "manual_website_fix": "website",
    "website_audit": "website",
    "generate_geo_content": "ai_visibility",
    "run_ai_test": "ai_visibility",
    "content_validate": "knowledge",
    "authority_scan": "authority",
}

RETEST_DELAY_DAYS: dict[str, int] = {
    "website": 3,
    "ai_visibility": 5,
    "knowledge": 1,
    "authority": 14,
    "custom": 3,
}


def create_retest_for_task(task_id: str) -> dict:
    """任务完成后自动创建复测记录（before 取任务执行前快照）。"""
    task_uuid = uuid.UUID(task_id)
    with SessionLocal() as db:
        task = db.get(GrowthTask, task_uuid)
        if not task:
            raise FileNotFoundError(task_id)

        retest_type = TASK_ACTION_TO_RETEST_TYPE.get(task.suggested_action, "custom")
        brand_uuid = task.brand_id

        # Before 数据：取任务执行前最近一次相关数据
        before_data = _fetch_before(retest_type, brand_uuid, db)
        after_data = {}  # 任务刚完成，after 为空，等复测触发时填充

        delay_days = RETEST_DELAY_DAYS.get(retest_type, 3)

        retest = GrowthRetest(
            brand_id=brand_uuid, task_id=task.id, retest_type=retest_type,
            trigger="auto",
            before_data=before_data, after_data=after_data,
            delta={},
            test_conditions={
                "retest_type": retest_type,
                "task_title": task.title,
                "action": task.suggested_action,
                "note": "复测自动创建 — 不能把短期变化直接归因于单一操作",
            },
            scheduled_at=datetime.now(timezone.utc) + timedelta(days=delay_days),
            attribution_warning=True,
            attribution_note="归因警示：短期 AI 可见性/官网得分等变化受多个因素影响（算法更新、竞品动作、季节性等），单次任务效果需要持续复测才能判断",
            status="scheduled",
        )
        db.add(retest)

        # 反向关联 task.retest_task_id
        task.retest_task_id = retest.id
        db.commit()
        db.refresh(retest)

        return {
            "retest_id": str(retest.id),
            "retest_type": retest_type,
            "scheduled_at": retest.scheduled_at.isoformat() if retest.scheduled_at else None,
            "before_snapshot": before_data,
            "note": "已创建复测任务 — 归因警示已写入",
        }


def run_retest(retest_id: str) -> dict:
    """执行复测：取当前数据作为 after，计算 delta。"""
    retest_uuid = uuid.UUID(retest_id)
    with SessionLocal() as db:
        retest = db.get(GrowthRetest, retest_uuid)
        if not retest:
            raise FileNotFoundError(retest_id)

        after_data = _fetch_current(retest.retest_type, retest.brand_id, db)
        delta = _compute_delta(retest.before_data or {}, after_data)

        retest.after_data = after_data
        retest.delta = delta
        retest.status = "completed"
        retest.completed_at = datetime.now(timezone.utc)
        db.commit()

        return {
            "retest_id": str(retest.id),
            "retest_type": retest.retest_type,
            "before": retest.before_data,
            "after": after_data,
            "delta": delta,
            "attribution_warning": True,
            "attribution_note": retest.attribution_note,
            "message": "复测完成 — 请谨慎解读归因关系",
        }


# —— 数据获取 ——

def _fetch_before(retest_type: str, brand_uuid, db) -> dict:
    if retest_type == "website":
        audit = db.execute(
            select(WebsiteAudit).where(WebsiteAudit.brand_id == brand_uuid, WebsiteAudit.status == "succeeded")
            .order_by(WebsiteAudit.created_at.desc()).limit(1)
        ).scalar_one_or_none()
        return {"audit_score": float(audit.score) if audit and audit.score else None, "audit_id": str(audit.id) if audit else None}

    if retest_type == "ai_visibility":
        run = db.execute(
            select(AITestRun).where(AITestRun.brand_id == brand_uuid, AITestRun.status == "succeeded")
            .order_by(AITestRun.created_at.desc()).limit(1)
        ).scalar_one_or_none()
        metrics = run.metrics.get("overall") if run else None
        return {"ai_metrics": metrics, "run_id": str(run.id) if run else None}

    return {}


def _fetch_current(retest_type: str, brand_uuid, db) -> dict:
    # 当前数据 = 重新 fetch before 的同样逻辑
    return _fetch_before(retest_type, brand_uuid, db)


def _compute_delta(before: dict, after: dict) -> dict:
    """计算 before/after 差异。只做数值比较，不做归因。"""
    delta: dict[str, dict] = {}
    if before.get("audit_score") is not None or after.get("audit_score") is not None:
        b = before.get("audit_score")
        a = after.get("audit_score")
        delta["audit_score"] = {
            "before": b, "after": a,
            "delta": round(a - b, 2) if b is not None and a is not None else None,
        }
    if before.get("ai_metrics") or after.get("ai_metrics"):
        bm = before.get("ai_metrics") or {}
        am = after.get("ai_metrics") or {}
        for key in ("mention_rate", "recommend_rate", "avg_recommendation_level"):
            bv = bm.get(key)
            av = am.get(key)
            delta[f"ai_{key}"] = {
                "before": bv, "after": av,
                "delta": round(av - bv, 3) if bv is not None and av is not None else None,
            }
    return delta
