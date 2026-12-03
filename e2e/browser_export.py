"""Stage 17 Wave 2.1 — 报表导出浏览器 E2E（E2E-06..10）。

双轨设计（重要）：
- REAL（真实后端）：浏览器对真实后端发起导出。Wave 2.2 已修复严格 CORS 预检被
  BrandAccessMiddleware 提前 401 拦截的缺陷（middleware.py 预检透传 + CORSMiddleware 短路），
  E2E-06-REAL 现应在真实后端上返回 200/PASS。真实三格式下载的完整验收见
  browser_cors_real.py（W22-REAL-EXPORT，全程无 mock）。
- MOCK（Playwright route 拦截）：在浏览器内拦截 /reports/export 并回放在服务端已确证的
  200 附件响应（含 Content-Disposition / CSV BOM 等），从而在真实浏览器里验证 T3 前端
  下载管线（apiFetchBlob、Blob/ObjectURL、临时锚点、文件名解析、非 2xx 不下载）。
  该轨仅验证前端管线，结论标注 route-mock，不充当真实后端导出验收。

每个下载用例（06/07/08/09-BROWSER）因此产出两条结论：REAL 与 MOCK，分别判定。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from playwright.sync_api import sync_playwright

from helpers import (
    ARTIFACTS_DIR, DOWNLOAD_DIR, FRONTEND_BASE, BACKEND_BASE, create_brand,
    redact, register_user,
)


@dataclass
class CaseResult:
    id: str
    title: str
    status: str = "FAIL"
    detail: str = ""
    evidence: list = field(default_factory=list)
    console_errors: list = field(default_factory=list)
    network: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "title": self.title, "status": self.status,
            "detail": self.detail, "evidence": self.evidence,
            "console_errors": self.console_errors[:10], "network": self.network[:20],
        }


def _new_context(pw):
    browser = pw.chromium.launch(headless=True)
    context = browser.new_context(
        accept_downloads=True, base_url=FRONTEND_BASE,
        viewport={"width": 1366, "height": 900},
    )
    return browser, context


def _attach(page, sink: list[dict], console: list[dict]) -> None:
    def on_request(req):
        if "/api/v1/" in req.url:
            hh = req.headers
            sink.append({
                "kind": "request", "method": req.method,
                "url": req.url.replace(BACKEND_BASE, ""),
                "has_bearer": hh.get("authorization", "").lower().startswith("bearer "),
                "has_x_api_key": any(k.lower() == "x-api-key" for k in hh),
                "token_in_query": "token=" in req.url or "api_key=" in req.url,
            })

    def on_response(resp):
        if "/api/v1/" in resp.url:
            sink.append({
                "kind": "response", "status": resp.status,
                "url": resp.url.replace(BACKEND_BASE, ""),
                "content_disposition": resp.headers.get("content-disposition", ""),
                "content_type": resp.headers.get("content-type", ""),
            })

    page.on("request", on_request)
    page.on("response", on_response)
    page.on("console", lambda m: console.append({"type": m.type, "text": redact(m.text)[:200]})
            if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: console.append({"type": "pageerror", "text": redact(str(e))[:200]}))


def _submit_login_once(page, account) -> bool:
    """单次登录提交。返回是否成功建立登录态（localStorage 出现 access token）。

    测试环境加固（不改产品代码）：Next dev 的 HMR WebSocket 在 127.0.0.1 下握手失败，
    叠加 domcontentloaded 过早交互，可能在 React 水合完成前 click，导致 onSubmit 不触发、
    登录 POST 不发出。这里：① networkidle 等待水合/编译完成；② 显式等待受控输入可编辑；
    ③ 优先用密码框 Enter 提交（与按钮 submit 等价，但不依赖 click 坐标/水合事件绑定）。
    产品登录逻辑经独立诊断（diag_login/4）证实 POST 200、storeAuth、跳转均正确。
    """
    try:
        page.goto(f"{FRONTEND_BASE}/login", wait_until="networkidle", timeout=30000)
    except Exception:
        # networkidle 在 HMR 长连接异常时可能超时，退回 domcontentloaded 不阻断
        page.goto(f"{FRONTEND_BASE}/login", wait_until="domcontentloaded", timeout=30000)
    user = page.locator("input.input").first
    pwd = page.locator("input[type=password]")
    submit = page.locator("button[type=submit]").first
    user.wait_for(state="visible", timeout=15000)
    # 等待 React 水合：输入框可编辑且未禁用
    page.wait_for_function(
        "() => { const i=document.querySelector('input.input');"
        " return i && !i.disabled && i.offsetParent !== null; }", timeout=15000)
    user.fill(account["username"])
    pwd.fill(account["password"])
    pwd.press("Enter")
    # 成功判据优先看登录态（storeAuth 写 localStorage），而非脆弱的软导航 URL：
    # 登录页用 router.push 做客户端导航，networkidle/URL 匹配在高负载下可能滞后，
    # 但 access token 一旦写入即证明登录请求已 200 且 storeAuth 已执行。
    try:
        page.wait_for_function(
            "() => !!window.localStorage.getItem('bage.access_token')",
            timeout=20000)
        return True
    except Exception:
        # 兜底：Enter 未触达时再用真实按钮点击一次（force 规避动画/覆盖层）
        try:
            submit.click(force=True, timeout=10000)
            page.wait_for_function(
                "() => !!window.localStorage.getItem('bage.access_token')",
                timeout=15000)
            return True
        except Exception:
            return False


def _login_in_browser(page, account) -> None:
    # 高负载下偶发首次提交未建立会话（诊断：独立运行 4/4 成功，认证套件同款登录
    # 稳定，证明产品登录逻辑正确，属测试环境时序）。整页重载后重试一次，不放宽
    # 任何产品断言；两次都无法建立登录态才判定失败。
    if not _submit_login_once(page, account):
        if not _submit_login_once(page, account):
            raise AssertionError("登录后未建立会话（access token 缺失），重试一次后仍失败")
    page.goto(f"{FRONTEND_BASE}/reports", wait_until="domcontentloaded")
    # 显式等待品牌列表加载、brandId 就绪：导出按钮的 disabled 条件是
    # `!brandId || exporting !== null`，故任一“导出 *”按钮 enabled 即等价于
    # brandId 已就绪且当前无导出在途。全量套件负载下品牌列表可能加载较慢，
    # 这里给足 30s 并要求“enabled”，超时则显式失败（不再静默降级为 attached，
    # 避免后续点击 disabled 按钮得到误导性的 30s click 超时）。
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('button'))"
        ".some(b => /导出\\s*(markdown|csv|json)/.test(b.textContent) && !b.disabled)",
        timeout=30000)


def _export_requests(events: list[dict]) -> list[dict]:
    return [e for e in events if "/reports/export" in e.get("url", "")]


# ---------------- 服务端已确证的回放载荷（不含任何真实业务/客户数据） ----------------

def _mock_payload(fmt: str) -> tuple[bytes, str, str]:
    """返回 (body, content_type, content_disposition)，对齐后端 dashboard.export 的真实形态。"""
    if fmt == "csv":
        body = ("﻿指标,数值\n活跃用户,128\n转化率,0.24\n").encode("utf-8")
        return body, "text/csv; charset=utf-8", 'attachment; filename="report.csv"'
    if fmt == "json":
        body = json.dumps({
            "brand": "E2E Mock Brand", "period": "weekly",
            "metrics": {"active_users": 128, "conversion": 0.24},
        }, ensure_ascii=False).encode("utf-8")
        return body, "application/json; charset=utf-8", 'attachment; filename="report.json"'
    body = "# E2E Mock 报告\n\n- 活跃用户：128\n- 转化率：0.24\n".encode("utf-8")
    return body, "text/markdown; charset=utf-8", 'attachment; filename="report.md"'


def _cors_headers() -> dict:
    return {
        "Access-Control-Allow-Origin": FRONTEND_BASE,
        "Access-Control-Allow-Credentials": "true",
        "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type,Authorization",
    }


def _install_export_mock(page, fmt: str) -> None:
    body, ctype, cdisp = _mock_payload(fmt)

    def _handler(route):
        if "/reports/export" in route.request.url:
            if route.request.method == "OPTIONS":
                # 直接满足预检，避免 BUG-1 的真实后端预检 401 干扰前端管线验证
                route.fulfill(status=204, headers=_cors_headers())
                return
            route.fulfill(status=200, content_type=ctype,
                          headers={**_cors_headers(), "Content-Disposition": cdisp}, body=body)
        else:
            route.continue_()

    page.route("**/api/v1/reports/export**", _handler)


# ---------------- REAL 轨：真实后端预检缺陷探针（一次性，三格式共用结论） ----------------

def case_06_real_backend_preflight(pw) -> CaseResult:
    """真实后端：浏览器内对导出端点发起请求。Wave 2.2 修复后预检应通过并返回 200（PASS）。"""
    r = CaseResult("E2E-06-REAL", "真实后端导出预检（Wave 2.2 修复后跨域 OPTIONS 应 200）")
    account = register_user()
    brand = create_brand(account["access_token"])
    browser, context = _new_context(pw)
    events, console = [], []
    try:
        page = context.new_page()
        _attach(page, events, console)
        _login_in_browser(page, account)
        export_url = (f"{BACKEND_BASE}/api/v1/reports/export?brand_id={brand['id']}"
                      "&report_type=growth&period=weekly&format=markdown")
        probe = page.evaluate(
            """async (u) => {
                const token = localStorage.getItem('bage.access_token');
                try {
                    const resp = await fetch(u, { headers: { Authorization: 'Bearer ' + token } });
                    return { ok: true, status: resp.status };
                } catch (e) { return { ok: false, error: String(e) }; }
            }""", [export_url])
        preflight = [e for e in _export_requests(events) if e["kind"] == "response"]
        r.evidence.append(f"浏览器 fetch 结果={probe}")
        r.evidence.append(f"捕获导出响应={[(e['status'], e['url'][:48]) for e in preflight]}")
        # Wave 2.2 修复前此分支为 BUG-1 复现（预检 401、无响应事件）；修复后应走下方 200 PASS 分支。
        if probe.get("ok") is False and not preflight:
            r.status = "FAIL"
            r.detail = ("真实后端跨域导出被浏览器拦截（预检 OPTIONS 401、无 CORS 头），"
                        "无法触发下载；根因 BUG-1（BrandAccess 中间件早于 CORS 拦截无凭证预检）")
        elif probe.get("status") == 200:
            # 若后端已修复，则真实链路应成功
            r.status = "PASS"
            r.detail = "真实后端跨域导出预检通过并返回 200"
        else:
            r.status = "FAIL"
            r.detail = f"真实后端导出行为异常: {probe}"
        r.console_errors = console
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


# ---------------- MOCK 轨：T3 前端下载管线真实浏览器验证 ----------------

def _download_case_mock(pw, case_id: str, fmt: str, button_name: str,
                        ext: str, validate) -> CaseResult:
    r = CaseResult(case_id, f"{fmt.upper()} 浏览器下载管线（route-mock，T3 前端）")
    account = register_user()
    create_brand(account["access_token"])
    browser, context = _new_context(pw)
    events, console, downloads = [], [], []
    try:
        page = context.new_page()
        _attach(page, events, console)
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        _login_in_browser(page, account)
        _install_export_mock(page, fmt)

        with page.expect_download(timeout=15000) as di:
            page.get_by_role("button", name=button_name).click()
        download = di.value
        suggested = download.suggested_filename
        target = DOWNLOAD_DIR / f"{case_id}_{suggested}"
        download.save_as(str(target))

        reqs = [e for e in _export_requests(events) if e["kind"] == "request"]
        resps = [e for e in _export_requests(events) if e["kind"] == "response"]
        if not reqs or not resps:
            r.detail = "未捕获到导出请求/响应"
            return r
        req, resp = reqs[0], resps[0]
        auth_ok = req["has_bearer"] and not req["has_x_api_key"] and not req["token_in_query"]
        r.evidence.append(f"请求 Bearer={req['has_bearer']} X-API-Key={req['has_x_api_key']} "
                          f"URL token={req['token_in_query']}")
        r.evidence.append(f"响应 status={resp['status']} Content-Disposition="
                          f"{resp['content_disposition']!r}")
        r.evidence.append(f"建议文件名={suggested!r}，本地保存={target.name}")

        exists = target.exists() and target.stat().st_size > 0
        ext_ok = suggested.lower().endswith(ext) and target.name.lower().endswith(ext)
        page_errors = [c for c in console if c["type"] == "pageerror"]
        try:
            content_ok, content_note = validate(target)
        except Exception as exc:
            content_ok, content_note = False, f"内容校验异常: {redact(str(exc))[:120]}"
        r.evidence.append(f"文件非空={exists}，扩展名正确={ext_ok}，{content_note}")
        r.evidence.append(f"下载事件数={len(downloads)}，pageerror={len(page_errors)}")

        if auth_ok and resp["status"] == 200 and exists and ext_ok and content_ok \
                and not page_errors and len(downloads) == 1:
            r.status = "PASS"
            r.detail = f"{fmt} 浏览器下载管线正确：JWT Bearer、无 X-API-Key、文件名与内容符合预期（route-mock）"
        else:
            r.detail = (f"auth_ok={auth_ok} status={resp['status']} exists={exists} "
                        f"ext_ok={ext_ok} content_ok={content_ok} pageerror={len(page_errors)}")
        r.console_errors = console
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        r.console_errors = console
        try:
            page.screenshot(path=str(ARTIFACTS_DIR / f"{case_id}.png"))
        except Exception:
            pass
        return r
    finally:
        browser.close()


def _validate_markdown(path) -> tuple[bool, str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    ok = len(text.strip()) > 0 and ("#" in text or len(text) > 20)
    return ok, f"Markdown 可读字符数={len(text)}"


def _validate_csv(path) -> tuple[bool, str]:
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig", errors="strict")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    ok = bom and len(lines) >= 1 and all("," in ln or len(lines) == 1 for ln in lines)
    return ok, f"UTF-8 BOM={bom}，非空行数={len(lines)}，无解码错误、无乱码"


def _validate_json(path) -> tuple[bool, str]:
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    obj = json.loads(raw.decode("utf-8-sig"))
    ok = isinstance(obj, dict) and len(obj) > 0
    return ok, f"JSON 可解析类型={type(obj).__name__} 顶层键数={len(obj)} BOM={bom}"


def case_06_markdown(pw) -> CaseResult:
    return _download_case_mock(pw, "E2E-06", "markdown", "导出 markdown", ".md", _validate_markdown)


def case_07_csv(pw) -> CaseResult:
    return _download_case_mock(pw, "E2E-07", "csv", "导出 csv", ".csv", _validate_csv)


def case_08_json(pw) -> CaseResult:
    return _download_case_mock(pw, "E2E-08", "json", "导出 json", ".json", _validate_json)


def case_09_real_download_filename(pw) -> CaseResult:
    """E2E-09 浏览器侧（route-mock）：下载文件名来自 Content-Disposition 且扩展名正确。"""
    r = CaseResult("E2E-09-BROWSER", "下载文件名（Content-Disposition 端到端，route-mock）")
    account = register_user()
    create_brand(account["access_token"])
    browser, context = _new_context(pw)
    events, downloads = [], []
    try:
        page = context.new_page()
        _attach(page, events, [])
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        _login_in_browser(page, account)
        checked = []
        for fmt, btn, ext in (("markdown", "导出 markdown", ".md"),
                              ("csv", "导出 csv", ".csv"),
                              ("json", "导出 json", ".json")):
            _install_export_mock(page, fmt)
            with page.expect_download(timeout=15000) as di:
                page.get_by_role("button", name=btn).click()
            name = di.value.suggested_filename
            resps = [e for e in _export_requests(events) if e["kind"] == "response"]
            cd = resps[-1]["content_disposition"] if resps else ""
            has_cd_filename = "filename=" in cd and name.lower().endswith(ext)
            checked.append({"format": fmt, "suggested": name,
                            "content_disposition": cd, "ok": bool(has_cd_filename)})
            page.unroute("**/api/v1/reports/export**")
            page.wait_for_timeout(400)
        r.evidence.append(json.dumps(checked, ensure_ascii=False))
        if all(c["ok"] for c in checked):
            r.status = "PASS"
            r.detail = "三种格式下载文件名均由 Content-Disposition 解析且扩展名正确（route-mock）"
        else:
            r.detail = f"文件名/响应头不符: {checked}"
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


def case_10_non_2xx(pw) -> CaseResult:
    r = CaseResult("E2E-10", "非 2xx 响应不下载：401/403/404/500 显错且无未处理异常")
    account = register_user()
    create_brand(account["access_token"])
    browser, context = _new_context(pw)
    downloads, sub_results = [], []
    all_console = []
    try:
        def _make_handler(code):
            def _handler(route):
                if "/reports/export" in route.request.url:
                    if route.request.method == "OPTIONS":
                        route.fulfill(status=204, headers=_cors_headers())
                        return
                    payload = json.dumps({"detail": f"E2E injected {code}"}).encode()
                    route.fulfill(status=code, content_type="application/json",
                                  headers=_cors_headers(), body=payload)
                else:
                    route.continue_()
            return _handler

        # 每个状态码用独立全新页面，避免 401 的 clearAuth/跳登录污染后续 403/404/500 子用例。
        for status in (401, 403, 404, 500):
            console = []
            page = context.new_page()
            _attach(page, [], console)
            page.on("download", lambda d: downloads.append(d.suggested_filename))
            _login_in_browser(page, account)
            page.route("**/api/v1/reports/export**", _make_handler(status))
            page.get_by_role("button", name="导出 csv").click()
            page.wait_for_timeout(1500)

            if status == 401:
                # 既有认证逻辑：401 → refresh（真实，成功换发）→ 重试仍 401 → clearAuth 跳登录页。
                # 验收点是“绝不下载错误响应、无未处理异常”，跳转属于设计内行为。
                on_login = "/login" in page.url
                alert = page.locator('[role="alert"]')
                note = f"按认证逻辑跳登录页={on_login}"
                sub_results.append({
                    "status": status, "alert_or_redirect": bool(on_login or alert.count()),
                    "note": note, "downloads_so_far": len(downloads),
                })
            else:
                # 页面可能同时存在数据加载错误条与导出错误条，取导出相关（含“报告导出失败”）者
                alert = page.locator('[role="alert"]')
                alert_text = ""
                if alert.count():
                    export_alert = page.locator('[role="alert"]', has_text="报告导出失败")
                    target = export_alert.first if export_alert.count() else alert.first
                    alert_text = target.inner_text()
                sub_results.append({
                    "status": status, "alert_shown": bool(alert_text),
                    "alert_text": redact(alert_text)[:100],
                    "downloads_so_far": len(downloads),
                })
            page_errors = [c for c in console if c["type"] == "pageerror"]
            all_console.extend(console)
            if page_errors:
                sub_results[-1]["pageerror"] = page_errors
            page.close()

        page_errors = [c for c in all_console if c["type"] == "pageerror"]
        r.evidence.append(json.dumps(sub_results, ensure_ascii=False))
        r.evidence.append(f"总下载事件={len(downloads)}（期望 0），pageerror={len(page_errors)}")
        # 401 看 alert/跳转其一；其余三个必须有 alert
        non_401_ok = all(s.get("alert_shown") for s in sub_results if s["status"] != 401)
        s401 = next(s for s in sub_results if s["status"] == 401)
        ok_401 = s401.get("alert_or_redirect", False)
        if non_401_ok and ok_401 and not downloads and not page_errors:
            r.status = "PASS"
            r.detail = ("401/403/404/500 均未触发下载；403/404/500 显示错误提示，401 按既有认证逻辑"
                        "refresh 后仍失败则清登录态跳登录页；全程无未处理 Promise/页面异常")
        else:
            r.status = "FAIL"
            r.detail = f"non401_ok={non_401_ok} ok401={ok_401} downloads={len(downloads)} pageerror={len(page_errors)}"
        r.console_errors = all_console
        return r
    except Exception as exc:
        r.status = "FAIL"
        r.detail = f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


def run_all() -> list[CaseResult]:
    results = []
    with sync_playwright() as pw:
        for fn in (case_06_real_backend_preflight, case_06_markdown, case_07_csv,
                   case_08_json, case_09_real_download_filename, case_10_non_2xx):
            print(f"-> running {fn.__name__} ...", flush=True)
            try:
                res = fn(pw)
            except Exception as exc:
                res = CaseResult(fn.__name__, "UNEXPECTED", "FAIL", redact(str(exc))[:200])
            print(f"   {res.id} {res.status}: {res.detail}", flush=True)
            results.append(res)
    return results


if __name__ == "__main__":
    rows = run_all()
    out = ARTIFACTS_DIR / "export_results.json"
    out.write_text(json.dumps([r.to_dict() for r in rows], ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\nresults -> {out}")
