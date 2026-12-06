"""Stage 17 Wave 2.1 — 浏览器认证类 E2E（E2E-01..05, E2E-11, E2E-12）。

真实 Chromium 运行时验证，不修改任何业务代码。
- E2E-01 正常登录 / 空默认值 / JWT Bearer / 无静态 API Key
- E2E-02 错误密码
- E2E-03 JWT 主动刷新（短寿命 token 触发）
- E2E-04 401 被动刷新 + 单次重试 + 刷新失败清登录态
- E2E-05 并发 401 共享单次 refresh（singleflight）
- E2E-11 无 report.export 权限（viewer）后端 403、浏览器不下载
- E2E-12 ObjectURL 生命周期（create/revoke 配对、临时 <a> 移除）
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from playwright.sync_api import sync_playwright

from helpers import (
    ARTIFACTS_DIR, COOKIE_ACCESS, DOWNLOAD_DIR, FRONTEND_BASE, LS_ACCESS, LS_REFRESH,
    TEST_PASSWORD, clear_browser_auth, create_brand, downgrade_to_viewer, get_me,
    http, inject_auth, login, mint_access_token, read_local_storage, redact,
    register_user, unique_username,
)


@dataclass
class CaseResult:
    id: str
    title: str
    status: str = "FAIL"  # PASS / FAIL / BLOCKED / NOT_VERIFIED，默认 FAIL 防止漏标
    detail: str = ""
    evidence: list = field(default_factory=list)
    console_errors: list = field(default_factory=list)
    network: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "title": self.title, "status": self.status,
            "detail": self.detail, "evidence": self.evidence,
            "console_errors": self.console_errors[:10],
            "network": self.network[:20],
        }


def _new_context(pw, accept_downloads: bool = True):
    browser = pw.chromium.launch(headless=True)
    context = browser.new_context(
        accept_downloads=accept_downloads,
        base_url=FRONTEND_BASE,
        viewport={"width": 1366, "height": 900},
    )
    return browser, context


def _requests_to_api(events: list[dict], path_part: str) -> list[dict]:
    return [e for e in events if path_part in e["url"]]


def _attach_network_listener(page, sink: list[dict]) -> None:
    def on_request(req):
        if "/api/v1/" in req.url:
            headers = req.headers
            sink.append({
                "kind": "request",
                "method": req.method,
                "url": req.url.replace(FRONTEND_BASE, ""),
                "has_bearer": "authorization" in {k.lower() for k in headers}
                              and headers.get("authorization", "").lower().startswith("bearer "),
                "has_x_api_key": any(k.lower() == "x-api-key" for k in headers),
                "token_in_query": "token=" in req.url or "api_key=" in req.url,
            })

    def on_response(resp):
        if "/api/v1/" in resp.url:
            sink.append({"kind": "response", "status": resp.status,
                         "url": resp.url.replace(FRONTEND_BASE, "")})

    page.on("request", on_request)
    page.on("response", on_response)


def _console_collector(page, sink: list[dict]) -> None:
    def on_console(msg):
        if msg.type in ("error", "warning"):
            sink.append({"type": msg.type, "text": redact(msg.text)[:300]})

    def on_pageerror(err):
        sink.append({"type": "pageerror", "text": redact(str(err))[:300]})

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)


def _screenshot(page, name: str) -> str:
    path = ARTIFACTS_DIR / f"{name}.png"
    try:
        page.screenshot(path=str(path), full_page=False)
        return str(path.name)
    except Exception:
        return ""


# ---------------- E2E-01 正常登录 ----------------

def case_01_login_ok(pw) -> CaseResult:
    r = CaseResult("E2E-01", "正常登录：空默认值 + JWT Bearer + 无静态 API Key")
    account = register_user()
    browser, context = _new_context(pw)
    events, console = [], []
    try:
        page = context.new_page()
        _attach_network_listener(page, events)
        _console_collector(page, console)
        page.goto(f"{FRONTEND_BASE}/login", wait_until="networkidle")

        user_box = page.locator("input.input").first
        pass_box = page.locator("input[type=password]")
        default_user = user_box.input_value()
        default_pass = pass_box.input_value()
        r.evidence.append(f"默认用户名输入框值={default_user!r}，默认密码输入框值={default_pass!r}")
        if default_user != "" or default_pass != "":
            r.status, r.detail = "FAIL", "登录页存在预填默认账号/密码"
            return r

        user_box.fill(account["username"])
        pass_box.fill(account["password"])
        page.locator("button[type=submit]").first.click()
        page.wait_for_url("**/", timeout=15000)
        page.wait_for_load_state("networkidle")

        ls_token = read_local_storage(page, LS_ACCESS)
        cookie = next((c for c in context.cookies() if c["name"] == COOKIE_ACCESS), None)
        if not ls_token or not cookie:
            r.status, r.detail = "FAIL", "登录后 localStorage/cookie 未建立认证状态"
            return r
        r.evidence.append("登录后 localStorage 与 bage_access cookie 均已建立（值已脱敏）")

        # 触发一个业务 API（品牌列表），检查鉴权头
        page.goto(f"{FRONTEND_BASE}/reports", wait_until="networkidle")
        page.wait_for_timeout(1500)
        biz = [e for e in events if e["kind"] == "request" and "/api/v1/brands" in e["url"]]
        if not biz:
            r.status, r.detail = "FAIL", "未捕获到品牌列表业务请求"
            return r
        bad = [e for e in biz if not e["has_bearer"] or e["has_x_api_key"] or e["token_in_query"]]
        r.evidence.append(
            f"业务请求 {len(biz)} 个；全部 Bearer={all(e['has_bearer'] for e in biz)}，"
            f"X-API-Key 命中={any(e['has_x_api_key'] for e in biz)}，"
            f"URL token 命中={any(e['token_in_query'] for e in biz)}")
        # 全量 API 请求都不应带 X-API-Key / query token
        all_req = [e for e in events if e["kind"] == "request"]
        leak = [e for e in all_req if e["has_x_api_key"] or e["token_in_query"]]
        if bad or leak:
            r.status, r.detail = "FAIL", "存在非 Bearer 鉴权或 token 泄露到 URL/Header"
            return r
        page_errors = [c for c in console if c["type"] == "pageerror"]
        if page_errors:
            r.status, r.detail = "FAIL", f"页面未处理异常: {page_errors}"
            return r
        r.status, r.detail = "PASS", "登录成功、无默认凭据、业务请求统一 JWT Bearer"
        return r
    except Exception as exc:
        r.status, r.detail = "FAIL", f"异常: {redact(str(exc))[:200]}"
        r.console_errors = console
        try:
            r.evidence.append("screenshot=" + _screenshot(page, "e2e01"))
        except Exception:
            pass
        return r
    finally:
        browser.close()


# ---------------- E2E-02 错误密码 ----------------

def case_02_bad_password(pw) -> CaseResult:
    r = CaseResult("E2E-02", "错误密码登录：失败提示 + 不跳转 + 无敏感泄露")
    account = register_user()
    browser, context = _new_context(pw)
    events, console = [], []
    try:
        page = context.new_page()
        _attach_network_listener(page, events)
        _console_collector(page, console)
        page.goto(f"{FRONTEND_BASE}/login", wait_until="networkidle")
        page.locator("input.input").first.fill(account["username"])
        page.locator("input[type=password]").fill("definitely-wrong-pw-000")
        page.locator("button[type=submit]").first.click()
        page.wait_for_timeout(2500)

        url = page.url
        err = page.locator(".text-red-600")
        err_text = err.inner_text() if err.count() else ""
        login_resp = [e for e in events if e["kind"] == "response" and "/auth/login" in e["url"]]
        statuses = [e["status"] for e in login_resp]
        r.evidence.append(f"login 响应状态={statuses}，停留 URL={url.replace(FRONTEND_BASE, '')}")
        r.evidence.append(f"错误提示={redact(err_text)[:120]}")

        stayed_on_login = "/login" in url
        got_401 = 401 in statuses
        showed_error = bool(err_text)
        no_token = read_local_storage(page, LS_ACCESS) is None
        no_cookie = not any(c["name"] == COOKIE_ACCESS for c in context.cookies())
        leak = [c for c in console if "token" in c["text"].lower() or "secret" in c["text"].lower()]
        page_errors = [c for c in console if c["type"] == "pageerror"]

        if stayed_on_login and got_401 and showed_error and no_token and no_cookie \
                and not leak and not page_errors:
            r.status, r.detail = "PASS", "错误密码被拒、显示提示、未跳转、未建立登录态"
        else:
            r.status = "FAIL"
            r.detail = (f"stayed={stayed_on_login}, got401={got_401}, err={showed_error}, "
                        f"no_token={no_token}, no_cookie={no_cookie}, pageerror={page_errors}")
        return r
    except Exception as exc:
        r.status, r.detail = "FAIL", f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


# ---------------- E2E-03 主动刷新 ----------------

def case_03_proactive_refresh(pw) -> CaseResult:
    r = CaseResult("E2E-03", "JWT 主动刷新：短寿命 token 到期前自动 refresh")
    account = register_user()
    brand = create_brand(account["access_token"])
    me = get_me(account["access_token"])
    # 300s 寿命：能通过 Next middleware 路由守卫（<30s 会被清 cookie 重定向），
    # 但 api.ts 的主动刷新阈值是“剩余 < 5 分钟”，因此应用首次 authedFetch 即判定临期并主动 refresh。
    short = mint_access_token(
        user_id=me["user_id"], role_code="org_admin",
        brand_ids=[brand["id"]], org_id=me.get("org_id"),
        expire_in_seconds=300,
    )
    browser, context = _new_context(pw)
    events, console = [], []
    try:
        inject_auth(context, short, account["refresh_token"])
        page = context.new_page()
        _attach_network_listener(page, events)
        _console_collector(page, console)
        page.goto(f"{FRONTEND_BASE}/reports", wait_until="networkidle")
        page.wait_for_timeout(3000)

        refreshes = _requests_to_api(events, "/auth/refresh")
        refresh_calls = [e for e in refreshes if e["kind"] == "request"]
        r.evidence.append(f"refresh 请求次数={len(refresh_calls)}")
        if len(refresh_calls) != 1:
            r.status, r.detail = "FAIL", f"主动刷新次数异常（期望 1，实际 {len(refresh_calls)}）"
            return r

        new_token = read_local_storage(page, LS_ACCESS)
        if not new_token or new_token == short:
            r.status, r.detail = "FAIL", "刷新后 localStorage 中的 token 未更新"
            return r
        # 刷新后业务请求继续 200
        brands_resp = [e for e in events if e["kind"] == "response" and "/api/v1/brands" in e["url"]]
        ok = any(e["status"] == 200 for e in brands_resp)
        page_errors = [c for c in console if c["type"] == "pageerror"]
        # 无无限/重复刷新：refresh 仅 1 次即满足
        r.evidence.append(f"刷新后品牌接口 200={ok}，token 已轮换（脱敏），pageerror={len(page_errors)}")
        if ok and not page_errors:
            r.status, r.detail = "PASS", "临期 token 触发单次主动刷新，业务请求恢复正常"
        else:
            r.status, r.detail = "FAIL", f"刷新后业务请求异常 ok={ok}"
        return r
    except Exception as exc:
        r.status, r.detail = "FAIL", f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


# ---------------- E2E-04 401 被动刷新 ----------------

def _real_login_then_swap(page, account, access_token, refresh_token):
    """真实表单登录建立完整会话，再仅替换 localStorage 的 access/refresh（cookie 保持有效）。

    只改 localStorage、不动 cookie：后续 page.goto 整页导航仍能凭有效 cookie 通过 Next
    middleware 路由守卫；而应用内 apiFetch 读取 localStorage 中的受控（过期/临期）令牌，
    从而在真实浏览器里驱动 401 被动刷新分支。注意 getCurrentPayload() 对过期 token 返回
    null，SideNav 会隐藏导航链接，因此不能再依赖点击侧边链接，必须用整页 goto 导航。
    """
    page.goto(f"{FRONTEND_BASE}/login", wait_until="networkidle")
    page.locator("input.input").first.fill(account["username"])
    page.locator("input[type=password]").fill(account["password"])
    page.locator("button[type=submit]").first.click()
    page.wait_for_url("**/", timeout=15000)
    page.wait_for_load_state("networkidle")
    page.evaluate(
        """([aKey, aVal, rKey, rVal]) => {
            window.localStorage.setItem(aKey, aVal);
            if (rVal !== null) window.localStorage.setItem(rKey, rVal);
        }""",
        [LS_ACCESS, access_token, LS_REFRESH, refresh_token],
    )


def case_04_passive_refresh(pw) -> CaseResult:
    r = CaseResult("E2E-04", "401 被动刷新：单次重试 + 刷新失败清理登录态")
    account = register_user()
    brand = create_brand(account["access_token"])
    me = get_me(account["access_token"])
    expired = mint_access_token(
        user_id=me["user_id"], role_code="org_admin",
        brand_ids=[brand["id"]], org_id=me.get("org_id"),
        expired_by_seconds=120,
    )
    browser, context = _new_context(pw)
    try:
        # ---------- 4a. 过期 access + 有效 refresh：401 被动刷新、单次重试、成功 ----------
        events, console = [], []
        page = context.new_page()
        _attach_network_listener(page, events)
        _console_collector(page, console)
        _real_login_then_swap(page, account, expired, account["refresh_token"])
        # 整页导航：cookie 仍有效可过 middleware；应用挂载后 useBrands 对“无 brand_id”的
        # /api/v1/brands 发请求（其预检不被 BUG-1 拦截），带过期 localStorage 令牌得到真实 401。
        page.goto(f"{FRONTEND_BASE}/reports", wait_until="networkidle")
        page.wait_for_timeout(3500)

        refresh_req = [e for e in events if e["kind"] == "request" and "/auth/refresh" in e["url"]]
        # 只统计无 brand_id 的 brands 请求，避开 BUG-1 影响的带 brand_id 报告请求
        brand_resps = [e for e in events if e["kind"] == "response"
                       and "/api/v1/brands" in e["url"] and "brand_id=" not in e["url"]]
        statuses = [e["status"] for e in brand_resps]
        r.evidence.append(f"4a refresh 次数={len(refresh_req)}，brands(无 brand_id) 响应序列={statuses}")
        part_a = (len(refresh_req) == 1 and 401 in statuses and 200 in statuses
                  and read_local_storage(page, LS_ACCESS) not in (None, expired))
        if not part_a:
            r.status, r.detail = "FAIL", f"401 被动刷新/单次重试未按预期工作 refresh={len(refresh_req)} seq={statuses}"
            r.console_errors = console
            return r

        # ---------- 4b. 过期 access + 无效 refresh：刷新失败清理登录态并跳回登录页 ----------
        context2 = browser.new_context(base_url=FRONTEND_BASE,
                                       viewport={"width": 1366, "height": 900})
        events2, console2 = [], []
        page2 = context2.new_page()
        _attach_network_listener(page2, events2)
        _console_collector(page2, console2)
        _real_login_then_swap(page2, account, expired, "invalid-refresh-token-not-a-jwt")
        page2.goto(f"{FRONTEND_BASE}/reports", wait_until="networkidle")
        page2.wait_for_timeout(4000)
        cleared = read_local_storage(page2, LS_ACCESS) is None
        on_login = "/login" in page2.url
        refresh_failed = any(e["kind"] == "response" and e["status"] == 401
                             and "/auth/refresh" in e["url"] for e in events2)
        page_errors = [c for c in console2 if c["type"] == "pageerror"]
        r.evidence.append(f"4b refresh 401={refresh_failed}，登录态已清={cleared}，"
                          f"跳回登录页={on_login}，pageerror={len(page_errors)}")
        part_b = cleared and on_login and refresh_failed and not page_errors
        context2.close()

        if part_b:
            r.status, r.detail = "PASS", "401 触发单次被动刷新并重试成功；刷新失败清理登录态并跳登录页"
        else:
            r.status, r.detail = "FAIL", f"刷新失败处理不符预期 cleared={cleared} on_login={on_login} refresh401={refresh_failed}"
        return r
    except Exception as exc:
        r.status, r.detail = "FAIL", f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


# ---------------- E2E-05 并发 singleflight ----------------

def case_05_concurrent_singleflight(pw) -> CaseResult:
    r = CaseResult("E2E-05", "并发 401 共享单次 refresh（singleflight，route 注入可控 401）")
    account = register_user()
    create_brand(account["access_token"])
    browser, context = _new_context(pw)
    events, console = [], []
    try:
        page = context.new_page()
        _attach_network_listener(page, events)
        _console_collector(page, console)
        # 真实登录（有效令牌），保证 brands 与 /auth/refresh 走真实后端；
        # 仅对 growth 页 Promise.all 的 3 个并发端点注入“首次 401、重试 200”，
        # 从而在真实浏览器里稳定制造 3 个同时进入 401 的业务请求，验证模块级
        # refreshPromise 的 singleflight。refresh 本身不被拦截，走真实后端（真实轮换 token）。
        page.goto(f"{FRONTEND_BASE}/login", wait_until="networkidle")
        page.locator("input.input").first.fill(account["username"])
        page.locator("input[type=password]").fill(account["password"])
        page.locator("button[type=submit]").first.click()
        page.wait_for_url("**/", timeout=15000)

        growth_paths = ("/api/v1/growth/runs", "/api/v1/growth/tasks", "/api/v1/growth/report")
        counters = {p: 0 for p in growth_paths}

        def _growth_handler(route):
            url = route.request.url
            if route.request.method == "OPTIONS":
                # 直接满足预检，避免 BUG-1 的 brand_id 预检 401 干扰本用例的 401 刷新验证
                route.fulfill(status=204, headers={
                    "Access-Control-Allow-Origin": FRONTEND_BASE,
                    "Access-Control-Allow-Credentials": "true",
                    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type,Authorization",
                })
                return
            matched = next((p for p in growth_paths if p in url), None)
            if matched:
                counters[matched] += 1
                if counters[matched] == 1:
                    route.fulfill(status=401, content_type="application/json",
                                  headers={"Access-Control-Allow-Origin": FRONTEND_BASE},
                                  body=json.dumps({"detail": "E2E injected expired token"}).encode())
                else:
                    if "/growth/report" in url:
                        payload = {}
                    else:
                        payload = {"items": []}
                    route.fulfill(status=200, content_type="application/json",
                                  headers={"Access-Control-Allow-Origin": FRONTEND_BASE},
                                  body=json.dumps(payload).encode())
                return
            route.continue_()

        page.route("**/api/v1/growth/**", _growth_handler)
        page.goto(f"{FRONTEND_BASE}/growth", wait_until="networkidle")
        page.wait_for_timeout(4500)

        refresh_req = [e for e in events if e["kind"] == "request" and "/auth/refresh" in e["url"]]
        biz_resp = [e for e in events if e["kind"] == "response"
                    and any(p in e["url"] for p in growth_paths)]
        statuses = [e["status"] for e in biz_resp]
        first_401 = sum(1 for p in growth_paths if counters[p] >= 1)
        retried_200 = sum(1 for p in growth_paths if counters[p] >= 2)
        r.evidence.append(f"应用层 refresh 调用次数={len(refresh_req)}（期望 1）")
        r.evidence.append(f"growth 端点首调计数={counters}；响应序列={statuses}")
        r.evidence.append(f"3 端点均收到首次 401={first_401 == 3}，均重试得到 200={retried_200 == 3}")

        if len(refresh_req) != 1:
            r.status, r.detail = "FAIL", f"并发下 refresh 次数={len(refresh_req)}（期望 1，存在竞争）"
            return r
        if not (first_401 == 3 and retried_200 == 3):
            r.status, r.detail = "FAIL", f"3 个并发请求未全部经历 401→200，计数={counters}"
            return r
        page_errors = [c for c in console if c["type"] == "pageerror"]
        if page_errors:
            r.status, r.detail = "FAIL", f"并发刷新期间出现未处理页面异常: {page_errors}"
            return r
        r.status, r.detail = "PASS", ("growth 页 Promise.all 的 3 个并发请求同时 401，仅触发 1 次真实 "
                                     "refresh（singleflight），随后 3 请求各重试一次并成功（route 注入 401）")
        return r
    except Exception as exc:
        r.status, r.detail = "FAIL", f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


# ---------------- E2E-11 无权限导出 ----------------

def case_11_viewer_forbidden(pw) -> CaseResult:
    r = CaseResult("E2E-11", "viewer 无 report.export：后端 403、浏览器不下载错误响应")
    # 单组织自包含流程：注册一个 org_admin、建品牌，再通过既有 RBAC 端点把“本账号”
    # 双层级（UserOrgMember + 默认团队 TeamMember）降级为 viewer，避免跨组织无权管理的问题。
    # 全程只操作测试数据，不修改 RBAC 矩阵或业务代码。
    account = register_user()
    brand = create_brand(account["access_token"])
    me = get_me(account["access_token"])
    try:
        # 三层级（组织 + 默认团队 + 品牌级 UserBrandPermission）一并降为 viewer，
        # 否则创建者残留的品牌级 brand_manager（含 report.export）会使导出仍返回 200。
        downgrade_to_viewer(account["access_token"], me["user_id"], brand_id=brand["id"])
    except Exception as exc:
        r.status, r.detail = "BLOCKED", f"无法通过既有 RBAC 端点准备 viewer 账号: {redact(str(exc))[:160]}"
        return r

    # 降级后重新登录换取反映新角色的 token（旧 token 仍带 org_admin claims）
    code, login_body = http("POST", "/api/v1/auth/login",
                            {"username": account["username"], "password": account["password"]})
    if code != 200 or "access_token" not in login_body:
        r.status, r.detail = "BLOCKED", f"viewer 重新登录失败 status={code}"
        return r
    viewer_token = login_body["access_token"]

    # 复验权限：viewer 直连导出端点应 403（服务端，绕过浏览器 CORS）
    export_path = (f"/api/v1/reports/export?brand_id={brand['id']}"
                   "&report_type=growth&period=weekly&format=csv")
    srv_code, srv_body = http("GET", export_path, token=viewer_token)
    r.evidence.append(f"viewer 服务端直连导出端点 HTTP={srv_code}（期望 403）")
    if srv_code != 403:
        r.status, r.detail = "FAIL", f"viewer 导出期望 403，实际 {srv_code}: {redact(str(srv_body))[:120]}"
        return r

    # 浏览器层面：真实登录 viewer，进入报表页并实际点击导出，确认不下载错误响应、无未处理异常。
    # 注意：viewer 仍可读品牌列表（品牌级 viewer），故导出按钮可点而非禁用；真正的强制点在服务端。
    # 受 BUG-1 影响，带 brand_id 的导出请求预检被拦（net::ERR_FAILED），浏览器收不到真实 403，
    # 页面仅显示通用 "Failed to fetch"；但权威安全证据是上面的服务端直连 403。
    browser, context = _new_context(pw, accept_downloads=True)
    downloads, console = [], []
    try:
        page = context.new_page()
        _console_collector(page, console)
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        page.goto(f"{FRONTEND_BASE}/login", wait_until="networkidle")
        page.locator("input.input").first.fill(account["username"])
        page.locator("input[type=password]").fill(account["password"])
        page.locator("button[type=submit]").first.click()
        page.wait_for_url("**/", timeout=15000)
        page.goto(f"{FRONTEND_BASE}/reports", wait_until="networkidle")
        page.wait_for_timeout(2500)

        btn = page.get_by_role("button", name=re_compile_export())
        btn_enabled = btn.count() >= 1 and btn.first.is_enabled()
        r.evidence.append(f"viewer 报表页 csv 导出按钮可点={btn_enabled}（viewer 可读品牌，强制点在服务端）")
        if btn_enabled:
            btn.first.click()
            page.wait_for_timeout(3000)

        alert = page.locator('[role="alert"]')
        alert_text = alert.first.inner_text() if alert.count() else ""
        r.evidence.append(f"点击导出后错误提示={redact(alert_text)[:100]!r}")
        r.evidence.append(f"下载事件数={len(downloads)}（期望 0，错误响应不得被当成文件）")
        page_errors = [c for c in console if c["type"] == "pageerror"]
        r.evidence.append(f"未处理页面异常数={len(page_errors)}")
        # 判定：服务端权威 403 + 浏览器零下载 + 有错误提示 + 无未处理异常
        if srv_code == 403 and not downloads and bool(alert_text) and not page_errors:
            r.status = "PASS"
            r.detail = ("viewer 导出被后端 403 权威拒绝（服务端直连确证）；浏览器零下载、显示错误提示、"
                        "无未处理异常（浏览器侧因 BUG-1 预检拦截只收到通用 Failed to fetch，未见 403 文案）")
        else:
            r.status, r.detail = "FAIL", (
                f"srv={srv_code} downloads={len(downloads)} "
                f"alert={bool(alert_text)} pageerrors={len(page_errors)}")
        return r
    except Exception as exc:
        r.status, r.detail = "FAIL", f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


def re_compile_export():
    import re
    return re.compile(r"导出\s*csv")


# ---------------- E2E-12 ObjectURL 生命周期 ----------------

def case_12_object_url_lifecycle(pw) -> CaseResult:
    r = CaseResult("E2E-12", "ObjectURL 生命周期：create/revoke 配对、临时 <a> 移除（route-mock 下载）")
    account = register_user()
    brand = create_brand(account["access_token"])
    browser, context = _new_context(pw, accept_downloads=True)
    try:
        page = context.new_page()
        # 在任何应用脚本前插桩 URL.createObjectURL / revokeObjectURL（IIFE 确保立即执行）
        page.add_init_script(
            """(() => {
                window.__e2eUrl = {created: [], revoked: [], anchorAppended: 0, anchorRemoved: 0};
                const origCreate = URL.createObjectURL.bind(URL);
                const origRevoke = URL.revokeObjectURL.bind(URL);
                URL.createObjectURL = function(blob) {
                    const u = origCreate(blob);
                    window.__e2eUrl.created.push(u);
                    return u;
                };
                URL.revokeObjectURL = function(u) {
                    window.__e2eUrl.revoked.push(u);
                    return origRevoke(u);
                };
                const origAppend = Node.prototype.appendChild;
                Node.prototype.appendChild = function(node) {
                    if (node && node.tagName === 'A' && node.download) {
                        window.__e2eUrl.anchorAppended += 1;
                        new MutationObserver((muts, obs) => {
                            for (const m of muts) {
                                for (const removed of m.removedNodes) {
                                    if (removed === node) {
                                        window.__e2eUrl.anchorRemoved += 1;
                                        obs.disconnect();
                                    }
                                }
                            }
                        }).observe(document.body || document.documentElement, {childList: true, subtree: true});
                    }
                    return origAppend.call(this, node);
                };
            })();"""
        )
        # 真实登录（下载用 route-mock 满足，不依赖后端预检）
        page.goto(f"{FRONTEND_BASE}/login", wait_until="networkidle")
        page.locator("input.input").first.fill(account["username"])
        page.locator("input[type=password]").fill(account["password"])
        page.locator("button[type=submit]").first.click()
        page.wait_for_url("**/", timeout=15000)
        page.goto(f"{FRONTEND_BASE}/reports", wait_until="networkidle")
        page.wait_for_timeout(1500)

        def _export_handler(route):
            if "/reports/export" in route.request.url:
                route.fulfill(
                    status=200,
                    content_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="report.md"'},
                    body=b"# E2E-12 mock report\nObjectURL lifecycle probe.\n",
                )
            else:
                route.continue_()
        page.route("**/api/v1/reports/export**", _export_handler)

        # 连续导出 markdown + json 两次（json 复用同一 mock 响应，文件名由前端按格式回退）
        with page.expect_download() as di1:
            page.get_by_role("button", name="导出 markdown").click()
        d1 = di1.value
        d1_path = DOWNLOAD_DIR / f"e2e12_a_{d1.suggested_filename}"
        d1.save_as(str(d1_path))

        page.wait_for_timeout(800)
        with page.expect_download() as di2:
            page.get_by_role("button", name="导出 json").click()
        d2 = di2.value
        d2_path = DOWNLOAD_DIR / f"e2e12_b_{d2.suggested_filename}"
        d2.save_as(str(d2_path))
        page.wait_for_timeout(1200)

        stats = page.evaluate("() => window.__e2eUrl")
        created, revoked = stats["created"], stats["revoked"]
        r.evidence.append(f"createObjectURL 次数={len(created)}，revokeObjectURL 次数={len(revoked)}")
        r.evidence.append(f"临时 <a> append={stats['anchorAppended']} remove={stats['anchorRemoved']}")
        r.evidence.append(f"下载文件存在={d1_path.exists() and d1_path.stat().st_size > 0}/"
                          f"{d2_path.exists() and d2_path.stat().st_size > 0}")
        paired = len(created) == len(revoked) and len(created) >= 2
        all_revoked = all(u in revoked for u in created)
        anchors_ok = stats["anchorAppended"] == stats["anchorRemoved"] and stats["anchorAppended"] >= 2
        if paired and all_revoked and anchors_ok:
            r.status, r.detail = "PASS", "每次下载 create/revoke 一一配对，临时锚点元素均被移除，无累积泄漏（route-mock）"
        else:
            r.status, r.detail = "FAIL", (f"配对={paired} 全释放={all_revoked} 锚点清理={anchors_ok}，"
                                          f"stats={stats}")
        return r
    except Exception as exc:
        r.status, r.detail = "FAIL", f"异常: {redact(str(exc))[:200]}"
        try:
            r.evidence.append("screenshot=" + _screenshot(page, "e2e12"))
        except Exception:
            pass
        return r
    finally:
        browser.close()


def run_all() -> list[CaseResult]:
    results = []
    with sync_playwright() as pw:
        for fn in (case_01_login_ok, case_02_bad_password, case_03_proactive_refresh,
                   case_04_passive_refresh, case_05_concurrent_singleflight,
                   case_11_viewer_forbidden, case_12_object_url_lifecycle):
            print(f"-> running {fn.__name__} ...", flush=True)
            try:
                res = fn(pw)
            except Exception as exc:  # 用例自身兜底，保证套件不中断
                res = CaseResult(fn.__name__, "UNEXPECTED", "FAIL", redact(str(exc))[:200])
            print(f"   {res.id} {res.status}: {res.detail}", flush=True)
            results.append(res)
    return results


if __name__ == "__main__":
    rows = run_all()
    out = ARTIFACTS_DIR / "auth_results.json"
    out.write_text(json.dumps([r.to_dict() for r in rows], ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\nresults -> {out}")

