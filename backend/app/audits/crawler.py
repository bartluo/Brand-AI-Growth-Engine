"""受限 BFS 爬虫：httpx 抓取 + 同域页面发现，严格受 CrawlScope 约束。"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin, urlparse

import httpx

from app.audits.ssrf import CrawlScope, assert_url_allowed


@dataclass
class FetchedPage:
    url: str
    depth: int
    status_code: int | None
    html: str
    final_url: str
    error: str | None = None


def _normalize(url: str) -> str:
    clean, _ = urldefrag(url)
    return clean.rstrip("/") or clean


def fetch_text(client: httpx.Client, url: str) -> tuple[int | None, str | None]:
    try:
        resp = client.get(url)
        return resp.status_code, resp.text
    except httpx.HTTPError:
        return None, None


def crawl(entry_url: str, scope: CrawlScope) -> list[FetchedPage]:
    results: list[FetchedPage] = []
    visited: set[str] = set()
    queue: list[tuple[str, int]] = [(entry_url, 0)]
    headers = {"User-Agent": "BAGEAuditBot/0.2 (+technical-audit; respectful-crawler)"}

    with httpx.Client(timeout=20, follow_redirects=True, headers=headers) as client:
        while queue and len(visited) < scope.max_pages:
            url, depth = queue.pop(0)
            host = assert_url_allowed(url, scope)  # 每次入抓前强制 SSRF 校验
            normalized = _normalize(url)
            if normalized in visited:
                continue
            visited.add(normalized)
            try:
                resp = client.get(url)
                page = FetchedPage(
                    url=url,
                    depth=depth,
                    status_code=resp.status_code,
                    html=resp.text,
                    final_url=str(resp.url),
                )
            except httpx.HTTPError as exc:
                results.append(FetchedPage(url, depth, None, "", url, error=exc.__class__.__name__))
                continue
            results.append(page)

            if depth >= scope.max_depth or resp.status_code != 200:
                continue
            # 页面发现：仅跟同注册域的 http(s) 链接
            from app.audits.page_parser import parse_page

            parsed_page = parse_page(resp.text, str(resp.url), scope.root_domain)
            for link in parsed_page["links"]:
                link = _normalize(link)
                link_host = urlparse(link).hostname or ""
                if (
                    link not in visited
                    and link_host
                    and (link_host.endswith(scope.root_domain) or link_host in scope.allowed_hosts)
                ):
                    queue.append((link, depth + 1))
    return results


def check_llms_txt(base_url: str, scope: CrawlScope) -> dict:
    """llms.txt 实验性检测，绝不作为 AI 收录必要条件。"""
    url = urljoin(base_url, "/llms.txt")
    try:
        assert_url_allowed(url, scope)
        with httpx.Client(timeout=15, follow_redirects=True) as client:
            resp = client.get(url, headers={"User-Agent": "BAGEAuditBot/0.2"})
        return {
            "exists": resp.status_code == 200,
            "status_code": resp.status_code,
            "url": url,
            "experimental_note": "llms.txt 为实验性辅助信号，缺失不代表无法被 AI 检索或收录",
        }
    except Exception as exc:  # 检测失败不阻断主流程
        return {"exists": False, "status_code": None, "url": url, "error": exc.__class__.__name__,
                "experimental_note": "llms.txt 为实验性辅助信号，缺失不代表无法被 AI 检索或收录"}
