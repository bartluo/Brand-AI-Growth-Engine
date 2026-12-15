"""P4-M16 执行编排规则：状态标签、状态机、任务拆解模板。

模板只生成"内部工作任务建议"，不触发任何外部动作：
不修改活动预算、不投放广告、不扣款、不代为发布，也不自动完成 M08 审核或 M10 排期。
"""
from __future__ import annotations

from typing import Any

from app.models.growth_execution import PLAN_STATUSES, TASK_STATUSES, TASK_TYPES

PLAN_STATUS_LABELS = {
    "draft": "草稿",
    "pending_review": "待启动确认",
    "in_progress": "进行中",
    "completed": "已完成",
    "cancelled": "已取消",
}

TASK_STATUS_LABELS = {
    "pending": "待分派",
    "assigned": "已分派",
    "in_progress": "进行中",
    "blocked": "阻塞",
    "review_required": "待审核",
    "completed": "已完成",
    "cancelled": "已取消",
}

TASK_TYPE_LABELS = {
    "content_research": "内容研究",
    "content_create": "内容生产",
    "content_revise": "内容修改",
    "seo_optimize": "SEO 优化",
    "geo_optimize": "GEO 优化",
    "content_review": "内容审核",
    "platform_adapt": "平台适配",
    "publish_prepare": "发布准备",
    "publish_execute": "发布执行",
    "analytics_review": "数据复盘",
    "other": "其他",
}

PRIORITY_LABELS = {"high": "高", "medium": "中", "low": "低"}

PLAN_PRIORITIES = ("high", "medium", "low")

# 未结束任务状态（逾期统计与进度口径共同使用）
OPEN_TASK_STATUSES = ("pending", "assigned", "in_progress", "blocked", "review_required")
CLOSED_TASK_STATUSES = ("completed", "cancelled")

# 任务状态机：动作 -> (允许的起始状态, 目标状态)
TASK_TRANSITIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "claim": (("pending",), "assigned"),
    "assign": (("pending", "assigned", "in_progress", "blocked", "review_required"), "assigned"),
    "unassign": (("assigned",), "pending"),
    "start": (("pending", "assigned"), "in_progress"),
    "block": (("pending", "assigned", "in_progress"), "blocked"),
    "resume": (("blocked", "review_required"), "in_progress"),
    "complete": (("in_progress", "review_required"), "completed"),
    "cancel": (("pending", "assigned", "in_progress", "blocked", "review_required"), "cancelled"),
}

# 计划状态机
PLAN_TRANSITIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "submit": (("draft",), "pending_review"),
    "start": (("draft", "pending_review"), "in_progress"),
    "complete": (("in_progress",), "completed"),
    "cancel": (("draft", "pending_review", "in_progress"), "cancelled"),
}

