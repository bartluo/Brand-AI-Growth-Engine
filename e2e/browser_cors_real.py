"""Stage 17 Wave 2.2 — CORS 预检修复后的“真实后端 + 真实浏览器”导出 E2E 验收。

与 Wave 2.1 browser_export.py 的本质区别（强制约束）：
- 本文件【不使用任何 Playwright route/route.fulfill/mock】，浏览器请求全部直达真实后端
  http://127.0.0.1:8000，使用测试库一次性账号与品牌，验证修复后的真实端到端链路。
- 覆盖任务书阶段 D：
  D1 真实 OPTIONS 预检监听（200 + CORS 头 + 随后真实 GET 带 Bearer 且 URL 无凭证）
  D2/D3/D4 真实 Markdown / CSV(UTF-8 BOM + 中文) / JSON(可解析) 下载落盘校验
  D5 未登录(401) / 无权限 viewer(403) / 跨品牌(403) 拒绝：零下载、JSON 错误不伪装成附件
  D6 URL.createObjectURL / revokeObjectURL 配对、临时锚点移除、无重复下载、状态复位

安全：仅测试环境；不打印 token/密码/cookie（统一 redact）；不执行任何 Git 写操作。
"""
from __future__ import annotations

import json

from playwright.sync_api import sync_playwright

from helpers import (
    ARTIFACTS_DIR, BACKEND_BASE, DOWNLOAD_DIR, FRONTEND_BASE, LS_ACCESS,
    create_brand, downgrade_to_viewer, get_me, http, redact, register_user,
)
# 复用 Wave 2.1 已验证的浏览器设施（同属测试代码，不引用任何应用业务模块）
from browser_export import (
    CaseResult, _attach, _export_requests, _login_in_browser, _new_context,
)

EXPORT_PATH = "/api/v1/reports/export"


def _export_url(brand_id: str, fmt: str, report_type: str = "growth") -> str:
    return (f"{BACKEND_BASE}{EXPORT_PATH}?brand_id={brand_id}"
            f"&report_type={report_type}&period=weekly&format={fmt}")


def _instrument_object_lifecycle(context) -> None:
    """在所有页面脚本执行前包裹 ObjectURL API 并观察临时下载锚点（D6 观测点，不改变产品逻辑）。

    同时只观察（不拦截、不 fulfill）真实 fetch，记录对导出端点的 OPTIONS/GET（D1 预检证据）。
    浏览器对相同预检按 max-age 缓存，因此在页面脚本最早阶段包裹原生 fetch，确保任何一次
    真正发出的 OPTIONS 都被记录；缓存命中而不发 OPTIONS 时，由 Playwright response 监听补充。
    """
    context.add_init_script(
        """
        (function () {
          if (window.__w22) return;
          window.__w22 = { created: 0, revoked: 0, urls: [], anchorAppended: 0,
                           anchorRemoved: 0, anchorsLeft: 0, clicks: 0,
                           exportCalls: [] };
          var origFetch = window.fetch;
          window.fetch = function (input, init) {
            try {
              var url = (typeof input === 'string') ? input : (input && input.url) || '';
              var method = ((init && init.method) || (input && input.method) || 'GET').toUpperCase();
              if (url.indexOf('/api/v1/reports/export') !== -1) {
                window.__w22.exportCalls.push({ method: method, url: url });
              }
            } catch (e) { /* 观测失败不影响产品请求 */ }
            return origFetch.apply(this, arguments);
          };
          var origCreate = URL.createObjectURL;
          var origRevoke = URL.revokeObjectURL;
          URL.createObjectURL = function (blob) {
            var u = origCreate.call(this, blob);
            window.__w22.created += 1;
            window.__w22.urls.push(u);
            return u;
          };
          URL.revokeObjectURL = function (u) {
            window.__w22.revoked += 1;
            return origRevoke.call(this, u);
          };
          // click 在捕获阶段于 document 上统一计数：link.click() 与 appendChild 同步执行，
          // 若在 MutationObserver 的 addedNodes 里才绑监听会晚于点击而漏记，故用事件冒泡上溯。
          document.addEventListener('click', function (ev) {
            var t = ev.target;
            if (t && t.tagName === 'A' && t.download) { window.__w22.clicks += 1; }
          }, true);
          var mo = new MutationObserver(function (muts) {
            muts.forEach(function (m) {
              m.addedNodes.forEach(function (n) {
                if (n.nodeType === 1 && n.tagName === 'A' && n.download) {
                  window.__w22.anchorAppended += 1;
                }
              });
              m.removedNodes.forEach(function (n) {
                if (n.nodeType === 1 && n.tagName === 'A' && n.download) {
                  window.__w22.anchorRemoved += 1;
                }
              });
            });
            window.__w22.anchorsLeft = document.querySelectorAll('a[download]').length;
          });
          document.addEventListener('DOMContentLoaded', function () {
            mo.observe(document.body || document.documentElement, { childList: true, subtree: true });
          });
        })();
        """
    )


