"""阶段 9 共享 HTTP 客户端：自动携带 API Key（来自环境变量 BAGE_API_KEY）。"""
from __future__ import annotations

import os

import httpx

BASE = os.environ.get("BAGE_BASE_URL", "http://127.0.0.1:8000")


def auth_client() -> httpx.Client:
    key = os.environ.get("BAGE_API_KEY", "")
    headers = {"X-API-Key": key} if key else {}
    return httpx.Client(base_url=BASE, timeout=60, headers=headers)
