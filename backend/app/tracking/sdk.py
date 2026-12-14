"""P4-M14 追踪 SDK 资源与安装代码。

SDK 源码随应用一起发布（`app/tracking/tracker.js`），通过
`GET /api/v1/tracking/sdk.js` 提供，站点只需一行 script 即可安装，不需要改造业务架构。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def sdk_source() -> str:
    path = Path(__file__).with_name("tracker.js")
    return path.read_text(encoding="utf-8")


def snippet(tracking_key: str, api_base: str = "") -> str:
    """生成可复制的嵌入代码（绝对地址，便于外部站点直接使用）。"""
    base = (api_base or "").rstrip("/")
    src = f"{base}/api/v1/tracking/sdk.js" if base else "/api/v1/tracking/sdk.js"
    return (
        f'<script async src="{src}" data-tracking-key="{tracking_key}"></script>'
    )


def install_doc(tracking_key: str, api_base: str = "") -> dict[str, str]:
    """安装说明：只描述真实可用的接口，不承诺未实现的能力。"""
    return {
        "snippet": snippet(tracking_key, api_base),
        "page_view": "SDK 安装后自动上报 page_view 与 session_start，无需额外代码。",
        "custom_event": "BageTracker.track('signup_click', {plan: 'pro'});",
        "conversion": "BageTracker.conversion('signup', {plan: 'pro'}, 199);",
        "consent": (
            "站点需要在用户同意后再启用追踪时："
            "在嵌入标签上加 data-require-consent=\"true\"，用户同意后调用 BageTracker.consent('granted')。"
        ),
        "reset": "BageTracker.reset() 会清除本地匿名 visitor/session 标识。",
        "privacy": (
            "SDK 不采集密码、表单内容、支付信息、证件号或完整 IP，也不做设备指纹；"
            "tracking key 是公开标识，不承担任何认证作用。"
        ),
    }
