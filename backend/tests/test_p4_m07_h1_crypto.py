import base64
import hashlib
import hmac
import os

import pytest

from app.core.config import Settings
from app.security import credential_crypto as crypto


def test_roundtrip_format_and_tamper():
    token = crypto.encrypt_secret("凭证 secret")
    version, key_id, nonce, ciphertext = token.split(".")
    assert (version, key_id) == ("aes256gcm", "k1")
    assert len(base64.urlsafe_b64decode(nonce)) == 12
    assert len(base64.urlsafe_b64decode(ciphertext)) >= 16
    assert crypto.decrypt_secret(token) == "凭证 secret"
    with pytest.raises(crypto.CredentialCryptoError):
        crypto.decrypt_secret(token[:-3] + "AAA")
    with pytest.raises(crypto.CredentialCryptoError):
        crypto.decrypt_secret(token.replace(".k1.", ".k2."))


def test_nonce_tag_and_wrong_key(monkeypatch):
    key = crypto.generate_key()
    monkeypatch.setattr(crypto.settings, "publishing_credential_encryption_key", key)
    first = crypto.encrypt_secret("same secret")
    second = crypto.encrypt_secret("same secret")
    assert first.split(".")[2] != second.split(".")[2]
    parts = first.split(".")
    nonce = bytearray(base64.urlsafe_b64decode(parts[2]))
    nonce[0] ^= 1
    parts[2] = base64.urlsafe_b64encode(nonce).decode()
    with pytest.raises(crypto.CredentialCryptoError):
        crypto.decrypt_secret(".".join(parts))
    parts = first.split(".")
    cipher_and_tag = bytearray(base64.urlsafe_b64decode(parts[3]))
    cipher_and_tag[-1] ^= 1
    parts[3] = base64.urlsafe_b64encode(cipher_and_tag).decode()
    with pytest.raises(crypto.CredentialCryptoError):
        crypto.decrypt_secret(".".join(parts))
    monkeypatch.setattr(crypto.settings, "publishing_credential_encryption_key", crypto.generate_key())
    with pytest.raises(crypto.CredentialCryptoError):
        crypto.decrypt_secret(first)


def test_production_key_validation(monkeypatch):
    monkeypatch.setattr(crypto.settings, "app_env", "prod")
    key = crypto.generate_key()
    monkeypatch.setattr(crypto.settings, "publishing_credential_encryption_key", key)
    assert not any("PUBLISHING_CREDENTIAL_ENCRYPTION_KEY" in error for error in Settings(
        _env_file=None, app_env="prod", publishing_credential_encryption_key=key
    ).validate_production())
    for invalid in ("", "abc", "dev-insecure-publishing-credential-key-change-me", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="):
        config = Settings(_env_file=None, app_env="prod", publishing_credential_encryption_key=invalid)
        assert any("PUBLISHING_CREDENTIAL_ENCRYPTION_KEY" in error for error in config.validate_production())
        monkeypatch.setattr(crypto.settings, "publishing_credential_encryption_key", invalid)
        with pytest.raises(crypto.CredentialCryptoError):
            crypto.encrypt_secret("secret")


def test_v1_requires_explicit_migration(monkeypatch):
    monkeypatch.setattr(crypto.settings, "publishing_credential_encryption_key", crypto.generate_key())
    original_key = "old-secret-key"
    nonce = os.urandom(16)
    data = "legacy credential".encode()
    enc = hmac.new(original_key.encode(), b"publishing-credential/enc", hashlib.sha256).digest()
    mac = hmac.new(original_key.encode(), b"publishing-credential/mac", hashlib.sha256).digest()
    stream = hmac.new(enc, nonce + (0).to_bytes(8, "big"), hashlib.sha256).digest()
    ciphertext = bytes(a ^ b for a, b in zip(data, stream))
    tag = hmac.new(mac, b"v1" + nonce + ciphertext, hashlib.sha256).digest()
    token = ".".join(["v1"] + [base64.urlsafe_b64encode(item).decode() for item in (nonce, ciphertext, tag)])
    with pytest.raises(crypto.CredentialCryptoError, match="离线迁移"):
        crypto.decrypt_secret(token)
    with pytest.raises(crypto.CredentialCryptoError):
        crypto.migrate_v1_secret(token, "wrong-key")
    assert crypto.decrypt_secret(crypto.migrate_v1_secret(token, original_key)) == data.decode()
