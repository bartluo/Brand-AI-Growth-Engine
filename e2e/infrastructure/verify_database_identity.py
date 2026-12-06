"""Stage 17 / T4 / P3 / Phase 3D — E2E 数据库迁移与身份/head 校验。

职责：
  1. 迁移前再次执行 database_guard（静态 + 实证），证明目标是 bage_e2e，否则拒绝迁移。
  2. 以迁移 owner 身份（E2E_OWNER_*）通过环境变量覆盖后端 settings，执行 alembic upgrade head；
     不改 alembic.ini / env.py，不依赖根 .env（进程环境变量优先级最高）。
  3. 迁移后读取 alembic_version 与元数据，校验当前单一 revision 与唯一 head 一致。
  4. 校验应用账号（E2E_APP_USER）对核心表具备 DML 但无建表权限。

用法（须先由 start 脚本注入 .env.e2e 到进程环境）：
  .venv\\Scripts\\python.exe e2e\\infrastructure\\verify_database_identity.py [--run-migration]
不带 --run-migration 时只做身份与现状只读校验。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(BACKEND))

import psycopg2  # noqa: E402
from database_guard import (  # noqa: E402
    ALLOWED_DB, GuardError, assert_identity, build_identity, redact_dsn,
    require_e2e_deny_hosts_configured, verify_live_identity,
)


def _owner_identity():
    """迁移 owner 身份（独立于应用账号），仍须通过 E2E 白名单门禁。"""
    ident = build_identity(
        user=os.environ["E2E_OWNER_USER"],
        password=os.environ["E2E_OWNER_PASSWORD"],
    )
    assert_identity(ident)
    return ident


def _alembic_env() -> dict:
    """构造仅含 E2E 覆盖的子进程环境，避免继承可能存在的根 .env 隐式密钥。

    pydantic-settings 中进程 OS 环境变量优先级高于 .env 文件，故这些 POSTGRES_*
    会强制后端 settings.database_url 指向 bage_e2e，杜绝回退 bage。
    """
    env = os.environ.copy()
    env.update({
        "POSTGRES_USER": os.environ["E2E_OWNER_USER"],
        "POSTGRES_PASSWORD": os.environ["E2E_OWNER_PASSWORD"],
        "POSTGRES_DB": ALLOWED_DB,
        "POSTGRES_HOST": os.environ.get("E2E_POSTGRES_HOST", "127.0.0.1"),
        "POSTGRES_PORT": str(os.environ.get("E2E_POSTGRES_PORT", "5435")),
        "APP_ENV": "dev",
    })
    # 显式移除可能从外层 shell 泄漏的开发/生产密钥，确保不隐式继承
    for leak_key in ("API_KEYS", "LLM_API_KEY", "ENV_API_KEY_FULL_ACCESS"):
        env.pop(leak_key, None)
    return env


def run_migration() -> dict:
    ident = _owner_identity()
    live = verify_live_identity(ident)
    if live["current_database"] != ALLOWED_DB:
        raise GuardError(f"迁移目标实证非 {ALLOWED_DB}，拒绝迁移：{live}")
    # alembic 必须在 backend 目录运行（prepend_sys_path=%(here)s）
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND), env=_alembic_env(), capture_output=True, text=True, timeout=300)
    return {"returncode": proc.returncode,
            "stdout_tail": proc.stdout[-2000:],
            "stderr_tail": redact_dsn(proc.stderr[-2000:])}


def read_version_and_heads() -> dict:
    ident = _owner_identity()
    conn = psycopg2.connect(**ident.psycopg2_kwargs())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT version_num FROM alembic_version")
            versions = [r[0] for r in cur.fetchall()]
            cur.execute(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
            table_count = cur.fetchone()[0]
            cur.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='public' "
                "ORDER BY table_name")
            tables = [r[0] for r in cur.fetchall()]
    finally:
        conn.close()
    # 权威 head：alembic heads 应只输出一个 revision，且与库内 alembic_version 一致
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "heads"],
        cwd=str(BACKEND), env=_alembic_env(), capture_output=True, text=True, timeout=120)
    heads = [ln.split()[0] for ln in proc.stdout.splitlines() if ln.strip() and " " in ln]
    return {"alembic_version_rows": versions, "alembic_heads": heads,
            "single_head": len(heads) == 1,
            "version_matches_head": bool(heads) and versions == heads,
            "table_count": table_count,
            "has_audit_logs": "audit_logs" in tables, "has_users": "users" in tables}


def verify_app_privileges() -> dict:
    """应用账号最小权限实证：可 SELECT/INSERT 表，但不能 CREATE TABLE。"""
    app = build_identity(user=os.environ["E2E_APP_USER"],
                         password=os.environ["E2E_APP_PASSWORD"])
    assert_identity(app)
    conn = psycopg2.connect(**app.psycopg2_kwargs())
    out = {}
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_user, current_database()")
            out["whoami"] = cur.fetchone()
            cur.execute(
                "SELECT has_table_privilege(current_user,'users','SELECT'),"
                "has_table_privilege(current_user,'users','INSERT'),"
                "has_schema_privilege(current_user,'public','CREATE')")
            sel, ins, create = cur.fetchone()
            out["select_users"] = sel
            out["insert_users"] = ins
            out["create_schema"] = create
    finally:
        conn.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-migration", action="store_true")
    args = ap.parse_args()
    report = {"stage": "Phase3D-database-identity"}
    try:
        # Phase 3D.2C：连接/迁移前先显式确认 E2E_DENY_DB_HOSTS 配置状态，禁止 UNSET 静默继续。
        # 一次预检覆盖本入口全部后续路径（owner 实证、alembic 迁移、app 权限、版本校验）。
        deny_config = require_e2e_deny_hosts_configured()
        report["deny_hosts_config"] = {
            "status": deny_config["status"], "host_count": len(deny_config["hosts"]),
            "note": deny_config.get("empty_list_note", "")}
        ident = _owner_identity()
        report["owner_identity"] = ident.redacted()
        report["live_before"] = verify_live_identity(ident)
        if args.run_migration:
            report["migration"] = run_migration()
            if report["migration"]["returncode"] != 0:
                report["overall"] = "FAIL"
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 1
        report["version"] = read_version_and_heads()
        report["app_privileges"] = verify_app_privileges()
        version = report["version"]
        ok = (report["live_before"]["current_database"] == ALLOWED_DB
              and version.get("single_head")
              and version.get("version_matches_head")
              and report["app_privileges"]["select_users"]
              and not report["app_privileges"]["create_schema"])
        report["overall"] = "PASS" if ok else "FAIL"
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    except GuardError as exc:
        report["overall"] = "BLOCKED"
        report["error"] = redact_dsn(str(exc))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