# 决策类型 -> 建议任务模板。
# 说明：增加投入/减少投入只做"内容与复盘"层面的执行任务，绝不下发预算/投放/扣款动作。
TASK_TEMPLATES: dict[str, list[dict[str, Any]]] = {
    "increase_investment": [
        {
            "task_type": "content_research",
            "title": "明确内容主题与目标受众",
            "description": "基于决策证据确认本轮投入对应的内容主题、目标受众与核心转化目标。",
            "priority": "high",
            "due_offset_days": 3,
        },
        {
            "task_type": "content_research",
            "title": "完成关键词与搜索意图研究",
            "description": "复用 M12 搜索数据，整理关键词、搜索意图与现有内容缺口，形成研究结论。",
            "priority": "high",
            "due_offset_days": 5,
        },
        {
            "task_type": "content_create",
            "title": "创建内容生产任务",
            "description": "在现有内容工厂创建内容资产，进入既有内容版本流程。",
            "priority": "high",
            "due_offset_days": 10,
        },
        {
            "task_type": "content_review",
            "title": "创建内容审核任务",
            "description": "使用 M08 现有审核状态机完成内容审核，不得绕过审核直接发布。",
            "priority": "medium",
            "due_offset_days": 14,
        },
        {
            "task_type": "platform_adapt",
            "title": "创建平台适配任务",
            "description": "按 M09 现有平台适配流程生成平台版本，未实现真实发布能力的平台不得标记已发布。",
            "priority": "medium",
            "due_offset_days": 18,
        },
        {
            "task_type": "publish_prepare",
            "title": "进入发布排期",
            "description": "审核通过后进入 M10 现有内容排期流程，不新建第二套发布日历。",
            "priority": "medium",
            "due_offset_days": 21,
        },
        {
            "task_type": "analytics_review",
            "title": "发布后安排数据复盘",
            "description": "发布后按真实数据复盘表现，结论与证据回写到本执行任务。",
            "priority": "low",
            "due_offset_days": 35,
        },
    ],
    "produce_more_content": [
        {
            "task_type": "content_research",
            "title": "确认新增内容方向与受众",
            "description": "根据已批准决策确认新增内容的主题方向、受众与优先级。",
            "priority": "high",
            "due_offset_days": 3,
        },
        {
            "task_type": "content_create",
            "title": "创建内容生产任务",
            "description": "在现有内容工厂创建内容资产，进入既有内容版本流程。",
            "priority": "high",
            "due_offset_days": 7,
        },
        {
            "task_type": "content_review",
            "title": "完成内容审核",
            "description": "使用 M08 现有审核状态机完成审核，不得绕过。",
            "priority": "medium",
            "due_offset_days": 12,
        },
        {
            "task_type": "platform_adapt",
            "title": "完成平台适配",
            "description": "按 M09 现有流程生成平台版本并送审。",
            "priority": "medium",
            "due_offset_days": 16,
        },
        {
            "task_type": "publish_prepare",
            "title": "进入发布排期",
            "description": "进入 M10 现有排期流程，发布结果以 M07 发布记录为准。",
            "priority": "medium",
            "due_offset_days": 20,
        },
        {
            "task_type": "analytics_review",
            "title": "发布后数据复盘",
            "description": "按真实数据复盘新增内容表现并回写结论。",
            "priority": "low",
            "due_offset_days": 35,
        },
    ],
    "optimize_existing_content": [
        {
            "task_type": "seo_optimize",
            "title": "读取 M13 优化任务",
            "description": "核对优化机会、基线指标与证据快照，确认本次修改目标。",
            "priority": "high",
            "due_offset_days": 2,
        },
        {
            "task_type": "content_revise",
            "title": "创建内容修改任务",
            "description": "基于优化建议创建内容修改任务，必须生成新的内容版本，不覆盖历史版本。",
            "priority": "high",
            "due_offset_days": 6,
        },
        {
            "task_type": "content_review",
            "title": "进入原有审核流程",
            "description": "新版本必须走 M08 现有审核状态机，不得通过执行任务绕过审核。",
            "priority": "medium",
            "due_offset_days": 10,
        },
        {
            "task_type": "publish_prepare",
            "title": "更新发布排期",
            "description": "审核通过后进入 M10 现有排期流程更新线上版本。",
            "priority": "medium",
            "due_offset_days": 13,
        },
        {
            "task_type": "analytics_review",
            "title": "跟踪修改后的表现",
            "description": "对比修改前后真实数据，不把指标变化直接归因为本次优化。",
            "priority": "low",
            "due_offset_days": 30,
        },
    ],
    "investigate_data": [
        {
            "task_type": "analytics_review",
            "title": "创建数据核查任务",
            "description": "确认待核查的数据口径、时间范围与数据来源。",
            "priority": "high",
            "due_offset_days": 2,
        },
        {
            "task_type": "analytics_review",
            "title": "核查 GA4 与第一方追踪差异",
            "description": "分别核对 GA4 与第一方追踪的会话/转化口径，禁止直接把两者相加。",
            "priority": "high",
            "due_offset_days": 4,
        },
        {
            "task_type": "analytics_review",
            "title": "核查转化定义与归因模型",
            "description": "核对转化定义、价值配置与归因模型设置，确认是否存在重复计数。",
            "priority": "high",
            "due_offset_days": 6,
        },
        {
            "task_type": "analytics_review",
            "title": "形成核查结论",
            "description": "输出核查结论与仍缺失的信息，作为后续决策输入。",
            "priority": "medium",
            "due_offset_days": 8,
        },
        {
            "task_type": "other",
            "title": "回写执行结果",
            "description": "把核查结论写入完成任务的结果摘要，供 M15 后续决策引用。",
            "priority": "low",
            "due_offset_days": 9,
        },
    ],
    "maintain_investment": [
        {
            "task_type": "analytics_review",
            "title": "复盘当前投入表现",
            "description": "按真实数据复盘当前投入对应的访问、转化与内容表现。",
            "priority": "medium",
            "due_offset_days": 7,
        },
        {
            "task_type": "content_revise",
            "title": "优化表现较弱的内容",
            "description": "针对表现较弱且有证据支撑的内容创建修改任务，走既有版本与审核流程。",
            "priority": "medium",
            "due_offset_days": 14,
        },
    ],
    "reduce_investment": [
        {
            "task_type": "analytics_review",
            "title": "复核低效投入的具体原因",
            "description": "结合内容、渠道与转化数据复核低效原因，结论需回到证据。",
            "priority": "high",
            "due_offset_days": 7,
        },
        {
            "task_type": "content_revise",
            "title": "收拢或调整低效内容",
            "description": "对低效内容提出调整方案（修改/下线建议），实际变更仍走既有内容与发布流程。",
            "priority": "medium",
            "due_offset_days": 14,
        },
        {
            "task_type": "analytics_review",
            "title": "观察调整后的表现",
            "description": "调整生效后按真实数据观察表现，形成复盘结论。",
            "priority": "low",
            "due_offset_days": 30,
        },
    ],
    "pause_and_observe": [
        {
            "task_type": "analytics_review",
            "title": "建立观察指标与观察期",
            "description": "明确观察指标、观察窗口与判定标准，不做任何自动预算变更。",
            "priority": "medium",
            "due_offset_days": 3,
        },
        {
            "task_type": "analytics_review",
            "title": "观察期结束复盘",
            "description": "观察期结束后按真实数据复盘，并将结论回写执行结果。",
            "priority": "low",
            "due_offset_days": 30,
        },
    ],
}


def template_for(decision_type: str) -> list[dict[str, Any]]:
    """返回某决策类型的建议任务模板（深拷贝，调用方可自由编辑）。"""
    items = TASK_TEMPLATES.get(decision_type, [])
    return [dict(item) for item in items]


def labels() -> dict[str, dict[str, str]]:
    return {
        "plan_status": PLAN_STATUS_LABELS,
        "task_status": TASK_STATUS_LABELS,
        "task_type": TASK_TYPE_LABELS,
        "priority": PRIORITY_LABELS,
    }


def is_valid_plan_status(value: str) -> bool:
    return value in PLAN_STATUSES


def is_valid_task_status(value: str) -> bool:
    return value in TASK_STATUSES


def is_valid_task_type(value: str) -> bool:
    return value in TASK_TYPES
