"""P4-M35：外部 Webhook（n8n 回调等）签名 + nonce 防重放认证。

n8n 回调不再借用普通用户/API Key 权限，改用独立 webhook secret 的 HMAC 签名：
  - 请求头 X-BAGE-Signature: sha256=hex(HMAC-SHA256(secret, timestamp.nonce.body))
  - X-BAGE-Timestamp: Unix 秒；与服务器时钟偏差 > 300s 拒绝
  - X-BAGE-Nonce: 随机值；DB 单次消费（跨实例防重放）
生产强制 N8N_WEBHOOK_SECRET 非空；缺失时回调拒绝（fail-closed）。
"""
from __future__ import annotations

import hashlib
import hmac
import time
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import WebhookNonce

# 与服务器最大允许时钟偏差（秒）
MAX_CLOCK_SKEW_SECONDS = 300
# nonce 有效期（秒）
NONCE_TTL_SECONDS = 600


def webhook_secret_configured() -> bool:
    return bool(settings.n8n_webhook_secret)


async def verify_webhook_dep(request: Request) -> None:
    """FastAPI 依赖：验证 n8n 回调 HMAC 签名 + nonce（fail-closed）。

    作为依赖注入后进入端点依赖树，便于静态权限扫描识别该端点的认证守卫。
    """
    raw_body = await request.body()
    verify_webhook_signature(request, raw_body)


# 端点守卫标记：静态权限扫描（stage16_1）据此识别「独立 HMAC 认证守卫」端点。
verify_webhook_dep.guard = ("hmac",)  # type: ignore[attr-defined]


def verify_webhook_signature(request: Request, body: bytes) -> None:
    """验证 n8n 回调 HMAC 签名 + timestamp + nonce 单次消费。

    fail-closed：Secret 缺失、签名错、时钟偏差大、nonce 重放 → 403/401。
    """
    secret = settings.n8n_webhook_secret
    if not secret:
        raise HTTPException(status_code=403, detail="n8n webhook 未配置签名密钥，拒绝回调")

    signature = request.headers.get("x-bage-signature", "")
    timestamp = request.headers.get("x-bage-timestamp", "")
    nonce = request.headers.get("x-bage-nonce", "")

    if not signature or not timestamp or not nonce:
        raise HTTPException(status_code=401, detail="缺少 n8n 回调签名头")

    # 时间窗检查（防重放窗口）
    try:
        ts = int(timestamp)
    except ValueError:
        raise HTTPException(status_code=401, detail="timestamp 非法")
    now = time.time()
    if abs(now - ts) > MAX_CLOCK_SKEW_SECONDS:
        raise HTTPException(status_code=401, detail="回调时间戳超出允许偏差")

    # HMAC 签名验证：secret over timestamp.nonce.body
    expected = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.{nonce}.".encode() + body,
        hashlib.sha256,
    ).hexdigest()
    provided = signature.removeprefix("sha256=")
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="n8n 回调签名校验失败")

    # nonce 单次消费（DB 唯一约束，跨实例防重放）
    with SessionLocal() as db:
        existing = db.query(WebhookNonce).filter(
            WebhookNonce.channel == "n8n",
            WebhookNonce.nonce == nonce,
        ).first()
        if existing is not None:
            raise HTTPException(status_code=409, detail="n8n 回调 nonce 已消费（疑似重放）")
        db.add(WebhookNonce(
            channel="n8n",
            nonce=nonce,
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=NONCE_TTL_SECONDS),
        ))
        db.commit()
