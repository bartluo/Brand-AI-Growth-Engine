"""页面 URL 规范化与匹配键计算。

目标：让同一页面的不同书写形式归一到同一个匹配键，避免重复统计：
- 协议差异（http/https）归一；
- 主机小写、去默认端口；
- 路径尾斜杠归一（根路径除外）；
- 去掉营销跟踪参数（utm_*/gclid/fbclid/msclkid）与片段；
- 其余查询参数排序，保证参数顺序不影响匹配。

规范化只用于"匹配"，原始 URL 仍原样保存，便于人工核对。
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit, urlunsplit

TRACKING_PARAM_PREFIXES = ("utm_",)
TRACKING_PARAMS = frozenset({"gclid", "fbclid", "msclkid", "yclid", "igshid"})

MAX_URL_LENGTH = 2000


class InvalidUrlError(ValueError):
    """URL 非法（协议、主机或格式不合法）。"""


def _strip_default_port(host: str) -> str:
    lowered = host.lower()
    if lowered.endswith(":80") or lowered.endswith(":443"):
        return lowered.rsplit(":", 1)[0]
    return lowered


def is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    return lowered in TRACKING_PARAMS or lowered.startswith(TRACKING_PARAM_PREFIXES)


def validate_url(url: str) -> str:
    """校验并返回去空白的原始 URL；非法时抛 InvalidUrlError。"""
    if not isinstance(url, str):
        raise InvalidUrlError("URL 必须是字符串")
    value = url.strip()
    if not value:
        raise InvalidUrlError("URL 不能为空")
    if len(value) > MAX_URL_LENGTH:
        raise InvalidUrlError("URL 长度超出限制")
    if any(ch.isspace() or ord(ch) < 0x20 for ch in value):
        raise InvalidUrlError("URL 不允许包含空白或控制字符")
    if "\\" in value:
        raise InvalidUrlError("URL 不允许包含反斜杠")
    try:
        parts = urlsplit(value)
    except ValueError as exc:
        raise InvalidUrlError("URL 解析失败") from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise InvalidUrlError("仅支持 http/https 页面地址")
    if not parts.hostname:
        raise InvalidUrlError("URL 缺少主机名")
    if parts.username or parts.password:
        raise InvalidUrlError("URL 不允许包含用户信息")
    try:
        parts.port
    except ValueError as exc:
        raise InvalidUrlError("URL 端口非法") from exc
    return value


def normalize_url(url: str) -> str:
    """返回用于跨数据源匹配的规范化 URL 键。"""
    value = validate_url(url)
    parts = urlsplit(value)
    host = _strip_default_port(parts.netloc.split("@")[-1])
    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"
    pairs = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if not is_tracking_param(key)
    ]
    pairs.sort(key=lambda item: (item[0], item[1]))
    query = "&".join(f"{key}={val}" for key, val in pairs)
    return urlunsplit(("https", host, path, query, ""))


def page_key_from_path(page_path: str) -> str:
    """把 GA4 的 pagePath（只有路径）转成可匹配的规范化键。

    GA4 的 pagePath 不含主机名，因此这里只能产出"路径键"；
    与 Search Console 页面 URL 匹配时按 path+query 比较。
    """
    if not isinstance(page_path, str):
        return ""
    raw = page_path.strip()
    if not raw:
        return ""
    if raw.startswith("http://") or raw.startswith("https://"):
        try:
            return normalize_url(raw)
        except InvalidUrlError:
            return ""
    path, _, query = raw.partition("?")
    if not path.startswith("/"):
        path = "/" + path
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"
    pairs = [
        (key, val)
        for key, val in parse_qsl(query, keep_blank_values=True)
        if not is_tracking_param(key)
    ]
    pairs.sort(key=lambda item: (item[0], item[1]))
    suffix = "&".join(f"{key}={val}" for key, val in pairs)
    return f"{path}?{suffix}" if suffix else path


def path_key_of_normalized(normalized_url: str) -> str:
    """从规范化 URL 提取 path(+query) 键，用于和 GA4 pagePath 对齐。"""
    try:
        parts = urlsplit(normalized_url)
    except ValueError:
        return ""
    path = parts.path or "/"
    return f"{path}?{parts.query}" if parts.query else path
