"""P4-M07-WP1：WordPress REST API 发布适配器。

安全要点：
- 仅使用 WordPress Application Password（HTTP Basic）认证，凭证只在内存中使用；
- 站点 URL 必须通过 SSRF 校验：协议白名单、拒绝 localhost/内网/保留地址/云元数据地址，
  并在 DNS 解析后逐个 IP 复核；重定向目标同样复核；
- 禁止关闭 TLS 校验（没有相关开关），TLS 失败单独分类；
- 日志只记录 method/path/status，绝不记录 Authorization 头或凭证。

错误分类：401/403/404/429/5xx/超时/网络/TLS/响应非法，区分"可重试"与"结果不确定"。
"""
from __future__ import annotations

import ipaddress
import logging
import re
import socket
import ssl
from dataclasses import dataclass
from enum import Enum
from typing import Any
from urllib.parse import urlparse, urlunparse

import httpx
import httpcore
from httpcore._backends.auto import AutoBackend

from app.core.config import settings

logger = logging.getLogger("adapters.publishing.wordpress")

# 云元数据地址：即使 allow_private 也绝不访问
_METADATA_HOSTS = frozenset({
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
})
_METADATA_IPS = frozenset({
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("fd00:ec2::254"),
})
_ALLOWED_SCHEMES = frozenset({"http", "https"})
_MAX_REDIRECTS = 2


class PublishErrorCode(str, Enum):
    """发布失败分类（写入 publishing_records.last_error_code）。"""

    CONFIG = "config"
    SSRF_BLOCKED = "ssrf_blocked"
    AUTH_FAILED = "auth_failed"
    FORBIDDEN = "forbidden"
    NOT_FOUND = "not_found"
    RATE_LIMITED = "rate_limited"
    SERVER_ERROR = "server_error"
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"
    TLS_ERROR = "tls_error"
    INVALID_RESPONSE = "invalid_response"
    UNKNOWN = "unknown"


# 可重试（外部服务侧临时问题）
RETRYABLE_CODES = frozenset({
    PublishErrorCode.RATE_LIMITED,
    PublishErrorCode.SERVER_ERROR,
    PublishErrorCode.TIMEOUT,
    PublishErrorCode.NETWORK_ERROR,
})
# 请求可能已到达服务端 —— 结果不确定，禁止盲目重试
UNCERTAIN_CODES = frozenset({
    PublishErrorCode.TIMEOUT,
    PublishErrorCode.NETWORK_ERROR,
    PublishErrorCode.SERVER_ERROR,
    PublishErrorCode.UNKNOWN,
})