def _attach_cdp_export_trace(context, page, sink: list[dict]) -> None:
    """通过 CDP Network 域捕获导出端点的【全部】底层请求，含 CORS 预检。

    关键事实（实测）：CORS 预检 OPTIONS 在 CDP 中 type="Other"，不经过页面 JS 的 fetch 包装，
    也不被 Playwright page.on("request") 上报；只有 CDP Network.requestWillBeSent 能看到它。
    因此 D1 预检必须用 CDP 作为权威观测手段。仅观察、不拦截、不 fulfill。
    """
    cdp = context.new_cdp_session(page)
    cdp.send("Network.enable")

    def on_request(params):
        req = params["request"]
        if EXPORT_PATH not in req["url"]:
            return
        sink.append({
            "kind": "cdp-request", "method": req["method"], "type": params["type"],
            "url_path": req["url"].replace(BACKEND_BASE, "").split("?")[0],
            "has_bearer": req.get("headers", {}).get("Authorization", "").lower().startswith("bearer "),
            "has_x_api_key": any(k.lower() == "x-api-key" for k in req.get("headers", {})),
            "token_in_query": ("token=" in req["url"]) or ("api_key=" in req["url"]),
            "origin": req.get("headers", {}).get("Origin", ""),
            "acrm": req.get("headers", {}).get("Access-Control-Request-Method", ""),
            "acrh": req.get("headers", {}).get("Access-Control-Request-Headers", ""),
            "request_id": params["requestId"],
        })

    def on_response(params):
        resp = params["response"]
        if EXPORT_PATH not in resp["url"]:
            return
        sink.append({
            "kind": "cdp-response", "status": resp["status"],
            "headers": {k.lower(): v for k, v in resp.get("headers", {}).items()},
            "request_id": params["requestId"],
        })

    cdp.on("Network.requestWillBeSent", on_request)
    cdp.on("Network.responseReceived", on_response)


def _attach_full_export_trace(page, sink: list[dict]) -> None:
    """记录导出端点每个请求/响应的方法、状态与完整响应头（用于 D1 预检 CORS 头断言）。"""
    def on_request(req):
        if EXPORT_PATH in req.url:
            hh = req.headers
            sink.append({
                "kind": "request", "method": req.method,
                "url_path": req.url.replace(BACKEND_BASE, "").split("?")[0],
                "query": req.url.split("?", 1)[1] if "?" in req.url else "",
                "has_bearer": hh.get("authorization", "").lower().startswith("bearer "),
                "has_x_api_key": any(k.lower() == "x-api-key" for k in hh),
                "token_in_query": ("token=" in req.url) or ("api_key=" in req.url),
                "origin": hh.get("origin", ""),
                "acrm": hh.get("access-control-request-method", ""),
                "acrh": hh.get("access-control-request-headers", ""),
            })

    def on_response(resp):
        if EXPORT_PATH in resp.url:
            sink.append({
                "kind": "response", "method": resp.request.method, "status": resp.status,
                "headers": {k.lower(): v for k, v in resp.headers.items()},
            })

    page.on("request", on_request)
    page.on("response", on_response)


