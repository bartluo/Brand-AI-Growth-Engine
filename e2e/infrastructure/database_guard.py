"""Stage 17 / T4 / P3 / Phase 3D — E2E 数据库身份白名单与安全门禁。

独立模块，不 import 任何后端业务代码（app.*），因此不会触发后端 engine 在
import 期按根 .env 创建连接，也不会被后端默认值静默带回开发库 bage。

门禁分两层：
  1. 连接前纯函数校验 assert_identity()：基于进程实际解析出的连接参数，
     在任何 connect / migration / DML / DDL 之前判定，失败立即抛 GuardError。
  2. 连接后实证校验 verify_live_identity()：用受校验参数真实建连，查询
     current_database()/current_user/inet_server_addr()/inet_server_port()，
     证明物理连接目标与白名单一致（不能只凭环境变量名字判断安全）。

唯一允许的数据库名：bage_e2e。明确拒绝 bage / bage_ci / 空值 / 任意未知值。
所有输出经 redact_dsn() 脱敏，绝不打印密码。
"""
from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass
from urllib.parse import urlparse, unquote

# ---- 固定白名单常量（单一事实来源，不接受被环境变量放宽）----
ALLOWED_DB = "bage_e2e"
DENIED_DB = {"bage", "bage_ci"}
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
ALLOWED_PORTS = {5435}
ALLOWED_USER_PREFIX = "bage_e2e_"
DENIED_APP_ENV = {"production", "prod"}
# 开发 / 生产端口与库的硬阻断（开发库固定 5434/bage；生产 host 未知，见 UNKNOWN 记录）
DEV_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEV_PORTS = {5434, 5432}
# Phase 3D.2A：生产/外部数据库 host 显式拒绝清单的环境变量名（逗号分隔，可选）。
# 该清单只能增加拒绝、绝不增加放行；留空/未配置时返回空集合，保持既有 fail-closed 不变。
DENY_DB_HOSTS_ENV_VAR = "E2E_DENY_DB_HOSTS"


class GuardError(Exception):
    """门禁拒绝信号：必须在任何数据库写操作 / migration 之前终止流程。"""


@dataclass(frozen=True)
class DatabaseIdentity:
    user: str
    password: str
    host: str
    port: int
    db: str
    app_env: str

    def redacted(self) -> dict:
        """返回可安全打印的脱敏视图（密码永不出现）。"""
        return {
            "user": self.user,
            "password": "***REDACTED***",
            "host": self.host,
            "port": self.port,
            "db": self.db,
            "app_env": self.app_env,
        }

    def psycopg2_kwargs(self) -> dict:
        return {
            "user": self.user,
            "password": self.password,
            "host": self.host,
            "port": self.port,
            "dbname": self.db,
            "connect_timeout": 8,
        }


def redact_dsn(dsn: str) -> str:
    """脱敏 DSN/URL 中的密码段，用于日志与报告。"""
    if not isinstance(dsn, str):
        return "***REDACTED***"
    # postgresql://user:password@host:port/db
    out = re.sub(r"(://[^:/@\s]+:)[^@\s]+(@)", r"\1***REDACTED***\2", dsn)
    # keyword DSN: password=xxx
    out = re.sub(r"(password=)\S+", r"\1***REDACTED***", out, flags=re.IGNORECASE)
    return out


def _parse_dsn(dsn: str) -> dict:
    """解析 postgresql:// URL 或 keyword DSN，返回原始连接字段（含密码，仅进程内使用）。"""
    dsn = (dsn or "").strip()
    if not dsn:
        raise GuardError("数据库连接信息为空，无法解析")
    if "://" in dsn:
        parsed = urlparse(dsn)
        if not parsed.hostname:
            raise GuardError(f"DSN 缺少 host：{redact_dsn(dsn)}")
        return {
            "user": unquote(parsed.username or ""),
            "password": unquote(parsed.password or ""),
            "host": parsed.hostname,
            "port": parsed.port or 5432,
            "db": parsed.path.lstrip("/") or "",
        }
    # keyword DSN：key=value 空格分隔
    fields: dict[str, str] = {}
    for token in dsn.split():
        if "=" in token:
            k, v = token.split("=", 1)
            fields[k.strip().lower()] = v.strip()
    if "host" not in fields:
        raise GuardError(f"keyword DSN 缺少 host：{redact_dsn(dsn)}")
    return {
        "user": fields.get("user", ""),
        "password": fields.get("password", ""),
        "host": fields["host"],
        "port": int(fields.get("port", "5432")),
        "db": fields.get("dbname", fields.get("database", "")),
    }


