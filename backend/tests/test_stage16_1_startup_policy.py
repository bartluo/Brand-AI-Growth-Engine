"""阶段 16.1 L1 验收：生产环境 fail-closed 启动保护。

验证 validate_production()：
- 生产环境 RBAC_STRICT 缺失/false → 拒绝启动
- 生产环境 ENV_API_KEY_FULL_ACCESS=true → 拒绝启动
- 生产环境默认 JWT_SECRET → 拒绝启动
- 全部合规 → 通过
"""
from __future__ import annotations

import pytest

from app.core.config import get_settings


@pytest.fixture(autouse=True)
def _reset_env(monkeypatch):
    """把全局 settings 复位到已知生产配置，测试间互不污染。"""
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "jwt_secret", "test-prod-secret-0123456789abcdef")
    monkeypatch.setattr(settings, "require_api_key", True)
    monkeypatch.setattr(settings, "rbac_strict", True)
    monkeypatch.setattr(settings, "env_api_key_full_access", False)
    monkeypatch.setattr(settings, "cors_origins_raw", "https://app.example.com")
    # P1-10E-R1：队列签名密钥必须与 JWT 密钥独立且非默认值
    monkeypatch.setattr(
        settings, "queue_job_signing_secret", "test-prod-queue-secret-0123456789abcdef"
    )
    monkeypatch.setattr(settings, "queue_job_ttl_seconds", 1800)
    # 数据库密码与运行环境解耦：本文件只验证启动策略，不依赖本地 .env 的 dev 密码
    monkeypatch.setattr(settings, "postgres_password", "Str0ngP@ssw0rd!2026")
    # R1（P1）：生产 Redis 必须带密码（redis://:密码@host:port，禁止无鉴权）
    monkeypatch.setattr(settings, "redis_url", "redis://:Str0ngRedis!2026@127.0.0.1:6379/0")
    # P4-M07-WP1：站点应用密码加密密钥必须独立且非默认值；生产禁止发布到内网
    monkeypatch.setattr(
        settings, "publishing_credential_encryption_key",
        "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE=",
    )
    monkeypatch.setattr(settings, "publishing_allow_private", False)
    # P4-M35：系统身份私钥与 n8n webhook 密钥是新增生产必填项（fail-closed）
    monkeypatch.setattr(
        settings, "system_identity_private_key",
        "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    )
    monkeypatch.setattr(settings, "jwt_revocation_enabled", True)
    monkeypatch.setattr(settings, "n8n_webhook_secret", "test-prod-n8n-webhook-secret")
    # P4-M35：系统身份签发主体与操作 scope 是新增生产必填项（scope 默认拒绝）
    monkeypatch.setattr(settings, "system_identity_subject", "bage-internal-orchestrator")
    monkeypatch.setattr(settings, "system_identity_operations", "worker.execute,growth.step.execute")
    yield


settings = get_settings()


def test_production_compliant_passes() -> None:
    assert settings.validate_production() == []


def test_production_rbac_strict_false_rejected(monkeypatch) -> None:
    monkeypatch.setattr(settings, "rbac_strict", False)
    errors = settings.validate_production()
    assert any("RBAC_STRICT" in e for e in errors)


def test_production_env_key_full_access_rejected(monkeypatch) -> None:
    monkeypatch.setattr(settings, "env_api_key_full_access", True)
    errors = settings.validate_production()
    assert any("ENV_API_KEY_FULL_ACCESS" in e for e in errors)


def test_production_default_jwt_secret_rejected(monkeypatch) -> None:
    monkeypatch.setattr(settings, "jwt_secret", "dev-insecure-jwt-secret-change-me")
    errors = settings.validate_production()
    assert any("JWT_SECRET" in e for e in errors)


def test_production_require_api_key_off_rejected(monkeypatch) -> None:
    monkeypatch.setattr(settings, "require_api_key", False)
    errors = settings.validate_production()
    assert any("REQUIRE_API_KEY" in e for e in errors)


def test_production_missing_queue_signing_secret_rejected(monkeypatch) -> None:
    monkeypatch.setattr(settings, "queue_job_signing_secret", "")
    errors = settings.validate_production()
    assert any("QUEUE_JOB_SIGNING_SECRET" in e for e in errors)


def test_production_queue_secret_reusing_jwt_rejected(monkeypatch) -> None:
    monkeypatch.setattr(settings, "queue_job_signing_secret", settings.jwt_secret)
    errors = settings.validate_production()
    assert any("QUEUE_JOB_SIGNING_SECRET" in e for e in errors)


def test_non_production_skips_validation(monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_env", "dev")
    monkeypatch.setattr(settings, "rbac_strict", False)  # dev 允许宽松
    monkeypatch.setattr(settings, "env_api_key_full_access", True)  # dev 允许（默认收敛开关）
    assert settings.validate_production() == []


def test_production_default_publishing_key_rejected(monkeypatch) -> None:
    """P4-M07-WP1：发布凭证加密密钥保留默认值/空值时生产拒绝启动。"""
    monkeypatch.setattr(
        settings, "publishing_credential_encryption_key",
        "dev-insecure-publishing-credential-key-change-me",
    )
    errors = settings.validate_production()
    assert any("PUBLISHING_CREDENTIAL_ENCRYPTION_KEY" in e for e in errors)


def test_production_publishing_allow_private_rejected(monkeypatch) -> None:
    """P4-M07-WP1：生产允许发布到内网站点会绕过 SSRF 防护，拒绝启动。"""
    monkeypatch.setattr(settings, "publishing_allow_private", True)
    errors = settings.validate_production()
    assert any("PUBLISHING_ALLOW_PRIVATE" in e for e in errors)


def test_production_missing_system_identity_key_rejected(monkeypatch) -> None:
    """P4-M35：系统身份签发私钥缺失时生产拒绝启动（fail-closed）。"""
    monkeypatch.setattr(settings, "system_identity_private_key", "")
    errors = settings.validate_production()
    assert any("SYSTEM_IDENTITY_PRIVATE_KEY" in e for e in errors)


def test_production_missing_n8n_webhook_secret_rejected(monkeypatch) -> None:
    """P4-M35：n8n webhook 签名密钥缺失时生产拒绝启动（fail-closed）。"""
    monkeypatch.setattr(settings, "n8n_webhook_secret", "")
    errors = settings.validate_production()
    assert any("N8N_WEBHOOK_SECRET" in e for e in errors)


def test_production_jwt_revocation_disabled_rejected(monkeypatch) -> None:
    """P4-M35：JWT 吊销关闭时生产拒绝启动（fail-closed）。"""
    monkeypatch.setattr(settings, "jwt_revocation_enabled", False)
    errors = settings.validate_production()
    assert any("JWT_REVOCATION_ENABLED" in e for e in errors)


def test_production_missing_system_identity_subject_rejected(monkeypatch) -> None:
    """P4-M35：系统身份签发主体缺失时生产拒绝启动（身份不可由任意字符串决定）。"""
    monkeypatch.setattr(settings, "system_identity_subject", "")
    errors = settings.validate_production()
    assert any("SYSTEM_IDENTITY_SUBJECT" in e for e in errors)


def test_production_missing_system_identity_operations_rejected(monkeypatch) -> None:
    """P4-M35：系统身份操作 scope 为空时生产拒绝启动（scope 默认拒绝）。"""
    monkeypatch.setattr(settings, "system_identity_operations", "")
    errors = settings.validate_production()
    assert any("SYSTEM_IDENTITY_OPERATIONS" in e for e in errors)
