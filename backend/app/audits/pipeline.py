"""M04 审计流水线：抓取 → 解析 → 策略检测 → 渲染 → 评分 → 持久化。"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import httpx

from app.audits.crawler import check_llms_txt, crawl
from app.audits.page_parser import parse_page
from app.audits.renderer import render_entry_page
from app.audits.robots import analyze_bots
from app.audits.scoring import build_scores
from app.audits.ssrf import build_scope
from app.db.session import SessionLocal
from app.models import WebsiteAudit, WebsitePage

logger = logging.getLogger("audits.pipeline")


def _fetch_optional(client: httpx.Client, url: str) -> tuple[int | None, str | None]:
    try:
        resp = client.get(url)
        return resp.status_code, resp.text
    except httpx.HTTPError:
        return None, None


async def run_audit(audit_id: str) -> dict:
    audit_uuid = uuid.UUID(audit_id)
    with SessionLocal() as db:
        audit = db.get(WebsiteAudit, audit_uuid)
        if audit is None:
            raise FileNotFoundError(f"审计任务不存在: {audit_id}")
        audit.status = "running"
        audit.started_at = datetime.now(timezone.utc)
        db.commit()

        try:
            scope = build_scope(audit.target_url, audit.max_depth, audit.max_pages)
            fetched = crawl(audit.target_url, scope)
            if not fetched or all(p.status_code != 200 for p in fetched):
                raise RuntimeError("入口页无法成功抓取（无 200 响应）")

            base_url = f"{urlparse(audit.target_url).scheme}://{urlparse(audit.target_url).netloc}"
            headers = {"User-Agent": "BAGEAuditBot/0.2"}
            with httpx.Client(timeout=15, follow_redirects=True, headers=headers) as client:
                robots_status, robots_text = _fetch_optional(client, urljoin(base_url, "/robots.txt"))
                sitemap_status, _ = _fetch_optional(client, urljoin(base_url, "/sitemap.xml"))
            robots = analyze_bots(
                robots_text if robots_status == 200 else None,
                urlparse(audit.target_url).path or "/",
                sitemap_status == 200,
            )
            llms = check_llms_txt(base_url, scope)
            render = await render_entry_page(audit.target_url)

            parsed_pages: list[dict] = []
            for fetched_page in fetched:
                if not fetched_page.html:
                    parsed_pages.append(
                        {"url": fetched_page.url, "depth": fetched_page.depth,
                         "status_code": fetched_page.status_code, "error": fetched_page.error}
                    )
                    continue
                parsed = parse_page(fetched_page.html, fetched_page.final_url, scope.root_domain)
                parsed.update(
                    {"url": fetched_page.url, "depth": fetched_page.depth,
                     "status_code": fetched_page.status_code}
                )
                parsed_pages.append(parsed)

                db.add(
                    WebsitePage(
                        audit_id=audit_uuid,
                        brand_id=audit.brand_id,
                        url=fetched_page.url,
                        depth=fetched_page.depth,
                        status_code=fetched_page.status_code,
                        title=parsed.get("title"),
                        meta_description=parsed.get("meta_description"),
                        canonical=parsed.get("canonical"),
                        headings=parsed.get("headings", {}),
                        json_ld_blocks=parsed.get("json_ld_blocks", 0),
                        schema_types=parsed.get("schema_types", []),
                        internal_links=parsed.get("internal_links", 0),
                        external_links=parsed.get("external_links", 0),
                        images_total=parsed.get("images_total", 0),
                        images_missing_alt=parsed.get("images_missing_alt", 0),
                        mobile_friendly=parsed.get("mobile_friendly"),
                        indexable=parsed.get("indexable", True),
                        noindex_reason=parsed.get("noindex_reason"),
                        content_hash=parsed.get("content_hash"),
                        word_count=parsed.get("word_count", 0),
                        render_mode="playwright" if render.get("rendered") and fetched_page.depth == 0 else "httpx",
                        findings={"error": fetched_page.error} if fetched_page.error else {},
                    )
                )

            scores = build_scores(parsed_pages, robots, sitemap_status == 200, llms, render)
            audit.score = scores["overall"]
            audit.score_breakdown = scores["breakdown"]
            audit.report = {
                "entry_url": audit.target_url,
                "root_domain": scope.root_domain,
                "crawl": {"pages_crawled": len(fetched), "max_depth": audit.max_depth, "max_pages": audit.max_pages},
                "robots": robots,
                "sitemap": {"exists": sitemap_status == 200, "status_code": sitemap_status},
                "llms_txt": llms,
                "render_check": render,
                "pages": [
                    {
                        "url": p["url"],
                        "status_code": p.get("status_code"),
                        "title": p.get("title"),
                        "h1": p.get("headings", {}).get("h1", []),
                        "indexable": p.get("indexable", True),
                    }
                    for p in parsed_pages
                ],
                "issues": scores["issues"],
            }
            audit.status = "succeeded"
            audit.finished_at = datetime.now(timezone.utc)
            db.commit()
            logger.info("审计 %s 完成，总分 %s", audit_id, scores["overall"])
            return {"audit_id": audit_id, "status": "succeeded", "score": scores["overall"]}
        except Exception as exc:
            db.rollback()
            audit = db.get(WebsiteAudit, audit_uuid)
            audit.status = "failed"
            audit.error_detail = str(exc)[:1000]
            audit.finished_at = datetime.now(timezone.utc)
            db.commit()
            logger.exception("审计 %s 失败: %s", audit_id, exc)
            raise
