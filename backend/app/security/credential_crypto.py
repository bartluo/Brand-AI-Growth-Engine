"""发布凭证 AES-256-GCM 加密；旧 v1 仅允许显式离线迁移。"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings

_VERSION = "aes256gcm"
_KEY_ID = "k1"
_AAD = f"{_VERSION}.{_KEY_ID}".encode("ascii")
_NONCE_BYTES = 12
_DEV_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="


class CredentialCryptoError(RuntimeError):
    """凭证加解密失败。"""


def _decode_key(raw: str) -> bytes:
    try:
        key = base64.b64decode(raw.translate(str.maketrans("-_", "+/")), validate=True)
        if len(key) != 32 or base64.urlsafe_b64encode(key).decode("ascii") != raw:
            raise ValueError("invalid key")
        return key
    except (ValueError, binascii.Error) as exc:
        raise CredentialCryptoError("PUBLISHING_CREDENTIAL_ENCRYPTION_KEY 必须是 32 字节 base64url 密钥") from exc


def _master_key() -> bytes:
    raw = settings.publishing_credential_encryption_key
    if settings.is_production and raw == _DEV_KEY:
        raise CredentialCryptoError("生产环境禁止使用默认凭证加密密钥")
    return _decode_key(raw)


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def _decode(data: str) -> bytes:
    try:
        result = base64.b64decode(data.translate(str.maketrans("-_", "+/")), validate=True)
        if _encode(result) != data:
            raise ValueError("noncanonical encoding")
        return result
    except (ValueError, binascii.Error) as exc:
        raise CredentialCryptoError("密文编码非法") from exc


def encrypt_secret(plaintext: str) -> str:
    """加密凭证明文，返回可落库的字符串。"""
    if not plaintext:
        raise CredentialCryptoError("凭证明文不能为空")
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(_master_key()).encrypt(nonce, plaintext.encode("utf-8"), _AAD)
    return ".".join((_VERSION, _KEY_ID, _encode(nonce), _encode(ciphertext)))


def decrypt_secret(token: str) -> str:
    """仅解密 AES-GCM 格式；旧格式必须离线显式迁移。"""
    if not isinstance(token, str) or not token:
        raise CredentialCryptoError("密文为空")
    if token.startswith("v1."):
        raise CredentialCryptoError("旧 v1 密文不支持自动解密；运维需持原密钥执行离线迁移")
    parts = token.split(".")
    if len(parts) != 4 or parts[:2] != [_VERSION, _KEY_ID]:
        raise CredentialCryptoError("密文格式非法")
    nonce, ciphertext = _decode(parts[2]), _decode(parts[3])
    if len(nonce) != _NONCE_BYTES or len(ciphertext) < 16:
        raise CredentialCryptoError("密文结构非法")
    try:
        return AESGCM(_master_key()).decrypt(nonce, ciphertext, _AAD).decode("utf-8")
    except (InvalidTag, UnicodeDecodeError) as exc:
        raise CredentialCryptoError("密文校验失败（可能被篡改或密钥已更换）") from exc


def migrate_v1_secret(token: str, legacy_key: str) -> str:
    """仅供运维显式离线调用：以原始 v1 密钥解密并用当前 AES-GCM 密钥重加密。"""
    parts = token.split(".") if isinstance(token, str) else []
    if len(parts) != 4 or parts[0] != "v1" or not legacy_key:
        raise CredentialCryptoError("旧密文格式或原密钥非法")
    try:
        nonce, ciphertext, tag = (
            base64.urlsafe_b64decode(part.encode("ascii")) for part in parts[1:]
        )
    except (ValueError, UnicodeEncodeError, binascii.Error) as exc:
        raise CredentialCryptoError("旧密文编码非法") from exc
    if len(nonce) != 16 or len(tag) != 32:
        raise CredentialCryptoError("旧密文结构非法")
    master = legacy_key.encode("utf-8")
    enc_key = hmac.new(master, b"publishing-credential/enc", hashlib.sha256).digest()
    mac_key = hmac.new(master, b"publishing-credential/mac", hashlib.sha256).digest()
    expected = hmac.new(mac_key, b"v1" + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, tag):
        raise CredentialCryptoError("旧密文校验失败（原密钥不匹配或密文被篡改）")
    stream = b"".join(
        hmac.new(enc_key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        for counter in range((len(ciphertext) + 31) // 32)
    )
    try:
        plaintext = bytes(a ^ b for a, b in zip(ciphertext, stream)).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CredentialCryptoError("旧密文解码失败") from exc
    return encrypt_secret(plaintext)


def credential_fingerprint(plaintext: str) -> str:
    """凭证指纹。"""
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()[:12]


def generate_key() -> str:
    """生成 32 字节 base64url 密钥。"""
    return _encode(os.urandom(32))