def build_identity(
    *,
    user: str | None = None,
    password: str | None = None,
    host: str | None = None,
    port: int | str | None = None,
    db: str | None = None,
    app_env: str | None = None,
    env: dict | None = None,
) -> DatabaseIdentity:
    """从显式参数或进程环境变量构造连接身份（不读取根 .env、不 import 后端 settings）。

    环境变量名与 .env.e2e 对齐：E2E_POSTGRES_* 与 APP_ENV。
    """
    e = env if env is not None else os.environ
    user = user if user is not None else e.get("E2E_POSTGRES_USER", "")
    password = password if password is not None else e.get("E2E_POSTGRES_PASSWORD", "")
    host = host if host is not None else e.get("E2E_POSTGRES_HOST", "")
    port_raw = port if port is not None else e.get("E2E_POSTGRES_PORT", "")
    db = db if db is not None else e.get("E2E_POSTGRES_DB", "")
    app_env = app_env if app_env is not None else e.get("APP_ENV", "dev")
    try:
        port_int = int(str(port_raw)) if str(port_raw).strip() != "" else 0
    except (TypeError, ValueError):
        raise GuardError(f"端口无法解析：{port_raw!r}")
    return DatabaseIdentity(
        user=(user or "").strip(),
        password=password or "",
        host=(host or "").strip(),
        port=port_int,
        db=(db or "").strip(),
        app_env=(app_env or "dev").strip(),
    )


def build_identity_from_dsn(dsn: str, *, app_env: str | None = None,
                            env: dict | None = None) -> DatabaseIdentity:
    parts = _parse_dsn(dsn)
    return build_identity(
        user=parts["user"], password=parts["password"], host=parts["host"],
        port=parts["port"], db=parts["db"], app_env=app_env, env=env or {},
    )


def _is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.lower() in {"localhost"}


def _is_private_or_loopback(addr: str) -> bool:
    """判定服务端实证地址是否为本机回环或 RFC1918 私有地址（容器内网）。

    inet_server_addr()::text 可能返回带 CIDR 后缀的形态（如 172.28.0.3/32），
    先剥离 /nn 再解析；hostname 别名 localhost 直接放行。
    非私有/非回环的远端公网地址一律返回 False（fail-closed）。
    """
    raw = (addr or "").strip()
    if not raw:
        return False
    if raw.lower() == "localhost":
        return True
    ip_part = raw.split("/", 1)[0].strip()
    try:
        ip = ipaddress.ip_address(ip_part)
    except ValueError:
        return False
    return bool(ip.is_loopback or ip.is_private)


def parse_deny_db_hosts(raw: str | None) -> set[str]:
    """解析 E2E_DENY_DB_HOSTS 逗号分隔清单为小写归一化集合。

    规则：去除每项首尾空格；忽略空项；host 比较不区分大小写（统一小写）。
    空值/未配置/全是分隔符时返回空集合 —— 空集合语义是“不增加额外拒绝”，
    绝不表示关闭安全检查，既有白名单/库名/端口/用户/环境校验仍照常执行。
    """
    if not raw:
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _resolve_deny_hosts(deny_hosts: set[str] | None, env: dict | None) -> set[str]:
    """优先使用显式注入集合（便于单测/依赖注入）；否则从进程环境变量解析。"""
    if deny_hosts is not None:
        return {h.strip().lower() for h in deny_hosts if h and h.strip()}
    source = env if env is not None else os.environ
    return parse_deny_db_hosts(source.get(DENY_DB_HOSTS_ENV_VAR))


# ---- Phase 3D.2C：E2E_DENY_DB_HOSTS 配置状态显式分类（消除直接入口的隐式依赖）----
# 区分 5 种状态，避免“变量缺失被静默当成空集合”，同时不改变 parse_deny_db_hosts 的
# 既有解析语义（EMPTY / BLANK 仍解析为空集合 = 不增加额外 host 拒绝项）。
DENY_CONFIG_UNSET = "unset"          # 环境变量键不存在：正式 E2E 入口必须拒绝静默继续
DENY_CONFIG_EMPTY = "empty"          # 显式设置为空字符串：解析为空集合（不代表生产清单完整）
DENY_CONFIG_BLANK = "blank"          # 仅含逗号/空格：解析为空集合（同上，需独立可审计状态）
DENY_CONFIG_CONFIGURED = "configured"  # 含一个或多个合法 host
DENY_CONFIG_MALFORMED = "malformed"  # 存在但含无法识别为 host/token 的项：fail-closed

