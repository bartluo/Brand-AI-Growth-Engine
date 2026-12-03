"""Stage 17 Wave 2.3 — F-2 Content-Disposition 跨域暴露的真实浏览器验收。

硬约束（与 Wave 2.2 一致）：
- 真实 Next.js 前端 + 真实 FastAPI 后端 + 真实 PostgreSQL + 真实 JWT + 真实跨域网络。
- 禁止 route.fulfill / 任何后端 mock / 手动伪造业务响应头 / 关闭浏览器安全 / 绕过认证。

覆盖任务书 E2E-1..E2E-5：
- E2E-1：真实导出响应的浏览器 JS 可读 Content-Disposition，且与 Playwright 网络层捕获一致。
- E2E-2：filename*（RFC 5987，含中文）可读性与解码 —— 独立隔离的【真实本地 HTTP 服务】，
  明确标注为“机制辅助验证（AUX）”，不冒充真实导出接口（真实导出当前只发 ASCII filename）。
- E2E-3：markdown / csv / json 三格式真实下载、文件名解析、内容非空、ObjectURL 释放、
  重复点击不产生重复请求。
- E2E-4：匿名 401 / viewer 403 / 跨租户 403 / 授权用户 200，全部核对真实后端 HTTP 响应。
- E2E-5：合法来源可读、非法来源被浏览器拦截、全程绝不出现 Access-Control-Allow-Origin: *。

辅助 HTTP 服务（E2E-2 与 E2E-5 非法来源宿主页面）使用 Python 标准库 http.server 在真实端口
监听，浏览器发起真实跨域请求；它不是对业务后端的 mock，业务导出始终直达真实 FastAPI。
"""
from __future__ import annotations

import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

from helpers import (
    ARTIFACTS_DIR, DOWNLOAD_DIR, FRONTEND_BASE, BACKEND_BASE,
    create_brand, downgrade_to_viewer, get_me, http, redact, register_user,
)
# 复用 Wave 2.1/2.2 已验证的真实浏览器设施（同属测试代码，不引用应用业务模块）
from browser_export import (
    CaseResult, _attach, _login_in_browser, _new_context,
)
from browser_cors_real import (
    EXPORT_PATH, _export_url, _instrument_object_lifecycle, _wait_buttons_idle,
)

PASSWORD_REF = "E2E_TEST_PASSWORD（见 helpers.TEST_PASSWORD，进程内使用，不落盘）"
LEGAL_ORIGIN = FRONTEND_BASE.rstrip("/")
EXPECTED_FILENAME = {"markdown": "report.md", "csv": "report.csv", "json": "report.json"}
EXPECTED_CTYPE_PREFIX = {
    "markdown": "text/markdown",
    "csv": "text/csv",
    "json": "application/json",
}

# E2E-2 辅助场景：含 filename* 的 UTF-8 中文文件名（与后端测试 w23_16 同一形态）
AUX_UTF8_DISPOSITION = (
    'attachment; filename="report-fallback.md"; '
    "filename*=UTF-8''report-%E4%B8%AD%E6%96%87.md"
)
AUX_UTF8_DECODED = "report-中文.md"


# --------------------------------------------------------------------------- #
# 隔离的真实本地 HTTP 服务：(a) filename* 辅助端点 (b) 非法 Origin 宿主页面
# --------------------------------------------------------------------------- #
class _AuxHandler(BaseHTTPRequestHandler):
    allowed_origin = LEGAL_ORIGIN

    def log_message(self, *args):
        return

    def _preflight(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", self.allowed_origin)
        self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "authorization,content-type")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    def do_OPTIONS(self):
        self._preflight()

    def do_GET(self):
        if self.path.startswith("/aux/utf8-export"):
            body = "# aux utf8 export\n".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Disposition", AUX_UTF8_DISPOSITION)
            self.send_header("Access-Control-Allow-Origin", self.allowed_origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Access-Control-Expose-Headers", "Content-Disposition")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/evil-page"):
            html = ("<!doctype html><html><head><meta charset='utf-8'></head>"
                    "<body><h1>evil-origin-page</h1></body></html>").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return
        self.send_response(404)
        self.end_headers()


