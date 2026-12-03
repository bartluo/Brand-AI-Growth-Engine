"""Stage 17 Wave 2.1 — 浏览器 E2E 共享助手（独立测试设施，不被应用代码引用）。

职责：
- 从环境变量读取测试凭据（禁止硬编码密码；缺省仅用本地一次性生成的测试口令）。
- 通过后端 HTTP API 自助注册/登录带 E2E 标识的测试账号、创建测试品牌、角色降级。
- 用应用同一 JWT secret 铸造"短寿命/已过期"的测试 token（仅本地测试库，不打印 secret/token）。
- 提供 Playwright 浏览器/上下文工厂与下载目录管理、网络监听、敏感信息脱敏。

安全红线：
- 不读取根 .env / frontend/.env.local 的内容；secret 仅在进程内用于签名，绝不落盘、不打印。
- 报告与日志中 token/cookie/密码一律脱敏。
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt

FRONTEND_BASE = os.environ.get("E2E_FRONTEND_BASE", "http://127.0.0.1:3000")
BACKEND_BASE = os.environ.get("E2E_BACKEND_BASE", "http://127.0.0.1:8000")

# 测试口令：优先取独立测试环境变量；否则用本地一次性随机口令（不写入任何文件/报告）。
_E2E_PASSWORD_ENV = "E2E_TEST_PASSWORD"
_RANDOM_SUFFIX = uuid.uuid4().hex[:10]
TEST_PASSWORD = os.environ.get(_E2E_PASSWORD_ENV) or f"E2e-{_RANDOM_SUFFIX}-pw"

RUN_TAG = time.strftime("%Y%m%d%H%M%S")
ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
DOWNLOAD_DIR = ARTIFACTS_DIR / "downloads"
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

# localStorage 键（与 frontend/src/lib/auth.ts 保持一致，只读引用，不修改业务代码）
LS_ACCESS = "bage.access_token"
LS_REFRESH = "bage.refresh_token"
LS_USER = "bage.user"
COOKIE_ACCESS = "bage_access"


# ---------------- HTTP 助手（urllib，零额外依赖） ----------------

def _do_http_once(method, url, data, token, headers) -> tuple[int, dict | str, dict]:
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read().decode("utf-8")
            ctype = r.headers.get("Content-Type", "")
            resp_headers = {k.lower(): v for k, v in r.headers.items()}
            return r.status, (json.loads(raw) if "application/json" in ctype else raw), resp_headers
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        resp_headers = {k.lower(): v for k, v in e.headers.items()}
        try:
            return e.code, json.loads(raw), resp_headers
        except json.JSONDecodeError:
            return e.code, raw, resp_headers


def http(method: str, path: str, body: dict | None = None,
         token: str | None = None, headers: dict | None = None,
         base: str | None = None) -> tuple[int, dict | str]:
    """带 429 退避重试的 HTTP 助手（仅测试设施层，不改后端限流策略）。

    全量 E2E 中无 brand_id 的注册/登录请求共享后端 anonymous 限流桶（60/min），
    连续套件运行可能撞 429。这里依据 Retry-After / rate_limit.reset 等待后重试，
    避免把基础设施限流误判成业务缺陷。
    """
    url = (base or BACKEND_BASE) + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    max_attempts = 6
    for attempt in range(max_attempts):
        code, payload, resp_headers = _do_http_once(method, url, data, token, headers)
        if code != 429 or attempt == max_attempts - 1:
            return code, payload
        wait_s = 6
        retry_after = resp_headers.get("retry-after")
        if retry_after and retry_after.isdigit():
            wait_s = int(retry_after) + 1
        elif isinstance(payload, dict) and isinstance(payload.get("rate_limit"), dict):
            reset = payload["rate_limit"].get("reset")
            if isinstance(reset, (int, float)):
                wait_s = int(reset) + 1
        time.sleep(max(1, min(wait_s, 65)))
    return code, payload


# ---------------- 测试数据工厂（全部带 E2E 标识） ----------------

def unique_username(prefix: str = "e2e") -> str:
    return f"{prefix}_{RUN_TAG}_{uuid.uuid4().hex[:8]}"


def register_user(org: bool = True) -> dict:
    """注册全新测试账号（注册即本组织 org_admin）。返回账号信息（不含可打印密码字段给报告）。"""
    uname = unique_username()
    email = f"{uname}@e2e.test.local"
    payload = {
        "username": uname,
        "email": email,
        "password": TEST_PASSWORD,
        "full_name": f"E2E Tester {uname[-6:]}",
    }
    if org:
        payload["org_name"] = f"E2E Org {RUN_TAG} {uname[-6:]}"
    code, data = http("POST", "/api/v1/auth/register", payload)
    if code != 200 or not isinstance(data, dict) or "access_token" not in data:
        raise RuntimeError(f"register failed status={code} body={_safe(data)}")
    return {
        "username": uname,
        "email": email,
        "password": TEST_PASSWORD,  # 进程内使用；禁止写入报告
        "access_token": data["access_token"],
        "refresh_token": data["refresh_token"],
        "org_name": payload.get("org_name"),
    }


def login(username: str, password: str) -> dict:
    code, data = http("POST", "/api/v1/auth/login",
                      {"username": username, "password": password})
    if code != 200 or not isinstance(data, dict):
        raise RuntimeError(f"login failed status={code} body={_safe(data)}")
    return data


def create_brand(token: str) -> dict:
    slug = f"e2e-brand-{RUN_TAG}-{uuid.uuid4().hex[:8]}"
    body = {
        "name": f"E2E Brand {slug[-8:]}",
        "slug": slug,
        "keywords": ["e2e", "stage17"],
        "contact": {},
        "social_links": {},
    }
    code, data = http("POST", "/api/v1/brands", body, token=token)
    if code not in (200, 201) or not isinstance(data, dict) or "id" not in data:
        raise RuntimeError(f"create_brand failed status={code} body={_safe(data)}")
    return data


def get_my_org_and_team(token: str) -> tuple[str, str]:
    code, orgs = http("GET", "/api/v1/rbac/organizations", token=token)
    if code != 200 or not isinstance(orgs, list) or not orgs:
        raise RuntimeError(f"list orgs failed status={code} body={_safe(orgs)}")
    org_id = orgs[0]["id"]
    code2, teams = http("GET", f"/api/v1/rbac/organizations/{org_id}/teams", token=token)
    if code2 != 200 or not isinstance(teams, list) or not teams:
        raise RuntimeError(f"list teams failed status={code2} body={_safe(teams)}")
    return org_id, teams[0]["id"]


def get_me(token: str) -> dict:
    """归一化 /auth/me：返回扁平的 user_id / org_id / role_code，屏蔽后端响应嵌套差异。"""
    code, data = http("GET", "/api/v1/auth/me", token=token)
    if code != 200 or not isinstance(data, dict) or "user" not in data:
        raise RuntimeError(f"me failed status={code} body={_safe(data)}")
    user = data["user"]
    org_roles = data.get("org_roles") or {}
    org_id = next(iter(org_roles.keys()), None)
    role_code = (data.get("roles") or [None])[0]
    return {
        "user_id": user["id"],
        "username": user.get("username"),
        "org_id": org_id,
        "role_code": role_code,
        "raw": data,
    }


def downgrade_to_viewer(admin_token: str, target_user_id: str, brand_id: str | None = None) -> None:
    """三层级降级：UserOrgMember + 默认团队 TeamMember + 品牌级 UserBrandPermission 都改为 viewer。

    依据 Resolver 对多层级角色取并集：建品牌时创建者被授予品牌级 brand_manager
    （brands.py L63-67），其角色含 report.export；只改组织/团队两层会残留该权限，
    导出端点仍返回 200。因此必须把品牌级直接授权一并降为 viewer。
    属测试数据操作，仅调用既有 RBAC upsert 端点，不修改 RBAC 矩阵/业务代码。
    """
    org_id, team_id = get_my_org_and_team(admin_token)
    code1, d1 = http("POST", f"/api/v1/rbac/organizations/{org_id}/members",
                     {"org_id": org_id, "user_id": target_user_id, "role_code": "viewer"},
                     token=admin_token)
    code2, d2 = http("POST", "/api/v1/rbac/teams/members",
                     {"team_id": team_id, "user_id": target_user_id, "role_code": "viewer"},
                     token=admin_token)
    code3 = 200
    d3: object = {"skipped": "no brand_id"}
    if brand_id:
        code3, d3 = http("POST", f"/api/v1/rbac/brands/{brand_id}/members",
                         {"brand_id": brand_id, "user_id": target_user_id, "role_code": "viewer"},
                         token=admin_token)
    if code1 != 200 or code2 != 200 or code3 != 200:
        raise RuntimeError(
            f"downgrade failed org={code1}:{_safe(d1)} team={code2}:{_safe(d2)} "
            f"brand={code3}:{_safe(d3)}")


# ---------------- 测试 token 铸造（复用应用配置，不打印 secret） ----------------

def _jwt_secret() -> str:
    # 延迟导入，确保读取的是后端进程同一套配置（本地 dev secret；进程内使用）
    from app.core.config import settings  # noqa: WPS433
    return settings.jwt_secret


def _jwt_algorithm() -> str:
    from app.core.config import settings
    return settings.jwt_algorithm


def mint_access_token(*, user_id: str, role_code: str = "org_admin",
                      brand_ids: list | None = None, org_id: str | None = None,
                      is_super_admin: bool = False,
                      expire_in_seconds: int | None = None,
                      expired_by_seconds: int = 0) -> str:
    """铸造测试 access token。

    expire_in_seconds：给定正数 → 短寿命 token（主动刷新测试）。
    expired_by_seconds>0：exp 设在过去 → 已过期 token（401 被动刷新测试）。
    """
    now = datetime.now(timezone.utc)
    if expired_by_seconds:
        exp = now - timedelta(seconds=expired_by_seconds)
    else:
        ttl = expire_in_seconds if expire_in_seconds is not None else 3600
        exp = now + timedelta(seconds=ttl)
    payload = {
        "sub": str(user_id),
        "type": "access",
        "role_code": role_code,
        "brand_ids": [str(b) for b in (brand_ids or [])],
        "org_id": str(org_id) if org_id else None,
        "org_role": role_code,
        "is_super_admin": is_super_admin,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, _jwt_secret(), algorithm=_jwt_algorithm())


# ---------------- 浏览器侧存储注入/读取 ----------------

def inject_auth(context, access_token: str, refresh_token: str | None = None) -> None:
    """把 token 注入 localStorage 与 middleware cookie（模拟 storeAuth 的存储形态）。"""
    context.add_cookies([{
        "name": COOKIE_ACCESS,
        "value": access_token,
        "domain": "127.0.0.1",
        "path": "/",
        "httpOnly": False,
        "secure": False,
        "sameSite": "Strict",
    }])
    # localStorage 需在页面上下文里写。
    # 注意：add_init_script 的字符串会被原样执行，必须是已立即调用的 IIFE；
    # 传 `() => {...}` 只会得到一个未调用的箭头函数表达式，根本不会执行。
    context.add_init_script(
        f"""(function() {{
            window.localStorage.setItem('{LS_ACCESS}', {json.dumps(access_token)});
            if ({json.dumps(refresh_token)} !== null) {{
                window.localStorage.setItem('{LS_REFRESH}', {json.dumps(refresh_token or '')});
            }}
        }})();"""
    )


def read_local_storage(page, key: str) -> str | None:
    return page.evaluate(f"() => window.localStorage.getItem({json.dumps(key)})")


def clear_browser_auth(context) -> None:
    context.clear_cookies()
    # localStorage 由每个 page 在导航后清理；这里只清 cookie，页面级清理交给具体用例


# ---------------- 脱敏 ----------------

_SENSITIVE_KEYS = ("access_token", "refresh_token", "password", "token", "secret",
                   "Authorization", "bage_access")


def _safe(obj) -> str:
    """把任意对象转字符串并脱敏敏感字段，用于日志/报告。"""
    text = json.dumps(obj, ensure_ascii=False, default=str) if not isinstance(obj, str) else obj
    import re
    for key in _SENSITIVE_KEYS:
        text = re.sub(rf'("{key}"\s*:\s*")[^"]*(")', r'\1***REDACTED***\2', text,
                      flags=re.IGNORECASE)
    # 裸 JWT 形态（header.payload.signature）
    text = re.sub(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "***JWT_REDACTED***", text)
    return text


def redact(text: str) -> str:
    return _safe(text)
