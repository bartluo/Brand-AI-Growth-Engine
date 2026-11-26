"""增长报告中心：日报/周报/月报与专题报告，支持导出。"""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.competitor.compare import compare_competitors
from app.db.session import SessionLocal
from app.models import (
    AITestResult,
    AITestRun,
    ContentAsset,
    GrowthTask,
    WebsiteAudit,
)

PERIOD_DAYS = {"daily": 1, "weekly": 7, "monthly": 30}


def _window(period: str) -> datetime:
    days = PERIOD_DAYS.get(period, 7)
    return datetime.now(timezone.utc) - timedelta(days=days)


def build_report(brand_id: str, report_type: str, period: str = "weekly") -> dict:
    brand_uuid = uuid.UUID(brand_id)
    since = _window(period)
    with SessionLocal() as db:
        base = {
            "brand_id": brand_id,
            "report_type": report_type,
            "period": period,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "window_start": since.isoformat(),
        }
        if report_type == "growth":
            base.update(_growth_section(db, brand_uuid, since))
        elif report_type == "ai_visibility":
            base.update(_ai_section(db, brand_uuid, since))
        elif report_type == "website_diagnosis":
            base.update(_website_section(db, brand_uuid, since))
        elif report_type == "competitor":
            base.update({"comparison": compare_competitors(brand_id)})
        elif report_type == "content":
            base.update(_content_section(db, brand_uuid, since))
        else:
            base.update({"error": f"未知报告类型: {report_type}"})
        return base


def _growth_section(db, brand_id: uuid.UUID, since: datetime) -> dict:
    rows = db.execute(
        select(GrowthTask.status, func.count()).where(
            GrowthTask.brand_id == brand_id,
            GrowthTask.created_at >= since,
        ).group_by(GrowthTask.status)
    ).all()
    return {"tasks_by_status": dict(rows),
            "open_tasks": [
                {"title": t.title, "priority": float(t.priority_score),
                 "action": t.suggested_action, "status": t.status}
                for t in db.execute(
                    select(GrowthTask).where(
                        GrowthTask.brand_id == brand_id,
                        GrowthTask.status.in_(["open", "blocked", "running"]))
                    .order_by(GrowthTask.priority_score.desc()).limit(10)
                ).scalars()
            ]}


def _ai_section(db, brand_id: uuid.UUID, since: datetime) -> dict:
    runs = db.execute(
        select(AITestRun).where(
            AITestRun.brand_id == brand_id,
            AITestRun.status == "succeeded",
            AITestRun.created_at >= since,
        ).order_by(AITestRun.created_at.desc()).limit(10)
    ).scalars().all()
    level_rows = db.execute(
        select(AITestResult.recommendation_level, func.count())
        .where(AITestResult.brand_id == brand_id)
        .group_by(AITestResult.recommendation_level)
    ).all()
    return {
        "runs": [{"id": str(r.id), "created_at": r.created_at.isoformat(),
                  "metrics": r.metrics.get("overall")} for r in runs],
        "level_distribution": [{"level": l, "count": c} for l, c in sorted(level_rows)],
        "sample_note": "指标基于已保存测试样本，样本量见各运行 metrics，不代表平台整体结论",
    }


def _website_section(db, brand_id: uuid.UUID, since: datetime) -> dict:
    audits = db.execute(
        select(WebsiteAudit).where(
            WebsiteAudit.brand_id == brand_id,
            WebsiteAudit.status == "succeeded",
            WebsiteAudit.created_at >= since,
        ).order_by(WebsiteAudit.created_at.desc()).limit(5)
    ).scalars().all()
    return {"audits": [
        {"id": str(a.id), "created_at": a.created_at.isoformat(),
         "score": float(a.score) if a.score else None,
         "breakdown": a.score_breakdown,
         "top_issues": a.report.get("issues", [])[:5]}
        for a in audits
    ]}


def _content_section(db, brand_id: uuid.UUID, since: datetime) -> dict:
    rows = db.execute(
        select(ContentAsset.status, func.count()).where(
            ContentAsset.brand_id == brand_id,
            ContentAsset.created_at >= since,
        ).group_by(ContentAsset.status)
    ).all()
    return {"assets_by_status": dict(rows)}


# ---------- 导出 ----------

def export_report(report: dict, fmt: str) -> tuple[str, str, bytes]:
    if fmt == "json":
        body = json.dumps(report, ensure_ascii=False, indent=2, default=str).encode("utf-8")
        return "application/json", "report.json", body
    if fmt == "csv":
        return "text/csv; charset=utf-8", "report.csv", _to_csv(report)
    if fmt == "markdown":
        return "text/markdown; charset=utf-8", "report.md", _to_markdown(report).encode("utf-8")
    raise ValueError(f"不支持的导出格式: {fmt}")


def _to_csv(report: dict) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["field", "value"])
    for key, value in report.items():
        if isinstance(value, (dict, list)):
            writer.writerow([key, json.dumps(value, ensure_ascii=False, default=str)])
        else:
            writer.writerow([key, value])
    return buf.getvalue().encode("utf-8-sig")


def _to_markdown(report: dict) -> str:
    lines = [
        f"# 增长报告 · {report.get('report_type')}（{report.get('period')}）",
        "",
        f"- 品牌：{report.get('brand_id')}",
        f"- 生成时间：{report.get('generated_at')}",
        f"- 统计窗口起点：{report.get('window_start')}",
        "",
    ]
    for key, value in report.items():
        if key in {"brand_id", "report_type", "period", "generated_at", "window_start"}:
            continue
        lines.append(f"## {key}")
        lines.append("```json")
        lines.append(json.dumps(value, ensure_ascii=False, indent=2, default=str))
        lines.append("```")
        lines.append("")
    return "\n".join(lines)