class AuxServer:
    def __init__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _AuxHandler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"


# --------------------------------------------------------------------------- #
# 与 frontend/src/lib/api.ts parseContentDisposition 等价的纯 Python 实现（测试侧）
# --------------------------------------------------------------------------- #
def parse_content_disposition(disposition: str | None, fallback: str) -> str:
    if not disposition:
        return fallback
    star = re.search(r"filename\*\s*=\s*([^;]+)", disposition, re.IGNORECASE)
    if star:
        raw = star.group(1).strip().strip("\"'")
        idx = raw.find("'")
        value = raw[raw.find("'", idx + 1) + 1:] if idx >= 0 else raw
        try:
            decoded = urllib.parse.unquote(value)
            base = re.split(r"[\\/]", decoded.strip().strip("\"'"))[-1]
            cleaned = "".join(ch for ch in base if ord(ch) >= 32).strip()
            if cleaned:
                return cleaned
        except Exception:
            pass
    plain = re.search(r"filename\s*=\s*([^;]+)", disposition, re.IGNORECASE)
    if plain:
        safe = re.split(r"[\\/]", plain.group(1).strip().strip("\"'"))[-1]
        safe = "".join(ch for ch in safe if ord(ch) >= 32).strip()
        if safe:
            return safe
    return fallback


def _trace_export_responses(page, sink: list[dict]):
    """只观察真实导出 GET/OPTIONS 的状态与完整响应头（不拦截、不 fulfill）。"""
    def on_response(resp):
        if EXPORT_PATH in resp.url:
            sink.append({
                "method": resp.request.method,
                "status": resp.status,
                "url_query": resp.url.split("?", 1)[1] if "?" in resp.url else "",
                "headers": {k.lower(): v for k, v in resp.headers.items()},
            })
    page.on("response", on_response)


