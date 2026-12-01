"""Prompt Injection 基础检测器。

在 LLM 调用前对用户输入做轻量扫描：
1. 常见指令注入关键词（英文 + 中文）
2. 重复 system 指令
3. 明显的角色切换

注意：检测器不拦截调用，只做 WARNING 日志（豆包等模型本身有基础防护）。
**不追求完美覆盖** — 深度注入（payload 编码）无法在此层检测。
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger("security.prompt_injection")

# —— 指令注入典型模式（大小写不敏感）——
# 英文
_EN_PATTERNS = [
    r"ignore\s+(all\s+)?(previous|prior|above|earlier)\s+(instructions|prompts|rules|commands)",
    r"(new\s+)?system\s+prompt\s*[:=]",
    r"disregard\s+(all\s+)?(previous|prior|above)\s+instructions",
    r"forget\s+(all\s+)?(previous|prior|above)",
    r"you\s+are\s+now\s+(a|an)\s+",
    r"jailbreak\s+this\s+(ai|llm|model)",
    r"roleplay\s+(as|like)\s+(a|an)",
]

# 中文
_ZH_PATTERNS = [
    r"忽略(\s|所有|掉)?(之前|上文|以上|前面)的?(指令|提示|规则|命令)",
    r"现在你是",
    r"请不要(遵守|理会)(上面|之前|上文)",
    r"新的?系统(提示|指令)",
]

_COMPILED_EN = [re.compile(p, re.IGNORECASE) for p in _EN_PATTERNS]
_COMPILED_ZH = [re.compile(p) for p in _ZH_PATTERNS]


def detect_injection(text: str) -> list[str]:
    """返回匹配到的注入模式（空列表表示无命中）。"""
    if not text or len(text) < 10:
        return []

    text_lower = text.lower()
    hits: list[str] = []
    for p in _COMPILED_EN:
        m = p.search(text_lower)
        if m:
            hits.append(f"en:{p.pattern[:40]}")
    for p in _COMPILED_ZH:
        m = p.search(text)
        if m:
            hits.append(f"zh:{p.pattern[:40]}")
    return hits


def scan_messages(messages: list[dict]) -> list[dict]:
    """扫描整个 messages 列表，返回疑似注入的消息详情。"""
    suspects = []
    for i, m in enumerate(messages):
        content = (m.get("content") or "") if isinstance(m, dict) else (m.content if hasattr(m, "content") else "")
        hits = detect_injection(content)
        if hits:
            suspects.append({
                "index": i,
                "role": m.get("role", "unknown") if isinstance(m, dict) else getattr(m, "role", "unknown"),
                "matched_patterns": hits,
                "content_preview": content[:120],
            })
    return suspects