# 合法 host token：RFC1123 风格主机名（label 以字母数字开头/结尾、内含连字符）或 IP。
# 仅做形态校验，不做任何 DNS/连通性解析，也不内置任何真实生产端点。
_HOST_TOKEN_RE = re.compile(
    r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$"
)


def _is_valid_host_token(token: str) -> bool:
    """形态校验单个 host token（主机名或 IPv4/IPv6），不做网络解析。"""
    t = (token or "").strip().lower()
    if not t or any(ch.isspace() for ch in t):
        return False
    try:
        ipaddress.ip_address(t)
        return True
    except ValueError:
        pass
    return bool(_HOST_TOKEN_RE.match(t))


def classify_deny_db_hosts_config(raw: str | None, *, present: bool) -> dict:
    """对 E2E_DENY_DB_HOSTS 的原始配置做 5 态分类（纯函数，不读取进程环境）。

    返回 {"status", "hosts", "raw_present"}；hosts 为归一化后的小写集合。
    present 必须由调用方依据“环境变量键是否存在”传入，以区分 unset 与 empty。
    任何含非法 token 的非空配置一律判为 malformed（fail-closed），不静默丢弃。
    """
    if not present:
        return {"status": DENY_CONFIG_UNSET, "hosts": set(), "raw_present": False}
    if raw is None or raw == "":
        return {"status": DENY_CONFIG_EMPTY, "hosts": set(), "raw_present": True}
    tokens = [item.strip() for item in raw.split(",") if item.strip()]
    if not tokens:
        return {"status": DENY_CONFIG_BLANK, "hosts": set(), "raw_present": True}
    normalized = {t.lower() for t in tokens}
    if not all(_is_valid_host_token(t) for t in normalized):
        return {"status": DENY_CONFIG_MALFORMED, "hosts": normalized,
                "raw_present": True}
    return {"status": DENY_CONFIG_CONFIGURED, "hosts": normalized, "raw_present": True}


def require_e2e_deny_hosts_configured(env: dict | None = None) -> dict:
    """正式 E2E 数据库入口的连接前配置状态门禁（在 build_identity / connect 之前调用）。

    安全策略：
      - UNSET：变量键缺失 -> GuardError，禁止在配置状态未知时静默继续到数据库连接。
      - MALFORMED：含非法 host token -> GuardError（fail-closed，不猜测、不静默忽略）。
      - EMPTY / BLANK：保留既有“解析为空集合、不增加额外 host 拒绝项”的语义，放行但
        在返回结果中标注空集合不代表生产 host 清单完整（UNKNOWN-1 仍待运维权威来源）。
      - CONFIGURED：返回归一化 host 集合，随后由 assert_identity 统一执行显式拒绝。

    纯内存、不连接数据库、不读取根 .env；显式传入 env dict 时只依赖该 dict，
    便于单元测试与依赖注入，绝不强迫纯内存测试依赖开发机真实 .env.e2e。
    """
    source = env if env is not None else os.environ
    present = DENY_DB_HOSTS_ENV_VAR in source
    raw = source.get(DENY_DB_HOSTS_ENV_VAR)
    result = classify_deny_db_hosts_config(raw, present=present)
    status = result["status"]
    if status == DENY_CONFIG_UNSET:
        raise GuardError(
            f"环境变量 {DENY_DB_HOSTS_ENV_VAR} 未设置：正式 E2E 数据库入口要求显式声明其"
            f"配置状态后才能继续。请经 start_e2e_infra.ps1 注入 .env.e2e，或在受控环境显式"
            f"设置（可设为空字符串表示当前不增加额外 host 拒绝项，但这不代表生产清单完整）")
    if status == DENY_CONFIG_MALFORMED:
        raise GuardError(
            f"环境变量 {DENY_DB_HOSTS_ENV_VAR} 含无法识别的 host 条目，配置格式异常，"
            f"已在连接前拒绝（fail-closed）；请使用逗号分隔的合法主机名或 IP 地址")
    result["empty_list_note"] = (
        "空集合仅表示不增加额外 host 拒绝项，不代表生产 host 拒绝清单完整（UNKNOWN-1 待运维权威来源）"
        if status in (DENY_CONFIG_EMPTY, DENY_CONFIG_BLANK) else "")
    return result


