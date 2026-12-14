"""P4-M15 增长表现统一口径、阈值与纯函数计算。

本模块只放"口径"和"无副作用的判断"，不访问数据库，便于单测覆盖边界条件。

核心口径（与页面展示、交付报告保持一致）：
- 实际投入 = 指定范围内真实 `CampaignSpend` 记录金额合计，绝不包含活动计划预算；
- 转化价值 = 选定归因模型下非 NULL 的归因转化价值之和，NULL 不折算为 0；
- CPA = 实际投入 / 归因转化数；ROI = (转化价值 - 实际投入) / 实际投入；ROAS = 转化价值 / 实际投入；
- 分母为 0 或缺失、币种不一致、转化价值缺失时，一律返回 NULL 并给出不可计算原因；
- GA4 转化与第一方转化分别统计，任何汇总都不会相加。
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

# 数据状态
STATE_AVAILABLE = "available"
STATE_PARTIAL = "partial"
STATE_NO_DATA = "no_data"
STATE_NOT_CONNECTED = "not_connected"
STATE_INSUFFICIENT = "insufficient_data"
STATE_MULTI_CURRENCY = "multi_currency"

DATA_STATE_LABELS = {
    STATE_AVAILABLE: "数据可用",
    STATE_PARTIAL: "部分数据可用",
    STATE_NO_DATA: "暂无数据",
    STATE_NOT_CONNECTED: "未连接",
    STATE_INSUFFICIENT: "数据不足",
    STATE_MULTI_CURRENCY: "多币种无法合并",
}

# 样本与阈值（页面会同时展示阈值，避免"黑箱评分"）
MIN_SESSIONS_FOR_RATE = 30
MIN_CONVERSIONS_FOR_RECOMMENDATION = 5
STRONG_CONVERSION_RATE = Decimal("0.02")
WEAK_CONVERSION_RATE = Decimal("0.005")
GOOD_ROI = Decimal("0.30")
GSC_MIN_IMPRESSIONS = 100
LOW_CTR = Decimal("0.02")
SIGNIFICANT_SPEND = Decimal("1000")
GA4_DIVERGENCE_RATIO = Decimal("0.50")

# 指标口径说明（API 直接返回给前端展示，禁止前端自行编造公式）
METRIC_DEFINITIONS: dict[str, str] = {
    "actual_spend": "指定时间范围内真实投入记录（CampaignSpend）的金额合计；多币种时返回分币种明细，不做合并。",
    "planned_budget": "活动计划预算（GrowthCampaign.budget_amount）合计，仅作计划参考，不参与 CPA/ROI/ROAS 计算。",
    "first_party_visitors": "第一方追踪事件中的匿名独立访客数（按 visitor_id 去重）。",
    "first_party_sessions": "第一方追踪会话数（TrackingSession）。",
    "first_party_page_views": "第一方追踪页面浏览事件数。",
    "first_party_conversions": "第一方真实转化事件数（与归因模型无关，一个转化只计一次）。",
    "attributed_conversions": "所选归因模型下的归因转化数；不同归因模型的结果不可相加。",
    "conversion_value": "所选归因模型下非 NULL 的转化价值之和；没有配置价值时返回 NULL，不折算为 0。",
    "cpa": "实际投入 / 归因转化数；投入缺失、为零或转化数为零时不可计算。",
    "roi": "(转化价值 - 实际投入) / 实际投入；仅当双方币种一致且转化价值不为 NULL 时计算，业务口径，不代表财务利润。",
    "roas": "转化价值 / 实际投入；计算前置条件与 ROI 相同。",
    "ga4_sessions": "GA4 报告的会话数，单独展示，不与第一方会话相加。",
    "ga4_conversions": "GA4 报告中配置的转化事件计数，单独展示，不与第一方转化相加。",
    "gsc_clicks": "Search Console 点击次数（按页面维度聚合行汇总，避免与其他维度重复累计）。",
    "gsc_impressions": "Search Console 曝光次数（同上）。",
    "gsc_ctr": "点击 / 曝光；曝光为 0 时返回 NULL。",
    "unattributed_conversions": "所选归因模型下没有可归因触点的转化数，单独统计，不分配给任何渠道或活动。",
    "spend_completion": "实际投入 / 计划预算；仅在币种一致且计划预算大于 0 时计算。",
}

UNATTRIBUTED_LABEL = "(未归因)"


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def return_metrics(
    *,
    spend: Any,
    spend_currency: str | None,
    conversion_value: Any,
    value_currency: str | None,
    conversions: Any,
) -> dict[str, Any]:
    """统一计算 CPA / ROI / ROAS，并在不可计算时给出明确原因。"""
    spend_amount = _decimal(spend)
    value_amount = _decimal(conversion_value)
    count = int(conversions or 0)
    reasons: list[str] = []

    if spend_amount is None:
        reasons.append("NO_SPEND_DATA")
    elif spend_amount <= 0:
        reasons.append("ZERO_SPEND")
    if count <= 0:
        reasons.append("NO_CONVERSIONS")
    if value_amount is None:
        reasons.append("NO_CONVERSION_VALUE")

    currency_ok = False
    if spend_amount is not None and spend_amount > 0:
        if not spend_currency:
            reasons.append("SPEND_CURRENCY_MISSING")
        if value_currency is None:
            reasons.append("VALUE_CURRENCY_MISSING")
        elif value_currency == "MIXED":
            reasons.append("MULTI_CURRENCY_VALUE")
        elif spend_currency and value_currency != spend_currency:
            reasons.append("CURRENCY_MISMATCH")
        else:
            currency_ok = True

    cpa = float(spend_amount / count) if (spend_amount is not None and spend_amount > 0 and count > 0) else None
    roi = None
    roas = None
    if currency_ok and value_amount is not None and spend_amount is not None and spend_amount > 0:
        roas = float(value_amount / spend_amount)
        roi = float((value_amount - spend_amount) / spend_amount)

    unique_reasons: list[str] = []
    for reason in reasons:
        if reason not in unique_reasons:
            unique_reasons.append(reason)
    return {"cpa": cpa, "roi": roi, "roas": roas, "unavailable_reasons": unique_reasons}


def classify_content_performance(
    *,
    sessions: int,
    conversions: int,
    conversion_rate: float | None,
    impressions: int,
    ctr: float | None,
    has_tracking_data: bool,
    has_search_data: bool,
) -> dict[str, str]:
    """以可解释规则给内容打"表现标签"，不预测、不造假。"""
    if not has_tracking_data and not has_search_data:
        return {"status": STATE_INSUFFICIENT, "reason": "没有第一方访问数据，也没有搜索数据"}
    if sessions == 0 and conversions == 0:
        if has_search_data and impressions >= GSC_MIN_IMPRESSIONS and (ctr is None or ctr < float(LOW_CTR)):
            return {
                "status": "weak",
                "reason": f"有 {impressions} 次搜索曝光但点击率偏低，建议优化标题与摘要",
            }
        return {"status": STATE_INSUFFICIENT, "reason": "该内容在所选范围没有访问数据，暂不足以判断"}
    if conversions == 0:
        if sessions >= MIN_SESSIONS_FOR_RATE:
            return {"status": "no_conversion", "reason": f"{sessions} 次会话但没有转化，建议检查落地页与转化路径"}
        return {
            "status": STATE_INSUFFICIENT,
            "reason": f"会话数 {sessions} 少于 {MIN_SESSIONS_FOR_RATE}，样本不足以判断转化表现",
        }
    rate = conversion_rate if conversion_rate is not None else 0.0
    if rate >= float(STRONG_CONVERSION_RATE):
        return {"status": "strong", "reason": f"转化率 {rate:.2%} 高于 {float(STRONG_CONVERSION_RATE):.2%} 阈值"}
    if rate < float(WEAK_CONVERSION_RATE):
        return {"status": "weak", "reason": f"转化率 {rate:.2%} 低于 {float(WEAK_CONVERSION_RATE):.2%} 阈值"}
    return {"status": "moderate", "reason": f"转化率 {rate:.2%} 处于中间区间，建议继续观察"}


def budget_completion(spend: Any, budget: Any, spend_currency: str | None, budget_currency: str | None) -> float | None:
    """实际投入占计划预算比例；币种不一致或预算为 0 时返回 NULL。"""
    spend_amount = _decimal(spend)
    budget_amount = _decimal(budget)
    if spend_amount is None or budget_amount is None or budget_amount <= 0:
        return None
    if not spend_currency or not budget_currency or spend_currency != budget_currency:
        return None
    return float(spend_amount / budget_amount)


def confidence_of(*, conversions: int, has_spend: bool, has_value: bool) -> str:
    """数据充分程度（用于建议的可信度标注）。"""
    if conversions >= MIN_CONVERSIONS_FOR_RECOMMENDATION and has_spend and has_value:
        return "sufficient"
    if conversions > 0 and has_spend:
        return "partial"
    return "insufficient"
