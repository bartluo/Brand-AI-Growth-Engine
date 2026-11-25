"""Playwright 异步渲染器：对入口页做一次真实浏览器渲染检查。

用途：判断 JS 渲染后标题/正文是否可用、移动端视口、加载耗时。
浏览器不可用时返回 degraded 标记，主审计不中断。
"""
from __future__ import annotations

import logging

logger = logging.getLogger("audits.renderer")


async def render_entry_page(url: str) -> dict:
    try:
        from playwright.async_api import async_playwright
    except Exception as exc:  # pragma: no cover - 环境缺失兜底
        return {"rendered": False, "reason": f"playwright_unavailable: {exc.__class__.__name__}"}

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
            response = await page.goto(url, wait_until="networkidle", timeout=30000)
            title = await page.title()
            body_text = await page.locator("body").inner_text(timeout=5000)
            has_viewport = await page.evaluate("() => !!document.querySelector('meta[name=viewport]')")
            await browser.close()
            return {
                "rendered": True,
                "status_code": response.status if response else None,
                "rendered_title": title,
                "rendered_word_count": len(body_text.split()),
                "mobile_viewport_present": bool(has_viewport),
            }
    except Exception as exc:
        logger.warning("Playwright 渲染失败: %s", exc)
        return {"rendered": False, "reason": f"{exc.__class__.__name__}: {str(exc)[:200]}"}