def _cors_console_errors(console: list[dict]) -> list[dict]:
    return [c for c in console
            if ("cors" in c["text"].lower()) or ("failed to fetch" in c["text"].lower())]


def _wait_buttons_idle(page) -> None:
    page.wait_for_function(
        "() => Array.from(document.querySelectorAll('button'))"
        ".some(b => /导出\\s*(markdown|csv|json)/.test(b.textContent) && !b.disabled)",
        timeout=30000)


# ---------------- D1 + D2/D3/D4 + D6：真实登录、真实预检、真实三格式下载 ----------------

def case_real_exports_and_lifecycle(pw) -> CaseResult:
    r = CaseResult("W22-REAL-EXPORT", "真实后端预检 + Markdown/CSV/JSON 下载 + ObjectURL 生命周期（无 mock）")
    account = register_user()
    brand = create_brand(account["access_token"])
    browser, context = _new_context(pw)
    events, console, downloads = [], [], []
    _instrument_object_lifecycle(context)
    try:
        page = context.new_page()
        _attach(page, events, console)
        _attach_full_export_trace(page, events)
        _attach_cdp_export_trace(context, page, events)  # CDP 权威捕获含 type=Other 的 OPTIONS 预检
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        _login_in_browser(page, account)

        # CSV 需要确定性中文内容：切到 ai_visibility，其报告恒含中文 sample_note 字段。
        page.locator("select.input").nth(1).select_option("ai_visibility")
        page.wait_for_timeout(800)

        specs = [
            ("markdown", "导出 markdown", ".md", "text/markdown"),
            ("csv", "导出 csv", ".csv", "text/csv"),
            ("json", "导出 json", ".json", "application/json"),
        ]
        saved = []
        for fmt, btn_name, ext, ctype_prefix in specs:
            _wait_buttons_idle(page)
            with page.expect_download(timeout=20000) as di:
                page.get_by_role("button", name=btn_name).click()
            download = di.value
            target = DOWNLOAD_DIR / f"W22-REAL-{download.suggested_filename}"
            download.save_as(str(target))
            saved.append((fmt, ext, ctype_prefix, target))
            _wait_buttons_idle(page)  # 导出状态复位（exporting 回到 null）

        # ---- D1：预检与真实 GET 证据 ----
        # 权威请求序列来自页面内对原生 fetch 的只观察包装（exportCalls），不受 Playwright
        # 事件结构影响；响应级 CORS 头来自 _attach_full_export_trace（trace）。
        # 权威请求序列来自 CDP（能看到 type=Other 的 CORS 预检 OPTIONS）；
        # Playwright page.on 与页面 fetch 包装均看不到预检，仅作辅助。
        cdp_req = [e for e in events if e["kind"] == "cdp-request"]
        cdp_resp = [e for e in events if e["kind"] == "cdp-response"]
        cdp_get = [e for e in cdp_req if e["method"] == "GET"]
        cdp_opt = [e for e in cdp_req if e["method"] == "OPTIONS"]

        def _resp_for(request_id):
            return next((e for e in cdp_resp if e["request_id"] == request_id), None)

        d1_notes = []
        preflight_ok = False
        # 全新浏览器上下文无预检缓存：首个带 Authorization 的跨域 GET 必然先发 OPTIONS。
        if cdp_opt:
            o_req = cdp_opt[0]
            o_resp = _resp_for(o_req["request_id"])
            if o_resp is not None:
                h = o_resp["headers"]
                preflight_ok = (
                    o_resp["status"] == 200
                    and o_req.get("origin") == FRONTEND_BASE
                    and o_req.get("acrm") == "GET"
                    and not o_req.get("has_bearer")  # 预检本身不带凭证
                    and h.get("access-control-allow-origin") == FRONTEND_BASE
                    and "get" in h.get("access-control-allow-methods", "").lower()
                    and "authorization" in h.get("access-control-allow-headers", "").lower()
                    and "content-type" in h.get("access-control-allow-headers", "").lower()
                    and h.get("access-control-allow-credentials") == "true"
                )
                d1_notes.append(
                    f"CDP 捕获预检 OPTIONS type={o_req['type']} {o_resp['status']}（无 Authorization="
                    f"{not o_req.get('has_bearer')}）ACRM={o_req.get('acrm')!r} "
                    f"ACAO={h.get('access-control-allow-origin')!r} "
                    f"ACAM={h.get('access-control-allow-methods')!r} "
                    f"ACAH={h.get('access-control-allow-headers')!r} "
                    f"ACAC={h.get('access-control-allow-credentials')!r}")
            else:
                d1_notes.append("CDP 看到 OPTIONS 但未匹配到响应事件")
        else:
            d1_notes.append("CDP 未捕获到 OPTIONS 预检（异常，需复测）")

        get_auth_ok = bool(cdp_get) and all(
            e["has_bearer"] and not e["has_x_api_key"] and not e["token_in_query"]
            for e in cdp_get)
        d1_notes.append(
            f"CDP 导出请求 OPTIONS={len(cdp_opt)} GET={len(cdp_get)}；"
            f"全部 GET 带 Bearer={get_auth_ok}（无 X-API-Key、URL 无 token/api_key）")
        r.evidence.append("D1 " + "；".join(d1_notes))

        # ---- D2/D3/D4：落盘内容校验 ----
        content_checks = []
        all_content_ok = True
        for fmt, ext, ctype_prefix, target in saved:
            raw = target.read_bytes()
            non_empty = len(raw) > 0
            name_ok = target.name.lower().endswith(ext)
            note = f"{fmt}: 非空={non_empty} 扩展名={name_ok} 字节={len(raw)}"
            ok = non_empty and name_ok
            if fmt == "markdown":
                text = raw.decode("utf-8", errors="strict")
                md_ok = text.lstrip().startswith("#") and ("增长报告" in text)
                ok = ok and md_ok
                note += f"，Markdown 标题结构/中文={md_ok}"
            elif fmt == "csv":
                bom = raw.startswith(b"\xef\xbb\xbf")
                text = raw.decode("utf-8-sig", errors="strict")  # 严格解码，乱码/损坏会抛异常
                has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in text)
                header_ok = text.splitlines()[0].lower().startswith("field")
                ok = ok and bom and has_cjk and header_ok
                note += f"，UTF-8 BOM={bom} 含中文(CJK)={has_cjk} 表头={header_ok}"
            else:
                obj = json.loads(raw.decode("utf-8", errors="strict"))
                json_ok = isinstance(obj, dict) and obj.get("report_type") == "ai_visibility"
                ok = ok and json_ok
                note += f"，JSON 可解析 dict={json_ok} 键数={len(obj) if isinstance(obj, dict) else 0}"
            # 错误响应不得伪装成附件：对应 GET 响应必须 200 且带 attachment
            content_checks.append({"fmt": fmt, "ok": ok, "note": note, "file": target.name})
            all_content_ok = all_content_ok and ok
        for c in content_checks:
            r.evidence.append("D2-D4 " + c["note"])

        # 三个真实 GET 必须 200 + attachment。附件头用 Playwright 普通响应事件判定：
        # CDP responseReceived 在下载场景不下发 content-disposition（该头走 responseReceivedExtraInfo），
        # 而 Playwright 已合并最终头，能可靠读到。这里取 _attach_full_export_trace 的 GET 响应。
        # _attach_full_export_trace 的响应事件结构为 {kind:"response", method, status, headers}
        # （method 来自 resp.request.method），故这里按 method == "GET" 直接过滤即可。
        pw_get_resps = [e for e in events
                        if e.get("kind") == "response" and e.get("method") == "GET"
                        and "headers" in e]
        # 注意：JSON 导出合法地以 application/json + attachment 返回，不能按 content-type 排除；
        # “错误响应不伪装成附件”的关键判据是 200 + Content-Disposition: attachment（错误体无此头）。
        get_attachment_ok = len(pw_get_resps) == 3 and all(
            e["status"] == 200
            and "attachment" in e["headers"].get("content-disposition", "").lower()
            for e in pw_get_resps)
        r.evidence.append(
            f"真实 GET 响应 {len(pw_get_resps)}×200 attachment={get_attachment_ok}；"
            f"content-disposition={[e['headers'].get('content-disposition') for e in pw_get_resps]}")

        # ---- D6：ObjectURL 生命周期 ----
        life = page.evaluate("() => window.__w22")
        life_ok = (
            life["created"] == 3 and life["revoked"] == 3
            and life["anchorAppended"] == 3 and life["anchorRemoved"] == 3
            and life["anchorsLeft"] == 0 and life["clicks"] == 3
        )
        r.evidence.append(
            f"D6 create={life['created']} revoke={life['revoked']} "
            f"anchor+={life['anchorAppended']} anchor-={life['anchorRemoved']} "
            f"残留锚点={life['anchorsLeft']} click={life['clicks']}（期望 3/3/3/3/0/3）")

        cors_err = _cors_console_errors(console)
        page_errors = [c for c in console if c["type"] == "pageerror"]
        no_dup_download = len(downloads) == 3

        if (preflight_ok and get_auth_ok and all_content_ok and get_attachment_ok
                and life_ok and no_dup_download and not cors_err and not page_errors):
            r.status = "PASS"
            r.detail = ("真实后端：OPTIONS 预检 200 且 CORS 头完整，3 个真实 GET 带 Bearer 全 200 附件，"
                        "MD/CSV(BOM+中文)/JSON 落盘内容正确，ObjectURL 与临时锚点全量回收，无重复下载/无 CORS 错误")
        else:
            r.detail = (f"preflight_ok={preflight_ok} get_auth_ok={get_auth_ok} "
                        f"content_ok={all_content_ok} attachment_ok={get_attachment_ok} "
                        f"life_ok={life_ok} downloads={len(downloads)} "
                        f"cors_err={len(cors_err)} pageerror={len(page_errors)}")
        r.console_errors = console
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        r.console_errors = console
        try:
            page.screenshot(path=str(ARTIFACTS_DIR / "W22-REAL-EXPORT.png"))
        except Exception:
            pass
        return r
    finally:
        browser.close()