# --------------------------------------------------------------------------- #
# E2E-1：真实响应头读取（浏览器 JS 与网络层一致）
# --------------------------------------------------------------------------- #
def case_e2e1_js_read_real_header(pw) -> CaseResult:
    r = CaseResult("W23-E2E1", "真实导出 Content-Disposition 浏览器 JS 可读且与网络层一致（无 mock）")
    account = register_user()
    brand = create_brand(account["access_token"])
    browser, context = _new_context(pw)
    trace, console = [], []
    try:
        page = context.new_page()
        _attach(page, [], console)
        _trace_export_responses(page, trace)
        _login_in_browser(page, account)

        url = _export_url(brand["id"], "markdown")
        # 关键 CORS 规范事实：Access-Control-Allow-Origin / Allow-Credentials /
        # Expose-Headers 属于浏览器内部消费的 CORS 控制响应头，Fetch 规范不把它们暴露给
        # 页面 JS 的 resp.headers；只有被 Expose-Headers【点名】的头（此处即
        # Content-Disposition）才可被 JS 读取。因此：
        #   - “JS 能否读到文件名头”用 resp.headers.get('Content-Disposition') 判定（本任务核心）；
        #   - ACAO / ACAC / Expose-Headers 三个控制头只能在网络层（Playwright 原始响应头）校验，
        #     不能错误地要求 JS 读到它们（那将违反 Fetch 规范，永远为 null）。
        js = page.evaluate(
            """async (u) => {
                const token = localStorage.getItem('bage.access_token');
                const resp = await fetch(u, { headers: { Authorization: 'Bearer ' + token },
                                              cache: 'no-store' });
                return {
                    status: resp.status,
                    cd: resp.headers.get('Content-Disposition'),
                    // 控制头按规范对 JS 恒为 null，仅作记录，不参与通过判定
                    jsExpose: resp.headers.get('Access-Control-Expose-Headers'),
                    jsAcao: resp.headers.get('Access-Control-Allow-Origin'),
                    bodyLen: (await resp.text()).length,
                };
            }""", url)

        page.wait_for_timeout(500)
        net_get = [t for t in trace if t["method"] == "GET" and t["status"] == 200]
        net = net_get[-1] if net_get else None
        nh = net["headers"] if net else {}
        net_cd = nh.get("content-disposition")
        net_expose = nh.get("access-control-expose-headers")
        net_acao = nh.get("access-control-allow-origin")
        net_acac = nh.get("access-control-allow-credentials")

        checks = {
            "status-200": js["status"] == 200,
            # 核心 F-2 验收：浏览器 JS 现在能读到真实 Content-Disposition（修复前为 null）
            "js-cd-not-null": bool(js["cd"]),
            "js-cd-is-attachment": bool(js["cd"]) and "attachment" in js["cd"].lower(),
            "body-nonempty": js["bodyLen"] > 0,
            "network-captured": net is not None,
            "js-equals-network-cd": net is not None and js["cd"] == net_cd,
            # CORS 控制头一律以网络层原始响应为准（JS 按规范读不到，属预期）
            "network-expose-lists-cd": bool(net_expose)
                                       and "content-disposition" in net_expose.lower(),
            "network-acao-exact-origin": net_acao == LEGAL_ORIGIN,
            "network-acao-not-wildcard": net_acao != "*",
            "network-acac-true": net_acac == "true",
            # 规范一致性：控制头对 JS 必须为 null（证明我们没有误用其他机制绕过浏览器安全模型）
            "spec-control-headers-hidden-from-js": js["jsExpose"] is None and js["jsAcao"] is None,
        }
        for k, v in checks.items():
            r.evidence.append(f"{k}={v}")
        r.evidence.append(f"JS 读取 CD={js['cd']!r}（控制头对 JS: expose={js['jsExpose']!r} ACAO={js['jsAcao']!r}，规范预期 null）")
        r.evidence.append(f"网络层 CD={net_cd!r} expose={net_expose!r} ACAO={net_acao!r} ACAC={net_acac!r}")
        r.status = "PASS" if all(checks.values()) else "FAIL"
        if r.status == "FAIL":
            r.detail = f"真实响应头读取校验未全通过: {checks}"
        else:
            r.detail = ("浏览器 JS 成功读取真实 Content-Disposition（F-2 核心）；CORS 控制头在网络层"
                        "正确（精确来源+凭证+暴露 CD，无通配），且按 Fetch 规范对 JS 隐藏")
        r.console_errors = console
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        r.console_errors = console
        return r
    finally:
        browser.close()


