"""WordPress 网络边界与重定向安全回归测试（无数据库）。"""
import asyncio
import socket

import httpx
import pytest

from app.adapters.publishing.wordpress import (
    PublishErrorCode, SiteGuard, WordPressClient, WordPressError,
    _GuardedNetworkBackend,
)


def _dns(monkeypatch, addresses):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 0))
        for ip in addresses
    ])


def test_mixed_ip_and_ipv6(monkeypatch):
    _dns(monkeypatch, ["8.8.8.8", "::1"])
    with pytest.raises(WordPressError) as err:
        SiteGuard(allow_private=False).assert_safe("https://wp.example.com")
    assert err.value.code == PublishErrorCode.SSRF_BLOCKED


@pytest.mark.parametrize("location", [
    "https://other.example.com/posts", "http://wp.example.com/posts",
    "https://wp.example.com:444/posts", "https://user:pass@wp.example.com/posts",
    "//other.example.com/posts", "//wp.example.com:444/posts",
    "http://127.0.0.1/private", "http://10.0.0.1/private",
    "http://169.254.169.254/latest", "https://[fd00:ec2::254]/latest",
])
def test_redirect_does_not_leak_auth(monkeypatch, location):
    _dns(monkeypatch, ["8.8.8.8"])
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={"Location": location})

    async def run():
        async with WordPressClient("https://wp.example.com", "editor", "secret",
                                   transport=httpx.MockTransport(handler)) as wp:
            with pytest.raises(WordPressError) as err:
                await wp.test_connection()
            assert err.value.code == PublishErrorCode.SSRF_BLOCKED

    asyncio.run(run())
    assert len(requests) == 1
    assert requests[0].headers["Authorization"].startswith("Basic ")


def test_same_origin_redirect_rechecks_dns(monkeypatch):
    calls = 0

    def resolve(*args, **kwargs):
        nonlocal calls
        calls += 1
        ip = "8.8.8.8" if calls == 1 else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 0))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(302, headers={"Location": "/next"})

    async def run():
        async with WordPressClient("https://wp.example.com", "u", "p",
                                   transport=httpx.MockTransport(handler)) as wp:
            with pytest.raises(WordPressError) as err:
                await wp.test_connection()
            assert err.value.code == PublishErrorCode.SSRF_BLOCKED

    asyncio.run(run())
    assert len(seen) == 1


def test_connect_uses_validated_ip_and_rejects_peer_mismatch(monkeypatch):
    _dns(monkeypatch, ["8.8.8.8"])
    class Stream:
        closed = False
        def get_extra_info(self, name):
            return ("1.1.1.1", 443)
        async def aclose(self):
            self.closed = True

    stream = Stream()
    addresses = []

    async def connect(host, port, **kwargs):
        addresses.append((host, port))
        return stream

    backend = _GuardedNetworkBackend(SiteGuard(allow_private=False), "wp.example.com")
    monkeypatch.setattr(backend._backend, "connect_tcp", connect)
    async def run():
        with pytest.raises(WordPressError) as err:
            await backend.connect_tcp("wp.example.com", 443)
        assert err.value.code == PublishErrorCode.SSRF_BLOCKED
    asyncio.run(run())
    assert addresses == [("8.8.8.8", 443)]
    assert stream.closed


def test_same_origin_redirect_keeps_auth(monkeypatch):
    _dns(monkeypatch, ["8.8.8.8"])
    seen = []
    def handler(request):
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(302, headers={"Location": "https://wp.example.com:443/next"})
        return httpx.Response(200, json={"id": 1})
    async def run():
        async with WordPressClient("https://wp.example.com", "u", "p",
                                   transport=httpx.MockTransport(handler)) as wp:
            assert (await wp.test_connection())["ok"]
    asyncio.run(run())
    assert len(seen) == 2
    assert seen[0].headers["Authorization"] == seen[1].headers["Authorization"]


@pytest.mark.parametrize("blocked_ip", [
    "127.0.0.1", "::1", "10.1.2.3", "172.16.1.2", "192.168.1.2",
    "169.254.169.254", "fd00:ec2::254", "fe80::1", "240.0.0.1",
])
def test_connect_rechecks_dns_rebinding_before_dial(monkeypatch, blocked_ip):
    _dns(monkeypatch, [blocked_ip, "8.8.8.8"])
    backend = _GuardedNetworkBackend(SiteGuard(allow_private=False), "wp.example.com")
    async def run():
        with pytest.raises(WordPressError) as err:
            await backend.connect_tcp("wp.example.com", 443)
        assert err.value.code == PublishErrorCode.SSRF_BLOCKED
    asyncio.run(run())
