"""单页解析：标题、描述、Canonical、H1-H6、JSON-LD、链接、图片 Alt、可索引信号。"""
from __future__ import annotations

import hashlib
import json
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup


def parse_page(html: str, base_url: str, root_domain: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else None

    desc_tag = soup.find("meta", attrs={"name": "description"})
    meta_description = desc_tag.get("content", "").strip() if desc_tag else None

    canonical_tag = soup.find("link", rel=lambda v: v and "canonical" in v)
    canonical = canonical_tag.get("href", "").strip() if canonical_tag else None

    headings: dict[str, list[str]] = {}
    for level in range(1, 7):
        texts = [h.get_text(strip=True) for h in soup.find_all(f"h{level}")]
        if texts:
            headings[f"h{level}"] = texts

    schema_types: list[str] = []
    json_ld_blocks = 0
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        json_ld_blocks += 1
        try:
            payload = json.loads(tag.string or "{}")
            items = payload if isinstance(payload, list) else [payload]
            for item in items:
                if isinstance(item, dict) and "@type" in item:
                    schema_types.append(str(item["@type"]))
        except (json.JSONDecodeError, TypeError):
            continue

    internal_links = external_links = 0
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"].strip())
        parsed = urlparse(href)
        if parsed.scheme not in {"http", "https"}:
            continue
        host = (parsed.hostname or "").lower()
        if host.endswith(root_domain):
            internal_links += 1
        else:
            external_links += 1

    images = soup.find_all("img")
    images_total = len(images)
    images_missing_alt = sum(1 for img in images if not (img.get("alt") or "").strip())

    viewport = soup.find("meta", attrs={"name": "viewport"})
    mobile_friendly = bool(viewport and "width" in (viewport.get("content") or ""))

    noindex_reason = None
    robots_meta = soup.find("meta", attrs={"name": "robots"})
    meta_content = (robots_meta.get("content") or "").lower() if robots_meta else ""
    if "noindex" in meta_content:
        noindex_reason = f"meta robots 包含 noindex：{meta_content}"
    indexable = noindex_reason is None

    text = soup.get_text(" ")
    word_count = len(text.split())
    content_hash = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()

    return {
        "title": (title or None),
        "meta_description": meta_description or None,
        "canonical": canonical,
        "headings": headings,
        "json_ld_blocks": json_ld_blocks,
        "schema_types": sorted(set(schema_types)),
        "internal_links": internal_links,
        "external_links": external_links,
        "images_total": images_total,
        "images_missing_alt": images_missing_alt,
        "mobile_friendly": mobile_friendly,
        "indexable": indexable,
        "noindex_reason": noindex_reason,
        "word_count": word_count,
        "content_hash": content_hash,
        "links": [
            urljoin(base_url, a["href"].strip())
            for a in soup.find_all("a", href=True)
            if urlparse(urljoin(base_url, a["href"].strip())).scheme in {"http", "https"}
        ],
    }