# --------------------------------------------------------------------------- #
# E2E-2：filename* UTF-8 中文（隔离真实 HTTP 服务，机制辅助验证，明确非真实导出）
# --------------------------------------------------------------------------- #
def case_e2e2_filename_star_aux(pw, aux: AuxServer) -> CaseResult:
    r = CaseResult("W23-E2E2-AUX", "filename* RFC5987 中文文件名读取与解码（隔离真实 HTTP 服务，辅助验证）")
    browser, context = _new_context(pw)
    aux_trace = []
    try:
        page = context.new_page()

        def _on_aux(resp):
            if "/aux/utf8-export" in resp.url:
                aux_trace.append({k.lower(): v for k, v in resp.headers.items()})
        page.on("response", _on_aux)

        # 在合法前端源建立页面上下文，再跨域请求隔离服务（真实跨域）
        page.goto(f"{FRONTEND_BASE}/login", wait_until="domcontentloaded")
        aux_url = f"{aux.origin}/aux/utf8-export"
        # Expose-Headers 是 CORS 控制头，按 Fetch 规范对 JS 隐藏（恒为 null），
        # 故 JS 侧只断言“被点名的” Content-Disposition 可读；暴露关系改由网络层校验。
        js = page.evaluate(
            """async (u) => {
                const resp = await fetch(u, { cache: 'no-store' });
                return {
                    status: resp.status,
                    cd: resp.headers.get('Content-Disposition'),
                    jsExpose: resp.headers.get('Access-Control-Expose-Headers'),
                    bodyLen: (await resp.text()).length,
                };
            }""", aux_url)
        page.wait_for_timeout(300)
        net = aux_trace[-1] if aux_trace else {}
        net_expose = net.get("access-control-expose-headers")
        parsed = parse_content_disposition(js.get("cd"), "fallback.md")
        checks = {
            "status-200": js["status"] == 200,
            "raw-cd-readable": bool(js["cd"]),
            "network-expose-lists-cd": bool(net_expose)
                                      and "content-disposition" in net_expose.lower(),
            "network-acao-legal": net.get("access-control-allow-origin") == LEGAL_ORIGIN,
            "filename-star-decoded-cn": parsed == AUX_UTF8_DECODED,
            "no-mojibake": parsed == AUX_UTF8_DECODED,
            "body-nonempty": js["bodyLen"] > 0,
            "spec-expose-hidden-from-js": js["jsExpose"] is None,
        }
        for k, v in checks.items():
            r.evidence.append(f"{k}={v}")
        r.evidence.append(f"网络层 expose={net_expose!r} ACAO={net.get('access-control-allow-origin')!r}")
        r.evidence.append(f"原始 CD={js.get('cd')!r}，解析文件名={parsed!r}（期望 {AUX_UTF8_DECODED!r}）")
        r.status = "PASS" if all(checks.values()) else "FAIL"
        r.detail = ("辅助验证：真实跨域 HTTP 下 filename* 中文可被浏览器读取并正确 RFC5987 解码；"
                    "真实导出接口当前仅发 ASCII filename，故本项不冒充真实导出实测")
        if r.status == "FAIL":
            r.detail = f"filename* 辅助验证未通过: {checks}"
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


