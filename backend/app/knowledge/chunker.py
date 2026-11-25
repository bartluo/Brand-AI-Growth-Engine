"""文本清洗与分块。

清洗：统一空白、去除控制字符、剥离疑似提示词注入指令。
分块：按段落聚合到目标长度，保留 10% 重叠窗口，避免语义被硬切断。
"""
from __future__ import annotations

import re

CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
MULTI_WS = re.compile(r"[ \t]+")
MULTI_NEWLINE = re.compile(r"\n{3,}")
# 抓取/上传文本中的越权指令模式，仅作为数据处理，绝不作为系统指令执行
INJECTION_PATTERNS = re.compile(
    r"(?im)^\s*(system|assistant)\s*:|ignore .{0,20}instructions|忽略(之前|以上|所有).{0,6}(指令|提示)"
)

TARGET_CHARS = 600
OVERLAP_CHARS = 60


def clean_text(raw: str) -> str:
    text = CONTROL_CHARS.sub("", raw)
    text = INJECTION_PATTERNS.sub("[已隔离的外部指令]", text)
    text = MULTI_WS.sub(" ", text)
    text = MULTI_NEWLINE.sub("\n\n", text)
    return text.strip()


def chunk_text(text: str, target: int = TARGET_CHARS, overlap: int = OVERLAP_CHARS) -> list[str]:
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    chunks: list[str] = []
    buffer = ""
    for para in paragraphs:
        if len(buffer) + len(para) + 1 <= target:
            buffer = f"{buffer}\n{para}".strip()
            continue
        if buffer:
            chunks.append(buffer)
            tail = buffer[-overlap:] if len(buffer) > overlap else buffer
            buffer = f"{tail}\n{para}".strip()
        else:
            # 单段超长，硬切
            for i in range(0, len(para), target):
                chunks.append(para[i : i + target])
    if buffer:
        chunks.append(buffer)
    return [c for c in chunks if c.strip()]