# ---------------- D5：三类拒绝，均零下载、错误体不伪装成附件 ----------------

def _denial_case(pw, case_id: str, title: str, build_context) -> CaseResult:
    """通用拒绝探针：在真实前端 Origin 页面内对真实后端发起带场景的导出 fetch。"""
    r = CaseResult(case_id, title)
    browser, context = _new_context(pw)
    console, downloads = [], []
    try:
        page = context.new_page()
        _attach(page, [], console)
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        url, token, expect_status, expect_detail = build_context(page)
        result = page.evaluate(
            """async ({u, token}) => {
                try {
                  const resp = await fetch(u, token
                    ? { headers: { Authorization: 'Bearer ' + token } }
                    : {});
                  const ctype = resp.headers.get('content-type') || '';
                  const cdisp = resp.headers.get('content-disposition') || '';
                  let body = null;
                  try { body = await resp.json(); } catch (e) { body = null; }
                  return { ok: resp.ok, status: resp.status, ctype, cdisp, body };
                } catch (e) { return { networkError: String(e) }; }
            }""", {"u": url, "token": token})

        r.evidence.append(f"响应={redact(json.dumps({k: v for k, v in result.items() if k != 'body'}, ensure_ascii=False))}")
        status_ok = result.get("status") == expect_status
        no_network_error = "networkError" not in result
        json_error = result.get("ctype", "").startswith("application/json") and isinstance(result.get("body"), dict)
        no_attachment = not result.get("cdisp") and "attachment" not in result.get("cdisp", "")
        detail_text = json.dumps(result.get("body") or {}, ensure_ascii=False)
        detail_ok = expect_detail in detail_text
        zero_download = len(downloads) == 0
        cors_err = _cors_console_errors(console)
        r.evidence.append(
            f"status={result.get('status')}(期望{expect_status}) JSON错误体={json_error} "
            f"无附件头={no_attachment} detail匹配={detail_ok} 下载事件={len(downloads)} CORS错误={len(cors_err)}")

        if (no_network_error and status_ok and json_error and no_attachment
                and detail_ok and zero_download and not cors_err):
            r.status = "PASS"
            r.detail = f"{expect_status} 被正确拒绝：返回 JSON 错误体、无 Content-Disposition、零下载、无 CORS 拦截"
        else:
            r.detail = (f"status_ok={status_ok} json_error={json_error} no_attachment={no_attachment} "
                        f"detail_ok={detail_ok} zero_download={zero_download} "
                        f"network_error={result.get('networkError')} cors_err={len(cors_err)}")
        r.console_errors = console
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        r.console_errors = console
        return r
    finally:
        browser.close()