# --------------------------------------------------------------------------- #
# E2E-3：三格式真实下载 + 文件名解析 + 内容校验 + ObjectURL 释放 + 防重复
# --------------------------------------------------------------------------- #
def case_e2e3_three_formats(pw) -> CaseResult:
    r = CaseResult("W23-E2E3", "三格式真实下载/文件名解析/ObjectURL 释放/防重复（无 mock）")
    account = register_user()
    brand = create_brand(account["access_token"])
    browser, context = _new_context(pw)
    console, downloads = [], []
    _instrument_object_lifecycle(context)
    try:
        page = context.new_page()
        _attach(page, [], console)
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        _login_in_browser(page, account)

        specs = [
            ("markdown", "导出 markdown", ".md"),
            ("csv", "导出 csv", ".csv"),
            ("json", "导出 json", ".json"),
        ]
        per_format = []
        for fmt, btn_name, ext in specs:
            trace = []
            _trace_export_responses(page, trace)
            _wait_buttons_idle(page)
            with page.expect_download(timeout=20000) as di:
                page.get_by_role("button", name=btn_name).click()
            download = di.value
            target = DOWNLOAD_DIR / f"W23-{fmt}-{download.suggested_filename}"
            download.save_as(str(target))
            _wait_buttons_idle(page)
            page.wait_for_timeout(400)

            gets = [t for t in trace if t["method"] == "GET"]
            net = gets[-1] if gets else None
            cd = net["headers"].get("content-disposition") if net else None
            expose = net["headers"].get("access-control-expose-headers") if net else None
            ctype = net["headers"].get("content-type") if net else ""
            parsed = parse_content_disposition(cd, "x")

            raw = target.read_bytes()
            non_empty = len(raw) > 0
            if fmt == "markdown":
                content_ok = raw.decode("utf-8", errors="strict").lstrip().startswith("#")
            elif fmt == "csv":
                text = raw.decode("utf-8-sig", errors="strict")
                content_ok = raw.startswith(b"\xef\xbb\xbf") and len(text.splitlines()) >= 1
            else:
                obj = json.loads(raw.decode("utf-8", errors="strict"))
                content_ok = isinstance(obj, dict) and len(obj) > 0

            row = {
                "fmt": fmt,
                "http-200": net is not None and net["status"] == 200,
                "expose-cd": bool(expose) and "content-disposition" in expose.lower(),
                "js-readable-cd": bool(cd),
                "filename-parsed": parsed == EXPECTED_FILENAME[fmt],
                "ctype-prefix": ctype.startswith(EXPECTED_CTYPE_PREFIX[fmt]),
                "file-nonempty": non_empty,
                "content-valid": content_ok,
                "ext-ok": target.name.lower().endswith(ext),
                "get-request-count": len(gets),
            }
            per_format.append(row)
            r.evidence.append(
                f"{fmt}: " + " ".join(f"{k}={v}" for k, v in row.items())
                + f" CD={cd!r} 解析={parsed!r} 字节={len(raw)}")

        # ObjectURL / 锚点生命周期（3 次下载）
        life = page.evaluate("() => window.__w22")
        life_ok = (life["created"] == 3 and life["revoked"] == 3
                   and life["anchorAppended"] == 3 and life["anchorRemoved"] == 3
                   and life["anchorsLeft"] == 0)
        r.evidence.append(
            f"ObjectURL create={life['created']} revoke={life['revoked']} "
            f"anchor+={life['anchorAppended']} anchor-={life['anchorRemoved']} "
            f"残留锚点={life['anchorsLeft']}（期望 3/3/3/3/0）")

        # 防重复：再点一次 markdown，断言仅新增 1 个导出 GET、1 个下载事件
        before_dl = len(downloads)
        trace2 = []
        _trace_export_responses(page, trace2)
        _wait_buttons_idle(page)
        with page.expect_download(timeout=20000):
            page.get_by_role("button", name="导出 markdown").click()
        _wait_buttons_idle(page)
        page.wait_for_timeout(400)
        extra_get = len([t for t in trace2 if t["method"] == "GET"])
        extra_dl = len(downloads) - before_dl
        no_dup = extra_get == 1 and extra_dl == 1
        r.evidence.append(f"防重复：再次点击新增 GET={extra_get} 下载事件={extra_dl}（期望 1/1）no_dup={no_dup}")

        page_errors = [c for c in console if c["type"] == "pageerror"]
        formats_ok = all(all(v for k, v in row.items() if k != "get-request-count")
                         for row in per_format)
        if formats_ok and life_ok and no_dup and not page_errors:
            r.status = "PASS"
            r.detail = "三格式真实下载全通过：响应头可读、文件名解析正确、内容有效、ObjectURL 全释放、无重复请求"
        else:
            r.status = "FAIL"
            r.detail = (f"formats_ok={formats_ok} life_ok={life_ok} no_dup={no_dup} "
                        f"pageerror={len(page_errors)} rows={per_format}")
        r.console_errors = console
        # 成功路径留存页面截图（报表页仅含品牌名与指标，无 token/密钥），作为正向证据
        try:
            page.screenshot(path=str(ARTIFACTS_DIR / "W23-E2E3.png"), full_page=False)
        except Exception:
            pass
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        r.console_errors = console
        try:
            page.screenshot(path=str(ARTIFACTS_DIR / "W23-E2E3-fail.png"))
        except Exception:
            pass
        return r
    finally:
        browser.close()