class WordPressError(Exception):
    """WordPress 调用失败；`code` 为稳定错误分类，便于业务层决策。"""

    def __init__(self, code: PublishErrorCode, message: str,
                 *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.message = message

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE_CODES

    @property
    def uncertain(self) -> bool:
        """True 表示请求可能已在服务端生效，必须走"查询确认"而不是重新创建。"""
        return self.code in UNCERTAIN_CODES


@dataclass(frozen=True)
class WordPressPost:
    id: str
    link: str
    status: str
    slug: str | None = None

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "WordPressPost":
        post_id = payload.get("id")
        if post_id is None:
            raise WordPressError(PublishErrorCode.INVALID_RESPONSE, "WordPress 响应缺少文章 ID")
        link = payload.get("link") or ""
        if not link:
            raise WordPressError(PublishErrorCode.INVALID_RESPONSE, "WordPress 响应缺少文章 URL")
        return cls(
            id=str(post_id),
            link=str(link),
            status=str(payload.get("status") or ""),
            slug=str(payload["slug"]) if payload.get("slug") else None,
        )


class SiteGuard:
    """SSRF 防护：协议、主机名、DNS 解析结果与重定向目标统一校验。"""

    def __init__(self, *, allow_private: bool | None = None) -> None:
        self.allow_private = not settings.is_production and (
            settings.publishing_allow_private if allow_private is None else allow_private
        )

    # ---------- URL 规范化 ----------
    def normalize(self, site_url: str) -> str:
        raw = (site_url or "").strip()
        if not raw:
            raise WordPressError(PublishErrorCode.CONFIG, "站点地址为空")
        parsed = urlparse(raw)
        if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
            raise WordPressError(
                PublishErrorCode.SSRF_BLOCKED, "站点地址必须是 http/https"
            )
        if parsed.username or parsed.password:
            raise WordPressError(
                PublishErrorCode.SSRF_BLOCKED, "站点地址不得包含用户名或密码"
            )
        if not parsed.hostname:
            raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "站点地址缺少主机名")
        if parsed.fragment or parsed.query:
            raise WordPressError(
                PublishErrorCode.CONFIG, "站点地址不能包含查询串或锚点"
            )
        return urlunparse((
            parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", "", "",
        ))

    # ---------- 地址校验 ----------
    def assert_safe(self, url: str) -> str:
        """校验 URL 并返回规范化地址；不安全时抛 SSRF_BLOCKED。"""
        normalized = self.normalize(url)
        parsed = urlparse(normalized)
        host = (parsed.hostname or "").lower().rstrip(".")
        if not host:
            raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "站点地址缺少主机名")
        if host in _METADATA_HOSTS:
            raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "禁止访问云元数据地址")
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
        except socket.gaierror as exc:
            raise WordPressError(
                PublishErrorCode.NETWORK_ERROR, f"站点域名解析失败: {host}"
            ) from exc
        if not addresses:
            raise WordPressError(PublishErrorCode.NETWORK_ERROR, f"站点域名无解析结果: {host}")
        for raw_ip in addresses:
            self.assert_ip_safe(raw_ip, host)
        return normalized

    def assert_ip_safe(self, raw_ip: str, host: str) -> None:
        try:
            ip = ipaddress.ip_address(raw_ip.split("%", 1)[0])
        except ValueError as exc:
            raise WordPressError(
                PublishErrorCode.SSRF_BLOCKED, f"无法识别的地址: {raw_ip}"
            ) from exc
        if ip in _METADATA_IPS:
            raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "禁止访问云元数据地址")
        if ip.is_loopback:
            if self.allow_private:
                return
            raise WordPressError(PublishErrorCode.SSRF_BLOCKED, f"禁止访问回环地址: {host}")
        if ip.is_private or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            if self.allow_private and (ip.is_private or ip.is_loopback):
                return
            raise WordPressError(
                PublishErrorCode.SSRF_BLOCKED, f"禁止访问内网/保留地址: {host}"
            )
        if not ip.is_global:
            raise WordPressError(PublishErrorCode.SSRF_BLOCKED, f"禁止访问非公网地址: {host}")


class _GuardedNetworkBackend(httpcore.AsyncNetworkBackend):
    """只向已校验的字面 IP 建立连接，保留 httpcore 中原始域名的 Host/SNI。"""

    def __init__(self, guard: SiteGuard, allowed_host: str) -> None:
        self._guard = guard
        self._allowed_host = allowed_host
        self._backend = AutoBackend()

    async def connect_tcp(self, host: str, port: int, timeout: float | None = None,
                          local_address: str | None = None, socket_options: Any = None) -> Any:
        if host.lower().rstrip(".") != self._allowed_host:
            raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "连接目标主机不匹配")
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
        except socket.gaierror as exc:
            raise WordPressError(PublishErrorCode.NETWORK_ERROR, "站点域名解析失败") from exc
        if not addresses:
            raise WordPressError(PublishErrorCode.NETWORK_ERROR, "站点域名无解析结果")
        for address in addresses:
            self._guard.assert_ip_safe(address, host)
        # 确定性选择一个已校验地址；不再让底层库对域名二次解析。
        address = sorted(addresses)[0]
        stream = await self._backend.connect_tcp(
            address, port, timeout=timeout, local_address=local_address,
            socket_options=socket_options,
        )
        try:
            peer = stream.get_extra_info("server_addr")
            if not peer or not isinstance(peer, (tuple, list)):
                raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "无法验证连接对端")
            actual = ipaddress.ip_address(str(peer[0]).split("%", 1)[0])
            expected = ipaddress.ip_address(address.split("%", 1)[0])
            if actual != expected:
                raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "连接对端与校验地址不符")
            self._guard.assert_ip_safe(str(actual), host)
        except BaseException:
            await stream.aclose()
            raise
        return stream

    async def connect_unix_socket(self, *args: Any, **kwargs: Any) -> Any:
        raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "禁止 Unix socket 连接")

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


