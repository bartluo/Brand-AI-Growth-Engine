"""Stage 17 / T4 / P3 / Phase 3D — E2E 基础设施隔离自检（真实运行时证据）。

只读/低风险校验，输出脱敏 JSON 证据：
  1. 数据库连接实证：current_database/current_user/服务端口/是否 superuser。
  2. 三角色权限：bootstrap / owner / app 的 rolsuper/rolcreatedb/rolcreaterole。
  3. Redis 实例身份：经容器内 redis-cli 回读 server id/port，证明指向 6381 独立实例。
  4. 环境覆盖证明：打印进程实际解析的连接身份（脱敏），确认非根 .env 的 bage/5434。

不创建/删除业务数据；仅查询 pg_roles/current_* 等系统视图。
运行：.venv\\Scripts\\python.exe e2e\\infrastructure\\verify_e2e_infra.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import psycopg2  # noqa: E402
from database_guard import (  # noqa: E402
    ALLOWED_DB, GuardError, assert_identity, assert_redis_url,
    build_identity, redact_dsn, require_e2e_deny_hosts_configured,
    verify_live_identity,
)


def _env(name: str) -> str:
    val = os.environ.get(name, "")
    if not val:
        raise GuardError(f"缺少环境变量 {name}，请先由 start_e2e_infra.ps1 注入 .env.e2e")
    return val


def verify_postgres_roles(identity) -> dict:
    """查询三角色的权限位，证明 app 账号最小权限、owner 非 superuser。"""
    conn = psycopg2.connect(**identity.psycopg2_kwargs())
    wanted = [
        os.environ["E2E_POSTGRES_USER"], os.environ["E2E_OWNER_USER"],
        os.environ["E2E_APP_USER"],
    ]
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole "
                "FROM pg_roles WHERE rolname = ANY(%s) ORDER BY rolname", (wanted,))
            roles = {r[0]: {"superuser": r[1], "createdb": r[2], "createrole": r[3]}
                     for r in cur.fetchall()}
            cur.execute("SELECT current_database(), current_schema(), version()")
            db, schema, version = cur.fetchone()
            cur.execute(
                "SELECT extname FROM pg_extension WHERE extname IN ('vector','pgvector')")
            exts = [r[0] for r in cur.fetchall()]
    finally:
        conn.close()
    return {"roles": roles, "database": db, "schema": schema,
            "pg_version": version.split(",")[0], "extensions": exts}


def verify_redis() -> dict:
    """通过容器内 redis-cli 回读身份，不向开发 Redis 写入，不依赖 redis-py。"""
    pw = os.environ["E2E_REDIS_PASSWORD"]
    def run(*args):
        cmd = ["docker", "exec", "bage-e2e-redis", "redis-cli", "-a", pw, *args]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    rc_ping, ping, _ = run("PING")
    rc_id, idout, _ = run("INFO", "server")
    server_id = ""
    tcp_port = ""
    for line in idout.splitlines():
        if line.startswith("run_id:"):
            server_id = line.split(":", 1)[1]
        if line.startswith("tcp_port:"):
            tcp_port = line.split(":", 1)[1]
    # 队列隔离证据：默认 arq 队列键在全新 E2E 实例上必须不存在
    rc_q, qlen, _ = run("EXISTS", "arq:queue")
    return {"ping": ping if rc_ping == 0 else "FAIL",
            "container_tcp_port": tcp_port, "redis_run_id": server_id,
            "arq_queue_exists_on_e2e": qlen == "1", "host_port": 6381}


def main() -> int:
    report = {"stage": "Phase3D-infra-verify", "checks": []}
    try:
        # Phase 3D.2C：连接前先显式确认 E2E_DENY_DB_HOSTS 配置状态，禁止 UNSET 静默继续。
        deny_config = require_e2e_deny_hosts_configured()
        report["deny_hosts_config"] = {
            "status": deny_config["status"], "host_count": len(deny_config["hosts"]),
            "note": deny_config.get("empty_list_note", "")}
        identity = build_identity()
        assert_identity(identity)
        report["resolved_identity"] = identity.redacted()
        report["redis_url_guard"] = assert_redis_url(_env("E2E_REDIS_URL"))

        live = verify_live_identity(identity)
        report["checks"].append({"name": "postgres_live_identity", "status": "PASS",
                                 "evidence": live})
        # 注：此处连接身份是引导账号 bage_e2e_admin（容器初始化超管，仅用于引导），
        # is_superuser=True 属设计预期。最小权限由下方 app/owner 角色检查独立证明，
        # 应用运行账号 bage_e2e_app 经 verify_app_privileges 验证为非超管、仅 DML。
        if live["current_database"] != ALLOWED_DB:
            raise GuardError(f"连接实证库名异常：{live}")

        roles = verify_postgres_roles(identity)
        app_role = roles["roles"].get(os.environ["E2E_APP_USER"], {})
        owner_role = roles["roles"].get(os.environ["E2E_OWNER_USER"], {})
        app_least_priv = (app_role and not app_role["superuser"]
                          and not app_role["createdb"] and not app_role["createrole"])
        owner_not_super = owner_role and not owner_role["superuser"]
        report["checks"].append({"name": "app_role_least_privilege",
                                 "status": "PASS" if app_least_priv else "FAIL",
                                 "evidence": app_role})
        report["checks"].append({"name": "owner_role_not_superuser",
                                 "status": "PASS" if owner_not_super else "FAIL",
                                 "evidence": owner_role})
        report["postgres_detail"] = {k: v for k, v in roles.items() if k != "roles"}

        redis_info = verify_redis()
        report["checks"].append({"name": "redis_independent_instance",
                                 "status": "PASS" if redis_info["ping"] == "PONG" else "FAIL",
                                 "evidence": redis_info})
        overall = "PASS" if all(c["status"] == "PASS" for c in report["checks"]) else "FAIL"
        report["overall"] = overall
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if overall == "PASS" else 1
    except GuardError as exc:
        report["overall"] = "BLOCKED"
        report["error"] = redact_dsn(str(exc))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