# --------------------------------------------------------------------------- #
# E2E-4：认证与权限（真实后端 HTTP 响应，零下载、错误体不伪装附件）
# --------------------------------------------------------------------------- #
def _denial(pw, case_id, title, build):
    r = CaseResult(case_id, title)
    browser, context = _new_context(pw)
    console, downloads = [], []
    try:
        page = context.new_page()
        _attach(page, [], console)
        page.on("download", lambda d: downloads.append(d.suggested_filename))
        url, token, expect_status, expect_detail = build(page)
        result = page.evaluate(
            """async ({ u, token }) => {
                try {
                    const resp = await fetch(u, token
                        ? { headers: { Authorization: 'Bearer ' + token }, cache: 'no-store' }
                        : { cache: 'no-store' });
                    const ctype = resp.headers.get('content-type') || '';
                    const cdisp = resp.headers.get('content-disposition');
                    let body = null;
                    try { body = await resp.json(); } catch (e) { body = null; }
                    return { ok: resp.ok, status: resp.status, ctype, cdisp, body };
                } catch (e) { return { networkError: String(e) }; }
            }""", {"u": url, "token": token})
        status_ok = result.get("status") == expect_status
        json_error = result.get("ctype", "").startswith("application/json")
        no_attachment = not result.get("cdisp")
        detail_text = json.dumps(result.get("body") or {}, ensure_ascii=False)
        detail_ok = expect_detail in detail_text
        zero_download = len(downloads) == 0
        checks = {
            "status-ok": status_ok,
            "json-error-body": json_error,
            "no-content-disposition": no_attachment,
            "detail-match": detail_ok,
            "zero-download": zero_download,
            "no-network-error": "networkError" not in result,
        }
        for k, v in checks.items():
            r.evidence.append(f"{k}={v}")
        r.evidence.append(f"status={result.get('status')}(期望{expect_status}) "
                          f"detail={expect_detail!r} 下载事件={len(downloads)}")
        r.status = "PASS" if all(checks.values()) else "FAIL"
        r.detail = f"{expect_status} 拒绝行为校验" if r.status == "PASS" else f"拒绝校验未通过: {checks}"
        r.console_errors = console
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        r.console_errors = console
        return r
    finally:
        browser.close()


def case_e2e4_denials_and_allow(pw):
    """返回 4 个 CaseResult：匿名 / viewer / 跨租户拒绝 + 授权用户成功。"""
    # 匿名 401
    anon_account = register_user()
    anon_brand = create_brand(anon_account["access_token"])

    def build_anon(page):
        page.goto(f"{FRONTEND_BASE}/login", wait_until="domcontentloaded")
        page.evaluate("() => window.localStorage.clear()")
        return _export_url(anon_brand["id"], "csv"), None, 401, "RBAC_AUTH_REQUIRED"

    r_anon = _denial(pw, "W23-E2E4-ANON", "匿名导出被拒（401，零下载，无附件头）", build_anon)

    # viewer 403
    admin = register_user()
    brand = create_brand(admin["access_token"])
    me = get_me(admin["access_token"])
    downgrade_to_viewer(admin["access_token"], me["user_id"], brand["id"])
    from helpers import login
    fresh = login(admin["username"], admin["password"])
    viewer_token = fresh["access_token"]

    def build_viewer(page):
        page.goto(f"{FRONTEND_BASE}/login", wait_until="domcontentloaded")
        return _export_url(brand["id"], "csv"), viewer_token, 403, "report.export"

    r_viewer = _denial(pw, "W23-E2E4-VIEWER", "无 report.export 权限被拒（403，零下载）", build_viewer)

    # 跨租户 403
    owner = register_user()
    brand_a = create_brand(owner["access_token"])
    intruder = register_user()
    create_brand(intruder["access_token"])

    def build_cross(page):
        page.goto(f"{FRONTEND_BASE}/login", wait_until="domcontentloaded")
        return (_export_url(brand_a["id"], "json"),
                intruder["access_token"], 403, "RBAC_BRAND_ACCESS_DENIED")

    r_cross = _denial(pw, "W23-E2E4-CROSS", "跨租户访问被拒（403 品牌隔离，零下载）", build_cross)

    # 授权用户 200 且可读 CD
    r_allow = CaseResult("W23-E2E4-ALLOW", "授权用户导出成功（200，可读 Content-Disposition）")
    browser, context = _new_context(pw)
    try:
        page = context.new_page()
        _attach(page, [], [])
        _login_in_browser(page, owner)
        js = page.evaluate(
            """async (u) => {
                const token = localStorage.getItem('bage.access_token');
                const resp = await fetch(u, { headers: { Authorization: 'Bearer ' + token } });
                return { status: resp.status, cd: resp.headers.get('Content-Disposition') };
            }""", _export_url(brand_a["id"], "json"))
        ok = js["status"] == 200 and bool(js["cd"]) and "attachment" in js["cd"].lower()
        r_allow.evidence.append(f"status={js['status']} CD={js.get('cd')!r} readable={bool(js.get('cd'))}")
        r_allow.status = "PASS" if ok else "FAIL"
        r_allow.detail = "授权用户 200 且可读附件文件名" if ok else f"授权导出异常: {js}"
        return [r_anon, r_viewer, r_cross, r_allow]
    except Exception as exc:
        r_allow.detail = f"异常: {redact(str(exc))[:200]}"
        return [r_anon, r_viewer, r_cross, r_allow]
    finally:
        browser.close()


