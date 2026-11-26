"""增长任务优先级：Priority = Impact × Confidence × Urgency / Effort。

四维均为 1–5 分，必须返回评分依据。
"""
from __future__ import annotations


def calculate_priority(*, impact: int, confidence: int, urgency: int, effort: int) -> tuple[float, dict]:
    for name, value in {"impact": impact, "confidence": confidence, "urgency": urgency, "effort": effort}.items():
        if not 1 <= value <= 5:
            raise ValueError(f"{name} 必须在 1–5 分之间，当前 {value}")
    score = round(impact * confidence * urgency / effort, 2)
    reasons = {
        "formula": "Priority = Impact × Confidence × Urgency / Effort",
        "impact": impact,
        "confidence": confidence,
        "urgency": urgency,
        "effort": effort,
        "raw": impact * confidence * urgency,
        "score": score,
    }
    return score, reasons


def priority_band(score: float) -> str:
    if score >= 20:
        return "P0 立即处理"
    if score >= 10:
        return "P1 本周处理"
    if score >= 5:
        return "P2 排入计划"
    return "P3 观察"