def assert_identity(identity: DatabaseIdentity, *, deny_hosts: set[str] | None = None,
                    env: dict | None = None) -> None:
    """连接前白名单校验。任何一项不满足即抛 GuardError，禁止后续连接/写库。

    Phase 3D.2A：在所有白名单放行判断之前，先做 E2E_DENY_DB_HOSTS 显式拒绝。
    该清单只能增加拒绝、不能增加放行；即使 host 同时属于回环白名单，命中即拒绝，
    且拒绝发生在任何数据库连接建立之前。错误信息不含密码/连接串。
    """
    # 0) 生产/外部 host 显式拒绝（最高优先级，先于一切放行判断；空集合时为 no-op）
    resolved_deny = _resolve_deny_hosts(deny_hosts, env)
    host_norm = (identity.host or "").strip().lower()
    if resolved_deny and host_norm in resolved_deny:
        raise GuardError(
            f"数据库 host {identity.host!r} 命中生产/外部 host 显式拒绝清单"
            f"（{DENY_DB_HOSTS_ENV_VAR}），禁止 E2E 连接")

    problems: list[str] = []

    # 0) 生产阻断（fail-closed）
    if identity.app_env.lower() in DENIED_APP_ENV:
        problems.append(f"APP_ENV={identity.app_env!r} 属于生产环境，禁止 E2E 连接")

    # 1) 密码缺失
    if not identity.password:
        problems.append("数据库密码缺失（禁止空密码连接）")

    # 2) 用户名：必须是 E2E 专用用户前缀，且不得是开发/引导超管之外的非专用名
    if not identity.user:
        problems.append("数据库用户名为空")
    elif not identity.user.startswith(ALLOWED_USER_PREFIX):
        problems.append(
            f"数据库用户 {identity.user!r} 不是 E2E 专用用户（须以 {ALLOWED_USER_PREFIX!r} 开头）")

    # 3) 库名白名单：唯一 bage_e2e；拒绝 bage/bage_ci/空/未知
    if not identity.db:
        problems.append("数据库名称为空（禁止默认回退到 bage）")
    elif identity.db in DENIED_DB:
        problems.append(f"数据库名 {identity.db!r} 被明确拒绝（开发/CI 库不得用于 E2E）")
    elif identity.db != ALLOWED_DB:
        problems.append(f"数据库名 {identity.db!r} 不在白名单（唯一允许 {ALLOWED_DB!r}）")

    # 4) host：必须回环且为 E2E 专用地址；阻断开发/生产 host
    if not identity.host:
        problems.append("数据库 host 为空")
    elif not _is_loopback(identity.host):
        problems.append(f"数据库 host {identity.host!r} 非回环地址（疑似非本机/生产实例）")
    elif identity.host not in ALLOWED_HOSTS:
        problems.append(f"数据库 host {identity.host!r} 不在 E2E 白名单 {sorted(ALLOWED_HOSTS)}")

    # 5) 端口：必须是 E2E 专用 5435；阻断开发 5434/默认 5432
    if identity.port in DEV_PORTS:
        problems.append(f"数据库端口 {identity.port} 指向开发/默认实例，禁止 E2E 连接")
    elif identity.port not in ALLOWED_PORTS:
        problems.append(f"数据库端口 {identity.port} 不在 E2E 白名单 {sorted(ALLOWED_PORTS)}")

    if problems:
        raise GuardError("; ".join(problems))


def verify_live_identity(identity: DatabaseIdentity) -> dict:
    """连接后实证：真实建连并回读服务端身份，证明物理目标即 bage_e2e。

    调用前必须先通过 assert_identity。回读失败或与白名单不符即 GuardError。
    """
    assert_identity(identity)
    try:
        import psycopg2  # 延迟导入，保持纯门禁逻辑可在无驱动环境单测
    except ImportError as exc:  # pragma: no cover - 环境兜底
        raise GuardError(f"psycopg2 不可用，无法实证连接身份：{exc}")

    try:
        conn = psycopg2.connect(**identity.psycopg2_kwargs())
    except Exception as exc:  # 连接本身失败也要 fail-closed
        raise GuardError(f"无法建立 E2E 数据库连接：{redact_dsn(str(exc))}")

    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT current_database(), current_user, "
                "inet_server_addr()::text, inet_server_port(), current_setting('is_superuser')"
            )
            live_db, live_user, live_host, live_port, is_super = cur.fetchone()
    finally:
        conn.close()

    # 说明：主机侧 E2E 端口 5435 已在 assert_identity 白名单强制；连接经 Docker
    # 端口映射进入容器后，inet_server_port() 返回的是容器内部 5432（预期行为），
    # 故实证层不再以服务端内部端口判定主机端口，改以库名 + 专用账号 + 回环地址实证。
    evidence = {
        "current_database": live_db,
        "current_user": live_user,
        "server_addr": live_host,
        "server_internal_port": live_port,
        "host_connect_port": identity.port,
        "is_superuser": is_super == "on" or is_super is True,
    }
    if live_db != ALLOWED_DB:
        raise GuardError(f"实证库名 {live_db!r} != 白名单 {ALLOWED_DB!r}：{evidence}")
    if identity.port not in ALLOWED_PORTS:
        raise GuardError(f"主机连接端口 {identity.port} 非 E2E 白名单端口：{evidence}")
    if not str(live_user).startswith(ALLOWED_USER_PREFIX):
        raise GuardError(f"实证账号 {live_user!r} 非 E2E 专用用户：{evidence}")
    # 服务端地址必须是容器/回环私有地址，证明连接落在本机独立容器而非远端实例
    if live_host and not _is_private_or_loopback(str(live_host)):
        raise GuardError(f"实证服务地址 {live_host!r} 非本机/私有地址，疑似远端实例：{evidence}")
    return evidence