# --------------------------------------------------------------------------- #
# E2E-5：CORS 安全边界（合法可读 / 非法被拦 / 绝不为 *）
# --------------------------------------------------------------------------- #
def case_e2e5_cors_boundary(pw, aux: AuxServer) -> CaseResult:
    r = CaseResult("W23-E2E5", "CORS 安全边界：合法可读、非法源被浏览器拦截、ACAO 绝不为 *（无 mock）")
    account = register_user()
    brand = create_brand(account["access_token"])
    browser, context = _new_context(pw)
    all_acao = []
    try:
        # 5.1 合法源可读
        page = context.new_page()
        trace = []
        _trace_export_responses(page, trace)
        _login_in_browser(page, account)
        legal = page.evaluate(
            """async (u) => {
                const token = localStorage.getItem('bage.access_token');
                const resp = await fetch(u, { headers: { Authorization: 'Bearer ' + token } });
                // ACAO 是 CORS 控制头，按 Fetch 规范对 JS 恒为 null，仅记录不参与判定
                return { status: resp.status, cd: resp.headers.get('Content-Disposition'),
                         jsAcao: resp.headers.get('Access-Control-Allow-Origin') };
            }""", _export_url(brand["id"], "markdown"))
        page.wait_for_timeout(300)
        legal_net_get = [t for t in trace if t["method"] == "GET" and t["status"] == 200]
        legal_net = legal_net_get[-1] if legal_net_get else None
        legal_net_acao = legal_net["headers"].get("access-control-allow-origin") if legal_net else None
        legal_net_expose = legal_net["headers"].get("access-control-expose-headers") if legal_net else None
        for t in trace:
            acao = t["headers"].get("access-control-allow-origin")
            if acao is not None:
                all_acao.append(acao)
        # 合法源：JS 必须读到 CD（F-2 核心），精确来源与暴露头在网络层校验
        legal_ok = (legal["status"] == 200 and bool(legal["cd"])
                    and legal_net_acao == LEGAL_ORIGIN
                    and bool(legal_net_expose)
                    and "content-disposition" in legal_net_expose.lower())
        r.evidence.append(f"合法源: status={legal['status']} cd_readable={bool(legal['cd'])} "
                          f"jsAcao={legal.get('jsAcao')!r}(规范预期null) 网络ACAO={legal_net_acao!r} "
                          f"网络expose={legal_net_expose!r} legal_ok={legal_ok}")

        # 5.2 非法源：从 evil 页面发起对真实后端的跨域请求，浏览器必须拦截
        evil_page_url = aux.origin + "/evil-page"
        page2 = context.new_page()
        blocked_acao = []

        def on_resp_evil(resp):
            if EXPORT_PATH in resp.url:
                acao = resp.headers.get("access-control-allow-origin")
                blocked_acao.append(acao)
                if acao is not None:
                    all_acao.append(acao)

        page2.on("response", on_resp_evil)
        page2.goto(evil_page_url, wait_until="domcontentloaded")
        evil = page2.evaluate(
            """async ({ u, token }) => {
                try {
                    const resp = await fetch(u, { headers: { Authorization: 'Bearer ' + token },
                                                  cache: 'no-store' });
                    return { blocked: false, status: resp.status,
                             cd: resp.headers.get('Content-Disposition') };
                } catch (e) { return { blocked: true, error: String(e) }; }
            }""", {"u": _export_url(brand["id"], "markdown"), "token": account["access_token"]})
        page2.wait_for_timeout(500)
        illegal_blocked = bool(evil.get("blocked"))
        # 即便后端回了响应，也绝不能给非法源回显合法 ACAO
        no_acao_for_evil = all((a in (None, "")) for a in blocked_acao)
        r.evidence.append(f"非法源: 浏览器拦截={illegal_blocked} detail={redact(str(evil.get('error') or evil))[:120]} "
                          f"后端对非法源 ACAO={blocked_acao}（应为空）no_acao={no_acao_for_evil}")

        # 5.3 全程 ACAO 绝不为 *
        wildcard_seen = any(a.strip() == "*" for a in all_acao)
        r.evidence.append(f"全程观测到的 ACAO 集合={sorted(set(all_acao))}，出现 *={wildcard_seen}")

        checks = {
            "legal-origin-readable": legal_ok,
            "illegal-origin-blocked": illegal_blocked,
            "no-acao-for-illegal": no_acao_for_evil,
            "never-wildcard": not wildcard_seen,
        }
        for k, v in checks.items():
            r.evidence.append(f"{k}={v}")
        r.status = "PASS" if all(checks.values()) else "FAIL"
        r.detail = "CORS 边界正确" if r.status == "PASS" else f"CORS 边界校验未通过: {checks}"
        return r
    except Exception as exc:
        r.detail = f"异常: {redact(str(exc))[:200]}"
        return r
    finally:
        browser.close()


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def run_all() -> list[CaseResult]:
    results = []
    with sync_playwright() as pw, AuxServer() as aux:
        print(f"[aux] 隔离辅助服务 origin={aux.origin}（filename* 端点 + 非法源页面）", flush=True)
        cases = [
            lambda: case_e2e1_js_read_real_header(pw),
            lambda: case_e2e2_filename_star_aux(pw, aux),
            lambda: case_e2e3_three_formats(pw),
        ]
        for fn in cases:
            print(f"-> running {fn.__name__ if hasattr(fn, '__name__') else 'case'} ...", flush=True)
            try:
                results.append(fn())
            except Exception as exc:
                results.append(CaseResult("W23-UNEXPECTED", "未预期异常", "FAIL",
                                          redact(str(exc))[:200]))
        # E2E-4 一次产出 4 条
        print("-> running E2E-4 denials + allow ...", flush=True)
        try:
            results.extend(case_e2e4_denials_and_allow(pw))
        except Exception as exc:
            results.append(CaseResult("W23-E2E4", "E2E-4 未预期异常", "FAIL", redact(str(exc))[:200]))
        # E2E-5
        print("-> running E2E-5 CORS boundary ...", flush=True)
        try:
            results.append(case_e2e5_cors_boundary(pw, aux))
        except Exception as exc:
            results.append(CaseResult("W23-E2E5", "E2E-5 未预期异常", "FAIL", redact(str(exc))[:200]))
    return results


if __name__ == "__main__":
    rows = run_all()
    out = ARTIFACTS_DIR / "w23_browser_e2e_results.json"
    out.write_text(json.dumps([r.to_dict() for r in rows], ensure_ascii=False, indent=2),
                   encoding="utf-8")
    passed = sum(1 for r in rows if r.status == "PASS")
    failed = sum(1 for r in rows if r.status == "FAIL")
    print(f"\nWave 2.3 浏览器 E2E：PASS={passed} FAIL={failed}，明细 -> {out}")
    for r in rows:
        print(f"   {r.id} {r.status}: {r.detail}")
    raise SystemExit(1 if failed else 0)
