"""公开信源页面检查：仅访问公开 URL，不登录、不绕过访问控制。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select

from app.audits.ssrf import CrawlScope, assert_url_allowed
from app.db.session import SessionLocal
from app.models import AuthoritySource, Brand, Product, SourceCheck


def _brand_context(db, brand_id: uuid.UUID) -> dict:
    brand = db.get(Brand, brand_id)
    names = [brand.name]
    if getattr(brand, "name_en", None):
        names.append(brand.name_en)
    names.extend(brand.keywords or [])
    products = db.execute(
        select(Product.name).where(Product.brand_id == brand_id, Product.status == "active")
    ).scalars().all()
    official_domain = None
    if brand.website_url:
        official_domain = (urlparse(brand.website_url).hostname or "").lower() or None
    return {"names": [n for n in names if n], "products": list(products),
            "official_domain": official_domain}


def _contains_any(text: str, terms: list[str]) -> list[str]:
    lowered = text.lower()
    return [t for t in terms if t and t.lower() in lowered]


def check_source(source_id: str) -> dict:
    source_uuid = uuid.UUID(source_id)
    with SessionLocal() as db:
        source = db.get(AuthoritySource, source_uuid)
        if source is None:
            raise FileNotFoundError(f"信源不存在: {source_id}")
        ctx = _brand_context(db, source.brand_id)

        parsed = urlparse(source.url)
        root_domain = ".".join((parsed.hostname or "").split(".")[-2:])
        scope = CrawlScope(
            root_domain=root_domain,
            allowed_hosts={parsed.hostname or ""},
            max_depth=0,
            max_pages=1,
        )

        status_code: int | None = None
        page_alive = False
        mentioned = product_mentioned = has_brand_link = False
        fact_consistent: bool | None = None
        evidence: dict = {}
        error_detail: str | None = None
        html = ""

        try:
            assert_url_allowed(source.url, scope)
            resp = httpx.get(
                source.url,
                timeout=20,
                follow_redirects=True,
                headers={"User-Agent": "BAGEAuthorityBot/0.5 (+public-page-check)"},
            )
            status_code = resp.status_code
            page_alive = resp.status_code == 200
            if resp.status_code == 200:
                html = resp.text
        except Exception as exc:  # 网络/SSRF 拒绝都落为失败记录
            error_detail = f"{exc.__class__.__name__}: {str(exc)[:200]}"

        if html:
            soup = BeautifulSoup(html, "html.parser")
            for tag in soup(["script", "style"]):
                tag.decompose()
            text = soup.get_text(" ")

            brand_hits = _contains_any(text, ctx["names"])
            product_hits = _contains_any(text, ctx["products"])
            mentioned = bool(brand_hits)
            product_mentioned = bool(product_hits)

            brand_domains: set[str] = set()
            if ctx["official_domain"]:
                brand_domains.add(ctx["official_domain"])
            link_hits: list[str] = []
            for a in soup.find_all("a", href=True):
                host = (urlparse(a["href"]).hostname or "").lower()
                if ctx["official_domain"] and (
                    host == ctx["official_domain"] or host.endswith("." + ctx["official_domain"])
                ):
                    has_brand_link = True
                    link_hits.append(a["href"])

            # 品牌信息准确性：已验证事实关键词在页面出现即视为一致；无法判定时保持 None
            verified_facts = db.execute(
                select(Product.description).where(
                    Product.brand_id == source.brand_id, Product.status == "active"
                )
            ).scalars().all()
            fact_terms = [f for f in verified_facts if f]
            fact_hits = _contains_any(text, fact_terms[:10])
            if mentioned:
                fact_consistent = bool(fact_hits) if fact_terms else None

            evidence = {
                "brand_hits": brand_hits,
                "product_hits": product_hits,
                "brand_links": link_hits[:10],
                "fact_hits": fact_hits,
                "title": soup.title.get_text(strip=True) if soup.title else None,
                "content_chars": len(text),
            }

        check = SourceCheck(
            source_id=source.id,
            brand_id=source.brand_id,
            status_code=status_code,
            page_alive=page_alive,
            mentioned=mentioned,
            product_mentioned=product_mentioned,
            has_brand_link=has_brand_link,
            fact_consistent=fact_consistent,
            evidence=evidence,
            error_detail=error_detail,
        )
        db.add(check)

        source.last_mentioned = mentioned
        source.last_product_mentioned = product_mentioned
        source.last_has_brand_link = has_brand_link
        source.last_fact_consistent = fact_consistent
        source.last_status_code = status_code
        source.last_checked_at = datetime.now(timezone.utc)
        db.commit()
        return {
            "source_id": source_id,
            "page_alive": page_alive,
            "mentioned": mentioned,
            "product_mentioned": product_mentioned,
            "has_brand_link": has_brand_link,
            "fact_consistent": fact_consistent,
            "error": error_detail,
        }
