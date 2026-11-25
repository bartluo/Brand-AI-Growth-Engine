"""SSRF 防护测试。"""
import pytest

from app.audits.ssrf import assert_url_allowed, build_scope
from app.core.config import settings
from app.core.exceptions import ValidationError


def test_scope_rejects_bad_scheme_and_depth() -> None:
    with pytest.raises(ValidationError):
        build_scope("ftp://example.com", 1, 10)
    with pytest.raises(ValidationError):
        build_scope("https://example.com", 9, 10)


def test_cross_domain_rejected() -> None:
    scope = build_scope("https://brand.example/", 1, 10)
    with pytest.raises(ValidationError):
        assert_url_allowed("https://evil.example/x", scope)


def test_private_ip_blocked_by_default(monkeypatch) -> None:
    monkeypatch.setattr(settings, "audit_allow_private", False)
    from app.audits.ssrf import CrawlScope

    local = CrawlScope("127.0.0.1", {"127.0.0.1"}, 0, 1)
    with pytest.raises(ValidationError):
        assert_url_allowed("http://127.0.0.1/", local)


def test_private_ip_allowed_in_dev_mode(monkeypatch) -> None:
    monkeypatch.setattr(settings, "audit_allow_private", True)
    from app.audits.ssrf import CrawlScope

    local = CrawlScope("127.0.0.1", {"127.0.0.1"}, 0, 1)
    assert assert_url_allowed("http://127.0.0.1:8765/index.html", local) == "127.0.0.1"