class WordPressClient:
    """最小可用的 WordPress REST API 客户端（文章创建/查询/连接测试）。"""

    def __init__(
        self,
        site_url: str,
        username: str,
        application_password: str,
        *,
        allow_private: bool | None = None,
        connect_timeout: float | None = None,
        read_timeout: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not username or not application_password:
            raise WordPressError(PublishErrorCode.CONFIG, "缺少 WordPress 用户名或应用密码")
        self._guard = SiteGuard(allow_private=allow_private)
        self.site_url = self._guard.assert_safe(site_url)
        parsed_site = urlparse(self.site_url)
        self._origin = (
            parsed_site.scheme,
            (parsed_site.hostname or "").lower().rstrip("."),
            parsed_site.port or (443 if parsed_site.scheme == "https" else 80),
        )
        self._username = username
        self._password = application_password
        self._connect_timeout = (
            settings.publishing_connect_timeout_seconds if connect_timeout is None else connect_timeout
        )
        self._read_timeout = (
            settings.publishing_read_timeout_seconds if read_timeout is None else read_timeout
        )
        self._transport = transport

    # ---------- 生命周期 ----------
    def _http(self, url: str) -> httpx.AsyncClient:
        timeout = httpx.Timeout(
            connect=self._connect_timeout,
            read=self._read_timeout,
            write=self._read_timeout,
            pool=self._connect_timeout,
        )
        transport = self._transport
        if transport is None:
            host = (urlparse(url).hostname or "").lower().rstrip(".")
            transport = httpx.AsyncHTTPTransport(
                trust_env=False, limits=httpx.Limits(max_keepalive_connections=0),
            )
            transport._pool = httpcore.AsyncConnectionPool(
                ssl_context=transport._pool._ssl_context,
                max_keepalive_connections=0,
                network_backend=_GuardedNetworkBackend(self._guard, host),
            )
        return httpx.AsyncClient(
            auth=(self._username, self._password), timeout=timeout,
            follow_redirects=False, transport=transport, trust_env=False,
            headers={"Accept": "application/json"},
        )

    async def aclose(self) -> None:
        return None

    async def __aenter__(self) -> "WordPressClient":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    # ---------- 请求 ----------
    def _url(self, path: str) -> str:
        return f"{self.site_url}/wp-json/wp/v2{path}"

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any] | list:
        url = self._url(path)
        current = url
        for attempt in range(_MAX_REDIRECTS + 1):
            response = await self._send(method, current, **kwargs)
            if response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                if not location:
                    raise WordPressError(
                        PublishErrorCode.INVALID_RESPONSE, "站点返回重定向但缺少 Location",
                        status_code=response.status_code,
                    )
                target = str(httpx.URL(current).join(location))
                current = self._guard.assert_safe(target)
                target_url = urlparse(current)
                target_origin = (
                    target_url.scheme,
                    (target_url.hostname or "").lower().rstrip("."),
                    target_url.port or (443 if target_url.scheme == "https" else 80),
                )
                if target_origin != self._origin:
                    raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "禁止跨源重定向")
                if attempt == _MAX_REDIRECTS:
                    raise WordPressError(
                        PublishErrorCode.SSRF_BLOCKED, "站点重定向次数过多",
                        status_code=response.status_code,
                    )
                continue
            self._classify_status(response)
            self._assert_peer_safe(response)
            try:
                payload = response.json()
            except ValueError as exc:
                raise WordPressError(
                    PublishErrorCode.INVALID_RESPONSE, "站点返回非 JSON 响应",
                    status_code=response.status_code,
                ) from exc
            if not isinstance(payload, (dict, list)):
                raise WordPressError(
                    PublishErrorCode.INVALID_RESPONSE, "站点响应结构非法",
                    status_code=response.status_code,
                )
            return payload
        raise WordPressError(PublishErrorCode.UNKNOWN, "无法完成 WordPress 请求")

    async def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        client = self._http(url)
        try:
            return await client.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            logger.warning("WordPress 请求超时: %s %s", method, urlparse(url).path)
            raise WordPressError(PublishErrorCode.TIMEOUT, "WordPress 请求超时") from exc
        except httpx.ConnectError as exc:
            if isinstance(exc.__cause__, ssl.SSLError):
                logger.warning("WordPress TLS 校验失败: %s %s", method, urlparse(url).path)
                raise WordPressError(
                    PublishErrorCode.TLS_ERROR, "WordPress TLS 证书校验失败"
                ) from exc
            logger.warning("WordPress 网络错误: %s %s", method, urlparse(url).path)
            raise WordPressError(PublishErrorCode.NETWORK_ERROR, "WordPress 网络连接失败") from exc
        except httpx.HTTPError as exc:
            logger.warning("WordPress 请求异常: %s %s", method, urlparse(url).path)
            raise WordPressError(PublishErrorCode.NETWORK_ERROR, "WordPress 请求失败") from exc
        finally:
            await client.aclose()

    def _classify_status(self, response: httpx.Response) -> None:
        code = response.status_code
        if code < 400:
            return
        path = urlparse(str(response.request.url)).path
        logger.info("WordPress 响应 %s: %s %s", code, response.request.method, path)
        if code == 401:
            raise WordPressError(PublishErrorCode.AUTH_FAILED, "WordPress 认证失败（应用密码无效）",
                                 status_code=code)
        if code == 403:
            raise WordPressError(PublishErrorCode.FORBIDDEN, "WordPress 拒绝访问（权限不足）",
                                 status_code=code)
        if code == 404:
            raise WordPressError(PublishErrorCode.NOT_FOUND, "WordPress 资源不存在",
                                 status_code=code)
        if code == 429:
            raise WordPressError(PublishErrorCode.RATE_LIMITED, "WordPress 限流（429）",
                                 status_code=code)
        if code >= 500:
            raise WordPressError(PublishErrorCode.SERVER_ERROR, f"WordPress 服务端错误（{code}）",
                                 status_code=code)
        raise WordPressError(PublishErrorCode.INVALID_RESPONSE, f"WordPress 返回异常状态码 {code}",
                             status_code=code)

    def _assert_peer_safe(self, response: httpx.Response) -> None:
        """响应层附加校验；真实出站的连接前固定与 peer 校验由 _GuardedNetworkBackend 执行。"""
        stream = response.extensions.get("network_stream")
        if stream is None:
            return
        try:
            peer = stream.get_extra_info("server_addr")
        except Exception:  # pragma: no cover - 传输实现差异
            return
        if not peer:
            return
        raw_ip = peer[0] if isinstance(peer, (tuple, list)) else peer
        host = urlparse(str(response.request.url)).hostname or ""
        self._guard.assert_ip_safe(str(raw_ip), host)

    # ---------- 业务能力 ----------
    async def test_connection(self) -> dict[str, Any]:
        """读取当前用户，验证认证与站点可达性；不产生任何内容。"""
        payload = await self._request("GET", "/users/me?context=edit")
        assert isinstance(payload, dict)
        return {
            "ok": True,
            "user_name": payload.get("name") or payload.get("slug") or "",
            "user_id": str(payload.get("id") or ""),
        }

    async def create_post(
        self,
        *,
        title: str,
        content: str,
        excerpt: str = "",
        slug: str | None = None,
        categories: list[int] | None = None,
        tags: list[int] | None = None,
        status: str = "draft",
    ) -> WordPressPost:
        if status not in {"draft", "publish"}:
            raise WordPressError(PublishErrorCode.CONFIG, "仅支持 draft 或 publish 状态")
        body: dict[str, Any] = {
            "title": title,
            "content": content,
            "status": status,
        }
        if excerpt:
            body["excerpt"] = excerpt
        if slug:
            body["slug"] = slug
        if categories:
            body["categories"] = categories
        if tags:
            body["tags"] = tags
        payload = await self._request("POST", "/posts", json=body)
        assert isinstance(payload, dict)
        return WordPressPost.from_payload(payload)

    async def get_post(self, post_id: str) -> WordPressPost:
        payload = await self._request("GET", f"/posts/{post_id}?context=edit")
        assert isinstance(payload, dict)
        return WordPressPost.from_payload(payload)

    async def find_post_by_slug(self, slug: str, *, status: str = "any") -> WordPressPost | None:
        """按 slug 查询文章，用于超时/结果不确定时的幂等确认。"""
        if not slug:
            return None
        payload = await self._request(
            "GET", f"/posts?slug={slug}&status={status}&per_page=1&context=edit"
        )
        if not isinstance(payload, list) or not payload:
            return None
        return WordPressPost.from_payload(payload[0])


