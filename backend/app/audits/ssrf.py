"""SSRF 防护：URL 校验、域名白名单、私网/保留地址拦截。

规则：
1. 仅允许 http/https；
2. 抓取范围锁定入口 URL 的注册域名及其子域；
3. DNS 解析后若命中环回/私网/链路本地/保留地址，直接拒绝；
4. 禁止非标准端口以外的重定向到外部域（重定向前再次校验）。
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

from app.core.config import settings
from app.core.exceptions import ValidationError


@dataclass(frozen=True)
class CrawlScope:
    root_domain: str
    allowed_hosts: set[str]
    max_depth: int
    max_pages: int


def registered_domain(host: str) -> str:
    """轻量注册域判断：取主机名最后两段（足够覆盖 .com/.cn 等常见后缀）。"""
    host = host.lower().strip(".")
    parts = host.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return host


def build_scope(entry_url: str, max_depth: int, max_pages: int) -> CrawlScope:
    parsed = urlparse(entry_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValidationError("入口 URL 必须是合法的 http/https 地址")
    if max_depth < 0 or max_depth > 3:
        raise ValidationError("抓取深度仅允许 0–3")
    if not 1 <= max_pages <= 50:
        raise ValidationError("单次抓取页数仅允许 1–50")
    host = parsed.hostname.lower()
    root = registered_domain(host)
    return CrawlScope(root_domain=root, allowed_hosts={host, f"www.{host}"},
                      max_depth=max_depth, max_pages=max_pages)


def _resolve_public_ips(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise ValidationError(f"域名无法解析: {host}") from exc
    ips = [ipaddress.ip_address(info[4][0]) for info in infos]
    def _forbidden(ip) -> bool:
        # 链路本地（含 169.254.169.254 云元数据地址）任何模式下都禁止
        if ip.is_link_local:
            return True
        if settings.audit_allow_private:
            return ip.is_multicast or ip.is_unspecified
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved

    blocked = [str(ip) for ip in ips if _forbidden(ip)]
    if blocked:
        raise ValidationError(f"目标解析到禁止访问的地址: {', '.join(sorted(set(blocked)))}")
    return ips


def assert_url_allowed(url: str, scope: CrawlScope) -> str:
    """校验 URL，返回规范化主机名；任何越界或危险地址都抛业务异常。"""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValidationError(f"非法 URL: {url}")
    host = parsed.hostname.lower()
    if registered_domain(host) != scope.root_domain and host not in scope.allowed_hosts:
        raise ValidationError(f"URL 超出授权抓取域名范围: {host}（根域 {scope.root_domain}）")
    # 主机名本身是 IP 字面量时直接判定
    try:
        ip = ipaddress.ip_address(host)
        forbidden = (
            (ip.is_multicast or ip.is_unspecified or ip.is_link_local)
            if settings.audit_allow_private
            else (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved)
        )
        if forbidden:
            raise ValidationError(f"禁止访问内网/保留地址: {host}")
    except ValueError:
        _resolve_public_ips(host)
    return host
