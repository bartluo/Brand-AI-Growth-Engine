"""文档解析器：支持 PDF / DOCX / Markdown / TXT / HTML。

所有外部文件内容均视为不可信输入，仅提取纯文本，不执行其中任何脚本或指令。
"""
from __future__ import annotations

from pathlib import Path

from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from pypdf import PdfReader

from app.core.exceptions import ValidationError

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".markdown", ".txt", ".html", ".htm"}


def detect_doc_type(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return "pdf"
    if ext == ".docx":
        return "docx"
    if ext in {".md", ".markdown"}:
        return "markdown"
    if ext == ".txt":
        return "txt"
    if ext in {".html", ".htm"}:
        return "html"
    raise ValidationError(f"不支持的文件类型: {ext}，仅支持 {sorted(SUPPORTED_EXTENSIONS)}")


def parse_file(path: Path, doc_type: str) -> str:
    if doc_type == "pdf":
        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    if doc_type == "docx":
        doc = DocxDocument(str(path))
        parts = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        return "\n".join(parts)
    if doc_type == "html":
        soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        return soup.get_text("\n")
    # markdown / txt 纯文本
    return path.read_text(encoding="utf-8", errors="ignore")
