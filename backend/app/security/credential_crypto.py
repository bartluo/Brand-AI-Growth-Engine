"""服务端凭证加密（P4-M07-WP1）。

设计目标：
- 发布站点凭证（WordPress Application Password）只以密文落库；
- 密钥来自环境变量 `PUBLISHING_CREDENTIAL_ENCRYPTION_KEY`，生产禁止默认值；
- 仅依赖标准库：HMAC-SHA256 计数器模式生成密钥流 + Encrypt-then-MAC 认证，
  篡改或密钥不匹配时解密失败（fail-closed），绝不返回残缺明文。

密文格式：``v1.<b64(nonce)>.<b64(ciphertext)>.<b64(tag)>``。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets

from app.core.config import settings

_VERSION = "v1"
_NONCE_BYTES = 16
_TAG_BYTES = 32
_DEV_KEY = "dev-insecure-publishing-credential-key-change-me"


class CredentialCryptoError(RuntimeError):
    """凭证加解密失败（密钥缺失、密文被篡改或格式非法）。"""


def _master_key() -> bytes:
    raw = (settings.publishing_credential_encryption_key or "").strip()
    if not raw:
        raise CredentialCryptoError("未配置 PUBLISHING_CREDENTIAL_ENCRYPTION_KEY")
    if settings.is_production and raw == _DEV_KEY:
        raise CredentialCryptoError("生产环境禁止使用默认凭证加密密钥")
    return raw.encode("utf-8")


def _subkeys() -> tuple[bytes, bytes]:
    master = _master_key()
    enc = hmac.new(master, b"publishing-credential/enc", hashlib.sha256).digest()
    mac = hmac.new(master, b"publishing-credential/mac", hashlib.sha256).digest()
    return enc, mac


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    blocks: list[bytes] = []
    counter = 0
    while sum(len(b) for b in blocks) < length:
        blocks.append(
            hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        )
        counter += 1
    return b"".join(blocks)[:length]


def encrypt_secret(plaintext: str) -> str:
    """加密凭证明文，返回可安全落库的字符串。"""
    if plaintext is None or plaintext == "":
        raise CredentialCryptoError("凭证明文不能为空")
    enc_key, mac_key = _subkeys()
    nonce = secrets.token_bytes(_NONCE_BYTES)
    data = plaintext.encode("utf-8")
    stream = _keystream(enc_key, nonce, len(data))
    ciphertext = bytes(a ^ b for a, b in zip(data, stream))
    tag = hmac.new(mac_key, _VERSION.encode() + nonce + ciphertext, hashlib.sha256).digest()
    return ".".join([
        _VERSION,
        base64.urlsafe_b64encode(nonce).decode(),
        base64.urlsafe_b64encode(ciphertext).decode(),
        base64.urlsafe_b64encode(tag).decode(),
    ])


def decrypt_secret(token: str) -> str:
    """解密凭证；格式非法、被篡改或密钥不匹配时抛 CredentialCryptoError。"""
    if not token or not isinstance(token, str):
        raise CredentialCryptoError("密文为空")
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != _VERSION:
        raise CredentialCryptoError("密文格式非法")
    enc_key, mac_key = _subkeys()
    try:
        nonce = base64.urlsafe_b64decode(parts[1].encode())
        ciphertext = base64.urlsafe_b64decode(parts[2].encode())
        tag = base64.urlsafe_b64decode(parts[3].encode())
    except (ValueError, TypeError) as exc:  # pragma: no cover - 防御性分支
        raise CredentialCryptoError("密文编码非法") from exc
    if len(nonce) != _NONCE_BYTES or len(tag) != _TAG_BYTES:
        raise CredentialCryptoError("密文结构非法")
    expected = hmac.new(
        mac_key, _VERSION.encode() + nonce + ciphertext, hashlib.sha256
    ).digest()
    if not hmac.compare_digest(expected, tag):
        raise CredentialCryptoError("密文校验失败（可能被篡改或密钥已更换）")
    stream = _keystream(enc_key, nonce, len(ciphertext))
    return bytes(a ^ b for a, b in zip(ciphertext, stream)).decode("utf-8")


def credential_fingerprint(plaintext: str) -> str:
    """凭证指纹（用于展示"已配置"与排查，不泄露凭证本身）。"""
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()[:12]


def generate_key() -> str:  # pragma: no cover - 供运维生成密钥使用
    return os.urandom(32).hex()