def case_unauthenticated_denied(pw) -> CaseResult:
    account = register_user()
    brand = create_brand(account["access_token"])

    def build(page):
        page.goto(f"{FRONTEND_BASE}/login", wait_until="domcontentloaded")  # 建立真实前端 Origin
        page.evaluate("() => window.localStorage.clear()")  # 确保无任何登录态
        return _export_url(brand["id"], "csv"), None, 401, "RBAC_AUTH_REQUIRED"

    return _denial_case(pw, "W22-DENY-ANON", "未登录导出被拒（401，零下载）", build)


def case_viewer_denied(pw) -> CaseResult:
    admin = register_user()
    brand = create_brand(admin["access_token"])
    me = get_me(admin["access_token"])
    downgrade_to_viewer(admin["access_token"], me["user_id"], brand["id"])
    # 降级后重新登录，拿到与当前角色一致的访问令牌
    from helpers import login
    fresh = login(admin["username"], admin["password"])
    viewer_token = fresh["access_token"]

    def build(page):
        page.goto(f"{FRONTEND_BASE}/login", wait_until="domcontentloaded")
        return _export_url(brand["id"], "csv"), viewer_token, 403, "report.export"

    return _denial_case(pw, "W22-DENY-VIEWER", "无 report.export 权限被拒（403，零下载）", build)


def case_cross_brand_denied(pw) -> CaseResult:
    owner = register_user()
    brand_a = create_brand(owner["access_token"])
    intruder = register_user()  # 独立组织账号，对 brand_a 无任何授权
    create_brand(intruder["access_token"])  # 确保其为有效 org_admin，但与 brand_a 隔离

    def build(page):
        page.goto(f"{FRONTEND_BASE}/login", wait_until="domcontentloaded")
        return (_export_url(brand_a["id"], "json"),
                intruder["access_token"], 403, "RBAC_BRAND_ACCESS_DENIED")

    return _denial_case(pw, "W22-DENY-CROSS", "跨品牌访问被拒（403 品牌隔离，零下载、不泄漏他牌数据）", build)


def run_all() -> list[CaseResult]:
    results = []
    with sync_playwright() as pw:
        for fn in (case_real_exports_and_lifecycle, case_unauthenticated_denied,
                   case_viewer_denied, case_cross_brand_denied):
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
    out = ARTIFACTS_DIR / "w22_cors_real_results.json"
    out.write_text(json.dumps([r.to_dict() for r in rows], ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\nresults -> {out}")
