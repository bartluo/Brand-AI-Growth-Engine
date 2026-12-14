"""P4-M13 优化建议生成器（复用项目已有 LLM 适配器）。

硬性约束：
- 只根据传入的真实证据与当前内容生成建议，不虚构产品参数、客户案例、统计数字或外部引用；
- 输出必须是结构化 JSON，解析失败按失败处理，不用静态假内容伪装成功；
- 生成结果永远只是"建议"，不会自动批准或自动发布；
- 未核实事实以 `unverified_flags` 显式返回，交给人工确认。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from app.adapters.llm import get_llm
from app.adapters.llm.base import LLMMessage

SYSTEM_PROMPT = """你是 SEO/GEO 内容优化助手。你的输出只作为人工审核前的建议草案。

必须遵守：
1. 只能使用用户提供的"当前内容"和"真实搜索数据"，不得新增未经提供的产品参数、公司信息、
   客户案例、统计数字、研究结论或外部引用。
2. 需要具体数据、案例或引用才能写好的地方，写入 unverified_flags 交由人工补充，不得自行编造。
3. 不要为了关键词密度机械堆砌搜索词；关键词必须服务于真实搜索意图。
4. 不得删除原文的关键事实；如果结构调整必须移动或删除内容，请在 unverified_flags 中明确提示。
5. 不得声称已知任何 AI 搜索引擎的引用率、AI 排名或品牌提及率。
6. 只输出一个 JSON 对象，不要输出 Markdown 代码块或额外解释。

JSON 结构：
{
  "title": "优化后的标题（不超过 60 字）",
  "keywords": ["关键词", "..."],
  "outline": ["小节标题", "..."],
  "body": "完整正文（Markdown，保留原有事实）",
  "geo_suggestions": [{"type": "faq|definition|steps|example|structure", "suggestion": "..."}],
  "unverified_flags": ["需要人工核实的具体事项"]
}"""


def _strip_code_fence(text: str) -> str:
    value = (text or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```[a-zA-Z]*\s*", "", value)
        value = re.sub(r"\s*```$", "", value)
    return value.strip()


def _as_list(value: Any) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _normalize_geo(value: Any) -> list[dict[str, str]]:
    items = _as_list(value)
    result: list[dict[str, str]] = []
    for item in items:
        if isinstance(item, dict):
            suggestion = str(item.get("suggestion") or "").strip()
            kind = str(item.get("type") or "structure").strip()
            if suggestion:
                result.append({"type": kind, "suggestion": suggestion})
        elif isinstance(item, str) and item.strip():
            result.append({"type": "structure", "suggestion": item.strip()})
    return result


def build_messages(
    *,
    asset: Any,
    evidence: dict[str, Any],
    recommendation: str,
    opportunity_type: str,
) -> list[LLMMessage]:
    current = {
        "title": asset.title,
        "keywords": list(asset.keywords or []),
        "outline": list(asset.outline or []),
        "body": (asset.body or "")[:6000],
        "status": asset.status,
        "current_version": asset.current_version,
        "target_question": asset.target_question,
        "target_audience": asset.target_audience,
    }
    user_prompt = json.dumps(
        {
            "opportunity_type": opportunity_type,
            "rule_based_recommendation": recommendation,
            "current_content": current,
            "real_search_evidence": evidence,
        },
        ensure_ascii=False,
        indent=2,
        default=str,
    )
    return [
        LLMMessage(role="system", content=SYSTEM_PROMPT),
        LLMMessage(role="user", content=user_prompt),
    ]


def generate_suggestion(
    *,
    asset: Any,
    evidence: dict[str, Any],
    recommendation: str,
    opportunity_type: str,
) -> dict[str, Any]:
    """调用 LLM 生成建议。

    返回 {"payload": dict|None, "meta": dict, "error_code": str|None, "error_message": str|None}
    """
    generated_at = datetime.now(timezone.utc).isoformat()
    llm = get_llm()
    if not llm.is_configured():
        return {
            "payload": None,
            "meta": {"generated_at": generated_at, "configured": False},
            "error_code": "AI_NOT_CONFIGURED",
            "error_message": "AI 服务未配置，无法生成优化建议；请配置模型后再试",
        }
    try:
        result = llm.complete(
            build_messages(
                asset=asset,
                evidence=evidence,
                recommendation=recommendation,
                opportunity_type=opportunity_type,
            ),
            temperature=0.2,
            max_tokens=3000,
        )
    except Exception as exc:  # 适配器异常不应吞掉，但要变成明确失败
        return {
            "payload": None,
            "meta": {"generated_at": generated_at, "configured": True},
            "error_code": "AI_PROVIDER_ERROR",
            "error_message": f"AI 调用失败：{type(exc).__name__}",
        }
    if result.error:
        return {
            "payload": None,
            "meta": {
                "generated_at": generated_at, "configured": True,
                "model": result.model, "error": result.error,
            },
            "error_code": "AI_PROVIDER_ERROR",
            "error_message": f"AI 调用失败：{result.error}",
        }
    raw = _strip_code_fence(result.content)
    try:
        data = json.loads(raw)
    except ValueError:
        return {
            "payload": None,
            "meta": {
                "generated_at": generated_at, "configured": True,
                "model": result.model, "raw_excerpt": raw[:500],
            },
            "error_code": "AI_INVALID_RESPONSE",
            "error_message": "AI 返回内容不是合法 JSON，未写入任何建议",
        }
    if not isinstance(data, dict):
        return {
            "payload": None,
            "meta": {"generated_at": generated_at, "configured": True, "model": result.model},
            "error_code": "AI_INVALID_RESPONSE",
            "error_message": "AI 返回结构非法，未写入任何建议",
        }
    body = str(data.get("body") or "").strip()
    title = str(data.get("title") or "").strip()
    if not body and not title:
        return {
            "payload": None,
            "meta": {"generated_at": generated_at, "configured": True, "model": result.model},
            "error_code": "AI_EMPTY_RESPONSE",
            "error_message": "AI 未返回可用的标题或正文",
        }
    payload = {
        "title": title[:300] or None,
        "keywords": [str(item).strip() for item in _as_list(data.get("keywords")) if str(item).strip()][:20],
        "outline": [str(item).strip() for item in _as_list(data.get("outline")) if str(item).strip()][:30],
        "body": body or None,
        "geo_suggestions": _normalize_geo(data.get("geo_suggestions"))[:20],
        "unverified_flags": [
            str(item).strip() for item in _as_list(data.get("unverified_flags")) if str(item).strip()
        ][:30],
    }
    return {
        "payload": payload,
        "meta": {
            "generated_at": generated_at,
            "configured": True,
            "model": result.model,
            "usage": result.usage or {},
        },
        "error_code": None,
        "error_message": None,
    }


BASE_UNVERIFIED_FLAGS = [
    "AI 建议中的统计数字、客户案例与外部引用必须人工核实后才能写入正文",
    "原文既有事实未在本步骤重新核验，请确认没有被删除或改写",
]


def default_flags(asset: Any) -> list[str]:
    flags = list(BASE_UNVERIFIED_FLAGS)
    report = asset.fact_check_report or {}
    issues = report.get("issues") if isinstance(report, dict) else None
    if isinstance(issues, list) and issues:
        flags.append(f"原文事实核验存在 {len(issues)} 条待确认项，优化前请先处理")
    return flags