# ---------- 文本处理 ----------
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_MD_BOLD = re.compile(r"\*\*(.+?)\*\*")
_MD_ITALIC = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")
_MD_LIST = re.compile(r"^[-*]\s+(.*)$")


def to_html(body: str) -> str:
    """把内容正文转换为 WordPress 可接受的 HTML（已含 HTML 时原样返回）。"""
    text = (body or "").strip()
    if not text:
        return ""
    if re.search(r"<(p|h[1-6]|ul|ol|div|article)\b", text, re.I):
        return text
    html_parts: list[str] = []
    list_buffer: list[str] = []

    def flush_list() -> None:
        if list_buffer:
            html_parts.append("<ul>" + "".join(list_buffer) + "</ul>")
            list_buffer.clear()

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            flush_list()
            continue
        heading = _MD_HEADING.match(line)
        if heading:
            flush_list()
            level = len(heading.group(1))
            html_parts.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
            continue
        item = _MD_LIST.match(line.strip())
        if item:
            list_buffer.append(f"<li>{_inline(item.group(1))}</li>")
            continue
        flush_list()
        html_parts.append(f"<p>{_inline(line.strip())}</p>")
    flush_list()
    return "\n".join(html_parts)


def _inline(text: str) -> str:
    escaped = (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )
    escaped = _MD_BOLD.sub(r"<strong>\1</strong>", escaped)
    return _MD_ITALIC.sub(r"<em>\1</em>", escaped)


def plain_text(body: str, limit: int = 200) -> str:
    """提取摘要用纯文本（去 markdown 标记与 HTML 标签）。"""
    text = (body or "").strip()
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[#*_>`~\[\]()!]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def build_slug(title: str, *, suffix: str) -> str:
    """由标题生成 slug，并附加内容版本指纹，保证幂等与唯一。"""
    base = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")
    base = base[:60].strip("-") or "post"
    return f"{base}-{suffix[:12]}"


def validate_site_url_literal(site_url: str, *, allow_private: bool | None = None) -> str:
    """保存站点时的地址校验：协议/凭证/元数据地址 + 字面 IP 直接拒绝内网。

    域名在真正连接时由 SiteGuard.assert_safe 做 DNS 解析后的复核。
    """
    guard = SiteGuard(allow_private=allow_private)
    normalized = guard.normalize(site_url)
    host = (urlparse(normalized).hostname or "").lower().rstrip(".")
    if host in _METADATA_HOSTS:
        raise WordPressError(PublishErrorCode.SSRF_BLOCKED, "禁止访问云元数据地址")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return normalized
    guard.assert_ip_safe(host, host)
    return normalized