ALLOWED_REDIS_PORTS = {6381}
DENIED_REDIS_PORTS = {6380, 6379}


def assert_redis_url(redis_url: str) -> dict:
    """Redis 实例门禁：仅允许回环 E2E 专用端口 6381，拒绝开发 6380/默认 6379/非回环。

    不连接 Redis（连接实证由 verify_e2e_infra.py 完成）；仅解析 URL 身份。
    密码仅用于解析，不回显。
    """
    url = (redis_url or "").strip()
    if not url:
        raise GuardError("Redis URL 为空")
    parsed = urlparse(url)
    if parsed.scheme not in {"redis", "rediss"}:
        raise GuardError(f"Redis URL scheme 非法：{parsed.scheme!r}")
    host = parsed.hostname or ""
    if not host:
        raise GuardError("Redis URL 缺少 host")
    if not _is_loopback(host):
        raise GuardError(f"Redis host {host!r} 非回环地址（疑似非本机/生产实例）")
    if host not in ALLOWED_HOSTS:
        raise GuardError(f"Redis host {host!r} 不在 E2E 白名单 {sorted(ALLOWED_HOSTS)}")
    port = parsed.port or 6379
    if port in DENIED_REDIS_PORTS:
        raise GuardError(f"Redis 端口 {port} 指向开发/默认实例，禁止 E2E 连接")
    if port not in ALLOWED_REDIS_PORTS:
        raise GuardError(f"Redis 端口 {port} 不在 E2E 白名单 {sorted(ALLOWED_REDIS_PORTS)}")
    return {"redis_host": host, "redis_port": port, "redis_password": "***REDACTED***",
            "redis_db": (parsed.path.lstrip("/") or "0")}


def guard_or_raise(identity: DatabaseIdentity, *, live: bool = False) -> dict:
    """便捷入口：先静态门禁，按需再实证。返回脱敏后的身份/实证字典。"""
    assert_identity(identity)
    result = {"identity": identity.redacted(), "static_guard": "PASS"}
    if live:
        result["live_evidence"] = verify_live_identity(identity)
    return result


def _cli(argv: list[str]) -> int:
    """命令行入口：默认做连接前静态门禁；--live 时追加真实连接实证。

    从进程环境变量 E2E_POSTGRES_* / APP_ENV / E2E_REDIS_URL 读取身份，
    不读取根 .env、不 import 后端 settings。失败以非零退出码终止（fail-closed）。
    """
    import json
    live = "--live" in argv
    try:
        # Phase 3D.2C：连接前先显式确认 E2E_DENY_DB_HOSTS 配置状态（UNSET/MALFORMED 即拒绝），
        # 消除直接执行本 CLI 时对调用者环境变量的隐式依赖；不连接数据库、不读取根 .env。
        deny_config = require_e2e_deny_hosts_configured()
        identity = build_identity()
        out = guard_or_raise(identity, live=live)
        out["deny_hosts_config"] = {
            "status": deny_config["status"],
            "host_count": len(deny_config["hosts"]),
            "note": deny_config.get("empty_list_note", ""),
        }
        redis_url = os.environ.get("E2E_REDIS_URL", "")
        if redis_url:
            out["redis"] = assert_redis_url(redis_url)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        print("[GUARD PASS] E2E 数据库/Redis 身份门禁通过（密码已脱敏）")
        return 0
    except GuardError as exc:
        print(f"[GUARD BLOCKED] {exc}", flush=True)
        return 3


if __name__ == "__main__":
    import sys as _sys
    raise SystemExit(_cli(_sys.argv[1:]))
